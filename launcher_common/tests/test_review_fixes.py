"""업데이트 고침과 패치 설치 자동 이어가기 시험.

가짜 서버(127.0.0.1)·임시 폴더·가짜 프로세스만 쓴다. 게임 폴더·실제 주소·실제 %LOCALAPPDATA%\\KR-AOS 는 쓰지 않는다.
실행: launcher_common\\tests 에서  py -3 -m unittest -v test_review_fixes
"""
import ctypes
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from fake_server import FakeGitHub  # noqa: E402
from launcher_common import updater as U  # noqa: E402
from launcher_common import testguard as _net_guard  # noqa: E402
_net_guard.block_real_update_network(U)          # 기본 업데이트 폴더는 임시 폴더, 실제 주소는 막음(가짜 서버만)
from test_updater import LOCAL, FakePopen, ReadyPopen, wait_for  # noqa: E402
from test_update_flow import REPO, ConfirmPopen, FinishFlowBase, FlowBase  # noqa: E402



def reset_flags():
    U._STARTED_BY_UPDATE, U._PENDING_CONFIRM = False, None


# ---------------------------------------------------------------- 1. 15분 캐시
class CacheWindowTests(FlowBase):
    def _age_cache(self, delta):
        path = next((self.root / 'cache').glob('github-*.json'))
        data = json.loads(path.read_text(encoding='utf-8'))
        data['checked'] += delta
        path.write_text(json.dumps(data), encoding='utf-8')

    def test_two_minutes_old_cache_is_still_used(self):
        """옛 조건(now - 60 <= checked)은 60초 만에 풀렸다. 2분 지난 캐시도 15분 안이면 써야 한다."""
        self.check(self.make())
        self._age_cache(-120)
        self.assertEqual(self.check(self.make())['phase'], 'available')
        self.assertEqual(len(self.server.api_calls()), 1, '2분 경과: 캐시 적중')
        self._age_cache(-(14 * 60 - 120))                        # 모두 14분 지남
        self.check(self.make())
        self.assertEqual(len(self.server.api_calls()), 1, '14분 경과: 아직 캐시')

    def test_future_timestamp_is_ignored(self):
        self.check(self.make())
        self._age_cache(+300)                                     # 시계가 뒤로 갔을 때(5분 뒤 시각)
        self.check(self.make())
        self.assertEqual(len(self.server.api_calls()), 2, '미래 시각 캐시는 버리고 다시 조회')

    def test_bool_timestamp_is_ignored(self):
        self.check(self.make())
        path = next((self.root / 'cache').glob('github-*.json'))
        data = json.loads(path.read_text(encoding='utf-8'))
        data['checked'] = True
        path.write_text(json.dumps(data), encoding='utf-8')
        self.check(self.make())
        self.assertEqual(len(self.server.api_calls()), 2)


# ---------------------------------------------------------------- 2·4. 시작 확인(확인됨/미확인 분리, 창 뜬 뒤)
class LateThenConfirmPopen(FakePopen):
    """다시 켠 런처가 늦게(0.4초 뒤) 「시작됨」을 적음 — 30초를 넘긴 뒤 창이 뜬 경우 흉내."""
    def __init__(self, command, **kw):
        super().__init__(command, **kw)
        path = kw['env'].get(U.CONFIRM_ENV)
        if path:
            threading.Timer(0.4, lambda: Path(path).write_text('{"state": "started"}', encoding='utf-8')).start()


class DiesLaterPopen(FakePopen):
    """확인 시간을 넘겨 살아 있다가(오류 창 등) 「시작됨」 없이 꺼지는 새 런처. 되돌린 원래 런처는 살아 있음."""
    def __init__(self, command, **kw):
        super().__init__(command, **kw)
        self.dies_at = time.monotonic() + 0.5 if kw['env'].get(U.CONFIRM_ENV) else None

    def wait(self, timeout=None):
        if self.dies_at is not None and time.monotonic() >= self.dies_at:
            return 1
        return super().wait(timeout)


