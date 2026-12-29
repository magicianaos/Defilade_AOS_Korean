"""자기 업데이트 흐름 모의 시험 — GitHub 우선·예비 목록·캐시·5초 마감·받기 제한·인계·복구.

가짜 서버(127.0.0.1)와 임시 폴더만 쓴다. 실제 GitHub·kr-aos.win·게임 폴더는 건드리지 않는다.
실행: launcher_common\\tests 에서  py -3 -m unittest -v test_update_flow
"""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from fake_server import FakeGitHub  # noqa: E402
from launcher_common import updater as U  # noqa: E402
from launcher_common import testguard as _net_guard  # noqa: E402
_net_guard.block_real_update_network(U)          # 기본 업데이트 폴더는 임시 폴더, 실제 주소는 막음(가짜 서버만)
from test_updater import LOCAL, FakePopen, ReadyPopen, handoff_token, wait_for  # noqa: E402

REPO = 'magicianaos/Repo-fake'


class FlowBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='updflow_')
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / 'updates'
        self.exe = Path(self.tmp.name) / 'app' / 'Fake_KR_Patch_v2.2.9.exe'
        self.exe.parent.mkdir()
        self.exe.write_bytes(b'OLD-EXE')
        self.server = FakeGitHub(tag='v2.2.11').start()
        self.addCleanup(self.server.stop)
        FakePopen.calls = []
        ReadyPopen.root, ReadyPopen.reply = self.root, {'state': 'ready'}
        self.exited = threading.Event()

    # 홈페이지 목록 행(GitHub 가 준 exe 와 같은 이름·바이트를 쓰되 태그는 따로 정한다)
    def publish(self, tag='v2.2.10', **kw):
        name = 'Fake_KR_Patch_%s.exe' % tag
        row = {'slug': 'fake', 'repo': REPO, 'tag': tag, 'launcher_asset': name, 'size': len(self.server.exe_bytes),
               'sha256': hashlib.sha256(self.server.exe_bytes).hexdigest(), 'install_kind': 'launcher_exe', 'prerelease': False}
        row.update(kw)
        self.server.extra['/hub/catalog.json'] = json.dumps({'schema_version': 1, 'games': [row]}).encode()

    def source(self, api_base=None, **kw):
        src = U.game_release_source('fake', REPO, api_base=api_base or self.server.base,
                                    catalog_url=self.server.base + '/hub/catalog.json', release_base=self.server.base,
                                    cache_dir=kw.pop('cache_dir', self.root / 'cache'))
        for k, v in kw.items():
            setattr(src, k, v)
        return src

    def make(self, current='v2.2.9', **kw):
        opts = dict(slug='fake', current_version=current, source=self.source(), asset_prefix='Fake_KR_Patch_',
                    updates_root=self.root, exe_path=self.exe, policy=LOCAL, timeout=2.0, popen=ReadyPopen,
                    exit_fn=self.exited.set, handoff_timeout=3.0)
        opts.update(kw)
        return U.SelfUpdater(**opts)

    def check(self, upd, timeout=8.0):
        upd.start_check()
        self.assertTrue(wait_for(lambda: upd.state()['phase'] not in ('idle', 'checking'), timeout), '조회가 끝나지 않음')
        return upd.state()

    def phase(self, upd, *names, timeout=8.0):
        self.assertTrue(wait_for(lambda: upd.state()['phase'] in names, timeout), '기다린 단계에 못 옴: %s' % upd.state())
        return upd.state()

    def catalog_hits(self):
        return [r for r in self.server.requests if r == '/hub/catalog.json']


