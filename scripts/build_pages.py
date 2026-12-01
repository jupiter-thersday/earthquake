#!/usr/bin/env python3
"""Build deck pages one at a time on top of a template. No template-specific constant lives here.

usage:
  python3 build_pages.py <run> <deck.pptx> --plan fix_plan.json --edits <edits_dir> [--only 4,6,9] [--append] [--live]

  <run>          directory holding template/ (from `template-reuse convert`) and profile.json
  <deck.pptx>    the deck being built. An existing deck is appended to or changed in place. With
                 --append a missing deck is created at the template's canvas size (from profile.json)
                 and every page is written with the template's theme.json when there is one.
  --plan         {"<deck page>": {"src": <template page>, "imgs": {"<slot id>": "<figure file>"},
                 "accept_x_overflow": {"<box id>": "<reason>"} (optional: text past a box's side that a
                 decision made on a real render keeps; the box must be in "body"; reported in the record),
                 "keep_template_text": ["<box id>", ...] (optional: boxes whose text is the template's own by
                 decision, e.g. the page title; verified against the source page, reported in the record),
                                  "title": "<box id>", "body": ["<box id>", ...]}}
                 src may also name a derived page in --variants/, e.g. "17R_one"
  --edits        directory holding <page>.json text edits (set-text --edits-file format) and an
                 optional <page>.table.json = list of strings, one per table cell in reading order
  --only         build just these pages
  --append       append each page instead of replacing in place (page must equal deck length + 1)
  --variants     directory of pages derived from template pages by make_variant.py (after the user
                 authorised the layout change); default <run>/variants
  --trust-dry-run  never render-measure; a dry-run overflow simply fails the page (the old behaviour)

Per page: copy the template source page -> swap picture src -> set-text (dry-run) -> [if the dry-run
reports an overflow: build the page into a COPY of the deck, screenshot it and MEASURE the real
render; only a page that passes the measurement is written to the deck] -> rewrite table cells by
exact replacement -> fix the page number (field + text denominator, and drop unrelated '/NN' labels
that the profile lists) -> upsert -> lint.
Prints one JSON line per page. Exit code 1 if any page failed.

WHY THE REAL RENDER DECIDES, NOT THE DRY-RUN. `set-text --dry-run` measures text with a substitute
font. On one template it reported a 22-character title containing digits as overflowing by 48px
while the real font kept it on one line, and a 20-character pure-Chinese title as fitting while the
real font wrapped it onto two lines. So a dry-run overflow is a reason to look, not a verdict:
the page is rendered and measured (measure_shot.py), and these decide:
  title box (plan "title")   its ink must stay above the page's decoration line and inside its ends
  body boxes (plan "body", or by default every box the edits touched)   ink must not pass the box bottom
The number of lines and the gap to the top edge are reported but never block: whether a two-line
title is acceptable is the user's call (layout.md, authorisation levels), not this script's.
If the render or the measurement cannot be done, the page FAILS: nothing is passed unmeasured.

Every template fact comes from <run>/profile.json: the page-number denominators to rewrite and
the unrelated slash-number labels to remove. Nothing is assumed about page counts, file names
or shape ids.
"""
import argparse, json, os, re, shutil, subprocess, sys, time, zipfile

PIC = re.compile(r'<Picture id="(\w+)" src="([^"]+)"')


def run(cmd, retries=3):
    """Run a slidep command and return (last JSON object on stdout, returncode).

    The slidep service occasionally answers `presentation is not open` (HTTP 500) on a request
    that succeeds when repeated. That is transient, so retry it a few times with a short pause.
    Any other failure is returned at once."""

    def last_json(out):
        """The last JSON object printed on stdout. Most commands print one line; `shots` prints a
        multi-line object (and a `converter version:` banner first), so a lone `{` line is not a
        result - the whole tail has to parse."""
        lines = out.splitlines()
        for i, line in enumerate(lines):
            if line.strip().startswith("{"):
                try:
                    return json.loads("\n".join(lines[i:]))
                except ValueError:
                    pass
        return None

    r, rc = {"ok": False}, 1
    for attempt in range(retries):
        p = subprocess.run(cmd, shell=True, capture_output=True, text=True, encoding="utf-8", errors="replace")
        out = (p.stdout or "").strip()
        r, rc = {"ok": False, "raw": out[-300:], "err": (p.stderr or "")[-300:]}, p.returncode
        j = last_json(out)
        if j is not None:
            r, rc = j, p.returncode
        blob = json.dumps(r, ensure_ascii=False)
        if "presentation is not open" in blob and attempt < retries - 1:
            time.sleep(2.0)
            continue
        break
    return r, rc


