#!/usr/bin/env python3
"""Build a structural profile of a converted template package.

usage: python3 profile_template.py <template_dir> [--json out.json]

<template_dir> is the `template/` folder produced by
the deck engine's convert (contains slides/NN.slide, theme.json, manifest.json).

Output: a JSON profile describing every slide (pictures, tables, text slots,
page-number fields) plus deck-level facts (navigation shape, page-number shape,
picture-slot aspect-ratio distribution).

Design rules:
  - No template-specific constants. Everything is derived from the files.
  - Slide *roles* are heuristic guesses with a confidence and the evidence used;
    they must be confirmed against screenshots by a vision-capable reviewer.
  - Coordinates are canvas pixels as written in the DSL.
"""
import argparse, glob, json, os, re, statistics, sys

PIC = re.compile(r'<Picture id="(\w+)" src="([^"]+)"(.*?)/>', re.S)
NUM = lambda k, s: (re.search(k + r':\s*(-?[\d.]+)', s) or [None, None])[1]
TEXT = re.compile(r'\{"r":\{"t":"([^"]*)"')


def slide_profile(path, canvas_w=1280, canvas_h=720):
    s = open(path, encoding="utf-8").read()
    pics, icons, small = [], [], []
    # Classify by area share of the canvas, not absolute pixels, so the rule holds on any canvas size.
    # Calibrated on two real templates: cover crests are exactly ~1.0% of canvas in both; the next
    # smallest picture anywhere is 1.75%. 1.5% separates them. Items between 1.5% and 4% are kept as
    # pictures but flagged in `small` so a reviewer decides whether they are decoration or content.
    canvas_area = canvas_w * canvas_h
    for pid, src, rest in PIC.findall(s):
        L, T = NUM("left", rest), NUM("top", rest)
        W, H = float(NUM("width", rest) or 0), float(NUM("height", rest) or 0)
        if W <= 0 or H <= 0:
            continue
        share = (W * H) / canvas_area * 100
        item = {"id": pid, "left": float(L or 0), "top": float(T or 0),
                "width": W, "height": H, "ar": round(W / H, 3), "area_pct_of_canvas": round(share, 2),
                "fit": (re.search(r'objectFit="(\w+)"', rest) or [None, None])[1]}
        if share < 1.5:
            icons.append(item)
        else:
            pics.append(item)
            if share < 4:
                small.append(item["id"])
    tables = []
    for m, b in re.findall(r'<Table id="(\w+)"(.*?)/>', s, re.S):
        cells_at = b.find("cells={[")
        body = b[cells_at:] if cells_at >= 0 else ""
        tables.append({"id": m, "left": float(NUM("left", b) or 0), "top": float(NUM("top", b) or 0),
                       "width": float(NUM("width", b) or 0), "height": float(NUM("height", b) or 0),
                       "cell_text_count": len(re.findall(r"text:", body)),
                       "_note": "row/col structure must be read with the deck engine's inspect (deck_engine.py); not derived here"})
    texts = TEXT.findall(s)
    # Page number: a <p:fld> run (auto page field) and, in the SAME shape, a "/NN" text run.
    # A template may carry unrelated "/NN" labels elsewhere (e.g. a vertical side tag), so the
    # denominator only counts when it shares a shape with the field.
    flds, denoms = [], []
    for shape in re.findall(r"<Shape [^>]*?/>", s, re.S):
        f = re.search(r'\{"fld":\{"t":"([^"]*)"', shape)
        if f:
            flds.append(f.group(1))
            d = re.search(r'"t":"/(\d+)"', shape)
            if d:
                denoms.append(d.group(1))
    other_slash = sorted(set(re.findall(r'"t":"/(\d+)"', s)) - set(denoms))
    bullets = len(re.findall(r'"buChar"', s))
    autonum = len(re.findall(r'"buAutoNum"', s))
    # List the body-text boxes as they are (size in canvas px, smallest font in pt). This is
    # deliberately NOT turned into a "characters this page can hold" number: an attempt to do so
    # was off by up to 7x on a real template (auto-fit boxes report their current height, not
    # their capacity; some boxes carry the font size at paragraph level). Read the sizes and
    # compare with the capacity table in references/layout.md instead.
    body_boxes = []
    for m in re.finditer(r"<Shape [^>]*?/>", s, re.S):
        blk = m.group(0)
        if '"t":"' not in blk and '{"fld"' not in blk: continue
        st = re.search(r"width: (-?[\d.]+), height: (-?[\d.]+)", blk)
        szs = [int(x) / 100 for x in re.findall(r'"sz":(\d+)', blk)]
        if not st: continue
        w, h = float(st.group(1)), float(st.group(2))
        fs = min(szs) if szs else None
        if w * h < canvas_w * canvas_h * 0.02 or (fs is not None and fs > 26): continue   # heading / label
        body_boxes.append({"id": re.search(r'id="(\w+)"', blk).group(1), "w": round(w), "h": round(h),
                           "font_pt": fs, "autofit": "spAutoFit" in blk,
                           "sample": "".join(re.findall(r'"t":"([^"]*)"', blk))[:16]})
    body_boxes.sort(key=lambda b: -(b["w"] * b["h"]))
    return {"pictures": pics, "icons": icons, "small_picture_ids": small, "tables": tables,
            "text_runs": len(texts), "text_sample": [t[:24] for t in texts[:6]],
            "body_text_boxes": body_boxes,
            "page_field": flds[0] if flds else None,
            "page_denominator": denoms[0] if denoms else None,
            "other_slash_number_labels": other_slash,
            "bullet_paras": bullets, "autonum_paras": autonum}


