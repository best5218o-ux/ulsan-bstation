"""5분 주기 운영 루프.

python3 pipeline/loop.py --minutes 55 --every 5 [--publish]

- 매 주기 run.main() 실행(캐시 덕분에 보통 2~5초)
- --publish: 게시 자료(live.json, alerts.json, alerts.xml)를 저장소의 `live` 브랜치에 한 커밋으로 덮어써 올린다
  (이력이 쌓이지 않아 저장소가 커지지 않음). 운영 콘솔은 이 브랜치를 먼저 읽는다.
- 30분마다·종료 시 아카이브(ops/data/archive)를 main 에 커밋한다.
실패해도 루프는 멈추지 않는다(다음 주기에 다시 시도).
"""
import argparse, datetime as dt, os, shutil, subprocess, sys, tempfile, time, traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run  # noqa: E402

ROOT = run.ROOT


def sh(cmd, cwd=None, check=True):
    r = subprocess.run(cmd, cwd=cwd or ROOT, shell=True, capture_output=True, text=True)
    if check and r.returncode:
        raise RuntimeError(f'{cmd}\n{r.stdout[-400:]}\n{r.stderr[-400:]}')
    return r.stdout.strip()


def remote_url():
    tok, repo = os.environ.get('GITHUB_TOKEN'), os.environ.get('GITHUB_REPOSITORY')
    if tok and repo:
        return f'https://x-access-token:{tok}@github.com/{repo}.git'
    return sh('git remote get-url origin')


def publish_live():
    d = tempfile.mkdtemp()
    try:
        for f in ('live.json', 'alerts.json', 'alerts.xml'):
            p = os.path.join(ROOT, 'ops', 'data', f)
            if os.path.exists(p):
                shutil.copy(p, d)
        open(os.path.join(d, 'README.md'), 'w').write('B-STATION 실시간 게시 브랜치(5분마다 한 커밋으로 덮어씀). 원본: main 브랜치 pipeline/\n')
        sh('git init -q -b live && git add -A && git -c user.name=B-STATION -c user.email=bstation-ops@users.noreply.github.com commit -qm "실시간 게시 ' + dt.datetime.now().isoformat(timespec='minutes') + '"', cwd=d)
        sh(f'git push -q -f "{remote_url()}" live:live', cwd=d)
        return True
    finally:
        shutil.rmtree(d, ignore_errors=True)


def commit_archive():
    sh('git add ops/data/archive ops/data/train/hybrid_report.json ops/data/train/obs_train.json')
    if subprocess.run('git diff --cached --quiet', cwd=ROOT, shell=True).returncode == 0:
        return 'no-change'
    sh('git -c user.name=B-STATION -c user.email=bstation-ops@users.noreply.github.com commit -qm "운영 기록 ' + dt.datetime.now().strftime('%Y-%m-%dT%H:%M') + '"')
    url = remote_url()
    for _ in range(3):
        if subprocess.run(f'git push -q "{url}" HEAD:main', cwd=ROOT, shell=True).returncode == 0:
            return 'pushed'
        merge_onto_remote(url)
        time.sleep(5)
    raise RuntimeError('아카이브 푸시 실패')


UNION = ('ops/data/archive/obs_hourly.json', 'ops/data/archive/model_hourly.json', 'ops/data/archive/anchor_stays.json', 'ops/data/archive/heading_obs.json')


MANAGED_EXTRA = ('ops/data/train/hybrid_report.json', 'ops/data/train/obs_train.json')


def merge_onto_remote(url):
    """원격 main 위에 이번 기록만 얹는다.
    - 이 실행기가 쓰는 파일(아카이브·하이브리드 보고서·학습 실측)만 내 것으로 덮고,
      그 밖의 파일(코드·전국 학습 결과 등)은 원격 그대로 둔다(예전 soft reset은 원격에 새로 생긴 파일을 지웠다).
    - 시간자료(실측·모델)는 양쪽 합집합 — 어느 쪽 기록도 지우지 않는다."""
    import json, glob
    sh(f'git fetch -q "{url}" main')
    paths = sorted(set(os.path.relpath(p, ROOT) for p in glob.glob(os.path.join(ROOT, 'ops/data/archive/*'))) | set(MANAGED_EXTRA))
    mine = {}
    for f in paths:
        p = os.path.join(ROOT, f)
        if os.path.isfile(p):
            mine[f] = open(p, 'rb').read()
    sh('git reset -q --hard FETCH_HEAD')
    for f, raw in mine.items():
        p = os.path.join(ROOT, f)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        if f in UNION:
            try:
                out = json.loads(sh(f'git show FETCH_HEAD:{f}'))
            except Exception:  # noqa: BLE001
                out = {}
            for k, v in json.loads(raw).items():
                out.setdefault(k, {}).update(v)
            json.dump(out, open(p, 'w'), ensure_ascii=False, separators=(',', ':'))
        else:
            open(p, 'wb').write(raw)
    sh('git add ' + ' '.join(f'"{f}"' for f in mine))
    sh('git -c user.name=B-STATION -c user.email=bstation-ops@users.noreply.github.com commit -qm "운영 기록(병합) ' + dt.datetime.now().strftime('%Y-%m-%dT%H:%M') + '" || true', check=False)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--minutes', type=float, default=55)
    ap.add_argument('--every', type=float, default=5)
    ap.add_argument('--publish', action='store_true')
    a = ap.parse_args()
    end = time.time() + a.minutes * 60
    # 하이브리드 전진 검증 보고서가 7일 넘었으면 다시 만든다(약 5분, 실제 과거 예보·실측으로)
    try:
        import json as _j, hybrid, hindcast
        rep = _j.load(open(hybrid.REPORT)) if os.path.exists(hybrid.REPORT) else {}
        made = dt.datetime.fromisoformat(rep['made']) if rep.get('made') else None
        if made is None or (dt.datetime.now(made.tzinfo) - made).days >= 7:
            hindcast.fetch(); hybrid.train_all(); print('하이브리드 전진 검증 갱신', flush=True)
    except Exception:  # noqa: BLE001
        traceback.print_exc()
    last_arc = time.time()
    n = fails = 0
    while True:
        t = time.time()
        try:
            run.main(); n += 1
            if a.publish:
                publish_live()
        except Exception:  # noqa: BLE001
            fails += 1
            traceback.print_exc()
        if a.publish and time.time() - last_arc >= 30 * 60:
            try:
                print('archive', commit_archive(), flush=True); last_arc = time.time()
            except Exception:  # noqa: BLE001
                traceback.print_exc()
        nxt = t + a.every * 60
        if nxt >= end:
            break
        time.sleep(max(0, nxt - time.time()))
    if a.publish:
        try:
            print('archive', commit_archive(), flush=True)
        except Exception:  # noqa: BLE001
            traceback.print_exc()
    print(f'루프 종료: 실행 {n}회, 실패 {fails}회', flush=True)


if __name__ == '__main__':
    main()
