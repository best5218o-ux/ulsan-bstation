"""전국 통합 학습(다지점 풀링) — 울산 단독 학습과 같은 울산 시험 주간에서 맞대결.

변형(모두 같은 자료·같은 시험 주간, 시험 주 시작 전 자료만 학습 — 미래 정보 누출 없음):
  op      운영 기준선(파고 MFWAM×0.92, 바람 ECMWF IFS)
  local   울산 지점만으로 학습한 부스팅(현 방식의 학습기)
  pooled  전국 관측소 + 울산으로 학습한 부스팅(지점 특성: 위경도·관측소 종류·모델 기후값·지점 편차)
  pooled+ pooled 예측을 울산 학습 구간으로 선형 재보정(전역 모델 + 지역 보정)
  zero    울산을 학습에서 완전히 뺀 전국 모델(처음 가는 항만에 바로 쓸 수 있는지)
참고 방식: 관측소 임베딩·지점 특성으로 여러 지점을 한 모델에 학습(Rasp & Lerch 2018, MWR).
"""
import json, os, sys, time, warnings
import numpy as np

warnings.filterwarnings('ignore')
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hybrid as H  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
OBS = os.path.join(ROOT, 'ops', 'data', 'train', 'obs_nation.json')
HC = os.path.join(ROOT, 'ops', 'data', 'train', 'hindcast_nation.npz')
OUT = os.path.join(ROOT, 'ops', 'data', 'train', 'nation_report.json')
TARGET = dict(wave='22483', wind='695851')
THR = dict(wave=1.0, wind=5.0)
OPF = dict(wave=0.92, wind=1.0)
TYPES = ['B', 'C', 'N', 'L', 'F', 'D', 'J']


def load(var):
    ob = json.load(open(OBS)); z = np.load(HC, allow_pickle=False)
    sts = [str(s) for s in z['sts']]; T = [str(t) for t in z['time']]
    key = 'hs' if var == 'wave' else 'ws'
    Y = np.array([[np.nan if v is None else v for v in ob[key].get(s, [None] * len(T))] for s in sts], float)
    X = z['V'] if var == 'wave' else z['W']
    Dd = z['VD'] if var == 'wave' else z['WD']
    meta = [ob['meta'][s] for s in sts]
    return sts, T, Y, X.astype(float), Dd.astype(float), meta


def feats(X, Dd, meta, L, si, idx, hour, clim, bias):
    """X[st, model, lead, t] → 행렬. idx: 시간 인덱스 배열."""
    x = X[si, :, L, :][:, idx].T                     # (n, models)
    rm = np.nanmean(x, 1, keepdims=True)
    x = np.where(np.isnan(x), rm, x)
    d = np.radians(np.nan_to_num(Dd[si, L, idx]))
    m = meta[si]
    ty = [1.0 if m['type'] == k else 0.0 for k in TYPES]
    n = len(idx)
    return np.column_stack([x, x.mean(1), x.std(1), np.sin(d), np.cos(d), np.sin(2 * np.pi * hour[idx] / 24), np.cos(2 * np.pi * hour[idx] / 24),
                            np.full(n, m['lat']), np.full(n, m['lon']), np.tile(ty, (n, 1)), np.full(n, clim[si]), np.full(n, bias[si])])


