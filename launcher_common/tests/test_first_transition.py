"""첫 전환에서도 패치 자동 설치 시험.

옛 공개판 런처는 인계 기록(handoff/resume-<slug>.json)을 적지 못하고 「--finish-update <옛 경로> <pid>」만 넘긴다.
그래서 교체 마무리(새 exe)가 바꿔 끼우기에 성공하면 「방금 업데이트로 바뀜」 표시(handoff/updated-<slug>.json)를 직접 남기고,
다시 켠 새 런처가 이 표시 + 자기 상태 확인(이 판·이전 판 패치가 깔려 있음)으로 설치를 이어가는지 본다.

가짜 서버(127.0.0.1)·임시 폴더·가짜 프로세스만 쓴다. 게임 폴더·실제 주소·실제 %LOCALAPPDATA%\\KR-AOS 는 쓰지 않는다.
실행: launcher_common\\tests 에서  py -3 -m unittest -v test_first_transition
"""
import json
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from launcher_common import updater as U  # noqa: E402
from launcher_common import testguard as _net_guard  # noqa: E402
_net_guard.block_real_update_network(U)          # 기본 업데이트 폴더는 임시 폴더, 실제 주소는 막음(가짜 서버만)
from test_updater import FakePopen  # noqa: E402
from test_update_flow import ConfirmPopen, CrashPopen, FinishFlowBase, FlowBase  # noqa: E402

RUN_TEXT = '새 버전으로 바뀌었습니다. 패치를 새 버전으로 설치하는 중…'


def reset_flags():
    U._STARTED_BY_UPDATE, U._PENDING_CONFIRM = False, None


class FlagSeenPopen(ConfirmPopen):
    """다시 켠 런처 흉내: 켜지는 순간 「방금 업데이트로 바뀜」 표시가 이미 있는지 적어 둔다(다시 켜기 전에 남겨야 읽을 수 있음)."""
    seen = []
    flag = None

    def __init__(self, command, **kw):
        if kw['env'].get(U.CONFIRM_ENV):
            FlagSeenPopen.seen.append(FlagSeenPopen.flag is not None and FlagSeenPopen.flag.is_file())
        super().__init__(command, **kw)


