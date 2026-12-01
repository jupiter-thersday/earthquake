#!/usr/bin/env python3
"""Install this skill into an agent host's skills directory, with the front matter that host expects.

usage:
  python3 install.py --host workbuddy|claude|codex|gemini [--dest <dir>] [--dry-run] [--force]
  python3 install.py --list                 hosts known, where each one's skills directory is
  python3 install.py --check [--host H]     is the deployed copy in sync with this source? (exit 1 if not)

The SOURCE SKILL.md in this directory is host-neutral (open Agent Skills format: name + description
required, nothing only one vendor reads). Each host gets a copy whose front matter is rewritten for
it: WorkBuddy receives its private fields (display names, category, its own tool whitelist) injected
here, Claude Code / Codex / Gemini keep the open fields. The body is copied byte for byte.

What is NOT copied: _versions/ (pre-edit backups), tests/, .git*, __pycache__. A host.json is written
into the copy naming host, source version and time, so that --check can tell drift from a fresh install.

Add a host: one entry in HOSTS. `dir` may use ~ and $VAR; `front_matter` is a function (source text
as a dict of lines) -> host text, or None to keep the source as is.
"""
import argparse, json, os, re, shutil, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)          # the skill directory (SKILL.md lives here; this file is in scripts/)
NAME = "literature-meeting-deck"
COPY_ITEMS = ("SKILL.md", "README.md", "references", "scripts")     # what a host needs to run the skill
SKIP_DIRS = {"_versions", "tests", "__pycache__", ".git"}


# ---------------------------------------------------------------------------------------
# Front matter helpers. Deliberately no PyYAML: a fresh agent environment may not have it, and
# all we do is reorder / add flat key: value lines.
# ---------------------------------------------------------------------------------------
def split_front(text):
    """(front matter lines without the --- fences, body text) of a SKILL.md."""
    if not text.startswith("---\n"):
        return [], text
    end = text.find("\n---\n", 4)
    if end < 0:
        return [], text
    return text[4:end].split("\n"), text[end + 5:]


def fm_dict(lines):
    """{key: raw value} of the front matter. A line indented deeper than its predecessor is a YAML
    sub-key and is folded into the parent's value with its newline kept ('metadata:\\n  version: "1"'),
    so the block round-trips verbatim and version_of can read the nested key. Top level only."""
    d = {}
    last = None
    for l in lines:
        if l[:1] in (" ", "\t") and last is not None:
            d[last] += "\n" + l
            continue
        if ":" in l:
            k, v = l.split(":", 1)
            last = k.strip()
            d[last] = v.strip()
    return d


def quoted(s):
    """A YAML double-quoted scalar. The descriptions contain colons and commas, so quote them."""
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def version_of(src):
    """The version nested under 'metadata:' (YAML sub-key, so it arrives as a multi-line value)."""
    m = re.search(r'version:\s*"?([0-9.]+)"?', src.get("metadata", ""))
    return m.group(1) if m else ""


def workbuddy_front(src):
    """WorkBuddy reads its own fields: display names in two languages, a category, a version at the
    top level, and a comma-separated tool whitelist that may name WorkBuddy-only tools. This is the
    exact front matter the skill shipped with before the source went host-neutral."""
    version = version_of(src)
    out = [
        f"name: {NAME}",
        "display_name: 组会文献汇报",
        "display_name_en: Literature Meeting Deck",
        f"description: {src['description']}",
        'description_zh: "在已有 PPT 模板上做组会文献汇报：流程（论文→读取→讲述构想→大纲→制作）各自交产物；用户给大纲时先独立构想再比对；强约束的是逻辑、图件、修改的做法，不是格式；带模板画像、面板裁切、读笔记自检、配图求解、大纲检查、逐页构建和六项成品检查。"',
        'description_en: "Build a group-meeting literature-report deck on a user-supplied PPT template. Fixed workflow (paper -> read -> telling plan -> outline -> build), each with a required artefact; when the user supplies an outline, the model reads and plans independently first, then compares and proposes; hard constraints on logic, figures and revision practice rather than on format; with template profiling, panel cropping, reading-notes checks, figure planning, outline checks, page-by-page building and six deck checks."',
        "category: office",
        f"version: {version}",
        "allowed-tools: Bash, Read, Edit, Write, Glob, Grep, ViewImage",
    ]
    return "\n".join(out)


