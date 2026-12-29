"""창 없는 모드 시험 — 가짜 Api(게임 폴더·Steam·창 없음)로 종료 코드 표를 확인한다."""
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
from launcher_common import cli as C  # noqa: E402

META = {'game': 'fake', 'launcher_version': 'v9.9.9', 'supported_build': '1000'}


def st(state='original', **kw):
    base = {'state': state, 'path': r'C:\Steam\steamapps\common\Fake', 'steam_build': '1000', 'game_version': '0.1', 'backup': state in ('patched', 'other_patch'),
            'installed': None, 'can_install': state == 'original', 'can_restore': state in ('patched', 'other_patch')}
    base.update(kw)
    return base


class FakeApi:
    """launcher.Api 와 같은 메서드만 흉내 낸다. status 는 순서대로 돌려주고 마지막 값을 유지한다."""

    def __init__(self, *statuses, job_error=None, start_error=None, question=None, question_polls=1, hang=False, advance=False, answer_fails=None):
        self.statuses = list(statuses)
        self.job_error, self.start_error, self.question = job_error, start_error, question
        self.question_polls, self.hang, self.advance = question_polls, hang, advance
        self.started, self.answers, self._polls = [], [], 0
        self.answer_fails = answer_fails         # 질문에 「아니오」로 답하면 백엔드가 이 오류로 끝나는 것을 흉내

    def status(self):
        return self.statuses.pop(0) if len(self.statuses) > 1 else self.statuses[0]

    def start(self, kind, source=None):
        self.started.append(kind)
        return {'ok': False, 'error': self.start_error} if self.start_error else {'ok': True}

    def progress(self, since=0):
        self._polls += 1
        if self.question and self._polls <= self.question_polls and not self.answers[-1:] == [False]:
            return {'running': True, 'done': False, 'ok': False, 'question': self.question, 'total': 1, 'percent': 5}
        if self.hang:                                          # 끝나지 않는 작업 (advance 면 줄만 늘며 계속 진행 중)
            return {'running': True, 'done': False, 'ok': False, 'question': None, 'total': 3 + (self._polls if self.advance else 0), 'percent': 10}
        if self.answers[-1:] == [False] and self.answer_fails:
            return {'running': False, 'done': True, 'ok': False, 'error': self.answer_fails, 'question': None, 'total': 2}
        return {'running': False, 'done': True, 'ok': self.job_error is None, 'error': self.job_error, 'question': None, 'total': 2}

    def answer(self, yes):
        self.answers.append(yes)
        return True


def run(argv, api, **kw):
    out = io.StringIO()
    meta = kw.pop('meta', META)
    code = C.run_cli(argv, api, meta, stdout=out, poll=kw.pop('poll', 0), **kw)
    text = out.getvalue()
    assert text.endswith('\n') and text.count('\n') == 1, '표준 출력은 JSON 한 줄이어야 함: %r' % text
    text.encode('ascii')                                  # 코드 페이지와 무관하게 읽히도록 ASCII 이스케이프
    return code, json.loads(text)


class UsageTests(unittest.TestCase):
    def test_install_and_uninstall_require_yes(self):
        for mode in ('--install', '--uninstall'):
            api = FakeApi(st())
            code, data = run([mode], api)
            self.assertEqual(code, C.USAGE, mode)
            self.assertFalse(data['ok'])
            self.assertEqual(api.started, [], '--yes 가 없으면 아무것도 시작하면 안 됨')

    def test_conflicting_or_unknown_options(self):
        for argv in (['--status-json', '--install', '--yes'], ['--install', '--uninstall', '--yes'], ['--yes'], ['--out'], ['--status-json', '--yes'],
                     ['--install', '--yes', '--force'], ['--install', '--yes', '--skip-steam-check']):
            self.assertEqual(run(argv, FakeApi(st()))[0], C.USAGE, argv)

    def test_is_cli_request(self):
        self.assertTrue(C.is_cli_request(['--status-json']))
        self.assertTrue(C.is_cli_request(['--yes']))
        for argv in ([], ['--debug'], ['--selftest', '--log', 'x.json'], ['--finish-update', 'a', '1'], ['--other-mode']):
            self.assertFalse(C.is_cli_request(argv), argv)


