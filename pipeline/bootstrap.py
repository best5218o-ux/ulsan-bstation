"""검증 기초자료: 간절곶 파고부이·울산 부이·등표 지난 N일 시간별 실측을 받아 아카이브에 넣는다(1회성, 병렬)."""
import concurrent.futures as cf, datetime as dt, json, os, sys
import sources as S

DAYS = int(sys.argv[1]) if len(sys.argv) > 1 else 30
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'ops', 'data', 'archive', 'obs_hourly.json')
hub = S._key('KMA_APIHUB_KEY', '/home/claude/.kmak')
db = json.load(open(OUT)) if os.path.exists(OUT) else {}
end = S.now_kst().replace(minute=0, second=0, microsecond=0)
ts = [end - dt.timedelta(hours=h) for h in range(DAYS * 24 + 1)]
ts = [t for t in ts if t.strftime('%Y-%m-%dT%H:00') not in db]
def one(t):
    d, st = S.kma_sea_obs(hub, t.strftime('%Y%m%d%H%M'))
    return t, d
done = 0
with cf.ThreadPoolExecutor(6) as ex:
    for t, d in ex.map(one, ts):
        if d:
            db[t.strftime('%Y-%m-%dT%H:00')] = {s: {f: v[f] for f in ('t', 'hs', 'ws', 'wd', 'gust') if v.get(f) is not None} for s, v in d.items()}
        done += 1
        if done % 48 == 0:
            json.dump(db, open(OUT, 'w'), separators=(',', ':')); print(done, len(ts), flush=True)
json.dump(db, open(OUT, 'w'), separators=(',', ':'))
print('done', len(db))