def open_front(src, allowed_tools=None):
    """The open Agent Skills front matter: name, description, optional license/compatibility/
    metadata, and allowed-tools as a SPACE-separated string (the spec's form)."""
    out = [f"name: {NAME}", f"description: {src['description']}"]
    for k in ("license", "compatibility", "metadata"):
        if src.get(k):
            sep = "" if src[k].startswith("\n") else " "     # multi-line block: no trailing blank
            out.append(f"{k}:{sep}{src[k]}")
    if allowed_tools:
        out.append(f"allowed-tools: {allowed_tools}")
    return "\n".join(out)


# ---------------------------------------------------------------------------------------
# Hosts
# ---------------------------------------------------------------------------------------
def home():
    return os.path.expanduser("~")


HOSTS = {
    "workbuddy": {
        "dir": os.path.join(home(), ".workbuddy", "skills", NAME),
        "invoke": "触发词（组会文献汇报、文献汇报PPT、journal club…）或 /literature-meeting-deck",
        "verified": "2026-12-01 本机",
        "front_matter": workbuddy_front,
    },
    "claude": {
        "dir": os.path.join(home(), ".claude", "skills", NAME),
        "invoke": "/literature-meeting-deck，或描述匹配",
        "verified": "2026-12-01 本机：加载（调试日志）、脚本运行、M5 回归、M6 重建一页；调起未实测",
        "front_matter": lambda s: open_front(s, "Bash Read Edit Write Glob Grep"),
    },
    "codex": {
        "dir": os.path.join(home(), ".agents", "skills", NAME),
        "invoke": "$literature-meeting-deck，或描述匹配",
        "verified": "未验证（目录来自公开文档）",
        "front_matter": lambda s: open_front(s),
    },
    "gemini": {
        "dir": os.path.join(home(), ".gemini", "skills", NAME),
        "invoke": "/literature-meeting-deck，首次加载需确认",
        "verified": "未验证",
        "front_matter": lambda s: open_front(s),
    },
}


# ---------------------------------------------------------------------------------------
# Copy + rewrite
# ---------------------------------------------------------------------------------------
def source_skill_text():
    return open(os.path.join(ROOT, "SKILL.md"), encoding="utf-8").read()


def host_skill_text(host):
    lines, body = split_front(source_skill_text())
    if not lines:
        sys.exit("SOURCE SKILL.md has no front matter; nothing to install")
    src = fm_dict(lines)
    front = HOSTS[host]["front_matter"](src)
    return f"---\n{front}\n---\n{body}"


def copy_tree(dst, dry=False):
    """Copy COPY_ITEMS into dst. Returns list of relative paths copied. engines/ is a sub-dir of
    scripts and IS copied (SKIP_DIRS only names top-level entries of HERE)."""
    copied = []
    for item in COPY_ITEMS:
        s = os.path.join(ROOT, item)
        if not os.path.exists(s):
            continue
        d = os.path.join(dst, item)
        if os.path.isdir(s):
            for root, dirs, files in os.walk(s):
                dirs[:] = [x for x in dirs if x not in SKIP_DIRS]
                rel = os.path.relpath(root, ROOT)
                if not dry:
                    os.makedirs(os.path.join(dst, rel), exist_ok=True)
                for f in files:
                    if f.endswith((".pyc",)):
                        continue
                    copied.append(os.path.join(rel, f).replace(os.sep, "/"))
                    if not dry:
                        shutil.copy2(os.path.join(root, f), os.path.join(dst, rel, f))
        else:
            copied.append(item)
            if not dry:
                shutil.copy2(s, d)
    return sorted(copied)