# ---------------------------------------------------------------- 1. 교체 마무리가 표시를 남김
class FinishWritesUpdatedFlagTests(FinishFlowBase):
    def setUp(self):
        super().setUp()
        reset_flags()
        self.addCleanup(reset_flags)

    def flag(self, root=None):
        return (root or self.root) / 'handoff' / 'updated-fake.json'

    def finish_main(self, argv, new, **kw):
        opts = dict(new_path=new, updates_root=self.root, wait_timeout=1.0, popen=ConfirmPopen, wait_fn=lambda pid, t: True,
                    sleep=lambda s: time.sleep(0.01), confirm_timeout=1.0, confirm_grace=1.0)
        opts.update(kw)
        return U.finish_update_main(argv, **opts)

    def test_old_format_without_record_leaves_flag_before_relaunch(self):
        """옛 형식(인계 표·옛 판 없음): 바꿔 끼운 뒤, 다시 켜기 전에 표시를 남긴다."""
        new = self.stage(self.root)
        FlagSeenPopen.seen, FlagSeenPopen.flag = [], self.flag()
        rc = self.finish_main([U.FINISH_FLAG, str(self.old), '4242'], new, popen=FlagSeenPopen)
        self.assertEqual(rc, U.FINISH_OK)
        self.assertEqual(FlagSeenPopen.seen, [True], '다시 켜는 순간 표시가 이미 있어야 새 런처가 읽음')
        data = json.loads(self.flag().read_text(encoding='utf-8'))
        self.assertEqual((data['v'], data['slug'], data['to_version'], data['from_version']), (1, 'fake', 'v2.2.10', ''))
        self.assertLess(abs(time.time() - data['at']), 30)
        self.assertFalse((self.root / 'handoff' / 'resume-fake.json').exists(), '옛 런처 기록은 새로 만들지 않음')
        self.assertIn('방금 업데이트로 바뀜', (self.root / 'finish_update.log').read_text(encoding='utf-8'))

    def test_new_format_records_from_version(self):
        new = self.stage(self.root)
        rc = self.finish_main([U.FINISH_FLAG, str(self.old), '4242', U.FROM_FLAG, 'v2.2.9'], new)
        self.assertEqual(rc, U.FINISH_OK)
        self.assertEqual(json.loads(self.flag().read_text(encoding='utf-8'))['from_version'], 'v2.2.9')

    def test_bad_from_version_is_not_recorded(self):
        new = self.stage(self.root)
        self.finish_main([U.FINISH_FLAG, str(self.old), '4242', U.FROM_FLAG, '..\\..\\evil'], new)
        self.assertEqual(json.loads(self.flag().read_text(encoding='utf-8'))['from_version'], '')

    def test_rollback_drops_flag(self):
        new = self.stage(self.root)
        rc = self.finish_main([U.FINISH_FLAG, str(self.old), '4242'], new, popen=CrashPopen, confirm_timeout=0.3, confirm_grace=0.3)
        self.assertEqual(rc, U.FINISH_RESTORED)
        self.assertFalse(self.flag().exists(), '되돌린 원래 판이 「방금 업데이트됨」으로 설치를 이어가지 않게')

    def test_refused_or_failed_swap_leaves_no_flag(self):
        new = self.stage(self.root)
        (new.parent / 'ready.json').unlink()
        self.assertEqual(self.finish_main([U.FINISH_FLAG, str(self.old), '4242'], new), U.FINISH_REFUSED)
        self.assertFalse(self.flag().exists())
        new = self.stage(self.root)

        def locked(src, dst):
            raise PermissionError('잠김')
        self.assertEqual(self.finish_main([U.FINISH_FLAG, str(self.old), '4242'], new, replace_fn=locked), U.FINISH_RESTORED)
        self.assertFalse(self.flag().exists())

    def test_flag_goes_to_first_root_when_staged_in_previous_root(self):
        """이전 판의 다운로드 폴더에서 마무리해도 새 런처의 기본 폴더에 업데이트 표시를 남긴다."""
        first, second = self.root / 'newdata', self.root / 'legacy'
        new = self.stage(second)
        rc = self.finish_main([U.FINISH_FLAG, str(self.old), '4242'], new, updates_root=[first, second])
        self.assertEqual(rc, U.FINISH_OK)
        self.assertTrue(self.flag(first).is_file())
        self.assertFalse(self.flag(second).exists())


