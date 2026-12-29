"""Defilade 전용 AOS 런처. 설치 구현은 defilade_patch에 위임한다."""
from __future__ import annotations

import sys

# [공개하지 않음] 배포판은 여기에서 정품 확인에 필요한 처리를 먼저 한다(steam_verify.py 참고).

import json
import os
import re
import tempfile
import threading
import time
import traceback
import urllib.request
import webbrowser
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

# 통합 런처 공통 모듈(저장소 맨 위 launcher_common). 소스로 실행할 때는 경로를 잡아 주고, exe 로 묶일 때는 build.py 의 --paths 로 묶인다.
_PARENTS = Path(__file__).resolve().parents
_REPO = _PARENTS[1] if len(_PARENTS) > 1 else None      # 이 공개본은 launcher 와 launcher_common 이 나란히 있다
if _REPO and (_REPO / 'launcher_common').is_dir() and str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))
from launcher_common import cli as C  # noqa: E402
from launcher_common import updater as U  # noqa: E402

import defilade_patch as AL

# [뺌] 디스코드 초대 주소와 제보 기능(제보 서버 주소 읽기·보내기). 공개본에서는 제보를 보낼 수 없다.
HOMEPAGE_URL = 'https://kr-aos.win'
CATALOG_URL = 'https://kr-aos.win/games.json'
UPDATE_REPO = 'magicianaos/Defilade_AOS_Korean'        # 자기 업데이트 조회 저장소(GitHub 우선, 접속·응답 오류 등에서 홈페이지 허브 목록 사용)
UPDATE_ASSET_PREFIX = 'Defilade_KR_Patch_'            # build.py 의 NAME 과 같은 접두사 — exe 자산을 이 이름으로 고른다
APP_ID = AL.APP_ID
RELEASE = AL.release_info()
VERSION = RELEASE.get('version', 'v1.0')
RELEASE_DATE = RELEASE.get('release_date', '')
GAME_NAME = 'Defilade'
GAME_TITLE = 'Defilade'
DATA_DIR = Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'KR-AOS' / 'Defilade'
SETTINGS = DATA_DIR / 'launcher.json'
LOG_FILE = DATA_DIR / 'launcher_log.txt'
CATALOG_CACHE = DATA_DIR / 'catalog_cache.json'
INSIDE_ARCHIVE = ('압축 파일 안에서 바로 켠 것으로 보입니다. 이렇게 켜면 도중에 런처 파일이 지워져 설치가 멈출 수 있습니다.\n'
                  '런처를 끄고, 압축을 일반 폴더에 푼 뒤 그 폴더의 런처를 켜 주세요.')


def patch_notes(info):
    # 패치별 업데이트 기록(changelog.py)을 최신 순으로 먼저 보여 주고, 설치·백업 안내를 뒤에 붙인다.
    import kr_fonts
    from changelog import CHANGELOG
    notes = [dict(n) for n in CHANGELOG]
    notes.append({'date': RELEASE_DATE, 'version': VERSION, 'title': '설치 · 언어 고르기 · 원본 백업',
                  'items': ['적용 대상: Defilade %s (Steam 빌드 %s).' % (info['game_version'], info['steam_build']),
                            '게임을 켜면 바로 한국어로 나옵니다. 영어로 바꾸려면 게임 옵션 → LANGUAGE 에서 ENGLISH 를 고르세요. 고른 언어는 다음에도 그대로입니다.',
                            '게임 언어의 중국어(简体中文) 자리를 한국어로 바꾸는 방식입니다. 한국어 표·글꼴은 게임 폴더의 KR-AOS_Korean 폴더에 둡니다.',
                            '한글 글꼴은 게임 옵션 → LANGUAGE 아래 「한글 글꼴」에서 바꿉니다. 들어 있는 글꼴은 모두 SIL Open Font License 1.1 이고, 라이선스 원문도 같은 폴더에 있습니다: 본고딕(Adobe), '
                            + ', '.join(f"{f['name']}({f['by']})" for f in kr_fonts.EXTRA) + '.',
                            '게임 파일을 통째로 배포하지 않습니다. 설치할 때 이 PC 의 Defilade.pck 에서 화면 글을 다루는 스크립트 97~98개를 고치고, 바뀌는 부분(약 2.3MB)의 원본을 게임 폴더 안 백업 폴더에 보관합니다.',
                            '원래대로 되돌리기는 상태에 따라 PCK를 복원하거나 유지합니다. PCK를 복원하는 경우에는 쓰기 전과 쓴 뒤 전체 SHA-256을 확인합니다.',
                            '게임이 업데이트되면 번역이 있는 글은 한국어로, 새로 생긴 글은 영어로 나옵니다. 한글패치가 풀리면 영어로 나오니 런처로 다시 설치하세요.',
                            '설치할 때 Steam에 게임 소유를 직접 확인합니다. Steam을 켜고 게임을 구매한 계정으로 로그인해 주세요.',
                            '세이브는 건드리지 않습니다. 게임 설정에서는 언어 값 하나만 중국어에서 영어로 바꿉니다(한글패치가 풀렸을 때 중국어가 나오지 않게).']})
    return notes