def deck_pages(deck):
    try:
        z = zipfile.ZipFile(deck)
        return len(re.findall(r"<p:sldId ", z.read("ppt/presentation.xml").decode("utf-8", "ignore")))
    except Exception:
        return 0


def fix_page_number(s, page, total, profile):
    """Set the cached page field to `page`, rewrite the text denominator to `total`, and remove
    the unrelated '/NN' labels the profile flagged. `total` is the deck's page count; the template
    facts (which denominators and labels exist) come from the profile."""
    pn = profile.get("page_number") or {}
    for d in pn.get("denominators") or []:
        if total:
            s = s.replace(f'"t": "/{d}"', f'"t": "/{total}"').replace(f'"t":"/{d}"', f'"t":"/{total}"')
    # cached page number
    s, n = re.subn(r'\{"fld":\{"t":"\d+"', '{"fld":{"t":"' + str(page) + '"', s, count=1)
    # unrelated '/NN' labels: remove the whole self-closing shape that holds only such a run
    for lab in pn.get("unrelated_slash_number_labels") or []:
        while True:
            i = s.find(f'"/{lab}"')
            if i < 0:
                break
            st = s.rfind("<Shape", 0, i)
            en = s.find("/>", i)
            if st < 0 or en < 0:
                break
            s = s[:st] + s[en + 2:]
    return s

HERE = os.path.dirname(os.path.abspath(__file__))

# Diagnostics of `slidep lint` that only restate the substitute-font measurement. `lint` logs
# "couldn't load font ... falling back to Sans", so its text-slot-overflow is the same unreliable
# number as the dry-run's. It is accepted ONLY after the real render has been measured and passed.
# Every other diagnostic (overlap, containment, zero size/position, no-overflow) still fails the
# page: those are about geometry and resources, and may be real.
FONT_ONLY_DIAGNOSTICS = frozenset({"text-slot-overflow"})
# `slidep lint` warns that a text box reads exactly as on the source page ("confirm it is meant to
# stay, or was missed"): a warning, with the box ids only inside its message text. It is accepted
# when every box it names is one the plan DECLARES as kept (keep_template_text) and the build
# verified the declaration against the two page files (see kept_text_problem). A page title that
# is the template's own ("报告提纲" on a navigation page) is such a box; an old chapter name is not.
TEMPLATE_TEXT_RULE = "template-text-residue"


def residue_ids(lint_result):
    """Box ids the template-text-residue diagnostic names ('#000171: 报告提纲'), or None when the
    diagnostic is there but names no box that could be read."""
    msg = " ".join(x.get("message", "") for x in (lint_result or {}).get("diagnostics", []) if x.get("ruleId") == TEMPLATE_TEXT_RULE)
    return sorted(set(re.findall(r"#([0-9A-Za-z]{4,})", msg))) if msg else None


def box_texts(dsl_path):
    """{box id: its text} of a page file, by a tag-count of the elements (no JSON parsing)."""
    s = open(dsl_path, encoding="utf-8").read()
    out = {}
    for m in re.finditer(r"<(Shape|Picture|Connector)\s+id=\"([0-9A-Za-z]+)\"", s):
        end = s.find("/>", m.end())
        out[m.group(2)] = "".join(re.findall(r'\{"r":\{"t":"((?:[^"\\]|\\.)*)"', s[m.end():end]))
    return out


def origin_page(src_file, tdir):
    """The TEMPLATE page a page file comes from: itself when it is a template page, or the page a
    variant names in its first lines ("template-source: slides/17.slide", written by
    make_variant.py). None when a variant names no source."""
    if os.path.dirname(os.path.abspath(src_file)) == os.path.abspath(os.path.join(tdir, "slides")):
        return src_file
    head = open(src_file, encoding="utf-8").read(600)
    m = re.search(r"template-source:\s*slides/(\d+\.slide)", head)
    return os.path.join(tdir, "slides", m.group(1)) if m else None


def kept_text_problem(src_file, page_file, keep, tdir):
    """Why the plan's keep_template_text does not hold, or None. "The template's own text" means
    the text of the TEMPLATE page the page derives from - not of a variant, which may already have
    changed it: a chapter box that a variant rewrote reads the same on the variant and on the built
    page, and taken for "unchanged" it would let a changed box pass as kept. The box must be on
    both files and read the same on both: a wrong id, or a box someone did change, is refused, as
    is a variant that names no source page (nothing to verify against)."""
    if not keep:
        return None
    origin = origin_page(src_file, tdir)
    if not origin:
        return "keep_template_text needs the template page this page derives from, and %s names none (no 'template-source:' line)" % os.path.basename(src_file)
    a, b = box_texts(origin), box_texts(page_file)
    for bid in keep:
        if bid not in a or bid not in b:
            return f"keep_template_text names {bid}, which is not on both the source page and this page"
        if a[bid] != b[bid] or not a[bid]:
            return f"keep_template_text names {bid} as the template's own text, but it reads {b[bid]!r} here and {a[bid]!r} on the source page"
    return None


