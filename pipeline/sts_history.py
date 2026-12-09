"""실제 선박 간(STS) 벙커링 작업 이력으로 판정 기준을 검증한다 — 울산항만공사 관제 기록(선박운항정보, 공공데이터 15156628).

1) 공급선 찾기: 올해 울산항에 있는 배 전체의 관제 기록에서, 벙커링 정박지(E1·E2·E3)에 짧게(24시간 이하) 여러 번 들르고
   유류부두(S-OIL·SK·현대오일터미널·장생포호안 등)에서 싣는 배 = 공급선(급유선)으로 본다(행동 기준 분류).
2) 공급선의 E 정박지 투묘→양묘 = 실제 STS 작업 구간(대기 포함 가능 — 보수적으로 「작업 구간」 전체를 본다).
3) 같은 시각 실측(울산 조위관측소 695851(항내) 풍속·돌풍, 간절곶 파고부이 22483 유의파고)과 판정 기준을 대조:
   - 접현 시각(투묘 후 1시간)에 B-STATION 기준(주간 8m/s·야간 5m/s·파고 1.0m)과 일본 5m/s 기준이 허용했는가
   - 작업 중 최대 풍속·파고, 기준을 넘긴 시간
결과: ops/data/train/sts_history.json
"""
import collections, datetime as dt, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sources as S  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
OUT = os.path.join(ROOT, 'ops', 'data', 'train', 'sts_history.json')
RAW = os.path.join(ROOT, 'ops', 'data', 'cache', 'nvgt_scan.json')
OIL = ('S-OIL', 'SK', '현대오일', '장생포호안', 'UTK', 'OTK', '정일', '달포', 'KET', '오일')
E_ANCH = ('정박지-E1', '정박지-E2', '정박지-E3')
DAY0, DAY1 = 6, 18
WS_DAY, WS_NIGHT, WS_JP, HS_MAX = 8.0, 5.0, 5.0, 1.0


def _p(t):
    try:
        return dt.datetime.strptime(t[:12], '%Y%m%d%H%M')
    except Exception:  # noqa: BLE001
        return None


def scan(years=(2025, 2026)):
    dgk = S._key('DATA_GO_KR_KEY', '/home/claude/.dgk')
    ais, _ = S.upa_ais(dgk)
    cs = list(dict.fromkeys(a['cs'] for a in (ais or []) if a.get('cs') and len(a['cs']) >= 3 and a['cs'] not in ('0000',)))
    old = json.load(open(RAW)) if os.path.exists(RAW) else {}
    rec = old.get('rec', {}); names = old.get('nm', {})
    names.update({a['cs']: a['nm'] for a in ais or [] if a.get('cs')})
    for yr in years:
        todo = [c for c in cs if f'{c}|{yr}' not in rec]
        for i in range(0, len(todo), 24):
            S_now = todo[i:i + 24]
            d, st = S.upa_nvgt(dgk, S_now, year=yr, workers=8)
            for c in S_now:
                rec[f'{c}|{yr}'] = (d or {}).get(c) or []
    os.makedirs(os.path.dirname(RAW), exist_ok=True)
    json.dump(dict(nm=names, rec=rec), open(RAW, 'w'), ensure_ascii=False)
    return names, rec


def stays_of(recs):
    recs = sorted(recs, key=lambda r: (r['t'] or '', r['n'] or ''))
    out, cur = [], None
    for r in recs:
        fac = r['fac'] or ''
        if r['ev'] in ('투묘', '입항') and fac.startswith('정박지'):
            cur = r
        elif cur and r['ev'] in ('양묘', '출항', '접안') and r['vyg'] == cur['vyg']:
            a, b = _p(cur['t']), _p(r['t'])
            if a and b and b > a:
                out.append(dict(fac=cur['fac'], t0=a, t1=b, h=(b - a).total_seconds() / 3600))
            cur = None
    return out


def classify(names, rec):
    # 소형선의 숫자 호출부호는 여러 척이 같이 쓴다 → 호출부호+선명으로 배를 나눈다(심사 지적 반영)
    by = collections.defaultdict(list)
    for k, v in rec.items():
        cs0 = k.split('|')[0]
        for r in v:
            nm0 = (r.get('nm') or '').strip().upper()
            by[nm0 if any('가' <= ch <= '힣' for ch in nm0) else f"{cs0}#{nm0}"].append(r)   # 한글 선명은 선명으로 합침
    sup = {}
    for cs, v in by.items():
        st = stays_of(v)
        e_short = [s for s in st if s['fac'] in E_ANCH and s['h'] <= 24]
        oil = sum(1 for r in v if r['ev'] in ('접안', '입항', '이선', '이안') and any(o in (r['fac'] or '') for o in OIL))
        cs_only = cs.split('#')[0]
        hangul = any('가' <= ch <= '힣' for ch in cs)
        domestic = hangul and '#' not in cs   # 국내 급유선 = 한글 선명 or cs_only[:2] in ('D7', 'D8', 'D9', 'DS', 'DT', '6K', '6L', '6M', '6N', 'HL')   # 국내 선적(급유선) — 외국 원양 유조선 제외
        if domestic and len(e_short) >= 3 and oil >= 3:
            sup[cs] = dict(nm=cs.split('#')[-1], e_stays=len(e_short), oil=oil, stays=e_short)
    return sup


def load_obs():
    ob = {}
    for f in (os.path.join(ROOT, 'ops', 'data', 'train', 'obs_train.json'), os.path.join(ROOT, 'ops', 'data', 'archive', 'obs_hourly.json'),
              os.path.join(ROOT, 'ops', 'data', 'train', 'obs_long.json')):
        if os.path.exists(f):
            for k, v in json.load(open(f)).items():
                ob.setdefault(k, {}).update(v)
    return ob