class StatusTests(unittest.TestCase):
    def test_status_original(self):
        code, d = run(['--status-json'], FakeApi(st()))
        self.assertEqual(code, 0)
        self.assertEqual((d['game_found'], d['state'], d['steam_build'], d['supported_build'], d['build_ok']), (True, 'original', '1000', '1000', True))
        self.assertEqual((d['launcher_version'], d['installed_patch'], d['can_install'], d['can_restore']), ('v9.9.9', None, True, False))
        self.assertEqual(d['game_path'], r'C:\Steam\steamapps\common\Fake')
        self.assertEqual(d['schema'], 1)
        self.assertTrue(d['ok'])

    def test_status_patched_reports_installed_patch_version(self):
        code, d = run(['--status-json'], FakeApi(st('patched', installed={'version': 'v2.2.9', 'at': '2026-11-15 10:00'})))
        self.assertEqual((code, d['state'], d['installed_patch']), (0, 'patched', 'v2.2.9'))

    def test_status_wrong_build(self):
        code, d = run(['--status-json'], FakeApi(st(steam_build='999')))
        self.assertEqual((code, d['build_ok']), (0, False))

    def test_status_game_not_found_is_still_exit_0(self):
        for state in ('not_installed', 'missing_folder'):
            code, d = run(['--status-json'], FakeApi({'state': state}))
            self.assertEqual(code, 0, state)
            self.assertFalse(d['game_found'])
            self.assertEqual(d['game_path'], '')

    def test_status_not_genuine(self):
        code, d = run(['--status-json'], FakeApi({'state': 'not_genuine', 'path': 'C:\\G', 'reason': 'Steam 로그인 확인 필요'}))
        self.assertEqual((code, d['state'], d['steam_ok'], d['game_found']), (0, 'not_genuine', False, True))
        self.assertIn('로그인', d['message'])

    def test_status_internal_error_is_exit_1(self):
        code, d = run(['--status-json'], FakeApi({'state': 'error', 'path': 'C:\\G', 'message': '상태 확인 실패'}))
        self.assertEqual((code, d['ok']), (C.FAIL, False))

    def test_out_file_gets_same_json(self):
        with tempfile.TemporaryDirectory() as d:
            target = Path(d) / 'sub' / 'status.json'
            code, data = run(['--status-json', '--out', str(target)], FakeApi(st()))
            self.assertEqual(json.loads(target.read_text(encoding='utf-8')), data)

    def test_status_never_starts_a_job(self):
        api = FakeApi(st())
        run(['--status-json'], api)
        self.assertEqual(api.started, [])

    def test_exception_in_api_becomes_json_and_code_1(self):
        class Boom(FakeApi):
            def status(self):
                raise RuntimeError('x')
        code, d = run(['--status-json'], Boom(st()))
        self.assertEqual((code, d['ok']), (C.FAIL, False))