class ConfirmSplitTests(FinishFlowBase):
    def log(self):
        return (self.root / 'finish_update.log').read_text(encoding='utf-8')

    def test_confirmed_launch_is_recorded_as_confirmed(self):
        new = self.stage(self.root)
        self.assertEqual(self.run_finish(new, popen=ConfirmPopen), U.FINISH_OK)
        r = self.result()
        self.assertEqual((r['ok'], r['confirmed'], r['slug']), (True, True, 'fake'))
        self.assertIn('새 런처 시작 확인', self.log())

    def test_timeout_without_confirm_is_unconfirmed_not_success_log(self):
        new = self.stage(self.root)
        self.assertEqual(self.run_finish(new, confirm_timeout=0.2, confirm_grace=0.4), U.FINISH_OK)
        r = self.result()
        self.assertTrue(r['ok'], '교체는 끝났고 새 판이 실행 중')
        self.assertIs(r['confirmed'], False)
        self.assertNotIn('새 런처 시작 확인', self.log())
        self.assertIn('새 런처 시작 미확인', self.log())

    def test_late_confirm_within_grace_becomes_confirmed(self):
        new = self.stage(self.root)
        self.assertEqual(self.run_finish(new, popen=LateThenConfirmPopen, confirm_timeout=0.2, confirm_grace=3.0), U.FINISH_OK)
        r = self.result()
        self.assertIs(r['confirmed'], True)
        self.assertIn('늦게 확인', self.log())

    def test_exit_without_confirm_during_grace_is_rolled_back(self):
        new = self.stage(self.root)
        self.assertEqual(self.run_finish(new, popen=DiesLaterPopen, confirm_timeout=0.2, confirm_grace=3.0), U.FINISH_RESTORED)
        self.assertEqual(self.old.read_bytes(), b'OLD-EXE')
        self.assertFalse(self.result()['ok'])

    # [뺌] 릴리즈 점검 도구의 시험


class DeferredConfirmTests(unittest.TestCase):
    def setUp(self):
        reset_flags()
        self.addCleanup(reset_flags)
        self.tmp = tempfile.TemporaryDirectory(prefix='confirm_')
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / 'updates'
        self.path = self.root / 'handoff' / 'confirm-abcdef123456.json'
        self.addCleanup(lambda: [os.environ.pop(k, None) for k in (U.CONFIRM_ENV, U.PROBE_ENV)])

    def test_not_written_until_window_is_up(self):
        os.environ[U.CONFIRM_ENV] = str(self.path)
        self.assertIsNone(U.finish_update_main([], updates_root=self.root))
        self.assertFalse(self.path.exists())
        self.assertTrue(U.started_by_update())
        self.assertTrue(U.confirm_started())
        self.assertEqual(json.loads(self.path.read_text(encoding='utf-8'))['state'], 'started')

    def test_old_entry_point_can_opt_out(self):
        os.environ[U.CONFIRM_ENV] = str(self.path)
        self.assertIsNone(U.finish_update_main([], defer_confirm=False, updates_root=self.root))
        self.assertTrue(self.path.is_file(), 'defer_confirm=False: 옛 동작(바로 적음)')

    def test_probe_mode_writes_immediately_and_exits(self):
        os.environ[U.CONFIRM_ENV], os.environ[U.PROBE_ENV] = str(self.path), '1'
        self.assertEqual(U.finish_update_main([], updates_root=self.root), 0)
        self.assertTrue(self.path.is_file())

    def test_path_outside_updates_root_is_refused(self):
        other = Path(self.tmp.name) / 'other' / 'handoff' / 'confirm-abcdef123456.json'
        os.environ[U.CONFIRM_ENV] = str(other)
        self.assertIsNone(U.finish_update_main([], updates_root=self.root))
        self.assertFalse(U.confirm_started())
        self.assertFalse(other.exists(), '업데이트 폴더 밖이면 적지 않음')
        self.assertFalse(U.started_by_update())

    def test_self_updater_start_check_confirms(self):
        """창의 init() 에서 업데이트 조회를 시작하는 런처는 따로 부르지 않아도 창이 뜬 뒤 적힌다."""
        os.environ[U.CONFIRM_ENV] = str(self.path)
        U.finish_update_main([], updates_root=self.root)
        server = FakeGitHub().start()
        self.addCleanup(server.stop)
        upd = U.SelfUpdater(slug='fake', current_version='v9.9.9', source=U.GitHubSource(REPO, server.base), policy=LOCAL,
                            updates_root=self.root, timeout=1.0)
        self.assertFalse(self.path.exists(), 'SelfUpdater 를 만들기만 해서는 적지 않음')
        upd.start_check()
        self.assertTrue(self.path.is_file())


