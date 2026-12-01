#!/usr/bin/env python3
"""Find, crop and check the panels of a journal figure, without any hard-coded coordinates.

usage:
  python3 crop_panels.py find  <figure.png> [--json out.json] [--min-frame 0.15]
  python3 crop_panels.py crop  <figure.png> --box "B:55,449,372,775" [--box ...] --out <dir> [--prefix fig1]
  python3 crop_panels.py edge  <panel.png> [<panel.png> ...] [--cut 0.60]

  find   detect rectangular panel frames (long dark horizontal + vertical runs that meet at
         corners) and print candidate boxes. Candidates only: a plot with axes but no frame
         will not be detected, so the list can be incomplete. Confirm against the image.
  crop   cut the boxes you decided on and save them as <prefix><panels>.png. Padding may be
         given per box with a 5th value: "A:10,10,500,400,6" expands the box on all sides.
  edge   measure the share of dark pixels along each of the four edges of an already-cut panel.
         A high share means the cut runs along a solid line (axis or frame): labels or ticks
         just outside are likely lost.

Why this exists: the first version of this step was a script with fifteen hard-coded
(l, t, r, b) tuples for one paper. Nothing in it survived a change of paper. The detection
here is generic; the decision stays with whoever can see the image.

Panel letters: upper-case A..Z directly after the prefix, e.g. fig1BCD. Suffixes after the
letters (_v2) are allowed in file names and ignored by the figure checks.
"""
import argparse, json, os, re, sys

try:
    from PIL import Image
except ImportError:
    sys.exit("Pillow is required: pip install pillow")

LETTERS = re.compile(r"^([A-Z]{1,6})(?:_.*)?$")


def runs(mask, min_len):
    """Maximal runs of True in `mask` that are at least `min_len` long -> [(start, end_inclusive)]."""
    out, s = [], None
    for i, v in enumerate(mask):
        if v and s is None:
            s = i
        elif not v and s is not None:
            if i - s >= min_len:
                out.append((s, i - 1))
            s = None
    if s is not None and len(mask) - s >= min_len:
        out.append((s, len(mask) - 1))
    return out


def dark_mask(im, thresh):
    g = im.convert("L")
    w, h = g.size
    px = g.load()
    return [[px[x, y] < thresh for x in range(w)] for y in range(h)], w, h


