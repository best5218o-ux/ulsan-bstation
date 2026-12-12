"""급유선이 정박지에 머문 시간에 같은 정박지에 투묘해 있던 화물선의 항차 단계로, 정박지 급유가 출항 전·입항 전·통과 중 어느 것인지 직접 잰다."""
import json,collections,datetime as dt,sys
D='/home/claude/upabunker/data_slot/'
N=json.load(open(D+'nvgt_full.json'));B=json.load(open(D+'nvgt_bunkerers.json'))
bk=set(k for k in B if not k.startswith('_'))
T=lambda s:dt.datetime.strptime(s[:12],'%Y%m%d%H%M')
# 화물선 정박지 구간
A=collections.defaultdict(list)  # anch -> [(a,b,cs,stage)]
for cs,evs in N.items():
  if cs.startswith('_') or cs in bk or not isinstance(evs,list): continue
  byv=collections.defaultdict(list)
  for e in evs:
    if e.get('t'): byv[(e['yr'],e['vyg'])].append(e)
  for v,L in byv.items():
    L.sort(key=lambda e:e['t'])
    for i,e in enumerate(L):
      if e['ev']=='투묘' and (e.get('fac') or '').startswith('정박지'):
        end=None
        for f in L[i+1:]:
          if f['ev'] in ('양묘','출항','접안','이안','투묘'): end=f;break
        if not end: continue
        before=any(x['ev'] in('접안','이안') for x in L[:i])
        after=any(x['ev']=='접안' for x in L[i+1:])
        stage='출항전' if before and not after else ('입항대기' if after and not before else ('사이' if before and after else '통과·기타'))
        A[e['fac'].replace(' ','')].append((T(e['t']),T(end['t']),cs,stage))
# 급유선 정박지 체류
res=collections.Counter();nmatch=0;nvis=0;w=collections.Counter()
for cs in bk:
  L=sorted([e for e in B[cs] if isinstance(e,dict) and e.get('t')],key=lambda e:e['t'])
  for i,e in enumerate(L):
    if e['ev']=='투묘' and (e.get('fac') or '').startswith('정박지'):
      nx=next((f for f in L[i+1:] if f['ev'] in ('양묘','출항','접안','이안','투묘')),None)
      if not nx: continue
      a,b=T(e['t']),T(nx['t']);nvis+=1
      cand=[x for x in A.get(e['fac'].replace(' ',''),[]) if x[0]<b and x[1]>a]
      if not cand: res['짝 없음']+=1;continue
      nmatch+=1
      for x in cand: w[x[3]]+=1/len(cand)
tot=sum(w.values())
out=dict(bunker_visits=nvis,matched=nmatch,unmatched=res['짝 없음'],stage_share={k:round(v/tot,3) for k,v in w.items()})
print(json.dumps(out,ensure_ascii=False))
json.dump(out,open('/home/claude/upabunker/analysis/final/anch_type.json','w'),ensure_ascii=False)
