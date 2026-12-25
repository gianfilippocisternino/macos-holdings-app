#!/usr/bin/env python3
"""Builds the Spanish, French and German pages (home, support, privacy, guides) from the English ones.

    python3 tools/build_l10n.py            write docs/{es,fr,de}/ and refresh the shared blocks
    python3 tools/build_l10n.py --check    exit 1 if anything on disk is not up to date
    python3 tools/build_l10n.py --missing  list the English strings without a translation

The English page is the template: edit it (docs/index.html, support.html, a guide…), add the
new strings to tools/l10n/<lang>.json, run this script. A missing or unused string is an error, so a
page can never be published half translated. The Italian pages are written by hand.

Translation keys are the English text of a block, with inline tags that carry attributes
shortened to <a1>, <span2>… and in-app prices to {pro}, {c1}, {c3}, {c5}, {c10}, {monthly},
{yearly}: the amounts come from docs/assets/prices.json for the language's own storefront.

In all five languages the script also owns the hreflang links, the og:locale tags, the language
menu, the footer language links and the sitemap entries of every page.

A page in PENDING is not translated yet: it stays as it is on disk, in English and Italian only.
Its strings are listed by --missing. Once they are all translated, take it out of PENDING.
"""
import argparse
import html
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
BASE = "https://gianfilippocisternino.github.io/macos-holdings-app/"
LANGS = ["en", "it", "es", "fr", "de"]
BUILT = ["es", "fr", "de"]
NAMES = {"en": "English", "it": "Italiano", "es": "Español", "fr": "Français", "de": "Deutsch"}
OG_LOCALE = {"en": "en_US", "it": "it_IT", "es": "es_ES", "fr": "fr_FR", "de": "de_DE"}
MENU_LABEL = {"en": "Language", "it": "Lingua", "es": "Idioma", "fr": "Langue", "de": "Sprache"}
STOREFRONT = {"es": "ES", "fr": "FR", "de": "DE"}
PAGES = {
    "home": {"en": "index.html", "it": "index.html", "es": "index.html", "fr": "index.html", "de": "index.html"},
    "support": {"en": "support.html", "it": "supporto.html", "es": "soporte.html", "fr": "assistance.html", "de": "support.html"},
    "privacy": {"en": "privacy.html", "it": "privacy.html", "es": "privacidad.html", "fr": "confidentialite.html", "de": "datenschutz.html"},
    "guide-spreadsheet": {"en": "how-to-track-net-worth-without-a-spreadsheet.html", "it": "come-monitorare-il-patrimonio-netto-senza-excel.html",
                          "es": "controlar-patrimonio-neto-sin-excel.html", "fr": "suivre-patrimoine-net-sans-excel.html",
                          "de": "nettovermoegen-ohne-excel-verfolgen.html"},
    "guide-mac": {"en": "best-private-net-worth-tracker-for-mac.html", "it": "migliore-app-patrimonio-netto-privata-per-mac.html",
                  "es": "mejor-app-privada-patrimonio-neto-para-mac.html", "fr": "meilleure-app-privee-patrimoine-net-pour-mac.html",
                  "de": "beste-private-nettovermoegen-app-fuer-mac.html"},
    "guide-excel": {"en": "import-net-worth-from-excel.html", "it": "importare-patrimonio-da-excel.html",
                    "es": "importar-patrimonio-neto-desde-excel.html", "fr": "importer-patrimoine-net-depuis-excel.html",
                    "de": "nettovermoegen-aus-excel-importieren.html"},
}
PENDING = set()
# The amounts the English pages show → product (tools/apply_prices.py keeps them those of prices.json).
_US = json.loads((DOCS / "assets" / "prices.json").read_text(encoding="utf-8"))["countries"]["US"]["p"]
US_PRICES = {f"${v:.2f}": k for k, v in _US.items()}
if len(US_PRICES) != len(_US):
    raise SystemExit(f"two US products cost the same in prices.json, the English amounts cannot be told apart: {_US}")
# Screenshots that exist only in English: the iPad ones in landscape, the iPhone Duo ones and the AI report.
ENGLISH_ONLY_SHOTS = re.compile(r"(ipad-landscape-|duo-|advisor-)")

