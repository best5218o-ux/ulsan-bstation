"""앙상블 완료 확률: ECMWF ENS 51개 구성원마다 시간별 판정을 내고, 작업창 완료 확률을 낸다.

구성원 판정 문자: G 접현 가능, C 계속만 가능, N 작업 금지, - 자료 없음.
완료 확률(시작 t, 소요 d) = (t가 G이고 t..t+d-1이 G/C인 구성원 수) ÷ 구성원 수.
"""
import datetime as dt

import engine as E
import motion


def member_codes(ensd, fac, det_rows, resid=None):
    """반환: {case: [구성원별 문자열]}, 시간축(list).

    바람은 ECMWF ENS 구성원 값. 파랑 앙상블이 없으면(현재 서비스 값 없음) 혼합 방식:
    구성원 i 의 파고 = 결정론 보정 파고 + r_i, r_i 는 최근 30일 간절곶 실측 잔차(실측-보정모델)의 분위수를
    고정 난수 순서로 배정(시간 내내 같은 오차 = 지속 편차 가정). 파주기·파향은 결정론 값.
    """
    import random
    times = ensd['time']
    mt = {t: i for i, t in enumerate(ensd['mtime'])}
    det = {r['t']: r for r in det_rows}
    has_wave = any(v is not None for m in ensd['hs'] for v in m)
    rq = []
    if not has_wave and resid:
        rs = sorted(resid); n = ensd['n']
        rq = [rs[min(len(rs) - 1, int((i + 0.5) / n * len(rs)))] for i in range(n)]
        random.Random(20261209).shuffle(rq)
    out = {c: [] for c in E.CASE_KEYS}
    pairs = {c: motion.pair(*c.split('_')) for c in E.CASE_KEYS}
    for m in range(ensd['n']):
        s = {c: [] for c in E.CASE_KEYS}
        for i, t in enumerate(times):
            j = mt.get(t)
            ws, wd = ensd['ws'][m][i], ensd['wd'][m][i]
            if has_wave:
                hs = ensd['hs'][m][j] if j is not None else None
                hd = ensd['hd'][m][j] if j is not None else None
                tm = ensd['tm'][m][j] if j is not None else None
            else:
                dr = det.get(t, {})
                hs = None if dr.get('hs') is None or not rq else max(0.0, dr['hs'] + rq[m])
                hd, tm = dr.get('wdir'), dr.get('tm')
            if ws is None or hs is None or tm is None or hd is None:
                for c in E.CASE_KEYS:
                    s[c].append('-')
                continue
            hs = hs * fac if has_wave else hs
            d = det.get(t, {})
            h = dict(t=t, ws=ws, wd=wd, hs=hs, tm=tm, wdir=hd, vis=d.get('vis'), pre=d.get('pre'), warn=d.get('warn'),
                     warn_unknown=d.get('warn_unknown'), hs_kma=None, mo={})
            for c in E.CASE_KEYS:
                if ws >= E.STORM_WS or hs >= E.STORM_HS:
                    s[c].append('N'); continue
                r = pairs[c].response(hs, tm, hd, wd, ws)
                h['mo'][c] = r[:2] if r else None
                code, _ = E.classify(h, c)
                s[c].append({'GO': 'G', 'CONT': 'C', 'NOGO': 'N'}.get(code, '-'))
        for c in E.CASE_KEYS:
            out[c].append(''.join(s[c]))
    return out, times


def completion_prob(codes_list, start, dur):
    n = ok = 0
    for s in codes_list:
        seg = s[start:start + dur]
        if len(seg) < dur or '-' in seg:
            continue
        n += 1
        if seg[0] == 'G' and all(ch in 'GC' for ch in seg):
            ok += 1
    return (ok / n) if n else None
