"""建立／更新社區清單：從公開來源收集某個鄉鎮市區的社區名稱。

子指令:
  presale   內政部實價登錄「預售屋」資料，取出建案名稱（近幾年的新社區），並算每坪單價中位數（扣除車位）；
            同鄉鎮排前 --top-pct%（預設 20）的標記為「高級新建案」
            python discover.py presale --county T --town 屏東市 --from 110S1 --out presale.csv [--top-pct 20]
            （county 是實價登錄的縣市代碼，例如 A 臺北市、B 臺中市、E 高雄市、N 彰化縣、T 屏東縣，
              完整對照見 references/discovery.md）
  sold      實價登錄「成屋買賣」資料，找有管理組織的大樓／華廈地址範圍與完工年份（沒有名稱，用來補漏）
            python discover.py sold --county T --town 屏東市 --from 113S1 --out sold.csv
  yellow    黃頁「公寓大廈管理」分類（名稱、電話、地址）
            python discover.py yellow --city Pingtung --town 屏東市 --out yellow.csv

輸出統一欄位: source, name, address, households, year, status, tel, url, note
政府名冊等格式各縣市不同的來源，請自行轉成同樣欄位（見 references/discovery.md）。
"""
import argparse
import collections
import csv
import io
import json
import random
import re
import statistics
import time
import urllib.request

UA = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36'
FIELDS = ['source', 'name', 'address', 'households', 'year', 'status', 'tel', 'url', 'note', 'price', 'deals', 'tags']
RES_TYPES = ('住宅大樓', '華廈', '公寓', '套房')


def get(url):
    req = urllib.request.Request(url, headers={'User-Agent': UA})
    return urllib.request.urlopen(req, timeout=60).read().decode('utf-8-sig', 'ignore')


def seasons(start, end=None):
    y, q = int(start[:-2]), int(start[-1])
    ey, eq = (int(end[:-2]), int(end[-1])) if end else (999, 4)
    while (y, q) <= (ey, eq):
        yield f'{y}S{q}'
        q += 1
        if q == 5:
            y, q = y + 1, 1


def lvr_rows(county, kind, start, end):
    """下載實價登錄某縣市的季資料；檔案不存在或還沒公布的季別自動略過。"""
    for s in seasons(start, end):
        url = f'https://plvr.land.moi.gov.tw/DownloadSeason?season={s}&fileName={county.upper()}_lvr_land_{kind}.csv'
        try:
            text = get(url)
        except Exception:
            break
        rows = list(csv.reader(io.StringIO(text)))
        if not rows or '鄉鎮市區' not in rows[0]:
            if s != start:
                break  # 之後的季別還沒公布
            continue
        h = rows[0]
        for x in rows[2:]:
            if len(x) >= len(h):
                yield s, dict(zip(h, x))
        time.sleep(1)


def roc_year(d):
    return d[:-4] if d and len(d) >= 6 else ''


def unit_price(r):
    """每坪單價（萬元），扣掉車位的價格與面積；資料不全或面積太小回傳 None。"""
    try:
        total = float(r['總價元']) - float(r.get('車位總價元') or 0)
        area = float(r['建物移轉總面積平方公尺']) - float(r.get('車位移轉總面積平方公尺') or 0)
    except (KeyError, ValueError):
        return None
    if area < 20 or total <= 0:
        return None
    return total / (area / 3.30579) / 10000


def presale_status(last):
    """預售成交停了兩年以上，多半已完工交屋；否則可能還在蓋。"""
    now = time.localtime()
    roc_now = (now.tm_year - 1911) * 10000 + now.tm_mon * 100 + now.tm_mday
    try:
        return '預售結束超過兩年，可能已交屋' if int(last) <= roc_now - 20000 else '預售中或剛完工，可能尚未交屋'
    except ValueError:
        return '預售中或剛完工，可能尚未交屋'