class GitHubFirstTests(FlowBase):
    def test_github_wins_over_stale_catalog_and_catalog_is_not_read(self):
        self.publish('v2.2.10')                                    # 홈페이지 목록이 오래됨
        s = self.check(self.make())
        self.assertEqual(s['text'], '새 버전 v2.2.11이 있습니다')
        self.assertEqual(self.catalog_hits(), [], 'GitHub 가 정상이면 목록을 읽지 않음')

    def test_normal_github_answers_end_quietly_without_catalog(self):
        cases = {
            'same': lambda: setattr(self.server, 'tag', 'v2.2.9'),
            'older': lambda: setattr(self.server, 'tag', 'v2.2.1'),
            'no_sums': lambda: setattr(self.server, 'with_sums', False),
            'uploading': lambda: setattr(self.server, 'exe_state', 'starter'),
            'two_exes': lambda: setattr(self.server, 'extra_assets', [{'name': 'Fake_KR_Patch_other.exe'}]),
            'not_found': lambda: setattr(self.server, 'api_status', 404),
            'prerelease': lambda: setattr(self.server, 'prerelease', True),
        }
        for label, setup in cases.items():
            with self.subTest(label):
                srv = self.server
                srv.tag, srv.with_sums, srv.exe_state, srv.extra_assets, srv.api_status, srv.prerelease = 'v2.2.11', True, None, [], 200, False
                srv.requests.clear()
                self.publish('v2.3.0')                             # 목록은 더 새 판을 말해도
                setup()
                srv.exe_name = 'Fake_KR_Patch_%s.exe' % srv.tag
                s = self.check(self.make(source=self.source(cache_dir=Path(self.tmp.name) / ('c_' + label))))
                self.assertFalse(s['show'], label)
                self.assertEqual(self.catalog_hits(), [], '%s: 정상 GitHub 응답을 목록으로 덮으면 안 됨' % label)

    def test_exe_plus_zip_release_offers_the_exe(self):
        self.server.extra_assets = [{'name': 'Fake_KR_Patch_v2.2.11.zip', 'size': 99}]
        upd = self.make()
        self.assertTrue(self.check(upd)['show'])
        self.assertEqual(upd._assets[0].name, 'Fake_KR_Patch_v2.2.11.exe')

    def test_catalog_used_on_403_with_retry_after_and_github_not_called_again(self):
        self.server.api_status, self.server.api_headers = 403, {'Retry-After': '120'}
        self.publish('v2.2.10')
        t0 = time.time()
        s = self.check(self.make())
        self.assertEqual(s['text'], '새 버전 v2.2.10이 있습니다', '403 이면 목록으로')
        cache = json.loads(next((self.root / 'cache').glob('github-*.json')).read_text(encoding='utf-8'))
        self.assertAlmostEqual(cache['blocked_until'], t0 + 120, delta=5)
        calls = len(self.server.api_calls())
        self.server.api_status = 200
        self.check(self.make())                                    # 같은 PC 에서 다시 켬
        self.assertEqual(len(self.server.api_calls()), calls, 'Retry-After 전에는 GitHub 를 다시 부르지 않음')
        self.assertEqual(len(self.catalog_hits()), 2)

    def test_429_uses_x_ratelimit_reset(self):
        reset = int(time.time()) + 600
        self.server.api_status, self.server.api_headers = 429, {'X-RateLimit-Reset': str(reset)}
        self.publish('v2.2.10')
        self.assertTrue(self.check(self.make())['show'])
        cache = json.loads(next((self.root / 'cache').glob('github-*.json')).read_text(encoding='utf-8'))
        self.assertAlmostEqual(cache['blocked_until'], reset, delta=2)

    def test_retry_header_parsing(self):
        now = 1_000_000.0
        self.assertEqual(U.retry_at_from_headers({'Retry-After': '30'}, now), now + 30)
        self.assertEqual(U.retry_at_from_headers({'X-RateLimit-Reset': str(int(now) + 90)}, now), now + 90)
        self.assertEqual(U.retry_at_from_headers({}, now), now + U.RATE_LIMIT_DEFAULT)
        self.assertEqual(U.retry_at_from_headers({'Retry-After': '999999'}, now), now + U.RATE_LIMIT_MAX)
        self.assertEqual(U.retry_at_from_headers({'X-RateLimit-Reset': str(int(now) - 50)}, now), now + 1)

    def test_catalog_used_on_5xx_bad_json_and_no_connection(self):
        for label, setup, base in (('500', lambda: setattr(self.server, 'api_status', 500), None),
                                   ('502', lambda: setattr(self.server, 'api_status', 502), None),
                                   ('bad_json', lambda: setattr(self.server, 'api_raw', b'<html>oops</html>'), None),
                                   ('closed_port', lambda: None, 'http://127.0.0.1:1')):
            with self.subTest(label):
                self.server.api_status, self.server.api_raw = 200, None
                self.publish('v2.2.10')
                setup()
                s = self.check(self.make(source=self.source(api_base=base, cache_dir=Path(self.tmp.name) / ('c_' + label))))
                self.assertEqual(s['text'], '새 버전 v2.2.10이 있습니다', label)

    def test_other_4xx_and_redirect_block_do_not_fall_back(self):
        self.publish('v2.3.0')
        self.server.api_status = 410
        self.assertFalse(self.check(self.make())['show'])
        self.server.api_status, self.server.api_redirect = 200, 'http://evil.invalid/x'
        s = self.check(self.make(source=self.source(cache_dir=Path(self.tmp.name) / 'c2')))
        self.assertEqual((s['show'], s['error_code']), (False, 'host_blocked'))
        self.assertEqual(self.catalog_hits(), [])

    def test_catalog_fallback_validates_flags_repo_and_version(self):
        self.server.api_status = 503
        for label, kw, offered in (('prerelease_missing', {'prerelease': None}, False), ('prerelease_true', {'prerelease': True}, False),
                                   ('other_repo', {'repo': 'magicianaos/Other'}, False), ('older', {'tag': 'v2.2.8'}, False),
                                   ('zip', {'install_kind': 'zip'}, False), ('ok', {}, True)):
            with self.subTest(label):
                self.publish(**kw) if 'tag' in kw else self.publish('v2.2.10', **kw)
                if kw.get('prerelease', 0) is None:
                    data = json.loads(self.server.extra['/hub/catalog.json'])
                    data['games'][0].pop('prerelease')
                    self.server.extra['/hub/catalog.json'] = json.dumps(data).encode()
                s = self.check(self.make(source=self.source(cache_dir=Path(self.tmp.name) / ('c_' + label))))
                self.assertEqual(s['show'], offered, label)

    def test_catalog_fallback_download_checks_catalog_hash(self):
        self.server.api_status = 500
        self.publish('v2.2.10', sha256='a' * 64)
        upd = self.make()
        self.assertTrue(self.check(upd)['show'])
        upd.start_download()
        self.assertEqual(self.phase(upd, 'failed')['error_code'], 'hash_mismatch')
        self.assertEqual(FakePopen.calls, [])

    def test_15_minute_cache_merges_repeated_checks(self):
        self.check(self.make())
        self.check(self.make())
        self.check(self.make())
        self.assertEqual(len(self.server.api_calls()), 1, '15분 안의 재조회는 캐시')
        path = next((self.root / 'cache').glob('github-*.json'))
        data = json.loads(path.read_text(encoding='utf-8'))
        data['checked'] -= U.CACHE_TTL + 1
        path.write_text(json.dumps(data), encoding='utf-8')
        self.check(self.make())
        self.assertEqual(len(self.server.api_calls()), 2, '15분이 지나면 다시 조회')

    def test_cached_404_is_also_quiet(self):
        self.server.api_status = 404
        self.publish('v2.3.0')
        self.check(self.make())
        self.check(self.make())
        self.assertEqual(len(self.server.api_calls()), 1)
        self.assertEqual(self.catalog_hits(), [])

    def test_corrupt_cache_is_ignored(self):
        (self.root / 'cache').mkdir(parents=True)
        (self.root / 'cache' / 'github-magicianaos__Repo-fake.json').write_text('{not json', encoding='utf-8')
        self.assertTrue(self.check(self.make())['show'])

    def test_slow_github_falls_back_within_total_deadline_and_late_reply_is_ignored(self):
        self.server.api_delay = 4                                  # GitHub 몫(여기선 1.2초)을 넘김
        self.publish('v2.2.10')
        upd = self.make(source=self.source(github_budget=1.2))
        t0 = time.monotonic()
        s = self.check(upd)
        self.assertLess(time.monotonic() - t0, 2.6, '전체 마감 안에 끝나야 함')
        self.assertEqual(s['text'], '새 버전 v2.2.10이 있습니다')
        time.sleep(3.2)                                            # GitHub 의 늦은 v2.2.11 응답이 도착한 뒤에도
        self.assertEqual(upd.state()['latest'], 'v2.2.10')

    def test_ui_state_ends_within_deadline_even_if_source_ignores_timeouts(self):
        class Stubborn(U.ReleaseSource):
            def fetch(self, policy, timeout, user_agent):
                time.sleep(2.0)
                return U.LatestRelease('v9.0.0', assets=[U.Asset('Fake_KR_Patch_v9.0.0.exe', 'http://127.0.0.1/x', 10, 'a' * 64)])
        upd = self.make(source=Stubborn(), timeout=0.5)
        t0 = time.monotonic()
        upd.start_check()
        self.assertTrue(wait_for(lambda: upd.state()['phase'] == 'none', 2))
        self.assertLess(time.monotonic() - t0, 1.5)
        self.assertEqual(upd.state()['error_code'], 'timeout')
        time.sleep(2.0)
        self.assertEqual((upd.state()['phase'], upd.state()['show']), ('none', False), '늦게 온 결과는 버림')

    def test_concurrent_checks_for_same_repo_share_one_request(self):
        self.server.api_delay = 0.6
        results = []
        ups = [self.make(source=self.source(cache_dir=None)) for _ in range(3)]
        for u in ups:
            u.source.cache_dir = None                             # 캐시 없이도 실행 중 요청을 합침
        threads = [threading.Thread(target=lambda u=u: results.append(u.source.fetch(LOCAL, 2.0, 'ua').tag)) for u in ups]
        for t in threads:
            t.start()
        for t in threads:
            t.join(5)
        self.assertEqual(results, ['v2.2.11'] * 3)
        self.assertEqual(len(self.server.api_calls()), 1)

    def test_github_digest_is_cross_checked_with_sums_file(self):
        self.server.digest_override = 'sha256:' + 'b' * 64
        upd = self.make()
        self.assertTrue(self.check(upd)['show'])
        upd.start_download()
        self.assertEqual(self.phase(upd, 'failed')['error_code'], 'hash_mismatch')
        self.assertNotIn('/dl/' + self.server.exe_name, self.server.requests, '값이 어긋나면 exe 를 받지도 않음')

    def test_matching_digest_and_sums_download_fine(self):
        self.server.with_digest = True
        upd = self.make()
        self.check(upd)
        upd.start_download()
        self.phase(upd, 'applying')
        self.assertTrue(self.exited.wait(3))

    def test_game_release_source_shape(self):
        src = U.game_release_source('sample-game', 'magicianaos/KR-AOS-SampleGame')
        self.assertIsInstance(src, U.GitHubFirstSource)
        self.assertEqual([type(s) for s in src.sources], [U.GitHubSource, U.CatalogSource])
        self.assertEqual(src.github.url, 'https://api.github.com/repos/magicianaos/KR-AOS-SampleGame/releases/latest')
        self.assertEqual((src.catalog.slug, src.catalog.repo, src.catalog.url), ('sample-game', 'magicianaos/KR-AOS-SampleGame', U.HUB_CATALOG_URL))
        self.assertIsNone(src.cache_dir)
        upd = U.SelfUpdater(slug='x', current_version='v1.0', source=src, updates_root=Path(self.tmp.name) / 'r')
        self.assertEqual(src.cache_dir, Path(self.tmp.name) / 'r' / 'cache', '캐시는 자기 업데이트 폴더 아래')
        self.assertEqual(upd.state()['phase'], 'idle')
        self.assertEqual(self.server.requests, [], '만들기만 해서는 아무 요청도 없음')


