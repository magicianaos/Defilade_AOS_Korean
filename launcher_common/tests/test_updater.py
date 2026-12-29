"""자기 업데이트 모의 시험 — 가짜 서버·가짜 exe 만 쓴다(실제 인터넷·GitHub·게임 폴더 무관)."""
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
from fake_server import REPO, FakeGitHub  # noqa: E402
from launcher_common import updater as U  # noqa: E402
from launcher_common import testguard as _net_guard  # noqa: E402
_net_guard.block_real_update_network(U)          # 기본 업데이트 폴더는 임시 폴더, 실제 주소는 막음(가짜 서버만)

LOCAL = U.UrlPolicy(hosts=('127.0.0.1',), schemes=('http',), ports=None)    # 시험용: 내 PC 가짜 서버만 허용


def wait_for(cond, timeout=8.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


class FakePopen:
    calls = []

    def __init__(self, command, **kw):
        FakePopen.calls.append((command, kw))

    def wait(self, timeout=None):
        raise subprocess.TimeoutExpired('x', timeout)       # 마무리 프로세스가 계속 살아 있는 상태

    def kill(self):
        pass


def handoff_token(command):
    return command[command.index(U.HANDOFF_FLAG) + 1] if U.HANDOFF_FLAG in command else None


class ReadyPopen(FakePopen):
    """새 exe 마무리 프로세스 흉내: 받은 인계 표 자리에 「ready」를 적는다(진짜 새 exe 가 검사를 마친 뒤 하는 일)."""
    root = None
    reply = {'state': 'ready'}

    def __init__(self, command, **kw):
        super().__init__(command, **kw)
        token = handoff_token(command)
        if token and self.root is not None:
            U._write_json(Path(self.root) / 'handoff' / (token + '.json'), dict(self.reply))


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='updtest_')
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / 'updates'
        self.exe = Path(self.tmp.name) / 'app' / 'Fake_KR_Patch_v2.2.9.exe'
        self.exe.parent.mkdir()
        self.exe.write_bytes(b'OLD-EXE')
        self.server = FakeGitHub().start()
        self.addCleanup(self.server.stop)
        FakePopen.calls = []
        ReadyPopen.root, ReadyPopen.reply = self.root, {'state': 'ready'}
        self.exited = threading.Event()

    def make(self, current='v2.2.9', **kw):
        opts = dict(slug='fake', current_version=current, source=U.GitHubSource(REPO, self.server.base),
                    asset_prefix='Fake_KR_Patch_', updates_root=self.root, exe_path=self.exe, policy=LOCAL,
                    timeout=2.0, popen=ReadyPopen, exit_fn=self.exited.set, handoff_timeout=3.0)
        opts.update(kw)
        return U.SelfUpdater(**opts)

    def check(self, upd):
        upd.start_check()
        self.assertTrue(wait_for(lambda: upd.state()['phase'] not in ('idle', 'checking')), '조회가 끝나지 않음')
        return upd.state()

    def phase(self, upd, *names, timeout=8.0):
        self.assertTrue(wait_for(lambda: upd.state()['phase'] in names, timeout), '기다린 단계에 못 옴: %s' % upd.state())
        return upd.state()


class VersionTests(unittest.TestCase):
    def test_compare_2_2_9_lt_2_2_10(self):
        self.assertTrue(U.is_newer('v2.2.10', 'v2.2.9'))
        self.assertFalse(U.is_newer('v2.2.9', 'v2.2.10'))
        self.assertTrue(U.parse_version('2.2.9') < U.parse_version('v2.2.10'))      # 문자열 비교였다면 거꾸로 나오는 경우

    def test_equal_older_and_garbage_are_not_newer(self):
        self.assertFalse(U.is_newer('v2.2.10', 'v2.2.10'))
        self.assertFalse(U.is_newer('v1.9.99', 'v2.0.0'))
        self.assertFalse(U.is_newer('최신', 'v2.2.9'))
        self.assertFalse(U.is_newer('v2.2.10', '알수없음'))
        self.assertIsNone(U.parse_version(''))

    def test_prerelease_suffix_is_lower_and_not_official(self):
        self.assertTrue(U.is_newer('v2.2.10', 'v2.2.10-test2'))          # 시험판 → 같은 숫자 정식판은 새 버전
        self.assertFalse(U.is_newer('v2.2.10-test2', 'v2.2.10'))
        self.assertTrue(U.is_newer('v2.2.10-test10', 'v2.2.10-test2'))
        self.assertFalse(U.is_official('v2.2.10-test1'))
        self.assertTrue(U.is_official('v2.2.10'))
        self.assertTrue(U.is_newer('v2.3', 'v2.2.99'))

    def test_josa_by_reading(self):
        self.assertEqual(U.josa_ga('v2.2.10'), '이')     # 영
        self.assertEqual(U.josa_ga('v2.2.9'), '가')      # 구
        self.assertEqual(U.josa_ga('v2.2.7'), '이')      # 칠


