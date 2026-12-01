"""Default deck engine: the slidep CLI (npm package @tencent/slidep, bundled with WorkBuddy).

Every command string here is the one build_pages.py used to build itself, character for character,
so a build made through the facade is the same build as before. Do not "improve" a string without
re-running the equivalence test (tests/test_deck_engine.py)."""

import json, subprocess, sys, time


def slidep_run(cmd, retries=3):
    """Run a slidep command string and return (last JSON object on stdout, returncode).

    The slidep service occasionally answers `presentation is not open` (HTTP 500) on a request
    that succeeds when repeated. That is transient, so retry it few times with a short pause.
    Any other failure is returned at once.

    (Moved here verbatim from build_pages.py; its behaviour is part of the build's contract.)"""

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


class Backend:
    """The slidep backend. Works from any agent as long as `slidep` is on PATH."""

    def __init__(self, name):
        self.name = name
        self.tool = "slidep"

    def info(self):
        p = subprocess.run(f"{self.tool} --version", shell=True, capture_output=True, text=True, encoding="utf-8", errors="replace")
        ver = (p.stdout or p.stderr or "").strip().splitlines()
        return {"engine": self.name, "tool": self.tool, "runs": p.returncode == 0,
                "version": ver[0] if ver else None,
                "hint": None if p.returncode == 0 else
                f"`{self.tool}` is not on PATH; install @tencent/slidep, or pick another engine with $DECK_ENGINE"}, 0

    def create(self, deck, width, height):
        return slidep_run(f'slidep create "{deck}" --width {int(width)} --height {int(height)}')

    def convert(self, template_pptx, run_dir):
        return slidep_run(f'slidep template-reuse convert "{template_pptx}" "{run_dir}"')

    def set_text(self, page_slide, tdir, edits_file, dry_run=False):
        # The two orders are the originals, kept apart on purpose: the dry-run named --project-dir
        # first, the real write named --edits-file first. Same meaning to slidep, but "character for
        # character" is a promise the equivalence test holds this file to.
        if dry_run:
            return slidep_run(f'slidep template-reuse set-text "{page_slide}" --dry-run --project-dir "{tdir}" --edits-file "{edits_file}"')
        return slidep_run(f'slidep template-reuse set-text "{page_slide}" --edits-file "{edits_file}" --project-dir "{tdir}"')

    def upsert(self, deck, dsl_file, tdir, idx=None, theme=None):
        th = f' --theme "{theme}"' if theme else ""
        if idx is None:
            return slidep_run(f'slidep upsert-dsl "{deck}" --dsl-file "{dsl_file}" --project-dir "{tdir}"{th} --strict-resources')
        return slidep_run(f'slidep upsert-dsl "{deck}" --dsl-file "{dsl_file}" --page-index {idx} --project-dir "{tdir}"{th} --strict-resources')

    def shots(self, deck, out_dir, pages=None, long_edge=1280, concurrency=None):
        page_clause = f" --pages {pages}" if pages is not None else ""
        conc = f" --concurrency {concurrency}" if concurrency is not None else ""
        return slidep_run(f'slidep template-reuse shots "{deck}" "{out_dir}"{page_clause}{conc} --long-edge {long_edge}')

    def inspect(self, deck, out_md):
        return slidep_run(f'slidep inspect "{deck}" --out "{out_md}"')

    def lint(self, deck, dsl_file, tdir, idx):
        return slidep_run(f'slidep lint "{deck}" --dsl-file "{dsl_file}" --page-index {idx} --project-dir "{tdir}"')
