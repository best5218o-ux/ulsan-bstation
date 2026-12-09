"""장기(1년+) 전진 검증과 대표성 오차 — 「초겨울 6주」 한계를 계절 전체로 넓힌다.

1) 실측: API허브 해양 종합관측(sea_obs) 시간자료를 LONG_DAYS일 이어받기로 수집(전국 수집과 같은 캐시를 공유)
   → ops/data/train/obs_long.json (울산 간절곶 파고부이 22483 파고·울산 조위관측소 695851(항내) 풍속, 시각별)
2) 예보: 물리모델 10개의 실제 과거 발표 예보(선행 0~5일)를 같은 기간 → hindcast_long.json
3) 전진 검증: 매주 그 전까지 자료로만 학습해 다음 주를 예측(운영과 같은 hybrid.backtest), 시험 주 = 가능한 모든 주
   → 월·계절별 RMSE·위험 놓침·오경보
4) 대표성 오차: 같은 물리모델의 「정박지 기준점」과 「검증 관측소 위치」 값 차이 1년 분포
   (간절곶 부이는 정박지에서 8.6km — 이 차이가 실측 부이 없이 생기는 오차의 크기)
결과: ops/data/train/longval_report.json
"""
import datetime as dt, json, os, sys, time
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sources as S   # noqa: E402
import obs_nation as ON  # noqa: E402
import hindcast as HC  # noqa: E402
import hybrid as H     # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
TR = os.path.join(ROOT, 'ops', 'data', 'train')
OBS_LONG = os.path.join(TR, 'obs_long.json')
HC_LONG = os.path.join(TR, 'hindcast_long.json')
REP = os.path.join(TR, 'longval_report.json')
LONG_DAYS = int(os.environ.get('LONG_DAYS', '400'))
ST_WAVE, ST_WIND = '22483', '695851'


def build_obs(days=LONG_DAYS):
    now = S.now_kst().replace(minute=0, second=0, microsecond=0, tzinfo=None)
    lo = (now - dt.timedelta(days=days)).strftime('%Y-%m-%dT%H:00')
    out, meta = {}, {}
    for line in open(ON.CACHE):
        rec = json.loads(line)
        for c in rec['rows']:
            sid = c[2]; ts = c[1]
            if sid not in (ST_WAVE, ST_WIND) or ts[10:12] != '00':
                continue
            k = f'{ts[:4]}-{ts[4:6]}-{ts[6:8]}T{ts[8:10]}:00'
            if k < lo:
                continue
            meta[sid] = dict(lat=S._f(c[5]), lon=S._f(c[4]), name=c[3])
            v = {}
            if S._f(c[6]) is not None:
                v['hs'] = S._f(c[6])
            if S._f(c[8]) is not None:
                v['ws'] = S._f(c[8])
            if v:
                out.setdefault(k, {})[sid] = v
    json.dump(out, open(OBS_LONG, 'w'), separators=(',', ':'))
    return out, meta


def seasonal(series, thr):
    t = series['t']; y = np.array(series['y'], float)
    res = {}
    for name, months in (('겨울(12~2월)', (12, 1, 2)), ('봄(3~5월)', (3, 4, 5)), ('여름(6~8월)', (6, 7, 8)), ('가을(9~11월)', (9, 10, 11))):
        m = np.array([int(k[5:7]) in months for k in t])
        if m.sum() < 200:
            continue
        res[name] = {k: H.metrics(y[m], np.array(series[k], float)[m], thr) for k in ('op', 'point', 'decision')}
    by_month = {}
    for mo in range(1, 13):
        m = np.array([int(k[5:7]) == mo for k in t])
        if m.sum() >= 100:
            by_month[str(mo)] = {k: H.metrics(y[m], np.array(series[k], float)[m], thr) for k in ('op', 'point')}
    return res, by_month


