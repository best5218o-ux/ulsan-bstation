"""B-SLOT 경제성 v3(최종검수 2026-12-12) — v2에 심사 지적 반영: ① 출항 급유의 정박지 몫을 급유선·본선 항차 대조로 직접 측정(analysis/final/anch_type.py) ② 이안 뒤 3h 빈 선석 확률 겹침 오류 수정 + 표본 70% 보정 ③ SK 터미널 부선 급유 금지 반영 ④ 특보 중 바람 조건을 연속 6h 창으로 ⑤ 부가세 포함 예산·③단 접안료 ⑥ 몬테카를로.
(v2 설명) B-SLOT 경제성 v2 — 심사 3인 지적 반영. 출력 analysis/slot/econ_v2.json
바뀐 점: 실측 계수(measures_v2.json) 사용, 현행 선석 급유는 이미 있다 → 편익은 「정박지에서 하던 몫」의 증분만,
절감 상한 3h(급유 시간 자체는 어디서나 든다), 특보 중 바람 게이트, B4 선종별 단가·소규모 수요, 채택 램프, 위험성 평가·인력 비용 포함."""
import json
M = json.load(open('analysis/slot/measures_v2.json'))
import datetime as _d, collections as _c, sys as _s
_s.path.insert(0, 'analysis/slot'); from berth_class import classify as _cls
AT = json.load(open('analysis/final/anch_type.json'))['stage_share']        # 급유선 정박지 투묘 시 같은 정박지 본선의 항차 단계
AT_FULL = json.load(open('analysis/final/anch_type.json'))
PF = json.load(open('analysis/final/pfree_fix.json'))                       # 겹침 수정 p_free(표본)
COV = 0.70                                                                    # 화물선 호출부호×연도 수집률
M['p_free_3h_ga_raw'], M['p_free_3h_cond_raw'] = PF['p_free_3h_ga'], PF['p_free_3h_cond']
M['p_free_3h_ga'] = round(PF['p_free_3h_ga'] ** (1 / COV), 3)                # 빠진 30% 선박을 포아송 솎음으로 되돌림
M['p_free_3h_cond'] = round(PF['p_free_3h_cond'] ** (1 / COV), 3)
_st = [x for x in json.load(open('data_slot/stays.json')) if x['a'][:4] == '2025' and _cls(x['fac'])['cls'] == '조건부']
M['sk_share_cond'] = round(sum(1 for x in _st if x['fac'].replace(' ', '').startswith('SK')) / len(_st), 3)   # 조건부 체류 중 SK(부선 급유 금지 확인)
R = json.load(open('analysis/slot/replay.json'))
OUT_REQ = R['by']['출항'] / R['n']                                             # 신청 중 출항 비중
M['share_anch_out'] = round(M['share_anch_now'] * AT['출항전'] / OUT_REQ, 3)                      # 출항 급유 중 정박지에서 하는 몫(중앙)
M['share_anch_out_lo'] = round(M['share_anch_now'] * AT_FULL['closest_candidate_share']['출항전'] / OUT_REQ, 3)   # 가장 가까이 붙은 1척만 인정(보수)
M['share_anch_out_single'] = round(M['share_anch_now'] * AT_FULL['single_candidate_share']['출항전'] / OUT_REQ, 3)  # 후보가 1척뿐인 투묘만(85회)
M['share_anch_out_hi'] = round(M['share_anch_now'] * (AT['출항전'] + AT['사이'] * 0.25) / OUT_REQ, 3)   # 선석 사이 정박의 1/4까지 인정(적극)
# 특보 중 기상 한계 안 「연속 6h」 비율 (2022~24 특보 구간)
#  · 이동(정박지→방파제 안): 외해 부이 22189 실측이 기상청 풍랑주의보 발표 기준 미만 — 풍속 14m/s 미만·유의파고 3m 미만 (기상청 특보 발표기준)
#  · 급유(선석 계류 상태): 접현 조건 야간 8m/s·주간 10m/s(資料3-1) — 바람 측정점은 범위로: 외해 부이 22189(보수) ~ 육상 ASOS 울산(152, 적극), 중앙은 둘의 평균
_W = sorted((_d.datetime.fromisoformat(a), _d.datetime.fromisoformat(b)) for a, b in json.load(open('data_slot/warn_intervals.json')))
_B = [r for r in json.load(open('data_slot/buoy22189_2224.json')) if r['ws'] is not None]
_lim = lambda t: 8 if (t.hour >= 19 or t.hour < 7) else 10   # 야간 8m/s(資料3-1 接舷条件), 주간 10m/s(岸壁係留船 移送条件)
_A = {}
import glob as _g
for _f in sorted(_g.glob('data_slot/asos152/*.txt')):
    for _ln in open(_f, encoding='utf-8', errors='ignore'):
        if _ln.startswith('#') or len(_ln.split()) < 4: continue
        _p = _ln.split()
        try: _ws = float(_p[3])
        except ValueError: continue
        if _ws < 0: continue
        _A[_d.datetime.strptime(_p[0], '%Y%m%d%H%M')] = _ws
