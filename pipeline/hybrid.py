"""B-STATION 다중 하이브리드 예측 엔진 (3.0).

층 구조 — 각 층은 실측으로 학습·검증되고, 시험 구간에서 이득이 확인된 층만 운영에 쓴다.
  L1 다중 물리모델   : 바람 6개(ECMWF·GFS·ICON·JMA·Météo-France·UKMO), 파고 4개(MFWAM·ECMWF WAM·GFS Wave·DWD GWAM)
  L2 모델별 통계보정 : 선행시간(0~5일)마다 모델별 선형 MOS(y = a + b·x)
  L3 학습 결합       : (a) 비음수 가중 스태킹(NNLS)  (b) 그래디언트 부스팅(모델값+파향·풍향·시각·선행)
                       → 시험 구간 안전비용이 가장 작은 방식을 선행시간별로 자동 채택
  L4 실측 동화       : 최신 실측과 예측의 차이를 지수 감쇠로 다음 시간들에 반영(시간상수 τ 학습)
  L5 확률 보정       : 선행시간별 잔차 분포(분할 등각)로 위험 초과확률 P(파고>1.0m), P(풍속>8m/s)
판정은 이 확률이 안전비용(5×놓침+오경보)을 최소로 하는 기준 p*를 넘으면 위험으로 본다.

학습 자료: 실제 과거 발표 예보(Open-Meteo Previous Runs) × 기상청 실측(간절곶 파고부이 22483, 울산 조위관측소 695851(항내)).
"""
import json, math, os, warnings
import numpy as np

warnings.filterwarnings('ignore')
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
HC = os.path.join(ROOT, 'ops', 'data', 'train', 'hindcast.json')
OBS = os.path.join(ROOT, 'ops', 'data', 'archive', 'obs_hourly.json')
OBS_TRAIN = os.path.join(ROOT, 'ops', 'data', 'train', 'obs_train.json')
REPORT = os.path.join(ROOT, 'ops', 'data', 'train', 'hybrid_report.json')
MISS_W = 5
VARS = dict(wave=dict(obs=('22483', 'hs'), key='hs', thr=1.0, base='meteofrance_wave', unit='m', dirk='dir'),
            wind=dict(obs=('695851', 'ws'), key='ws', thr=5.0, base='ecmwf_ifs025', unit='m/s', dirk='wd'))
LABEL = dict(meteofrance_wave='MFWAM', ecmwf_wam025='ECMWF WAM', ncep_gfswave025='GFS Wave', gwam='DWD GWAM',
             ecmwf_ifs025='ECMWF IFS', gfs_seamless='NOAA GFS', icon_seamless='DWD ICON', jma_seamless='JMA', meteofrance_seamless='Météo-France',
             ukmo_seamless='UK Met Office')


# ── 지표 ──────────────────────────────────────────────────────────
def metrics(y, p, thr):
    y, p = np.asarray(y, float), np.asarray(p, float)
    ok = ~(np.isnan(y) | np.isnan(p))
    y, p = y[ok], p[ok]
    if len(y) < 10:
        return dict(n=int(len(y)))
    e = p - y
    hit = int(np.sum((y > thr) & (p > thr))); miss = int(np.sum((y > thr) & (p <= thr))); fa = int(np.sum((y <= thr) & (p > thr)))
    return dict(n=int(len(y)), bias=round(float(e.mean()), 3), rmse=round(float(np.sqrt((e * e).mean())), 3), mae=round(float(np.abs(e).mean()), 3),
                r=round(float(np.corrcoef(y, p)[0, 1]), 3) if y.std() > 0 and p.std() > 0 else None,
                hit=hit, miss=miss, fa=fa, go=int(np.sum(p <= thr)), go_ok=int(np.sum((p <= thr) & (y <= thr))), csi=round(hit / (hit + miss + fa), 3) if hit + miss + fa else None, cost=MISS_W * miss + fa)


