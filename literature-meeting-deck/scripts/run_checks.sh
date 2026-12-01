#!/usr/bin/env bash
# Run all checks for a template-based deck and report the output state.
#
# usage: bash run_checks.sh <run_dir> <deck.pptx> <material.txt> [--allow "tok1, tok2"] [--config <config.json>]
#
#   <run_dir>       directory holding template/ (from `template-reuse convert`) and slides/ (deck page DSL)
#   <deck.pptx>     the built deck
#   <material.txt>  plain text of the source material, for the fidelity check
#   --config        optional JSON overriding the numeric thresholds. If not given,
#                   <run_dir>/config.json is used when it exists. Keys are listed below.
#
# Thresholds are DEFAULTS, not rules. They came from two 1280x720 templates and can be overridden;
# record any override in run-log.md. Keys understood:
#   min_chars            thin-page floor, pages with little/no figure        (default 110)
#   min_chars_figure     floor for pages with a large figure                 (default 70)
#   max_toc_share        navigation pages as a fraction of the deck         (default 0.40)
#   min_padding          padding up to this fraction is clean                (default 0.12)
#   max_padding          padding above this fraction is always an error      (default 0.35)
#   min_displayed_area   warn below this % of canvas for a content figure    (default 8)
#   max_repeats          how many slides one panel may appear on             (default 1)
#   label_titles_fatal   1 = bare-label titles fail the content check        (default 0)
#
# Writes reports to <run_dir>/checks/ and prints one summary line per check plus the state.
# Exit code is non-zero only if a check could not run; a failing check is reported, not hidden.
set -u
# usage instead of a bare "unbound variable" when run with no / too few arguments
if [ $# -lt 3 ] || [ "$1" = "-h" ] || [ "$1" = "--help" ]; then
  sed -n '2,10p' "$0"; exit 2
fi
RUN="$1"; DECK="$2"; MATERIAL="$3"; shift 3
ALLOW=""; CFG=""
while [ $# -gt 0 ]; do
  case "$1" in
    --allow)  ALLOW="$2"; shift 2 ;;
    --config) CFG="$2"; shift 2 ;;
    *) echo "unknown argument: $1"; exit 2 ;;
  esac
