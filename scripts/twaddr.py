"""台灣地址、社區名稱、電話號碼的正規化與比對工具（只用標準函式庫）。"""
import re
import difflib

CN = {'○': '0', '〇': '0', '零': '0', '一': '1', '二': '2', '三': '3', '四': '4', '五': '5',
      '六': '6', '七': '7', '八': '8', '九': '9'}
FW = str.maketrans('０１２３４５６７８９－（）', '0123456789-()')
HAN = r'[一-鿿]'


def _cn2num(s):
    def conv(m):
        t = m.group(0)
        if all(c in CN for c in t):
            return ''.join(CN[c] for c in t)
        if '十' in t:
            a, _, b = t.partition('十')
            return str((int(CN.get(a, '1')) if a else 1) * 10 + (int(CN[b]) if b else 0))
        return t
    return re.sub(r'[零一二三四五六七八九十○〇]+(?=[段巷弄號之樓])', conv, s)


def norm_addr(a):
    """去掉郵遞區號、縣市、鄉鎮市區、村里、鄰，數字統一成半形阿拉伯數字。"""
    a = (a or '').translate(FW).replace('臺', '台').replace(' ', '')
    a = re.sub(r'^\d{3,6}', '', a)
    a = _cn2num(a)
    a = re.sub(rf'^{HAN}{{2}}[縣市](?={HAN}{{1,3}}[市鎮鄉區])', '', a)
    a = re.sub(rf'^{HAN}{{1,3}}[市鎮鄉區](?=.)', '', a)
    a = re.sub(rf'^{HAN}{{1,3}}[里村](?={HAN})', '', a)
    a = re.sub(r'\d+鄰', '', a)
    return a


def parse_addr(a):
    a = norm_addr(a)
    m = re.match(r'(.+?(?:路|街|大道|道))(\d+段)?(\d+巷)?(\d+弄)?(\d+)?', a)
    if not m:
        return None
    road = re.sub(rf'^.*?{HAN}[里村](?={HAN})', '', m.group(1)) or m.group(1)
    return dict(road=road, sec=m.group(2) or '', lane=m.group(3) or '', alley=m.group(4) or '',
                no=int(m.group(5)) if m.group(5) else None)


def addr_score(p, q):
    """3 = 門牌完全相同；2 = 同路同段同巷、門牌相差 ≤ 20；1 = 同路同段同巷；0 = 其他。"""
    if isinstance(p, str):
        p = parse_addr(p)
    if isinstance(q, str):
        q = parse_addr(q)
    if not p or not q:
        return 0
    if (p['road'], p['sec'], p['lane']) != (q['road'], q['sec'], q['lane']):
        return 0
    if p['no'] is not None and q['no'] is not None:
        if p['no'] == q['no'] and p['alley'] == q['alley']:
            return 3
        if abs(p['no'] - q['no']) <= 20:
            return 2
    return 1


STRIP = (r'公寓大廈|公寓大夏|管理委員會|管委會|管理中心|管理室|守衛室|社區|大樓|大廈|大夏|華廈|住戶|'
         r'\(.*?\)|（.*?）|第.期')


def core_name(name):
    n = re.sub(STRIP, '', (name or '').translate(FW))
    return re.sub(r'[\s・‧．.\-/]', '', n)


def name_sim(a, b):
    a, b = core_name(a), core_name(b)
    if not a or not b:
        return 0.0
    short, long_ = sorted((a, b), key=len)
    if len(short) >= 2 and short in long_ and len(short) / len(long_) >= 0.5:
        return 1.0  # 例：「幸福」與「大和幸福」算相同；但「公園」不等於「某某公園No2」
    return difflib.SequenceMatcher(None, a, b).ratio()


def town_in(address, town):
    """地址是否位於這個鄉鎮市區。town 可寫「〇〇市」或「〇〇」。"""
    if not town:
        return True
    core = re.sub(r'[市鎮鄉區]$', '', town)
    return bool(re.search(rf'{re.escape(core)}[市鎮鄉區]', (address or '').replace('臺', '台')))


def norm_tel(t):
    """統一成 0X-XXXX-XXXX／09XX-XXX-XXX 的樣子；認不得就原樣回傳。"""
    d = re.sub(r'\D', '', t or '')
    if d.startswith('886'):
        d = '0' + d[3:]
    if len(d) == 10 and d.startswith('09'):
        return f'{d[:4]}-{d[4:7]}-{d[7:]}'
    if len(d) == 10 and d.startswith('02'):
        return f'{d[:2]}-{d[2:6]}-{d[6:]}'
    if len(d) in (9, 10) and d.startswith('0'):
        area = 3 if d[:3] in ('037', '049', '082', '089', '0836') else 2
        return f'{d[:area]}-{d[area:-4]}-{d[-4:]}'
    return (t or '').strip()


def tel_key(t):
    d = re.sub(r'\D', '', t or '')
    return '0' + d[3:] if d.startswith('886') else d