def brier(y, prob, thr):
    y, prob = np.asarray(y, float), np.asarray(prob, float)
    ok = ~(np.isnan(y) | np.isnan(prob))
    o = (y[ok] > thr).astype(float)
    return round(float(np.mean((prob[ok] - o) ** 2)), 4) if ok.sum() else None


# ── 자료 정렬 ───────────────────────────────────────────────────────
def load(var):
    hc = json.load(open(HC)); ob = {}
    for f in (OBS_TRAIN, OBS):           # 학습용 고정 실측(100일) + 운영 중 쌓이는 실측, 같은 시각은 운영 값 우선
        if os.path.exists(f):
            for k, v in json.load(open(f)).items():
                ob.setdefault(k, {}).update(v)
    cfg = VARS[var]; st, f = cfg['obs']
    t = hc['time']
    y = np.array([((ob.get(k) or {}).get(st) or {}).get(f, np.nan) if ((ob.get(k) or {}).get(st) or {}).get(f) is not None else np.nan for k in t], float)
    src = hc['wave' if var == 'wave' else 'wind']
    models = list(src)
    X, D = {}, {}
    for L in range(6):
        X[L] = np.array([[np.nan if v is None else v for v in src[m][str(L)][cfg['key']]] for m in models], float).T
        D[L] = np.array([np.nan if v is None else v for v in src[cfg['base']][str(L)][cfg['dirk']]], float)
    hour = np.array([int(k[11:13]) for k in t]); doy = np.array([int(k[5:7]) * 31 + int(k[8:10]) for k in t])
    return dict(t=t, y=y, X=X, D=D, models=models, hour=hour, doy=doy)


def features(Xc, d, hour, L):
    rd = np.radians(np.nan_to_num(d))
    return np.column_stack([Xc, Xc.mean(1), Xc.std(1), np.sin(rd), np.cos(rd), np.sin(2 * np.pi * hour / 24), np.cos(2 * np.pi * hour / 24),
                            np.full(len(Xc), L)])


# ── 층별 학습기 ──────────────────────────────────────────────────────
def fit_mos(x, y):
    ok = ~(np.isnan(x) | np.isnan(y))
    if ok.sum() < 30:
        return (0.0, 1.0)
    b, a = np.polyfit(x[ok], y[ok], 1)
    return (float(a), float(b))


def apply_mos(X, mos):
    return np.column_stack([mos[j][0] + mos[j][1] * X[:, j] for j in range(X.shape[1])])


def fit_nnls(Xc, y):
    from scipy.optimize import nnls
    ok = ~(np.isnan(Xc).any(1) | np.isnan(y))
    A = np.column_stack([Xc[ok], np.ones(ok.sum())])
    w, _ = nnls(A, y[ok])
    return w


def pred_nnls(Xc, w):
    return Xc @ w[:-1] + w[-1]


def safety_scale(y, p, thr):
    """판정 임계 근처 안전 비용(5×놓침+오경보)이 최소가 되는 배율(0.90~1.20). 같은 비용이면 1에 가까운 값."""
    best = None
    for s in np.arange(0.90, 1.201, 0.01):
        m = metrics(y, p * s, thr)
        if 'cost' not in m:
            return 1.0
        c = (m['cost'], abs(s - 1))
        if best is None or c < best[0]:
            best = (c, float(round(s, 2)))
    return best[1]


def conformal(resid):
    r = np.sort(resid[~np.isnan(resid)])
    return r


def exceed_prob(pred, resid_sorted, thr):
    """P(y > thr) = P(resid > thr - pred), resid = y - pred (잔차 경험분포)."""
    n = len(resid_sorted)
    if n < 30:
        return np.full(len(pred), np.nan)
    return 1 - np.searchsorted(resid_sorted, thr - pred, side='right') / n


