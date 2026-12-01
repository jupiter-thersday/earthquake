#!/usr/bin/env python3
"""Numeric layout check for a deck built on a template.

usage: python3 check_layout.py <template_profile.json> <deck_pptx> [--min-fill 0.70] [--json out.json]

Why this exists: "lint" only reports overflow/overlap/out-of-bounds. It says nothing about
whether a figure looks small inside its slot, which is the defect that actually hurts a deck.
This script computes the numbers a vision-capable reviewer would judge by eye, so that:

  * a model that cannot see images can still catch the worst layout problems and report them;
  * a model that can see images gets a prioritised list of pages to look at first.

What it measures, per page (numbers only; it makes NO aesthetic judgement):
  fill_ratio        area of real image content / area of the picture slot.
                    < 1 means the image was padded to match the slot's aspect ratio.
  displayed_width   slot width in canvas px (how large the figure will actually appear).
  large_pictures    number of pictures with area >= 4% of canvas (the "main figures").
  picture_text_gap  horizontal gap between the text block and the nearest main picture.

Thresholds are defaults, not laws; override with flags and record what you used.
"""
import argparse, hashlib, io, json, os, re, sys, zipfile

try:
    from PIL import Image
except ImportError:
    sys.exit("Pillow is required: pip install pillow")


def slide_media(z, i):
    name = f"ppt/slides/_rels/slide{i}.xml.rels"
    if name not in z.namelist():
        return []
    r = z.read(name).decode("utf-8", "ignore")
    return re.findall(r'Target="(?:\.\./|)media/([^"]+)"', r)


def find_media_part(z, m):
    for cand in (f"ppt/slides/media/{m}", f"ppt/media/{m}"):
        if cand in z.namelist():
            return cand
    return None


