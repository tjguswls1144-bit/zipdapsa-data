"""공개 자료 → 앱에 넣는 homes.db(gzip). 사용: python tools/build_data.py <받은 폴더> <결과 homes.dat>"""
import csv, datetime, glob, gzip, hashlib, json, io, os, re, sqlite3, sys, zipfile
from collections import defaultdict
from multiprocessing import Pool
import numpy as np
from scipy.spatial import cKDTree

POI = ['초등학교', '중학교', '고등학교', '병원', '의원', '약국', '마트', '편의점', '지하철·기차역', '버스정류장', '공원']
# 주택 유형(비트). 앱의 Kind 와 같은 순서.
ONE, TWO, VILLA, OFFICE, APT, TOWN, HOUSE, COUNTRY = (1 << i for i in range(8))
FAR = 65535

def in_korea(x, y): return 124 < x < 132 and 33 < y < 39
def dedup_sido(s):  # '세종특별자치시 세종특별자치시 해밀동' → '세종특별자치시 해밀동'
    p = s.split()
    return ' '.join(p[1:] if len(p) > 1 and p[0] == p[1] else p)

def read_shops(args):
    path, name = args
    jib, road, conv = {}, {}, []
    with zipfile.ZipFile(path) as z, z.open(name) as f:
        r = csv.reader(io.TextIOWrapper(f, 'utf-8-sig', errors='replace'))
        h = {k: i for i, k in enumerate(next(r))}
        ji, ro, lo, la, cl, nm, br = (h[k] for k in ('지번주소', '도로명주소', '경도', '위도', '상권업종소분류명', '상호명', '지점명'))
        for c in r:
            try: x, y = float(c[lo]), float(c[la])
            except (ValueError, IndexError): continue
            if not in_korea(x, y): continue
            if c[ji]: jib.setdefault(dedup_sido(c[ji]), (x, y))
            if c[ro]: road.setdefault(dedup_sido(c[ro]), (x, y))
            if c[cl] == '편의점': conv.append((x, y, (c[nm] + ' ' + c[br]).strip()))
    return jib, road, conv

def rows_rt(path):
    t = open(path, encoding='cp949', errors='replace', newline='').read()
    i = t.index('"NO","시군구"')
    return csv.DictReader(io.StringIO(t[i:]))

def num(s):
    s = (s or '').replace(',', '').strip()
    try: return float(s)
    except ValueError: return 0.0

def split_no(a):  # '… 원리 산 1-10' → ('… 원리', 산여부, 1, 10)
    m = re.match(r'^(.*?)\s+(산\s*)?(\d+)(?:-(\d+))?$', a)
    return (m[1] + (' 산' if m[2] else ''), int(m[3]), int(m[4] or 0)) if m else None

class Geo:
    """주소 → 좌표와 정확도(0 번지 일치, 1 바로 옆 번지, 2 같은 길, 3 동네 중심)."""
    def __init__(s, jib, road):
        s.jib, s.road = jib, road
        s.jn, s.rn, dong = defaultdict(list), defaultdict(list), defaultdict(list)
        for src, dst in ((jib, s.jn), (road, s.rn)):
            for a, p in src.items():
                k = split_no(a)
                if k: dst[k[0]].append((k[1], k[2], p))
        for d in (s.jn, s.rn):
            for v in d.values(): v.sort()
        s.dong = {k: tuple(np.median(np.array([q[2] for q in v]), axis=0)) for k, v in s.jn.items() if ' 산' not in k}
        s.rmid = {k: s.mid(v) for k, v in s.rn.items()}
    @staticmethod
    def mid(v):
        m = np.median(np.array([q[2] for q in v]), axis=0)
        return min((q[2] for q in v), key=lambda p: (p[0]-m[0])**2 + (p[1]-m[1])**2)
    def find(s, dong, jibun, road):
        sgg = ' '.join(w for w in dong.split() if not re.search(r'(동|리|가|로)\d*$', w))
        ra = f'{sgg} {road}'.strip()
        exact = '*' not in jibun
        if exact and (p := s.jib.get(f'{dong} {jibun}')): return p, 0
        if (p := s.road.get(ra)): return p, 0
        k = split_no(ra)
        if k and k[0] in s.rn:
            b = min(s.rn[k[0]], key=lambda q: (abs(q[0]-k[1]), abs(q[1]-k[2])))
            if abs(b[0]-k[1]) <= 8: return b[2], 1
        j = split_no(f'{dong} {jibun}') if exact else None
        if j and j[0] in s.jn:
            b = min(s.jn[j[0]], key=lambda q: (abs(q[0]-j[1]), abs(q[1]-j[2])))
            if b[0] == j[1]: return b[2], 1
        if k and k[0] in s.rmid: return s.rmid[k[0]], 2
        if ra in s.rmid: return s.rmid[ra], 2
        return (s.dong[dong], 3) if dong in s.dong else (None, 9)

def xy(a):
    a = np.asarray(a, float).reshape(-1, 2); r = 6371008.8
    # 거리 계산용 3차원 좌표(위도에 따른 왜곡 없음)
    lo, la = np.radians(a[:, 0]), np.radians(a[:, 1])
    return np.c_[np.cos(la)*np.cos(lo), np.cos(la)*np.sin(lo), np.sin(la)] * r