# ---------------------------------------------------------------- 3. 교체 안정성
class SwapRobustnessTests(FinishFlowBase):
    def test_copies_are_flushed_to_disk(self):
        new = self.stage(self.root)
        seen = []
        real = U._copy_fsync
        with mock.patch.object(U, '_copy_fsync', side_effect=lambda a, b: seen.append(Path(b).name) or real(a, b)):
            with mock.patch.object(U.os, 'fsync', wraps=os.fsync) as fsync:
                self.assertEqual(self.run_finish(new, popen=ConfirmPopen), U.FINISH_OK)
        self.assertEqual(seen, [self.old.name + '.new', self.old.name + '.old.tmp'])
        self.assertGreaterEqual(fsync.call_count, 2)

    def test_low_space_on_launcher_drive_is_refused_before_ready(self):
        new = self.stage(self.root)
        with mock.patch.object(U, 'disk_free', return_value=1024):
            self.assertEqual(self.run_finish(new, handoff='tok12345abcd'), U.FINISH_REFUSED)
        info = json.loads((self.root / 'handoff' / 'tok12345abcd.json').read_text(encoding='utf-8'))
        self.assertEqual((info['state'], info['code']), ('refused', 'disk_target'))
        self.assertIn('disk_target', U.MESSAGES)
        self.assertEqual(self.old.read_bytes(), b'OLD-EXE')
        self.assertEqual(FakePopen.calls, [], '옛 런처가 닫히지 않았으니 아무것도 켜지 않음')

    def test_space_rule_is_new_size_twice_plus_32mib(self):
        new = self.stage(self.root)
        need = max(len(self.new_bytes) + len(b'OLD-EXE'), len(self.new_bytes) * 2) + 32 * 1024 * 1024
        with mock.patch.object(U, 'disk_free', return_value=need - 1):
            self.assertEqual(self.run_finish(new), U.FINISH_REFUSED)
        with mock.patch.object(U, 'disk_free', return_value=need):
            self.assertEqual(self.run_finish(new, popen=ConfirmPopen), U.FINISH_OK)

    def test_antivirus_lock_on_copy_and_hash_is_retried(self):
        new = self.stage(self.root)
        real_copy, real_hash = U._copy_fsync, U.file_sha256
        fails = {'copy': 2, 'hash': 2}

        def flaky_copy(a, b):
            if fails['copy']:
                fails['copy'] -= 1
                raise PermissionError('모의 백신 잠금(복사)')
            return real_copy(a, b)

        def flaky_hash(p):
            if str(p).endswith('.new') and fails['hash']:
                fails['hash'] -= 1
                raise PermissionError('모의 백신 잠금(해시)')
            return real_hash(p)
        with mock.patch.object(U, '_copy_fsync', flaky_copy), mock.patch.object(U, 'file_sha256', flaky_hash):
            self.assertEqual(self.run_finish(new, popen=ConfirmPopen, wait_timeout=3), U.FINISH_OK)
        self.assertEqual(self.old.read_bytes(), self.new_bytes)
        self.assertEqual(fails, {'copy': 0, 'hash': 0})

    def test_failed_backup_copy_keeps_previous_dot_old(self):
        new = self.stage(self.root)
        backup = self.old.with_name(self.old.name + '.old')
        backup.write_bytes(b'PREVIOUS-BACKUP')
        real_copy = U._copy_fsync

        def half_backup(a, b):
            if str(b).endswith('.old.tmp'):
                Path(b).write_bytes(b'HALF')                      # 반쯤 쓰다가 공간 부족
                raise OSError(28, '모의 공간 부족')
            return real_copy(a, b)
        with mock.patch.object(U, '_copy_fsync', half_backup):
            self.assertEqual(self.run_finish(new, wait_timeout=0.3), U.FINISH_RESTORED)
        self.assertEqual(self.old.read_bytes(), b'OLD-EXE')
        self.assertEqual(backup.read_bytes(), b'PREVIOUS-BACKUP', '기존 .old 는 깨지지 않음')
        self.assertFalse(self.old.with_name(self.old.name + '.old.tmp').exists())
        self.assertFalse(self.old.with_name(self.old.name + '.new').exists())

    def test_abort_written_as_old_launcher_exits_is_still_honoured(self):
        new = self.stage(self.root)
        hfile = self.root / 'handoff' / 'tok12345abcd.json'

        def wait_fn(pid, t):
            U._write_json(hfile, {'state': 'abort'})              # 끝나는 바로 그 순간 취소를 적음
            return True
        self.assertEqual(self.run_finish(new, handoff='tok12345abcd', wait_fn=wait_fn), U.FINISH_REFUSED)
        self.assertEqual(self.old.read_bytes(), b'OLD-EXE')


