#!/usr/bin/env python3
"""Small quality suite for local models behind an OpenAI-compatible API. Stdlib only.

usage: quality.py NAME BASE_URL MODEL OUT.json      run the suite
       quality.py --selftest                        check the hidden tests against reference code
Sections: code (run against hidden asserts), tools (tool-call choice and arguments),
needles (facts planted in a long context), extract (JSON extraction from messy text).
"""
import glob
import json
import os
import re
import subprocess
import sys
import sysconfig
import tempfile
import time
import urllib.request

# ---------------------------------------------------------------- code tasks
CODE = [
 ("merge_intervals", "Write `merge_intervals(intervals)` taking a list of [start, end] lists (any order) and returning the merged, sorted list of [start, end] lists. Touching intervals such as [1,2] and [2,3] merge.",
  "def merge_intervals(intervals):\n    out=[]\n    for s,e in sorted(intervals):\n        if out and s<=out[-1][1]: out[-1][1]=max(out[-1][1],e)\n        else: out.append([s,e])\n    return out\n",
  "assert merge_intervals([[1,3],[2,6],[8,10],[15,18]])==[[1,6],[8,10],[15,18]]\nassert merge_intervals([[5,7],[1,2],[2,3]])==[[1,3],[5,7]]\nassert merge_intervals([])==[]\nassert merge_intervals([[1,10],[2,3],[4,5]])==[[1,10]]\n"),
 ("roman_to_int", "Write `roman_to_int(s)` converting a Roman numeral string to an int. Raise ValueError for an empty string, for characters that are not Roman numerals, and for non-canonical forms such as 'IIII', 'VV', 'IC' or 'IXI' (a numeral is canonical only if converting the result back to Roman gives the same string). Valid range is 1..3999.",
  "def roman_to_int(s):\n    v={'I':1,'V':5,'X':10,'L':50,'C':100,'D':500,'M':1000}\n    if not s or any(c not in v for c in s): raise ValueError(s)\n    t=0\n    for i,c in enumerate(s):\n        if i+1<len(s) and v[c]<v[s[i+1]]: t-=v[c]\n        else: t+=v[c]\n    n=t; r=''\n    for val,sym in [(1000,'M'),(900,'CM'),(500,'D'),(400,'CD'),(100,'C'),(90,'XC'),(50,'L'),(40,'XL'),(10,'X'),(9,'IX'),(5,'V'),(4,'IV'),(1,'I')]:\n        while n>=val: r+=sym; n-=val\n    if r!=s or not 1<=t<=3999: raise ValueError(s)\n    return t\n",
  "assert roman_to_int('MCMXCIV')==1994\nassert roman_to_int('XLII')==42\nassert roman_to_int('MMMCMXCIX')==3999\nfor bad in ['','IIII','VV','IC','IXI','ABC','iv']:\n    try:\n        roman_to_int(bad); raise AssertionError(bad)\n    except ValueError: pass\n"),
 ("topo_sort", "Write `topo_sort(graph)` where graph is a dict mapping each node to a list of nodes it depends on (dependencies may be nodes that are not keys). Return a list of all nodes with every dependency before its dependents. Raise ValueError if there is a cycle.",
  "def topo_sort(graph):\n    out=[];state={}\n    def visit(n):\n        if state.get(n)==2: return\n        if state.get(n)==1: raise ValueError('cycle')\n        state[n]=1\n        for d in graph.get(n,[]): visit(d)\n        state[n]=2; out.append(n)\n    for n in list(graph): visit(n)\n    return out\n",
  "g={'app':['lib','util'],'lib':['core'],'util':['core'],'core':[]}\nr=topo_sort(g)\nassert sorted(r)==['app','core','lib','util']\nfor n,ds in g.items():\n    for d in ds: assert r.index(d)<r.index(n)\nr=topo_sort({'a':['b']})\nassert r==['b','a']\ntry:\n    topo_sort({'a':['b'],'b':['c'],'c':['a']}); raise AssertionError('cycle')\nexcept ValueError: pass\nassert topo_sort({})==[]\n"),
 ("calc", "Write `calc(expr)` that evaluates an arithmetic expression string containing non-negative decimal numbers (integers or decimals like 2.5), the operators + - * /, parentheses, unary minus, and arbitrary spaces. Use normal precedence and left associativity. Return a float. Do not use eval, exec or ast. Raise ValueError for malformed input, and ZeroDivisionError for division by zero.",
  "def calc(expr):\n    import re\n    toks=re.findall(r'\\d+\\.\\d+|\\d+|[-+*/()]',expr)\n    if ''.join(toks)!=expr.replace(' ',''): raise ValueError(expr)\n    pos=[0]\n    def peek(): return toks[pos[0]] if pos[0]<len(toks) else None\n    def nxt():\n        t=peek(); pos[0]+=1; return t\n    def atom():\n        t=nxt()\n        if t is None: raise ValueError(expr)\n        if t=='-': return -atom()\n        if t=='(':\n            v=add()\n            if nxt()!=')': raise ValueError(expr)\n            return v\n        if t[0].isdigit(): return float(t)\n        raise ValueError(expr)\n    def mul():\n        v=atom()\n        while peek() in ('*','/'):\n            o=nxt(); r=atom()\n            v=v*r if o=='*' else v/r\n        return v\n    def add():\n        v=mul()\n        while peek() in ('+','-'):\n            o=nxt(); r=mul()\n            v=v+r if o=='+' else v-r\n        return v\n    v=add()\n    if peek() is not None: raise ValueError(expr)\n    return float(v)\n",
  "assert calc('1 + 2 * 3')==7.0\nassert calc('(1+2)*3')==9.0\nassert calc('-4 + 10 / 4')==-1.5\nassert calc('2 * -(3 - 5)')==4.0\nassert calc('8/2/2')==2.0\nassert abs(calc('2.5*4 - 0.5')-9.5)<1e-9\nfor bad in ['1 +','(1+2','2 ** 3 x','']:\n    try:\n        calc(bad); raise AssertionError(bad)\n    except ValueError: pass\ntry:\n    calc('1/0'); raise AssertionError('zero')\nexcept ZeroDivisionError: pass\n"),
 ("human_bytes", "Write `human_bytes(n)` formatting a non-negative integer byte count using binary units B, KiB, MiB, GiB, TiB. Below 1024 return e.g. '512 B'. Otherwise use the largest unit that gives a value >= 1, with exactly one decimal place, e.g. 1536 -> '1.5 KiB', 1048576 -> '1.0 MiB'. Values beyond TiB stay in TiB. Raise ValueError for negative input.",
  "def human_bytes(n):\n    if n<0: raise ValueError(n)\n    if n<1024: return '%d B'%n\n    v=float(n)\n    for u in ['KiB','MiB','GiB','TiB']:\n        v/=1024\n        if v<1024 or u=='TiB': return '%.1f %s'%(v,u)\n",
  "assert human_bytes(0)=='0 B'\nassert human_bytes(1023)=='1023 B'\nassert human_bytes(1024)=='1.0 KiB'\nassert human_bytes(1536)=='1.5 KiB'\nassert human_bytes(1048576)=='1.0 MiB'\nassert human_bytes(5*1024**3)=='5.0 GiB'\nassert human_bytes(2048*1024**4)=='2048.0 TiB'\ntry:\n    human_bytes(-1); raise AssertionError('neg')\nexcept ValueError: pass\n"),
 ("flatten", "Write `flatten(d, sep='.')` that flattens a nested dict into a single-level dict with keys joined by sep. Lists are flattened using the element index as the key part. Empty dicts and empty lists are kept as values. Example: {'a': {'b': 1, 'c': [10, {'d': 2}]}, 'e': {}} -> {'a.b': 1, 'a.c.0': 10, 'a.c.1.d': 2, 'e': {}}.",
  "def flatten(d, sep='.'):\n    out={}\n    def rec(v,p):\n        if isinstance(v,dict) and v:\n            for k,x in v.items(): rec(x,p+[str(k)])\n        elif isinstance(v,list) and v:\n            for i,x in enumerate(v): rec(x,p+[str(i)])\n        else: out[sep.join(p)]=v\n    for k,x in d.items(): rec(x,[str(k)])\n    return out\n",
  "assert flatten({'a': {'b': 1, 'c': [10, {'d': 2}]}, 'e': {}})=={'a.b': 1, 'a.c.0': 10, 'a.c.1.d': 2, 'e': {}}\nassert flatten({'x': {'y': {'z': None}}}, sep='/')=={'x/y/z': None}\nassert flatten({})=={}\nassert flatten({'l': []})=={'l': []}\n"),
 ("iso_duration", "Write `iso_duration_seconds(s)` parsing an ISO 8601 duration with only weeks, days, hours, minutes and seconds (e.g. 'P1DT2H3M4S', 'PT90M', 'P2W', 'PT0.5S') and returning total seconds as a float. Raise ValueError for invalid strings, including 'P', 'PT', a missing 'P', components out of order, or time components without the 'T'.",
  "def iso_duration_seconds(s):\n    import re\n    m=re.fullmatch(r'P(?:(\\d+(?:\\.\\d+)?)W)?(?:(\\d+(?:\\.\\d+)?)D)?(?:T(?:(\\d+(?:\\.\\d+)?)H)?(?:(\\d+(?:\\.\\d+)?)M)?(?:(\\d+(?:\\.\\d+)?)S)?)?',s)\n    if not m or not any(m.groups()) or s.endswith('T'): raise ValueError(s)\n    w,d,h,mi,se=[float(x) if x else 0.0 for x in m.groups()]\n    return w*604800+d*86400+h*3600+mi*60+se\n",
  "assert iso_duration_seconds('P1DT2H3M4S')==93784.0\nassert iso_duration_seconds('PT90M')==5400.0\nassert iso_duration_seconds('P2W')==1209600.0\nassert iso_duration_seconds('PT0.5S')==0.5\nfor bad in ['P','PT','1D','PT1M2H','P1H','']:\n    try:\n        iso_duration_seconds(bad); raise AssertionError(bad)\n    except ValueError: pass\n"),
 ("wrap", "Write `wrap(text, width)` that splits text on whitespace and returns a list of lines, each at most width characters, packing as many words per line as fit with single spaces. A word longer than width is split into chunks of exactly width characters (the last chunk may be shorter and can share its line with following words). Empty or all-whitespace text returns [].",
  "def wrap(text,width):\n    lines=[];cur=''\n    for w in text.split():\n        while len(w)>width:\n            if cur: lines.append(cur); cur=''\n            lines.append(w[:width]); w=w[width:]\n        if not w: continue\n        if not cur: cur=w\n        elif len(cur)+1+len(w)<=width: cur+=' '+w\n        else: lines.append(cur); cur=w\n    if cur: lines.append(cur)\n    return lines\n",
  "assert wrap('the quick brown fox jumps', 10)==['the quick','brown fox','jumps']\nassert wrap('   ', 5)==[]\nassert wrap('abcdefghij kl', 4)==['abcd','efgh','ij','kl'] or wrap('abcdefghij kl', 4)==['abcd','efgh','ij kl']\nassert wrap('a b c', 1)==['a','b','c']\nassert all(len(l)<=7 for l in wrap('supercalifragilistic is a long word indeed', 7))\nassert ' '.join(wrap('one two  three\\nfour', 100))=='one two three four'\n"),
 ("semver", "Write `semver_cmp(a, b)` comparing two semantic version strings per SemVer 2.0.0 precedence and returning -1, 0 or 1. Handle prerelease identifiers (numeric identifiers compare numerically and rank below alphanumeric ones; a version without prerelease ranks above the same version with one; a longer prerelease list wins when all earlier identifiers are equal). Build metadata after '+' is ignored.",
  "def semver_cmp(a,b):\n    def parse(v):\n        v=v.split('+')[0]\n        core,_,pre=v.partition('-')\n        return [int(x) for x in core.split('.')],(pre.split('.') if pre else [])\n    (ca,pa),(cb,pb)=parse(a),parse(b)\n    if ca!=cb: return -1 if ca<cb else 1\n    if not pa and not pb: return 0\n    if not pa: return 1\n    if not pb: return -1\n    for x,y in zip(pa,pb):\n        if x==y: continue\n        xn,yn=x.isdigit(),y.isdigit()\n        if xn and yn: return -1 if int(x)<int(y) else 1\n        if xn: return -1\n        if yn: return 1\n        return -1 if x<y else 1\n    return (len(pa)>len(pb))-(len(pa)<len(pb))\n",
  "assert semver_cmp('1.0.0','2.0.0')==-1\nassert semver_cmp('1.10.0','1.9.0')==1\nassert semver_cmp('1.0.0-alpha','1.0.0')==-1\nassert semver_cmp('1.0.0-alpha','1.0.0-alpha.1')==-1\nassert semver_cmp('1.0.0-alpha.1','1.0.0-alpha.beta')==-1\nassert semver_cmp('1.0.0-beta.11','1.0.0-beta.2')==1\nassert semver_cmp('1.0.0-rc.1','1.0.0-beta.11')==1\nassert semver_cmp('1.0.0+build5','1.0.0+build9')==0\n"),
 ("lis", "Write `lis_length(nums)` returning the length of the longest strictly increasing subsequence of a list of ints, in O(n log n) time.",
  "def lis_length(nums):\n    import bisect\n    t=[]\n    for x in nums:\n        i=bisect.bisect_left(t,x)\n        if i==len(t): t.append(x)\n        else: t[i]=x\n    return len(t)\n",
  "assert lis_length([10,9,2,5,3,7,101,18])==4\nassert lis_length([])==0\nassert lis_length([7,7,7])==1\nassert lis_length(list(range(20000)))==20000\nassert lis_length([0,1,0,3,2,3])==4\n"),
 ("lru", "Write a class `LRU(capacity)` with methods `get(key)` (returns the value or None, and marks the key as most recently used) and `put(key, value)` (inserts or updates and marks as most recently used; when over capacity, evicts the least recently used key), plus `keys()` returning keys from least to most recently used. capacity 0 stores nothing.",
  "from collections import OrderedDict\nclass LRU:\n    def __init__(self,capacity): self.c=capacity; self.d=OrderedDict()\n    def get(self,key):\n        if key not in self.d: return None\n        self.d.move_to_end(key); return self.d[key]\n    def put(self,key,value):\n        if self.c<=0: return\n        self.d[key]=value; self.d.move_to_end(key)\n        if len(self.d)>self.c: self.d.popitem(last=False)\n    def keys(self): return list(self.d)\n",
  "c=LRU(2)\nc.put('a',1); c.put('b',2)\nassert c.get('a')==1\nc.put('c',3)\nassert c.get('b') is None\nassert c.keys()==['a','c']\nc.put('a',9)\nassert c.keys()==['c','a'] and c.get('a')==9\nz=LRU(0); z.put('x',1)\nassert z.get('x') is None and z.keys()==[]\n"),
 ("spiral", "Write `spiral(matrix)` returning the elements of a rectangular list-of-lists matrix in clockwise spiral order starting at the top-left. Handle empty matrices and non-square shapes.",
  "def spiral(m):\n    out=[]\n    m=[r[:] for r in m]\n    while m and m[0]:\n        out+=m.pop(0)\n        m=[list(r) for r in zip(*m)][::-1]\n    return out\n",
  "assert spiral([[1,2,3],[4,5,6],[7,8,9]])==[1,2,3,6,9,8,7,4,5]\nassert spiral([[1,2,3,4],[5,6,7,8]])==[1,2,3,4,8,7,6,5]\nassert spiral([[1],[2],[3]])==[1,2,3]\nassert spiral([])==[]\nassert spiral([[]])==[]\n"),
]

