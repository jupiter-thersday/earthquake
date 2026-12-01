#!/usr/bin/env python3
"""Measure the REAL render of a page against its own page DSL, with pixel statistics.

Why: `set-text --dry-run` measures text with a substitute font. On one template it reported a
22-character title with digits as overflowing by 48px (the real font kept it on one line) and a
20-character pure-Chinese title as fitting (the real font wrapped it onto two lines). So a dry-run
number cannot settle how much text a box holds. This tool reads the rendered PNG instead.

Everything it needs comes from the page DSL, never from a constant:
  - the decoration line   the <Connector type="line"> on the page (position, stroke colour, width)
  - the title's ink colour  the run colour (rPr ... srgbClr) of the box named by --title
  - box edges              the style of the box named by --title / --body
Picture slots on the page are excluded from body ink, so a figure next to the text is not counted.

usage:
  python3 measure_shot.py <page.slide> <shot.png> [--title <id>] [--body <id>]... [--tol 40] [--json]

  --title  id of the box that carries the page's claim. Not guessed: which box is the title differs
           between templates.
  --body   id of a text box whose text must stay inside it. Repeatable.

Reports (canvas px of the DSL):
  rule          y_top, y_bot, x_left, x_right
  title         lines, top, bottom, left, right, gap_to_rule (= rule.y_top - title.bottom),
                crosses_rule (gap <= 0: touching the line counts), past_rule_ends,
                clipped_top (ink touches the canvas top edge)
  body[id]      lines, ink_top, ink_bottom, frame_bottom, overflow_px (>0 means past the box bottom),
                next, clearance_px (the top of the nearest element below in the same column, minus
                ink_bottom; > 0 means the text does not touch what comes after it),
                overflow_x_left / overflow_x_right (>0 means ink past the box's left / right edge;
                measured across the canvas width over the box's own rows, other elements left out)
Exit code is always 0: it reports numbers, it does not pass judgement. build_pages.py does.
"""
import argparse
import json
import re
import sys

from PIL import Image

TAG = re.compile(r"<(Shape|Picture|Connector)\s+id=\"([0-9a-f]+)\"")
POS = re.compile(r"left:\s*\"?([-\d.]+)\"?,\s*top:\s*\"?([-\d.]+)\"?,\s*width:\s*\"?([-\d.]+)\"?,\s*height:\s*\"?([-\d.]+)\"?")
STYLE = re.compile(r"style=\{\{(.*?)\}\}", re.S)
CANVAS = re.compile(r"width:\s*(\d+),\s*height:\s*(\d+)")
RUNCLR = re.compile(r"\{\"r\":\{\"t\":\"(?:[^\"\\\\]|\\\\.)*\",\"rPr\":\{.*?\"srgbClr\":\{\"val\":\"([0-9A-Fa-f]{6})\"")
STROKE = re.compile(r"stroke:\s*'#([0-9A-Fa-f]{6})'")
STROKE_W = re.compile(r"strokeWidth:\s*(\d+(?:\.\d+)?)")
COLOR = re.compile(r"srgbClr\":\{\"val\":\"([0-9A-Fa-f]{6})\"")


def elements(s):
    """(tag, id, block) for every self-closing element, in file order."""
    out = []
    for m in TAG.finditer(s):
        end = s.find("/>", m.end())
        out.append((m.group(1), m.group(2), s[m.end():end]))
    return out


def box_of(blk):
    styles = STYLE.findall(blk)
    return POS.search(styles[-1]) if styles else None


def hex2rgb(h):
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def close(p, rgb, tol):
    return abs(p[0] - rgb[0]) <= tol and abs(p[1] - rgb[1]) <= tol and abs(p[2] - rgb[2]) <= tol


def bbox(pts):
    if not pts:
        return None
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def count_lines(rows):
    """Number of groups of consecutive True values."""
    n, prev = 0, False
    for r in rows:
        if r and not prev:
            n += 1
        prev = r
    return n


