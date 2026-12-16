"""Checks for the Holdings landing pages (EN/IT), their JSON-LD and the GEO files.

Run: python3 -m unittest discover -s tests
"""
import json
import re
import unittest
from html.parser import HTMLParser
from pathlib import Path

DOCS = Path(__file__).resolve().parent.parent / "docs"
BASE = "https://gianfilippocisternino.github.io/macos-holdings-app/"
PAGES = {"en": DOCS / "index.html", "it": DOCS / "it" / "index.html"}
ARTICLES = [
    DOCS / "how-to-track-net-worth-without-a-spreadsheet.html",
    DOCS / "best-private-net-worth-tracker-for-mac.html",
    DOCS / "it" / "come-monitorare-il-patrimonio-netto-senza-excel.html",
    DOCS / "it" / "migliore-app-patrimonio-netto-privata-per-mac.html",
]
LLMS = [DOCS / "llms.txt", DOCS / "it" / "llms.txt"]

# Claims that are false for the shipping app, or slogans the user ruled out.
FORBIDDEN = [
    r"CAGR",
    r"12-month",
    r"ultimi 12 mesi",
    r"rendimento annualizzato a 12 mesi",
    r"growth dashboard",
    r"dashboard di crescita",
    r"5 minut",
    r"no accounts?\b(?!-)",
    r"nessun account",
    r"niente account",
    r"no backend",
    r"review reminder",
    r"Analisi AI",
]


class PageParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.jsonld, self.alternates, self.canonical = [], {}, None
        self.faq, self.sections, self.h1 = [], 0, 0
        self._in_ld = self._in_summary = self._in_faq = False
        self._buf, self._q = [], None
        self._depth = 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = (a.get("class") or "").split()
        if tag == "script" and a.get("type") == "application/ld+json":
            self._in_ld, self._buf = True, []
        elif tag == "link" and a.get("rel") == "alternate" and "hreflang" in a:
            self.alternates[a["hreflang"]] = a["href"]
        elif tag == "link" and a.get("rel") == "canonical":
            self.canonical = a["href"]
        elif tag == "details" and "faq-item" in cls:
            self._in_faq, self._q, self._ans = True, None, []
        elif tag == "summary" and self._in_faq:
            self._in_summary, self._buf = True, []
        elif tag == "section":
            self.sections += 1
        elif tag == "h1":
            self.h1 += 1

    def handle_endtag(self, tag):
        if tag == "script" and self._in_ld:
            self.jsonld.append(json.loads("".join(self._buf)))
            self._in_ld = False
        elif tag == "summary" and self._in_summary:
            self._q = " ".join("".join(self._buf).split())
            self._in_summary = False
        elif tag == "details" and self._in_faq:
            self.faq.append((self._q, " ".join("".join(self._ans).split())))
            self._in_faq = False

    def handle_data(self, data):
        if self._in_ld or self._in_summary:
            self._buf.append(data)
        elif self._in_faq and self._q is not None:
            self._ans.append(data)


def parse(path):
    p = PageParser()
    p.feed(path.read_text(encoding="utf-8"))
    return p


def ld_nodes(parser):
    for block in parser.jsonld:
        yield from block.get("@graph", [block]) if isinstance(block, dict) else block


def visible_text(path):
    s = path.read_text(encoding="utf-8")
    return re.sub(r"<[^>]+>", " ", s)


class LandingTests(unittest.TestCase):
    def setUp(self):
        self.p = {lang: parse(path) for lang, path in PAGES.items()}

    def test_jsonld_valid_and_has_app_and_faq(self):
        for lang, p in self.p.items():
            types = [n.get("@type") for n in ld_nodes(p)]
            flat = [t for x in types for t in (x if isinstance(x, list) else [x])]
            self.assertIn("FAQPage", flat, lang)
            self.assertTrue({"SoftwareApplication", "MobileApplication"} & set(flat), lang)

    def test_no_fake_rating(self):
        for lang, p in self.p.items():
            for n in ld_nodes(p):
                self.assertNotIn("aggregateRating", n, lang)

    def test_faq_jsonld_matches_visible_faq(self):
        for lang, p in self.p.items():
            faq = next(n for n in ld_nodes(p) if n.get("@type") == "FAQPage")
            ld = [(q["name"], " ".join(q["acceptedAnswer"]["text"].split())) for q in faq["mainEntity"]]
            self.assertEqual([q for q, _ in ld], [q for q, _ in p.faq], lang)
            for (q, a_ld), (_, a_vis) in zip(ld, p.faq):
                self.assertEqual(a_ld, a_vis, f"{lang}: {q}")

    def test_en_it_aligned(self):
        en, it = self.p["en"], self.p["it"]
        self.assertEqual(len(en.faq), len(it.faq))
        self.assertEqual(en.sections, it.sections)
        self.assertEqual(en.h1, 1)
        self.assertEqual(it.h1, 1)

    def test_canonical_and_reciprocal_hreflang(self):
        expected = {"en": BASE, "it": BASE + "it/", "x-default": BASE}
        for lang, p in self.p.items():
            self.assertEqual(p.alternates, expected, lang)
            self.assertEqual(p.canonical, expected[lang], lang)

    def test_no_forbidden_or_false_claims(self):
        for path in list(PAGES.values()) + ARTICLES + LLMS:
            text = visible_text(path) if path.suffix == ".html" else path.read_text(encoding="utf-8")
            for pat in FORBIDDEN:
                self.assertIsNone(re.search(pat, text, re.I), f"{path.name}: /{pat}/")

    def test_sitemap_lists_both_homepages(self):
        s = (DOCS / "sitemap.xml").read_text(encoding="utf-8")
        self.assertIn(f"<loc>{BASE}</loc>", s)
        self.assertIn(f"<loc>{BASE}it/</loc>", s)
        self.assertIn("Sitemap: " + BASE + "sitemap.xml", (DOCS / "robots.txt").read_text(encoding="utf-8"))

    def test_app_store_links_point_to_real_app(self):
        for path in list(PAGES.values()) + LLMS:
            ids = set(re.findall(r"apps\.apple\.com/[^\s\"']*?/id(\d+)", path.read_text(encoding="utf-8")))
            self.assertEqual(ids, {"6771145916"}, path.name)

    def test_english_pages_use_us_ai_prices(self):
        # support.html kept the Italian euro prices after the home page moved to US prices.
        for path in [PAGES["en"], DOCS / "support.html", DOCS / "llms.txt"]:
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("€", text, path.name)
            self.assertIn("$10.99", text, path.name)
            self.assertIn("$45.99", text, path.name)