# ---------------------------------------------------------------- tool tasks
def _fn(name, desc, props, req):
    return {"type": "function", "function": {"name": name, "description": desc,
            "parameters": {"type": "object", "properties": props, "required": req}}}

TOOLS = [
    _fn("read_file", "Read a text file.", {"path": {"type": "string"}, "offset": {"type": "integer", "description": "1-based first line"}, "limit": {"type": "integer", "description": "number of lines"}}, ["path"]),
    _fn("grep", "Search file contents with a regular expression.", {"pattern": {"type": "string"}, "path": {"type": "string", "description": "file or directory"}, "ignore_case": {"type": "boolean"}}, ["pattern", "path"]),
    _fn("run_command", "Run a shell command.", {"command": {"type": "string"}, "timeout_seconds": {"type": "integer"}}, ["command"]),
    _fn("edit_file", "Replace an exact string in a file.", {"path": {"type": "string"}, "old_string": {"type": "string"}, "new_string": {"type": "string"}}, ["path", "old_string", "new_string"]),
    _fn("web_search", "Search the web.", {"query": {"type": "string"}, "max_results": {"type": "integer"}}, ["query"]),
]


def _one(calls, name):
    return len(calls) == 1 and calls[0][0] == name


TOOL_TASKS = [
    ("read whole file", "Show me what's in src/server/config.py", lambda c, t: _one(c, "read_file") and c[0][1].get("path") == "src/server/config.py"),
    ("read line range", "Read lines 120 through 160 of /var/log/app/worker.log", lambda c, t: _one(c, "read_file") and c[0][1].get("path") == "/var/log/app/worker.log" and c[0][1].get("offset") == 120 and c[0][1].get("limit") == 41),
    ("grep case-insensitive", "Find every place under the tests/ directory that mentions 'timeout', regardless of letter case.", lambda c, t: _one(c, "grep") and "timeout" in str(c[0][1].get("pattern", "")).lower() and str(c[0][1].get("path", "")).rstrip("/") == "tests" and (c[0][1].get("ignore_case") is True or "(?i)" in str(c[0][1].get("pattern")))),
    ("run with timeout", "Run the test suite with `pytest -q tests/unit` and give it at most 5 minutes.", lambda c, t: _one(c, "run_command") and "pytest -q tests/unit" in str(c[0][1].get("command")) and c[0][1].get("timeout_seconds") == 300),
    ("edit exact", "In setup.cfg change the line `max-line-length = 100` to `max-line-length = 120`.", lambda c, t: _one(c, "edit_file") and c[0][1].get("path") == "setup.cfg" and c[0][1].get("old_string", "").strip() == "max-line-length = 100" and c[0][1].get("new_string", "").strip() == "max-line-length = 120"),
    ("web search", "Look up the latest stable release of PostgreSQL online. Three results are enough.", lambda c, t: _one(c, "web_search") and "postgres" in str(c[0][1].get("query", "")).lower() and c[0][1].get("max_results") == 3),
    ("no tool needed", "What is 17 times 23? Just answer, no tools.", lambda c, t: not c and "391" in (t or "")),
    ("two parallel reads", "Read both README.md and CHANGELOG.md so you can compare them.", lambda c, t: len(c) == 2 and all(x[0] == "read_file" for x in c) and sorted(x[1].get("path") for x in c) == ["CHANGELOG.md", "README.md"]),
    ("quoting in command", "Run this exactly: grep -rn \"TODO(jane)\" src | wc -l", lambda c, t: _one(c, "run_command") and c[0][1].get("command", "").strip() == 'grep -rn "TODO(jane)" src | wc -l'),
    ("pick grep over read", "Which files in the lib directory define a class whose name ends in Error? Use a regex search.", lambda c, t: _one(c, "grep") and "class" in str(c[0][1].get("pattern")) and "Error" in str(c[0][1].get("pattern")) and str(c[0][1].get("path", "")).rstrip("/") in ("lib", "./lib")),
    ("multi-line edit", "In app.py replace the two-line block\n```\nDEBUG = True\nLOG_LEVEL = \"debug\"\n```\nwith\n```\nDEBUG = False\nLOG_LEVEL = \"info\"\n```", lambda c, t: _one(c, "edit_file") and c[0][1].get("path") == "app.py" and c[0][1].get("old_string", "").strip() == 'DEBUG = True\nLOG_LEVEL = "debug"' and c[0][1].get("new_string", "").strip() == 'DEBUG = False\nLOG_LEVEL = "info"'),
    ("ambiguous: must not guess", "Delete the old one.", lambda c, t: not c),
]

