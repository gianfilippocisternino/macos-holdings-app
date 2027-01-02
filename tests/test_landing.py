"""Checks for the Holdings landing pages (EN/IT), their JSON-LD and the GEO files.

Run: python3 -m unittest discover -s tests
"""
import contextlib
import html
import io
import json
import re
import shutil
import subprocess
import sys
import unittest
from html.parser import HTMLParser
from pathlib import Path
from unittest import mock
from urllib.parse import unquote

DOCS = Path(__file__).resolve().parent.parent / "docs"
BASE = "https://gianfilippocisternino.github.io/macos-holdings-app/"
sys.path.insert(0, str(DOCS.parent / "tools"))
try:
    import build_l10n as gen
finally:
    sys.path.pop(0)

PAGES = {"en": DOCS / "index.html", "it": DOCS / "it" / "index.html"}
ARTICLES = [
    DOCS / "how-to-track-net-worth-without-a-spreadsheet.html",
    DOCS / "best-private-net-worth-tracker-for-mac.html",
    DOCS / "it" / "come-monitorare-il-patrimonio-netto-senza-excel.html",
    DOCS / "it" / "migliore-app-patrimonio-netto-privata-per-mac.html",
    DOCS / "import-net-worth-from-excel.html",
    DOCS / "it" / "importare-patrimonio-da-excel.html",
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
        expected = {"en": BASE, "x-default": BASE, **{l: f"{BASE}{l}/" for l in ("it", "es", "fr", "de")}}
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
            # the Duo figures reuse the key of the iPhone they replace; landing.js keeps only one of the two
            rotates = re.findall(r'data-rotate="([^"]+)"', re.sub(r'<figure class="device device-duo".*?</figure>', "", html, flags=re.S))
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
        m = re.search(r"\.js:not\(\.ready\)[^{]*\.hero-stage \.device[,\s][^{]*\{[^}]*animation:[^}]*\}", self.css)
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
                           ("ipad", ("left: 2.690%", "top: 3.855%", "width: 94.619%", "height: 92.645%", "border-radius: 1.928% / 2.561%"))):
            rule = self._screen_rule(kind)
            for v in vals:
                self.assertIn(v, rule, kind)



class DuoTests(unittest.TestCase):
    """T-889 L/M: on an iPhone Duo the Duo device (open, landscape) replaces the iPhone."""

    def setUp(self):
        self.css = (DOCS / "assets" / "landing.css").read_text(encoding="utf-8")

    def test_every_iphone_rotator_has_a_hidden_duo_twin(self):
        for lang, path in PAGES.items():
            html = path.read_text(encoding="utf-8")
            figs = re.findall(r'<figure class="device device-duo"[^>]*>.*?</figure>', html, flags=re.S)
            self.assertEqual(len(figs), 2, lang)
            for fig, key in zip(figs, ("hero", "phone")):
                self.assertRegex(fig, r'^<figure[^>]* hidden>')
                self.assertIn('data-rotate="%s"' % key, fig)
                self.assertIn("frames/duo.webp", fig)
                shots = re.findall(r'<picture><img ([^>]*)></picture>', fig)
                self.assertEqual(len(shots), 6, (lang, key))
                self.assertEqual(sum('class="shot is-active"' in a for a in shots), 1)
                for a in shots:
                    src = re.search(r'src="([^"]+)"', a).group(1)
                    self.assertIn("-%s.webp" % lang, src)
                    self.assertTrue((path.parent / src).exists(), src)
                    if key == "hero":
                        self.assertIn("data-chip=", a)

    def test_duo_screen_box_matches_the_frame(self):
        m = re.search(r"\.device-duo \.screen \{([^}]*)\}", self.css)
        self.assertIsNotNone(m)
        for v in ("left: 3.621%", "top: 4.984%", "width: 92.758%", "height: 90.031%", "border-radius: 4.880% / 6.920%"):
            self.assertIn(v, m.group(1))
        self.assertIn(".device-duo { aspect-ratio: 3093 / 2247; }", self.css)

    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_duo_detection_in_node(self):
        harness = r"""
        const fs = require('fs'), vm = require('vm');
        const removed = [];
        const list = () => Object.assign([], { forEach: Array.prototype.forEach });
        const document = { documentElement: { lang: 'en', classList: { add() {} } },
          querySelector: () => null, querySelectorAll: (q) => { removed.push(q); return list(); }, addEventListener() {} };
        const sandbox = { document, location: { search: process.argv[2] }, navigator: { userAgent: process.argv[3] },
          screen: { width: +process.argv[4], height: +process.argv[5] }, devicePixelRatio: +process.argv[6],
          requestAnimationFrame() {}, addEventListener() {} };
        sandbox.window = sandbox; vm.createContext(sandbox);
        vm.runInContext(fs.readFileSync(process.argv[1], 'utf8'), sandbox);
        const d = sandbox.HoldingsDevice.isDuo, ua = 'Mozilla/5.0 (iPhone; CPU iPhone OS 27_2 like Mac OS X)';
        const mac = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)';
        console.log(JSON.stringify({ removed: removed[0], cases: [
          d(ua, 466, 678, 3), d(ua, 678, 466, 3), d(ua, 669, 951, 3), d(ua, 670, 950, 3),
          d(ua, 390, 844, 3), d(ua, 440, 956, 3), d(ua, 669, 951, 2), d(mac, 669, 951, 3),
          d(mac, 1024, 1366, 2), d(ua, 664, 951, 3)] }));
        """
        def run(search, ua, w, h, dpr):
            out = subprocess.run(["node", "-e", harness, str(DOCS / "assets" / "landing.js"), search, ua, str(w), str(h), str(dpr)],
                                 capture_output=True, text=True, check=True).stdout
            return json.loads(out)
        iphone = "Mozilla/5.0 (iPhone; CPU iPhone OS 27_2 like Mac OS X)"
        r = run("", iphone, 669, 951, 3)
        self.assertEqual(r["cases"], [True, True, True, True, False, False, False, False, False, False])
        self.assertEqual(r["removed"], ".device-iphone")          # open Duo → iPhone figures go
        self.assertEqual(run("", iphone, 466, 678, 3)["removed"], ".device-iphone")   # closed Duo
        self.assertEqual(run("", iphone, 390, 844, 3)["removed"], ".device-duo")      # iPhone
        self.assertEqual(run("?device=duo", "Mac", 1440, 900, 2)["removed"], ".device-iphone")
        self.assertEqual(run("?device=iphone", iphone, 669, 951, 3)["removed"], ".device-duo")

ASSETS = DOCS / "assets"
PRICE_PAGES = [PAGES["en"], PAGES["it"], DOCS / "support.html", DOCS / "it" / "supporto.html"]
OFFICIAL = {  # App Store Connect (APP_STORE_SUBMISSION.md §4/§4b), verified on the App Store pages
    "IT": ("EUR", {"pro": 29.99, "c1": 2.99, "c3": 7.99, "c5": 11.99, "c10": 19.99, "monthly": 4.99, "yearly": 49.99}),
    "US": ("USD", {"pro": 34.99, "c1": 3.99, "c3": 7.99, "c5": 10.99, "c10": 18.99, "monthly": 4.99, "yearly": 45.99}),
    "CH": ("CHF", {"pro": 39.0, "c1": 4.0, "c3": 7.0, "c5": 10.0, "c10": 16.0, "monthly": 4.0, "yearly": 41.0}),
}


def body_without_scripts(path):
    s = path.read_text(encoding="utf-8").split("<body", 1)[1]
    return re.sub(r"<script\b.*?</script>", "", s, flags=re.S)


class CountryPriceTests(unittest.TestCase):
    """Prices follow the visitor's country (T-889 I): prices.json + prices.js, static defaults in the HTML."""

    @classmethod
    def setUpClass(cls):
        cls.data = json.loads((ASSETS / "prices.json").read_text(encoding="utf-8"))

    def test_official_prices_for_known_countries(self):
        for cc, (cur, prices) in OFFICIAL.items():
            self.assertEqual(self.data["countries"][cc], {"cur": cur, "p": prices}, cc)

    def test_every_country_is_complete_and_plausible(self):
        self.assertGreater(len(self.data["countries"]), 150)
        for cc, entry in self.data["countries"].items():
            p = entry["p"]
            self.assertEqual(set(p), {"pro", "c1", "c3", "c5", "c10", "monthly", "yearly"}, cc)
            self.assertRegex(entry["cur"], r"^[A-Z]{3}$", cc)
            self.assertTrue(p["c1"] < p["c3"] < p["c5"] < p["c10"] and p["monthly"] < p["yearly"], cc)
        # Euro area outside Italy is not the Italian price list (Pro is 22.99 there).
        self.assertEqual(self.data["countries"]["DE"]["cur"], "EUR")
        self.assertNotEqual(self.data["countries"]["DE"]["p"]["pro"], 19.99)

    def test_time_zones_map_to_known_countries(self):
        zones, countries, aliases = self.data["zones"], self.data["countries"], self.data["aliases"]
        for tz, cc in {"Europe/Rome": "IT", "Europe/Zurich": "CH", "America/New_York": "US",
                       "Europe/London": "GB", "Asia/Tokyo": "JP", "Asia/Calcutta": "IN", "Europe/Kiev": "UA"}.items():
            self.assertEqual(zones.get(tz), cc, tz)
        for tz, cc in zones.items():
            self.assertRegex(cc, r"^[A-Z]{2}$", tz)
        # Not sold in mainland China: the zone is known (so the guess stops there) but has no prices,
        # and the page keeps its static prices.
        self.assertEqual(zones.get("Asia/Shanghai"), "CN")
        self.assertFalse("CN" in countries or "CN" in aliases)

    def test_every_visible_price_is_localizable(self):
        # Regression: prices were hard-coded text, so every visitor saw US (EN) or Italian (IT) prices.
        for path in PRICE_PAGES:
            body = body_without_scripts(path)
            stripped = re.sub(r"<(\w+)[^>]*\bdata-price=\"[a-z0-9]+\"[^>]*>.*?</\1>", "", body, flags=re.S)
            stray = re.findall(r"\$\d[\d.,]*|\d+,\d\d\s?€|\b0 €", re.sub(r"<[^>]+>", " ", stripped))
            self.assertEqual(stray, [], path.name)
            keys = set(re.findall(r'data-price="([a-z0-9]+)"', body))
            self.assertTrue(keys <= {"free", "pro", "c1", "c3", "c5", "c10", "monthly", "yearly"}, path.name)
            self.assertIn("data-price-note", body, path.name)
            self.assertRegex(path.read_text(encoding="utf-8"), r'<script src="(\.\./)?assets/prices\.js\?v=[^"]+" defer>', path.name)

    def test_static_defaults_match_the_page_language(self):
        en, it = OFFICIAL["US"][1], OFFICIAL["IT"][1]
        for path, table, fmt in ((PAGES["en"], en, lambda v: f"${v:.2f}"), (PAGES["it"], it, lambda v: f"{v:.2f}".replace(".", ",") + " €")):
            for key, inner in re.findall(r'<\w+[^>]*\bdata-price="([a-z0-9]+)"[^>]*>(.*?)</(?:span|strong)>(?:</span>)?', body_without_scripts(path), flags=re.S):
                text = re.sub(r"<[^>]+>", "", inner).strip()
                if key != "free":
                    self.assertEqual(text, fmt(table[key]), (path.name, key))

    def test_jsonld_offers_use_certain_prices(self):
        for lang, cc in (("en", "US"), ("it", "IT")):
            cur, table = OFFICIAL[cc]
            app = next(n for n in ld_nodes(parse(PAGES[lang])) if n.get("offers"))
            prices = {o["name"]: (float(o["price"]), o["priceCurrency"]) for o in app["offers"]}
            self.assertIn((table["pro"], cur), prices.values(), lang)
            self.assertIn((table["c1"], cur), prices.values(), lang)
            self.assertIn((table["monthly"], cur), prices.values(), lang)

    def test_prices_js_never_calls_a_geolocation_service(self):
        js = (ASSETS / "prices.js").read_text(encoding="utf-8")
        urls = re.findall(r"https?://[^'\"\s)]+", js)
        self.assertEqual(urls, [])
        self.assertIn("resolvedOptions().timeZone", js)
        self.assertIn("navigator.languages", js)
        self.assertNotIn("geolocation", js)

    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_country_detection_in_node(self):
        harness = r"""
        const fs = require('fs'), vm = require('vm');
        const sandbox = { window: {}, document: { documentElement: { lang: 'en' }, currentScript: { src: 'http://x/assets/prices.js' },
                          querySelector: () => null }, Intl, URL, fetch: () => {} };
        sandbox.window = sandbox; vm.createContext(sandbox);
        vm.runInContext(fs.readFileSync(process.argv[1], 'utf8'), sandbox);
        const data = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
        const d = sandbox.HoldingsPrices.detectCountry;
        console.log(JSON.stringify([
          d(data, 'Europe/Zurich', ['de-CH']), d(data, 'Asia/Tokyo', ['ja-JP']), d(data, 'Etc/UTC', ['fr', 'fr-CA']),
          d(data, 'Europe/Vaduz', []), d(data, 'Asia/Shanghai', ['zh-CN']), d(data, 'UTC', ['de', 'es-419']),
          d(data, 'Europe/Rome', ['en-US']), d(data, 'Asia/Shanghai', ['en-US']), d(data, 'Arctic/Longyearbyen', ['en-US']),
          'cc' in sandbox]));
        """
        out = subprocess.run(["node", "-e", harness, str(ASSETS / "prices.js"), str(ASSETS / "prices.json")],
                             capture_output=True, text=True, check=True).stdout
        # Regression: a zone of a country without a storefront (China) fell back to the browser language,
        # so en-US in Shanghai read "Prices in your country (United States)".
        # Regression: the language loop assigned an undeclared `cc`, leaking a global (last item).
        self.assertEqual(json.loads(out), ["CH", "JP", "CA", "CH", None, None, "IT", None, "NO", False])


class FetchPricesParserTests(unittest.TestCase):
    def test_parse_amount_formats(self):
        sys.path.insert(0, str(DOCS.parent / "tools"))
        try:
            from fetch_prices import parse_amount
        finally:
            sys.path.pop(0)
        cases = {"CHF\u00a04.00": 4.0, "2,99\u00a0€": 2.99, "€ 22,99": 22.99, "¥3,000": 3000, "$18.99": 18.99,
                 "Rp\u00a059ribu": 59000, "Rp 1,2jt": 1_200_000, "Rp\u00a01,25\u00a0jt": 1_250_000, "R$ 129,90": 129.9, "1.290,00 ₽": 1290, "₩33,000": 33000, "49 900 TSh": 49900}
        for text, want in cases.items():
            self.assertEqual(parse_amount(text), want, text)