class InstallTests(unittest.TestCase):
    def test_install_success_exit_0_and_question_answered_yes(self):
        api = FakeApi(st('original'), st('patched', installed={'version': 'v9.9.9', 'at': ''}), question='원본으로 되돌린 뒤 설치할까요?')
        code, d = run(['--install', '--yes'], api)
        self.assertEqual((code, d['result'], d['state'], d['installed_patch']), (0, 'installed', 'patched', 'v9.9.9'))
        self.assertEqual((api.started, api.answers), (['install'], [True]))

    def test_install_upgrade_from_previous_patch(self):
        api = FakeApi(st('other_patch', can_install=True), st('patched'))
        code, d = run(['--install', '--yes'], api)
        self.assertEqual((code, api.started), (0, ['install']))

    def test_already_installed_is_exit_0_and_does_nothing(self):
        api = FakeApi(st('patched'))
        code, d = run(['--install', '--yes'], api)
        self.assertEqual((code, d['result'], api.started), (0, 'already_installed', []))

    def test_patched_but_can_install_runs_install(self):
        # 디필레이드 v1.5: pck 는 패치됨이지만 업데이트 안전망을 더 넣을 수 있음 → 설치 진행
        api = FakeApi(st('patched', can_install=True), st('patched'))
        code, d = run(['--install', '--yes'], api)
        self.assertEqual((code, api.started), (0, ['install']))

    def test_game_not_found_exit_3(self):
        for state in ('not_installed', 'missing_folder'):
            api = FakeApi({'state': state})
            self.assertEqual(run(['--install', '--yes'], api)[0], C.NO_GAME, state)
            self.assertEqual(api.started, [])

    def test_not_genuine_exit_4_and_no_job(self):
        api = FakeApi({'state': 'not_genuine', 'path': 'C:\\G', 'reason': '크랙 흔적'})
        code, d = run(['--install', '--yes'], api)
        self.assertEqual((code, d['result'], api.started), (C.NOT_GENUINE, 'not_genuine', []))

    def test_unsupported_build_and_unknown_file_exit_5(self):
        for status in (st('original', steam_build='999'), st('unknown', can_install=False), st('missing', can_install=False),
                       st('other_patch', backup=False, can_install=False)):
            api = FakeApi(status)
            code, d = run(['--install', '--yes'], api)
            self.assertEqual((code, api.started), (C.CANNOT, []), status['state'])

    def test_unsupported_build_message_names_both_builds(self):
        code, d = run(['--install', '--yes'], FakeApi(st('original', steam_build='999')))
        self.assertEqual(d['result'], 'unsupported_build')
        self.assertIn('999', d['message'])
        self.assertIn('1000', d['message'])

    def test_game_running_or_steam_updating_exit_6(self):
        for text in ('SampleGame가 실행 중입니다. 게임을 완전히 종료한 뒤 다시 시도해 주세요.',
                     'Steam에서 SampleGame 업데이트가 진행 중이거나 대기 중입니다. 업데이트가 끝난 뒤 다시 확인해 주세요.',
                     '다른 런처에서 작업 중입니다. 해당 작업이 끝난 뒤 다시 시도해 주세요.'):
            api = FakeApi(st(), st(), job_error=text)
            self.assertEqual(run(['--install', '--yes'], api)[0], C.BUSY, text)

    def test_busy_state_exit_6(self):
        self.assertEqual(run(['--install', '--yes'], FakeApi({'state': 'busy', 'path': 'C:\\G'}))[0], C.BUSY)

    def test_failure_during_job_exit_8(self):
        api = FakeApi(st(), st(), job_error='설치 결과 확인에 실패했습니다.')
        code, d = run(['--install', '--yes'], api)
        self.assertEqual((code, d['result'], d['ok']), (C.JOB_FAILED, 'failed', False))
        self.assertIn('확인에 실패', d['message'])

    def test_start_refused_with_genuine_text_exit_4(self):
        api = FakeApi(st(), start_error='Steam 설치 소유 계정의 로그인 기록을 확인할 수 없습니다.')
        self.assertEqual(run(['--install', '--yes'], api)[0], C.NOT_GENUINE)


