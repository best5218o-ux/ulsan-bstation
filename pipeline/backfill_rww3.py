"""기상청 지역파랑모델(RWW3) 과거 발표분으로 보정용 짝을 채운다(실제 과거 예측값, 가상 자료 아님).
발표(00·12 UTC)마다 +3·+6·+9·+12시간 예측을 받아 model_hourly.json 의 rww3 칸에 넣는다(이미 있으면 그대로)."""
import concurrent.futures as cf, datetime as dt, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sources as S  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
P = os.path.join(ROOT, 'ops', 'data', 'archive', 'model_hourly.json')


def main(days=30):
    hub = S._key('KMA_APIHUB_KEY', '/home/claude/.kmak')
    url = 'https://apihub.kma.go.kr/api/typ06/url/marine_small_zone.php'
    utc = dt.datetime.now(dt.timezone.utc).replace(minute=0, second=0, microsecond=0, tzinfo=None)
    base = utc.replace(hour=0 if utc.hour < 12 else 12)
    jobs = [(base - dt.timedelta(hours=12 * i), l) for i in range(1, days * 2 + 1) for l in (3, 6, 9, 12)]

    def one(j):
        fc, l = j
        ef = fc + dt.timedelta(hours=l)
        try:
            txt = S._get(url, dict(tma_fc=fc.strftime('%Y%m%d%H'), tma_ef=ef.strftime('%Y%m%d%H'), Lzone='92,93', Szone='1,6', disp=0, help=0),
                         hub, keyname='authKey', enc='cp949', timeout=30, retries=2)
        except Exception:  # noqa: BLE001
            return None
        hs = []
        for line in txt.splitlines():
            c = line.split()
            if len(c) >= 13 and c[0].isdigit() and (int(c[2]), int(c[3])) in S.RWW3_WAVE and S._f(c[12]) is not None:
                hs.append(S._f(c[12]))
        return ((ef + dt.timedelta(hours=9)).strftime('%Y-%m-%dT%H:00'), max(hs)) if hs else None
    with cf.ThreadPoolExecutor(6) as ex:
        got = [g for g in ex.map(one, jobs) if g]
    db = json.load(open(P))
    n = 0
    for k, v in got:
        if 'rww3' not in db.setdefault(k, {}):
            db[k]['rww3'] = v; n += 1
    json.dump(db, open(P, 'w'), ensure_ascii=False, separators=(',', ':'))
    print(f'받은 {len(got)} / 시도 {len(jobs)} · 새로 넣음 {n}')


if __name__ == '__main__':
    main()
