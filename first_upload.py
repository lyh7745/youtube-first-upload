"""유튜브 첫 자동 예약 업로드 — 파일 하나, 파이썬 기본 기능만(설치할 패키지 없음).

손님 본인 구글 계정의 '개인 모드' OAuth 클라이언트(client_secret JSON)로 영상 1편을
비공개로 올리고 예약 공개 시각(publishAt)을 겁니다. 토큰은 이 폴더 token.json에만 저장합니다.

사용:
  python first_upload.py --client client_secret.json --file 영상.mp4 --title "제목" \
      --publish-at 2026-12-08T20:00:00+09:00 [--desc 설명.txt] [--ai]
  python first_upload.py --client client_secret.json --check VIDEO_ID
"""
import argparse, base64, hashlib, http.server, json, os, secrets, sys, threading, time
import urllib.parse, urllib.request, webbrowser
from datetime import datetime

AUTH = 'https://accounts.google.com/o/oauth2/v2/auth'
TOKEN = 'https://oauth2.googleapis.com/token'
API = 'https://www.googleapis.com/youtube/v3/videos'
UPLOAD = 'https://www.googleapis.com/upload/youtube/v3/videos'
SCOPES = 'https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube.readonly'
HERE = os.path.dirname(os.path.abspath(__file__))
TOKEN_FILE = os.path.join(HERE, 'token.json')


def load_client(path):
    d = json.load(open(path, encoding='utf-8'))
    d = d.get('installed') or d.get('web') or d
    if not d.get('client_id') or not d.get('client_secret'):
        sys.exit('client_secret JSON에 client_id/client_secret이 없습니다. 구글 콘솔에서 받은 파일인지 확인하세요.')
    return d['client_id'], d['client_secret']


def post_form(url, data):
    req = urllib.request.Request(url, urllib.parse.urlencode(data).encode(), method='POST')
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        sys.exit(f'토큰 요청 실패 {e.code}: {e.read().decode(errors="replace")[:400]}')


def login(cid, csec):
    """브라우저로 로그인 → 이 PC(127.0.0.1)로 돌아온 코드를 토큰으로 바꿈(PKCE)."""
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
    state = secrets.token_urlsafe(16)
    got = {}

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            if q.get('state', [''])[0] == state:
                got.update({k: v[0] for k, v in q.items()})
            self.send_response(200); self.send_header('Content-Type', 'text/html; charset=utf-8'); self.end_headers()
            self.wfile.write('연결됐습니다. 이 창을 닫고 프로그램 화면으로 돌아가세요.'.encode())

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(('127.0.0.1', 0), H)
    redirect = f'http://127.0.0.1:{srv.server_port}'
    url = AUTH + '?' + urllib.parse.urlencode({
        'client_id': cid, 'redirect_uri': redirect, 'response_type': 'code', 'scope': SCOPES,
        'access_type': 'offline', 'prompt': 'consent', 'state': state,
        'code_challenge': challenge, 'code_challenge_method': 'S256'})
    print('브라우저에서 구글 로그인 창이 열립니다. 안 열리면 아래 주소를 직접 여세요:\n' + url)
    webbrowser.open(url)
    t = threading.Thread(target=lambda: [srv.handle_request() for _ in range(5) if not got], daemon=True)
    t.start(); t.join(300)
    srv.server_close()
    if 'code' not in got:
        sys.exit('로그인 응답을 받지 못했습니다(5분). 오류: ' + got.get('error', '없음'))
    tok = post_form(TOKEN, {'client_id': cid, 'client_secret': csec, 'code': got['code'], 'code_verifier': verifier,
                            'grant_type': 'authorization_code', 'redirect_uri': redirect})
    tok['obtained_at'] = int(time.time())
    json.dump(tok, open(TOKEN_FILE, 'w', encoding='utf-8'))
    return tok


def access_token(cid, csec):
    tok = json.load(open(TOKEN_FILE, encoding='utf-8')) if os.path.exists(TOKEN_FILE) else None
    if not tok or not tok.get('refresh_token'):
        tok = login(cid, csec)
    if time.time() < tok.get('obtained_at', 0) + tok.get('expires_in', 0) - 120:
        return tok['access_token']
    new = post_form(TOKEN, {'client_id': cid, 'client_secret': csec, 'refresh_token': tok['refresh_token'],
                            'grant_type': 'refresh_token'})
    tok.update(new, obtained_at=int(time.time()))
    json.dump(tok, open(TOKEN_FILE, 'w', encoding='utf-8'))
    return tok['access_token']


