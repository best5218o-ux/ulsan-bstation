"""AIS로 실제 선박 대 선박(STS) 접현을 찾아 기록한다.

판정: 정박지·벙커링 묘박지 안에서 두 선박의 AIS 위치가 DIST_M 이내이고 둘 다 대지속력 0.5노트 미만이면 「접현 중」.
연속 관측(주기 5~30분)으로 시작·종료 시각을 잇고, 그 시각의 실측 바람·파고를 함께 남긴다.
이 기록이 쌓이면 「울산에서 실제로 작업한 기상 한계」를 실측으로 얻는다.
AIS 위치는 안테나 위치라 선박 중심 간 거리가 실제보다 크게 나올 수 있어 DIST_M을 넉넉히 둔다.
"""
import math

DIST_M = 90.0
SOG_MAX = 0.5
GAP_MIN = 75          # 이 시간 넘게 관측이 끊기면 새 사건으로 본다


def _d(a, b):
    return math.hypot((a['lat'] - b['lat']) * 111320, (a['lon'] - b['lon']) * 111320 * math.cos(math.radians(a['lat'])))


DIST_SUP_M = 160.0    # 한쪽이 관제 기록으로 확인된 급유선이면 — 큰 배의 AIS 안테나(선교)가 선체 끝에 있어 간격이 크게 나온다


def detect(ships, suppliers=()):
    """현재 AIS(정박지 안, 1시간 이내)에서 접현 쌍 목록. suppliers: 관제 기록으로 찾은 급유선 이름."""
    sup = set(suppliers)
    cand = [s for s in ships if s.get('anch') and s.get('age') is not None and s['age'] <= 60 and (s.get('sog') or 0) < SOG_MAX]
    pairs = []
    for i in range(len(cand)):
        for j in range(i + 1, len(cand)):
            a, b = cand[i], cand[j]
            if a['mmsi'] == b['mmsi']:
                continue
            d = _d(a, b)
            if d <= (DIST_SUP_M if (a['nm'] in sup or b['nm'] in sup) else DIST_M):
                k = '|'.join(sorted([str(a['mmsi']), str(b['mmsi'])]))
                pairs.append(dict(key=k, a=a['nm'], b=b['nm'], anch=a['anch'], dist=round(d), lat=round((a['lat'] + b['lat']) / 2, 5), lon=round((a['lon'] + b['lon']) / 2, 5)))
    return pairs


def update(events, pairs, now_iso, cond):
    """events: 누적 목록(최신 먼저). cond: 그 시각 실측(ws, hs 등)."""
    import datetime as dt
    now = dt.datetime.fromisoformat(now_iso)
    openv = {e['key']: e for e in events if e.get('open')}
    seen = set()
    for p in pairs:
        seen.add(p['key'])
        e = openv.get(p['key'])
        if e and (now - dt.datetime.fromisoformat(e['last'])).total_seconds() / 60 <= GAP_MIN:
            e['last'] = now_iso; e['n'] += 1
            for k in ('ws', 'hs', 'gust'):
                v = cond.get(k)
                if v is not None:
                    e[k + '_max'] = max(e.get(k + '_max') or v, v)
        else:
            events.insert(0, dict(key=p['key'], a=p['a'], b=p['b'], anch=p['anch'], dist=p['dist'], lat=p['lat'], lon=p['lon'],
                                  start=now_iso, last=now_iso, n=1, open=True,
                                  ws_start=cond.get('ws'), hs_start=cond.get('hs'),
                                  ws_max=cond.get('ws'), hs_max=cond.get('hs'), gust_max=cond.get('gust')))
    for e in events:
        if e.get('open') and e['key'] not in seen and (now - dt.datetime.fromisoformat(e['last'])).total_seconds() / 60 > GAP_MIN:
            e['open'] = False
            e['hours'] = round((dt.datetime.fromisoformat(e['last']) - dt.datetime.fromisoformat(e['start'])).total_seconds() / 3600, 1)
    return events[:2000]


def summary(events):
    done = [e for e in events if not e.get('open') and (e.get('hours') or 0) >= 1]
    if not done:
        return dict(n=0)
    ws = sorted(e['ws_max'] for e in done if e.get('ws_max') is not None)
    hs = sorted(e['hs_max'] for e in done if e.get('hs_max') is not None)
    q = lambda a, p: a[min(len(a) - 1, int(p * len(a)))] if a else None
    return dict(n=len(done), ws_p90=q(ws, 0.9), ws_max=ws[-1] if ws else None, hs_p90=q(hs, 0.9), hs_max=hs[-1] if hs else None,
                hours_med=sorted(e['hours'] for e in done)[len(done) // 2])