class CheckTests(Base):
    def test_new_version_shows_banner_without_downloading(self):
        upd = self.make()
        s = self.check(upd)
        self.assertTrue(s['show'])
        self.assertEqual(s['text'], '새 버전 v2.2.10이 있습니다')
        self.assertEqual((s['button'], s['action']), ('업데이트', 'start'))
        self.assertEqual(self.server.downloads(), [], '버튼을 누르기 전에는 아무것도 받지 않아야 함')
        self.assertEqual(FakePopen.calls, [])

    def test_no_banner_when_same_or_older(self):
        for tag in ('v2.2.9', 'v2.2.8', 'v1.0.0'):
            self.server.tag = tag
            self.server.exe_name = 'Fake_KR_Patch_%s.exe' % tag
            s = self.check(self.make())
            self.assertFalse(s['show'], tag)
            self.assertEqual(s['phase'], 'none')

    def test_prerelease_and_draft_and_suffixed_tag_ignored(self):
        self.server.prerelease = True
        self.assertFalse(self.check(self.make())['show'])
        self.server.prerelease, self.server.draft = False, True
        self.assertFalse(self.check(self.make())['show'])
        self.server.draft, self.server.tag = False, 'v2.3.0-test1'      # 정식 표시지만 이름이 시험판
        self.server.exe_name = 'Fake_KR_Patch_v2.3.0-test1.exe'
        self.assertFalse(self.check(self.make())['show'])

    def test_release_without_checksum_file_or_exe_is_not_offered(self):
        self.server.with_sums = False
        self.assertFalse(self.check(self.make())['show'])
        self.server.with_sums = True
        self.assertFalse(self.check(self.make(asset_prefix='Other_'))['show'])    # 접두사가 맞는 exe 가 없음

    def test_no_internet_is_silent(self):
        t0 = time.monotonic()
        s = self.check(self.make(source=U.GitHubSource(REPO, 'http://127.0.0.1:1')))   # 닫힌 포트
        self.assertFalse(s['show'])
        self.assertEqual((s['phase'], s['error_code']), ('none', 'network'))
        self.assertLess(time.monotonic() - t0, 5)

    def test_rate_limit_403_is_silent(self):
        self.server.api_status = 403
        s = self.check(self.make())
        self.assertFalse(s['show'])
        self.assertEqual(s['error_code'], 'rate_limit')

    def test_latest_404_for_repo_with_only_prereleases_is_silent(self):
        self.server.api_status = 404
        s = self.check(self.make())
        self.assertFalse(s['show'])
        self.assertEqual((s['phase'], s['error_code']), ('none', 'not_found'))

    def test_429_and_server_errors_are_silent(self):
        for status, code in ((429, 'rate_limit'), (500, 'http'), (502, 'http')):
            self.server.api_status = status
            s = self.check(self.make())
            self.assertEqual((s['show'], s['error_code']), (False, code), status)

    def test_hung_server_gives_up_within_timeout_and_never_blocks_caller(self):
        self.server.api_delay = 6
        upd = self.make(timeout=1.0)
        t0 = time.monotonic()
        upd.start_check()
        self.assertLess(time.monotonic() - t0, 0.3, 'start_check 가 호출한 쪽(화면 스레드)을 붙잡음')
        self.assertLess(upd.state()['phase'] and time.monotonic() - t0, 0.3, 'state() 가 느림')
        self.assertTrue(wait_for(lambda: upd.state()['phase'] == 'none', 4))
        self.assertLess(time.monotonic() - t0, 3.5)

    def test_default_policy_refuses_non_allowed_host_without_any_request(self):
        s = self.check(self.make(policy=U.UrlPolicy()))                # 실제 허용 목록: 127.0.0.1·http 는 거부
        self.assertFalse(s['show'])
        self.assertEqual(s['error_code'], 'host_blocked')
        self.assertEqual(self.server.requests, [])

    def test_redirect_to_disallowed_host_is_refused(self):
        self.server.api_redirect = 'http://evil.invalid/x'
        s = self.check(self.make())
        self.assertEqual((s['phase'], s['error_code']), ('none', 'host_blocked'))

    def test_url_policy_allowlist(self):
        p = U.UrlPolicy()
        for ok in ('https://api.github.com/repos/a/b/releases/latest', 'https://github.com/a/b/releases/download/v1/x.exe',
                   'https://objects.githubusercontent.com/x', 'https://release-assets.githubusercontent.com/x', 'https://kr-aos.win/games.json'):
            p.check(ok)
        for bad in ('http://github.com/x', 'https://github.com.evil.com/x', 'https://evil.com/github.com', 'https://user@github.com/x',
                    'https://raw.githubusercontent.com/x', 'ftp://github.com/x', 'https://github.com:8443/x', 'https://www.kr-aos.win/x'):
            with self.assertRaises(U.UpdateError, msg=bad):
                p.check(bad)

    def test_fallback_source_uses_next_when_first_fails(self):
        dead = U.GitHubSource(REPO, 'http://127.0.0.1:1')
        good = U.GitHubSource(REPO, self.server.base)
        self.assertTrue(self.check(self.make(source=U.FallbackSource(dead, good)))['show'])
        self.assertEqual(self.check(self.make(source=U.FallbackSource(dead, dead)))['phase'], 'none')