INLINE = {"a", "span", "strong", "em", "code", "br"}
TAG = re.compile(r"<(/?)([a-zA-Z][a-zA-Z0-9]*)\b((?:[^>\"']|\"[^\"]*\"|'[^']*')*)>")
TEXT_ATTRS = re.compile(r'\b(alt|aria-label|data-chip|data-copied|data-failed|data-label-[a-z-]+)="([^"]*)"')
TEXT_METAS = re.compile(r'(<meta (?:name|property)="(?:description|keywords|(?:og|twitter):(?:title|description|image:alt))" content=")([^"]*)(")')
LD_SCRIPT = re.compile(r'(<script type="application/ld\+json">)(.*?)(</script>)', re.S)
RAW = re.compile(r"<(script|style|svg)\b.*?</\1>|<!--.*?-->", re.S)
PRE = re.compile(r"(<pre\b[^>]*>)(.*?)(</pre>)", re.S)
# What the app's CSVImporter reads: the English words work in every app language, translated ones do not.
CSV_COLUMNS = ["Asset Name", "Category", "Ticker", "Currency", "Date", "Total Value", "Quantity", "Unit Price", "Notes"]
CSV_CATEGORIES = ["Cash", "Stocks", "Bonds", "Funds", "Commodities", "Crypto", "Pension", "RealEstate", "EquityStakes",
                  "PhysicalAssets", "Vehicles", "Receivables", "Debts"]
# Kept in any translation; the words that are also plain English only when quoted or in the prompt to copy.
CSV_NAMES = re.compile(",".join(CSV_COLUMNS) + r"|(?<=“)(?:Category|Date|Quantity)(?=”)|\b(?:Asset Name|Total Value|Unit Price|RealEstate|EquityStakes|PhysicalAssets)\b")
CSV_WORDS = re.compile(r"\b(?:" + "|".join(CSV_COLUMNS + CSV_CATEGORIES) + r")\b|-?\d[\d.-]*\d")
# Text that is the same in every language.
SAME = re.compile(r"^(Holdings|Gianfilippo Cisternino|GitHub|App Store|→|[\W\d]*)$")
# The same too, but only in the guide to the CSV: on any other page "Date" or "Notes" is a word to translate.
SAME_CSV = re.compile(r"^(?:(?:" + "|".join(CSV_COLUMNS) + r")(?:, |$))+$")


def out_path(lang, page):
    return DOCS / ("" if lang == "en" else lang) / PAGES[page][lang]


def url(lang, page):
    name = PAGES[page][lang]
    return BASE + ("" if lang == "en" else lang + "/") + ("" if name == "index.html" else name)


def live():
    """The pages published in all five languages."""
    return [p for p in PAGES if p not in PENDING]


def rel(src, dst, page):
    """Relative link from a page in language src to the same page in language dst."""
    name = PAGES[page][dst]
    path = ("" if src == "en" else "../") + ("" if dst == "en" else dst + "/") + ("" if name == "index.html" else name)
    return path or "./"


def plain(s):
    return html.unescape(re.sub(r"<[^>]+>", "", s))


def norm(s):
    return " ".join(s.split())


