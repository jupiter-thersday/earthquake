# 组会文献汇报（literature-meeting-deck）

一个 WorkBuddy 技能：**在用户给定的 PPT 模板上**做组会文献汇报。模板决定长什么样，文献决定讲什么、按什么顺序讲。

它不替代内置 PPT 技能的生成能力，而是在它之上加三层东西：**流程、做法规范、可执行的检查**。生成与写入仍走 `slidep template-reuse`。

## 为什么要有它

一份真实稿子的三次交稿：第一版数值检查全过，但正文页平均只有 94 字、12 页标题是「结果二」这种纯标签；第二版每页主张都有依据，但章节照论文节序排；第三版往论文顺序里插了 9 页小结，评语仍是「平铺直叙，完全是按照原文的逻辑下来的」。

回头看，问题不在任何一页的排版，而在**流程被跳过**：没有「读取」这一步的产物，大纲就是边挑版式边写的，于是版式决定了内容，而不是内容决定了版式。这个技能把流程固定下来，让每一段都必须交出产物。

## 五段流程

```
Ⅰ 论文  →  Ⅱ 读取论文文档  →  Ⅱb 讲述构想  →  Ⅲ PPT 大纲  →  Ⅳ PPT 制作
```

| 段 | 产物 | 完成条件 |
|---|---|---|
| **Ⅰ 论文** | `paper/content.md`、`paper/figs/` | 全文可检索；每张原图有整图和分面板 |
| **Ⅱ 读取论文文档** | `paper_notes.md`（每条主张 → 原句依据 → 图件） | `check_notes.py` 输出 `RESULT: PASS` |
| **Ⅱb 讲述构想** | `TALKING_PLAN.md`（答案 / 听众带走的事 / 讲述顺序 / 论文各节去哪了） | 六条自我审核逐条过；讲述顺序与论文节序真的不同 |
| **Ⅲ PPT 大纲** | `STORY.md` + `need.json` | `check_outline.py` 通过；对照构想回读顺序；以听众身份逐页追问 |
| **Ⅳ PPT 制作** | `deck.pptx`、`checks/`、`run-log.md` | `run_checks.sh` 六项全跑且 PASS；视觉验收；逻辑验收 |

**每一段的产物是下一段的输入。** 顺序不能反，每段必须交出产物。详细做法见 [`SKILL.md`](SKILL.md) 和 [`references/`](references/)。

## 强约束的是做法，不是格式

三类做法有检查或明确的判断方式：

- **逻辑**：大纲从讲述构想长出来（不从论文节序）；每页一条主张、每条主张有依据；不把推论写成作者的结论；作者的局限原样呈现；页与页之间不断链。
- **图件**：一张原图只用一种用法；同一面板不跨页重复；图支撑主张；面板裁切不切坏。
- **修改**：改前备份、改后全查、不靠删大纲的字过检查。

**目录样式、标题措辞、版式选择、每页字数等格式不定死**，由文献和模板决定。冲突时只有一条原则：**结构、图、字三者冲突，被削的不能是字。**

## 目录结构

```
literature-meeting-deck/
├── SKILL.md            技能入口：适用边界、五段流程、三类规范、输出状态、已知限制
├── README.md           本文件
├── sync-skill.sh       仓库 → ~/.workbuddy/skills/ 的部署副本（见下「在仓库里的位置」）
├── .gitignore
├── .gitattributes      全仓库 LF（`run_checks.sh` 带 CRLF 在 macOS/Linux 上无法执行）
├── references/         各段的详细做法
│   ├── workflow.md           各段怎么做、怎么交接、改稿的触发
│   ├── reading.md            怎么读论文、笔记怎么记
│   ├── telling.md            Ⅱb 讲述构想：四个问题、TALKING_PLAN.md 的格式、有输入大纲时怎么比对
│   ├── outline.md            Ⅲ 大纲：每页写什么、先内容后版式、落页后对照构想回读、听众视角追问
│   ├── layout.md             怎么读模板画像、选来源页、处理图；汇报人自绘示意图
│   ├── toolchain.md          slidep 各命令的坑与正确用法、派生变体页
│   ├── outputs.md            各步的完成条件与交付物
│   ├── no-vision.md          不能看图时怎么工作
│   └── capability-and-vision-tests.md   能做/不能做什么；换模型后要测什么
└── scripts/            可执行的检查与构建工具（零模板常量、零案例路径）
    ├── check_notes.py         Ⅱ：笔记自检（原句逐字、数值在原句里、类型、局限、图件登记）
    ├── check_outline.py       Ⅲ：大纲逻辑检查（主张、依据、图件一致、承接、局限）
    ├── profile_template.py    模板画像 → profile.json
    ├── plan_figures.py        配图求解（穷举来源页与槽位，全局检查图件用法）
    ├── crop_panels.py         原图面板边框检测、裁切、边缘检查
    ├── build_pages.py         Ⅳ：逐页构建（复制来源页 → 换图 → set-text → 真实渲染量测 → lint）
    ├── make_variant.py        派生变体页（需用户同意）
    ├── measure_shot.py        截图像素量测
    ├── readback_order.py      逐页回读页序（每页标题 = 大纲对应页、页码 = 页号）
    ├── reverse_test_outline.py  用坏输入验证大纲检查器没退化（锚点绑定当前大纲）
    ├── check_structure.py     六项之一：每页能溯源到模板页（变体：图片按变体判，外壳按模板原页判）
    ├── check_layout.py        六项之一：图槽 padding、面积、变形
    ├── check_fidelity.py      六项之一：页面上的数字反向查论文
    ├── check_content.py       六项之一：落地字数对大纲、标题是否纯标签
    ├── check_figures.py       六项之一：原图用法全局一致（整图/局部、面板重复）
    └── run_checks.sh          六项成品检查一次跑完 + 状态
```

