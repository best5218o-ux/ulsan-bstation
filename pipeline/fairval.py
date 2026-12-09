"""공정 기준선 검증 — 「우리 방식이 운영 중 쓸 수 있는 가장 단순한 규칙보다 실제로 나은가」를 표본 밖에서 잰다.

심사 지적(기준선 부적절·선택 편향·정보 누출·신뢰구간 없음)을 그대로 검증 설계로 옮겼다.
 1) 기준선(모두 발표 시점까지 들어온 정보만 사용)
    raw      기준 모델 그대로(파고 MFWAM, 바람 ECMWF IFS) — 정박지(E3) 격자
    op       운영 기준선: 파고 MFWAM×0.92, 바람 ECMWF 그대로 (B-STATION 2.x 운영값)
    bias14   op + 직전 14일 평균 편향(실측−op) 보정
    cost14   op × 직전 14일 판정비용(5×놓침+오경보)이 최소인 배율(0.80~1.40)
    dnv      DNV α 규칙: op/α (파고 0.74·바람 0.80) — 판정 전용
    persist  지속예보: 발표 시점의 마지막 실측을 그대로
    hybrid   B-STATION 하이브리드(전진 검증 시험 주 예측) — 있으면
 2) 채택 결정 구간과 보고 구간 분리: 시험 기간 앞쪽 절반에서 「무엇을 켤지」 정하고, 뒤쪽 절반 성과만 보고한다.
 3) 하루 단위 블록 부트스트랩(2,000회) 95% 신뢰구간 — 시간 자료의 자기상관을 그대로 둔 채 표본 불확실성을 잰다.
 4) 판정 지표: 놓침·오경보·POD·FAR·CSI·판정비용, 독립 사건 수(6시간 넘게 끊기면 다른 사건).
 5) 실측 동화(1~6시간 앞): 원 모델 vs 지속예보 vs 동화(τ는 결정 구간에서만 고름).
 6) 지역 α: DNV 값과 묶지 않고, 결정 구간에서 「놓친 시간 ≤ 전체의 1%」를 만족하는 가장 큰 α를 정해 보고 구간에 적용.
 7) 확률예보: Brier·BSS(기후값 대비)와 신뢰도(10구간).
결과: ops/data/train/fairval_report.json (단기 6주) / fairval_long.json (장기)
"""
import json, math, os, sys
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hybrid as H  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
TR = os.path.join(ROOT, 'ops', 'data', 'train')
MISS_W = 5
BOOT = 2000


def _m(y, p, thr):
    ok = ~(np.isnan(y) | np.isnan(p))
    y, p = y[ok], p[ok]
    if len(y) < 10:
        return None
    hit = int(np.sum((y > thr) & (p > thr))); miss = int(np.sum((y > thr) & (p <= thr))); fa = int(np.sum((y <= thr) & (p > thr)))
    go_ok = int(np.sum((p <= thr) & (y <= thr)))
    e = p - y
    return dict(n=int(len(y)), rmse=float(np.sqrt(np.mean(e * e))), bias=float(e.mean()), hit=hit, miss=miss, fa=fa, go_ok=go_ok,
                pod=hit / (hit + miss) if hit + miss else None, far=fa / (hit + fa) if hit + fa else None,
                csi=hit / (hit + miss + fa) if hit + miss + fa else None, cost=MISS_W * miss + fa)


def _round(d):
    return {k: (round(v, 3) if isinstance(v, float) else v) for k, v in d.items()} if d else d


def events(y, thr, gap=6):
    """초과 시간을 6시간 넘게 끊기면 다른 사건으로 센다."""
    idx = np.where(~np.isnan(y) & (y > thr))[0]
    if not len(idx):
        return 0
    return int(1 + np.sum(np.diff(idx) > gap))


