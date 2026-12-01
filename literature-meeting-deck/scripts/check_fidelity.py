#!/usr/bin/env python3
"""Check that every number in the deck can be traced to the source material.

usage: python3 check_fidelity.py <deck.md> <material.txt> [--json out.json] [--allow "a, b, c"]

<deck.md>     full-text readback of the deck, produced by `python3 deck_engine.py inspect <deck.pptx> --out deck.md`
<material.txt> plain text of the source (paper, report, data). Concatenate several sources if needed.

Direction matters. Checking "numbers from the source appear in the deck" (forward) cannot catch
fabrication; a number that was invented is simply not in the source. So this script checks the
REVERSE direction: every number that appears on a slide must exist in the material.

What counts as a number token:
  integers and decimals, including a leading ≈ ~ > < ≥ ≤ and a trailing % ; ranges joined by – or -
  year-like tokens (1976–2024, 2026) ; magnitudes (Mw9.3, M 9) ; subscripts are ignored.

Known limits (reported, not hidden):
  - A number that exists anywhere in the material passes, even if it is used with a different
    meaning on the slide. This checks existence, not correctness of the claim.
  - Page numbers, list numbering and dates added by the presenter are not source facts. Pass them
    with --allow, or they will be listed as "untraced" for a human to confirm.
  - Rounding is not tolerated: 0.65 does not match 0.6500 unless --tolerance is used.
"""
import argparse, json, re, sys

TOKEN = re.compile(r"(?<![\w.\-])(?:[≈~<>≤≥]\s*)?\d+(?:\.\d+)?(?:[–\-]\d+(?:\.\d+)?)?(?:\s*%|°)?")


def norm(t):
    return re.sub(r"\s+", "", t).replace("–", "-").replace("−", "-")


def tokens(text):
    # A range must not span a line break, otherwise "≈0.65\n\n3. item" becomes "≈0.65-3".
    return [norm(t) for t in TOKEN.findall(text)]


def loose(t):
    """Strip approximation/inequality modifiers so that '≈0.65' can match a source that says
    'about 0.65', and '>30' can match 'greater than 30'. Tokens matched only after this
    relaxation are reported separately, because the presenter re-worded the source."""
    return re.sub(r"^[≈~<>≤≥]+", "", t)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("deck_md")
    ap.add_argument("material")
    ap.add_argument("--allow", default="", help="comma-separated exact tokens to skip (page numbers, dates)")
    ap.add_argument("--skip-page-numbers", action="store_true",
                    help="ignore 'N/M' page-number patterns and standalone integers that equal a slide index")
    ap.add_argument("--json")
    a = ap.parse_args()
    deck = open(a.deck_md, encoding="utf-8").read()
    mat = norm(open(a.material, encoding="utf-8").read())
    mat_loose = re.sub(r"[≈~<>≤≥]", "", mat)
    # The source says "1976 to 2024" or "between 1997 and 2024"; a slide says "1976–2024".
    # Same values, different connective. Only a connective sitting directly between two numbers
    # counts; "8°, 18°, and 10°" has a comma before "and" and is a list, not a range, so it is left alone.
    # Both sides are mapped to a marker that cannot occur in real text, so "1997–2024" == "1997至2024".
    mat_loose = re.sub(r"(?<=[0-9°%])(?:to|and)(?=[0-9≈~<>])", "至", mat_loose)
    allow = {norm(x.strip()) for x in a.allow.split(",") if x.strip()}
    # `slidep inspect` heading format changed between versions:
    #   old: "## 第 3 页"          new: "## 第 3 页：一、研究背景和意义"
    # Accept both (page number, then end-of-line or a full-width colon). Normalise line endings first.
    deck = deck.replace("\r\n", "\n").replace("\r", "\n")
    pages = re.split(r"\n## 第 (\d+) 页[：:]?[^\n]*\n", deck)[1:]
    if len(pages) < 2:
        # Zero pages parsed must never look like "every number traced".
        sys.exit("readback has no '## 第 N 页' sections: not a deck-engine readback (deck_engine.py inspect), or headings are formatted differently")
    pairs = list(zip(pages[0::2], pages[1::2]))
    if not pairs:
        sys.exit("readback page headings found but no page bodies: cannot check anything")
    untraced, reworded, total = [], [], 0
    for pno, body in pairs:
        # Drop readback coordinate headers for every element kind (c = text, t = table, ...):
        # "**c4**（左上 136,45；右下 1096,113）" carries numbers that are not slide content.
        body = re.sub(r"\*\*[a-z]\d+\*\*（[^）]*）", "", body)
        body = re.sub(r"\b\d+/\d+\b", "", body) if a.skip_page_numbers else body
        # Dates like 2026-11-25 are one token; otherwise the range rule splits them into "2026-11".
        body = re.sub(r"\b(\d{4})-(\d{2})-(\d{2})\b", r"\1年\2月\3日", body)
        for t in tokens(body):
            if not t or not re.search(r"\d", t):
                continue
            total += 1
            if t in allow:
                continue
            if a.skip_page_numbers and re.fullmatch(r"\d{1,2}", t) and int(t) == int(pno):
                continue
            if t in mat:
                continue                                   # exact: the source prints it this way
            lt = loose(t)
            if lt and lt != t and lt in mat_loose:
                reworded.append({"page": int(pno), "token": t, "matched_as": lt})
                continue                                   # value is in source; presenter added ≈ < >
            if "-" in t and t.replace("-", "至") in mat_loose:
                reworded.append({"page": int(pno), "token": t, "matched_as": t})
                continue
            ctx_m = re.search(r".{0,16}" + re.escape(t.replace("-", r"\s*[–\-]\s*")) + r".{0,6}", body)
            ctx = ctx_m.group(0).replace("\n", " ") if ctx_m else t
            untraced.append({"page": int(pno), "token": t, "context": ctx})
    out = {"deck": a.deck_md, "material": a.material, "pages": len(pairs),
           "numeric_tokens_checked": total, "untraced_count": len(untraced),
           "untraced_pages": sorted({u["page"] for u in untraced}), "untraced": untraced,
           "reworded_count": len(reworded), "reworded_pages": sorted({u["page"] for u in reworded}),
           "reworded": reworded,
           "ok": not untraced,
           "_note": "Existence check only. 'ok' means every number on the slides appears somewhere in the material; it does not verify that each number is used with the right meaning. 'reworded' lists numbers that match only after stripping ≈/</> modifiers: the value is in the source, but the presenter's wording differs from the source's."}
    j = json.dumps(out, ensure_ascii=False, indent=1)
    if a.json:
        open(a.json, "w", encoding="utf-8").write(j)
    print(j)
    sys.exit(0 if out["ok"] else 1)


if __name__ == "__main__":
    main()
