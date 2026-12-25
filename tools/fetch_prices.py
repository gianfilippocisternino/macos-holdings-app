#!/usr/bin/env python3
"""Builds docs/assets/prices.json: Holdings in-app prices for every App Store country.

Run by hand when prices change (not at page load: the site never calls Apple or any
geolocation service). Source: the public App Store product page of each storefront
(apps.apple.com/<cc>/app/id6771145916), which lists the in-app purchases with the
price Apple charges in that country, plus the storefront currency. It also embeds a
time zone → country table (from the system tz database) that the landing uses to
pick the visitor's country without asking anyone.

    python3 tools/fetch_prices.py            # writes docs/assets/prices.json
"""
import concurrent.futures
import datetime
import http.client
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request

APP_ID = "6771145916"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "docs", "assets", "prices.json")
ZONEINFO = "/usr/share/zoneinfo"

# App Store display names (EN, IT, ES, FR and DE localizations) → product key.
PRODUCTS = {
    "Holdings Pro": "pro",
    "1 AI analysis": "c1", "1 analisi IA": "c1",
    "3 AI analyses": "c3", "3 analisi IA": "c3",
    "5 AI analyses": "c5", "5 analisi IA": "c5",
    "10 AI analyses": "c10", "10 analisi IA": "c10",
    "AI Analysis Monthly": "monthly", "Analisi IA mensile": "monthly",
    "AI Analysis Yearly": "yearly", "Analisi IA annuale": "yearly",
    "1 análisis IA": "c1", "3 análisis IA": "c3", "5 análisis IA": "c5", "10 análisis IA": "c10",
    "Análisis IA mensual": "monthly", "Análisis IA anual": "yearly",
    "1 analyse IA": "c1", "3 analyses IA": "c3", "5 analyses IA": "c5", "10 analyses IA": "c10",
    "Analyse IA mensuelle": "monthly", "Analyse IA annuelle": "yearly",
    "1 KI-Analyse": "c1", "3 KI-Analysen": "c3", "5 KI-Analysen": "c5", "10 KI-Analysen": "c10",
    "KI-Analyse monatlich": "monthly", "KI-Analyse jährlich": "yearly",
}
# Territories without their own App Store, billed by the storefront they belong to.
ALIASES = {
    "LI": "CH", "MC": "FR", "SM": "IT", "VA": "IT", "AD": "ES", "AX": "FI",
    "FO": "DK", "GL": "DK", "GG": "GB", "JE": "GB", "IM": "GB", "GI": "GB",
    "PR": "US", "GU": "US", "VI": "US", "AS": "US", "MP": "US", "UM": "US",
    "RE": "FR", "GP": "FR", "MQ": "FR", "GF": "FR", "YT": "FR", "PF": "FR",
    "NC": "FR", "BL": "FR", "MF": "FR", "PM": "FR", "WF": "FR",
    "AW": "NL", "CW": "NL", "SX": "NL", "BQ": "NL",
    "SJ": "NO", "BV": "NO",
}
KEYS = ["pro", "c1", "c3", "c5", "c10", "monthly", "yearly"]

PAIR = re.compile(r'\{"\$kind":"textPair","leadingText":"((?:[^"\\]|\\.)*)","trailingText":"((?:[^"\\]|\\.)*)"')
CURRENCY = re.compile(r'"offers":\{"@type":"Offer","price":[^,]*,"priceCurrency":"([A-Z]{3})"')


