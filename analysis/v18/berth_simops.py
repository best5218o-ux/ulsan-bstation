import json,collections,datetime as dt
D='/home/claude/upabunker/data_slot/'
N=json.load(open(D+'nvgt_full.json'));B=json.load(open(D+'nvgt_bunkerers.json'))
bk=set(k for k in B if not k.startswith('_'))
T=lambda s:dt.datetime.strptime(s[:12],'%Y%m%d%H%M')
nm=lambda f:(f or '').replace(' ','')
S=collections.defaultdict(list)
for cs,evs in N.items():
  if cs.startswith('_') or cs in bk or not isinstance(evs,list): continue
  L=sorted([e for e in evs if e.get('t')],key=lambda e:e['t'])
  for i,e in enumerate(L):
    if e['ev']=='접안' and not nm(e.get('fac')).startswith('정박지'):
      nx=next((f for f in L[i+1:] if f['ev'] in('이안','출항','접안','투묘') ),None)
      if nx and nx['ev'] in ('이안','출항'):
        # 이 이안 뒤 출항(다른 선석 접안 없이)인지
        after=L[L.index(nx)+1:]
        dep=not any(x['ev']=='접안' for x in after[:3])
        S[nm(e['fac'])].append((T(e['t']),T(nx['t']),cs,dep))
gaps=[];ev_kinds=collections.Counter();nvis=0;single=0
for cs in bk:
  L=sorted([e for e in B[cs] if isinstance(e,dict) and e.get('t')],key=lambda e:e['t'])
  for i,e in enumerate(L):
    ev_kinds[e['ev']]+=1
    if e['ev']=='접안' and not nm(e.get('fac')).startswith('정박지'):
      nx=next((f for f in L[i+1:] if f['ev'] in('이안','출항','접안','투묘')),None)
      if not nx: continue
      a,b=T(e['t']),T(nx['t']);nvis+=1
      cand=[x for x in S.get(nm(e['fac']),[]) if x[0]<b and x[1]>a]
      if len(cand)!=1: continue
      x=cand[0];single+=1
      gaps.append(dict(gap_h=(x[1]-b).total_seconds()/3600,dur_h=(b-a).total_seconds()/3600,start_after_berth_h=(a-x[0]).total_seconds()/3600,dep=x[3]))
import statistics as st
g=[r for r in gaps if r['dep']]
def frac(th): return round(sum(1 for r in g if r['gap_h']>=th)/len(g),3)
out=dict(barge_berth_visits=nvis,single_pairs=single,departing_pairs=len(g),median_dur_h=round(st.median(r['dur_h'] for r in g),2),median_gap_h=round(st.median(r['gap_h'] for r in g),2),
 share_end_ge1h_before_unberth=frac(1),share_ge2h=frac(2),share_ge0_5h=frac(0.5),share_barge_left_after_unberth=round(sum(1 for r in g if r['gap_h']<0)/len(g),3),
 note='급유선 선석 접안 구간이 화물선 1척과만 겹친 경우. gap=화물선 이안 시각-급유선 이안 시각. gap>=1h면 하역 중 급유를 끝낸 것으로 봄(대리)')
print(json.dumps(out,ensure_ascii=False,indent=1)); print(ev_kinds.most_common(8))
json.dump(out,open('/home/claude/upabunker/analysis/final/berth_simops.json','w'),ensure_ascii=False)
