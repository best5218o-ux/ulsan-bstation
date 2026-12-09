"""B-STATION 운영 주기 실행(5분): 수집 → 품질검사 → 융합 → 판정 → 앙상블 → 게시 → 기록.

자료마다 갱신 주기가 달라 캐시 수명(TTL)을 따로 둔다. 5분마다 돌아도 바뀐 자료만 다시 받는다.
환경변수 DATA_GO_KR_KEY, KMA_APIHUB_KEY (선택 NTFY_TOPIC).
"""
import concurrent.futures as cf
import datetime as dt
import hashlib, json, math, os, sys, time
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import alerts as A   # noqa: E402
import engine as E   # noqa: E402
import ens as EN     # noqa: E402
import motion        # noqa: E402
import sources as S  # noqa: E402
import sts as ST     # noqa: E402
import verify as V   # noqa: E402
import hybrid as HY  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
OUT = os.path.join(ROOT, 'ops', 'data')
ARC = os.path.join(OUT, 'archive')
CACHE = os.path.join(OUT, 'cache')
ANCH = json.load(open(os.path.join(os.path.dirname(__file__), 'anchors.json')))
SITE_URL = 'https://best5218o-ux.github.io/ulsan-bstation/ops/'
FRESH_MIN = 90
SPAN_PAST, SPAN_FUT = 48, 168
TTL = dict(sea=5, dt=5, ais=5, warn=5, ultra=10, vil=30, buoy=30, hf=20, nvgt=30, cur=360, om=60, ens=180, prev=720, rww3=180, sfc=10, grid=5, mm=60, mmst=60)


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


def cached(key, fn, now):
    """캐시가 살아 있으면 그대로, 아니면 새로 받는다. 새로 받다 실패하면 직전 캐시를 「지연」으로 쓴다."""
    p = os.path.join(CACHE, key + '.json')
    c = jload(p, None)
    if c and (now.timestamp() - c['ts']) / 60 < TTL[key]:
        st = dict(c['status']); st['cached'] = True
        return c['data'], st
    data, st = fn()
    if data is not None:
        jsave(p, dict(ts=now.timestamp(), data=data, status=st))
        return data, st
    if c:
        st = dict(st); st['stale_min'] = round((now.timestamp() - c['ts']) / 60)
        st['msg'] = f"새로 받기 실패 — {st['stale_min']}분 전 자료 사용: " + st['msg']
        st['ok'] = st['stale_min'] <= 3 * TTL[key]
        return c['data'], st
    return None, st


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


def hf_near(hf, lat, lon, k=4):
    if not hf or not hf.get('cells'):
        return None
    cs = [c for c in hf['cells'] if c[3] is not None and c[2] is not None]
    cs.sort(key=lambda c: math.hypot((c[0] - lat) * 111.3, (c[1] - lon) * 90.7))
    near = cs[:k]
    if not near:
        return None
    u = sum(c[3] * math.sin(math.radians(c[2])) for c in near) / len(near); v = sum(c[3] * math.cos(math.radians(c[2])) for c in near) / len(near)
    return dict(t=hf['t'], v=round(math.hypot(u, v), 1), dir=round(math.degrees(math.atan2(u, v)) % 360),
                km=round(math.hypot((near[0][0] - lat) * 111.3, (near[0][1] - lon) * 90.7), 2), n=len(near))


_HYB = {}
NATION_PKL = os.path.join(ROOT, 'ops', 'data', 'train', 'nation_models.pkl')
_NAT = {}


def nation_models():
    """전국 통합 학습 모델(주 1회 nation.yml이 갱신) — 파일이 바뀌었을 때만 다시 읽는다. 없거나 깨지면 None."""
    try:
        mt = os.path.getmtime(NATION_PKL)
    except OSError:
        return None
    if _NAT.get('mt') != mt:
        try:
            import pickle, sklearn
            M = pickle.load(open(NATION_PKL, 'rb'))
            _NAT.update(mt=mt, M=M if M.get('sklearn') == sklearn.__version__ else None,
                        err=None if M.get('sklearn') == sklearn.__version__ else f"scikit-learn 판 불일치({M.get('sklearn')}≠{sklearn.__version__})")
        except Exception as e:  # noqa: BLE001
            _NAT.update(mt=mt, M=None, err=str(e))
    return _NAT.get('M')


def nation_point(M, var, L, o, hour):
    """관측소 지점 다중모델 예보 o 로 전국 통합 모델 예측(점·초과확률)."""
    import nation as NA
    V = M[var]; md = V['models'][L]
    names = S.WAVE_MODELS if var == 'wave' else S.WIND_MODELS
    mem = [((o.get('wave') if var == 'wave' else o.get('wind')) or {}).get(k) for k in names]
    mem = [math.nan if v is None else v for v in mem]
    F = NA.features_live(V, L, mem, o.get('wdir') if var == 'wave' else o.get('wd'), hour)
    if F is None:
        return None
    pt = max(0.0, float(md['gb'].predict(F)[0]))
    rs = md['resid']
    p = round(float(1 - (rs <= V['thr'] - pt).mean()), 3) if len(rs) >= 30 else None
    return dict(point=round(pt, 2), prob=p, lo=round(max(0, pt + float(np.quantile(rs, 0.025))), 2), hi=round(pt + float(np.quantile(rs, 0.975)), 2))



def hybrid_models(now):
    """하루 한 번(또는 프로세스 시작 때) 최신 실측까지 다시 학습한다. 학습 자료가 없으면 None."""
    day = now.strftime('%Y-%m-%d')
    if _HYB.get('day') == day:
        return _HYB
    try:
        if not os.path.exists(HY.HC) or (time.time() - os.path.getmtime(HY.HC)) > 12 * 3600:
            import hindcast
            hindcast.fetch()
        t0 = time.time()
        _HYB.update(day=day, wave=HY.train_final('wave'), wind=HY.train_final('wind'), sec=round(time.time() - t0, 1),
                    report=jload(HY.REPORT, None))
    except Exception as e:  # noqa: BLE001
        print('하이브리드 학습 실패:', e)
        _HYB.update(day=day, wave=None, wind=None, err=str(e))
    return _HYB