def represent(meta, start, end):
    """같은 모델의 정박지 기준점 vs 검증 관측소 위치 — 선행 0일 값 차이(1년)."""
    ws = HC.fetch(start=start, end=end, wind_pt=dict(lat=meta[ST_WIND]['lat'], lon=meta[ST_WIND]['lon']),
                  wave_pt=dict(lat=meta[ST_WAVE]['lat'], lon=meta[ST_WAVE]['lon']), out_path=os.path.join(TR, 'hindcast_long_station.json'))
    base = json.load(open(HC_LONG))
    out = {}
    for var, model, key in (('wave', 'meteofrance_wave', 'hs'), ('wind', 'ecmwf_ifs025', 'ws')):
        a = np.array([np.nan if v is None else v for v in base[var][model]['0'][key]], float)
        b = np.array([np.nan if v is None else v for v in ws[var][model]['0'][key]], float)
        ok = ~(np.isnan(a) | np.isnan(b))
        d = a[ok] - b[ok]
        r = a[ok] / np.where(b[ok] > 0.05, b[ok], np.nan)
        out[var] = dict(n=int(ok.sum()), anchorage_minus_station=dict(mean=round(float(d.mean()), 3), p05=round(float(np.quantile(d, .05)), 3),
                                                                     p50=round(float(np.quantile(d, .5)), 3), p95=round(float(np.quantile(d, .95)), 3)),
                        ratio_median=round(float(np.nanmedian(r)), 3),
                        ratio_when_station_over=round(float(np.nanmedian(r[b[ok] > (1.0 if var == 'wave' else 5.0)])), 3) if np.sum(b[ok] > (1.0 if var == 'wave' else 5.0)) > 20 else None,
                        model=model)
    return out


def main(collect_budget_min=150):
    t0 = time.time()
    left = None
    while time.time() - t0 < collect_budget_min * 60:
        left = ON.collect(days=LONG_DAYS, budget_s=300, workers=10)
        if left == 0:
            break
    if left:
        print(f'실측 수집 진행 중(남은 {left}시간) — 다음 실행에서 이어받는다'); return None
    ob, meta = build_obs()
    keys = sorted(ob)
    start, end = keys[0][:10], (S.now_kst() - dt.timedelta(days=1)).strftime('%Y-%m-%d')
    HC.fetch(start=start, end=end, out_path=HC_LONG)
    H.HC, H.OBS_TRAIN, H.OBS = HC_LONG, OBS_LONG, os.path.join(ROOT, 'ops', 'data', 'archive', 'obs_hourly.json')
    H.KEEP_SERIES = True
    n_days = (dt.datetime.fromisoformat(end) - dt.datetime.fromisoformat(start)).days
    weeks = max(6, min(52, (n_days - 70) // 7))
    rep = dict(made=S.now_kst().isoformat(timespec='minutes'), period=[start, end], weeks=weeks, stations=meta)
    import fairval as FV
    fv = dict(made=None, period=[start, end], note='장기 자료 공정 기준선 검증 — 결정 구간(앞 절반)에서 고르고 보고 구간(뒤 절반)만 보고')
    for var in ('wave', 'wind'):
        B = H.backtest(var, weeks=weeks)
        leads = {}
        fv[var] = FV.run(var, {L: R['_series'] for L, R in B['leads'].items() if '_series' in R})
        fv[var + '_full'] = FV.run(var, None)
        for L, R in B['leads'].items():
            sea, mon = seasonal(R.pop('_series'), B['thr'])
            leads[L] = dict(op=R['op'], point=R['point'], decision=R['decision'], dnv=R.get('dnv'), seasons=sea, months=mon)
        rep[var] = dict(thr=B['thr'], leads=leads)
        print(var, {L: (v['op'].get('rmse'), v['point'].get('rmse'), v['op'].get('miss'), v['decision'].get('miss')) for L, v in leads.items()}, flush=True)
    try:
        fv['opsim'] = FV.opsim()
    except Exception as e:  # noqa: BLE001
        fv['opsim'] = dict(err=str(e))
    fv['made'] = S.now_kst().isoformat(timespec='minutes')
    json.dump(fv, open(os.path.join(TR, 'fairval_long.json'), 'w'), ensure_ascii=False, separators=(',', ':'))
    try:
        rep['represent'] = represent(meta, start, end)
    except Exception as e:  # noqa: BLE001
        rep['represent'] = dict(err=str(e))
    rep['sec'] = round(time.time() - t0)
    json.dump(rep, open(REP, 'w'), ensure_ascii=False, separators=(',', ':'))
    print('완료', rep['sec'], '초')
    return rep


if __name__ == '__main__':
    main(float(sys.argv[1]) if len(sys.argv) > 1 else 150)
