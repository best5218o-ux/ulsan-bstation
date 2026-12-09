"""B-STATION 판정 엔진.

판정 등급(시간별·선종별)
  NOGO  작업 금지  : 풍속 8m/s 초과, 유의파고 1.0m 초과, 강풍·풍랑 특보 발효, 매니폴드 상대변위 초과
  CONT  계속만 가능: 진행 중 작업은 계속(8m/s·1.0m 이내), 새 접현은 불가(야간 5m/s 초과·시정 500m 미만·예비특보·예보 불일치)
  GO    접현 가능  : 주간 8m/s 이하 또는 언제나 5m/s 이하, 시정 500m 이상, 특보·예비특보 없음, 동요 허용치 이내
근거: 일본 국토교통성 LNG 벙커링 검토위원회 자료3-1 p.3(접현·지속 기준·시정 500m),
      울산항 항만시설 운영세칙 별표1(풍랑예비특보 시 정박지 신규지정 제한), 동요 허용치는 시제품 ⑨와 동일.
"""
import datetime as dt
import math
import statistics as stat

import motion

# 1단계(운영 기본) = 일본 국토교통성 2025.3.27 개정 묘박 중 벙커링 조건: 풍속 5m/s·파고 1.0m·시정 500m, 전 선종·주야 공통
# 2단계(가설·시나리오) = 사업자 개별 안전평가로 검증된 선종만: 주간 접현 8m/s·야간 5m/s, 지속 8m/s — 콘솔 토글로만 표시
import os as _os
PHASE = int(_os.environ.get('BSTATION_PHASE', '1'))
WS_P1 = 5.0
WS_P2_CONT, WS_P2_NIGHT = 8.0, 5.0
WS_CONT, WS_NIGHT = (WS_P1, WS_P1) if PHASE == 1 else (WS_P2_CONT, WS_P2_NIGHT)
HS_MAX, VIS_MIN = 1.0, 500.0
DAY0, DAY1 = 6, 18
# DNV(2011) 표 4-2 예보 B급 α — 예보로 신규 접현을 계획할 때 한도에 곱한다(실측 시각 제외). 울산 실측 6주 전진 검증에서 지역 α 0.74~0.83으로 적정 확인
ALPHA_HS, ALPHA_WS = 0.74, 0.80
CASE_KEYS = [f'{k}_{l}' for k in 'bgp' for l in ('0.65', '0.4')]
CASE_LABEL = {f'{k}_{l}': f"{motion.CASES[k]} · {'만재' if l == '0.65' else '경하'}" for k in 'bgp' for l in ('0.65', '0.4')}

DIR16 = {'북': 0, '북북동': 22.5, '북동': 45, '동북동': 67.5, '동': 90, '동남동': 112.5, '남동': 135, '남남동': 157.5,
         '남': 180, '남남서': 202.5, '남서': 225, '서남서': 247.5, '서': 270, '서북서': 292.5, '북서': 315, '북북서': 337.5}


def parse_t(s):
    return dt.datetime.fromisoformat(s[:16])


MISS_WEIGHT = 5        # 위험 놓침 1시간 = 오경보 5시간


def hs_correction(pairs, min_n=48, thr=HS_MAX):
    """모델 파고 보정계수 f(판정 파고 = 모델 × f).

    오차 최소가 아니라 안전 가중 비용 = 5×놓침 + 오경보 를 최소로 하는 f를 0.60~1.60에서 고른다.
    놓침 = 실측 > 1.0m 인데 보정 모델 ≤ 1.0m, 오경보 = 실측 ≤ 1.0m 인데 보정 모델 > 1.0m.
    같은 비용이면 1에 가까운 값. 자료가 적으면 보정하지 않는다(f=1).
    """
    p = [(o, m) for o, m in pairs if o is not None and m is not None and m > 0]
    if len(p) < min_n:
        return 1.0, len(p)
    best = None
    for i in range(60, 161):
        f = i / 100
        miss = sum(o > thr and m * f <= thr for o, m in p)
        fa = sum(o <= thr and m * f > thr for o, m in p)
        cost = (MISS_WEIGHT * miss + fa, abs(f - 1))
        if best is None or cost < best[0]:
            best = (cost, f)
    return best[1], len(p)