def log_file(msg):
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        with LOG_FILE.open('a', encoding='utf-8') as f:
            f.write(f'[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}\n')
    except OSError:
        pass


def inside_archive(exe=None, temp=None):
    """압축 파일 안에서 바로 켠 것으로 보이는가: 압축 프로그램은 exe 를 임시 폴더에 풀어 켜고, 그 파일은 도중에 지워질 수 있다."""
    if exe is None and not getattr(sys, 'frozen', False):
        return False
    try:
        return Path(exe or sys.executable).resolve().is_relative_to(Path(temp or tempfile.gettempdir()).resolve())
    except (OSError, ValueError):
        return False


def load_json(path, default=None):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return default


def save_json(path, data):
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + '.tmp')
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
        os.replace(tmp, path)
    except OSError:
        pass


def catalog_games(data):
    rows = data.get('games', []) if isinstance(data, dict) else data
    if not isinstance(rows, list):
        raise ValueError('게임 목록 형식이 다릅니다.')
    result, seen = [], set()
    for row in rows[:64]:
        if not isinstance(row, dict):
            continue
        slug = str(row.get('slug', ''))[:80]
        if not re.fullmatch(r'[a-z0-9-]+', slug) or slug in seen:
            continue
        seen.add(slug)
        game = {k: str(row.get(k, ''))[:250] for k in
                ('name_ko', 'name_en', 'status_label', 'version', 'game_version')}
        changelog = row.get('changelog', [])
        dates = [str(n.get('date', '')) for n in changelog if isinstance(n, dict)] if isinstance(changelog, list) else []
        game['last_patch_date'] = str(row.get('last_patch_date') or row.get('date') or row.get('posted') or (max(dates) if dates else ''))[:40]
        game['slug'] = slug
        page = row.get('page')
        if not isinstance(page, str):
            page = f'{HOMEPAGE_URL}/games/{slug}.html'
        download = row.get('download', row.get('download_url', ''))
        for field, url in [('page', page), ('download', download)]:
            parsed = urlsplit(str(url))
            game[field] = str(url) if parsed.scheme == 'https' and parsed.hostname in (
                'kr-aos.win', 'www.kr-aos.win', 'github.com') else ''
        result.append(game)
    if not result:
        raise ValueError('게임 목록이 비어 있습니다.')
    return result


