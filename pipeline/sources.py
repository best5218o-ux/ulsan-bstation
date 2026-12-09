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
BUOYS = {22483: '간절곶 파고부이', 22189: '울산 해양기상부이', 695851: '울산 등표', 33016: '울산 표류부이'}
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


def _get(url, params=None, key=None, keyname='serviceKey', timeout=40, retries=3, enc='utf-8'):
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


def upa_nvgt(dgk):
    src = '울산항만공사 선박운항정보'
    try:
        txt = _get('https://apis.data.go.kr/B551938/VslNvgtInfoService/getVtsBaseVslNvgtInfo', dict(numOfRows=500, pageNo=1, resultType='json'), dgk, retries=2)
        j = json.loads(txt)
        if 'OpenAPI_ServiceResponse' in j:
            raise RuntimeError('제공기관 응답 오류 ' + j['OpenAPI_ServiceResponse']['cmmMsgHeader'].get('returnReasonCode', ''))
        items = j['response']['body']['items']['item']
        return items, _st(src, True, len(items))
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