class FetchPricesFetchTests(unittest.TestCase):
    """Regression: a throttled or reset download dropped the country (or crashed the run) and a
    partial prices.json was written anyway."""

    def setUp(self):
        sys.path.insert(0, str(DOCS.parent / "tools"))
        try:
            import fetch_prices
        finally:
            sys.path.pop(0)
        self.fp = fetch_prices

    def test_connection_reset_while_reading_is_retried_then_reported_as_not_fetched(self):
        from unittest import mock
        with mock.patch.object(self.fp.urllib.request, "urlopen", side_effect=ConnectionResetError()), \
                mock.patch.object(self.fp.time, "sleep"), mock.patch("sys.stderr"):
            self.assertEqual(self.fp.fetch("de"), ("de", None, False))

    def test_main_refuses_a_partial_table(self):
        from unittest import mock
        def fake(cc):
            return (cc, None, False) if cc == "de" else (cc, ("EUR", {"pro": 1}), True)
        with mock.patch.object(self.fp, "fetch", side_effect=fake), \
                mock.patch.object(self.fp, "OUT", "/nonexistent/should-not-be-written.json"):
            with self.assertRaises(SystemExit) as ctx:
                self.fp.main()
        self.assertIn("DE", str(ctx.exception.code))

    def test_page_with_localized_purchase_names_is_read(self):
        # Regression: only the English and Italian names were known, so a store page listing the purchases
        # in Spanish, French or German passed for a country without the app.
        names = {
            "es": ["1 análisis IA", "3 análisis IA", "5 análisis IA", "10 análisis IA", "Análisis IA mensual", "Análisis IA anual"],
            "fr": ["1 analyse IA", "3 analyses IA", "5 analyses IA", "10 analyses IA", "Analyse IA mensuelle", "Analyse IA annuelle"],
            "de": ["1 KI-Analyse", "3 KI-Analysen", "5 KI-Analysen", "10 KI-Analysen", "KI-Analyse monatlich", "KI-Analyse jährlich"]}
        amounts = [22.99, 2.99, 7.99, 11.99, 19.99, 4.99, 49.99]
        for lang, products in names.items():
            page = '"offers":{"@type":"Offer","price":0,"priceCurrency":"EUR"}' + "".join(
                '{"$kind":"textPair","leadingText":"%s","trailingText":"%s €"}' % (n, f"{a:.2f}".replace(".", ","))
                for n, a in zip(["Holdings Pro"] + products, amounts))
            self.assertEqual(self.fp.parse_page(page), ("EUR", dict(zip(self.fp.KEYS, amounts))), lang)

    def test_main_refuses_a_table_without_the_countries_of_the_built_pages(self):
        # Regression: without ES, FR or DE the table was written and tools/build_l10n.py then stopped with a KeyError.
        for missing in ("es", "fr", "de"):
            def fake(cc):
                return cc, None if cc == missing else ("EUR", {"pro": 1}), True
            with mock.patch.object(self.fp, "fetch", side_effect=fake), \
                    mock.patch.object(self.fp, "OUT", "/nonexistent/should-not-be-written.json"):
                with self.assertRaises(SystemExit) as ctx:
                    self.fp.main()
            self.assertIn(missing.upper() + " missing", str(ctx.exception.code))

    def test_zone_table_covers_unsold_countries(self):
        zones = self.fp.zone_table()
        self.assertEqual(zones.get("Asia/Shanghai"), "CN")
        self.assertEqual(zones.get("Asia/Calcutta"), "IN")

    # Zone names ICU (Chrome, Safari, Node) still reports as canonical, missing from zone.tab.
    ICU_LEGACY = {"Africa/Asmera": "ER", "Pacific/Enderbury": "KI", "America/Cordoba": "AR",
                  "America/Catamarca": "AR", "America/Jujuy": "AR", "America/Mendoza": "AR",
                  "America/Indianapolis": "US", "America/Louisville": "US", "America/Coral_Harbour": "CA"}

    def test_zone_table_knows_the_icu_legacy_names(self):
        # Regression: Africa/Asmera (Eritrea, not sold) was unknown, so en-US there showed US prices.
        zones = self.fp.zone_table()
        shipped = json.loads((ASSETS / "prices.json").read_text(encoding="utf-8"))["zones"]
        for tz, cc in self.ICU_LEGACY.items():
            self.assertEqual(zones.get(tz), cc, tz)
            self.assertEqual(shipped.get(tz), cc, tz)

    def _page(self, url="https://apps.apple.com/de/app/id1", body=b"<html></html>"):
        from unittest import mock
        r = mock.MagicMock()
        r.__enter__.return_value = r
        r.geturl.return_value = url
        r.read.return_value = body
        return r

    def test_unparseable_page_is_reported_as_not_fetched(self):
        # Regression: a ValueError from parse_page was swallowed as "no storefront" (fetched=True),
        # so main() wrote a prices.json silently missing that country.
        from unittest import mock
        with mock.patch.object(self.fp.urllib.request, "urlopen", return_value=self._page()), \
                mock.patch.object(self.fp, "parse_page", side_effect=ValueError("implausible prices")), \
                mock.patch("sys.stderr"):
            self.assertEqual(self.fp.fetch("de"), ("de", None, False))

    def test_truncated_body_is_retried(self):
        # Regression: an IncompleteRead (http.client.HTTPException) escaped the retry loop.
        import http.client
        from unittest import mock
        bad = self._page()
        bad.read.side_effect = http.client.IncompleteRead(b"")
        good = self._page()
        with mock.patch.object(self.fp.urllib.request, "urlopen", side_effect=[bad, good]), \
                mock.patch.object(self.fp, "parse_page", return_value=("EUR", {"pro": 1})), \
                mock.patch.object(self.fp.time, "sleep"):
            self.assertEqual(self.fp.fetch("de"), ("de", ("EUR", {"pro": 1}), True))


class SectionLinkTests(unittest.TestCase):
    """Section links (T-889 I): reachable on every width, landing below the sticky bar, current one marked."""

    def setUp(self):
        self.css = (ASSETS / "landing.css").read_text(encoding="utf-8")
        self.js = (ASSETS / "landing.js").read_text(encoding="utf-8")

    def test_section_links_are_not_hidden_on_narrow_screens(self):
        # Regression: under 980px `.product-nav ul { display: none; }` left iPhone/iPad without section links.
        self.assertNotRegex(self.css, r"\.product-nav ul \{ display: none")
        m = re.search(r"@media \(max-width: 980px\) \{(.*?)\n\}", self.css, flags=re.S)
        self.assertIsNotNone(m)
        self.assertIn("overflow-x: auto", m.group(1))
        self.assertRegex(m.group(1), r"\[id\] \{ scroll-margin-top: (9\d|1\d\d)px; \}")

    def test_every_section_link_has_a_target(self):
        for lang, path in PAGES.items():
            html = path.read_text(encoding="utf-8")
            ids = set(re.findall(r'\bid="([^"]+)"', html))
            for href in re.findall(r'href="#([^"]+)"', html):
                self.assertIn(href, ids, (lang, href))

    def test_scroll_spy_runs_with_reduced_motion(self):
        # Regression: the scroll-spy sat after `if (reduce) return;`, so it never ran with reduced motion.
        # It must also sit at the top level of the IIFE (4-space indent), not inside the per-screen forEach,
        # otherwise it is registered once per rotating screen and never on a page without one.
        spy = self.js.find("// ---- section bar: mark the section in view")
        self.assertNotEqual(spy, -1)
        self.assertEqual(self.js[spy - 6:spy], "\n\n    ", "the scroll-spy block must be top-level")
        top_bail = self.js.find("\n    if (reduce) return;\n")
        self.assertNotEqual(top_bail, -1)
        self.assertLess(spy, top_bail)

    def test_plain_pages_keep_anchors_off_the_top_edge(self):
        # Regression: privacy.html#ai-analysis landed flush with the top edge.
        self.assertRegex((ASSETS / "site.css").read_text(encoding="utf-8"), r"\[id\] \{ scroll-margin-top: \d+px; \}")


class DeveloperAvatarTests(unittest.TestCase):
    """The header avatar is the developer's logo image, not the initials (T-889 J)."""

    def test_every_page_header_uses_the_logo_as_a_decorative_image(self):
        # Regression: alt="Gianfilippo Cisternino" next to the visible name made screen readers
        # announce the link as "Gianfilippo Cisternino Gianfilippo Cisternino".
        pages = [p for d in ("", "it", "es", "fr", "de") for p in (DOCS / d).glob("*.html")
                 # the unlisted preview pages (noindex) are not part of the site and have no header
                 if 'content="noindex' not in p.read_text(encoding="utf-8")]
        self.assertGreaterEqual(len(pages), 21)
        for path in pages:
            html = path.read_text(encoding="utf-8")
            m = re.search(r'<a class="site-brand"[^>]*>(.*?)</a>', html, flags=re.S)
            self.assertIsNotNone(m, path.name)
            self.assertNotIn(">GC<", m.group(1), path.name)
            self.assertRegex(m.group(1), r'<img src="(\.\./)?assets/dev/developer-1x\.webp"[^>]*alt=""', path.name)
            self.assertIn("Gianfilippo Cisternino</span>", m.group(1), path.name)
            for src in re.findall(r'(?:src="|, )((?:\.\./)?assets/dev/[^" ]+)', m.group(1)):
                self.assertTrue((path.parent / src).exists(), (path.name, src))


class AssetCacheBustTests(unittest.TestCase):
    """Regression: prices.json was fetched without ?v=, so returning visitors could keep old prices."""

    def test_prices_json_carries_the_script_version(self):
        js = (ASSETS / "prices.js").read_text(encoding="utf-8")
        self.assertRegex(js, r"pricesUrl\.search\s*=\s*new URL\(script\.src\)\.search")
        self.assertIn("fetch(pricesUrl.href", js)
        self.assertNotIn("fetch(new URL('prices.json', script.src).href", js)

    def test_all_pages_share_one_asset_version(self):
        pages = [p for d in ("", "it", "es", "fr", "de") for p in (DOCS / d).glob("*.html")]
        versions = set()
        for path in pages:
            versions |= set(re.findall(r'assets/[\w.-]+\.(?:js|css)\?v=(\w+)', path.read_text(encoding="utf-8")))
        self.assertEqual(len(versions), 1, versions)


VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}


class TagBalanceParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.stack, self.errors = [], []

    def handle_starttag(self, tag, attrs):
        if tag not in VOID:
            self.stack.append((tag, self.getpos()[0]))

    def handle_startendtag(self, tag, attrs):
        pass

    def handle_endtag(self, tag):
        if tag in VOID:
            return
        if not self.stack or self.stack[-1][0] != tag:
            self.errors.append(f"line {self.getpos()[0]}: </{tag}> closes <{self.stack[-1][0] if self.stack else 'nothing'}>")
            return
        self.stack.pop()


class TagBalanceTests(unittest.TestCase):
    def test_every_page_has_balanced_tags(self):
        # Regression (T-889 N): docs/index.html closed the hero with two </header>.
        pages = [p for d in ("", "it", "es", "fr", "de") for p in (DOCS / d).glob("*.html")]
        self.assertGreaterEqual(len(pages), 21)
        for path in pages:
            t = TagBalanceParser()
            t.feed(path.read_text(encoding="utf-8"))
            t.close()
            self.assertEqual(t.errors, [], path.name)
            self.assertEqual([tag for tag, _ in t.stack], [], path.name)


def section_ids(path):
    return re.findall(r'<section\b[^>]*\bid="([^"]+)"', path.read_text(encoding="utf-8"))


def body_outside_reference(path):
    """Visible body text without scripts, the fact sheet, the FAQ and the footer (the parts meant as reference)."""
    body = body_without_scripts(path)
    body = re.sub(r'<section class="wide" id="glance">.*?</section>', "", body, flags=re.S)
    body = re.sub(r'<section id="faq">.*?</section>', "", body, flags=re.S)
    return re.sub(r"<footer\b.*?</footer>", "", body, flags=re.S)


class LeanPageTests(unittest.TestCase):
    """T-889 N: less content, no repetitions, the useful facts first."""

    ORDER = ["video", "what", "screens", "features", "goals", "ai-analysis", "privacy", "pricing", "glance", "faq", "about"]
    FACTS = {  # each fact at most twice in the visible body outside the fact sheet and the FAQ
        "pro price": r'data-price="pro"',
        "41 currencies": r"\b41 (?:currenc|valut)",
        "13 categories": r"\b13 (?:asset )?categor",
        "no bank": r"bank (?:login|credentials)|credenziali della banca",
        "device and iCloud": r"iCloud",
        "Yahoo Finance": r"Yahoo",
    }

    def test_sections_in_the_agreed_order(self):
        for lang, path in PAGES.items():
            self.assertEqual(section_ids(path), self.ORDER, lang)

    def test_removed_parts_stay_removed(self):
        css = (ASSETS / "landing.css").read_text(encoding="utf-8")
        js = (ASSETS / "landing.js").read_text(encoding="utf-8")
        for lang, path in PAGES.items():
            html = path.read_text(encoding="utf-8")
            for gone in ("stats-band", "data-count", 'id="get-started"', 'class="compare"', 'class="steps"'):
                self.assertNotIn(gone, html, (lang, gone))
        for gone in (".stats", ".stat-num", ".steps", ".compare"):
            self.assertNotIn(gone, css, gone)
        self.assertNotIn("countUp", js)
        self.assertNotIn("data-count", js)

    def test_each_fact_appears_at_most_twice(self):
        for lang, path in PAGES.items():
            body = body_outside_reference(path)
            text = re.sub(r"<[^>]+>", " ", body)
            for fact, pat in self.FACTS.items():
                n = len(re.findall(pat, body if "data-price" in pat else text, flags=re.I))
                self.assertGreaterEqual(n, 1, (lang, fact))
                self.assertLessEqual(n, 2, (lang, fact))

    def test_one_price_note_in_pricing(self):
        for lang, path in PAGES.items():
            m = re.search(r'<section class="pricing" id="pricing">(.*?)</section>', path.read_text(encoding="utf-8"), flags=re.S)
            self.assertEqual(m.group(1).count("data-price-note"), 1, lang)

    def test_ai_privacy_points_merged_and_legal_note_kept(self):
        for lang, path in PAGES.items():
            m = re.search(r'<section class="advisor" id="ai-analysis">(.*?)</section>', path.read_text(encoding="utf-8"), flags=re.S)
            sec = m.group(1)
            self.assertEqual(sec.count("<li>"), 3, lang)
            self.assertIn("Anthropic", sec, lang)
            self.assertIn('href="privacy.html#ai-analysis"', sec, lang)
            self.assertRegex(sec, r"Informational only, not financial advice|Solo a scopo informativo, non è una consulenza finanziaria", lang)

    def test_screens_caption_names_no_rotating_screen(self):
        # Regression: "History on Mac · Monthly overview on iPad · Portfolio on iPhone" went stale as the shots rotated
        # (and on an iPhone Duo there is no portrait iPhone at all).
        for lang, path in PAGES.items():
            cap = re.search(r'<p class="shot-captions">(.*?)</p>', path.read_text(encoding="utf-8")).group(1)
            for word in ("History", "Monthly", "Portfolio", "Storico", "Riepilogo", "Portafoglio", "·"):
                self.assertNotIn(word, cap, lang)

    def test_developer_block_uses_the_logo(self):
        # Regression: the About block still showed the "GC" initials after the header moved to the logo.
        for lang, path in PAGES.items():
            m = re.search(r'<div class="who">(.*?)</div></div>', path.read_text(encoding="utf-8"), flags=re.S)
            self.assertIsNotNone(m, lang)
            self.assertNotIn(">GC<", m.group(1), lang)
            self.assertRegex(m.group(1), r'<img src="(\.\./)?assets/dev/developer-\dx\.webp"[^>]*alt=""', lang)
            for src in re.findall(r'(?:src="|, |srcset=")((?:\.\./)?assets/dev/[^" ]+)', m.group(1)):
                self.assertTrue((path.parent / src).exists(), (lang, src))