def load_poi(d, conv):
    P = [[] for _ in POI]
    with zipfile.ZipFile(f'{d}/f15051059.bin') as z:
        for n in z.infolist():
            nm = n.filename if n.flag_bits & 0x800 else n.filename.encode('cp437').decode('cp949', 'replace')
            if not (nm.startswith('1.') or nm.startswith('2.')): continue
            for r in csv.DictReader(io.TextIOWrapper(z.open(n), 'cp949', errors='replace')):
                x, y, k = num(r['좌표(X)']), num(r['좌표(Y)']), r['종별코드명']
                if not in_korea(x, y): continue
                c = 5 if k == '약국' else 3 if k in ('상급종합', '종합병원', '병원') else 4 if k in ('의원', '치과의원', '한의원', '치과병원', '한방병원', '보건소', '보건지소', '보건의료원') else None
                if c is not None: P[c].append((x, y, r['요양기관명']))
    seen = set()
    for r in csv.reader(open(f'{d}/f15067528.bin', encoding='cp949', errors='replace', newline='')):
        if len(r) < 4: continue
        x, y = num(r[3]), num(r[2]); k = (r[1], round(x, 4), round(y, 4))
        if in_korea(x, y) and k not in seen: seen.add(k); P[9].append((x, y, r[1]))
    for l in open(f'{d}/osm.csv', encoding='utf-8'):
        p = l.rstrip('\n').split('|')
        if len(p) != 8: continue
        x, y, n = num(p[3]), num(p[2]), p[4]
        if not in_korea(x, y): continue
        if p[5] == 'school':
            for i in range(3):
                if POI[i] in n: P[i].append((x, y, n)); break
        elif p[6] in ('supermarket', 'mall'): P[6].append((x, y, n or '마트'))
        elif p[7] == 'park': P[10].append((x, y, n))
    st = set()
    for l in list(open(f'{d}/st.csv', encoding='utf-8'))[1:]:
        p = l.rstrip('\n').split('|')
        if len(p) != 8: continue
        x, y, n = num(p[3]), num(p[2]), p[5] or p[4]; k = (n, round(x, 2), round(y, 2))
        if n and in_korea(x, y) and k not in st:
            st.add(k); P[8].append((x, y, n if n.endswith('역') else n + '역'))
    P[7] = conv
    return P

def kinds(t, dong, name, area, rent, single):
    k = {'A': APT, 'B': VILLA, 'C': HOUSE, 'D': OFFICE}[t]
    if t != 'A' and not single and area > 0 and (t != 'C' or rent):
        if area <= 33: k |= ONE
        elif area <= 60: k |= TWO
    if t == 'B' and re.search('타운하우스|테라스', name): k |= TOWN
    if t == 'C' and re.search(r'(읍|면)( |$)', dong) and not (rent and area <= 60): k |= COUNTRY
    return k