# ---------------------------------------------------------------- 9. OpenProcess 권한 거부
class FakeK32:
    def __init__(self, first_error, query_handle, alive_polls=0):
        self.first_error, self.query_handle, self.alive_polls = first_error, query_handle, alive_polls
        self.opened, self.err = [], 0

    def OpenProcess(self, access, inherit, pid):
        self.opened.append(access)
        if access == 0x00100000:
            self.err = self.first_error
            return 0
        self.err = U.ERROR_ACCESS_DENIED if not self.query_handle else 0
        return self.query_handle

    def GetExitCodeProcess(self, handle, ref):
        ref._obj.value = U.STILL_ACTIVE if self.alive_polls > 0 else 0
        self.alive_polls -= 1
        return 1

    def WaitForSingleObject(self, handle, ms):
        return 0

    def CloseHandle(self, handle):
        return 1


@unittest.skipUnless(sys.platform == 'win32', 'Windows 프로세스 핸들 동작')
class ParentWaiterDeniedTests(FinishFlowBase):
    def run_with(self, k32, **kw):
        new = self.stage(self.root)
        with mock.patch.object(U, '_k32', return_value=k32), mock.patch.object(U, '_last_error', side_effect=lambda: k32.err):
            return self.run_finish(new, wait_fn=None, handoff='tok12345abcd', **kw)

    def test_access_denied_everywhere_is_refused_not_treated_as_exited(self):
        k32 = FakeK32(U.ERROR_ACCESS_DENIED, 0)
        self.assertEqual(self.run_with(k32), U.FINISH_REFUSED)
        self.assertEqual(self.old.read_bytes(), b'OLD-EXE')
        info = json.loads((self.root / 'handoff' / 'tok12345abcd.json').read_text(encoding='utf-8'))
        self.assertEqual(info['state'], 'refused', '「준비됨」을 보내지 않으므로 옛 런처는 열린 채로 남음')

    def test_access_denied_then_query_handle_polls_exit_code(self):
        k32 = FakeK32(U.ERROR_ACCESS_DENIED, 1234, alive_polls=3)
        self.assertEqual(self.run_with(k32, popen=ConfirmPopen, wait_timeout=3), U.FINISH_OK)
        self.assertEqual(k32.opened, [0x00100000, 0x00001000])
        self.assertEqual(self.old.read_bytes(), self.new_bytes)

    def test_process_already_gone_is_still_exited(self):
        k32 = FakeK32(87, 0)                                      # ERROR_INVALID_PARAMETER: pid 없음
        self.assertEqual(self.run_with(k32, popen=ConfirmPopen), U.FINISH_OK)
        self.assertEqual(k32.opened, [0x00100000])


# ---------------------------------------------------------------- 5. 종료 안전 타이머
class ExitTimerTests(FlowBase):
    def test_hung_exit_fn_is_followed_by_hard_exit(self):
        hard = threading.Event()
        release = threading.Event()
        self.addCleanup(release.set)
        upd = self.make(exit_fn=lambda: release.wait(10), hard_exit=lambda code: hard.set(), exit_grace=0.3)
        self.check(upd)
        upd.start_download()
        self.assertTrue(hard.wait(8), 'exit_fn(창 닫기)이 멈춰도 강제 종료')

    def test_normal_exit_fn_cancels_timer(self):
        hard = threading.Event()
        upd = self.make(hard_exit=lambda code: hard.set(), exit_grace=0.2)
        self.check(upd)
        upd.start_download()
        self.assertTrue(self.exited.wait(8))
        time.sleep(0.5)
        self.assertFalse(hard.is_set())


