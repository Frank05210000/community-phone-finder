"""把各來源收集到的社區合併去重，產生社區清單；有舊清單時比對出哪些是舊清單沒有的。

用法:
  python merge_communities.py --inputs registry.csv yellow.csv presale.csv [--old old_list.csv] \
      --town 〇〇市 --out communities.csv [--min-households 0] [--keep-commercial]

輸入：discover.py 的統一欄位（source, name, address, households, year, status, tel, url, note）
--old：舊清單，至少要有 name、address 欄（欄名不同請先改）
輸出 communities.csv：可直接當作找電話流程的 targets.csv（有 id, town, name, address, households 欄）

篩選：--max-age 20 只留 20 年內的社區（年份取自政府名冊的使照年份；預售建案算 0 年）；
      --only-high-level 只留每坪單價前段的新建案
排除：物業／保全公司、商業大樓（銀行、物流中心、商業大樓、商場、名稱只有「廣場」的……；加 --keep-commercial 可保留）
合併：名稱鍵相同；或只多 3 字以內的前綴／後綴（建商名）；或門牌完全相同。不同期別分開。
和舊清單比對（--old），compare_old 欄會是：
  已有／可能相同或改名（需人工看）／新建案（舊清單沒有）／既有社區（舊清單漏列）／舊清單獨有
"""
import argparse
import csv
import re
from collections import Counter
from twaddr import name_sim, parse_addr, addr_score, FW

CNUM = {'一': '1', '二': '2', '三': '3', '四': '4', '五': '5', '六': '6', '七': '7', '八': '8', '九': '9', '十': '10'}
STRIP_KEY = (r'公寓大廈|公寓大夏|籌備|管理委員會|管理委員|管理理委員會|管委會|委員會|管理中心|管理負責人|負責人|'
             r'社區|大樓|大廈|大夏|華廈|住戶|房東|\(|\)|（|）|[\s・‧．.\-/?？�]')
COMPANY = r'有限公司|股份|物業|保全|公寓大廈管理維護'
COMMERCIAL = r'銀行|物流|商業大樓|商業中心|財經大樓|貿易|名店街|商場|百貨|辦公大樓|商務中心|飯店|醫院|工業城|工業區|廠房'
SMALL = r'等\d+戶|負責人'
ROC_NOW = __import__('time').localtime().tm_year - 1911
ROMAN = {'I': '1', 'II': '2', 'III': '3', 'IV': '4', 'V': '5', 'VI': '6', 'VII': '7', 'VIII': '8', 'IX': '9', 'X': '10'}
STATUS_RANK = ['有管委會', '已完工', '預售結束超過兩年，可能已交屋', '預售中或剛完工，可能尚未交屋', '']


def merge_key(name):
    """名稱鍵：去掉縣市名、通用字和亂碼，期別統一成「7期」（不同期常是不同管委會，要保留）。"""
    n = (name or '').translate(FW).upper()
    n = re.sub(r'^(..縣)?(..[市鎮鄉區])?', '', n) if re.match(r'^..[縣市]', n) else n
    n = n.replace('國民住宅', '國宅').replace('悦', '悅').replace('裡', '里')
    n = re.sub(r'N0(?=\.?\d)', 'NO', n)  # 「N0.2」打成數字 0
    n = re.sub(r'第?([一二三四五六七八九十]+)期', lambda m: ''.join(CNUM.get(c, c) for c in m.group(1)) + '期', n)
    n = re.sub(r'第(\d+)期', r'\1期', n)
    n = re.sub(STRIP_KEY, '', n)
    # 期別寫法統一：「NO.5」「V」「5期」都變成「5」
    n = re.sub(r'(?<=[^\x00-\x7f])(VIII|VII|VI|IV|IX|III|II|V|X)$', lambda m: ROMAN[m.group(1)], n)
    n = re.sub(r'NO(?=\d)', '', n)
    return re.sub(r'(?<=\d)期$', '', n)