class Api:
    def __init__(self):
        self._window = None
        self._lock = threading.Lock()
        self._catalog_lock = threading.Lock()
        self._job = {'running': False}
        self._answer = None
        self._answer_ev = threading.Event()
        settings = load_json(SETTINGS, {})
        self._settings = settings if isinstance(settings, dict) else {}
        self._init_called = self._init_late = False
        self._ready = None                 # 마지막 준비 확인 결과(prepare)
        self._catalog = None
        self._catalog_at = 0
        self._updater = None

    # ---- 자기 업데이트 (launcher_common.updater). 조회·받기는 모두 뒤 스레드, 화면은 update_state() 만 읽는다.
    def _update_source(self):
        # GitHub releases/latest 우선 → 접속 실패·403/429·5xx·응답 깨짐일 때만 허브 목록(kr-aos.win/hub/catalog.json).
        return U.game_release_source('defilade', UPDATE_REPO)

    def _exit_app(self):
        try:
            if self._window is not None:
                self._window.destroy()
        except Exception:
            pass
        os._exit(0)

    def _start_update_check(self):
        try:
            if self._updater is None:
                self._updater = U.SelfUpdater(slug='defilade', current_version=VERSION, source=self._update_source(),
                                              asset_prefix=UPDATE_ASSET_PREFIX, log=log_file, exit_fn=self._exit_app,
                                              busy=lambda: bool(self._job.get('running')),
                                              patch_installed=lambda: U.patch_installed_from_status(self.status()))   # 업데이트 전 패치 설치 여부를 인계 기록에
            self._updater.start_check()
        except Exception as e:
            log_file(f'업데이트 확인 시작 실패(넘어감): {e}')

    def update_state(self):
        try:
            return self._updater.state() if self._updater else {'show': False, 'poll': True}
        except Exception:
            return {'show': False, 'poll': False}

    def update_start(self):
        return self._updater.start_download() if self._updater else {'ok': False, 'error': '업데이트 확인이 아직 끝나지 않았습니다.'}

    def update_cancel(self):
        return self._updater.cancel() if self._updater else {'ok': True}

    def update_dismiss(self):
        return self._updater.dismiss() if self._updater else {'ok': True}

    def auto_install(self):
        # [업데이트]로 바뀌어 다시 켜졌고 그 전에 패치가 깔려 있었으면 평소와 같은 확인(정품·원본 해시·게임 버전·게임 실행 중)을
        # 거쳐 설치를 이어간다. 실제 설치는 화면이 평소 설치 흐름(start('install'))으로 시작하므로 확인이 한 번 더 돈다.
        if self._updater is None:
            return {'run': False, 'text': ''}
        return self._updater.resume_install(self.status, AL.game_running)

    def watch_init(self):
        """20초 동안 화면이 부르지 않으면 기록한다(PC 가 느려 늦는 것인지는 뒤에 「늦게 연결됨」이 남는지로 안다)."""
        if not self._init_called:
            self._init_late = True
            log_file('[화면 연결] 20초 동안 화면이 런처를 부르지 않음(뒤에 「늦게 연결됨」이 없으면 화면 부품 WebView2 를 확인)')

    def init(self):
        """창에 보일 값만 돌려준다. 설치 엔진·짐 확인은 여기서 하지 않고 prepare() 가 따로 한다(v1.5.11: 어떤 오류에도 창이 멈추지 않게)."""
        if self._init_late:
            log_file('[화면 연결] 늦게 연결됨(느린 PC 이거나 처음 실행)')
            self._init_late = False
        self._init_called = True

        def safe(what, call, default):
            try:
                return call()
            except Exception:
                log_file(f'[화면 값] {what} 읽기 실패(넘어감)\n{AL.mask_paths(traceback.format_exc())}')
                return default
        self._start_update_check()
        info = AL.window_info()
        return {'auto_install': safe('이어가기', lambda: bool(self._updater and self._updater.resume_pending), False),   # 패치 설치 이어가기 차례
                'place_note': INSIDE_ARCHIVE if safe('실행 자리', inside_archive, False) else '',
                'app': AL.APP_NAME, 'version': VERSION, 'label': RELEASE.get('label', ''), 'release_date': RELEASE_DATE,
                'game_name': GAME_NAME, 'game_title': GAME_TITLE,
                'game_build': '%s (Steam 빌드 %s)' % (info['game_version'], ', '.join(info['supported_builds'])),
                'lang_hint': '게임을 켜면 바로 한국어로 나옵니다. 영어로 바꾸려면 게임 옵션 → LANGUAGE 에서 ENGLISH 를 고르세요.',
                'game_version': info['game_version'], 'steam_build': info['steam_build'], 'supported_builds': info['supported_builds'],
                'original_sha256': info['original_sha256'], 'patched_sha256': info['patched_sha256'],
                'notes': safe('업데이트 기록', lambda: patch_notes(info), []), 'backup_dir': AL.BACKUP_DIR_NAME}

    # ---- 준비 확인(v1.5.11)
    @staticmethod
    def _problem(failure, where):
        """실패를 기록에 남기고 화면이 쓸 값(이유·붙여 넣을 글)으로 바꾼다."""
        w = sys.getwindowsversion()
        files = ', '.join(failure['files'])
        log_file(f'[{where}] 실패 · 종류: {failure["kind"]} · {failure["detail"]}' + (f' · 파일: {files}' if files else '')
                 + ('\n' + failure['trace'].rstrip() if failure['trace'] else ''))
        copy = '\n'.join([f'[{GAME_NAME} 한글패치 런처 {VERSION}] {where} 오류', f'이유: {failure["text"]}', f'종류: {failure["kind"]}',
                          f'내용: {failure["detail"]}', *([f'파일: {files}'] if files else []),
                          f'Windows {w.major}.{w.minor}.{w.build} · 기록 파일: ' + AL.mask_paths(LOG_FILE)])
        return {**{k: failure[k] for k in ('ok', 'kind', 'title', 'text', 'detail', 'files')}, 'copy': copy}

    def prepare(self):
        """설치에 쓰는 짐과 모듈이 온전한지 확인한다. 창이 뜬 뒤 화면이 부르고, [다시 확인]과 설치 시작 때도 다시 돈다."""
        try:
            result = AL.launcher_gone() or AL.prepare()
        except Exception as e:
            result = AL.explain(e)
        if not result['ok']:
            result = self._problem(result, '준비 확인')
        elif self._ready is None or not self._ready['ok']:
            log_file(f'[준비 확인] 통과 · {VERSION}')
        self._ready = result
        return result

    def screen_error(self, text):
        """화면 쪽에서 난 오류를 기록에 남긴다."""
        log_file('[화면 오류] ' + AL.mask_paths(str(text)[:2000]))
        return True

    def _remember_game(self, path):
        self._settings['game_path'] = str(path)
        save_json(SETTINGS, self._settings)

    @staticmethod
    def _check_candidate(path, records):
        check = AL.steam_check(path, records)
        log_file(f'Steam 설치 확인: {path} · {check["reason"] or "통과"}')
        if check.get('note'):
            log_file(check['note'])
        return check

    def find_game(self):
        try:
            records = AL.steam_manifests(log_file)
            candidates = [m for m in records if m['exists'] and AL.is_game_dir(m['path'])]
            failure = None
            for m in candidates:
                path = m['path']
                check = self._check_candidate(path, records)
                if check['ok']:
                    self._remember_game(path)
                    return {'result': 'found', 'path': str(path)}
                reason = check['reason']
                if failure is None:
                    failure = {'result': 'not_genuine', 'reason': reason, 'short': short_reason(reason),
                               'path': str(path), 'steam_build': str(check.get('build_id') or '')}
            if failure:
                return failure
            if any(m['exists'] for m in records):
                state = 'error'
                message = 'Steam 설치 폴더에 Defilade.exe 또는 Defilade.pck가 없습니다. Steam에서 게임 파일 무결성을 검사해 주세요.'
            elif records:
                state = 'missing_folder'
                message = 'Steam 설치 기록에 적힌 게임 폴더가 없습니다.'
            else:
                state = 'not_installed'
                message = 'Steam 라이브러리에서 Defilade 설치 기록을 찾지 못했습니다.'
            log_file(f'Steam 자동 찾기 실패: {message}')
            return {'result': state, 'message': message}
        except OSError as e:
            log_file(f'Steam 목록 읽기 실패: {e}')
            return {'result': 'error', 'message': 'Steam 설치 정보를 읽을 수 없습니다.'}

    def browse(self):
        import webview
        kind = getattr(getattr(webview, 'FileDialog', None), 'FOLDER', None) or webview.FOLDER_DIALOG
        result = self._window.create_file_dialog(kind)
        if not result:
            return {'cancelled': True}
        path = Path(result[0] if isinstance(result, (list, tuple)) else result)
        candidates = [candidate for candidate in (path, *path.parents) if AL.is_game_dir(candidate)]
        if not candidates:
            log_file(f'Steam 수동 찾기 실패: {path} · Defilade.exe 또는 Defilade.pck 없음')
            return {'error': 'Defilade의 Steam 설치 폴더(Defilade.exe와 Defilade.pck가 있는 폴더)를 선택해 주세요.'}
        try:
            records = AL.steam_manifests(log_file)
            failure = None
            for candidate in candidates:
                check = self._check_candidate(candidate, records)
                if check['ok']:
                    self._remember_game(candidate)
                    return {'path': str(candidate)}
                failure = failure or check['reason']
            return {'error': failure, 'steam_failed': True}
        except OSError as e:
            log_file(f'Steam 목록 읽기 실패: {e}')
            return {'error': 'Steam 설치 정보를 읽을 수 없습니다.', 'steam_failed': True}

    def _installed(self, path, state):
        if state not in ('patched', 'other_patch'):
            return None
        try:
            return AL.installed_info(Path(path))
        except Exception:
            return None

    def refresh_record(self):
        """허브 설치 요청 때: 이미 같은 번역 짐(결과 해시·추가 파일·설치 기록 확인값이 같음)이 설치된 PC 라면 설치 기록의 판만 이 판으로 갱신한다.
        게임 파일은 바꾸지 않고, Steam 정품·빌드 확인(_status)을 통과한 PC 에서만 한다. 갱신하면 True."""
        try:
            path = self._settings.get('game_path')
            if not path or not AL.is_game_dir(Path(path)):
                found = self.find_game()
                if found.get('result') != 'found':
                    return False
                path = found['path']
            st = self._status(path)
            if st.get('state') != 'patched' or st.get('steam_build') not in AL.SUPPORTED_BUILDS:
                return False
            return bool(AL.sync_record(Path(path), log_file))
        except Exception as e:
            log_file(f'설치 기록 갱신 건너뜀: {e}')
            return False

    def _status(self, path):
        check = AL.steam_check(Path(path))
        build = str(check.get('build_id', '') or '')
        if not check.get('ok'):
            reason = check.get('reason', 'Steam 설치 확인에 실패했습니다.')
            return {'state': 'not_genuine', 'path': str(path), 'reason': reason, 'short': short_reason(reason),
                    'game_version': '', 'steam_build': build}
        st = AL.inspect(Path(path), lambda msg: None)
        state = st.get('state', 'unknown')
        if state not in ('original', 'patched', 'other_patch', 'unknown', 'missing'):
            state = 'unknown'
        note = ''
        net = st.get('net', 'na')
        run = st.get('net_run') if isinstance(st.get('net_run'), dict) else None
        can_net_only = net_only_installed = False
        net_only_reason = ''
        if build not in AL.SUPPORTED_BUILDS:
            # 지원하지 않는 게임 버전: Steam 빌드가 지원 목록에 없을 때만. v1.5 안전망이 켜져 있으면 「일부만 한국어」로 알린다
            net_word = ('on' if st.get('net_exe_ok') else 'exe') if net == 'on' else ''
            state, note = 'unknown', AL.build_message(build, net_word)
            if AL.is_newer_build(build):
                # v1.5.6: 지원 목록보다 새 게임 빌드 → 확인된 실행 파일·Steam 모듈·Sentry 조합이면 「안전망만 설치」(pck 는 건드리지 않음)
                nc = AL.net_only_check(Path(path), build)
                can_net_only, net_only_reason = bool(nc.get('ok')), str(nc.get('reason') or '')
                net_only_installed = can_net_only and net == 'on' and bool(st.get('kr_files'))
                run_text = run['text'] if run else '다음 게임 실행에서 번역 표를 확인합니다'
                if net_only_installed:
                    note = (f'안전망 설치됨(새 게임 버전 · 빌드 {build}). 번역이 있는 글은 한국어로 나오고, 새로 생긴 글은 '
                            f'새 판이 나올 때까지 영어로 나옵니다. {run_text}.')
                elif can_net_only:
                    note = (f'새 게임 버전(빌드 {build})입니다. 한글패치 정식 대응 전이라 일부 영어가 남을 수 있습니다. '
                            '[안전망만 설치]를 누르면 메뉴·유닛 이름 등 번역 표 글을 한국어로 유지합니다(Defilade.pck 는 건드리지 않음).')
                else:
                    note = net_only_reason or f'새 게임 버전(빌드 {build})입니다. 안전망을 넣을 수 없습니다.'
        backup = bool(st.get('backup_ok'))
        files = [{'path': str(f.get('path', '')), 'state': str(f.get('state', '')),
                  'text': str(f.get('text', f.get('state', '')))}
                 for f in st.get('files', []) if isinstance(f, dict)]
        return {'state': state, 'path': str(path), 'files': files, 'backup': backup,
                'known_build': build in AL.SUPPORTED_BUILDS, 'sha256': '',
                'build_supported': build in AL.SUPPORTED_BUILDS,   # 허브 CLI: 주 빌드가 아니어도 지원 빌드면 설치 허용
                # v1.5.6 새 게임 빌드: 안전망만 설치(can_net_only) / 이미 설치됨 / 못 하는 이유 / 직전 게임 실행 기록
                'new_build': AL.is_newer_build(build), 'can_net_only': can_net_only, 'net_only_installed': net_only_installed,
                'net_only_reason': net_only_reason, 'net_run': run, 'install_mode': str(st.get('install_mode') or ''),
                'game_version': st.get('game_version', '') if build in AL.SUPPORTED_BUILDS else '',
                'steam_build': build, 'note': note, 'old_release': '',
                'kr_files': bool(st.get('kr_files')),
                'installed': self._installed(path, state),
                # v1.5 업데이트 안전망: net = on/none/steam_restored/partial/old/broken/unknown/missing/na
                'net': net, 'net_text': str(st.get('net_text', '')), 'net_addable': bool(st.get('net_addable')),
                'net_present': bool(st.get('net_present')), 'se': bool(st.get('se')),      # v1.5.16: DefiladeSE 가 깔려 있음
                'net_tell': bool(st.get('net_tell')),      # 사용자가 할 일이 있는 상태: net_text 를 그대로 보여 줌
                'can_install': state in ('original', 'other_patch') or (state == 'patched' and (not st.get('kr_files') or bool(st.get('net_addable')))),
                # v1.5.5 다시 설치하기: 이 판이 이미 설치되어 [패치 설치하기]가 할 일이 없을 때(백업이 있어야 원본으로 되돌린 뒤 다시 설치)
                'can_reinstall': state == 'patched' and bool(st.get('kr_files')) and not st.get('net_addable') and backup,
                'can_restore': bool(st.get('pending_revert')) or (backup and state in ('patched', 'other_patch')) or bool(st.get('net_present')),
                'can_import': False}

    def status(self):
        path = self._settings.get('game_path')
        if self._job.get('running'):
            return {'state': 'busy', 'path': path}
        if not path or not AL.is_game_dir(Path(path)):
            found = self.find_game()
            if found['result'] != 'found':
                return {'state': found['result'], **{k: v for k, v in found.items() if k != 'result'}}
            path = found['path']
        try:
            return self._status(path)
        except Exception as e:
            if isinstance(e, AL.PatchError):
                log_file(f'상태 확인 실패: {e}')
                return {'state': 'error', 'path': str(path), 'message': str(e)}
            detail = AL.mask_paths(f'{type(e).__name__}: {e}')
            problem = self._problem({'ok': False, 'kind': 'game', 'title': '게임 상태를 확인하지 못했습니다', 'files': [], 'detail': detail,
                                     'text': '게임 상태를 확인하지 못했습니다. ' + AL.say(e), 'trace': AL.mask_paths(traceback.format_exc())}, '상태 확인')
            return {'state': 'error', 'path': str(path), 'message': problem['text'], 'problem': problem}

    # Defilade에는 Electron 화면 번역층·영어 남음 기록이 없다. 화면 자리만 유지한다.
    def screen2_get(self):
        return {'ok': True, 'on': False, 'not_applicable': True}

    def screen2_set(self, on):
        return {'ok': False, 'error': 'Defilade에는 해당 기능이 없습니다.'}

    def misslog_get(self):
        return {'ok': True, 'on': False, 'lines': 0, 'exists': False, 'not_applicable': True}

    def misslog_set(self, on):
        return {'ok': False, 'error': 'Defilade에는 해당 기능이 없습니다.'}

    def misslog_open(self):
        return {'ok': False, 'error': 'Defilade에는 해당 기능이 없습니다.'}

    def misslog_clear(self):
        return {'ok': False, 'error': 'Defilade에는 해당 기능이 없습니다.'}

    def import_backup(self):
        return {'ok': False, 'error': 'Defilade 런처는 바뀌는 부분의 원본만 백업하므로 원본 백업 등록이 필요 없습니다. 되돌리기가 안 되면 Steam 무결성 검사를 이용해 주세요.'}

    def _unused_import_backup(self):
        import webview
        kind = getattr(getattr(webview, 'FileDialog', None), 'OPEN', None) or webview.OPEN_DIALOG
        result = self._window.create_file_dialog(kind, allow_multiple=False)
        if not result:
            return {'cancelled': True}
        source = result[0] if isinstance(result, (list, tuple)) else result
        return self.start('import', source)

    def start(self, kind, source=None):
        if kind not in ('install', 'reinstall', 'net_only', 'restore', 'import', 'verify'):
            return {'ok': False, 'error': '지원하지 않는 작업입니다.'}
        with self._lock:
            if self._job.get('running'):
                return {'ok': False, 'error': '이미 작업 중입니다.'}
            if self._updater is not None and self._updater.applying:
                return {'ok': False, 'error': '런처를 업데이트하는 중입니다. 곧 다시 시작됩니다.'}
            path = self._settings.get('game_path')
            if not path or not AL.is_game_dir(Path(path)):
                return {'ok': False, 'error': '게임 설치 폴더를 먼저 확인해 주세요.'}
            try:
                st = self._status(path)
            except Exception as e:
                log_file('[작업 시작] 상태 확인 실패\n' + AL.mask_paths(traceback.format_exc()))
                return {'ok': False, 'error': '게임 상태를 확인하지 못했습니다. ' + AL.say(e)}
            if kind == 'install' and not st.get('can_install') and st.get('can_net_only'):
                kind = 'net_only'   # v1.5.6: 허브 CLI 의 --install 은 새 게임 빌드에서 안전망만 설치로
            if kind == 'net_only' and not st.get('can_net_only'):
                return {'ok': False, 'error': st.get('net_only_reason') or st.get('note') or '안전망만 설치는 지원 목록보다 새 게임 빌드에서만 쓸 수 있습니다.'}
            if kind == 'install' and not st.get('can_install'):
                reason = '확인된 원본 버전에만 설치할 수 있습니다. Steam에서 게임 파일 무결성을 검사해 주세요.'
                if st['state'] == 'patched' and not st.get('backup'):
                    reason = '현재 패치는 설치되어 있지만 이 런처의 원본 백업이 없습니다. [설정 › 원본 백업 등록] 또는 Steam 게임 파일 무결성 검사를 이용해 주세요.'
                return {'ok': False, 'error': st.get('reason', reason)}
            if kind == 'reinstall' and not st.get('can_reinstall'):
                return {'ok': False, 'error': '다시 설치하기는 이 판의 한글패치가 설치되어 있고 원본 백업이 있을 때만 쓸 수 있습니다.'}
            if kind == 'restore' and not st.get('can_restore'):
                return {'ok': False, 'error': '이 런처의 검증된 원본 백업으로 복원할 수 없습니다. Steam에서 게임 파일 무결성을 검사해 주세요.'}
            if kind in ('install', 'reinstall', 'net_only'):
                ready = self.prepare()      # 엔진·짐이 온전할 때만 시작(게임 파일을 만지기 전). 설치 안의 확인은 그대로 다시 돈다
                if not ready['ok']:
                    return {'ok': False, 'error': ready['text']}
            if kind == 'verify' and st.get('state') == 'not_genuine':
                return {'ok': False, 'error': st.get('reason')}
            if kind == 'import' and st.get('backup'):
                return {'ok': False, 'error': '이미 검증된 원본 백업이 있습니다.'}
            self._job = {'running': True, 'kind': kind, 'lines': [], 'percent': 0,
                         'question': None, 'done': False, 'ok': False, 'error': None}
        threading.Thread(target=self._run, args=(kind, Path(path), source), daemon=True).start()
        return {'ok': True}

    def _log(self, msg):
        msg = str(msg)
        log_file(msg)
        with self._lock:
            self._job['lines'].append(msg)
            match = re.search(r'\[진행\s+(\d{1,3})%\]', msg)
            if match:
                self._job['percent'] = max(self._job['percent'], min(100, int(match.group(1))))

    def _ask(self, msg):
        self._answer_ev.clear()
        with self._lock:
            self._answer = None
            self._job['question'] = str(msg)
        self._answer_ev.wait()
        with self._lock:
            self._job['question'] = None
        return bool(self._answer)

    def answer(self, yes):
        self._answer = yes is True
        self._answer_ev.set()
        return True

    def _run(self, kind, game, source=None):
        try:
            if kind == 'install':
                AL.install(game, self._log, self._ask)
            elif kind == 'reinstall':
                AL.reinstall(game, self._log, self._ask)
            elif kind == 'net_only':
                AL.install_net_only(game, self._log, self._ask)
            elif kind == 'import':
                AL.import_backup(game, Path(source), self._log)
            elif kind == 'verify':
                AL.verify_genuine(game, self._log)
            else:
                AL.restore(game, self._log)
            with self._lock:
                self._job['ok'], self._job['percent'] = True, 100
        except AL.PatchError as e:
            with self._lock:
                self._job['error'] = str(e)
            self._log(f'[중단] {e}')
            if e.__cause__ is not None:      # 화면에는 한국어 까닭만, 원래 오류는 기록 파일에만
                log_file('[원래 오류]\n' + AL.mask_paths(traceback.format_exc()))
        except Exception as e:
            log_file(AL.mask_paths(traceback.format_exc()))
            with self._lock:
                self._job['error'] = f'작업을 마치지 못했습니다.\n{AL.say(e)}\n기록 파일: {AL.mask_paths(LOG_FILE)}'
            if isinstance(e, ImportError):
                problem = self._problem(AL.explain(e), '작업')
                with self._lock:
                    self._job['error'] = '작업을 마치지 못했습니다.\n' + problem['text']
        finally:
            with self._lock:
                self._job['done'], self._job['running'] = True, False

    def progress(self, since=0):
        try:
            since = max(0, int(since))
        except (ValueError, TypeError):
            since = 0
        with self._lock:
            j = self._job
            return {'running': j.get('running', False), 'done': j.get('done', False),
                    'ok': j.get('ok', False), 'error': j.get('error'),
                    'percent': j.get('percent', 0), 'question': j.get('question'),
                    'lines': j.get('lines', [])[since:], 'total': len(j.get('lines', []))}

    def catalog(self):
        with self._catalog_lock:
            if self._catalog and time.monotonic() - self._catalog_at < 300:
                return self._catalog
            try:
                request = urllib.request.Request(CATALOG_URL, headers={'User-Agent': 'KR-AOS-Launcher/' + VERSION.lstrip('v')})
                with urllib.request.urlopen(request, timeout=6) as response:
                    if urlsplit(response.geturl()).scheme != 'https':
                        raise ValueError('HTTPS 목록이 아닙니다.')
                    raw = response.read(512 * 1024 + 1)
                if len(raw) > 512 * 1024:
                    raise ValueError('목록이 너무 큽니다.')
                games = catalog_games(json.loads(raw.decode('utf-8-sig')))
                result = {'games': games, 'source': 'remote'}
                # 홈페이지 게시 전의 새 게임도 번들 목록에서 확인할 수 있다.
                local = catalog_games(load_json(AL.resource_path('ui/games.json'), {}))
                missing = [g for g in local if g['slug'] not in {r['slug'] for r in games}]
                if missing:
                    result['games'] += missing
                    result['source'] = 'remote_local'
                save_json(CATALOG_CACHE, result)
            except Exception:
                cached = load_json(CATALOG_CACHE)
                try:
                    result = {'games': catalog_games(cached), 'source': 'cache'}
                except (ValueError, TypeError):
                    result = {'games': catalog_games(load_json(AL.resource_path('ui/games.json'), {})), 'source': 'local'}
            self._catalog = result
            self._catalog_at = time.monotonic()
            return result

    def open_catalog_link(self, slug):
        data = self._catalog or {'games': catalog_games(load_json(AL.resource_path('ui/games.json'), {}))}
        game = next((g for g in data['games'] if g['slug'] == slug), None)
        if game and game['page']:
            webbrowser.open(game['page'])
            return True
        return False

    def open_link(self, which):
        url = {'homepage': HOMEPAGE_URL}.get(which)
        if url:
            webbrowser.open(url)
        return bool(url)

    def open_folder(self, which):
        path = self._settings.get('game_path')
        game = Path(path) if path else None
        target = {'game': game, 'backup': game / AL.BACKUP_DIR_NAME if game else None,
                  'log': LOG_FILE if LOG_FILE.exists() else DATA_DIR}.get(which)
        if not target or not Path(target).exists():
            return {'ok': False, 'error': '아직 없는 폴더(파일)입니다.'}
        os.startfile(str(target))
        return {'ok': True}