class LayoutRegressionTests(unittest.TestCase):
    def setUp(self):
        self.css = (ASSETS / "landing.css").read_text(encoding="utf-8")

    def test_hero_h1_fits_two_lines_from_1100_to_1728(self):
        # Regression: at 1440 px the English h1 broke into 4 lines and the Italian first line into 2.
        # The longest line, IT "Tutto il tuo patrimonio netto,", measures 11.95 em in SF Pro Display
        # with the h1 letter-spacing (Playwright, T-889 N). It must fit the text column.
        fs = re.search(r"\.hero h1 \{ font-size: clamp\((\d+)px, ([\d.]+)vw, (\d+)px\)", self.css)
        cols = re.search(r"\.hero \{[^}]*grid-template-columns: ([\d.]+)fr ([\d.]+)fr; gap: (\d+)px", self.css)
        wrap = int(re.search(r"--wrap: (\d+)px", (ASSETS / "site.css").read_text(encoding="utf-8")).group(1))
        lo, vw, hi = int(fs.group(1)), float(fs.group(2)), int(fs.group(3))
        a, b, gap = float(cols.group(1)), float(cols.group(2)), int(cols.group(3))
        for width in range(1100, 1729, 4):
            font = min(max(lo, vw * width / 100), hi)
            content = min(width, wrap) - 80 - gap  # 40 px side padding from 1100 px up
            column = content * a / (a + b)
            self.assertLessEqual(11.95 * font, column - 8, width)

    def test_goal_and_ai_shots_are_capped_on_one_column(self):
        # Regression: between 560 and 900 px the two screenshots took the full width, taller than an iPad screen.
        m = re.search(r"@media \(max-width: 900px\) \{\n    \.advisor-grid[^\n]*\n(.*?)\n\}", self.css, flags=re.S)
        self.assertIsNotNone(m)
        rule = re.search(r"\.advisor-shots \{([^}]*)\}", m.group(1)).group(1)
        self.assertRegex(rule, r"max-width: (4\d\d|5[0-4]\d)px")
        self.assertIn("margin: 0 auto", rule)


def media_block(css, query):
    """Body of the first top-level `@media <query> {` block (rules indented, closing brace at column 0)."""
    m = re.search(r"@media " + re.escape(query) + r" \{\n(.*?)\n\}", css, flags=re.S)
    return m.group(1) if m else None


class NarrowBarTests(unittest.TestCase):
    """iPhone/iPad section bar (T-889 P): one 52 px row while scrolling down, the link row back on a
    scroll up and at the top; never hidden without JS; links reachable by keyboard."""

    def setUp(self):
        self.css = (ASSETS / "landing.css").read_text(encoding="utf-8")
        self.js = (ASSETS / "landing.js").read_text(encoding="utf-8")
        self.narrow = media_block(self.css, "(max-width: 980px)")
        self.assertIsNotNone(self.narrow)

    def test_bar_is_one_row_in_the_page_flow(self):
        # Regression: under 980 px the bar wrapped onto two rows and took 91 of 844 px for the whole page.
        self.assertNotIn("flex-wrap: wrap", self.narrow)
        self.assertIn("height: 52px", re.search(r"\.product-nav \.inner \{[^}]*\}", self.css).group(0))
        ul = re.search(r"\.product-nav ul \{([^}]*)\}", self.narrow).group(1)
        self.assertIn("position: absolute", ul, "the link row must hang under the bar, outside the flow")
        self.assertIn("top: 100%", ul)

    def test_compact_state_hides_the_links_only_until_focus(self):
        rule = re.search(r"\.product-nav\.is-compact(:not\(:focus-within\)) ul \{([^}]*)\}", self.narrow)
        self.assertIsNotNone(rule, "the compact rule must give way to a focused link")
        self.assertIn("pointer-events: none", rule.group(2))
        for gone in ("display: none", "visibility: hidden"):
            self.assertNotIn(gone, rule.group(2), "hidden links must stay focusable")
        # only landing.js adds the class: without JS the link row is always there
        for path in list(DOCS.glob("*.html")) + list((DOCS / "it").glob("*.html")):
            self.assertNotIn("is-compact", path.read_text(encoding="utf-8"), path.name)
        self.assertIn("classList.toggle('is-compact'", self.js)

    def test_link_tap_area_is_at_least_32px(self):
        a = re.search(r"\.product-nav ul a \{([^}]*)\}", self.narrow).group(1)
        self.assertGreaterEqual(int(re.search(r"min-height: (\d+)px", a).group(1)), 32)
        row = int(re.search(r"--nav-row: (\d+)px", self.narrow).group(1))
        self.assertGreaterEqual(row, 36)

    def test_anchors_clear_the_bar_with_and_without_js(self):
        row = int(re.search(r"--nav-row: (\d+)px", self.narrow).group(1))
        nojs = int(re.search(r"\n    \[id\] \{ scroll-margin-top: (\d+)px; \}", self.narrow).group(1))
        withjs = int(re.search(r"\.js \[id\] \{ scroll-margin-top: (\d+)px; \}", self.narrow).group(1))
        self.assertGreaterEqual(nojs, 52 + row + 8, "without JS both rows are always shown")
        self.assertGreaterEqual(withjs, 52 + 8)
        self.assertLess(withjs, 52 + row, "with JS a jump lands below the one-row bar, not a gap below two rows")
        self.assertIn("setCompact(true);\n            jumping = true;", self.js, "an in-page jump hides the link row first")

    def test_jump_ignores_new_tab_and_cancelled_clicks(self):
        # Regression: a Cmd/Ctrl/Shift-click on a section link (opens a new tab, this page stays put)
        # still hid the link row, even at the top of the page where nothing brings it back until a scroll.
        handler = self.js[self.js.find("document.addEventListener('click'"):]
        guard = re.search(r"if \(([^\n]*)\) return;", handler).group(1)
        for cond in ("e.defaultPrevented", "e.button", "e.metaKey", "e.ctrlKey", "e.shiftKey", "e.altKey"):
            self.assertIn(cond, guard)
        self.assertLess(handler.find(guard), handler.find("setCompact(true)"))

    def test_clicked_link_does_not_pin_the_row_open(self):
        # Regression: Chrome focuses a tapped/clicked link, so `.is-compact:not(:focus-within)` never matched
        # after a jump and the link row stayed open while scrolling down; keyboard focus (detail 0) is kept.
        handler = self.js[self.js.find("document.addEventListener('click'"):]
        self.assertIn("if (e.detail && navList.contains(a)) a.blur();", handler)
        self.assertLess(handler.find("a.blur()"), handler.find("setCompact(true)"))

    def test_hero_starts_below_the_link_row(self):
        self.assertRegex(self.css, r"@media \(max-width: 980px\) \{ \.hero \{ padding-top: calc\(var\(--hero-top, \d+px\) \+ 40px\); \} \}")
        self.assertIn("--nav-row: 40px", self.narrow)

    def test_bar_runs_with_reduced_motion_without_animation(self):
        bar = self.js.find("// ---- section bar on narrow screens")
        self.assertNotEqual(bar, -1)
        self.assertLess(bar, self.js.find("\n    if (reduce) return;\n"))
        self.assertRegex(self.css, r"@media \(max-width: 980px\) and \(prefers-reduced-motion: reduce\) \{\n    \.product-nav::before, \.product-nav ul \{ transition: none; \}")


class IphoneLengthTests(unittest.TestCase):
    """iPhone page length (T-889 P): 17,295 px before N, 14,689 after N, 12,149 now (Playwright, 390 px)."""

    def setUp(self):
        self.css = (ASSETS / "landing.css").read_text(encoding="utf-8")
        self.phone = media_block(self.css, "(max-width: 600px)")
        self.assertIsNotNone(self.phone)

    def test_cards_become_compact_rows(self):
        self.assertIn(".differentiators, .features, .privacy-grid { gap: 0;", self.phone)
        self.assertRegex(self.phone, r"\.differentiator \+ \.differentiator, \.feature \+ \.feature \{ border-top")
        self.assertRegex(self.phone, r"\.privacy-claim \+ \.privacy-claim \{ border-top")
        for sel in (r"\.differentiator p, \.feature p", r"\.privacy-claim p"):
            self.assertRegex(self.phone, sel + r" \{ font-size: 14px;")

    def test_tighter_section_spacing(self):
        self.assertLessEqual(int(re.search(r"section \{ padding-top: (\d+)px; \}", self.phone).group(1)), 56)
        self.assertLessEqual(int(re.search(r"\.section-lead \{ margin-bottom: (\d+)px; \}", self.phone).group(1)), 28)

    def test_hero_phone_shorter_than_a_screen(self):
        dw = int(re.search(r"\.hero-stage \.device-iphone \{ --dw: (\d+)px; \}", self.phone).group(1))
        self.assertLessEqual(dw * 2127 / 1050, 844 - 52 - 80)


class AboutBlockTests(unittest.TestCase):
    def test_developer_eyebrow_keeps_the_accent_color(self):
        # Regression: `.built p` (0,1,1) beat `.eyebrow` (0,1,0), so "The developer" came out grey and 17 px body text.
        css = (ASSETS / "landing.css").read_text(encoding="utf-8")
        self.assertNotRegex(css, r"\.built p \{")
        self.assertIn(".built p:not(.eyebrow) {", css)
        for path in PAGES.values():
            self.assertRegex(path.read_text(encoding="utf-8"), r'<div class="built">\s*<div>\s*<p class="eyebrow">')


class TableViewProTests(unittest.TestCase):
    """T-903: the Pro table view is listed wherever Pro features are listed."""

    def _text(self, path):
        return path.read_text(encoding="utf-8")

    def test_home_pages_list_table_view_in_pro_surfaces(self):
        for lang, page in PAGES.items():
            text = self._text(page)
            needle = "Table view (Pro)" if lang == "en" else "Vista tabella (Pro)"
            self.assertIn(needle, text, page)  # featureList
            self.assertRegex(text, r"<li>(Table view|Vista tabella)[^<]*</li>")  # plans list
            # "Is Holdings free?" answer: visible copy and FAQPage JSON-LD must both carry it
            faq = "a table view of your history" if lang == "en" else "vista tabella dello storico"
            self.assertGreaterEqual(text.count(faq), 2, page)
            # Pro offer description and the feature card heading
            offer = "a table view of your monthly history" if lang == "en" else "vista tabella del tuo storico mensile"
            self.assertIn(offer, text, page)
            self.assertRegex(text, r"<h3>(Breakdowns, table view|Ripartizioni, vista tabella)[^<]*\(Pro\)</h3>")

    def test_llms_and_support_mention_table_view(self):
        for path, needle in (
            (DOCS / "llms.txt", "Table view (Pro)"),
            (DOCS / "it" / "llms.txt", "Vista tabella (Pro)"),
            (DOCS / "support.html", "table view"),
            (DOCS / "it" / "supporto.html", "vista tabella"),
            (DOCS / "how-to-track-net-worth-without-a-spreadsheet.html", "table view"),
            (DOCS / "it" / "come-monitorare-il-patrimonio-netto-senza-excel.html", "vista tabella"),
        ):
            self.assertIn(needle, self._text(path), path)


def page_texts(path):
    """Text runs and text attributes of a page, one entry per run."""
    s = re.sub(r"<(script|style|svg)\b.*?</\1>|<!--.*?-->", "", path.read_text(encoding="utf-8"), flags=re.S)
    runs = re.split(r"<[^>]+>", s)
    runs += re.findall(r'\b(?:alt|aria-label|title|data-chip|data-label-[a-z-]+)="([^"]*)"', s)
    runs += re.findall(r'<meta (?:name|property)="(?:description|keywords|(?:og|twitter):(?:title|description|image:alt))" content="([^"]*)"', s)
    return {" ".join(html.unescape(r).split()) for r in runs}