def lint_accepts(lint_result, measured, keep=None):
    """(accepted, sorted diagnostic ids). `measured` is the report of a PASSED real-render
    measurement (None when nothing was measured), which is what licenses ignoring font metrics.
    A lint that produced no result at all is not an acceptance: the page was not linted.
    `keep` is the plan's list of boxes whose text is the template's own by decision (verified
    before the write); the residue warning is accepted only for exactly those boxes."""
    diag = sorted({x["ruleId"] for x in (lint_result or {}).get("diagnostics", [])})
    if not lint_result:
        return False, diag
    if lint_result.get("ok"):
        return True, diag
    if lint_result.get("failures"):
        return False, diag
    rest = set(diag) - FONT_ONLY_DIAGNOSTICS
    if rest == {TEMPLATE_TEXT_RULE}:
        ids = residue_ids(lint_result)
        return (measured is not None and bool(ids) and set(ids) <= set(keep or [])), diag
    return (measured is not None and not rest), diag


def upsert(a, dsl_file, idx, deck=None):
    """Write one page DSL into a deck (the real one, or a copy). Returns the slidep result.
    The template's theme goes with every write when template/theme.json exists, so a deck that
    started empty gets the template's fonts and colours."""
    deck = deck or a.deck
    tdir = os.path.join(a.run, "template")
    theme = os.path.join(tdir, "theme.json")
    th = f' --theme "{theme}"' if os.path.isfile(theme) else ""
    if a.append:
        cmd = f'slidep upsert-dsl "{deck}" --dsl-file "{dsl_file}" --project-dir "{tdir}"{th} --strict-resources'
    else:
        cmd = f'slidep upsert-dsl "{deck}" --dsl-file "{dsl_file}" --page-index {idx} --project-dir "{tdir}"{th} --strict-resources'
    r, _ = run(cmd)
    return r


def ensure_deck(a, profile):
    """`upsert-dsl` does not create a missing file (it answers `reopen: file not found`), so a deck
    that is being appended to from scratch has to be created first, at the template's canvas size."""
    if os.path.isfile(a.deck) or not a.append:
        return
    cw = (profile.get("canvas") or {}).get("width")
    ch = (profile.get("canvas") or {}).get("height")
    if not cw or not ch:
        sys.exit(f"MISSING INPUT: deck {a.deck} does not exist and profile.json has no canvas size to create it at")
    r, _ = run(f'slidep create "{a.deck}" --width {int(cw)} --height {int(ch)}')
    if not r.get("ok") or not os.path.isfile(a.deck):
        sys.exit(f"FAILED TO CREATE: deck {a.deck} ({json.dumps(r, ensure_ascii=False)[:200]})")
    print(json.dumps({"deck": a.deck, "created": True, "canvas": [int(cw), int(ch)]}, ensure_ascii=False))


def rendered_verdict(a, page, dsl_file, idx, title_id, body_ids, accept_x=None):
    """Build the page into a COPY of the deck, screenshot it and measure the real render.

    Returns (passed, report). Any failure to render or measure counts as NOT passed: a page that
    could not be measured is never written to the real deck on the strength of a dry-run number.
    The copy starts from the real deck so that the page index means the same page there.

    The copy goes to a path that has never been used before. The slidep service keeps an opened
    presentation per PATH and a write command (upsert-dsl) goes to that cached copy, not to the
    disk: overwriting the file under a path it already opened leaves the stale deck in the service,
    the new page is appended to THAT, and the screenshot shows the old deck. Measured on this
    machine: an emptied 0-page file at a path last opened with 19 pages came back as 20 pages."""
    import shutil, time
    work = os.path.join(a.run, "_build_tmp", "measure")
    os.makedirs(work, exist_ok=True)
    copy = os.path.join(work, "copy_p%d_%d_%d.pptx" % (page, os.getpid(), int(time.time() * 1000)))
    shutil.copyfile(a.deck, copy)
    try:
        return _verdict_on_copy(a, page, dsl_file, idx, title_id, body_ids, work, copy, accept_x)
    finally:
        for stale in [copy, copy + ".bak"]:
            if os.path.isfile(stale):
                os.remove(stale)