class Translator:
    def __init__(self, lang):
        self.lang, self.page = lang, None
        path = ROOT / "tools" / "l10n" / f"{lang}.json"
        self.table = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        self.plain = {self.fill_us(plain(k)): k for k in self.table}  # tag-less English → key
        self.used, self.missing = set(), []
        entry = json.loads((DOCS / "assets" / "prices.json").read_text(encoding="utf-8"))["countries"][STOREFRONT[lang]]
        self.currency, self.amounts = entry["cur"], entry["p"]
        assert self.currency == "EUR"
        self.prices = {k: f"{v:.2f}".replace(".", ",") + "\u00a0€" for k, v in entry["p"].items()}
        self.prices["free"] = "0\u00a0€"

    @staticmethod
    def fill_us(s):
        for amount, key in US_PRICES.items():
            s = s.replace("{%s}" % key, amount)
        return s

    def fill(self, s):
        return re.sub(r"\{(pro|c1|c3|c5|c10|monthly|yearly|free)\}", lambda m: self.prices[m.group(1)], s)

    def lookup(self, key):
        """Translation of a key, or None after recording it as missing."""
        if key in self.table:
            self.used.add(key)
            return self.table[key]
        if key not in self.missing:
            self.missing.append(key)
        return None

    def same(self, s):
        return SAME.match(s) or self.page == "guide-excel" and SAME_CSV.match(s)

    def keeps(self, words, key, value):
        # Whole words: "Date" is not kept by a translation that says "Datei".
        lost = {w for w in words.findall(key) if not re.search(rf"(?<!\w){re.escape(w)}(?!\w)", value)}
        if lost:
            raise SystemExit(f"{self.lang}: {sorted(lost)} must stay as they are, the app reads them: {key[:90]}")

    # ---- blocks of visible text ----
    def block(self, run):
        """Translates a run of text and inline tags."""
        lead, tail = re.match(r"\s*", run).group(0), re.search(r"\s*$", run).group(0)
        core = run[len(lead):len(run) - len(tail)]
        pre, core, post = unwrap(core)
        if self.same(html.unescape(re.sub(r"<[^>]+>", "", core)).strip()):
            return run
        key, tags = shorten(core)
        value = self.lookup(key)
        if value is None:
            return run
        return lead + pre + self.expand(key, value, tags) + post + tail

    def expand(self, key, value, tags):
        found, wanted = (sorted(re.findall(r"</?[a-z]+\d*>|\{[a-z0-9]+\}", x)) for x in (value, key))
        if found != wanted:
            raise SystemExit(f"{self.lang}: tags differ from the English string: {key[:90]}")
        self.keeps(CSV_NAMES, key, value)
        def price(m):
            opening, product, closing = tags[m.group(0)]
            return opening + self.prices[product] + closing
        value = re.sub(r"\{[a-z0-9]+\}", lambda m: price(m) if m.group(0) in tags else m.group(0), value)
        return re.sub(r"<([a-z]+\d+)>", lambda m: tags[m.group(1)], re.sub(r"</([a-z]+)\d+>", r"</\1>", value))

    def text(self, s):
        """Translates an attribute value (HTML-escaped)."""
        if self.same(html.unescape(s)):
            return s
        value = self.lookup(us_keys(html.unescape(s)))
        return s if value is None else html.escape(self.fill(value), quote=True).replace("&#x27;", "'")

    def pre(self, m):
        """Preformatted text (the prompt to copy): one key per line, without its indent and bullet."""
        def line(l):
            key = l.group(2)
            value = None if self.same(html.unescape(key)) else self.lookup(key)
            if value is None:
                return l.group(0)
            self.keeps(CSV_NAMES, key, value)
            self.keeps(CSV_WORDS, key, value)
            return l.group(1) + value + l.group(3)
        return m.group(1) + re.sub(r"(?m)^([ \t]*(?:- )?)(\S.*?)([ \t]*)$", line, m.group(2)) + m.group(3)

    def body(self, s):
        out, pos, run = [], 0, ""
        def flush():
            nonlocal run
            if run:
                out.append(self.block(run) if re.search(r"[^\W\d_]", plain(run)) else run)
                run = ""
        while pos < len(s):
            raw = RAW.match(s, pos)
            if raw:
                flush(); out.append(raw.group(0)); pos = raw.end(); continue
            pre = PRE.match(s, pos)
            if pre:
                flush(); out.append(self.pre(pre)); pos = pre.end(); continue
            m = TAG.match(s, pos)
            if m:
                if m.group(2).lower() in INLINE:
                    run += m.group(0)
                else:
                    flush(); out.append(m.group(0))
                pos = m.end(); continue
            end = s.find("<", pos + 1)
            end = len(s) if end < 0 else end
            run += s[pos:end]; pos = end
        flush()
        return "".join(out)

    # ---- JSON-LD ----
    def ld_string(self, s):
        if self.same(s) or s.startswith(("http", "#", "PT")) or re.fullmatch(r"[\w./+-]+", s) and s.lower() == s:
            return self.ld_url(s)
        if s in self.plain:
            return norm(self.fill(plain(self.lookup(self.plain[s]))))
        value = self.lookup(us_keys(s))
        return s if value is None else self.fill(value)

    def ld_url(self, s):
        if not s.startswith(BASE):
            return s.replace("apps.apple.com/us/", f"apps.apple.com/{self.lang}/")
        if s in (BASE + "#website", BASE + "#author"):  # one site and one author for all languages
            return s
        rest = s[len(BASE):]
        if rest.startswith("assets/"):
            return BASE + shot(rest, self.lang)
        name, _, anchor = rest.partition("#")
        page = next(p for p in PAGES if name == ("" if p == "home" else PAGES[p]["en"]))
        return url("en" if page in PENDING else self.lang, page) + ("#" + anchor if "#" in rest else "")

    KEEP = {"@context", "@type", "@id", "price", "priceCurrency", "applicationCategory", "operatingSystem", "softwareVersion",
            "availableOnDevice", "cssSelector", "encodingFormat", "dateModified", "uploadDate", "duration", "knowsAbout"}

    def ld(self, node, key=None):
        if isinstance(node, dict):
            if node.get("@type") == "Offer" and node["price"] != "0":
                if "$" + node["price"] not in US_PRICES:
                    raise SystemExit(f"{self.lang}: offer of ${node['price']} is not a US price of prices.json: run tools/apply_prices.py")
                node = dict(node, price=f"{self.amounts[US_PRICES['$' + node['price']]]:.2f}")
            if node.get("@type") == "VideoObject":
                return {k: (v if k == "inLanguage" else self.ld(v, k)) for k, v in node.items()}
            # The site and the author are one entity for all languages: same @id, so same url.
            one = node.get("@type") == "WebSite" or node.get("@id") == BASE + "#author"
            return {k: (v if one and k == "url" else self.ld(v, k)) for k, v in node.items()}
        if isinstance(node, list):
            return node if key in ("inLanguage",) else [self.ld(x, key) for x in node]
        if not isinstance(node, str):
            return node
        if key == "inLanguage":
            return self.lang
        if key == "priceCurrency":
            return self.currency
        if key in self.KEEP and key != "@id":
            return node
        return self.ld_string(node)