def boot_diff(y, a, b, thr, days, B=BOOT, seed=0):
    """일 단위 블록 부트스트랩: (a − b)의 판정비용·RMSE 차이 95% 구간. 음수면 a가 낫다."""
    ud = np.unique(days)
    groups = [np.where(days == d)[0] for d in ud]
    rs = np.random.RandomState(seed)
    dc, dr = [], []
    for _ in range(B):
        pick = rs.randint(0, len(groups), len(groups))
        ix = np.concatenate([groups[i] for i in pick])
        ma, mb = _m(y[ix], a[ix], thr), _m(y[ix], b[ix], thr)
        if not ma or not mb:
            continue
        dc.append(ma['cost'] - mb['cost']); dr.append(ma['rmse'] - mb['rmse'])
    q = lambda v: [round(float(np.quantile(v, .025)), 3), round(float(np.quantile(v, .975)), 3)] if v else None  # noqa: E731
    return dict(cost=q(dc), rmse=q(dr), p_better_cost=round(float(np.mean(np.array(dc) < 0)), 3) if dc else None)


def rolling_bias(y, p, lag, win=336):
    """시각 t에서: [t−lag−win, t−lag) 구간의 평균(실측−예보)."""
    n = len(y); d = y - p; ok = ~np.isnan(d)
    cs = np.concatenate([[0], np.cumsum(np.where(ok, d, 0))]); cn = np.concatenate([[0], np.cumsum(ok)])
    out = np.full(n, np.nan)
    for t in range(n):
        hi = t - lag; lo = hi - win
        if lo < 0:
            continue
        c = cn[hi] - cn[lo]
        if c >= 72:
            out[t] = (cs[hi] - cs[lo]) / c
    return out


def rolling_costopt(y, p, lag, thr, win=336):
    """하루마다 [t−lag−win, t−lag) 구간에서 판정비용 최소 배율(0.80~1.40, 같으면 1에 가까운 값)."""
    n = len(y); out = np.full(n, np.nan); cache = {}
    scales = np.round(np.arange(0.80, 1.401, 0.02), 2)
    for t in range(n):
        hi = (t - lag) // 24 * 24; lo = hi - win
        if lo < 0:
            continue
        if hi not in cache:
            yy, pp = y[lo:hi], p[lo:hi]; ok = ~(np.isnan(yy) | np.isnan(pp))
            if ok.sum() < 72:
                cache[hi] = np.nan
            else:
                best = None
                for s in scales:
                    q = pp[ok] * s
                    c = MISS_W * np.sum((yy[ok] > thr) & (q <= thr)) + np.sum((yy[ok] <= thr) & (q > thr))
                    key = (c, abs(s - 1))
                    if best is None or key < best[0]:
                        best = (key, s)
                cache[hi] = best[1]
        out[t] = cache[hi]
    return out


def lagged(y, lag):
    out = np.full(len(y), np.nan)
    if lag < len(y):
        out[lag:] = y[:-lag] if lag else y
    return out


def alpha_unconstrained(y, op, thr, sel, rep, target=0.01):
    """결정 구간에서 「놓친 시간 / 전체 시간 ≤ target」을 만족하는 가장 큰 α(허용시간 최대) → 보고 구간에 적용."""
    curve = []
    ys, ps = y[sel], op[sel]; ok = ~(np.isnan(ys) | np.isnan(ps)); ys, ps = ys[ok], ps[ok]
    for a in np.round(np.arange(0.30, 1.301, 0.02), 2):
        go = ps <= a * thr
        curve.append(dict(a=float(a), miss_rate=round(float(np.mean(go & (ys > thr))), 4), go_ok=int(np.sum(go & (ys <= thr)))))
    okc = [c for c in curve if c['miss_rate'] <= target]
    best = max(okc, key=lambda c: c['go_ok'])['a'] if okc else min(c['a'] for c in curve)
    yr, pr = y[rep], op[rep]; okr = ~(np.isnan(yr) | np.isnan(pr))
    go = pr[okr] <= best * thr
    return dict(target=target, alpha=best, curve=curve,
                report=dict(miss_rate=round(float(np.mean(go & (yr[okr] > thr))), 4), go_ok=int(np.sum(go & (yr[okr] <= thr))), n=int(okr.sum())))