def stats(pairs, thr=HS_MAX):
    p = [(o, m) for o, m in pairs if o is not None and m is not None]
    n = len(p)
    if n < 3:
        return dict(n=n)
    e = [m - o for o, m in p]
    bias = sum(e) / n; rmse = math.sqrt(sum(x * x for x in e) / n)
    mo = sum(o for o, _ in p) / n; mm = sum(m for _, m in p) / n
    so = math.sqrt(sum((o - mo) ** 2 for o, _ in p)); sm = math.sqrt(sum((m - mm) ** 2 for _, m in p))
    r = sum((o - mo) * (m - mm) for o, m in p) / (so * sm) if so > 0 and sm > 0 else None
    agree = sum((o <= thr) == (m <= thr) for o, m in p) / n
    miss = sum((o > thr) and (m <= thr) for o, m in p)          # 위험 놓침: 실제 초과인데 모델은 가능
    return dict(n=n, bias=round(bias, 3), rmse=round(rmse, 3), r=round(r, 3) if r is not None else None, agree=round(agree, 3), miss=miss)


def classify(h, case, started=False, phase=None):
    """한 시간·한 선종 판정. h: 융합 자료 dict. 반환 (code, [사유]). phase=2면 2단계 가설 기준으로 따로 계산."""
    ws_cont, ws_night = (WS_CONT, WS_NIGHT) if (phase or PHASE) == PHASE else ((WS_P1, WS_P1) if phase == 1 else (WS_P2_CONT, WS_P2_NIGHT))
    hard, soft = [], []
    ws, hs = h.get('ws'), h.get('hs')
    if ws is None or hs is None:
        return 'HOLD', ['자료 없음']
    if h.get('warn'):
        hard.append(h['warn'] + ' 발효')
    if ws > ws_cont:
        hard.append(f'풍속 {ws:.1f}m/s > {ws_cont:g}')
    if hs > HS_MAX:
        hard.append(f'파고 {hs:.1f}m > 1.0')
    if h.get('hyb_wave') is not None and hs <= HS_MAX:
        hw = h['hyb_wave']
        hard.append('하이브리드 위험 판정: 파고 1.0m 초과 ' + (f"(판정값 {hw['v']:.2f}m)" if hw.get('v') is not None else f"(확률 {round(hw['p'] * 100)}%)"))
    mo = (h.get('mo') or {}).get(case)
    if mo and (mo[0] > motion.LIMIT_SURGE or mo[1] > motion.LIMIT_SWAY):
        hard.append(f'매니폴드 변위 초과(앞뒤 {mo[0]:.2f}m·옆 {mo[1]:.2f}m)')
    if hard:
        return 'NOGO', hard
    hr = parse_t(h['t']).hour
    if not ((DAY0 <= hr < DAY1) or ws <= ws_night):
        soft.append(f'야간 접현은 {ws_night:g}m/s 이하만(현재 {ws:.1f})')
    if h.get('hyb_wind5') is not None and ws <= 5.0 and (ws_cont <= 5.0 or not (DAY0 <= hr < DAY1)):
        hv = h['hyb_wind5']
        soft.append('하이브리드 위험 판정: 야간 풍속 5m/s 초과 ' + (f"(판정값 {hv['v']:.1f}m/s)" if hv.get('v') is not None else f"(확률 {round(hv['p'] * 100)}%)"))
    if h.get('vis') is not None and h['vis'] < VIS_MIN:
        soft.append(f"시정 {h['vis']:.0f}m < 500")
    if h.get('warn_unknown'):
        soft.append('기상특보 자료 없음 — 직접 확인 전 신규 접현 보류')
    if h.get('pre'):
        soft.append(h['pre'] + '(신규 접현 제한)')
    if h.get('hs_kma') is not None and h['hs_kma'] > HS_MAX and hs <= HS_MAX:
        soft.append(f"예보 불일치(기상청 파고 {h['hs_kma']:.1f}m)")
    if h.get('hs_rww3c') is not None and h['hs_rww3c'] > HS_MAX and hs <= HS_MAX:
        soft.append(f"예보 불일치(기상청 파랑모델 보정 {h['hs_rww3c']:.1f}m)")
    if h.get('dnv'):
        soft.append(h['dnv'])
    if h.get('swell'):
        soft.append(f"기상청 너울 위험예측 {['', '관심', '주의', '경계', '위험'][min(h['swell'], 4)]}")
    if soft:
        return 'CONT', soft
    return 'GO', []