# ── 한 번 학습: 학습 구간(tr)으로 맞추고 검증 구간(va)으로 고른다 ─────────────────
# 점 예측(표시·동요 계산)과 판정 예측(1.0m·5m/s 초과 여부)은 목적이 달라 따로 고른다.
#  · 점 예측 후보: 운영 기준선(op) · 모델별 MOS · NNLS 스태킹 · 부스팅 · 스태킹+부스팅
#  · 판정 후보  : op · 위 후보의 안전 배율판 · 분위 부스팅(60·70·80%) · 초과확률 분류기(기준 p*)
# 챔피언–도전자 규칙: 도전자는 검증 구간에서 기준선보다 10% 이상 좋아야 채택한다(검증 잡음에 흔들리지 않게).
GATE = 0.10


def fit_once(X, F, y, tr, va, thr, bi, op_factor, fit_gb=True):
    from sklearn.ensemble import HistGradientBoostingRegressor, HistGradientBoostingClassifier
    mos = [fit_mos(X[tr, j], y[tr]) for j in range(X.shape[1])]
    Xc = apply_mos(X, mos)
    ok = tr & ~np.isnan(y)
    w = fit_nnls(Xc[ok], y[ok])
    kw = dict(max_iter=200, learning_rate=0.05, max_leaf_nodes=15, min_samples_leaf=30, l2_regularization=1.0, random_state=0)
    gb = HistGradientBoostingRegressor(**kw).fit(F[ok], y[ok])
    pt = dict(op=X[:, bi] * op_factor, mos=Xc[:, bi], stack=pred_nnls(Xc, w), gbm=gb.predict(F))
    pt['blend'] = 0.5 * pt['stack'] + 0.5 * pt['gbm']
    # 점 예측 선택(RMSE, 챔피언 규칙)
    r = {k: metrics(y[va], p[va], thr).get('rmse', 9) for k, p in pt.items()}
    best = min(r, key=r.get)
    point = best if r[best] <= r['op'] * (1 - GATE) else 'op'
    # 판정 후보
    dec = {}
    for k, p in pt.items():
        sc = 1.0 if k == 'op' else safety_scale(y[va], p[va], thr)
        dec[k] = (p * sc, dict(kind='point', base=k, scale=sc))
    qs = {}
    for a in (0.6, 0.7, 0.8):
        qg = HistGradientBoostingRegressor(loss='quantile', quantile=a, **kw).fit(F[ok], y[ok])
        qs[a] = qg
        dec[f'q{int(a * 100)}'] = (qg.predict(F), dict(kind='quantile', a=a))
    clf = HistGradientBoostingClassifier(**kw).fit(F[ok], (y[ok] > thr).astype(int))
    prob = clf.predict_proba(F)[:, 1]
    bp = None
    for ps in np.arange(0.05, 0.96, 0.05):
        d = np.where(prob > ps, thr + 1, thr - 1)
        c = metrics(y[va], d[va], thr).get('cost', 9e9)
        if bp is None or c < bp[0]:
            bp = (c, float(round(ps, 2)))
    dec['clf'] = (np.where(prob > bp[1], thr + 1, thr - 1), dict(kind='clf', pstar=bp[1]))
    cost = {k: metrics(y[va], v[0][va], thr).get('cost', 9e9) for k, v in dec.items()}
    bd = min(cost, key=cost.get)
    decision = bd if cost[bd] <= cost['op'] * (1 - GATE) else 'op'
    return dict(mos=mos, w=w.tolist(), gb=gb, qs=qs, clf=clf, prob=prob, pt=pt, dec=dec, point=point, decision=decision,
                rmse_va=r, cost_va=cost)


def prepare(S, L, var):
    cfg = VARS[var]; has = ~np.isnan(S['y'])
    cov = [np.mean(~np.isnan(S['X'][L][has, j])) for j in range(S['X'][L].shape[1])]
    keep = [j for j, c in enumerate(cov) if c >= 0.8]
    X = S['X'][L][:, keep].copy()
    names = [S['models'][j] for j in keep]
    X = np.where(np.isnan(X), np.nanmean(X, 1, keepdims=True), X)
    F = features(X, S['D'][L], S['hour'], L)
    return X, F, names, names.index(cfg['base'])