def find_frames(path, min_frame, thresh):
    """Rectangles whose four sides are long dark runs. Returns boxes sorted by area, largest first.

    A row is a horizontal frame line if it holds a dark run covering at least `min_frame` of the
    width; likewise columns. A frame exists where a horizontal pair of runs and a vertical pair of
    runs overlap in both directions, i.e. the four lines meet at corners.
    """
    im = Image.open(path)
    dark, w, h = dark_mask(im, thresh)
    hlines = []   # (y, x0, x1)
    for y in range(h):
        for a0, a1 in runs(dark[y], int(w * min_frame)):
            hlines.append((y, a0, a1))
    vlines = []   # (x, y0, y1)
    for x in range(w):
        col = [dark[y][x] for y in range(h)]
        for a0, a1 in runs(col, int(h * min_frame)):
            vlines.append((x, a0, a1))
    # Merge lines that sit next to each other (a frame 2-3 px thick) into single candidates.
    def merge(lines):
        lines = sorted(lines)
        out = []
        for ln in lines:
            if out and abs(ln[0] - out[-1][-1][0]) <= 2 and abs(ln[1] - out[-1][-1][1]) <= 3 and abs(ln[2] - out[-1][-1][2]) <= 3:
                out[-1].append(ln)
            else:
                out.append([ln])
        return [(grp[len(grp) // 2][0], grp[0][1], grp[-1][2]) for grp in out]
    hlines, vlines = merge(hlines), merge(vlines)
    boxes = []
    for i, (y0, xa0, xa1) in enumerate(hlines):
        for y1, xb0, xb1 in hlines:
            if y1 - y0 < h * min_frame:
                continue
            x0 = max(xa0, xb0); x1 = min(xa1, xb1)
            if x1 - x0 < w * min_frame:
                continue
            # The two horizontal lines must be joined by vertical lines at both ends. A tick or a
            # tick-label stroke that touches the frame can extend a horizontal run a few pixels past
            # the corner, so look for the vertical line within a small window and snap the box edge
            # to where the vertical line really is.
            def snap(x):
                cands = [vx for vx, vy0, vy1 in vlines if vy0 <= y0 + 3 and vy1 >= y1 - 3 and abs(vx - x) <= 6]
                return min(cands, key=lambda vx: abs(vx - x)) if cands else None
            xl, xr = snap(x0), snap(x1)
            if xl is not None and xr is not None and xr - xl >= w * min_frame:
                boxes.append((xl, y0, xr + 1, y1 + 1))
    # Drop boxes contained in, or nearly the same as, another box (the inner face of a thick
    # frame, or two frames that share three sides).
    uniq = []
    for b in sorted(set(boxes), key=lambda b: -(b[2] - b[0]) * (b[3] - b[1])):
        ba = (b[2] - b[0]) * (b[3] - b[1])
        dup = False
        for u in uniq:
            iw = max(0, min(u[2], b[2]) - max(u[0], b[0])); ih = max(0, min(u[3], b[3]) - max(u[1], b[1]))
            if ba and (iw * ih) / ba >= 0.90:
                dup = True; break
        if not dup:
            uniq.append(b)
    return im.size, uniq


def edge_stats(path, thresh):
    """Share of dark pixels along each edge of the image -> {top, bottom, left, right} in 0..1."""
    im = Image.open(path)
    dark, w, h = dark_mask(im, thresh)
    def share(seq):
        return round(sum(seq) / len(seq), 3) if seq else 0.0
    return {"size": [w, h],
            "top": share(dark[0]), "bottom": share(dark[h - 1]),
            "left": share([dark[y][0] for y in range(h)]), "right": share([dark[y][w - 1] for y in range(h)])}


def parse_box(spec):
    """"B:55,449,372,775[,pad]" -> ("B", (l, t, r, b), pad)"""
    m = re.match(r"^\s*([A-Z]{1,6})\s*:\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)(?:\s*,\s*(\d+))?\s*$", spec)
    if not m:
        sys.exit(f"bad --box {spec!r}: expected LETTERS:l,t,r,b[,pad] with upper-case letters")
    g = m.groups()
    return g[0], (int(g[1]), int(g[2]), int(g[3]), int(g[4])), int(g[5] or 0)
def emit(obj, json_path):
    j = json.dumps(obj, ensure_ascii=False, indent=1)
    if json_path:
        open(json_path, "w", encoding="utf-8").write(j)
    return j


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("find", help="detect candidate panel frames in one figure")
    f.add_argument("figure")
    f.add_argument("--min-frame", type=float, default=0.15, help="shortest frame line as a share of the image side (default 0.15)")
    f.add_argument("--thresh", type=int, default=100, help="luminance below which a pixel counts as dark (default 100)")
    f.add_argument("--json")
    c = sub.add_parser("crop", help="cut boxes you decided on")
    c.add_argument("figure")
    c.add_argument("--box", action="append", required=True, help='LETTERS:l,t,r,b[,pad] ; repeatable, e.g. "B:55,449,372,775"')
    c.add_argument("--out", required=True)
    c.add_argument("--prefix", required=True, help="file prefix, e.g. fig1 -> fig1B.png")
    c.add_argument("--json")
    e = sub.add_parser("edge", help="check whether cut panels run along solid lines")
    e.add_argument("panels", nargs="+")
    e.add_argument("--cut", type=float, default=0.60, help="edge dark share at or above which the cut is flagged (default 0.60)")
    e.add_argument("--thresh", type=int, default=100)
    e.add_argument("--json")
    a = ap.parse_args()

    if a.cmd == "find":
        if not os.path.isfile(a.figure):
            sys.exit(f"MISSING INPUT: {a.figure}")
        size, boxes = find_frames(a.figure, a.min_frame, a.thresh)
        W, H = size
        out = {"figure": a.figure, "size": [W, H], "min_frame": a.min_frame, "thresh": a.thresh,
               "candidates": [{"box": list(b), "w": b[2] - b[0], "h": b[3] - b[1],
                               "ar": round((b[2] - b[0]) / (b[3] - b[1]), 3),
                               "area_pct": round((b[2] - b[0]) * (b[3] - b[1]) / (W * H) * 100, 1)} for b in boxes],
               "_note": "Candidates only. Only panels with a drawn rectangular frame are found; axes-only plots are missed. "
                        "Boxes are frame lines, not labels: expand with padding to include axis labels and the panel letter. "
                        "Confirm against the image before cropping."}
        emit(out, a.json)
        print(f"  {os.path.basename(a.figure)} {W}x{H}: {len(boxes)} candidate frame(s)")
        for cnd in out["candidates"]:
            print(f"    box {cnd['box']}  {cnd['w']}x{cnd['h']}  ar {cnd['ar']}  area {cnd['area_pct']}%")
        if not boxes:
            print("    (none found: the figure probably has no drawn frame; measure by eye or with `edge` after a trial cut)")

    elif a.cmd == "crop":
        if not os.path.isfile(a.figure):
            sys.exit(f"MISSING INPUT: {a.figure}")
        os.makedirs(a.out, exist_ok=True)
        im = Image.open(a.figure)
        W, H = im.size
        done = []
        for spec in a.box:
            letters, (l, t, r, b), pad = parse_box(spec)
            l, t, r, b = max(0, l - pad), max(0, t - pad), min(W, r + pad), min(H, b + pad)
            if r <= l or b <= t:
                sys.exit(f"bad --box {spec!r}: empty box after padding")
            # A panel a few pixels on a side is a measurement error, not a figure. Refuse it rather
            # than write a file that will later fail inside the deck with a confusing message.
            if r - l < 40 or b - t < 40:
                sys.exit(f"bad --box {spec!r}: {r - l}x{b - t} px is too small to be a panel; check the coordinates")
            cut = im.crop((l, t, r, b))
            if cut.mode == "RGBA":
                bg = Image.new("RGB", cut.size, "white"); bg.paste(cut, mask=cut.split()[3]); cut = bg
            name = f"{a.prefix}{letters}.png"
            cut.save(os.path.join(a.out, name))
            st = edge_stats(os.path.join(a.out, name), 100)
            done.append({"file": name, "box": [l, t, r, b], "size": list(cut.size), "ar": round(cut.width / cut.height, 3),
                         "edge_dark_share": {k: st[k] for k in ("top", "bottom", "left", "right")}})
            print(f"    {name:<22} box {(l, t, r, b)}  {cut.width}x{cut.height}  ar {cut.width / cut.height:.2f}  edges t{st['top']:.2f} b{st['bottom']:.2f} l{st['left']:.2f} r{st['right']:.2f}")
        emit({"figure": a.figure, "out": a.out, "crops": done}, a.json)

    elif a.cmd == "edge":
        rows, flagged = [], []
        for p in a.panels:
            if not os.path.isfile(p):
                sys.exit(f"MISSING INPUT: {p}")
            st = edge_stats(p, a.thresh)
            hot = [k for k in ("top", "bottom", "left", "right") if st[k] >= a.cut]
            rows.append({"file": os.path.basename(p), **st, "cut_on": hot})
            if hot:
                flagged.append(os.path.basename(p))
            print(f"    {os.path.basename(p):<28} t{st['top']:.2f} b{st['bottom']:.2f} l{st['left']:.2f} r{st['right']:.2f}  {'CUT ON ' + ','.join(hot) if hot else 'clean'}")
        out = {"cut_threshold": a.cut, "panels": rows, "cut_on_solid_line": flagged,
               "ok": not flagged,
               "_note": "A high dark share on an edge means the cut runs along a drawn line. That is not always wrong "
                        "(a frame line at the very edge is fine); it means look: ticks, axis titles or the panel letter "
                        "just outside may have been lost. A clean edge proves nothing about labels being complete."}
        emit(out, a.json)
        print(f"  EDGES {'FLAGGED ' + str(flagged) if flagged else 'no edge runs on a solid line'}")
        sys.exit(1 if flagged else 0)


if __name__ == "__main__":
    main()

