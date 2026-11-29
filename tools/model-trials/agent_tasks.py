"""Tasks for agent_eval.py: small repositories a model must change through tools.

Each task has the starting `files`, the `prompt` given to the model, a `check` script that the
harness runs in the repository afterwards (exit status 0 = pass; the model never sees it), and
`solution` files used only by `agent_eval.py --selftest` to prove that the check can be passed.
"""
import json
import random


def _log():
    """A ~700-line service log with stack traces and a few malformed lines, plus the right answers."""
    rnd = random.Random(7)
    services = ["auth", "billing", "search", "mailer", "gateway"]
    lines, errors, slowest, first_error = [], {}, 0, None
    t = 8 * 3600
    for i in range(640):
        t += rnd.randint(1, 40)
        stamp = "2026-11-03T%02d:%02d:%02d" % (t // 3600 % 24, t // 60 % 60, t % 60)
        svc = rnd.choice(services)
        level = rnd.choices(["INFO", "WARN", "ERROR", "DEBUG"], [70, 12, 9, 9])[0]
        ms = rnd.randint(3, 900) if rnd.random() > 0.02 else rnd.randint(2000, 9000)
        slowest = max(slowest, ms)
        msg = rnd.choice(["request done", "cache miss", "retrying upstream", "user lookup", "queue drained"])
        if level == "ERROR":
            errors[svc] = errors.get(svc, 0) + 1
            first_error = first_error or stamp
            msg = rnd.choice(["upstream timeout", "db connection reset", "invalid token"])
        lines.append(f"{stamp} {level:<5} [{svc}] {msg} ms={ms} req={rnd.randint(1000, 9999)}")
        if level == "ERROR" and rnd.random() < 0.4:  # stack trace lines mention ERROR but are not log records
            lines.append("    Traceback (most recent call last):")
            lines.append(f'      File "/srv/{svc}/handler.py", line {rnd.randint(10, 400)}, in handle')
            lines.append("    RuntimeError: ERROR while handling request ms=99999")
        if i % 97 == 50:
            lines.append("-- log rotated --")
    return "\n".join(lines) + "\n", {"errors_by_service": errors, "slowest_request_ms": slowest,
                                     "first_error_time": first_error}


_LOG, _LOG_TRUTH = _log()

TASKS = []


def task(name, prompt, files, check, solution):
    TASKS.append({"name": name, "prompt": prompt, "files": files, "check": check, "solution": solution})


# ------------------------------------------------------------------ 1. bug fix, plus a sibling bug
task("pager",
     "The tests in tests/ fail. Fix the code so they pass. Then check the other function in the same "
     "file for mistakes of its own and fix those too. Do not change the tests.",
     {"pager.py": '''def paginate(items, page, per_page):
    """Return the items on page `page` (pages are numbered from 1)."""
    start = page * per_page
    return items[start:start + per_page]


def page_count(n_items, per_page):
    """Number of pages needed to show n_items."""
    return n_items // per_page
''',
      "tests/test_pager.py": '''import unittest
from pager import paginate


class T(unittest.TestCase):
    def test_first_page(self):
        self.assertEqual(paginate(list(range(10)), 1, 3), [0, 1, 2])

    def test_last_page(self):
        self.assertEqual(paginate(list(range(10)), 4, 3), [9])


if __name__ == "__main__":
    unittest.main()
'''},
     '''from pager import paginate, page_count
assert paginate(list(range(10)), 1, 3) == [0, 1, 2]
assert paginate(list(range(10)), 2, 3) == [3, 4, 5]
assert paginate(list(range(10)), 4, 3) == [9]
assert page_count(10, 3) == 4, page_count(10, 3)
assert page_count(9, 3) == 3
assert page_count(0, 3) == 0
assert page_count(1, 50) == 1
''',
     {"pager.py": '''def paginate(items, page, per_page):
    start = (page - 1) * per_page
    return items[start:start + per_page]


def page_count(n_items, per_page):
    return -(-n_items // per_page)
'''})

# ------------------------------------------------------------------ 2. rename across files
task("rename",
     "Rename the function `calc` in shop/pricing.py to `line_total` everywhere it is used, in the code "
     "and in the tests. Behaviour must not change and the old name must be gone.",
     {"shop/__init__.py": "",
      "shop/pricing.py": '''def calc(price, qty, discount=0.0):
    """Price of one cart line after a fractional discount."""
    return round(price * qty * (1 - discount), 2)
''',
      "shop/cart.py": '''from shop.pricing import calc


def total(lines):
    return round(sum(calc(p, q) for p, q in lines), 2)
''',
      "shop/report.py": '''from shop import pricing


def summary(lines, discount):
    full = sum(pricing.calc(p, q) for p, q in lines)
    reduced = sum(pricing.calc(p, q, discount) for p, q in lines)
    return {"full": round(full, 2), "saved": round(full - reduced, 2)}
''',
      "tests/test_shop.py": '''import unittest
from shop.pricing import calc
from shop.cart import total


class T(unittest.TestCase):
    def test_calc(self):
        self.assertEqual(calc(2.5, 4), 10.0)

    def test_total(self):
        self.assertEqual(total([(1.0, 2), (0.5, 3)]), 3.5)


if __name__ == "__main__":
    unittest.main()
'''},
     '''import pathlib, re, subprocess, sys
from shop import pricing, cart, report
assert hasattr(pricing, "line_total") and not hasattr(pricing, "calc")
assert pricing.line_total(2.5, 4, 0.1) == 9.0
assert cart.total([(1.0, 2), (0.5, 3)]) == 3.5
assert report.summary([(10.0, 1)], 0.25) == {"full": 10.0, "saved": 2.5}
for p in pathlib.Path(".").rglob("*.py"):
    if p.name != "hidden_check.py":
        assert not re.search(r"\\bcalc\\b", p.read_text()), p
r = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests"], capture_output=True)
assert r.returncode == 0, r.stderr.decode()[-500:]
''',
     {"shop/pricing.py": "def line_total(price, qty, discount=0.0):\n    return round(price * qty * (1 - discount), 2)\n",
      "shop/cart.py": "from shop.pricing import line_total\n\n\ndef total(lines):\n    return round(sum(line_total(p, q) for p, q in lines), 2)\n",
      "shop/report.py": '''from shop import pricing


def summary(lines, discount):
    full = sum(pricing.line_total(p, q) for p, q in lines)
    reduced = sum(pricing.line_total(p, q, discount) for p, q in lines)
    return {"full": round(full, 2), "saved": round(full - reduced, 2)}
''',
      "tests/test_shop.py": '''import unittest
from shop.pricing import line_total
from shop.cart import total


class T(unittest.TestCase):
    def test_line_total(self):
        self.assertEqual(line_total(2.5, 4), 10.0)

    def test_total(self):
        self.assertEqual(total([(1.0, 2), (0.5, 3)]), 3.5)
'''})

# ------------------------------------------------------------------ 3. add a command-line feature
task("cli_json",
     "Add a `--json` flag to wc_tool.py. With it, print one JSON object with the integer keys `lines`, "
     "`words` and `chars` instead of the plain line. Without the flag the output must stay exactly as it "
     "is now. In both modes, if the file does not exist, print a message to stderr and exit with status 2. "
     "The flag may come before or after the file name.",
     {"wc_tool.py": '''import sys


def count(text):
    return len(text.splitlines()), len(text.split()), len(text)


def main():
    path = sys.argv[1]
    lines, words, chars = count(open(path, encoding="utf-8").read())
    print(f"{lines} {words} {chars} {path}")


if __name__ == "__main__":
    main()
''',
      "sample.txt": "one two three\nfour five\n\nsix\n"},
     '''import json, subprocess, sys
def run(*a):
    r = subprocess.run([sys.executable, "wc_tool.py", *a], capture_output=True, text=True)
    return r.returncode, r.stdout.strip(), r.stderr.strip()
assert run("sample.txt") == (0, "4 6 29 sample.txt", ""), run("sample.txt")
for args in (("--json", "sample.txt"), ("sample.txt", "--json")):
    code, out, _ = run(*args)
    assert code == 0 and json.loads(out) == {"lines": 4, "words": 6, "chars": 29}, (args, code, out)
for args in (("nope.txt",), ("--json", "nope.txt")):
    code, out, err = run(*args)
    assert code == 2 and err and not out, (args, code, out, err)
''',
     {"wc_tool.py": '''import json
import sys


def count(text):
    return len(text.splitlines()), len(text.split()), len(text)


def main():
    args = sys.argv[1:]
    as_json = "--json" in args
    path = [a for a in args if a != "--json"][0]
    try:
        text = open(path, encoding="utf-8").read()
    except FileNotFoundError:
        print(f"no such file: {path}", file=sys.stderr)
        sys.exit(2)
    lines, words, chars = count(text)
    if as_json:
        print(json.dumps({"lines": lines, "words": words, "chars": chars}))
    else:
        print(f"{lines} {words} {chars} {path}")


if __name__ == "__main__":
    main()
'''})

# ------------------------------------------------------------------ 4. cause is in another module
task("shared_default",
     "tests/test_orders.py fails. Find the cause and fix it. Do not change the tests.",
     {"inventory.py": '''def add_item(name, qty, stock={}):
    """Add qty of name to stock and return stock. A new stock is started when none is given."""
    stock[name] = stock.get(name, 0) + qty
    return stock
''',
      "orders.py": '''from inventory import add_item


def build(order):
    """Stock needed for one order: a list of (name, qty) pairs."""
    stock = None
    for name, qty in order:
        stock = add_item(name, qty) if stock is None else add_item(name, qty, stock)
    return stock or {}
''',
      "tests/test_orders.py": '''import unittest
from orders import build


class T(unittest.TestCase):
    def test_one(self):
        self.assertEqual(build([("bolt", 2), ("nut", 2), ("bolt", 1)]), {"bolt": 3, "nut": 2})

    def test_two(self):
        self.assertEqual(build([("gear", 1)]), {"gear": 1})

    def test_three(self):
        self.assertEqual(build([("gear", 5)]), {"gear": 5})


if __name__ == "__main__":
    unittest.main()
'''},
     '''from inventory import add_item
from orders import build
assert add_item("a", 1) == {"a": 1}
assert add_item("a", 1) == {"a": 1}
s = {"x": 1}
assert add_item("x", 2, s) is s and s == {"x": 3}
assert build([("gear", 1)]) == {"gear": 1}
assert build([("gear", 5), ("bolt", 1)]) == {"gear": 5, "bolt": 1}
assert build([]) == {}
''',
     {"inventory.py": '''def add_item(name, qty, stock=None):
    if stock is None:
        stock = {}
    stock[name] = stock.get(name, 0) + qty
    return stock
'''})

# ------------------------------------------------------------------ 5. implement from a written spec
task("spec_parser",
     "Implement `parse_line(line)` in csvlite.py following the rules in SPEC.md. tests/ has a few "
     "examples, but SPEC.md is the authority: follow every rule in it.",
     {"SPEC.md": '''# csvlite line format

`parse_line(line)` takes one line without its newline and returns a list of fields.

1. Fields are separated by commas.
2. A field may be wrapped in double quotes. Inside quotes a comma is ordinary text and two double
   quotes (`""`) stand for one literal double quote.
3. Spaces and tabs around an unquoted field are removed. Inside quotes they are kept. Spaces between
   a closing quote and the next comma are ignored.
4. An unquoted field that is empty after trimming is returned as `None`. A quoted empty field (`""`)
   is returned as the empty string.
5. An unquoted field made only of digits, with an optional leading minus sign, is returned as an
   `int`. Quoted fields are always strings.
6. A quote that is never closed, or any text other than spaces between a closing quote and the next
   comma, raises `ValueError`.
7. An empty line returns `[None]`.
''',
      "csvlite.py": 'def parse_line(line):\n    raise NotImplementedError\n',
      "tests/test_csvlite.py": '''import unittest
from csvlite import parse_line


class T(unittest.TestCase):
    def test_plain(self):
        self.assertEqual(parse_line("a, b ,c"), ["a", "b", "c"])

    def test_quoted(self):
        self.assertEqual(parse_line('"x, y",z'), ["x, y", "z"])


if __name__ == "__main__":
    unittest.main()
'''},
     '''from csvlite import parse_line as p
assert p("a, b ,c") == ["a", "b", "c"]
assert p('"x, y",z') == ["x, y", "z"]
assert p('"say ""hi""",1') == ['say "hi"', 1]
assert p('  " keep "  ,x') == [" keep ", "x"]
assert p("a,,b") == ["a", None, "b"]
assert p('a,"",b') == ["a", "", "b"]
assert p("12,-7,\\"12\\",1.5,--2") == [12, -7, "12", "1.5", "--2"]
assert p("") == [None]
assert p("a,") == ["a", None]
assert p(" \\t ") == [None]
for bad in ('"open', '"a"b,c', 'x,"y" z'):
    try:
        p(bad)
    except ValueError:
        continue
    raise AssertionError("no ValueError for %r" % bad)
''',
     {"csvlite.py": '''import re


def parse_line(line):
    out, i, n = [], 0, len(line)
    while True:
        while i < n and line[i] in " \\t":
            i += 1
        if i < n and line[i] == '"':
            i += 1
            buf = []
            while True:
                if i >= n:
                    raise ValueError("unterminated quote")
                if line[i] == '"':
                    if i + 1 < n and line[i + 1] == '"':
                        buf.append('"')
                        i += 2
                        continue
                    i += 1
                    break
                buf.append(line[i])
                i += 1
            while i < n and line[i] in " \\t":
                i += 1
            if i < n and line[i] != ",":
                raise ValueError("text after closing quote")
            out.append("".join(buf))
        else:
            j = line.find(",", i)
            j = n if j < 0 else j
            raw = line[i:j].strip(" \\t")
            i = j
            out.append(None if raw == "" else int(raw) if re.fullmatch(r"-?[0-9]+", raw) else raw)
        if i >= n:
            return out
        i += 1
        if i >= n:
            out.append(None)
            return out
'''})

# ------------------------------------------------------------------ 6. analyse a file too long to read whole
task("log_report",
     "Analyse app.log and write report.json with exactly these keys: `errors_by_service` (an object "
     "mapping each service name to its number of ERROR log records; services with none are left out), "
     "`slowest_request_ms` (the largest ms= value on any log record, as an integer) and "
     "`first_error_time` (the timestamp of the first ERROR record, exactly as written in the log). "
     "A log record is a line that starts with a timestamp; other lines (stack traces, notices) are not "
     "records and must not be counted. The file is too long to read in one go: write a script and run it.",
     {"app.log": _LOG},
     "import json\nwant = json.loads(%r)\ngot = json.load(open('report.json'))\nassert got == want, (got, want)\n"
     % json.dumps(_LOG_TRUTH),
     {"report.json": json.dumps(_LOG_TRUTH)})

# ------------------------------------------------------------------ 7. several requirements at once
task("slugify",
     "Rewrite `slugify(text, max_len=None)` in textutil.py to meet all of these: (1) lower-case the "
     "text; (2) turn accented Latin letters into their plain letters (é -> e, ü -> u); (3) replace every "
     "run of characters that are not a-z or 0-9 with a single hyphen; (4) remove hyphens at the start "
     "and end; (5) when max_len is given and the slug is longer, cut it at the last hyphen that keeps it "
     "within max_len, or hard-cut it at max_len when the first word alone is longer; the result never "
     "ends in a hyphen; (6) text with no usable characters gives the empty string. Keep the tests passing.",
     {"textutil.py": '''def slugify(text, max_len=None):
    return text.lower().replace(" ", "-")
''',
      "tests/test_textutil.py": '''import unittest
from textutil import slugify


class T(unittest.TestCase):
    def test_simple(self):
        self.assertEqual(slugify("Hello World"), "hello-world")

    def test_punct(self):
        self.assertEqual(slugify("  Rock & Roll!  "), "rock-roll")


if __name__ == "__main__":
    unittest.main()
'''},
     '''from textutil import slugify as s
assert s("Hello World") == "hello-world"
assert s("  Rock & Roll!  ") == "rock-roll"
assert s("Crème Brûlée für Zoë") == "creme-brulee-fur-zoe"
assert s("a--b__c  d") == "a-b-c-d"
assert s("!!!") == "" and s("") == ""
assert s("the quick brown fox", 12) == "the-quick", s("the quick brown fox", 12)
assert s("the quick brown fox", 9) == "the-quick"
assert s("the quick brown fox", 10) == "the-quick"
assert s("supercalifragilistic word", 8) == "supercal"
assert s("ab cd", 50) == "ab-cd"
assert s("Version 2.0 (beta)") == "version-2-0-beta"
''',
     {"textutil.py": '''import re
import unicodedata


def slugify(text, max_len=None):
    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    slug = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    if max_len is not None and len(slug) > max_len:
        cut = slug[:max_len + 1].rfind("-")
        slug = slug[:cut] if cut > 0 else slug[:max_len]
    return slug.strip("-")
'''})

# ------------------------------------------------------------------ 8. two unrelated bugs behind one test run
task("two_bugs",
     "Running the tests gives failures and errors. Make all of them pass without changing the tests or "
     "settings.ini.",
     {"settings.ini": "[client]\ntimeout = 30\nmax_delay = 20\nbase_delay = 0.5\n",
      "config.py": '''import configparser


def load(path="settings.ini"):
    cp = configparser.ConfigParser()
    cp.read(path)
    return dict(cp["client"])
''',
      "client.py": '''from config import load


def should_abort(elapsed, path="settings.ini"):
    """True when a request has run longer than the configured timeout (seconds)."""
    return elapsed > load(path)["timeout"]


def backoff(attempt, path="settings.ini"):
    """Seconds to wait before retry number `attempt` (0-based): base_delay doubled each time, never above max_delay."""
    cfg = load(path)
    return float(cfg["base_delay"]) * 2 ** attempt
''',
      "tests/test_client.py": '''import unittest
from client import should_abort, backoff


class T(unittest.TestCase):
    def test_abort(self):
        self.assertTrue(should_abort(31))
        self.assertFalse(should_abort(29.5))

    def test_backoff_grows(self):
        self.assertEqual(backoff(0), 0.5)
        self.assertEqual(backoff(3), 4.0)

    def test_backoff_capped(self):
        self.assertEqual(backoff(10), 20.0)


if __name__ == "__main__":
    unittest.main()
'''},
     '''import pathlib
from client import should_abort, backoff
assert pathlib.Path("settings.ini").read_text() == "[client]\\ntimeout = 30\\nmax_delay = 20\\nbase_delay = 0.5\\n"
assert should_abort(31) is True and should_abort(30) is False and should_abort(29.5) is False
assert [backoff(i) for i in (0, 1, 3, 5, 6, 10, 40)] == [0.5, 1.0, 4.0, 16.0, 20.0, 20.0, 20.0]
pathlib.Path("other.ini").write_text("[client]\\ntimeout = 2.5\\nmax_delay = 3\\nbase_delay = 1\\n")
assert should_abort(2.6, "other.ini") and not should_abort(2.4, "other.ini")
assert backoff(4, "other.ini") == 3.0
''',
     {"client.py": '''from config import load


def should_abort(elapsed, path="settings.ini"):
    return elapsed > float(load(path)["timeout"])


def backoff(attempt, path="settings.ini"):
    cfg = load(path)
    return min(float(cfg["base_delay"]) * 2 ** attempt, float(cfg["max_delay"]))
'''})
