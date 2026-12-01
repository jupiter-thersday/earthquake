#!/usr/bin/env python3
"""Choose the template page and picture slot for every figure of a deck.

usage:
  python3 plan_figures.py <profile.json> <figures_dir> --need need.json [--json plan.json]
                         [--max-padding 0.12] [--min-area 8] [--allow-tradeoff]

  need.json : {"<deck page>": ["fig1D", "fig1B"], ...}   figure file stems per deck page
  figures   : <figures_dir>/<stem>.png (or .jpg)

For every deck page this searches ALL content pages of the template and ALL ways of assigning
that page's figures to that template page's picture slots, and keeps the assignment with the
smallest worst-case padding, subject to a minimum displayed area.

Why a solver instead of picking by hand: on a real 18-page template, hand-picking produced a
deck with 5 pages of forced-in figures (up to 52% blank margin). Exhaustive assignment brought
that to 0 padding errors, because it finds slots a person overlooks (e.g. a page whose two
square slots exactly match square journal panels).

Output: per deck page -> template page, slot id -> figure, padding %, displayed area %.
Figures are used at their file aspect ratio: do NOT trim journal margins first, the margins are
what make published panels match the template's square slots.
"""
import argparse, itertools, json, os, re, sys

try:
    from PIL import Image
except ImportError:
    sys.exit("Pillow is required")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("profile")
    ap.add_argument("figures_dir")
    ap.add_argument("--need", required=True)
    ap.add_argument("--max-padding", type=float, default=0.12)
    ap.add_argument("--min-area", type=float, default=8.0)
    ap.add_argument("--allow-tradeoff", action="store_true",
                    help="when no assignment satisfies max-padding, accept the one with the least padding "
                         "if the slot is large (padding is then a size-for-ratio trade)")
    ap.add_argument("--content-pages", default="",
                    help="comma-separated template page numbers usable as content pages "
                         "(default: every page except the first and last)")
    ap.add_argument("--allow-repeats", action="store_true",
                    help="do not fail when one original figure is used whole and in parts, or a panel repeats across slides "
                         "(default: report these as conflicts, because the planner assigns figures slide by slide and "
                         "would otherwise repeat the same figure without noticing)")
    ap.add_argument("--json")
    a = ap.parse_args()
    prof = json.load(open(a.profile, encoding="utf-8"))
    cw = (prof.get("canvas") or {}).get("width", 1280); ch = (prof.get("canvas") or {}).get("height", 720)
    need = json.load(open(a.need, encoding="utf-8"))
    n = prof["slide_count"]
    content = [int(x) for x in a.content_pages.split(",") if x] or [p for p in range(1, n + 1) if p not in (1, n)]

    slots_by_page = {}
    for s in prof["slides"]:
        if s["page"] not in content:
            continue
        sl = [(p["id"], p["ar"], p["width"] * p["height"] / (cw * ch) * 100) for p in s["pictures"]]
        if sl:
            slots_by_page[s["page"]] = sl

    def far(stem):
        for ext in (".png", ".jpg", ".jpeg"):
            f = os.path.join(a.figures_dir, stem + ext)
            if os.path.exists(f):
                return Image.open(f).size[0] / Image.open(f).size[1]
        sys.exit(f"figure not found: {stem} in {a.figures_dir}")

    def pad(x, s):
        return 1 - min(x / s, s / x)

    plan, summary = {}, []
    for page_s, figs in sorted(need.items(), key=lambda kv: int(kv[0])):
        ars = [far(f) for f in figs]
        best = None
        for tp, sl in slots_by_page.items():
            if len(sl) < len(figs):
                continue
            for perm in itertools.permutations(sl, len(figs)):
                ps = [pad(x, s[1]) for x, s in zip(ars, perm)]
                worst = max(ps)
                min_area = min(s[2] for s in perm)
                fits = worst <= a.max_padding
                large_enough = min_area >= a.min_area
                # Ranking. Displayed size comes BEFORE aspect-ratio fit: a perfectly fitting but
                # tiny slot (4% of canvas) makes a figure unreadable when projected, while a large
                # slot with ~15% blank margin does not. An earlier version ranked padding first and
                # therefore chose the tiny slot for every tall figure.
                #   1. large enough beats too small
                #   2. within the same size class: fits the aspect ratio beats padding
                #   3. then least padding, then largest total area
                key = (0 if large_enough else 1, 0 if fits else 1, round(worst, 4), -sum(s[2] for s in perm))
                ok = fits and large_enough
                if best is None or key < best[0]:
                    best = (key, tp, perm, ps, ok)
        if best is None:
            summary.append({"deck_page": int(page_s), "status": "no template page has enough picture slots"}); continue
        key, tp, perm, ps, ok = best
        large = key[0] == 0
        if ok:
            status = "fit"
        elif large and a.allow_tradeoff:
            status = "tradeoff"            # big enough, aspect ratio off: blank margin buys size
        else:
            status = "NO FIT" if large or not a.allow_tradeoff else "TOO SMALL"
        plan[page_s] = {"src": tp, "imgs": {s[0]: f for f, s in zip(figs, perm)}}
        summary.append({"deck_page": int(page_s), "template_page": tp, "status": status,
                        "figures": [{"figure": f, "slot": s[0], "slot_ar": s[1], "padding_pct": round(p * 100),
                                     "displayed_area_pct": round(s[2])} for f, s, p in zip(figs, perm, ps)]})
    # ---- global figure coherence -------------------------------------------------------
    # The per-slide search above never looks at what the other slides use, so a figure can end up
    # whole on one slide and in pieces on four others without any single decision being wrong.
    # Check the finished plan as a whole and report the conflicts next to it.
    FNAME = re.compile(r"^(?:fig|Fig)[.\s_-]*(\d+)([A-Z]{0,6})", re.I)
    def parse(name):
        stem = re.sub(r"\.(png|jpe?g|gif|bmp|webp)$", "", name.rsplit("/", 1)[-1], flags=re.I)
        m = FNAME.match(stem)
        return (int(m.group(1)), frozenset(m.group(2).upper())) if m else (None, frozenset())
    whole, panels, per_slide = {}, {}, {}
    conflicts = []
    for page_s, spec in plan.items():
        s = int(page_s)
        for slot, fname in spec["imgs"].items():
            fig, ps = parse(fname)
            if fig is None: continue
            per_slide.setdefault(s, {}).setdefault(fig, []).append(fname)
            if ps:
                for p in ps: panels.setdefault((fig, p), []).append(s)
            else:
                whole.setdefault(fig, []).append(s)
    for fig in sorted(set(whole) | {f for f, _ in panels}):
        if whole.get(fig):
            parts = sorted({s for (f, _), sl in panels.items() if f == fig for s in sl})
            if parts:
                conflicts.append(f"Fig.{fig} used WHOLE on slide(s) {sorted(set(whole[fig]))} and as panels on {parts}: show it whole once, then only panels")
    for (fig, p), sl in sorted(panels.items()):
        if len(set(sl)) > 1:
            conflicts.append(f"Fig.{fig}{p} repeats on slides {sorted(set(sl))}: keep a panel on the slide where it carries the argument")
    for s, figs in sorted(per_slide.items()):
        for fig, names in figs.items():
            if len(names) > 1 and any(not parse(n)[1] for n in names):
                conflicts.append(f"slide {s}: Fig.{fig} appears twice (whole figure next to its own panel)")
    out = {"plan": plan, "summary": summary,
           "figure_conflicts": conflicts,
           "thresholds": {"max_padding": a.max_padding, "min_area_pct": a.min_area, "tradeoff_allowed": a.allow_tradeoff},
           "_note": "Slots not listed in a page's imgs keep the template's own picture. Never drop an unrelated figure into a slot to fill it. Figure conflicts come from using one original figure whole and in parts, or repeating a panel; fix them in need.json before building."}
    j = json.dumps(out, ensure_ascii=False, indent=1)
    if a.json:
        open(a.json, "w", encoding="utf-8").write(j)
    for s in summary:
        if s["status"] == "no template page has enough picture slots":
            print(f"  p{s['deck_page']:>2}  {s['status']}"); continue
        flag = {"fit": "OK      ", "tradeoff": "TRADEOFF", "NO FIT": "NO FIT  ", "TOO SMALL": "TOO SMALL"}[s["status"]]
        detail = "  ".join(f"{x['figure']}->{x['slot']}({x['slot_ar']:.2f}) pad {x['padding_pct']}% area {x['displayed_area_pct']}%" for x in s["figures"])
        print(f"  p{s['deck_page']:>2}  {flag} tpl{s['template_page']:>2}  {detail}")
    bad = [s for s in summary if s["status"] == "NO FIT"]
    if conflicts:
        print("\n  FIGURE CONFLICTS (one original figure used inconsistently across slides):")
        for c in conflicts:
            print(f"    - {c}")
        print(f"    fix need.json so each original figure is used one way; or pass --allow-repeats if a repeat is deliberate")
    if conflicts and not a.allow_repeats:
        sys.exit(2)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