class DownloadTests(Base):
    def go(self, **kw):
        upd = self.make(**kw)
        self.assertTrue(self.check(upd)['show'])
        self.assertEqual(upd.start_download(), {'ok': True})
        return upd

    def leftovers(self):
        folder = self.root / 'fake'
        return sorted(p.name for p in folder.iterdir()) if folder.is_dir() else []

    def test_success_launches_finisher_then_exits_old_launcher(self):
        upd = self.go()
        s = self.phase(upd, 'applying')
        self.assertEqual(s['progress'], 100)
        self.assertTrue(self.exited.wait(3), '옛 런처가 종료 요청을 받지 못함')
        (command, kw), = FakePopen.calls
        staged = self.root / 'fake' / self.server.exe_name
        token = handoff_token(command)
        self.assertRegex(token, r'^[0-9a-f]{24}$')
        self.assertEqual(command, [str(staged), '--finish-update', str(self.exe), str(os.getpid()), '--handoff', token,
                                   '--from-version', upd.current])   # 첫 전환: 옛 판(기록용)
        self.assertEqual(kw['env']['PYINSTALLER_RESET_ENVIRONMENT'], '1')
        self.assertEqual(staged.read_bytes(), self.server.exe_bytes)
        self.assertTrue((self.root / 'fake' / 'ready.json').is_file())
        self.assertEqual(self.exe.read_bytes(), b'OLD-EXE', '옛 exe 는 새 exe 가 교체하기 전에는 그대로여야 함')

    def test_hash_mismatch_is_rejected_and_nothing_launched(self):
        self.server.sums_hash = 'a' * 64
        upd = self.go()
        s = self.phase(upd, 'failed')
        self.assertEqual(s['error_code'], 'hash_mismatch')
        self.assertIn('확인값', s['text'])
        self.assertEqual(self.leftovers(), [])
        self.assertEqual(FakePopen.calls, [])
        self.assertFalse(self.exited.is_set())

    def test_checksum_file_without_this_exe_is_rejected(self):
        self.server.exe_name = 'Fake_KR_Patch_v2.2.10.exe'
        orig = self.server.sums_text
        self.server.sums_text = lambda: orig().replace('Fake_KR_Patch_v2.2.10.exe', 'Other.exe')
        s = self.phase(self.go(), 'failed')
        self.assertEqual(s['error_code'], 'hash_missing')
        self.assertEqual(FakePopen.calls, [])

    def test_size_mismatch_declared_vs_actual_rejected(self):
        self.server.declared_size = len(self.server.exe_bytes) + 10      # 릴리즈 목록의 크기와 실제가 다름
        s = self.phase(self.go(), 'failed')
        self.assertEqual(s['error_code'], 'size_mismatch')
        self.assertEqual(self.leftovers(), [])
        self.assertEqual(FakePopen.calls, [])

    def test_size_mismatch_when_server_sends_short_without_length(self):
        self.server.exe_mode = 'nocl_short'
        s = self.phase(self.go(), 'failed')
        self.assertEqual(s['error_code'], 'size_mismatch')
        self.assertEqual(self.leftovers(), [])

    def test_connection_cut_mid_download_then_retry_succeeds(self):
        self.server.exe_mode = 'cut'
        upd = self.go()
        s = self.phase(upd, 'failed')
        self.assertEqual(s['error_code'], 'interrupted')
        self.assertEqual(self.leftovers(), [], '끊긴 조각(.part)이 남으면 안 됨')
        self.assertEqual(FakePopen.calls, [])
        self.assertEqual((s['button'], s['kind']), ('다시 시도', 'bad'))
        self.server.exe_mode = 'ok'
        self.assertEqual(upd.start_download(), {'ok': True})
        self.phase(upd, 'applying')
        self.assertEqual(len(FakePopen.calls), 1)

    def test_cancel_during_download_cleans_up_and_returns_to_banner(self):
        self.server.exe_mode = 'slow'
        upd = self.go()
        self.assertTrue(wait_for(lambda: 0 < upd.state()['progress'] < 100 and upd.state()['phase'] == 'downloading'))
        self.assertTrue(upd.state()['cancel'])
        upd.cancel()
        s = self.phase(upd, 'available')
        self.assertEqual(self.leftovers(), [])
        self.assertEqual(s['button'], '업데이트')
        self.assertEqual(FakePopen.calls, [])

    def test_progress_text_while_downloading(self):
        self.server.exe_mode = 'slow'
        upd = self.go()
        self.assertTrue(wait_for(lambda: upd.state()['phase'] == 'downloading' and upd.state()['progress'] > 0))
        self.assertRegex(upd.state()['text'], r'받는 중… \d+%')
        upd.cancel()
        self.phase(upd, 'available')          # 뒤 스레드가 끝나 임시 파일을 닫을 때까지 기다림

    def test_refuses_while_install_job_is_running(self):
        upd = self.make(busy=lambda: True)
        self.check(upd)
        r = upd.start_download()
        self.assertFalse(r['ok'])
        self.assertIn('작업이 끝난 뒤', r['error'])
        self.assertEqual(self.server.downloads(), [])

    def test_not_frozen_cannot_apply(self):
        upd = self.make(exe_path=None)
        if upd.exe is not None:
            self.skipTest('frozen 환경')
        self.check(upd)
        self.assertFalse(upd.start_download()['ok'])

    def test_staged_file_is_rechecked_just_before_launch(self):
        upd = self.make()
        self.check(upd)
        exe, sums = upd._assets
        staged = U.download_update(upd._release, exe, sums, policy=LOCAL, dest_dir=self.root / 'fake', user_agent='t')
        staged.path.write_bytes(staged.path.read_bytes() + b'x')       # 받은 뒤 바꿔치기
        with self.assertRaises(U.UpdateError) as cm:
            upd._apply(staged)
        self.assertEqual(cm.exception.code, 'hash_mismatch')
        self.assertEqual(FakePopen.calls, [])

    def test_finisher_that_dies_immediately_is_a_failure_and_old_launcher_stays(self):
        class Dies(FakePopen):
            def wait(self, timeout=None):
                return 1
        upd = self.make(popen=Dies)
        self.check(upd)
        upd.start_download()
        s = self.phase(upd, 'failed')
        self.assertEqual(s['error_code'], 'launch')
        self.assertFalse(self.exited.is_set())

    def test_previous_failed_result_is_shown_once(self):
        self.root.mkdir(parents=True)
        (self.root / 'last_update.json').write_text('{"ok": false, "error": "교체 중 오류"}', encoding='utf-8')
        self.server.tag = 'v2.2.9'
        upd = self.make()
        s = self.check(upd)
        self.assertTrue(s['show'])
        self.assertEqual(s['action'], 'dismiss')
        self.assertIn('교체 중 오류', s['text'])
        upd.dismiss()
        self.assertFalse(upd.state()['show'])
        self.assertFalse((self.root / 'last_update.json').exists())

    def test_failed_rollback_does_not_claim_it_was_restored(self):
        self.root.mkdir(parents=True)
        (self.root / 'last_update.json').write_text(json.dumps({'ok': False, 'error': 'x', 'restore_path': 'C:\\a\\Game_v1.exe.old'}), encoding='utf-8')
        self.server.tag = 'v2.2.9'
        s = self.check(self.make())
        self.assertIn('되돌리지도 못했습니다', s['text'])
        self.assertIn('Game_v1.exe.old', s['text'])
        self.assertNotIn('원래 버전으로 계속', s['text'])


class FinishTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='fintest_')
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.root = base / 'updates'
        self.stage = self.root / 'fake'
        self.stage.mkdir(parents=True)
        self.new_bytes = b'MZ-NEW-' + os.urandom(4096)
        self.new = self.stage / 'Fake_KR_Patch_v2.2.10.exe'
        self.new.write_bytes(self.new_bytes)
        import json
        (self.stage / 'ready.json').write_text(json.dumps({'name': self.new.name, 'size': len(self.new_bytes),
                                                            'sha256': U.file_sha256(self.new), 'version': 'v2.2.10'}), encoding='utf-8')
        self.app = base / 'app'
        self.app.mkdir()
        self.old = self.app / 'Fake_KR_Patch_v2.2.9.exe'
        self.old.write_bytes(b'OLD-EXE')
        FakePopen.calls = []

    def run_finish(self, **kw):
        opts = dict(new_path=self.new, updates_root=self.root, wait_timeout=1.0, popen=FakePopen, wait_fn=lambda pid, t: True,
                    sleep=lambda s: time.sleep(0.01), confirm_timeout=0.3)
        opts.update(kw)
        opts.setdefault('confirm_grace', opts['confirm_timeout'])      # 시작 미확인 뒤 더 지켜보는 시간(시험은 짧게)
        return U.finish_update(self.old, 4242, **opts)

    def result(self):
        import json
        return json.loads((self.root / 'last_update.json').read_text(encoding='utf-8'))

    def test_swap_backs_up_old_as_dot_old_and_relaunches(self):
        self.assertEqual(self.run_finish(), U.FINISH_OK)
        self.assertEqual(self.old.read_bytes(), self.new_bytes)
        self.assertEqual(self.old.with_name(self.old.name + '.old').read_bytes(), b'OLD-EXE')
        self.assertFalse(self.old.with_name(self.old.name + '.new').exists())
        self.assertEqual(FakePopen.calls[0][0], [str(self.old.resolve())])
        self.assertTrue(self.result()['ok'])

    def test_second_update_replaces_stale_backup(self):
        self.old.with_name(self.old.name + '.old').write_bytes(b'ANCIENT')
        self.assertEqual(self.run_finish(), U.FINISH_OK)
        self.assertEqual(self.old.with_name(self.old.name + '.old').read_bytes(), b'OLD-EXE')

    def test_replace_failure_restores_original_exe(self):
        real = os.replace

        def flaky(src, dst):
            if str(src).endswith('.new'):                    # 마지막 단계(새 파일 → 옛 경로)에서 실패
                raise PermissionError('모의 교체 실패')
            return real(src, dst)
        self.assertEqual(self.run_finish(replace_fn=flaky), U.FINISH_RESTORED)
        self.assertEqual(self.old.read_bytes(), b'OLD-EXE', '원래 exe 가 그대로 돌아와야 함')
        self.assertFalse(self.old.with_name(self.old.name + '.new').exists())
        self.assertFalse(self.result()['ok'])
        self.assertEqual(FakePopen.calls[0][0], [str(self.old.resolve())], '복구한 원래 런처를 다시 띄움')

    def test_copy_failure_restores_original_exe(self):
        (self.app / (self.old.name + '.new')).mkdir()          # 임시 파일 자리를 폴더가 막고 있어 복사가 실패
        self.assertEqual(self.run_finish(), U.FINISH_RESTORED)
        self.assertEqual(self.old.read_bytes(), b'OLD-EXE')
        self.assertFalse(self.result()['ok'])

    @unittest.skipUnless(sys.platform == 'win32', '파일 잠금은 Windows 동작')
    def test_locked_old_exe_times_out_without_damage(self):
        with self.old.open('rb'):                              # 다른 프로세스가 쥐고 있는 것과 같은 잠금
            self.assertEqual(self.run_finish(wait_timeout=0.5), U.FINISH_RESTORED)
        self.assertEqual(self.old.read_bytes(), b'OLD-EXE')
        self.assertFalse(self.result()['ok'])

    @unittest.skipUnless(sys.platform == 'win32', '파일 잠금은 Windows 동작')
    def test_lock_released_in_time_succeeds(self):
        handle = self.old.open('rb')
        threading.Timer(0.4, handle.close).start()
        self.assertEqual(self.run_finish(wait_timeout=5, sleep=time.sleep), U.FINISH_OK)
        self.assertEqual(self.old.read_bytes(), self.new_bytes)

    def test_old_process_never_exits_means_no_change_and_no_second_instance(self):
        self.assertEqual(self.run_finish(wait_fn=lambda pid, t: False), U.FINISH_TIMEOUT)
        self.assertEqual(self.old.read_bytes(), b'OLD-EXE')
        self.assertEqual(FakePopen.calls, [])

    def test_refuses_new_exe_outside_updates_folder(self):
        rogue = self.app / 'rogue.exe'
        rogue.write_bytes(b'ROGUE')
        self.assertEqual(self.run_finish(new_path=rogue), U.FINISH_REFUSED)
        self.assertEqual(self.old.read_bytes(), b'OLD-EXE')

    def test_refuses_when_staged_file_differs_from_verified_one(self):
        self.new.write_bytes(self.new_bytes + b'!')
        self.assertEqual(self.run_finish(), U.FINISH_REFUSED)
        self.assertEqual(self.old.read_bytes(), b'OLD-EXE')

    def test_refuses_without_ready_marker_or_bad_old_path(self):
        (self.stage / 'ready.json').unlink()
        self.assertEqual(self.run_finish(), U.FINISH_REFUSED)
        self.assertEqual(U.finish_update(self.app / 'nope.exe', 1, new_path=self.new, updates_root=self.root, popen=FakePopen), U.FINISH_REFUSED)
        self.assertEqual(U.finish_update(self.app / 'x.txt', 1, new_path=self.new, updates_root=self.root, popen=FakePopen), U.FINISH_REFUSED)
        self.assertEqual(FakePopen.calls, [])

    def test_finish_update_main_parses_argv(self):
        self.assertIsNone(U.finish_update_main(['--debug']))
        self.assertEqual(U.finish_update_main(['--finish-update', 'only-one']), U.FINISH_REFUSED)