def measure(dsl_path, png_path, a):
    s = open(dsl_path, encoding="utf-8").read()
    cw, ch = [int(x) for x in CANVAS.search(s).groups()]
    im = Image.open(png_path).convert("RGB")
    W, H = im.size
    px = im.load()
    kx, ky = W / float(cw), H / float(ch)          # screenshot px per canvas px
    out = {"canvas": [cw, ch], "image": [W, H]}
    els = elements(s)
    by_id = {e[1]: e for e in els}

    # ---- anything outside the canvas. Neither `slidep lint` nor the dry-run reports a picture
    # slot that hangs past the canvas edge (measured: a slot at x 1100-1461 on a 1280-wide canvas
    # drew only the font diagnostic). It is invisible on the slide and survives every other check.
    off = []
    for tag, sid, blk in els:
        p = box_of(blk)
        if not p:
            continue
        l, t, ww, hh = [float(p.group(i)) for i in (1, 2, 3, 4)]
        if l < -a.off_tol or t < -a.off_tol or l + ww > cw + a.off_tol or t + hh > ch + a.off_tol:
            off.append({"id": sid, "tag": tag, "box": [l, t, round(l + ww), round(t + hh)]})
    out["offcanvas"] = off

    # ---- decoration line: the page's <Connector type="line">
    line = next((e for e in els if e[0] == "Connector"), None)
    if line is not None:
        pos = box_of(line[2])
        rgb = hex2rgb(STROKE.search(line[2]).group(1)) if STROKE.search(line[2]) else None
        if pos and rgb:
            y0 = int(round(float(pos.group(2)) * ky))
            w = max(1, int(round(float(STROKE_W.search(line[2]).group(1)) * ky))) if STROKE_W.search(line[2]) else 1
            xl, xr = int(round(float(pos.group(1)) * kx)), int(round((float(pos.group(1)) + float(pos.group(3))) * kx))
            # the rule's own y: the row near the DSL position with the most rule-coloured pixels
            best = (0, y0)
            for y in range(max(0, y0 - 6), min(H, y0 + 7)):
                n = sum(1 for x in range(xl, min(W, xr)) if close(px[x, y], rgb, a.tol))
                if n > best[0]:
                    best = (n, y)
            yr = best[1]
            out["rule"] = {"y_top": yr / ky, "y_bot": (yr + w) / ky, "x_left": xl / kx, "x_right": xr / kx}

    # ---- picture slots: excluded from body ink
    pics = []
    for tag, sid, blk in els:
        if tag == "Picture":
            p = box_of(blk)
            if p:
                l, t, ww, hh = [float(p.group(i)) for i in (1, 2, 3, 4)]
                pics.append((int(l * kx), int(t * ky), int((l + ww) * kx), int((t + hh) * ky)))

    # ---- title ink: the run colour of the --title box
    if a.title:
        if a.title not in by_id:
            sys.exit("NO SUCH ELEMENT: --title %s is not on %s" % (a.title, dsl_path))
        blk = by_id[a.title][2]
        cl = RUNCLR.findall(blk) or COLOR.findall(blk)
        if not cl:
            sys.exit("NO COLOUR: the runs of %s carry no srgbClr, so its ink cannot be told apart" % a.title)
        rgb = hex2rgb(cl[0])
        ylimit = int(round(out["rule"]["y_top"] * ky)) if "rule" in out else int(H * 0.3)
        pts = [(x, y) for y in range(0, ylimit) for x in range(W) if close(px[x, y], rgb, a.tol)]
        b = bbox(pts)
        if b:
            rows = [any(close(px[x, y], rgb, a.tol) for x in range(b[0], b[2] + 1)) for y in range(b[1], b[3] + 1)]
            d = {"lines": count_lines(rows), "top": b[1] / ky, "bottom": (b[3] + 1) / ky,
                 "left": b[0] / kx, "right": (b[2] + 1) / kx}
            if "rule" in out:
                r = out["rule"]
                d["gap_to_rule"] = round(r["y_top"] - d["bottom"], 1)
                # touching counts as crossing: ink whose bottom sits ON the rule's top edge reads
                # as struck through, and a template's own title keeps a clear gap above it
                d["crosses_rule"] = d["gap_to_rule"] <= 0
                d["past_rule_ends"] = d["left"] < r["x_left"] - 1 or d["right"] > r["x_right"] + 1
            d["clipped_top"] = b[1] <= a.clip_margin
            out["title"] = d

    # ---- body ink: dark pixels inside the box, outside picture slots
    # and the clearance to the next element BELOW it. A box with spAutoFit grows with its text, so
    # "ink inside the frame" says nothing about a sub-heading that wrapped: measured on one page,
    # a 32pt heading in a 250px box wrapped onto three lines, its frame grew, and the third line
    # sat on top of the body text - while frame_bottom never was crossed. What must hold is that
    # the ink stays above whatever comes next in the same column.
    frames = {}
    for tag, sid, blk in els:
        p = box_of(blk)
        if p and tag != "Connector":
            frames[sid] = [float(p.group(i)) for i in (1, 2, 3, 4)]

    def next_below(bid, l, t, ww, ink_left, ink_right):
        """(top, id) of the nearest element under this box whose x-range overlaps its ink, else (None, None)."""
        below = [(fr[1], sid2) for sid2, fr in frames.items()
                 if sid2 != bid and fr[1] > t + 1 and fr[0] < ink_right and fr[0] + fr[2] > ink_left]
        return min(below) if below else (None, None)

    for bid in a.body:
        if bid not in by_id:
            sys.exit("NO SUCH ELEMENT: --body %s is not on %s" % (bid, dsl_path))
        p = box_of(by_id[bid][2])
        if not p:
            sys.exit("NO BOX: %s has no position style" % bid)
        l, t, ww, hh = [float(p.group(i)) for i in (1, 2, 3, 4)]
        x0, y0 = int(l * kx), int(t * ky)
        xm = min(W, int((l + ww) * kx))
        dark = lambda p: p[0] + p[1] + p[2] < a.dark * 3
        def inked(x, y):
            return not any(px0 <= x < px1 and py0 <= y < py1 for px0, py0, px1, py1 in pics)
        # ink is looked for from the box top down to the top of the next element in the column
        # (or the canvas bottom when nothing follows). Looking further would count the TEXT UNDER
        # the box as this box's overflow: measured on one page, a 3-line sub-heading above a body
        # column read as 8 lines and 364px of overflow that belonged to the column below it.
        # The first pass uses the full box width to find that neighbour; the ink's own left/right
        # then narrows it and the ink is measured once more against the right neighbour.
        nxt, nid = next_below(bid, l, t, ww, l, l + ww)
        ym = min(H, int(round(nxt * ky)) if nxt is not None else H)
        pts = [(x, y) for y in range(y0, max(y0 + 1, ym)) for x in range(x0, xm) if dark(px[x, y]) and inked(x, y)]
        b = bbox(pts)
        d = {"frame_bottom": (t + hh)}
        if b:
            ink_l, ink_r = b[0] / kx, (b[2] + 1) / kx
            # a narrower neighbour (one that starts inside the box's width) may sit closer
            for _ in range(2):
                nxt2, nid2 = next_below(bid, l, t, ww, ink_l, ink_r)
                if (nxt2, nid2) == (nxt, nid):
                    break
                nxt, nid = nxt2, nid2
                ym = min(H, int(round(nxt * ky)) if nxt is not None else H)
                pts = [(x, y) for y in range(y0, max(y0 + 1, ym)) for x in range(x0, xm) if dark(px[x, y]) and inked(x, y)]
                b2 = bbox(pts)
                if not b2:
                    break
                b = b2
                ink_l, ink_r = b[0] / kx, (b[2] + 1) / kx
            rows = [any(dark(px[x, y]) and inked(x, y) for x in range(x0, xm)) for y in range(y0, max(y0 + 1, ym))]
            d.update({"lines": count_lines(rows), "ink_top": b[1] / ky, "ink_bottom": (b[3] + 1) / ky,
                      "ink_left": ink_l, "ink_right": ink_r,
                      "overflow_px": round((b[3] + 1) / ky - (t + hh), 1)})
            # Horizontal overflow, measured on its own so that nothing above changes: over the rows
            # this box's ink occupies, dark pixels are looked for from the canvas's left edge to its
            # right edge, leaving out every other element's rectangle (2px of slack for rounding).
            # Text that runs past the box's right edge - a box the renderer does not wrap - is
            # invisible to the search above, which stops at the frame: on a navigation page four
            # chapter lines lay 114, 69 and 242px past a 407px box and every line read as fitting.
            # Not fed back into the vertical measurement: an earlier version measured the rows
            # across the full width in the same pass, one row of picture pixels escaped the
            # exclusion by rounding, the picture became "the element below", the rows were cut to
            # six, and a page with 8 lines of text measured 0.
            slack = 2
            ox = [(int(fr[0] * kx) - slack, int(fr[1] * ky) - slack, int((fr[0] + fr[2]) * kx) + slack, int((fr[1] + fr[3]) * ky) + slack)
                  for sid2, fr in frames.items() if sid2 != bid] + [(px0 - slack, py0 - slack, px1 + slack, py1 + slack) for px0, py0, px1, py1 in pics]
            ry0, ry1 = int(b[1]), b[3] + 1
            xs = [x for y in range(ry0, ry1) for x in range(W)
                  if dark(px[x, y]) and not any(px0 <= x < px1 and py0 <= y < py1 for px0, py0, px1, py1 in ox)]
            if xs:
                d["overflow_x_left"] = round(l - min(xs) / kx, 1)     # > 0: ink left of the box's left edge
                d["overflow_x_right"] = round((max(xs) + 1) / kx - (l + ww), 1)   # > 0: ink past the box's right edge
            if nid is not None:
                d["next"] = nid
                d["clearance_px"] = round(nxt - d["ink_bottom"], 1)
                # the ink was cut off at the neighbour's top: it runs INTO what follows
                if ym < H and b[3] + 1 >= ym:
                    d["runs_into_next"] = True
        out.setdefault("body", {})[bid] = d
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("slide")
    ap.add_argument("png")
    ap.add_argument("--title")
    ap.add_argument("--body", action="append", default=[])
    ap.add_argument("--tol", type=int, default=40, help="colour tolerance per channel for anti-aliased edges")
    ap.add_argument("--dark", type=int, default=110, help="a pixel darker than this in every channel counts as ink")
    ap.add_argument("--clip-margin", type=float, default=2.0, help="canvas px from the top edge that count as clipped")
    ap.add_argument("--off-tol", type=float, default=1.0, help="canvas px an element may hang past the canvas edge")
    ap.add_argument("--json", action="store_true", help="print JSON (default: a compact table)")
    a = ap.parse_args()
    r = measure(a.slide, a.png, a)
    if a.json:
        print(json.dumps(r, ensure_ascii=False))
        return
    if r.get("offcanvas"):
        for o in r["offcanvas"]:
            print("OFF-CANVAS %s %s box %s (canvas %dx%d)" % (o["tag"], o["id"], o["box"], r["canvas"][0], r["canvas"][1]))
    if "rule" in r:
        print("rule  y %.0f-%.0f  x %.0f-%.0f" % (r["rule"]["y_top"], r["rule"]["y_bot"], r["rule"]["x_left"], r["rule"]["x_right"]))
    if "title" in r:
        t = r["title"]
        print("title lines %d  top %.0f bottom %.0f  x %.0f-%.0f  gap_to_rule %s  %s%s%s" % (
            t["lines"], t["top"], t["bottom"], t["left"], t["right"], t.get("gap_to_rule", "-"),
            "CROSSES-RULE " if t.get("crosses_rule") else "", "PAST-RULE-ENDS " if t.get("past_rule_ends") else "",
            "CLIPPED-TOP" if t["clipped_top"] else ""))
    for bid, d in r.get("body", {}).items():
        if "ink_bottom" in d:
            print("body  %s lines %d  ink %.0f-%.0f  frame_bottom %.0f  overflow %+.0fpx  clearance %s px to %s" % (
                bid, d["lines"], d["ink_top"], d["ink_bottom"], d["frame_bottom"], d["overflow_px"],
                d.get("clearance_px", "-"), d.get("next", "-")))
        else:
            print("body  %s no ink (frame_bottom %.0f)" % (bid, d["frame_bottom"]))


if __name__ == "__main__":
    main()
