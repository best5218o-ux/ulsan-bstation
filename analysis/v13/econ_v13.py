"""v12 경제성 — 편익 = 요청→시작 대기 단축(①만 → ①또는②, v2/calc_wait.json, 6시간 작업) × 출항 지연분 × 수급선 일 용선료.
비용 = 0단계(위험성 평가·정박지 기준 계측·키트 시제·RTK 기준·계측 검증 연구) + 1단계(키트 2식·연동) + 예비비 + 운영비 + 2단계 사업자 안전평가."""
import json
W = json.load(open('calc_v7.json'))
r = 0.045; yrs = range(2027, 2037); fx = 1323
SW_DAY = 396307                     # KOSA 2025 적용 SW기술자 일평균임금
items = [('0단계 위험성 평가(LNG·메탄올·암모니아 정박지 STS, 기준 계측 위치·인허가)', 1.44, '울산항만공사 위험물 해상환적 위험성 평가 용역 추정가(2025)'),
         ('0단계 정박지 기준 계측 — 소형 파랑부이 2기(풍속계 포함), 1단계 끝까지 유지', 0.80, '기상청 파고부이 0.4억/조(구매계획 상한), 시판 하한 6,600달러'),
         ('0단계 벙커선 탑재 키트 시제 1식(메탄올·유류 공급선부터)', 0.19, '시판가 합계 약 7,300달러 + 설치'),
         ('0단계 RTK 기준 계측(양 선박 매니폴드, 4식)', 0.05, 'ZED-F9P 보드 259.95달러×4 + 안테나·설치(견적 전 상한)'),
         ('0단계 계측 검증 연구(키트↔RTK 정확도, 바람 그림자 보정, 선체 동요→파고 역산)', round(SW_DAY * 2 * 132 / 1e8, 2), 'SW기술자 일평균 396,307원 × 2인 × 132일'),
         ('1단계 키트 2식 추가(LNG·암모니아 공급선)', 0.38, '위와 같음'),
         ('1단계 판정 모듈 portWISE 연동', 0.50, '기존 항만대민정보서비스 유지관리 범위 우선, 초과분 상한')]
base = sum(v for _, v, _ in items)
items.append(('예비비 10%(선급 기술검토 수수료 견적 미확인분 포함)', round(base * 0.1, 2), '견적 전 항목 보정'))
capex = round(sum(v for _, v, _ in items), 2)
opex = 0.70
P2 = 1.44                           # 2단계 사업자 개별 안전평가(위험성 평가와 같은 규모 가정)
rate = dict(bulk=20000, pctc=63000, mix=41500)
def save(tag, k='b'):
    return round(W[tag][k]['wait1'] - W[tag][k]['wait2'], 1)
S = {'보수': dict(save=save('기본(ECMWF·MFWAM 원값)'), share=0.5, rate=rate['bulk'], n=8, start=2030, wind='예보 그대로'),
     '기준': dict(save=save('기본(ECMWF·MFWAM 원값)'), share=1.0, rate=rate['bulk'], n=24, start=2029, wind='예보 그대로'),
     '낙관': dict(save=save('바람+0.83'), share=1.0, rate=rate['mix'], n=48, start=2029, wind='+0.83m/s')}
def pv(fl): return sum(v / (1 + r) ** (y - 2027) for y, v in fl.items())
def per_op(s): return s['save'] * s['share'] / 24 * s['rate'] * fx / 1e8
def flows(s, n=None):
    n = s['n'] if n is None else n
    b = n * per_op(s)
    return {y: -(capex if y == 2027 else 0) - (opex if y >= 2028 else 0) - (P2 if y == s['start'] else 0) + (b if y >= s['start'] else 0) for y in yrs}
out = dict(items=items, capex=capex, opex=opex, p2=P2, r=r, fx=fx, rate=rate)
for k, s in S.items():
    n = 1
    while pv(flows(s, n)) < 0 and n < 2000:
        n += 1
    out[k] = dict(s, per_op=round(per_op(s), 3), benefit_per_year=round(s['n'] * per_op(s), 2), npv=round(pv(flows(s)), 2), breakeven_ops=n)
uniq = capex - 1.44
n=1
while True:
    s_=S['기준']; b_=n*per_op(s_); fl={y: -(uniq if y==2027 else 0)-(opex if y>=2028 else 0)-(P2 if y==s_['start'] else 0)+(b_ if y>=s_['start'] else 0) for y in yrs}
    if pv(fl)>=0 or n>2000: break
    n+=1
out['breakeven_uniq_기준']=n; out['uniq_capex']=round(uniq,2)
out['loss_cap'] = round(-pv({y: -(capex if y == 2027 else 0) - (opex if y == 2028 else 0) for y in yrs}), 2)   # 1단계 뒤 철수(2028까지 운영)
out['note'] = '대기 단축 = 요청 시각마다 6시간 작업 첫 시작까지 대기 평균의 차이(326일). 손실 상한 = 2단계가 열리지 않아 1단계(2028) 뒤 철수할 때'
json.dump(out, open('econ_v13.json', 'w'), ensure_ascii=False, indent=1)
print(json.dumps({k: out[k] for k in ('capex', 'loss_cap')}, ensure_ascii=False))
for k in S: print(k, out[k])
for it in items: print(it)
