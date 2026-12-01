# -*- coding: utf-8 -*-
"""Read the deck back page by page and check the ORDER: is deck page N really the page the outline
calls P<N>, and does its printed page number say N?

Why this exists: two full builds appended to one deck at the same time. Every call answered ok, the
deck had the right number of pages, no check failed - and odd pages from 27 on were one slot off
with a duplicate each. Page COUNT says nothing about page ORDER; only reading every page back does.

This reads the pptx zip only (no slidep), so it is safe to run while nothing else writes the deck.

usage: python readback_order.py <run> [--deck <pptx>] [--story STORY.md] [--json out.json]
  - deck page N  <->  STORY heading "### P<N> <title>"  (page numbers in the order of presentation.xml)
  - title of a body page: the largest-font text shape near the top (the title box)
  - navigation page ("导航页" / "报告提纲"): the chapter names of the outline's 内容 line must be
    on the page, in that order, and the chapter the page opens ("高亮第k章") must be the one red run
    (C00000). The cover and the closing page keep the template's own text: matched by role.
    (Navigation pages used to be matched by role only; they kept the template author's chapter
    names through every check.)
  - printed page number: the shape that holds the page field (slidep writes <a:fld type="slidenum">;
    its cached number sits in an <a:t> inside the field, next to the "/<total>" run) -> "N/<total>".
The cover and the closing page are matched by role, not by title text.
"""
import argparse, json, os, re, sys, zipfile

SLD = re.compile(r"<p:sldId [^>]*r:id=\"(rId\d+)\"", re.I)


def slide_order(z):
    """slideN.xml files in the order presentation.xml lists them (that is the deck's page order)."""
    pres = z.read("ppt/presentation.xml").decode("utf-8", "ignore")
    rels = z.read("ppt/_rels/presentation.xml.rels").decode("utf-8", "ignore")
    rid_target = dict(re.findall(r"<Relationship [^>]*Id=\"(rId\d+)\"[^>]*Target=\"([^\"]+)\"", rels))
    # attribute order is not guaranteed: fall back to reading the two attributes independently
    for m in re.finditer(r"<Relationship ([^>]*)/>", rels):
        a = m.group(1)
        i, t = re.search(r"Id=\"([^\"]+)\"", a), re.search(r"Target=\"([^\"]+)\"", a)
        if i and t:
            rid_target[i.group(1)] = t.group(1)
    out = []
    for rid in SLD.findall(pres):
        t = rid_target.get(rid, "")
        out.append(t.lstrip("/").replace("ppt/", "", 1) if t.startswith("ppt/") or t.startswith("/ppt/") else "slides/" + os.path.basename(t))
    return out


def shapes(xml):
    for m in re.finditer(r"<p:sp>.*?</p:sp>", xml, re.S):
        yield m.group(0)


def page_label(xml):
    """The text of the shape that holds the page-number field, with the field shown as its value
    (fld -> the cached number). 'N/<total>'."""
    for s in shapes(xml):
        if 'type="slidenum"' not in s:   # slidep writes <a:fld ... type="slidenum">; the cached number is in the <a:t> inside it
            continue
        parts = re.findall(r"<a:t>([^<]*)</a:t>", s)
        return "".join(parts).strip()
    return ""


def title_of(xml):
    """Text of the title box: the text shape with the largest font size (sz) whose box sits in the
    upper part of the slide. Returns '' when there is no such shape."""
    best, best_sz, best_top = "", 0, None
    for s in shapes(xml):
        szs = [int(x) for x in re.findall(r'<a:rPr[^>]*\bsz="(\d+)"', s)]
        if not szs:
            continue
        off = re.search(r'<a:off x="(-?\d+)" y="(-?\d+)"', s)
        top = int(off.group(2)) if off else 0
        text = "".join(re.findall(r"<a:t>([^<]*)</a:t>", s)).strip()
        if not text:
            continue
        # the title box is big-font and in the top 40% of the canvas
        if top > 2900000:
            continue
        sz = max(szs)
        if sz > best_sz or (sz == best_sz and (best_top is None or top < best_top)):
            best, best_sz, best_top = text, sz, top
    return best


def story_pages(path):
    story = open(path, encoding="utf-8").read().replace("\r\n", "\n")
    heads = list(re.finditer(r"^###\s+P(\d+)\s*(.*)$", story, re.M))
    pages = {}
    for i, h in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(story)
        pages[int(h.group(1))] = {"title": h.group(2).strip(), "body": story[h.end():end]}
    return pages


def norm(t):
    """Compare titles without whitespace and line breaks."""
    return re.sub(r"\s+", "", t or "")


def nav_text(xml):
    """The text runs of a navigation page as (text, colour) pairs, in reading order. A navigation
    page highlights the chapter it opens by colour, and that colour sits on the run: so the names
    and their colours are read, not only the words."""
    out = []
    for s in shapes(xml):
        for r in re.finditer(r"<a:r>(.*?)</a:r>", s, re.S):
            t = "".join(re.findall(r"<a:t>([^<]*)</a:t>", r.group(1)))
            c = re.search(r'<a:rPr[^>]*>\s*<a:solidFill>\s*<a:srgbClr val="([0-9A-Fa-f]{6})"', r.group(1))
            if t:
                out.append((t, c.group(1).upper() if c else ""))
    return out


def nav_expect(body):
    """What STORY asks of a navigation page: (highlighted chapter 1-based, [chapter names], did the
    line parse). The 内容 line reads '…高亮第k章）：一、a ／ 二、b ／ …'."""
    m = re.search(r"^- 内容：.*?高亮第([一二三四五六七八九十]+)章）：(.*)$", body, re.M)
    if not m:
        return None, [], False
    cn = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
    hi = cn.get(m.group(1))
    names = []
    for x in re.split(r"\s*／\s*", m.group(2).strip()):
        x = x.strip()
        mm = re.match(r"^[一二三四五六七八九十]+、\s*(.*)$", x)
        names.append((mm.group(1).strip() if mm else x).strip())
    names = [x for x in names if x]
    return hi, names, bool(names) and hi is not None