def reliability(y, prob, thr, bins=10):
    ok = ~(np.isnan(y) | np.isnan(prob)); o = (y[ok] > thr).astype(float); pr = prob[ok]
    out = []
    for i in range(bins):
        m = (pr >= i / bins) & (pr < (i + 1) / bins + (1e-9 if i == bins - 1 else 0))
        if m.sum() >= 5:
            out.append(dict(bin=[i / bins, (i + 1) / bins], n=int(m.sum()), p=round(float(pr[m].mean()), 3), obs=round(float(o[m].mean()), 3)))
    return out


def run(var, hyb_series=None, split=0.5, thr=None):
    S = H.load(var); cfg = H.VARS[var]; thr = thr or cfg['thr']
    y_all = S['y']; t_all = S['t']; bi = S['models'].index(cfg['base'])
    out = dict(var=var, thr=thr, unit=cfg['unit'], leads={})
    for L in range(6):
        raw = S['X'][L][:, bi]
        op = raw * H.OP_FACTOR[var]
        lag = 24 * L + 6                      # 발표 시점까지 들어온 실측: 선행 L일 + 자료 지연 6시간
        P = dict(raw=raw, op=op, bias14=op + rolling_bias(y_all, op, lag), cost14=op * rolling_costopt(y_all, op, lag, thr),
                 persist=lagged(y_all, lag))
        if hyb_series and str(L) in hyb_series:
            hs = hyb_series[str(L)]; pos = {k: i for i, k in enumerate(t_all)}
            for k in ('point', 'decision', 'prob'):
                arr = np.full(len(y_all), np.nan)
                for tk, v in zip(hs['t'], hs.get(k) or []):
                    if tk in pos and v is not None:
                        arr[pos[tk]] = v
                P['hyb_' + k] = arr
        # 시험 기간 = 하이브리드 시험 주(있으면) 아니면 모든 기준선이 다 있는 구간
        mask = ~np.isnan(y_all)
        for k in ('op', 'bias14', 'cost14', 'persist'):
            mask &= ~np.isnan(P[k])
        if 'hyb_point' in P:
            mask &= ~np.isnan(P['hyb_point'])
        idx = np.where(mask)[0]
        if len(idx) < 200:
            continue
        cut = idx[int(len(idx) * split)]
        sel = mask & (np.arange(len(y_all)) < cut); rep = mask & (np.arange(len(y_all)) >= cut)
        days = np.array([t_all[i][:10] for i in range(len(y_all))])
        dec = dict(op=op, dnv=op / H.DNV_ALPHA[var], bias14=P['bias14'], cost14=P['cost14'], persist=P['persist'], raw=raw)
        if 'hyb_decision' in P:
            dec['hyb'] = P['hyb_decision']
        pt = dict(raw=raw, op=op, bias14=P['bias14'], persist=P['persist'])
        if 'hyb_point' in P:
            pt['hyb'] = P['hyb_point']
        R = dict(period=dict(select=[t_all[idx[0]], t_all[cut - 1]], report=[t_all[cut], t_all[idx[-1]]]),
                 n=dict(select=int(sel.sum()), report=int(rep.sum())),
                 events=dict(select=events(np.where(sel, y_all, np.nan), thr), report=events(np.where(rep, y_all, np.nan), thr)),
                 exceed_hours=dict(select=int(np.sum(sel & (y_all > thr))), report=int(np.sum(rep & (y_all > thr)))))
        for part, m in (('select', sel), ('report', rep)):
            R[part] = dict(point={k: _round(_m(y_all[m], v[m], thr)) for k, v in pt.items()},
                           decision={k: _round(_m(y_all[m], v[m], thr)) for k, v in dec.items()})
        # 채택 규칙(결정 구간에서만): 단순 기준선 중 최선 vs 하이브리드
        simple = [k for k in dec if k not in ('hyb', 'raw')]
        best_simple = min(simple, key=lambda k: R['select']['decision'][k]['cost'])
        best_simple_pt = min([k for k in pt if k not in ('hyb', 'raw')], key=lambda k: R['select']['point'][k]['rmse'])
        R['adopt'] = dict(decision_baseline=best_simple, point_baseline=best_simple_pt)
        if 'hyb' in dec:
            R['adopt']['decision'] = 'hyb' if R['select']['decision']['hyb']['cost'] <= 0.95 * R['select']['decision'][best_simple]['cost'] else best_simple
            R['adopt']['point'] = 'hyb' if R['select']['point']['hyb']['rmse'] <= 0.97 * R['select']['point'][best_simple_pt]['rmse'] else best_simple_pt
            # 보고 구간: 하이브리드 − 최선 단순 기준선(결정 구간에서 고른 것)
            R['boot_report'] = dict(decision_vs=best_simple, decision=boot_diff(y_all[rep], dec['hyb'][rep], dec[best_simple][rep], thr, days[rep]),
                                    point_vs=best_simple_pt, point=boot_diff(y_all[rep], pt['hyb'][rep], pt[best_simple_pt][rep], thr, days[rep], seed=1))
        R['boot_report_op'] = {k: boot_diff(y_all[rep], dec[k][rep], op[rep], thr, days[rep], seed=2) for k in dec if k != 'op'}
        R['alpha'] = alpha_unconstrained(y_all, op, thr, sel, rep)
        R['dnv_report'] = _round(_m(y_all[rep], op[rep] / H.DNV_ALPHA[var], thr))
        if 'hyb_prob' in P:
            pr = P['hyb_prob']; o = (y_all > thr).astype(float)
            clim = np.nanmean(o[:idx[0]]) if idx[0] > 100 else np.nanmean(o[sel])
            okr = rep & ~np.isnan(pr)
            bs = float(np.mean((pr[okr] - o[okr]) ** 2)); bc = float(np.mean((clim - o[okr]) ** 2))
            R['prob'] = dict(brier=round(bs, 4), brier_clim=round(bc, 4), bss=round(1 - bs / bc, 3) if bc > 0 else None,
                             reliability=reliability(y_all[okr], pr[okr], thr))
        out['leads'][str(L)] = R
    out['nowcast'] = nowcast(S, var, thr, bi)
    return out


