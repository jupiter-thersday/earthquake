#!/usr/bin/env python3
"""Check that the source figures are used coherently across the deck: no figure is shown whole
and in pieces at the same time, no panel repeats from page to page, and figures that belong to
one argument are not scattered.

usage: python3 check_figures.py <fix_plan.json> [--max-repeats 1] [--json out.json]

<fix_plan.json> is {"<slide>": {"src": <template page>, "imgs": {"<slot id>": "<figure file>"}}}.
Figure file names must say which original figure and panel they come from:

    fig1_full.png        the whole of original Figure 1
    fig1A.png            panel A of Figure 1
    fig1A_v2.png         panel A, recropped (suffix after the panel letter is ignored)
    fig1BCD.png          panels B, C and D of Figure 1, side by side
    fig2AB_lab_v2.png    panels A and B of Figure 2, with added labels
    fig4_eq3AC_stack_v2.png  a composite of eq3 and panels A, C of Figure 4

Rules (each reported with the pages involved):
  whole-and-parts   an original figure appears BOTH as a whole and as separate panels.
                    The audience sees the same content twice and cannot tell which to look at.
  panel-repeat      one panel of an original figure appears on more than --max-repeats slides.
  same-page-twice   one original figure is placed in two slots of the same slide
                    (e.g. the whole figure and one of its panels side by side).
  scattered         panels of one original figure are spread over more pages than the figure
                    has distinct argumentative roles. This one is a warning, not an error:
                    sometimes a figure legitimately returns in the discussion.

Why this exists: the figure planner assigns figures slide by slide and never looks at what the
other slides use. On a real 21-slide deck that put Figure 1 on five slides, whole on two of them
and panel A three times, with the whole figure and panel A side by side on one slide.
"""
import argparse, json, re, sys
from collections import defaultdict

NAME = re.compile(r"^(?:fig|Fig)[.\s_-]*(\d+)([A-Z]{0,6})", re.I)


def parse(name):
    """-> (figure number, frozenset of panel letters) ; panels empty for an unlabeled figure."""
    stem = name.rsplit("/", 1)[-1]
    stem = re.sub(r"\.(png|jpe?g|gif|bmp|webp)$", "", stem, flags=re.I)
    m = NAME.match(stem)
    if not m:
        return None, frozenset()
    letters = m.group(2).upper()
    return int(m.group(1)), frozenset(letters)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("plan")
    ap.add_argument("--max-repeats", type=int, default=1,
                    help="how many slides a single panel may appear on (default 1)")
    ap.add_argument("--json")
    a = ap.parse_args()
    plan = json.load(open(a.plan, encoding="utf-8"))
    whole = defaultdict(list)      # fig -> slides showing the whole figure
    panels = defaultdict(lambda: defaultdict(list))   # fig -> panel -> slides
    per_slide = defaultdict(lambda: defaultdict(list))  # slide -> fig -> [names]
    unparsed = []
    for slide, spec in plan.items():
        s = int(slide)
        for slot, fname in spec.get("imgs", {}).items():
            fig, ps = parse(fname)
            if fig is None:
                unparsed.append({"slide": s, "file": fname}); continue
            per_slide[s][fig].append(fname)
            if ps:
                for p in ps:
                    panels[fig][p].append(s)
            else:
                whole[fig].append(s)
    issues = []
    for fig in sorted(set(whole) | set(panels)):
        if whole[fig] and panels[fig]:
            issues.append({"rule": "whole-and-parts", "severity": "error", "figure": fig,
                           "whole_on": sorted(set(whole[fig])),
                           "panels_on": sorted({s for ps in panels[fig].values() for s in ps}),
                           "hint": "show the whole figure once for orientation, then only individual panels; or only panels"})
        for p, sl in sorted(panels[fig].items()):
            if len(set(sl)) > a.max_repeats:
                issues.append({"rule": "panel-repeat", "severity": "error", "figure": fig, "panel": p,
                               "on": sorted(set(sl)), "max": a.max_repeats,
                               "hint": "the same panel on several slides reads as repetition; keep it where it carries the argument"})
    for s, figs in sorted(per_slide.items()):
        for fig, names in figs.items():
            if len(names) > 1:
                sets = [parse(n)[1] for n in names]
                overlap = (not sets[0] or not sets[1] or bool(sets[0] & sets[1]))
                issues.append({"rule": "same-page-twice", "severity": "error" if overlap else "warning",
                               "figure": fig, "slide": s, "files": names,
                               "hint": "two copies of one figure on one slide compete for attention" if overlap
                                      else "two different panels of one figure on one slide: fine if they are compared"})
    for fig in sorted(panels):
        spread = sorted({s for ps in panels[fig].values() for s in ps})
        if len(spread) > max(2, len(panels[fig])):
            issues.append({"rule": "scattered", "severity": "warning", "figure": fig, "on": spread,
                           "hint": "panels of this figure are spread over many slides; make sure each return is a deliberate callback"})
    out = {"plan": a.plan, "slides_with_figures": len(per_slide), "figures": sorted(set(whole) | set(panels)),
           "usage": {str(f): {"whole_on": sorted(set(whole[f])),
                              "panels": {p: sorted(set(sl)) for p, sl in sorted(panels[f].items())}} for f in sorted(set(whole) | set(panels))},
           "issues": issues, "unparsed_names": unparsed,
           "ok": not any(i["severity"] == "error" for i in issues),
           "_note": "Works from file names. A figure whose file name does not encode its original number and panel (fig3C...) cannot be checked and is listed under unparsed_names."}
    j = json.dumps(out, ensure_ascii=False, indent=1)
    if a.json:
        open(a.json, "w", encoding="utf-8").write(j)
    for f, u in out["usage"].items():
        ptxt = ", ".join(f"{p}×{len(sl)}" if len(set(sl)) > 1 else p for p, sl in u["panels"].items())
        print(f"  Fig.{f}: whole on {u['whole_on'] or '-'} | panels: {ptxt or '-'}")
    for i in issues:
        where = i.get("on") or i.get("slide") or {"whole": i.get("whole_on"), "panels": i.get("panels_on")}
        print(f"  {i['severity'].upper():<7} {i['rule']:<16} Fig.{i['figure']} {where}  — {i['hint']}")
    if unparsed:
        print(f"  NOTE {len(unparsed)} file name(s) not in fig<N><panels> form, not checked: {[u['file'] for u in unparsed]}")
    print(f"  FIGURES {'PASS' if out['ok'] else 'FAIL'}")
    sys.exit(0 if out["ok"] else 1)


if __name__ == "__main__":
    main()