def us_keys(s):
    for amount, key in US_PRICES.items():
        s = re.sub(re.escape(amount) + r"(?!\d)", "{%s}" % key, s)
    return s


def unwrap(core):
    """Splits off inline tags that wrap the whole block, or whose pair is outside it."""
    pre = post = ""
    while True:
        tags = [t for t in TAG.finditer(core) if t.group(2) != "br"]
        stack, pair = [], {}
        for i, t in enumerate(tags):
            if not t.group(1):
                stack.append(i)
            elif stack:
                pair[stack[-1]], pair[i] = i, stack[-1]
                stack.pop()
        first, last = (0, len(tags) - 1) if tags else (None, None)
        at_start = tags and tags[0].start() == 0
        at_end = tags and tags[-1].end() == len(core)
        if at_start and first not in pair:
            cut = (tags[0].end(), len(core))
        elif at_end and last not in pair:
            cut = (0, tags[-1].start())
        elif at_start and at_end and pair[first] == last and "data-price=" not in tags[0].group(3):
            cut = (tags[0].end(), tags[-1].start())
        else:
            return pre, core, post
        inner = core[cut[0]:cut[1]]
        lead = len(inner) - len(inner.lstrip())
        pre += core[:cut[0]] + inner[:lead]
        post = inner[len(inner.rstrip()):] + core[cut[1]:] + post if inner.strip() else core[cut[1]:] + post
        core = inner.strip()


def shorten(core):
    """English block → (key, {short tag: original tag})."""
    tags, n = {}, 0
    def price(m):
        tags["{%s}" % m.group(3)] = (m.group(1), m.group(3), f"</{m.group(2)}>")
        return "{%s}" % m.group(3)
    core = re.sub(r'(<(span|strong) data-price="([a-z0-9]+)">)[^<]*</\2>', price, core)
    stack, out, pos = [], [], 0
    for m in TAG.finditer(core):
        out.append(core[pos:m.start()]); pos = m.end()
        name = m.group(2)
        if name == "br":
            out.append("<br>")
        elif m.group(1):
            out.append("</%s>" % stack.pop())
        else:
            short = name
            if m.group(3).strip():
                n += 1
                short = f"{name}{n}"
                tags[short] = m.group(0)
            stack.append(short)
            out.append("<%s>" % short)
    out.append(core[pos:])
    return norm("".join(out)), tags


def shot(path, lang):
    """English screenshot path → the one in the page's language, when it exists."""
    m = re.fullmatch(r"(.*screenshots/)([a-z0-9-]+?)(-en)?(-dark)?\.webp", path)
    if not m or ENGLISH_ONLY_SHOTS.match(m.group(2)):
        return path
    return f"{m.group(1)}{m.group(2)}-{lang}.webp"  # captured in dark mode only: one file for both themes


# ---- blocks shared by the five languages -----------------------------------
def alternates(page):
    rows = [(l, url(l, page)) for l in LANGS] + [("x-default", url("en", page))]
    return "\n".join(f'    <link rel="alternate" hreflang="{l}" href="{u}">' for l, u in rows)