class SumsFormatTests(unittest.TestCase):
    H = 'b8a757ff514edf0baeb702f23fbd40adcaa70a1370e305d518ce48ab5c644c6a'
    G = 'e6366580f86c9e378fbf4119a18a672e3ded703d0d8a2961807f012beb7cbaa3'

    def test_public_sample_format_name_size_line_plus_bare_hash(self):
        text = 'SampleGame_KR_Patch_v2.2.9.exe  33974836 bytes\n' + self.H + '\n'
        self.assertEqual(U.parse_sums(text, 'SampleGame_KR_Patch_v2.2.9.exe'), (self.H, 33974836))

    def test_sample_format_hash_two_spaces_name_crlf(self):
        self.assertEqual(U.parse_sums(self.G + '  SampleGame_KR_Patch_v2.0.0.exe\r\n', 'SampleGame_KR_Patch_v2.0.0.exe'), (self.G, None))

    def test_multi_line_sums_picks_the_exe_line_and_star_or_path_forms(self):
        text = '%s  RELEASE_NOTES.md\r\n%s *dist\\OtherGame_KR_Patch_v1.4.exe\r\n%s  README.md\r\n' % ('a' * 64, self.G, 'b' * 64)
        self.assertEqual(U.parse_sums(text, 'othergame_kr_patch_v1.4.EXE'), (self.G, None))

    def test_bare_hash_only_file_is_accepted_when_exactly_one(self):
        self.assertEqual(U.parse_sums(self.H + '\n', 'x.exe'), (self.H, None))
        with self.assertRaises(U.UpdateError):
            U.parse_sums(self.H + '\n' + self.G + '\n', 'x.exe')            # 해시가 둘 → 어느 것인지 모름

    def test_other_files_line_or_other_name_is_not_accepted(self):
        with self.assertRaises(U.UpdateError):
            U.parse_sums('Other.exe  100 bytes\n' + self.H + '\n', 'x.exe')   # 크기 줄이 다른 파일 것
        with self.assertRaises(U.UpdateError):
            U.parse_sums('%s  Other.exe\n%s\n' % (self.G, self.H), 'x.exe')   # 다른 파일 줄이 있으면 단독 해시를 이 exe 것으로 보지 않음
        with self.assertRaises(U.UpdateError):
            U.parse_sums('', 'x.exe')
        with self.assertRaises(U.UpdateError):
            U.parse_sums('zz' * 32 + '  x.exe', 'x.exe')                           # 16진수가 아님

    def test_standard_output_of_make_sha256_roundtrips(self):
        from launcher_common import make_sha256
        with tempfile.TemporaryDirectory() as d:
            exe = Path(d) / 'SampleGame_KR_Patch_v2.2.10.exe'
            exe.write_bytes(b'x' * 10)
            text = make_sha256.make(exe).read_bytes().decode('ascii')
            self.assertEqual(text, '%s  %s\n' % (U.file_sha256(exe), exe.name))