def guess_role(sp, idx, n):
    """Heuristic slide role. Returns (role, confidence, evidence)."""
    big = sp["pictures"]
    ev = []
    if idx == 0 and sp["text_runs"] <= 6:
        return "cover", "medium", "first slide, few text runs"
    if idx == n - 1 and sp["text_runs"] <= 2 and not sp["tables"]:
        return "closing", "medium", "last slide, almost no text"
    if sp["tables"]:
        ev.append("has table")
    if big and max(p["width"] * p["height"] for p in big) > 120000:
        ev.append("large picture")
        return "picture-content", "medium", ", ".join(ev)
    if big:
        ev.append("picture")
    if sp["text_runs"] >= 8 and not big:
        return "text-content", "low", "many text runs, no picture"
    if sp["text_runs"] <= 2 and not big:
        return "divider-or-nav", "low", "almost no text, no picture"
    return "content", "low", ", ".join(ev) or "mixed"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("template_dir")
    ap.add_argument("--json")
    a = ap.parse_args()
    tdir = a.template_dir
    files = sorted(glob.glob(os.path.join(tdir, "slides", "*.slide")))
    if not files:
        sys.exit(f"no .slide files under {tdir}/slides")
    man = {}
    mpath = os.path.join(tdir, "manifest.json")
    if os.path.exists(mpath):
        man = json.load(open(mpath, encoding="utf-8"))
    cw, ch = (man.get("canvas") or {}).get("width", 1280), (man.get("canvas") or {}).get("height", 720)
    slides = []
    for i, f in enumerate(files):
        sp = slide_profile(f, cw, ch)
        role, conf, ev = guess_role(sp, i, len(files))
        sp.update({"page": i + 1, "file": os.path.basename(f), "role_guess": role,
                   "role_confidence": conf, "role_evidence": ev})
        slides.append(sp)
    ars = [p["ar"] for sl in slides for p in sl["pictures"]]
    nav_titles = [sl["page"] for sl in slides if "报告提纲" in sl["text_sample"] or "目录" in sl["text_sample"] or "提纲" in sl["text_sample"]]
    has_fld = any(sl["page_field"] is not None for sl in slides)
    has_den = any(sl["page_denominator"] for sl in slides)
    if has_fld and has_den:
        pn = "field+text-denominator"
    elif has_fld:
        pn = "field-only"
    else:
        pn = "none"
    def bucket(ar):
        return "wide(>2)" if ar > 2 else ("landscape(1.3-2)" if ar >= 1.3 else ("square(0.9-1.3)" if ar >= 0.9 else "portrait(<0.9)"))
    dist = {}
    for ar in ars:
        dist[bucket(ar)] = dist.get(bucket(ar), 0) + 1
    prof = {
        "source": man.get("sourceFile"), "slide_count": len(slides),
        "canvas": man.get("canvas"), "asset_count": man.get("assetCount"),
        "navigation": {"toc_like_pages": nav_titles, "count": len(nav_titles)},
        "page_number": {"shape": pn, "denominators": sorted({sl["page_denominator"] for sl in slides if sl["page_denominator"]}),
                        "unrelated_slash_number_labels": sorted({x for sl in slides for x in sl["other_slash_number_labels"]}),
                        "_note": "unrelated_slash_number_labels are '/NN' texts NOT in the page-number shape; do not treat them as the page count"},
        "picture_slots": {"total": len(ars), "aspect_buckets": dist,
                          "median_ar": round(statistics.median(ars), 3) if ars else None},
        "autonum_paragraphs": sum(sl["autonum_paras"] for sl in slides),
        "tables": sum(len(sl["tables"]) for sl in slides),
        "slides": slides,
        "_note": "role_guess is heuristic and must be confirmed visually; picture/field/table counts are exact.",
    }
    out = json.dumps(prof, ensure_ascii=False, indent=1)
    if a.json:
        open(a.json, "w", encoding="utf-8").write(out)
    print(out)


if __name__ == "__main__":
    main()