def parse_amount(text):
    """'CHF 4.00' → 4.0, '2,99 €' → 2.99, '¥3,000' → 3000, 'Rp 59ribu' → 59000.

    The last separator is decimal only when exactly two digits follow it (no App
    Store currency has three decimals); otherwise separators group thousands.
    """
    m = re.search(r"\d[\d.,\u00a0\u202f' ]*", text)
    if not m:
        raise ValueError(f"no amount in {text!r}")
    raw = re.sub(r"[\u00a0\u202f' ]", "", m.group(0)).rstrip(".,")
    # Indonesia abbreviates thousands/millions after the number ("Rp 59ribu", "Rp 1,2jt").
    suffix = text[m.end():].strip().lower()
    scale = 1_000 if suffix.startswith(("ribu", "rb")) else 1_000_000 if suffix.startswith(("juta", "jt")) else 1
    last = max(raw.rfind("."), raw.rfind(","))
    # Before an abbreviation a single digit is a decimal too ("1,2jt" = 1.2 million, not 12 million).
    if last != -1 and (len(raw) - last - 1 == 2 or (scale > 1 and len(raw) - last - 1 == 1)):
        whole, cents = raw[:last], raw[last + 1:]
    else:
        whole, cents = raw, ""
    whole = re.sub(r"[.,]", "", whole)
    value = float(f"{whole}.{cents}" if cents else whole)
    return round(value * scale, 2)


def parse_page(html):
    """Returns (currency, {key: amount}) or None when the page has no Holdings IAP list."""
    cur = CURRENCY.search(html)
    prices = {}
    for name, price in PAIR.findall(html):
        key = PRODUCTS.get(json.loads(f'"{name}"'))
        if key and key not in prices:
            prices[key] = parse_amount(json.loads(f'"{price}"'))
    if not cur or set(prices) != set(KEYS):
        return None
    if not (prices["c1"] < prices["c3"] < prices["c5"] < prices["c10"] and prices["monthly"] < prices["yearly"]):
        raise ValueError(f"implausible prices {prices}")
    return cur.group(1), {k: prices[k] for k in KEYS}


def fetch(cc):
    """Returns (cc, result, fetched): result is None when cc has no Holdings storefront;
    fetched is False when the page could not be downloaded (network error, throttling)
    or could not be parsed, so main() refuses to write a table without that country."""
    url = f"https://apps.apple.com/{cc}/app/id{APP_ID}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Macintosh) prices-sync"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                # A storefront that does not exist redirects elsewhere: keep only exact hits.
                if f"/{cc}/" not in r.geturl():
                    return cc, None, True
                html = r.read().decode("utf-8", "replace")
            try:
                return cc, parse_page(html), True
            except ValueError as e:
                print(f"warning: {cc} not parsed ({e})", file=sys.stderr)
                return cc, None, False
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return cc, None, True
            time.sleep(2 + attempt * 3)
        # URLError, timeouts and connection resets while reading (OSError), truncated bodies (HTTPException)
        except (OSError, http.client.HTTPException):
            time.sleep(2 + attempt * 3)
    print(f"warning: {cc} not fetched", file=sys.stderr)
    return cc, None, False


def zone_table():
    """IANA zone (and its old aliases) → ISO country, for every country, also those without
    prices: a zone that names an unsold country must stop the guess, not fall back to the
    browser language (en-US in China is not the US)."""
    zones = {}
    with open(os.path.join(ZONEINFO, "zone.tab")) as f:
        for line in f:
            if line.startswith("#") or not line.strip():
                continue
            cc, _, tz = line.split("\t")[:3]
            zones[tz.strip()] = cc.upper()
    # Browsers (ICU) still report some pre-2020 names: map each alias to its target's country.
    aliases = {
        "Asia/Calcutta": "Asia/Kolkata", "Asia/Katmandu": "Asia/Kathmandu",
        "Asia/Saigon": "Asia/Ho_Chi_Minh", "Asia/Rangoon": "Asia/Yangon",
        "Europe/Kiev": "Europe/Kyiv", "America/Buenos_Aires": "America/Argentina/Buenos_Aires",
        "Atlantic/Faeroe": "Atlantic/Faroe", "Pacific/Truk": "Pacific/Chuuk",
        "Asia/Dacca": "Asia/Dhaka", "Asia/Ulan_Bator": "Asia/Ulaanbaatar",
        "America/Godthab": "America/Nuuk", "Pacific/Ponape": "Pacific/Pohnpei",
        "US/Eastern": "America/New_York", "US/Central": "America/Chicago",
        "US/Mountain": "America/Denver", "US/Pacific": "America/Los_Angeles",
        "Europe/Belfast": "Europe/London", "GB": "Europe/London",
        "Asia/Istanbul": "Europe/Istanbul", "Australia/ACT": "Australia/Sydney",
        "Australia/NSW": "Australia/Sydney", "Canada/Eastern": "America/Toronto",
        # ICU still uses these as canonical names (Intl.supportedValuesOf('timeZone')).
        "Africa/Asmera": "Africa/Asmara", "Pacific/Enderbury": "Pacific/Kanton",
        "America/Cordoba": "America/Argentina/Cordoba", "America/Catamarca": "America/Argentina/Catamarca",
        "America/Jujuy": "America/Argentina/Jujuy", "America/Mendoza": "America/Argentina/Mendoza",
        "America/Indianapolis": "America/Indiana/Indianapolis", "America/Louisville": "America/Kentucky/Louisville",
        "America/Coral_Harbour": "America/Atikokan",
    }
    for alias, target in aliases.items():
        if target in zones:
            zones[alias] = zones[target]
    return dict(sorted(zones.items()))


