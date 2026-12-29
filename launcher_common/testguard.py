"""시험이 진짜 Steam 라이브러리·진짜 게임 폴더를 건드리지 못하게 하는 안전장치.

시험 중에 Steam 자동 찾기가 실제 게임 폴더를 잡아 설치·되돌리기를 실행하는 일을 막는다.
  1) --test-game-dir 옵션(cli.py)은 시험용 폴더만 받는다: 진짜 Steam 라이브러리(libraryfolders.vdf 에 적힌 곳 + Steam 설치 폴더) 안이면 거부한다.
  2) 시험 하니스(unittest)는 install_harness_guards() 로 Steam 자동 찾기 함수를 막아, 시험이 가짜 Steam 을 명시하지 않으면 AssertionError 로 멈춘다.
이 모듈은 읽기만 한다(레지스트리·libraryfolders.vdf 읽기). 게임 폴더 안은 열지 않는다.
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path


def steam_roots():
    found = []
    if sys.platform == 'win32':
        try:
            import winreg
            for hive, key, name in ((winreg.HKEY_CURRENT_USER, r'Software\Valve\Steam', 'SteamPath'),
                                    (winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\WOW6432Node\Valve\Steam', 'InstallPath')):
                try:
                    with winreg.OpenKey(hive, key) as k:
                        found.append(Path(winreg.QueryValueEx(k, name)[0]))
                except OSError:
                    pass
        except ImportError:
            pass
    for env in ('ProgramFiles(x86)', 'ProgramFiles'):
        base = os.environ.get(env)
        if base:
            found.append(Path(base) / 'Steam')
    return [p for p in found if (p / 'steamapps').is_dir()]


def real_steam_library_paths():
    """진짜 Steam 이 쓰는 라이브러리 폴더 전체(Steam 설치 폴더 + libraryfolders.vdf 에 적힌 폴더)."""
    libs = []
    for root in steam_roots():
        libs.append(root)
        try:
            text = (root / 'steamapps' / 'libraryfolders.vdf').read_text(encoding='utf-8', errors='replace')
            libs += [Path(p.replace('\\\\', '\\')) for p in re.findall(r'"path"\s*"([^"]+)"', text)]
        except OSError:
            pass
    out, seen = [], set()
    for lib in libs:
        key = str(lib).casefold().rstrip('\\/')
        if key not in seen:
            seen.add(key)
            out.append(lib)
    return out


def _norm(path):
    try:
        return Path(os.path.realpath(str(path))).as_posix().casefold().rstrip('/')
    except OSError:
        return str(path).replace('\\', '/').casefold().rstrip('/')


def inside_real_library(path):
    """path 가 진짜 Steam 라이브러리(또는 Steam 설치 폴더) 안이면 그 라이브러리 경로를, 아니면 None."""
    target = _norm(path)
    for lib in real_steam_library_paths():
        base = _norm(lib)
        if target == base or target.startswith(base + '/'):
            return lib
    return None


def validate_test_game_dir(path):
    """--test-game-dir 값 검사: 존재하는 폴더이고 진짜 Steam 라이브러리 안이 아니어야 한다. 통과하면 Path, 아니면 ValueError(이유)."""
    p = Path(path)
    if not p.is_dir():
        raise ValueError('시험용 게임 폴더가 없습니다: %s' % path)
    lib = inside_real_library(p)
    if lib is not None:
        raise ValueError('진짜 Steam 라이브러리(%s) 안의 폴더는 시험용으로 쓸 수 없습니다. 진짜 게임 폴더를 보호하기 위해 거부합니다.' % lib)
    return p.resolve()


def assert_not_real_game(path):
    """시험 하니스용: 시험이 건드리려는 경로가 진짜 Steam 라이브러리 안이면 AssertionError 로 즉시 멈춘다."""
    lib = inside_real_library(path)
    if lib is not None:
        raise AssertionError('시험이 진짜 Steam 라이브러리(%s)의 경로를 건드리려 했습니다: %s' % (lib, path))


def install_harness_guards(*modules):
    """unittest.mock.patch 로 각 모듈의 Steam 자동 찾기(_steam_roots·steam_manifests·find_steam_roots)를 막는다. 시험이 가짜 Steam 으로 다시 patch 하면 그것이 우선한다.
    반환: patch 객체 목록(시험 정리 때 stop). 사용: guards = install_harness_guards(AL, launcher); addCleanup(...)"""
    from unittest.mock import patch

    def forbidden(*a, **k):
        raise AssertionError('시험에서 진짜 Steam 자동 찾기를 호출했습니다. 가짜 Steam(steam_manifests/_steam_roots)을 명시하세요.')
    patches = []
    for module in modules:
        for name in ('_steam_roots', 'steam_manifests', 'find_steam_roots'):
            if hasattr(module, name):
                p = patch.object(module, name, forbidden)
                p.start()
                patches.append(p)
    return patches


def isolate_user_dirs(*modules):
    """런처 모듈의 사용자 폴더 경로(DATA_DIR·LOG_FILE·SETTINGS 등, 실제 %LOCALAPPDATA%\\KR-AOS 아래)를 시험 전용 임시 폴더로 바꾼다.
    뒤 스레드(업데이트 조회 등)가 시험이 끝난 뒤 기록을 남겨도 실제 사용자 폴더에 쓰지 않게 한다.
    patch.stopall() 에 풀리지 않도록 모듈 속성을 직접 바꾼다. `import launcher` 바로 뒤에 한 번 부른다. 반환: 임시 폴더."""
    import atexit
    import os
    import shutil
    import tempfile
    real = Path(os.environ.get('LOCALAPPDATA') or (Path.home() / 'AppData' / 'Local')) / 'KR-AOS'
    root = globals().get('_USER_DIR_ROOT')
    if root is None:
        root = Path(tempfile.mkdtemp(prefix='kr_aos_test_userdata_'))
        globals()['_USER_DIR_ROOT'] = root
        atexit.register(shutil.rmtree, root, True)
    real_n = _norm(real)
    for module in modules:
        for name, value in list(vars(module).items()):
            if not isinstance(value, Path) or name.startswith('__'):
                continue
            try:
                rel = Path(_norm(value)).relative_to(real_n)
            except ValueError:
                continue
            keep = Path(value).parts[len(Path(value).parts) - len(rel.parts):] if rel.parts else ()   # 원래 글자 크기 그대로
            setattr(module, name, root.joinpath('KR-AOS', *keep))
    return root


def block_real_update_network(updater):
    """시험이 자기 업데이트 조회로 진짜 GitHub·홈페이지를 부르지 못하게 하고, 업데이트 기록·캐시·잠금은 임시 폴더에 쓰게 한다.
    가짜 서버(127.0.0.1·localhost) 요청만 그대로 보낸다(리다이렉트 대상도 같은 규칙). 기본 출처(game_release_source)로 조회가 시작돼도 곧바로 「인터넷 없음」으로 끝난다.
    모듈을 불러온 직후 한 번 부른다. 시험이 default_updates_root 를 다시 patch 하면 그것이 우선한다.
    patch.stopall() 에 풀리지 않도록 mock.patch 가 아니라 모듈 속성을 직접 바꾼다(시험 프로세스 안에서만). 반환: 임시 업데이트 폴더."""
    import tempfile
    from urllib.parse import urlsplit
    real_open = updater._open
    local = ('127.0.0.1', 'localhost')

    def blocked(url):
        host = (urlsplit(str(url)).hostname or '').lower()
        return None if host in local else updater.UpdateError('network', '시험 중에는 실제 주소를 부르지 않음: ' + host)

    def guarded_open(url, *a, **k):
        err = blocked(url)
        if err is not None:
            raise err
        return real_open(url, *a, **k)

    class GuardedRedirect(updater._Redirect):
        """가짜 서버가 실제 주소로 리다이렉트해도 따라가지 않는다.
        런처의 주소 정책을 먼저 적용해(시험이 기대하는 host_blocked 그대로) 정책이 통과시킨 실제 주소만 여기서 막는다."""
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            self.policy.check(newurl)
            err = blocked(newurl)
            if err is not None:
                raise err
            return super().redirect_request(req, fp, code, msg, headers, newurl)

    if getattr(updater, '_kr_aos_test_root', None) is not None:      # 같은 프로세스에서 두 번 불려도 한 번만
        return updater._kr_aos_test_root
    root = Path(tempfile.mkdtemp(prefix='kr_aos_test_updates_'))
    updater._open = guarded_open
    updater._Redirect = GuardedRedirect
    current = updater.default_updates_root
    if getattr(current, '__module__', None) == updater.__name__ and getattr(current, '__name__', '') == 'default_updates_root':
        updater.default_updates_root = lambda: root               # 시험 하니스가 이미 임시 폴더로 바꿔 두었으면 그대로 둔다
    updater._kr_aos_test_root = root
    import atexit
    import shutil
    atexit.register(shutil.rmtree, root, True)
    return root