def short_reason(reason):
    for key, text in (('업데이트', 'Steam 업데이트 대기 중 — 끝난 뒤 다시 확인'), ('로그인', 'Steam 로그인 확인 필요'),
                      ('크랙', '크랙·에뮬레이터 흔적 발견'), ('소유', 'Steam 소유 정보 확인 실패'), ('설치가 아직', 'Steam 설치 끝나기를 기다리는 중'), ('설치 기록', 'Steam 설치 기록 없음')):
        if key in (reason or ''):
            return text
    return 'Steam 설치 확인 실패'


def main():
    # 자기 업데이트의 마무리(새 exe 가 옛 exe 를 교체) — 창·Steam·게임 어느 것도 건드리지 않고 먼저 처리한다
    finished = U.finish_update_main(sys.argv[1:])
    if finished is not None:
        sys.exit(finished)
    if '--selftest' in sys.argv:
        log_path = None
        if '--log' in sys.argv:
            log_path = Path(sys.argv[sys.argv.index('--log') + 1])
        code = AL.selftest(log_path)
        checks = {}
        try:
            import webview
            checks['pywebview_import'] = True
            for name in ('index.html', 'app.js', 'games.json', 'catalog-fallback.js'):
                checks[name] = AL.resource_path('ui/' + name).is_file()
            checks['launcher_common'] = callable(U.finish_update_main) and callable(C.run_cli) and callable(U.SelfUpdater)
            checks['release_version'] = bool(U.parse_version(VERSION))      # 자기 업데이트가 쓰는 현재 버전 = exe 안 release.json (값은 frozen_selftest.json 의 launcher_version)
            if not all(checks.values()):
                code = 1
        except Exception as e:
            checks['error'] = str(e)
            code = 1
        if log_path:
            report = load_json(log_path, {}) or {}
            report['launcher_checks'] = checks
            report['launcher_version'] = VERSION
            report['launcher_checks_scope'] = '구성 파일·모듈 검사; 실제 창과 게임 실행은 검사하지 않음'
            save_json(log_path, report)
        sys.exit(code)
    if C.is_cli_request(sys.argv[1:]):
        # 창 없는 모드(허브용): 창 모드와 같은 Api 로 같은 확인(정품·빌드·원본 해시·실행 중)을 거친다. 자기 업데이트 조회는 하지 않는다.
        meta = {'game': 'defilade', 'launcher_version': VERSION, 'supported_build': lambda: AL.STEAM_BUILD}
        cancel = threading.Event()          # Ctrl+C / Ctrl+Break → 기다리기를 멈추고 종료 코드 10
        try:
            import signal
            for name in ('SIGINT', 'SIGBREAK'):
                if hasattr(signal, name):
                    signal.signal(getattr(signal, name), lambda *a: cancel.set())
        except (ValueError, OSError):
            pass
        api = Api()
        if '--install' in sys.argv:
            api.refresh_record()            # 같은 번역 짐으로 설치된 옛 판이면 기록의 판만 새 판으로 갱신(설치는 다시 하지 않음)
        sys.exit(C.run_cli(sys.argv[1:], api, meta, cancel=cancel))
    try:
        import webview
        api = Api()
        win = webview.create_window('AOS Translation Launcher — Defilade 한글패치',
                                    url=AL.resource_path('ui/index.html').as_uri(), js_api=api,
                                    width=1296, height=860, min_size=(960, 650),
                                    background_color='#101311')
        api._window = win
        w = sys.getwindowsversion()
        log_file(f'런처 시작 {VERSION} · Windows {w.major}.{w.minor}.{w.build}')
        watch = threading.Timer(20, api.watch_init)
        watch.daemon = True
        watch.start()
        webview.start(gui='edgechromium', debug='--debug' in sys.argv)
    except Exception:
        log_file(AL.mask_paths(traceback.format_exc()))
        if os.name == 'nt':
            import ctypes
            ctypes.windll.user32.MessageBoxW(
                None, '런처 화면을 열지 못했습니다.\nMicrosoft Edge WebView2 Runtime 설치 여부를 확인해 주세요.'
                '\n설치 안내: https://developer.microsoft.com/microsoft-edge/webview2/'
                f'\n\n오류 기록: {LOG_FILE}', 'AOS 런처 시작 오류', 0x10)
        sys.exit(1)


if __name__ == '__main__':
    main()