class MotionRegressionTests(unittest.TestCase):
    """Regressions found in the T-889 review of landing.js / landing.css."""

    def setUp(self):
        self.js = (DOCS / "assets" / "landing.js").read_text(encoding="utf-8")
        self.css = (DOCS / "assets" / "landing.css").read_text(encoding="utf-8")

    def test_every_dot_holder_is_found_page_wide(self):
        # The hero device is wrapped in .hero-tilt, so a lookup from the device's parent never
        # reached .shot-dots[data-for="hero"] and the hero carousel had no dots.
        self.assertNotIn("parentNode.querySelector('.shot-dots", self.js)
        self.assertRegex(self.js, r"document\.querySelector\('\.shot-dots\[data-for=")
        for lang, path in PAGES.items():
            html = path.read_text(encoding="utf-8")
            dots = re.findall(r'class="shot-dots" data-for="([^"]+)"', html)
            rotates = re.findall(r'data-rotate="([^"]+)"', html)
            self.assertIn("hero", dots, lang)
            self.assertEqual(len(dots), len(set(dots)), lang)
            self.assertEqual(len(rotates), len(set(rotates)), lang)
            self.assertTrue(set(dots) <= set(rotates), lang)

    def test_dot_click_stops_auto_advance(self):
        # Clicking a dot set userTook but left the interval running until a hover/focus event,
        # so on touch screens the carousel moved away from the chosen screen.
        m = re.search(r"addEventListener\('click', function \(\) \{([^}]*)\}", self.js)
        self.assertIsNotNone(m)
        self.assertIn("userTook = true", m.group(1))
        self.assertIn("plan()", m.group(1))

    def test_hero_device_has_failsafe_without_landing_js(self):
        # .js hides the hero iPhone and chip until landing.js adds .is-in; without a failsafe
        # they stayed invisible whenever landing.js did not run.
        m = re.search(r"\.js:not\(\.ready\)[^{]*\.hero-stage \.device-iphone[^{]*\{[^}]*animation:[^}]*\}", self.css)
        self.assertIsNotNone(m)
        self.assertIn(".hero-chip", m.group(0))

    def _screen_rule(self, kind):
        m = re.search(r"\.device-%s \.screen \{([^}]*)\}" % kind, self.css)
        self.assertIsNotNone(m)
        return m.group(1)

    def test_device_screen_corners_scale_with_device_and_are_not_the_aperture_circle(self):
        # The frame PNG's aperture corner is not a circle (iPhone ~151x115 frame px, iPad ~63). The old
        # border-radius 14.97%/6.91% (r140) and 3.89%/2.92% (r120) left black wedges in the frame corners.
        # The screenshot box must be the aperture grown under the bezel, with a looser percentage radius
        # (scales with the device width, never fixed px).
        for kind, old in (("iphone", "14.97%"), ("ipad", "3.89%")):
            rule = self._screen_rule(kind)
            self.assertNotIn(old, rule)
            self.assertNotRegex(rule, r"border-radius:[^;]*px")
        # exact grown boxes (frame px: iPhone 52,44 948x2038 of 1050x2127; iPad 118,118 3124x4150 of 3372x4386)
        for kind, vals in (("iphone", ("left: 4.952%", "top: 2.069%", "width: 90.286%", "height: 95.816%", "border-radius: 10.55% / 4.91%")),
                           ("ipad", ("left: 3.499%", "top: 2.690%", "width: 92.645%", "height: 94.619%", "border-radius: 2.56% / 1.93%"))):
            rule = self._screen_rule(kind)
            for v in vals:
                self.assertIn(v, rule, kind)


if __name__ == "__main__":
    unittest.main()