class UninstallTests(unittest.TestCase):
    def test_uninstall_success(self):
        api = FakeApi(st('patched'), st('original'))
        code, d = run(['--uninstall', '--yes'], api)
        self.assertEqual((code, d['result'], d['state'], api.started), (0, 'restored', 'original', ['restore']))

    def test_uninstall_when_original_is_exit_0_and_does_nothing(self):
        api = FakeApi(st('original'))
        code, d = run(['--uninstall', '--yes'], api)
        self.assertEqual((code, d['result'], api.started), (0, 'already_original', []))

    def test_uninstall_leftover_safety_net_runs_restore(self):
        # 디필레이드 v1.5: pck 는 원본(또는 게임 업데이트로 새 파일)이지만 안전망 DLL 이 남아 있음 → 되돌리기 진행
        for state in ('original', 'unknown'):
            api = FakeApi(st(state, can_restore=True), st(state, can_restore=False))
            code, d = run(['--uninstall', '--yes'], api)
            self.assertEqual((code, api.started), (0, ['restore']), state)

    def test_uninstall_without_backup_exit_7(self):
        api = FakeApi(st('patched', can_restore=False, backup=False))
        code, d = run(['--uninstall', '--yes'], api)
        self.assertEqual((code, d['result'], api.started), (C.NO_BACKUP, 'no_backup', []))

    def test_uninstall_unknown_file_exit_5(self):
        self.assertEqual(run(['--uninstall', '--yes'], FakeApi(st('unknown', can_restore=False)))[0], C.CANNOT)

    def test_uninstall_game_running_exit_6_and_job_failure_exit_8(self):
        api = FakeApi(st('patched'), st('patched'), job_error='SampleGame가 실행 중입니다. 게임을 완전히 종료한 뒤 다시 시도해 주세요.')
        self.assertEqual(run(['--uninstall', '--yes'], api)[0], C.BUSY)
        api = FakeApi(st('patched'), st('patched'), job_error='복원 준비 자료가 손상되었습니다. 게임 파일은 바꾸지 않았습니다.')
        self.assertEqual(run(['--uninstall', '--yes'], api)[0], C.JOB_FAILED)

    def test_uninstall_backup_missing_from_backend_text_exit_7(self):
        api = FakeApi(st('patched'), st('patched'), job_error='검증된 원본 백업이 없습니다.\nSteam의 게임 파일 무결성 검사로 원본을 받을 수 있습니다.')
        self.assertEqual(run(['--uninstall', '--yes'], api)[0], C.NO_BACKUP)


class JobLimitTests(unittest.TestCase):
    def test_no_progress_for_too_long_is_timeout_exit_9(self):
        api = FakeApi(st(), st(), hang=True)
        code, d = run(['--install', '--yes'], api, stall=0.3, poll=0.02)
        self.assertEqual((code, d['result'], d['ok']), (C.TIMEOUT, 'timeout', False))
        self.assertIn('진행이 없어', d['message'])
        self.assertIn('--status-json', d['message'])

    def test_overall_limit_is_enforced_even_when_progress_keeps_moving(self):
        api = FakeApi(st(), hang=True, advance=True)
        outcome, text = C.run_job(api, 'install', 0.01, overall=0.3, stall=60)
        self.assertEqual(outcome, 'timeout')
        self.assertIn('전체 제한 시간', text)

    def test_progress_that_keeps_moving_is_not_stalled(self):
        api = FakeApi(st(), hang=True, advance=True)
        outcome, _ = C.run_job(api, 'install', 0.01, overall=0.5, stall=0.2)
        self.assertEqual(outcome, 'timeout')                  # 멈춤이 아니라 전체 시간 초과로 끝나야 함
        # (위 메시지가 '전체 제한 시간' 인지는 앞 시험에서 확인)

    def test_cancel_exit_10(self):
        import threading
        ev = threading.Event()
        ev.set()
        code, d = run(['--install', '--yes'], FakeApi(st(), st(), hang=True), cancel=ev)
        self.assertEqual((code, d['result']), (C.CANCELLED, 'cancelled'))

    def test_timeout_option_validation(self):
        for argv in (['--install', '--yes', '--timeout'], ['--install', '--yes', '--timeout', 'abc'], ['--install', '--yes', '--timeout', '5'],
                     ['--install', '--yes', '--timeout', '99999'], ['--status-json', '--timeout', '600']):
            self.assertEqual(run(argv, FakeApi(st()))[0], C.USAGE, argv)
        self.assertEqual(run(['--install', '--yes', '--timeout', '600'], FakeApi(st(), st('patched')))[0], 0)


