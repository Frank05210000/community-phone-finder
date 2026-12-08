"""把各來源收集到的社區合併去重，產生社區清單；有舊清單時比對出新增、可能改名、舊清單獨有。

用法:
  python merge_communities.py --inputs registry.csv yellow.csv presale.csv [--old old_list.csv] \
      --town 〇〇市 --out communities.csv [--min-households 0]

輸入：discover.py 的統一欄位（source, name, address, households, year, status, tel, url, note）
--old：舊清單，至少要有 name、address 欄（欄名不同請先改）
輸出 communities.csv：可直接當作找電話流程的 targets.csv（有 id, town, name, address, households 欄）

合併規則：核心名稱相同（去掉「社區」「管理委員會」等字），或地址門牌完全相同，就視為同一個社區。
"""
import argparse
import csv
import re
from twaddr import core_name, name_sim, parse_addr, addr_score, FW

CNUM = {'一': '1', '二': '2', '三': '3', '四': '4', '五': '5', '六': '6', '七': '7', '八': '8', '九': '9', '十': '10'}
STRIP_KEY = (r'公寓大廈|公寓大夏|籌備|管理委員會|管委會|管理中心|社區|大樓|大廈|大夏|華廈|住戶|房東|'
             r'\(|\)|（|）|[\s・‧．.\-/]')


def merge_key(name):
    """合併用的名稱鍵：去掉通用字，但保留期別（「第七期」「(五期)」「7期」都變成「7期」），
    因為不同期常是不同的管委會。"""
    n = (name or '').translate(FW).upper()
    n = re.sub(r'第?([一二三四五六七八九十]+)期', lambda m: ''.join(CNUM.get(c, c) for c in m.group(1)) + '期', n)
    n = re.sub(r'第(\d+)期', r'\1期', n)
    return re.sub(STRIP_KEY, '', n)

STATUS_RANK = ['有管委會', '已完工', '預售結束超過兩年，可能已交屋', '預售中或剛完工，可能尚未交屋', '']


def load(path):
    return list(csv.DictReader(open(path, encoding='utf-8-sig')))


def same(a, b):
    """同一個社區：名稱鍵相同；或一個是另一個加上不超過 3 字的前綴／後綴（例如建商名）；或門牌完全相同。"""
    ka, kb = a['core'], b['core']
    if ka and kb:
        if ka == kb:
            return True
        short, long_ = sorted((ka, kb), key=len)
        if len(short) >= 3 and short in long_ and len(long_) - len(short) <= 3 and not re.search(r'[\d一二三四五六七八九十]', long_.replace(short, '')):
            return True
    return bool(a['pa'] and b['pa'] and addr_score(a['pa'], b['pa']) == 3)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--inputs', nargs='+', required=True)
    ap.add_argument('--old')
    ap.add_argument('--town', default='')
    ap.add_argument('--out', required=True)
    ap.add_argument('--min-households', type=int, default=0)
    a = ap.parse_args()

    recs = []
    for f in a.inputs:
        for r in load(f):
            if not r.get('name') and not r.get('address'):
                continue
            if re.search(r'有限公司|股份|物業|保全|公寓大廈管理維護', r.get('name', '')):
                continue  # 物業／保全公司不是社區
            r['core'], r['pa'] = merge_key(r.get('name')), parse_addr(r.get('address'))
            recs.append(r)

    groups = []  # 每組是同一個社區的多筆紀錄
    for r in recs:
        hit = next((g for g in groups if any(same(r, x) for x in g)), None)
        (hit.append(r) if hit else groups.append([r]))

    old = load(a.old) if a.old else []
    for o in old:
        o['core'], o['pa'] = merge_key(o.get('name')), parse_addr(o.get('address'))
    old_used = set()

    out = []
    for i, g in enumerate(groups, 1):
        names = list(dict.fromkeys(x['name'] for x in g if x.get('name')))
        addrs = [x['address'] for x in g if x.get('address')]
        hh = max((int(x['households']) for x in g if (x.get('households') or '').isdigit()), default='')
        years = [x['year'] for x in g if x.get('year')]
        status = min((x.get('status', '') for x in g), key=lambda s: STATUS_RANK.index(s) if s in STATUS_RANK else 9)
        if any(re.search(r'拆除|解散|註銷', x.get('name', '') + x.get('note', '')) for x in g):
            status = '可能已拆除或解散'
        srcs = sorted({x['source'] for x in g})
        tels = list(dict.fromkeys(x['tel'] for x in g if x.get('tel')))
        rec = dict(id=f'C{i:04d}', town=a.town, name=names[0] if names else '', other_names=' / '.join(names[1:]),
                   address=max(addrs, key=len) if addrs else '', households=hh, year=max(years) if years else '',
                   status=status, sources=' + '.join(srcs), n_sources=len(srcs), known_tel=' / '.join(tels),
                   notes='；'.join(x['note'] for x in g if x.get('note')), compare_old='')
        rec['_names'] = names
        if a.min_households and hh != '' and hh < a.min_households:
            continue
        out.append(rec)
    if old:
        # 和舊清單比對（寬鬆，結果給人看）：先算所有配對的分數，再由高到低一對一分配，避免先到先搶
        pairs = []
        for i, rec in enumerate(out):
            pa = parse_addr(rec['address'])
            for j, o in enumerate(old):
                ns = max((name_sim(n, o['name']) for n in rec['_names']), default=0)
                ad = addr_score(pa, o['pa']) if pa and o['pa'] else 0
                if any(merge_key(n) == o['core'] for n in rec['_names']) or ns >= 0.99:
                    pairs.append(((2, ns + ad), i, j, '已有'))
                elif ad == 3 or (ad >= 2 and ns >= 0.4) or ns >= 0.75:
                    pairs.append(((1, ns + ad), i, j, '可能相同'))
        used_i = set()
        for _, i, j, kind in sorted(pairs, reverse=True):
            if i in used_i or j in old_used:
                continue
            used_i.add(i)
            old_used.add(j)
            out[i]['compare_old'] = kind if kind == '已有' else f"可能相同或改名（舊清單：{old[j]['name']}）"
        for i, rec in enumerate(out):
            if i not in used_i:
                rec['compare_old'] = '新增'
    for rec in out:
        rec.pop('_names', None)
    for j, o in enumerate(old):
        if j not in old_used:
            out.append(dict(id=f'OLD{j + 1:04d}', town=a.town, name=o.get('name', ''), other_names='',
                            address=o.get('address', ''), households=o.get('households', ''), year='', status='',
                            sources='舊清單', n_sources=0, known_tel=o.get('tel', ''), notes='',
                            compare_old='舊清單獨有（來源都找不到，可能已改名或資料過時）'))

    fields = list(out[0].keys())
    with open(a.out, 'w', newline='', encoding='utf-8-sig') as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        w.writerows(out)
    from collections import Counter
    print('原始紀錄', len(recs), '→ 合併後社區', len(out))
    print('來源數分布', dict(Counter(o['n_sources'] for o in out)))
    print('狀態', dict(Counter(o['status'] for o in out)))
    if old:
        print('與舊清單', dict(Counter(o['compare_old'].split('（')[0] for o in out)))


if __name__ == '__main__':
    main()
