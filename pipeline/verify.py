"""예보 적중 추적.

1) ECMWF 바람: 1~5일 전 예보(과거 예보 이력)를 실측(울산 조위관측소 시간값(KHOA 10분값·기상청 695851))과 비교
2) B-STATION 자체 판정: 실행마다 앞으로 72시간 예보(파고·풍속·판정)를 저장해 두고, 그 시각이 지나면 실측과 비교
"""
import datetime as dt
import math

THR_WS = 5.0          # 접현 기준(일본 2025 개정 p.16)
THR_HS = 1.0


def _stats(p, thr):
    p = [(o, m) for o, m in p if o is not None and m is not None]
    n = len(p)
    if n < 6:
        return dict(n=n)
    e = [m - o for o, m in p]
    hit = sum((o > thr) == (m > thr) for o, m in p) / n
    miss = sum(o > thr and m <= thr for o, m in p)
    return dict(n=n, bias=round(sum(e) / n, 2), mae=round(sum(abs(x) for x in e) / n, 2), rmse=round(math.sqrt(sum(x * x for x in e) / n), 2),
                agree=round(hit, 3), miss=miss)


def wind_by_lead(prev, obs_ws):
    """prev: previous_runs 결과, obs_ws: {시각: 실측 풍속}."""
    out = {}
    if not prev:
        return out
    for d in range(0, 6):
        col = prev.get(f'd{d}')
        if col is None:
            continue
        p = [(obs_ws.get(t), v) for t, v in zip(prev['time'], col) if t in obs_ws]
        out[f'{d}일 전' if d else '분석(0일)'] = _stats(p, THR_WS)
    return out


def snapshot(rows, now, hours=72, step=3):
    """지금 낸 예보를 선행시간별로 저장(3시간 간격)."""
    base = now.replace(minute=0, second=0, microsecond=0, tzinfo=None)
    snap = {}
    for r in rows:
        t = dt.datetime.fromisoformat(r['t'])
        lead = int((t - base).total_seconds() // 3600)
        if 0 <= lead <= hours and lead % step == 0:
            snap[r['t']] = [lead, r.get('ws'), r.get('hs'), r['code'].get('b_0.65')]
    return dict(issued=base.strftime('%Y-%m-%dT%H:00'), f=snap)


def own_by_lead(snaps, obs_hs, obs_ws):
    """저장한 자체 예보와 실측 비교. 선행시간 묶음: 0-6, 7-24, 25-48, 49-72시간."""
    bins = [(0, 6), (7, 24), (25, 48), (49, 72)]
    acc = {b: dict(hs=[], ws=[]) for b in bins}
    for s in snaps:
        for t, (lead, ws, hs, code) in s['f'].items():
            for b in bins:
                if b[0] <= lead <= b[1]:
                    if t in obs_hs:
                        acc[b]['hs'].append((obs_hs[t], hs))
                    if t in obs_ws:
                        acc[b]['ws'].append((obs_ws[t], ws))
    return {f'{a}~{b}시간': dict(hs=_stats(v['hs'], THR_HS), ws=_stats(v['ws'], THR_WS)) for (a, b), v in acc.items()}
