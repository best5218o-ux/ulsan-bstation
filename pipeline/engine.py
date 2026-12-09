"""B-STATION 판정 엔진.

판정 등급(시간별·선종별)
  NOGO  금지       : 특보 발효·풍랑주의보 기준 이상, 또는 이송 한계 ①(5m/s·1.0m)과 ②(상대동요 허용 범위) 모두 미충족
  CONT  계속만 가능: 이송 한계는 충족, 새 접현은 보류(접현 풍속 초과·②가 모델 추정뿐·시정 500m 미만·예비특보·예보 불일치)
  GO    접현 가능  : 접현 풍속(5m/s, 숙련 주간 8m/s) 이하이고 ① 또는 실측 ② 충족, 보류 사유 없음
근거: 일본 국토교통성 STS LNG 이송 가이드라인 제3회 개정(2025.3) p.16 §1.9, 같은 위원회 자료3-1 p.3(시정 500m),
      울산항 항만시설 운영세칙 별표1(풍랑예비특보 시 정박지 신규지정 제한), 동요 허용치는 시제품 ⑨와 동일.
"""
import datetime as dt
import math
import statistics as stat

import motion

# 일본 국토교통성 「Ship to Ship 方式 LNG 移送 오퍼레이션 가이드라인」 제3회 개정(2025.3) 인쇄 15쪽 §1.9 묘박 중 조건
#   이송 한계 = ① 풍속 5m/s·파고 1.0m 이하  또는  ② 두 선박 계류 중 상대동요량이 허용 범위 안(허용치는 사업자가 호스 사양으로 정함,
#               Surge ±1.0m·Sway +0.75m는 참고치).  ①②는 택일(いずれか).
#   접현 = 풍속 5m/s 이하(주야)·파고 1.0m 미만·시정 500m, §1.10 숙련 판정 후에는 주간에 한해 8m/s 이하.
#   이현 = 풍속 12m/s·파고 1.0m 이하.
#   ②의 풍속·파고 상한 = 錨地接舷条件(위원회 資料3-1, 令和7.3.7: 「風速及び波高の上限を錨地接舷条件まで引き上げる」)
#       → 주간 숙련 8m/s, 그 외 5m/s, 파고 1.0m. (v13·v14의 12m/s 해석은 폐기)
#   실측 상대동요가 호스 허용치를 넘으면 ①이 충족돼도 중지 권고(호스는 물리 한계).
# B-STATION 규칙(운영자가 환경변수로 정함)
#   BSTATION_RULE = jp12(기본, ① 또는 ②) | jp1(①만)
#   BSTATION_SKILLED = 1 이면 숙련 주간 8m/s 접현 적용
#   BSTATION_LIM_SURGE / BSTATION_LIM_SWAY = 사업자 허용치(m)
#   BSTATION_OP_WS / BSTATION_OP_HS = 사업자가 승인받은 이송 중지 풍속·파고(새 기준을 만들지 않고 사업자 기준을 정박지 실측으로 지킴)
#   BSTATION_LIMITS = "사업자:1.0/0.75,선사SMS:0.8/0.6" 처럼 여러 주체의 허용치(앞뒤/옆) — 가장 작은 값으로 판정
#   ②는 실측 상대동요(h['mo_meas'])로만 판정한다. 자체 모델(motion.py)은 資料2 기준 사례(PCTC 6m/s·1.0m, 1.54m)를
#   0.025m로 계산해 검증에 실패했다 — 판정·경고에 쓰지 않고 「미검증 참고」로만 표시.
import os as _os
RULE = _os.environ.get('BSTATION_RULE', 'jp12')
SKILLED = _os.environ.get('BSTATION_SKILLED', '0') == '1'
LIM_SURGE = float(_os.environ.get('BSTATION_LIM_SURGE', motion.LIMIT_SURGE))
LIM_SWAY = float(_os.environ.get('BSTATION_LIM_SWAY', motion.LIMIT_SWAY))
LIMITS = {'사업자': (LIM_SURGE, LIM_SWAY)}
for _it in filter(None, _os.environ.get('BSTATION_LIMITS', '').split(',')):
    _n, _v = _it.split(':'); _a, _b = _v.split('/'); LIMITS[_n.strip()] = (float(_a), float(_b))
LIM_SURGE = min(v[0] for v in LIMITS.values()); LIM_SWAY = min(v[1] for v in LIMITS.values())
WS_CONTACT, WS_CONTACT_SKILLED = 5.0, 8.0
WS_1 = float(_os.environ.get('BSTATION_OP_WS', 5.0))   # 사업자 자체안전관리계획의 이송 중지 풍속(없으면 일본 ① 5m/s를 참고값으로)
ROPE_THIN = _os.environ.get('BSTATION_ROPE_THIN', '0') == '1'   # ※2 계류삭 48mm 미만·8본 이상이면 ① 파고 0.5m
HS_1 = 0.5 if ROPE_THIN else float(_os.environ.get('BSTATION_OP_HS', 1.0))   # 사업자 이송 중지 파고
WS_UNBERTH, HS_UNBERTH = 12.0, 1.0   # 이현 조건(같은 표)
C2_MAX = _os.environ.get('BSTATION_C2_MAX', 'contact')   # contact = 資料3-1(접현 조건까지) | unberth = 옛 해석(참고용)
STORM_WS, STORM_HS = 14.0, 3.0      # 풍랑주의보 해상 기준(풍속 14m/s·유의파고 3m) — 특보 자료가 늦어도 이 이상은 금지
PHASE = 2 if SKILLED else 1          # 화면 표시용(1=기본, 2=숙련 주간 8m/s)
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


