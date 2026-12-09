"""요청 시각마다 D시간 작업을 시작할 수 있는 첫 시각까지의 대기(시간): ①만 vs ① 또는 ②(키트 실측). 326일 ECMWF·MFWAM 재분석 시계열."""
import json, numpy as np
src = open('calc_v6.py').read().split("ann=365/326")[0]
exec(src)
import motion
print('cases', motion.CASES)
def ops(ws, hsv, mo_k, rule, D, skilled=False):
    storm = (ws >= 14) | (hsv >= 3)
    c1 = (ws <= 5) & (hsv <= 1.0) & ~storm
    cont = (c1 | mo_k) & ~storm if rule == 'jp12' else c1
    app = ((ws <= 5) | (skilled & day & (ws <= 8))) & cont
    n = len(ws); ok = np.zeros(n, bool)
    # s 에서 시작해 D시간 지속 가능?
    run = np.zeros(n + 1, int)
    for i in range(n - 1, -1, -1):
        run[i] = run[i + 1] + 1 if cont[i] else 0
    ok = app & (run[:n] >= D)
    nxt = np.full(n + 1, -1); 
    for i in range(n - 1, -1, -1):
        nxt[i] = i if ok[i] else nxt[i + 1]
    w = np.array([nxt[i] - i if nxt[i] >= 0 else np.nan for i in range(n)], float)
    return w
out = {}
for tag, dws in (('raw', 0.0), ('+0.83', 0.83), ('+1.5', 1.5)):
    w_ = np.maximum(ws0 + dws, 0); h_ = hs * 0.92
    mo = mok(w_, h_)
    o = {}
    for D in (6, 10):
        for k in 'bgp':
            a = ops(w_, h_, mo[k], 'jp1', D); b = ops(w_, h_, mo[k], 'jp12', D); c = ops(w_, h_, mo[k], 'jp12', D, skilled=True)
            f = lambda x: dict(mean=round(float(np.nanmean(x)), 1), p50=float(np.nanpercentile(x, 50)), p90=float(np.nanpercentile(x, 90)),
                               gt12=round(float(np.nanmean(x > 12)), 3), gt24=round(float(np.nanmean(x > 24)), 3))
            o[f'{k}_D{D}'] = dict(only1=f(a), or2=f(b), or2_skilled=f(c), save_mean=round(float(np.nanmean(a) - np.nanmean(b)), 1))
    out[tag] = o
    print(tag, json.dumps(o, ensure_ascii=False)[:900], flush=True)
json.dump(out, open('calc_wait.json', 'w'), ensure_ascii=False, indent=1)