def api(method, url, at, body=None, headers=None):
    h = {'Authorization': 'Bearer ' + at}
    h.update(headers or {})
    req = urllib.request.Request(url, body, h, method=method)
    try:
        return urllib.request.urlopen(req, timeout=600)
    except urllib.error.HTTPError as e:
        sys.exit(f'유튜브 API 오류 {e.code}: {e.read().decode(errors="replace")[:600]}')


def check(at, vid):
    r = api('GET', API + '?' + urllib.parse.urlencode({'part': 'status,snippet', 'id': vid}), at)
    items = json.load(r).get('items', [])
    if not items:
        print('영상을 찾지 못했습니다:', vid); return False
    st = items[0]['status']
    print(f"{vid} | 제목: {items[0]['snippet']['title']} | 공개 상태: {st.get('privacyStatus')} | "
          f"예약: {st.get('publishAt')} | 처리: {st.get('uploadStatus')}")
    return st.get('privacyStatus') == 'private' and bool(st.get('publishAt'))


def upload(at, a):
    when = datetime.fromisoformat(a.publish_at)
    if when.tzinfo is None:
        sys.exit('--publish-at에 시간대를 붙이세요. 예: 2026-12-08T20:00:00+09:00')
    if when.timestamp() < time.time() + 15 * 60:
        sys.exit('예약 시각은 지금보다 15분 이상 뒤로 잡으세요.')
    desc = open(a.desc, encoding='utf-8').read() if a.desc else ''
    meta = {'snippet': {'title': a.title[:100], 'description': desc, 'categoryId': a.category},
            'status': {'privacyStatus': 'private', 'publishAt': when.isoformat(), 'selfDeclaredMadeForKids': False}}
    if a.ai:
        meta['status']['containsSyntheticMedia'] = True
    size = os.path.getsize(a.file)
    r = api('POST', UPLOAD + '?uploadType=resumable&part=snippet,status', at, json.dumps(meta).encode(),
            {'Content-Type': 'application/json; charset=UTF-8', 'X-Upload-Content-Type': 'video/*',
             'X-Upload-Content-Length': str(size)})
    loc = r.headers['Location']
    print(f'올리는 중… ({size / 1e6:.1f}MB)')
    with open(a.file, 'rb') as f:
        r = api('PUT', loc, at, f, {'Content-Type': 'video/*', 'Content-Length': str(size)})
    vid = json.load(r)['id']
    print('올림:', 'https://youtu.be/' + vid)
    ok = check(at, vid)
    print('예약 업로드 확인됨' if ok else '확인 필요: 공개 상태나 예약 시각이 예상과 다릅니다. 스튜디오에서 보세요.')
    return ok


def main():
    p = argparse.ArgumentParser(description='유튜브 첫 자동 예약 업로드(비공개 + 예약 공개)')
    p.add_argument('--client', required=True, help='구글 콘솔에서 받은 client_secret JSON 파일')
    p.add_argument('--file', help='올릴 영상 파일')
    p.add_argument('--title', help='제목(100자 이내)')
    p.add_argument('--desc', help='설명 텍스트 파일(선택)')
    p.add_argument('--publish-at', help='공개 시각, 예: 2026-12-08T20:00:00+09:00')
    p.add_argument('--category', default='22', help='카테고리 번호(기본 22 = 인물/블로그)')
    p.add_argument('--ai', action='store_true', help='AI로 만든 실감 영상이면 표시(유튜브 정책)')
    p.add_argument('--check', metavar='VIDEO_ID', help='올린 영상의 공개 상태·예약 시각만 확인')
    a = p.parse_args()
    cid, csec = load_client(a.client)
    at = access_token(cid, csec)
    if a.check:
        sys.exit(0 if check(at, a.check) else 1)
    if not (a.file and a.title and a.publish_at):
        p.error('--file, --title, --publish-at 이 필요합니다')
    sys.exit(0 if upload(at, a) else 1)


if __name__ == '__main__':
    main()