class DownloadLimitTests(FlowBase):
    def go(self, **kw):
        upd = self.make(**kw)
        self.assertTrue(self.check(upd)['show'])
        self.assertEqual(upd.start_download(), {'ok': True})
        return upd

    def leftovers(self):
        folder = self.root / 'fake'
        return sorted(p.name for p in folder.iterdir()) if folder.is_dir() else []

    def test_stalled_server_stops_after_no_progress_limit(self):
        self.server.exe_mode, self.server.stall_after = 'stall', 100_000
        t0 = time.monotonic()
        upd = self.go(timeout=1.0)
        s = self.phase(upd, 'failed', timeout=6)
        self.assertEqual(s['error_code'], 'stalled')
        self.assertLess(time.monotonic() - t0, 5)
        self.assertEqual(self.leftovers(), [])

    def test_slow_but_moving_download_is_capped_by_total_limit(self):
        self.server.exe_mode = 'slow'                              # 0.15초마다 64KB — 끊기지는 않지만 오래 걸림
        upd = self.go(download_total=0.6)
        self.assertEqual(self.phase(upd, 'failed', timeout=6)['error_code'], 'too_slow')
        self.assertEqual(self.leftovers(), [])

    def test_slow_download_under_total_limit_completes(self):
        self.server.exe_mode = 'slow'
        upd = self.go(download_total=30)
        self.phase(upd, 'applying', timeout=15)

    def test_two_windows_cannot_download_at_once(self):
        self.server.exe_mode = 'slow'
        a, b = self.make(), self.make()
        self.check(a)
        self.check(b)
        self.assertEqual(a.start_download(), {'ok': True})
        r = b.start_download()
        self.assertFalse(r['ok'])
        self.assertIn('다른 런처 창', r['error'])
        a.cancel()
        self.phase(a, 'available')
        self.assertEqual(b.start_download(), {'ok': True}, '먼저 받던 창이 멈추면 받을 수 있음')
        b.cancel()
        self.phase(b, 'available')


