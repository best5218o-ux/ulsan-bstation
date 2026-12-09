"""v12: 일본 2025.3 최종 가이드라인(제3회 개정 p.16) 원문 구조 — 이송 한계 ①(5m/s·1.0m) 또는 ②(실측 상대동요 허용 범위 내).
접현: 5m/s(주야), 숙련(1.10) 후 주간 8m/s. 시작=접현 조건 AND (①or②), 지속=(①or②). 특보 대리: 풍속 14m/s 또는 파고 3m 이상이면 불가.
입력: ECMWF·MFWAM + 운영 판정과 같은 보정(바람 +0.83m/s, 파고 ×0.92) = 기본값. 민감도: 보정 없음, 파 주기 ×1.29(Tp 가정), 허용치 ±25%."""
import json, numpy as np, pandas as pd
exec(open('calc_v4.py').read().split("# 상대동요(선종별")[0])
import motion
def mok(ws, hsv, tmf=1.0, lim=1.0):
    out={}
    for k in 'bgp':
        ok=np.ones(len(ws),bool)
        for load in ('0.65','0.4'):
            P=motion.pair(k,load)
            for i in range(len(ws)):
                if not ok[i]: continue
                r=P.response(float(hsv[i]),float(tm[i]*tmf),float(wdir[i]),float(wd[i]),float(ws[i]))
                if r and (r[0]>motion.LIMIT_SURGE*lim or r[1]>motion.LIMIT_SWAY*lim): ok[i]=False
        out[k]=ok
    return out
def run(ws,hsv,mo,skilled=False,kit=True):
    storm=(ws>=14)|(hsv>=3)
    c1=(ws<=5)&(hsv<=1.0)
    res={}
    for k,m in mo.items():
        cont=(c1|m)&~storm
        app=((ws<=5)|(skilled&day&(ws<=8)))&(cont if kit else (c1&~storm))
        ok=np.zeros(len(ws),bool); live=False
        for i in range(len(ws)):
            if not cont[i]: live=False
            elif not live and app[i]: live=True
            ok[i]=live
        res[k]=ok
    return c1&~storm, res
def d12(ok):
    S=set();run=0
    for t,v in zip(idx,ok):
        run=run+1 if v else 0
        if run>=12:S.add(t.date())
    return len(S),[sum(1 for d in S if d.month==m) for m in range(1,12)]
ann=365/326
out={'note':'시간은 326일 값, ann=연환산 배율','ann':round(ann,4)}
cases={'기본(ECMWF 그대로·파고×0.92)':(ws0,hs*0.92,1.0,1.0),'바람+0.83':(ws0+0.83,hs*0.92,1.0,1.0),'바람+1.5':(ws0+1.5,hs*0.92,1.0,1.0),'파고 보정 없음':(ws0,hs,1.0,1.0),'파주기×1.29':(ws0,hs*0.92,1.29,1.0),'허용치−25%':(ws0,hs*0.92,1.0,0.75),'허용치+25%':(ws0,hs*0.92,1.0,1.25)}
for tag,(w,h,tf,lim) in cases.items():
    w=np.maximum(w,0); mo=mok(w,h,tf,lim)
    c1,r=run(w,h,mo); _,rs=run(w,h,mo,True); _,rn=run(w,h,mo,kit=False)
    # ①만 규칙의 「작업」 = ① 상태에서 시작·지속(접현 5m/s 포함)
    o1=np.zeros(len(w),bool); live=False
    for i in range(len(w)):
        if not c1[i]: live=False
        elif not live and w[i]<=5: live=True
        o1[i]=live
    o=dict(only1=int(c1.sum()), only1_work=int(o1.sum()), only1_days=d12(o1))
    for k in 'bgp':
        o[k]=dict(or2=int(r[k].sum()), or2_skilled=int(rs[k].sum()), or2_nokit=int(rn[k].sum()), days=d12(r[k]), days_sk=d12(rs[k]), days_nokit=d12(rn[k]), c1_motion_exceed=int((c1&~mo[k]).sum()))
    out[tag]=o; print(tag, json.dumps(o,ensure_ascii=False)[:600],flush=True)
json.dump(out,open('calc_v6.json','w'),ensure_ascii=False,indent=1)
