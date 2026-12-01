#!/usr/bin/env python3
"""Check that a deck built on a template still has the template's structure.

usage: python3 check_structure.py <template_dir> <deck_pptx> <run>/slides [--json out.json]

<run>/slides holds the deck's page DSL files (NN.slide). Each one should still carry its
`template-source` marker (written by `slidep template-reuse convert`), which names the template
page it was copied from. This script verifies, per page:

  source_marker     the template page the deck page claims to come from (required)
  picture_count     same number of <Picture> elements as the source page
  picture_ar        each picture's aspect ratio matches one of the source page's slots (±0.02)
  shell_ids         non-text "shell" shapes (background, decor, footer) of the source are all
                    still present (by id) in the deck page

A page may be built from a VARIANT of the template page (a derived page in <run>/variants,
made by make_variant.py after the user authorised the layout change, e.g. one column of a
two-column page turned into a picture slot). A variant changes the picture count on purpose,
so `picture_count` / `picture_ar` are judged against the variant a deck page was built from,
and `shell_ids` is still judged against the TEMPLATE page the variant derives from: a variant
may move text boxes and add or drop pictures, but it may not drop the template's shell.
Pass the variants directory with --variants (run_checks.sh passes <run>/variants when present).
A deck page counts as built from a variant when both carry the same template-source marker,
the deck page holds exactly the variant's elements minus the page-number box, and the deck
page's pictures match the variant's slots. Without --variants the check is exactly as before.

It does NOT check text (text is supposed to change) and does NOT judge appearance.
"""
import argparse, glob, json, os, re, sys

TAG = re.compile(r"<(Shape|Box|Picture|Connector|Line)\s+id=\"(\w+)\"", re.S)
COMMENT = re.compile(r"\{/\*.*?\*/\}", re.S)

PIC = re.compile(r'<Picture id="(\w+)" src="[^"]+"(.*?)/>', re.S)
NUM = lambda k, s: (re.search(k + r':\s*(-?[\d.]+)', s) or [None, None])[1]
MARK = re.compile(r"\{/\*\s*template-source:\s*slides/(\w+)\.slide\s*\*/\}")


def pics(s):
    out = []
    for pid, rest in PIC.findall(s):
        W, H = float(NUM("width", rest) or 0), float(NUM("height", rest) or 0)
        out.append((pid, round(W / H, 3) if H else None))
    return out


def nontext_shapes(s):
    """Shapes with no text body: backgrounds, rules, decorations, page-number frames."""
    ids = []
    for m in re.finditer(r'<(Shape|Box) id="(\w+)"(.*?)/>', s, re.S):
        if '"t":"' not in m.group(3) and '{"fld"' not in m.group(3):
            ids.append(m.group(2))
    return ids


def element_ids(s):
    """Ids of every element (shapes, boxes, pictures, connectors) with comments removed."""
    return {i for _, i in TAG.findall(COMMENT.sub("", s))}


def dropped_labels(t, ids):
    """Elements a deck page lacks that are legitimately dropped: labels whose whole text is a
    page-number denominator ('/50') or a page number with one ('12/50'). The builder removes such
    unrelated labels from every page. Returns the set of those ids, or None if anything else is missing."""
    gone = element_ids(t) - ids
    for m in re.finditer(r'<(Shape|Box) id="(\w+)"(.*?)/>', COMMENT.sub("", t), re.S):
        if m.group(2) in gone:
            text = "".join(re.findall(r'"t":"([^"]*)"', m.group(3)))
            if not re.fullmatch(r"\d*/\d+", text.strip()):
                return None  # something other than a page-number label is missing
    return gone


def load_variants(vdir, tpl):
    """variants: name -> (source template page, ids). Only variants whose marker names a real page."""
    out = {}
    for f in sorted(glob.glob(os.path.join(vdir, "*.slide"))):
        s = open(f, encoding="utf-8").read()
        marks = MARK.findall(s)
        if len(marks) == 1 and marks[0] in tpl:
            out[os.path.basename(f)[: -len(".slide")]] = (marks[0], element_ids(s), pics(s))
    return out


def match_variant(s, src, variants):
    """The variant a deck page was built from, or None. The page must hold the variant's elements
    (minus dropped page-number labels) and its pictures must match the variant's slots."""
    ids = element_ids(s)
    dp = pics(s)
    for name in sorted(variants):
        vsrc, vids, vp = variants[name]
        if vsrc != src or not ids <= vids:
            continue
        # What the page lacks relative to the VARIANT may only be a page-number label.
        if any(not re.fullmatch(r"\d*/\d+", txt.strip()) for txt in label_texts(vids - ids, src)):
            continue
        if len(vp) != len(dp):
            continue
        v_ar, d_ar = sorted(x[1] for x in vp), sorted(x[1] for x in dp)
        if any(x is None or y is None or abs(x - y) > 0.02 for x, y in zip(v_ar, d_ar)):
            continue
        return name
    return None