# ---------------------------------------------------------------- 6. SHA256.txt 받기도 마감·상한·취소 안에
class SumsDownloadLimitTests(FlowBase):
    def setUp(self):
        super().setUp()
        self.server.tag = 'v2.2.10'

    def staged_files(self):
        folder = self.root / 'fake'
        return sorted(p.name for p in folder.iterdir()) if folder.is_dir() else []

    def test_trickling_sums_file_hits_deadline(self):
        self.server.sums_mode = 'trickle'
        upd = self.make(source=U.GitHubSource(REPO, self.server.base), timeout=1.0)
        self.check(upd)
        t0 = time.monotonic()
        upd.start_download()
        st = self.phase(upd, 'failed', timeout=10)
        self.assertLess(time.monotonic() - t0, 5, '조금씩 흘려 보내도 마감(1초 근처)에 멈춤')
        self.assertEqual(st['error_code'], 'network')

    def test_cancel_while_waiting_for_sums_file(self):
        self.server.sums_mode = 'hang'
        upd = self.make(source=U.GitHubSource(REPO, self.server.base), timeout=5.0)
        self.check(upd)
        upd.start_download()
        time.sleep(0.3)
        upd.cancel()
        self.phase(upd, 'available', timeout=3)
        self.assertEqual(self.server.downloads(), ['/dl/SHA256.txt'], 'exe 는 받지 않음')

    def test_sums_time_counts_toward_total_limit(self):
        self.server.sums_mode = 'trickle'
        upd = self.make(source=U.GitHubSource(REPO, self.server.base), timeout=5.0, download_total=0.6)
        self.check(upd)
        upd.start_download()
        st = self.phase(upd, 'failed', timeout=10)
        self.assertIn(st['error_code'], ('too_slow', 'network'))
        self.assertNotIn('/dl/%s' % self.server.exe_name, self.server.downloads())

    def test_fetch_bytes_uses_read1(self):
        self.server.sums_mode = 'trickle'
        t0 = time.monotonic()
        with self.assertRaises(U.UpdateError):
            U.fetch_bytes(self.server.base + '/dl/SHA256.txt', LOCAL, U.MAX_SUMS, 0.8, 'test')
        self.assertLess(time.monotonic() - t0, 3)


# ---------------------------------------------------------------- 8. 이름·경로 검사
class NameAndPathTests(FlowBase):
    def test_download_update_rejects_unsafe_exe_name(self):
        victim = Path(self.tmp.name) / 'victim.exe'
        victim.write_bytes(b'KEEP')
        for name in ('..\\victim.exe', '../victim.exe', str(victim), 'a b.exe', 'x.exe.part'):
            with self.subTest(name):
                exe = U.Asset(name, self.server.base + '/dl/x.exe', 10, 'a' * 64)
                with self.assertRaises(U.UpdateError) as cm:
                    U.download_update(U.LatestRelease('v2.2.10'), exe, None, policy=LOCAL, dest_dir=self.root / 'fake', user_agent='t')
                self.assertEqual(cm.exception.code, 'no_asset')
        self.assertEqual(victim.read_bytes(), b'KEEP')

    def test_repo_dot_segments_are_refused(self):
        for repo in ('magicianaos/..', 'magicianaos/.', '../x', 'a/b/c', 'magicianaos/'):
            with self.subTest(repo):
                self.assertFalse(U.valid_repo(repo))
                with self.assertRaises(ValueError):
                    U.GitHubSource(repo)
        with self.assertRaises(ValueError):
            U.CatalogSource('fake', repo='magicianaos/..')
        self.assertTrue(U.valid_repo('magicianaos/KR-AOS.SampleGame_1', 'magicianaos'))
        self.assertFalse(U.valid_repo('someone/KR', 'magicianaos'))

    def test_catalog_row_with_dot_repo_is_refused(self):
        self.publish(repo='magicianaos/..')
        src = U.CatalogSource('fake', self.server.base + '/hub/catalog.json', self.server.base)
        with self.assertRaises(U.UpdateError):
            src.fetch(LOCAL, 2.0, 't')

    def test_catalog_asset_url_is_encoded(self):
        self.publish()
        src = U.CatalogSource('fake', self.server.base + '/hub/catalog.json', self.server.base, repo=REPO)
        rel = src.fetch(LOCAL, 2.0, 't')
        self.assertTrue(rel.assets[0].url.endswith('/releases/download/v2.2.10/Fake_KR_Patch_v2.2.10.exe'))
        with mock.patch.object(U, 'quote', wraps=U.quote) as q:
            src.fetch(LOCAL, 2.0, 't')
        self.assertIn(mock.call('Fake_KR_Patch_v2.2.10.exe', safe=''), q.call_args_list)

    # [뺌] 홈페이지 도구와 이름 규칙이 같은지 보는 시험