class TranslatedPageTests(unittest.TestCase):
    """The pages published in the five languages (T-941; the guides once out of gen.PENDING, T-942)."""

    # Names, plus words that are the same in the two languages.
    SAME = {"App Store", "Apps", "Deutsch", "English", "Español", "Français", "Italiano", "Gianfilippo Cisternino", "GitHub",
            "Holdings", "LLMs.txt", "Pro", "Yahoo Finance", "Anthropic, PBC", "iCloud.it.cisternino.Holdings",
            "gianfilippo.cisternino@gmail.com", "© 2026 Gianfilippo Cisternino", "iOS/iPadOS 18.6+ · macOS 15.6+",
            "iPhone (iOS 18.6+), iPad (iPadOS 18.6+), Mac (macOS 15.6+)",
            # The guides: product names, file names and the CSV columns the app reads.
            "Empower (Personal Capital)", "Monarch Money", "Kubera", "Web", "Holdings Pro", "holdings-import-example.csv", ".csv",
            "YYYY-MM-DD", "Quantity, Unit Price", "OMI", "Excel / Google Sheets", "Excel/Sheets", "App",
            "Holdings Pro.", "Mac:", "Punto: 1,234.56",
            # The policy: how to delete the data (T-1040).
            "Mac.", "iCloud.", "it.cisternino.Holdings"}
    SAME_IN = {"es": {"Gratis", "Gratis; Holdings Pro", "Manual"}, "fr": {"FAQ", "Guides", "Menu", "Questions", "Contact", "Diagnostics"},
               "de": {"FAQ", "Support", "Support & FAQ"}}

    def each(self):
        for page in gen.live():
            for lang in SITE_LANGS:
                yield page, lang, gen.out_path(lang, page)

    def test_every_page_declares_its_language_and_url(self):
        for page, lang, path in self.each():
            s = path.read_text(encoding="utf-8")
            self.assertIn(f'<html lang="{lang}">', s, path)
            self.assertEqual(parse(path).canonical, gen.url(lang, page), path)
            self.assertIn(f'<meta property="og:url" content="{gen.url(lang, page)}">', s, path)

    def test_hreflang_is_reciprocal(self):
        for page, lang, path in self.each():
            expected = {l: gen.url(l, page) for l in SITE_LANGS} | {"x-default": gen.url("en", page)}
            self.assertEqual(parse(path).alternates, expected, path)

    def test_language_menu_links_the_same_page_in_every_language(self):
        for page, lang, path in self.each():
            menu = re.search(r'<details class="site-lang">.*?</details>', path.read_text(encoding="utf-8"), re.S).group(0)
            links = dict(re.findall(r'<a href="([^"]*)" hreflang="([a-z]+)"', menu))
            targets = {l: (path.parent / h / ("index.html" if h.endswith("/") else "")).resolve() for h, l in links.items()}
            self.assertEqual(targets, {l: gen.out_path(l, page).resolve() for l in SITE_LANGS}, path)
            self.assertEqual(re.findall(r'hreflang="([a-z]+)"[^>]*aria-current', menu), [lang], path)

    def test_no_english_or_italian_text_is_left(self):
        for page in gen.live():
            others = page_texts(gen.out_path("en", page)) | page_texts(gen.out_path("it", page))
            for lang in gen.BUILT:
                left = {t for t in page_texts(gen.out_path(lang, page)) & others if re.search(r"[A-Za-z]{3}", t)}
                columns = set(gen.CSV_COLUMNS) if page == "guide-excel" else set()
                self.assertEqual(left - self.SAME - self.SAME_IN[lang] - columns, set(), f"{lang} {page}")

    def test_every_local_link_and_file_exists(self):
        pages = [p for d in ("", "it", "es", "fr", "de") for p in (DOCS / d).glob("*.html")]
        for path in pages:
            s = re.sub(r"<!--.*?-->", "", path.read_text(encoding="utf-8"), flags=re.S)
            refs = re.findall(r'(?<![\w-])(?:href|src|poster|data-src-land|data-src-reel)="([^"]*)"', s)
            for srcset in re.findall(r'srcset="([^"]*)"', s):
                refs += [c.split()[0] for c in srcset.split(",")]
            refs += re.findall(re.escape(BASE) + r"[^\s\"'<]*", s)
            for ref in set(refs):
                if ref.startswith(BASE):
                    target, base = "/" + ref[len(BASE):], DOCS
                elif re.match(r"[a-z]+:|//", ref):
                    continue
                else:
                    target, base = ref, path.parent
                name, _, anchor = target.partition("#")
                name = unquote(name.split("?")[0])
                file = (base / name.lstrip("/")).resolve() if name else path
                if file.is_dir():
                    file /= "index.html"
                self.assertTrue(file.is_file(), f"{path.relative_to(DOCS)}: {ref}")
                if anchor and file.suffix == ".html" and not ref.startswith(BASE):  # JSON-LD @id anchors are only names
                    self.assertRegex(file.read_text(encoding="utf-8"), rf'\bid="{re.escape(anchor)}"', f"{path.relative_to(DOCS)}: {ref}")

    def test_home_uses_screenshots_in_its_language(self):
        for lang in gen.BUILT:
            shots = set(re.findall(r"screenshots/([\w-]+)\.webp", gen.out_path(lang, "home").read_text(encoding="utf-8")))
            foreign = {n for n in shots if not n.endswith("-" + lang) and not gen.ENGLISH_ONLY_SHOTS.match(n)}
            self.assertEqual(foreign, set(), lang)
            self.assertGreaterEqual(len([n for n in shots if n.endswith("-" + lang)]), 10, lang)

    def test_static_and_jsonld_prices_are_those_of_the_storefront(self):
        table = json.loads((ASSETS / "prices.json").read_text(encoding="utf-8"))["countries"]
        for lang, cc in gen.STOREFRONT.items():
            for page in ("home", "support"):
                path = gen.out_path(lang, page)
                body = body_without_scripts(path)
                self.assertNotRegex(re.sub(r"<[^>]+>", " ", body), r"\$\d", path)
                found = re.findall(r'data-price="([a-z0-9]+)">([^<]+)<', body)
                self.assertTrue(found, path)
                for key, text in found:
                    if key != "free":
                        self.assertEqual(text, f"{table[cc]['p'][key]:.2f}".replace(".", ",") + "\u00a0€", (path, key))
            app = next(n for n in ld_nodes(parse(gen.out_path(lang, "home"))) if n.get("offers"))
            offers = {(float(o["price"]), o["priceCurrency"]) for o in app["offers"]}
            self.assertTrue({(table[cc]["p"][k], "EUR") for k in ("pro", "c1", "monthly")} <= offers, lang)

    def test_faq_jsonld_matches_the_visible_faq(self):
        for lang in gen.BUILT:
            p = parse(gen.out_path(lang, "home"))
            faq = next(n for n in ld_nodes(p) if n.get("@type") == "FAQPage")
            norm = lambda s: " ".join(s.split())
            self.assertEqual([(norm(q["name"]), norm(q["acceptedAnswer"]["text"])) for q in faq["mainEntity"]],
                             [(norm(q), norm(a)) for q, a in p.faq], lang)

    def test_site_and_author_have_one_url_in_every_language(self):
        # Regression: the es, fr and de pages gave the shared #website and #author entities their own url,
        # so one @id had several addresses. Italian already used the English ones.
        for lang in SITE_LANGS:
            nodes = {n.get("@id"): n for n in ld_nodes(parse(gen.out_path(lang, "home")))}
            self.assertEqual(nodes[BASE + "#website"]["url"], BASE, lang)
            self.assertEqual(nodes[BASE + "#author"]["url"], BASE + "#about", lang)

    def test_face_id_answer_names_the_switch_as_the_app_does(self):
        # Regression: es and fr sent people to "Biometric lock", a label the app shows only without biometrics.
        # English said it too, until T-942.
        labels = {"en": "Lock with {}", "it": "Blocca con Face ID / Touch ID", "es": "Bloquear con {}", "fr": "Verrouiller avec {}", "de": "Mit {} sperren"}
        for lang, label in labels.items():
            s = gen.out_path(lang, "support").read_text(encoding="utf-8")
            for name in ("Face ID", "Touch ID"):
                self.assertIn(label.format(name), s, (lang, name))
            self.assertNotIn("Biometric lock.", s, lang)

    def test_closed_app_is_not_listed_among_the_current_ones(self):
        # Regression: an answer named Mint with the apps in use, while the comparison table says it was discontinued.
        for lang in SITE_LANGS:
            self.assertNotIn("Mint", gen.out_path(lang, "guide-spreadsheet").read_text(encoding="utf-8"), lang)
            self.assertEqual(gen.out_path(lang, "guide-mac").read_text(encoding="utf-8").count("Mint ("), 1, lang)

    def test_tables_can_shrink_on_a_phone(self):
        # Regression: long words made the comparison tables up to 508 px wide on a 390 px screen, cutting the last column.
        css = (DOCS / "assets" / "article.css").read_text(encoding="utf-8")
        phone = re.search(r"@media \(max-width: 600px\) \{\s*th, td \{([^}]*)\}", css)
        self.assertIsNotNone(phone)
        self.assertRegex(phone.group(1), r"(?<!-)hyphens: auto")
        self.assertRegex(phone.group(1), r"padding: 8px 6px !important")

    def test_csv_names_are_not_hyphenated_on_a_phone(self):
        # Regression: the rule above split "Cate-gory" and "Physical-Assets" in the table of the names to type.
        css = (DOCS / "assets" / "article.css").read_text(encoding="utf-8")
        self.assertRegex(css, r"th, td \{[^}]*\}\s*(?:/\*.*?\*/\s*)?#step-5 ~ table td \{ hyphens: manual; -webkit-hyphens: manual; \}")
        for lang in SITE_LANGS:
            s = gen.out_path(lang, "guide-excel").read_text(encoding="utf-8")
            self.assertLess(s.index('id="step-5"'), s.index("<table>"), lang)

    def test_guides_are_not_announced_as_english(self):
        # Until T-942 the es, fr and de links led to the English guides and said so. The video is still in English.
        for page, lang, path in self.each():
            if lang in gen.BUILT:
                for href, label in re.findall(r'<a href="([^"]*)"[^>]*>(.*?)</a>', path.read_text(encoding="utf-8"), re.S):
                    if "/video/" not in href:
                        self.assertNotRegex(label, r"\((?:en inglés|en anglais|auf Englisch)\)", path)

    def test_sitemap_lists_every_page_once_with_alternates(self):
        entries = re.findall(r"<url>.*?</url>", (DOCS / "sitemap.xml").read_text(encoding="utf-8"), re.S)
        for page, lang, path in self.each():
            mine = [e for e in entries if f"<loc>{gen.url(lang, page)}</loc>" in e]
            self.assertEqual(len(mine), 1, path)
            self.assertEqual(dict(re.findall(r'hreflang="([\w-]+)" href="([^"]+)"', mine[0])), parse(path).alternates, path)

    def test_third_party_sharing_point_names_the_data_sources(self):
        # Regression: the point said data goes to nobody but Firebase, Cloudflare and Anthropic,
        # while the section below lists Yahoo Finance, the fund issuers and the ECB.
        for lang in SITE_LANGS:
            s = gen.out_path(lang, "privacy").read_text(encoding="utf-8")
            point = next(li for li in re.findall(r"<li>.*?</li>", s, re.S) if "Cloudflare" in li and "Anthropic" in li and "Firebase" in li)
            self.assertEqual(re.findall(r'href="#([\w-]+)"', point), ["data-sources", "ai-analysis"], lang)


class DataDeletionTests(unittest.TestCase):
    """How to delete the data (T-1040): removing the app is not enough, on a Mac and in iCloud."""

    SECTION = re.compile(r'<h2 id="your-rights">.*?(?=<h2)', re.S)

    def rights(self, lang):
        s = gen.out_path(lang, "privacy").read_text(encoding="utf-8")
        return " ".join(html.unescape(self.SECTION.search(s).group(0)).split())

    def test_policy_says_that_removing_the_app_is_not_enough(self):
        # Regression: the policy said that removing the App and one iCloud panel were enough.
        said = {"en": "Removing the App is not enough", "it": "Rimuovere l'App non basta", "es": "Quitar la App no basta",
                "fr": "Supprimer l’App ne suffit pas", "de": "Die App zu entfernen reicht nicht"}
        for lang in SITE_LANGS:
            with self.subTest(lang):
                self.assertIn(said[lang], self.rights(lang))

    def test_policy_says_that_the_export_needs_holdings_pro(self):
        # Regression: "export a copy first" didn't say that without Pro the app opens the paywall instead.
        said = {"en": "CSV export is part of Holdings Pro", "it": "l'esportazione CSV fa parte di Holdings Pro",
                "es": "la exportación en CSV forma parte de Holdings Pro", "fr": "l’exportation CSV fait partie de Holdings Pro",
                "de": "der CSV-Export gehört zu Holdings Pro"}
        for lang in SITE_LANGS:
            with self.subTest(lang):
                self.assertIn(said[lang], self.rights(lang).split("<ol>")[0])

    def test_steps_name_the_mac_folders_and_the_icloud_panels(self):
        said = {"en": ("Go › Library", "Manage Account Storage", "System Settings"),
                "it": ("Vai › Libreria", "Gestisci spazio account", "Impostazioni di Sistema"),
                "es": ("Ir › Biblioteca", "Gestionar Almacenamiento de la Cuenta", "Ajustes del Sistema"),
                "fr": ("Aller › Bibliothèque", "Gérer l’espace de stockage du compte", "Réglages Système"),
                "de": ("„Gehe zu“ › „Library“", "Accountspeicher verwalten", "Systemeinstellungen")}
        for lang in SITE_LANGS:
            with self.subTest(lang):
                steps = re.findall(r"<li>(.*?)</li>", re.search(r"<ol>.*?</ol>", self.rights(lang)).group(0))
                self.assertEqual(len(steps), 4)
                library, storage, mac = said[lang]
                for words in (library, "<code>it.cisternino.Holdings</code>", "Containers"):
                    self.assertIn(words, steps[2])
                self.assertIn(storage, steps[3])
                self.assertIn(mac, steps[3])

    def test_support_answer_does_not_promise_that_everything_is_gone(self):
        # Regression: "This removes everything permanently" left out the files on the Mac and the purchase balance.
        old = r"removes everything permanently|cancelli tutto in modo definitivo|lo borra todo de forma permanente|supprimé définitivement|alles endgültig entfernt"
        library = {"en": "Library", "it": "Libreria", "es": "Biblioteca", "fr": "Bibliothèque", "de": "Library"}
        for lang in SITE_LANGS:
            with self.subTest(lang):
                s = html.unescape(gen.out_path(lang, "support").read_text(encoding="utf-8"))
                self.assertNotRegex(s, old)
                shown = re.search(r'<p>((?:(?!</p>).)*href="([^"]*)#your-rights"(?:(?!</p>).)*)</p>', s)
                self.assertEqual(shown.group(2), PRIVACY_PAGE[lang])
                self.assertIn(library[lang], shown.group(1))
                if lang == "it":  # the only support page that lists this question in its JSON-LD
                    self.assertIn('"text": "' + re.sub(r"<[^>]+>", "", shown.group(1)) + '"', s)

    def test_policy_names_what_stays_in_the_icloud_key_value_store(self):
        # Regression: "a few settings" left out the purchase identifier, which no step deletes.
        said = {"en": "random identifier of your AI analysis purchases",
                "it": "identificativo casuale dei tuoi acquisti",
                "es": "identificador aleatorio de tus compras",
                "fr": "identifiant aléatoire de vos achats",
                "de": "zufällige Kennung deiner KI-Analyse-Käufe"}
        for lang in SITE_LANGS:
            remains = re.search(r"</ol>\s*<p>(.*?)</p>", self.rights(lang)).group(1)
            with self.subTest(lang):
                self.assertIn(said[lang], remains)

    def test_policy_says_goals_stay_without_holdings_pro(self):
        # Regression: without Pro the app hides the goals, so step 1 can't delete them, and nothing said so.
        said = {"en": "goals created with Holdings Pro if you no longer have it", "it": "obiettivi creati con Holdings Pro, se non ce l'hai più",
                "es": "objetivos creados con Holdings Pro si ya no lo tienes", "fr": "objectifs créés avec Holdings Pro, si vous ne l’avez plus",
                "de": "Ziele, die du mit Holdings Pro angelegt hast, wenn du es nicht mehr hast"}
        for lang in SITE_LANGS:
            with self.subTest(lang):
                self.assertIn(said[lang], re.search(r"</ol>\s*<p>(.*?)</p>", self.rights(lang)).group(1))

    def test_support_answer_starts_with_what_only_the_app_can_delete(self):
        # Regression: goals and profile answers were missing: they stay in iCloud if the app is removed first.
        said = {"en": ("your goals", "AI analysis profile", "purchase balance", "Then delete Holdings from every device"),
                "it": ("tuoi obiettivi", "profilo per l'analisi con IA", "saldo dei tuoi acquisti", "elimina Holdings da ogni dispositivo"),
                "es": ("tus objetivos", "perfil del análisis IA", "saldo de tus compras", "elimina Holdings de todos tus dispositivos"),
                "fr": ("vos objectifs", "profil pour l’analyse IA", "solde de vos achats", "Supprimez ensuite Holdings de chaque appareil"),
                "de": ("deine Ziele", "Profil für die KI-Analyse", "Kaufguthaben", "Lösche danach Holdings von jedem Gerät")}
        for lang in SITE_LANGS:
            with self.subTest(lang):
                s = html.unescape(gen.out_path(lang, "support").read_text(encoding="utf-8"))
                shown = re.search(r'<p>((?:(?!</p>).)*href="[^"]*#your-rights"(?:(?!</p>).)*)</p>', s).group(1).lower()
                *before, removal = (words.lower() for words in said[lang])
                for words in before:
                    self.assertIn(words, shown[:shown.index(removal)])