def host_json(host):
    lines, _ = split_front(source_skill_text())
    return {"host": host, "skill": NAME, "source": ROOT, "source_metadata": version_of(fm_dict(lines)),
            "installed": time.strftime("%Y-%m-%d %H:%M:%S")}


def deploy(host, dest=None, dry=False, force=False):
    dst = dest or HOSTS[host]["dir"]
    dst = os.path.abspath(os.path.expanduser(dst))
    skill_text = host_skill_text(host)
    if dry:
        print(f"would install to: {dst}")
        print("front matter would be:")
        print(skill_text.split("\n---\n")[0])
        files = copy_tree(dst, dry=True)
        print(f"files: {len(files)}")
        return 0
    if os.path.isdir(dst) and os.listdir(dst) and not force:
        # A non-empty target: refresh in place (that is the normal case: redeploy after an edit).
        # --force only matters for removing stale files, which we never do silently anyway.
        pass
    os.makedirs(dst, exist_ok=True)
    files = copy_tree(dst)
    open(os.path.join(dst, "SKILL.md"), "w", encoding="utf-8", newline="\n").write(skill_text)
    open(os.path.join(dst, "host.json"), "w", encoding="utf-8", newline="\n").write(json.dumps(host_json(host), ensure_ascii=False, indent=2) + "\n")
    print(f"installed: {len(files)} files + SKILL.md (front matter for {host}) + host.json -> {dst}")
    print(f"invoke: {HOSTS[host]['invoke']}")
    return 0


def check(host=None, dest=None):
    """Deployed copy vs source: SKILL.md body, every copied file byte for byte. Front matter is
    expected to DIFFER (it is rewritten per host) and is compared after stripping."""
    bad = 0
    hosts = [host] if host else list(HOSTS)
    for h in hosts:
        dst = os.path.abspath(os.path.expanduser(dest or HOSTS[h]["dir"]))
        if not os.path.isdir(dst):
            print(f"{h:10s} NOT INSTALLED  ({dst})")
            # Asking about one host and finding nothing is a failure; sweeping all hosts, it is not.
            if host or dest:
                bad += 1
            continue
        want = copy_tree(dst, dry=True)
        # SKILL.md is compared as text after the host rewrite (below), never byte for byte: the
        # deployed front matter is rewritten on purpose, so a byte compare would always "differ".
        files = [f for f in want if f != "SKILL.md"]
        missing = [f for f in files if not os.path.isfile(os.path.join(dst, f))]
        differ = [f for f in files if os.path.isfile(os.path.join(dst, f)) and open(os.path.join(dst, f), "rb").read() != open(os.path.join(ROOT, f), "rb").read()]
        want_text = host_skill_text(h)
        have_text = open(os.path.join(dst, "SKILL.md"), encoding="utf-8").read() if os.path.isfile(os.path.join(dst, "SKILL.md")) else ""
        if missing or differ or have_text != want_text:
            print(f"{h:10s} OUT OF SYNC  missing={missing[:5]} differ={differ[:5]} skill_md={'differs' if have_text != want_text else 'ok'}")
            bad += 1
        else:
            print(f"{h:10s} in sync  ({len(want)} files)  {dst}")
    return 1 if bad else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", choices=sorted(HOSTS))
    ap.add_argument("--dest", help="install directory (default: the host's own skills dir)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force", action="store_true", help="unused placeholder for stale-file removal; kept so old invocations do not break")
    ap.add_argument("--list", action="store_true", help="list known hosts and their skills directories")
    ap.add_argument("--check", action="store_true", help="compare deployed copies with this source; exit 1 if out of sync")
    a = ap.parse_args()
    if a.list:
        for h, spec in HOSTS.items():
            print(f"{h:10s} {os.path.expanduser(spec['dir'])}   invoke: {spec['invoke']}   [{spec['verified']}]")
        return 0
    if a.check:
        return check(a.host, a.dest)
    if not a.host:
        ap.error("--host is required (or --list / --check)")
    return deploy(a.host, a.dest, a.dry_run, a.force)


if __name__ == "__main__":
    sys.exit(main())
