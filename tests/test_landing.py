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
        pages = list(DOCS.glob("*.html")) + list((DOCS / "it").glob("*.html"))
        self.assertGreaterEqual(len(pages), 10)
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

    ORDER = ["what", "screens", "features", "goals", "ai-analysis", "privacy", "pricing", "glance", "faq", "about"]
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


if __name__ == "__main__":
    unittest.main()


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
            url = BASE + ("" if lang == "en" else "it/") + path.name
            self.assertEqual(p.canonical, url)
            self.assertEqual(p.alternates.get(lang), url)
            self.assertEqual(set(p.alternates), {"en", "it", "x-default"})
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