class FirebaseWordingTests(unittest.TestCase):
    """The usage statistics are pseudonymous, as the app says, and "linked to you" on the App Store (T-1041)."""

    TERM = {"en": "seudonymous", "it": "seudonim", "es": "seudónim", "fr": "seudonym", "de": "seudonym"}
    ANONYMOUS = r"[Aa]n[oó]n[iy]m"

    def test_statistics_are_never_called_anonymous(self):
        # Regression: the site said "anonymous", the app "pseudonymous". The AI summary and the purchase codes are not checked.
        for lang in SITE_LANGS:
            s = html.unescape(gen.out_path(lang, "home").read_text(encoding="utf-8"))
            answers = re.findall(r'<p>([^<]*Firebase[^<]*)</p>|"text": "([^"]*Firebase[^"]*)"', s)
            card = re.search(r"<h3>([^<]*)</h3>\s*<p>([^<]*)</p>\s*</div>\s*</div>\s*</div>\s*</section>", s[s.index('id="privacy"'):])
            self.assertEqual(len(answers), 2, lang)
            for text in [a or b for a, b in answers] + [" ".join(card.groups())]:
                with self.subTest(f"{lang}: {text[:40]}"):
                    self.assertIn(self.TERM[lang], text)
                    self.assertNotRegex(text, self.ANONYMOUS)
        for path in LLMS:
            with self.subTest(str(path.relative_to(DOCS))):
                line = next(x for x in path.read_text(encoding="utf-8").splitlines() if "Firebase" in x)
                self.assertRegex(line, "[Pp]seudon[iy]m")
                self.assertNotRegex(line, self.ANONYMOUS)

    def test_policy_lists_what_firebase_receives(self):
        # Regression: IDFV, device model, category, currencies and purchases were missing, the area was "country-level",
        # and a goal sent "only its type" (the app also sends whether it has a deadline and its scope).
        said = {"en": ("only its category", "from which to which", "which product", "device model", "at most the city",
                       "whether it has a deadline", "what it is measured on"),
                "it": ("solo la categoria", "da quale a quale", "quale prodotto", "modello del dispositivo", "al massimo la città",
                       "se ha una scadenza", "su cosa si misura"),
                "es": ("solo su categoría", "de cuál a cuál", "qué producto", "modelo del dispositivo", "como máximo, la ciudad",
                       "si tiene fecha límite", "sobre qué se mide"),
                "fr": ("seulement sa catégorie", "de laquelle à laquelle", "quel produit", "modèle de l’appareil", "au plus précis, la ville",
                       "s’il a une échéance", "ce sur quoi il est mesuré"),
                "de": ("nur seine Kategorie", "von welcher zu welcher", "welches Produkt", "Gerätemodell", "höchstens die Stadt",
                       "ob es eine Frist hat", "woran es gemessen wird")}
        for lang in SITE_LANGS:
            s = html.unescape(gen.out_path(lang, "privacy").read_text(encoding="utf-8"))
            start = s.rindex("<h2>", 0, s.index("(IDFV)"))
            section = s[start:s.index("<h2>", start + 4)]
            for words in said[lang] + ("(IDFV)", "(IDFA)", self.TERM[lang]):
                with self.subTest(f"{lang}: {words}"):
                    self.assertIn(words, section)

    def test_policy_descriptions_call_the_statistics_pseudonymous(self):
        # The only thing they call anonymous is the summary of the AI analysis.
        for lang in SITE_LANGS:
            s = html.unescape(gen.out_path(lang, "privacy").read_text(encoding="utf-8"))
            shown = [x for x in re.findall(r'<meta (?:name|property)="[^"]*description" content="([^"]*)"', s) if "IDFA" in x]
            self.assertGreaterEqual(len(shown), 2, lang)
            for text in shown:
                with self.subTest(f"{lang}: {text[:40]}"):
                    self.assertIn(self.TERM[lang], text)
                    self.assertEqual(len(re.findall(self.ANONYMOUS, text)), 1)

    def test_rights_do_not_call_the_statistics_anonymous(self):
        for lang in SITE_LANGS:
            with self.subTest(lang):
                s = gen.out_path(lang, "privacy").read_text(encoding="utf-8")
                rights = html.unescape(DataDeletionTests.SECTION.search(s).group(0))
                self.assertIn(self.TERM[lang], rights)
                self.assertNotRegex(rights, self.ANONYMOUS)


@unittest.skipUnless(shutil.which("node"), "node not installed")
class AdCampaignLinkTests(unittest.TestCase):
    """T-1072: ?ct=<known code> turns the App Store links of a landing into Apple campaign links."""

    # Runs the real landing.js against the <a href> of a page; everything else of the page is absent.
    HARNESS = r"""
    const fs = require('fs'), vm = require('vm');
    const [file, search, hrefs] = process.argv.slice(1);
    const links = JSON.parse(hrefs).map((href) => ({ href, setAttribute(k, v) { this[k] = v; } }));
    const matches = (selector, href) => {
      const parts = [...selector.matchAll(/\[href([$^*]?)="([^"]*)"\]/g)];
      return parts.length > 0 && parts.every(([, op, v]) =>
        op === '^' ? href.startsWith(v) : op === '$' ? href.endsWith(v) : op === '*' ? href.includes(v) : href === v);
    };
    const sandbox = { location: { search }, navigator: { userAgent: '' }, screen: { width: 390, height: 844 },
      setTimeout() {}, document: { documentElement: { lang: 'en', classList: { add() {} } },
        querySelector: () => null, getElementById: () => null, addEventListener() {},
        querySelectorAll: (s) => s.startsWith('a[') ? links.filter((a) => matches(s, a.href)) : [] } };
    sandbox.window = sandbox; sandbox.matchMedia = () => ({ matches: true });
    vm.createContext(sandbox);
    vm.runInContext(fs.readFileSync(file, 'utf8'), sandbox);
    console.log(JSON.stringify(links.map((a) => a.href)));
    """

    CODES = ("igads-reel60", "igads-etf", "igads-calc")
    # every home page loads landing.js, the generated ones too
    HOMES = {**PAGES, **{lang: DOCS / lang / "index.html" for lang in ("es", "fr", "de")}}

    def hrefs(self, lang="en"):
        return [html.unescape(h) for h in re.findall(r'<a\b[^>]*?\shref="([^"]*)"', self.HOMES[lang].read_text(encoding="utf-8"))]

    def rewrite(self, search, hrefs):
        out = subprocess.run(["node", "-e", self.HARNESS, str(ASSETS / "landing.js"), search, json.dumps(hrefs)],
                             capture_output=True, text=True, check=True).stdout
        return json.loads(out)

    def campaign(self, code):
        return f"https://apps.apple.com/app/apple-store/id6771145916?pt=128648065&ct={code}&mt=8"

    def test_every_store_link_gets_the_code_and_the_other_links_stay(self):
        for lang in self.HOMES:
            before = self.hrefs(lang)
            store = [h for h in before if "apps.apple.com" in h]
            self.assertEqual(len(store), 3, lang)  # menu, hero, bottom
            for code in self.CODES:
                after = self.rewrite(f"?ct={code}", before)
                self.assertEqual(after, [self.campaign(code) if h in store else h for h in before], (lang, code))

    def test_extra_parameters_from_meta_do_not_matter(self):
        before = self.hrefs()
        for search in ("?ct=igads-etf&fbclid=x", "?fbclid=x&ct=igads-etf&utm_source=ig", "?utm_medium=paid&ct=igads-etf"):
            self.assertIn(self.campaign("igads-etf"), self.rewrite(search, before), search)

    def test_unknown_or_missing_code_changes_nothing(self):
        before = self.hrefs()
        for search in ("", "?fbclid=x", "?ct=", "?ct=other", "?ct=igads-reel60x", "?ct=xigads-reel60",
                       "?ct=igads-reel60%22", "?ct=IGADS-REEL60", "?act=igads-reel60", "?utm=ct=igads-reel60"):
            self.assertEqual(self.rewrite(search, before), before, search)

    def test_other_apps_and_hosts_are_left_alone(self):
        others = ["https://apps.apple.com/us/app/other/id123", "https://apps.apple.com/us/app/x/id16771145916",
                  "https://example.com/id6771145916", "#pricing"]
        self.assertEqual(self.rewrite("?ct=igads-calc", others), others)

    def test_campaign_code_stores_and_requests_nothing(self):
        js = (ASSETS / "landing.js").read_text(encoding="utf-8")
        for name in ("document.cookie", "localStorage", "sessionStorage", "fetch(", "XMLHttpRequest", "sendBeacon"):
            self.assertNotIn(name, js)


@unittest.skipUnless(shutil.which("node"), "node not installed")
class ClickIdTests(unittest.TestCase):
    """T-1072: advertising click identifiers (fbclid from the Instagram ads, …) never reach Google Analytics."""

    # Runs the real analytics.js; replaceState moves the fake address, and `events` keeps the order
    # of the address change and of the gtag.js load.
    HARNESS = r"""
    const fs = require('fs'), vm = require('vm');
    const [file, href, referrer, mode] = process.argv.slice(1);
    const events = [];
    const location = {};
    const move = (url) => { const u = new URL(url);
      Object.assign(location, { href: url, pathname: u.pathname, search: u.search, hash: u.hash }); };
    move(href);
    const el = () => ({ setAttribute() {}, addEventListener() {}, appendChild(c) { return c; } });
    const head = { appendChild(c) { if (c.src) events.push('load'); return c; } };
    const sandbox = { location, localStorage: { getItem: () => 'denied', setItem() {} },
      history: { state: null, replaceState(state, title, url) {
        if (mode === 'throws') throw new Error('SecurityError');
        events.push('replace'); move(url); } },
      document: { referrer, documentElement: { lang: 'en' }, readyState: 'complete', head, body: el(),
                  createElement: el, createTextNode: (text) => ({ text }) } };
    sandbox.window = sandbox; vm.createContext(sandbox);
    vm.runInContext(fs.readFileSync(file, 'utf8'), sandbox);
    const layer = sandbox.dataLayer.map((args) => Array.from(args));
    const config = layer.find((a) => a[0] === 'config')[2];
    console.log(JSON.stringify({ href: location.href, search: location.search, config, events,
                                 layer: JSON.stringify(layer) }));
    """

    PAGE = BASE

    def run_analytics(self, href, referrer="", mode=""):
        out = subprocess.run(["node", "-e", self.HARNESS, str(ASSETS / "analytics.js"), href, referrer, mode],
                             capture_output=True, text=True, check=True).stdout
        return json.loads(out)

    def assert_cleaned(self, query, expected):
        r = self.run_analytics(self.PAGE + query)
        self.assertEqual(r["config"]["page_location"], self.PAGE + expected, query)
        self.assertEqual(r["href"], self.PAGE + expected, query)
        # the address is cleaned before gtag.js exists: no history event, no second page view
        self.assertEqual(r["events"], ["replace", "load"], query)
        self.assertNotIn("clid", r["layer"], query)

    def test_click_id_alone_is_removed(self):
        self.assert_cleaned("?fbclid=IwAR0abc", "")

    def test_campaign_parameters_stay(self):
        self.assert_cleaned("?ct=igads-reel60&fbclid=x&utm_source=ig&utm_medium=paid%20social",
                            "?ct=igads-reel60&utm_source=ig&utm_medium=paid%20social")

    def test_anchor_stays(self):
        self.assert_cleaned("?fbclid=x#pricing", "#pricing")
        self.assert_cleaned("?ct=igads-etf&fbclid=x#pricing", "?ct=igads-etf#pricing")

    def test_every_click_id_is_removed(self):
        for name in ("fbclid", "gclid", "gbraid", "wbraid", "dclid", "msclkid", "ttclid", "twclid",
                     "li_fat_id", "yclid", "epik", "rdt_cid", "ScCid", "igshid", "igsh"):
            self.assert_cleaned(f"?{name}=x&ct=igads-calc", "?ct=igads-calc")

    def test_no_stray_question_mark_is_left(self):
        # Regression: a stray "&" next to the only click id left the address ending in "?".
        for query in ("?fbclid=x&", "?&fbclid=x", "?fbclid=x&&gclid=y"):
            self.assert_cleaned(query, "")

    def test_address_without_click_ids_is_left_alone(self):
        for query in ("", "?ct=igads-etf&utm_source=ig", "?myfbclid=1&igshx=2#a", "#pricing"):
            r = self.run_analytics(self.PAGE + query)
            self.assertEqual(r["config"]["page_location"], self.PAGE + query, query)
            self.assertEqual(r["events"], ["load"], query)
            self.assertNotIn("page_referrer", r["config"], query)

    def test_referrer_is_cleaned(self):
        r = self.run_analytics(self.PAGE, self.PAGE + "?fbclid=x&ct=igads-etf")
        self.assertEqual(r["config"]["page_referrer"], self.PAGE + "?ct=igads-etf")

    def test_analytics_still_starts_if_the_address_cannot_change(self):
        r = self.run_analytics(self.PAGE + "?fbclid=x", mode="throws")
        self.assertEqual(r["config"]["page_location"], self.PAGE)
        self.assertEqual(r["events"], ["load"])

    def test_the_cleaned_address_still_gives_the_campaign_links(self):
        # landing.js runs first today; this is the other order
        r = self.run_analytics(self.PAGE + "?fbclid=x&ct=igads-reel60#pricing")
        links = AdCampaignLinkTests()
        self.assertIn(links.campaign("igads-reel60"), links.rewrite(r["search"], links.hrefs()))


