#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""check_notes.py -- Ⅱ 段产物 paper_notes.md 的自检（对应 references/reading.md 的 5 条）。

只读，不改任何文件。用法：
    python3 check_notes.py <run>/paper_notes.md [--content <run>/paper/content.md] [--figs <run>/paper/figs]

默认从 paper_notes.md 所在目录推断 content.md 与 figs/。退出码 0 = PASS，1 = FAIL。

检查什么（全部是「做法」层面，不规定格式）：
  1. 每条主张的原句都能在论文全文里逐字找到（归一化后），且「数值」栏的每个数都在原句里
  2. 「类型」是四选一；标了汇报人的条目类型必须是「汇报人的推论」，反之亦然
  3. 作者的局限至少有一条，且每条的原句确实在论文里
  4. 主张里引用的每个图件都登记在块三，块三的每个面板都至少支撑一条主张
  5. 块一里能找到论证作用的标记
  另查：编号连续唯一、没有残留占位符、没有页号（笔记阶段不该有页）、图件文件真实存在

PDF 转出来的全文里，一句话可能被公式、图注、页眉、页脚、作者单位、面板字母行打断。
比对时把这些干扰物剔掉，并对跨干扰物的句子做「头 + 尾按序出现」的匹配。
"""
import argparse
import os
import re
import sys
import unicodedata

TYPES = ['作者的结论', '作者引用他人', '汇报人的推论', '作者的局限']
FIELD_NAMES = ['类型', '原句', '出处', '数值', '图件', '大纲用在']
CLAIM_RE = re.compile(r'^### (N\d+)\s*(.*)\n((?:-.*\n|\n)*?)(?=^### N\d+|^---\n|^## |\Z)', re.M)
FIELD_RE = re.compile(r'^- ([^：\n]+)：(.*)$', re.M)
NUMBER_WORDS = {'1': 'one', '2': 'two', '3': 'three', '4': 'four', '5': 'five', '6': 'six',
                '7': 'seven', '8': 'eight', '9': 'nine', '10': 'ten'}


def norm(s):
    """归一化：去全部空白，统一引号/破折号/负号，去 LaTeX 转义反斜杠，小写。"""
    s = unicodedata.normalize('NFC', s)
    for a, b in (('\u2019', "'"), ('\u2018', "'"), ('\u201c', '"'), ('\u201d', '"'),
                 ('\u2013', '-'), ('\u2014', '-'), ('\u2212', '-'), ('\u2010', '-'), ('\u2011', '-')):
        s = s.replace(a, b)
    s = s.replace('\\_', '_').replace('\\', '')
    return re.sub(r'\s+', '', s).lower()


def strip_noise(lines, drop_captions=False):
    """去掉 PDF 全文里打断句子的东西。规则是通用的，不依赖某篇论文。

    drop_captions=False (默认): 一条图注只去掉标签、保留内容，图注本身可被引用。
    drop_captions=True:  去掉图注段，得到"没有图注"的文本，用来匹配被图注从中间打断的
                         正文句子。两份文本都要：一份能引用图注，一份能把跨图注的句子接回来。

    图注标签有两种位置，PDF 转出来都在行里：
      行首   "Figure 8. Comparison of ..."          -- 整行是图注
      行中间 "... and form a Figure 7. (top) ..."  -- 标签前是正文，标签后是图注
    标签后必须紧跟句点才是图注；"Figure 6 plots the full evolution" 是正文，原样保留。
    旧版只认行首、且整行丢弃：行首那种把断在图注前的正文尾巴一起丢了（"Catalog" 再也
    找不到），行中间那种根本没处理（图注内容留在句子中间）。"""
    LABEL = r'(?:Fig\.?|Figure|Table|图|表)\s*\d+\s*\.\s*'
    out = []
    for l in lines:
        s = l.strip()
        if not s or s.startswith('<!--'):
            continue
        # 面板字母行，如 "A" / "BC D" / "AB C"
        if re.fullmatch(r'(?:[A-F][ ]?){1,6}', s):
            continue
        # 页码前缀 "3 of 7" 粘在续句前面
        m = re.match(r'^(\d+)\s+of\s+(\d+)\s+(.*)$', s)
        if m:
            s = m.group(3)
        # 图片链接行
        if s.startswith('!['):
            continue
        # 行中间的图注标签：正文在前、图注在后，分开处理
        m = re.search(r'\s(' + LABEL + r')(.*)$', s)
        if m and not re.match(r'^' + LABEL, s):
            body, cap = s[:m.start()], m.group(2)
            if body.strip():
                out.append(body.strip())
            if drop_captions:
                continue
            s = cap.strip()
            if not s:
                continue
        # 行首的图注标签
        m = re.match(r'^' + LABEL + r'(.*)$', s)
        if m:
            if drop_captions:
                continue
            s = m.group(1)
            if not s:
                continue
        out.append(s)
    return out


def _digit_key(s):
    """页眉比对用的键：去掉数字后取前 80 字符，页码每页不同、页眉文字相同。"""
    return re.sub(r'\d+', '#', s.strip())[:80]


def detect_running_heads(lines, page_marker_re=re.compile(r'^<!--\s*Page\s+(\d+)\s*-->$')):
    """找出重复出现的期刊页眉页脚，返回 (前缀列表, 判定函数)。

    (a) 页首型：每页第一个非空行是页眉，同一前缀在 3 页以上出现（旧版只认这一种）。
    (b) 页中/页尾型：PDF 把页脚页眉转成正文中间的行（"## Journal of ... 10.1002/..."、
        "SHELLY ET AL. ... 1788"），位置不固定。一个非空整行（去数字后）在全文原样出现
        3 次以上，就不可能是正文句子，按页眉处理。JGR 这类排版的页眉 (a) 一个都抓不到，
        被页眉打断的句子只能靠 6000 字符窗口硬凑。
    判定函数按同样的键比对，带页码的具体行也能命中。"""
    heads = {}
    cur_page = None
    for l in lines:
        m = page_marker_re.match(l.strip())
        if m:
            cur_page = int(m.group(1))
            continue
        if cur_page is not None and l.strip():
            heads.setdefault(l.strip()[:80], set()).add(cur_page)
            cur_page = None
    keys = {_digit_key(h) for h, pages in heads.items() if len(pages) >= 3}
    counts = {}
    for l in lines:
        s = l.strip()
        if len(s) < 25 or s.startswith('<!--') or s.startswith('!['):
            continue
        counts.setdefault(_digit_key(s), []).append(s)
    keys |= {k for k, v in counts.items() if len(v) >= 3}
    return sorted(keys), (lambda l: _digit_key(l) in keys)


def parse_args():
    ap = argparse.ArgumentParser(description='paper_notes.md 自检')
    ap.add_argument('notes', help='路径：<run>/paper_notes.md')
    ap.add_argument('--content', help='论文全文 markdown（默认 <notes 目录>/paper/content.md）')
    ap.add_argument('--figs', help='图件目录（默认 <notes 目录>/paper/figs）')
    ap.add_argument('--window', type=int, default=6000,
                    help='跨干扰物匹配时尾部搜索窗口（归一化字符数，默认 6000）')
    return ap.parse_args()


def parse_claims(text):
    """解析块二。返回 (ordered ids, {id: {'head':..., 'fields': {...}}})。"""
    claims, order = {}, []
    for m in CLAIM_RE.finditer(text):
        cid, head, body = m.group(1), m.group(2).strip(), m.group(3)
        fields = {fm.group(1).strip(): fm.group(2).strip() for fm in FIELD_RE.finditer(body)}
        if cid in claims:
            raise SystemExit('DUPLICATE CLAIM ID %s -- fix before checking' % cid)
        claims[cid] = {'head': head, 'fields': fields, 'body': body}
        order.append(cid)
    return order, claims


def find_in_source(sentence, src, window, src_nocap=''):
    """返回 (ok, spans_noise)。ok=False 表示逐字找不到。

    顺序：(1) 在含图注的全文里直配（图注原句走这里）；(2) 在去掉图注的全文里直配（被图注
    从中间打断的正文句子走这里——头尾两段法对"打断点落在第 40 个字符之后"的句子无能为力）；
    (3) 头 40 字符 + 尾巴按序出现在窗口内（被公式、页眉等其它干扰物打断的句子）。"""
    ns = norm(sentence)
    if len(ns) < 4:
        return True, False
    if ns in src:
        return True, False
    if src_nocap and ns in src_nocap:
        return True, True
    head, tail = ns[:40], ns[40:]
    i = src.find(head)
    if i >= 0 and tail and tail in src[i + 40:i + 40 + window]:
        return True, True
    return False, False


def main():
    a = parse_args()
    run = os.path.dirname(os.path.abspath(a.notes))
    content = a.content or os.path.join(run, 'paper', 'content.md')
    figs = a.figs or os.path.join(run, 'paper', 'figs')
    fails, warns = [], []

    def F(cid, msg):
        fails.append('%s: %s' % (cid, msg))

    def W(cid, msg):
        warns.append('%s: %s' % (cid, msg))

    text = open(a.notes, encoding='utf-8').read()
    if '\r' in text:
        F('*', 'CR byte present (expect LF line endings)')
    if re.search(r'__PART\d+__|PLACEHOLDER|TODO:', text):
        F('*', 'placeholder left in notes')
    raw_lines = open(content, encoding='utf-8').read().split('\n')
    running, is_running = detect_running_heads(raw_lines)
    kept = [l for l in strip_noise(raw_lines) if not is_running(l)]
    src = norm('\n'.join(kept))
    kept_nc = [l for l in strip_noise(raw_lines, drop_captions=True) if not is_running(l)]
    src_nocap = norm('\n'.join(kept_nc))
    if len(src) < 1000:
        F('*', 'content.md looks empty after noise removal (wrong --content?)')

    malformed = [h for h in re.findall(r'^###\s+(N\S+)', text, re.M) if not re.fullmatch(r'N\d+', h)]
    if malformed:
        F('*', 'claim headings that do not match "### N<digits>": %s' % malformed)
    order, claims = parse_claims(text)
    if not order:
        print('RESULT: FAIL'); print('  *: no claims parsed (### N01 ... not found)'); return 1
    nums = [int(c[1:]) for c in order]
    if nums != list(range(1, len(nums) + 1)):
        F('*', 'claim numbers not contiguous/unique: have %s' % order)
    print('claims parsed: %d (%s .. %s)' % (len(order), order[0], order[-1]))
    print('running heads removed: %d' % len(running))

    # ---- 1. 原句逐字 + 数值都在原句里 ----
    verbatim, no_quote = 0, []
    for cid in order:
        f = claims[cid]['fields']
        for k in FIELD_NAMES:
            if k not in f:
                F(cid, 'missing field <%s>' % k)
        q = f.get('原句', '')
        if q.startswith('—') or not q:
            no_quote.append(cid)
            continue
        for piece in re.split(r'…', q):
            piece = piece.strip()
            if not piece:
                continue
            for sent in re.split(r'(?<=[.?!])\s+(?=[A-Z(\u201c"\[])', piece):
                if not sent.strip():
                    continue
                ok, spans = find_in_source(sent, src, a.window, src_nocap)
                if not ok:
                    F(cid, 'sentence NOT found verbatim in paper text: %r' % sent[:90])
                elif spans:
                    W(cid, 'sentence spans an inserted formula/caption/running head; parts found in order')
        qn = norm(q)
        for n in [x.strip() for x in f.get('数值', '—').split(',') if x.strip() and x.strip() != '—']:
            nn = norm(n).lstrip('-')
            # A range such as "3-7" or "0.02-0.03" must match the same range in the quote: the
            # hyphen is allowed to be a hyphen or a space on the quote side, but it is not
            # dropped, otherwise "3-7" would also match "...3 ... 7..." across unrelated words.
            # A leading minus is dropped above so that "-19" still matches "19 MPa" (PDF minus
            # signs are inconsistent); the sign itself is not what is being checked here.
            pat = r'(?<![\d.])' + r'[- ]?'.join(re.escape(x) for x in nn.split('-')) + r'(?!\d)'
            if not re.search(pat, qn) \
                    and not (nn in NUMBER_WORDS and NUMBER_WORDS[nn] in qn):
                F(cid, 'number %r listed in 数值 is not in the 原句' % n)
        verbatim += 1
    print('verbatim-checked claims: %d | claims without a verbatim sentence: %s' % (verbatim, no_quote))
    for cid in no_quote:
        W(cid, 'no verbatim sentence (must be a declared 汇报人的推论 or a declared gap)')

    # ---- 2. 类型四选一，不混 ----
    lim = []
    for cid in order:
        ty = claims[cid]['fields'].get('类型', '')
        head = claims[cid]['head']
        if ty not in TYPES:
            F(cid, 'type is not one of the four: %r' % ty)
        if '汇报人' in head and ty != '汇报人的推论':
            F(cid, 'head mentions 汇报人 but type is %r' % ty)
        if ty == '汇报人的推论' and not ('汇报人' in head or '缺口' in head):
            F(cid, 'type is 汇报人的推论 but the heading does not say so')
        if ty == '作者的局限':
            lim.append(cid)
        # 类型是人的判断，脚本查不了；下面两条只是提醒人回头看，不判失败。
        # 想让某条不再提醒：在「出处」栏写明「类型已核」并说明理由，表示有人逐条看过。
        quote = claims[cid]['fields'].get('原句', '')
        carries_citation = bool(re.search(r'\((?:\d+|\d+[,–-]\s*\d+)\)', quote))
        reviewed = '类型已核' in claims[cid]['fields'].get('出处', '')
        if ty == '作者的结论' and carries_citation and not reviewed:
            W(cid, 'typed 作者的结论 but the sentence carries citation numbers -- make sure it is not 作者引用他人')
        # 措辞像局限的关键词：来自实跑过的论文，新增词要有出处。第一次的表只有 Ide et al. 的
        # 词，Shelly et al. 的 "we caution against overinterpretation" 改了类型也不提醒。
        # 只提醒、不判失败；这里判断不了类型对不对，只能提醒有人再看一眼。
        if ty != '作者的局限' and not reviewed and re.search(
                r'notnecessarilyunique|doesnotexclude|caveat|limitation|remains?tobe'
                r'|largelyuntested|shouldbeinterpretedwithcaution'
                r'|cautionagainst|overinterpret|isunclear|grosslyviolated|neednotbethecase'
                r'|itispossiblethat|lack|challenged|notcommonpractice|poorlylocated|excluded'
                r'|wedonotsee|uncertain|assumption|speculat', norm(quote)):
            W(cid, 'typed %s but the wording sounds like a stated limitation' % ty)

    # ---- 3. 局限：至少一条，且每条原句在论文里 ----
    print('limitations:', lim)
    if not lim:
        F('*', 'no claim typed 作者的局限 -- the authors\' own limitations must be recorded')
    for cid in lim:
        for sent in re.split(r'(?<=[.?!])\s+(?=[A-Z(\u201c"])', claims[cid]['fields'].get('原句', '')):
            if sent.strip():
                ok, _ = find_in_source(sent, src, a.window, src_nocap)
                if not ok:
                    F(cid, 'limitation sentence NOT found in paper text: %r' % sent[:80])

    # ---- 4. 图件：主张引用的都在块三，块三的都支撑主张 ----
    parts = re.split(r'^## .*\n', text, flags=re.M)
    sec3 = ''
    for p in parts:
        if re.search(r'^\| *(?:Fig\.?|原图)', p, re.M):
            sec3 = p
            break
    listed = {}
    if not sec3:
        F('*', 'block 3 (figure table with a 原图/Fig. column) not found')
    else:
        for row in sec3.splitlines():
            if not row.startswith('|'):
                continue
            cells = [c.strip() for c in row.strip().strip('|').split('|')]
            if len(cells) < 5:
                continue
            fig = cells[0].replace('**', '').replace('Fig.', 'fig').replace('图', 'fig').replace(' ', '').lower()
            panel = cells[1].replace('**', '').replace(' ', '')
            if panel in ('整图', 'whole'):
                # The whole-figure row: its key is the file name in the last column (fig8_full),
                # because that is the only name block 2 can cite. The first version keyed it as
                # bare "fig8", which never matched any cited file and always reported a mismatch.
                m = re.search(r'([A-Za-z][A-Za-z0-9_]*)\.png', cells[4])
                key = m.group(1) if m else fig
            else:
                key = fig + panel
            listed[key] = (cells[3], cells[4])
    used = {}
    for cid in order:
        for g in [x.strip() for x in claims[cid]['fields'].get('图件', '—').split(',') if x.strip() and x.strip() != '—']:
            used.setdefault(g, []).append(cid)
    for g, cs in sorted(used.items()):
        if g not in listed:
            F('*', 'figure %s is used by %s but not listed in block 3' % (g, ','.join(cs)))
    for key, (sup, _) in listed.items():
        ids = re.findall(r'N\d+', sup)
        bare = re.sub(r'(fig\d+)[A-Z]$', r'\1', key)
        if not ids and key != bare:
            F('*', 'block-3 panel %s supports no claim' % key)
        for s in ids:
            if s not in claims:
                F('*', 'block-3 panel %s cites unknown claim %s' % (key, s))
            elif key not in [x.strip() for x in claims[s]['fields'].get('图件', '').split(',')]:
                W(key, 'block 3 says it supports %s, but that claim does not list it under 图件' % s)
    print('figures used by claims: %d | panels listed in block 3: %d' % (len(used), len(listed)))
    names = set(re.findall(r'(?<![A-Za-z0-9_*])([A-Za-z][A-Za-z0-9_]*\.png)', sec3))
    missing = [f for f in sorted(names) if not os.path.exists(os.path.join(figs, f))]
    if missing:
        F('*', 'files named in block 3 do not exist: %s' % missing)

    # ---- 5. 块一能串成论证 ----
    # Block 1 is the structure table: the first section whose table header has a 作用 column
    # (the format reading.md asks for). The section title is consumed by the split, so the
    # old test ('论证' somewhere in the first 200 chars) only worked when the block happened
    # to repeat the word in its prose -- it silently found nothing on a clean table-only block.
    sec1 = ''
    for p in parts:
        if re.search(r'^\|[^|\n]*\|[^|\n]*作用[^|\n]*\|', p, re.M):
            sec1 = p
            break
    if not sec1:
        for p in parts:
            if '论证' in p[:200] and '|' in p:
                sec1 = p
                break
    roles = [r for r in re.findall(r'\*\*([^*]{1,12}?)\*\*', sec1)
             if any(k in r for k in ('问题', '发现', '验证', '机制', '应用', '局限', 'background', 'finding', 'test', 'mechanism', 'application', 'limitation'))]
    if not roles:
        # The table marks the role in bold only for reading; also accept the plain role word
        # at the start of a 作用 cell (e.g. "| 方法：…|" or "| 发现一：…|"), which is how the
        # roles are written when the cell carries an explanation after the marker.
        cells = re.findall(r'^\|[^|\n]*\|[^|\n]*?\b(问题|发现|验证|机制|应用|局限)\b', sec1, re.M)
        roles = roles or cells
    print('argument roles marked in block 1:', roles)
    if len(roles) < 2:
        W('*', 'fewer than 2 argument roles marked in block 1 -- is the structure table there?')

    # ---- 笔记阶段不该有页号 ----
    pages = [(c, m.group(0)) for c in order for m in [re.search(r'\bP\d{2}\b', claims[c]['body'])] if m]
    if pages:
        F('*', 'page numbers present (notes stage must not have pages): %s' % pages)

    print()
    print('WARNINGS (%d):' % len(warns))
    for w in warns:
        print('  ', w)
    print('FAILURES (%d):' % len(fails))
    for x in fails:
        print('  ', x)
    print('RESULT:', 'PASS' if not fails else 'FAIL')
    return 0 if not fails else 1


if __name__ == '__main__':
    sys.exit(main())
