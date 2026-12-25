"""tools/apply_prices.py on a temporary copy of the site, with made-up prices.

Run: python3 -m unittest discover -s tests
"""
import contextlib
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
try:
    import apply_prices as ap
    import fetch_prices
finally:
    sys.path.pop(0)

# Never a real price: nothing here may pass for one. 19.99 stays the Italian price of 10 analyses.
FAKE = {"US": 31.11, "IT": 32.22, "ES": 33.33, "FR": 34.44, "DE": 35.55, "CH": 36.66}


def snapshot(root):
    return {str(p.relative_to(root)): p.read_bytes() for f in ("docs", "tests", "tools")
            for p in (root / f).rglob("*") if p.is_file() and "__pycache__" not in p.parts}


def set_pro(root, prices):
    path = root / "docs/assets/prices.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    for cc, value in prices.items():
        data["countries"][cc]["p"]["pro"] = value
    path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")


class ApplyPricesTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for folder in ("docs", "tools", "tests"):
            shutil.copytree(ROOT / folder, self.root / folder,
                            ignore=shutil.ignore_patterns("*.mp4", "*.webp", "*.png", "*.jpg", "__pycache__"))

    def run_tool(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = ap.main([*args, "--root", str(self.root)])
        return code, out.getvalue(), err.getvalue()

    def read(self, name):
        return (self.root / name).read_text(encoding="utf-8")

    def test_new_price_reaches_every_static_point_and_credits_stay(self):
        before = {n: self.read(n) for n in ("docs/it/index.html", "docs/index.html")}
        set_pro(self.root, FAKE)
        code, out, _ = self.run_tool("--check")
        self.assertEqual(code, 1)
        self.assertIn("docs/llms.txt", out)

        code, _, err = self.run_tool("--expect", "IT=32.22")
        self.assertEqual((code, err), (0, ""))
        for lang, folder, text in (("en", "", "$31.11"), ("it", "it/", "32,22 €"), ("es", "es/", "33,33\u00a0€"),
                                   ("fr", "fr/", "34,44\u00a0€"), ("de", "de/", "35,55\u00a0€")):
            s = self.read(f"docs/{folder}index.html")
            spans = re.findall(r'data-price="pro">([^<]*)<', s)
            self.assertGreaterEqual(len(spans), 3, lang)
            self.assertEqual(set(spans), {text}, lang)
            number = re.search(r"\d+[.,]\d\d", text)[0].replace(",", ".")
            self.assertRegex(s, rf'"price": "{number}"', lang)
            self.assertGreaterEqual(s.replace("\u00a0", " ").count(text.replace("\u00a0", " ")), len(spans) + 1, lang)  # the FAQ too
        for name, text in (("docs/support.html", "$31.11"), ("docs/it/supporto.html", "32,22 €"),
                           ("docs/de/support.html", "35,55\u00a0€")):
            s = self.read(name)
            self.assertEqual(set(re.findall(r'data-price="pro">([^<]*)<', s)), {text}, name)
            self.assertEqual(s.replace("\u00a0", " ").count(text.replace("\u00a0", " ")), 2, name)  # text and JSON-LD
        self.assertIn("**Holdings Pro**: $31.11 one-time", self.read("docs/llms.txt"))
        self.assertIn("una tantum da 32,22 €", self.read("docs/it/llms.txt"))
        for cc in ("IT", "US", "CH"):
            self.assertRegex(self.read("tests/test_landing.py"), rf'"{cc}": \("[A-Z]{{3}}", \{{"pro": {FAKE[cc]},')
        for name, old in before.items():
            new = self.read(name)
            for key in ("c1", "c3", "c5", "c10", "monthly", "yearly"):
                pattern = rf'data-price="{key}">[^<]*<'
                self.assertEqual(re.findall(pattern, new), re.findall(pattern, old), (name, key))
            # Only the version and the lines about Pro differ.
            strip = lambda s: re.sub(r"\?v=\w+", "", s)
            for a, b in zip(strip(old).splitlines(), strip(new).splitlines()):
                if a != b:
                    self.assertIn("Pro", a + " ".join(re.findall(r'data-price="\w+"', a)).replace("pro", "Pro"), name)
        self.assertIn("10 a 19,99 €", self.read("docs/it/llms.txt"))  # same amount as the old Pro price
        self.assertNotIn("19.99", re.search(r'"Holdings Pro", "price": "[^"]*"', self.read("docs/it/index.html"))[0])
        self.assertEqual(self.run_tool("--check")[:2], (0, "prices up to date\n"))

        done = snapshot(self.root)
        code, out, _ = self.run_tool()
        self.assertEqual((code, out), (0, "nothing to change\n"))
        self.assertEqual(snapshot(self.root), done)

        # The whole suite of the site agrees with the new prices.
        run = subprocess.run([sys.executable, "-m", "unittest", "test_landing"], cwd=self.root / "tests",
                             capture_output=True, text=True)
        media = ("assets/", "screenshots", "not found", ".webp", ".png", ".mp4", "self.VIDEO")  # not copied here
        failures = [b for b in run.stderr.split("=" * 70)[1:] if not any(m in b for m in media)]
        self.assertEqual(failures, [])

    def test_cached_prices_json_is_busted_on_every_later_change(self):
        version = lambda: re.search(r"prices\.js\?v=(\w+)", self.read("docs/index.html"))[1]
        first = version()
        self.assertEqual(self.run_tool()[:2], (0, "nothing to change\n"))  # no price change, no churn
        set_pro(self.root, FAKE)
        self.assertEqual(self.run_tool()[0], 0)
        second = version()
        self.assertNotEqual(second, first)
        set_pro(self.root, {"JP": 1234})  # another country catches up later: no static price changes
        self.assertEqual(self.run_tool()[0], 0)
        self.assertNotIn(version(), (first, second))
        self.assertEqual(len(version()), len(second))

    def test_dry_run_and_check_write_nothing(self):
        set_pro(self.root, FAKE)
        before = snapshot(self.root)
        code, out, _ = self.run_tool("--dry-run")
        self.assertEqual(code, 0)
        self.assertIn('data-price="pro">32,22 €', out)
        self.assertEqual(self.run_tool("--check")[0], 1)
        self.assertEqual(snapshot(self.root), before)

    def test_refuses_a_price_that_is_not_the_expected_one(self):
        before = snapshot(self.root)
        code, _, err = self.run_tool("--expect", "IT=32.22")
        self.assertEqual(code, 1)
        self.assertIn("prices.json has", err)
        self.assertEqual(snapshot(self.root), before)

    def test_refuses_a_change_seen_in_only_some_page_countries(self):
        set_pro(self.root, {"IT": 32.22})
        before = snapshot(self.root)
        code, _, err = self.run_tool()
        self.assertEqual(code, 1)
        self.assertIn("changed for IT but not for US, ES, FR, DE", err)
        self.assertEqual(snapshot(self.root), before)
        self.assertEqual(self.run_tool("--allow-partial")[0], 0)

    def test_check_finds_a_stale_price_left_in_prose(self):
        set_pro(self.root, FAKE)
        self.assertEqual(self.run_tool()[0], 0)
        path = self.root / "docs/support.html"
        path.write_text(path.read_text(encoding="utf-8").replace("</body>", "<p>Holdings Pro costs $19.99.</p></body>"), encoding="utf-8")
        code, out, _ = self.run_tool("--check")
        self.assertEqual(code, 1)
        self.assertIn("docs/support.html: Pro reads $19.99", out)

    def test_check_finds_a_stale_price_left_in_an_attribute(self):
        # Regression: tags were dropped with their attributes, so --check passed a stale meta description.
        path = self.root / "docs/it/privacy.html"
        path.write_text(path.read_text(encoding="utf-8").replace(
            "</head>", '<meta name="description" content="Holdings Pro a 22,99 €"></head>'), encoding="utf-8")
        code, out, _ = self.run_tool("--check")
        self.assertEqual(code, 1)
        self.assertIn("docs/it/privacy.html: Pro reads 22,99 €", out)

    def test_two_us_products_at_one_price_stop_the_translation_build(self):
        # Regression: build_l10n.py kept only one of the two products for that amount.
        path = self.root / "docs/assets/prices.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["countries"]["US"]["p"]["pro"] = data["countries"]["US"]["p"]["c10"]
        path.write_text(json.dumps(data), encoding="utf-8")
        run = subprocess.run([sys.executable, str(self.root / "tools/build_l10n.py"), "--check"], capture_output=True, text=True)
        self.assertEqual(run.returncode, 1)
        self.assertIn("cost the same", run.stderr)

    def test_reworded_sentence_stops_without_writing(self):
        set_pro(self.root, FAKE)
        path = self.root / "docs/llms.txt"
        path.write_text(path.read_text(encoding="utf-8").replace("**Holdings Pro**: ", "**Pro**: "), encoding="utf-8")
        before = snapshot(self.root)
        code, _, err = self.run_tool()
        self.assertEqual(code, 1)
        self.assertIn("Reworded?", err)
        self.assertEqual(snapshot(self.root), before)

    def test_site_on_disk_is_consistent(self):
        self.assertEqual(ap.inconsistencies(ROOT), [])


class PreviousProPriceTests(unittest.TestCase):
    def report(self, previous, current):
        out, err = io.StringIO(), io.StringIO()
        table = lambda prices: {cc: {"p": {"pro": v}} for cc, v in prices.items()}
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            fetch_prices.report_pro(table(previous), table(current))
        return out.getvalue() + err.getvalue()

    def test_countries_left_behind_are_named(self):
        said = self.report({"IT": 1.0, "US": 1.0, "DE": 2.0}, {"IT": 3.0, "US": 1.0, "DE": 2.0})
        self.assertIn("2 countries still have the previous Pro price: DE 2.0, US 1.0", said)
        self.assertIn("unchanged in every country", self.report({"IT": 1.0}, {"IT": 1.0}))
        self.assertIn("changed in every country", self.report({"IT": 1.0}, {"IT": 3.0}))

    def previous(self, history, italy):
        """previous_countries() over committed Italian Pro prices, newest first."""
        def git(cmd, **_):
            if "log" in cmd:
                return mock.Mock(stdout="\n".join(str(i) for i in range(len(history))))
            commit = cmd[-1].split(":")[0]
            i = 0 if commit == "HEAD" else int(commit)
            return mock.Mock(stdout=json.dumps({"countries": {"IT": {"p": {"pro": history[i]}}, "n": i}}))
        with mock.patch.object(fetch_prices.subprocess, "run", side_effect=git):
            return fetch_prices.previous_countries({"IT": {"p": {"pro": italy}}})["n"]

    def test_compares_with_the_committed_table_not_the_last_download(self):
        self.assertEqual(self.previous([1.0, 1.0], 3.0), 0)
        self.assertEqual(self.previous([1.0, 1.0], 1.0), 0)  # nothing changed: the committed table

    def test_compares_with_the_prices_before_the_change_after_it_is_committed(self):
        # Regression: once committed, the updated countries were reported as still at the previous price.
        self.assertEqual(self.previous([3.0, 3.0, 1.0, 1.0], 3.0), 2)

if __name__ == "__main__":
    unittest.main()
