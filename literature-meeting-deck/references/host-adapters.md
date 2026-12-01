# 宿主适配表：这个技能需要什么能力，各家 agent 用什么提供

> 技能的流程、规范、检查脚本与宿主无关；**与宿主有关的只有这张表上的东西**。把技能搬到新 agent 时，正文里的能力名不用动，按这张表找到对应的工具和目录即可。没查证过的标「未验证」，第一次用要先按「迁移验证」一节过一遍。

## 一、技能需要的六项能力

正文（`SKILL.md` 与 `references/`）只提能力名，不提任何一家的工具名。六项能力如下，每项写明「拿不到时怎么办」——这是迁移时的边界，不是可选项：

| 能力 | 用在哪 | 拿不到时 |
|---|---|---|
| **跑 shell 命令** | 跑 `scripts/` 下的全部脚本（`python3 …`、`bash run_checks.sh …`） | 技能的检查与构建全部不可用；只能按文档人工做流程，结论一律标「未经检查」 |
| **读写文件** | 写 `paper_notes.md` / `STORY.md` 等产物；改页面 DSL、edits | 无替代 |
| **查文件、搜文本** | 找模板页、在论文全文里核对原句 | 可用 shell 的 `find` / `grep` 代替 |
| **看图** | 开工第一步探测视觉能力；验收时逐页看截图 | 走 `references/no-vision.md`：数值验收 + 人工交接，**不许声称排版合格** |
| **deck 引擎** | 转换模板、写页、截图、lint、全文回读（整个 Ⅳ 段） | 见下节；引擎可换，`$DECK_ENGINE` 选 |
| **PDF 转文本与图片** | Ⅰ 段把论文转成可检索文本和分面板图 | 技能内没有这一步；用任一 PDF 工具转出 `content.md` + `figs/` 即可，产物格式对了就能进 Ⅱ |

「deck 引擎」是唯一有代码适配层的能力：`scripts/deck_engine.py` 按能力名分发，实现在 `scripts/engines/<名字>.py`。其他脚本（14 个）只读写文件，不认宿主。

## 二、各家 agent 的适配表

### 工具名对照

| 能力 | WorkBuddy | Claude Code | Codex CLI | Gemini CLI |
|---|---|---|---|---|
| 跑 shell 命令 | `Bash`（Windows 上另有 `PowerShell`） | `Bash` | shell 工具 | `run_shell_command` |
| 读写文件 | `Read` / `Edit` / `Write` | `Read` / `Edit` / `Write` | 内置文件工具 | `read_file` / `write_file` |
| 查文件、搜文本 | `Glob` / `Grep` | `Glob` / `Grep` | 内置搜索 | `glob` / `search_file_content` |
| 看图 | `ViewImage` | `Read`（图片路径直接读） | 未验证 | 未验证 |
| deck 引擎 | `slidep`（随 WorkBuddy 附带，已在 PATH） | `slidep`（npm 包 `@tencent/slidep`，需自装） | 同左 | 同左 |
| PDF 转文本与图片 | `workbuddy-pdf` | 任一 PDF 工具（如 `pdftotext` + `pdftoppm`） | 同左 | 同左 |

Claude Code 的工具名来自本机 `claude --help` 与已装技能的 `allowed-tools` 写法；Codex / Gemini 的工具名来自公开资料，**未在本机验证**。

### 技能目录与 front matter

技能格式遵循开放的 Agent Skills 规范（`SKILL.md` + YAML front matter，`name` 与 `description` 必填）。各家的目录约定：

| agent | 个人技能目录 | 调用方式 | 备注 |
|---|---|---|---|
| WorkBuddy | `~/.workbuddy/skills/<name>/SKILL.md` | 触发词或 `/name` | 私有字段：`display_name`、`description_zh/en`、`category`、`allowed-tools`（逗号分隔，可含 `ViewImage`） |
| Claude Code | `~/.claude/skills/<name>/SKILL.md` | `/name` 或描述匹配 | `allowed-tools` 可带参数模式，如 `Bash(python3 *)`；多余的自定义字段被忽略 |
| Codex CLI | `~/.agents/skills/<name>/SKILL.md` | `$name` 或描述匹配 | 可选 `agents/openai.yaml` 只管展示（名称、简介、开场提示），不含逻辑 |
| Gemini CLI | `~/.gemini/skills/<name>/SKILL.md`（未验证） | `/name`，首次加载要用户确认 | 未验证 |

**仓库里的 `SKILL.md` 是宿主中立的**：front matter 只含开放规范的字段，`allowed-tools` 用空格分隔的能力级写法。装到 WorkBuddy 时，`install.py` 会把它的私有字段（显示名、中英描述、分类、工具白名单）**注入到部署副本**，所以 WorkBuddy 上的行为与从前完全一样，而源文件对别的宿主没有噪音。

## 三、安装：`scripts/install.py`

```bash
python3 scripts/install.py --host workbuddy     # 装到 ~/.workbuddy/skills/literature-meeting-deck/
python3 scripts/install.py --host claude         # 装到 ~/.claude/skills/literature-meeting-deck/
python3 scripts/install.py --host codex          # 装到 ~/.agents/skills/literature-meeting-deck/
python3 scripts/install.py --host gemini         # 装到 ~/.gemini/skills/（未验证）
python3 scripts/install.py --list                # 认识哪些宿主、各自目录在哪
python3 scripts/install.py --host claude --dry-run
python3 scripts/install.py --host claude --check   # 只比对部署副本与源，不写；退出码非 0 = 有漂移
```