def fairval_champion():
    """공정 기준선 검증(fairval) 결과로 정한 운영 방식: 하이브리드(ML)는 「결정 구간에서 채택 + 보고 구간 95% 신뢰구간이 0보다 확실히 좋음」일 때만 켠다.
    그 밖에는 단순 규칙이 챔피언(파고 = 운영 기준선 MFWAM×0.92, 바람 = DNV α 계획 여유) — ML은 그림자 운영(표시만)."""
    fv = jload(os.path.join(ROOT, 'ops', 'data', 'train', 'fairval_report.json'), {})
    out = {}
    for var in ('wave', 'wind'):
        for L, R in ((fv.get(var) or {}).get('leads') or {}).items():
            ad = R.get('adopt') or {}; bt = R.get('boot_report') or {}
            dec = ad.get('decision') == 'hyb' and ((bt.get('decision') or {}).get('cost') or [0, 0])[1] < 0
            pt = ad.get('point') == 'hyb' and ((bt.get('point') or {}).get('rmse') or [0, 0])[1] < 0
            out.setdefault(var, {})[L] = dict(decision='hybrid' if dec else 'op', point='hybrid' if pt else 'op',
                                              baseline=ad.get('decision_baseline'))
    return out


def apply_hybrid(rows, base, mm, sea, now, mmst=None):
    H = hybrid_models(now)
    NM = nation_models() if mmst else None
    npl = {}          # 전국 통합 모델도 공정 기준선 검증 전까지 그림자 운영(표시만)
    nat_used = dict(wave=0, wind=0)
    rep = H.get('report') or {}
    plan = fairval_champion() or {}
    nud = rep.get('nudge') or {}
    if not mm or not H.get('wave') or not H.get('wind'):
        return dict(on=False, msg=H.get('err', '학습 자료 없음'))
    pw = {}
    for h in rows:
        t = h['t']; o = mm.get(t)
        if not o:
            continue
        d = E.parse_t(t)
        L = max(0, min(5, int((d - base).total_seconds() // 86400)))
        a = HY.predict(H['wave'], o.get('wave') or {}, o.get('wdir'), d.hour, L, 'wave')
        b = HY.predict(H['wind'], o.get('wind') or {}, o.get('wd'), d.hour, L, 'wind')
        pw[t] = (a, b, L)
    # 선행시간별 운영 방식(계획)에 따른 동화 전 점 예측
    for h in rows:
        if h['t'] not in pw:
            continue
        a, b, L = pw[h['t']]
        pl_w = (plan.get('wave') or {}).get(str(L), {})
        if a:
            h['_bw'] = a['point'] if pl_w.get('point') == 'hybrid' else (h['hs'] if h.get('hs') is not None else a['op'])
            h['_bw_off'] = h['_bw'] - a['point']
        if b:
            h['_bv'] = b['point']
        # 전국 통합 모델(울산 시험 주간에서 현 방식보다 점 3%·판정 5% 이상 좋았던 선행시간만)
        o2 = (mmst or {}).get(h['t'])
        if NM and o2:
            d = E.parse_t(h['t'])
            for var, key in (('wave', '_bw'), ('wind', '_bv')):
                pl = (npl.get(var) or {}).get(str(L), {})
                try:
                    q = nation_point(NM, var, L, o2, d.hour)
                except Exception as e:  # noqa: BLE001  — 전국 모델 오류는 운영을 멈추지 않는다(기존 방식 유지)
                    _NAT['err'] = f'예측 오류: {e}'; q = None
                if not q:
                    continue
                h['_nat_' + var] = dict(q, dec=pl.get('decision') == 'pooled', pt=pl.get('point') == 'pooled')
                if pl.get('point') == 'pooled' and h.get(key) is not None:
                    h[key] = q['point']; nat_used[var] += 1
    rmap = {h['t']: h for h in rows}

    # L4 실측 동화: 최신 실측 시각의 (같은 계열) 예측 오차를 지수 감쇠로 앞 시간들에 더한다
    def anchor(obs_key, field, bkey):
        o = sea.get(obs_key)
        if not o or o.get(field) is None:
            return None, None
        k = o['t'][:13] + ':00'
        r = rmap.get(k)
        if not r or r.get(bkey) is None:
            return None, None
        return o[field] - r[bkey], E.parse_t(k)
    ew, tw = anchor('22483', 'hs', '_bw')
    ev, tv = anchor('695851', 'ws', '_bv')
    if ev is not None and ev < 0:      # 항내 조위관측소는 정박지 바람을 낮게 잰다(외해 부이 대비 약 0.4배) — 예보를 낮추는 데 쓰지 않는다
        ev = 0.0
    tau_w = (nud.get('wave') or {}).get('tau', 18); tau_v = (nud.get('wind') or {}).get('tau', 8)
    n_used = 0
    for h in rows:
        if h['t'] not in pw:
            continue
        a, b, L = pw[h['t']]
        d = E.parse_t(h['t'])
        pl_w = (plan.get('wave') or {}).get(str(L), {}); pl_v = (plan.get('wind') or {}).get(str(L), {})
        if a and h.get('_bw') is not None:
            pt = h['_bw']
            if ew is not None and d >= tw:
                pt = max(0.0, pt + ew * math.exp(-(d - tw).total_seconds() / 3600 / tau_w))
            sh = pt - a['point']
            h['hs_hyb'] = round(pt, 2); h['p_hs'] = HY.prob_at(H['wave'], L, pt); h['hs_pi'] = [round(max(0, a['lo'] + sh), 2), round(a['hi'] + sh, 2)]
            nw = h.get('_nat_wave')
            if nw:
                h['hs_nat'] = nw['point']
                if nw['pt']:
                    sh2 = pt - nw['point']
                    h['p_hs'] = round(float(1 - (NM['wave']['models'][L]['resid'] <= NM['wave']['thr'] - pt).mean()), 3)
                    h['hs_pi'] = [round(max(0, nw['lo'] + sh2), 2), round(nw['hi'] + sh2, 2)]
                vn = nw['point'] + (pt - h['_bw'])      # 전국 모델 점 + 같은 실측 동화량
                if nw['dec'] and vn > NM['wave']['thr'] and d >= base:
                    h['hyb_wave'] = dict(p=round(float(1 - (NM['wave']['models'][L]['resid'] <= NM['wave']['thr'] - vn).mean()), 3), v=round(vn, 2), src='전국 통합')
            if d >= base:
                h['hs'] = round(pt, 2)
            if pl_w.get('decision') == 'hybrid' and a['exceed'] and d >= base:
                h['hyb_wave'] = dict(p=a['prob'], v=a['dv'])
        if b and h.get('_bv') is not None:
            pv = h['_bv']
            if ev is not None and d >= tv:
                pv = max(0.0, pv + ev * math.exp(-(d - tv).total_seconds() / 3600 / tau_v))
            h['ws_hyb'] = round(pv, 1); h['p_ws5'] = HY.prob_at(H['wind'], L, pv)
            nv = h.get('_nat_wind')
            if nv:
                h['ws_nat'] = nv['point']
                if nv['pt']:
                    h['p_ws5'] = round(float(1 - (NM['wind']['models'][L]['resid'] <= NM['wind']['thr'] - pv).mean()), 3)
                vn = nv['point'] + (pv - h['_bv'])
                if nv['dec'] and vn > NM['wind']['thr'] and d >= base:
                    h['hyb_wind5'] = dict(p=round(float(1 - (NM['wind']['models'][L]['resid'] <= NM['wind']['thr'] - vn).mean()), 3), v=round(vn, 1), src='전국 통합')
            if d >= base and pl_v.get('point') == 'hybrid' and (h.get('ws') is None or pv > h['ws']):
                h['ws'] = round(pv, 1); h['wsrc'] = (h.get('wsrc') or '') + '→하이브리드'
            if pl_v.get('decision') == 'hybrid' and b['exceed'] and d >= base:
                h['hyb_wind5'] = dict(p=b['prob'], v=b['dv'])
        n_used += 1
    for h in rows:
        h.pop('_bw', None); h.pop('_bw_off', None); h.pop('_bv', None); h.pop('_nat_wave', None); h.pop('_nat_wind', None)
    return dict(on=True, hours=n_used, train_sec=H.get('sec'), champion=plan,
                nation=dict(on=bool(NM), used=nat_used, err=_NAT.get('err'), plan=npl) if (NM or _NAT.get('err')) else dict(on=False),
                nudge=dict(wave=dict(e0=round(ew, 2) if ew is not None else None, tau=tau_w),
                                                                         wind=dict(e0=round(ev, 2) if ev is not None else None, tau=tau_v)))


def main():
    t0 = time.time()
    now = S.now_kst()
    dgk = S._key('DATA_GO_KR_KEY', '/home/claude/.dgk')
    hub = S._key('KMA_APIHUB_KEY', '/home/claude/.kmak')
    jobs = {
        'vil': lambda: S.kma_vilage(dgk), 'ultra': lambda: S.kma_ultra(dgk), 'warn': lambda: S.kma_warning(dgk),
        'sea': lambda: S.kma_sea_obs(hub), 'cur': lambda: S.khoa_current(dgk, 3), 'ais': lambda: S.upa_ais(dgk),
        'om': lambda: S.openmeteo(7, 2), 'dt': lambda: S.khoa_dt(dgk), 'hf': lambda: S.khoa_hf(dgk),
        'ens': lambda: S.ensemble(7), 'prev': lambda: S.previous_runs(30),
        'rww3': lambda: S.kma_rww3(hub, now), 'sfc': lambda: S.kma_sfc_ulsan(hub, now), 'grid': lambda: S.kma_grid_e3(hub, now),
        'mm': lambda: S.multi_models(7),
        'mmst': lambda: (S.multi_models(7, wind_pt=nation_models()['wind']['meta'], wave_pt=nation_models()['wave']['meta'],
                                        src='다중 물리모델(관측소 지점, 전국 통합 모델 입력)') if nation_models() else (None, S._st('다중 물리모델(관측소 지점)', True, 0, '전국 모델 없음 — 생략'))),
        'buoy': lambda: S.kma_buoy_series(hub, (now - dt.timedelta(hours=3)).strftime('%Y%m%d%H%M'), now.strftime('%Y%m%d%H%M')),
    }
    res, status = {}, []
    with cf.ThreadPoolExecutor(8) as ex:
        fut = {ex.submit(cached, k, f, now): k for k, f in jobs.items()}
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

    # ── 아카이브: 실측·모델 시간 자료 ─────────────────────────
    obs_db = jload(os.path.join(ARC, 'obs_hourly.json'), {})
    mod_db = jload(os.path.join(ARC, 'model_hourly.json'), {})
    # 파랑모델 보정 짝이 모자라면(새 환경·기록 병합으로 빠진 경우) 기상청 과거 발표분으로 다시 채운다 — 6시간에 한 번까지
    n_rw = sum(1 for v in mod_db.values() if 'rww3' in v)
    flag = os.path.join(CACHE, 'rww3_backfill.json')
    if n_rw < 100 and (now.timestamp() - jload(flag, {}).get('ts', 0)) > 6 * 3600:
        try:
            import backfill_rww3
            backfill_rww3.main(30)
            mod_db = jload(os.path.join(ARC, 'model_hourly.json'), {})
        except Exception as e:  # noqa: BLE001
            print('rww3 backfill 실패:', e)
        jsave(flag, dict(ts=now.timestamp()))
    sea = res.get('sea') or {}
    for sid, v in sea.items():
        obs_db.setdefault(v['t'][:13] + ':00', {})[sid] = {f: v[f] for f in ('t', 'hs', 'ws', 'wd', 'gust') if v.get(f) is not None}
    for r in (res.get('dt') or []):
        if r['t'][14:16] == '00' and r.get('ws') is not None:
            obs_db.setdefault(r['t'][:13] + ':00', {})['DT_0020'] = {f: r[f] for f in ('t', 'ws', 'wd', 'gust', 'tide') if r.get(f) is not None}
    for r in (res.get('sfc') or []):
        if r['t'][14:16] == '00':
            obs_db.setdefault(r['t'][:13] + ':00', {})['SFC152'] = {f: r[f] for f in ('t', 'ws', 'wd', 'vis') if r.get(f) is not None}
    for r in (res.get('grid') or []):
        if r['t'][14:16] == '00':
            obs_db.setdefault(r['t'][:13] + ':00', {})['GRID_E3'] = {f: r[f] for f in ('t', 'ws', 'wd', 'vis') if r.get(f) is not None}
    rww3 = res.get('rww3') or {}
    for r in rww3.get('rows', []):
        if r['hs'] is not None and E.parse_t(r['t']) <= (now + dt.timedelta(hours=3)).replace(tzinfo=None):
            mod_db.setdefault(r['t'], {})['rww3'] = r['hs']
    for r in (res.get('om') or []):
        if E.parse_t(r['t']) <= now.replace(tzinfo=None):
            m = mod_db.setdefault(r['t'], {}); m['om'] = r['hs']; m['omd'] = r['wdir']
    vil = (res.get('vil') or {}).get('rows', [])
    for r in vil:
        if r['hs'] is not None and E.parse_t(r['t']) <= (now + dt.timedelta(hours=3)).replace(tzinfo=None):
            mod_db.setdefault(r['t'], {})['kma'] = r['hs']
    cut = (now - dt.timedelta(days=110)).strftime('%Y-%m-%dT%H:00')   # 하이브리드 학습에 100일 이상 필요
    obs_db = {k: v for k, v in obs_db.items() if k >= cut}
    mod_db = {k: v for k, v in mod_db.items() if k >= cut}
    jsave(os.path.join(ARC, 'obs_hourly.json'), obs_db)
    jsave(os.path.join(ARC, 'model_hourly.json'), mod_db)

    # ── 파고 보정(방식 자동 선택)·등각 상한 ─────────────────────
    cut21 = (now - dt.timedelta(days=21)).strftime('%Y-%m-%dT%H:00')
    krows = [k for k in sorted(mod_db) if k >= cut21 and k in obs_db]
    corr = E.fit_correction([((obs_db[k].get('22483') or {}).get('hs'), mod_db[k].get('om'), mod_db[k].get('omd')) for k in krows])
    cut30 = (now - dt.timedelta(days=30)).strftime('%Y-%m-%dT%H:00')
    keys30 = [k for k in sorted(mod_db) if k >= cut30 and k in obs_db]
    vpairs = []
    for k in keys30:
        o = (obs_db[k].get('22483') or {}).get('hs'); m = mod_db[k].get('om')
        vpairs.append(dict(t=k, obs=o, om=m, cor=E.apply_correction(corr, m, mod_db[k].get('omd')), kma=mod_db[k].get('kma'), rww3=mod_db[k].get('rww3'),
                           off=(obs_db[k].get('22189') or {}).get('hs')))
    q95 = E.conformal_q([(p['obs'], p['cor']) for p in vpairs])
    val = dict(station='간절곶 파고부이(22483)', factor=round(corr['f'], 3), method=corr['method'], sec={str(k): round(v, 3) for k, v in corr['sec'].items()},
               n_factor=corr['n'], test=corr['test'], q95=q95,
               raw=E.stats([(p['obs'], p['om']) for p in vpairs]), corrected=E.stats([(p['obs'], p['cor']) for p in vpairs]),
               kma=E.stats([(p['obs'], p['kma']) for p in vpairs]), rww3=E.stats([(p['obs'], p['rww3']) for p in vpairs]),
               series=[[p['t'][5:13], p['obs'], p['om'], p['kma'], p['off'], round(p['cor'], 2) if p['cor'] is not None else None] for p in vpairs])

    # ── 융합 시간축 ────────────────────────────────────────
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
    # 기상청 파랑모델(외해 소해구)도 간절곶 실측으로 같은 안전가중 방식 보정 — 24쌍 전에는 판정에 쓰지 않고 표시만
    f3, n3 = E.hs_correction([(p['obs'], p['rww3']) for p in vpairs], min_n=24)
    val['rww3_fit'] = dict(f=round(f3, 3), n=n3, used=n3 >= 24)
    rw = {r['t']: r for r in rww3.get('rows', [])}
    def rw_at(d):
        b = d.replace(hour=d.hour // 3 * 3)
        return rw.get(key(b))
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
        hs = E.apply_correction(corr, hs_raw, o.get('wdir'))
        h = dict(t=k, ws=ws, wd=wd, wsrc=wsrc, gust=o.get('gust') if wsrc == 'ECMWF' else None,   # 돌풍은 같은 출처일 때만(출처가 섞이면 돌풍<평균 역전)
                  hs_raw=hs_raw, hs=round(hs, 2) if hs is not None else None,
                 hs_up=round(hs + q95, 2) if hs is not None and q95 is not None else None,
                 hs_kma=(vil_m.get(k) or {}).get('hs'), tm=o.get('tm'), wdir=o.get('wdir'), vis=o.get('vis'),
                 cur=cur_m.get(k, (None,))[0], curd=cur_m.get(k, (None, None))[1], pre=pre_m.get(k))
        r3 = rw_at(d)
        if r3:
            h['hs_rww3'], h['tp_rww3'], h['swell'] = r3['hs'], r3['tp'], r3['swell']
            if n3 >= 24 and r3['hs'] is not None:
                h['hs_rww3c'] = round(r3['hs'] * f3, 2)
            if r3.get('vis') is not None:
                h['vis_rww3'] = r3['vis']
                h['vis'] = min(h['vis'], r3['vis']) if h.get('vis') is not None else r3['vis']
        if warn.get('active') and base <= d <= base + dt.timedelta(hours=6):
            h['warn'] = '·'.join(warn['active'])
        if not res.get('warn') and base <= d <= base + dt.timedelta(hours=24):
            h['warn_unknown'] = True
        rows.append(h)
    hyb = apply_hybrid(rows, base, res.get('mm'), sea, now, res.get('mmst'))
    # 국제 표준 계획 여유(DNV α): 1시간 뒤부터의 예보 시간에만 — 신규 접현 보류 사유(계속 작업은 원 한도)
    for h in rows:
        d = E.parse_t(h['t'])
        if d <= base or h.get('hs') is None or h.get('ws') is None:
            continue
        night = not (E.DAY0 <= d.hour < E.DAY1)
        lim_ws = (E.WS_CONTACT_SKILLED if (E.SKILLED and not night) else E.WS_CONTACT) * E.ALPHA_WS
        if h['hs'] > E.HS_MAX * E.ALPHA_HS or h['ws'] > lim_ws:
            h['dnv'] = f"예보 여유 부족(DNV α: 파고 {E.HS_MAX * E.ALPHA_HS:.2f}m·풍속 {lim_ws:.1f}m/s 이하에서 신규 접현)"
    E.add_motion(rows)
    for h in rows:
        h['code'], h['why'] = {}, {}
        for c in E.CASE_KEYS:
            h['code'][c], h['why'][c] = E.classify(h, c)

    # ── 현재 판정(실측 우선·보수적) ───────────────────────────
    cur_row = dict(next(h for h in rows if h['t'] == key(base)))
    obs_used = {}
    g = sea.get('22483')
    if g and g.get('hs') is not None and (age_min(g['t'], now) or 1e9) <= FRESH_MIN:
        cur_row['hs'] = g['hs']; obs_used['hs'] = f"간절곶 실측 {g['hs']}m ({g['t'][11:16]})"
    wobs = []
    w = sea.get('695851')
    if w and w.get('ws') is not None and (age_min(w['t'], now) or 1e9) <= FRESH_MIN:
        wobs.append((w['ws'], w['wd'], f"울산 조위관측소(항내) {w['ws']}m/s ({w['t'][11:16]})"))
    dtl = (res.get('dt') or [])
    if dtl and dtl[-1].get('ws') is not None and (age_min(dtl[-1]['t'], now) or 1e9) <= 30:
        wobs.append((dtl[-1]['ws'], dtl[-1]['wd'], f"울산 조위관측소 {dtl[-1]['ws']}m/s ({dtl[-1]['t'][11:16]}, 10분값)"))
    if wobs:
        mx = max(wobs, key=lambda x: x[0])
        if mx[0] > (cur_row['ws'] or 0):
            cur_row['ws'], cur_row['wd'] = mx[0], mx[1]
        obs_used['ws'] = ' · '.join(x[2] for x in wobs) + ' — 실측·예보 중 큰 값 사용'
    gl = [r for r in (res.get('grid') or []) if r.get('ws') is not None]
    if gl and (age_min(gl[-1]['t'], now) or 1e9) <= 30:
        g3 = gl[-1]
        wobs.append((g3['ws'], g3['wd'], f"500m 격자 E3 {g3['ws']}m/s ({g3['t'][11:16]})"))
        if g3['ws'] > (cur_row['ws'] or 0):
            cur_row['ws'], cur_row['wd'] = g3['ws'], g3['wd']
        obs_used['ws'] = ' · '.join(x[2] for x in wobs) + ' — 실측·예보 중 큰 값 사용'
    vobs = []
    sl = [r for r in (res.get('sfc') or []) if r.get('vis') is not None]
    if sl and (age_min(sl[-1]['t'], now) or 1e9) <= FRESH_MIN:
        vobs.append((sl[-1]['vis'], f"울산 지상관측 {sl[-1]['vis']:.0f}m ({sl[-1]['t'][11:16]})"))
    gv = [r for r in (res.get('grid') or []) if r.get('vis') is not None]
    if gv and (age_min(gv[-1]['t'], now) or 1e9) <= 30:
        vobs.append((gv[-1]['vis'], f"500m 격자 E3 {gv[-1]['vis']:.0f}m ({gv[-1]['t'][11:16]})"))
    if vobs:
        cur_row['vis'] = min(v[0] for v in vobs)
        obs_used['vis'] = ' · '.join(v[1] for v in vobs) + ' — 작은 값 사용(실측)'
    hfn = hf_near(res.get('hf'), S.SITE['lat'], S.SITE['lon'])
    if hfn:
        cur_row['cur_obs'] = hfn
    E.add_motion([cur_row])
    verdict = {c: dict(zip(('code', 'why'), E.classify(cur_row, c))) for c in E.CASE_KEYS}
    verdict_p2 = {c: dict(zip(('code', 'why'), E.classify(cur_row, c, phase=2))) for c in E.CASE_KEYS}   # 2단계 가설(검증 선종) 참고용

    # ── 호출부호 누적(벙커링 배정 연구: 선석 점유 전수화용 — 호출부호별 운항정보 조회 대상 목록) ──
    try:
        cpath = os.path.join(ARC, 'callsigns_seen.json')
        seen = json.load(open(cpath)) if os.path.exists(cpath) else {}
        day = now.strftime('%Y-%m-%d') if hasattr(now, 'strftime') else str(now)[:10]
        for s in (res.get('ais') or []):
            c = (s.get('cs') or '').strip()
            if c and c not in seen:
                seen[c] = dict(nm=s.get('nm'), first=day)
        json.dump(seen, open(cpath, 'w'), ensure_ascii=False, sort_keys=True)
    except Exception:  # noqa: BLE001
        pass

    # ── 정박지 점유·실제 선수방향 동요(AIS) ─────────────────────
    ships = []
    for s in (res.get('ais') or []):
        a = anchorage_of(s['lat'], s['lon'])
        t = s.get('t') or ''
        tt = f'{t[:4]}-{t[4:6]}-{t[6:8]}T{t[8:10]}:{t[10:12]}' if len(t) >= 12 else ''
        am = age_min(tt, now) if tt else None
        if a or (am is not None and am <= 360 and 35.30 <= s['lat'] <= 35.60 and 129.30 <= s['lon'] <= 129.60):
            ships.append(dict(nm=s['nm'], mmsi=s['mmsi'], cs=s.get('cs'), lat=round(s['lat'], 5), lon=round(s['lon'], 5), sog=s['sog'], cog=s['cog'],
                              hdg=s['hdg'], drft=s['drft'], anch=a, age=round(am) if am is not None else None))
    occ = {}
    for s in ships:
        if s['anch'] and s['age'] is not None and s['age'] <= 360 and (s['sog'] or 0) < 1.0:
            occ.setdefault(s['anch'], []).append(s['nm'])
    # ── 관제 기록(울산항만공사 선박운항정보): 정박 중 선박의 투묘 시각 → 실제 대기 시간, 끝난 정박은 기록으로 쌓는다 ──
    anch_cs = [s['cs'] for s in sorted(ships, key=lambda s: (s['anch'] not in ('E3', 'E1', 'E2'), s['anch'] or 'Z'))
               if s['anch'] and s.get('cs') and s['age'] is not None and s['age'] <= 360 and (s['sog'] or 0) < 1.0]
    nv, st_nv = cached('nvgt', lambda: S.upa_nvgt(dgk, anch_cs), now)
    st_nv['key'] = 'nvgt'; status.append(st_nv)
    stays = jload(os.path.join(ARC, 'anchor_stays.json'), {})
    def _p(t):
        try:
            return dt.datetime.strptime(t[:12], '%Y%m%d%H%M').replace(tzinfo=S.KST)
        except Exception:  # noqa: BLE001
            return None
    for s in ships:
        recs = (nv or {}).get(s.get('cs') or '') or []
        if not recs:
            continue
        recs = sorted(recs, key=lambda r: (r['t'] or '', r['n'] or ''))
        last_drop = None
        for r in recs:
            if r['ev'] == '투묘' or (r['ev'] == '입항' and '정박지' in (r['fac'] or '')):   # 정박지 입항 = 투묘로 기록되는 경우가 많다
                last_drop = r
            elif r['ev'] in ('양묘', '접안', '출항') and last_drop and r['vyg'] == last_drop['vyg']:
                a0, a1 = _p(last_drop['t']), _p(r['t'])
                if a0 and a1 and a1 > a0:
                    stays[f"{s['cs']}|{r['vyg']}|{last_drop['t']}"] = dict(cs=s['cs'], nm=r['nm'] or s['nm'], fac=last_drop['fac'],
                                                                         t0=a0.isoformat(timespec='minutes'), h=round((a1 - a0).total_seconds() / 3600, 1))
                last_drop = None
        if last_drop and _p(last_drop['t']):
            s['anchored_since'] = _p(last_drop['t']).isoformat(timespec='minutes')
            s['dwell_h'] = round((now - _p(last_drop['t'])).total_seconds() / 3600, 1); s['vts_fac'] = last_drop['fac']
    jsave(os.path.join(ARC, 'anchor_stays.json'), stays)
    hs_ = sorted(v['h'] for v in stays.values())
    stay_sum = dict(n=len(hs_), med=hs_[len(hs_) // 2] if hs_ else None, p90=hs_[int(len(hs_) * 0.9)] if len(hs_) >= 10 else None,
                    by_fac={}) if hs_ else dict(n=0)
    for v in stays.values():
        stay_sum.setdefault('by_fac', {}).setdefault(v['fac'], []).append(v['h'])
    stay_sum['by_fac'] = {k: dict(n=len(v), med=sorted(v)[len(v) // 2]) for k, v in (stay_sum.get('by_fac') or {}).items()}
    # ── 선수방향 가정 검증: 예보 계산은 「배가 바람을 향해 선다(풍향 = 선수방향)」고 가정 → 정박선 실제 AIS 선수방향과 비교해 쌓는다 ──
    hd = jload(os.path.join(ARC, 'heading_obs.json'), {})
    w_obs = sea.get('695851') or {}
    wd_now = w_obs.get('wd') if w_obs.get('wd') is not None else cur_row.get('wd')
    ws_now = w_obs.get('ws') if w_obs.get('ws') is not None else cur_row.get('ws')
    hfc = cur_row.get('cur_obs') or {}
    for s in ships:
        if s['anch'] and s.get('hdg') not in (None, 0, 511) and s['age'] is not None and s['age'] <= 30 and (s['sog'] or 0) < 1.0 and wd_now is not None:
            k = now.strftime('%Y-%m-%dT%H') + '|' + str(s['mmsi'])
            hd[k] = dict(a=s['anch'], h=s['hdg'], wd=wd_now, ws=ws_now, cd=hfc.get('dir'), cv=hfc.get('v'), dr=s.get('drft'))
    if len(hd) > 30000:
        for k in sorted(hd)[:len(hd) - 30000]:
            hd.pop(k)
    jsave(os.path.join(ARC, 'heading_obs.json'), hd)
    def _ad(a, b):
        return abs((a - b + 180) % 360 - 180)
    hv = list(hd.values())
    head_sum = dict(n=len(hv))
    if len(hv) >= 20:
        dw = sorted(_ad(v['h'], v['wd']) for v in hv)
        dc = sorted(_ad(v['h'], (v['cd'] + 180) % 360) for v in hv if v.get('cd') is not None)
        strong = sorted(_ad(v['h'], v['wd']) for v in hv if (v.get('ws') or 0) >= 6)
        head_sum.update(wind_med=round(dw[len(dw) // 2]), wind_p80=round(dw[int(len(dw) * .8)]), wind_within30=round(sum(x <= 30 for x in dw) / len(dw) * 100),
                        cur_med=round(dc[len(dc) // 2]) if dc else None, strong_n=len(strong),
                        strong_med=round(strong[len(strong) // 2]) if strong else None,
                        ships=len({k.split('|')[1] for k in hd}), first=min(hd)[:13])
    real_heading = []
    if cur_row.get('hs') is not None and cur_row.get('tm') and cur_row.get('wdir') is not None:
        for s in ships:
            if s['anch'] in ('E3', 'E1', 'E2') and s.get('hdg') not in (None, 0, 511) and s['age'] is not None and s['age'] <= 120:
                mo = {}
                for c in E.CASE_KEYS:
                    r = motion.pair(*c.split('_')).response(cur_row['hs'], cur_row['tm'], cur_row['wdir'], s['hdg'], cur_row.get('ws'))
                    if r:
                        mo[c] = [round(r[0], 2), round(r[1], 2)]
                real_heading.append(dict(nm=s['nm'], anch=s['anch'], hdg=s['hdg'], mo=mo))

    # ── 실제 접현(STS) 기록 ───────────────────────────────────
    events = jload(os.path.join(ARC, 'sts_events.json'), [])
    _sh = jload(os.path.join(ROOT, 'ops', 'data', 'train', 'sts_history.json'), {})
    pairs_now = ST.detect(ships, [x['nm'] for x in _sh.get('suppliers', [])])
    events = ST.update(events, pairs_now, now.isoformat(timespec='minutes'),
                       dict(ws=cur_row.get('ws'), hs=cur_row.get('hs'),
                            gust=(lambda g: g if g is not None and g >= (cur_row.get('ws') or 0) else None)((w or {}).get('gust'))))
    jsave(os.path.join(ARC, 'sts_events.json'), events)

    # ── 앙상블 완료 확률(구성원별 판정, 자료 바뀔 때만 다시 계산) ────────
    ensd = res.get('ens')
    ens_out = None
    if ensd:
        sig = hashlib.md5(json.dumps([ensd['time'][0], ensd['n'], round(corr['f'], 3), corr['method'], warn.get('tmFc'), sorted(pre_m),
                                      str((res.get('om') or [{}])[0].get('t'))], ensure_ascii=False).encode()).hexdigest()
        ec = jload(os.path.join(CACHE, 'ens_codes.json'), {})
        if ec.get('sig') != sig:
            ensd_c = dict(ensd)
            ensd_c['hs'] = [[E.apply_correction(corr, v, d) if v is not None else None for v, d in zip(hm, hdm)] for hm, hdm in zip(ensd['hs'], ensd['hd'])]
            resid = [p['obs'] - p['cor'] for p in vpairs if p['obs'] is not None and p['cor'] is not None]
            codes, times = EN.member_codes(ensd_c, 1.0, rows, resid)
            ec = dict(sig=sig, times=times, codes=codes, n=ensd['n'], made=now.isoformat(timespec='minutes'))
            jsave(os.path.join(CACHE, 'ens_codes.json'), ec)
        ens_out = dict(times=ec['times'], n=ec['n'], codes=ec['codes'], made=ec['made'],
                       wave='ECMWF WAM 앙상블' if any(v is not None for m in ensd['hs'] for v in m) else '혼합: 결정론 보정 파고 + 간절곶 30일 실측 잔차 분포')

    # ── 예보 적중 추적 ────────────────────────────────────────
    snaps = jload(os.path.join(ARC, 'forecast_snaps.json'), [])
    snap = V.snapshot(rows, now)
    if not snaps or snaps[0]['issued'] != snap['issued']:
        snaps.insert(0, snap)
    snaps = [s for s in snaps if s['issued'] >= cut30][:24 * 31]
    jsave(os.path.join(ARC, 'forecast_snaps.json'), snaps)
    obs_ws = {k: (v.get('695851') or {}).get('ws') for k, v in obs_db.items() if (v.get('695851') or {}).get('ws') is not None}
    obs_hs = {k: (v.get('22483') or {}).get('hs') for k, v in obs_db.items() if (v.get('22483') or {}).get('hs') is not None}
    verification = dict(ecmwf_wind=V.wind_by_lead(res.get('prev'), obs_ws), own=V.own_by_lead(snaps, obs_hs, obs_ws),
                        note='바람 실측 = 울산 조위관측소(항내, 695851), 파고 실측 = 간절곶 파고부이')

    # ── 자료 상태 ─────────────────────────────────────────────
    crit = {'sea', 'om', 'warn', 'vil'}
    health = 'OK'
    if any(not s['ok'] for s in status if s['key'] in crit):
        health = 'DEGRADED'
    if not res.get('om') and not vil:
        health = 'DOWN'

    # ── 알림 ─────────────────────────────────────────────────
    ck = 'b_0.65'
    first_win, p6 = None, None
    fut_rows = [h for h in rows if h['t'] >= key(base)]
    for i, h in enumerate(fut_rows):
        if i + 6 <= len(fut_rows) and h['code'][ck] == 'GO' and all(x['code'][ck] in ('GO', 'CONT') for x in fut_rows[i:i + 6]):
            first_win = h['t']
            if ens_out and h['t'] in ens_out['times']:
                pr = EN.completion_prob(ens_out['codes'][ck], ens_out['times'].index(h['t']), 6)
                p6 = f'{round(pr * 100)}%' if pr is not None else None
            break
    state = dict(code=verdict[ck]['code'], warn=warn.get('active') or [], win=first_win, p=p6)
    prev_state = jload(os.path.join(ARC, 'state.json'), None)
    new_alerts = A.diff(prev_state, state)
    al = jload(os.path.join(OUT, 'alerts.json'), [])
    for a in new_alerts:
        a['t'] = now.isoformat(timespec='seconds')
        al.insert(0, a)
    al = al[:200]
    sent = A.push(new_alerts, now.isoformat(), SITE_URL)
    jsave(os.path.join(OUT, 'alerts.json'), al)
    open(os.path.join(OUT, 'alerts.xml'), 'w', encoding='utf-8').write(A.atom(al, SITE_URL))
    jsave(os.path.join(ARC, 'state.json'), state)

    live = dict(
        generated=now.isoformat(timespec='seconds'), run_sec=round(time.time() - t0, 1), health=health, version='B-STATION ops 3.0', cadence_min=5,
        site=S.SITE, thresholds=dict(phase=E.PHASE, rule=E.RULE, skilled=E.SKILLED, ws_contact=E.WS_CONTACT, ws_contact_skilled=E.WS_CONTACT_SKILLED, ws_1=E.WS_1, hs=E.HS_MAX, vis=E.VIS_MIN, surge=E.LIM_SURGE, sway=E.LIM_SWAY, storm_ws=E.STORM_WS, storm_hs=E.STORM_HS, unb_ws=E.WS_UNBERTH, unb_hs=E.HS_UNBERTH, c2_max=E.C2_MAX, limits=E.LIMITS, day=[E.DAY0, E.DAY1], src='일본 국토교통성 STS LNG 이송 가이드라인 제3회 개정(2025.3) 인쇄 15쪽 §1.9 · ② 상한 資料3-1(접현 조건까지)', phase2=dict(note='숙련(§1.10) 판정 후 주간 접현 8m/s — 같은 이송 한계(① 또는 ②)')),
        cases=E.CASE_LABEL, status=status, warn=warn, obs=sea, dt=(res.get('dt') or [])[-6:], buoy_series=res.get('buoy') or [], obs_used=obs_used,
        now=dict(row=cur_row, verdict=verdict, verdict_p2=verdict_p2, real_heading=real_heading), rows=rows, validation=val, verification=verification,
        currents={k: dict(name=v['name'], lat=v['lat'], lon=v['lon']) for k, v in cur.items()}, hf=res.get('hf'),
        rww3=rww3 or None, hybrid=dict(state=hyb, report=_report_lite(HY_REPORT_CACHE())), sfc=(res.get('sfc') or [])[-6:], grid=(res.get('grid') or [])[-6:],
        ships=ships, occupancy=occ, anchor_stays=stay_sum, heading_check=head_sum, sts=dict(now=pairs_now, events=events[:50], summary=ST.summary(events), history=dict(made=_sh.get('made'), summary=_sh.get('summary'), n_sup=len(_sh.get('suppliers', [])), recent=(_sh.get('events') or [])[-8:])) ,
        ens=ens_out, availability=avail_summary(jload(os.path.join(ARC, 'avail.json'), {}), status), sim=sim_block(rows, base, ensd, now), alerts=al[:20], push_sent=sent, anchors=ANCH, vil_base=(res.get('vil') or {}).get('base'))
    jsave(os.path.join(OUT, 'live.json'), live)

    runs = jload(os.path.join(ARC, 'runs.json'), [])
    runs.insert(0, dict(t=now.isoformat(timespec='minutes'), sec=live['run_sec'], health=health, ok=sum(s['ok'] for s in status), total=len(status),
                        v={c: verdict[c]['code'] for c in E.CASE_KEYS}, hs=cur_row.get('hs'), ws=cur_row.get('ws'), warn=warn.get('active'), sts=len(pairs_now)))
    jsave(os.path.join(ARC, 'runs.json'), runs[:2000])
    # 수집원별 하루 가용률(새로 받음·캐시 유효·지연 대체·실패) — 본문 「가용률」의 원자료
    av = jload(os.path.join(ARC, 'avail.json'), {})
    day = now.strftime('%Y-%m-%d')
    for st in status:
        c = av.setdefault(day, {}).setdefault(st['key'], [0, 0, 0, 0])
        k = 2 if not st['ok'] else (1 if st.get('stale_min') is not None else 0)
        c[k] += 1; c[3] += 1
    for d in sorted(av)[:-45]:
        av.pop(d)
    jsave(os.path.join(ARC, 'avail.json'), av)
    print(json.dumps(dict(t=live['generated'], health=health, sec=live['run_sec'], ok=f"{sum(s['ok'] for s in status)}/{len(status)}",
                          now=verdict[ck]['code'], corr=[corr['method'], round(corr['f'], 3)], q95=q95, ens=bool(ens_out), sts=len(pairs_now),
                          win=first_win, p6=p6, alerts=len(new_alerts)), ensure_ascii=False))
    return live


def avail_summary(av, status):
    """최근 30일 수집원별 가용률: 정상(새로 받음+캐시 유효) / 지연 대체 / 실패 비율."""
    days = sorted(av)[-30:]
    out = {}
    for st in status:
        k = st['key']; a = [0, 0, 0, 0]
        for d in days:
            for i, v in enumerate(av[d].get(k, [0, 0, 0, 0])):
                a[i] += v
        if a[3]:
            out[k] = dict(src=st['src'], n=a[3], ok=round(a[0] / a[3], 4), stale=round(a[1] / a[3], 4), fail=round(a[2] / a[3], 4))
    tot = [sum(v[i] for d in days for v in av[d].values()) for i in range(4)]
    return dict(days=len(days), since=days[0] if days else None, by_src=out,
                all=dict(ok=round(tot[0] / tot[3], 4), usable=round((tot[0] + tot[1]) / tot[3], 4)) if tot[3] else None)


def sim_block(rows, base, ensd, now):
    """콘솔 시뮬레이터용 자료(앞 168시간): 결정론 값·선종별 변위·소프트 제한 여부, ECMWF ENS 51 구성원 풍속, 파고 잔차 분포."""
    fut = [h for h in rows if E.parse_t(h['t']) >= base][:168]
    if not fut:
        return None
    em = {}
    if ensd:
        ti = {t: i for i, t in enumerate(ensd['time'])}
        for k, h in enumerate(fut):
            i = ti.get(h['t'])
            em[k] = [None if i is None or ensd['ws'][m][i] is None else round(ensd['ws'][m][i], 1) for m in range(ensd['n'])]
    H = _HYB.get('wave') or {}
    rs = []
    if H:
        r0 = H[0]['resid']
        rs = [round(float(r0[int((j + 0.5) / 200 * len(r0))]), 3) for j in range(200)]
    hrs = []
    for k, h in enumerate(fut):
        soft_other = bool(h.get('warn_unknown') or h.get('pre') or (h.get('vis') is not None and h['vis'] < E.VIS_MIN)
                          or (h.get('hs_kma') is not None and h['hs_kma'] > E.HS_MAX) or (h.get('hs_rww3c') is not None and h['hs_rww3c'] > E.HS_MAX)
                          or h.get('swell') or h.get('hyb_wind5'))
        hrs.append(dict(t=h['t'], ws=h.get('ws'), hs=h.get('hs'), warn=bool(h.get('warn') or h.get('hyb_wave')), soft=soft_other, vis=h.get('vis'),
                        mo={c: (None if not (h.get('mo') or {}).get(c) else [round(h['mo'][c][0], 3), round(h['mo'][c][1], 3)]) for c in E.CASE_KEYS},
                        ens=em.get(k)))
    return dict(hours=hrs, resid=rs, limits=dict(ws_contact=E.WS_CONTACT, ws_1=E.WS_1, hs=E.HS_MAX, vis=E.VIS_MIN, day=[E.DAY0, E.DAY1], storm_ws=E.STORM_WS, storm_hs=E.STORM_HS, unb_ws=E.WS_UNBERTH, unb_hs=E.HS_UNBERTH, c2_max=E.C2_MAX,
                                                   surge=E.LIM_SURGE, sway=E.LIM_SWAY),
                dnv=dict(a_hs=0.74, a_ws=0.80, src='DNV(2011) 표 4-2(예보 B급) — Gintautas·Sørensen DECOFF 보고서 표 9.1 재인용'))


def HY_REPORT_CACHE():
    return _HYB.get('report') or jload(HY.REPORT, None)


def _report_lite(r):
    if not r:
        return None
    out = dict(made=r.get('made'), plan=r.get('plan'), nudge=r.get('nudge'), train_sec=r.get('train_sec'))
    for v in ('wave', 'wind'):
        B = r.get(v) or {}
        out[v] = dict(thr=B.get('thr'), unit=B.get('unit'), models=B.get('models'), weeks=B.get('weeks'),
                      leads={L: {k: R[k] for k in ('op', 'raw_mean', 'mos', 'stack', 'gbm', 'point', 'decision', 'brier', 'brier_clim', 'members', 'picks', 'dnv', 'local_alpha') if k in R}
                             for L, R in (B.get('leads') or {}).items()})
    return out


if __name__ == '__main__':
    main()