class QuestionPolicyTests(unittest.TestCase):
    UPGRADE = '예전 버전 한글패치가 적용되어 있습니다.\n원본으로 되돌린 뒤 새 버전을 설치할까요?'

    def test_upgrade_question_is_answered_yes(self):
        api = FakeApi(st('other_patch', can_install=True), st('patched'), question=self.UPGRADE)
        code, d = run(['--install', '--yes'], api)
        self.assertEqual((code, api.answers), (0, [True]))

    def test_unknown_question_is_answered_no_and_needs_user_exit_11(self):
        q = '다른 게임의 백업을 이 런처로 옮길까요?'
        api = FakeApi(st(), st(), question=q, answer_fails='설치를 취소했습니다.')
        code, d = run(['--install', '--yes'], api)
        self.assertEqual((code, d['result'], api.answers), (C.NEEDS_USER, 'needs_user', [False]))
        self.assertIn('백업', d['message'])

    def test_game_launcher_can_add_reviewed_questions(self):
        q = '백업을 이관할까요?'
        meta = {**META, 'yes_questions': ['백업을 이관']}
        api = FakeApi(st(), st('patched'), question=q)
        code, d = run(['--install', '--yes'], api, meta=meta)
        self.assertEqual((code, api.answers), (0, [True]))

    def test_same_question_is_answered_once_even_if_still_visible_on_next_polls(self):
        api = FakeApi(st(), st('patched'), question=self.UPGRADE, question_polls=5)
        code, d = run(['--install', '--yes'], api)
        self.assertEqual((code, api.answers), (0, [True]), '같은 질문에 여러 번 답하면 다음 질문에 묵은 답이 섞임')

    def test_yes_questions_table_is_the_documented_one(self):
        self.assertEqual(C.YES_QUESTIONS, ('원본으로 되돌린 뒤',))
        self.assertIn('원본으로 되돌린 뒤', C.__doc__)
        self.assertTrue(C.wants_yes(self.UPGRADE))
        self.assertFalse(C.wants_yes('계속할까요?'))


class OutFileTests(unittest.TestCase):
    def test_out_write_failure_after_success_is_exit_12(self):
        with tempfile.TemporaryDirectory() as d:
            blocked = Path(d) / 'blocked'
            blocked.mkdir()                                   # 파일을 써야 할 자리가 폴더라 쓸 수 없음
            code, data = run(['--status-json', '--out', str(blocked)], FakeApi(st()))
        self.assertEqual((code, data['exit_code'], data['out_error'], data['ok']), (C.OUT_FAILED, C.OUT_FAILED, True, False))

    def test_out_write_failure_keeps_the_real_failure_code(self):
        with tempfile.TemporaryDirectory() as d:
            blocked = Path(d) / 'blocked'
            blocked.mkdir()
            code, data = run(['--install', '--yes', '--out', str(blocked)], FakeApi({'state': 'not_installed'}))
        self.assertEqual((code, data['out_error'], data['exit_code']), (C.NO_GAME, True, C.NO_GAME))

    def test_out_failure_after_real_install_says_to_recheck(self):
        with tempfile.TemporaryDirectory() as d:
            blocked = Path(d) / 'blocked'
            blocked.mkdir()
            code, data = run(['--install', '--yes', '--out', str(blocked)], FakeApi(st(), st('patched')))
        self.assertEqual(code, C.OUT_FAILED)
        self.assertIn('--status-json', data['message'])
        self.assertEqual(data['result'], 'installed')

    def test_out_file_written_atomically_and_no_tmp_left(self):
        with tempfile.TemporaryDirectory() as d:
            target = Path(d) / 'r.json'
            run(['--status-json', '--out', str(target)], FakeApi(st()))
            self.assertEqual(sorted(p.name for p in Path(d).iterdir()), ['r.json'])

    def test_failure_to_write_cleans_tmp(self):
        with tempfile.TemporaryDirectory() as d:
            blocked = Path(d) / 'blocked'
            blocked.mkdir()
            run(['--status-json', '--out', str(blocked)], FakeApi(st()))
            self.assertEqual(sorted(p.name for p in Path(d).iterdir()), ['blocked'])