# ---------------------------------------------------------------- 10. last_update.json 은 그 게임만
class ResultSlugTests(FlowBase):
    def write_result(self, **data):
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / 'last_update.json').write_text(json.dumps(data), encoding='utf-8')

    def test_other_games_result_is_left_alone(self):
        self.write_result(ok=False, slug='another-game', error='실패')
        upd = self.make()
        upd._consume_last_result()
        self.assertTrue((self.root / 'last_update.json').is_file(), '다른 게임 런처의 결과는 지우지 않음')
        self.assertFalse(upd.state()['show'])

    def test_own_result_is_shown_once(self):
        self.write_result(ok=False, slug='fake', error='실패')
        upd = self.make()
        upd._consume_last_result()
        self.assertFalse((self.root / 'last_update.json').exists())
        self.assertIn('이전 업데이트가 끝나지 않아', upd.state()['text'])

    def test_legacy_result_without_slug_is_still_read(self):
        self.write_result(ok=False, error='옛 기록')
        upd = self.make()
        upd._consume_last_result()
        self.assertFalse((self.root / 'last_update.json').exists())


# ---------------------------------------------------------------- 7. 시험 차단 장치: 리다이렉트 대상
class TestguardRedirectTests(FlowBase):
    def test_redirect_from_fake_server_to_real_host_is_blocked_before_connecting(self):
        self.server.api_redirect = 'http://example.invalid/repos/x/releases/latest'
        policy = U.UrlPolicy(hosts=('127.0.0.1', 'example.invalid'), schemes=('http',), ports=None)
        with self.assertRaises(U.UpdateError) as cm:
            U.GitHubSource(REPO, self.server.base).fetch(policy, 2.0, 't')
        self.assertIn('시험 중에는 실제 주소를 부르지 않음', str(cm.exception))

    def test_user_dirs_of_launcher_module_move_to_temp(self):
        """시험 중 런처의 사용자 데이터 경로를 임시 폴더로 돌린다."""
        import types
        real = Path(os.environ.get('LOCALAPPDATA') or (Path.home() / 'AppData' / 'Local')) / 'KR-AOS'
        mod = types.ModuleType('fake_launcher')
        mod.DATA_DIR = real / 'FakeGame'
        mod.LOG_FILE = real / 'FakeGame' / 'launcher_log.txt'
        mod.OTHER = Path(tempfile.gettempdir()) / 'elsewhere.json'
        root = _net_guard.isolate_user_dirs(mod)
        self.assertEqual(mod.LOG_FILE, root / 'KR-AOS' / 'FakeGame' / 'launcher_log.txt')
        self.assertEqual(mod.DATA_DIR, root / 'KR-AOS' / 'FakeGame')
        self.assertEqual(mod.OTHER, Path(tempfile.gettempdir()) / 'elsewhere.json')
        self.assertIs(_net_guard.isolate_user_dirs(mod), root)

    def test_guard_is_installed_once(self):
        self.assertIs(_net_guard.block_real_update_network(U), U._kr_aos_test_root)
        self.assertEqual(U._Redirect.__name__, 'GuardedRedirect')


