import csv,json,re,sys
import os
D=os.environ.get('GEO_DIR','data_geo/')
base=json.load(open('ops/slot/base.json'))
def rd(f,enc='utf-8-sig'): return list(csv.DictReader(open(D+f,encoding=enc)))
berths=rd('berth.csv'); anch=rd('anch.csv'); route=rd('route_u.csv'); rep=rd('report.csv')
n=lambda s:re.sub(r'[\s\-/]','',s).upper()
off={n(r['부두명']):r for r in berths}
# 수동 대응(공식 부두명 ↔ 입출항 시설명)
MAN={'OTK부두':'OTK1부두','S-OIL1부두':'S-Oil 1부두','S-OIL2부두':'S-Oil 2부두','S-OIL3부두':'S-Oil 3부두','S-OIL4부두':'S-Oil 4부두',
 '엘에스니꼬신항부두':'LS MNM 신항부두','신항컨테이너부두':'신항컨부두','현대오일터미널신항부두':'현대오일터미널 신항1부두',
 '신항부두작업장':'작업 및 관리부두','용연부두':'용연부두','신항남방파제T/S부두':'신항남방파제 T/S부두','신항북방파제T/S부두':'신항북방파제 T/S부두','달포부두':'달포부두','미포부두':'미포부두','석탄부두':'석탄부두','일반부두':'일반부두','자동차부두':'자동차부두','염포부두':'염포부두','2부두':'2부두'}
def key(fac):
  f=re.sub(r'\s*\(.*\)$','',fac); f=re.sub(r'\s*0?\d{1,2}$','',f) if re.search(r'\s0?\d{1,2}$|부두0\d$',f) else f
  f=re.sub(r'부두0\d$','부두',f)
  return f.strip()
out=[];miss=[]
for b in base['berths']:
  k=key(b['fac']); cand=MAN.get(k,k); r=off.get(n(cand))
  if not r and re.match(r'^\d부두',b['fac']): r=off.get(n(b['fac'][:3]))
  if not r and b['fac'].startswith('용잠부두'): r=off.get(n('용잠%d부두'%int(b['fac'][-1])))
  if not r: miss.append(b['fac']); continue
  out.append({'fac':b['fac'],'pier':r['부두명'],'lat':float(r['위도']),'lon':float(r['경도']),'cls':b['cls'],'slot':b['slot'],'occ':b['occ'],'zone':b['zone']})
print('matched',len(out),'miss',miss,file=sys.stderr)
# 정박지: 이름별 점(파일 순서), M은 볼록껍질
from collections import OrderedDict
g=OrderedDict()
for r in anch:
  if r['위도']: g.setdefault((r['정박지명'],r['정박지타입']),[]).append((float(r['경도']),float(r['위도'])))
def hull(p):
  p=sorted(set(p))
  if len(p)<3:return p
  cr=lambda o,a,b:(a[0]-o[0])*(b[1]-o[1])-(a[1]-o[1])*(b[0]-o[0])
  lo=[];up=[]
  for q in p:
    while len(lo)>=2 and cr(lo[-2],lo[-1],q)<=0: lo.pop()
    lo.append(q)
  for q in reversed(p):
    while len(up)>=2 and cr(up[-2],up[-1],q)<=0: up.pop()
    up.append(q)
  return lo[:-1]+up[:-1]
A=[]
for (nm_,ty),pts in g.items():
  if ty=='POLYGON':
    ring=hull(pts) if nm_.startswith('M') else pts; ring=ring+[ring[0]]
    A.append({'type':'Feature','properties':{'name':nm_,'kind':'anch'},'geometry':{'type':'Polygon','coordinates':[ring]}})
  else:
    A.append({'type':'Feature','properties':{'name':nm_,'kind':'bunker' if ty=='BUNKER_RING' else 'circle'},'geometry':{'type':'Point','coordinates':list(pts[0])}})
# 항로: 이름+인덱스 재시작마다 선 분리, 인덱스 0은 라벨점
R=[];cur=None
for r in route:
  i=int(r['인덱스']);p=[float(r['경도']),float(r['위도'])]
  if i==0: R.append({'type':'Feature','properties':{'name':r['항로명'],'kind':'routeLabel'},'geometry':{'type':'Point','coordinates':p}});cur=None;continue
  if cur is None or cur['properties']['name']!=r['항로명'] or i==1:
    cur={'type':'Feature','properties':{'name':r['항로명'],'kind':'route'},'geometry':{'type':'LineString','coordinates':[]}};R.append(cur)
  cur['geometry']['coordinates'].append(p)
P=OrderedDict()
for r in rep: P.setdefault(r['보고선명'],[]).append([float(r['경도']),float(r['위도'])])
for k,v in P.items(): R.append({'type':'Feature','properties':{'name':k,'kind':'report'},'geometry':{'type':'LineString','coordinates':v}})
piers=[{'pier':r['부두명'],'lat':float(r['위도']),'lon':float(r['경도']),'port':r['항구명'],'cargo':r['취급화물']} for r in berths]
geo={'piers':piers,'src':'울산항만공사 부두위치정보(15155218)·정박지정보(15155214)·경로정보(15167660)·보고선위치정보(15155211), 공공데이터포털 2026-12-12 내려받음',
 'berths':out,'sea':{'type':'FeatureCollection','features':A+R}}
json.dump(geo,open('ops/slot/geo.json','w'),ensure_ascii=False,separators=(',',':'))
print('anch',len(A),'route',len(R))
