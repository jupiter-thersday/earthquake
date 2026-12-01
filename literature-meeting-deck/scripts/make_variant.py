#!/usr/bin/env python3
"""Derive a variant page from a template page WITHOUT touching template/.

Some template pages look as if they have body text, but that text is pasted as pictures, so
nothing on them can be edited. Other pages have a title box that holds one line while the page's
claim needs two. Both are fixed the same way, and BOTH NEED THE USER'S GO-AHEAD FIRST because
they change the template's layout: derive the changed page into <run>/variants/ and build from
there. template/ stays read-only; the variant is one small, reviewable file.

Order of operations: drop -> resize -> grow-title (with the shift) -> add picture slots.

usage:
  python3 make_variant.py <run> --from 17 --out <run>/variants/17R_two.slide
                         --drop 000181
                         [--resize 000180,48,272,557,320]
                         [--grow-title 48 --title-id 00017d --shift-to 640]
                         [--pic 0001a1,673,320,228,235 --pic 0001a2,925,320,228,235]

  --drop        id of a self-closing <Shape/> to remove (e.g. the text box a figure replaces).
                Repeat the flag for each id.
  --resize      id,left,top,width,height in canvas px: move or resize an existing box. Repeatable.
                Coordinates are BEFORE any --grow-title shift: leave top as it is and let the shift
                move the box; writing the post-shift top makes it move twice.
                Font, wrap and autofit are not touched; whether the text still fits is MEASURED
                afterwards by set-text --dry-run, never assumed here.
  --grow-title  add this many px to the height of --title-id (the box carrying the page's claim).
                Content whose top lies between the title's old bottom and --shift-to moves down by
                the same amount, so nothing overlaps. The footer stays where it is.
  --title-id    which box to grow. Not guessed: which box is "the title" differs between
                templates (a 36pt centred title alone, or a 36pt chapter title plus a 28pt subtitle)
  --shift-to    required with --grow-title: content at or below this y stays put (the footer band).
                An element that would be pushed across it stops the tool.
  --shift-from  move content whose top is >= this down (default: the title box's old bottom)
  --pic         new <Picture> slot: id,left,top,width,height in canvas px. Repeatable. Give it the
                FIGURE's aspect ratio: the picture is drawn with objectFit="fill" and is stretched
                otherwise. Its src is a placeholder; build_pages.py swaps in the figure.

Nothing here knows a particular template: every id, size and position comes from the arguments
and from the page DSL itself.
"""
import argparse
import os
import re
import sys

TAG = re.compile(r"<(Shape|Picture)\s+id=\"([0-9a-f]+)\"")
POS = re.compile(r"left:\s*\"?([-\d.]+)\"?,\s*top:\s*\"?([-\d.]+)\"?,\s*width:\s*\"?([-\d.]+)\"?,\s*height:\s*\"?([-\d.]+)\"?")
STYLE = re.compile(r"style=\{\{(.*?)\}\}", re.S)
CANVAS = re.compile(r"width:\s*(\d+),\s*height:\s*(\d+)")
TOP = re.compile(r"(top:\s*\"?)([-\d.]+)(\"?)")
LEFT = re.compile(r"(left:\s*\"?)([-\d.]+)(\"?)")
WIDTH = re.compile(r"(width:\s*\"?)([-\d.]+)(\"?)")
HEIGHT = re.compile(r"(height:\s*\"?)([-\d.]+)(\"?)")


def elements(s):
    """(tag, id, start, end) for every self-closing <Shape/> / <Picture/> element."""
    out = []
    for m in TAG.finditer(s):
        end = s.find("/>", m.end())
        out.append((m.group(1), m.group(2), m.start(), end + 2))
    return out