def previous_countries(countries):
    """The newest committed table with another Italian Pro price (the base price) than the new one,
    so that a run after the change has been committed still compares with the prices before it.
    Without one, the committed table; the file on disk if git cannot tell."""
    path = os.path.relpath(OUT, ROOT)

    def git(*args):
        return subprocess.run(["git", "-C", ROOT, *args], capture_output=True, text=True, check=True).stdout

    try:
        for commit in git("log", "--format=%H", "--", path).split():
            table = json.loads(git("show", f"{commit}:{path}"))["countries"]
            if table["IT"]["p"]["pro"] != countries["IT"]["p"]["pro"]:
                return table
        return json.loads(git("show", "HEAD:" + path))["countries"]
    except (OSError, subprocess.CalledProcessError):
        try:
            with open(OUT, encoding="utf-8") as f:
                return json.load(f)["countries"]
        except OSError:
            return {}


def report_pro(previous, countries):
    """After a price change the store pages update at different times: names the countries left behind."""
    both = sorted(set(previous) & set(countries))
    old = [cc for cc in both if countries[cc]["p"]["pro"] == previous[cc]["p"]["pro"]]
    if len(old) == len(both):
        print("Pro price: unchanged in every country")
    elif old:
        print(f"warning: {len(old)} countries still have the previous Pro price: "
              + ", ".join(f"{cc} {countries[cc]['p']['pro']}" for cc in old), file=sys.stderr)
    else:
        print("Pro price: changed in every country")


def main():
    with open(os.path.join(ZONEINFO, "iso3166.tab")) as f:
        codes = sorted({l.split("\t")[0].lower() for l in f if l.strip() and not l.startswith("#")})
    countries, failed = {}, []
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        for cc, result, fetched in pool.map(fetch, codes):
            if not fetched:
                failed.append(cc.upper())
            elif result:
                currency, prices = result
                countries[cc.upper()] = {"cur": currency, "p": prices}
    if failed:
        sys.exit(f"error: {', '.join(failed)} not fetched, refusing to write a partial table (run again)")
    for must in ("IT", "US", "CH", "ES", "FR", "DE"):  # ES, FR and DE: tools/build_l10n.py needs them
        if must not in countries:
            sys.exit(f"error: {must} missing, refusing to write a partial table")
    data = {
        "source": f"App Store product pages (apps.apple.com/<country>/app/id{APP_ID})",
        "updated": datetime.date.today().isoformat(),
        "products": KEYS,
        "countries": dict(sorted(countries.items())),
        "aliases": {a: t for a, t in sorted(ALIASES.items()) if t in countries},
        "zones": zone_table(),
    }
    previous = previous_countries(data["countries"])
    with open(OUT, "w") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
        f.write("\n")
    print(f"{len(countries)} countries, {len(data['zones'])} zones → {OUT}")
    report_pro(previous, data["countries"])


if __name__ == "__main__":
    main()