def main(d, out):
    with zipfile.ZipFile(f'{d}/f15083033.bin') as z:
        jobs = [(f'{d}/f15083033.bin', i) for i in sorted(z.infolist(), key=lambda i: -i.file_size) if i.file_size > 10**6]
    jib, road, conv = {}, {}, []
    with Pool(min(8, os.cpu_count())) as p:
        for a, b, c in p.imap_unordered(read_shops, jobs): jib.update(a); road.update(b); conv += c
    print('지번', len(jib), '도로명', len(road), '편의점', len(conv), flush=True)
    geo = Geo(jib, road)
    places, deals, cancel = {}, [], 0
    prec = defaultdict(lambda: [0]*10)
    for f in sorted(glob.glob(f'{d}/rt_*.csv')):
        t, rent = os.path.basename(f)[3], os.path.basename(f)[4] == '2'
        for r in rows_rt(f):
            if (r.get('해제사유발생일') or '-').strip() not in ('-', ''): cancel += 1; continue
            dong, jibun, rd = dedup_sido(r['시군구']), r['번지'].strip(), r['도로명'].strip()
            rd = '' if rd == '-' else rd
            name = (r.get('단지명') or r.get('건물명') or '').strip()
            if name.startswith('('): name = ''
            built = int(num(r['건축년도']))
            area = num(r.get('전용면적(㎡)') or r.get('계약면적(㎡)') or r.get('연면적(㎡)'))
            key = (t, dong, jibun, rd if '*' in jibun else '', name, built)
            pid = places.get(key)
            if pid is None:
                p, q = geo.find(dong, jibun, rd); prec[t][q] += 1
                pid = places[key] = [len(places) + 1, p, q, rd]
            if not pid[1]: continue
            dep, mon = (num(r['보증금(만원)']), num(r['월세금(만원)'])) if rent else (num(r['거래금액(만원)']), 0)
            tr = 0 if not rent else 1 if mon == 0 else 3 if dep > mon * 240 else 2
            deals.append((pid[0], tr, kinds(t, dong, name, area, rent, r.get('주택유형') == '단독' and not rent), round(area*100), int(num(r.get('층'))),
                          int(dep), int(mon), int(r['계약년월'] + r['계약일'].zfill(2)), 1 if r.get('계약구분') == '갱신' else 0))
    print('해제 제외', cancel, '건물', len(places), '거래', len(deals))
    for t in prec: print(t, '번지일치/옆/길/동/실패', [prec[t][i] for i in (0, 1, 2, 3, 9)])
    assert len(deals) > 100_000 and len(jib) > 500_000, '자료가 너무 적음: 받기에 실패했을 수 있음'
    P = load_poi(d, conv)
    assert all(len(p) > 500 for p in P), '주변시설 자료가 비었음'
    print({n: len(p) for n, p in zip(POI, P)}, flush=True)
    items = [(k, v) for k, v in places.items() if v[1]]
    q = xy([v[1] for _, v in items])
    dist = np.stack([np.minimum(cKDTree(xy([(a[0], a[1]) for a in p])).query(q)[0], FAR) for p in P], 1).round().astype(int)
    tmp = out + '.tmp'
    if os.path.exists(tmp): os.remove(tmp)
    db = sqlite3.connect(tmp)
    db.executescript('''PRAGMA page_size=4096; PRAGMA journal_mode=OFF;
      CREATE TABLE region(id INTEGER PRIMARY KEY, name TEXT, sido TEXT, sgg TEXT, dong TEXT, lat INT, lng INT, n INT);
      CREATE TABLE place(id INTEGER PRIMARY KEY, src TEXT, region INT, name TEXT, jibun TEXT, road TEXT, built INT, lat INT, lng INT, prec INT, %s);
      CREATE TABLE deal(place INT, trade INT, kind INT, area INT, floor INT, price INT, rent INT, day INT, renew INT);
      CREATE TABLE poi(cat INT, cell INT, lat INT, lng INT, name TEXT);
      CREATE TABLE meta(k TEXT PRIMARY KEY, v TEXT);''' % ','.join(f'd{i} INT' for i in range(len(POI))))
    reg, cnt = {}, defaultdict(int)
    used = {x[0] for x in deals}; byid = {v[0]: k[1] for k, v in places.items()}
    for x in deals: cnt[byid[x[0]]] += 1
    pts = defaultdict(list)
    for k, v in items: pts[k[1]].append(v[1])
    for i, dn in enumerate(sorted(pts), 1):
        w = dn.split(); j = next((n for n in range(1, len(w)) if re.search(r'(동|읍|면|가|로)\d*$', w[n])), len(w) - 1) if len(w) > 1 else 0
        m = np.median(np.array(pts[dn]), axis=0); reg[dn] = i
        db.execute('INSERT INTO region VALUES(?,?,?,?,?,?,?,?)', (i, dn, w[0], ' '.join(w[1:j]), ' '.join(w[j:]), round(m[1]*1e6), round(m[0]*1e6), cnt[dn]))
    db.executemany(f'INSERT INTO place VALUES({",".join("?"*(10+len(POI)))})',
        ((v[0], k[0], reg[k[1]], k[4], k[2], v[3], k[5], round(v[1][1]*1e6), round(v[1][0]*1e6), v[2], *map(int, dist[i])) for i, (k, v) in enumerate(items) if v[0] in used))
    deals.sort(key=lambda x: (x[0], -x[7]))
    db.executemany('INSERT INTO deal VALUES(?,?,?,?,?,?,?,?,?)', deals)
    # cell = 위도 0.01도 × 경도 0.01도 칸 (약 1km)
    poi = sorted((c, int(a[1]*100)*100000 + int(a[0]*100), round(a[1]*1e6), round(a[0]*1e6), a[2]) for c, p in enumerate(P) for a in p)
    db.executemany('INSERT INTO poi VALUES(?,?,?,?,?)', poi)
    days = [x[7] for x in deals]
    made = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=9)).strftime('%Y%m%d')
    db.executemany('INSERT INTO meta VALUES(?,?)', [('from', str(min(days))), ('to', str(max(days))), ('deals', str(len(deals))), ('made', made), ('schema', '1')])
    db.executescript('''CREATE INDEX i_place_geo ON place(lat, lng); CREATE INDEX i_place_reg ON place(region);
      CREATE INDEX i_deal ON deal(place); CREATE INDEX i_poi ON poi(cell, cat); ANALYZE;''')
    db.commit(); db.execute('VACUUM'); db.close()
    raw = open(tmp, 'rb').read(); os.remove(tmp)
    with open(out, 'wb') as f, gzip.GzipFile('', 'wb', 9, f, mtime=0) as g: g.write(raw)
    dat = open(out, 'rb').read()
    json.dump({'schema': 1, 'made': int(made), 'deals': len(deals), 'sha256': hashlib.sha256(dat).hexdigest()}, open(os.path.join(os.path.dirname(out), 'latest.json'), 'w'))
    print('원본', len(raw)//2**20, 'MB → 압축', os.path.getsize(out)//2**20, 'MB')

if __name__ == '__main__': main(*sys.argv[1:3])