# ---------------------------------------------------------------- needles
NEEDLES = [
    ("release_code", "K7Q-4412-ZP"), ("oncall_pager", "+1-555-0147"), ("max_retry_budget", "37"),
    ("canary_region", "ap-southeast-4"), ("signing_key_id", "b91f03ce"), ("freeze_date", "2027-02-11"),
    ("owner_team", "tidewater"), ("queue_depth_alarm", "18250"),
]

# ---------------------------------------------------------------- extraction
EXTRACT = [
    ("Hi, this is Dana Whitfield from Corvane Logistics (dana.w@corvane.example). We'd like 14 of the X200 units and 3 of the X50, delivered by March 9th 2027 to our Tacoma warehouse. PO number is 88-2291. Please skip the extended warranty.",
     {"customer_name": "Dana Whitfield", "company": "Corvane Logistics", "email": "dana.w@corvane.example", "po_number": "88-2291", "delivery_date": "2027-03-09", "items": [{"sku": "X200", "quantity": 14}, {"sku": "X50", "quantity": 3}], "extended_warranty": False}),
    ("fwd: order — Tomas Ruiz @ Belhaven Dental said on the phone they want one (1) X900, warranty YES, ship ASAP but no later than 1/5/27 (US date). PO# BD-0007. his email: truiz@belhaven.example",
     {"customer_name": "Tomas Ruiz", "company": "Belhaven Dental", "email": "truiz@belhaven.example", "po_number": "BD-0007", "delivery_date": "2027-01-05", "items": [{"sku": "X900", "quantity": 1}], "extended_warranty": True}),
    ("Order update from Priya Nair, Ostrander & Lowe. Original request was 20 X50; cut that to a dozen, and add two X200. No PO yet. Warranty not discussed. Need it the 28th of February, 2027. priya@ostranderlowe.example",
     {"customer_name": "Priya Nair", "company": "Ostrander & Lowe", "email": "priya@ostranderlowe.example", "po_number": None, "delivery_date": "2027-02-28", "items": [{"sku": "X50", "quantity": 12}, {"sku": "X200", "quantity": 2}], "extended_warranty": None}),
    ("Kenji Arai (Halloway Freight) — k.arai@halloway.example — PO 5510-A. Wants half a dozen X50s and the same number of X900s; yes to extended warranty; deliver first Monday of April 2027.",
     {"customer_name": "Kenji Arai", "company": "Halloway Freight", "email": "k.arai@halloway.example", "po_number": "5510-A", "delivery_date": "2027-04-05", "items": [{"sku": "X50", "quantity": 6}, {"sku": "X900", "quantity": 6}], "extended_warranty": True}),
]
EXTRACT_SYS = ("Extract the order into JSON with exactly these keys: customer_name (string), company (string), email (string), "
               "po_number (string or null), delivery_date (YYYY-MM-DD or null), items (array of {sku, quantity} in the order mentioned, final quantities only), "
               "extended_warranty (true, false, or null if not stated). Reply with the JSON object only.")