## 在仓库里的位置，以及怎么同步到 WorkBuddy

本技能是 [`earthquake`](https://github.com/jupiter-thersday/earthquake) 仓库里的一个**子项目**（`literature-meeting-deck/`），仓库里以后可以并列放别的项目。仓库根目录只有这个子目录和一个占位的 `.gitkeep`。

WorkBuddy 加载技能的规则是：`~/.workbuddy/skills/<名字>/SKILL.md`，**`SKILL.md` 必须在目录顶层**。所以部署到 WorkBuddy 的那份不能是仓库的检出（检出会把技能嵌在子目录里、多一层），只能是一份把子目录内容提到顶层的**普通副本**。Git 没有原生做法（稀疏检出会保留仓库根，仍然多一层），所以用一个脚本同步：

```bash
# 在仓库的 literature-meeting-deck/ 目录下
bash sync-skill.sh            # 仓库 → ~/.workbuddy/skills/literature-meeting-deck/（默认）
bash sync-skill.sh --check    # 只比对，两边不一致则退出码 1
bash sync-skill.sh --reverse  # 部署副本 → 仓库（在技能目录里直接改了之后）
```

**仓库是源。** 改技能在仓库里改、提交、推送，再跑一次 `sync-skill.sh`。`_versions/`（改前备份，已被 `.gitignore` 排除）不参与同步，两边各留各的。

## 使用

### 前置条件

- WorkBuddy，且能调用 `slidep template-reuse`
- Python 3 + Pillow（`check_layout.py`、`plan_figures.py` 需要；没有时如实说明，改为人工看图）
- 提取 PDF 用的 `workbuddy-pdf`（或其他能把 PDF 转成文本与图片的工具）

### 安装

把本目录放到 WorkBuddy 的技能目录（`~/.workbuddy/skills/`），在 WorkBuddy 里触发「组会文献汇报」「文献汇报 PPT」「讲一篇文献」「按模板做汇报」「journal club」等词即可。

### 一句话开工

> 用这个模板 `<模板.pptx>` 讲这篇文献 `<论文.pdf>`，按组会文献汇报流程做。

技能会按五段走：先确认全文和图件能取出来，再逐节记笔记并通过自检，然后合上论文写讲述构想，再落大纲、选版式，最后逐页真实渲染构建、跑六项检查、视觉与逻辑验收。

## 已知限制

- 只在 Windows + Git Bash 上端到端验证过；路径逻辑的 macOS 分支做过隔离测试。
- 忠实性检查对英文原文会误报（`greater than 30 degrees` vs `>30°`），只接受纯文本材料。
- 脚本里没有任何一行执行视觉、OCR 或图像理解：图好不好看、面板是否裁切完整、图和文字是否说同一件事，都依赖模型或人。
- 六项检查没有一项查「逻辑清不清」——这一步只能以听众身份读（见 `references/outline.md`「听众视角的逐页追问」）。
- 所有阈值来自两份 1280×720 模板的经验值，是默认值，可覆盖。

更完整的限制见 `SKILL.md`「已知限制」和 `references/capability-and-vision-tests.md`。

## 版本

当前 **v0.5.1**。版本号在 `SKILL.md` 的 front matter 里；改动记录见各 `references/*.md` 末尾的说明与 `run-log.md`。