class OldChecksumFormatDownloadTests(Base):
    def go(self):
        upd = self.make()
        self.assertTrue(self.check(upd)['show'])
        upd.start_download()
        return upd

    def test_download_works_with_old_sample_style_checksum_file(self):
        import hashlib
        s = self.server
        s.sums_text = lambda: '%s  %d bytes\n%s\n' % (s.exe_name, len(s.exe_bytes), hashlib.sha256(s.exe_bytes).hexdigest())
        self.phase(self.go(), 'applying')
        self.assertEqual(len(FakePopen.calls), 1)

    def test_size_written_in_checksum_file_must_match_release_size(self):
        import hashlib
        s = self.server
        s.sums_text = lambda: '%s  %d bytes\n%s\n' % (s.exe_name, len(s.exe_bytes) + 1, hashlib.sha256(s.exe_bytes).hexdigest())
        st = self.phase(self.go(), 'failed')
        self.assertEqual(st['error_code'], 'size_mismatch')
        self.assertEqual(FakePopen.calls, [])
        self.assertEqual(s.downloads(), ['/dl/SHA256.txt'], '크기가 안 맞으면 exe 는 받지도 않음')


class CatalogSourceTests(Base):
    """허브 공개 목록(/hub/catalog.json)을 업데이트 출처로 쓰는 경우: 먼저 목록, 실패하면 GitHub."""

    def row(self, **kw):
        import hashlib
        row = {'slug': 'fake', 'name_ko': 'x', 'steam_url': 'https://store.steampowered.com/app/1/', 'repo': 'magicianaos/Repo-fake', 'tag': 'v2.2.10',
               'launcher_asset': self.server.exe_name, 'size': len(self.server.exe_bytes), 'sha256': hashlib.sha256(self.server.exe_bytes).hexdigest(),
               'supported_build': '1', 'patch_version': '2.2.10', 'steam_appid': 1, 'install_kind': 'launcher_exe', 'auto_install': False, 'cli_ready': True,
               'prerelease': False}
        row.update(kw)
        return row

    def publish(self, *rows, schema=1):
        import json
        self.server.extra['/hub/catalog.json'] = json.dumps({'schema_version': schema, 'games': list(rows)}).encode()

    def source(self, *, fallback=True):
        cat = U.CatalogSource('fake', self.server.base + '/hub/catalog.json', self.server.base)
        return U.FallbackSource(cat, U.GitHubSource(REPO, self.server.base)) if fallback else cat

    def test_banner_from_catalog_and_download_checked_against_catalog_hash_without_sums_file(self):
        self.publish(self.row())
        self.server.with_sums = False                                   # GitHub 쪽에는 SHA256.txt 가 없어도(목록이 해시를 알려 줌)
        upd = self.make(source=self.source(fallback=False))
        s = self.check(upd)
        self.assertEqual(s['text'], '새 버전 v2.2.10이 있습니다')
        self.assertEqual(self.server.requests, ['/hub/catalog.json'], 'GitHub 조회 한도를 쓰지 않고 목록만 읽음')
        upd.start_download()
        self.phase(upd, 'applying')
        self.assertNotIn('/dl/SHA256.txt', self.server.requests)
        self.assertTrue(any('/releases/download/v2.2.10/' in r for r in self.server.requests))
        self.assertEqual(len(FakePopen.calls), 1)

    def test_catalog_hash_mismatch_is_rejected(self):
        self.publish(self.row(sha256='a' * 64))
        upd = self.make(source=self.source(fallback=False))
        self.check(upd)
        upd.start_download()
        s = self.phase(upd, 'failed')
        self.assertEqual(s['error_code'], 'hash_mismatch')
        self.assertEqual(FakePopen.calls, [])

    def test_catalog_size_mismatch_is_rejected(self):
        self.publish(self.row(size=len(self.server.exe_bytes) + 3))
        upd = self.make(source=self.source(fallback=False))
        self.check(upd)
        upd.start_download()
        self.assertEqual(self.phase(upd, 'failed')['error_code'], 'size_mismatch')

    def test_fallback_to_github_when_catalog_missing_or_bad(self):
        for setup in (lambda: self.server.extra.clear(), lambda: self.server.extra.update({'/hub/catalog.json': b'<html>x</html>'}),
                      lambda: self.publish(self.row(repo='someone/else')), lambda: self.publish(self.row(slug='other')), lambda: self.publish(self.row(), schema=2)):
            setup()
            self.assertTrue(self.check(self.make(source=self.source()))['show'])          # GitHub 로 넘어가 새 버전 발견
        self.server.extra.clear()
        self.assertEqual(self.check(self.make(source=self.source(fallback=False)))['phase'], 'none')   # 목록만 쓰면 조용히 없음

    def test_catalog_rows_are_validated(self):
        bad_rows = (self.row(repo='magicianaos/x/../y'), self.row(tag='v1/../2'), self.row(launcher_asset='..\\evil.exe'), self.row(launcher_asset='x.zip'),
                    self.row(sha256='zz'), self.row(size=0), self.row(size=True), self.row(install_kind='zip'))
        for bad in bad_rows:
            self.publish(bad)
            with self.assertRaises(U.UpdateError, msg=str(bad)):
                self.source(fallback=False).fetch(LOCAL, 2.0, 'ua')

    def test_catalog_older_or_same_version_shows_no_banner_and_prerelease_tag_ignored(self):
        self.publish(self.row(tag='v2.2.9'))
        self.assertFalse(self.check(self.make(source=self.source(fallback=False)))['show'])
        self.publish(self.row(tag='v2.3.0-test1'))
        self.assertFalse(self.check(self.make(source=self.source(fallback=False)))['show'])

    def test_default_catalog_url_is_the_hub_address(self):
        self.assertEqual(U.HUB_CATALOG_URL, 'https://kr-aos.win/hub/catalog.json')
        U.UrlPolicy().check(U.HUB_CATALOG_URL)