def aliases(name):
    """和舊清單比對用的別名：括號裡的名字、用「-」隔開的各段、去掉 A／B／C 區的名字。"""
    out = {merge_key(name)}
    for part in re.findall(r'[（(](.+?)[)）]', name or ''):
        out.add(merge_key(part))
    for part in re.split(r'[-－‧]', name or ''):
        if len(merge_key(part)) >= 3:
            out.add(merge_key(part))
    out |= {re.sub(r'[A-Z][A-Z.]*區$|[甲乙丙丁]區$', '', k) for k in list(out)}
    return {k for k in out if len(k) >= 2}


def load(path):
    return list(csv.DictReader(open(path, encoding='utf-8-sig')))


def same(a, b):
    ka, kb = a['core'], b['core']
    if ka and kb:
        if ka == kb:
            return True
        short, long_ = sorted((ka, kb), key=len)
        if len(short) >= 3 and short in long_ and len(long_) - len(short) <= 3 \
                and not re.search(r'[\d一二三四五六七八九十]', long_.replace(short, '')):
            return True
    return bool(a['pa'] and b['pa'] and addr_score(a['pa'], b['pa']) == 3)


def old_match(names, pa, o):
    """回傳 (等級, 分數)；等級 2＝已有、1＝可能相同、0＝不像。"""
    al = set().union(*(aliases(n) for n in names)) if names else set()
    ns = max((name_sim(n, o['name']) for n in names), default=0)
    ns = max([ns] + [name_sim(x, y) for x in al for y in o['al']])
    ad = addr_score(pa, o['pa']) if pa and o['pa'] else 0
    if al & o['al']:
        return 2, ns + ad
    # 期別數字不同（例如 3 期和 7 期）就不是同一個社區
    nums = lambda keys: {m.group(0) for k in keys for m in [re.search(r'\d+$', k)] if m}
    if nums(al) and nums(o['al']) and not nums(al) & nums(o['al']):
        return 0, 0
    if ns >= 0.99:
        return 2, ns + ad
    if ad == 3 or (ad >= 2 and ns >= 0.4) or ns >= 0.75:
        return 1, ns + ad
    return 0, 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--inputs', nargs='+', required=True)
    ap.add_argument('--old')
    ap.add_argument('--town', default='')
    ap.add_argument('--out', required=True)
    ap.add_argument('--min-households', type=int, default=0)
    ap.add_argument('--keep-commercial', action='store_true')
    ap.add_argument('--only-high-level', action='store_true', help='只留「高級新建案」（新建案且每坪單價在同鄉鎮前段）')
    ap.add_argument('--max-age', type=int, help='只留屋齡在幾年內的社區（用使照或完工年份；預售建案一律算新）')
    ap.add_argument('--keep-unknown-age', action='store_true', help='搭配 --max-age：年份不明的也保留（標記「屋齡不明」）')
    a = ap.parse_args()

    recs, dropped = [], Counter()
    for f in a.inputs:
        for r in load(f):
            nm = r.get('name', '')
            if not nm and not r.get('address'):
                continue
            if re.search(COMPANY, nm):
                dropped['物業／保全公司'] += 1
                continue
            if not a.keep_commercial and (re.search(COMMERCIAL, nm)
                                          or ('廣場' in nm and not re.search(r'社區|公寓|住宅|住戶', nm))):
                dropped['商業大樓'] += 1
                continue
            r['core'], r['pa'] = merge_key(nm), parse_addr(r.get('address'))
            recs.append(r)

    groups = []
    for r in recs:
        hit = next((g for g in groups if any(same(r, x) for x in g)), None)
        (hit.append(r) if hit else groups.append([r]))

    out = []
    for i, g in enumerate(groups, 1):
        names = list(dict.fromkeys(x['name'] for x in g if x.get('name')))
        addrs = [x['address'] for x in g if x.get('address')]
        hh = max((int(x['households']) for x in g if (x.get('households') or '').isdigit()), default='')
        years = [x['year'] for x in g if x.get('year')]
        status = min((x.get('status', '') for x in g), key=lambda s: STATUS_RANK.index(s) if s in STATUS_RANK else 9)
        if any(re.search(r'拆除|解散|註銷', x.get('name', '') + x.get('note', '')) for x in g):
            status = '可能已拆除或解散'
        elif all(re.search(SMALL, n) for n in names if n) and names:
            status = '小型（管理負責人，無管委會）'
        srcs = sorted({x['source'] for x in g})
        tels = list(dict.fromkeys(x['tel'] for x in g if x.get('tel')))
        if a.min_households and hh != '' and hh < a.min_households:
            continue
        tags = ' '.join(dict.fromkeys(x['tags'] for x in g if x.get('tags')))
        prices = [float(x['price']) for x in g if x.get('price')]
        if a.only_high_level and '高級新建案' not in tags:
            continue
        age = ''
        reg_years = [int(x['year']) for x in g if (x.get('year') or '').isdigit() and not x.get('status', '').startswith('預售')]
        if any(x.get('status', '').startswith('預售') for x in g):
            age = 0
        elif reg_years:
            age = ROC_NOW - max(reg_years)
        if a.max_age is not None:
            if age == '' and not a.keep_unknown_age:
                continue
            if age != '' and age > a.max_age:
                continue
        out.append(dict(id=f'C{i:04d}', town=a.town, name=names[0] if names else '', other_names=' / '.join(names[1:]),
                        address=max(addrs, key=len) if addrs else '', households=hh, year=max(years) if years else '',
                        status=status, sources=' + '.join(srcs), n_sources=len(srcs), known_tel=' / '.join(tels),
                        age=age if age != '' else '屋齡不明', price_wan_per_ping=max(prices) if prices else '', tags=tags,
                        notes='；'.join(x['note'] for x in g if x.get('note')), compare_old='', _names=names))

    old = load(a.old) if a.old else []
    for o in old:
        o['al'], o['pa'] = aliases(o.get('name')), parse_addr(o.get('address'))
    old_used = set()
    if old:
        # 先算所有配對分數，再由高到低一對一分配，避免先到先搶
        pairs = []
        for i, rec in enumerate(out):
            pa = parse_addr(rec['address'])
            for j, o in enumerate(old):
                lv, sc = old_match(rec['_names'], pa, o)
                if lv:
                    pairs.append(((lv, sc), i, j))
        used_i = set()
        for (lv, _), i, j in sorted(pairs, reverse=True):
            if i in used_i or j in old_used:
                continue
            used_i.add(i)
            old_used.add(j)
            out[i]['compare_old'] = '已有' if lv == 2 else f"可能相同或改名（舊清單：{old[j]['name']}）"
        for i, rec in enumerate(out):
            if i not in used_i:
                rec['compare_old'] = '新建案（舊清單沒有）' if rec['status'].startswith('預售') else '既有社區（舊清單漏列）'
    for rec in out:
        rec.pop('_names')
    for j, o in enumerate(old if not (a.only_high_level or a.max_age is not None) else []):
        if j not in old_used:
            out.append(dict(id=f'OLD{j + 1:04d}', town=a.town, name=o.get('name', ''), other_names='',
                            address=o.get('address', ''), households=o.get('households', ''), year='', status='',
                            sources='舊清單', n_sources=0, known_tel=o.get('tel', ''), age='', price_wan_per_ping='', tags='', notes='',
                            compare_old='舊清單獨有（來源都找不到）'))

    with open(a.out, 'w', newline='', encoding='utf-8-sig') as fh:
        w = csv.DictWriter(fh, fieldnames=list(out[0].keys()))
        w.writeheader()
        w.writerows(out)
    print('原始紀錄', len(recs), '→ 合併後社區', sum(1 for o in out if o['n_sources']), '；排除', dict(dropped))
    print('狀態', dict(Counter(o['status'] for o in out if o['n_sources'])))
    if old:
        print('與舊清單', dict(Counter(o['compare_old'].split('（舊')[0] for o in out)))


if __name__ == '__main__':
    main()
