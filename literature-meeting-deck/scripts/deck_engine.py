#!/usr/bin/env python3
"""Deck engine facade: the ONE place that chooses the tool that converts templates, writes pages,
renders screenshots, lints and reads back a .pptx. Every other script asks this module for a
CAPABILITY (convert / set_text / upsert / shots / inspect / lint / create) and never names a tool.

Why this exists. The skill was born on WorkBuddy, whose bundled PPT tool is the `slidep` CLI. That
made `slidep ...` command strings the only host-specific code in the skill: 11 of them in
build_pages.py and one in run_checks.sh, mixed with retry logic that only makes sense for a service
that caches decks by path. Everything else (14 scripts) reads and checks files and never cared which
agent ran it. Moving the tool calls here means a different agent, or a different rendering backend,
changes ONE file and no page-building logic.

Choosing a backend (first match wins):
  --engine <name>          when the CLI takes the argument
  $DECK_ENGINE             environment variable
  slidep                   the default, which is what the skill was built and verified on

Backends are plain modules in engines/ named <name>.py with a `Backend(name)` class. The slidep
backend reproduces the command strings build_pages.py used to build itself, character for
character, so a build made through the facade is the same build as before.

Output contract (what every backend must return from each capability):
  (result, returncode) where result is a dict. At minimum it carries `ok` (bool). The slidep backend
  returns the tool's own JSON plus `ok`; a backend that cannot run a capability returns
  {"ok": False, "engine": <name>, "error": "<why>"} and exit code 1 - never an exception, never a
  silent pass. build_pages.py treats anything but ok as a failed page, so a missing backend can only
  stop a build, never wave a page through.

CLI (for run_checks.sh and for trying a backend by hand):
  python3 deck_engine.py info                          which backend is active, does it run here
  python3 deck_engine.py inspect <deck.pptx> --out <readback.md>
  python3 deck_engine.py convert <template.pptx> <run_dir>
"""
import argparse, importlib, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ENGINES_DIR = os.path.join(HERE, "engines")
DEFAULT_ENGINE = "slidep"

# Capabilities a backend must implement. Checked on load, so a half-written backend fails at the
# first call with the list of what is missing, not with an AttributeError deep in a build.
CAPABILITIES = ("info", "create", "convert", "set_text", "upsert", "shots", "inspect", "lint")


def engine_name(explicit=None):
    """--engine beats $DECK_ENGINE beats the default."""
    return explicit or os.environ.get("DECK_ENGINE") or DEFAULT_ENGINE


def load_backend(name):
    """Import engines/<name>.py and return an instance of its Backend class. Fails loudly with a
    message that names the engines that DO exist, so a typo does not look like a missing tool."""
    path = os.path.join(ENGINES_DIR, name + ".py")
    if not os.path.isfile(path):
        have = sorted(f[:-3] for f in os.listdir(ENGINES_DIR) if f.endswith(".py") and not f.startswith("_"))
        raise SystemExit(f"deck engine {name!r} is not installed (available: {', '.join(have) or 'none'}); "
                         f"looked in {ENGINES_DIR}")
    sys.path.insert(0, ENGINES_DIR)
    try:
        mod = importlib.import_module(name)
    finally:
        sys.path.remove(ENGINES_DIR)
    missing = [c for c in CAPABILITIES if not callable(getattr(mod.Backend, c, None))]
    if missing:
        raise SystemExit(f"deck engine {name!r} does not implement: {', '.join(missing)}")
    return mod.Backend(name)


def get_backend(explicit=None):
    return load_backend(engine_name(explicit))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--engine", help=f"backend name (default $DECK_ENGINE or {DEFAULT_ENGINE})")
    sub = ap.add_subparsers(dest="cap", required=True)
    sub.add_parser("info", help="which backend is active and whether it runs here")
    s = sub.add_parser("inspect", help="full-text readback of a deck to markdown")
    s.add_argument("deck"); s.add_argument("--out", required=True)
    c = sub.add_parser("convert", help="convert a template .pptx into a run directory")
    c.add_argument("template_pptx"); c.add_argument("run_dir")
    a = ap.parse_args()
    be = get_backend(a.engine)
    if a.cap == "info":
        r, rc = be.info()
    elif a.cap == "inspect":
        r, rc = be.inspect(os.path.abspath(a.deck), os.path.abspath(a.out))
    elif a.cap == "convert":
        r, rc = be.convert(os.path.abspath(a.template_pptx), os.path.abspath(a.run_dir))
    print(json.dumps(r, ensure_ascii=False))
    sys.exit(rc)


if __name__ == "__main__":
    main()