class ItalianScreenshotTests(unittest.TestCase):
    """The Italian page shows the app in Italian (T-889 O): no English device shot."""

    def test_italian_page_uses_italian_device_shots(self):
        import os
        import re
        root = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'docs')
        with open(os.path.join(root, 'it', 'index.html'), encoding='utf-8') as f:
            html = f.read()
        shots = re.findall(r'assets/screenshots/((?:iphone|mac|ipad-landscape)-\d[\w-]*\.webp)', html)
        self.assertGreaterEqual(len(shots), 32)
        for name in shots:
            self.assertRegex(name, r'-it(-dark)?\.webp$', name)
            self.assertTrue(os.path.exists(os.path.join(root, 'assets', 'screenshots', name)), name)


class NavHighlightTests(unittest.TestCase):
    """Only the section in view is highlighted in the section bar: no link is styled as always-on."""

    def test_no_permanently_highlighted_section_link(self):
        import os
        root = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'docs')
        for rel in ('index.html', os.path.join('it', 'index.html'), os.path.join('assets', 'landing.css')):
            with open(os.path.join(root, rel), encoding='utf-8') as f:
                self.assertNotIn('is-new', f.read(), rel)

    def test_developer_bio_has_no_sketch_wording(self):
        import os
        root = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'docs')
        for rel, word in (('index.html', 'sketch'), (os.path.join('it', 'index.html'), 'schizzo')):
            with open(os.path.join(root, rel), encoding='utf-8') as f:
                self.assertNotIn(word, f.read(), rel)


EXCEL_GUIDES = {
    "en": DOCS / "import-net-worth-from-excel.html",
    "it": DOCS / "it" / "importare-patrimonio-da-excel.html",
}
if "guide-excel" in gen.live():
    EXCEL_GUIDES |= {l: gen.out_path(l, "guide-excel") for l in gen.BUILT}
CSV_HEADER = "Asset Name,Category,Ticker,Currency,Date,Total Value,Quantity,Unit Price,Notes"
CATEGORIES = ["Cash", "Stocks", "Bonds", "Funds", "Commodities", "Crypto", "Pension", "RealEstate",
              "EquityStakes", "PhysicalAssets", "Vehicles", "Receivables", "Debts"]
GUIDE_PAGES = [DOCS / "index.html", DOCS / "it" / "index.html", DOCS / "support.html", DOCS / "it" / "supporto.html",
               DOCS / "privacy.html", DOCS / "it" / "privacy.html"] + ARTICLES


class ExcelGuideTests(unittest.TestCase):
    """T-891: the "import from Excel" guide, its prompt and the example CSV."""

    def prompt(self, lang):
        import html as htmllib
        t = EXCEL_GUIDES[lang].read_text(encoding="utf-8")
        m = re.search(r'<pre id="prompt-text"[^>]*>(.*?)</pre>', t, re.S)
        self.assertIsNotNone(m, lang)
        return htmllib.unescape(m.group(1))

    def test_prompt_has_exact_header_and_all_categories(self):
        for lang in EXCEL_GUIDES:
            text = self.prompt(lang)
            self.assertIn(CSV_HEADER, text, lang)
            for c in CATEGORIES:
                self.assertRegex(text, r"(?m)^\s*%s\b" % c, f"{lang}: {c}")

    def test_prompt_has_the_placeholder_the_text_refers_to(self):
        self.assertIn("[PASTE YOUR SPREADSHEET HERE]", self.prompt("en"))
        self.assertIn("[INCOLLA QUI IL TUO FOGLIO]", self.prompt("it"))

    def test_samples_are_the_english_ones(self):
        # The generator does not check tickers and currency codes: a translator could change them unnoticed.
        for sample in (r"\b(?:AAPL|ENI\.MI|VWCE\.DE|BTC-USD)", r"\b(?:EUR|USD|GBP|CHF)\b", r"-?\d[\d.,-]*\d", CSV_HEADER,
                       r"\b(?:" + "|".join(CATEGORIES) + r") \("):
            english = re.findall(sample, self.prompt("en"))
            self.assertTrue(english, sample)
            for lang in EXCEL_GUIDES:
                self.assertEqual(re.findall(sample, self.prompt(lang)), english, (lang, sample))
        for lang, path in EXCEL_GUIDES.items():
            table = re.search(r"<table.*?</table>", path.read_text(encoding="utf-8"), re.S).group(0)
            for sample in ("AAPL, ENI.MI, BTC-USD", "EUR, USD, GBP", ", ".join(CATEGORIES)):
                self.assertIn(sample, table, lang)

    # The app's own labels (Localizable.xcstrings): settings.data.manage, settings.import.csv, settings.data.template.download,
    # settings.import.format.title, settings.import.format.dot, settings.import.preview.title, common.save, settings.import.excelGuide.
    APP_LABELS = {
        "en": ["Import / Export data", "Import CSV", "Download CSV template", "How are amounts written in this file?",
               "Dot: 1,234.56", "Import preview", "Save", "How to import from Excel"],
        "it": ["Importa / Esporta dati", "Importa CSV", "Scarica modello CSV", "Come sono scritti gli importi nel file?",
               "Punto: 1,234.56", "Anteprima importazione", "Salva", "Come importare da Excel"],
        "es": ["Importar / exportar datos", "Importar CSV", "Descargar plantilla CSV", "¿Cómo están escritos los importes en este archivo?",
               "Punto: 1,234.56", "Vista previa de la importación", "Guardar", "Cómo importar desde Excel"],
        "fr": ["Importer / Exporter", "Importer un CSV", "Télécharger le modèle CSV", "Comment les montants sont-ils écrits dans ce fichier ?",
               "Point : 1,234.56", "Aperçu de l’importation", "Enregistrer", "Importer depuis Excel"],
        "de": ["Daten importieren / exportieren", "CSV importieren", "CSV-Vorlage laden", "Wie sind die Beträge in dieser Datei geschrieben?",
               "Punkt: 1,234.56", "Importvorschau", "Sichern", "So importierst du aus Excel"],
    }

    def test_steps_name_the_controls_as_the_app_does(self):
        # Regression: the guide sent people to a "How import works" section that the app does not have.
        for lang, path in EXCEL_GUIDES.items():
            named = {html.unescape(e).replace("\u00a0", " ").replace("\u202f", " ")
                     for e in re.findall(r"<em>(.*?)</em>", path.read_text(encoding="utf-8"))}
            self.assertEqual(set(self.APP_LABELS[lang]) - named, set(), lang)
            self.assertLessEqual(len(named - set(self.APP_LABELS[lang])), 1, (lang, named))  # "Settings" in the Mac sidebar

    def test_the_line_to_replace_is_the_one_in_the_prompt(self):
        for lang, path in EXCEL_GUIDES.items():
            named = re.findall(r"<code>(\[[^<]*\])</code>", path.read_text(encoding="utf-8"))
            self.assertEqual(named, [self.prompt(lang).strip().splitlines()[-1]], lang)

    def test_copy_button_targets_the_prompt(self):
        for lang, path in EXCEL_GUIDES.items():
            t = path.read_text(encoding="utf-8")
            m = re.search(r'<button[^>]*data-copy="([^"]+)"', t)
            self.assertIsNotNone(m, lang)
            self.assertIn('id="%s"' % m.group(1), t, lang)
            self.assertIn("data-copied=", t, lang)
            self.assertIn("data-failed=", t, lang)
        js = (DOCS / "assets" / "site.js").read_text(encoding="utf-8")
        self.assertIn("button[data-copy]", js)
        css = (DOCS / "assets" / "article.css").read_text(encoding="utf-8")
        for sel in (".prompt-box", ".prompt-bar", ".copy-btn", ".privacy-note"):
            self.assertIn(sel, css)

    def test_example_csv_exists_with_the_right_header(self):
        csv = DOCS / "assets" / "holdings-import-example.csv"
        lines = csv.read_text(encoding="utf-8").splitlines()
        self.assertEqual(lines[0], CSV_HEADER)
        self.assertEqual(len(lines) - 1, 16)
        for lang, path in EXCEL_GUIDES.items():
            self.assertIn("holdings-import-example.csv", path.read_text(encoding="utf-8"), lang)

    def test_example_csv_matches_the_app_test_fixture(self):
        # The app's CSVExcelGuideTests import this exact text without warnings; skipped when the app checkout is absent.
        swift = DOCS.parent.parent / "macos-holdings-t891" / "Holdings" / "HoldingsTests" / "CSVExcelGuideTests.swift"
        if not swift.exists():
            self.skipTest("app checkout not next to the site checkout")
        m = re.search(r'exampleCSV = """\n(.*?)\n\s*"""', swift.read_text(encoding="utf-8"), re.S)
        self.assertIsNotNone(m)
        fixture = "\n".join(l.strip() for l in m.group(1).splitlines())
        self.assertEqual((DOCS / "assets" / "holdings-import-example.csv").read_text(encoding="utf-8").strip(), fixture)

    def test_guides_are_in_sitemap_with_reciprocal_hreflang(self):
        s = (DOCS / "sitemap.xml").read_text(encoding="utf-8")
        en, it = BASE + "import-net-worth-from-excel.html", BASE + "it/importare-patrimonio-da-excel.html"
        for loc in (en, it):
            m = re.search(r"<url>\s*<loc>%s</loc>(.*?)</url>" % re.escape(loc), s, re.S)
            self.assertIsNotNone(m, loc)
            self.assertIn('hreflang="en" href="%s"' % en, m.group(1))
            self.assertIn('hreflang="it" href="%s"' % it, m.group(1))
            self.assertIn('hreflang="x-default" href="%s"' % en, m.group(1))

    def test_guides_declare_matching_alternates_and_canonical(self):
        for lang, path in EXCEL_GUIDES.items():
            p = parse(path)
            url = gen.url(lang, "guide-excel")
            self.assertEqual(p.canonical, url)
            self.assertEqual(p.alternates.get(lang), url)
            self.assertEqual(set(p.alternates), set(EXCEL_GUIDES) | {"x-default"})
            self.assertEqual(p.h1, 1)
            types = {n.get("@type") for n in ld_nodes(p)}
            self.assertTrue({"HowTo", "Article"} <= types, (lang, types))

    def test_every_page_footer_or_guides_list_links_the_guide(self):
        for path in GUIDE_PAGES:
            t = path.read_text(encoding="utf-8")
            target = "importare-patrimonio-da-excel.html" if "/it/" in str(path) else "import-net-worth-from-excel.html"
            if path.name in ("index.html",):
                self.assertIn('href="%s"' % target, t, str(path))
                continue
            if path in EXCEL_GUIDES.values():
                continue
            footer = t[t.rindex("<footer>"):]
            self.assertIn('href="%s"' % target, footer, str(path))

    def test_support_faq_and_llms_link_the_guide(self):
        for path, target in ((DOCS / "support.html", "import-net-worth-from-excel.html"),
                             (DOCS / "it" / "supporto.html", "importare-patrimonio-da-excel.html")):
            t = path.read_text(encoding="utf-8")
            self.assertEqual(t.count('href="%s"' % target), 2, path.name)  # FAQ answer + footer
            p = parse(path)
            ld = [n for n in ld_nodes(p) if n.get("@type") == "FAQPage"]
            question = "Can I import a spreadsheet" if path.name == "support.html" else "Posso importare un foglio"
            self.assertTrue(any(question in json.dumps(n) for n in ld), path.name)
        self.assertIn(BASE + "import-net-worth-from-excel.html", (DOCS / "llms.txt").read_text(encoding="utf-8"))
        self.assertIn(BASE + "it/importare-patrimonio-da-excel.html", (DOCS / "it" / "llms.txt").read_text(encoding="utf-8"))

    def test_guides_do_not_claim_warnings_come_first(self):
        # In the app's import preview the warnings sit under the summary (ImportPreviewSheet).
        for lang, path in EXCEL_GUIDES.items():
            t = visible_text(path)
            self.assertNotRegex(t, r"(?i)warnings come first|avvisi vengono per primi")


