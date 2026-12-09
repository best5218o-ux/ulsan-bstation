"""다중 물리모델 과거 예보(실제 발표값) 수집 — Open-Meteo Previous Runs.

previous_dayN = 그 시각을 N일 전 발표분이 예측한 값(N=0은 최신 발표의 단기 값). 선행시간별 학습·검증에 쓴다.
바람 6모델(ECMWF IFS·GFS·ICON·JMA·Météo-France·UKMO), 파고 4모델(MFWAM·ECMWF WAM·GFS Wave·DWD GWAM).
"""
import json, os, sys, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sources as S  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
OUT = os.path.join(ROOT, 'ops', 'data', 'train', 'hindcast.json')
WIND_MODELS = ['ecmwf_ifs025', 'gfs_seamless', 'icon_seamless', 'jma_seamless', 'meteofrance_seamless', 'ukmo_seamless']
WAVE_MODELS = ['meteofrance_wave', 'ecmwf_wam025', 'ncep_gfswave025', 'gwam']
LEADS = range(0, 6)


def get(url):
    for i in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=S.UA), timeout=90) as r:
                return json.loads(r.read())
        except Exception:  # noqa: BLE001
            if i == 2:
                raise


def fetch(days=92, start=None, end=None, wind_pt=None, wave_pt=None, out_path=None):
    """start/end(YYYY-MM-DD)를 주면 그 기간(장기 검증), 아니면 최근 days일. wind_pt/wave_pt로 지점을 바꿀 수 있다(대표성 비교)."""
    wp = wind_pt or S.SITE; vp = wave_pt or S.WAVE_PT
    rng = f'&start_date={start}&end_date={end}' if start else f'&past_days={days}&forecast_days=1'
    out = dict(wind={}, wave={}, time=None)
    for m in WIND_MODELS:
        v = ','.join(f'wind_speed_10m{"" if l == 0 else f"_previous_day{l}"},wind_direction_10m{"" if l == 0 else f"_previous_day{l}"}' for l in LEADS)
        d = get(f'https://previous-runs-api.open-meteo.com/v1/forecast?latitude={wp["lat"]}&longitude={wp["lon"]}&hourly={v}'
                f'&models={m}{rng}&wind_speed_unit=ms&timezone=Asia%2FSeoul')
        h = d['hourly']
        out['time'] = h['time']
        out['wind'][m] = {str(l): dict(ws=h['wind_speed_10m' + ('' if l == 0 else f'_previous_day{l}')],
                                       wd=h['wind_direction_10m' + ('' if l == 0 else f'_previous_day{l}')]) for l in LEADS}
    for m in WAVE_MODELS:
        sfx = lambda l: '' if l == 0 else f'_previous_day{l}'  # noqa: E731
        v = ','.join(f'wave_height{sfx(l)},wave_period{sfx(l)},wave_direction{sfx(l)}' for l in LEADS)
        d = get(f'https://marine-api.open-meteo.com/v1/marine?latitude={vp["lat"]}&longitude={vp["lon"]}&hourly={v}'
                f'&models={m}{rng}&timezone=Asia%2FSeoul' + ('&cell_selection=sea' if wave_pt else ''))
        h = d['hourly']
        tw = h['time']
        idx = {t: i for i, t in enumerate(tw)}
        al = lambda arr: [arr[idx[t]] if t in idx else None for t in out['time']]  # noqa: E731
        out['wave'][m] = {str(l): dict(hs=al(h['wave_height' + sfx(l)]), tp=al(h['wave_period' + sfx(l)]), dir=al(h['wave_direction' + sfx(l)])) for l in LEADS}
    p = out_path or OUT
    os.makedirs(os.path.dirname(p), exist_ok=True)
    json.dump(out, open(p, 'w'), separators=(',', ':'))
    return out


if __name__ == '__main__':
    o = fetch()
    print(len(o['time']), o['time'][0], o['time'][-1], {m: sum(x is not None for x in o['wave'][m]['3']['hs']) for m in o['wave']},
          {m: sum(x is not None for x in o['wind'][m]['3']['ws']) for m in o['wind']})