def _verdict_on_copy(a, page, dsl_file, idx, title_id, body_ids, work, copy, accept_x=None):
    r = upsert(a, dsl_file, idx, deck=copy)
    if not r.get("ok") or r.get("failures"):
        return False, {"stage": "measure-upsert", "error": r}
    # the page must really be where the measurement will read it
    have = deck_pages(copy)
    if have < page:
        return False, {"stage": "measure-upsert", "error": {"ok": False, "raw": f"copy has {have} pages after upsert, page {page} is not there"}}
    shots = os.path.join(work, "shots")
    shutil.rmtree(shots, ignore_errors=True)
    r, _ = run(f'slidep template-reuse shots "{copy}" "{shots}" --pages {page} --long-edge 1280')
    # slidep names a screenshot with a two-digit page number: page 1 is 01.png (a test that only
    # ever used two-digit page numbers hid this). Its `complete` flag means "every page of the deck
    # was rendered", which is never true when one page is asked for, so it is not a failure signal;
    # the screenshot file itself is.
    png = os.path.join(shots, "%02d.png" % page)
    if not os.path.isfile(png):
        return False, {"stage": "measure-shots", "error": r if not r.get("ok") else f"no screenshot for page {page}"}
    cmd = [sys.executable, os.path.join(HERE, "measure_shot.py"), dsl_file, png, "--json"]
    if title_id:
        cmd += ["--title", title_id]
    for bid in body_ids:
        cmd += ["--body", bid]
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    try:
        m = json.loads((p.stdout or "").strip().splitlines()[-1])
    except (ValueError, IndexError):
        return False, {"stage": "measure", "error": (p.stderr or p.stdout or "measure_shot.py produced no JSON")[-300:]}
    # ---- the verdict, from numbers only
    bad = []
    for o in m.get("offcanvas", []):
        bad.append("%s %s hangs outside the canvas: %s" % (o["tag"], o["id"], o["box"]))
    t = m.get("title")
    if title_id and t is None:
        bad.append("title ink not found")
    if t:
        if t["crosses_rule"]:
            bad.append(f"title touches the rule (gap {t['gap_to_rule']}px)")
        if t["past_rule_ends"]:
            bad.append("title runs past the ends of the rule")
    # Text past the box's side is a defect by default. It is accepted for one box only when the
    # plan says so AND gives the reason (accept_x_overflow: {box: reason}) - a decision someone
    # made on a real render, named in the build record. Never silent: an accepted overflow is
    # reported with its pixels and its reason, and stays visible in the record.
    accept_x = dict(accept_x or {})
    for bid in body_ids:
        d = m.get("body", {}).get(bid)
        if d is None:
            bad.append(f"body {bid} not measured")
            continue
        if d["overflow_px"] > 0:
            bad.append(f"body {bid} past its box bottom by {d['overflow_px']}px")
        past = {"right": d.get("overflow_x_right", 0), "left": d.get("overflow_x_left", 0)}
        if max(past.values()) > 0:
            why = accept_x.pop(bid, None)
            if why and why.strip():
                d["x_overflow_accepted"] = {"px": past, "why": why.strip()}
            else:
                bad.append(f"body {bid} past its box side by {max(past.values())}px ({', '.join(f'{k} {v}px' for k, v in past.items() if v > 0)}); "
                           f"to accept it, name the box in the plan's accept_x_overflow with the reason")
    if accept_x:
        bad.append("accept_x_overflow names boxes that overflowed nothing or were not measured: " + ", ".join(sorted(accept_x)))
    info = {}
    if t:
        info["title"] = {"lines": t["lines"], "gap_to_rule": t.get("gap_to_rule"), "top": round(t["top"]), "bottom": round(t["bottom"])}
    info["body"] = {bid: {"lines": d.get("lines"), "ink_bottom": round(d["ink_bottom"]) if "ink_bottom" in d else None,
                          "frame_bottom": round(d["frame_bottom"]), "overflow_px": d.get("overflow_px"),
                          "overflow_x_right": d.get("overflow_x_right"), "overflow_x_left": d.get("overflow_x_left"),
                          "x_overflow_accepted": d.get("x_overflow_accepted")}
                    for bid, d in m.get("body", {}).items()}
    info["accepted_overflow"] = {bid: d["x_overflow_accepted"] for bid, d in m.get("body", {}).items() if d.get("x_overflow_accepted")} or None
    info["shot"] = os.path.relpath(png, a.run).replace(os.sep, "/")
    return (not bad), info if not bad else {"stage": "measured-overflow", "problems": bad, "measured": info}


def source_page(a, src):
    """Path of the page DSL to copy for a plan entry's `src`.

    A number is the template page of that number. A name such as "17R_one" is a derived page in
    --variants/<name>.slide (made by make_variant.py after the user authorised a layout change).
    template/ itself is never modified."""
    s = str(src)
    if re.fullmatch(r"\d+", s):
        p = os.path.join(a.run, "template", "slides", "%02d.slide" % int(s))
    elif a.variants:
        p = os.path.join(a.variants, s + ".slide")
    else:
        return None
    return p if os.path.isfile(p) else None