KEEP_SERIES = False   # 장기 검증(longval)에서 월·계절별 지표를 내려고 시간별 예측을 남길 때만 켠다
OP_FACTOR = dict(wave=0.92, wind=1.0)
DNV_ALPHA = dict(wave=0.74, wind=0.80)   # 운영 2.x 기준선: MFWAM×0.92 / ECMWF IFS 그대로


# ── 전진 검증(walk-forward): 매주 그 전까지 자료로 다시 학습해 다음 1주를 예측 ──────
def backtest(var, weeks=6, val_days=21):
    S = load(var); cfg = VARS[var]; thr = cfg['thr']; y = S['y']
    t = S['t']; n = len(t)
    last = max(i for i in range(n) if not np.isnan(y[i]))
    res = dict(var=var, thr=thr, unit=cfg['unit'], models=[LABEL[m] for m in S['models']], weeks=weeks, val_days=val_days, leads={}, model={})
    for L in range(6):
        X, F, names, bi = prepare(S, L, var)
        P = {k: np.full(n, np.nan) for k in ('op', 'raw_mean', 'mos', 'stack', 'gbm', 'point', 'decision', 'prob')}
        picks = []
        for wk in range(weeks, 0, -1):
            t1 = last + 1 - (wk - 1) * 168; t0 = t1 - 168
            tc = t0 - 24 * (L + 1)          # 선행 L일 예보 발표 시점까지 들어온 실측만 학습·검증에 쓴다(정보 누출 차단)
            te = np.zeros(n, bool); te[t0:t1] = True
            va = np.zeros(n, bool); va[tc - val_days * 24:tc] = True
            tr = np.zeros(n, bool); tr[:tc - val_days * 24] = True
            M = fit_once(X, F, y, tr, va, thr, bi, OP_FACTOR[var])          # 고르기
            M2 = fit_once(X, F, y, tr | va, va, thr, bi, OP_FACTOR[var])    # 고른 방식을 전체로 다시 맞춤
            for k in ('op', 'mos', 'stack', 'gbm'):
                P[k][te] = M2['pt'][k][te]
            P['raw_mean'][te] = np.nanmean(X[te], 1)
            P['point'][te] = M2['pt'][M['point']][te]
            kind = M['dec'][M['decision']][1]
            if kind['kind'] == 'point':
                d = M2['pt'][kind['base']] * kind['scale']
            elif kind['kind'] == 'quantile':
                d = M2['qs'][kind['a']].predict(F)
            else:
                d = np.where(M2['prob'] > kind['pstar'], thr + 1, thr - 1)
            P['decision'][te] = d[te]; P['prob'][te] = M2['prob'][te]
            # 지역 α 학습: 학습+검증 구간에서 DNV α 방식과 같은 놓침률 이하로 허용 시간을 최대화하는 α — 시험 주에만 적용
            tv = (tr | va) & ~np.isnan(y)
            dnv_rate = np.mean((X[tv, bi] * OP_FACTOR[var] <= DNV_ALPHA[var] * thr) & (y[tv] > thr))
            for nm, ser in (('a_op', M2['pt']['op']), ('a_hyb', M2['pt'][M['point']])):
                best = (None, -1)
                for aa in np.arange(0.40, 1.301, 0.01):
                    go = ser[tv] <= aa * thr
                    if np.mean(go & (y[tv] > thr)) <= dnv_rate and go.sum() > best[1]:
                        best = (aa, go.sum())
                aa = best[0] if best[0] is not None else DNV_ALPHA[var]
                P.setdefault(nm, np.full(n, np.nan))[te] = ser[te] / aa
                P.setdefault(nm + '_val', np.full(n, np.nan))[te] = aa
            picks.append(dict(week=t[t0][:10], point=M['point'], decision=M['decision']))
        te_all = ~np.isnan(P['point'])
        R = dict(members=[LABEL[m] for m in names], picks=picks,
                 **({'_series': dict(t=[t[i] for i in np.where(te_all)[0]], y=y[te_all].tolist(), op=P['op'][te_all].tolist(),
                                     point=P['point'][te_all].tolist(), decision=P['decision'][te_all].tolist(),
                                     prob=P['prob'][te_all].tolist())} if KEEP_SERIES else {}),
                 **{k: metrics(y[te_all], P[k][te_all], thr) for k in ('op', 'raw_mean', 'mos', 'stack', 'gbm', 'point', 'decision')},
                 brier=brier(y[te_all], P['prob'][te_all], thr))
        # 국제 표준 비교: DNV α 방식(한도 × α, 단일 예보) — α 파고 0.74·바람 0.80 (DNV 2011 표 4-2, 예보 B급)
        R['dnv'] = metrics(y[te_all], P['op'][te_all] / DNV_ALPHA[var], thr)
        # 같은 안전 수준 비교(Gintautas·Sørensen 2017 방식): 놓침 시간을 같게 맞췄을 때 「바르게 허용한 작업 시간」
        yt, op_t, pr_t = y[te_all], P['op'][te_all], P['prob'][te_all]
        ok = ~np.isnan(yt)
        yt, op_t, pr_t = yt[ok], op_t[ok], pr_t[ok]
        curve_a = []
        for a in np.arange(0.40, 1.301, 0.02):
            go = op_t <= a * thr
            curve_a.append((round(float(a), 2), int(np.sum(go & (yt > thr))), int(np.sum(go & (yt <= thr)))))
        curve_p = []
        for pp in np.arange(0.01, 0.991, 0.01):
            go = pr_t <= pp
            curve_p.append((round(float(pp), 2), int(np.sum(go & (yt > thr))), int(np.sum(go & (yt <= thr)))))
        dm = R['dnv']['miss']
        best_a = max([c for c in curve_a if c[1] <= dm] or [(None, 0, 0)], key=lambda c: c[2])
        best_p = max([c for c in curve_p if c[1] <= dm] or [(None, 0, 0)], key=lambda c: c[2])
        R['same_safety'] = dict(miss_cap=dm, dnv_go_ok=R['dnv']['go_ok'], alpha_best=best_a, prob_best=best_p,
                                gain_vs_dnv=(round((best_p[2] / R['dnv']['go_ok'] - 1) * 100, 1) if R['dnv']['go_ok'] else None),
                                n_safe=int(np.sum(yt <= thr)), n=int(len(yt)))
        R['curve'] = dict(alpha=curve_a, prob=curve_p)
        R['local_alpha'] = dict(op=metrics(y[te_all], P['a_op'][te_all], thr), hyb=metrics(y[te_all], P['a_hyb'][te_all], thr),
                                alphas_op=[round(float(v), 2) for v in np.unique(P['a_op_val'][te_all][~np.isnan(P['a_op_val'][te_all])])],
                                alphas_hyb=[round(float(v), 2) for v in np.unique(P['a_hyb_val'][te_all][~np.isnan(P['a_hyb_val'][te_all])])])
        clim = np.nanmean((y[:last - weeks * 168] > thr).astype(float))
        R['brier_clim'] = brier(y[te_all], np.full(te_all.sum(), clim), thr)
        res['leads'][str(L)] = R
        # 운영용 최종 모델: 최근 21일 검증으로 고르고 전체로 다시 맞춘다
        tr = np.zeros(n, bool); tr[:last + 1 - val_days * 24] = True
        va = np.zeros(n, bool); va[last + 1 - val_days * 24:last + 1] = True
        M = fit_once(X, F, y, tr, va, thr, bi, OP_FACTOR[var])
        M2 = fit_once(X, F, y, tr | va, va, thr, bi, OP_FACTOR[var])
        pp = M2['pt'][M['point']]
        rs = conformal((y - pp)[(tr | va) & ~np.isnan(y)])
        res['model'][str(L)] = dict(members=names, point=M['point'], decision=M['decision'], dec_kind=M['dec'][M['decision']][1],
                                    mos=M2['mos'], w=M2['w'], pi=[round(float(np.quantile(rs, 0.025)), 3), round(float(np.quantile(rs, 0.975)), 3)],
                                    resid_n=int(len(rs)))
    return res