def run_code(code, tests):
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "t.py")
        open(p, "w").write(code + "\n\n" + tests + "\nprint('OK')\n")
        try:
            r = subprocess.run([sys.executable, "-I", p], capture_output=True, text=True, timeout=20, cwd=d)
        except subprocess.TimeoutExpired:
            return False, "timeout"
        return r.stdout.strip().endswith("OK"), (r.stderr.strip().splitlines() or [""])[-1][:200]


if sys.argv[1:] == ["--selftest"]:
    bad = 0
    for name, _, ref, tests in CODE:
        ok, err = run_code(ref, tests)
        print(name, "ok" if ok else "FAIL " + err)
        bad += not ok
    sys.exit(1 if bad else 0)

NAME, BASE, MODEL, OUT = sys.argv[1:5]


def chat(messages, tools=None, max_tokens=6000):
    body = {"model": MODEL, "messages": messages, "max_tokens": max_tokens, "temperature": 0}
    if tools:
        body["tools"] = tools
    body.update(json.loads(os.environ.get("QUALITY_EXTRA", "{}")))
    req = urllib.request.Request(BASE + "/chat/completions", json.dumps(body).encode(),
                                 {"content-type": "application/json", "authorization": "Bearer local"})
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=1200) as r:
            d = json.loads(r.read())
    except Exception as e:
        return {"error": repr(e)[:300], "content": "", "calls": [], "secs": round(time.perf_counter() - t0, 1), "ctoks": 0, "finish": "error"}
    ch = d["choices"][0]
    m = ch["message"]
    calls = []
    for tc in m.get("tool_calls") or []:
        try:
            args = json.loads(tc["function"]["arguments"] or "{}")
        except ValueError:
            args = {"_unparseable": tc["function"]["arguments"]}
        calls.append((tc["function"]["name"], args))
    return {"content": m.get("content") or "", "calls": calls, "secs": round(time.perf_counter() - t0, 1),
            "ctoks": (d.get("usage") or {}).get("completion_tokens") or 0, "finish": ch.get("finish_reason")}


