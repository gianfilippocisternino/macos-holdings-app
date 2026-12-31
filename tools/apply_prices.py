#!/usr/bin/env python3
"""Writes the Holdings Pro price of docs/assets/prices.json into every static copy of it.

    python3 tools/fetch_prices.py                        after the change on App Store Connect
    python3 tools/apply_prices.py --dry-run              show what would change
    python3 tools/apply_prices.py --expect IT=29.99      write (only if Italy reads 29.99)
                                                         repeat --expect for every price set by hand:
                                                         what is not expected is written as fetched
    python3 tools/apply_prices.py --check                exit 1 if any price is old or inconsistent

English pages carry the US price, Italian ones the Italian price, es/fr/de those of their own
country (tools/build_l10n.py writes them). Only the Pro price is rewritten, found by product
(data-price="pro", the "Holdings Pro" offer, the sentences about Pro), never by amount: the pack
of 10 analyses can cost the same. The other products are only checked.

Also updated, when a price changes: the ?v= of the scripts and stylesheets, which ends with a hash of prices.json
(returning visitors must not keep the cached copy), and the Pro values pinned in tests/test_landing.py. Everything is built in a temporary copy first, so
a failure leaves the site as it was. Running it twice changes nothing the second time.
"""
import argparse
import difflib
import hashlib
import html
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# Language of a page → the storefront whose prices it carries.
STOREFRONT = {"en": "US", "it": "IT", "es": "ES", "fr": "FR", "de": "DE"}
HOMES = {"en": "docs/index.html", "it": "docs/it/index.html"}
SUPPORT = {"en": "docs/support.html", "it": "docs/it/supporto.html"}
# The text before the Pro price in prose that no markup identifies: (file, language, prefix).
SENTENCES = [
    ("docs/index.html", "en", "Holdings Pro is a one-time "),       # FAQ answer in the JSON-LD
    ("docs/it/index.html", "it", "Holdings Pro è un acquisto una tantum da "),
    ("docs/support.html", "en", "Pro is a one-time "),             # support answer in the JSON-LD
    ("docs/it/supporto.html", "it", "Pro è un acquisto singolo da "),
    ("docs/llms.txt", "en", "**Holdings Pro**: "),
    ("docs/it/llms.txt", "it", "**Holdings Pro**: acquisto una tantum da "),
]
PINNED = ("IT", "US", "CH")  # countries of OFFICIAL in tests/test_landing.py
AMOUNT = {"en": r"\$\d+\.\d\d", "other": r"\d+,\d\d[ \u00a0]€"}
ELEMENT = r'(<(span|strong) data-price="{key}">)([^<]*)(</\2>)'
OFFER = r'("name": "Holdings Pro", "price": ")([^"]*)(")'


class Problem(Exception):
    pass


def money(lang, value):
    return f"${value:.2f}" if lang == "en" else f"{value:.2f}".replace(".", ",") + " €"


def same(a, b):
    return a.replace("\u00a0", " ") == b.replace("\u00a0", " ")


def load(root):
    raw = (root / "docs/assets/prices.json").read_bytes()
    countries = json.loads(raw)["countries"]
    # tools/build_l10n.py tells the products of the English pages apart by their US amount.
    us = countries["US"]["p"]
    if list(us.values()).count(us["pro"]) > 1:
        raise Problem(f"in the US, Pro costs the same as another product ({us['pro']}): tools/build_l10n.py cannot tell them apart")
    return countries, "p" + hashlib.sha1(raw).hexdigest()[:8]


def replace(text, pattern, repl, what, count=None):
    text, n = re.subn(pattern, repl, text)
    if n == 0 or count not in (None, n):
        raise Problem(f"{what}: expected {count or 'at least 1'} match(es), found {n}. Reworded? Update tools/apply_prices.py")
    return text


def edit(root, name, change):
    path = root / name
    text = path.read_text(encoding="utf-8")
    path.write_text(change(text), encoding="utf-8")