class PromoVideoTests(unittest.TestCase):
    """T-919: promo video on the home pages: right file per device, never both downloaded, valid VideoObject."""

    VIDEO = DOCS / "assets" / "video"
    FILES = {"land": ("holdings-promo.mp4", 1920, 1080), "reel": ("holdings-promo-reel.mp4", 1080, 1920)}

    def test_both_files_and_posters_exist_and_are_web_sized(self):
        for kind, (name, _, _) in self.FILES.items():
            f = self.VIDEO / name
            self.assertTrue(f.is_file(), name)
            self.assertLess(f.stat().st_size, 6_000_000, name)
            head = f.read_bytes()[:200_000]
            self.assertTrue(0 <= head.find(b"moov") < 200_000, f"{name}: not faststart")  # moov up front
            if head.find(b"mdat") >= 0:
                self.assertLess(head.find(b"moov"), head.find(b"mdat"), f"{name}: moov after mdat")
        for name in ("holdings-promo-poster.jpg", "holdings-promo-reel-poster.jpg"):
            f = self.VIDEO / name
            self.assertTrue(f.is_file(), name)
            self.assertLess(f.stat().st_size, 120_000, name)

    @unittest.skipUnless(shutil.which("ffprobe"), "ffprobe not installed")
    def test_files_are_h264_aac_at_the_agreed_sizes(self):
        for kind, (name, w, h) in self.FILES.items():
            out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name,width,height,pix_fmt",
                                  "-of", "json", str(self.VIDEO / name)], capture_output=True, text=True, check=True).stdout
            streams = json.loads(out)["streams"]
            v = next(x for x in streams if x["codec_name"] == "h264")
            self.assertEqual((v["width"], v["height"], v["pix_fmt"]), (w, h, "yuv420p"), name)
            self.assertIn("aac", [x["codec_name"] for x in streams], f"{name}: audio dropped")

    def test_pages_reference_both_files_but_never_load_one_statically(self):
        for lang, path in PAGES.items():
            html = path.read_text(encoding="utf-8")
            pre = "" if lang == "en" else "../"
            m = re.search(r'<div class="promo-frame"[^>]*>', html)
            self.assertTrue(m, lang)
            tag = m.group(0)
            self.assertIn(f'data-src-land="{pre}assets/video/holdings-promo.mp4"', tag)
            self.assertIn(f'data-src-reel="{pre}assets/video/holdings-promo-reel.mp4"', tag)
            self.assertIn('data-mq="(orientation: portrait) and (max-width: 900px)"', tag)
            for attr in ("data-label-play", "data-label-pause", "data-label-sound-on", "data-label-sound-off", "data-label-video"):
                self.assertRegex(tag, attr + r'="[^"]+"', f"{lang} {attr}")
            # no static <video>, <source src=mp4> or preload: the only mp4 URLs are data attributes and the noscript links
            self.assertNotRegex(html, r"<video\b", lang)
            self.assertNotRegex(html, r"<source[^>]+\.mp4", lang)
            self.assertIn(f'<script src="{pre}assets/promo.js?v=', html, lang)
            self.assertIn("promo-poster", html)
            self.assertRegex(html, r"<noscript><p class=\"promo-nojs\"><a href=\"[^\"]+holdings-promo\.mp4", lang)
            for name in ("holdings-promo.mp4", "holdings-promo-reel.mp4", "holdings-promo-poster.jpg", "holdings-promo-reel-poster.jpg"):
                self.assertTrue((self.VIDEO / name).is_file())
        en = re.search(r'data-label-play="([^"]+)"', PAGES["en"].read_text(encoding="utf-8")).group(1)
        it = re.search(r'data-label-play="([^"]+)"', PAGES["it"].read_text(encoding="utf-8")).group(1)
        self.assertNotEqual(en, it)

    def test_poster_picture_follows_the_same_query_as_the_script(self):
        css = (DOCS / "assets" / "landing.css").read_text(encoding="utf-8")
        js = (DOCS / "assets" / "promo.js").read_text(encoding="utf-8")
        q = "(orientation: portrait) and (max-width: 900px)"
        self.assertIn(q, js)
        for lang, path in PAGES.items():
            html = path.read_text(encoding="utf-8")
            self.assertIn(f'<source media="{q}" srcset=', html, lang)
        self.assertIn("@media " + q, css)
        self.assertRegex(css, r"\.promo-frame \{[^}]*aspect-ratio: 16 / 9")   # box reserved before anything loads
        self.assertRegex(css, r"\.promo-frame \{[^}]*aspect-ratio: 9 / 16")

    def test_videoobject_is_valid_and_matches_the_files(self):
        for lang, path in PAGES.items():
            p = parse(path)
            nodes = [n for n in ld_nodes(p) if n.get("@type") == "VideoObject"]
            self.assertEqual(len(nodes), 1, lang)
            v = nodes[0]
            for key in ("name", "description", "thumbnailUrl", "contentUrl", "uploadDate", "duration"):
                self.assertTrue(v.get(key), f"{lang} {key}")
            self.assertEqual(v["uploadDate"], "2026-12-19")
            self.assertEqual(v["duration"], "PT36S")
            self.assertEqual(v["contentUrl"], BASE + "assets/video/holdings-promo.mp4")
            for url in v["thumbnailUrl"] if isinstance(v["thumbnailUrl"], list) else [v["thumbnailUrl"]]:
                self.assertTrue(url.startswith(BASE + "assets/video/"))
                self.assertTrue((DOCS / url[len(BASE):]).is_file(), url)
            self.assertTrue((DOCS / v["contentUrl"][len(BASE):]).is_file())

    def test_script_never_autoplays_with_reduced_motion_and_keeps_an_audio_toggle(self):
        js = (DOCS / "assets" / "promo.js").read_text(encoding="utf-8")
        self.assertIn("prefers-reduced-motion: reduce", js)
        self.assertRegex(js, r"autoplay = !reduce && !saveData && 'IntersectionObserver' in window")
        self.assertIn("video.muted = true", js)
        self.assertIn("playsinline", js)
        self.assertIn("labelSoundOn", js)

    HARNESS = r"""
    const fs = require('fs'), vm = require('vm');
    const cfg = JSON.parse(process.argv[2]);
    const log = [];
    function el(tag) {
      const e = { tag, children: [], attrs: {}, listeners: {}, classes: new Set(), paused: true, muted: false, duration: 36, currentTime: 0,
        dataset: {}, set src(v) { log.push(['src', v]); this._src = v; }, get src() { return this._src; },
        appendChild(c) { this.children.push(c); }, setAttribute(k, v) { this.attrs[k] = v; }, removeAttribute(k) { delete this.attrs[k]; },
        getAttribute(k) { return this.attrs[k]; },
        addEventListener(t, f) { (this.listeners[t] = this.listeners[t] || []).push(f); },
        removeEventListener(t, f) { this.listeners[t] = (this.listeners[t] || []).filter(x => x !== f); },
        fire(t) { (this.listeners[t] || []).slice().forEach(f => f()); },
        play() { this.paused = false; log.push(['play', this._src]); this.fire('playing'); return Promise.resolve(); },
        pause() { this.paused = true; log.push(['pause']); this.fire('pause'); },
        classList: { add: (...c) => c.forEach(x => e.classes.add(x)), remove: (...c) => c.forEach(x => e.classes.delete(x)) } };
      return e;
    }
    const frame = el('div');
    frame.dataset = { mq: '(orientation: portrait) and (max-width: 900px)', srcLand: 'land.mp4', srcReel: 'reel.mp4',
      labelPlay: 'Play', labelPause: 'Pause', labelSoundOn: 'Sound on', labelSoundOff: 'Sound off', labelVideo: 'Promo' };
    const mqs = {};
    function matchMedia(q) {
      if (/reduced-motion/.test(q)) return { matches: cfg.reduce };
      return (mqs[q] = mqs[q] || { matches: cfg.portrait, listeners: [], addEventListener(t, f) { this.listeners.push(f); } });
    }
    let io = null;
    function IntersectionObserver(cb) { io = cb; this.observe = () => {}; }
    const created = [];
    const document = { querySelector: (q) => q === '[data-promo]' ? frame : { alt: 'poster' },
      createElement: (t) => { const e = el(t); created.push(e); return e; } };
    const sandbox = { document, window: null, navigator: {}, matchMedia, IntersectionObserver };
    sandbox.window = sandbox; vm.createContext(sandbox);
    vm.runInContext(fs.readFileSync(process.argv[1], 'utf8'), sandbox);
    const video = created.find(e => e.tag === 'video');
    const out = { pick: [sandbox.HoldingsPromo.pickVariant(true), sandbox.HoldingsPromo.pickVariant(false)] };
    out.initialLog = log.slice();                       // nothing may be requested before the frame is in view
    out.muted = video.muted; out.loop = video.loop; out.inline = video.attrs.playsinline === '';
    if (cfg.scenario === 'view' && io) { io([{ isIntersecting: true }]); }
    out.afterView = log.slice();
    if (cfg.scenario === 'view' && cfg.rotate) {
      video.currentTime = 9;
      const q = mqs['(orientation: portrait) and (max-width: 900px)'];
      q.matches = !q.matches; q.listeners.forEach(f => f());
    }
    if (cfg.scenario === 'error' && io) {
      io([{ isIntersecting: true }]);
      video.paused = true; video.fire('error');                  // file failed to load (network drop)
      video.fire('click');                                       // the visitor taps play again
    }
    out.final = log.slice(); out.hasIO = !!io;
    console.log(JSON.stringify(out));
    """

    def run_harness(self, **cfg):
        out = subprocess.run(["node", "-e", self.HARNESS, str(DOCS / "assets" / "promo.js"), json.dumps(cfg)],
                             capture_output=True, text=True, check=True).stdout
        return json.loads(out)

    def test_variant_selection_in_node(self):
        r = self.run_harness(portrait=False, reduce=False, scenario="none")
        self.assertEqual(r["pick"], ["reel", "land"])

    def test_desktop_loads_only_the_landscape_file_and_phone_only_the_reel(self):
        d = self.run_harness(portrait=False, reduce=False, scenario="view")
        self.assertEqual(d["initialLog"], [])                       # lazy: no source before the frame is in view
        self.assertEqual([x for x in d["afterView"] if x[0] == "src"], [["src", "land.mp4"]])
        p = self.run_harness(portrait=True, reduce=False, scenario="view")
        self.assertEqual([x for x in p["afterView"] if x[0] == "src"], [["src", "reel.mp4"]])
        for r in (d, p):
            self.assertTrue(r["muted"] and r["loop"] and r["inline"])

    def test_rotation_swaps_the_source_without_loading_both_at_once(self):
        r = self.run_harness(portrait=False, reduce=False, scenario="view", rotate=True)
        srcs = [x[1] for x in r["final"] if x[0] == "src"]
        self.assertEqual(srcs, ["land.mp4", "reel.mp4"])
        self.assertEqual(r["final"][-1], ["play", "reel.mp4"])      # keeps playing on the new file

    def test_rotating_before_the_first_start_requests_nothing(self):
        # poster-only until the frame is in view: a query change must not download either file
        r = self.run_harness(portrait=False, reduce=False, scenario="none", rotate=True)
        self.assertEqual(r["final"], [])

    def test_a_failed_load_is_retried_on_the_next_play(self):
        # regression: after an 'error' the source stayed marked as loaded, so play never requested the file again
        r = self.run_harness(portrait=False, reduce=False, scenario="error")
        self.assertEqual([x[1] for x in r["final"] if x[0] == "src"], ["land.mp4", "land.mp4"])

    def test_play_rejection_from_our_own_pause_keeps_the_controls(self):
        # regression: AbortError (pause() while loading) used to hide the controls as if autoplay had been blocked
        js = (DOCS / "assets" / "promo.js").read_text(encoding="utf-8")
        self.assertRegex(js, r"e\.name === 'AbortError'\) return")

    def test_reduced_motion_never_autoplays(self):
        r = self.run_harness(portrait=False, reduce=True, scenario="view")
        self.assertFalse(r["hasIO"])                                # no observer, so nothing can start by itself
        self.assertEqual(r["final"], [])


SITE_LANGS = ["en", "it", "es", "fr", "de"]
PRIVACY_PAGE = {"en": "privacy.html", "it": "privacy.html", "es": "privacidad.html",
                "fr": "confidentialite.html", "de": "datenschutz.html"}


@unittest.skipUnless(shutil.which("node"), "node not installed")
class CookieBannerTests(unittest.TestCase):
    """The banner speaks the page's language and links to the privacy page next to that page."""

    HARNESS = r"""
    const fs = require('fs'), vm = require('vm');
    const [file, lang, path] = process.argv.slice(1);
    const made = [];
    const el = () => { const n = { children: [], setAttribute(k, v) { this[k] = v; }, addEventListener() {},
                                   appendChild(c) { this.children.push(c); return c; } }; made.push(n); return n; };
    const sandbox = { location: { pathname: path, href: 'https://example.com' + path }, localStorage: { getItem: () => null, setItem() {} },
      document: { documentElement: { lang }, readyState: 'complete', head: el(), body: el(),
                  createElement: (tag) => Object.assign(el(), { tag }), createTextNode: (text) => ({ text }) } };
    sandbox.window = sandbox; vm.createContext(sandbox);
    vm.runInContext(fs.readFileSync(file, 'utf8'), sandbox);
    const link = made.find((n) => n.tag === 'a');
    console.log(JSON.stringify([link.href, link.textContent, made.find((n) => n.role === 'dialog')['aria-label']]));
    """

    def banner(self, lang, path):
        out = subprocess.run(["node", "-e", self.HARNESS, str(ASSETS / "analytics.js"), lang, path],
                             capture_output=True, text=True, check=True).stdout
        return json.loads(out)

    def test_italian_pages_link_to_the_italian_privacy_page(self):
        # Regression: under /it/ the banner linked to ../privacy.html, the English policy.
        self.assertEqual(self.banner("it", "/macos-holdings-app/it/supporto.html")[0], "privacy.html")

    def test_every_language_has_its_own_banner(self):
        labels = set()
        for lang in SITE_LANGS:
            href, _, label = self.banner(lang, f"/macos-holdings-app/{lang}/")
            self.assertEqual(href, PRIVACY_PAGE[lang], lang)
            labels.add(label)
        self.assertEqual(len(labels), len(SITE_LANGS))


class NewLanguageAssetTests(unittest.TestCase):
    """es, fr, de: scripts, language menu style and screenshots (T-941)."""

    def test_scripts_know_every_language(self):
        prices = (ASSETS / "prices.js").read_text(encoding="utf-8")
        site = (ASSETS / "site.js").read_text(encoding="utf-8")
        landing = (ASSETS / "landing.js").read_text(encoding="utf-8")
        for lang in ("es", "fr", "de"):
            self.assertRegex(prices, rf"\n        {lang}: '[^\n]*\{{country\}}", lang)
            self.assertIn(f"{lang}: '{lang}/'", site, lang)
            self.assertRegex(landing, rf"dotLabel = \(\{{.*\b{lang}: '", lang)

    def test_language_menu_is_styled(self):
        css = (ASSETS / "site.css").read_text(encoding="utf-8")
        self.assertIn(".site-header .site-lang ul", css)
        self.assertIn(".site-header .site-lang summary::-webkit-details-marker", css)

    def test_language_menu_stays_on_the_right_on_small_screens(self):
        # Regression: `details.site-lang { margin: 0 }` outranked the mobile `.site-lang { margin-left: auto }`,
        # so under 700 px the menu and the menu button sat next to the name instead of at the right edge.
        css = (ASSETS / "site.css").read_text(encoding="utf-8")
        mobile = css.split("@media (max-width: 700px)", 1)[1]
        self.assertRegex(mobile, r"\.site-header details\.site-lang\s*\{[^}]*margin-left:\s*auto")

    def test_long_german_title_fits_a_phone(self):
        # Regression: "Datenschutzerklärung" at 40px made the German privacy page 414px wide on a 390px screen.
        css = (ASSETS / "article.css").read_text(encoding="utf-8")
        self.assertRegex(css, r"\.header h1 \{ overflow-wrap: break-word")
        vw = float(re.search(r":lang\(de\) \.header h1 \{ font-size: min\(40px, ([\d.]+)vw\)", css).group(1))
        for width in (320, 375, 390, 430):  # the word is 9.75 times as wide as its font size; 24px side padding
            self.assertLessEqual(9.75 * vw * width / 100, width - 48, width)

    def test_every_translated_shot_exists_and_stays_light(self):
        names = [f"iphone-{i}" for i in range(1, 8)] + [f"mac-{i}" for i in range(1, 6)]
        names += ["goal-fire-iphone", "goals-gallery-iphone"]
        for lang in ("es", "fr", "de"):
            for name in names:
                path = ASSETS / "screenshots" / f"{name}-{lang}.webp"
                self.assertTrue(path.exists(), path.name)
                self.assertLess(path.stat().st_size, 60_000, path.name)



