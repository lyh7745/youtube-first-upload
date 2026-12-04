"""인터넷 없이 도는 시험. 실제 유튜브에 아무것도 올리지 않습니다.  python test_first_upload.py"""
import io, json, os, sys, tempfile, types
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import first_upload as fu

calls = []


class R(io.BytesIO):
    def __init__(self, body, headers=None):
        super().__init__(json.dumps(body).encode())
        self.headers = headers or {}


def fake_api(method, url, at, body=None, headers=None):
    calls.append(method)
    if method == 'POST':
        meta = json.loads(body)
        assert meta['status']['privacyStatus'] == 'private'
        fake_api.meta = meta
        return R({}, {'Location': 'https://upload.example/session'})
    if method == 'PUT':
        return R({'id': 'TESTID'})
    return R({'items': [{'snippet': {'title': 't'}, 'status': {
        'privacyStatus': 'private', 'publishAt': fake_api.meta['status']['publishAt'], 'uploadStatus': 'uploaded'}}]})


def args(**kw):
    f = tempfile.NamedTemporaryFile(delete=False, suffix='.mp4'); f.write(b'0' * 10); f.close()
    base = dict(file=f.name, title='시험', desc=None, publish_at='2099-01-01T20:00:00+09:00', category='22', ai=False)
    base.update(kw)
    return types.SimpleNamespace(**base)


def expect_exit(a, word):
    try:
        fu.upload('x', a)
    except SystemExit as e:
        assert word in str(e), e
        return True
    return False


fu.api = fake_api
ok = []
ok.append(('비공개+예약으로 올리고 다시 확인', fu.upload('x', args()) and calls == ['POST', 'PUT', 'GET']))
calls.clear()
fu.upload('x', args(ai=True))
ok.append(('--ai 면 AI 표시', fake_api.meta['status'].get('containsSyntheticMedia') is True))
ok.append(('시간대 없는 예약 시각 거절', expect_exit(args(publish_at='2099-01-01T20:00:00'), '시간대')))
ok.append(('15분 안쪽 예약 거절', expect_exit(args(publish_at='2000-01-01T20:00:00+09:00'), '15분')))
ok.append(('제목 100자 자르기', (fu.upload('x', args(title='가' * 150)), len(fake_api.meta['snippet']['title']) == 100)[1]))

for name, good in ok:
    print('OK ' if good else 'FAIL', name)
print('모두 정상' if all(g for _, g in ok) else '실패 있음')
sys.exit(0 if all(g for _, g in ok) else 1)