def write_prices(root):
    """Rewrites the tree under root in place."""
    countries, version = load(root)
    pro = {lang: countries[cc]["p"]["pro"] for lang, cc in STOREFRONT.items()}
    # The versions change only with a price: a new one, or prices.json again after an earlier change.
    home = (root / HOMES["en"]).read_text(encoding="utf-8")
    bump = bool(partial_change(root)[0]) or re.search(r"\?v=\w+?p[0-9a-f]{8}\b", home)
    for pages_of in (HOMES, SUPPORT):
        for lang, name in pages_of.items():
            edit(root, name, lambda s: replace(s, ELEMENT.format(key="pro"), lambda m: m[1] + money(lang, pro[lang]) + m[4],
                                               f"{name} data-price"))
    for lang, name in HOMES.items():
        edit(root, name, lambda s: replace(s, OFFER, lambda m: m[1] + f"{pro[lang]:.2f}" + m[3], f"{name} Holdings Pro offer", 1))
    for name, lang, prefix in SENTENCES:
        pattern = f"({re.escape(prefix)}){AMOUNT['en' if lang == 'en' else 'other']}"
        edit(root, name, lambda s: replace(s, pattern, lambda m: m[1] + money(lang, pro[lang]), f"{name} “{prefix}”", 1))
    for path in sorted((root / "docs").rglob("*.html")):
        s = path.read_text(encoding="utf-8")
        # One version for every script and stylesheet (the site's own, plus the prices' hash).
        new = re.sub(r"(assets/[\w.-]+\.(?:js|css)\?v=\w+?)(?:p[0-9a-f]{8})?(?![\w])", lambda m: m[1] + version, s)
        if bump and new != s:
            path.write_text(new, encoding="utf-8")

    def tests(s):
        for cc in PINNED:
            s = replace(s, rf'("{cc}": \("[A-Z]{{3}}", \{{"pro": )[\d.]+', lambda m: m[1] + repr(float(countries[cc]["p"]["pro"])),
                        f"tests/test_landing.py OFFICIAL {cc}", 1)
        return s
    edit(root, "tests/test_landing.py", tests)

    built = subprocess.run([sys.executable, str(root / "tools/build_l10n.py")], capture_output=True, text=True)
    if built.returncode:
        raise Problem("tools/build_l10n.py failed:\n" + (built.stderr or built.stdout).strip())


def plan(root):
    """{relative path: (old, new)} of the files to change. Nothing under root is written."""
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp)
        media = shutil.ignore_patterns("*.mp4", "*.webp", "*.png", "*.jpg", "__pycache__")
        for folder in ("docs", "tools", "tests"):
            shutil.copytree(root / folder, copy / folder, ignore=media)
        write_prices(copy)
        changes = {}
        for new in sorted(p for f in ("docs", "tests") for p in (copy / f).rglob("*") if p.is_file() and p.suffix != ".pyc"):
            name = new.relative_to(copy)
            old = root / name
            if not old.exists() or old.read_bytes() != new.read_bytes():
                changes[str(name)] = (old.read_text(encoding="utf-8") if old.exists() else "", new.read_text(encoding="utf-8"))
        return changes


def pages(root):
    """(relative path, language, text) of every page and llms.txt that can name a price."""
    for path in sorted((root / "docs").rglob("*")):
        if path.suffix == ".html" or path.name == "llms.txt":
            folder = path.parent.name
            yield str(path.relative_to(root)), folder if folder in STOREFRONT else "en", path.read_text(encoding="utf-8")


def readable(s):
    """The page without its tags and markdown, keeping the text that attributes show (meta descriptions, alt…)."""
    def attributes(tag):
        return "".join(f"\n{v}\n" for v in re.findall(r'\b(?:content|alt|title|aria-label|data-chip)="([^"]*)"', tag[0]))
    return html.unescape(re.sub(r"<(?!script|/script)[^>]*>", attributes, s)).replace("**", "")


