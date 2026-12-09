"""B-STATION 운영 주기 실행: 수집 → 품질검사 → 융합 → 판정 → 게시 → 기록.

python3 pipeline/run.py            # ops/data/live.json, archive 갱신
환경변수 DATA_GO_KR_KEY, KMA_APIHUB_KEY 필요(없으면 해당 수집만 실패로 표시하고 계속).
"""
import concurrent.futures as cf
import datetime as dt
import json, os, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import engine as E   # noqa: E402
import sources as S  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
OUT = os.path.join(ROOT, 'ops', 'data')
ARC = os.path.join(OUT, 'archive')
ANCH = json.load(open(os.path.join(os.path.dirname(__file__), 'anchors.json')))
FRESH_MIN = 90                      # 실측 자료 유효 시간(분)
SPAN_PAST, SPAN_FUT = 48, 168


def jload(p, d):
    try:
        return json.load(open(p))
    except Exception:  # noqa: BLE001
        return d


def jsave(p, o):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + '.tmp'
    json.dump(o, open(tmp, 'w'), ensure_ascii=False, separators=(',', ':'))
    os.replace(tmp, p)


def pip(lat, lon, poly):
    inside = False
    n = len(poly)
    for i in range(n):
        y1, x1 = poly[i]; y2, x2 = poly[(i + 1) % n]
        if (y1 > lat) != (y2 > lat) and lon < (x2 - x1) * (lat - y1) / (y2 - y1 + 1e-12) + x1:
            inside = not inside
    return inside


def anchorage_of(lat, lon):
    for p in ANCH['poly']:
        if pip(lat, lon, p['p']):
            return p['n']
    for c in ANCH['circ']:
        if c.get('r'):
            dy = (lat - c['c'][0]) * 111320; dx = (lon - c['c'][1]) * 111320 * 0.8152
            if dx * dx + dy * dy <= c['r'] ** 2:
                return c['n']
    return None


def age_min(tstr, now):
    try:
        t = dt.datetime.fromisoformat(tstr[:16]).replace(tzinfo=S.KST)
        return (now - t).total_seconds() / 60
    except Exception:  # noqa: BLE001
        return None