def judge(ob, t, ws, hs):
    night = not (DAY0 <= t.hour < DAY1)
    lim = WS_NIGHT if night else WS_DAY
    return dict(bstation=(ws is None or ws <= lim) and (hs is None or hs <= HS_MAX), japan=(ws is None or ws <= WS_JP) and (hs is None or hs <= HS_MAX))


def main():
    names, rec = scan()
    sup = classify(names, rec)
    ob = load_obs()
    keys = sorted(ob)
    t_lo, t_hi = keys[0], keys[-1]
    ev = []
    for cs, s in sup.items():
        for st in s['stays']:
            k0 = st['t0'].strftime('%Y-%m-%dT%H:00')
            if not (t_lo <= k0 <= t_hi):
                continue
            hrs = []
            t = st['t0'].replace(minute=0)
            while t <= st['t1']:
                o = ob.get(t.strftime('%Y-%m-%dT%H:00'), {})
                hrs.append((t, (o.get('695851') or {}).get('ws'), (o.get('695851') or {}).get('gust'), (o.get('22483') or {}).get('hs'), (o.get('22189') or {}).get('ws')))
                t += dt.timedelta(hours=1)
            have = [h for h in hrs if h[1] is not None or h[3] is not None]
            if not have:
                continue
            start = have[min(1, len(have) - 1)]
            j = judge(ob, start[0], start[1], start[3])
            ws_max = max([h[1] for h in have if h[1] is not None], default=None)
            hs_max = max([h[3] for h in have if h[3] is not None], default=None)
            over8 = sum(1 for h in have if h[1] is not None and h[1] > 8.0)
            overhs = sum(1 for h in have if h[3] is not None and h[3] > HS_MAX)
            off = [h[4] for h in have if h[4] is not None]
            ev.append(dict(cs=cs, nm=s['nm'], fac=st['fac'], t0=st['t0'].strftime('%Y-%m-%dT%H:%M'), h=round(st['h'], 1),
                           start_ws=start[1], start_hs=start[3], night=not (DAY0 <= start[0].hour < DAY1),
                           ok_bstation=j['bstation'], ok_japan=j['japan'], ws_max=ws_max, hs_max=hs_max, h_over8=over8, h_overhs=overhs,
                           off_start=off[min(1, len(off) - 1)] if off else None, off_max=max(off) if off else None))
    seen, uniq = set(), []
    for e in sorted(ev, key=lambda e: e['t0']):
        key = (e['fac'], e['t0'][:13], e['h'])
        if key in seen:
            continue
        seen.add(key); uniq.append(e)
    ev = uniq
    n = len(ev)
    summ = dict(n=n, period=[t_lo, t_hi], suppliers=len(sup), ships_in_events=len({e['cs'] for e in ev}), le12=sum(1 for e in ev if e['h'] <= 12), off_max_gt_le8h={str(l): sum(1 for e in ev if e['h'] <= 8 and e['off_max'] is not None and e['off_max'] > l) for l in (5, 8, 10)},
                start_ok_bstation=sum(e['ok_bstation'] for e in ev), start_ok_japan=sum(e['ok_japan'] for e in ev),
                start_ws_gt5=sum(1 for e in ev if e['start_ws'] is not None and e['start_ws'] > 5),
                start_ws_gt8=sum(1 for e in ev if e['start_ws'] is not None and e['start_ws'] > 8),
                start_hs_gt1=sum(1 for e in ev if e['start_hs'] is not None and e['start_hs'] > 1.0),
                with_over8=sum(1 for e in ev if e['h_over8']), with_overhs=sum(1 for e in ev if e['h_overhs']),
                hours=round(sum(e['h'] for e in ev), 1),
                # 같은 시각 외해 울산 해양기상부이(22189) 바람 — 정박지 바람은 항내(하한)와 외해(상한 쪽) 사이 어딘가
                off_n=sum(1 for e in ev if e['off_max'] is not None),
                har_max_gt={str(l): sum(1 for e in ev if e['ws_max'] is not None and e['ws_max'] > l) for l in (5, 8, 10, 12)},
                off_max_gt={str(l): sum(1 for e in ev if e['off_max'] is not None and e['off_max'] > l) for l in (5, 8, 10, 12)},
                off_start_gt={str(l): sum(1 for e in ev if e['off_start'] is not None and e['off_start'] > l) for l in (5, 8, 10, 12)},
                ws_start_q=_q([e['start_ws'] for e in ev]), hs_start_q=_q([e['start_hs'] for e in ev]),
                ws_max_q=_q([e['ws_max'] for e in ev]), hs_max_q=_q([e['hs_max'] for e in ev]))
    out = dict(made=S.now_kst().isoformat(timespec='minutes'), summary=summ,
               suppliers=[dict(cs=c, nm=v['nm'], e_stays=v['e_stays']) for c, v in sorted(sup.items(), key=lambda x: -x[1]['e_stays'])],
               events=sorted(ev, key=lambda e: e['t0']))
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump(out, open(OUT, 'w'), ensure_ascii=False, separators=(',', ':'))
    print(json.dumps(summ, ensure_ascii=False))
    return out


def _q(v):
    v = sorted(x for x in v if x is not None)
    if not v:
        return None
    return dict(p50=v[len(v) // 2], p90=v[int(len(v) * 0.9)], max=v[-1])


if __name__ == '__main__':
    main()
