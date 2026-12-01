"""Global consistency check after the host-neutral rewrite.
1. no host-specific tool names in the body of SKILL.md / references (toolchain.md may name slidep: it documents the engine)
2. every `references/x.md` named in SKILL.md and README exists
3. every file UTF-8, no CR, no U+FFFD
4. version in SKILL.md == README
5. scripts: no `slidep` command string outside engines/ (comments excepted)
"""
import os, re, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
bad = 0

HOST_WORDS = re.compile(r"ViewImage|workbuddy-pdf|\.workbuddy/|DeferExecuteTool|ToolSearch")
allowed_in = {"toolchain.md", "host-adapters.md", "README.md"}      # these MAY name hosts/tools on purpose
for fn in ["SKILL.md"] + ["references/" + f for f in os.listdir(os.path.join(ROOT, "references"))]:
    t = open(os.path.join(ROOT, fn), encoding="utf-8").read()
    hits = [(i + 1, l.strip()[:90]) for i, l in enumerate(t.split("\n")) if HOST_WORDS.search(l)]
    if hits and os.path.basename(fn) not in allowed_in:
        bad += 1; print(f"HOST WORD in {fn}: {hits[:3]}")
    if t.count("\r") or "\ufffd" in t:
        bad += 1; print(f"ENCODING {fn}: CR={t.count(chr(13))} FFFD={t.count(chr(0xfffd))}")
print(f"1+3  host words / encoding: {'ok' if bad == 0 else 'SEE ABOVE'}")

refs = set(re.findall(r"references/([A-Za-z0-9_-]+\.md)", open(os.path.join(ROOT, "SKILL.md"), encoding="utf-8").read()
                      + open(os.path.join(ROOT, "README.md"), encoding="utf-8").read()))
have = set(os.listdir(os.path.join(ROOT, "references")))
missing = sorted(refs - have)
if missing: bad += 1
print(f"2    referenced-but-missing references: {missing or 'none'}")

v_sk = re.search(r'version:\s*"([0-9.]+)"', open(os.path.join(ROOT, "SKILL.md"), encoding="utf-8").read())
v_rd = re.search(r"v([0-9.]+)", open(os.path.join(ROOT, "README.md"), encoding="utf-8").read())
same = v_sk and v_rd and v_sk.group(1) == v_rd.group(1)
if not same: bad += 1
print(f"4    version SKILL.md {v_sk.group(1) if v_sk else None} | README {v_rd.group(1) if v_rd else None} | {'ok' if same else 'MISMATCH'}")

# 5. slidep command strings only in engines/
leaks = []
for f in sorted(os.listdir(os.path.join(ROOT, "scripts"))):
    if not f.endswith((".py", ".sh")): continue
    t = open(os.path.join(ROOT, "scripts", f), encoding="utf-8").read()
    for i, l in enumerate(t.split("\n"), 1):
        s = l.strip()
        if s.startswith("#") or '"""' in s: continue
        if re.search(r"(?<![\w-])slidep (create|upsert-dsl|inspect|lint|template-reuse)", l):
            leaks.append((f, i, s[:80]))
if leaks: bad += 1
print(f"5    slidep command strings outside engines/: {leaks or 'none'}")

print(f"\nRESULT: {'PASS' if bad == 0 else 'FAIL'}")
sys.exit(1 if bad else 0)
