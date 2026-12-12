"""B-SLOT 척당 비용표 — 벙커링 위치별 추가 비용 vs 정박지 대기 비용.

모든 요율은 원문에서 옮긴 값이며 출처를 SRC 에 적는다. 원문이 없는 값은 ASSUME 에 두고 범위로 돌린다.
실행: python3 -I cost_model.py  → cost_table.json
"""
import json, math

SRC = {
  "pilot": "울산항도선사회 도선요율표(시행 2024.06.15) http://www.ulsanpilot.co.kr/ — 기본료(1,000GT·흘수3.0m 이하), 톤수 1,000GT마다 +10%, 흘수 30cm마다 +10%, 접·이안 +30%, 위험물 +20%, 야간 +50%, 항내사정 No.1 P/S↔Ulsan 1만GT 초과 +35%",
  "pilotboat": "울산항도선사회 공지 2026-06-16: 도선선료 3해리 초과 1해리당 7,080→7,710원(2026.7.1) / 3해리 이하 기본 77,980원(2026년 도선선료 요율표 첨부, 검색 발췌)",
  "tug_rule": "울산항 예선운영세칙(울산지방해양수산청 고시 제2024-53호) 별표1 — GT 구간별 총사용마력",
  "tug_rate": "선진종합 예선 요율표(울산, 외항선 Basic/Hr, 야간·위험물 등 할증 30%) http://www.startug.co.kr/pages/dataroom/rate.php — 게시일 미확인",
  "dues": "울산항만공사 항만시설사용료 산정기준·감면(최종수정 2026.11.04): 접안료 외항 358원/10톤·12h, 초과 29.9원/10톤·h; 통과선박 접안·정박료 100% 면제; 화물작업 전후 급유 외항선 접안료 70% 감면(황 0.1% 미만 연료, 최초 12h)",
  "charter": "PCTC 6,500CEU 1년 용선 Q3 2026 평균 $73,300/일(marinereport), 9월 약 $95,000/일(hellenicshippingnews 인용) / MR 탱커 d'Amico 2026 고정분 약 $23,492/일(Baird Maritime) / 소형 케미컬 탱커 용선 제시가 $11,000/일(shipselector 매물 1건 — 약한 근거)",
  "fx": "원/달러 약 1,320원(2026.12.3~4 보도)",
}
ASSUME = {
  "tug_hours_per_job": "예선 1척당 작업 1시간(최소 과금 단위 미확인)",
  "linesmen_krw": "줄잡이 1회 요금 미확인 → 0.3~1.0백만원 범위로 민감도",
  "e_route_base": "E1~E3→울산 도선 구간 기본료는 견적기에만 있어 미확인 → No.1 P/S↔Ulsan 기본료 111,260원으로 대체",
}

FX = 1320
PILOT_BASE = {"PS1_ULSAN": 111_260, "SHIFT_ULSAN": 61_800, "PS1_SOUTHNEW": 181_850}
PILOTBOAT = 77_980
TUG_HR = {1880: 618_190, 2770: 858_240, 3600: 1_060_870, 4500: 1_271_300, 5000: 1_377_010, 6010: 1_602_570, 6500: 1_679_570}

def tug_set(gt):
    # 예선운영세칙 별표1 총사용마력 → 선진종합 보유 마력으로 최소 조합(2척 우선)
    if gt < 5000: need = 0          # 2,000마력 미만 1척(BT 면제 많음) — 보수적으로 1척
    if gt < 5000: return [1880]
    if gt < 10000: return [1880, 1880]
    if gt < 20000: return [2770, 2770]
    if gt < 30000: return [2770, 2770]       # 5,000마력 이상: 2,770×2=5,540
    if gt < 50000: return [3600, 3600]       # 7,000 이상
    if gt < 70000: return [4500, 4500]       # 8,000 이상
    if gt < 100000: return [5000, 5000]      # 10,000 이상
    return [6500, 6010, 1880]                # 13,500 이상