done
HERE="$(cd "$(dirname "$0")" && pwd)"
PY=python3
command -v python3 >/dev/null 2>&1 || PY=python
# Resolve every input to an ABSOLUTE path first, so nothing depends on the caller's working
# directory (an earlier version silently checked nothing when run from another folder).
# Absolute means: POSIX root ("/..."), Windows drive ("C:/..." or "C:\..."), or UNC ("//server/...").
abs() { case "$1" in /*|[A-Za-z]:/*|[A-Za-z]:\\*|//*) printf '%s' "$1" ;; *) printf '%s' "$PWD/$1" ;; esac; }
RUN="$(abs "$RUN")"; DECK="$(abs "$DECK")"; MATERIAL="$(abs "$MATERIAL")"
[ -n "$CFG" ] && CFG="$(abs "$CFG")"
OUT="$RUN/checks"; mkdir -p "$OUT"
for f in "$DECK" "$MATERIAL"; do [ -f "$f" ] || { echo "MISSING INPUT: $f"; exit 2; }; done
[ -d "$RUN/template" ] || { echo "MISSING INPUT: $RUN/template (run template-reuse convert first)"; exit 2; }
[ -d "$RUN/slides" ] || { echo "MISSING INPUT: $RUN/slides (deck page DSL)"; exit 2; }
# Optional threshold overrides. An explicit --config wins; otherwise <run>/config.json if present.
if [ -z "$CFG" ] && [ -f "$RUN/config.json" ]; then CFG="$RUN/config.json"; fi
if [ -n "$CFG" ]; then
  [ -f "$CFG" ] || { echo "MISSING INPUT: config $CFG"; exit 2; }
fi
rm -f "$OUT"/structure.json "$OUT"/layout.json "$OUT"/fidelity.json "$OUT"/content.json "$OUT"/figures.json "$OUT"/outline.json   # never report stale results

# Git-Bash paths (/c/..., /tmp/...) are not understood by native Python on Windows; convert them.
to_native() { if command -v cygpath >/dev/null 2>&1 && printf '%s' "$1" | grep -q '^/'; then cygpath -w "$1"; else printf '%s' "$1"; fi; }
RUN_N="$(to_native "$RUN")"; DECK_N="$(to_native "$DECK")"; MAT_N="$(to_native "$MATERIAL")"
CFG_N=""; [ -n "$CFG" ] && CFG_N="$(to_native "$CFG")"
# Every path handed to Python is built POSIX-style first and converted whole, so the separator is
# decided by the platform (to_native on Windows, nothing elsewhere). An earlier version joined with
# literal backslashes, which only works under Git Bash and made every check unrunnable on macOS/Linux.
P() { to_native "$1"; }
CHECKS_N="$(P "$RUN/checks")"; TEMPLATE_N="$(P "$RUN/template")"; SLIDES_N="$(P "$RUN/slides")"
# Derived pages (make_variant.py) change a template page's picture count on purpose. The structure
# check judges such a page against the variant it was built from when the variants directory exists,
# and still judges the template's shell against the template page. Without it, behaviour is unchanged.
VARIANTS_ARG=(); [ -d "$RUN/variants" ] && VARIANTS_ARG=(--variants "$(P "$RUN/variants")")

# Validate the whole config up front, before any check runs. A bad value must stop the run with a
# clear message; discovering it halfway through leaves some checks run and others not, which is
# exactly the "looks like a clean run but was not" failure this script exists to prevent.
# (Placed after to_native is defined: an earlier version called it here before its definition.)
if [ -n "$CFG_N" ]; then
  "$PY" - "$CFG_N" <<'PYEOF' || exit 2
import json, sys
path = sys.argv[1]
try:
    d = json.load(open(path, encoding="utf-8"))
except Exception as e:
    sys.exit(f"CONFIG ERROR: cannot parse {path}: {e}")
if not isinstance(d, dict):
    sys.exit(f"CONFIG ERROR: {path} must be a JSON object")
for k, v in d.items():
    if isinstance(v, bool):
        continue
    if not isinstance(v, (int, float)):
        sys.exit(f"CONFIG ERROR: key '{k}' must be a number, got {type(v).__name__}: {v!r}")
print("config OK:", ", ".join(f"{k}={v}" for k, v in d.items()))
PYEOF
fi

# Read one key from the config (or return the default). Fails loudly on a malformed file so that a
# typo can never silently fall back to defaults and make a deck look cleaner than it is.
cfg() {  # $1=key $2=default
  if [ -z "$CFG_N" ]; then printf '%s' "$2"; return; fi
  "$PY" - "$CFG_N" "$1" "$2" <<'PYEOF'
import json, sys
path, key, default = sys.argv[1], sys.argv[2], sys.argv[3]
try:
    d = json.load(open(path, encoding="utf-8"))
except Exception as e:
    sys.exit(f"CONFIG ERROR: cannot parse {path}: {e}")
if not isinstance(d, dict):
    sys.exit(f"CONFIG ERROR: {path} must be a JSON object")
v = d.get(key)
if v is None:
    print(default); sys.exit(0)
if isinstance(v, bool): v = str(int(v))
elif isinstance(v, int): v = str(v)
elif isinstance(v, float): v = repr(v)
else:
    sys.exit(f"CONFIG ERROR: key '{key}' must be a number, got {type(v).__name__}: {v!r}")
print(v)
PYEOF
  [ $? -eq 0 ] || exit 2
}
MIN_CHARS="$(cfg min_chars 110)"
MIN_CHARS_FIG="$(cfg min_chars_figure 70)"
MAX_TOC="$(cfg max_toc_share 0.40)"
MIN_PAD="$(cfg min_padding 0.12)"
MAX_PAD="$(cfg max_padding 0.35)"
MIN_AREA="$(cfg min_displayed_area 8)"
MAX_REP="$(cfg max_repeats 1)"
LABEL_FATAL="$(cfg label_titles_fatal 0)"

if [ ! -f "$RUN/profile.json" ]; then
  echo "profile.json missing; building it"
  "$PY" "$(P "$HERE/profile_template.py")" "$TEMPLATE_N" --json "$(P "$RUN/profile.json")" >/dev/null || { echo "PROFILE FAILED"; exit 2; }
fi
"$PY" "$(P "$HERE/check_structure.py")" "$TEMPLATE_N" "$DECK_N" "$SLIDES_N" ${VARIANTS_ARG[@]+"${VARIANTS_ARG[@]}"} --json "$CHECKS_N/structure.json" >"$OUT/structure.log" 2>&1
S=$?
"$PY" "$(P "$HERE/check_layout.py")" "$(P "$RUN/profile.json")" "$DECK_N" --template-assets "$TEMPLATE_N/assets" \
  --min-padding "$MIN_PAD" --max-padding "$MAX_PAD" --min-displayed-area "$MIN_AREA" --json "$CHECKS_N/layout.json" >"$OUT/layout.log" 2>&1
L=$?
# Fidelity needs a full-text readback of the deck. If it cannot be produced, say so instead of
# passing silently. The readback goes through the deck engine (deck_engine.py), so the tool that
# renders decks is chosen there, not here.
rm -f "$RUN/readback.md"
INSPECT_LOG="$OUT/inspect.log"
"$PY" "$(P "$HERE/deck_engine.py")" inspect "$DECK_N" --out "$(P "$RUN/readback.md")" >"$INSPECT_LOG" 2>&1
if [ -f "$RUN/readback.md" ]; then
  if [ -n "$ALLOW" ]; then
    "$PY" "$(P "$HERE/check_fidelity.py")" "$(P "$RUN/readback.md")" "$MAT_N" --skip-page-numbers --allow "$ALLOW" --json "$CHECKS_N/fidelity.json" >"$OUT/fidelity.log" 2>&1
  else
    "$PY" "$(P "$HERE/check_fidelity.py")" "$(P "$RUN/readback.md")" "$MAT_N" --skip-page-numbers --json "$CHECKS_N/fidelity.json" >"$OUT/fidelity.log" 2>&1
  fi
  F=$?
else
  F=99
fi
# Content: does each slide say something? Needs the readback too. STORY.md is optional.
if [ -f "$RUN/readback.md" ]; then
  if [ -f "$RUN/STORY.md" ]; then
    "$PY" "$(P "$HERE/check_content.py")" "$(P "$RUN/readback.md")" "$(P "$RUN/STORY.md")" --pptx "$DECK_N" --min-chars "$MIN_CHARS" --min-chars-figure "$MIN_CHARS_FIG" --max-toc-share "$MAX_TOC" --label-titles-fatal "$LABEL_FATAL" --json "$CHECKS_N/content.json" >"$OUT/content.log" 2>&1
  else
    "$PY" "$(P "$HERE/check_content.py")" "$(P "$RUN/readback.md")" --pptx "$DECK_N" --min-chars "$MIN_CHARS" --min-chars-figure "$MIN_CHARS_FIG" --max-toc-share "$MAX_TOC" --label-titles-fatal "$LABEL_FATAL" --json "$CHECKS_N/content.json" >"$OUT/content.log" 2>&1
  fi
  C=$?
else
  C=99
fi
# Figure coherence: one original figure must not be used whole and in parts, panels must not repeat.
# It reads the figure plan (<run>/fix_plan.json); without a plan it cannot check, and says so.
if [ -f "$RUN/fix_plan.json" ]; then
  "$PY" "$(P "$HERE/check_figures.py")" "$(P "$RUN/fix_plan.json")" --max-repeats "$MAX_REP" --json "$CHECKS_N/figures.json" >"$OUT/figures.log" 2>&1
  G=$?
else
  G=99
fi
# Outline logic: every page has a claim, an evidence pointer into paper_notes, a figure; figures are
# used consistently; "承接" references exist. Reads <run>/STORY.md against <run>/paper_notes.md.
# Without either file it cannot check, and says so.
if [ -f "$RUN/STORY.md" ] && [ -f "$RUN/paper_notes.md" ]; then
  "$PY" "$(P "$HERE/check_outline.py")" "$(P "$RUN/STORY.md")" "$(P "$RUN/paper_notes.md")" --json "$CHECKS_N/outline.json" >"$OUT/outline.log" 2>&1
  O=$?
else
  O=99
fi
summarise() {  # $1=label $2=exit $3=result file $4=log
  if [ "$2" != "0" ] && [ "$2" != "1" ] || [ ! -f "$3" ]; then
    echo "  $1  COULD NOT RUN  ($(tail -n 1 "$4" 2>/dev/null | cut -c1-160))"
    return
  fi
  "$PY" - "$3" "$1" <<'PYEOF'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8")); label = sys.argv[2]
if label == "structure":
    print(f"  structure  {'PASS' if d['ok'] else 'FAIL'}  pages={d['pages']} template_pages_used={d['template_pages_used']}/{d['template_pages']} errors={d['pages_with_errors'] or 'none'} {d['deck_issues'] or ''}")
elif label == "layout":
    skipped = d.get('skipped_count', 0)
    tail = f"  NOT CHECKED: {skipped} picture(s) of unsupported format {sorted({s['page'] for s in d.get('skipped_pictures', [])})}" if skipped else ""
    print(f"  layout     {'PASS' if not d['pages_with_errors'] else 'FAIL'}  padding-errors={d['pages_with_errors'] or 'none'} warnings={d['pages_with_warnings'] or 'none'} needs-visual-check={d.get('pages_with_info') or 'none'}{tail}")
elif label == "fidelity":
    print(f"  fidelity   {'PASS' if d['ok'] else 'FAIL'}  numbers_checked={d['numeric_tokens_checked']} untraced={d['untraced_count']} {d['untraced_pages'] or ''} reworded={d.get('reworded_count', 0)}")
elif label == "figures":
    errs = [i for i in d['issues'] if i['severity'] == 'error']; warns = [i for i in d['issues'] if i['severity'] == 'warning']
    print(f"  figures    {'PASS' if d['ok'] else 'FAIL'}  original figures={len(d['figures'])} conflicts={len(errs)} {sorted({'%s on %s' % (i['rule'], i.get('on') or i.get('slide') or (i.get('whole_on'), i.get('panels_on'))) for i in errs})} warnings={len(warns)}")
elif label == "outline":
    errs = [i for i in d['issues'] if i['severity'] == 'error']; warns = [i for i in d['issues'] if i['severity'] == 'warning']
    print(f"  outline    {'PASS' if d['ok'] else 'FAIL'}  pages={d['pages']} errors={len(errs)} {sorted({i['rule'] for i in errs})} warnings={len(warns)}")
else:
    thin = [t['page'] for t in d['thin_pages']]; lab = [t['page'] for t in d['label_titles']]
    kept = d.get('kept_vs_story') or {}
    tail = f"  kept-vs-outline={kept['mean_kept_ratio']:.0%}" if kept.get('mean_kept_ratio') is not None else ""
    print(f"  content    {'PASS' if d['ok'] else 'FAIL'}  mean-chars/page={d['mean_chars_per_content_page']} thin-pages={thin or 'none'} label-only-titles={len(lab)}{(' ' + str(lab)) if lab else ''}{tail}")
PYEOF
}
echo "checks for: $(basename "$DECK")"
if [ -n "$CFG" ]; then echo "thresholds overridden by: $CFG"; fi
summarise structure "$S" "$RUN/checks/structure.json" "$OUT/structure.log"
summarise layout    "$L" "$RUN/checks/layout.json"    "$OUT/layout.log"
if [ "$F" = "99" ]; then echo "  fidelity   COULD NOT RUN  (no readback: $(tail -n 1 "$INSPECT_LOG" 2>/dev/null | cut -c1-140))"; else summarise fidelity "$F" "$RUN/checks/fidelity.json" "$OUT/fidelity.log"; fi
if [ "$C" = "99" ]; then echo "  content    COULD NOT RUN  (no readback)"; else summarise content "$C" "$RUN/checks/content.json" "$OUT/content.log"; fi
if [ "$G" = "99" ]; then echo "  figures    COULD NOT RUN  (no figure plan at <run>/fix_plan.json)"; else summarise figures "$G" "$RUN/checks/figures.json" "$OUT/figures.log"; fi
if [ "$O" = "99" ]; then echo "  outline    COULD NOT RUN  (needs STORY.md and paper_notes.md under <run>)"; else summarise outline "$O" "$RUN/checks/outline.json" "$OUT/outline.log"; fi

"$PY" - "$RUN/checks/structure.json" "$RUN/checks/layout.json" "$RUN/checks/fidelity.json" "$RUN/checks/content.json" "$RUN/checks/figures.json" "$RUN/checks/outline.json" <<'PYEOF'
import json, os, sys
def load(p):
    if not os.path.exists(p): return "MISSING"
    try: return json.load(open(p, encoding="utf-8"))
    except Exception: return "MISSING"
s, l, f, c, g, o = (load(p) for p in sys.argv[1:7])
ran = {"structure": s != "MISSING", "layout": l != "MISSING", "fidelity": f != "MISSING",
       "content": c != "MISSING", "figures": g != "MISSING", "outline": o != "MISSING"}
struct_ok = bool(s != "MISSING" and s.get("ok"))
lay_ok    = bool(l != "MISSING" and not l.get("pages_with_errors"))
fid_ok    = bool(f != "MISSING" and f.get("ok"))
cont_ok   = bool(c != "MISSING" and c.get("ok"))
fig_ok    = bool(g != "MISSING" and g.get("ok"))
outl_ok   = bool(o != "MISSING" and o.get("ok"))
# A check that did not run can never count as passed. Never climb past a missing result.
# State names describe what was actually verified.
if not all(ran.values()):
    missing = [k for k, v in ran.items() if not v]
    state = f"UNKNOWN — check(s) did not run: {', '.join(missing)}"
elif not outl_ok:   state = "OUTLINE INCOMPLETE — pages without a claim, evidence or figure, or figure conflicts"
elif not struct_ok: state = "STRUCTURE INCOMPLETE"
elif not fid_ok:    state = "STRUCTURE OK — numbers not all traceable"
elif not lay_ok:    state = "NUMBERS OK — layout errors to fix or explain"
elif not cont_ok:   state = "LAYOUT OK — slides too thin or titles are bare labels"
elif not fig_ok:    state = "CONTENT OK — original figures used inconsistently"
else:               state = "ALL CHECKS OK — awaiting visual acceptance"
print("STATE: " + state)
print("note: no state here means 'done'. Done additionally requires a human/model with vision to look at the slides.")
PYEOF
exit 0