def unformatted_runs(page, box_ids):
    """Runs of the given boxes whose run properties name no font at all, after set-text.

    The page DSL stores each box as a Shape whose txBody is a JSON string with the paragraphs; the
    text of a run sits in {"r":{"t":"...","rPr":{...}}}. A run written by set-text keeps the
    properties of the template run at its position; when there was none, its rPr holds only the
    language. Such a run renders in the default face. Returns [(box id, paragraph index, text)]."""
    s = open(page, encoding="utf-8").read()
    out = []
    for bid in box_ids:
        # the tag runs from '<Shape id=..' to the next element (the box's JSON holds '>'-free but
        # multi-line content, so the lazy any-char form with DOTALL is what finds its end)
        m = re.search(r'<Shape id="%s".*?(?=<Shape |<Connector |<Picture |</Slide>)' % re.escape(bid), s, re.S)
        if not m:
            continue
        body = m.group(0)
        i = body.find('"p":[')
        if i < 0:
            continue
        # paragraphs are separated at the top level by '{"pPr":{' / '{"p":{' right after '[' or ','
        for k, para in enumerate(re.split(r'(?<=\[|,)\s*\{"pPr":|\{"p":\{"pPr"', body[i:])):
            if k == 0:
                continue
            # each run: {"r":{"t":"<text>","rPr":<object>}}. The rPr object nests arbitrarily
            # deeply (solidFill -> egColorChoice -> srgbClr, latin/ea typeface records...), so its
            # end is found by brace counting, not by a regular expression.
            pos = 0
            while True:
                a0 = para.find('{"r":{"t":"', pos)
                if a0 < 0:
                    break
                te = _end_of_json_string(para, a0 + len('{"r":{"t":'))
                if te is None:
                    break
                b0 = para.find('"rPr":{', te)
                # between the text's closing quote (at te) and "rPr" there may be nothing but a comma
                if b0 < 0 or para[te + 1:b0].strip(" ,\n") != "":
                    pos = te + 1
                    continue
                rpr = para[b0 + len('"rPr":'):]
                rp = rpr[:_matching_brace(rpr) + 1]
                if '"typeface"' not in rp:
                    out.append((bid, k, para[a0 + len('{"r":{"t":"'):te].replace('\\"', '"')[:30]))
                pos = b0 + len('"rPr":') + len(rp)
    return out


def _end_of_json_string(s, start):
    """Index of the closing quote of the JSON string that opens at s[start] ('"' included there)."""
    if start >= len(s) or s[start] != '"':
        return None
    i = start + 1
    while i < len(s):
        if s[i] == "\\":
            i += 2
            continue
        if s[i] == '"':
            return i
        i += 1
    return None