class WaitForPidTests(unittest.TestCase):
    def test_waits_for_real_process_and_times_out_when_alive(self):
        child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(1.0)'],
                                 creationflags=0x08000000 if sys.platform == 'win32' else 0)   # 시험 중 콘솔 창 안 뜨게
        try:
            t0 = time.monotonic()
            self.assertFalse(U.wait_for_pid_exit(child.pid, 0.2))                # 아직 살아 있음
            self.assertTrue(U.wait_for_pid_exit(child.pid, 10))                  # 끝날 때까지 기다림
            self.assertGreater(time.monotonic() - t0, 0.5)
        finally:
            child.kill()
            child.wait()
        self.assertTrue(U.wait_for_pid_exit(child.pid, 1))                        # 이미 없는 프로세스


class Sha256FileTests(unittest.TestCase):
    def test_make_sha256_roundtrip(self):
        from launcher_common import make_sha256
        with tempfile.TemporaryDirectory() as d:
            exe = Path(d) / 'Fake_KR_Patch_v1.exe'
            exe.write_bytes(b'abc')
            target = make_sha256.make(exe)
            self.assertEqual(U.parse_sums(target.read_text(encoding='utf-8'), exe.name), (U.file_sha256(exe), None))


if __name__ == '__main__':
    unittest.main()
