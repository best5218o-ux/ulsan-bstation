"""v15 측정 우선 · 모델 없이 계산.
② 상한 = 資料3-1(令和7.3) 「錨地接舷条件まで」: 주간·숙련 8m/s, 그 외 5m/s, 파고 1.0m. (12m/s 해석 폐기)
A = ①만(현행 확정). B = ②가 실측으로 확인됐을 때(5~8m/s 주간 구간이 열림). B8 = 8m/s 주야(資料3-1 문장 그대로 상한) 참고.
표본: 이송(6h) 뒤 호스 분리·접현 유지 상태로 최대 S시간 더 머물 때 5~8m/s·파고 1.0m 이하 연속 3시간 창 수."""
import json, os, numpy as np, pandas as pd
D = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'v12')
def load(f, keys):
    h = json.load(open(os.path.join(D, f)))['hourly']
    df = pd.DataFrame({k: h[k] for k in ['time'] + keys}); df['time'] = pd.to_datetime(df.time)
    return df.set_index('time')
H = load('m_35.415.json', ['wave_height', 'wave_direction', 'wave_period']).join(load('w_b31.json', ['wind_speed_10m', 'wind_direction_10m'])).dropna()
idx = H.index; day = (idx.hour >= 6) & (idx.hour < 18); hs = H.wave_height.values; ws0 = H.wind_speed_10m.values
def d12(ok):
    S=set();r=0
    for t,v in zip(idx,ok):
        r=r+1 if v else 0
        if r>=12:S.add(t.date())
    return len(S)
def run(ws,h,mode,alpha=False,hs1=1.0):
    storm=(ws>=14)|(h>=3)
    c1=(ws<=5)&(h<=hs1)
    if mode=='A': c2=np.zeros(len(ws),bool)
    elif mode=='B': c2=(h<=1.0)&(((ws<=8)&day)|(ws<=5))
    elif mode=='B8': c2=(h<=1.0)&(ws<=8)
    cont=(c1|c2)&~storm
    wa,ha=(ws/0.80,h/0.74) if alpha else (ws,h)
    skilled = mode!='A'
    app=((wa<=5)|(skilled&day&(wa<=8)))&(ha<1.0)&cont
    n=len(ws);st=np.zeros(n,bool);live=False
    for i in range(n):
        if not cont[i]: live=False
        elif not live and app[i]: live=True
        st[i]=live
    rl=np.zeros(n+1,int)
    for i in range(n-1,-1,-1): rl[i]=rl[i+1]+1 if cont[i] else 0
    ok=app&(rl[:n]>=6);nx=np.full(n+1,-1)
    for i in range(n-1,-1,-1): nx[i]=i if ok[i] else nx[i+1]
    w=np.array([nx[i]-i if nx[i]>=0 else np.nan for i in range(n)],float)
    return st,w
def samples(ws,h,stay):
    """① 조건에서 6h 이송을 시작할 수 있는 시각마다: 이송 6h 동안 + 이후 stay시간 접현 유지 중
    5<ws<=8·h<=1.0(주간) 연속 3h 창이 생기는 확률, 창 개수 기대값. 접현 유지는 이현 조건(12m/s·1.0m) 밖이면 종료."""
    band=(ws>5)&(ws<=8)&(h<=1.0)&day
    unb=(ws<=12)&(h<=1.0)
    c1=(ws<=5)&(h<=1.0); starts=[]
    rl=np.zeros(len(ws)+1,int)
    for i in range(len(ws)-1,-1,-1): rl[i]=rl[i+1]+1 if c1[i] else 0
    for i in range(len(ws)-6-stay):
        if not(c1[i] and ws[i]<=5 and h[i]<1.0 and rl[i]>=1): continue
        # 이송: ① 유지되는 동안. ① 깨지면 이송 정지·접현 유지(이현 조건 안)
        j=i;cnt=0;run3=0;wins=0
        end=i+6+stay
        while j<end and j<len(ws) and unb[j]:
            run3=run3+1 if band[j] else 0
            if run3==3: wins+=1; run3=0
            j+=1
        starts.append(wins)
    s=np.array(starts); return dict(p_any=round(float((s>0).mean()),3), mean_wins=round(float(s.mean()),3), n_starts=len(s))
out={'rule':'② 상한=錨地接舷条件(주간 숙련 8m/s, 그 외 5m/s)·파고 1.0m — 資料3-1','ann':round(365/326,4)}
for tag,dw in {'기본':0,'바람+0.83':0.83,'바람+1.5':1.5,'바람+2.1':2.14}.items():
    w=np.maximum(ws0+dw,0)
    o={}
    for m in ('A','B','B8'):
        s,wt=run(w,hs,m); _,wa=run(w,hs,m,alpha=True)
        o[m]=dict(hours=int(s.sum()),days12=d12(s),wait=round(float(np.nanmean(wt)),1),wait_a=round(float(np.nanmean(wa)),1))
    sT,_=run(w,hs,'A',hs1=0.5); o['A_thin']=int(sT.sum())
    o['band_day']=int(((w>5)&(w<=8)&(hs<=1.0)&day).sum()); o['band_all']=int(((w>5)&(w<=8)&(hs<=1.0)).sum())
    import collections
    def daysbin(lo,hi,need):
        b=(w>lo)&(w<=hi)&(hs<1.0)&day; best=collections.defaultdict(int); r=0; prev=None
        for t,v in zip(idx,b):
            d=t.date()
            if d!=prev: r=0; prev=d
            r=r+1 if v else 0; best[d]=max(best[d],r)
        return sum(1 for v in best.values() if v>=need)
    o['sess_days']=dict(band6=daysbin(5,8,6),lo3=daysbin(5,6.5,3),hi3=daysbin(6.5,8,3))
    o['samp']={st:samples(w,hs,st) for st in (0,6,12)}
    out[tag]=o; print(tag,json.dumps(o,ensure_ascii=False),flush=True)
json.dump(out,open(os.path.join(os.path.dirname(os.path.abspath(__file__)),'calc_v9.json'),'w'),ensure_ascii=False,indent=1)
