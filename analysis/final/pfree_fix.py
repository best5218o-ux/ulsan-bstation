"""이안 뒤 3시간 안에 같은 선석에 「새로」 접안하는 배가 없을 확률 — v2는 같은 선석의 동시 체류(겹침)를 음수 간격으로 세어 과소. 이안 시각 이후에 시작하는 체류만 본다."""
import json,datetime as dt,collections,sys,bisect
sys.path.insert(0,'analysis/slot')
from berth_class import classify
P=dt.datetime.fromisoformat
ST=[s for s in json.load(open('data_slot/stays.json')) if s['a'][:4]=='2025']
byf=collections.defaultdict(list)
for s in ST: byf[s['fac']].append((P(s['a']),P(s['b'])))
out={}
for cname,key in (('가','p_free_3h_ga'),('조건부','p_free_3h_cond')):
  ok=n=0
  for f,v in byf.items():
    if classify(f)['cls']!=cname: continue
    starts=sorted(a for a,b in v)
    for a,b in v:
      i=bisect.bisect_right(starts,b)
      n+=1; ok+= (i==len(starts) or (starts[i]-b).total_seconds()>=3*3600)
  out[key]=round(ok/n,3); out[key+'_n']=n
print(out); json.dump(out,open('analysis/final/pfree_fix.json','w'))