def main():
    t0 = time.time()
    now = S.now_kst()
    dgk = S._key('DATA_GO_KR_KEY', '~/.dgk_none') or S._key('DATA_GO_KR_KEY', '/home/claude/.dgk')
    hub = S._key('KMA_APIHUB_KEY', '~/.kmak_none') or S._key('KMA_APIHUB_KEY', '/home/claude/.kmak')
    jobs = {
        'vil': lambda: S.kma_vilage(dgk), 'ultra': lambda: S.kma_ultra(dgk), 'warn': lambda: S.kma_warning(dgk),
        'sea': lambda: S.kma_sea_obs(hub), 'cur': lambda: S.khoa_current(dgk, 3), 'ais': lambda: S.upa_ais(dgk),
        'nvgt': lambda: S.upa_nvgt(dgk), 'om': lambda: S.openmeteo(7, 2),
        'buoy': lambda: S.kma_buoy_series(hub, (now - dt.timedelta(hours=3)).strftime('%Y%m%d%H%M'), now.strftime('%Y%m%d%H%M')),
    }
    res, status = {}, []
    with cf.ThreadPoolExecutor(6) as ex:
        fut = {ex.submit(f): k for k, f in jobs.items()}
        for f in cf.as_completed(fut):
            k = fut[f]
            try:
                res[k], st = f.result()
            except Exception as e:  # noqa: BLE001
                res[k], st = None, S._st(k, False, 0, str(e))
            st['key'] = k
            status.append(st)
    order = list(jobs)
    status.sort(key=lambda s: order.index(s['key']))

    # ── 기록(아카이브): 실측·모델 시간 자료 ─────────────────────
    obs_db = jload(os.path.join(ARC, 'obs_hourly.json'), {})
    mod_db = jload(os.path.join(ARC, 'model_hourly.json'), {})
    sea = res.get('sea') or {}
    for sid, v in sea.items():
        k = v['t'][:13] + ':00'
        obs_db.setdefault(k, {})[sid] = {f: v[f] for f in ('t', 'hs', 'ws', 'wd', 'gust') if v.get(f) is not None}
    for r in (res.get('om') or []):
        if E.parse_t(r['t']) <= now.replace(tzinfo=None):
            mod_db.setdefault(r['t'], {})['om'] = r['hs']
    vil = (res.get('vil') or {}).get('rows', [])
    for r in vil:
        # 가장 최근 발표의 해당 시각 값(선행시간 짧은 것)을 유지
        if r['hs'] is not None and E.parse_t(r['t']) <= (now + dt.timedelta(hours=3)).replace(tzinfo=None):
            mod_db.setdefault(r['t'], {})['kma'] = r['hs']
    cut = (now - dt.timedelta(days=90)).strftime('%Y-%m-%dT%H:00')
    obs_db = {k: v for k, v in obs_db.items() if k >= cut}
    mod_db = {k: v for k, v in mod_db.items() if k >= cut}
    jsave(os.path.join(ARC, 'obs_hourly.json'), obs_db)
    jsave(os.path.join(ARC, 'model_hourly.json'), mod_db)

    # ── 실측 대비 모델 파고 보정(최근 14일 간절곶) ───────────────
    cut14 = (now - dt.timedelta(days=14)).strftime('%Y-%m-%dT%H:00')
    pairs = [((obs_db[k].get('22483') or {}).get('hs'), mod_db[k].get('om')) for k in sorted(mod_db) if k >= cut14 and k in obs_db]
    fac, nfac = E.hs_correction(pairs)
    cut30 = (now - dt.timedelta(days=30)).strftime('%Y-%m-%dT%H:00')
    keys30 = [k for k in sorted(mod_db) if k >= cut30 and k in obs_db]
    vpairs = [dict(t=k, obs=(obs_db[k].get('22483') or {}).get('hs'), om=mod_db[k].get('om'), kma=mod_db[k].get('kma'),
                   off=(obs_db[k].get('22189') or {}).get('hs')) for k in keys30]
    val = dict(
        station='간절곶 파고부이(22483)', factor=round(fac, 3), n_factor=nfac,
        raw=E.stats([(p['obs'], p['om']) for p in vpairs]),
        corrected=E.stats([(p['obs'], p['om'] * fac if p['om'] is not None else None) for p in vpairs]),
        kma=E.stats([(p['obs'], p['kma']) for p in vpairs]),
        series=[[p['t'][5:13], p['obs'], p['om'], p['kma'], p['off']] for p in vpairs])

    # ── 융합 시간축 ──────────────────────────────────────────
    base = now.replace(minute=0, second=0, microsecond=0, tzinfo=None)
    hours = [base + dt.timedelta(hours=i) for i in range(-SPAN_PAST, SPAN_FUT + 1)]
    key = lambda d: d.strftime('%Y-%m-%dT%H:00')
    om = {r['t']: r for r in (res.get('om') or [])}
    vil_m = {r['t']: r for r in vil}
    ult = {r['t']: r for r in ((res.get('ultra') or {}).get('rows') or [])}
    cur = res.get('cur') or {}
    cur_m = {}
    for code, c in cur.items():
        for r in c['rows']:
            k = r['t'][:13] + ':00'
            if r['v'] is not None and r['v'] > cur_m.get(k, (0, None, None))[0]:
                cur_m[k] = (r['v'], r['dir'], c['name'])
    warn = res.get('warn') or {}
    pre_m = {}
    for p in warn.get('pre', []):
        for hh in range(p['h0'], p['h1']):
            pre_m[f"{now.year}-{p['mon']:02d}-{p['day']:02d}T{hh:02d}:00"] = p['kind']
    rows = []
    for d in hours:
        k = key(d)
        o = om.get(k, {})
        ws, wd, wsrc = o.get('ws'), o.get('wd'), 'ECMWF'
        if k in vil_m and vil_m[k]['ws'] is not None:
            ws, wd, wsrc = vil_m[k]['ws'], vil_m[k]['wd'], '기상청 단기'
        if k in ult and ult[k]['ws'] is not None:
            ws, wd, wsrc = ult[k]['ws'], ult[k]['wd'], '기상청 초단기'
        hs_raw = o.get('hs')
        h = dict(t=k, ws=ws, wd=wd, wsrc=wsrc, gust=o.get('gust'), hs_raw=hs_raw, hs=round(hs_raw * fac, 2) if hs_raw is not None else None,
                 hs_kma=(vil_m.get(k) or {}).get('hs'), tm=o.get('tm'), wdir=o.get('wdir'), vis=o.get('vis'),
                 cur=cur_m.get(k, (None,))[0], curd=cur_m.get(k, (None, None))[1], pre=pre_m.get(k))
        if warn.get('active') and base <= d <= base + dt.timedelta(hours=6):
            h['warn'] = '·'.join(warn['active'])
        if not res.get('warn') and base <= d <= base + dt.timedelta(hours=24):
            h['warn_unknown'] = True
        rows.append(h)
    E.add_motion(rows)
    for h in rows:
        h['code'], h['why'] = {}, {}
        for c in E.CASE_KEYS:
            h['code'][c], h['why'][c] = E.classify(h, c)

    # ── 현재 판정(실측 우선) ───────────────────────────────────
    cur_row = dict(next(h for h in rows if h['t'] == key(base)))
    obs_used = {}
    g = sea.get('22483')
    if g and g.get('hs') is not None and (age_min(g['t'], now) or 1e9) <= FRESH_MIN:
        cur_row['hs'] = g['hs']; obs_used['hs'] = f"간절곶 실측 {g['hs']}m ({g['t'][11:16]})"
    w = sea.get('695851')
    if w and w.get('ws') is not None and (age_min(w['t'], now) or 1e9) <= FRESH_MIN:
        cur_row['ws'] = max(w['ws'], cur_row['ws'] or 0); cur_row['wd'] = w['wd'] if w['ws'] >= (cur_row['ws'] or 0) else cur_row['wd']
        obs_used['ws'] = f"울산 등표 실측 {w['ws']}m/s ({w['t'][11:16]}), 예보와 큰 값 사용"
    E.add_motion([cur_row])
    verdict = {}
    for c in E.CASE_KEYS:
        verdict[c] = dict(zip(('code', 'why'), E.classify(cur_row, c)))

    # ── 정박지 점유(AIS) ─────────────────────────────────────
    ships = []
    for s in (res.get('ais') or []):
        a = anchorage_of(s['lat'], s['lon'])
        t = s.get('t') or ''
        tt = f'{t[:4]}-{t[4:6]}-{t[6:8]}T{t[8:10]}:{t[10:12]}' if len(t) >= 12 else ''
        am = age_min(tt, now) if tt else None
        if a or (am is not None and am <= 360 and 35.30 <= s['lat'] <= 35.60 and 129.30 <= s['lon'] <= 129.60):
            ships.append(dict(nm=s['nm'], mmsi=s['mmsi'], lat=round(s['lat'], 5), lon=round(s['lon'], 5), sog=s['sog'], cog=s['cog'],
                              hdg=s['hdg'], drft=s['drft'], anch=a, age=round(am) if am is not None else None))
    occ = {}
    for s in ships:
        if s['anch'] and s['age'] is not None and s['age'] <= 360 and (s['sog'] or 0) < 1.0:
            occ.setdefault(s['anch'], []).append(s['nm'])

    # ── 자료 상태 판정 ───────────────────────────────────────
    health = 'OK'
    crit = {'sea', 'om', 'warn', 'vil'}
    if any(not s['ok'] for s in status if s['key'] in crit):
        health = 'DEGRADED'
    if not res.get('om') and not vil:
        health = 'DOWN'

    live = dict(
        generated=now.isoformat(timespec='seconds'), run_sec=round(time.time() - t0, 1), health=health, version='B-STATION ops 1.0',
        site=S.SITE, thresholds=dict(ws_cont=E.WS_CONT, ws_night=E.WS_NIGHT, hs=E.HS_MAX, vis=E.VIS_MIN, surge=1.0, sway=0.75, day=[E.DAY0, E.DAY1]),
        cases=E.CASE_LABEL, status=status, warn=warn, obs=sea, buoy_series=res.get('buoy') or [], obs_used=obs_used,
        now=dict(row=cur_row, verdict=verdict), rows=rows, validation=val,
        currents={k: dict(name=v['name'], lat=v['lat'], lon=v['lon']) for k, v in cur.items()},
        ships=ships, occupancy=occ, anchors=ANCH, vil_base=(res.get('vil') or {}).get('base'))
    jsave(os.path.join(OUT, 'live.json'), live)

    # ── 실행 기록(감사 추적) ─────────────────────────────────
    runs = jload(os.path.join(ARC, 'runs.json'), [])
    runs.insert(0, dict(t=now.isoformat(timespec='minutes'), sec=live['run_sec'], health=health,
                        ok=sum(s['ok'] for s in status), total=len(status),
                        v={c: verdict[c]['code'] for c in E.CASE_KEYS}, hs=cur_row.get('hs'), ws=cur_row.get('ws'), warn=warn.get('active')))
    jsave(os.path.join(ARC, 'runs.json'), runs[:500])
    print(json.dumps(dict(t=live['generated'], health=health, sec=live['run_sec'], ok=f"{sum(s['ok'] for s in status)}/{len(status)}",
                          now={c: verdict[c]['code'] for c in ('b_0.65', 'p_0.4')}, factor=fac, nfac=nfac, ships=len(ships), occ={k: len(v) for k, v in occ.items()}), ensure_ascii=False))


if __name__ == '__main__':
    main()
