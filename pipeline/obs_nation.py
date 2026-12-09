"""전국 해양관측소(API허브 sea_obs 전 지점) 시간 실측 — 전국 통합 학습용.
결과: ops/data/train/obs_nation.json = {meta:{sid:{name,type,lat,lon}}, time:[...], hs:{sid:[..]}, ws:{sid:[..]}, wd:{sid:[..]}}"""
import concurrent.futures as cf, datetime as dt, json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sources as S  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
OUT = os.path.join(ROOT, 'ops', 'data', 'train', 'obs_nation.json')


def fetch_hour(hub, t):
    for k in range(3):
        try:
            time.sleep(0.2 * k)
            txt = S._get('https://apihub.kma.go.kr/api/typ01/url/sea_obs.php', dict(stn=0, help=0, tm=t.strftime('%Y%m%d%H%M')), hub,
                         keyname='authKey', enc='cp949', timeout=30, retries=1)
            rows = [c for c in S._parse_table(txt) if len(c) >= 14]
            if rows:
                return t, rows
        except Exception:  # noqa: BLE001
            pass
    return t, None


CACHE = os.path.join(ROOT, 'ops', 'data', 'cache', 'obs_nation_raw.jsonl')


def collect(days=100, budget_s=540, workers=4):
    """이어받기 가능: 이미 받은 시각은 건너뛰고, 시간 예산 안에서만 받는다."""
    hub = S._key('KMA_APIHUB_KEY', '/home/claude/.kmak')
    now = S.now_kst().replace(minute=0, second=0, microsecond=0, tzinfo=None)
    times = [now - dt.timedelta(hours=i) for i in range(days * 24, 0, -1)]
    have = set()
    os.makedirs(os.path.dirname(CACHE), exist_ok=True)
    if os.path.exists(CACHE):
        for line in open(CACHE):
            try:
                have.add(json.loads(line)['t'])
            except Exception:  # noqa: BLE001
                pass
    todo = [t for t in times if t.strftime('%Y%m%d%H%M') not in have]
    t0 = time.time(); got = 0
    with open(CACHE, 'a') as f, cf.ThreadPoolExecutor(workers) as ex:
        for i in range(0, len(todo), workers * 4):
            if time.time() - t0 > budget_s:
                break
            for t, rows in ex.map(lambda t: fetch_hour(hub, t), todo[i:i + workers * 4]):
                if rows:
                    f.write(json.dumps(dict(t=t.strftime('%Y%m%d%H%M'), rows=[c[:14] for c in rows]), ensure_ascii=False) + '\n'); got += 1
            f.flush()
    left = len(todo) - got
    print(f'이번 {got} · 남은 {left} / 전체 {len(times)}', flush=True)
    return left


def build(days=100):
    now = S.now_kst().replace(minute=0, second=0, microsecond=0, tzinfo=None)
    times = [now - dt.timedelta(hours=i) for i in range(days * 24, 0, -1)]
    idx = {t.strftime('%Y-%m-%dT%H:00'): i for i, t in enumerate(times)}
    meta, hs, ws, wd = {}, {}, {}, {}
    n = len(times)
    for line in open(CACHE):
        rec = json.loads(line)
        for c in rec['rows']:
            sid = c[2]; ts = c[1]
            k = f'{ts[:4]}-{ts[4:6]}-{ts[6:8]}T{ts[8:10]}:00'
            if k not in idx or ts[10:12] != '00':
                continue
            i = idx[k]
            meta.setdefault(sid, dict(name=c[3], type=c[0], lon=S._f(c[4]), lat=S._f(c[5])))
            for d, v in ((hs, S._f(c[6])), (ws, S._f(c[8])), (wd, S._f(c[7]))):
                if v is not None:
                    d.setdefault(sid, [None] * n)[i] = v
    json.dump(dict(meta=meta, time=[t.strftime('%Y-%m-%dT%H:00') for t in times], hs=hs, ws=ws, wd=wd), open(OUT, 'w'), ensure_ascii=False, separators=(',', ':'))
    print(f'지점 {len(meta)} · 파고 {len(hs)} · 풍속 {len(ws)}')


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == 'build':
        build()
    elif len(sys.argv) > 1 and sys.argv[1] == 'all':       # 실행기용: 다 받을 때까지(진전 없으면 중단)
        prev = None
        for _ in range(30):
            left = collect(budget_s=300, workers=10)
            if left == 0 or left == prev:
                break
            prev = left
        build()
    else:
        collect()
