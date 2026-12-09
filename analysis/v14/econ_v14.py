"""v14 측정 우선 경제성: 0단계(판단) 비용과, ②가 확인될 때만 쓰는 확대 비용을 나눈다.
편익 = 운영 흐름(DNV α 예보 여유) 대기 단축(①만 → ① 또는 ②) × 출항 지연분 × 일 용선료. calc_v8.json."""
import json
C = json.load(open('calc_v8.json'))
r = 0.045; yrs = range(2027, 2037); fx = 1323; SW = 396307
p0 = [('정박지 기준 계측 — 소형 파랑부이 2기·풍속계(판단 기간 유지)', 0.80, '기상청 파고부이 0.4억/조(구매계획 상한)'),
      ('벙커선 탑재 키트 시제 1식(라이다·위성 컴퍼스·풍속계·엣지)', 0.19, '시판가 합계 약 7,300달러 + 설치'),
      ('검증 기준 계측: 양 선박 RTK 2점 + 관성센서(롤·피치), 위험구역 밖', 0.10, 'ZED-F9P 259.95달러×4·관성센서·설치(견적 전 상한)'),
      ('계측 검증·② 판정 연구(키트↔RTK, 바람 그늘, 펜더 압축, 자체 모델 vs 資料2)', round(SW * 2 * 132 / 1e8, 2), 'SW기술자 일평균 396,307원×2인×132일')]
b0 = sum(v for _, v, _ in p0); p0.append(('예비비 10%(선급 기술검토 견적 미확인분)', round(b0 * 0.1, 2), '견적 전 보정'))
cap0 = round(sum(v for _, v, _ in p0), 2)
opex0 = 0.49                      # 부이 유지 0.21×2 + 키트 교정·통신 0.07 (판단 기간 2028)
p2 = [('키트 2식 추가', 0.38, '시제와 같은 단가'), ('판정 portWISE 연동', 0.50, '유지관리 범위 우선, 초과분 상한'), ('사업자 선종별 계류 안전성 평가', 1.44, '해수부 승인지침(2025.7) 계류 안전성 평가 — 위험성 평가 용역 규모 가정')]
cap2 = round(sum(v for _, v, _ in p2), 2); opex2 = 0.70
rate = 20000
def pv(fl): return sum(v / (1 + r) ** (y - 2027) for y, v in fl.items())
def save(tag, k='b', a=True): x = C[tag][k]; return round((x['waitA_a'] - x['waitB_a']) if a else (x['waitA'] - x['waitB']), 1)
def per_op(sv, share=1.0): return sv * share / 24 * rate * fx / 1e8
def fav_flows(n, sv, start=2029):
    return {y: -(cap0 if y == 2027 else 0) - (opex0 if y == 2028 else 0) - (cap2 if y == start else 0) - (opex2 if y >= start else 0) + (n * per_op(sv) if y >= start else 0) for y in yrs}
loss = round(-pv({y: -(cap0 if y == 2027 else 0) - (opex0 if y == 2028 else 0) for y in yrs}), 2)
out = dict(p0=p0, cap0=cap0, opex0=opex0, p2=p2, cap2=cap2, opex2=opex2, loss_if_no=loss, rate=rate, scen={})
for tag in ('기본', '바람+0.83', '바람+1.5'):
    sv = save(tag); n = 1
    while pv(fav_flows(n, sv)) < 0 and n < 2000: n += 1
    out['scen'][tag] = dict(save_alpha=sv, save_perfect=save(tag, a=False), per_op=round(per_op(sv), 3), breakeven=n,
                            npv24=round(pv(fav_flows(24, sv)), 2), npv48=round(pv(fav_flows(48, sv)), 2))
json.dump(out, open('econ_v14.json', 'w'), ensure_ascii=False, indent=1)
print(cap0, cap2, loss); [print(k, v) for k, v in out['scen'].items()]