class L10nGeneratorTests(unittest.TestCase):
    """tools/build_l10n.py, run in memory: nothing is written."""

    @staticmethod
    def translator(table, lang="de"):
        t = gen.Translator(lang)
        t.table = table
        t.plain = {t.fill_us(gen.plain(k)): k for k in table}
        return t

    def run_main(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(sys, "argv", ["build_l10n.py", *args]), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            return gen.main(), out.getvalue(), err.getvalue()

    def test_pages_on_disk_are_up_to_date(self):
        code, out, err = self.run_main("--check")
        self.assertEqual((code, out, err), (0, "", ""))

    def test_missing_translation_stops_the_build_before_writing(self):
        original = gen.Translator.__init__

        def without_one(t, lang):
            original(t, lang)
            t.table.pop("Privacy Policy")

        with mock.patch.object(gen.Translator, "__init__", without_one), \
                mock.patch.object(Path, "write_text") as write:
            code, _, err = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("de: no translation for: Privacy Policy", err)
        write.assert_not_called()

    def test_changed_tags_or_prices_in_a_translation_are_refused(self):
        source = '<p>Read <a href="x.html">this</a> now</p>'
        ok = self.translator({"Read <a1>this</a1> now": "Lies jetzt <a1>das</a1>"})
        self.assertEqual(ok.body(source), '<p>Lies jetzt <a href="x.html">das</a></p>')
        with self.assertRaises(SystemExit):
            self.translator({"Read <a1>this</a1> now": "Lies das jetzt"}).body(source)
        with self.assertRaises(SystemExit):
            self.translator({"Only {pro} once": "Nur einmal"}).body('<p>Only <span data-price="pro">$19.99</span> once</p>')

    def test_jsonld_string_with_a_price_uses_the_storefront_and_is_marked_used(self):
        t = self.translator({"Pro costs {pro}, once.": "Pro kostet einmalig {pro}."})
        us = next(amount for amount, key in gen.US_PRICES.items() if key == "pro")
        self.assertEqual(gen.norm(t.ld_string(f"Pro costs {us}, once.")), gen.norm(f"Pro kostet einmalig {t.prices['pro']}."))
        self.assertEqual(t.used, set(t.table))
        self.assertEqual(t.missing, [])

    def test_no_translation_is_missing_or_reported_unused(self):
        # Regression: strings found only in the JSON-LD were translated but not marked as used,
        # so the generator reported them as unused and refused to write any page.
        for lang in gen.BUILT:
            t = gen.Translator(lang)
            for page in gen.live():
                english = gen.out_path("en", page).read_text(encoding="utf-8")
                gen.build(gen.shared(english, "en", page), lang, page, t)
            self.assertEqual(t.missing, [], lang)
            self.assertEqual([k for k in t.table if k not in t.used], [], lang)

    def fake_build(self, pending=frozenset()):
        """Runs the generator with the guides live and every string "translated" to § + English: {path: text}."""
        with mock.patch.object(gen, "PENDING", pending):
            original, written = gen.Translator.__init__, {}
            def seen(table):
                t = self.translator(table, "es")
                for page in gen.PAGES:
                    gen.build(gen.shared(gen.out_path("en", page).read_text(encoding="utf-8"), "en", page), "es", page, t)
                return t

            table = {k: "§" + k for k in seen({}).missing}
            used = seen(table).used  # a JSON-LD answer takes the translation of the visible one
            table = {k: v for k, v in table.items() if k in used}

            def fake(t, lang):
                original(t, lang)
                t.table = table
                t.plain = {t.fill_us(gen.plain(k)): k for k in table}

            with mock.patch.object(gen.Translator, "__init__", fake), mock.patch.object(Path, "mkdir"), \
                    mock.patch.object(Path, "write_text", autospec=True, side_effect=lambda p, s, **_: written.update({p: s})):
                code, _, err = self.run_main()
            self.assertEqual((code, err), (0, ""))
        return written

    def test_guides_are_complete_in_every_language_once_live(self):
        # Every visible text, text attribute, meta and JSON-LD string of the guides goes through the translations.
        written = self.fake_build()
        same = TranslatedPageTests.SAME | set(gen.CSV_COLUMNS)
        for page in (p for p in gen.PAGES if p.startswith("guide-")):
            alternates = {l: gen.url(l, page) for l in SITE_LANGS} | {"x-default": gen.url("en", page)}
            for lang in SITE_LANGS:
                path = gen.out_path(lang, page)
                # Only what changes is written: the English and Italian pages are already up to date.
                s = written[path] if lang in gen.BUILT else written.get(path) or path.read_text(encoding="utf-8")
                p = PageParser()
                p.feed(s)
                self.assertEqual((p.alternates, p.canonical), (alternates, gen.url(lang, page)), (lang, page))
                self.assertEqual(len(re.findall(r'<li><a href="[^"]*" hreflang="[a-z]+"', s)), 5, (lang, page))
                if lang not in gen.BUILT:
                    continue
                self.assertNotIn('hreflang="en">', re.sub(r'<link [^>]*>', "", s).replace(' lang="en">', ""), (lang, page))
                for other in gen.PAGES:
                    if other != "home":
                        self.assertNotIn(f'"../{gen.PAGES[other]["en"]}"', s.replace(f'"{gen.rel(lang, "en", other)}" hreflang', ""))
                text = re.sub(r"<(script|style|svg)\b.*?</\1>", "", s, flags=re.S)
                attrs = re.findall(r'\b(?:alt|aria-label|data-copied|data-failed)="([^"]*)"', text)
                attrs += re.findall(r'<meta (?:name|property)="(?:description|og:title|og:description)" content="([^"]*)"', text)
                blocks = [html.unescape(b) for b in re.split(r"</?(?!(?:a|span|strong|em|code|br)\b)[a-z][^>]*>", text.split("<body>")[1])]
                for run in attrs + [gen.plain(b).strip() for b in blocks]:
                    if re.search(r"[A-Za-z]{2}", run) and run not in same | {f"{gen.MENU_LABEL[lang]}: {gen.NAMES[lang]}"}:
                        self.assertIn("§", run, (lang, page))
                for key, value in self.ld_strings(p.jsonld):
                    if key in ("headline", "description", "text", "name") and value not in same:
                        self.assertTrue(value.startswith("§"), (lang, page, key, value))
                    if key in ("item", "mainEntityOfPage") or key == "url" and "#step" in value:
                        self.assertIn(value.partition("#")[0], (gen.url(lang, page), gen.url(lang, "home")))
        sitemap = written.get(DOCS / "sitemap.xml") or (DOCS / "sitemap.xml").read_text(encoding="utf-8")
        locs = re.findall(r"<loc>(.*?)</loc>", sitemap)
        self.assertEqual(sorted(locs), sorted(gen.url(l, p) for p in gen.PAGES for l in SITE_LANGS))

    def ld_strings(self, node, key=None):
        if isinstance(node, dict):
            for k, v in node.items():
                yield from self.ld_strings(v, k)
        elif isinstance(node, list):
            for v in node:
                yield from self.ld_strings(v, key)
        elif isinstance(node, str):
            yield key, node

    def test_prompt_keeps_its_lines_indent_and_bullets(self):
        written = self.fake_build()
        prompt = lambda s: re.search(r'<pre id="prompt-text"[^>]*>(.*?)</pre>', s, re.S).group(1)
        english = prompt(EXCEL_GUIDES["en"].read_text(encoding="utf-8"))
        for lang in gen.BUILT:
            translated = prompt(written[gen.out_path(lang, "guide-excel")])
            self.assertNotEqual(translated, english)
            self.assertEqual(translated.replace("§", ""), english, lang)

    def test_words_the_importer_reads_cannot_be_translated(self):
        line = "<pre>\n  RealEstate (houses)\n- First line, exactly: %s\n</pre>" % CSV_HEADER
        first = "First line, exactly: " + CSV_HEADER
        good = {"RealEstate (houses)": "RealEstate (Häuser)", first: "Erste Zeile, genau: " + CSV_HEADER}
        self.assertEqual(self.translator(good).body(line), "<pre>\n  RealEstate (Häuser)\n- Erste Zeile, genau: %s\n</pre>" % CSV_HEADER)
        for bad in ({"RealEstate (houses)": "Immobilien (Häuser)"}, {first: "Erste Zeile: " + CSV_HEADER.replace(",", ", ")}):
            with self.assertRaises(SystemExit):
                self.translator(good | bad).body(line)
        with self.assertRaises(SystemExit):
            self.translator({"“Date” is wrong": "„Datum“ ist falsch"}).body("<p>“Date” is wrong</p>")

    def test_a_longer_word_does_not_count_as_the_name_the_importer_reads(self):
        # Regression: "Date" was found inside "Datei", so a translated column name went through.
        key = "invalid “Date” in the file"
        with self.assertRaises(SystemExit):
            self.translator({key: "ungültiges „Datum“ in der Datei"}).body(f"<p>{key}</p>")
        self.assertEqual(self.translator({key: "ungültiges „Date“ in der Datei"}).body(f"<p>{key}</p>"), "<p>ungültiges „Date“ in der Datei</p>")
        with self.assertRaises(SystemExit):
            self.translator({"Date (required)": "Datum (in der Datei erforderlich)"}).body("<pre>- Date (required)</pre>")

    def test_column_names_are_left_in_english_only_in_the_csv_guide(self):
        # Regression: a "Notes" or "Date" heading on any page stayed in English, and was not reported as missing.
        for page, missing in (("home", ["Notes", "Date"]), ("guide-excel", [])):
            t = self.translator({})
            t.page = page
            t.body('<h3>Notes</h3><p>Date</p>')
            self.assertEqual(t.missing, missing, page)

    def test_json_ld_links_a_pending_page_in_english(self):
        # Regression: the JSON-LD of a live page named the translated URL of a page not published yet.
        guide = gen.url("en", "guide-excel")
        self.assertEqual(self.translator({}).ld({"url": guide + "#step-1"})["url"], gen.url("de", "guide-excel") + "#step-1")
        with mock.patch.object(gen, "PENDING", {"guide-excel"}):
            self.assertEqual(self.translator({}).ld({"url": guide + "#step-1"})["url"], guide + "#step-1")

    def test_pending_pages_are_listed_but_never_written(self):
        guides = {p for p in gen.PAGES if p.startswith("guide-")}
        written = self.fake_build(pending=guides)
        self.assertEqual([str(p) for p in written for g in guides for l in SITE_LANGS if p == gen.out_path(l, g)], [])
        self.assertIn('href="../import-net-worth-from-excel.html" hreflang="en"', written[gen.out_path("es", "support")])
        # A string missing only from a pending page is listed and does not stop the build of the others.
        with mock.patch.object(gen, "PENDING", guides), mock.patch.object(Path, "write_text"):
            original = gen.Translator.__init__

            def without_one(t, lang):
                original(t, lang)
                t.table.pop("The five steps", None)

            with mock.patch.object(gen.Translator, "__init__", without_one):
                self.assertIn("\nThe five steps\n", self.run_main("--missing")[1])
                self.assertEqual(self.run_main()[0], 0)


class AnalysisWordingTests(unittest.TestCase):
    """What the site says about the AI analysis (T-1003, T-974, T-980), in the five languages."""

    HOMES = [gen.out_path(l, "home") for l in SITE_LANGS]

    def privacy(self, lang):
        return " ".join(html.unescape(gen.out_path(lang, "privacy").read_text(encoding="utf-8")).split())

    def test_result_is_deleted_24_hours_after_the_start_downloaded_or_not(self):
        # Regression: the policies said 5 minutes after the first download; the server keeps the result 24 hours.
        said = {"en": "<strong>24 hours after you started the analysis</strong>, whether it was downloaded or not",
                "it": "<strong>24 ore dopo l'avvio dell'analisi</strong>, che sia stato scaricato o no",
                "es": "<strong>24 horas después de que iniciaras el análisis</strong>, se haya descargado o no",
                "fr": "<strong>24 heures après le lancement de l’analyse</strong>, qu’il ait été téléchargé ou non",
                "de": "<strong>24 Stunden nach dem Start der Analyse</strong> gelöscht, unabhängig davon, ob es heruntergeladen wurde"}
        for lang in SITE_LANGS:
            with self.subTest(lang):
                self.assertIn(said[lang], self.privacy(lang))
                self.assertNotRegex(self.privacy(lang), r"\b5 [Mm]inut")

    def test_policy_lists_income_residence_and_push_token(self):
        # Regression: the app sent them and the policies did not say it.
        said = {"en": ("monthly net income", "primary residence", "push token"),
                "it": ("reddito netto mensile", "abitazione principale", "token di notifica"),
                "es": ("ingresos netos mensuales", "vivienda habitual", "token de notificaciones"),
                "fr": ("revenu net mensuel", "résidence principale", "jeton de notification"),
                "de": ("monatliches Nettoeinkommen", "Hauptwohnsitz", "Push-Token")}
        for lang in SITE_LANGS:
            for words in said[lang]:
                with self.subTest(f"{lang}: {words}"):
                    self.assertIn(words, self.privacy(lang))

    def test_third_party_point_names_apple_for_the_notification(self):
        # Regression: the push token goes to Apple's service, but the closed list of recipients had only Cloudflare and Anthropic.
        for lang in SITE_LANGS:
            with self.subTest(lang):
                point = next(li for li in re.findall(r"<li>.*?</li>", self.privacy(lang)) if "Firebase Analytics" in li and "Cloudflare" in li)
                self.assertRegex(point, r"\(Cloudflare, Anthropic [^()]*\bApple\)")

    def test_analysis_is_not_presented_as_tailored_to_the_person(self):
        # Regression: the homes and llms.txt said the report is written for the reader's age and profile.
        tailored = (r"your age\b|age band|fits your profile|points to consider"
                    r"|tua età|fascia d'età|in linea con il tuo profilo|aspetti da considerare"
                    r"|tu edad|tramo de edad|encaja con tu perfil|puntos que valorar"
                    r"|votre âge|tranche d’âge|convient à votre profil|points à examiner"
                    r"|\bAlter\b|Altersgruppe|zu deinem Profil passt|nachdenken kannst")
        for path in self.HOMES + LLMS:
            with self.subTest(str(path.relative_to(DOCS))):
                self.assertNotRegex(html.unescape(path.read_text(encoding="utf-8")), tailored)


class RunAsScriptTests(unittest.TestCase):
    def test_main_block_is_last(self):
        # Regression: classes after unittest.main() did not run, and some before it failed, with `python3 tests/test_landing.py`.
        source = Path(__file__).read_text(encoding="utf-8")
        self.assertTrue(source.endswith('\nif __name__ == "__main__":\n    unittest.main()\n'))


if __name__ == "__main__":
    unittest.main()