def box_of(blk):
    styles = STYLE.findall(blk)
    return POS.search(styles[-1]) if styles else None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("run")
    ap.add_argument("--from", dest="src", required=True, type=int, help="template page number")
    ap.add_argument("--out", required=True, help="output .slide path (put it under <run>/variants/)")
    # action="append", not nargs="*": with nargs="*" a repeated flag REPLACES the earlier list, so
    # `--drop A --drop B` would silently drop only B.
    ap.add_argument("--drop", action="append", default=[], help="id of a self-closing <Shape/> to remove; repeatable")
    ap.add_argument("--pic", action="append", default=[],
                    help="new picture slot id,left,top,width,height in canvas px; repeatable")
    ap.add_argument("--grow-title", type=float, default=0,
                    help="add this many px to the height of --title-id; everything at or below its old bottom moves down too")
    ap.add_argument("--title-id", help="shape id of the box that carries the page's claim (required with --grow-title)")
    ap.add_argument("--shift-from", type=float,
                    help="move content whose top is >= this down (default: the title box's old bottom)")
    ap.add_argument("--shift-to", type=float,
                    help="move content whose top is < this down; the footer stays put. Required with --grow-title")
    ap.add_argument("--resize", action="append", default=[],
                    help="id,left,top,width,height in canvas px: move or resize an existing box. Repeatable. "
                         "Applied BEFORE --grow-title in pre-shift coordinates: keep top as it is and let the shift "
                         "move the box; a body box can be shortened to make room for a two-line title")
    a = ap.parse_args()
    run = os.path.abspath(a.run)
    out = os.path.abspath(a.out)
    tpl_dir = os.path.join(run, "template")
    src = os.path.join(tpl_dir, "slides", "%02d.slide" % a.src)
    if not os.path.isfile(src):
        sys.exit("MISSING INPUT: template page %s" % src)
    if os.path.commonpath([out, tpl_dir]) == tpl_dir:
        sys.exit("REFUSED: %s is inside template/, which is read-only; write the variant under <run>/variants/" % out)
    s = open(src, encoding="utf-8").read()
    cw, ch = [int(x) for x in CANVAS.search(s).groups()]

    # ---- drop shapes ---------------------------------------------------------------------
    # Validate every id first, then cut from the END of the file backwards: after one cut the text
    # is shorter, so positions computed earlier for elements in front of it would be stale.
    els = elements(s)
    by_id = {e[1]: e for e in els}
    for sid in a.drop:
        if sid not in by_id:
            sys.exit("NO SUCH ELEMENT: %s is not on template page %d" % (sid, a.src))
        if by_id[sid][0] != "Shape":
            sys.exit("ONLY SHAPES: %s is a <%s>; drop pictures by replacing their src instead" % (sid, by_id[sid][0]))
    for tag, sid, st, en in sorted((by_id[sid] for sid in a.drop), key=lambda e: -e[2]):
        s = s[:st] + s[en:]
    after = {e[1] for e in elements(s)}
    for sid in a.drop:
        if sid in after:
            sys.exit("FAILED TO DROP: %s is still on the page" % sid)
    gone = {e[1] for e in els} - after
    if gone - set(a.drop):
        sys.exit("DROPPED TOO MUCH: %s disappeared but was not in --drop %s" % (sorted(gone - set(a.drop)), a.drop))
    # The comment line that labelled a dropped element now labels nothing. It is left in place on
    # purpose: removing it by pattern could take a KEEP element's comment with it, and an empty
    # comment is harmless.

    # ---- resize boxes (applied BEFORE the title grows, so a box can be shortened to make room) ---
    # Only the box changes. Font size, wrap and autofit are untouched, so whether the text still fits
    # is measured later by set-text --dry-run, never assumed here.
    for spec in a.resize:
        parts = spec.split(",")
        if len(parts) != 5 or not re.fullmatch(r"[0-9a-f]+", parts[0]):
            sys.exit("BAD --resize %r: expected id,left,top,width,height" % spec)
        rid, left, top, width, height = parts[0], *[float(x) for x in parts[1:]]
        els = elements(s)
        hit = [e for e in els if e[1] == rid]
        if not hit:
            sys.exit("NO SUCH ELEMENT: --resize %s is not on template page %d" % (rid, a.src))
        tag, _, st, en = hit[0]
        if not (0 <= left and 0 <= top and left + width <= cw and top + height <= ch and width > 0 and height > 0):
            sys.exit("OFF CANVAS: --resize %s to %g,%g %gx%g exceeds %dx%d" % (rid, left, top, width, height, cw, ch))
        blk = s[st:en]
        styles = STYLE.findall(blk)
        last = "style={{%s}}" % styles[-1]
        old = box_of(blk)
        new_last = last
        for rx, val in ((LEFT, left), (TOP, top), (WIDTH, width), (HEIGHT, height)):
            new_last = rx.sub(lambda m, val=val: m.group(1) + ("%g" % val) + m.group(3), new_last, count=1)
        s = s[:st] + blk.replace(last, new_last) + s[en:]
        print("resized %s: %g,%g %gx%g -> %g,%g %gx%g" % (rid, float(old.group(1)), float(old.group(2)), float(old.group(3)), float(old.group(4)), left, top, width, height))

    # ---- grow the subtitle ----------------------------------------------------------------
    if a.grow_title:
        if not a.title_id:
            sys.exit("--grow-title needs --title-id <shape id>: the box that carries the page's claim. "
                     "It is not guessed, because which box is the title differs between templates "
                     "(one template page has a 36pt centred title at the top, another has that plus a 28pt subtitle)")
        els = elements(s)
        by_id = {e[1]: e for e in els}
        if a.title_id not in by_id:
            sys.exit("NO SUCH ELEMENT: --title-id %s is not on template page %d" % (a.title_id, a.src))
        tag, sid, st, en = by_id[a.title_id]
        blk = s[st:en]
        pos = box_of(blk)
        if tag != "Shape" or not pos or not re.search(r"\"t\":\"", blk):
            sys.exit("NOT A TEXT BOX: %s" % a.title_id)
        top, height = float(pos.group(2)), float(pos.group(4))
        old_bottom = top + height
        print("title box %s: top %g height %g -> %g" % (sid, top, height, height + a.grow_title))
        styles = STYLE.findall(blk)
        last = "style={{%s}}" % styles[-1]
        new_last = HEIGHT.sub(lambda m: m.group(1) + str(float(m.group(2)) + a.grow_title) + m.group(3), last, count=1)
        blk = blk.replace(last, new_last)
        s = s[:st] + blk + s[en:]
        # Only CONTENT moves down, and only inside a band the caller names: [shift-from, shift-to).
        # The default band is everything below the title's old bottom. The footer, page number and
        # rules live there too, so `--shift-to` must be given when the page has a footer; without it
        # the tool stops as soon as an element would leave the canvas, rather than guess.
        shift_from = a.shift_from if a.shift_from is not None else old_bottom
        if a.shift_to is None:
            sys.exit("--grow-title needs --shift-to <y>: only content between the title's bottom (%g) and this y "
                     "moves down. The footer and page number must stay where they are; which y that is "
                     "differs per template, so it is not guessed." % old_bottom)
        if a.shift_to <= shift_from:
            sys.exit("BAD BAND: --shift-to %g is not below --shift-from %g" % (a.shift_to, shift_from))
        moved = []
        els = elements(s)
        for tag, esid, est, een in sorted(els, key=lambda e: -e[2]):
            if esid == sid:
                continue
            blk = s[est:een]
            pos = box_of(blk)
            if not pos:
                continue
            t = float(pos.group(2))
            h = float(pos.group(4))
            if not (shift_from <= t < a.shift_to):
                continue
            styles = STYLE.findall(blk)
            last = "style={{%s}}" % styles[-1]
            new_last = TOP.sub(lambda m: m.group(1) + str(t + a.grow_title) + m.group(3), last, count=1)
            nb = float(POS.search(new_last).group(4))
            if t + a.grow_title + nb > a.shift_to and t + nb <= a.shift_to:
                sys.exit("NO ROOM: moving %s down by %gpx puts its bottom at %g, past the band's lower edge %g. "
                         "Shrink the content box instead, or grow the title less." % (esid, a.grow_title, t + a.grow_title + nb, a.shift_to))
            s = s[:est] + blk.replace(last, new_last) + s[een:]
            moved.append(esid)
        print("moved %d content elements down by %gpx: %s" % (len(moved), a.grow_title, moved))
        if not moved:
            sys.exit("NOTHING MOVED: no element has its top between %g and %g; check --shift-from/--shift-to" % (shift_from, a.shift_to))
    elif a.shift_from is not None or a.shift_to is not None:
        sys.exit("--shift-from/--shift-to only make sense together with --grow-title")

    # ---- add picture slots ----------------------------------------------------------------
    els = elements(s)
    ids = {e[1] for e in els}
    pics = []
    for spec in a.pic:
        pid, left, top, width, height = spec.split(",")
        left, top, width, height = float(left), float(top), float(width), float(height)
        if pid in ids:
            sys.exit("DUPLICATE ID: %s already exists on this page" % pid)
        if not re.fullmatch(r"[0-9a-f]+", pid):
            sys.exit("BAD ID: %s (hex digits only)" % pid)
        if left < 0 or top < 0 or left + width > cw or top + height > ch:
            sys.exit("OFF CANVAS: slot %s at %g,%g %gx%g exceeds %dx%d" % (pid, left, top, width, height, cw, ch))
        pics.append('    <Picture id="%s" src="assets\\PLACEHOLDER.png" style={{ position: "absolute", left: %g, top: %g, width: %g, height: %g }} objectFit="fill" prstGeom={{"avLst":{},"prst":5}} />'
                    % (pid, left, top, width, height))
        ids.add(pid)
    if pics:
        i = s.rindex("</Slide>")
        s = s[:i] + "\n".join(pics) + "\n" + s[i:]

    os.makedirs(os.path.dirname(out), exist_ok=True)
    s = s.replace("{/* template-source: slides/%02d.slide */}" % a.src,
                  "{/* template-source: slides/%02d.slide */}\n    {/* variant: derived by make_variant.py; drop=%s pic=%s grow-title=%g */}"
                  % (a.src, ",".join(a.drop) or "-", ",".join(p.split(",")[0] for p in a.pic) or "-", a.grow_title), 1)
    open(out, "w", encoding="utf-8", newline="\n").write(s)
    print("wrote %s (%d bytes, %d elements)" % (out, len(s.encode("utf-8")), len(elements(s))))


if __name__ == "__main__":
    main()

