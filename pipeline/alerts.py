"""알림: 판정이 바뀌거나 작업창이 열리고 닫힐 때, 특보가 나거나 해제될 때.

- ops/data/alerts.json(최근 200건)과 ops/data/alerts.xml(Atom 피드)에 남긴다.
- 환경변수 NTFY_TOPIC 이 있으면 ntfy.sh 로 휴대폰 푸시를 보낸다(주제 이름이 곧 비밀번호 역할).
"""
import json, os, urllib.request
from xml.sax.saxutils import escape

LBL = {'GO': '접현 가능', 'CONT': '계속만 가능', 'NOGO': '작업 금지', 'HOLD': '판정 보류'}


def diff(prev, cur):
    """prev/cur: dict(code=..., warn=[...], win=첫 작업창 시작 or None). 바뀐 내용 목록."""
    out = []
    if not prev:
        return out
    if prev.get('code') != cur.get('code'):
        lvl = 'high' if cur['code'] == 'NOGO' or prev.get('code') == 'NOGO' else 'mid'
        out.append(dict(kind='판정 변경', lvl=lvl, msg=f"{LBL.get(prev.get('code'), prev.get('code'))} → {LBL.get(cur['code'], cur['code'])}"))
    pw, cw = set(prev.get('warn') or []), set(cur.get('warn') or [])
    for w in cw - pw:
        out.append(dict(kind='특보 발효', lvl='high', msg=f'{w} 발효(동해남부앞바다)'))
    for w in pw - cw:
        out.append(dict(kind='특보 해제', lvl='mid', msg=f'{w} 해제'))
    if prev.get('win') != cur.get('win'):
        if cur.get('win'):
            out.append(dict(kind='작업창', lvl='mid', msg=f"가장 빠른 작업창 {cur['win'][5:13].replace('T', ' ')}시 (6시간 작업 기준, 완료확률 {cur.get('p', '—')})"))
        else:
            out.append(dict(kind='작업창', lvl='mid', msg='7일 안에 6시간 작업창 없음'))
    return out


def push(items, now_iso, site_url):
    topic = os.environ.get('NTFY_TOPIC')
    sent = 0
    if not topic:
        return sent
    for a in items:
        try:
            req = urllib.request.Request(f'https://ntfy.sh/{topic}', data=a['msg'].encode('utf-8'), method='POST',
                                         headers={'Title': ('B-STATION ' + a['kind']).encode('utf-8').decode('latin-1', 'ignore') or 'B-STATION',
                                                  'Priority': 'high' if a['lvl'] == 'high' else 'default', 'Click': site_url, 'Tags': 'ship'})
            urllib.request.urlopen(req, timeout=15).read(); sent += 1
        except Exception:  # noqa: BLE001
            pass
    return sent


def atom(alerts, site_url):
    items = ''.join(f"<entry><title>{escape(a['kind'] + ': ' + a['msg'])}</title><id>urn:bstation:{escape(a['t'])}:{i}</id><updated>{escape(a['t'])}</updated>"
                    f"<link href=\"{escape(site_url)}\"/><content>{escape(a['msg'])}</content></entry>" for i, a in enumerate(alerts[:50]))
    upd = alerts[0]['t'] if alerts else '2026-12-09T00:00:00+09:00'
    return (f'<?xml version="1.0" encoding="utf-8"?><feed xmlns="http://www.w3.org/2005/Atom"><title>B-STATION 울산항 벙커링 작업 알림</title>'
            f'<id>{escape(site_url)}</id><updated>{escape(upd)}</updated><link href="{escape(site_url)}"/>{items}</feed>')
