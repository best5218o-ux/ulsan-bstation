"""2027년 1월 풍랑 예비 수집기: 5분 판(배 위치·부이·특보), 공개 선석 배정표(10분), 예보 원본(1시간)을 watch/ 에 쌓는다. 키를 쓰지 않는다."""
import requests, json, time, gzip, subprocess, os, sys, datetime as dt
O = 'watch/'; os.makedirs(O, exist_ok=True)
now = lambda: dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=9)
def save(k, o):
    with gzip.open(f"{O}{k}_{now():%Y%m%dT%H%M%S}.json.gz", 'wt') as f: json.dump(o, f, ensure_ascii=False)
def live(seen=[None]):
    subprocess.run(['git', 'fetch', '-q', '--depth', '1', 'origin', '+live:refs/tmp/live'], timeout=60, check=True)
    d = json.loads(subprocess.run(['git', 'show', 'refs/tmp/live:live.json'], capture_output=True, timeout=30).stdout)
    if d['generated'] == seen[0]: return
    seen[0] = d['generated']
    save('live', dict(t=d['generated'], obs=d.get('obs'), dt=d.get('dt'), buoy=(d.get('buoy_series') or [])[-3:], warn=d.get('warn'), sts=d.get('sts'), ships=d.get('ships')))
B = 'https://www.upa.or.kr/portwise/vsl/cmm/init/'
def berth():
    s = requests.Session(); s.headers['X-Requested-With'] = 'XMLHttpRequest'; s.get(B + 'berthDetails.do', timeout=30); D = dict(t=now().isoformat())
    for k, u in dict(alloc='getBerthAllocationStatus.do', req='getPortFacility.do', arr='getScheduledArrival.do', dep='getScheduleDeparture.do').items():
        try: D[k] = s.post(B + u, json=dict(page=1, port=''), timeout=40).json()
        except Exception as e: D[k] = type(e).__name__
    save('berth', D); print('배정표', {k: type(v).__name__ for k, v in D.items() if k != 't'}, flush=True)
def fc():
    D = dict(t=now().isoformat())
    for m in ('best_match', 'ecmwf_wam025', 'gwam', 'ncep_gfswave025'):
        D['wave_' + m] = requests.get('https://marine-api.open-meteo.com/v1/marine', params=dict(latitude=35.35, longitude=129.84, hourly='wave_height,wave_period,wave_direction', models=m, forecast_days=6, timezone='Asia/Seoul'), timeout=30).json()
    for k, a, b in (('sea', 35.35, 129.84), ('port', 35.50, 129.39)):
        D['wind_' + k] = requests.get('https://api.open-meteo.com/v1/forecast', params=dict(latitude=a, longitude=b, hourly='wind_speed_10m,wind_gusts_10m', forecast_days=6, timezone='Asia/Seoul', wind_speed_unit='ms'), timeout=30).json()
    save('fc', D); print('예보 저장', flush=True)
end = time.time() + float(sys.argv[1]) * 60; nxt = {live: 0, berth: 0, fc: 0}; gap = {live: 150, berth: 600, fc: 3600}
while time.time() < end:
    for f in nxt:
        if time.time() >= nxt[f]:
            nxt[f] = time.time() + gap[f]
            try: f()
            except Exception as e: print(f.__name__, type(e).__name__, flush=True); nxt[f] = time.time() + 60
    time.sleep(10)
