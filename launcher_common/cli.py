"""창 없는 모드 (통합 런처 허브가 부른다).

  런처.exe --status-json                 상태를 JSON 한 줄로 출력 (설치·변경 없음)
  런처.exe --install --yes               한글패치 설치
  런처.exe --uninstall --yes             원본으로 되돌리기
  (공통) --out <파일>                    같은 JSON 을 파일에도 쓴다(창 없는 exe 는 표준 출력을 못 받는 경우가 있어 허브가 이쪽을 읽어도 됨)
  (설치·되돌리기) --timeout <초>        전체 제한 시간 (기본 3600초, 60~21600)
  (시험용) --test-game-dir <폴더>       Steam 자동 찾기 대신 이 시험용 폴더만 쓴다. 정식 배포 exe 에서는 꺼져 있고(meta['allow_test_game_dir'] 거짓 → 종료 코드 2),
                                        진짜 Steam 라이브러리 안의 폴더는 거부한다. 정품·빌드·해시 확인은 그대로 거친다. (launcher_common\\testguard.py 참고)

창 모드와 같은 확인을 그대로 거친다: Steam 정품·Steam 빌드·원본 해시·실행 중 여부는 Api.status()/Api.start() 안에서
확인되며 이 모듈에는 그것을 건너뛰는 옵션이 없다. 설치 중 묻는 질문(예: 이전 판을 되돌린 뒤 설치할까요?)은 --yes 가 「예」다.

종료 코드 (EXIT_TABLE)
  0 성공 — 설치/되돌리기를 마쳤거나, 이미 원하는 상태였거나(already_*), 상태 조회를 마침
  1 알 수 없는 오류
  2 사용법 오류 (--yes 없음, 옵션 충돌, 모르는 옵션)
  3 게임을 찾지 못함 (Steam 설치 기록 없음, 폴더 없음)
  4 Steam 정품 확인 실패
  5 설치할 수 없는 상태 (지원하지 않는 Steam 빌드, 원본이 아닌 파일, 모르는 해시, 되돌릴 원본 백업 없는 이전 판)
  6 지금은 할 수 없음 (게임 실행 중, Steam 업데이트 중, 다른 런처가 작업 중, 파일 사용 중)
  7 되돌릴 수 없음 (검증된 원본 백업이 없음)
  8 작업 도중 실패 (원상 복구를 시도했음 — 자세한 내용은 message 와 launcher_log.txt)
  9 시간 초과·멈춤 (전체 제한 시간 초과, 또는 STALL_LIMIT 초 동안 진행 줄·퍼센트가 하나도 안 바뀜)
 10 취소 (Ctrl+C / Ctrl+Break 로 기다리기를 멈춤)
 11 사람의 확인이 필요 (YES_QUESTIONS 표에 없는 질문이 나옴 → 「아니오」로 답하고 중단)
 12 결과 파일(--out)을 쓰지 못함 (작업 자체는 0 이었던 경우에만. 작업이 실패했으면 그 실패 코드를 유지하고 JSON 에 out_error:true)
9·10 은 작업 스레드를 멈추지 못하고 프로세스가 끝나므로 작업이 중간에 끊길 수 있다 — 반드시 --status-json 으로 다시 확인한다.

--yes 가 「예」로 답하는 질문 (YES_QUESTIONS, 게임 런처가 meta['yes_questions'] 로 더할 수 있음)
  이전 판 한글패치를 원본으로 되돌린 뒤 새 판을 설치할까요?      예 — 업그레이드 설치의 정상 단계
  그 밖의 모든 질문(예: 다른 게임의 백업 이관)                      아니오 + 종료 코드 11 — 사람이 보고 정하게 한다. 새 질문은 검토한 뒤 표에 더한다.
--status-json 은 게임을 못 찾아도 0 이고 game_found=false 로 알린다(허브가 코드가 아니라 내용을 읽도록).
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

SCHEMA = 1
OK, FAIL, USAGE, NO_GAME, NOT_GENUINE, CANNOT, BUSY, NO_BACKUP, JOB_FAILED, TIMEOUT, CANCELLED, NEEDS_USER, OUT_FAILED = range(13)
EXIT_TABLE = {
    OK: '성공', FAIL: '알 수 없는 오류', USAGE: '사용법 오류', NO_GAME: '게임을 찾지 못함', NOT_GENUINE: 'Steam 정품 확인 실패',
    CANNOT: '설치할 수 없는 상태', BUSY: '지금은 할 수 없음', NO_BACKUP: '되돌릴 원본 백업 없음', JOB_FAILED: '작업 도중 실패',
    TIMEOUT: '시간 초과·멈춤', CANCELLED: '취소', NEEDS_USER: '사람의 확인이 필요', OUT_FAILED: '결과 파일을 쓰지 못함',
}
CLI_FLAGS = ('--status-json', '--install', '--uninstall', '--yes', '--out', '--timeout', '--test-game-dir')
OVERALL_LIMIT = 3600     # 설치·되돌리기 전체 제한(초)
STALL_LIMIT = 300        # 진행 줄·퍼센트·질문이 하나도 안 바뀌는 시간 제한(초). 정상 작업의 가장 긴 구간(원본 해시 1분 안팎)보다 훨씬 길게
# --yes 가 「예」로 답하는 질문(문장에 이 조각이 들어 있으면 예). 나머지는 「아니오」+ 종료 코드 11
YES_QUESTIONS = ('원본으로 되돌린 뒤',)


class UsageError(Exception):
    pass


def is_cli_request(argv):
    return any(a in CLI_FLAGS for a in argv)


def parse_args(argv):
    """(mode, out, timeout). 모르는 옵션은 오류. --debug 는 창 모드 옵션이라 같이 와도 무시한다."""
    return _parse(argv)[:3]


def _parse(argv):
    mode, yes, out, timeout, test_dir, i = None, False, None, OVERALL_LIMIT, None, 0
    args = list(argv)
    while i < len(args):
        a = args[i]
        if a in ('--status-json', '--install', '--uninstall'):
            if mode and mode != a:
                raise UsageError('--status-json, --install, --uninstall 은 하나만 쓸 수 있습니다.')
            mode = a
        elif a == '--yes':
            yes = True
        elif a == '--out':
            i += 1
            if i >= len(args) or args[i].startswith('--'):
                raise UsageError('--out 뒤에 파일 경로가 필요합니다.')
            out = args[i]
        elif a == '--timeout':
            i += 1
            try:
                timeout = int(args[i])
            except (IndexError, ValueError):
                raise UsageError('--timeout 뒤에 초(숫자)가 필요합니다.') from None
            if not 60 <= timeout <= 21600:
                raise UsageError('--timeout 은 60~21600 초여야 합니다.')
        elif a == '--test-game-dir':
            i += 1
            if i >= len(args) or args[i].startswith('--'):
                raise UsageError('--test-game-dir 뒤에 시험용 게임 폴더 경로가 필요합니다.')
            test_dir = args[i]
        elif a == '--debug':
            pass
        else:
            raise UsageError('알 수 없는 옵션입니다: %s' % a[:60])
        i += 1
    if mode is None:
        raise UsageError('--status-json, --install --yes, --uninstall --yes 중 하나를 지정해 주세요.')
    if mode == '--status-json' and yes:
        raise UsageError('--status-json 에는 --yes 를 쓰지 않습니다.')
    if mode in ('--install', '--uninstall') and not yes:
        raise UsageError('%s 는 --yes 를 함께 줘야 실행합니다.' % mode)
    if mode == '--status-json' and timeout != OVERALL_LIMIT:
        raise UsageError('--status-json 에는 --timeout 을 쓰지 않습니다.')
    return mode, out, timeout, test_dir


# ------------------------------------------------------------------ 출력
def _write_std_handle(data: bytes):
    """창 없는 exe(sys.stdout 이 None)에서도 부모가 준 표준 출력(파이프·파일)으로 쓴다. 안 되면 부모 콘솔에 붙어 본다."""
    if sys.platform != 'win32':
        return False
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL('kernel32', use_last_error=True)
    k32.GetStdHandle.restype = wintypes.HANDLE
    k32.GetFileType.argtypes = [wintypes.HANDLE]
    k32.WriteFile.argtypes = [wintypes.HANDLE, wintypes.LPCVOID, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID]
    invalid = ctypes.c_void_p(-1).value

    def usable(h):
        return bool(h) and h != invalid and k32.GetFileType(h) != 0

    handle = k32.GetStdHandle(-11)
    if not usable(handle):
        if not k32.AttachConsole(-1):
            return False
        handle = k32.GetStdHandle(-11)
        if not usable(handle):
            try:
                with open('CONOUT$', 'wb') as con:
                    con.write(data)
                return True
            except OSError:
                return False
    written = wintypes.DWORD(0)
    return bool(k32.WriteFile(handle, data, len(data), ctypes.byref(written), None))


def write_out_file(path, line):
    """--out 파일을 쓴다(임시 파일에 쓴 뒤 바꿔치기). 성공 여부를 돌려준다."""
    try:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + '.tmp')
        try:
            tmp.write_text(line + '\n', encoding='utf-8')
            os.replace(tmp, target)
        except OSError:
            tmp.unlink(missing_ok=True)
            raise
        return True
    except OSError:
        return False


def emit(payload, out_path=None, stdout=None):
    """한 줄 JSON(ASCII 이스케이프 — 코드 페이지와 무관)을 --out 파일과 표준 출력에 쓴다. (줄, --out 성공 여부)를 돌려준다."""
    line = json.dumps(payload, ensure_ascii=True, separators=(',', ':'))
    out_ok = write_out_file(out_path, line) if out_path else True
    stream = stdout if stdout is not None else sys.stdout
    try:
        if stream is not None:
            stream.write(line + '\n')
            stream.flush()
        else:
            _write_std_handle((line + '\n').encode('ascii'))
    except (OSError, ValueError):
        pass
    return line, out_ok


def finish(payload, code, out_path, stdout):
    """결과를 --out 파일과 표준 출력에 내보내고 최종 종료 코드를 돌려준다.
    --out 을 못 썼으면: 작업이 성공(0)이었을 때만 12 로 바꾸고, 실패였다면 원래 코드를 유지한다(둘 다 JSON 에 out_error:true)."""
    if out_path and not write_out_file(out_path, json.dumps(payload, ensure_ascii=True, separators=(',', ':'))):
        payload = {**payload, 'out_error': True}
        if code == OK:
            code = OUT_FAILED
            payload.update(ok=False, exit_code=OUT_FAILED, code_name=EXIT_TABLE[OUT_FAILED],
                           message='작업은 끝났지만 결과 파일(--out)을 쓰지 못했습니다. --status-json 으로 다시 확인해 주세요.')
    emit(payload, None, stdout)
    return code


# ------------------------------------------------------------------ 상태·분류
def status_payload(st, meta):
    """Api.status() 결과를 허브가 읽는 형태로 바꾼다."""
    state = str(st.get('state') or 'error')
    path = str(st.get('path') or '')
    found = bool(path) and state not in ('not_installed', 'missing_folder')
    supported = str(meta['supported_build']() if callable(meta.get('supported_build')) else meta.get('supported_build') or '')
    steam = str(st.get('steam_build') or '')
    installed = st.get('installed') if isinstance(st.get('installed'), dict) else None
    return {
        'schema': SCHEMA, 'game': meta['game'], 'launcher_version': meta['launcher_version'],
        'game_found': found, 'game_path': path if found else '',
        'steam_build': steam, 'supported_build': supported,
        # build_supported: 지원 빌드가 여럿인 런처(디필레이드)가 「이 빌드도 지원」을 직접 알릴 때만 쓴다(없으면 예전처럼 주 빌드와 비교)
        'build_ok': bool(st['build_supported']) if 'build_supported' in st else ((steam == supported) if (steam and supported) else None),
        'steam_ok': state not in ('not_genuine', 'not_installed', 'missing_folder', 'error') and found,
        'state': state,
        'installed_patch': (installed or {}).get('version') or None,
        'game_version': str(st.get('game_version') or ''),
        'backup': bool(st.get('backup')),
        'can_install': bool(st.get('can_install')), 'can_restore': bool(st.get('can_restore')),
        # 디필레이드 v1.5.6: 지원 목록보다 새 게임 빌드에 「안전망만 설치」가 가능함(--install 이 그 작업을 한다)
        'can_net_only': bool(st.get('can_net_only')),
        'message': str(st.get('reason') or st.get('message') or ''),
        'forced_game_dir': bool(meta.get('_forced_game_dir')),
    }


_BUSY = ('실행 중입니다', '사용 중입니다', '다른 런처에서 작업 중', '업데이트가 진행 중', '이미 작업 중')
_CANNOT = ('전용입니다', '원본과 다릅니다', '원본이 아닙니다', '지원하지 않는', '이미 이 버전의 한글패치')
_GENUINE = ('정품', '크랙', 'Steam 설치 기록', '로그인', '소유 계정', 'Steam 모듈', 'Steam 소유')


def classify_error(text, action):
    """작업 도중·사전 검사의 오류 문장을 종료 코드로. 백엔드 문장이 바뀌면 tests/test_cli.py 의 실제 문장 시험이 알려 준다."""
    t = str(text or '')
    if any(k in t for k in _BUSY):
        return BUSY
    if any(k in t for k in _CANNOT):
        return CANNOT
    if any(k in t for k in _GENUINE):
        return NOT_GENUINE
    if '백업이 없습니다' in t or '백업으로 복원할 수 없습니다' in t:
        return NO_BACKUP if action == 'uninstall' else CANNOT
    return JOB_FAILED


def plan(action, st, supported):
    """(종료 코드, 결과 이름, 메시지). 종료 코드가 None 이면 작업을 시작한다."""
    state = st.get('state')
    if state in ('not_installed', 'missing_folder'):
        return NO_GAME, 'game_not_found', '게임 설치 폴더를 찾지 못했습니다.'
    if state == 'not_genuine':
        return NOT_GENUINE, 'not_genuine', str(st.get('reason') or 'Steam 정품 확인에 실패했습니다.')
    if state == 'busy':
        return BUSY, 'busy', '다른 작업이 진행 중입니다.'
    if state == 'error':
        return FAIL, 'error', str(st.get('message') or '게임 상태를 확인하지 못했습니다.')
    if action == 'install':
        if state == 'patched' and not st.get('can_install'):   # 패치됨이어도 더 넣을 것이 있으면(디필레이드 v1.5 안전망 등) 설치를 진행
            return OK, 'already_installed', '이미 이 판의 한글패치가 설치되어 있습니다.'
        steam = str(st.get('steam_build') or '')
        if st.get('can_net_only') and not st.get('can_install'):   # 디필레이드 v1.5.6: 새 게임 빌드 → 안전망만 설치(런처가 install 을 그 작업으로 돌림)
            return None, '', ''
        if steam and supported and steam != supported and not (st.get('build_supported') and st.get('can_install')):
            return CANNOT, 'unsupported_build', '지원하지 않는 게임 빌드입니다 (게임 %s, 지원 %s).' % (steam, supported)
        if not st.get('can_install'):
            return CANNOT, 'cannot_install', '이 상태에서는 설치할 수 없습니다 (%s).' % state
        return None, '', ''
    if state == 'original' and not st.get('can_restore'):   # 원본이어도 걷을 것이 남았으면(안전망 DLL 등) 되돌리기를 진행
        return OK, 'already_original', '이미 원본 상태입니다.'
    if state in ('unknown', 'missing') and not st.get('can_restore'):
        return CANNOT, 'cannot_restore', '게임 파일이 알려진 판이 아니라 되돌릴 수 없습니다 (%s).' % state
    if not st.get('can_restore'):
        return NO_BACKUP, 'no_backup', '검증된 원본 백업이 없어 되돌릴 수 없습니다.'
    return None, '', ''


def wants_yes(question, yes_questions=YES_QUESTIONS):
    return any(k in str(question) for k in yes_questions)


def run_job(api, kind, poll=0.2, *, overall=OVERALL_LIMIT, stall=STALL_LIMIT, cancel=None, yes_questions=YES_QUESTIONS,
            clock=time.monotonic):
    """Api.start 로 창 모드와 같은 작업을 시작하고 끝날 때까지 기다린다.
    (결과, 메시지) — 결과: ok / failed / timeout / cancelled / needs_user.
    전체 제한 시간·무진행 감시·취소가 있고, 질문은 yes_questions 에 있는 것만 「예」로 답한다."""
    first = api.start(kind)
    if not first.get('ok'):
        return 'failed', str(first.get('error') or '작업을 시작하지 못했습니다.')
    began = changed = clock()
    mark, since, answered, refused = None, 0, None, None
    while True:
        if cancel is not None and cancel.is_set():
            return 'cancelled', '취소 요청으로 기다리기를 멈췄습니다. 작업이 중간에 끊겼을 수 있으니 --status-json 으로 확인해 주세요.'
        p = api.progress(since)
        since = p.get('total', since)
        question = p.get('question')
        sig = (p.get('total'), p.get('percent'), question)
        now = clock()
        if sig != mark:
            mark, changed = sig, now
        if question and question != answered:        # 같은 질문에 두 번 답하지 않는다(다음 질문에 묵은 답이 섞이지 않게)
            answered = question
            if wants_yes(question, yes_questions):
                api.answer(True)
            else:
                refused = str(question)
                api.answer(False)
        elif not question:
            answered = None
        if p.get('done'):
            if p.get('ok'):
                return 'ok', ''
            if refused:
                return 'needs_user', '사람의 확인이 필요한 질문이라 중단했습니다: ' + refused.replace('\n', ' ')
            return 'failed', str(p.get('error') or '작업이 실패했습니다.')
        if now - began > overall:
            return 'timeout', '전체 제한 시간(%d초)을 넘겨 기다리기를 멈췄습니다. --status-json 으로 확인해 주세요.' % overall
        if now - changed > stall:
            return 'timeout', '%d초 동안 진행이 없어 멈춘 것으로 보고 기다리기를 멈췄습니다. --status-json 으로 확인해 주세요.' % stall
        time.sleep(poll)


def force_test_game_dir(api, meta, path):
    """--test-game-dir: 시험용 게임 폴더를 명시한다(환경 변수가 아니라 명시 인자). 이 값이 있으면 Steam 자동 찾기를 하지 않고 이 폴더만 쓴다.
    * meta['allow_test_game_dir'](값 또는 호출 가능)이 참일 때만 받는다 — 정식(배포) exe 는 거짓이라 이 옵션을 거부한다(종료 코드 2).
    * 진짜 Steam 라이브러리(libraryfolders.vdf 에 적힌 폴더 포함) 안의 폴더는 거부한다.
    * Steam 정품 확인·빌드·원본 해시 확인은 그대로 거친다(시험용 폴더는 보통 정품 확인에서 멈춘다 = 진짜 설치 없이 연결만 시험)."""
    allow = meta.get('allow_test_game_dir')
    if not (allow() if callable(allow) else bool(allow)):
        raise UsageError('이 exe 는 시험용 옵션(--test-game-dir)을 받지 않습니다. (정식 배포 exe 에서는 꺼져 있습니다)')
    from launcher_common import testguard
    try:
        folder = testguard.validate_test_game_dir(path)
    except ValueError as e:
        raise UsageError(str(e)) from None
    settings = getattr(api, '_settings', None)
    if not isinstance(settings, dict):
        raise UsageError('이 런처는 시험용 폴더 지정을 지원하지 않습니다.')
    settings['game_path'] = str(folder)
    api.find_game = lambda: {'result': 'missing_folder'}          # 폴더가 맞지 않아도 Steam 자동 찾기로 넘어가지 않는다
    meta['_forced_game_dir'] = str(folder)


_JOB_CODES = {'timeout': TIMEOUT, 'cancelled': CANCELLED, 'needs_user': NEEDS_USER}


def run_cli(argv, api, meta, *, stdout=None, poll=0.2, cancel=None, stall=STALL_LIMIT):
    """창 없는 모드를 실행하고 종료 코드를 돌려준다. api 는 launcher.Api 와 같은 메서드(status/start/progress/answer)를 가진 객체.
    cancel: threading.Event (Ctrl+C·Ctrl+Break 때 켜진다)."""
    base = {'schema': SCHEMA, 'game': meta['game'], 'launcher_version': meta['launcher_version']}
    out = None
    try:
        mode, out, timeout, test_dir = _parse(argv)
        if test_dir:
            force_test_game_dir(api, meta, test_dir)
    except UsageError as e:
        return finish({**base, 'ok': False, 'exit_code': USAGE, 'code_name': EXIT_TABLE[USAGE], 'result': 'usage', 'message': str(e)}, USAGE, out, stdout)
    try:
        st = api.status()
        supported = status_payload(st, meta)['supported_build']
        if mode == '--status-json':
            payload = status_payload(st, meta)
            payload['ok'] = st.get('state') != 'error'
            code = OK if payload['ok'] else FAIL
            payload.update(exit_code=code, code_name=EXIT_TABLE[code])
            return finish(payload, code, out, stdout)
        action = 'install' if mode == '--install' else 'uninstall'
        code, result, message = plan(action, st, supported)
        ran = code is None
        if ran:
            outcome, text = run_job(api, 'install' if action == 'install' else 'restore', poll, overall=timeout, stall=stall,
                                    cancel=cancel, yes_questions=tuple(YES_QUESTIONS) + tuple(meta.get('yes_questions') or ()))
            if outcome == 'ok':
                code, result = OK, 'installed' if action == 'install' else 'restored'
                message = '설치를 마쳤습니다.' if action == 'install' else '원본으로 되돌렸습니다.'
            elif outcome in _JOB_CODES:
                code, result, message = _JOB_CODES[outcome], outcome, text
            else:
                code, result, message = classify_error(text, action), 'failed', text
        final = status_payload(api.status(), meta) if ran and code != TIMEOUT else status_payload(st, meta)
        payload = {**final, 'ok': code == OK, 'action': action, 'exit_code': code, 'result': result,
                   'code_name': EXIT_TABLE[code], 'message': message}
        return finish(payload, code, out, stdout)
    except Exception as e:                        # noqa: BLE001  허브는 창이 없으므로 어떤 오류도 JSON 과 코드로 알린다
        return finish({**base, 'ok': False, 'exit_code': FAIL, 'code_name': EXIT_TABLE[FAIL], 'result': 'error',
                       'message': '예상하지 못한 오류: %s' % type(e).__name__}, FAIL, out, stdout)
