"""전국 관측소 위치별 물리모델 10개 과거 발표 예보(선행 0~5일) — Open-Meteo Previous Runs.
결과: ops/data/train/hindcast_nation.npz (float32) — wind[st, model, lead, t], wave[st, model, lead, t], wdir/vdir[st, lead, t]"""
import json, os, sys, time, urllib.request
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sources as S  # noqa: E402
from hindcast import WIND_MODELS, WAVE_MODELS  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
OBS = os.path.join(ROOT, 'ops', 'data', 'train', 'obs_nation.json')
OUT = os.path.join(ROOT, 'ops', 'data', 'train', 'hindcast_nation.npz')
L = range(6)


def get(url):
    for i in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=S.UA), timeout=180) as r:
                return json.loads(r.read())
        except Exception as e:  # noqa: BLE001
            if i == 3:
                raise
            time.sleep(10 * (i + 1))


def sfx(l):
    return '' if l == 0 else f'_previous_day{l}'


def main(min_cov=0.5, days=92, batch=10, max_st=40):
    ob = json.load(open(OBS))
    T = ob['time']
    cov = lambda d, s: np.mean([v is not None for v in d.get(s, [])]) if s in d else 0  # noqa: E731
    cand = [s for s in ob['meta'] if max(cov(ob['hs'], s), cov(ob['ws'], s)) >= min_cov and ob['meta'][s]['lat']]
    # Open-Meteo 하루 한도(약 1만 호출 환산) 안에 들도록 자료가 많은 지점 max_st 곳(울산 두 지점은 반드시 포함)
    cand.sort(key=lambda s: -(cov(ob['hs'], s) + cov(ob['ws'], s)))
    must = [s for s in ('22483', '695851') if s in ob['meta']]
    sts = must + [s for s in cand if s not in must][:max_st - len(must)]
    print('지점', len(sts))
    nT = len(T); idx = {t: i for i, t in enumerate(T)}
    W = np.full((len(sts), len(WIND_MODELS), 6, nT), np.nan, np.float32)
    V = np.full((len(sts), len(WAVE_MODELS), 6, nT), np.nan, np.float32)
    WD = np.full((len(sts), 6, nT), np.nan, np.float32); VD = np.full((len(sts), 6, nT), np.nan, np.float32)
    for b0 in range(0, len(sts), batch):
        grp = sts[b0:b0 + batch]
        lat = ','.join(str(ob['meta'][s]['lat']) for s in grp); lon = ','.join(str(ob['meta'][s]['lon']) for s in grp)
        for mi, m in enumerate(WIND_MODELS):
            v = ','.join(f'wind_speed_10m{sfx(l)}' for l in L) + (',' + ','.join(f'wind_direction_10m{sfx(l)}' for l in L) if mi == 0 else '')
            d = get(f'https://previous-runs-api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}&hourly={v}&models={m}'
                    f'&past_days={days}&forecast_days=1&wind_speed_unit=ms&timezone=Asia%2FSeoul')
            d = d if isinstance(d, list) else [d]
            for j, dd in enumerate(d):
                h = dd['hourly']; ii = [idx.get(t, -1) for t in h['time']]
                for l in L:
                    for k, t in enumerate(ii):
                        if t >= 0:
                            x = h[f'wind_speed_10m{sfx(l)}'][k]
                            if x is not None:
                                W[b0 + j, mi, l, t] = x
                            if mi == 0:
                                x = h[f'wind_direction_10m{sfx(l)}'][k]
                                if x is not None:
                                    WD[b0 + j, l, t] = x
        for mi, m in enumerate(WAVE_MODELS):
            v = ','.join(f'wave_height{sfx(l)}' for l in L) + (',' + ','.join(f'wave_direction{sfx(l)}' for l in L) if mi == 0 else '')
            try:
                d = get(f'https://marine-api.open-meteo.com/v1/marine?latitude={lat}&longitude={lon}&hourly={v}&models={m}'
                        f'&past_days={days}&forecast_days=1&timezone=Asia%2FSeoul&cell_selection=sea')
            except Exception as e:  # noqa: BLE001
                print('wave fail', m, b0, e); continue
            d = d if isinstance(d, list) else [d]
            for j, dd in enumerate(d):
                h = dd.get('hourly') or {}; ii = [idx.get(t, -1) for t in h.get('time', [])]
                for l in L:
                    arr = h.get(f'wave_height{sfx(l)}') or []
                    for k, t in enumerate(ii):
                        if t >= 0 and k < len(arr) and arr[k] is not None:
                            V[b0 + j, mi, l, t] = arr[k]
                    if mi == 0:
                        arr = h.get(f'wave_direction{sfx(l)}') or []
                        for k, t in enumerate(ii):
                            if t >= 0 and k < len(arr) and arr[k] is not None:
                                VD[b0 + j, l, t] = arr[k]
        print('batch', b0, flush=True)
    np.savez_compressed(OUT, sts=np.array(sts), time=np.array(T), W=W, V=V, WD=WD, VD=VD)
    print('저장', OUT, W.shape, V.shape, 'wave 유효', float(np.mean(~np.isnan(V[:, 0, 1]))), 'wind 유효', float(np.mean(~np.isnan(W[:, 0, 1]))))


if __name__ == '__main__':
    main()
