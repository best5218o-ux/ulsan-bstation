"""v15 경제성(모델 없음). ② 효과 = calc_v9 B(② 주간 8m/s까지 확인) − A(①만)의 6시간 작업 대기 단축(예보 여유 DNV α 포함).
② 확인 선종군에만 적용. 지연 반영률 50%(기본)·100%(상한). 0단계: 공사 부담 + 사업자 현물(계측 전용 접현 세션). 확대: 공사 부담만(사업자 계류 평가는 사업자 법정 서류 — 공사 예산에서 제외)."""
import json
C = json.load(open(__import__('os').path.join(__import__('os').path.dirname(__import__('os').path.abspath(__file__)),'calc_v9.json')))
r = 0.045; yrs = range(2027, 2037); fx = 1323; SW = 396307; rate = 20000
p0 = [('정박지 기준 계측 — 소형 파랑부이 2기·풍속계(판단 기간 유지)', 0.80, '기상청 파고부이 0.4억/조(구매계획 상한)'),
      ('벙커선 탑재 키트 시제 1식(라이다·위성 컴퍼스·풍속계·엣지)', 0.19, '시판가 합계 약 7,300달러 + 설치'),
      ('검증 기준: 이동식 RTK·관성 단말 4대(벙커선 2·협조선 2, 위험구역 밖)', 0.10, 'ZED-F9P 259.95달러×4·관성센서·설치(견적 전 상한)'),
      ('판정 분석·보고(3시간 극치 통계, 구간별 가/불가/보류)', round(SW * 2 * 132 / 1e8, 2), 'SW기술자 일평균 396,307원×2인×132일')]
b0 = sum(v for _, v, _ in p0); p0.append(('예비비 10%', round(b0 * 0.1, 2), '견적 전 보정'))
cap0 = round(sum(v for _, v, _ in p0), 2); opex0 = 0.49
sess_n = 16; sess_cost = round(16300 * 0.5 * fx / 1e8 + 0.03 + 0.02, 3)   # 반일 운항비 상한 + 협조선 보상 + 통선·보조(가정)
inkind0 = round(sess_n * sess_cost, 2)
p2 = [('키트 2식 추가', 0.38, '시제와 같은 단가'), ('판정 portWISE 연동', 0.50, '유지관리 범위 우선, 초과분 상한')]
cap2 = round(sum(v for _, v, _ in p2), 2); opex2 = 0.70
def pv(fl): return sum(v / (1 + r) ** (y - 2027) for y, v in fl.items())
def save(tag): x = C[tag]; return round(x['A']['wait_a'] - x['B']['wait_a'], 1)
def per_op(sv, share): return sv * share / 24 * rate * fx / 1e8
def flows(n, sv, share, social, start=2029):
    c0 = cap0 + (inkind0 if social else 0)
    return {y: -(c0 if y == 2027 else 0) - (opex0 if y == 2028 else 0) - (cap2 if y == start else 0) - (opex2 if y >= start else 0) + (n * per_op(sv, share) if y >= start else 0) for y in yrs}
def be(sv, share, social):
    n = 1
    while pv(flows(n, sv, share, social)) < 0 and n < 5000: n += 1
    return n
loss_upa = round(-pv({y: -(cap0 if y == 2027 else 0) - (opex0 if y == 2028 else 0) for y in yrs}), 2)
out = dict(p0=p0, cap0=cap0, opex0=opex0, sess_n=sess_n, sess_cost=sess_cost, inkind0=inkind0, p2=p2, cap2=cap2, opex2=opex2, loss_upa=loss_upa,
           loss_social=round(loss_upa + inkind0, 2), rate=rate, scen={})
for tag in ('기본', '바람+0.83', '바람+1.5', '바람+2.1'):
    sv = save(tag)
    out['scen'][tag] = dict(save_alpha=sv, perop50=round(per_op(sv, .5), 3), perop100=round(per_op(sv, 1), 3),
        be_upa50=be(sv, .5, False), be_upa100=be(sv, 1, False), be_soc50=be(sv, .5, True), be_soc100=be(sv, 1, True),
        npv24_upa100=round(pv(flows(24, sv, 1, False)), 2), npv24_soc50=round(pv(flows(24, sv, .5, True)), 2))
json.dump(out, open(__import__('os').path.join(__import__('os').path.dirname(__import__('os').path.abspath(__file__)),'econ_v15.json'), 'w'), ensure_ascii=False, indent=1)
print(cap0, sess_cost, inkind0, cap2, loss_upa); [print(k, v) for k, v in out['scen'].items()]