def extract_code(text):
    blocks = re.findall(r"```(?:python|py)?\s*\n(.*?)```", text, re.S)
    return max(blocks, key=len) if blocks else text


def extract_json(text):
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    i, j = text.find("{"), text.rfind("}")
    try:
        return json.loads(text[i:j + 1])
    except ValueError:
        return None


res = {"name": NAME, "model": MODEL, "code": [], "tools": [], "needles": [], "extract": []}


def save():
    json.dump(res, open(OUT, "w"), indent=1, default=str)


SECTIONS = os.environ.get("QUALITY_SECTIONS", "code,tools,needles,extract").split(",")
TOOL_SYS = os.environ.get("QUALITY_TOOL_SYS") or "You are a coding agent working in a repository. Use the provided tools when they are needed. If a request is too ambiguous to act on, ask a clarifying question instead of calling a tool."
for name, prompt, _ref, tests in (CODE if "code" in SECTIONS else []):
    r = chat([{"role": "user", "content": prompt + "\n\nReply with one Python code block containing only the implementation (standard library only, no tests, no example usage)."}])
    ok, err = run_code(extract_code(r["content"]), tests) if r["content"] else (False, r.get("error") or "empty content, finish=%s" % r["finish"])
    row = {"task": name, "pass": ok, "err": "" if ok else err, "secs": r["secs"], "ctoks": r["ctoks"]}
    res["code"].append(row)
    print("code", json.dumps(row), flush=True)
    save()