# ---------------------------------------------------------------- 2. 다시 켠 새 런처가 표시로 이어감
class NewLauncherFlagTests(FlowBase):
    def setUp(self):
        super().setUp()
        reset_flags()
        self.addCleanup(reset_flags)

    def flag_file(self, slug='fake'):
        return self.root / 'handoff' / ('updated-%s.json' % slug)

    def resume_file(self):
        return self.root / 'handoff' / 'resume-fake.json'

    def flag(self, **kw):
        data = {'v': 1, 'slug': 'fake', 'from_version': '', 'to_version': 'v2.2.10', 'at': time.time()}
        data.update(kw)
        return data

    def new_launcher(self, flag=None, record=None, started=True, current='v2.2.10', slug='fake', **kw):
        if flag is not None:
            U._write_json(self.flag_file(flag.get('slug', slug) if isinstance(flag.get('slug'), str) else slug), flag)
        if record is not None:
            U._write_json(self.resume_file(), record)
        U._STARTED_BY_UPDATE = started
        return self.make(current=current, slug=slug, **kw)

    def test_previous_patch_installs_without_old_launcher_record(self):
        upd = self.new_launcher(self.flag())
        self.assertTrue(upd.resume_pending)
        self.assertFalse(self.flag_file().exists(), '한 번 읽고 지움')
        d = upd.resume_install(lambda: {'state': 'other_patch', 'can_install': True, 'backup': True}, lambda: False)
        self.assertEqual(d, {'run': True, 'text': RUN_TEXT, 'reason': 'run', 'via': 'updated'})
        st = upd.state()
        self.assertEqual((st['show'], st['text'], st['kind']), (True, RUN_TEXT, 'info'), '같은 배너')
        self.assertFalse(upd.resume_pending)
        self.assertEqual(upd.resume_install(lambda: {'state': 'other_patch', 'can_install': True})['reason'], 'none', '두 번 하지 않음')

    def test_this_version_patch_is_already_done(self):
        d = self.new_launcher(self.flag()).resume_install(lambda: {'state': 'patched', 'can_install': False}, lambda: False)
        self.assertEqual((d['run'], d['reason'], d['via']), (False, 'already', 'updated'))

    def test_original_pc_is_not_patched_and_shows_nothing(self):
        for st in ({'state': 'original', 'can_install': True}, {'state': 'unknown', 'can_install': False},
                   {'state': 'not_genuine', 'reason': '정품 확인 실패'}, {'state': 'not_installed'}, {'state': 'busy'}):
            with self.subTest(st['state']):
                reset_flags()
                upd = self.new_launcher(self.flag())
                running = []
                d = upd.resume_install(lambda: st, lambda: running.append(1) or True)
                self.assertEqual((d['run'], d['text'], d['reason']), (False, '', 'not_patched'))
                self.assertFalse(upd.state()['show'], '배너도 띄우지 않음(평소 화면)')
                self.assertEqual(running, [], '패치가 없으면 게임 실행 여부도 묻지 않음(엉뚱한 「실행 중」 안내 없음)')

    def test_running_game_or_check_failure_gives_reason_only(self):
        def boom():
            raise RuntimeError('Steam 설치 기록을 찾지 못했습니다')
        cases = [
            (lambda: {'state': 'other_patch', 'can_install': True}, lambda: True, 'running', '게임이 실행 중이라'),
            (boom, lambda: False, 'check_failed', 'Steam 설치 기록을 찾지 못했습니다'),
            (lambda: {'state': 'error', 'message': '해시 계산 실패'}, lambda: False, 'check_failed', '해시 계산 실패'),
            (lambda: None, lambda: False, 'check_failed', '상태를 읽을 수 없음'),
            (lambda: {'state': 'other_patch', 'can_install': False, 'reason': '이전 판의 검증된 원본 백업이 없습니다.'}, lambda: False,
             'blocked', '원본 백업이 없습니다'),
            (lambda: {'state': 'other_patch', 'can_install': True, 'build_ok': False, 'steam_build': '999'}, lambda: False,
             'blocked', 'Steam 빌드 999'),
        ]
        for status, running, reason, text in cases:
            with self.subTest(reason=reason, text=text):
                reset_flags()
                d = self.new_launcher(self.flag()).resume_install(status, running)
                self.assertEqual((d['run'], d['reason']), (False, reason))
                self.assertIn(text, d['text'])
                self.assertTrue(d['text'].startswith('새 버전으로 바뀌었습니다.'))

    def test_status_is_read_once(self):
        calls = []
        d = self.new_launcher(self.flag()).resume_install(lambda: calls.append(1) or {'state': 'other_patch', 'can_install': True},
                                                          lambda: False)
        self.assertTrue(d['run'])
        self.assertEqual(len(calls), 1, '상태 확인(해시 계산)은 한 번만')

    def test_flag_older_than_one_hour_is_ignored(self):
        upd = self.new_launcher(self.flag(at=time.time() - U.UPDATED_MAX_AGE - 5))
        self.assertFalse(upd.resume_pending)
        self.assertFalse(self.flag_file().exists(), '낡은 표시는 지움')
        self.assertEqual(upd.resume_install(lambda: {'state': 'other_patch', 'can_install': True})['reason'], 'none')

    def test_other_games_flag_is_ignored_and_left_alone(self):
        U._write_json(self.flag_file('othergame'), self.flag(slug='othergame'))
        upd = self.new_launcher()
        self.assertFalse(upd.resume_pending)
        self.assertTrue(self.flag_file('othergame').is_file(), '다른 게임 표시는 건드리지 않음')

    def test_mismatching_flags_are_dropped(self):
        for bad in (self.flag(to_version='v2.2.11'), self.flag(at=time.time() + 3600), self.flag(at=True), self.flag(v=2),
                    self.flag(slug='fake2'), {'garbage': True}):
            with self.subTest(bad):
                reset_flags()
                U._write_json(self.flag_file(), bad)
                upd = self.new_launcher()
                self.assertFalse(upd.resume_pending)
                self.assertFalse(self.flag_file().exists())

    def test_flag_is_ignored_unless_started_by_update(self):
        upd = self.new_launcher(self.flag(), started=False)
        self.assertFalse(upd.resume_pending)
        self.assertTrue(self.flag_file().exists(), '평소 실행은 표시를 건드리지 않음')

    def test_both_record_and_flag_install_once_record_first(self):
        record = {'v': 1, 'slug': 'fake', 'patch_installed': True, 'from_version': 'v2.2.9', 'to_version': 'v2.2.10', 'at': time.time()}
        upd = self.new_launcher(self.flag(), record=record)
        self.assertTrue(upd.resume_pending)
        self.assertFalse(self.flag_file().exists())
        self.assertFalse(self.resume_file().exists())
        calls = []
        d = upd.resume_install(lambda: calls.append(1) or {'state': 'other_patch', 'can_install': True}, lambda: False)
        self.assertEqual((d['run'], d['via']), (True, 'record'), '옛 런처 기록이 우선')
        self.assertFalse(upd.resume_pending)
        self.assertEqual(upd.resume_install(lambda: calls.append(1) or {'state': 'other_patch', 'can_install': True})['reason'], 'none')
        self.assertEqual(len(calls), 1, '한 번만 설치')

    def test_record_wins_even_if_flag_rule_would_refuse(self):
        """옛 런처가 「업데이트 전에 깔려 있었음」을 밝혔으면 그 판단(평소 확인만 거침)을 그대로 따른다."""
        record = {'v': 1, 'slug': 'fake', 'patch_installed': True, 'to_version': 'v2.2.10', 'at': time.time()}
        d = self.new_launcher(self.flag(), record=record).resume_install(lambda: {'state': 'original', 'can_install': True}, lambda: False)
        self.assertEqual((d['run'], d['via']), (True, 'record'))

    def test_alaloth_previous_state(self):
        st = {'state': 'previous', 'can_install': True, 'backup': True}
        d = self.new_launcher(self.flag(), patched_states=('patched', 'previous')).resume_install(lambda: st, lambda: False)
        self.assertEqual((d['run'], d['reason']), (True, 'run'))
        reset_flags()
        d = self.new_launcher(self.flag()).resume_install(lambda: st, lambda: False)
        self.assertEqual(d['reason'], 'not_patched', '기본 상태 이름에는 previous 가 없음')