class HandoffTests(FlowBase):
    def ready_update(self, **kw):
        upd = self.make(**kw)
        self.assertTrue(self.check(upd)['show'])
        return upd

    def test_old_launcher_closes_only_after_ready(self):
        class LateReady(FakePopen):
            created = threading.Event()

            def __init__(s, command, **kw2):
                super().__init__(command, **kw2)
                s.token = handoff_token(command)
                LateReady.created.set()
                threading.Timer(0.8, lambda: U._write_json(self.root / 'handoff' / (s.token + '.json'), {'state': 'ready'})).start()
        upd = self.ready_update(popen=LateReady)
        upd.start_download()
        self.assertTrue(LateReady.created.wait(5))
        time.sleep(0.4)
        self.assertFalse(self.exited.is_set(), '준비됨 전에는 닫지 않음')
        self.assertEqual(upd.state()['phase'], 'applying')
        self.assertTrue(self.exited.wait(3), '준비됨 뒤에는 닫음')

    def test_handoff_timeout_kills_finisher_and_keeps_launcher(self):
        killed = []

        class Silent(FakePopen):
            def kill(s):
                killed.append(1)
        upd = self.ready_update(popen=Silent, handoff_timeout=0.5)
        upd.start_download()
        s = self.phase(upd, 'failed')
        self.assertEqual(s['error_code'], 'handoff')
        self.assertIn('그대로 쓸 수 있습니다', s['text'])
        self.assertFalse(self.exited.is_set())
        self.assertEqual(killed, [1])

    def test_finisher_refusal_reason_is_shown(self):
        ReadyPopen.reply = {'state': 'refused', 'code': 'no_write', 'reason': 'x'}
        upd = self.ready_update()
        upd.start_download()
        s = self.phase(upd, 'failed')
        self.assertEqual(s['error_code'], 'no_write')
        self.assertFalse(self.exited.is_set())

    def test_install_started_during_handoff_aborts_and_keeps_window(self):
        busy = {'v': False}

        class ReadyThenBusy(ReadyPopen):
            def __init__(s, command, **kw2):
                busy['v'] = True                                  # 새 exe 가 뜨는 사이에 사용자가 설치를 시작함
                super().__init__(command, **kw2)
                s.token = handoff_token(command)
        upd = self.ready_update(popen=ReadyThenBusy, busy=lambda: busy['v'])
        busy['v'] = False
        upd.start_download()
        s = self.phase(upd, 'failed')
        self.assertEqual(s['error_code'], 'busy')
        self.assertFalse(self.exited.is_set())
        (command, _), = FakePopen.calls
        self.assertEqual(json.loads((self.root / 'handoff' / (handoff_token(command) + '.json')).read_text(encoding='utf-8')),
                         {'state': 'abort'}, '기다리는 새 exe 에 취소를 알림')