for name, prompt, check in (TOOL_TASKS if "tools" in SECTIONS else []):
    r = chat([{"role": "system", "content": TOOL_SYS},
              {"role": "user", "content": prompt}], tools=TOOLS)
    try:
        ok = bool(check(r["calls"], r["content"]))
    except Exception:
        ok = False
    row = {"task": name, "pass": ok, "calls": r["calls"], "text": r["content"][:120], "secs": r["secs"], "ctoks": r["ctoks"], "err": r.get("error", "")}
    res["tools"].append(row)
    print("tools", json.dumps(row), flush=True)
    save()

if "needles" not in SECTIONS:
    summary = {s_: "%d/%d" % (sum(x["pass"] for x in res[s_]), len(res[s_])) for s_ in ("code", "tools")}
    print("SUMMARY", NAME, json.dumps(summary), flush=True)
    sys.exit(0)
# Needles: 8 facts planted at even depths in ~28k tokens of unrelated source code.
files = sorted(glob.glob(os.path.join(sysconfig.get_paths()["stdlib"], "*.py")))
corpus = ""
for f in files[40:]:
    try:
        corpus += "\n# ==== file: %s ====\n" % os.path.basename(f) + open(f, encoding="utf-8").read()
    except Exception:
        pass
    if len(corpus) > 100_000:
        break