class TestGameDirTests(unittest.TestCase):
    """--test-game-dir: 시험용 폴더 강제 지정(명시 인자). 정식 exe 에서는 꺼져 있고, 진짜 Steam 라이브러리 안의 폴더는 거부한다."""

    def setUp(self):
        import tempfile
        from unittest.mock import patch
        from launcher_common import testguard
        self.tg = testguard
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.real_lib = root / 'RealSteamLibrary'
        (self.real_lib / 'steamapps' / 'common' / 'SampleSteamGame').mkdir(parents=True)
        self.fake_game = root / 'FakeGame'
        self.fake_game.mkdir()
        p = patch.object(testguard, 'real_steam_library_paths', lambda: [self.real_lib])      # 진짜 라이브러리 위치를 흉내(진짜 Steam 은 읽지 않음)
        p.start()
        self.addCleanup(p.stop)

    def api(self):
        outer = self

        class Api(FakeApi):
            def __init__(inner, *a, **k):
                super().__init__(*a, **k)
                inner._settings = {}
                inner.find_game_called = False

            def find_game(inner):
                inner.find_game_called = True
                raise AssertionError('Steam 자동 찾기를 호출했습니다')

            def status(inner):
                path = inner._settings.get('game_path')
                if not path:
                    return inner.find_game()                 # 자동 찾기(= 진짜 Steam)로 넘어가는 경로
                return st('original', path=path)
        return Api(st())

    def test_release_exe_rejects_the_option(self):
        api = self.api()
        for allow in (None, False, lambda: False):
            meta = {**META, 'allow_test_game_dir': allow}
            code, d = run(['--install', '--yes', '--test-game-dir', str(self.fake_game)], api, meta=meta)
            self.assertEqual(code, C.USAGE, allow)
            self.assertIn('꺼져 있습니다', d['message'])
        self.assertEqual(api.started, [])
        self.assertFalse(api.find_game_called)

    def test_real_steam_library_folder_is_refused_even_when_enabled(self):
        meta = {**META, 'allow_test_game_dir': True}
        for bad in (self.real_lib, self.real_lib / 'steamapps' / 'common' / 'SampleSteamGame', str(self.real_lib).upper()):
            api = self.api()
            code, d = run(['--install', '--yes', '--test-game-dir', str(bad)], api, meta=meta)
            self.assertEqual(code, C.USAGE, bad)
            self.assertIn('진짜 Steam 라이브러리', d['message'])
            self.assertEqual(api.started, [])

    def test_missing_folder_and_missing_value_are_usage_errors(self):
        meta = {**META, 'allow_test_game_dir': True}
        self.assertEqual(run(['--status-json', '--test-game-dir', str(Path(self.tmp.name) / 'nope')], self.api(), meta=meta)[0], C.USAGE)
        self.assertEqual(run(['--status-json', '--test-game-dir'], self.api(), meta=meta)[0], C.USAGE)

    def test_enabled_build_uses_only_the_given_folder_and_never_auto_detects(self):
        meta = {**META, 'allow_test_game_dir': lambda: True}
        api = self.api()
        code, d = run(['--status-json', '--test-game-dir', str(self.fake_game)], api, meta=meta)
        self.assertEqual(code, 0, d)
        self.assertEqual(Path(d['game_path']), self.fake_game.resolve())
        self.assertTrue(d['forced_game_dir'])
        self.assertFalse(api.find_game_called)
        self.assertEqual(api.find_game(), {'result': 'missing_folder'})              # 자동 찾기는 막혀 있다
        d2 = run(['--status-json'], FakeApi(st()), meta=META)[1]
        self.assertFalse(d2['forced_game_dir'])

    def test_is_cli_request_knows_the_option(self):
        self.assertTrue(C.is_cli_request(['--test-game-dir', 'x']))


class TestGuardTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        from launcher_common import testguard
        self.tg = testguard
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.lib = Path(self.tmp.name) / 'SteamLibrary'
        (self.lib / 'steamapps' / 'common' / 'G').mkdir(parents=True)

    def test_inside_real_library_detection(self):
        from unittest.mock import patch
        with patch.object(self.tg, 'real_steam_library_paths', lambda: [self.lib]):
            self.assertIsNotNone(self.tg.inside_real_library(self.lib / 'steamapps' / 'common' / 'G'))
            self.assertIsNotNone(self.tg.inside_real_library(str(self.lib).lower()))
            self.assertIsNone(self.tg.inside_real_library(Path(self.tmp.name) / 'SteamLibraryX'))      # 이름만 비슷한 폴더는 아님
            self.assertIsNone(self.tg.inside_real_library(Path(self.tmp.name)))
            with self.assertRaises(AssertionError):
                self.tg.assert_not_real_game(self.lib / 'steamapps')
            self.tg.assert_not_real_game(Path(self.tmp.name) / 'elsewhere')

    def test_real_library_listing_reads_vdf_without_touching_game_folders(self):
        from unittest.mock import patch
        steam = Path(self.tmp.name) / 'Steam'
        (steam / 'steamapps').mkdir(parents=True)
        (steam / 'steamapps' / 'libraryfolders.vdf').write_text('"libraryfolders" { "0" { "path" "%s" } "1" { "path" "E:\\\\SteamLibrary" } }' % str(steam).replace('\\', '\\\\'), encoding='utf-8')
        with patch.object(self.tg, 'steam_roots', lambda: [steam]):
            libs = [str(p) for p in self.tg.real_steam_library_paths()]
        self.assertIn(str(steam), libs)
        self.assertTrue(any(p.upper().startswith('E:') and p.endswith('SteamLibrary') for p in libs), libs)

    def test_harness_guard_blocks_auto_detection_unless_the_test_names_a_fake_steam(self):
        import types
        from unittest.mock import patch
        module = types.SimpleNamespace(_steam_roots=lambda: ['real'], steam_manifests=lambda: ['real'], other=1)
        guards = self.tg.install_harness_guards(module)
        try:
            with self.assertRaises(AssertionError):
                module._steam_roots()
            with self.assertRaises(AssertionError):
                module.steam_manifests()
            with patch.object(module, 'steam_manifests', lambda: ['fake']):                # 가짜 Steam 을 명시하면 통과
                self.assertEqual(module.steam_manifests(), ['fake'])
        finally:
            for g in guards:
                g.stop()
        self.assertEqual(module._steam_roots(), ['real'])

    @unittest.skipUnless(os.environ.get('KR_AOS_READ_REAL_STEAM') == '1', '이 PC 의 실제 Steam 설정을 읽는 시험: KR_AOS_READ_REAL_STEAM=1 일 때만')
    def test_this_pcs_real_library_listing_runs_and_a_temp_folder_is_never_inside_it(self):
        libs = self.tg.real_steam_library_paths()                                           # 읽기만(레지스트리·vdf)
        self.assertIsInstance(libs, list)
        self.assertIsNone(self.tg.inside_real_library(self.tmp.name))


class TableTests(unittest.TestCase):
    def test_exit_table_covers_every_code_once(self):
        self.assertEqual(sorted(C.EXIT_TABLE), list(range(13)))
        self.assertEqual((C.OK, C.USAGE, C.NO_GAME, C.NOT_GENUINE, C.CANNOT, C.BUSY, C.NO_BACKUP, C.JOB_FAILED), (0, 2, 3, 4, 5, 6, 7, 8))
        self.assertEqual((C.TIMEOUT, C.CANCELLED, C.NEEDS_USER, C.OUT_FAILED), (9, 10, 11, 12))
        for code, name in C.EXIT_TABLE.items():
            self.assertTrue(name)

    def test_docstring_table_matches(self):
        import re
        for code in range(13):
            self.assertRegex(C.__doc__, r'(?m)^\s*%d ' % code)


@unittest.skipUnless(sys.platform == 'win32', '창 없는 exe 의 표준 출력은 Windows 동작')
class WindowlessStdoutTests(unittest.TestCase):
    def test_writes_to_inherited_pipe_even_when_sys_stdout_is_none(self):
        code = ("import sys; sys.path.insert(0, %r); sys.stdout = None; sys.stderr = None\n"
                "from launcher_common import cli\n"
                "cli.emit({'a': '한'}); sys.exit(0)\n") % str(REPO)
        result = subprocess.run([sys.executable, '-c', code], capture_output=True, timeout=30,
                                creationflags=0x08000000 if sys.platform == 'win32' else 0)   # 시험 중 콘솔 창 안 뜨게
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout.decode('ascii')), {'a': '한'})


if __name__ == '__main__':
    unittest.main()
