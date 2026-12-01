#!/usr/bin/env python3
"""Check that each slide actually says something: content volume, title quality, page balance.

usage: python3 check_content.py <deck.md> [story.md] [--json out.json] [--min-chars 110]

<deck.md>   full-text readback of the deck, produced by `python3 deck_engine.py inspect <deck.pptx> --out deck.md`
[story.md]  optional outline; when given, the planned text of each page is compared with the slide

Why this exists: every other check in this skill measures geometry (is the figure big enough,
is the padding small, is the structure intact). None of them notices a slide that has a large
figure and 30 characters of text. That is how a deck can pass all numeric checks and still
say nothing. This script measures the things a reader experiences:

  chars          non-space characters of body text on the slide (titles and page numbers excluded)
  bullets        top-level bullet / numbered paragraphs
  title_kind     'conclusion' | 'label' | 'none'
                 A title should state the finding ("b 值随倾角变浅而降低"), not the section
                 ("结果二：日本内陆"). Labels tell the audience where they are, not what was learned.
  label_titles   count of pages whose title is a bare label
  thin_pages     content pages with fewer than --min-chars characters
  toc_share      fraction of all pages that are table-of-contents / navigation pages
  kept_ratio     (with story.md) share of the planned body text that reached the slide

Known limits (reported, not hidden):
  - Character count treats all text as equal; a table of numbers counts the same as prose.
  - A 'conclusion' title is detected from wording and a negative prefix list; it is a heuristic,
    and a title in a language other than Chinese will always be reported as 'label'.
  - Readback produced with CRLF line endings defeats the page splitter: normalise first.
"""
import argparse, json, re, sys

LABEL_PREFIX = r"^(结果[一二三四五六七八九十\d]*[：:]?|讨论[：:]?|方法[：:]?|启示[：:]?|背景[：:]?|总结[：:]?|数据[：:]?|第[一二三四五六七八九十\d]+[章节部分]|[一二三四五六七八九十]+、)"
CONCLUSION_MARK = re.compile(r"[越升高降低增减大小多少是为会使能导致从而因此而]")
TOC_MARKERS = ("报告提纲", "目录", "提纲")


def page_text(body):
    """Body text without readback furniture: element headers, table pipes, bullets, page numbers."""
    t = re.sub(r"\*\*[a-z]\d+\*\*（[^）]*）", "", body)
    t = t.replace("### 内容", "").replace("### 结构", "")
    rows = re.findall(r"^\|.*\|$", t, flags=re.M)
    table_chars = sum(len(re.sub(r"[\s|\-]", "", r)) for r in rows if not re.match(r"^\|\s*-{3,}", r))
    t = re.sub(r"^\|.*\|$", "", t, flags=re.M)
    return t, table_chars


