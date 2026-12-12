"""B-SLOT 실시간 판 — 매시 실행. 출력 ops/slot/live.json
1) 기상청 특보(울산앞바다 S1131100, 풍랑 V·태풍 T): 지금 발효 중인 주의보 이상, 예비특보(발효 예정 시각)
2) 해양수산부 선박입출항(15006353, 울산 820) 최근 15일(입항일 기준): 지금 선석·정박지에 있는 선박과 출항 예정 시각
키는 환경변수(KMA_APIHUB_KEY, DATA_GO_KR_KEY)에서만 읽는다."""
import os, json, time, datetime as dt, urllib.parse, urllib.request, xml.etree.ElementTree as ET

KST = dt.timezone(dt.timedelta(hours=9))
NOW = dt.datetime.now(KST)
OUT = os.path.join(os.path.dirname(__file__), '..', 'ops', 'slot', 'live.json')


def get(url, enc='utf-8', tries=4):
    for i in range(tries):
        try:
            return urllib.request.urlopen(url, timeout=60).read().decode(enc, 'ignore')
        except Exception:
            time.sleep(4 * (i + 1))
    return ''


def warnings():
    k = os.environ.get('KMA_APIHUB_KEY', '')
    if not k:
        return dict(ok=False, note='키 없음')
    rows = []
    for w in ('V', 'T'):
        q = urllib.parse.urlencode(dict(wrn=w, reg='S1131100', tmfc1=(NOW - dt.timedelta(days=7)).strftime('%Y%m%d%H%M'),
                                        tmfc2=NOW.strftime('%Y%m%d%H%M'), disp=1, help=0, authKey=k))
        t = get('https://apihub.kma.go.kr/api/typ01/url/wrn_met_data.php?' + q, 'cp949')
        for ln in t.splitlines():
            if ln.startswith('#') or ',' not in ln:
                continue
            c = [x.strip() for x in ln.split(',')]
            if len(c) > 7 and c[4] == 'S1131100':
                rows.append(dict(fc=c[0], ef=c[1], wrn=c[5], lvl=c[6], cmd=c[7]))
    rows.sort(key=lambda r: (r['ef'], r['fc']))
    on, pre, lv = {}, {}, {}
    P = lambda s: dt.datetime.strptime(s, '%Y%m%d%H%M').replace(tzinfo=KST)
    for r in rows:
        key = r['wrn']
        if r['lvl'] in ('2', '3'):
            if r['cmd'] in ('1', '2', '5', '6'):
                on.setdefault(key, P(r['ef']))
                lv[key] = r['lvl']          # 2 주의보 · 3 경보(가장 최근 발표 단계)
                pre.pop(key, None)
            elif r['cmd'] in ('3', '4', '7'):
                on.pop(key, None)
                lv.pop(key, None)
        elif r['lvl'] == '1':          # 예비특보: 발효 예정 시각
            if r['cmd'] in ('1', '2', '5', '6'):
                pre[key] = P(r['ef'])
            else:
                pre.pop(key, None)
    name = {'V': '풍랑', 'T': '태풍'}
    active = [dict(kind=name[k], level='경보' if lv.get(k) == '3' else '주의보', since=v.isoformat()) for k, v in on.items() if v <= NOW]
    future = [dict(kind=name[k], at=v.isoformat()) for k, v in on.items() if v > NOW]
    future += [dict(kind=name[k] + '(예비)', at=v.isoformat()) for k, v in pre.items() if v > NOW - dt.timedelta(hours=1)]
    return dict(ok=bool(rows) or True, active=active, upcoming=future, rows=len(rows))


def buoy():
    k = os.environ.get('KMA_APIHUB_KEY', '')
    q = urllib.parse.urlencode(dict(tm1=(NOW - dt.timedelta(hours=12)).strftime('%Y%m%d%H%M'), tm2=NOW.strftime('%Y%m%d%H%M'),
                                    stn=22189, help=0, authKey=k))
    t = get('https://apihub.kma.go.kr/api/typ01/url/kma_buoy2.php?' + q, 'cp949')
    out = []
    for ln in t.splitlines():
        if ln.startswith('#') or ',' not in ln:
            continue
        c = [x.strip() for x in ln.split(',')]
        try:
            f = lambda v: (float(v) if v and float(v) > -90 else None)
            out.append(dict(t=c[0], ws=f(c[3]), gust=f(c[4]), hs=f(c[13])))
        except (ValueError, IndexError):
            pass
    return out[-24:]


def calls():
    k = os.environ.get('DATA_GO_KR_KEY', '')
    if not k:
        return dict(ok=False, note='키 없음')
    U = 'https://apis.data.go.kr/1192000/VsslEtrynd5/Info5'
    ships = {}
    for back in range(14, -1, -1):
        d = (NOW - dt.timedelta(days=back)).strftime('%Y%m%d')
        page = 1
        while True:
            q = urllib.parse.urlencode(dict(serviceKey=k, prtAgCd='820', sde=d, ede=d, numOfRows=500, pageNo=page))
            x = get(U + '?' + q)
            if not x:
                break
            try:
                root = ET.fromstring(x)
            except ET.ParseError:
                break
            items = root.findall('.//item')
            for it in items:
                v = {c.tag: (c.text or '') for c in it if len(c) == 0}
                dl = it.find('details')
                det = [{c.tag: (c.text or '') for c in dd} for dd in dl] if dl is not None else []
                key = v.get('clsgn', '') + '|' + v.get('etryptYear', '') + v.get('etryptCo', '')
                ships[key] = dict(v=v, d=det)
            tot = int((root.findtext('.//totalCount') or '0') or 0)
            if page * 500 >= tot or not items:
                break
            page += 1
    return ships


def occupancy(ships):
    here = []
    for key, s in ships.items():
        v, det = s['v'], s['d']
        ev = []
        for d in det:
            t = d.get('etryptDt') or d.get('tkoffDt') or ''
            if t:
                ev.append((t, d))
        if not ev:
            continue
        ev.sort(key=lambda e: e[0])
        last_t, last = ev[-1]
        if last.get('etryndNm') == '출항':
            continue
        fac = last.get('laidupFcltyNm', '')
        try:
            arr = dt.datetime.fromisoformat(last_t)
        except ValueError:
            continue
        if NOW - arr > dt.timedelta(days=20):
            continue
        dep = last.get('tkoffPrrrnDt', '')
        here.append(dict(ship=v.get('vsslNm', ''), kind=v.get('vsslKndNm', ''), nat=v.get('vsslNltyNm', ''),
                         purpose=v.get('etryptPurpsNm', ''), gt=int(float(last.get('intrlGrtg') or last.get('grtg') or 0)),
                         fac=fac, since=arr.isoformat(), planned_dep=dep))
    here.sort(key=lambda r: r['fac'])
    return here


if __name__ == '__main__':
    w = warnings()
    try:
        occ = occupancy(calls())
    except Exception as e:
        occ = []
        w['calls_err'] = str(e)[:200]
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump(dict(updated=NOW.isoformat(timespec='minutes'), warn=w, buoy=buoy(), here=occ), open(OUT, 'w'), ensure_ascii=False, indent=0)
    print('특보', w.get('active'), '예정', w.get('upcoming'), '재항', len(occ))
