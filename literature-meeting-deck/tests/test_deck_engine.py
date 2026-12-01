"""Equivalence test: the facade's slidep backend must produce EXACTLY the command strings that
build_pages.py used to build itself before the facade existed (the strings are quoted here from the
pre-facade build_pages.py, backed up under _versions/v0.5.1-before-host-adapter/scripts/).
Also: a missing engine and a half-written engine fail loudly, never silently."""
import os, sys, importlib
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))
import deck_engine as de

captured = []
def fake_run(cmd, retries=3):
    captured.append(cmd); return {"ok": True}, 0

import engines.slidep as es
es.slidep_run = fake_run
be = es.Backend("slidep")

deck = "C:/r/deck.pptx"; tdir = "C:/r/template"; theme = "C:/r/template/theme.json"; dsl = "C:/r/_build_tmp/slides/03.slide"
ep = "C:/r/edits/03.json"; shots = "C:/r/_build_tmp/measure/shots"

# (facade call, expected original string)
cases = [
    ((be.upsert, (deck, dsl, tdir, 2, theme)),
     f'slidep upsert-dsl "{deck}" --dsl-file "{dsl}" --page-index 2 --project-dir "{tdir}" --theme "{theme}" --strict-resources'),
    ((be.upsert, (deck, dsl, tdir, None, theme)),
     f'slidep upsert-dsl "{deck}" --dsl-file "{dsl}" --project-dir "{tdir}" --theme "{theme}" --strict-resources'),
    ((be.upsert, (deck, dsl, tdir, 2)),
     f'slidep upsert-dsl "{deck}" --dsl-file "{dsl}" --page-index 2 --project-dir "{tdir}" --strict-resources'),
    ((be.create, (deck, 1280, 720)),
     f'slidep create "{deck}" --width 1280 --height 720'),
    ((be.shots, (deck, shots, 3, 1280)),
     f'slidep template-reuse shots "{deck}" "{shots}" --pages 3 --long-edge 1280'),
    ((be.shots, (deck, shots)),
     f'slidep template-reuse shots "{deck}" "{shots}" --long-edge 1280'),
    ((be.set_text, (dsl, tdir, ep, True)),
     f'slidep template-reuse set-text "{dsl}" --dry-run --project-dir "{tdir}" --edits-file "{ep}"'),
    ((be.set_text, (dsl, tdir, ep)),
     f'slidep template-reuse set-text "{dsl}" --edits-file "{ep}" --project-dir "{tdir}"'),
    ((be.lint, (deck, dsl, tdir, 2)),
     f'slidep lint "{deck}" --dsl-file "{dsl}" --page-index 2 --project-dir "{tdir}"'),
    ((be.inspect, (deck, "C:/r/readback.md")),
     f'slidep inspect "{deck}" --out "C:/r/readback.md"'),
    ((be.convert, ("C:/r/t.pptx", "C:/r")),
     f'slidep template-reuse convert "C:/r/t.pptx" "C:/r"'),
]
bad = 0
for i, ((fn, args), want) in enumerate(cases, 1):
    captured.clear(); fn(*args)
    got = captured[0] if captured else None
    ok = got == want
    bad += not ok
    print(f"{'ok  ' if ok else 'DIFF'} {i:2d} {fn.__name__:9s} {got}")
    if not ok:
        print(f"      want: {want}")

# failure modes must be loud
def expect_exit(label, fn):
    try:
        fn(); print(f"FAIL {label}: no error raised"); return 1
    except SystemExit as e:
        print(f"ok   {label}: SystemExit({str(e)[:70]!r})"); return 0

saved_dir = de.ENGINES_DIR
test_engines = os.path.join(HERE, "data", "engines_test")     # a half backend and nothing else
de.ENGINES_DIR = test_engines
os.makedirs(test_engines, exist_ok=True)
open(os.path.join(test_engines, "half.py"), "w", encoding="utf-8").write(
    "class Backend:\n    def __init__(self, name): pass\n    def info(self): return {}, 0\n")
bad += expect_exit("unknown engine", lambda: de.load_backend("nosuch"))
bad += expect_exit("half-written engine", lambda: de.load_backend("half"))
de.ENGINES_DIR = saved_dir
import shutil; shutil.rmtree(os.path.join(HERE, "data"))

# engine selection order
os.environ["DECK_ENGINE"] = "slidep"
assert de.engine_name() == "slidep" and de.engine_name("x") == "x"
os.environ.pop("DECK_ENGINE")
assert de.engine_name() == "slidep"
print("ok   engine selection: explicit > $DECK_ENGINE > default")
print(f"\nRESULT: {'PASS' if bad == 0 else 'FAIL'} ({len(cases)} command strings, 2 failure modes, selection order)")
sys.exit(1 if bad else 0)
