"""v13: 일본 가이드라인 제3회 개정 p.15 §1.9 전체 — 접현(5m/s·파고 1.0m 미만·시정), 이송 한계(① 5m/s·1.0m 또는 ② 상대동요), 이현(12m/s·1.0m).
보수 해석: 작업 중 언제든 이현할 수 있어야 하므로 ②로 잇는 시간도 풍속 12m/s·파고 1.0m 이하. 기본 파고 = MFWAM 원값(보정 없음).
결과: 작업 상태 시간, 12시간 작업일, 6시간 작업 요청→시작 대기."""
import json, numpy as np
exec(open('calc_v6.py').read().split("def run(")[0])
def d12(ok):
    S=set();r=0
    for t,v in zip(idx,ok):
        r=r+1 if v else 0
        if r>=12:S.add(t.date())
    return len(S),[sum(1 for d in S if d.month==m) for m in range(1,12)]
def run(ws, hsv, mo_k, rule, skilled=False):
    storm = (ws >= 14) | (hsv >= 3)
    c1 = (ws <= 5) & (hsv <= 1.0) & ~storm
    unb = (ws <= 12) & (hsv <= 1.0)
    cont = (c1 | (mo_k & unb)) & ~storm if rule == 'jp12' else c1
    app = ((ws <= 5) | (skilled & day & (ws <= 8))) & (hsv < 1.0) & cont
    n = len(ws); st = np.zeros(n, bool); live = False
    for i in range(n):
        if not cont[i]: live = False
        elif not live and app[i]: live = True
        st[i] = live
    runlen = np.zeros(n + 1, int)
    for i in range(n - 1, -1, -1): runlen[i] = runlen[i + 1] + 1 if cont[i] else 0
    ok = app & (runlen[:n] >= 6); nxt = np.full(n + 1, -1)
    for i in range(n - 1, -1, -1): nxt[i] = i if ok[i] else nxt[i + 1]
    w = np.array([nxt[i] - i if nxt[i] >= 0 else np.nan for i in range(n)], float)
    return st, w
cases = {'기본(ECMWF·MFWAM 원값)': (0, 1.0, 1.0, 1.0), '바람+0.83': (0.83, 1.0, 1.0, 1.0), '바람+1.5': (1.5, 1.0, 1.0, 1.0),
         '파고×0.92(간절곶 보정)': (0, 0.92, 1.0, 1.0), '파주기×1.29': (0, 1.0, 1.29, 1.0), '허용치−25%': (0, 1.0, 1.0, 0.75), '허용치+25%': (0, 1.0, 1.0, 1.25),
         '동시 최악(바람+1.5·파주기×1.29·허용치−25%)': (1.5, 1.0, 1.29, 0.75)}
out = {'ann': round(365 / 326, 4), 'rule': '접현 5m/s·파고<1.0m, 이송 ① 또는 ②, ②는 이현 조건(12m/s·1.0m) 안에서만'}
for tag, (dw, hf, tf, lim) in cases.items():
    w = np.maximum(ws0 + dw, 0); h = hs * hf
    mo = mok(w, h, tf, lim)
    o = {}
    for k in 'bgp':
        s1, w1 = run(w, h, mo[k], 'jp1'); s2, w2 = run(w, h, mo[k], 'jp12'); s3, w3 = run(w, h, mo[k], 'jp12', True)
        c1 = (w <= 5) & (h <= 1.0)
        o[k] = dict(only1=int(s1.sum()), or2=int(s2.sum()), or2_sk=int(s3.sum()), days1=d12(s1), days2=d12(s2),
                    wait1=round(float(np.nanmean(w1)), 1), wait2=round(float(np.nanmean(w2)), 1), wait3=round(float(np.nanmean(w3)), 1),
                    gt24_1=round(float(np.nanmean(w1 > 24)), 3), gt24_2=round(float(np.nanmean(w2 > 24)), 3),
                    c1_mo_exceed=int((c1 & ~mo[k]).sum()), max_ws_or2=round(float(w[s2 & ~s1].max()), 1) if (s2 & ~s1).any() else None)
    out[tag] = o
    print(tag, {k: (v['only1'], v['or2'], v['wait1'], v['wait2'], v['max_ws_or2']) for k, v in o.items()}, flush=True)
json.dump(out, open('calc_v7.json', 'w'), ensure_ascii=False, indent=1)