def inconsistencies(root):
    """Prices on disk that are not those of prices.json, whoever should have written them."""
    countries, _ = load(root)
    found = []
    for name, lang, s in pages(root):
        cc = STOREFRONT[lang]
        table = countries[cc]["p"]
        amount = AMOUNT["en" if lang == "en" else "other"]
        for key, value in table.items():
            for m in re.finditer(ELEMENT.format(key=key), s):
                if not same(m[3], money(lang, value)):
                    found.append(f"{name}: {key} reads {m[3]}, {cc} is {money(lang, value)}")
        pro = money(lang, table["pro"])
        # Tags and markdown aside, the first amount in a sentence about Pro is the Pro price.
        text = readable(s)
        for m in re.finditer(rf"\bPro\b(?:(?!\. )[^$€\n\d]){{0,60}}?({amount})", text):
            if not same(m[1], pro):
                found.append(f"{name}: Pro reads {m[1]}, {cc} is {pro}")
        for m in re.finditer(OFFER, s):
            if m[2] != f"{table['pro']:.2f}":
                found.append(f"{name}: Holdings Pro offer reads {m[2]}, {cc} is {table['pro']:.2f}")
        for stray in sorted(set(re.findall(amount, text))):
            if not any(same(stray, money(lang, v)) for v in table.values()):
                found.append(f"{name}: {stray} is not a current price in {cc}")
    return list(dict.fromkeys(found))


def partial_change(root):
    """(changed, unchanged) storefronts, comparing the home pages with prices.json."""
    countries, _ = load(root)
    changed, unchanged = [], []
    for lang, cc in STOREFRONT.items():
        s = (root / "docs" / ("" if lang == "en" else lang) / "index.html").read_text(encoding="utf-8")
        m = re.search(ELEMENT.format(key="pro"), s)
        (unchanged if m and same(m[3], money(lang, countries[cc]["p"]["pro"])) else changed).append(cc)
    return changed, unchanged


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="write nothing; exit 1 if a price is old or inconsistent")
    mode.add_argument("--dry-run", action="store_true", help="write nothing; show the changes")
    ap.add_argument("--expect", action="append", default=[], metavar="CC=PRICE",
                    help="stop unless prices.json has this Pro price for the country (repeatable)")
    ap.add_argument("--allow-partial", action="store_true",
                    help="write even if the Pro price changed in only some of US, IT, ES, FR, DE")
    ap.add_argument("--root", type=Path, default=ROOT, help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    root = args.root
    try:
        countries, _ = load(root)
        for item in args.expect:
            cc, _, value = item.partition("=")
            entry = countries.get(cc.upper())
            try:
                wanted = float(value.replace(",", "."))
            except ValueError:
                raise Problem(f"--expect {item}: write it as CC=PRICE, e.g. IT=29.99")
            if not entry or entry["p"]["pro"] != wanted:
                got = entry["p"]["pro"] if entry else "no such country"
                raise Problem(f"--expect {item}: prices.json has {got}. Run tools/fetch_prices.py again later")
        if args.check:
            # The stale prices are listed even when the pages cannot be rebuilt.
            problems = inconsistencies(root)
            try:
                problems = [f"not up to date: {n}" for n in plan(root)] + problems
            except Problem as e:
                problems.append(f"error: {e}")
            print(*problems or ["prices up to date"], sep="\n")
            return 1 if problems else 0
        changed, unchanged = partial_change(root)
        changes = plan(root)
        if changed and unchanged:
            note = (f"the Pro price changed for {', '.join(changed)} but not for {', '.join(unchanged)}: "
                    "the App Store pages may not be all updated yet")
            if not (args.allow_partial or args.dry_run):
                raise Problem(note + " (--allow-partial to write anyway)")
            print("warning: " + note, file=sys.stderr)
        for name, (old, new) in changes.items():
            if args.dry_run:
                sys.stdout.writelines(difflib.unified_diff(old.splitlines(True), new.splitlines(True), name, name, n=0))
            else:
                (root / name).write_text(new, encoding="utf-8")
                print("written: " + name)
        if not changes:
            print("nothing to change")
        if args.dry_run:
            return 0
        left = inconsistencies(root)
        for line in left:
            print(line, file=sys.stderr)
        return 1 if left else 0
    except Problem as e:
        print(f"error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