def add_motion(rows):
    for h in rows:
        h['mo'] = {}
        if h.get('hs') is None or h.get('tm') is None or h.get('wdir') is None:
            continue
        for c in CASE_KEYS:
            k, l = c.split('_')
            r = motion.pair(k, l).response(h['hs'], h['tm'], h['wdir'], h.get('wd'), h.get('ws'))
            if r:
                h['mo'][c] = [round(r[0], 2), round(r[1], 2)]


def windows(rows, case, dur):
    """dur시간 연속 작업이 가능한 시작시각 목록(시작 GO, 이후 GO/CONT)."""
    codes = [h['code'][case] for h in rows]
    out = []
    i = 0
    while i < len(rows):
        if codes[i] == 'GO' and all(c in ('GO', 'CONT') for c in codes[i:i + dur]) and i + dur <= len(rows):
            j = i
            while j + 1 < len(rows) and codes[j + 1] == 'GO' and all(c in ('GO', 'CONT') for c in codes[j + 1:j + 1 + dur]) and j + 1 + dur <= len(rows):
                j += 1
            out.append(dict(first=rows[i]['t'], last=rows[j]['t']))
            i = j + 1
        else:
            i += 1
    return out


# ── 파고 보정 방식 자동 선택(방향별 vs 전체) + 등각 예측 상한 ─────────────
def sector(d):
    return None if d is None else int(((d + 45) % 360) // 90)       # 0 북 1 동 2 남 3 서


def _cost(p, thr=HS_MAX):
    miss = sum(o > thr and m <= thr for o, m in p); fa = sum(o <= thr and m > thr for o, m in p)
    return MISS_WEIGHT * miss + fa, miss, fa


def fit_correction(rows):
    """rows: [(obs, model_hs, model_dir)] 시간순. 최근 25%로 두 방식을 시험해 안전 비용이 작은 쪽을 쓰고, 전체 자료로 다시 맞춘다."""
    rows = [r for r in rows if r[0] is not None and r[1] is not None]
    if len(rows) < 96:
        f, n = hs_correction([(o, m) for o, m, _ in rows])
        return dict(method='global', f=f, sec={}, n=n, test=None)
    cut = int(len(rows) * 0.75); tr, te = rows[:cut], rows[cut:]
    fg, _ = hs_correction([(o, m) for o, m, _ in tr])
    fs = {}
    for s in range(4):
        p = [(o, m) for o, m, d in tr if sector(d) == s]
        f, n = hs_correction(p, min_n=30)
        fs[s] = f if n >= 30 else fg
    cg = _cost([(o, m * fg) for o, m, _ in te]); cs = _cost([(o, m * fs.get(sector(d), fg)) for o, m, d in te])
    method = 'sector' if cs[0] < cg[0] else 'global'
    fG, n = hs_correction([(o, m) for o, m, _ in rows])
    sec = {}
    if method == 'sector':
        for s in range(4):
            p = [(o, m) for o, m, d in rows if sector(d) == s]
            f, k = hs_correction(p, min_n=30)
            sec[s] = f if k >= 30 else fG
    return dict(method=method, f=fG, sec=sec, n=n,
                test=dict(n=len(te), global_=dict(cost=cg[0], miss=cg[1], fa=cg[2]), sector=dict(cost=cs[0], miss=cs[1], fa=cs[2])))


def apply_correction(corr, hs, d):
    if hs is None:
        return None
    if corr['method'] == 'sector' and sector(d) in corr['sec']:
        return hs * corr['sec'][sector(d)]
    return hs * corr['f']


def conformal_q(pairs, alpha=0.05):
    """분할 등각 예측: 보정 파고 + q 가 실측을 (1-α) 이상 덮도록 하는 q."""
    r = sorted(o - m for o, m in pairs if o is not None and m is not None)
    if len(r) < 50:
        return None
    k = min(len(r) - 1, int(math.ceil((1 - alpha) * (len(r) + 1))) - 1)
    return round(r[k], 3)