def menu(lang, page):
    items = "".join(
        f'<li><a href="{rel(lang, l, page)}" hreflang="{l}" lang="{l}"' + (' aria-current="true"' if l == lang else "") + f">{NAMES[l]}</a></li>"
        for l in LANGS)
    return (f'<details class="site-lang"><summary aria-label="{MENU_LABEL[lang]}: {NAMES[lang]}">{NAMES[lang]}'
            '<svg viewBox="0 0 10 10" aria-hidden="true"><path d="M1.5 3.5L5 7l3.5-3.5"/></svg></summary>'
            f"<ul>{items}</ul></details>")


def sub1(pattern, repl, s, what, count=1):
    s, n = re.subn(pattern, lambda m: repl, s, flags=re.S)
    if n != count:
        raise SystemExit(f"{what}: expected {count} match(es), found {n}")
    return s


def shared(s, lang, page):
    s = sub1(r'(?:[ \t]*<link rel="alternate" hreflang="[^>]*>\n?)+', alternates(page) + "\n", s, f"{lang} {page} hreflang")
    s = sub1(r'<a class="site-lang".*?</a>|<details class="site-lang">.*?</details>', menu(lang, page), s, f"{lang} {page} menu")
    others = [l for l in LANGS if l != lang]
    if page == "home":
        s = sub1(r'(?:[ \t]*<meta property="og:locale(?::alternate)?"[^>]*>\n)+',
                 f'    <meta property="og:locale" content="{OG_LOCALE[lang]}">\n'
                 + "".join(f'    <meta property="og:locale:alternate" content="{OG_LOCALE[l]}">\n' for l in others), s, f"{lang} og:locale")
        link = r'<li><a href="[^"]*" hreflang="[a-z]+" lang="[a-z]+">[^<]*</a></li>'
        head, foot = s.split("<footer>")
        foot = sub1(rf"(?:[ \t]*{link}\n)+", "".join(
            f'                        <li><a href="{rel(lang, l, page)}" hreflang="{l}" lang="{l}">{NAMES[l]}</a></li>\n' for l in others), foot, f"{lang} footer")
        return head + "<footer>" + foot
    link = r'<a href="[^"]*" hreflang="[a-z]+"(?: lang="[a-z]+")?>(?:' + "|".join(NAMES.values()) + r")</a>"
    head, foot = s.split("<footer>")
    foot = sub1(rf"{link}(?: &middot; {link})*", " &middot; ".join(
        f'<a href="{rel(lang, l, page)}" hreflang="{l}" lang="{l}">{NAMES[l]}</a>' for l in others), foot, f"{lang} {page} footer")
    return head + "<footer>" + foot


def sitemap(s):
    """Rewrites the entries of the live pages, keeping each lastmod; pending ones stay as they are."""
    entries = re.findall(r"  <url>\n.*?  </url>\n", s, flags=re.S)
    ours = {url(l, p) for p in live() for l in LANGS}
    loc = lambda e: re.search(r"<loc>(.*?)</loc>", e).group(1)
    lastmod = {loc(e): re.search(r"<lastmod>(.*?)</lastmod>", e).group(1) for e in entries}
    priority = {loc(e): re.search(r"<priority>(.*?)</priority>", e).group(1) for e in entries}
    out = []
    for page in live():
        alts = "".join(f'    <xhtml:link rel="alternate" hreflang="{l}" href="{u}"/>\n'
                       for l, u in [(l, url(l, page)) for l in LANGS] + [("x-default", url("en", page))])
        for l in LANGS:
            u, en = url(l, page), url("en", page)
            # A built page changes when its English source does.
            out.append(f"  <url>\n    <loc>{u}</loc>\n    <lastmod>{lastmod[en if l in BUILT else u]}</lastmod>\n"
                       f"    <priority>{priority[en]}</priority>\n{alts}  </url>\n")
    out += [e for e in entries if loc(e) not in ours]
    return s[:s.index("  <url>")] + "".join(out) + "</urlset>\n"


