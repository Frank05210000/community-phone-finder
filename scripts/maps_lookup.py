"""步驟 3、5：用 Playwright 查 Google 地圖。

  --mode name   用社區名稱找地點（輸入欄位: id, name, town，可另有 registry_name）
  --mode phone  用電話號碼反查掛在哪些地點（輸入欄位: tel）

用法:
  python maps_lookup.py --mode name  --input targets.csv --out maps_name.jsonl  --region 〇〇縣 [--limit N]
  python maps_lookup.py --mode phone --input tels.csv    --out maps_phone.jsonl [--limit N]

需要: pip install playwright && playwright install chromium
已查過的會跳過，可以中斷後再跑。查詢之間會隨機等待幾秒，請不要改成平行大量查詢。
Google 地圖的頁面結構偶爾會改；若結果突然全空，先用瀏覽器看一筆，再更新下面的 CSS 選擇器。
"""
import argparse
import csv
import json
import random
import time
import urllib.parse

SEL_TITLE = 'h1.DUwDvf'
SEL_LIST = 'a.hfpxzc'
SEL_EMPTY = 'div.Q2vNVc'
RES = ('公寓', '大廈', '社區', '管理', '住宅', '大樓', '華廈')


def read_place(page):
    def txt(sel, attr=None):
        el = page.query_selector(sel)
        if not el:
            return None
        return el.get_attribute(attr) if attr else el.inner_text().strip()
    addr = txt('button[data-item-id="address"]', 'aria-label') or ''
    phone = txt('button[data-item-id^="phone:tel:"]', 'aria-label') or ''
    return dict(name=txt(SEL_TITLE), category=txt('button[jsaction*="category"]'),
                address=addr.split(':', 1)[-1].strip() or None,
                phone=phone.split(':', 1)[-1].strip() or None,
                url=page.url.split('?')[0])


def search(page, q, max_results):
    page.goto('https://www.google.com/maps/search/' + urllib.parse.quote(q) + '?hl=zh-TW', timeout=45000)
    try:
        page.wait_for_selector(f'{SEL_TITLE}, {SEL_LIST}, {SEL_EMPTY}', timeout=8000)
    except Exception:
        return []
    time.sleep(1.5)
    if page.query_selector(SEL_TITLE):
        return [read_place(page)]
    links = [x.get_attribute('href') for x in page.query_selector_all(SEL_LIST)][:max_results]
    out = []
    for href in links:
        page.goto(href, timeout=45000)
        try:
            page.wait_for_selector(SEL_TITLE, timeout=10000)
            time.sleep(1)
            out.append(read_place(page))
        except Exception:
            pass
        time.sleep(random.uniform(1, 2))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--mode', choices=['name', 'phone'], required=True)
    ap.add_argument('--input', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--region', default='', help='加在查詢後面的縣市，例如「〇〇縣」')
    ap.add_argument('--limit', type=int)
    ap.add_argument('--headed', action='store_true', help='顯示瀏覽器視窗')
    a = ap.parse_args()

    from playwright.sync_api import sync_playwright

    done = set()
    try:
        for line in open(a.out, encoding='utf-8'):
            d = json.loads(line)
            done.add(d['query'])
    except FileNotFoundError:
        pass

    rows = list(csv.DictReader(open(a.input, encoding='utf-8-sig')))
    jobs = []  # (id, query, group)
    if a.mode == 'name':
        rows.sort(key=lambda r: -float(r.get('households') or 0))  # 戶數多的先查
        for r in rows:
            qs = [f"{r['name']} {a.region}{r.get('town', '')}".strip()]
            if r.get('registry_name') and r['registry_name'] != r['name']:
                qs.append(f"{r['registry_name']} {a.region}{r.get('town', '')}".strip())
            jobs.append((r['id'], qs))
    else:
        seen = []
        for r in rows:
            if r.get('tel') and r['tel'] not in seen:
                seen.append(r['tel'])
        jobs = [('', [t]) for t in seen]
    max_results = 2 if a.mode == 'name' else 4

    n = 0
    with sync_playwright() as p, open(a.out, 'a', encoding='utf-8') as f:
        b = p.chromium.launch(headless=not a.headed)
        page = b.new_context(locale='zh-TW', viewport={'width': 1280, 'height': 900}).new_page()
        for rid, qs in jobs:
            for q in qs:
                if q in done:
                    continue
                if a.limit is not None and n >= a.limit:
                    break
                try:
                    res, err = search(page, q, max_results), None
                except Exception as e:
                    res, err = [], str(e)[:200]
                rec = dict(id=rid, query=q, results=res, error=err)
                if a.mode == 'phone':
                    rec['tel'] = q
                f.write(json.dumps(rec, ensure_ascii=False) + '\n')
                f.flush()
                n += 1
                print(n, q, [(x.get('name'), x.get('phone')) for x in res], err or '', flush=True)
                time.sleep(random.uniform(2, 4))
                # 名稱查詢：已找到有電話的住宅類地點，就不用再用名冊名稱查
                if a.mode == 'name' and any(x.get('phone') and any(k in (x.get('category') or '') for k in RES)
                                            for x in res):
                    break
        b.close()
    print('本次查詢', n)


if __name__ == '__main__':
    main()