_mv = {(_t := _d.datetime.strptime(r['t'], '%Y%m%d%H%M')): (r['ws'] < 14 and (r.get('hs') is None or r['hs'] < 3.0)) for r in _B}   # 이동 가능(풍랑주의보 기준 미만)
_bw_b = {(_t := _d.datetime.strptime(r['t'], '%Y%m%d%H%M')): r['ws'] <= _lim(_t) for r in _B}   # 선석 급유 — 부이 바람
_bw_a = {t: ws <= _lim(t) for t, ws in _A.items()}                                                 # 선석 급유 — ASOS 울산 바람
_ts = sorted(t for t in _mv if any(a <= t < b for a, b in _W) and t in _A)
def _cont(t, *oks):
    e = t + _d.timedelta(hours=6); xs = [u for u in _ts if t <= u <= e]
    return len(xs) >= 6 and all(all(ok.get(u, False) for ok in oks) for u in xs) and any(a <= t and e <= b for a, b in _W)
M['asos152_hours_in_warn'] = len(_ts)
M['wind_ok_berth_buoy'] = round(sum(_cont(t, _bw_b) for t in _ts) / len(_ts), 3)
M['wind_ok_berth_asos'] = round(sum(_cont(t, _bw_a) for t in _ts) / len(_ts), 3)
M['wind_ok_move_buoy'] = round(sum(_cont(t, _mv, _bw_b) for t in _ts) / len(_ts), 3)   # 이동(부이) + 급유(부이)
M['wind_ok_move_asos'] = round(sum(_cont(t, _mv, _bw_a) for t in _ts) / len(_ts), 3)   # 이동(부이) + 급유(ASOS)
M['move_only_ok'] = round(sum(_cont(t, _mv) for t in _ts) / len(_ts), 3)              # 이동 조건만
M['wind_ok_berth_buoy_pt'] = round(sum(_bw_b.get(t, False) for t in _ts) / len(_ts), 3)         # 시점 비율(부이)
M['wind_ok_move_buoy_pt'] = round(sum(_bw_b.get(t, False) and _mv.get(t, False) for t in _ts) / len(_ts), 3)
# 급유가 출항을 묶은 비율·시간(analysis/final/anch_time.py, berth_simops.py — 급유선·화물선 운항정보 짝짓기)
BIND = json.load(open('analysis/final/anch_time.json')); SIM = json.load(open('analysis/final/berth_simops.json'))
M['p_bind_raw'] = BIND['p_bind']; M['p_bind_raw_ci'] = BIND['p_bind_ci']   # 짝 161건 그대로(국적 소형 쪽 치우침)
M['p_bind'] = BIND['p_bind_strat']           # 크기 층별 비율을 출항 급유 신청 GT 분포로 가중 — 편익 계산은 이 값
M['p_bind_by_band'] = BIND['p_bind_by_band']; M['pop_share_band'] = BIND['pop_share_band']
M['p_bind_lo'] = BIND['p_bind_strat_ci'][0]   # 층별 부트스트랩 95% 하한
M['p_bind_alt'] = BIND['p_bind_strat_ci'][1]  # 층별 부트스트랩 95% 상한
M['p_bind_ci'] = BIND['p_bind_strat_ci']; M['p_bind_two_ci'] = BIND['p_bind_two_ci']
_bp = BIND['bound_prev_berth']; _bn = sum(_bp.values())
M['bound_ga'] = round(_bp.get('가', 0) / _bn, 3); M['bound_cond'] = round(_bp.get('조건부', 0) / _bn, 3); M['bound_n'] = _bn   # 급유로 들른 배의 직전 선석 구성
M['simops_share'] = 0.15   # 하역 중 종료 비율 — 운항정보 시각으로는 잴 수 없음(급유선 모항·적하 터미널 섞임, 시각 역전) → 가정, 시범 KPI
# 모수: 15132700은 「벙커링정박지 신청현황」 — 모든 건이 이미 정박지 급유. 최근 연도 규모는 배정현황(15121255) 2025년 출항 배정으로
import csv as _csv
_as = list({tuple(x.items()): x for x in _csv.DictReader(open('data/15121255.csv', encoding='utf-8-sig')) if x['예정시작일'][:4] == '2025'}.values())   # 모든 칸이 같은 행은 한 번만 — 중복 제거 뒤 연도별 건수가 신청현황(15132700)과 맞는다(2022 1,365 vs 1,393 · 2023 1,237 vs 1,287)
_last = max(x['예정시작일'] for x in _as); _months = int(_last[5:7]) - 1 + int(_last[8:10]) / 31
M['anch_out_2025'] = sum(1 for x in _as if x['입항구분명'] == '출항'); M['anch_out_2025_months'] = round(_months, 2)
M['anch_out_per_yr'] = round(M['anch_out_2025'] * 12 / _months)   # 지금 선석 급유 중 이안 1h 전 이상 먼저 끝난 비율(하역 중 종료, 하한)
R = json.load(open('analysis/slot/replay.json'))
YEARS_DATA = 2.67          # 신청 자료 2022.1~2024.8 (32개월)
H = dict(small=0.605, mr=1.292, pctc=4.032)   # 백만원/h (cost_table)
MOVE = dict(small=(5.55, 7.48), mr=(8.71, 11.27), pctc=(12.69, 18.03))   # cost_table v4(남신항 도선 구간 + 3만GT↑ 예선 1척 추가, 운영세칙 제38조의2)
H_BAND = dict(mid=0.62, large=1.911)   # 출항 신청 GT를 대표선 3종 선비에 선형 보간한 층 평균(GT 3천~1.5만 / 1.5만 이상)
_wb = {b: M['pop_share_band'][b] * M['p_bind_by_band'][b] / M['p_bind'] for b in ('small', 'mid', 'large')}
M['bound_band_w'] = {b: round(v, 3) for b, v in _wb.items()}   # 급유로 들른 배의 크기 구성(층 가중)
def hourly_b(g): return _wb['small'] * g['h_small'] + _wb['mid'] * H_BAND['mid'] + _wb['large'] * H_BAND['large']
hourly_out = 1.005         # 출항 신청 3,406건 GT를 대표선 3종 선비(소형 0.605·MR 1.292·PCTC 4.032)에 선형 보간한 평균(백만원/h)
S = {  # 보수 / 중앙 / 적극
    'h_small': (0.15, 0.2, 0.3),   # GT 3천 미만 내항 소형선 시간당 선비(백만원) — 공표 자료 없음, 가정
    'share_pub': (M['share_ga'], M['share_ga'], M['share_ga']),                 # 가 선석 체류 비중(실측 24.1%)
    'q_cond': tuple(round(q * (1 - M['sk_share_cond']), 3) for q in (0.3, 0.5, 0.6)),   # SK 조건부 체류는 부선 급유 금지 → 0
    'adopt': (0.6, 0.8, 1.0),                       # 대상 선박 중 실제로 선석 급유로 옮기는 비율(2년차부터, 1년차는 절반)                      # 조건부(위험물) 선석에서 동시작업 조건을 충족할 비율 — 시범에서 실측
    'share_anch': (M['share_anch_out_lo'], M['share_anch_out'], M['share_anch_out_hi']),  # 지금 정박지에서 급유하는 몫(급유선 26척 궤적 실측)
    'p_free': (round(M['p_free_3h_ga'] * 0.9, 3), M['p_free_3h_ga'], M['p_free_3h_ga_raw']),  # 3h 안 다음 접안 없음(실측 0.59)
    'p_bind': (M['p_bind_lo'], M['p_bind'], M['p_bind_alt']),   # 정박지 출항 급유 중 「급유 때문에 들른」 몫 — 나머지는 편익 0
    's_simops': (0.05, 0.15, 0.30),     # 옮긴 급유 중 하역 중에 끝나는 몫 — 가정(시범 KPI로 실측)
    'saved_sim': (5.0, 5.0, 5.0),   # 하역 중 종료 시 절감 = 이안→정박지 1h + 정박지 체류 4h(급유로 들른 배 중앙)
    'saved_ext': (1.0, 1.5, 2.0),   # 하역 뒤 연장 급유 시 절감 = 위 5h − 급유 시간(3~4h)
    'overlap': (M['overlap_ge6'] * 0.85, M['overlap_ge6'], M['overlap_ge6']),
    'depart': (0.54, 0.65, 0.75),                   # 특보 중 실제 출항 비율(심사위원 산정 범위)
    'wind_ok_berth': (M['wind_ok_berth_buoy'], round((M['wind_ok_berth_buoy'] + M['wind_ok_berth_buoy_pt']) / 2, 3), M['wind_ok_berth_buoy_pt']),   # ①단(제 선석): 공고 붙임4 기준 부이 22189 — 6h 연속~시점 비율
    'wind_ok': (M['wind_ok_move_buoy'], round((M['wind_ok_move_buoy'] + M['wind_ok_move_buoy_pt']) / 2, 3), M['wind_ok_move_buoy_pt']),  # ③단: 이동(풍랑주의보 기준 미만)+선석 급유 바람, 부이 22189
    'warn_rem': (8.0, 15.0, 23.0),
    'eco_shift': (0.1, 0.25, 0.5),   # 친환경 급유 중 B-SLOT 사전 배정으로 「따로 급유(선석 연장·T/S STS)」에서 「하역 중 동시작업」으로 바뀌는 몫 — 가정, 시범 KPI
    'eco_saved': (3.92, 6.0, 10.0),  # 동시작업이면 줄어드는 시간 = min(급유 약 10h(2026.2·2026.8 선례), 자동차부두 하역 체류) — 2025 자동차부두 체류 1,802건 p25 3.9·중앙 6h
    'eco_2030': (15, 30, 60),                       # 2030 친환경 급유 건/년 (2026.1~10 실적 8건 → 연 약 10건)
    'eco_block': (0.087, 0.087, 0.087),             # 특보 시간 비중 760h/8760h(2025)
}
COST = dict(capex=315.1, risk_assess=158.5, om=315.1 * 0.15, staff=40)   # 부가세 포함 배정예산 기준
YRS, r = 10, 0.045
ECO_NOW = 8 * 12 / 10   # 2026.1~10 친환경 상업 급유 8건(공사 공모전 계획안) → 연 9.6건
out = dict(measures=M, assume={k: v for k, v in S.items()}, cost=COST, scen={})
mix = (580 * H['pctc'] + 1198 * H['mr']) / 1778; mv = (580 * (MOVE['pctc'][1] + 2.15) + 1198 * (MOVE['mr'][1] + 1.07)) / 1778   # ③단 접안료(12h) 포함
om = COST['om'] + COST['staff']
PVC = COST['capex'] + COST['risk_assess'] + sum(om / (1 + r) ** t for t in range(1, YRS + 1))
PVC_RULE = COST['risk_assess'] + sum(COST['staff'] / (1 + r) ** t for t in range(1, YRS + 1))   # 규칙·목록·시범만(본구축·유지보수 없음)