# ---------------------------------------------------------------- 작업 4: 패치 설치 자동 이어가기
class ResumeInstallTests(FlowBase):
    def setUp(self):
        super().setUp()
        reset_flags()
        self.addCleanup(reset_flags)
        self.server.tag = 'v2.2.10'

    def resume_file(self):
        return self.root / 'handoff' / 'resume-fake.json'

    def update_with(self, installed, popen=ReadyPopen):
        upd = self.make(source=U.GitHubSource(REPO, self.server.base), patch_installed=installed, popen=popen)
        self.check(upd)
        upd.start_download()
        return upd

    def test_old_launcher_records_installed_patch_before_handoff(self):
        self.update_with(lambda: True)
        self.assertTrue(self.exited.wait(8))
        data = json.loads(self.resume_file().read_text(encoding='utf-8'))
        self.assertEqual((data['slug'], data['patch_installed'], data['from_version'], data['to_version']),
                         ('fake', True, 'v2.2.9', 'v2.2.10'))

    def test_not_installed_or_check_error_writes_nothing(self):
        self.resume_file().parent.mkdir(parents=True, exist_ok=True)
        self.resume_file().write_text('{"stale": 1}', encoding='utf-8')
        self.update_with(lambda: False)
        self.assertTrue(self.exited.wait(8))
        self.assertFalse(self.resume_file().exists(), '깔려 있지 않으면 지난 기록도 지움')

        def boom():
            raise RuntimeError('Steam 확인 실패')
        self.exited.clear()
        upd = self.update_with(boom)
        self.assertTrue(self.exited.wait(8))
        self.assertFalse(self.resume_file().exists(), '확인 실패는 「깔려 있지 않음」(자동 설치 안 함)')
        self.assertTrue(upd.applying)

    def test_failed_handoff_drops_the_record(self):
        ReadyPopen.reply = {'state': 'refused', 'code': 'no_write', 'reason': '모의 거부'}
        upd = self.update_with(lambda: True)
        self.phase(upd, 'failed')
        self.assertFalse(self.resume_file().exists())

    def test_finisher_rollback_drops_the_record(self):
        from test_update_flow import CrashPopen
        base = Path(self.tmp.name)
        stage = self.root / 'fake'
        stage.mkdir(parents=True)
        new = stage / 'Fake_KR_Patch_v2.2.10.exe'
        new.write_bytes(b'MZ-NEW')
        (stage / 'ready.json').write_text(json.dumps({'name': new.name, 'size': 6, 'sha256': U.file_sha256(new),
                                                      'version': 'v2.2.10'}), encoding='utf-8')
        U._write_json(self.resume_file(), {'v': 1, 'slug': 'fake', 'patch_installed': True, 'to_version': 'v2.2.10', 'at': time.time()})
        old = base / 'app' / 'Fake_KR_Patch_v2.2.9.exe'
        rc = U.finish_update(old, 1, new_path=new, updates_root=self.root, wait_timeout=1, popen=CrashPopen,
                             wait_fn=lambda p, t: True, sleep=lambda s: None, confirm_timeout=0.3, confirm_grace=0.3)
        self.assertEqual(rc, U.FINISH_RESTORED)
        self.assertFalse(self.resume_file().exists(), '되돌린 원래 판이 설치를 이어가지 않게')

    def new_launcher(self, record=None, started=True, current='v2.2.10'):
        if record is not None:
            U._write_json(self.resume_file(), record)
        U._STARTED_BY_UPDATE = started
        return self.make(current=current)

    def record(self, **kw):
        data = {'v': 1, 'slug': 'fake', 'patch_installed': True, 'from_version': 'v2.2.9', 'to_version': 'v2.2.10', 'at': time.time()}
        data.update(kw)
        return data

    def test_new_launcher_takes_matching_record_once(self):
        upd = self.new_launcher(self.record())
        self.assertTrue(upd.resume_pending)
        self.assertFalse(self.resume_file().exists(), '한 번 읽고 지움')
        d = upd.resume_install(lambda: {'state': 'other_patch', 'can_install': True, 'backup': True}, lambda: False)
        self.assertEqual(d, {'run': True, 'text': '새 버전으로 바뀌었습니다. 패치를 새 버전으로 설치하는 중…', 'reason': 'run', 'via': 'record'})
        st = upd.state()
        self.assertEqual((st['show'], st['text'], st['kind']), (True, d['text'], 'info'))
        self.assertFalse(upd.resume_pending)
        self.assertEqual(upd.resume_install(lambda: {'can_install': True})['run'], False, '두 번 하지 않음')

    def test_record_is_ignored_unless_started_by_update(self):
        upd = self.new_launcher(self.record(), started=False)
        self.assertFalse(upd.resume_pending)
        self.assertTrue(self.resume_file().exists(), '평소 실행은 기록을 건드리지 않음')

    def test_mismatching_records_are_dropped(self):
        for bad in (self.record(slug='other'), self.record(to_version='v2.2.11'), self.record(patch_installed=False),
                    self.record(at=time.time() - U.RESUME_MAX_AGE - 5), self.record(at=time.time() + 3600),
                    self.record(v=2), {'garbage': True}):
            with self.subTest(bad):
                upd = self.new_launcher(bad)
                self.assertFalse(upd.resume_pending)
                self.assertFalse(self.resume_file().exists())

    def test_version_prefix_differences_are_tolerated(self):
        self.assertTrue(self.new_launcher(self.record(to_version='2.2.10')).resume_pending)

    def test_game_running_means_no_install_and_reason(self):
        upd = self.new_launcher(self.record())
        calls = []
        d = upd.resume_install(lambda: calls.append(1) or {'can_install': True}, lambda: True)
        self.assertEqual((d['run'], d['reason']), (False, 'running'))
        self.assertIn('게임이 실행 중이라', d['text'])
        self.assertEqual(upd.state()['kind'], 'bad')

    def test_check_failures_and_blocked_states_do_not_install(self):
        def boom():
            raise RuntimeError('Steam 설치 기록을 찾지 못했습니다')
        cases = [
            (boom, 'check_failed', 'Steam 설치 기록을 찾지 못했습니다'),
            (lambda: {'state': 'not_genuine', 'reason': '정품 확인 실패: steam_api64.dll', 'can_install': False}, 'blocked', '정품 확인 실패'),
            (lambda: {'state': 'unknown', 'can_install': False, 'reason': '원본이 아닙니다'}, 'blocked', '원본이 아닙니다'),
            (lambda: {'state': 'version_mismatch', 'can_install': False}, 'blocked', 'version_mismatch'),
            (lambda: {'state': 'error', 'message': '해시 계산 실패'}, 'check_failed', '해시 계산 실패'),
            (lambda: {'state': 'busy'}, 'blocked', '다른 작업'),
            (lambda: {'state': 'other_patch', 'can_install': True, 'build_ok': False, 'steam_build': '999'}, 'blocked', 'Steam 빌드 999'),
            (lambda: {'state': 'other_patch', 'can_install': True, 'version_ok': False}, 'blocked', '지원하지 않는 게임 버전'),
            (lambda: None, 'check_failed', '상태를 읽을 수 없음'),
        ]
        for status, reason, text in cases:
            with self.subTest(reason=reason, text=text):
                upd = self.new_launcher(self.record())
                d = upd.resume_install(status, lambda: False)
                self.assertEqual((d['run'], d['reason']), (False, reason))
                self.assertIn(text, d['text'])
                self.assertTrue(d['text'].startswith('새 버전으로 바뀌었습니다.'))

    def test_running_check_error_does_not_install(self):
        def boom():
            raise OSError('tasklist 실패')
        d = self.new_launcher(self.record()).resume_install(lambda: {'can_install': True}, boom)
        self.assertEqual((d['run'], d['reason']), (False, 'check_failed'))

    def test_already_latest_patch_needs_nothing(self):
        d = self.new_launcher(self.record()).resume_install(lambda: {'state': 'patched', 'can_install': False}, lambda: False)
        self.assertEqual((d['run'], d['reason']), (False, 'already'))

    def test_patch_installed_from_status(self):
        self.assertTrue(U.patch_installed_from_status({'state': 'patched'}))
        self.assertTrue(U.patch_installed_from_status({'state': 'other_patch'}))
        self.assertFalse(U.patch_installed_from_status({'state': 'original'}))
        self.assertFalse(U.patch_installed_from_status(None))
        self.assertTrue(U.patch_installed_from_status({'state': 'other'}, ('patched', 'other')))


# ---------------------------------------------------------------- 게임 런처 연결(소스 모양)
# [뺌] 다른 게임 런처의 소스를 읽는 시험(이 저장소에 없음)


class ProbeAppdataTests(unittest.TestCase):
    def test_only_in_probe_mode(self):
        with mock.patch.dict(os.environ, {'LOCALAPPDATA': 'C:\\tmp\\x'}, clear=False):
            os.environ.pop(U.PROBE_ENV, None)
            self.assertIsNone(U.probe_local_appdata())
            os.environ[U.PROBE_ENV] = '1'
            try:
                self.assertEqual(U.probe_local_appdata(), Path('C:\\tmp\\x'))
            finally:
                os.environ.pop(U.PROBE_ENV, None)


if __name__ == '__main__':
    unittest.main()