def nowcast(S, var, thr, bi):
    """1~6시간 앞: 원 모델(선행 0일) vs 지속예보 vs 실측 동화(τ는 앞쪽 절반에서 고름, 뒤쪽 절반 보고)."""
    y = S['y']; f = S['X'][0][:, bi] * H.OP_FACTOR[var]; n = len(y)
    days = np.array([k[:10] for k in S['t']])
    valid = np.where(~np.isnan(y) & ~np.isnan(f))[0]
    if len(valid) < 400:
        return None
    cut = valid[len(valid) // 2]
    taus = (0.5, 1, 2, 3, 4, 6, 8, 12, 18, 24, 36)
    res = {}
    for k in (1, 2, 3, 6):
        t0 = np.arange(n - k); tt = t0 + k
        ok = ~np.isnan(y[t0]) & ~np.isnan(f[t0]) & ~np.isnan(y[tt]) & ~np.isnan(f[tt])
        t0, tt = t0[ok], tt[ok]
        e0 = y[t0] - f[t0]
        selm = tt < cut; repm = tt >= cut
        best = min(taus, key=lambda tau: np.mean((f[tt][selm] + e0[selm] * math.exp(-k / tau) - y[tt][selm]) ** 2))
        nud = f[tt] + e0 * math.exp(-k / best); per = y[t0]; raw = f[tt]; yy = y[tt]
        res[str(k)] = dict(tau=best, n=int(repm.sum()),
                           raw=_round(_m(yy[repm], raw[repm], thr)), persist=_round(_m(yy[repm], per[repm], thr)), nudged=_round(_m(yy[repm], nud[repm], thr)),
                           nudged_vs_persist=boot_diff(yy[repm], nud[repm], per[repm], thr, days[tt][repm], B=1000, seed=3),
                           persist_vs_raw=boot_diff(yy[repm], per[repm], raw[repm], thr, days[tt][repm], B=1000, seed=4))
    return res


def opsim(split=0.5, W=6, ws_thr=5.0, hs_thr=1.0, wind_rule='dnv', wave_rule='op', use_wind=False, nboot=2000, block_days=1):
    """작업 시작 판정 모의(매시 시작 후보, 작업 W시간). 실측(간절곶 파고·울산 조위관측소(항내) 풍속)을 「정박지 실측」 대리로 쓴다.
    현행 대리 : 시작 시각 실측이 기준 이내(선장이 현장에서 보는 바람) AND 원 모델(선행 0일)이 작업 시간 내내 기준 이내
    B-STATION: 시작 시각 실측이 기준 이내 AND 실측을 동화한 보정 예보(바람 DNV α·파고 운영 기준선)가 작업 시간 내내 기준 이내
    결과(보고 구간): 시작 허용 수, 작업 중 기준 초과(중단) 수·비율, 끝까지 된 작업 수, 놓친 작업 창(실제로는 됐는데 보류) 수.
    use_wind=False(기본): 바람 실측 대리(항내 조위관측소)는 외해 부이 바람의 약 0.4배라 정박지 바람을 대표하지 못한다 → 파고만으로 모의한다.
    중단율 차이는 일(日) 단위 블록 부트스트랩 95% 구간을 함께 낸다(사건이 적으므로)."""
    Sw, Sv = H.load('wave'), H.load('wind')
    assert Sw['t'] == Sv['t']
    t = Sw['t']; n = len(t)
    yh, yw = Sw['y'], Sv['y']
    fh = Sw['X'][0][:, Sw['models'].index(H.VARS['wave']['base'])] * H.OP_FACTOR['wave']
    fw = Sv['X'][0][:, Sv['models'].index(H.VARS['wind']['base'])] * H.OP_FACTOR['wind']
    tau = dict(wave=6, wind=3)
    cw = fw / (H.DNV_ALPHA['wind'] if wind_rule == 'dnv' else 1.0)
    ch = fh / (H.DNV_ALPHA['wave'] if wave_rule == 'dnv' else 1.0)
    starts = [s for s in range(n - W) if not np.isnan(yh[s:s + W]).any() and not np.isnan(yw[s:s + W]).any()
              and not np.isnan(fh[s:s + W]).any() and not np.isnan(fw[s:s + W]).any()]
    cut = starts[int(len(starts) * split)] if starts else 0
    def judge(s, mode):
        if yh[s] > hs_thr or (use_wind and yw[s] > ws_thr):
            return False
        k = np.arange(W)
        if mode == 'now':
            return bool((not use_wind or np.all(fw[s:s + W] <= ws_thr)) and np.all(fh[s:s + W] <= hs_thr))
        nw = cw[s:s + W] + (yw[s] - cw[s]) * np.exp(-k / tau['wind'])
        nh = ch[s:s + W] + (yh[s] - ch[s]) * np.exp(-k / tau['wave'])
        return bool((not use_wind or np.all(nw <= ws_thr)) and np.all(nh <= hs_thr))
    out = dict(W=W, thr=dict(ws=ws_thr if use_wind else None, hs=hs_thr), rules=dict(wind=wind_rule if use_wind else '제외(정박지 대표 바람 실측 없음)', wave=wave_rule), tau=tau)
    for part, ss in (('select', [s for s in starts if s < cut]), ('report', [s for s in starts if s >= cut])):
        if not ss:
            continue
        ok_true = {s: bool(np.all(yh[s:s + W] <= hs_thr) and (not use_wind or np.all(yw[s:s + W] <= ws_thr))) for s in ss}
        r = dict(period=[t[ss[0]], t[ss[-1]]], candidates=len(ss), truly_workable=int(sum(ok_true.values())))
        for mode in ('now', 'bst'):
            go = [s for s in ss if judge(s, mode)]
            ab = [s for s in go if not ok_true[s]]
            lost = [s for s in ss if ok_true[s] and s not in set(go)]
            r[mode] = dict(go=len(go), aborted=len(ab), abort_rate=round(len(ab) / len(go), 3) if go else None, completed=len(go) - len(ab),
                           lost_windows=len(lost), days_with_abort=len({t[s][:10] for s in ab}))
        # 일 단위 블록 부트스트랩: 중단 수·놓친 창 수의 차이(B-STATION − 현행)
        d0 = sorted({t[s][:10] for s in ss}); key = {d: d0[(d0.index(d) // block_days) * block_days] for d in d0}
        days = sorted(set(key.values())); byday = {d: [s for s in ss if key[t[s][:10]] == d] for d in days}
        G = {m: {s for s in ss if judge(s, m)} for m in ('now', 'bst')}
        rng = np.random.default_rng(20261210); dab, dlost = [], []
        for _ in range(nboot):
            pick = [s for d in rng.choice(days, len(days)) for s in byday[d]]
            a = {m: sum(1 for s in pick if s in G[m] and not ok_true[s]) for m in G}
            l = {m: sum(1 for s in pick if ok_true[s] and s not in G[m]) for m in G}
            dab.append(a['bst'] - a['now']); dlost.append(l['bst'] - l['now'])
        r['boot'] = dict(n_days=len(d0), block_days=block_days, d_aborted=[float(np.percentile(dab, 2.5)), float(np.percentile(dab, 97.5))],
                         d_lost=[float(np.percentile(dlost, 2.5)), float(np.percentile(dlost, 97.5))])
        out[part] = r
    return out


def main(hc=None, obs_train=None, out_name='fairval_report.json', weeks=6, hyb=True):
    if hc:
        H.HC = hc
    if obs_train:
        H.OBS_TRAIN = obs_train
    rep = dict(made=None, note='모든 기준선은 발표 시점(선행 L일+6시간 전)까지 들어온 실측만 사용. 결정 구간에서 고르고 보고 구간만 보고.')
    for var in ('wave', 'wind'):
        series = None
        if hyb:
            H.KEEP_SERIES = True
            B = H.backtest(var, weeks=weeks)
            series = {L: R['_series'] for L, R in B['leads'].items() if '_series' in R}
        rep[var] = run(var, series)
        rep[var + '_full'] = run(var, None)          # 하이브리드 없이 단순 기준선만 — 자료 전 기간(사건 수 확대)
        if var == 'wind':
            rep['wind8'] = run('wind', series, thr=8.0)
    rep['opsim'] = dict(wave=opsim(), note='바람은 정박지 대표 실측이 없어 제외(항내 조위관측소 = 외해 부이의 약 0.4배, wind_repr.json)')
    import datetime as dt
    rep['made'] = dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).isoformat(timespec='minutes')
    json.dump(rep, open(os.path.join(TR, out_name), 'w'), ensure_ascii=False, separators=(',', ':'))
    return rep


if __name__ == '__main__':
    r = main()
    for var in ('wave', 'wind', 'wind8'):
        for L, R in r[var]['leads'].items():
            rr = R['report']['decision']
            print(var, L, R['events'], {k: (v['miss'], v['fa'], v['cost']) for k, v in rr.items() if v}, R.get('adopt'),
                  (R.get('boot_report') or {}).get('decision'))