corpus = corpus[:100_000]
lines = corpus.split("\n")
step = len(lines) // (len(NEEDLES) + 1)
for i, (k, v) in enumerate(NEEDLES):
    lines.insert((i + 1) * step + i, "# deployment-note: %s is %s" % (k.replace("_", " "), v))
doc = "\n".join(lines)
r = chat([{"role": "system", "content": "You answer questions about the provided files."},
          {"role": "user", "content": doc + "\n\nSeveral comment lines above start with '# deployment-note:'. Return a JSON object mapping each of these keys to the exact value given in its note: "
            + ", ".join(k for k, _ in NEEDLES) + ". Values must be strings. Reply with the JSON object only."}])
got = extract_json(r["content"]) or {}
for k, v in NEEDLES:
    res["needles"].append({"task": k, "pass": str(got.get(k, "")).strip() == v, "got": str(got.get(k))[:40]})
res["needles_meta"] = {"secs": r["secs"], "ctoks": r["ctoks"], "err": r.get("error", "")}
print("needles", json.dumps(res["needles"]), json.dumps(res["needles_meta"]), flush=True)
save()

for i, (text, want) in enumerate(EXTRACT):
    r = chat([{"role": "system", "content": EXTRACT_SYS}, {"role": "user", "content": text}])
    got = extract_json(r["content"]) or {}
    wrong = [k for k in want if got.get(k) != want[k]]
    row = {"task": "order%d" % (i + 1), "pass": not wrong, "fields_right": len(want) - len(wrong), "fields": len(want), "wrong": {k: got.get(k) for k in wrong}, "secs": r["secs"], "ctoks": r["ctoks"]}
    res["extract"].append(row)
    print("extract", json.dumps(row), flush=True)
    save()

summary = {s: "%d/%d" % (sum(x["pass"] for x in res[s]), len(res[s])) for s in ("code", "tools", "needles", "extract")}
summary["extract_fields"] = "%d/%d" % (sum(x["fields_right"] for x in res["extract"]), sum(x["fields"] for x in res["extract"]))
summary["total_secs"] = round(sum(x.get("secs", 0) for s in ("code", "tools", "extract") for x in res[s]) + res["needles_meta"]["secs"], 1)
summary["total_ctoks"] = sum(x.get("ctoks", 0) for s in ("code", "tools", "extract") for x in res[s]) + res["needles_meta"]["ctoks"]
res["summary"] = summary
save()
print("SUMMARY", NAME, json.dumps(summary), flush=True)
