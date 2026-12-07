"""步驟 4～7：合併所有證據，給每個社區最終等級。可以反覆執行（每補一份證據就重跑）。

用法:
  python grade.py --targets targets.csv --candidates candidates.csv \
      [--maps maps_name.jsonl] [--phone-maps maps_phone.jsonl] [--verdicts verdicts.csv] \
      --out final.csv [--tels-out tels_to_verify.csv]

verdicts.csv 欄位: id, tel, grade(A/B/C/X), note, url   （id 空白＝套用到所有用這支號碼的社區）
輸出 final.csv：清單每個社區一列，加上等級、電話、存疑／剔除號碼、說明、證據網址。
--tels-out：列出 A/B/C 的號碼，給下一步反查用。
"""
import argparse
import csv
import json
from collections import Counter, defaultdict
from twaddr import parse_addr, addr_score, name_sim, town_in, norm_tel, tel_key

RES = ('公寓', '大廈', '社區', '管理', '住宅', '大樓', '屋苑', '華廈')
BAD = ('建設', '建築', '開發', '代銷', '接待', '房屋', '不動產', '仲介', '地產', '餐', '小吃', '店', '公司',
       '工作室', '診所', '照顧', '基地')
ORDER = 'ABCX'
LABEL = {'A': 'A', 'B': 'B', 'C': 'C', 'X': '剔除'}


def load(path):
    return list(csv.DictReader(open(path, encoding='utf-8-sig')))


def jsonl(path):
    return [json.loads(l) for l in open(path, encoding='utf-8')] if path else []


def is_bad(x):
    return any(k in (x.get('category') or '') for k in BAD) or \
        any(k in (x.get('name') or '') for k in ('建設', '接待', '代銷', '房屋', '基地'))


