"""步驟 2：把社區清單和電話來源比對，列出每個社區的電話候選。

用法:
  python match.py --targets targets.csv --sources sources.csv [--registry registry.csv] --out candidates.csv

targets.csv  欄位: id, town, name, address（可另有 households, known_tel）
sources.csv  欄位: source, name, tel, address, url（可另有 town）
             （轉載同一份資料的目錄，source 要填同一個名字，才不會被當成兩個獨立來源）
registry.csv 欄位: name, address, town（town 可省略；政府管委會名冊，可省略；有的話會拿登記名稱再比一次）

收進候選的條件（任一）:
  名稱幾乎相同 ／ 名稱部分相符且地址相近 ／ 地址門牌完全相同（可能是別名登記）
"""
import argparse
import csv
import re
from twaddr import parse_addr, addr_score, name_sim, town_in, norm_tel


def load(path):
    return list(csv.DictReader(open(path, encoding='utf-8-sig')))


def same_town(rec, town):
    """來源有 town 欄就比 town 欄，沒有就看地址裡有沒有這個鄉鎮。"""
    if rec.get('town'):
        return re.sub(r'[市鎮鄉區]$', '', rec['town']) == re.sub(r'[市鎮鄉區]$', '', town or '')
    return town_in(rec.get('address'), town)


def accept(ns, ad):
    return ns >= 0.99 or (ad >= 2 and ns >= 0.3) or (ad >= 1 and ns >= 0.6) or ad == 3


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--targets', required=True)
    ap.add_argument('--sources', required=True)
    ap.add_argument('--registry')
    ap.add_argument('--out', required=True)
    a = ap.parse_args()

    targets = load(a.targets)
    sources = [s for s in load(a.sources) if s.get('tel')]
    for s in sources:
        s['pa'] = parse_addr(s.get('address'))
        s['tel'] = norm_tel(s['tel'])
    registry = load(a.registry) if a.registry else []
    for r in registry:
        r['pa'] = parse_addr(r.get('address'))

    out, n_hit = [], 0
    for t in targets:
        town = t.get('town', '')
        tpa = parse_addr(t.get('address'))
        # 名冊對應
        reg_name, reg_addr, reg_pa = '', '', None
        best = None
        for r in registry:
            if not same_town(r, town):
                continue
            ns, ad = name_sim(t['name'], r['name']), addr_score(tpa, r['pa'])
            if accept(ns, ad) and (best is None or ns * 2 + ad > best[0]):
                best = (ns * 2 + ad, r)
        if best:
            reg_name, reg_addr, reg_pa = best[1]['name'], best[1].get('address', ''), best[1]['pa']
        # 電話候選：用清單名稱和名冊名稱各比一次，取較佳
        cands = {}
        for s in sources:
            if not same_town(s, town):
                continue
            ns = max(name_sim(t['name'], s['name']), name_sim(reg_name, s['name']) if reg_name else 0)
            ad = max(addr_score(tpa, s['pa']), addr_score(reg_pa, s['pa']) if reg_pa else 0)
            if not accept(ns, ad):
                continue
            k = (s['tel'], s['source'])
            if k not in cands or ns * 2 + ad > cands[k][0]:
                cands[k] = (ns * 2 + ad, ns, ad, s)
        if cands:
            n_hit += 1
        for _, ns, ad, s in sorted(cands.values(), key=lambda x: -x[0]):
            out.append(dict(id=t['id'], name=t['name'], tel=s['tel'], source=s['source'],
                            src_name=s['name'], src_address=s.get('address', ''), url=s.get('url', ''),
                            name_sim=round(ns, 2), addr_score=ad, registry_name=reg_name, registry_address=reg_addr))
        if not cands and reg_name:
            out.append(dict(id=t['id'], name=t['name'], tel='', source='', src_name='', src_address='', url='',
                            name_sim='', addr_score='', registry_name=reg_name, registry_address=reg_addr))

    fields = ['id', 'name', 'tel', 'source', 'src_name', 'src_address', 'url', 'name_sim', 'addr_score',
              'registry_name', 'registry_address']
    with open(a.out, 'w', newline='', encoding='utf-8-sig') as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        w.writerows(out)
    print(f'社區 {len(targets)}，有電話候選 {n_hit}，候選列數 {sum(1 for o in out if o["tel"])}')


if __name__ == '__main__':
    main()
