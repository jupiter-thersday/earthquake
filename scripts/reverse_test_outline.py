# -*- coding: utf-8 -*-
"""Reverse test for the two reading hints in check_outline.py (evidence-numbers, positional-ref).

A checker is only trustworthy once it has been fed inputs that are known to be wrong. Each case
below is a fault that occurred in a real outline, or a near miss that must NOT be reported. Every
case must produce exactly the expected hint on the expected page; a hint that fires when it
should not is as bad as one that does not fire.

usage: python3 reverse_test_outline.py <run dir> <tmp dir>
       <run dir> holds a known-good STORY.md and its paper_notes.md
The test derives the faulty variants from the good outline, so it needs no fixture files.
"""
import json, os, subprocess, sys
if len(sys.argv) < 3 or sys.argv[1] in ('-h', '--help'):
    # usage instead of a bare IndexError when run with no / too few arguments
    sys.exit("usage: python3 reverse_test_outline.py <run dir> <tmp dir>\n"
             "       <run dir> holds a known-good STORY.md and its paper_notes.md\n"
             "       the faulty variants are derived from that outline, so no fixture files are needed")
R, T = sys.argv[1], sys.argv[2]
S = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'check_outline.py')
NOTES = os.path.join(R, 'paper_notes.md')
base = open(os.path.join(R, 'STORY.md'), encoding='utf-8').read()
HINTS = ('evidence-numbers', 'positional-ref')

def run(text, name):
    p = os.path.join(T, name + '.md')
    j = os.path.join(T, name + '.json')
    open(p, 'w', encoding='utf-8', newline='\n').write(text)
    r = subprocess.run([sys.executable, S, p, NOTES, '--json', j], capture_output=True, text=True, encoding='utf-8')
    if r.returncode not in (0, 1) or not os.path.exists(j):
        raise SystemExit('checker crashed on %s:\n%s\n%s' % (name, r.stdout, r.stderr))
    issues = json.load(open(j, encoding='utf-8'))['issues']
    return r.returncode, sorted({(i['rule'], i['page']) for i in issues if i['rule'] in HINTS})

def once(text, old, new):
    assert text.count(old) == 1, ('anchor not unique', old, text.count(old))
    return text.replace(old, new)

cases = [
    ('baseline_clean',        base, []),
    ('drop_N12',              once(base, '- 依据：N09, N10, N11, N12', '- 依据：N09, N10, N11'), [('evidence-numbers', 5)]),
    ('drop_N70',              once(base, '- 依据：N30, N69, N70', '- 依据：N30, N69'), [('evidence-numbers', 15)]),
    ('invented_number',       once(base, '最低约 0.9 出现在 Δϕ 约 10° 处', '最低约 0.9 出现在 Δϕ 约 13° 处'), [('evidence-numbers', 18)]),
    ('unmarked_reading',      once(base, '大于 40° 的每组不足 100 个（图上读数）', '大于 40° 的每组不足 100 个'), [('evidence-numbers', 17)]),
    ('marked_reading_en',     once(base, '倾角小于 15° 的地震少得多（图上读数）', '倾角小于 15° 的地震少得多（read off the figure）'), []),
    ('year_is_fine',          once(base, '- 要点：\n    - 用最近邻聚类法把地震分为主震', '- 要点：\n    - 目录覆盖 1976 年至 2024 年\n    - 用最近邻聚类法把地震分为主震'), []),
    ('prev_page',             once(base, '- 图：无（解释的是 P18 的图，不重复放）', '- 图：无（解释的是上一页的图，不重复放）'), [('positional-ref', 19)]),
    ('next_page',             once(base, '构造环境（见 P21）', '构造环境（见下页）'), [('positional-ref', 20)]),
    ('english_next_page',     once(base, '巨震的分布看 P04 的全球地图', '巨震的分布看 the next page 的全球地图'), [('positional-ref', 3)]),
    ('explicit_page_silent',  once(base, '它回应了 P20 指出的局限', '它回应了 P20 指出的局限（洋中脊检验）'), []),
    ('two_faults_together',   once(once(base, '- 依据：N09, N10, N11, N12', '- 依据：N09, N10, N11'), '构造环境（见 P21）', '构造环境（见下页）'),
                              [('evidence-numbers', 5), ('positional-ref', 20)]),
]
ok = True
for name, text, expect in cases:
    rc, got = run(text, name)
    good = got == sorted(set(expect)) and rc == 0        # hints are warnings: the outline still passes
    ok &= good
    print('%-22s %s  exit=%d  hints=%s%s' % (name, 'OK  ' if good else 'FAIL', rc, got, '' if good else '   expected=%s' % sorted(set(expect))))
print('\nALL %d CASES PASS' % len(cases) if ok else '\nSOME CASES FAILED')
sys.exit(0 if ok else 1)
