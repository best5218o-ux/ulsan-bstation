"""v16 안전 중심: 공사 비용만. 편익은 금액으로 내지 않고(사고 비용 근거 없음) 무엇을 사는지로 비교."""
import json
SW = 396307
p = [('정박지 소형 파랑부이 2기 + 부이 풍속계(VTS 지정 지점)', 0.80, '기상청 파고부이 0.4억/조(구매계획 상한)'),
     ('판정 운영·검증: 사업자 기준 입력, 실측으로 예보 보정, 실제 작업 대조', round(SW * 1 * 132 / 1e8, 2), 'SW기술자 일평균 396,307원×1인×132일'),
     ('portWISE 「벙커링정박지 신청」에 판정 한 단계 연동', 0.50, '유지관리 범위 우선, 초과분 상한')]
b = sum(v for _, v, _ in p); p.append(('예비비 10%', round(b * 0.1, 2), '견적 전 보정'))
cap = round(sum(v for _, v, _ in p), 2); opex = 0.28
alt = [('6m 해양기상부이 1기(정박구역 상설)', 6.0, '기상청 구매계획 — 대형선 선회권 충돌 위험'), ('B-STATION(부이 2기 + 판정·연동)', cap, '연 운영비 ' + str(opex) + '억(부이 유지 0.21·통신 0.07)')]
out = dict(p=p, cap=cap, opex=opex, alt=alt)
json.dump(out, open('econ_v16.json', 'w'), ensure_ascii=False, indent=1); print(out)
