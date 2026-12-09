"""B-STATION 실시간 자료 수집기.

모든 수집기는 (data, status) 를 돌려준다. status = {'src','ok','t','n','msg'}.
한 수집기가 실패해도 나머지는 계속 돈다(부분 장애 허용).
인증키는 환경변수(DATA_GO_KR_KEY, KMA_APIHUB_KEY)에서만 읽는다.
"""
import datetime as dt
import json, math, os, re, time, urllib.parse, urllib.request

KST = dt.timezone(dt.timedelta(hours=9))
UA = {'User-Agent': 'B-STATION/1.0 (Ulsan STS bunkering decision support)'}

SITE = dict(lat=35.395428, lon=129.41101, nx=104, ny=81)        # 벙커링정박지 E3 인근(시제품 기준점)
WAVE_PT = dict(lat=35.375, lon=129.458)                          # MFWAM 격자점(시제품과 동일)
BUOYS = {22483: '간절곶 파고부이', 22189: '울산 해양기상부이', 695851: '울산 조위관측소(항내)', 33016: '울산 표류부이'}
CURRENT_STN = {'16LTC14': '울산신항', '18LTC14': '대왕암남측'}
WARN_ZONE = '동해남부앞바다'
WARN_SUB = '울산'


def now_kst():
    return dt.datetime.now(KST)


def _key(name, fallback):
    v = os.environ.get(name)
    if v:
        return v.strip()
    p = os.path.expanduser(fallback)
    return open(p).read().strip() if os.path.exists(p) else None


# 같은 기관 서버에 동시에 너무 많이 붙으면(공공데이터포털은 해외 IP 동시 연결에 특히 느려진다) 전부 시간 초과가 난다.
# 기관(호스트)마다 동시 연결 수를 묶어 둔다.
import threading as _th
_HOST_LIMIT = {'apis.data.go.kr': 3, 'apihub.kma.go.kr': 4}
_HOST_SEM = {h: _th.BoundedSemaphore(n) for h, n in _HOST_LIMIT.items()}


def _get(url, params=None, key=None, keyname='serviceKey', timeout=40, retries=3, enc='utf-8'):
    host = urllib.parse.urlsplit(url).hostname or ''
    sem = _HOST_SEM.get(host)
    if sem is None:
        return _get1(url, params, key, keyname, timeout, retries, enc)
    with sem:
        return _get1(url, params, key, keyname, timeout, retries, enc)


def _get1(url, params=None, key=None, keyname='serviceKey', timeout=40, retries=3, enc='utf-8'):
    q = ''
    if key:
        q = keyname + '=' + (urllib.parse.quote(key, safe='') if keyname == 'serviceKey' else key)
    if params:
        q = (q + '&' if q else '') + urllib.parse.urlencode(params)
    full = url + ('?' + q if q else '')
    last = None
    for i in range(retries):
        try:
            with urllib.request.urlopen(urllib.request.Request(full, headers=UA), timeout=timeout) as r:
                return r.read().decode(enc, 'replace')
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(2 * (i + 1))
    raise RuntimeError(f'{type(last).__name__}: {last}'.replace(key or '\0', '***'))


def _st(src, ok, n=0, msg=''):
    return {'src': src, 'ok': ok, 't': now_kst().isoformat(timespec='minutes'), 'n': n, 'msg': msg[:200]}