def run(var, weeks=6, leads=(0, 1, 2, 3, 4, 5), other_cap=80000, seed=0):
    from sklearn.ensemble import HistGradientBoostingRegressor
    sts, T, Y, X, Dd, meta = load(var)
    tgt = sts.index(TARGET[var]); thr = THR[var]
    hour = np.array([int(t[11:13]) for t in T]); nT = len(T)
    yu = Y[tgt]
    last = max(i for i in range(nT) if not np.isnan(yu[i]))
    base_m = 0  # 기준 모델 = 목록 첫 번째(MFWAM / ECMWF IFS)
    kw = dict(max_iter=200, learning_rate=0.05, max_leaf_nodes=31, min_samples_leaf=40, l2_regularization=1.0, random_state=0)
    rs = np.random.RandomState(seed)
    out = dict(var=var, thr=thr, n_stations=int(np.sum([np.mean(~np.isnan(Y[s])) > 0.3 for s in range(len(sts))])), target=TARGET[var],
               target_name=meta[tgt]['name'], leads={})
    for L in leads:
        P = {k: np.full(nT, np.nan) for k in ('op', 'local', 'pooled', 'pooled_cal', 'zero')}
        for wk in range(weeks, 0, -1):
            t1 = last + 1 - (wk - 1) * 168; t0 = t1 - 168
            tr_idx = np.arange(0, t0); te_idx = np.arange(t0, t1)
            clim = np.nanmean(X[:, base_m, L, :t0], 1)
            bias = np.array([np.nanmean(Y[s, :t0] - X[s, base_m, L, :t0]) if np.sum(~np.isnan(Y[s, :t0] - X[s, base_m, L, :t0])) > 48 else np.nan for s in range(len(sts))])
            bias_zero = bias.copy(); bias_zero[tgt] = np.nan
            # 학습 행 구성
            def rows(stations, bias_vec):
                Fs, ys = [], []
                for s in stations:
                    ok = tr_idx[~np.isnan(Y[s, tr_idx]) & ~np.isnan(X[s, base_m, L, tr_idx])]
                    if len(ok) < 100:
                        continue
                    Fs.append(feats(X, Dd, meta, L, s, ok, hour, clim, bias_vec)); ys.append(Y[s, ok])
                return Fs, ys
            others = [s for s in range(len(sts)) if s != tgt]
            Fo, yo = rows(others, bias)
            Fu, yuu = rows([tgt], bias)
            Fo = np.vstack(Fo); yo = np.concatenate(yo)
            if len(yo) > other_cap:
                k = rs.choice(len(yo), other_cap, replace=False); Fo, yo = Fo[k], yo[k]
            Ft = feats(X, Dd, meta, L, tgt, te_idx, hour, clim, bias)
            Ftz = feats(X, Dd, meta, L, tgt, te_idx, hour, clim, bias_zero)
            P['op'][te_idx] = X[tgt, base_m, L, te_idx] * OPF[var]
            if Fu:
                g = HistGradientBoostingRegressor(**kw).fit(Fu[0], yuu[0]); P['local'][te_idx] = g.predict(Ft)
                gp = HistGradientBoostingRegressor(**kw).fit(np.vstack([Fo] + Fu * 3), np.concatenate([yo] + yuu * 3))  # 울산 행 가중 3배
                pp = gp.predict(Ft); P['pooled'][te_idx] = pp
                # 지역 재보정: 울산 학습 구간에서 pooled 예측 vs 실측 선형
                ptr = gp.predict(Fu[0]); b, a = np.polyfit(ptr, yuu[0], 1)
                P['pooled_cal'][te_idx] = a + b * pp
            # 울산 완전 제외
            Foz, yoz = rows(others, bias_zero)
            Foz = np.vstack(Foz); yoz = np.concatenate(yoz)
            if len(yoz) > other_cap:
                k = rs.choice(len(yoz), other_cap, replace=False); Foz, yoz = Foz[k], yoz[k]
            gz = HistGradientBoostingRegressor(**kw).fit(Foz, yoz); P['zero'][te_idx] = gz.predict(Ftz)
        te = ~np.isnan(P['local']) & ~np.isnan(yu)
        out['leads'][str(L)] = {k: H.metrics(yu[te], v[te], thr) for k, v in P.items()}
        r = out['leads'][str(L)]
        print(var, L, {k: (r[k].get('rmse'), r[k].get('cost')) for k in r}, flush=True)
    return out


def main():
    t0 = time.time()
    rep = dict(wave=run('wave'), wind=run('wind'))
    rep['sec'] = round(time.time() - t0)
    import datetime as dt
    rep['made'] = dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).isoformat(timespec='minutes')
    json.dump(rep, open(OUT, 'w'), ensure_ascii=False, separators=(',', ':'))
    print('sec', rep['sec'])


if __name__ == '__main__':
    main()