def scen(g):
    """한 시나리오. 연 편익·척수·시간은 「채택 100% 시」(full)와 「채택률 반영 정상연도」(real) 둘 다 낸다."""
    g = dict(g)
    g['share_x_free'] = M['share_ga'] * g['p_free'] + (1 - M['share_ga']) * g['q_cond'] * M['p_free_3h_cond'] * (g['p_free'] / M['p_free_3h_ga'])
    elig_sim = M['bound_ga'] + M['bound_cond'] * g['q_cond']            # 급유로 들른 배의 직전 선석 구성(가·조건부·불가)
    elig_ext = M['bound_ga'] * g['p_free'] + M['bound_cond'] * g['q_cond'] * M['p_free_3h_cond'] * (g['p_free'] / M['p_free_3h_ga'])
    base = M['anch_out_per_yr'] * g['p_bind']   # 정박지 출항 급유 연 건수(2025 배정) × 급유 때문에 들른 몫
    b1_n = base * (g['s_simops'] * elig_sim + (1 - g['s_simops']) * elig_ext)
    b1_h = base * (g['s_simops'] * elig_sim * g['saved_sim'] + (1 - g['s_simops']) * elig_ext * g['saved_ext']); b1 = b1_h * hourly_b(g)
    b2_n = R['warn_by_kind']['출항'] / YEARS_DATA * g['share_x_free'] * g['overlap'] * g['depart'] * g['wind_ok_berth'] * g['p_bind']; b2 = b2_n * g['warn_rem'] * hourly_b(g)   # share_anch: 특보일에도 원래 선석에서 급유하던 배는 편익 없음
    b3 = R['warn_by_kind']['통과'] / YEARS_DATA * g['overlap'] * g['wind_ok'] * max(0.0, g['warn_rem'] * H['small'] - MOVE['small'][1])
    b4 = g['eco_2030'] * g['eco_block'] * g['wind_ok'] * max(0.0, g['warn_rem'] * mix - mv)
    ramp = lambda t: g['adopt'] * (0.5 if t == 1 else 1.0)
    eco_n = lambda t: ECO_NOW + (g['eco_2030'] - ECO_NOW) * min(1.0, (t - 1) / 3)   # 2027 연 약 10건 → 2030
    b5u = g['eco_saved'] * H['pctc']                    # 동시작업으로 옮긴 친환경 급유 1건의 선비 절감(PCTC 시간당 4.03백만원)
    b5 = lambda t: eco_n(t) * g['eco_shift'] * b5u
    pv_b5 = sum(b5(t) / (1 + r) ** t for t in range(1, YRS + 1))
    pvb = sum(((b1 + b2 + b3) * ramp(t) + b4 * min(1.0, (t - 1) / 3)) / (1 + r) ** t for t in range(1, YRS + 1)) + pv_b5
    _ann = sum(1 / (1 + r) ** t for t in range(1, YRS + 1))
    eco_be = max(0.0, (PVC_RULE - (pvb - pv_b5)) / (_ann * b5u))   # 규칙 단계 B/C ≥ 1에 필요한 「동시작업으로 옮긴 친환경 급유」 연 건수
    hours = b1_h + b2_n * g['warn_rem']; ad = g['adopt']
    return dict(B1=round(b1), B1_ships=round(b1_n), B2=round(b2), B2_ships=round(b2_n), B3=round(b3), B4_2030=round(b4), B5_2030=round(b5(4)), B5_unit=round(b5u, 1), eco_shift_2030=round(eco_n(4) * g['eco_shift'], 1), eco_breakeven=round(eco_be, 1),
                benefit_yr=round(b1 + b2 + b3 + b4), ship_h_yr=round(hours), ships_yr=round(b1_n + b2_n),
                real_benefit_yr=round((b1 + b2 + b3) * ad + b4 + b5(4)), real_ships_yr=round((b1_n + b2_n) * ad), real_ship_h_yr=round(hours * ad + eco_n(4) * g['eco_shift'] * g['eco_saved']), eco_ship_h_2030=round(eco_n(4) * g['eco_shift'] * g['eco_saved']),
                share_B1=round(b1 * ad / (b1 * ad + b2 * ad + b3 * ad + b4 + b5(4)), 2), share_B5=round(b5(4) / (b1 * ad + b2 * ad + b3 * ad + b4 + b5(4)), 2), share_B3B4=round((b3 + b4) / (b1 + b2 + b3 + b4), 3),
                pv_benefit=round(pvb), pv_cost=round(PVC), npv=round(pvb - PVC), bc=round(pvb / PVC, 2),
                pv_cost_rule=round(PVC_RULE), npv_rule=round(pvb - PVC_RULE), bc_rule=round(pvb / PVC_RULE, 2), bc_core=round((pvb - pv_b5) / PVC_RULE, 2), pv_b5=round(pv_b5))

