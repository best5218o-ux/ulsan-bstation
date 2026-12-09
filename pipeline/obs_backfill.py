"""API허브 해양관측(sea_obs) 과거 시간 실측을 obs_hourly.json 에 채운다(간절곶 파고부이·울산 조위관측소 등 BUOYS). 이미 있는 시각은 건너뛴다."""
import concurrent.futures as cf, datetime as dt, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sources as S  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
P = os.path.join(ROOT, 'ops', 'data', 'archive', 'obs_hourly.json')


def main(days=100):
    hub = S._key('KMA_APIHUB_KEY', '/home/claude/.kmak')
    db = json.load(open(P)) if os.path.exists(P) else {}
    now = S.now_kst().replace(minute=0, second=0, microsecond=0)
    want = []
    for i in range(1, days * 24):
        t = now - dt.timedelta(hours=i)
        k = t.strftime('%Y-%m-%dT%H:00')
        if not ('22483' in db.get(k, {}) and '695851' in db.get(k, {})):
            want.append(t)

    def one(t):
        d, st = S.kma_sea_obs(hub, t.strftime('%Y%m%d%H%M'))
        return t, d
    got = 0
    with cf.ThreadPoolExecutor(8) as ex:
        for t, d in ex.map(one, want):
            if not d:
                continue
            k = t.strftime('%Y-%m-%dT%H:00')
            for sid, v in d.items():
                if v['t'][:13] + ':00' == k:
                    db.setdefault(k, {})[sid] = {f: v[f] for f in ('t', 'hs', 'ws', 'wd', 'gust') if v.get(f) is not None}
            got += 1
    json.dump(db, open(P, 'w'), ensure_ascii=False, separators=(',', ':'))
    print(f'요청 {len(want)}시간 · 응답 {got}')


if __name__ == '__main__':
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 100)