def cmd_presale(a):
    agg = collections.defaultdict(lambda: dict(n=0, addr=collections.Counter(), types=collections.Counter(),
                                               floors=collections.Counter(), first='9999999', last='0', prices=[]))
    for s, r in lvr_rows(a.county, 'B', a.start, a.end):
        if r['鄉鎮市區'] != a.town or not r.get('建案名稱'):
            continue
        if not any(t in r['建物型態'] for t in RES_TYPES):
            continue  # 透天、工廠、店面不收
        g = agg[r['建案名稱'].strip()]
        g['n'] += 1
        g['addr'][r['土地位置建物門牌']] += 1
        g['types'][r['建物型態']] += 1
        g['floors'][r['總樓層數']] += 1
        g['first'], g['last'] = min(g['first'], r['交易年月日']), max(g['last'], r['交易年月日'])
        p = unit_price(r)
        if p:
            g['prices'].append(p)
    out = [dict(source='實價登錄預售', name=k, address=v['addr'].most_common(1)[0][0], households='',
                year=roc_year(v['last']), status=presale_status(v['last']),
                tel='', url='https://lvr.land.moi.gov.tw/',
                note=f"{v['types'].most_common(1)[0][0]}，{v['floors'].most_common(1)[0][0]}，"
                     f"預售成交 {v['n']} 筆（{v['first']}～{v['last']}）",
                price=round(statistics.median(v['prices']), 1) if v['prices'] else '',
                deals=len(v['prices']), tags='')
           for k, v in agg.items()]
    # 高級新建案：同一鄉鎮的預售大樓／華廈裡，每坪單價排前 top_pct%（至少 3 筆成交才列入排名）
    ranked = sorted((o['price'] for o in out if o['price'] != '' and o['deals'] >= 3))
    if ranked:
        cut = ranked[min(len(ranked) - 1, int(len(ranked) * (1 - a.top_pct / 100)))]
        town_median = statistics.median(ranked)
        for o in out:
            if o['price'] != '' and o['deals'] >= 3 and o['price'] >= cut:
                o['tags'] = '高級新建案'
        print(f'{a.town} 預售建案 {len(ranked)} 個（≥3 筆），每坪中位數 {town_median:.1f} 萬，'
              f'前 {a.top_pct}% 門檻 {cut:.1f} 萬，高級新建案 {sum(1 for o in out if o["tags"])} 個')
    return out


def cmd_sold(a):
    agg = collections.defaultdict(lambda: dict(n=0, year='', types=collections.Counter(), floors=collections.Counter()))
    for s, r in lvr_rows(a.county, 'A', a.start, a.end):
        if r['鄉鎮市區'] != a.town or r.get('有無管理組織') != '有':
            continue
        if not any(t in r['建物型態'] for t in RES_TYPES):
            continue
        addr = re.sub(r'\d+樓.*$', '', r['土地位置建物門牌'])
        g = agg[addr]
        g['n'] += 1
        g['year'] = g['year'] or r.get('建築完成年月', '')[:-4]
        g['types'][r['建物型態']] += 1
        g['floors'][r['總樓層數']] += 1
    return [dict(source='實價登錄成屋', name='', address=k, households='', year=v['year'], status='已完工',
                 tel='', url='https://lvr.land.moi.gov.tw/',
                 note=f"{v['types'].most_common(1)[0][0]}，{v['floors'].most_common(1)[0][0]}，有管理組織，成交 {v['n']} 筆")
            for k, v in agg.items()]


def cmd_yellow(a):
    out, seen = [], set()
    for p in range(1, 300):
        url = f'https://www.iyp.com.tw/housing/apartment-management.html?category=&city={a.city}&page={p}'
        h = get(url)
        new = 0
        for m in re.finditer(r'<script type="application/ld\+json">\s*(\[.*?\])\s*</script>', h, re.S):
            try:
                arr = json.loads(m.group(1))
            except Exception:
                continue
            for x in arr:
                if x.get('@type') != 'LocalBusiness':
                    continue
                addr = x.get('location', {}).get('address', {}).get('streetAddress', '')
                k = (x.get('name'), x.get('telephone'))
                if k in seen:
                    continue
                seen.add(k)
                new += 1
                if a.town and a.town not in addr:
                    continue
                out.append(dict(source='黃頁', name=x.get('name', ''), address=addr, households='', year='',
                                status='有管委會', tel=x.get('telephone', ''),
                                url='https://www.iyp.com.tw' + x.get('url', ''), note=''))
        print('page', p, new, flush=True)
        if new == 0:
            break
        time.sleep(random.uniform(2, 4))
    return out


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)
    for name in ('presale', 'sold'):
        s = sub.add_parser(name)
        if name == 'presale':
            s.add_argument('--top-pct', type=float, default=20, help='每坪單價排前幾 %% 算「高級新建案」，預設 20')
        s.add_argument('--county', required=True)
        s.add_argument('--town', required=True)
        s.add_argument('--from', dest='start', default='110S1')
        s.add_argument('--to', dest='end')
        s.add_argument('--out', required=True)
    s = sub.add_parser('yellow')
    s.add_argument('--city', required=True, help='黃頁網址裡的縣市英文名，例如 Pingtung、Changhua')
    s.add_argument('--town', default='')
    s.add_argument('--out', required=True)
    a = ap.parse_args()
    out = {'presale': cmd_presale, 'sold': cmd_sold, 'yellow': cmd_yellow}[a.cmd](a)
    with open(a.out, 'w', newline='', encoding='utf-8-sig') as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(out)
    print(a.cmd, '筆數', len(out))


if __name__ == '__main__':
    main()
