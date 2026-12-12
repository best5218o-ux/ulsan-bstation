import json,collections,datetime as dt,statistics as st
D='/home/claude/upabunker/data_slot/'
N=json.load(open(D+'nvgt_full.json'));B=json.load(open(D+'nvgt_bunkerers.json'))
bk=set(k for k in B if not k.startswith('_'))
T=lambda s:dt.datetime.strptime(s[:12],'%Y%m%d%H%M')
A=collections.defaultdict(list)
for cs,evs in N.items():
  if cs.startswith('_') or cs in bk or not isinstance(evs,list): continue
  byv=collections.defaultdict(list)
  for e in evs:
    if e.get('t'): byv[(e['yr'],e['vyg'])].append(e)
  for v,L in byv.items():
    L.sort(key=lambda e:e['t'])
    for i,e in enumerate(L):
      if e['ev']=='투묘' and (e.get('fac') or '').startswith('정박지'):
        end=next((f for f in L[i+1:] if f['ev'] in ('양묘','출항','접안','이안','투묘')),None)
        if not end: continue
        before=any(x['ev'] in('접안','이안') for x in L[:i]); after=any(x['ev']=='접안' for x in L[i+1:])
        if before and not after:
          # 직전 이안 시각
          prv=[x for x in L[:i] if x['ev'] in ('이안','접안') and x.get('fac')]
          un=max((T(x['t']) for x in L[:i] if x['ev']=='이안'),default=None)
          A[e['fac'].replace(' ','')].append((T(e['t']),T(end['t']),cs,un,(prv[-1]['fac'] if prv else None)))
R=[]
for cs in bk:
  L=sorted([e for e in B[cs] if isinstance(e,dict) and e.get('t')],key=lambda e:e['t'])
  for i,e in enumerate(L):
    if e['ev']=='투묘' and (e.get('fac') or '').startswith('정박지'):
      nx=next((f for f in L[i+1:] if f['ev'] in ('양묘','출항','접안','이안','투묘')),None)
      if not nx: continue
      a,b=T(e['t']),T(nx['t'])
      cand=[x for x in A.get(e['fac'].replace(' ',''),[]) if x[0]<b and x[1]>a]
      if len(cand)!=1: continue
      x=cand[0]
      R.append(dict(cs=x[2],prev=x[4],ship_stay=(x[1]-x[0]).total_seconds()/3600,barge=(b-a).total_seconds()/3600,wait_before=(a-x[0]).total_seconds()/3600,wait_after=(x[1]-b).total_seconds()/3600,transit=((x[0]-x[3]).total_seconds()/3600 if x[3] else None)))
m=lambda k:round(st.median([r[k] for r in R if r[k] is not None]),2)
q=lambda k,p:round(sorted(r[k] for r in R if r[k] is not None)[int(p*len(R))],2)
out=dict(n=len(R),ship_stay_med=m('ship_stay'),barge_med=m('barge'),wait_before_med=m('wait_before'),wait_after_med=m('wait_after'),unberth_to_anchor_med=m('transit'),
 nonbunker_time_med=round(st.median(r['ship_stay']-r['barge'] for r in R),2),nonbunker_p25=round(sorted(r['ship_stay']-r['barge'] for r in R)[len(R)//4],2),nonbunker_p75=round(sorted(r['ship_stay']-r['barge'] for r in R)[3*len(R)//4],2),
 note='출항 전 정박지 투묘 화물선 중 급유선 1척과만 겹친 짝. 비급유 시간 = 화물선 정박 시간 - 급유선 체류 시간(대기·준비)')
print(json.dumps(out,ensure_ascii=False,indent=1))
json.dump(out,open('/home/claude/upabunker/analysis/final/anch_time.json','w'),ensure_ascii=False)

# 급유 때문에 들른 몫(p_bind) — 정의 두 가지, 화물선 단위 묶음 부트스트랩 95% 구간
import random,sys as _s,re
_s.path.insert(0,'/home/claude/upabunker/analysis/slot'); from berth_class import classify
def pb(rs,two=False): return sum(1 for r in rs if r['wait_after']<=2 and (not two or r['wait_before']<=2))/len(rs)
by=collections.defaultdict(list)
for r in R: by[r['cs']].append(r)
keys=list(by); random.seed(20261212)
def boot(two):
  v=[]
  for _ in range(2000):
    rs=[r for k in (random.choice(keys) for _ in keys) for r in by[k]]
    v.append(pb(rs,two))
  v.sort(); return round(v[50],3),round(v[1950],3)
bound=[r for r in R if r['wait_after']<=2]
comp=collections.Counter((classify(r['prev'])['cls'] if r['prev'] else '미상') for r in bound)
out.update(p_bind=round(pb(R),3),p_bind_ci=boot(False),p_bind_two=round(pb(R,True),3),p_bind_two_ci=boot(True),
  n_cargo_ships=len(keys),bound_prev_berth=dict(comp),
  note2='p_bind = 급유선이 떠나고 2h 안에 본선도 출항한 비율. two = 본선 투묘 뒤 2h 안에 급유선 도착 조건 추가. 구간은 화물선 단위 묶음 부트스트랩 2,000회')
print(json.dumps({k:out[k] for k in ('p_bind','p_bind_ci','p_bind_two','p_bind_two_ci','n_cargo_ships','bound_prev_berth')},ensure_ascii=False))
json.dump(out,open('/home/claude/upabunker/analysis/final/anch_time.json','w'),ensure_ascii=False)