def nav_check(runs, hi, names):
    """Problems of one navigation page: a chapter name missing, a chapter line not in the order
    STORY lists, the highlighted name not the red one, a name in two colours."""
    bad = []
    text = "".join(t for t, _ in runs)
    for k, nm in enumerate(names):
        if nm not in text:
            bad.append("chapter %d %r is not on the page" % (k + 1, nm))
    if not bad:
        pos = [text.find(nm) for nm in names]
        if pos != sorted(pos):
            bad.append("the chapters are not in the order of the outline: %r" % [text.find(nm) for nm in names])
    red = {t for t, c in runs if c == "C00000"}
    if hi is not None and 1 <= hi <= len(names) and red != {names[hi - 1]}:
        bad.append("the red (highlighted) run reads %r; chapter %d %r should be highlighted" % (sorted(red), hi, names[hi - 1]))
    for nm in names:
        cols = {c for t, c in runs if nm in t}
        if len(cols) > 1:
            bad.append("chapter %r is written in %d colours %s" % (nm, len(cols), sorted(cols)))
    return bad


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("run")
    ap.add_argument("--deck")
    ap.add_argument("--story")
    ap.add_argument("--json")
    a = ap.parse_args()
    run = os.path.abspath(a.run)
    deck = a.deck or os.path.join(run, "deck_v2.pptx")
    story = a.story or os.path.join(run, "STORY.md")
    if not os.path.isfile(deck):
        sys.exit("MISSING INPUT: deck %s" % deck)
    if not os.path.isfile(story):
        sys.exit("MISSING INPUT: STORY %s" % story)
    pages = story_pages(story)
    z = zipfile.ZipFile(deck)
    order = slide_order(z)
    n = len(order)
    # The printed denominator is the deck's FINAL page count (what the build wrote with --total),
    # which is the outline's page count - not the number of pages built so far. A half-built deck
    # therefore has correct page numbers; its missing tail is reported below, not as a mismatch.
    total = len(pages)
    print("deck %s | %d pages | STORY %d pages" % (os.path.basename(deck), n, total))
    if n != total:
        print("  NOTE: the deck has %d page(s) fewer than the outline - unfinished, or pages were lost" % (total - n))
    bad, rows = [], []
    for i, target in enumerate(order, 1):
        xml = z.read("ppt/" + target).decode("utf-8", "ignore")
        label = page_label(xml)
        got = title_of(xml)
        exp = pages.get(i, {}).get("title", "")
        body = pages.get(i, {}).get("body", "")
        is_toc = "导航页" in body or "报告提纲" in body
        # what the page number should print: the page's own number over the deck's final total
        want = "%d/%d" % (i, total)
        # The template's cover and closing page carry no page number (nothing to check) - the
        # closing page is the deck's last page and is matched by role like the cover. A page number
        # that IS printed must be right on every page, those two included: "35/34" on the closing
        # page is a stale denominator and must fail.
        is_closing = (i == n and "结尾" in pages.get(i, {}).get("title", ""))
        no_number_page = (i == 1) or is_closing
        ok_num = (label == want) or (label == "" and no_number_page)
        # A navigation page shows the deck's chapter names, so its TEXT is compared too: the four
        # outline pages kept the template author's chapters ("研究背景和意义 …") through every
        # check while this read-back matched them by role alone. The cover and the closing page
        # keep the template's own text and are matched by role.
        nav_bad = []
        hi, names, parsed = nav_expect(body) if is_toc else (None, [], False)
        if is_toc and parsed:
            nav_bad = nav_check(nav_text(xml), hi, names)
            ok_title = not nav_bad
        elif is_toc:
            # a navigation page whose outline line does not parse must not pass as "matched by
            # role": that is how four pages with the template author's chapters were let through
            ok_title = False
            nav_bad = ["the outline's 内容 line does not read '…高亮第k章）：一、a ／ 二、b ／ …' - nothing to compare"]
        elif no_number_page:
            ok_title = True   # cover and closing page are matched by role: they are checked by eye
        else:
            ok_title = norm(got) == norm(exp)
        rows.append({"page": i, "label": label, "title": got, "story": exp, "ok": ok_title and ok_num,
                     "nav": nav_bad or None})
        flag = "" if (ok_title and ok_num) else "  <-- MISMATCH"
        print("P%-2d %-7s | %-34s | story: %s%s" % (i, label or "-", (got[:34] if got else "(template page)"), (exp[:30] if exp else "(no page)"), flag))
        if not ok_title:
            if nav_bad:
                for b in nav_bad:
                    bad.append("deck page %d (navigation): %s" % (i, b))
            else:
                bad.append("deck page %d is %r, STORY P%d is %r" % (i, got, i, exp))
        if not ok_num:
            bad.append("deck page %d prints %r, expected %r" % (i, label, want))
    print("\n%d pages read back, %d mismatch(es)" % (n, len(bad)))
    for b in bad:
        print("  " + b)
    print("ORDER " + ("OK" if not bad and n == total else ("INCOMPLETE — %d of %d pages, the ones present are in order" % (n, total) if not bad else "FAIL")))
    if a.json:
        json.dump({"deck": deck, "pages": n, "story_pages": len(pages), "mismatches": bad, "rows": rows},
                  open(a.json, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    sys.exit(0 if (not bad and n == total) else (2 if not bad else 1))   # 2 = in order but not finished


if __name__ == "__main__":
    main()