def _matching_brace(s):
    """Index in s (which starts with '{') of the brace that closes the object opened at s[0]."""
    depth, in_str, i = 0, False, 0
    while i < len(s):
        c = s[i]
        if in_str:
            if c == "\\":
                i += 1
            elif c == '"':
                in_str = False
        elif c == '"':
            in_str = True
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1
def build_page(a, page, src, imgs, profile, total, title_id=None, body_ids=None, accept_x_overflow=None, keep_template_text=None):
    """Build one deck page. Returns a result dict; 'error' or 'overflow' or lint failure => failed."""
    tdir = os.path.join(a.run, "template")
    src_file = source_page(a, src)
    if not src_file:
        return {"page": page, "stage": "source", "error": f"source page {src!r} not found: not a template page number and no such file in {a.variants}"}
    s = open(src_file, encoding="utf-8").read()
    # figures: resolve each figure file by stem in the figures dir, copy it in as a page-named asset
    for sid, fig in imgs.items():
        stem = os.path.splitext(fig)[0]
        src_img = None
        for ext in (".png", ".jpg", ".jpeg"):
            for cand_dir in (a.figures,):
                c = os.path.join(cand_dir, stem + ext)
                if os.path.isfile(c):
                    src_img = c; break
            if src_img: break
        if not src_img:
            return {"page": page, "stage": "asset", "error": f"figure {fig!r} not found under {a.figures}"}
        os.makedirs(a.assets, exist_ok=True)
        asset_name = f"p{page:02d}_{sid}{os.path.splitext(src_img)[1]}"
        with open(src_img, "rb") as fi, open(os.path.join(a.assets, asset_name), "wb") as fo:
            fo.write(fi.read())
        m = re.search(r'<Picture id="' + re.escape(sid) + r'" src="[^"]+"', s)
        if not m:
            return {"page": page, "stage": "slot", "error": f"picture slot {sid} is not on template page {src}"}
        # Picture src resolves from <run>/template/slides/assets/. The assets dir is a sibling of
        # template/, i.e. two levels up from there: assets\..\..\<assets dir>\<file>. (One '..' lands
        # inside template/ and the picture silently fails to load.)
        rel = "assets\\\\..\\\\..\\\\" + os.path.basename(a.assets.rstrip("/\\")) + "\\\\" + asset_name
        s = s.replace(m.group(0), f'<Picture id="{sid}" src="{rel}"', 1)
    # A slot added by make_variant.py carries a placeholder that is not a real file. Left in place it
    # would put a broken picture on the slide, so every such slot must receive a figure.
    if "PLACEHOLDER" in s:
        left = re.findall(r'<Picture id="(\w+)" src="[^"]*PLACEHOLDER[^"]*"', s)
        return {"page": page, "stage": "asset", "error": f"figure slots {left} were added to variant {src!r} but the plan gives them no figure"}
    # Where the page DSL goes. By default a scratch dir, so that building into a test copy of the
    # deck never overwrites the run's live slides/ (which the checks read). Writing into the live
    # slides/ is an explicit opt-in via --live: it means "this IS the run's deck".
    slides_dir = os.path.join(a.run, "slides") if a.live else os.path.join(a.run, "_build_tmp", "slides")
    dst = os.path.join(slides_dir, f"{page:02d}.slide")
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    open(dst, "w", encoding="utf-8").write(s)
    # text edits
    ep = os.path.join(a.edits, f"{page:02d}.json")
    dry_over, edited_ids = {}, []
    if os.path.isfile(ep):
        edited_ids = list(json.load(open(ep, encoding="utf-8")).keys())
        r, _ = run(f'slidep template-reuse set-text "{dst}" --dry-run --project-dir "{tdir}" --edits-file "{ep}"')
        if r.get("ok") is False and "fit" not in r:
            return {"page": page, "stage": "dry-run", "error": r}
        dry_over = {x["id"]: x["overflow"] for x in r.get("fit", []) if x.get("overflow", 0) > 0}
        if dry_over and a.trust_dry_run:
            return {"page": page, "stage": "dry-run", "overflow": dry_over}
        # A text box the real-render measurement does NOT look at has only the dry-run left to
        # speak for it. That is the case for a sub-heading: it is not named as the title nor as a
        # body box, so nothing below measures it, and a wrapped sub-heading is invisible to every
        # check - the box is spAutoFit, so it grows with its text and its ink is never "past the
        # frame", while its second line sits on the body text under it (seen on a real render: a
        # 32pt heading in a 250px box wrapped to three lines and the third line covered the body;
        # lint and the measurement both passed it). For such a box the dry-run's "it wraps" is
        # trusted: whether a short bold heading fits on one line does not depend on the font
        # metrics the dry-run gets wrong, and the real render confirmed the wrap it reported.
        # Only boxes the plan NAMES (title / body) are covered by the real render. When the plan
        # gives no body list the measurement still looks at every edited box (harmless), but that
        # does not make a sub-heading safe: its ink never leaves its auto-grown frame. So the wrap
        # check applies to every edited box the plan did not name.
        guarded = {title_id} | set(body_ids or [])
        unwatched = [i for i in edited_ids if i not in guarded]
        wrap = {i: dry_over[i] for i in unwatched if i in dry_over}
        if wrap:
            return {"page": page, "written": False, "stage": "sub-heading-wraps", "overflow": wrap,
                    "hint": "a text box no measurement covers would wrap; shorten it to the box's one-line width, or name it in the plan's body list so the real render measures it"}
        # The dry-run measures with a substitute font, so an overflow is not a verdict. The text is
        # written, and the real render decides below (rendered_verdict).
        r, _ = run(f'slidep template-reuse set-text "{dst}" --edits-file "{ep}" --project-dir "{tdir}"')
        if not r.get("ok"):
            return {"page": page, "stage": "set-text", "error": r}
        # `set-text` writes each new paragraph into the FIRST RUN OF THE TEMPLATE'S PARAGRAPH AT THE
        # SAME POSITION and keeps that run's format. When the template's paragraph there is empty
        # (no run), the new paragraph gets no format at all: seen on a real render - the template's
        # right column held [label paragraph / EMPTY paragraph / label paragraph], two bullets were
        # written into it, and the second came out in the default face, not bold, grey - while the
        # first was bold black like every other bullet. Nothing reported it: the dry-run, the
        # measurement (the ink stays inside the box) and lint all passed. So the written page is read
        # back and every run of every edited box must name a font; one that names none is refused.
        bare = unformatted_runs(dst, edited_ids)
        if bare:
            return {"page": page, "written": False, "stage": "run-format-lost", "unformatted": bare,
                    "hint": "set-text gives a new paragraph the format of the template run at the same position; that position was empty. Write fewer paragraphs into this box, or give the page a variant whose box has a formatted run at that position"}
    # table: exact text replacement inside the <Table> element only; styling untouched
    tp = os.path.join(a.edits, f"{page:02d}.table.json")
    if os.path.isfile(tp):
        cells_new = json.load(open(tp, encoding="utf-8"))
        s = open(dst, encoding="utf-8").read()
        st = s.find("<Table "); en = s.find("/>", st)
        if st < 0 or en < 0:
            return {"page": page, "stage": "table", "error": f"{tp} given but template page {src} has no <Table>"}
        tbl = s[st:en]
        cells = list(re.finditer(r"text: (`[^`]*`|'[^']*')", tbl))
        if len(cells) != len(cells_new):
            return {"page": page, "stage": "table", "error": f"table has {len(cells)} cells, plan has {len(cells_new)}"}
        out, last = [], 0
        for m, val in zip(cells, cells_new):
            out.append(tbl[last:m.start()]); out.append("text: `" + val + "`"); last = m.end()
        out.append(tbl[last:])
        s = s[:st] + "".join(out) + s[en:]
        open(dst, "w", encoding="utf-8").write(s)
    # page number
    s = open(dst, encoding="utf-8").read()
    s = fix_page_number(s, page, total, profile)
    open(dst, "w", encoding="utf-8").write(s)
    # write
    have = deck_pages(a.deck)
    idx = page - 1
    if a.append:
        if have != page - 1:
            return {"page": page, "stage": "precheck", "error": f"deck has {have} pages; page {page} can only be appended when it has {page - 1}"}
    else:
        if have < page:
            return {"page": page, "stage": "precheck", "error": f"deck has {have} pages, cannot replace page {page} in place (use --append for a new page)"}
    # Before anything reaches the deck, the page is built into a copy and the REAL render is
    # measured - on every page, not only when the dry-run complains. The dry-run was wrong in BOTH
    # directions on one template: it flagged a title the real font kept on one line (false alarm),
    # and passed a title box it considered tall enough whose bottom-anchored text sat on the rule
    # (missed). So it is reported as a reference number and never used as the trigger.
    # Checked on every page: no element hangs outside the canvas (lint does not report a picture
    # slot past the edge). Checked where there is text: the boxes the plan names, or by default
    # every box the edits touched, as a body box (ink must stay inside it). A title is checked
    # only if the plan names it.
    measured = None
    ids = body_ids if body_ids is not None else [i for i in edited_ids if i != title_id]
    ok, measured = rendered_verdict(a, page, dst, idx, title_id, ids, accept_x_overflow)
    if not ok:
        return {"page": page, "written": False, "stage": measured.get("stage", "measure"), "dry_run": dry_over or None,
                "error": measured.get("error"), "problems": measured.get("problems"), "measured": measured.get("measured")}
    # The plan's "this box is the template's own text, meant to stay" is checked on the files: it
    # must still read as the source page does, or the lint's residue warning would be waved through
    # for a box that was in fact changed (or for an id that is not on the page).
    ktp = kept_text_problem(src_file, dst, keep_template_text, tdir)
    if ktp:
        return {"page": page, "written": False, "stage": "keep-template-text", "error": ktp}
    # Count AGAIN right before the write. The check above was made before the measurement, which
    # takes tens of seconds; in that window another builder can append the same page. Measured for
    # real: two full builds on one deck - every call answered ok, the page count was right at the
    # end, and odd pages from 27 on sat one slot off with a duplicate each. Nothing that looks at
    # numbers alone finds that, so the count is re-read here, as late as possible. (It is still a
    # guard, not a lock: one builder per deck is the rule. The full-build script holds the lock.)
    have_now = deck_pages(a.deck)
    if a.append and have_now != page - 1:
        return {"page": page, "written": False, "stage": "precheck-write",
                "error": f"deck has {have_now} pages just before the write; page {page} can only be appended when it has {page - 1} - another builder is writing this deck"}
    if not a.append and have_now < page:
        return {"page": page, "written": False, "stage": "precheck-write",
                "error": f"deck has {have_now} pages just before the write; cannot replace page {page} in place"}
    r = upsert(a, dst, idx)
    if not r.get("ok") or r.get("failures"):
        return {"page": page, "written": False, "stage": "upsert", "error": r}
    r, _ = run(f'slidep lint "{a.deck}" --dsl-file "{dst}" --page-index {idx} --project-dir "{tdir}"')
    lint_ok, diag = lint_accepts(r, measured, keep_template_text)
    # `written` tells the caller which kind of failure this is. False: the page is NOT in the deck,
    # nothing to undo. True with lint_ok False: the page IS in the deck and has to be rebuilt in
    # place once the cause is fixed - appending a placeholder "because it was rejected" would put
    # the deck out of step (the page is already there).
    return {"page": page, "src": str(src), "figures": len(imgs), "table": os.path.isfile(tp),
            "written": True, "slide_count": r.get("slide_count"), "lint_ok": lint_ok, "diagnostics": diag,
            "lint_font_fallback": sorted(set(diag) & FONT_ONLY_DIAGNOSTICS) if lint_ok and diag else None,
            "dry_run": dry_over or None, "measured": measured,
            "accepted_overflow": (measured or {}).get("accepted_overflow"),
            "template_text_kept": keep_template_text or None}
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("run")
    ap.add_argument("deck")
    ap.add_argument("--plan", required=True)
    ap.add_argument("--edits", required=True)
    ap.add_argument("--figures", help="directory holding the figure files named in the plan (default: <run>/fix_assets)")
    ap.add_argument("--assets", default="fix_assets", help="assets dir name under <run> where page-named copies go (default fix_assets)")
    ap.add_argument("--variants", help="directory of derived pages (default <run>/variants); a plan src that is not a "
                                       "number, e.g. \"17R_one\", is read from <variants>/<src>.slide")
    ap.add_argument("--only")
    ap.add_argument("--total", type=int, help="deck page count for the text denominator (default: highest page in the plan)")
    ap.add_argument("--append", action="store_true", help="append pages instead of replacing in place")
    ap.add_argument("--trust-dry-run", action="store_true",
                    help="never render-measure: a dry-run overflow fails the page at once (the behaviour before v0.4.3)")
    ap.add_argument("--live", action="store_true",
                    help="write page DSL into <run>/slides/ (the run's own deck). Default: a scratch dir, "
                         "so test builds on a copy never touch the live pages the checks read")
    a = ap.parse_args()
    a.run = os.path.abspath(a.run); a.deck = os.path.abspath(a.deck)
    a.plan = os.path.abspath(a.plan); a.edits = os.path.abspath(a.edits)
    # --assets must be a bare directory name directly under <run>: the picture src written into the
    # page is "assets\..\..\<basename of a.assets>\<file>", which resolves from <run>/template/slides/
    # two levels up into <run>/. An absolute path (or one with sub-directories) would put the files in
    # the right place but the src would look for them under <run>/<basename>/ - the picture then
    # fails to load with "Image not found" at the very end of the build (seen 2026-11-30).
    if os.path.isabs(a.assets) or os.sep in a.assets.rstrip("/\\") or "/" in a.assets.rstrip("/\\"):
        sys.exit("--assets must be a bare directory name under <run> (got %r): the page's picture src "
                 "is built from its base name alone" % a.assets)
    a.assets = os.path.join(a.run, a.assets)
    a.figures = os.path.abspath(a.figures) if a.figures else os.path.join(a.run, "fix_assets")
    a.variants = os.path.abspath(a.variants) if a.variants else os.path.join(a.run, "variants")
    prof_path = os.path.join(a.run, "profile.json")
    for p, what in ((a.plan, "plan"), (a.edits, "edits dir"), (prof_path, "profile.json")):
        if not os.path.exists(p):
            sys.exit(f"MISSING INPUT: {what} at {p}")
    if not os.path.isdir(os.path.join(a.run, "template", "slides")):
        sys.exit(f"MISSING INPUT: {a.run}/template/slides (run `slidep template-reuse convert` first)")
    profile = json.load(open(prof_path, encoding="utf-8"))
    plan = json.load(open(a.plan, encoding="utf-8"))
    if not plan:
        sys.exit("plan is empty")
    pages = sorted(int(k) for k in plan)
    total = a.total or max(pages)
    # --append must be requested explicitly for a deck that does not exist yet, so that a wrong path
    # never quietly creates a second deck next to the real one.
    if not os.path.isfile(a.deck) and not a.append:
        sys.exit(f"MISSING INPUT: deck {a.deck} does not exist; pass --append to create it")
    ensure_deck(a, profile)
    only = {int(x) for x in a.only.split(",")} if a.only else None
    if only is not None and not (only & set(pages)):
        sys.exit(f"--only {sorted(only)} matches no page in the plan {pages}; nothing would be built")
    built = 0
    rc = 0
    for page_s, spec in sorted(plan.items(), key=lambda kv: int(kv[0])):
        page = int(page_s)
        if only and page not in only:
            continue
        built += 1
        res = build_page(a, page, spec["src"], spec.get("imgs", {}), profile, total,
                         title_id=spec.get("title"), body_ids=spec.get("body"), accept_x_overflow=spec.get("accept_x_overflow"),
                         keep_template_text=spec.get("keep_template_text"))
        print(json.dumps(res, ensure_ascii=False))
        if "error" in res or "overflow" in res or not res.get("lint_ok", False):
            rc = 1
    if not built:
        sys.exit("nothing was built: the plan is empty")
    sys.exit(rc)


if __name__ == "__main__":
    main()