class FinishFlowBase(unittest.TestCase):
    """새 exe(마무리 프로세스) 쪽. 진짜 프로세스 대신 가짜 Popen 으로 「다시 켠 런처」의 행동을 흉내 낸다."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='finflow_')
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.root = base / 'updates'
        self.new_bytes = b'MZ-NEW-' + os.urandom(2048)
        self.app = base / '한글 경로' / '공백 있는 폴더'
        self.app.mkdir(parents=True)
        self.old = self.app / '내 런처 (복사본).exe'
        self.old.write_bytes(b'OLD-EXE')
        FakePopen.calls = []

    def stage(self, root, slug='fake'):
        stage = Path(root) / slug
        stage.mkdir(parents=True, exist_ok=True)
        new = stage / 'Fake_KR_Patch_v2.2.10.exe'
        new.write_bytes(self.new_bytes)
        (stage / 'ready.json').write_text(json.dumps({'name': new.name, 'size': len(self.new_bytes), 'sha256': U.file_sha256(new),
                                                      'version': 'v2.2.10'}), encoding='utf-8')
        return new

    def result(self, root=None):
        return json.loads(((root or self.root) / 'last_update.json').read_text(encoding='utf-8'))

    def run_finish(self, new, **kw):
        opts = dict(new_path=new, updates_root=self.root, wait_timeout=1.0, popen=FakePopen, wait_fn=lambda pid, t: True,
                    sleep=lambda s: time.sleep(0.01), confirm_timeout=1.0)
        opts.update(kw)
        opts.setdefault('confirm_grace', opts['confirm_timeout'])      # 시작 미확인 뒤 더 지켜보는 시간(시험은 짧게)
        return U.finish_update(self.old, 4242, **opts)


class ConfirmPopen(FakePopen):
    """다시 켠 런처 흉내: 환경 변수로 받은 자리에 「시작됨」을 적는 정상 런처."""
    def __init__(self, command, **kw):
        super().__init__(command, **kw)
        path = kw['env'].get(U.CONFIRM_ENV)
        if path:
            Path(path).write_text('{"state": "started"}', encoding='utf-8')


class CrashPopen(FakePopen):
    """다시 켠 새 런처가 「시작됨」을 적기 전에 꺼짐. 되돌린 뒤 켜는 원래 런처(환경 변수 없음)는 살아 있음."""
    def __init__(self, command, **kw):
        super().__init__(command, **kw)
        self.crashed = bool(kw['env'].get(U.CONFIRM_ENV))

    def wait(self, timeout=None):
        if self.crashed:
            return 3
        return super().wait(timeout)


class FinishFlowTests(FinishFlowBase):
    def test_same_name_swap_in_korean_and_space_path_with_confirm(self):
        new = self.stage(self.root)
        self.assertEqual(self.run_finish(new, popen=ConfirmPopen), U.FINISH_OK)
        self.assertEqual(self.old.read_bytes(), self.new_bytes)
        self.assertEqual(self.old.with_name(self.old.name + '.old').read_bytes(), b'OLD-EXE')
        self.assertTrue(self.result()['ok'])
        (command, kw), = FakePopen.calls
        self.assertEqual(command, [str(self.old.resolve())], '이름을 바꿔 둔 런처도 같은 경로·이름으로 다시 켬')
        self.assertEqual(kw['env']['PYINSTALLER_RESET_ENVIRONMENT'], '1')
        self.assertEqual(sorted(p.name for p in self.app.iterdir()), sorted([self.old.name, self.old.name + '.old']))

    def test_new_launcher_crashing_at_start_is_rolled_back(self):
        new = self.stage(self.root)
        self.assertEqual(self.run_finish(new, popen=CrashPopen), U.FINISH_RESTORED)
        self.assertEqual(self.old.read_bytes(), b'OLD-EXE', '원래 exe 로 되돌림')
        r = self.result()
        self.assertFalse(r['ok'])
        self.assertIn('되돌렸습니다', r['error'])
        self.assertEqual([c[0] for c in FakePopen.calls], [[str(self.old.resolve())]] * 2, '새 판 실행 → 되돌린 원래 판 실행')
        self.assertNotIn(U.CONFIRM_ENV, FakePopen.calls[1][1]['env'])

    def test_relaunch_spawn_failure_is_rolled_back(self):
        class Boom(FakePopen):
            def __init__(s, command, **kw):
                super().__init__(command, **kw)
                if kw['env'].get(U.CONFIRM_ENV):
                    raise OSError('모의 실행 실패')
        new = self.stage(self.root)
        self.assertEqual(self.run_finish(new, popen=Boom), U.FINISH_RESTORED)
        self.assertEqual(self.old.read_bytes(), b'OLD-EXE')
        self.assertFalse(self.result()['ok'])

    def test_relaunch_failure_is_not_recorded_as_success(self):
        """옛 코드(updater.py 564–567)는 재실행 예외를 삼키고 ok=True 를 적었다."""
        class Boom(FakePopen):
            def __init__(s, command, **kw):
                raise OSError('모의 실행 실패')
        new = self.stage(self.root)
        self.assertNotEqual(self.run_finish(new, popen=Boom), U.FINISH_OK)
        self.assertFalse(self.result()['ok'])

    def test_still_running_without_confirm_is_kept(self):
        new = self.stage(self.root)
        self.assertEqual(self.run_finish(new, confirm_timeout=0.3), U.FINISH_OK)    # FakePopen: 살아 있지만 아무것도 안 적음
        self.assertEqual(self.old.read_bytes(), self.new_bytes)
        r = self.result()                                          # 미확인은 따로 기록
        self.assertTrue(r['ok'])
        self.assertIs(r['confirmed'], False)
        log = (self.root / 'finish_update.log').read_text(encoding='utf-8')
        self.assertIn('새 런처 시작 미확인', log)
        self.assertNotIn('새 런처 시작 확인', log)

    def test_handoff_ready_written_only_after_checks_and_parent_wait(self):
        new = self.stage(self.root)
        order = []
        hfile = self.root / 'handoff' / 'tok12345abcd.json'

        def wait_fn(pid, t):
            order.append(json.loads(hfile.read_text(encoding='utf-8'))['state'] if hfile.is_file() else 'none')
            return True
        self.assertEqual(self.run_finish(new, handoff='tok12345abcd', wait_fn=wait_fn, popen=ConfirmPopen), U.FINISH_OK)
        self.assertEqual(order[0], 'ready', '옛 런처를 기다리기 시작할 때는 이미 준비됨을 알린 상태')

    def test_refusal_is_written_to_handoff(self):
        new = self.stage(self.root)
        (new.parent / 'ready.json').unlink()                       # 손상된 스테이징
        self.assertEqual(self.run_finish(new, handoff='tok12345abcd'), U.FINISH_REFUSED)
        info = json.loads((self.root / 'handoff' / 'tok12345abcd.json').read_text(encoding='utf-8'))
        self.assertEqual(info['state'], 'refused')
        self.assertEqual(self.old.read_bytes(), b'OLD-EXE')

    def test_abort_from_old_launcher_changes_nothing(self):
        new = self.stage(self.root)
        hfile = self.root / 'handoff' / 'tok12345abcd.json'
        calls = {'n': 0}

        def wait_fn(pid, t):
            calls['n'] += 1
            if calls['n'] == 2:
                U._write_json(hfile, {'state': 'abort'})
            return False
        self.assertEqual(self.run_finish(new, handoff='tok12345abcd', wait_fn=wait_fn, wait_timeout=3), U.FINISH_REFUSED)
        self.assertEqual(self.old.read_bytes(), b'OLD-EXE')
        self.assertEqual(FakePopen.calls, [])

    def test_unwritable_launcher_folder_is_refused_before_ready(self):
        new = self.stage(self.root)
        real = Path.write_bytes

        def no_write(p, data):
            if p.name.startswith('.kr-aos-write-'):
                raise PermissionError('모의 쓰기 금지')
            return real(p, data)
        from unittest import mock
        with mock.patch.object(Path, 'write_bytes', no_write):
            self.assertEqual(self.run_finish(new, handoff='tok12345abcd'), U.FINISH_REFUSED)
        info = json.loads((self.root / 'handoff' / 'tok12345abcd.json').read_text(encoding='utf-8'))
        self.assertEqual((info['state'], info['code']), ('refused', 'no_write'))

    def test_two_finishers_for_same_launcher_do_not_overlap(self):
        new = self.stage(self.root)
        holder = U._FileLock(self.root / 'locks' / ('finish-%s.lock' % hashlib.sha1(str(self.old.resolve()).casefold().encode('utf-8')).hexdigest()[:16]))
        self.assertTrue(holder.acquire())
        try:
            self.assertEqual(self.run_finish(new, handoff='tok12345abcd'), U.FINISH_REFUSED)
        finally:
            holder.release()
        self.assertEqual(self.old.read_bytes(), b'OLD-EXE')
        self.assertEqual(json.loads((self.root / 'handoff' / 'tok12345abcd.json').read_text(encoding='utf-8'))['code'], 'busy_other')

    def test_old_path_always_holds_a_whole_file(self):
        """.new 를 다 만든 뒤 한 번에 바꿔 끼우므로, 마지막 단계에서 실패해도 옛 경로에는 온전한 옛 파일이 있다."""
        new = self.stage(self.root)
        seen = []
        real = os.replace

        def spy(src, dst):
            if Path(dst) == self.old.resolve():                   # .old.tmp → .old 바꿔 끼우기는 따로
                seen.append(Path(dst).read_bytes() if Path(dst).exists() else None)
            return real(src, dst)
        self.assertEqual(self.run_finish(new, replace_fn=spy, popen=ConfirmPopen), U.FINISH_OK)
        self.assertEqual(seen, [b'OLD-EXE'])

    @unittest.skipUnless(sys.platform == 'win32', '파일 잠금은 Windows 동작')
    def test_locked_until_old_process_releases_then_swaps(self):
        new = self.stage(self.root)
        handle = self.old.open('rb')
        threading.Timer(0.5, handle.close).start()
        self.assertEqual(self.run_finish(new, wait_timeout=5, sleep=time.sleep, popen=ConfirmPopen), U.FINISH_OK)
        self.assertEqual(self.old.read_bytes(), self.new_bytes)


class PreviousStagingTests(FinishFlowBase):
    """일부 런처의 이전 공개판은 %LOCALAPPDATA%\\KR-AOS\\<slug>\\updates\\<slug>\\ 에 받는다."""

    def test_old_default_only_root_refuses_previous_staging(self):
        data_updates = Path(self.tmp.name) / 'KR-AOS' / 'sample-game' / 'updates'
        new = self.stage(data_updates, 'sample-game')
        self.assertEqual(self.run_finish(new, updates_root=Path(self.tmp.name) / 'KR-AOS' / 'updates'), U.FINISH_REFUSED)
        self.assertEqual(self.old.read_bytes(), b'OLD-EXE')

    def test_new_build_accepts_previous_staging_via_finish_update_main(self):
        data_updates = Path(self.tmp.name) / 'KR-AOS' / 'sample-game' / 'updates'
        default = Path(self.tmp.name) / 'KR-AOS' / 'updates'
        new = self.stage(data_updates, 'sample-game')
        rc = U.finish_update_main(['--finish-update', str(self.old), '4242'], new_path=new, updates_root=[data_updates, default],
                                  wait_timeout=1.0, popen=ConfirmPopen, wait_fn=lambda pid, t: True, sleep=lambda s: None, confirm_timeout=1.0)
        self.assertEqual(rc, U.FINISH_OK, '옛 형식(인계 표 없음) + 이전 공개판 스테이징 폴더')
        self.assertEqual(self.old.read_bytes(), self.new_bytes)
        self.assertTrue(self.result(data_updates)['ok'], '기록은 새 exe 가 들어 있던 폴더에')

    # [뺌] 다른 게임 런처의 소스를 읽는 시험(이 저장소에 없음)


class ArgvTests(unittest.TestCase):
    def tearDown(self):
        U._STARTED_BY_UPDATE, U._PENDING_CONFIRM = False, None      # 이 프로세스의 「업데이트로 켜짐」 표시를 다음 시험에 넘기지 않음

    def test_finish_update_main_reads_old_and_new_forms(self):
        seen = []
        real = U.finish_update
        U.finish_update = lambda old, pid, **kw: seen.append((old, pid, kw.get('handoff'))) or 0
        try:
            U.finish_update_main(['--finish-update', 'C:\\a b\\x.exe', '12'])
            U.finish_update_main(['--finish-update', 'C:\\x.exe', '12', '--handoff', 'abcdef123456'])
            U.finish_update_main(['--finish-update', 'C:\\x.exe', '12', '--handoff', '../../evil'])
        finally:
            U.finish_update = real
        self.assertEqual(seen, [('C:\\a b\\x.exe', 12, None), ('C:\\x.exe', 12, 'abcdef123456'), ('C:\\x.exe', 12, None)])

    def test_confirm_env_hook_writes_started_and_probe_exits(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'handoff' / 'confirm-abcdef123456.json'
            os.environ[U.CONFIRM_ENV] = str(path)
            try:
                self.assertIsNone(U.finish_update_main([], updates_root=d))
            finally:
                os.environ.pop(U.CONFIRM_ENV, None)
            self.assertFalse(path.exists(), '창이 뜨기 전에는 적지 않음')
            self.assertTrue(U.confirm_started(), '창이 뜬 뒤 적음')
            self.assertFalse(U.confirm_started(), '두 번 적지 않음')
            self.assertEqual(json.loads(path.read_text(encoding='utf-8'))['state'], 'started')
            self.assertNotIn(U.CONFIRM_ENV, os.environ, '자식 프로세스(게임 등)로 넘기지 않음')
            path.unlink()
            os.environ[U.CONFIRM_ENV], os.environ[U.PROBE_ENV] = str(path), '1'
            try:
                self.assertEqual(U.finish_update_main(['--status-json'], updates_root=d), 0, '점검 도구 모드: 적고 바로 끝')
            finally:
                os.environ.pop(U.CONFIRM_ENV, None)
                os.environ.pop(U.PROBE_ENV, None)
            self.assertTrue(path.is_file())

    def test_confirm_env_hook_refuses_odd_paths(self):
        with tempfile.TemporaryDirectory() as d:
            bad = Path(d) / 'elsewhere' / 'evil.json'
            os.environ[U.CONFIRM_ENV] = str(bad)
            try:
                self.assertIsNone(U.finish_update_main([]))
            finally:
                os.environ.pop(U.CONFIRM_ENV, None)
            self.assertFalse(bad.exists())

    def test_no_env_means_untouched(self):
        os.environ.pop(U.CONFIRM_ENV, None)
        self.assertIsNone(U.finish_update_main(['--debug']))


if __name__ == '__main__':
    unittest.main()
