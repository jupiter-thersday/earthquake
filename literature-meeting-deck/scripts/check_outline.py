#!/usr/bin/env python3
"""Check that a deck outline (STORY.md) is actually grounded in the reading notes (paper_notes.md).

usage: python3 check_outline.py <STORY.md> <paper_notes.md> [--json out.json]

This implements the LOGIC rules of the outline stage, before any slide is built:

  claim          every content page states a claim, and it is not a bare positional label
  evidence       every content page cites at least one note id (N01, N02...) that exists in the notes
  figure         every figure a page uses is named in the notes' figure inventory (block 3)
  consistency    figures are used coherently across pages (no whole-and-parts, no repeated panel)
  continuity     every "承接" reference points to a page that exists in the outline
  limitations    the notes' limitation entries are all surfaced somewhere in the outline

Direction matters. The outline is only allowed to use claims that were written down while reading,
so this checks the REVERSE direction: everything the outline asserts must trace back to a note.
An outline that invents a page, or cites N07 when the notes stop at N06, is caught here.

STORY.md page format expected (one block per page):

    ### P05  b 值随倾角变浅从 ≈1.1 降至 ≈0.65
    - 承接：P04
    - 主张：b 值随倾角变浅而降低
    - 依据：N02
    - 要点：
        - ...
    - 图：fig1C_v2 —— 支撑要点 2
    - 来源页：06

Known limits (reported, not hidden):
  - It checks that an evidence id EXISTS, not that the note's content really supports the claim.
    Read the outline yourself for that.
  - It does not judge the claim's wording beyond flagging bare labels like "结果二".
"""
import argparse, json, re, sys

NAME = re.compile(r"^(?:fig|Fig)[.\s_-]*(\d+)([A-Z]{0,6})", re.I)
LABEL_PREFIX = re.compile(r"^(结果[一二三四五六七八九十\d]*[：:]?|讨论[：:]?|方法[：:]?|启示[：:]?|背景[：:]?|总结[：:]?|数据[：:]?|第[一二三四五六七八九十\d]+[章节部分]|[一二三四五六七八九十]+、)")
PAGE_HEAD = re.compile(r"^###\s*P(\d+)\s*(.*)$", re.M)
NOTE_HEAD = re.compile(r"^###\s+(N\d+)\s+(.*)$", re.M)


def parse_fig(name):
    """-> (figure number, frozenset of panel letters); (None, ...) when the name does not say."""
    stem = re.sub(r"\.(png|jpe?g|gif|bmp|webp)$", "", name.strip().rsplit("/", 1)[-1], flags=re.I)
    m = NAME.match(stem)
    return (int(m.group(1)), frozenset(m.group(2).upper())) if m else (None, frozenset())