def figure_areas(pptx):
    """Share of the canvas covered by pictures on each slide, read from the pptx package itself.
    Template-native artwork is excluded: only figures the presenter placed count."""
    import hashlib, os, zipfile
    out = {}
    try:
        z = zipfile.ZipFile(pptx)
    except Exception:
        return out
    pres = z.read("ppt/presentation.xml").decode("utf-8", "ignore")
    order = re.findall(r'<p:sldId [^>]*r:id="(rId\d+)"', pres)
    prels = z.read("ppt/_rels/presentation.xml.rels").decode("utf-8", "ignore")
    rid2t = {}
    for m in re.finditer(r"<Relationship [^>]*>", prels):
        r = m.group(0); i = re.search(r'Id="([^"]+)"', r); t = re.search(r'Target="([^"]+)"', r)
        if i and t: rid2t[i.group(1)] = t.group(1)
    sz = re.search(r'<p:sldSz cx="(\d+)" cy="(\d+)"', pres)
    canvas = (int(sz.group(1)) * int(sz.group(2))) if sz else 1280 * 720 * 9525 * 9525
    nat = set()
    adir = os.path.join(os.path.dirname(os.path.abspath(pptx)), "template", "assets")
    if os.path.isdir(adir):
        for f in os.listdir(adir):
            try: nat.add(hashlib.sha1(open(os.path.join(adir, f), "rb").read()).hexdigest())
            except OSError: pass
    for i, rid in enumerate(order, 1):
        tgt = rid2t.get(rid, ""); part = "ppt/" + tgt.lstrip("/").replace("ppt/", "")
        if part not in z.namelist(): continue
        xml = z.read(part).decode("utf-8", "ignore")
        relp = part.replace("slides/", "slides/_rels/") + ".rels"
        rmap = {}
        if relp in z.namelist():
            for m in re.finditer(r"<Relationship [^>]*>", z.read(relp).decode("utf-8", "ignore")):
                r = m.group(0); ii = re.search(r'Id="([^"]+)"', r); tt = re.search(r'Target="([^"]+)"', r)
                if ii and tt: rmap[ii.group(1)] = tt.group(1)
        area = 0
        for m in re.finditer(r"<p:pic>.*?</p:pic>", xml, re.S):
            blk = m.group(0); ext = re.search(r'<a:ext cx="(\d+)" cy="(\d+)"', blk); e = re.search(r'r:embed="(rId\d+)"', blk)
            if not (ext and e): continue
            a_ = int(ext.group(1)) * int(ext.group(2))
            if a_ < canvas * 0.015: continue                      # icon / crest
            mp = "ppt/" + rmap.get(e.group(1), "").replace("../", "")
            if mp in z.namelist() and hashlib.sha1(z.read(mp)).hexdigest() in nat: continue   # template's own art
            area += a_
        out[i] = min(area / canvas * 100, 100.0)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("deck_md")
    ap.add_argument("story", nargs="?")
    ap.add_argument("--pptx", help="the deck itself; enables figure-aware thin-page limits")
    ap.add_argument("--min-chars", type=int, default=110, help="thin-page threshold for pages with little or no figure")
    ap.add_argument("--min-chars-figure", type=int, default=70, help="floor for pages with a large figure")
    ap.add_argument("--max-toc-share", type=float, default=0.40,
                    help="navigation/TOC pages as a fraction of the deck; the reference template itself uses 22%%, so the default is generous")
    ap.add_argument("--label-titles-fatal", type=int, default=0,
                    help="1 = bare-label titles fail the check; 0 = report them but do not fail (default). "
                         "Title wording is a style preference, not a rule: whether a label is acceptable depends on the paper and the audience.")
    ap.add_argument("--json")
    a = ap.parse_args()
    raw = open(a.deck_md, encoding="utf-8").read().replace("\r\n", "\n").replace("\r", "\n")
    # Heading format differs between slidep versions: "## 第 3 页" or "## 第 3 页：<title>".
    parts = re.split(r"\n## 第 (\d+) 页[：:]?[^\n]*\n", raw)[1:]
    if len(parts) < 2:
        sys.exit("readback has no '## 第 N 页' sections: is this a deck-engine readback (deck_engine.py inspect)?")
    pages = list(zip(parts[0::2], parts[1::2]))
    fig_areas = figure_areas(a.pptx) if a.pptx else {}
    rows, thin, labels = [], [], []
    for pno, body in pages:
        n = int(pno)
        t, table_chars = page_text(body)
        is_toc = any(m in t for m in TOC_MARKERS) and len(re.sub(r"\s", "", t)) < 80
        first = n == 1; last = n == len(pages)
        m = re.search(r"- q (.+)", body)
        title = m.group(1).strip() if m else ""
        if not title:
            mm = re.search(r"\n\n([^\n]{4,40})\n\n", t)
            title = mm.group(1).strip() if (mm and not first and not last) else ""
        lines = [re.sub(r"^-\s*(?:[•q]\s*)?", "", l).strip() for l in t.splitlines()]
        lines = [re.sub(r"^\d+\.\s*", "", l) for l in lines if l.strip()]
        # Drop the navigation pages' heading lines ("目录", "报告提纲") and page numbers, but only
        # when they ARE such a line: a short line made of the marker. A body line that merely
        # contains the word ("对目录震级做稳健线性拟合…", 65 chars) is content. An earlier
        # version dropped every line containing it, which zeroed the character count of any deck
        # about catalogues and reported those pages as thin.
        lines = [l for l in lines if not re.fullmatch(r"\d{1,3}/\d{1,3}", l) and l != title
                 and not (len(re.sub(r"\s", "", l)) <= 8 and any(m in l for m in TOC_MARKERS))]
        chars = sum(len(re.sub(r"\s", "", l)) for l in lines)
        bullets = sum(1 for l in t.splitlines() if re.match(r"^\s*-\s", l))
        if is_label := bool(re.match(LABEL_PREFIX, title)) if title else False:
            kind = "label"
        elif title and CONCLUSION_MARK.search(title):
            kind = "conclusion"
        else:
            kind = "none" if not title else "topic"
        role = "cover" if first else "closing" if last else "toc" if is_toc else "content"
        fig_area = fig_areas.get(n, 0.0)
        row = {"page": n, "role": role, "chars": chars, "table_chars": table_chars, "bullets": bullets,
               "title": title, "title_kind": kind, "figure_area_pct": round(fig_area)}
        rows.append(row)
        if role == "content":
            # The bar depends on what the page carries. A page whose figure covers a large part
            # of the slide may legitimately say less (the figure is doing the talking); a page
            # with little or no figure must explain itself in words. Calibrated on a mature
            # real deck: figure-led pages there carry ~70 chars, text-led pages ~150.
            limit = a.min_chars if fig_area < 20 else max(a.min_chars_figure, int(a.min_chars * (1 - fig_area / 100)))
            row["thin_limit"] = limit
            if chars + table_chars < limit:
                thin.append({"page": n, "chars": chars + table_chars, "limit": limit, "figure_area_pct": round(fig_area), "title": title})
            if kind == "label":
                labels.append({"page": n, "title": title})
    content = [r for r in rows if r["role"] == "content"]
    toc_n = sum(1 for r in rows if r["role"] == "toc")
    kept = None
    if a.story:
        st = open(a.story, encoding="utf-8").read().replace("\r\n", "\n")
        sp = re.split(r"\n### P(\d+) ", st)[1:]
        plan = dict(zip(sp[0::2], sp[1::2]))
        per = []
        for r in content:
            blk = plan.get(f"{r['page']:02d}", "")
            if not blk:
                continue
            blk = blk.split("依据：")[0]
            items = [re.sub(r"^\s*-\s*", "", l).strip() for l in blk.splitlines() if re.match(r"^\s{4,}- ", l)]
            items = [re.sub(r"^[^：:]{1,6}[：:]", "", i) for i in items]
            planned = sum(len(re.sub(r"\s", "", i)) for i in items)
            if planned:
                per.append({"page": r["page"], "planned_chars": planned, "slide_chars": r["chars"] + r["table_chars"], "kept_ratio": round((r["chars"] + r["table_chars"]) / planned, 2)})
        if per:
            kept = {"pages_compared": len(per), "mean_kept_ratio": round(sum(p["kept_ratio"] for p in per) / len(per), 2),
                    "pages_below_half": [p["page"] for p in per if p["kept_ratio"] < 0.5], "detail": per}
    out = {
        "deck": a.deck_md, "pages": len(rows), "content_pages": len(content),
        "mean_chars_per_content_page": round(sum(r["chars"] + r["table_chars"] for r in content) / len(content)) if content else 0,
        "thin_pages": thin, "label_titles": labels, "label_titles_fatal": bool(a.label_titles_fatal),
        "toc_pages": toc_n, "toc_share": round(toc_n / len(rows), 2) if rows else 0,
        "max_toc_share": a.max_toc_share, "min_chars": a.min_chars, "min_chars_figure": a.min_chars_figure,
        "figure_area_source": "pptx" if a.pptx else "unavailable (limits not figure-aware)",
        "kept_vs_story": kept,
        "ok": not thin and not (labels and a.label_titles_fatal == 1) and (toc_n / len(rows) if rows else 0) <= a.max_toc_share,
        "detail": rows,
        "_note": "Content volume and title wording only. It cannot tell whether the text is true, relevant or well argued; it only catches slides that say almost nothing or whose title hides the finding.",
    }
    j = json.dumps(out, ensure_ascii=False, indent=1)
    if a.json:
        open(a.json, "w", encoding="utf-8").write(j)
    print(f"  content pages: {out['content_pages']}/{out['pages']} | mean chars per content page: {out['mean_chars_per_content_page']}")
    print(f"  thin pages (<{a.min_chars} chars): {[t['page'] for t in thin] or 'none'}")
    print(f"  label-only titles: {[t['page'] for t in labels] or 'none'}{'' if a.label_titles_fatal else '  (reported, not fatal)'}")
    print(f"  table-of-contents pages: {toc_n} ({out['toc_share']:.0%} of deck, limit {a.max_toc_share:.0%})")
    if kept:
        print(f"  kept vs outline: mean {kept['mean_kept_ratio']:.0%} of planned text reached the slide; below half on pages {kept['pages_below_half'] or 'none'}")
    print(f"  CONTENT {'PASS' if out['ok'] else 'FAIL'}")
    sys.exit(0 if out["ok"] else 1)


if __name__ == "__main__":
    main()