def is_res(x):
    return any(k in (x.get('category') or '') for k in RES)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--targets', required=True)
    ap.add_argument('--candidates', required=True)
    ap.add_argument('--maps')
    ap.add_argument('--phone-maps')
    ap.add_argument('--verdicts')
    ap.add_argument('--out', required=True)
    ap.add_argument('--tels-out')
    a = ap.parse_args()

    targets = load(a.targets)
    tmap = {t['id']: t for t in targets}
    ev = defaultdict(lambda: defaultdict(list))  # id -> tel -> [(source, strength, note, url)]
    reg = {}
    for c in load(a.candidates):
        reg[c['id']] = c.get('registry_name') or reg.get(c['id'], '')
        if not c['tel']:
            continue
        ns, ad = float(c['name_sim'] or 0), int(c['addr_score'] or 0)
        if ns >= 0.99 and ad >= 2:
            s = 'strong'
        elif ns >= 0.99:
            s = 'weak'
        elif ad == 3:
            s = 'alias'
        else:
            s = 'partial'  # 名稱只部分相符：只能是 C，也不算 A 的第二個來源
        ev[c['id']][c['tel']].append((c['source'], s, f"{c['source']}「{c['src_name']}」{c['src_address']}", c['url']))

    for d in jsonl(a.maps):
        t = tmap.get(d['id'])
        if not t:
            continue
        tpa = parse_addr(t.get('address'))
        for x in d['results']:
            if not x.get('phone') or not town_in(x.get('address'), t.get('town')):
                continue
            if not is_res(x) or is_bad(x):
                continue
            ns = max(name_sim(t['name'], x.get('name')), name_sim(reg.get(t['id']), x.get('name')) if reg.get(t['id']) else 0)
            ad = addr_score(tpa, x.get('address'))
            if ns < 0.6 and ad < 3:
                continue
            s = 'strong' if (ns >= 0.6 and ad >= 1) else ('alias' if ad == 3 else 'weak')
            ev[t['id']][norm_tel(x['phone'])].append(
                ('Google地圖', s, f"Google地圖「{x.get('name')}」（{x.get('category')}）{x.get('address')}", x.get('url', '')))

    # 地圖號碼反查：號碼掛在店家／建商，或掛在名稱不像的社區 → 自動降為 C 待人工確認
    rev = {}
    for d in jsonl(a.phone_maps):
        rev[tel_key(d['tel'])] = d['results']

    verdicts = defaultdict(dict)  # tel_key -> {id or '': row}
    if a.verdicts:
        for v in load(a.verdicts):
            verdicts[tel_key(v['tel'])][v.get('id') or ''] = v

    out, tels_out = [], []
    for t in targets:
        tid = t['id']
        graded = []
        for tel, items in ev[tid].items():
            srcs = {s for s, st, _, _ in items}
            strengths = {st for _, st, _, _ in items}
            if len(srcs) >= 2 and strengths & {'strong', 'weak'}:
                g, why = 'A', '兩個獨立來源號碼一致'
            elif 'strong' in strengths:
                g, why = 'B', '單一來源，名稱與地址相符'
            elif 'alias' in strengths:
                g, why = 'C', '地址門牌完全相同但名稱不同（可能是別名登記，需反查）'
            elif 'weak' in strengths:
                g, why = 'C', '名稱相符但地址對不上'
            else:
                g, why = 'C', '名稱只部分相符、地址相近（需反查）'
            notes, urls = [why] + [n for _, _, n, _ in items], [u for *_, u in items if u]
            k = tel_key(tel)
            if k in rev:
                places = [x for x in rev[k] if x.get('name')]
                bad = [x for x in places if is_bad(x)]
                other = [x for x in places if not is_bad(x) and is_res(x)
                         and max(name_sim(t['name'], x['name']), name_sim(reg.get(tid), x['name']) if reg.get(tid) else 0) < 0.6]
                if bad or other:
                    g = max(g, 'C', key=ORDER.index)
                    notes.append('地圖反查也掛在：' + '、'.join(f"{x['name']}（{x.get('category')}）" for x in bad + other)
                                 + '，需人工確認')
                elif places:
                    notes.append('地圖反查：' + '、'.join(x['name'] for x in places))
                else:
                    notes.append('地圖反查查無')
            v = verdicts.get(k, {}).get(tid) or verdicts.get(k, {}).get('')
            if v:
                g = v['grade'].strip().upper()
                notes.append('判定：' + v.get('note', ''))
                if v.get('url'):
                    urls.append(v['url'])
            graded.append((tel, g, notes, urls))
            if g in 'ABC':
                tels_out.append(dict(id=tid, name=t['name'], address=t.get('address', ''), tel=tel, grade=g))
        graded.sort(key=lambda x: ORDER.index(x[1]))
        final = LABEL[graded[0][1]] if graded else '查無'
        keep = [x[0] for x in graded if x[1] in 'AB']
        doubt = [f"{x[0]}（{'剔除' if x[1] == 'X' else '存疑'}）" for x in graded if x[1] in 'CX']
        known = t.get('known_tel', '')
        agree = ''
        if known and graded:
            hit = [x[1] for x in graded if tel_key(x[0]) in tel_key(known)]
            agree = ('一致' if hit[0] in 'AB' else f'一致（但目前為{LABEL[hit[0]]}）') if hit else '不一致'
        out.append(dict(t, final_grade=final, final_tel=' / '.join(keep), doubtful_tels=' / '.join(doubt),
                        notes='；'.join(f"{x[0]}：{' ／ '.join(x[2])}" for x in graded),
                        evidence_urls=' '.join(dict.fromkeys(u for x in graded for u in x[3])),
                        registry_name=reg.get(tid, ''), known_tel_check=agree))

    fields = list(out[0].keys())
    with open(a.out, 'w', newline='', encoding='utf-8-sig') as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        w.writerows(out)
    if a.tels_out:
        with open(a.tels_out, 'w', newline='', encoding='utf-8-sig') as fh:
            w = csv.DictWriter(fh, fieldnames=['id', 'name', 'address', 'tel', 'grade'])
            w.writeheader()
            w.writerows(tels_out)
    by_town = Counter((o.get('town', ''), o['final_grade']) for o in out)
    for town in sorted({k[0] for k in by_town}):
        print(town or '(未分鄉鎮)', {g: by_town[(town, g)] for g in ['A', 'B', 'C', '剔除', '查無'] if by_town[(town, g)]})
    print('與已有電話比對', dict(Counter(o['known_tel_check'] for o in out if o['known_tel_check'])))


if __name__ == '__main__':
    main()