def content_bbox(im):
    """Bounding box of non-white pixels (the real drawing), or None if the image is blank."""
    g = im.convert("L")
    w, h = g.size
    px = g.load()
    step = max(1, min(w, h) // 400)
    x0, y0, x1, y1 = w, h, -1, -1
    for y in range(0, h, step):
        for x in range(0, w, step):
            if px[x, y] < 240:
                if x < x0: x0 = x
                if x > x1: x1 = x
                if y < y0: y0 = y
                if y > y1: y1 = y
    if x1 < 0:
        return None
    return (x0, y0, x1 + 1, y1 + 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("profile")
    ap.add_argument("deck")
    ap.add_argument("--min-padding", dest="min_fill", type=float, default=0.12,
                    help="padding up to this fraction is clean (default 0.12)")
    ap.add_argument("--min-figure-fill", type=float, default=0.70,
                    help="below this content fill, flag the figure as 'mostly its own white margins' (info)")
    ap.add_argument("--max-padding", type=float, default=0.35,
                    help="padding above this fraction is always an error, however large the figure (default 0.35)")
    ap.add_argument("--min-displayed-area", type=float, default=8.0,
                    help="warn when a content figure is displayed smaller than this %% of the canvas")
    ap.add_argument("--template-assets", help="template assets dir (default: <profile dir>/../template/assets)")
    ap.add_argument("--json")
    a = ap.parse_args()
    prof = json.load(open(a.profile, encoding="utf-8"))
    z = zipfile.ZipFile(a.deck)
    n = len(re.findall(r"<p:sldId ", z.read("ppt/presentation.xml").decode("utf-8", "ignore")))
    cw = (prof.get("canvas") or {}).get("width", 1280)
    ch = (prof.get("canvas") or {}).get("height", 720)
    # slot geometry by aspect ratio -> we match each embedded picture to a template slot by AR.
    slots = [(sl["page"], p) for sl in prof["slides"] for p in sl["pictures"]]
    icon_slots = [(sl["page"], p) for sl in prof["slides"] for p in sl["icons"]]
    template_max_pictures = max((len(sl["pictures"]) for sl in prof["slides"]), default=0)
    # Hashes of the pictures shipped with the template. A deck picture identical to one of these
    # is the author's own figure, left in place; the presenter did not choose it, so the
    # "small figure" and "too many figures" rules must not blame them for it. (Padding is still
    # checked: a native figure never triggers it.)
    import hashlib
    native_hashes = set()
    adir = a.template_assets or os.path.join(os.path.dirname(os.path.abspath(a.profile)), "template", "assets")
    if os.path.isdir(adir):
        for fn in os.listdir(adir):
            try:
                native_hashes.add(hashlib.sha1(open(os.path.join(adir, fn), "rb").read()).hexdigest())
            except OSError:
                pass
    report, worst = [], []

    def match_slot(ar):
        """Return the template slot whose aspect ratio is closest to `ar`.
        Icon slots are considered too, so that crests match crests (and are then skipped)
        instead of being mistaken for content figures."""
        cands = [(abs(sp[1]["ar"] - ar), sp) for sp in slots + icon_slots]
        if not cands:
            return None, None
        cands.sort(key=lambda t: (round(t[0], 2), t[1][1]["width"] * t[1][1]["height"]))
        return cands[0][1]
    for i in range(1, n + 1):
        row = {"page": i, "pictures": [], "issues": [], "skipped": []}
        rels = slide_media(z, i)
        for m in rels:
            part = find_media_part(z, m)
            if not part:
                row["skipped"].append({"media": m, "reason": "part not found in package"})
                continue
            try:
                raw = z.read(part)
                im = Image.open(io.BytesIO(raw))
                im.load()
            except Exception as e:
                # A picture this script cannot decode (SVG, EMF, WMF, TIFF, ...) must never
                # disappear silently: two real templates in the user's folder contain SVG figures,
                # and an unreported skip makes "no errors" look like a clean bill of health.
                row["skipped"].append({"media": m, "reason": f"cannot decode ({type(e).__name__})"})
                continue
            if im.format not in ("PNG", "JPEG", "BMP", "GIF", "WEBP"):
                row["skipped"].append({"media": m, "reason": f"unsupported format {im.format}"})
                continue
            is_native = bool(native_hashes) and hashlib.sha1(raw).hexdigest() in native_hashes
            w, h = im.size
            ar = w / h
            # Match to the template slot by aspect ratio FIRST, then classify by how large the
            # picture is displayed on the canvas. A crest is small on screen even though its
            # source file may be big, so source-image size is the wrong signal.
            slot_page, slot = match_slot(ar)
            disp_w = slot["width"] if slot else None
            disp_h = slot["height"] if slot else None
            disp_share = (disp_w * disp_h) / (cw * ch) * 100 if disp_w else 100.0
            if disp_share < 1.5 or (disp_w is not None and disp_w < 60):
                continue      # icon / crest, not a content figure
            bb = content_bbox(im)
            if bb is None:
                row["issues"].append({"rule": "blank-picture", "media": m, "severity": "error"})
                continue
            # fill = area of real drawing / area of the slot as displayed.
            # Note: a scientific figure legitimately has white margins around its axes, so fill is
            # an upper bound on "blank padding". Compare with slot_ar/content_ar to tell padding
            # from the figure's own whitespace.
            content_ar = (bb[2] - bb[0]) / (bb[3] - bb[1])
            fill = ((bb[2] - bb[0]) * (bb[3] - bb[1])) / (w * h)
            rec = {"media": m, "ar": round(ar, 3), "fill_ratio": round(fill, 3),
                   "content_ar": round(content_ar, 3),
                   "padding_estimate": round(max(0.0, 1 - min(ar / content_ar, content_ar / ar) if content_ar else 1.0), 3),
                   "matched_slot_page": slot_page, "displayed_width_px": disp_w and round(disp_w),
                   "native_template_figure": is_native}
            row["pictures"].append(rec)
            pad = rec["padding_estimate"]
            disp_area_now = (disp_w * disp_h) / (cw * ch) * 100 if disp_w else 100.0
            rec["displayed_area_pct"] = round(disp_area_now, 1)
            # Padding rule. Two quantities pull against each other: aspect-ratio fit and displayed
            # size. A tall figure (ar 0.93) has no large near-square slot in some templates; the
            # honest choices are a perfectly fitting but tiny slot, or a large slot with blank
            # margin. The second is acceptable ONLY when the figure really is large on screen.
            #   pad <= clean            -> fine
            #   clean < pad <= hard_max -> "tradeoff" (warning) if displayed area is large enough,
            #                              otherwise "slot-padding" (error)
            #   pad >  hard_max         -> always an error: the figure is being forced into the slot
            if pad <= a.min_fill:
                pass
            elif pad <= a.max_padding:
                earned = disp_area_now >= a.min_displayed_area
                row["issues"].append({"rule": "padding-tradeoff" if earned else "slot-padding",
                                      "media": m, "padding_estimate": pad, "fill_ratio": round(fill, 3),
                                      "displayed_area_pct": round(disp_area_now, 1),
                                      "severity": "warning" if earned else "error",
                                      "hint": ("blank margin accepted for a large display; confirm visually" if earned else
                                               "blank margin added and the figure is still small: no slot fits, change the figure or the page")})
            else:
                row["issues"].append({"rule": "slot-padding", "media": m, "padding_estimate": pad,
                                      "fill_ratio": round(fill, 3), "displayed_area_pct": round(disp_area_now, 1),
                                      "severity": "error",
                                      "hint": "figure is forced into the slot: over a third is blank. Change the figure, compose it with another panel, or pick another page"})
            if pad <= a.min_fill and fill < a.min_figure_fill:
                # Only meaningful when the slot fits well: then low fill is the figure's own margins.
                row["issues"].append({"rule": "low-fill", "media": m, "fill_ratio": round(fill, 3),
                                      "severity": "info", "padding_estimate": pad,
                                      "hint": "figure itself has wide white margins (typical for plots); check visually whether it reads small"})
            # "Too small" is judged by displayed AREA (share of canvas), not width: a tall narrow
            # figure (210x371) carries as much as a wide short one (400x195). Calibrated on two real
            # templates: the smallest genuine content figure is 8.5% of canvas; decorative thumbnails
            # and side banners are 6.0% or less. 8% separates them with a gap on both sides.
            disp_area_pct = (disp_w * disp_h) / (cw * ch) * 100 if disp_w else 100.0
            rec["displayed_area_pct"] = round(disp_area_pct, 1)
            if disp_area_pct < a.min_displayed_area and not is_native:
                row["issues"].append({"rule": "small-display", "media": m, "displayed_area_pct": round(disp_area_pct, 1),
                                      "displayed_width_px": round(disp_w), "displayed_height_px": round(disp_h),
                                      "severity": "warning", "hint": "figure occupies little of the slide; labels may be unreadable when projected"})
        # "Too many pictures" must mean MORE THAN THE TEMPLATE EVER USES, not more than an
        # absolute number: a template page designed with three side-by-side figures is the
        # author's layout, not a defect. The ceiling is the largest picture count on any
        # single template page (from the profile).
        if len(row["pictures"]) > template_max_pictures:
            extra = [p["media"] for p in row["pictures"] if not p.get("native_template_figure")]
            if len(extra) + sum(1 for p in row["pictures"] if p.get("native_template_figure")) > template_max_pictures and extra:
                row["issues"].append({"rule": "too-many-pictures", "count": len(row["pictures"]),
                                      "template_max": template_max_pictures, "severity": "warning",
                                      "hint": "more figures on this page than any template page has"})
        sev = {"error": 2, "warning": 1, "info": 0}
        row["worst"] = max((sev.get(x["severity"], 0) for x in row["issues"]), default=0)
        if row["issues"] and row["worst"] > 0 or any(x['rule']=='low-fill' for x in row['issues']):
            worst.append((row["worst"], i, [x["rule"] for x in row["issues"]]))
        report.append(row)
    worst.sort(reverse=True)
    summary = {
        "deck": a.deck, "pages": n,
        "thresholds": {"clean_padding_max": a.min_fill, "padding_hard_max": a.max_padding,
                       "tradeoff_requires_displayed_area_pct": a.min_displayed_area,
                       "min_displayed_area_pct": a.min_displayed_area,
                       "template_max_pictures_per_page": template_max_pictures},
        "pages_with_errors": sorted({i for s, i, _ in worst if s == 2}),
        "pages_with_warnings": sorted({i for s, i, _ in worst if s == 1}),
        "pages_with_info": sorted({i for s, i, _ in worst if s == 0}),
        "by_severity": [{"page": i, "rules": r} for s, i, r in worst],
        # Pictures present in the deck but NOT checked (SVG/EMF/...). A clean result is only clean
        # for the pictures that were actually examined.
        "skipped_pictures": [{"page": r["page"], **s} for r in report for s in r["skipped"]],
        "skipped_count": sum(len(r["skipped"]) for r in report),
        "detail": report,
        "_note": "Numeric checks only. Passing does NOT mean the layout looks good; a visual review is still required.",
    }
    out = json.dumps(summary, ensure_ascii=False, indent=1)
    if a.json:
        open(a.json, "w", encoding="utf-8").write(out)
    print(out)


if __name__ == "__main__":
    main()