它做四件事：按宿主算出目录；复制技能文件（不含 `_versions/`、`tests/`、`.git*`）；按宿主改写 front matter（WorkBuddy 注入私有字段，其他宿主只留开放字段）；写一行 `host.json` 记「装到哪个宿主、哪一版、什么时候」，供 `--check` 查漂移。`--check` 只比对，不写。

从仓库的子目录装（本技能是 `earthquake` 仓库的 `literature-meeting-deck/`），在子目录里跑上面的命令即可。旧脚本 `sync-skill.sh` 现在只是 `install.py --host workbuddy` 的薄包装（`--check` 同理），保留是为了不打断已有习惯。**不要再用整目录拷贝的方式部署**：源 `SKILL.md` 是宿主中立的，直接覆盖会把 WorkBuddy 的私有字段抹掉；整目录 `diff` 也永远报漂移。`sync-skill.sh --reverse` 只拷 `README.md`、`references/`、`scripts/`，**不拷 `SKILL.md`**（部署版带着私有字段，源必须保持开放格式）——在部署版上改了 SKILL.md 的正文，要手工把 `---` 以下的正文搬回源。

## 四、deck 引擎

```bash
python3 scripts/deck_engine.py info              # 当前引擎是什么、能不能跑
DECK_ENGINE=<名字> python3 scripts/deck_engine.py info
```

默认引擎 `slidep`（`scripts/engines/slidep.py`）。它是 npm 包 `@tencent/slidep` 的命令行，**不依赖 WorkBuddy 本身**——WorkBuddy 只是把它放进了 PATH。在别的 agent 上用同一个引擎：`npm i -g @tencent/slidep`（或任何把 `slidep` 放上 PATH 的方式），然后 `deck_engine.py info` 报 `"runs": true` 即可。

换一个引擎（比如某个 agent 自带的 PPT 工具，或 python-pptx 的直接实现）只需新建 `scripts/engines/<名字>.py`，实现八个方法：`info / create / convert / set_text / upsert / shots / inspect / lint`，每个返回 `(结果 dict, 退出码)`，结果至少含 `ok`。`deck_engine.py` 在加载时检查方法齐全，缺一个就拒绝加载并报出缺哪些。**新引擎要先过 `tests/test_deck_engine.py` 同款的命令等价与「不能静默放行」两条，再上真实 deck。**

`slidep` 引擎的已知坑（按路径缓存 deck、`presentation is not open` 重试、Windows 路径）都在 `references/toolchain.md`，换引擎后那些坑要重新确认。

## 五、迁移验证清单

搬到新 agent 后按顺序过一遍，结果写进 `run-log.md`。任何一项不过，技能只能用到该项之前的段：

| # | 验证 | 通过标准 | 不过时 |
|---|---|---|---|
| M1 | 技能被加载 | agent 的技能列表里有 `literature-meeting-deck`，能按 `/literature-meeting-deck` 或触发词调起 | 检查目录与 `name` 是否与文件夹同名 |

M1 分两层，要分别记：**加载**（技能进了列表）与**调起**（模型按触发词选中它并按流程做）。加载可以不花模型调用就查到——Claude Code 用 `claude -p ... --debug-file <log>`，日志里 `Loaded N unique skills (... user: N ...)` 的 N 含本技能、且没有 parse/invalid 类报错即为加载；调起要真实对话一次，没做就写「调起未实测」，不要把加载当成调起。
| M2 | 跑脚本 | `python3 scripts/check_notes.py -h` 与 `bash scripts/run_checks.sh`（无参）都有输出、不报「找不到」 | 能力「跑 shell 命令」缺失或 Python 不在 PATH |
| M3 | 看图 | 按 `SKILL.md` 第四节探测视觉能力，结果写进日志 | 走 `no-vision.md` |
| M4 | 引擎 | `python3 scripts/deck_engine.py info` 报 `"runs": true` | Ⅰ–Ⅲ 段可用，Ⅳ 段（构建）不可用 |
| M5 | 真实材料回归 | 对一份**已经交付过**的 run 跑 `run_checks.sh`，六项结果与原记录逐项相同 | 哪一项不同就查哪一项的依赖（通常是回读格式或路径） |
| M6 | 构建一页 | 用 `build_pages.py --only N` 在 deck 副本上重建已交付的一页，截图与原截图目视一致 | 引擎的写页或截图行为不同，不能用于构建 |

## 六、迁移时不要做的事

- **不要把工具名写回正文。** 发现某段流程在某宿主上做不到，改的是这张表（或加引擎），不是把 `ViewImage`、`slidep` 之类的词写回 `SKILL.md`。
- **不要为迁就宿主改流程和规范。** 五段顺序、三类规范、六项检查与宿主无关；宿主做不到就如实标「未验证」，不要跳过。
- **不要在源 `SKILL.md` 里写宿主私有字段。** 私有字段由 `install.py` 注入部署副本，源文件保持开放规范。