def label_texts(ids, src):
    """Whole text of each element id on the template page src (ids not on that page yield '')."""
    out = []
    body = COMMENT.sub("", tpl_cache[src])
    for i in sorted(ids):
        m = re.search(r'<(Shape|Box|Picture) id="%s"(.*?)/>' % re.escape(i), body, re.S)
        out.append("".join(re.findall(r'"t":"([^"]*)"', m.group(2))) if m else "")
    return out


tpl_cache = {}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("template_dir")
    ap.add_argument("deck")
    ap.add_argument("slides_dir")
    ap.add_argument("--variants", help="directory of derived pages (default <run>/variants next to slides_dir when present)")
    ap.add_argument("--json")
    a = ap.parse_args()
    tdir = os.path.join(a.template_dir, "slides")
    tpl = {os.path.basename(f)[: -len(".slide")]: open(f, encoding="utf-8").read()
           for f in glob.glob(os.path.join(tdir, "*.slide"))}
    tpl_cache.update(tpl)
    vdir = a.variants or os.path.join(os.path.dirname(os.path.abspath(a.slides_dir)), "variants")
    variants = load_variants(vdir, tpl) if vdir and os.path.isdir(vdir) else {}
    deck_files = sorted(glob.glob(os.path.join(a.slides_dir, "*.slide")))
    if not deck_files:
        sys.exit(f"no deck slides under {a.slides_dir}")
    rows, used = [], {}
    for f in deck_files:
        s = open(f, encoding="utf-8").read()
        page = int(os.path.basename(f)[:2])
        marks = MARK.findall(s)
        row = {"page": page, "issues": []}
        if len(marks) != 1:
            row["issues"].append({"rule": "source-marker", "severity": "error",
                                  "detail": f"expected exactly 1 template-source marker, found {len(marks)}"})
            rows.append(row); continue
        src = marks[0]
        row["source"] = src
        used[src] = used.get(src, 0) + 1
        if src not in tpl:
            row["issues"].append({"rule": "source-marker", "severity": "error", "detail": f"marker names unknown template page {src}"})
            rows.append(row); continue
        t = tpl[src]
        tp, dp = pics(t), pics(s)
        d_ar = sorted(x[1] for x in dp)
        t_ar = sorted(x[1] for x in tp)
        same_as_template = len(tp) == len(dp) and not any(
            x is None or y is None or abs(x - y) > 0.02 for x, y in zip(t_ar, d_ar))
        # Pictures are judged against the variant the page was built from, if there is one;
        # the shell is always judged against the template page itself.
        variant = None if same_as_template else match_variant(s, src, variants)
        if variant:
            row["variant"] = variant
        elif len(tp) != len(dp):
            row["issues"].append({"rule": "picture-count", "severity": "error",
                                  "detail": f"template page has {len(tp)} pictures, deck page has {len(dp)} (no variant in {os.path.basename(vdir)} accounts for it)"})
        elif not same_as_template:
            row["issues"].append({"rule": "picture-ar", "severity": "error",
                                  "detail": f"picture aspect ratios differ: template {t_ar} vs deck {d_ar}"})
        if variant is None and dropped_labels(t, element_ids(s)) is None:
            row["issues"].append({"rule": "element-dropped", "severity": "error",
                                  "detail": "a template element other than a page-number label is missing"})
        missing = [i for i in nontext_shapes(t) if f'id="{i}"' not in s]
        if missing:
            row["issues"].append({"rule": "shell-missing", "severity": "error", "detail": f"shell shapes removed: {missing}"})
        row["pictures"] = len(dp)
        rows.append(row)
    first, last = rows[0].get("source"), rows[-1].get("source")
    deck_issues = []
    # The cover and closing page must come from the template's own first/last page.
    tpl_keys = sorted(tpl)
    if first != tpl_keys[0]:
        deck_issues.append({"rule": "cover-not-template", "severity": "error", "detail": f"deck page 1 comes from template {first}, expected {tpl_keys[0]}"})
    if last != tpl_keys[-1]:
        deck_issues.append({"rule": "closing-not-template", "severity": "error", "detail": f"last deck page comes from template {last}, expected {tpl_keys[-1]}"})
    out = {"deck": a.deck, "pages": len(rows), "template_pages": len(tpl), "template_pages_used": len(used),
           "deck_issues": deck_issues,
           "pages_with_errors": [r["page"] for r in rows if any(i["severity"] == "error" for i in r["issues"])],
           "ok": not deck_issues and not any(r["issues"] for r in rows),
           "detail": rows,
           "_note": "Structure only. Does not check text, tables, or appearance."}
    j = json.dumps(out, ensure_ascii=False, indent=1)
    if a.json:
        open(a.json, "w", encoding="utf-8").write(j)
    print(j)
    sys.exit(0 if out["ok"] else 1)


if __name__ == "__main__":
    main()