def _within(mo):
    return mo is not None and mo[0] <= LIM_SURGE and mo[1] <= LIM_SWAY


def classify(h, case, started=False, phase=None, rule=None, skilled=None):
    """한 시간·한 선종 판정. 반환 (code, [사유]).
    GO=접현·이송 가능, CONT=진행 중 이송만 계속(신규 접현 보류), NOGO=금지, HOLD=자료 없음.
    phase=2 는 숙련 주간 8m/s 접현(skilled=True)과 같다."""
    rule = rule or RULE
    skilled = SKILLED if skilled is None else skilled
    if phase == 2:
        skilled = True
    elif phase == 1:
        skilled = False
    hard, soft = [], []
    ws, hs = h.get('ws'), h.get('hs')
    if ws is None or hs is None:
        return 'HOLD', ['자료 없음']
    if h.get('warn'):
        hard.append(h['warn'] + ' 발효')
    if ws >= STORM_WS or hs >= STORM_HS:
        hard.append(f'풍랑주의보 기준 이상(풍속 {ws:.1f}m/s·파고 {hs:.1f}m)')
    meas = (h.get('mo_meas') or {}).get(case)
    model = (h.get('mo') or {}).get(case)
    hw = h.get('hyb_wave')
    c1 = ws <= WS_1 and hs <= HS_1 and hw is None
    c2_meas = _within(meas)
    hr = parse_t(h['t']).hour
    day = DAY0 <= hr < DAY1
    ws_contact = WS_CONTACT_SKILLED if (skilled and day) else WS_CONTACT
    unb = (ws <= WS_UNBERTH and hs <= HS_UNBERTH) if C2_MAX == 'unberth' else (ws <= ws_contact and hs <= HS_MAX)
    c2 = (rule == 'jp12') and c2_meas and unb
    if meas is not None and not _within(meas):
        hard.append(f'실측 상대동요 호스 허용치 초과(앞뒤 {meas[0]:.2f}m·옆 {meas[1]:.2f}m) — 중지 권고')
    if not (c1 or c2):
        why = []
        if ws > WS_1:
            why.append(f'풍속 {ws:.1f}m/s > {WS_1:g}')
        if hs > HS_MAX:
            why.append(f'파고 {hs:.1f}m > 1.0')
        if hw is not None and hs <= HS_MAX:
            why.append('하이브리드 위험 판정: 파고 1.0m 초과 ' + (f"(판정값 {hw['v']:.2f}m)" if hw.get('v') is not None else f"(확률 {round(hw['p'] * 100)}%)"))
        mo = meas or model
        if rule == 'jp12' and not unb:
            why.append(f'② 불가: 상한(접현 조건 {ws_contact:g}m/s·파고 1.0m, 資料3-1) 밖' if C2_MAX != 'unberth' else '② 불가: 이현 조건(12m/s·1.0m) 밖')
        elif rule == 'jp12':
            why.append('② 실측 없음 — 판정 불가' + ('' if model is None else f"(자체 모델 {model[0]:.2f}m·{model[1]:.2f}m — 미검증 참고)") if meas is None else f"② 실측 상대동요 초과(앞뒤 {meas[0]:.2f}m·옆 {meas[1]:.2f}m, 허용 {LIM_SURGE:g}·{LIM_SWAY:g})")
        hard.append(('이송 한계 ①② 모두 미충족: ' if rule == 'jp12' else '이송 한계 ① 미충족: ') + ' / '.join(why))
    if hard:
        return 'NOGO', hard
    if hs >= HS_MAX:
        soft.append(f'신규 접현은 파고 1.0m 미만만(현재 {hs:.2f}m)')
    if ws > ws_contact:
        soft.append(f'신규 접현은 {ws_contact:g}m/s 이하만(현재 {ws:.1f}' + (', 숙련 주간 8m/s 적용' if skilled and day else '') + ')')
    if c2 and not c1:
        soft.append('② 운용 중(실측 상대동요 기반) — 실측이 끊기면 이송 중지')
    if meas is not None and _within(meas) and (meas[0] > 0.7 * LIM_SURGE or meas[1] > 0.7 * LIM_SWAY):
        soft.append(f"실측 상대동요 허용치의 70% 초과(앞뒤 {meas[0]:.2f}m·옆 {meas[1]:.2f}m) — 중지 준비")
    if h.get('hyb_wind5') is not None and ws <= 5.0 and not (skilled and day):
        hv = h['hyb_wind5']
        soft.append('하이브리드 위험 판정: 풍속 5m/s 초과 ' + (f"(판정값 {hv['v']:.1f}m/s)" if hv.get('v') is not None else f"(확률 {round(hv['p'] * 100)}%)"))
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
    soft = [x for x in soft if x]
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
