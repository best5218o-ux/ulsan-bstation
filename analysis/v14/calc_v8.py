"""v14(측정 우선): 일본 1.9 운용조건 + 일관 규칙(동요 초과면 ①이어도 중지) + 불확실 구간.
A ①만 / B ① 또는 ②(②=BEM 모델이 맞다고 가정) / C 資料2 일치(PCTC: 5m/s 넘으면 ② 불가 = A와 같음)
불확실 구간 = 풍속 5~12m/s·파고 1.0m 이하(②만이 판정할 수 있는 시간). ※2 가는 계류삭(파고 0.5m) 변형.
대기: 완벽 예보 / 운영 흐름(시작 판정에 DNV α: 풍속÷0.80, 파고÷0.74)."""
import json, numpy as np
src = open('calc_v7.py').read()
exec(src.split("\ndef run(")[0])
def run(ws, hsv, mo_k, rule, hs1=1.0, alpha=False):
    storm = (ws >= 14) | (hsv >= 3)
    c1 = (ws <= 5) & (hsv <= hs1) & ~storm
    unb = (ws <= 12) & (hsv <= 1.0)
    cont = ((c1 | (mo_k & unb)) & mo_k) if rule == 'jp12' else c1
    cont = cont & ~storm
    wa, ha = (ws / 0.80, hsv / 0.74) if alpha else (ws, hsv)
    app = (wa <= 5) & (ha < min(1.0, hs1 + 1e-9) if hs1 < 1 else ha < 1.0) & cont
    n = len(ws); st = np.zeros(n, bool); live = False
    for i in range(n):
        if not cont[i]: live = False
        elif not live and app[i]: live = True
        st[i] = live
    rl = np.zeros(n + 1, int)
    for i in range(n - 1, -1, -1): rl[i] = rl[i + 1] + 1 if cont[i] else 0
    ok = app & (rl[:n] >= 6); nx = np.full(n + 1, -1)
    for i in range(n - 1, -1, -1): nx[i] = i if ok[i] else nx[i + 1]
    w = np.array([nx[i] - i if nx[i] >= 0 else np.nan for i in range(n)], float)
    return st, w
cases = {'기본': (0, 1.0, 1.0, 1.0), '바람+0.83': (0.83, 1.0, 1.0, 1.0), '바람+1.5': (1.5, 1.0, 1.0, 1.0),
         '파주기×1.29': (0, 1.0, 1.29, 1.0), '허용치−25%': (0, 1.0, 1.0, 0.75), '②에 불리(파주기×1.29·허용치−25%)': (0, 1.0, 1.29, 0.75)}
out = {'ann': round(365 / 326, 4)}
for tag, (dw, hf, tf, lim) in cases.items():
    w = np.maximum(ws0 + dw, 0); h = hs * hf
    mo = mok(w, h, tf, lim); o = {}
    band = int(((w > 5) & (w <= 12) & (h <= 1.0)).sum())
    for k in 'bp':
        sA, wA = run(w, h, mo[k], 'jp1'); sB, wB = run(w, h, mo[k], 'jp12')
        _, wAa = run(w, h, mo[k], 'jp1', alpha=True); _, wBa = run(w, h, mo[k], 'jp12', alpha=True)
        sT, _ = run(w, h, mo[k], 'jp1', hs1=0.5)
        o[k] = dict(A=int(sA.sum()), B=int(sB.sum()), A_thin=int(sT.sum()), daysA=d12(sA), daysB=d12(sB),
                    waitA=round(float(np.nanmean(wA)), 1), waitB=round(float(np.nanmean(wB)), 1),
                    waitA_a=round(float(np.nanmean(wAa)), 1), waitB_a=round(float(np.nanmean(wBa)), 1),
                    c1_mo_exceed=int(((w <= 5) & (h <= 1.0) & ~mo[k]).sum()))
    out[tag] = dict(band=band, **o)
    print(tag, band, {k: (v['A'], v['B'], v['waitA'], v['waitB'], v['waitA_a'], v['waitB_a']) for k, v in o.items() if isinstance(v, dict)}, flush=True)
json.dump(out, open('calc_v8.json', 'w'), ensure_ascii=False, indent=1)
