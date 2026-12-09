"""바람 기준 실측의 대표성 점검 → ops/data/train/wind_repr.json
항내 울산 조위관측소(기상청 해상관측 N형 695851, 35.5006N 129.3894E)를 외해 울산 해양기상부이(22189, 35.345N 129.841E)와
같은 시각에 비교한다. 정박지(B1~B3, 해안에서 4.7~12.7km)는 둘 사이에 있으므로, 항내 값은 정박지 바람의 하한, 외해 부이는 상한 쪽 참고값이다.
"""
import json, os, statistics as st
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
OBS = os.path.join(ROOT, 'ops', 'data', 'archive', 'obs_hourly.json')
OUT = os.path.join(ROOT, 'ops', 'data', 'train', 'wind_repr.json')
NM = ['북', '북동', '동', '남동', '남', '남서', '서', '북서']


def main():
    d = json.load(open(OBS))
    ks = sorted(d)
    rows = [(v['22189']['ws'], v['695851']['ws'], v['22189'].get('wd')) for k, v in d.items()
            if '22189' in v and '695851' in v and v['22189'].get('ws') is not None and v['695851'].get('ws') is not None and v['22189'].get('wd') is not None]
    sec = lambda a: int(((a + 22.5) % 360) // 45)
    by = []
    for s in range(8):
        r = [x for x in rows if sec(x[2]) == s]
        if not r:
            continue
        e = sum(x[0] > 5 for x in r)
        by.append(dict(dir=NM[s], n=len(r), off=round(st.mean(x[0] for x in r), 2), har=round(st.mean(x[1] for x in r), 2),
                       ratio=round(sum(x[1] for x in r) / sum(x[0] for x in r), 2), off_gt5=e,
                       har_also_gt5=round(sum(x[0] > 5 and x[1] > 5 for x in r) / e, 2) if e else None))
    e = sum(x[0] > 5 for x in rows)
    out = dict(period=[ks[0], ks[-1]], n=len(rows), off_mean=round(st.mean(x[0] for x in rows), 2), har_mean=round(st.mean(x[1] for x in rows), 2),
               ratio=round(sum(x[1] for x in rows) / sum(x[0] for x in rows), 2), off_gt5=e,
               har_also_gt5=round(sum(x[0] > 5 and x[1] > 5 for x in rows) / e, 2), by_dir=by,
               note='항내 조위관측소는 외해 부이 바람의 약 0.4배, 외해 5m/s 초과 시간의 12%만 항내에서도 5m/s 초과. 정박지 대표 바람 실측이 없다 → 0단계 정박지 기준 계측으로 메운다. 운영 판정은 항내 실측으로 예보를 낮추지 않는다(올리는 쪽만).')
    json.dump(out, open(OUT, 'w'), ensure_ascii=False, indent=1)
    print(json.dumps({k: out[k] for k in ('period', 'n', 'off_mean', 'har_mean', 'ratio', 'off_gt5', 'har_also_gt5')}, ensure_ascii=False))


if __name__ == '__main__':
    main()