def _gb_dump(gb):
    import base64, pickle
    return base64.b64encode(pickle.dumps(gb)).decode()


# ── L4 실측 동화 시간상수 학습(선행 0일 = 최신 발표 단기 값 기준) ─────────
def fit_nudge(var, taus=(0.5, 1, 2, 3, 4, 6, 8, 12, 18, 24, 36)):
    S = load(var); y = S['y']; f = S['X'][0][:, S['models'].index(VARS[var]['base'])]
    n = len(y); out = {}
    for tau in taus:
        err = {k: [] for k in range(1, 25)}
        base = {k: [] for k in range(1, 25)}
        for t0 in range(n - 25):
            if np.isnan(y[t0]) or np.isnan(f[t0]):
                continue
            e0 = y[t0] - f[t0]
            for k in range(1, 25):
                if np.isnan(y[t0 + k]) or np.isnan(f[t0 + k]):
                    continue
                err[k].append((f[t0 + k] + e0 * math.exp(-k / tau) - y[t0 + k]) ** 2)
                base[k].append((f[t0 + k] - y[t0 + k]) ** 2)
        out[tau] = ({k: math.sqrt(np.mean(err[k])) for k in err if err[k]}, {k: math.sqrt(np.mean(base[k])) for k in base if base[k]})
    best = min(taus, key=lambda t: sum(out[t][0].values()))
    curve = [dict(k=k, nudged=round(out[best][0][k], 3), base=round(out[best][1][k], 3)) for k in (1, 2, 3, 6, 9, 12, 18, 24)]
    return dict(tau=best, curve=curve)


