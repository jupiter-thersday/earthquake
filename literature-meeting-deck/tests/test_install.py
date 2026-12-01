#!/usr/bin/env python3
"""install.py: the source front matter must round-trip through the open form byte for byte, the
WorkBuddy form must differ from the pre-0.6.0 deployed front matter only in the version line, and
host.json must carry the version. Each reverse case asserts its mutation really changed something.

usage: python3 tests/test_install.py       (exit 0 = PASS)
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "scripts"))
import install                                            # noqa: E402

FAILS = []


def check(label, ok, detail=""):
    print(("PASS  " if ok else "FAIL  ") + label + ("" if ok else "   " + detail))
    if not ok:
        FAILS.append(label)


lines, body = install.split_front(install.source_skill_text())
src = install.fm_dict(lines)
src_front = "\n".join(lines)

# 1. nested YAML sub-key is folded into the parent value, version readable
check("metadata block folded into one value", src.get("metadata", "") == '\n  version: "0.6.0"',
      repr(src.get("metadata")))
check("version_of reads the nested key", install.version_of(src) == "0.6.0", repr(install.version_of(src)))
check("no stray top-level 'version' key", "version" not in src and "  version" not in src, repr(sorted(src)))

# 2. round trip: open front matter == source front matter, byte for byte
open_front = install.open_front(src, "Bash Read Edit Write Glob Grep")
check("open_front round-trips the source front matter", open_front == src_front)
check("no trailing whitespace on any open front line",
      all(l == l.rstrip() for l in open_front.split("\n")))
check("body is kept whole after the fences",
      install.host_skill_text("codex").split("\n---\n", 1)[1] == body)

# reverse: a flat parser (the pre-fix bug) loses the nested version
def flat(lines_):
    return {l.split(":", 1)[0].strip(): l.split(":", 1)[1].strip() for l in lines_ if ":" in l}
bad = flat(lines)
check("reverse: flat parser cannot see the version (guards against regressing fm_dict)",
      bad != src and install.version_of(bad) == "", "bad parser unexpectedly equal to fixed one")

# 3. WorkBuddy front matter: the pre-0.6.0 deployed form, only the version line differs
WB_OLD = [
    "name: literature-meeting-deck",
    "display_name: 组会文献汇报",
    "display_name_en: Literature Meeting Deck",
    src["description"] and "description: " + src["description"],
    'description_zh: "在已有 PPT 模板上做组会文献汇报：流程（论文→读取→讲述构想→大纲→制作）各自交产物；用户给大纲时先独立构想再比对；强约束的是逻辑、图件、修改的做法，不是格式；带模板画像、面板裁切、读笔记自检、配图求解、大纲检查、逐页构建和六项成品检查。"',
    'description_en: "Build a group-meeting literature-report deck on a user-supplied PPT template. Fixed workflow (paper -> read -> telling plan -> outline -> build), each with a required artefact; when the user supplies an outline, the model reads and plans independently first, then compares and proposes; hard constraints on logic, figures and revision practice rather than on format; with template profiling, panel cropping, reading-notes checks, figure planning, outline checks, page-by-page building and six deck checks."',
    "category: office",
    "version: 0.5.1",
    "allowed-tools: Bash, Read, Edit, Write, Glob, Grep, ViewImage",
]
wb_new = install.workbuddy_front(src).split("\n")
wb_old = [l for l in WB_OLD if l]
diff_idx = [i for i, (a, b) in enumerate(zip(wb_old, wb_new)) if a != b]
check("workbuddy front matter: same number of lines", len(wb_old) == len(wb_new), f"{len(wb_old)} vs {len(wb_new)}")
check("workbuddy front matter: only the version line differs",
      diff_idx == [7] and wb_old[7] == "version: 0.5.1" and wb_new[7] == "version: 0.6.0", repr(diff_idx))
check("workbuddy front matter: version line is the injected one", wb_new[7] == "version: " + install.version_of(src))
check("workbuddy front matter: ViewImage whitelist kept", wb_new[-1] == "allowed-tools: Bash, Read, Edit, Write, Glob, Grep, ViewImage")

# 4. host.json carries the version (was "" before the fm_dict fix)
hj = install.host_json("claude")
check("host.json source_metadata is the version", hj["source_metadata"] == "0.6.0", repr(hj["source_metadata"]))

# 5. the deployed WorkBuddy copy (if present) is what the next deploy will reproduce, version aside
wb_live = os.path.expanduser("~/.workbuddy/skills/literature-meeting-deck/SKILL.md")
if os.path.isfile(wb_live):
    live_front = "\n".join(install.split_front(open(wb_live, encoding="utf-8").read())[0])
    live_lines = live_front.split("\n")
    same = [a == b for a, b in zip(live_lines, wb_new) if not a.startswith("version:")]
    check("deployed WorkBuddy front matter == new one except version",
          len(live_lines) == len(wb_new) and all(same),
          f"lines {len(live_lines)} vs {len(wb_new)}")

print()
print("RESULT:", "PASS" if not FAILS else "FAIL", "" if not FAILS else FAILS)
sys.exit(0 if not FAILS else 1)