def _f(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return None if x <= -90 else x


# ── 기상청 단기예보(5km 격자, 바람·파고) ─────────────────────────────
def kma_vilage(dgk):
    src = '기상청 단기예보'
    try:
        t = now_kst() - dt.timedelta(minutes=15)
        bases = [2, 5, 8, 11, 14, 17, 20, 23]
        h = max([b for b in bases if b <= t.hour], default=None)
        day = t if h is not None else t - dt.timedelta(days=1)
        h = 23 if h is None else h
        p = dict(pageNo=1, numOfRows=1200, dataType='JSON', base_date=day.strftime('%Y%m%d'), base_time=f'{h:02d}00', nx=SITE['nx'], ny=SITE['ny'])
        d = json.loads(_get('https://apis.data.go.kr/1360000/VilageFcstInfoService_2.0/getVilageFcst', p, dgk))
        if d['response']['header']['resultCode'] != '00':
            raise RuntimeError(d['response']['header']['resultMsg'])
        rows = {}
        for x in d['response']['body']['items']['item']:
            k = x['fcstDate'] + x['fcstTime']
            rows.setdefault(k, {})[x['category']] = x['fcstValue']
        out = []
        for k in sorted(rows):
            r = rows[k]
            out.append(dict(t=f'{k[:4]}-{k[4:6]}-{k[6:8]}T{k[8:10]}:00', ws=_f(r.get('WSD')), wd=_f(r.get('VEC')), hs=_f(r.get('WAV')), pop=_f(r.get('POP')), pty=r.get('PTY'), ta=_f(r.get('TMP'))))
        return {'base': f"{p['base_date']} {p['base_time']}", 'rows': out}, _st(src, True, len(out), f"발표 {p['base_date']} {p['base_time']}")
    except Exception as e:  # noqa: BLE001
        return None, _st(src, False, 0, str(e))


def kma_ultra(dgk):
    """초단기실황(현재 바람) + 초단기예보(6시간)."""
    src = '기상청 초단기실황·예보'
    try:
        t = now_kst() - dt.timedelta(minutes=45)
        base = t.strftime('%Y%m%d'), t.strftime('%H') + '00'
        p = dict(pageNo=1, numOfRows=100, dataType='JSON', base_date=base[0], base_time=base[1], nx=SITE['nx'], ny=SITE['ny'])
        n = json.loads(_get('https://apis.data.go.kr/1360000/VilageFcstInfoService_2.0/getUltraSrtNcst', p, dgk))
        ncst = {x['category']: _f(x['obsrValue']) for x in n['response']['body']['items']['item']}
        p2 = dict(p, base_time=t.strftime('%H') + '30', numOfRows=200)
        f = json.loads(_get('https://apis.data.go.kr/1360000/VilageFcstInfoService_2.0/getUltraSrtFcst', p2, dgk))
        rows = {}
        for x in f['response']['body']['items']['item']:
            k = x['fcstDate'] + x['fcstTime']
            rows.setdefault(k, {})[x['category']] = x['fcstValue']
        fc = [dict(t=f'{k[:4]}-{k[4:6]}-{k[6:8]}T{k[8:10]}:00', ws=_f(r.get('WSD')), wd=_f(r.get('VEC'))) for k, r in sorted(rows.items())]
        now = dict(t=f'{base[0][:4]}-{base[0][4:6]}-{base[0][6:]}T{base[1][:2]}:00', ws=ncst.get('WSD'), wd=ncst.get('VEC'), ta=ncst.get('T1H'), rn=ncst.get('RN1'))
        return {'now': now, 'rows': fc}, _st(src, True, len(fc) + 1, f'실황 {base[0]} {base[1]}')
    except Exception as e:  # noqa: BLE001
        return None, _st(src, False, 0, str(e))


# ── 기상특보(풍랑·강풍) ─────────────────────────────────────────
def kma_warning(dgk):
    src = '기상청 기상특보'
    try:
        d = json.loads(_get('https://apis.data.go.kr/1360000/WthrWrnInfoService/getPwnStatus', dict(pageNo=1, numOfRows=10, dataType='JSON'), dgk))
        it = d['response']['body']['items']['item'][0]
        t6, t7 = it.get('t6', ''), it.get('t7', '')
        active = []
        for line in t6.splitlines():
            m = re.match(r'\s*o\s*(강풍|풍랑)(주의보|경보)\s*:\s*(.*)', line)
            if m and _zone_hit(m.group(3)):
                active.append(m.group(1) + m.group(2))
        pre = []
        kind = None
        for line in t7.splitlines():
            m = re.match(r'\s*\(\d+\)\s*(\S+)\s*예비특보', line)
            if m:
                kind = m.group(1); continue
            m = re.match(r'\s*o\s*(\d+)월\s*(\d+)일\s*([^(]*)\((\d+)시~(\d+)시\)\s*:\s*(.*)', line)
            if m and kind in ('강풍', '풍랑') and _zone_hit(m.group(6)):
                pre.append(dict(kind=kind + ' 예비특보', mon=int(m.group(1)), day=int(m.group(2)), h0=int(m.group(4)), h1=int(m.group(5))))
        return {'tmFc': str(it.get('tmFc')), 'tmEf': str(it.get('tmEf')), 'active': active, 'pre': pre, 'zone': WARN_ZONE}, _st(src, True, len(active) + len(pre), f"발표 {it.get('tmFc')}")
    except Exception as e:  # noqa: BLE001
        return None, _st(src, False, 0, str(e))


def _zone_hit(txt):
    """'동해남부앞바다' 전체 또는 괄호 안 세부구역에 '울산' 포함 시 해당."""
    for m in re.finditer(WARN_ZONE + r'(\(([^)]*)\))?', txt):
        sub = m.group(2)
        if sub is None or WARN_SUB in sub:
            return True
    return False


# ── 기상청 API허브: 부이·등표 실측 ───────────────────────────────
def _parse_table(txt):
    rows = []
    for line in txt.splitlines():
        if not line or line.startswith('#'):
            continue
        rows.append([c.strip() for c in line.rstrip(',=').split(',')])
    return rows


def kma_sea_obs(hub, tm=None):
    src = '기상청 해양관측(부이·등표)'
    try:
        p = dict(stn=0, help=0)
        if tm:
            p['tm'] = tm
        txt = _get('https://apihub.kma.go.kr/api/typ01/url/sea_obs.php', p, hub, keyname='authKey', enc='cp949', timeout=15)
        if '"status"' in txt[:80]:
            raise RuntimeError(json.loads(txt)['result']['message'])
        out = {}
        for c in _parse_table(txt):
            if len(c) < 14:
                continue
            sid = int(c[2]) if c[2].isdigit() else None
            if sid not in BUOYS:
                continue
            t = c[1]
            out[str(sid)] = dict(name=BUOYS[sid], type=c[0], t=f'{t[:4]}-{t[4:6]}-{t[6:8]}T{t[8:10]}:{t[10:12]}', lon=_f(c[4]), lat=_f(c[5]),
                                 hs=_f(c[6]), wd=_f(c[7]), ws=_f(c[8]), gust=_f(c[9]), tw=_f(c[10]), ta=_f(c[11]), pa=_f(c[12]), hm=_f(c[13]))
        return out, _st(src, bool(out), len(out), ', '.join(v['name'] for v in out.values()))
    except Exception as e:  # noqa: BLE001
        return None, _st(src, False, 0, str(e))


def kma_buoy_series(hub, t1, t2, stn=22189):
    """해양기상부이 기간조회 — 파주기·파향 포함."""
    src = '기상청 해양기상부이(기간)'
    try:
        txt = _get('https://apihub.kma.go.kr/api/typ01/url/kma_buoy2.php', dict(tm1=t1, tm2=t2, stn=stn, help=0), hub, keyname='authKey', enc='cp949')
        if '"status"' in txt[:80]:
            raise RuntimeError(json.loads(txt)['result']['message'])
        rows = []
        for c in _parse_table(txt):
            if len(c) < 17:
                continue
            t = c[0]
            rows.append(dict(t=f'{t[:4]}-{t[4:6]}-{t[6:8]}T{t[8:10]}:{t[10:12]}', stn=int(c[1]), wd=_f(c[2]), ws=_f(c[3]), gust=_f(c[4]),
                             pa=_f(c[8]), ta=_f(c[10]), tw=_f(c[11]), hmax=_f(c[12]), hs=_f(c[13]), have=_f(c[14]), tp=_f(c[15]), wo=_f(c[16])))
        return rows, _st(src, bool(rows), len(rows), f'{t1}~{t2}')
    except Exception as e:  # noqa: BLE001
        return None, _st(src, False, 0, str(e))


# ── 국립해양조사원 조류예보 ───────────────────────────────────────
def khoa_current(dgk, days=3):
    src = '국립해양조사원 조류예보'
    try:
        out = {}
        for code, name in CURRENT_STN.items():
            rows = []
            for k in range(days):
                d = (now_kst() + dt.timedelta(days=k)).strftime('%Y%m%d')
                j = json.loads(_get('https://apis.data.go.kr/1192136/crntFcstTime/GetCrntFcstTimeApiService', dict(pageNo=1, numOfRows=100, type='json', obsCode=code, reqDate=d, min=60), dgk))
                for x in j['body']['items']['item']:
                    rows.append(dict(t=x['predcDt'].replace(' ', 'T'), dir=x['crdir'], v=_f(x['crsp'])))
            ext = json.loads(_get('https://apis.data.go.kr/1192136/crntFcstFldEbb/GetCrntFcstFldEbbApiService', dict(pageNo=1, numOfRows=10, type='json', obsCode=code), dgk))
            out[code] = dict(name=name, lat=_f(ext['body']['items']['item'][0]['lat']) if ext['body']['items']['item'] else None,
                             lon=_f(ext['body']['items']['item'][0]['lot']) if ext['body']['items']['item'] else None, rows=rows)
        return out, _st(src, True, sum(len(v['rows']) for v in out.values()), '울산신항·대왕암남측')
    except Exception as e:  # noqa: BLE001
        return None, _st(src, False, 0, str(e))


# ── 울산항만공사 AIS ─────────────────────────────────────────────
def upa_ais(dgk):
    src = '울산항만공사 선박위치(AIS)'
    try:
        j = json.loads(_get('https://apis.data.go.kr/B551938/VslPstnInfoService/getVslPstnInfo', dict(numOfRows=2000, pageNo=1, resultType='json'), dgk, timeout=60))
        items = j['response']['body']['items']['item']
        out = []
        for x in items:
            lat, lon = _f(x.get('lat')), _f(x.get('lot'))
            if lat is None or lon is None:
                continue
            out.append(dict(nm=(x.get('vslNm') or '').strip(), mmsi=x.get('mmsiNo'), imo=x.get('imoNo'), cs=x.get('callsgn'), lat=lat, lon=lon,
                            sog=_f(x.get('sog')), cog=_f(x.get('cog')), hdg=_f(x.get('hdgAng')), drft=_f(x.get('drft')), t=x.get('updtTm')))
        return out, _st(src, bool(out), len(out), f"전체 {j['response']['body'].get('totalCount')}척")
    except Exception as e:  # noqa: BLE001
        return None, _st(src, False, 0, str(e))


def upa_nvgt(dgk, callsigns=(), year=None, workers=6):
    """울산항만공사 관제기반 선박운항정보(15156628) — 호출부호·연도가 필수 입력(척별 조회).
    정박지에 있는 배들의 올해 관제 기록(입항·투묘·양묘·접안·출항, 정박지 이름·시각)을 받는다."""
    src = '울산항만공사 선박운항정보(관제 기록)'
    callsigns = [c for c in dict.fromkeys(callsigns) if c][:24]
    if not callsigns:
        return {}, _st(src, True, 0, '조회 대상(정박지 정지 선박) 없음')
    year = year or now_kst().year
    url = 'https://apis.data.go.kr/B551938/VslNvgtInfoService/getVtsBaseVslNvgtInfo'

    def one(cs):
        out = []
        for yr in (year, year - 1) if now_kst().month == 1 else (year,):
            try:
                j = json.loads(_get(url, dict(numOfRows=200, pageNo=1, resultType='json', callsgn=cs, ptentVtsYr=yr), dgk, retries=1, timeout=20))
            except Exception:  # noqa: BLE001
                continue
            body = (j.get('response') or {}).get('body') or {}
            it = (body.get('items') or {}).get('item') or []
            it = it if isinstance(it, list) else [it]
            # 쪽이 넘치면 마지막 쪽(최근 항차)만 더 받는다
            tot = int(body.get('totalCount') or 0)
            if tot > 200:
                try:
                    jj = json.loads(_get(url, dict(numOfRows=200, pageNo=(tot - 1) // 200 + 1, resultType='json', callsgn=cs, ptentVtsYr=yr), dgk, retries=1, timeout=20))
                    i2 = (((jj.get('response') or {}).get('body') or {}).get('items') or {}).get('item') or []
                    it += i2 if isinstance(i2, list) else [i2]
                except Exception:  # noqa: BLE001
                    pass
            out += [dict(vyg=r.get('vyg'), n=r.get('comCnt'), ev=r.get('ioprtVtsNm'), fac=r.get('fcltKornNm'), t=r.get('jobDt'),
                         ta=r.get('ptentDt'), td=r.get('dfptDt'), nm=r.get('vslKornNm') or r.get('vslEngNm')) for r in it]
        return cs, out
    try:
        import concurrent.futures as cf
        with cf.ThreadPoolExecutor(workers) as ex:
            res = dict(ex.map(one, callsigns))
        n_ok = sum(1 for v in res.values() if v)
        return res, _st(src, True, n_ok, f'정박 선박 {len(callsigns)}척 중 {n_ok}척 관제 기록')
    except Exception as e:  # noqa: BLE001
        return None, _st(src, False, 0, str(e))


# ── Open-Meteo 중기 예보(7일) ───────────────────────────────────
def openmeteo(days=7, past=2):
    src = 'Open-Meteo 중기예보(ECMWF·MFWAM)'
    try:
        a = json.loads(_get('https://api.open-meteo.com/v1/forecast', dict(latitude=SITE['lat'], longitude=SITE['lon'], hourly='wind_speed_10m,wind_direction_10m,wind_gusts_10m', wind_speed_unit='ms', models='ecmwf_ifs025', forecast_days=days, past_days=past, timezone='Asia/Seoul')))
        v = json.loads(_get('https://api.open-meteo.com/v1/forecast', dict(latitude=SITE['lat'], longitude=SITE['lon'], hourly='visibility', forecast_days=days, past_days=past, timezone='Asia/Seoul')))
        m = json.loads(_get('https://marine-api.open-meteo.com/v1/marine', dict(latitude=WAVE_PT['lat'], longitude=WAVE_PT['lon'], hourly='wave_height,wave_direction,wave_period,ocean_current_velocity,ocean_current_direction', forecast_days=days, past_days=past, timezone='Asia/Seoul')))
        ha, hv, hm = a['hourly'], v['hourly'], m['hourly']
        vis = dict(zip(hv['time'], hv['visibility'])); mar = {t: i for i, t in enumerate(hm['time'])}
        rows = []
        for i, t in enumerate(ha['time']):
            j = mar.get(t)
            rows.append(dict(t=t, ws=ha['wind_speed_10m'][i], wd=ha['wind_direction_10m'][i], gust=ha['wind_gusts_10m'][i], vis=vis.get(t),
                             hs=hm['wave_height'][j] if j is not None else None, wdir=hm['wave_direction'][j] if j is not None else None,
                             tm=hm['wave_period'][j] if j is not None else None,
                             cur=hm['ocean_current_velocity'][j] if j is not None else None, curd=hm['ocean_current_direction'][j] if j is not None else None))
        return rows, _st(src, True, len(rows), f'{days}일 + 지난 {past}일')
    except Exception as e:  # noqa: BLE001
        return None, _st(src, False, 0, str(e))


# ── 국립해양조사원 실측: 울산 조위관측소(10분 바람·조위·수온), 울산항 HF 레이더 해류 ──
def khoa_dt(dgk, code='DT_0020'):
    src = '국립해양조사원 울산 조위관측소'
    try:
        d = now_kst().strftime('%Y%m%d')
        j = json.loads(_get('https://apis.data.go.kr/1192136/dtRecent/GetDTRecentApiService', dict(type='json', obsCode=code, reqDate=d, min=10, numOfRows=12, pageNo=1), dgk))
        it = j['body']['items']['item']
        rows = [dict(t=x['obsrvnDt'][:16].replace(' ', 'T'), wd=_f(x.get('wndrct')), ws=_f(x.get('wspd')), gust=_f(x.get('maxMmntWspd')),
                     ta=_f(x.get('artmp')), pa=_f(x.get('atmpr')), tw=_f(x.get('wtem')), tide=_f(x.get('bscTdlvHgt')),
                     lat=_f(x.get('lat')), lon=_f(x.get('lot'))) for x in it]
        rows.sort(key=lambda r: r['t'])
        return rows, _st(src, bool(rows), len(rows), f"최신 {rows[-1]['t'][11:16]}" if rows else '')
    except Exception as e:  # noqa: BLE001
        return None, _st(src, False, 0, str(e))


def khoa_hf(dgk, code='HF_0063', lookback=8):
    """울산항 HF 레이더 표층 해류(실측). 제공 지연이 있어 최근 자료가 있는 시각까지 거슬러 찾는다."""
    src = '국립해양조사원 울산항 HF 레이더 해류'
    try:
        base = now_kst().replace(minute=0, second=0, microsecond=0)
        for back in range(0, lookback + 1):
            t = (base - dt.timedelta(hours=back)).strftime('%Y%m%d%H')
            j = json.loads(_get('https://apis.data.go.kr/1192136/hfCurrent/GetHFCurrentApiService', dict(type='json', obsCode=code, reqDate=t, numOfRows=300, pageNo=1), dgk, retries=2))
            if j.get('header', {}).get('resultCode') == '00':
                it = j['body']['items']['item']
                cells = [[round(float(x['lat']), 5), round(float(x['lot']), 5), _f(x.get('crdir')), _f(x.get('crsp'))] for x in it]
                ts = it[0]['obsrvnDt'][:16].replace(' ', 'T') if it else None
                return dict(t=ts, cells=cells), _st(src, True, len(cells), f'관측 {ts} (제공 지연 약 {back}시간)')
        raise RuntimeError(f'최근 {lookback}시간 자료 없음')
    except Exception as e:  # noqa: BLE001
        return None, _st(src, False, 0, str(e))


# ── 앙상블 예보(ECMWF ENS 51개: 바람·파랑) ──────────────────────
def ensemble(days=7):
    src = '앙상블 예보(ECMWF ENS 51개)'
    try:
        w = json.loads(_get('https://ensemble-api.open-meteo.com/v1/ensemble', dict(latitude=SITE['lat'], longitude=SITE['lon'], hourly='wind_speed_10m,wind_direction_10m', wind_speed_unit='ms', models='ecmwf_ifs025', forecast_days=days, timezone='Asia/Seoul'), timeout=60))
        m = json.loads(_get('https://marine-api.open-meteo.com/v1/marine', dict(latitude=WAVE_PT['lat'], longitude=WAVE_PT['lon'], hourly='wave_height,wave_direction,wave_period', models='ecmwf_wam025_ensemble', forecast_days=days, timezone='Asia/Seoul'), timeout=60))
        hw, hm = w['hourly'], m['hourly']

        def members(h, var):
            ks = [k for k in h if k == var or k.startswith(var + '_member')]
            ks.sort(key=lambda k: int(k.split('member')[1]) if 'member' in k else 0)
            return [h[k] for k in ks]
        ws, wd = members(hw, 'wind_speed_10m'), members(hw, 'wind_direction_10m')
        hs, hd, tm = members(hm, 'wave_height'), members(hm, 'wave_direction'), members(hm, 'wave_period')
        n = min(len(ws), len(hs), len(wd), len(hd), len(tm))
        out = dict(time=hw['time'], mtime=hm['time'], n=n, ws=ws[:n], wd=wd[:n], hs=hs[:n], hd=hd[:n], tm=tm[:n])
        return out, _st(src, n >= 20, n, f'구성원 {n}개 × {len(hw["time"])}시간')
    except Exception as e:  # noqa: BLE001
        return None, _st(src, False, 0, str(e))


# ── 선행시간별 과거 예보(검증용, ECMWF 바람) ─────────────────────
def previous_runs(days=30):
    src = '과거 예보 이력(ECMWF 1~5일 전)'
    try:
        var = ['wind_speed_10m'] + [f'wind_speed_10m_previous_day{d}' for d in range(1, 6)]
        j = json.loads(_get('https://previous-runs-api.open-meteo.com/v1/forecast', dict(latitude=SITE['lat'], longitude=SITE['lon'], hourly=','.join(var), wind_speed_unit='ms', models='ecmwf_ifs025', past_days=days, forecast_days=1, timezone='Asia/Seoul'), timeout=60))
        h = j['hourly']
        return {'time': h['time'], **{f'd{d}': h[f'wind_speed_10m_previous_day{d}'] for d in range(1, 6)}, 'd0': h['wind_speed_10m']}, _st(src, True, len(h['time']), f'지난 {days}일')
    except Exception as e:  # noqa: BLE001
        return None, _st(src, False, 0, str(e))


# ── 기상청 지역 파랑모델(RWW3) 소해구 예측 ─────────────────────────
# E3(35.395N,129.411E)가 든 소해구는 92-3이지만 연안 격자라 파고가 비어 있다(-999).
# 그래서 파고는 바깥 소해구 92-6(남쪽)·93-1(동쪽) 중 큰 값, 시정은 E3 소해구 92-3 값을 쓴다.
RWW3_WAVE = [(92, 6), (93, 1)]
RWW3_VIS = (92, 3)


def kma_rww3(hub, now=None, lead=72, step=3):
    src = '기상청 지역파랑모델(RWW3) 소해구'
    try:
        now = now or now_kst()
        utc = now.astimezone(dt.timezone.utc).replace(minute=0, second=0, microsecond=0, tzinfo=None)
        base = utc.replace(hour=0 if utc.hour < 12 else 12)
        cands = [base - dt.timedelta(hours=12 * i) for i in range(4)]
        url = 'https://apihub.kma.go.kr/api/typ06/url/marine_small_zone.php'
        zones = dict(Lzone='92,93', Szone='1,3,6', disp=0, help=0)

        def one(fc, ef):
            txt = _get(url, dict(tma_fc=fc.strftime('%Y%m%d%H'), tma_ef=ef.strftime('%Y%m%d%H'), **zones), hub, keyname='authKey',
                       enc='cp949', timeout=30, retries=2)
            if '"status"' in txt[:80]:
                raise RuntimeError(json.loads(txt)['result']['message'])
            out = {}
            for line in txt.splitlines():
                c = line.split()
                if len(c) < 18 or not c[0].isdigit():
                    continue
                out[(int(c[2]), int(c[3]))] = dict(hs=_f(c[12]), tp=_f(c[13]), wdir=_f(c[14]), ws=_f(c[15]), wd=_f(c[16]),
                                                   vis=(_f(c[17]) if _f(c[17]) and _f(c[17]) > 0 else None),
                                                   swell=(int(float(c[20])) if len(c) > 20 and float(c[20]) > 0 else None))
            return out
        fc = None
        for c in cands:
            try:
                if one(c, c + dt.timedelta(hours=step)):
                    fc = c
                    break
            except Exception:  # noqa: BLE001
                continue
        if fc is None:
            raise RuntimeError('최근 발표분 없음')
        import concurrent.futures as _cf

        def safe(ef):
            try:
                return ef, one(fc, ef)
            except Exception:  # noqa: BLE001
                return ef, None
        with _cf.ThreadPoolExecutor(6) as ex:
            got = sorted(ex.map(safe, [fc + dt.timedelta(hours=h) for h in range(0, lead + 1, step)]))
        rows = []
        for ef, z in got:
            if not z:
                continue
            wv = [z.get(k) for k in RWW3_WAVE if z.get(k) and z[k]['hs'] is not None]
            top = max(wv, key=lambda x: x['hs']) if wv else None
            vz = z.get(RWW3_VIS) or {}
            k = (ef + dt.timedelta(hours=9)).strftime('%Y-%m-%dT%H:00')
            rows.append(dict(t=k, hs=top['hs'] if top else None, tp=top['tp'] if top else None, wdir=top['wdir'] if top else None,
                             ws=top['ws'] if top else None, vis=vz.get('vis'), swell=max([x['swell'] or 0 for x in wv] or [0]) or None))
        fck = (fc + dt.timedelta(hours=9)).strftime('%Y-%m-%dT%H:00')
        return dict(fc=fck, rows=rows), _st(src, bool(rows), len(rows), f'발표 {fck} KST · 소해구 92-6/93-1(파고)·92-3(시정)')
    except Exception as e:  # noqa: BLE001
        return None, _st(src, False, 0, str(e))


# ── 기상청 지상관측(울산 152) 시간자료 — 실측 시정 ─────────────────
def kma_sfc_ulsan(hub, now=None, hours=6, stn=152):
    src = '기상청 지상관측 울산(152) 시정·바람'
    try:
        now = now or now_kst()
        t2 = now.replace(minute=0, second=0, microsecond=0)
        t1 = t2 - dt.timedelta(hours=hours)
        txt = _get('https://apihub.kma.go.kr/api/typ01/url/kma_sfctm3.php',
                   dict(tm1=t1.strftime('%Y%m%d%H%M'), tm2=t2.strftime('%Y%m%d%H%M'), stn=stn, help=0), hub, keyname='authKey', enc='cp949', timeout=30)
        if '"status"' in txt[:80]:
            raise RuntimeError(json.loads(txt)['result']['message'])
        rows = []
        for line in txt.splitlines():
            c = line.split()
            if len(c) < 33 or not c[0].isdigit():
                continue
            t = c[0]
            vs = _f(c[32])
            rows.append(dict(t=f'{t[:4]}-{t[4:6]}-{t[6:8]}T{t[8:10]}:{t[10:12]}', wd=_f(c[2]), ws=_f(c[3]), gust=_f(c[5]),
                             vis=vs * 10 if vs is not None else None))
        return rows, _st(src, bool(rows), len(rows), (f"최근 {rows[-1]['t'][11:16]} 시정 {rows[-1]['vis']:.0f}m" if rows and rows[-1]['vis'] is not None else ''))
    except Exception as e:  # noqa: BLE001
        return None, _st(src, False, 0, str(e))


# ── 기상청 고해상도 격자(500m) 지점 실황 — E3 시정·기온 ──────────────
def kma_grid_e3(hub, now=None):
    src = '기상청 500m 격자 실황(E3 지점)'
    try:
        now = now or now_kst()
        tm = now - dt.timedelta(minutes=15)
        tm = tm.replace(minute=tm.minute // 5 * 5, second=0, microsecond=0)
        txt = _get('https://apihub.kma.go.kr/api/typ01/url/sfc_nc_var.php',
                   dict(tm=tm.strftime('%Y%m%d%H%M'), lat=SITE['lat'], lon=SITE['lon'], obs='ws_10m,wd_10m,vs,ta', help=0), hub,
                   keyname='authKey', enc='cp949', timeout=25, retries=2)
        if '"status"' in txt[:80]:
            raise RuntimeError(json.loads(txt)['result']['message'])
        rows = []
        for line in txt.splitlines():
            c = [x.strip() for x in line.split(',')]
            if len(c) < 5 or not c[0].isdigit():
                continue
            t = c[0]
            vs = _f(c[3])
            rows.append(dict(t=f'{t[:4]}-{t[4:6]}-{t[6:8]}T{t[8:10]}:{t[10:12]}', ws=_f(c[1]), wd=_f(c[2]), vis=vs * 1000 if vs is not None else None, ta=_f(c[4])))
        return rows, _st(src, bool(rows), len(rows), (f"최근 {rows[-1]['t'][11:16]} 시정 {rows[-1]['vis']:.0f}m" if rows and rows[-1]['vis'] is not None else ''))
    except Exception as e:  # noqa: BLE001
        return None, _st(src, False, 0, str(e))


# ── 다중 물리모델 실시간 예보(하이브리드 L1) ─────────────────────────
WIND_MODELS = ['ecmwf_ifs025', 'gfs_seamless', 'icon_seamless', 'jma_seamless', 'meteofrance_seamless', 'ukmo_seamless']
WAVE_MODELS = ['meteofrance_wave', 'ecmwf_wam025', 'ncep_gfswave025', 'gwam']


def multi_models(days=7, wind_pt=None, wave_pt=None, src='다중 물리모델(바람 6·파고 4)'):
    sea_cell = wave_pt is not None   # 관측소 지점 조회는 전국 학습(hindcast_nation)과 같이 바다 격자 선택
    wind_pt = wind_pt or SITE; wave_pt = wave_pt or WAVE_PT
    try:
        w = json.loads(_get('https://api.open-meteo.com/v1/forecast', dict(
            latitude=wind_pt['lat'], longitude=wind_pt['lon'], hourly='wind_speed_10m,wind_direction_10m', models=','.join(WIND_MODELS),
            past_days=1, forecast_days=days, wind_speed_unit='ms', timezone='Asia/Seoul'), timeout=60))['hourly']
        m = json.loads(_get('https://marine-api.open-meteo.com/v1/marine', dict(
            latitude=wave_pt['lat'], longitude=wave_pt['lon'], hourly='wave_height,wave_direction', models=','.join(WAVE_MODELS),
            past_days=1, forecast_days=days, timezone='Asia/Seoul', **(dict(cell_selection='sea') if sea_cell else {})), timeout=60))['hourly']
        out = {}
        for i, t in enumerate(w['time']):
            out[t] = dict(wind={k: w.get(f'wind_speed_10m_{k}', [None] * (i + 1))[i] for k in WIND_MODELS},
                          wd=w.get('wind_direction_10m_ecmwf_ifs025', [None] * (i + 1))[i])
        for i, t in enumerate(m['time']):
            o = out.setdefault(t, dict(wind={}, wd=None))
            o['wave'] = {k: m.get(f'wave_height_{k}', [None] * (i + 1))[i] for k in WAVE_MODELS}
            o['wdir'] = m.get('wave_direction_meteofrance_wave', [None] * (i + 1))[i]
        nw = sum(any(v is not None for v in o['wind'].values()) for o in out.values())
        nv = sum(any(v is not None for v in (o.get('wave') or {}).values()) for o in out.values())
        return out, _st(src, nw > 0 and nv > 0, len(out), f'바람 {nw}시간·파고 {nv}시간')
    except Exception as e:  # noqa: BLE001
        return None, _st(src, False, 0, str(e))