G = [{k: v[i] for k, v in S.items()} for i in range(3)]
for i, lab in enumerate(('보수', '중앙', '적극')): out['scen'][lab] = scen(G[i])
# 보수 민감도 격자(옮기는 비율 × 위험물 선석 충족률)와 손익분기
out['grid_bosu'] = {f"{a}|{q}": scen({**G[0], 'adopt': a, 'q_cond': q})['bc'] for a in (0.6, 0.8, 1.0) for q in (0.0, 0.15, 0.3, 0.5)}
def solve(key, lo, hi, fixed):
    for _ in range(40):
        m = (lo + hi) / 2
        if scen({**G[0], **fixed, key: m})['bc'] < 1: lo = m
        else: hi = m
    return round(hi, 2)
out['breakeven_bosu'] = dict(adopt_at_q30=solve('adopt', 0.1, 3.0, {'q_cond': 0.3}), q_at_adopt60=solve('q_cond', 0.0, 3.0, {'adopt': 0.6}),
                             adopt_at_q0=solve('adopt', 0.1, 5.0, {'q_cond': 0.0}))
out['grid_mid'] = {f"{a}|{q}": scen({**G[1], 'adopt': a, 'q_cond': q})['bc'] for a in (0.4, 0.6, 0.8, 1.0) for q in (0.0, 0.15, 0.3, 0.5)}
def solve1(key, lo, hi, fixed):
    for _ in range(40):
        m = (lo + hi) / 2
        if scen({**G[1], **fixed, key: m})['bc'] < 1: lo = m
        else: hi = m
    return round(hi, 2)