def pilotage(base, gt, draft, dock=True, danger=False, night=False, portcond=0.0):
    n_gt = max(0, math.ceil((gt - 1000) / 1000))
    n_dr = max(0, math.ceil(round((draft - 3.0) / 0.3, 6)))
    basic = base * (1 + 0.1 * n_gt + 0.1 * n_dr)
    s = basic
    if dock: s += 0.3 * basic
    if danger: s += 0.2 * basic
    if night: s += 0.5 * basic
    s += portcond * basic
    return s

def move_cost(gt, draft, danger, night, linesmen):
    """정박지 → 방파제 안 선석 → (출항) 한 번 왕복의 추가 비용."""
    pc = 0.35 if gt > 10000 else 0.0
    # 3단 목적지는 방파제 안 신항 선석 — 도선 구간 「No.1 P/S↔Ulsan South New Port」 기본료(항내사정 할증 항목 없음). 최종검수(2026-12-12) 수정
    p_in = pilotage(PILOT_BASE["PS1_SOUTHNEW"], gt, draft, True, danger, night, 0.0)
    p_out = pilotage(PILOT_BASE["PS1_SOUTHNEW"], gt, draft, True, danger, night, 0.0)
    hp = tug_set(gt) + ([4500] if gt >= 30000 else [])   # 울산항 항만시설 운영세칙 제38조의2 제3호 가목: 제5항로 3만GT 이상 예선 1척 이상 추가(4천마력급 이상) — 신항 진입 해당 여부 미확인이라 보수적으로 포함
    tugs = sum(TUG_HR[h] for h in hp) * (1.3 if (night or danger) else 1.0)
    return {"pilot": p_in + p_out, "pilotboat": 2 * PILOTBOAT, "tug": 2 * tugs, "linesmen": 2 * linesmen}

def berth_ext_cost(gt, hours, discount=0.7):
    """화물작업 뒤 자기 선석에서 급유하느라 늘어난 접안료(외항, 12h 초과분 기준)."""
    return (gt / 10) * 29.9 * hours * (1 - discount)

SHIPS = [
  {"id": "소형탱커 7.7천GT(벙커링 신청 중앙값)", "gt": 7675, "draft": 6.5, "danger": True, "usd_day": 11000},
  {"id": "MR탱커 3만GT(상위 25%)", "gt": 29289, "draft": 10.5, "danger": True, "usd_day": 23492},
  {"id": "PCTC 6만GT(친환경 연료 수요)", "gt": 60000, "draft": 9.5, "danger": False, "usd_day": 73300},
]

out = {"src": SRC, "assume": ASSUME, "rows": []}
for s in SHIPS:
    hr = s["usd_day"] * FX / 24
    for night in (False, True):
        for lm in (300_000, 1_000_000):
            m = move_cost(s["gt"], s["draft"], s["danger"], night, lm)
            tot = sum(m.values())
            out["rows"].append({
                "ship": s["id"], "night": night, "linesmen": lm,
                "move_total_krw": round(tot), **{k: round(v) for k, v in m.items()},
                "wait_cost_krw_per_h": round(hr),
                "breakeven_wait_h": round(tot / hr, 2),
                "berth_ext_6h_krw": round(berth_ext_cost(s["gt"], 6)),
            })
json.dump(out, open("cost_table.json", "w"), ensure_ascii=False, indent=1)
for r in out["rows"]:
    print(f"{r['ship'][:14]:14s} 야간={int(r['night'])} 줄잡이={r['linesmen']/1e6:.1f}M  이동비 {r['move_total_krw']/1e6:5.2f}M"
          f" (도선 {r['pilot']/1e6:.2f} 예선 {r['tug']/1e6:.2f})  대기 {r['wait_cost_krw_per_h']/1e6:.2f}M/h  손익분기 {r['breakeven_wait_h']:.1f}h  선석연장6h {r['berth_ext_6h_krw']:,}원")