def build(source, lang, page, t):
    t.page = page
    head, body = source.split("<body>")
    head = head.replace('<html lang="en">', f'<html lang="{lang}">')
    head = re.sub(r"<title>(.*?)</title>", lambda m: f"<title>{t.text(m.group(1))}</title>", head)
    head = TEXT_METAS.sub(lambda m: m.group(1) + t.text(m.group(2)) + m.group(3), head)
    head = re.sub(r'(<link rel="canonical" href="|<meta property="og:url" content=")[^"]*', lambda m: m.group(1) + url(lang, page), head)
    # Links: assets and pending pages (in English) are one level up, live pages have their own name.
    names = {PAGES[p]["en"]: PAGES[p][lang] for p in live() if p != "home"}
    def link(m):
        attr, target = m.group(1), m.group(2)
        name, sep, anchor = target.partition("#")
        if re.match(r"[a-z]+:|#|\./", target) or not target:
            return m.group(0).replace("apps.apple.com/us/", f"apps.apple.com/{lang}/")
        if re.match(r"(it|es|fr|de)/", target):  # language links: rewritten by shared()
            return m.group(0)
        if name in names:
            return f'{attr}="{names[name]}{sep}{anchor}"'
        extra = ' hreflang="en"' if attr == "href" and target.endswith(".html") else ""
        return f'{attr}="../{shot(target, lang)}"{extra}'
    def links(s):
        s = re.sub(r'(?<![\w-])(href|src|srcset|data-src-land|data-src-reel)="([^"]*)"', link, s)
        s = re.sub(r"(, )(assets/)", r"\1../\2", s)  # second candidate of a srcset
        # Same file for both themes: the dark <source> is redundant.
        return re.sub(r'<source media="\(prefers-color-scheme: dark\)" srcset="([^"]*)">(?=<img [^>]*\bsrc="\1")', "", s)
    def ld(s):
        return LD_SCRIPT.sub(lambda m: m.group(1) + "\n" + json.dumps(t.ld(json.loads(m.group(2))), ensure_ascii=False, indent=2) + "\n    " + m.group(3), s)
    # The blocks shared by all languages are rewritten below: nothing to translate in them.
    body = re.sub(r'<details class="site-lang">.*?</details>', '<details class="site-lang"></details>', body, flags=re.S)
    body = re.sub(r'(<a href="[^"]*" hreflang="[a-z]+" lang="[a-z]+">)[^<]*(</a>)', r"\1Holdings\2", body)
    body = re.sub(r"(?:<a [^>]*>Holdings</a> &middot; )+(<a [^>]*>Holdings</a></p>)", r"\1", body)
    body = t.body(ld(body))
    body = TEXT_ATTRS.sub(lambda m: f'{m.group(1)}="{t.text(m.group(2))}"', body)
    # Prices outside a translated block (a price alone, or in a <strong>).
    body = re.sub(r'(data-price="([a-z0-9]+)">)[^<]*', lambda m: m.group(1) + t.prices[m.group(2)], body)
    body = re.sub(r"(<a [^>]*lang=\"[a-z]+\">)Holdings(</a>)", r"\1English\2", body)
    return shared(links(ld(head)) + "<body>" + links(body), lang, page)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--missing", action="store_true")
    args = ap.parse_args()
    files, problems, waiting = {}, [], []
    for page in live():
        for lang in ("en", "it"):
            path = out_path(lang, page)
            files[path] = shared(path.read_text(encoding="utf-8"), lang, page)
    for lang in BUILT:
        t = Translator(lang)
        for page in live():
            files[out_path(lang, page)] = build(files[out_path("en", page)], lang, page, t)
        published = list(t.missing)
        # Pending pages are built only to know their strings: nothing of them is written.
        for page in PAGES:
            if page in PENDING:
                build(shared(out_path("en", page).read_text(encoding="utf-8"), "en", page), lang, page, t)
        waiting.append(f"{lang} {len(t.missing) - len(published)}")
        if args.missing:
            print(f"== {lang}", *t.missing, sep="\n")
        problems += [f"{lang}: no translation for: {k[:100]}" for k in published]
        problems += [f"{lang}: not used by any page: {k[:100]}" for k in t.table if k not in t.used]
    if args.missing:
        return 0
    if problems:
        print(*problems, sep="\n", file=sys.stderr)
        return 1
    files[DOCS / "sitemap.xml"] = sitemap((DOCS / "sitemap.xml").read_text(encoding="utf-8"))
    if PENDING and not args.check:
        print(f"not written, still in PENDING: {', '.join(sorted(PENDING))} (strings to translate: {', '.join(waiting)})")
    stale = [p for p, s in files.items() if not p.exists() or p.read_text(encoding="utf-8") != s]
    for p in stale:
        print(("not up to date: " if args.check else "written: ") + str(p.relative_to(ROOT)))
        if not args.check:
            p.parent.mkdir(exist_ok=True)
            p.write_text(files[p], encoding="utf-8")
    return 1 if args.check and stale else 0


if __name__ == "__main__":
    sys.exit(main())