# ---------------------------------------------------------------- 3. 마무리 → 다시 켬 → 이어감 (한 프로세스 안에서 이어 보기)
class FinishThenRelaunchTests(FinishFlowBase):
    def setUp(self):
        super().setUp()
        reset_flags()
        self.addCleanup(reset_flags)

    def relaunched(self):
        U._STARTED_BY_UPDATE = True                              # 마무리 프로세스가 CONFIRM_ENV 로 다시 켠 런처
        return U.SelfUpdater(slug='fake', current_version='v2.2.10', source=object(), updates_root=self.root, exe_path=self.old)

    def test_old_format_swap_then_previous_patch_installs(self):
        new = self.stage(self.root)
        self.assertEqual(self.run_finish(new, popen=ConfirmPopen), U.FINISH_OK)
        upd = self.relaunched()
        d = upd.resume_install(lambda: {'state': 'other_patch', 'can_install': True}, lambda: False)
        self.assertEqual((d['run'], d['via']), (True, 'updated'))

    def test_old_format_swap_then_original_does_nothing(self):
        new = self.stage(self.root)
        self.assertEqual(self.run_finish(new, popen=ConfirmPopen), U.FINISH_OK)
        d = self.relaunched().resume_install(lambda: {'state': 'original', 'can_install': True}, lambda: False)
        self.assertEqual((d['run'], d['reason']), (False, 'not_patched'))


# [뺌] 다른 게임 런처의 소스와 릴리즈 점검 도구를 읽는 시험(이 저장소에 없음)


if __name__ == '__main__':
    unittest.main()