def deploy_plan(res):
    """전진 검증 6주 결과로 선행시간별 운영 방식을 정한다: 기준선보다 확실히(점 3%·판정 5% 이상) 좋았던 층만 켠다."""
    plan = {}
    for L, R in res['leads'].items():
        pt = R['point'].get('rmse', 9) <= R['op'].get('rmse', 9) * 0.97          # 3% 이상 좋아야 켠다
        dc = R['decision'].get('cost', 9e9) <= R['op'].get('cost', 9e9) * 0.95    # 5% 이상 좋아야 켠다
        plan[L] = dict(point='hybrid' if pt else 'op', decision='hybrid' if dc else 'op',
                       d_rmse=round((R['point']['rmse'] / R['op']['rmse'] - 1) * 100, 1), d_cost=round((R['decision']['cost'] / max(1, R['op']['cost']) - 1) * 100, 1))
    return plan


def train_all():
    import time
    t0 = time.time()
    out = dict(made=None, wave=backtest('wave'), wind=backtest('wind'), nudge=dict(wave=fit_nudge('wave'), wind=fit_nudge('wind')))
    out['plan'] = dict(wave=deploy_plan(out['wave']), wind=deploy_plan(out['wind']))
    out['train_sec'] = round(time.time() - t0)
    import datetime as dt
    out['made'] = dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).isoformat(timespec='minutes')
    json.dump(out, open(REPORT, 'w'), ensure_ascii=False, separators=(',', ':'))
    return out