def field(block, key):
    m = re.search(r"^\s*-\s*" + key + r"[：:]\s*(.+)$", block, re.M)
    return m.group(1).strip() if m else ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("story")
    ap.add_argument("notes")
    ap.add_argument("--json")
    a = ap.parse_args()
    story = open(a.story, encoding="utf-8").read().replace("\r\n", "\n")
    notes = open(a.notes, encoding="utf-8").read().replace("\r\n", "\n")

    # ---- notes: the universe the outline is allowed to draw from --------------------------
    note_ids = {m for m, _ in NOTE_HEAD.findall(notes)}
    # Limitation entries: a note whose 类型 line says 作者的局限
    limitations = set()
    for m in re.finditer(r"^###\s+(N\d+)\s+(.*?)(?=^###\s+N\d+|^##\s|\Z)", notes, re.M | re.S):
        if re.search(r"类型[：:]\s*作者的局限", m.group(2)):
            limitations.add(m.group(1))
    # Text of each note (title + 原句 + 数值), for the "does the cited note contain this number" hint
    note_text = {m.group(1): m.group(0) for m in re.finditer(r"^###\s+(N\d+)\s+.*?(?=^###\s+N\d+|^##\s|\Z)", notes, re.M | re.S)}
    # Figure inventory: every file name that appears anywhere in the notes' block 3. Numbered
    # figures ("fig1A2") and any other image file the notes list ("eq3.png", an equation the
    # notes mark as usable): a page that shows the equation was reported "no figure" while the
    # figure line named it, because only fig<N> names were known.
    inv = notes.split("## 3. 图件")[-1] if "## 3. 图件" in notes else ""
    inv_figs = {f for f in re.findall(r"\bfig\d+[A-Z]{0,6}(?:_[A-Za-z0-9]+)?", inv, flags=re.I)}
    known_figs = {f.lower() for f in inv_figs}
    # A non-fig image file named in block 3 (eq3.png, a self-drawn sk_chain.png ...). The stem may
    # contain underscores: with "[A-Za-z0-9]" only, "sk_chain.png" was not recognised and the page
    # using it was reported "not in the inventory" although the notes listed it (seen 2026-11-30).
    known_figs |= {f.lower() for f in re.findall(r"(?<![\w/\\])((?!fig\d)[A-Za-z][A-Za-z0-9_]*?)\.(?:png|jpe?g|gif|bmp|webp)\b", inv)}

    # ---- story pages -----------------------------------------------------------------------
    heads = list(PAGE_HEAD.finditer(story))
    if not heads:
        sys.exit("STORY.md has no '### P<N> <claim>' page blocks")
    pages = {}
    for i, h in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(story)
        pages[int(h.group(1))] = {"title": h.group(2).strip(), "body": story[h.end():end]}

    issues = []
    for pno in sorted(pages):
        pg = pages[pno]
        body = pg["body"]
        role = "cover" if pno == min(pages) else "closing" if pno == max(pages) else "content"
        # TOC / navigation pages carry no claim of their own; skip them.
        if "报告提纲" in body or re.search(r"导航页", body):
            role = "toc"
        claim = field(body, "主张") or pg["title"]
        ev = [x.strip() for x in re.split(r"[，,、\s]+", field(body, "依据")) if x.strip()]
        fig_line = field(body, "图")
        figs = re.findall(r"\bfig\d+[A-Z]{0,6}(?:_[A-Za-z0-9]+)?", fig_line, flags=re.I)
        # The first token after "图：" is the page's figure when it is not a fig<N> name: an
        # equation ("eq3") listed in the notes. It counts only when the notes list that file; a
        # name the notes do not list is an error below, not "no figure".
        head_tok = re.match(r"\s*([^\s（(——-]+)", fig_line)
        named = head_tok.group(1).lower() if head_tok else ""
        if named and named not in ("无",) and not re.match(r"fig\d", named) and named in known_figs:
            figs.append(named)
        if role != "content":
            continue
        if not claim:
            issues.append({"rule": "claim", "severity": "error", "page": pno, "detail": "no claim (no 主张 line and no title)"})
        elif LABEL_PREFIX.match(claim):
            issues.append({"rule": "claim", "severity": "error", "page": pno, "detail": f"claim is a bare positional label: {claim!r}"})
        if not ev:
            issues.append({"rule": "evidence", "severity": "error", "page": pno, "detail": "no 依据 line"})
        else:
            bad = [e for e in ev if not re.fullmatch(r"N\d+", e) or e not in note_ids]
            if bad:
                issues.append({"rule": "evidence", "severity": "error", "page": pno, "detail": f"evidence ids not in paper_notes.md: {bad}"})
        if named and named not in ("无",) and not re.match(r"fig\d", named) and named not in known_figs:
            issues.append({"rule": "figure", "severity": "error", "page": pno, "detail": f"figure not in the notes' inventory: {named}"})
        if not figs:
            issues.append({"rule": "figure", "severity": "warning", "page": pno, "detail": "no figure on this page"})
        else:
            unknown = [f for f in figs if f.lower() not in known_figs and parse_fig(f)[0] is not None]
            if unknown:
                issues.append({"rule": "figure", "severity": "error", "page": pno, "detail": f"figures not in the notes' inventory: {unknown}"})
        cont = field(body, "承接")
        if cont:
            refs = re.findall(r"P(\d+)", cont)
            missing = [r for r in refs if int(r) not in pages]
            if missing:
                issues.append({"rule": "continuity", "severity": "error", "page": pno, "detail": f"承接 refers to pages that do not exist: {missing}"})

    # ---- figure consistency across the whole outline --------------------------------------
    whole, panels, per_page = {}, {}, {}
    for pno in sorted(pages):
        for f in re.findall(r"\bfig\d+[A-Z]{0,6}(?:_[A-Za-z0-9]+)?", field(pages[pno]["body"], "图"), flags=re.I):
            n, ps = parse_fig(f)
            if n is None:
                continue
            per_page.setdefault(pno, {}).setdefault(n, []).append(f)
            if ps:
                for p in ps:
                    panels.setdefault((n, p), []).append(pno)
            else:
                whole.setdefault(n, []).append(pno)
    for n in sorted(set(whole) | {n for n, _ in panels}):
        parts = sorted({s for (f, _), sl in panels.items() if f == n for s in sl})
        if whole.get(n) and parts:
            issues.append({"rule": "whole-and-parts", "severity": "error", "page": None,
                           "detail": f"Fig.{n} used whole on {sorted(set(whole[n]))} and as panels on {parts}"})
    for (n, p), sl in sorted(panels.items()):
        if len(set(sl)) > 1:
            issues.append({"rule": "panel-repeat", "severity": "error", "page": None,
                           "detail": f"Fig.{n}{p} repeats on pages {sorted(set(sl))}"})
    for pno, figs in sorted(per_page.items()):
        for n, names in figs.items():
            if len(names) > 1:
                issues.append({"rule": "same-page-twice", "severity": "warning", "page": pno,
                               "detail": f"Fig.{n} appears {len(names)} times on one page: {names}"})

    # ---- limitations must surface ---------------------------------------------------------
    cited = set()
    for pno in pages:
        cited |= {e for e in re.findall(r"N\d+", field(pages[pno]["body"], "依据"))}
    miss_limits = sorted(limitations - cited)
    if miss_limits:
        issues.append({"rule": "limitations", "severity": "error", "page": None,
                       "detail": f"the authors' limitations {miss_limits} are recorded in the notes but never cited in the outline"})

    # ---- hints for things only a reader can settle (warnings, never errors) ---------------
    # 1. A number in the 主张 line or in a bullet that none of the page's cited notes contains.
    #    Often the line is supported by a note the page forgot to cite; sometimes it is read off
    #    a figure. The latter is legitimate when the line says so (图上读数 / read off the figure).
    #    Years and plain small integers are ignored: they are too common to mean anything.
    NUM = re.compile(r"(?<![A-Za-z\u2080-\u2089])\d+(?:\.\d+)?")
    READ_OFF = re.compile(r"图上读数|read off|read from the (?:figure|panel|plot)")
    for pno in sorted(pages):
        body = pages[pno]["body"]
        cited_here = sorted(set(re.findall(r"N\d+", field(body, "依据"))))
        if not cited_here:
            continue
        pool = " ".join(note_text.get(e, "") for e in cited_here)
        have = set(NUM.findall(pool))
        lines_to_check = [("主张", field(body, "主张"))] if field(body, "主张") else []
        lines_to_check += [("要点", x) for x in re.findall(r"^\s+-\s+(.*)$", body.split("要点：", 1)[1] if "要点：" in body else "", re.M)]
        odd = []
        for where, line in lines_to_check:
            if READ_OFF.search(line):
                continue
            for x in NUM.findall(re.sub(r"（?P\d+）?|Fig\.?\s*S?\d+", " ", line)):
                try:
                    v = float(x)
                except ValueError:
                    continue
                if 1900 <= v <= 2100 or v == int(v) and 0 <= v <= 12 and "." not in x:
                    continue
                if x not in have and x.lstrip("0") not in have:
                    odd.append("%s:%s" % (where, x))
        if odd:
            issues.append({"rule": "evidence-numbers", "severity": "warning", "page": pno,
                           "detail": "numbers not found in the cited notes %s: %s -> cite the note that carries them, or mark the line as read off the figure" % (cited_here, odd)})

    # 2. Relative position words ("the previous page", "see next page"). They are correct when
    #    written and silently wrong after any page is split or reordered. A page number survives.
    POSITIONAL = re.compile(r"上一页|下一页|上页|下页|见下页|见上页|前页|后页|the (?:previous|next|preceding|following) page|previous slide|next slide", re.I)
    for pno in sorted(pages):
        for m in POSITIONAL.finditer(pages[pno]["body"]):
            ctx = pages[pno]["body"][max(0, m.start() - 24):m.end() + 24].replace("\n", " ")
            issues.append({"rule": "positional-ref", "severity": "warning", "page": pno,
                           "detail": f"relative reference {m.group(0)!r} breaks if pages are split or reordered -> name the page: ...{ctx}..."})
            break

    errs = [i for i in issues if i["severity"] == "error"]
    out = {"story": a.story, "notes": a.notes, "pages": len(pages),
           "content_pages": sum(1 for p in pages if not ("报告提纲" in pages[p]["body"] or re.search(r"导航页", pages[p]["body"])) and p not in (min(pages), max(pages))),
           "note_ids": sorted(note_ids), "limitations_in_notes": sorted(limitations),
           "issues": issues, "ok": not errs,
           "_note": "Checks that the outline is grounded: claims exist, evidence ids resolve, figures are in the inventory and used coherently, 承接 references resolve, limitations are cited. It does NOT check whether a note's content really supports the claim; read the outline for that."}
    j = json.dumps(out, ensure_ascii=False, indent=1)
    if a.json:
        open(a.json, "w", encoding="utf-8").write(j)
    print(f"  pages: {out['pages']} | content pages: {out['content_pages']} | note ids: {len(note_ids)} | limitations in notes: {len(limitations)}")
    for i in issues:
        print(f"  {i['severity'].upper():<7} {i['rule']:<16} {('P%s' % i['page']) if i['page'] else 'deck-wide'}  {i['detail']}")
    print(f"  OUTLINE {'PASS' if out['ok'] else 'FAIL'}")
    sys.exit(0 if out["ok"] else 1)


if __name__ == "__main__":
    main()
