"""Checks for the Holdings landing pages (EN/IT), their JSON-LD and the GEO files.

Run: python3 -m unittest discover -s tests
"""
import json
import re
import shutil
import subprocess
import sys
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
    "IT": ("EUR", {"pro": 19.99, "c1": 2.99, "c3": 7.99, "c5": 11.99, "c10": 19.99, "monthly": 4.99, "yearly": 49.99}),
    "US": ("USD", {"pro": 19.99, "c1": 3.99, "c3": 7.99, "c5": 10.99, "c10": 18.99, "monthly": 4.99, "yearly": 45.99}),
    "CH": ("CHF", {"pro": 25.0, "c1": 4.0, "c3": 7.0, "c5": 10.0, "c10": 16.0, "monthly": 4.0, "yearly": 41.0}),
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
                if key != "free" and "data-count" not in inner:  # the count-up stat is checked by its data-count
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
        pages = list(DOCS.glob("*.html")) + list((DOCS / "it").glob("*.html"))
        self.assertGreaterEqual(len(pages), 10)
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
        pages = list(DOCS.glob("*.html")) + list((DOCS / "it").glob("*.html"))
        versions = set()
        for path in pages:
            versions |= set(re.findall(r'assets/[\w.-]+\.(?:js|css)\?v=(\w+)', path.read_text(encoding="utf-8")))
        self.assertEqual(len(versions), 1, versions)


if __name__ == "__main__":
    unittest.main()