# ── 운영: 최신 실측까지 다시 학습한 최종 모델 ─────────────────────────────
def train_final(var, val_days=21):
    S = load(var); cfg = VARS[var]; thr = cfg['thr']; y = S['y']; n = len(y)
    last = max(i for i in range(n) if not np.isnan(y[i]))
    out = {}
    for L in range(6):
        X, F, names, bi = prepare(S, L, var)
        tr = np.zeros(n, bool); tr[:last + 1 - val_days * 24] = True
        va = np.zeros(n, bool); va[last + 1 - val_days * 24:last + 1] = True
        M = fit_once(X, F, y, tr, va, thr, bi, OP_FACTOR[var])
        M2 = fit_once(X, F, y, tr | va, va, thr, bi, OP_FACTOR[var])
        pp = M2['pt'][M['point']]
        rs = conformal((y - pp)[(tr | va) & ~np.isnan(y)])
        out[L] = dict(names=names, bi=bi, mos=M2['mos'], w=np.array(M2['w']), gb=M2['gb'], qs=M2['qs'], clf=M2['clf'], point=M['point'],
                      decision=M['decision'], dec_kind=M['dec'][M['decision']][1], resid=rs, thr=thr, op_factor=OP_FACTOR[var])
    return out


def predict(models, members, dirs, hour, L, var):
    """members: {model: value}, dirs: 기준모델 방향, hour: 시각. 반환 dict(point, op, dec_exceed, prob, lo, hi)."""
    m = models[L]
    x = np.array([[members.get(k, np.nan) for k in m['names']]], float)
    if np.isnan(x).all():
        return None
    x = np.where(np.isnan(x), np.nanmean(x), x)
    xc = apply_mos(x, m['mos'])
    F = features(xc, np.array([dirs if dirs is not None else np.nan]), np.array([hour]), L)
    pt = dict(op=x[:, m['bi']] * m['op_factor'], mos=xc[:, m['bi']], stack=pred_nnls(xc, m['w']), gbm=m['gb'].predict(F))
    pt['blend'] = 0.5 * pt['stack'] + 0.5 * pt['gbm']
    point = float(pt[m['point']][0])
    prob = float(m['clf'].predict_proba(F)[0, 1])
    k = m['dec_kind']
    if k['kind'] == 'point':
        dv = float(pt[k['base']][0] * k['scale']); exceed = dv > m['thr']
    elif k['kind'] == 'quantile':
        dv = float(m['qs'][k['a']].predict(F)[0]); exceed = dv > m['thr']
    else:
        dv = None; exceed = prob > k['pstar']
    rs = m['resid']
    return dict(point=round(point, 2), op=round(float(pt['op'][0]), 2), exceed=bool(exceed), dv=round(dv, 2) if dv is not None else None,
                prob=round(prob, 3), lo=round(point + float(np.quantile(rs, 0.025)), 2), hi=round(point + float(np.quantile(rs, 0.975)), 2))


if __name__ == '__main__':
    o = train_all()
    for v in ('wave', 'wind'):
        B = o[v]
        print(f"== {v}")
        for L, R in B['leads'].items():
            g = lambda k: (R[k].get('rmse'), R[k].get('cost'), R[k].get('miss'), R[k].get('fa'))  # noqa: E731
            print(f" L{L} op {g('op')} stack {g('stack')} gbm {g('gbm')} POINT {g('point')} DEC {g('decision')} brier {R['brier']}/{R['brier_clim']} picks {[(p['point'][:2], p['decision']) for p in R['picks']]}")
    print('nudge', {k: (v['tau'], v['curve'][:4]) for k, v in o['nudge'].items()})
    print('plan', json.dumps(o['plan'], ensure_ascii=False))
    print('sec', o['train_sec'])


def prob_at(models, L, value):
    """최종 점 예측 value 에서 임계 초과 확률 — 학습 잔차 경험분포(분할 등각) 기준."""
    m = models[L]; rs = m['resid']
    if value is None or len(rs) < 30:
        return None
    return round(float(1 - np.searchsorted(rs, m['thr'] - value, side='right') / len(rs)), 3)