out['breakeven_mid'] = dict(adopt_at_q_mid=solve1('adopt', 0.05, 3.0, {}), adopt_at_q0=solve1('adopt', 0.05, 5.0, {'q_cond': 0.0}), p_bind_at_mid=solve1('p_bind', 0.01, 2.0, {}))
import random as _r
_r.seed(20261212); _bc = []
for _ in range(10000):
    g = {k: (_r.triangular(min(v), max(v), v[1]) if isinstance(v[0], (int, float)) else v[1]) for k, v in S.items()}
    _bc.append(scen(g)['bc'])
_bc.sort(); out['mc'] = dict(n=len(_bc), p_gt1=round(sum(x > 1 for x in _bc) / len(_bc), 3), p10=_bc[len(_bc) // 10], p50=_bc[len(_bc) // 2], p90=_bc[len(_bc) * 9 // 10])
print('MC', out['mc'])
# 채택률을 손익분기 아래까지 넓힌 경우(삼각 0.2~1.0, 최빈 0.6)
_r.seed(20261213); _bw = []
for _ in range(10000):
    g = {k: (_r.triangular(min(v), max(v), v[1]) if isinstance(v[0], (int, float)) else v[1]) for k, v in S.items()}
    g['adopt'] = _r.triangular(0.2, 1.0, 0.6)
    _bw.append(scen(g)['bc'])
_bw.sort(); out['mc_wide'] = dict(n=len(_bw), p_gt1=round(sum(x > 1 for x in _bw) / len(_bw), 3), p10=_bw[len(_bw) // 10], p50=_bw[len(_bw) // 2], p90=_bw[len(_bw) * 9 // 10])
print('MC wide', out['mc_wide'])
out['self_berth_unavail'] = {lab: round(1 - (M['share_ga'] * S['p_free'][i] + (1 - M['share_ga']) * S['q_cond'][i] * M['p_free_3h_cond'] * S['p_free'][i] / M['p_free_3h_ga']), 2)
                             for i, lab in enumerate(('보수', '중앙', '적극'))}
out['sens_mid'] = {f'p_bind={x}': scen({**G[1], 'p_bind': x})['bc'] for x in (M['p_bind_ci'][0], M['p_bind_ci'][1])}
out['sens_mid'].update({f's_simops={x}': scen({**G[1], 's_simops': x})['bc'] for x in (0.05, 0.3, 0.5)})
out['sens_mid'].update({f'adopt={x}': scen({**G[1], 'adopt': x})['bc'] for x in (0.3, 0.5)})
print('SENS', out['sens_mid'])
# 규칙 단계(본구축 없이) 손익분기·몬테카를로
def solve_r(key, lo, hi):
    for _ in range(40):
        m = (lo + hi) / 2
        if scen({**G[1], key: m})['bc_rule'] < 1: lo = m
        else: hi = m
    return round(hi, 3)
out['grid_eco'] = {f"{n}|{sh}": scen({**G[1], 'eco_2030': n, 'eco_shift': sh})['bc_rule'] for n in (15, 30, 60) for sh in (0.05, 0.1, 0.25, 0.5)}
out['grid_rule'] = {f"{a}|{q}": scen({**G[1], 'adopt': a, 'q_cond': q})['bc_rule'] for a in (0.4, 0.6, 0.8, 1.0) for q in (0.0, 0.15, 0.3, 0.5)}
out['breakeven_rule'] = dict(adopt=solve_r('adopt', 0.01, 3.0), p_bind=solve_r('p_bind', 0.001, 2.0), s_simops=solve_r('s_simops', 0.0, 1.0))
_r.seed(20261214); _br = []
for _ in range(10000):
    g = {k: (_r.triangular(min(v), max(v), v[1]) if isinstance(v[0], (int, float)) else v[1]) for k, v in S.items()}
    g['p_bind'] = _r.triangular(M['p_bind_ci'][0], M['p_bind_ci'][1], M['p_bind'])
    g['adopt'] = _r.triangular(0.3, 1.0, 0.8)
    _br.append(scen(g)['bc_rule'])
_br.sort(); out['mc_rule'] = dict(n=len(_br), p_gt1=round(sum(x > 1 for x in _br) / len(_br), 3), p10=_br[len(_br) // 10], p50=_br[len(_br) // 2], p90=_br[len(_br) * 9 // 10])
print('MC rule', out['mc_rule'], out['breakeven_rule'])
c = out['scen']['중앙']; out['bc1_benefit_cut'] = round(1 - c['pv_cost'] / c['pv_benefit'], 2)

# 처리 용량 — 수요를 입출항 구분 × 선박 크기로 나누고, 공급을 슬롯 종류로 나눠 같은 바람 필터를 건다
import csv, datetime as _dt
W = [(_dt.datetime.fromisoformat(x), _dt.datetime.fromisoformat(y)) for x, y in json.load(open('data_slot/warn_intervals.json'))]
def _wh(day):
    d0 = _dt.datetime.strptime(day, '%Y%m%d'); d1 = d0 + _dt.timedelta(days=1)
    return sum(max(0, (min(y, d1) - max(x, d0)).total_seconds()) for x, y in W) / 3600
REQ = [r for r in csv.DictReader(open('data/15132700.csv', encoding='utf-8-sig')) if _wh(r['예정시작일'].replace('-', '')) >= 6]
band = lambda gt: 'small' if gt < 15000 else ('mid' if gt < 45000 else 'large')   # 소형 / MR급(T/S만) / 대형(선종 미표기)
cnt = {}
for rq in REQ:
    k = (rq['입항구분명'], band(int(rq['총톤수'] or 0))); cnt[k] = cnt.get(k, 0) + 1
sbu = out['self_berth_unavail']['중앙']
scale = M['overlap_ge6'] / YEARS_DATA * (len(REQ) / R['warn_ge6h'])
wo = S['wind_ok'][1]
# 입항선은 아직 자기 선석이 없어 「자기 선석 불가」 계수 1.0, 출항·통과는 실측 계수
dem = {f'{k[0]}|{k[1]}': round(v * scale * (1.0 if k[0] == '입항' else sbu) * wo, 1) for k, v in cnt.items()}
G = M['slot_gaps_by_fac_2025']
pick = lambda rx: sum(n for f_, n in G.items() if __import__('re').search(rx, f_.replace(' ', '')))
sup = dict(general=pick('신항일반부두'), container=pick('신항컨테이너'), ts_south=pick('남방파제T/S'), ts_north=pick('북방파제T/S'))
supw = {k: round(v * wo, 1) for k, v in sup.items()}
need = {b_: round(sum(v for k, v in dem.items() if k.endswith(b_)), 1) for b_ in ('small', 'mid', 'large')}
qc = 0.5   # 3단 T/S(공용·액체화학) 조건 충족률 — SK 부선 금지는 1단(자기 선석)에만 해당
out['capacity'] = dict(slot_windows_warn_2025=sup['general'] + sup['container'], slot_berth_hours_empty_in_warn=M['slot_gap_warn_hours_2025'],
                       warn_hours_2025=M['warn_hours_2025'], avg_empty_slots_during_warn=round(M['slot_gap_warn_hours_2025'] / M['warn_hours_2025'], 1),
                       avg_empty_slots_full=round(6 * (M['slot_gap_warn_hours_2025'] / M['warn_hours_2025'] / 6) ** (1 / COV), 1),   # 6개 건화물 슬롯, 빠진 30% 선박을 p_free와 같은 방식으로 되돌림
                       warn_day_requests_per_yr=round(R['warn_ge6h'] / YEARS_DATA), wind_ok=wo, req_ge6h=len(REQ),
                       req_by={f'{k[0]}|{k[1]}': v for k, v in cnt.items()}, demand_by=dem, need=need,
                       demand_movable=round(sum(need.values())), demand_out=round(sum(v for k, v in dem.items() if k.startswith('출항'))),
                       share_mid=round(sum(v for k, v in cnt.items() if k[1] == 'mid') / len(REQ), 2),
                       supply=sup, supply_wind=supw, container_share=round(sup['container'] / (sup['general'] + sup['container']), 2),
                       # 소형: 동의 없이 쓸 수 있는 일반부두만 / + 위험물·TOC 동의 슬롯
                       small_use_noconsent=round(need['small'] / supw['general'], 2),
                       small_use_all=round(need['small'] / (supw['general'] + supw['container'] + (supw['ts_north'] + max(0.0, supw['ts_south'] - need['mid'] / qc)) * qc), 2),
                       small_use_all_lg=round((need['small'] + need['large']) / (supw['general'] + supw['container'] + (supw['ts_north'] + max(0.0, supw['ts_south'] - need['mid'] / qc)) * qc), 2),
                       # MR: 남방파제 T/S만, 위험물 선석 조건 충족률 반영 시
                       mid_use=round(need['mid'] / supw['ts_south'], 2), mid_use_q=round(need['mid'] / (supw['ts_south'] * qc), 2), q_cond=qc,
                       # 대형(선종 미표기): PCTC면 컨부두·T/S, 대형 탱커면 남방파제 T/S
                       large_need=need['large'])

# 급유선 정박지 체류(투묘→같은 항차 다음 양묘) — 정박지 투묘를 급유로 읽는 근거
import statistics as st
from datetime import datetime
BK = json.load(open('data_slot/nvgt_bunkerers.json')); BK.pop('_done', None)
P = lambda x: datetime.strptime(x, '%Y%m%d%H%M%S'); dur = []
for v in BK.values():
    op = None
    for e in sorted(v, key=lambda e: e['t']):
        if e['ev'] == '투묘': op = e
        elif e['ev'] == '양묘' and op and e['vyg'] == op['vyg']:
            h = (P(e['t']) - P(op['t'])).total_seconds() / 3600
            if h > 0: dur.append(h)
            op = None
out['anchor_dur'] = dict(n=len(dur), med=round(st.median(dur), 1), lt6=round(sum(x < 6 for x in dur) / len(dur), 2),
                         ships=len(BK), callsign_years=M['bunkerer_callsign_years'], callsign_years_possible=2 * len(BK))
json.dump(out, open('analysis/slot/econ_v2.json', 'w'), ensure_ascii=False, indent=1)
for k, v in out['scen'].items(): print(k, v)
print('BC=1 편익 감소율', out['bc1_benefit_cut']); print(out['capacity']); print(out['breakeven_bosu'], out['anchor_dur']); print(out['grid_bosu'])
