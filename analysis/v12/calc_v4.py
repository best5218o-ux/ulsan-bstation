"""작업 가능 시간 재계산(v11) — 심사 지적 C2·재현성 반영.
 1) 1단계(확정) = 일본 2025.3.27 개정 기준: 풍속 5m/s·파고 1.0m (시정은 자료 없음 → 미반영, 결과는 상한 쪽)
 2) 같은 시간에 BEM 상대동요(매니폴드 앞뒤 ±1.0m·옆 +0.75m) 판정을 더한 값 — 선종 3종 × 적재 2종 중 가장 불리한 적재
 3) 2단계(가설) = 검증 선종만: 주간 8m/s 이하 시작 또는 5m/s 이하 시작, 이후 8m/s·1.0m 이내 지속 — 동요 판정 포함/미포함
 4) 바람 편향 민감도: ECMWF 바람 + 운영 기준선 편향(+0.83m/s, 울산 등표 대비) / ±0.5m/s
 5) 「연속 12시간 작업 가능 날」 두 정의를 모두 계산: (가) 그날 안에 연속 12시간째가 채워지는 날(전날부터 이어진 연속 포함)
    (나) 그날 0~23시 안에서 시작·끝나는 연속 12시간이 있는 날
"""
import json, sys
import numpy as np, pandas as pd
sys.path.insert(0, __import__('os').path.join(__import__('os').path.dirname(__import__('os').path.abspath(__file__)), '..', '..', 'pipeline'))
import motion  # noqa: E402

import os as _o
R = _o.path.dirname(_o.path.abspath(__file__)) + '/'


def load(f, keys):
    j = json.load(open(R + f)); h = j['hourly']
    df = pd.DataFrame({k: h[k] for k in ['time'] + keys}); df['time'] = pd.to_datetime(df.time)
    return df.set_index('time')


mn = load('m_35.415.json', ['wave_height', 'wave_direction', 'wave_period'])
wn = load('w_b31.json', ['wind_speed_10m', 'wind_direction_10m'])
H = mn.join(wn).dropna()
idx = H.index; hr = idx.hour; day = (hr >= 6) & (hr < 18)
hs = H.wave_height.values; tm = H.wave_period.values; wdir = H.wave_direction.values; wd = H.wind_direction_10m.values
ws0 = H.wind_speed_10m.values

# 상대동요(선종별, 두 적재 중 큰 값) — 바람 편향에 따라 다시 계산
def motion_ok(ws):
    out = {}
    for k in 'bgp':
        ok = np.ones(len(ws), bool)
        for load in ('0.65', '0.4'):
            P = motion.pair(k, load)
            for i in range(len(ws)):
                if not ok[i]:
                    continue
                r = P.response(float(hs[i]), float(tm[i]), float(wdir[i]), float(wd[i]), float(ws[i]))
                if r and (r[0] > motion.LIMIT_SURGE or r[1] > motion.LIMIT_SWAY):
                    ok[i] = False
        out[k] = ok
    return out


def rule_B(ws, extra=None):
    c8 = (ws <= 8) & (hs <= 1.0)
    if extra is not None:
        c8 = c8 & extra
    start = c8 & (day | (ws <= 5))
    ok = np.zeros(len(ws), bool); live = False
    for i in range(len(ws)):
        if not c8[i]:
            live = False
        elif not live and start[i]:
            live = True
        ok[i] = live
    return ok


def days12(ok):
    s_a, s_b = set(), set()
    run = 0
    for t, v in zip(idx, ok):
        run = run + 1 if v else 0
        if run >= 12:
            s_a.add(t.date())
    for d, g in pd.Series(ok, index=idx).groupby(idx.date):
        r = m = 0
        for v in g.values:
            r = r + 1 if v else 0; m = max(m, r)
        if m >= 12:
            s_b.add(d)
    winter = lambda S: sum(1 for d in S if d.month in (1, 2))  # noqa: E731
    return dict(def_a=len(s_a), def_b=len(s_b), winter_a=winter(s_a), winter_b=winter(s_b))


res = dict(n_hours=int(len(H)), period=[str(idx[0]), str(idx[-1])],
           note='1단계=일본 2025.3.27 기준(5m/s·1.0m), 동요=BEM(Capytaine) 매니폴드 상대변위, 선종별 두 적재 중 불리값. 시정 자료 없음.')
for tag, dws in (('raw', 0.0), ('bias+0.83', 0.83), ('-0.5', -0.5), ('+0.5', 0.5)):
    ws = np.maximum(ws0 + dws, 0)
    A = (ws <= 5) & (hs <= 1.0)
    mo = motion_ok(ws)
    r = dict(A=int(A.sum()), A_days12=days12(A),
             A_motion={k: int((A & mo[k]).sum()) for k in mo},
             A_blocked_by_motion={k: int((A & ~mo[k]).sum()) for k in mo},
             B=int(rule_B(ws).sum()), B_days12=days12(rule_B(ws)),
             B_motion={k: int(rule_B(ws, mo[k]).sum()) for k in mo},
             B_motion_days12={k: days12(rule_B(ws, mo[k])) for k in mo},
             blocked_wind=int(((ws > 5) & (hs <= 1.0)).sum()), blocked_wave=int((hs > 1.0).sum()))
    res[tag] = r
    print(tag, json.dumps(r, ensure_ascii=False))
json.dump(res, open('calc_v4.json', 'w'), ensure_ascii=False, indent=1)
