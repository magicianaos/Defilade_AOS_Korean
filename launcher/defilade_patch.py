"""Defilade 한글패치 설치 엔진. 사용자의 Steam 설치본만 고친다.

[공개본 안내] 이 파일은 배포판에서 다음을 뺀 것이다. 뺀 자리마다 「[공개하지 않음]」이라고 적었다.
  - 보호된 게임 자료를 다루는 부분과 무엇을 바꿀지 적은 규칙
  - Steam 정품 확인과 거기에 쓰는 자료
그래서 이 공개본으로는 설치가 되지 않는다. 설치·다시 설치·안전망 설치는 check_engine() 에서 멈추고, 정품 확인은 언제나 거부한다.
백업·되돌리기·파일 넣기와 걷기·쓰는 순서는 배포판과 같은 코드다.

방식: 설치할 때 사용자 PC 의 Defilade.pck 에서 화면 글을 다루는 스크립트를 고쳐 쓴다. 원래 자리에 들어가면 그 자리,
안 들어가면 pck 끝에 덧붙이고 파일 목록의 위치만 고친다.
- 같은 자리에서 바뀌는 바이트의 원본은 게임 폴더 KR-AOS_한글패치_백업\\Defilade\\ 에 백업(backup.json·ranges.bin),
  덧붙인 길이도 backup.json(appended)에 적는다. 되돌리기 = 원본 바이트를 되쓰고 덧붙인 부분을 잘라 냄.
- 이전 판(v1.0) 위 설치: 그 판의 백업으로 먼저 되돌리고 pck 전체가 원본인지 확인한 뒤 이 판의 범위로 백업을 새로 만든다.
- 쓰기 전 pck 전체 SHA-256 이 지원 원본과 같아야 하고, 이 PC 에서 만든 바뀐 바이트가 빌드 때 계산한 값(manifest
  ranges)과 바이트 단위로 같아야 쓴다. 쓴 뒤 새 판독기로 다시 읽고, pck 전체 SHA-256 이 기대값과 같은지 확인한다.
- 되돌리기 = 백업 바이트를 되쓰고 pck 전체 SHA-256 이 원본과 같은지 확인.
- 한국어 표·글꼴은 <게임 폴더>\\KR-AOS_Korean\\ 에 둔다. 게임은 언어 「简体中文」 자리(패치 뒤 「한국어」)에서 이 파일을 읽는다.
  v1.5.13 부터 그 고름은 대리 DLL 이 우리 폴더의 _kraos_language.cfg 에 두고, 게임 설정(display.cfg)에는 en 만 남긴다
  (우리 것이 빠지면 중국어가 아니라 영어). 처음에는 한국어.
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import traceback
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

import kr_fonts
import steam_verify

APP_NAME = 'AOS Translation Launcher'
APP_ID = '5246700'
GAME_NAME = 'Defilade'
EXE_NAME = 'Defilade.exe'
PCK_NAME = 'Defilade.pck'
KR_DIR = 'KR-AOS_Korean'
BACKUP_DIR_NAME = 'KR-AOS_한글패치_백업'
BACKUP_SUB = 'Defilade'
# 지원 빌드(맨 앞 = 주 빌드, 최신). 새 빌드 대응 = 여기에 한 항목(+ 설치 자료 만들기). 옛 빌드는 Steam 이 더 내려 주지 않으면 뺀다.
# [공개하지 않음] 배포판에는 빌드마다 정품 확인에 쓰는 값이 더 있다.
BUILDS = {
    '27745943': {
        'game_version': 'v0.1.281',
        'exe_sha': 'a8132ab75b273c3244e51f0bb4e2fa7e61329d5da5cfd663b155e05902434b58',
        'exe_size': 259065065,
        'pck_sha': 'b85480cf0fa23218f2dc1b765e330a5538c32bb979fb69560e635bf32d5f8dd8',
        'pck_size': 7501791964,
        'sentry_sha': 'ffe77c03e570968b34f0302503927bad00912e9fe2ce52b46b8c65080199d7c8',
        'sentry_size': 1666560,
    },
    '27745522': {   # Steam 공개 빌드(v0.1.280, 지형 생성 손질). pck 만 바뀜(exe·dll 은 27743284 와 같음)
        'game_version': 'v0.1.280',
        'exe_sha': 'a8132ab75b273c3244e51f0bb4e2fa7e61329d5da5cfd663b155e05902434b58', 'exe_size': 259065065,
        'pck_sha': '8c557704ced2d4d321100b0f652bba095b46763b402ec673f3f4eade4027a56b', 'pck_size': 7501643356,
        # v1.5 업데이트 안전망: 이 빌드의 원래 Sentry 확장 DLL(이 파일을 kraos_sentry_orig.dll 로 보존하고 같은 이름에 대리 DLL)
        'sentry_sha': 'ffe77c03e570968b34f0302503927bad00912e9fe2ce52b46b8c65080199d7c8', 'sentry_size': 1666560,
    },
    '27743284': {   # Steam 공개 빌드(v0.1.280, 새 사막·속 빈 산·모래폭풍). pck 만 바뀜(exe·dll 은 27690032 와 같음)
        'game_version': 'v0.1.280',
        'exe_sha': 'a8132ab75b273c3244e51f0bb4e2fa7e61329d5da5cfd663b155e05902434b58', 'exe_size': 259065065,
        'pck_sha': '5ad3b264f9077361ae9e3bcd304193447862e46499abb92179a001e5c5627933', 'pck_size': 7501531788,
        # v1.5 업데이트 안전망: 이 빌드의 원래 Sentry 확장 DLL(이 파일을 kraos_sentry_orig.dll 로 보존하고 같은 이름에 대리 DLL)
        'sentry_sha': 'ffe77c03e570968b34f0302503927bad00912e9fe2ce52b46b8c65080199d7c8', 'sentry_size': 1666560,
    },
    '27690032': {   # Steam 공개 빌드(v0.1.277, 고침 모음 업데이트). pck 만 바뀜(exe·dll 은 27672840 과 같음)
        'game_version': 'v0.1.277',
        'exe_sha': 'a8132ab75b273c3244e51f0bb4e2fa7e61329d5da5cfd663b155e05902434b58', 'exe_size': 259065065,
        'pck_sha': 'd5813b81c66b940f94cbe11f29533b5de32571fc8631d91b0f472618492d4b23', 'pck_size': 6868075484,
        # v1.5 업데이트 안전망: 이 빌드의 원래 Sentry 확장 DLL(이 파일을 kraos_sentry_orig.dll 로 보존하고 같은 이름에 대리 DLL)
        'sentry_sha': 'ffe77c03e570968b34f0302503927bad00912e9fe2ce52b46b8c65080199d7c8', 'sentry_size': 1666560,
    },
}
SUPPORTED_BUILDS = tuple(BUILDS)
STEAM_BUILD = SUPPORTED_BUILDS[0]
GAME_VERSION = BUILDS[STEAM_BUILD]['game_version']


NOT_PUBLIC = '공개본에는 이 부분이 없어 설치할 수 없습니다. 배포한 런처를 써 주세요.'


# [공개하지 않음] 고칠 스크립트 목록과 정품 확인에 쓰는 값은 뺐다.


def builds_for_files(game, patched_sizes=None):
    """게임 폴더의 exe(크기·해시)와 pck(크기)가 맞는 지원 빌드 목록(주 빌드 먼저). 없으면 [].
    빌드끼리 exe 가 같을 수 있어(27426062~27538875 일곱 빌드는 exe 동일, pck 만 다름. 27568766 부터 exe 도 바뀜) exe 해시만으로는 가르지 않는다.
    patched_sizes = {빌드: 이 판을 설치한 뒤 pck 크기}(v1.1 부터 고친 스크립트를 끝에 덧붙여 크기가 늘어남)."""
    game = Path(game)
    try:
        exe_size = (game / EXE_NAME).stat().st_size
        pck_size = (game / PCK_NAME).stat().st_size
    except OSError:
        return []
    patched_sizes = patched_sizes or {}
    def _sizes(b):
        v = patched_sizes.get(b)
        return set(v) if isinstance(v, (list, tuple, set)) else {v}
    matches = [b for b, s in BUILDS.items() if s['exe_size'] == exe_size and (pck_size == s['pck_size'] or pck_size in _sizes(b))]
    if not matches:
        return []
    digest = file_sha256(game / EXE_NAME)
    return [b for b in matches if BUILDS[b]['exe_sha'] == digest]


def builds_text():
    return '·'.join(SUPPORTED_BUILDS)


def is_newer_build(build):
    """v1.5.6: 지원 목록의 모든 빌드보다 뒤의 정상 숫자 빌드(새 게임 업데이트)인가."""
    build = str(build or '')
    return build.isdigit() and not build.startswith('0') and all(int(build) > int(b) for b in SUPPORTED_BUILDS)
# 같은 빌드에서 이전 한글패치 판이 만든 결과 pck 의 바뀐 바이트 확인값 → 그 판. 판마다 누적.
# v1.1 부터는 빌드마다 설치 자료를 만들 때 계산해 manifest(builds.<빌드>.known_patched)에 넣는다(이 판의 범위로 읽은 값이라 판마다 다름).
KNOWN_PATCHED = {}
STEAM_BUSY_FLAGS = 2 | 1024
STAGE_PREFIX = '.aos-df-'
CHUNK = 8 * 1024 * 1024
# 안전망(대리 DLL)을 넣지 못한 설치: 언어를 대신 골라 줄 것이 없다
PICK_NOTE = '게임을 켜고 게임 옵션 → LANGUAGE 에서 「한국어」를 한 번 골라 주세요.'
PLAY_NOTE = '게임을 켜면 바로 한국어로 나옵니다(게임 옵션 → LANGUAGE 에서 영어로 바꿀 수 있습니다).'
STATE_TEXT = {'original': '원본 (설치 가능)', 'patched': '한글패치 적용됨',
              'other_patch': '이전 버전 한글패치', 'unknown': '지원하지 않는 버전(게임 업데이트?)', 'missing': '파일 없음'}

# ---- v1.5 업데이트 안전망(DLL). 게임 업데이트로 pck 가 새 원본이 되어 패치가 풀려도 번역 표 글·글꼴은 한국어로 남게 한다.
# 원래 Sentry 확장 DLL 을 같은 폴더에서 kraos_sentry_orig.dll 로 이름만 바꿔 보존하고, 원래 이름에 대리 DLL(짐 안, godot-cpp)을 둔다.
# 대리 DLL 은 원래 DLL 을 그대로 불러 이어 주고(내보내기 48개 전달), 게임 폴더 KR-AOS_Korean\_kraos_overlay.pck(한국어 표를
# res://Assets/lang/zh_CN.json 자리에 덧씌움)와 ko.ttf 를 불러온다. 덧씌움이 없거나 엔진이 거절하면 아무것도 하지 않는다.
SENTRY_DLL = 'libsentry.windows.release.x86_64.dll'
SENTRY_KEEP = 'kraos_sentry_orig.dll'
OVERLAY_NAME = '_kraos_overlay.pck'
# v1.5.6: 대리 DLL 이 게임을 켤 때 원본 번역 표를 확인한 결과(적용/건너뜀)를 남기는 작은 기록(KR-AOS_Korean 안, 런처가 읽어 보여 줌)
STATUS_NAME = '_kraos_status.json'
# v1.5.13: 게임 표에 새 줄이 생기면 대리 DLL 이 「있는 줄은 한국어, 새 줄은 영어」로 합쳐 만드는 덧씌움(다음 게임 업데이트 때 스스로 다시 만듦)
MERGED_NAME = '_kraos_merged.pck'
# v1.5.13: 게임 옵션에서 고른 언어를 대리 DLL 이 여기에 둔다(게임 설정에는 en 만 남음). 되돌리기 때 지우고, 판올림 때는 남긴다.
LANGUAGE_NAME = '_kraos_language.cfg'
# v1.5.15: 게임 설정 「한글 글꼴」 칸에서 고른 값. 언어와 같이 되돌리기 때 지우고, 판올림 때는 남긴다.
FONT_NAME = kr_fonts.FONT_CFG
OTHER_KR_DIR = 'KR_Korean'      # 우리 수동판을 바탕으로 한 다른 한글패치의 폴더 이름(보기만 하고 건드리지 않음)
RUN_REASON = {
    'original_new_form': '게임 번역 표의 방식이 바뀌어 건너뜀', 'korean_empty': '한국어 표(ko.json)가 비어 있어 건너뜀',
    'all_keys_present': '번역 표 확인됨', 'keys_missing': '게임 번역 표에 새 줄이 생겨 건너뜀',
    'original_unreadable': '게임 번역 표를 읽지 못해 건너뜀', 'original_bad_json': '게임 번역 표 형식이 달라 건너뜀',
    'original_empty': '게임 번역 표가 비어 있어 건너뜀', 'korean_unreadable': '한국어 표(ko.json)를 읽지 못해 건너뜀',
    'korean_bad_json': '한국어 표(ko.json)가 깨져 건너뜀', 'font_failed': '한글 글꼴을 불러오지 못해 건너뜀',
    'cache_foreign': '사용자 폴더의 kr_aos_korean 에 이 한글패치가 만들지 않은 파일이 있어 건너뜀',
    'mount_failed': '게임이 한국어 덧씌움을 받지 않아 건너뜀', 'no_memory': '메모리가 모자라 건너뜀',
    'original_too_large': '게임 번역 표가 지나치게 커 건너뜀', 'korean_too_large': '한국어 표(ko.json)가 지나치게 커 건너뜀',
    'original_bad_text': '게임 번역 표의 글자가 깨져 건너뜀', 'korean_bad_text': '한국어 표(ko.json)의 글자가 깨져 건너뜀',
    'overlay_missing': '한국어 덧씌움 파일이 없어 건너뜀', 'internal_error': '안전망에서 오류가 나 건너뜀',
}
# v1.5.16: 모드가 게임 스크립트를 바꾸다 일부만 된 경우. 정상으로 보이지 않게 한다
RUN_ALERT = {
    'scripts_partial': '직전 실행: 화면 스크립트 {n}개를 한국어로 바꾸지 못해 일부만 한국어입니다. 게임을 껐다 다시 켜 주세요. 계속되면 다른 모드를 끄고 확인해 주세요',
    'battle_partial': '직전 실행: 전투 보고서용 스크립트를 바꾸지 못해 보고서가 안 나오거나 영어일 수 있습니다. 게임을 껐다 다시 켜 주세요. 계속되면 다른 모드를 끄고 확인해 주세요',
}
# 번역 표는 얹었지만 화면 스크립트를 하나도 바꾸지 못한 까닭(기록의 scripts). 여기 없는 값은 마지막 줄로 알린다
SCRIPTS_ALERT = {
    'cache_foreign': '직전 실행: 사용자 폴더의 kr_aos_korean 에 이 한글패치가 만들지 않은 파일이 있어 일부만 한국어입니다. 그 폴더를 다른 곳으로 옮긴 뒤 게임을 다시 켜 주세요',
    'late': '직전 실행: 전투 중에 켜서 일부만 한국어입니다. 게임을 다시 켜 주세요',
    '': '직전 실행: 화면 스크립트를 한국어로 바꾸지 못해 일부만 한국어입니다. 게임을 껐다 다시 켜 주세요. 계속되면 한글패치를 다시 설치해 주세요',
}
SCRIPTS_NEW = ('unknown_script', 'build_differs')      # 새 게임 버전: 고장이 아니라 새 판을 기다리는 상태
NET_TEXT = {
    'on': '업데이트 안전망 켜짐',
    'partial': '안전망 DLL 있음 · 한국어 덧씌움 없음(다시 설치하면 켜짐)',
    'old': '이전 판 안전망 · 설치하면 이 판으로 바꿈',
    'none': '원래 파일 · 설치할 때 업데이트 안전망을 넣습니다',
    'steam_restored': 'Steam이 원래 파일로 되돌림 · 안전망 꺼짐(다시 설치하면 켜짐)',
    'broken': '원래 파일 보존본 없음 · Steam 무결성 검사 필요',
    'unknown': '모르는 Sentry DLL(게임 업데이트?) · 안전망 건너뜀',
    'missing': 'Sentry DLL 없음 · 안전망 건너뜀',
    'other_kr': '다른 한글패치가 설치돼 있습니다. 그 패치를 지우거나 Steam에서 게임 파일 무결성 검사를 한 뒤 다시 설치해 주세요.',
    'exe': '게임 실행 파일이 이 판과 달라 안전망 건너뜀',
    'se': 'DefiladeSE가 쓰는 DLL · 안전망만 건너뜀(한글패치는 그대로 쓸 수 있음)',
    'se_on': 'DefiladeSE와 함께 쓰는 중 · 게임이 업데이트돼도 한국어 유지',
    'se_off': 'DefiladeSE가 있습니다 · [패치 설치하기]를 한 번 누르면 함께 쓰도록 맞춥니다',
    'se_mixed': 'DefiladeSE 폴더는 있지만 지금 Sentry DLL이 DefiladeSE 것이 아닙니다(다른 모드?). 그 DLL은 그대로 두고 안전망만 건너뜁니다. DefiladeSE를 쓰신다면 DefiladeSE를 다시 깐 뒤 [패치 설치하기]를 눌러 주세요.',
    'mod_conflict': 'mods\\KR_AOS_Korean 에 이 런처가 넣지 않은 파일이 있어 건드리지 않았습니다({names}). 필요한 것이면 다른 곳으로 옮긴 뒤 [패치 설치하기]를 눌러 주세요. 한글패치는 그대로 쓸 수 있습니다.',
    'se_left': 'DefiladeSE 폴더는 없는데 그 DLL이 남아 있습니다. Steam에서 게임 파일 무결성을 검사한 뒤 다시 설치해 주세요.',
}
NET_TELL = ('other_kr', 'se_mixed', 'mod_conflict')      # 사용자가 할 일이 있어 까닭을 화면에 그대로 보여 주는 상태
SE_CHAIN = 'libsentry_orig.dll'      # DefiladeSE 를 손으로 깔 때 원래 DLL 에 붙이라고 안내하는 이름


# v1.5.16: DefiladeSE 가 있으면 안전망 DLL 대신(또는 함께) 넣는 우리 모드. 번역 표·글꼴·고른 언어는 KR-AOS_Korean 것을 같이 쓴다.
SE_CORE = 'mods/DefiladeSE/core/DefiladeSE.gd'
MOD_ID = 'KR_AOS_Korean'
MOD_DIR = 'mods/' + MOD_ID
MOD_FILES = ('main.gd', 'mod.json', 'scripts.json', 'remap.pck', 'battle.pck')
MOD_KEPT = 'mod.user.json'        # 되돌릴 때 유저가 고친 mod.json 을 이 이름으로 남긴다(DefiladeSE 가 깨진 모드로 보지 않게). 다시 설치하면 도로 쓴다
MOD_CACHE = 'kr_aos_korean'       # 모드가 사용자 폴더에 만들어 두는 스크립트 폴더


def user_dir():
    """게임의 사용자 폴더(%APPDATA%\\Godot\\app_userdata\\Defilade). 모르면 None."""
    root = os.environ.get('APPDATA')
    return Path(root) / 'Godot' / 'app_userdata' / 'Defilade' if root else None


def se_present(game):
    """DefiladeSE(다른 제작자의 모드 불러오기)의 본체가 있는가. 그 DLL 이 부르는 두 자리(게임 폴더, 사용자 폴더)만 본다.
    본체 없이 다른 파일만 남은 폴더는 깔린 것으로 보지 않는다. 이 런처는 SE 의 파일을 바꾸지 않는다."""
    for root in (Path(game), user_dir()):
        try:
            if root is not None and (root / SE_CORE).stat().st_size > 0:
                return True
        except OSError:
            continue
    return False


def is_se_dll(path):
    """이 DLL 이 DefiladeSE 의 것인가: SE 본체의 경로를 품고 있거나 SE 의 표시 함수를 내보낸다."""
    try:
        if not 0 < Path(path).stat().st_size < 16 << 20:
            return False
        data = Path(path).read_bytes()
    except OSError:
        return False
    return b'defiladese_is_bootstrap' in data or SE_CORE.replace('/', '\\').encode('utf-16le') in data


def sentry_origs():
    """지원 빌드들의 원래 Sentry DLL 확인값."""
    return {s['sentry_sha'] for s in BUILDS.values() if s.get('sentry_sha')}


def _sha_or_empty(path):
    try:
        return file_sha256(path) if Path(path).is_file() else ''
    except OSError:
        return '?'


class PatchError(Exception):
    pass


def resource_path(name):
    return Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parent)) / name


def release_info():
    try:
        return json.loads(resource_path('release.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {'version': 'v1.0', 'label': '정식', 'release_date': '2026-12-17', 'payload_version': 'v1.0'}


def file_sha256(path, progress=None):
    h = hashlib.sha256()
    path = Path(path)
    total = path.stat().st_size or 1
    done = 0
    last = -1
    with path.open('rb') as f:
        for block in iter(lambda: f.read(CHUNK), b''):
            h.update(block)
            done += len(block)
            if progress:
                step = done * 10 // total
                if step != last:
                    last = step
                    progress(done / total)
    return h.hexdigest()


# [공개하지 않음] 보호된 게임 자료를 다루는 부분을 불러오던 자리.


# ---- v1.5.11 준비 확인: 설치에 쓰는 파일과 모듈이 온전한지 창이 뜬 뒤 따로 본다(창 띄우기는 이 확인과 상관없이 된다).
# [공개하지 않음] 배포판에는 설치 엔진이 쓰는 파일 이름이 여기 있다.
ENGINE_FILES = ()
BLOCKED_CODES = {5, 1260, 4551}      # 권한 거부 / 그룹 정책(AppLocker 등) / 응용 프로그램 제어(스마트 앱 컨트롤 등)
SCANNER_CODES = {225, 226}           # 백신이 위험하다고 보고 막음 / 지움
_AGAIN = '런처를 닫고 다시 실행해 주세요.'
_REPORT = '계속 같으면 홈페이지(kr-aos.win)의 안내를 확인해 주세요.'


def _engine_file(name):
    """엔진 모듈 파일의 자리(exe 에서는 임시 폴더, 소스로 돌릴 때는 설치된 모듈 폴더). 모르면 None."""
    if getattr(sys, 'frozen', False):
        return resource_path(name)
    import importlib.util
    top, rest = name.split('/', 1)
    spec = importlib.util.find_spec(top)
    return Path(spec.submodule_search_locations[0]) / rest if spec and spec.submodule_search_locations else None


def _load_code(path):
    """파일을 Windows 가 불러오게 해 보고 거절당한 오류 번호를 돌려준다(되면 0)."""
    import ctypes
    try:
        ctypes.WinDLL(str(path))
        return 0
    except OSError as e:
        # exe 안에서는 PyInstaller 가 오류를 새로 감싸 번호가 안쪽(__cause__)에만 있다
        return e.winerror or getattr(e.__cause__, 'winerror', None) or -1


def mask_paths(text):
    """붙여 넣을 글에 사용자 이름이 든 경로가 남지 않게 줄인다."""
    text = str(text)
    pairs = [(getattr(sys, '_MEIPASS', ''), '<런처 임시 폴더>'), (tempfile.gettempdir(), '%TEMP%'), (str(Path.home()), '%USERPROFILE%')]
    for real, short in pairs:
        for form in {real, real.replace('\\', '\\\\'), real.replace('\\', '/')} - {''}:
            text = re.sub(re.escape(form), lambda m: short, text, flags=re.I)
    return re.sub(r'(?i)([a-z]:[\\/]+users[\\/]+)[^\\/\'"<>|:]+', lambda m: m[1] + '***', text)


def say(exc):
    """오류를 화면에 낼 한국어 글로. 우리가 쓴 글(PatchError·GenuineError)은 그대로, 나머지는 Python 오류 글을 내지 않고 뜻만 알린다."""
    if isinstance(exc, (PatchError, steam_verify.GenuineError)):
        return str(exc)
    if isinstance(exc, OSError):
        code = getattr(exc, 'winerror', None) or exc.errno or 0
        why = {2: '필요한 파일이 없습니다', 3: '필요한 폴더가 없습니다', 5: '파일을 쓸 권한이 없거나 다른 프로그램이 막고 있습니다',
               13: '파일을 쓸 권한이 없거나 다른 프로그램이 막고 있습니다', 32: '다른 프로그램이 파일을 쓰고 있습니다', 33: '다른 프로그램이 파일을 쓰고 있습니다',
               28: '디스크 공간이 모자랍니다', 112: '디스크 공간이 모자랍니다'}.get(code)
        if code in BLOCKED_CODES and not why:
            why = 'Windows 보안 정책이 파일을 막았습니다'
        elif code in SCANNER_CODES:
            why = '백신이 파일을 막았습니다'
        return f'{why or "파일을 다루다 오류가 났습니다"}(Windows 오류 {code}).'
    return '예상하지 못한 오류가 났습니다. 자세한 내용은 기록 파일에 있습니다.'


def _failure(kind, files=(), exc=None, code=0):
    files = [str(f).replace('/', '\\') for f in files]
    names = ', '.join(files[:2]) + (f' 외 {len(files) - 2}개' if len(files) > 2 else '')
    at = f': {names}' if names else ''
    num = f' (Windows 오류 {code})' if code and code > 0 else ''
    title, text = {
        'missing': ('런처 파일이 없습니다', f'런처 파일이 없습니다{at}. 백신이나 정리 프로그램이 파일을 지웠을 수 있습니다. {_AGAIN} {_REPORT}'),
        'blocked': ('Windows가 런처 파일을 막았습니다', f'Windows 보안 정책이 파일을 막았습니다{at}{num}. {_AGAIN} {_REPORT}'),
        'scanner': ('백신이 런처 파일을 막았습니다', f'백신이 파일을 막거나 지웠습니다{at}{num}. {_AGAIN} {_REPORT}'),
        'broken': ('런처 설치 자료가 깨졌습니다', f'런처 설치 자료가 깨졌습니다{at}. 홈페이지에서 런처를 다시 받아 주세요. {_REPORT}'),
        'load': ('런처 파일을 불러오지 못했습니다', f'런처 파일을 불러오지 못했습니다{at}{num}. {_AGAIN} {_REPORT}'),
        'other': ('준비 중 오류가 났습니다', f'준비 중 오류가 났습니다{at}. {_AGAIN} {_REPORT}'),
    }[kind]
    detail = mask_paths(f'{type(exc).__name__}: {exc}') if exc is not None else {'missing': '파일 없음', 'broken': '확인값 다름'}.get(kind, kind) + ': ' + ', '.join(files)
    trace = mask_paths(''.join(traceback.format_exception(type(exc), exc, exc.__traceback__))) if exc is not None else ''
    return {'ok': False, 'kind': kind, 'title': title, 'text': text, 'detail': detail, 'files': files, 'trace': trace}


def explain(exc, files=()):
    """오류를 이유별(없음/막힘/백신/깨짐/불러오기 실패)로 나눠 화면 문구와 기록용 글로 바꾼다."""
    if isinstance(exc, (ImportError, OSError)):
        if not files:
            absent, codes = [], {}
            for name in ENGINE_FILES:
                path = _engine_file(name)
                if path is None or not path.is_file():
                    absent.append(name)
                elif Path(name).stem.split('.')[0] in str(exc):
                    codes[name] = _load_code(path)
            if absent:
                return _failure('missing', absent, exc)
            refused = {n: c for n, c in codes.items() if c}
            if refused or codes:
                files = list(refused or codes)
                code = next(iter(refused.values()), 0)
                return _failure('blocked' if code in BLOCKED_CODES else 'scanner' if code in SCANNER_CODES else 'load', files, exc, code)
        code = getattr(exc, 'winerror', None) or 0
        if isinstance(exc, FileNotFoundError):
            return _failure('missing', files, exc)
        if code in BLOCKED_CODES or code in SCANNER_CODES:
            return _failure('blocked' if code in BLOCKED_CODES else 'scanner', files, exc, code)
        return _failure('load' if isinstance(exc, ImportError) or files else 'other', files, exc, code)
    return _failure('other', files, exc)


def launcher_gone():
    """켜져 있는 런처 exe 가 원래 자리에서 없어졌으면 _failure() 모양, 있으면 None. 정품 확인이 이 exe 를 다시 켜므로 설치 전에 본다."""
    if not steam_verify.launcher_gone():
        return None
    result = _failure('missing', [Path(sys.executable).name])
    return {**result, 'kind': 'moved', 'title': '런처 파일이 원래 자리에 없습니다', 'text': steam_verify.LAUNCHER_GONE}


def prepare():
    """설치에 필요한 것이 다 있는지: 짐 파일(있음·크기·SHA-256) → 짐 정보(Backend) → 설치 엔진. 게임 폴더는 보지 않는다.
    돌려줌: {'ok': True} 또는 _failure() 모양. 설치할 때의 확인은 이것과 별개로 그대로 다시 한다."""
    manifest = 'payload/manifest.json'
    absent = [n for n in ('release.json', manifest) if not resource_path(n).is_file()]
    if absent:
        return _failure('missing', absent)
    try:
        m = json.loads(resource_path(manifest).read_text(encoding='utf-8-sig'))
        net = m.get('net') or {}
        rows = [*m['files'], *(net[k] for k in ('dll', 'overlay') if k in net), *(m.get('mod') or [])]
        items = [(i['src'], _safe(resource_path('payload'), i['src']), i['size'], i['sha256']) for i in rows]
    except OSError as e:
        return explain(e, [manifest])
    except Exception as e:   # noqa: BLE001  JSON 이 아니거나 모양이 다름
        return _failure('broken', [manifest], e)
    absent, broken = [], []
    for source, path, size, digest in items:
        name = 'payload/' + source
        try:
            if not path.is_file():
                absent.append(name)
            elif path.stat().st_size != size or file_sha256(path) != digest:
                broken.append(name)
        except OSError as e:
            return explain(e, [name])
    if absent or broken:
        return _failure('missing' if absent else 'broken', absent or broken)
    try:
        backend = _backend()
    except Exception as e:   # noqa: BLE001  짐과 런처의 판·확인값이 다름
        return _failure('broken', [manifest], e)
    absent = [n for n in ENGINE_FILES if not (_engine_file(n) or Path('?')).is_file()]
    if absent:
        return _failure('missing', absent)
    try:
        backend.check_engine()
    except Exception as e:   # noqa: BLE001
        return explain(e)
    return {'ok': True}


def compute(game, build=None):
    """[공개하지 않음] 사용자 pck 의 스크립트를 고쳐 바뀔 바이트 목록을 만드는 부분(쓰지는 않음).
    배포판이 돌려주는 것: spans [(offset, old, new)], notes, replacements. 덧붙일 부분은 old 가 b'' 이고 offset 이 원래 크기 이상이다."""
    raise PatchError(NOT_PUBLIC)


def spans_record(spans):
    """같은 자리에서 바뀌는 범위만(덧붙이는 부분 제외)."""
    return [{'offset': o, 'length': len(old), 'sha256_old': hashlib.sha256(old).hexdigest(),
             'sha256_new': hashlib.sha256(new).hexdigest()} for o, old, new in spans if old]


def append_bytes(spans, size):
    """덧붙이는 부분을 하나로 이어 돌려준다(원래 크기 size 바로 뒤부터 빈틈 없이 이어져야 함)."""
    tail = sorted((o, new) for o, old, new in spans if not old)
    data, at = bytearray(), size
    for o, new in tail:
        if o != at:
            raise PatchError('덧붙일 부분이 이어지지 않습니다.')
        data += new
        at += len(new)
    return bytes(data)


def append_record(spans, size):
    data = append_bytes(spans, size)
    return {'length': len(data), 'sha256': hashlib.sha256(data).hexdigest()} if data else {'length': 0, 'sha256': ''}


def _safe(root, relative):
    root = Path(root).resolve()
    part = Path(relative)
    if part.is_absolute() or '..' in part.parts or ':' in str(part) or not part.parts:
        raise PatchError('설치 자료의 경로가 허용 범위를 벗어났습니다.')
    result = (root / part).resolve()
    if root not in result.parents or str(result).casefold() != str(root / part).casefold():      # 뒤쪽 = 안의 다른 폴더로 이어진 링크
        raise PatchError('설치 자료의 경로가 허용 범위를 벗어났습니다.')
    return result


def _atomic_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = _spare(path)
    written = temp.open('x', encoding='utf-8')      # try 밖: 같은 이름이 이미 있으면 여기서 멈추고, 있던 파일은 지우지 않는다
    try:
        with written:
            written.write(json.dumps(data, ensure_ascii=False, indent=2) + '\n')
            written.flush()
            os.fsync(written.fileno())
        os.replace(temp, path)
    except OSError:
        _drop(temp)
        raise


def _spare(path, head=STAGE_PREFIX):
    """path 옆의 임시 이름. 그때그때 달라 이미 있는 파일과 겹치지 않는다(쓸 때도 새 파일로만 연다)."""
    return path.with_name(f'{head}{os.getpid()}-{os.urandom(6).hex()}-{path.name}')


def _copy_new(src, temp):
    """새 파일로만 복사한다: 그 이름의 파일이나 링크가 이미 있으면 덮지 않고 멈춘다."""
    with open(temp, 'xb'):
        pass
    try:
        shutil.copyfile(src, temp)
    except OSError:
        _drop(temp)
        raise


def _drop(path):
    """임시 파일 치우기. 백신 등이 쥐고 있어 못 지워도 뒤따르는 되돌리기를 막지 않는다."""
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


class _Undo:
    """v1.5.13: 작업 전 파일들의 사본(백업 폴더 안 임시 폴더). back() 은 이 작업이 쓴 내용이거나 없어진 파일만 되돌리고,
    그 사이 다른 곳(Steam 업데이트)이 바꾼 파일은 덮지 않는다."""
    TEMP = STAGE_PREFIX + 'undo_'      # 설치 때 쓰는 임시 이름과 다르게: 그 파일을 백신이 쥐고 있어도 되돌릴 수 있다

    def __init__(self, folder, ours):
        """ours: {경로: 이 작업이 그 자리에 쓰는 내용의 해시들}"""
        self.folder = _spare(Path(folder))
        self.ours = {Path(p): set(v) for p, v in ours.items()}
        self.items = []
        for n, path in enumerate(ours):
            sha = _sha_or_empty(path)
            copy = self.folder / str(n)
            if sha:
                try:
                    self.folder.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(path, copy)
                    same = sha != '?' and file_sha256(copy) == sha
                except OSError:
                    same = False
                if not same:
                    self.close()
                    raise PatchError(f'작업 전 상태를 보관하지 못했습니다({Path(path).name}).')
            self.items.append((Path(path), sha, copy))

    def back(self, keep=None):
        """돌려줌: (못 되돌린 파일 이름들, 다른 곳이 바꿔 그대로 둔 파일 이름들). keep(경로) 가 참이면 새로 생긴 그 파일을 지우지 않는다."""
        failed, foreign = [], []
        for path, sha, copy in self.items:
            now = _sha_or_empty(path)
            if now == sha:
                continue
            temp = _spare(path, self.TEMP)
            try:
                if now and now not in self.ours[path]:
                    foreign.append(path.name)
                elif sha:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    _copy_new(copy, temp)
                    shutil.copystat(copy, temp)
                    os.replace(temp, path)
                    if file_sha256(path) != sha:
                        raise OSError(path.name)
                elif keep and keep(path):
                    failed.append(path.name)
                else:
                    path.unlink()
            except OSError:
                _drop(temp)
                failed.append(path.name)
        if not failed:      # 못 되돌린 것이 있으면 사본을 남긴다
            self.close()
        return failed, foreign

    def close(self):
        shutil.rmtree(self.folder, ignore_errors=True)


def _undone_text(failed, foreign):
    """되돌린 결과를 화면 문구로."""
    if failed:
        return '원래대로 되돌리지 못한 파일이 있습니다(' + ', '.join(failed) + '). Steam에서 게임 파일 무결성을 검사해 주세요'
    if foreign:
        return '그 사이 바뀐 파일(' + ', '.join(foreign) + ')은 덮지 않고, 나머지는 원래대로 두었습니다'
    return '원래대로 두었습니다'


_fallback_lock = threading.Lock()


@contextmanager
def _operation_lock(game):
    if sys.platform != 'win32':
        if not _fallback_lock.acquire(blocking=False):
            raise PatchError('다른 런처에서 작업 중입니다.')
        try:
            yield
        finally:
            _fallback_lock.release()
        return
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.CreateMutexW.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.ReleaseMutex.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    key = hashlib.sha256(str(Path(game).resolve()).casefold().encode('utf-8')).hexdigest()
    handle = kernel.CreateMutexW(None, False, 'Local\\AOSDefilade_' + key)
    if not handle:
        raise PatchError('설치 작업 잠금을 만들지 못했습니다.')
    acquired = kernel.WaitForSingleObject(handle, 0) in (0, 0x80)
    try:
        if not acquired:
            raise PatchError('다른 런처에서 작업 중입니다.')
        yield
    finally:
        if acquired:
            kernel.ReleaseMutex(handle)
        kernel.CloseHandle(handle)


def _steam_roots():
    roots = []
    if sys.platform == 'win32':
        import winreg
        for hive, key, value in [(winreg.HKEY_CURRENT_USER, r'Software\Valve\Steam', 'SteamPath'),
                                 (winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\WOW6432Node\Valve\Steam', 'InstallPath')]:
            try:
                with winreg.OpenKey(hive, key) as handle:
                    roots.append(Path(winreg.QueryValueEx(handle, value)[0]))
            except OSError:
                pass
    roots.append(Path(os.environ.get('PROGRAMFILES(X86)', r'C:\Program Files (x86)')) / 'Steam')
    return list(dict.fromkeys(roots))


def steam_manifests(log=None):
    found, seen = [], set()
    for root in _steam_roots():
        if log:
            log(f'Steam 루트: {root}')
        libraries = [root]
        try:
            text = (root / 'steamapps/libraryfolders.vdf').read_text(encoding='utf-8', errors='replace')
            libraries += [Path(p.replace('\\\\', '\\')) for p in re.findall(r'"path"\s*"([^"]+)"', text)]
        except OSError as exc:
            if log:
                log(f'Steam 라이브러리 목록 읽기 실패: {root} ({exc.strerror})')
        for library in libraries:
            key = str(library.resolve()).casefold()
            if key in seen:
                continue
            seen.add(key)
            manifest = library / f'steamapps/appmanifest_{APP_ID}.acf'
            try:
                text = manifest.read_text(encoding='utf-8', errors='replace')
            except FileNotFoundError:
                if log:
                    log(f'Steam 라이브러리: {library} · {manifest.name} 없음')
                continue
            except OSError as exc:
                if log:
                    log(f'Steam 라이브러리: {library} · {manifest.name} 읽기 실패 ({exc.strerror})')
                continue
            if log:
                log(f'Steam 라이브러리: {library} · {manifest.name} 있음')

            def field(name):
                match = re.search(r'"' + re.escape(name) + r'"\s*"([^"]*)"', text)
                return match.group(1) if match else ''
            folder = field('installdir')
            if not folder or Path(folder).name != folder or folder in ('.', '..'):
                if log:
                    log(f'Steam 설치 기록의 폴더 이름이 잘못되었습니다: {manifest}')
                continue
            game = library / 'steamapps/common' / folder
            found.append({'app_id': field('appid'), 'build_id': field('buildid'), 'target_build': field('TargetBuildID'),
                          'owner': field('LastOwner'), 'flags': field('StateFlags'), 'path': game,
                          'exists': game.is_dir(), 'steam_root': root})
    return found


# [공개하지 않음] 새 게임 파일이 Steam 이 내려 준 그대로인지 보는 부분.


def steam_check(game, manifests=None):
    game = Path(game).resolve()
    records = steam_manifests() if manifests is None else manifests
    record = next((m for m in records if m['app_id'] == APP_ID and Path(m['path']).resolve() == game and m['exists']), None)
    if record is None:
        return {'ok': False, 'reason': 'Defilade의 Steam 설치 기록을 찾지 못했습니다.'}
    try:
        flags = int(record['flags'] or 0)
    except (TypeError, ValueError):
        flags = 0
    if flags & STEAM_BUSY_FLAGS:
        target = record.get('target_build') or ''
        more = f' (Steam이 받으려는 빌드 {target})' if target and target != record.get('build_id') else ''
        return {'ok': False, 'reason': f'Steam에서 Defilade 업데이트가 진행 중이거나 대기 중입니다{more}. 업데이트가 끝난 뒤 다시 확인해 주세요.',
                'build_id': record.get('build_id', '')}
    if not flags & 4:
        return {'ok': False, 'reason': 'Steam에서 Defilade 설치가 아직 끝나지 않았습니다. 설치가 끝난 뒤 다시 확인해 주세요.',
                'build_id': record.get('build_id', '')}
    result = {'ok': True, 'reason': '', 'app_id': APP_ID, 'build_id': record['build_id']}
    # [공개하지 않음] 배포판은 여기에서 이 PC 의 Steam 기록과 견줘, 다르면 알림(note)만 붙인다.
    return result


def is_game_dir(game):
    game = Path(game)
    return (game / EXE_NAME).is_file() and (game / PCK_NAME).is_file()


def game_running():
    if sys.platform != 'win32':
        return False
    result = subprocess.run(['tasklist', '/FI', f'IMAGENAME eq {EXE_NAME}', '/FO', 'CSV', '/NH'],
                            capture_output=True, text=True, encoding='utf-8', errors='replace', creationflags=0x08000000)
    if result.returncode:
        raise PatchError('게임 실행 상태를 확인하지 못했습니다.')
    return any(row and row[0].casefold() == EXE_NAME.casefold() for row in csv.reader(result.stdout.splitlines()))


def build_message(build, net=''):
    """net = 안전망 상태(inspect 의 net). 'on' 이면 게임 업데이트 뒤에도 번역 표 글은 한국어로 남는다고 알린다."""
    if build and build.isdigit() and all(int(build) < int(b) for b in SUPPORTED_BUILDS):
        return (f'게임이 이 패치보다 옛 빌드입니다(지금 Steam 빌드 {build}, 이 패치는 {builds_text()}용). '
                'Steam에서 게임을 최신으로 업데이트해 주세요.')
    if net == 'on':
        return (f'게임이 업데이트되어 일부만 한국어입니다(지금 Steam 빌드 {build}, 이 패치는 {builds_text()}용). '
                '업데이트 안전망 덕분에 메뉴·유닛 이름 등 번역 표 글은 한국어로 나옵니다. 이 빌드용 새 판을 기다려 주세요.')
    if net == 'exe':
        return (f'게임이 업데이트되었습니다(지금 Steam 빌드 {build}, 이 패치는 {builds_text()}용). '
                '게임 실행 파일이 바뀌어 업데이트 안전망이 동작하지 않을 수 있습니다(게임은 정상). 이 빌드용 새 판을 기다려 주세요.')
    return (f'게임이 업데이트되었습니다(지금 Steam 빌드 {build}, 이 패치는 {builds_text()}용). '
            '이 빌드용 한글패치 업데이트를 기다려 주세요. 그동안 게임은 영어로 나옵니다. 중국어로 나오면 게임 옵션 → LANGUAGE 에서 ENGLISH 를 고르세요.')


def _preflight(game):
    """돌려줌: Steam 확인 결과(build_id 는 지원 빌드 중 하나)."""
    if game_running():
        raise PatchError('Defilade가 실행 중입니다. 게임을 완전히 종료해 주세요.')
    check = steam_check(game)
    if not check['ok']:
        raise PatchError(check['reason'])
    if check.get('build_id') not in BUILDS:
        raise PatchError(build_message(check.get('build_id', '')))
    return check


def _read_ranges(path, ranges):
    out = []
    with Path(path).open('rb') as f:
        for item in ranges:
            f.seek(item['offset'])
            out.append(f.read(item['length']))
    return out


class Backend:
    def __init__(self, manifest_path, payload_root):
        self.payload_root = Path(payload_root)
        self.manifest_path = Path(manifest_path)
        if not self.manifest_path.is_file():
            raise PatchError('설치 자료(payload)가 없습니다.')
        self.manifest = m = json.loads(self.manifest_path.read_text(encoding='utf-8-sig'))
        if (m.get('game'), m.get('steam_appid'), m.get('exe'), m.get('game_version'), m.get('steam_build')) != (GAME_NAME, int(APP_ID), EXE_NAME, GAME_VERSION, STEAM_BUILD):
            raise PatchError('설치 자료의 게임·버전 정보가 다릅니다.')
        release = release_info()
        self.version = release.get('version') or ''
        if m.get('patch_version') != release.get('payload_version', self.version):
            raise PatchError('설치 자료와 런처의 패치 버전이 다릅니다.')
        builds = m.get('builds') or {}
        if list(builds) != list(SUPPORTED_BUILDS):
            raise PatchError('설치 자료의 지원 빌드 목록이 런처와 다릅니다.')
        self.specs = {}
        for build, b in builds.items():
            want = BUILDS[build]
            if (b.get('game_version'), b.get('exe_sha256'), b.get('exe_size'), b.get('pck_sha256'), b.get('pck_size')) != \
                    (want['game_version'], want['exe_sha'], want['exe_size'], want['pck_sha'], want['pck_size']):
                raise PatchError(f'게임 원본 확인값이 런처와 다릅니다(빌드 {build}).')
            if not re.fullmatch('[0-9a-f]{64}', b.get('patched_pck_sha256', '')):
                raise PatchError(f'결과 pck 확인값이 없습니다(빌드 {build}).')
            ranges = b.get('ranges') or []
            if not ranges or any(not isinstance(r.get('offset'), int) or not isinstance(r.get('length'), int) or r['length'] <= 0
                                 or r['offset'] + r['length'] > want['pck_size'] for r in ranges):
                raise PatchError(f'바뀔 범위 정보가 올바르지 않습니다(빌드 {build}).')
            append = b.get('append') or {'length': 0, 'sha256': ''}
            if not isinstance(append.get('length'), int) or append['length'] < 0 or \
                    (append['length'] and not re.fullmatch('[0-9a-f]{64}', append.get('sha256', ''))):
                raise PatchError(f'덧붙일 부분 정보가 올바르지 않습니다(빌드 {build}).')
            if b.get('patched_pck_size', want['pck_size'] + append['length']) != want['pck_size'] + append['length']:
                raise PatchError(f'결과 pck 크기 정보가 올바르지 않습니다(빌드 {build}).')
            self.specs[build] = {'build': build, 'game_version': want['game_version'], 'exe_sha': want['exe_sha'],
                                 'exe_size': want['exe_size'], 'pck_sha': want['pck_sha'], 'pck_size': want['pck_size'],
                                 'patched': b['patched_pck_sha256'], 'ranges': ranges, 'resources': b['resources'],
                                 'append': append, 'patched_size': want['pck_size'] + append['length'],
                                 'known': {**KNOWN_PATCHED, **{k: v for k, v in (b.get('known_patched') or {}).items()
                                                              if re.fullmatch('[0-9a-f]{64}', k) and isinstance(v, str)}},
                                 # v1.2: 이전 판이 pck 끝에 덧붙였으면 그 판 결과 크기(없으면 원본 크기)
                                 'known_sizes': {k: v for k, v in (b.get('known_sizes') or {}).items()
                                                 if re.fullmatch('[0-9a-f]{64}', k) and isinstance(v, int) and v >= want['pck_size']}}
        self.adds = m.get('files') or []
        expected = {f'{KR_DIR}/ko.json', f'{KR_DIR}/ko.ttf', f'{KR_DIR}/KR-AOS_NotoSansKR_OFL.txt'}
        faces = {f'{KR_DIR}/{name}' for name in kr_fonts.FILES}      # v1.5.15 부터(v1.5.14 까지의 짐에는 없음)
        if {f.get('path') for f in self.adds} not in (expected, expected | faces) or len(self.adds) not in (3, 3 + len(faces)):
            raise PatchError('추가 파일 목록이 올바르지 않습니다.')
        for item in self.adds:
            if not isinstance(item.get('size'), int) or item['size'] <= 0 or not re.fullmatch('[0-9a-f]{64}', item.get('sha256', '')):
                raise PatchError('추가 파일 확인값이 올바르지 않습니다.')
        # v1.5 업데이트 안전망(없으면 v1.4 까지의 짐: 시험의 이전 판 흉내가 그대로 쓴다)
        self.net = m.get('net')
        if self.net is not None:
            n = self.net
            items = (n.get('dll') or {}, n.get('overlay') or {})
            if any(not isinstance(i.get('size'), int) or i['size'] <= 0 or not re.fullmatch('[0-9a-f]{64}', i.get('sha256', ''))
                   or not i.get('src') for i in items):
                raise PatchError('업데이트 안전망 파일 확인값이 올바르지 않습니다.')
            if n['dll'].get('path') != SENTRY_DLL or n['overlay'].get('path') != f'{KR_DIR}/{OVERLAY_NAME}':
                raise PatchError('업데이트 안전망 파일 위치가 올바르지 않습니다.')
            if n['dll']['sha256'] in sentry_origs():
                raise PatchError('업데이트 안전망 DLL 이 게임 원래 파일과 같습니다(짐 오류).')
            exes = n.get('exe_sha256') or []
            if not exes or any(not re.fullmatch('[0-9a-f]{64}', e) for e in exes):
                raise PatchError('업데이트 안전망의 실행 파일 확인값이 없습니다.')
            for build in self.specs:
                if BUILDS[build].get('sentry_sha') != (n.get('sentry_sha256') or {}).get(build):
                    raise PatchError(f'원래 Sentry DLL 확인값이 런처와 다릅니다(빌드 {build}).')
        self.mod = m.get('mod') or []      # v1.5.16 부터(이전 판의 짐에는 없음)
        if self.mod and ([i.get('path') for i in self.mod] != [f'{MOD_DIR}/{n}' for n in MOD_FILES] or any(
                not i.get('src') or not isinstance(i.get('size'), int) or i['size'] <= 0
                or not re.fullmatch('[0-9a-f]{64}', i.get('sha256', '')) for i in self.mod)):
            raise PatchError('DefiladeSE 용 모드 파일 확인값이 올바르지 않습니다.')
        # v1.5.16: 이전 판들이 같은 자리에 넣은 파일의 확인값(우리 것인지 가리는 데만 씀)
        self.known_files = {k: {x for x in v if re.fullmatch('[0-9a-f]{64}', str(x))} for k, v in (m.get('known_files') or {}).items()}
        self.manifest_hash = file_sha256(self.manifest_path)
        self._exe_seen = {}

    def check_engine(self):
        """[공개하지 않음] 배포판은 설치 엔진을 불러와 짐의 고칠 스크립트 목록이 규칙과 같은지 본다.
        설치·다시 설치·안전망 설치가 맨 먼저 부르므로 공개본은 여기에서 멈춘다(게임 폴더는 바꾸지 않음)."""
        raise PatchError(NOT_PUBLIC)

    # ---------------------------------------------------------------- 위치
    def _backup_root(self, game):
        return _safe(game, BACKUP_DIR_NAME + '/' + BACKUP_SUB)

    def _receipt(self, game):
        try:
            return json.loads((self._backup_root(game) / 'receipt.json').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return None

    # ---------------------------------------------------------------- 백업(바뀐 바이트의 원본)
    def _backup(self, game, spec=None):
        """검증된 백업이면 (record, chunks), 아니면 None. 백업은 어느 지원 빌드의 원본이든 되고(record 의 steam_build·해시),
        spec 을 주면 그 빌드의 원본이어야 한다."""
        root = self._backup_root(game)
        try:
            record = json.loads((root / 'backup.json').read_text(encoding='utf-8'))
            data = (root / 'ranges.bin').read_bytes()
        except (OSError, ValueError):
            return None
        if not isinstance(record, dict):
            return None
        owner = next((b for b, s in BUILDS.items() if record.get('sha256_before') == s['pck_sha'] and record.get('size_before') == s['pck_size']), '')
        if not owner or (spec is not None and owner != spec['build']):
            return None
        ranges = record.get('ranges')
        if not isinstance(ranges, list) or not ranges:
            return None
        if any(not isinstance(r, dict) or type(r.get('length')) is not int or r['length'] <= 0 for r in ranges):
            return None
        if sum(r['length'] for r in ranges) != len(data):
            return None
        chunks, cursor = [], 0
        for r in ranges:
            piece = data[cursor:cursor + r['length']]
            cursor += r['length']
            if hashlib.sha256(piece).hexdigest() != r.get('sha256_old'):
                return None
            chunks.append(piece)
        return record, chunks

    def check_backup(self, game):
        return self._backup(game) is not None

    # ---------------------------------------------------------------- 상태
    def _files_builds(self, game):
        """exe·pck 크기가 맞는 지원 빌드. pck 크기는 원본·이 판 결과·알려진 이전 판 결과(v1.1 은 끝에 덧붙여 커짐) 모두 받는다."""
        sizes = {b: [s['patched_size'], *s['known_sizes'].values()] for b, s in self.specs.items()}
        return builds_for_files(game, sizes)

    def _pck_state(self, game, spec=None):
        """돌려줌: (상태, 판, 빌드 사양 또는 None). spec 을 주지 않으면 파일(exe 해시·pck 크기)이 맞는
        지원 빌드마다 바뀔 자리를 확인해 처음으로 알아본 빌드를 고른다."""
        pck = Path(game) / PCK_NAME
        exe = Path(game) / EXE_NAME
        if not pck.is_file() or not exe.is_file():
            return 'missing', '', None
        if spec is None:
            candidates = [self.specs[b] for b in self._files_builds(game) if b in self.specs]
            if not candidates:
                return 'unknown', '', None
            results = [self._pck_state(game, s) for s in candidates]
            return next((r for r in results if r[0] != 'unknown'), results[0])
        size = pck.stat().st_size
        if exe.stat().st_size != spec['exe_size'] or size < spec['pck_size']:
            return 'unknown', '', None
        got = [hashlib.sha256(b).hexdigest() for b in _read_ranges(pck, spec['ranges'])]
        if size == spec['pck_size'] and got == [r['sha256_old'] for r in spec['ranges']]:
            return 'original', '', spec
        if size == spec['patched_size'] and got == [r['sha256_new'] for r in spec['ranges']] and self._append_ok(pck, spec):
            return 'patched', self.version, spec
        fingerprint = hashlib.sha256(''.join(got).encode()).hexdigest()
        if fingerprint in spec['known'] and size == spec['known_sizes'].get(fingerprint, spec['pck_size']):
            return 'other_patch', spec['known'][fingerprint], spec
        backup = self._backup(game, spec)
        if backup and self._matches_backup_new(pck, backup[0]):
            return 'other_patch', (self._receipt(game) or {}).get('patch_version', ''), spec
        return 'unknown', '', spec

    @staticmethod
    def _append_ok(pck, spec):
        n = spec['append']['length']
        if not n:
            return True
        with Path(pck).open('rb') as f:
            f.seek(spec['pck_size'])
            return hashlib.sha256(f.read(n)).hexdigest() == spec['append']['sha256']

    @staticmethod
    def _matches_backup_new(pck, record):
        try:
            if Path(pck).stat().st_size != record['size_before'] + int(record.get('appended', 0)):
                return False
            got = _read_ranges(pck, record['ranges'])
        except (OSError, KeyError, TypeError, ValueError):
            return False
        return all(hashlib.sha256(b).hexdigest() == r.get('sha256_new') for b, r in zip(got, record['ranges']))

    def _kr_files_state(self, game):
        ok = True
        for item in self.adds:
            dst = _safe(game, item['path'])
            if not dst.is_file() or dst.stat().st_size != item['size'] or file_sha256(dst) != item['sha256']:
                ok = False
        return ok

    # ---------------------------------------------------------------- 업데이트 안전망(v1.5)
    def _proxies(self):
        """알아보는 대리 DLL 확인값 → 판. 이 판 + 짐에 적힌 이전 판들."""
        if self.net is None:
            return {}
        known = {k: v for k, v in (self.net.get('known_proxies') or {}).items() if re.fullmatch('[0-9a-f]{64}', k)}
        return {**known, self.net['dll']['sha256']: self.version}

    def _overlay_ok(self, game):
        item = self.net['overlay']
        dst = _safe(game, item['path'])
        return dst.is_file() and dst.stat().st_size == item['size'] and file_sha256(dst) == item['sha256']

    def _net_state(self, game, spec=None, exe_sha=None):
        """안전망 상태. 돌려줌: state(NET_TEXT 키 또는 'na'), text, present(되돌릴 것이 있음), addable(설치로 켤 수 있음), exe_ok.
        spec = 이 PC 파일이 맞는 지원 빌드(없으면 켤 수 없음으로 본다)."""
        game = Path(game)
        if self.net is None:
            return {'state': 'na', 'text': '', 'present': False, 'addable': False, 'exe_ok': False}
        cur, keep = _sha_or_empty(game / SENTRY_DLL), _sha_or_empty(game / SENTRY_KEEP)
        overlay = self._is_ours(game, self.net['overlay']) or self._run_file(game, MERGED_NAME)
        proxies, origs = self._proxies(), sentry_origs()
        core = bool(self.mod) and se_present(game)
        if not cur:
            state = 'missing'
        elif cur in proxies:
            if keep not in origs:
                state = 'broken'
            elif cur != self.net['dll']['sha256']:
                state = 'old'
            elif overlay and self._overlay_ok(game) and self._font_ok(game):
                state = 'on'
            else:
                state = 'partial'
        elif cur in origs:
            state = 'steam_restored' if keep else 'none'
        elif self._from_steam(game, SENTRY_DLL):
            state = 'unknown'       # Steam 이 내려 준 새 파일
        elif is_se_dll(game / SENTRY_DLL):
            state = 'se' if core else 'unknown'
        elif core:
            state = 'se_mixed'      # SE 본체는 있는데 DLL 은 SE 것이 아님: 모드가 실제로 켜질지 알 수 없다
        elif keep or (game / OTHER_KR_DIR).is_dir():
            state = 'other_kr'      # Sentry DLL 자리에 모르는 파일 + 보존본 이름이나 다른 패치 폴더가 있음
        else:
            state = 'unknown'
        # seat = 지금 Sentry DLL 자리를 SE 가 쓰고 있음: 우리 DLL 은 넣지 않고 모드만 넣는다
        se, seat = core, state == 'se'
        clash = self._mod_conflict(game) if se and state not in ('unknown', 'missing', 'broken', 'se_mixed') else []
        if clash:
            state = 'mod_conflict'  # 우리 모드 자리에 우리 것이 아닌 파일: 안전망 쪽은 아무것도 바꾸지 않는다
        elif seat:
            state = 'on' if self._overlay_ok(game) and self._font_ok(game) and self._mod_ok(game) else 'se_off'
        elif se and state == 'on' and not self._mod_ok(game):
            state = 'se_off'
        if spec is not None:
            exe_ok = spec['exe_sha'] in self.net['exe_sha256']
        else:
            if exe_sha is None and state in ('on', 'partial', 'old', 'se_off'):
                exe_sha = _sha_or_empty(game / EXE_NAME)
            exe_ok = bool(exe_sha) and not self.new_exe_problem(game, exe_sha)
        want = BUILDS[spec['build']].get('sentry_sha') if spec is not None else None
        addable = bool(spec is not None and exe_ok and want and (
            (state in ('none', 'steam_restored') and cur == want)       # 원래 DLL 을 보존본으로 돌리고 대리 DLL 을 둔다
            or (state in ('partial', 'old') and keep == want)           # 대리 DLL 은 있음 → 덧씌움·새 판 DLL 만
            or state == 'se_off'))                                      # DLL 은 그대로 두고 모드 폴더(와 덧씌움)만
        text = NET_TEXT.get(state, '').replace('{names}', ', '.join(clash))
        if spec is not None and not exe_ok and state in ('none', 'steam_restored'):
            text = NET_TEXT['exe']
        if state == 'unknown' and not self.mod and se_present(game):
            text = NET_TEXT['se']
        if seat and state == 'on':
            text = NET_TEXT['se_on']
        if state in ('unknown', 'other_kr') and not se and self.mod and cur and (
                cur == self._receipt_net(game).get('se_dll_sha256') or is_se_dll(game / SENTRY_DLL)):
            state, text = 'unknown', NET_TEXT['se_left']
        return {'state': state, 'text': text, 'present': cur in proxies or overlay or (bool(keep) and state != 'other_kr') or self._mod_here(game),
                'addable': addable, 'exe_ok': exe_ok, 'se': se, 'seat': seat, 'cur': cur,
                'tell': state in NET_TELL or text == NET_TEXT['se_left']}

    # ---------------------------------------------------------------- DefiladeSE 용 모드 폴더(v1.5.16)
    def _receipt_net(self, game):
        net = (self._receipt(game) or {}).get('net')
        return net if isinstance(net, dict) else {}

    # 우리 것인지는 늘 해시로 가린다: 이 판의 값, 설치 기록에 적힌 값, 이전 판들의 값. 그 밖의 파일은 덮지도 지우지도 않는다
    @staticmethod
    def _spot(game, relative):
        """게임 폴더 안의 자리. 링크로 다른 곳에 이어져 있으면 None."""
        try:
            return _safe(game, relative)
        except PatchError:
            return None

    def _is_ours(self, game, item):
        """이 자리의 파일이 우리가 넣은 그대로인가."""
        path = self._spot(game, item['path'])
        sha = _sha_or_empty(path) if path is not None else ''
        net = self._receipt_net(game)
        wrote = net.get('overlay_sha256') if item['path'].endswith(OVERLAY_NAME) else (net.get('mod') or {}).get(Path(item['path']).name)
        return bool(sha) and (sha in (item['sha256'], wrote) or sha in self.known_files.get(item['path'], ()))

    def _mod_here(self, game):
        return any(self._is_ours(game, i) for i in self.mod)

    @staticmethod
    def _is_our_order(path):
        """우리 모드의 mod.json 모양인가(유저가 불러오는 순서 등을 고친 것도). DefiladeSE 가 읽을 수 있는 모양일 때만."""
        try:
            data = json.loads(Path(path).read_text(encoding='utf-8-sig'))
        except (OSError, ValueError):
            return False
        return isinstance(data, dict) and data.get('id') == MOD_ID and data.get('entry') == 'main.gd'

    def _mod_edited(self, game, item):
        """유저가 고친 mod.json 인가. 그러면 그대로 쓴다."""
        path = self._spot(game, item['path'])
        return path is not None and path.name == 'mod.json' and path.is_file() and not self._is_ours(game, item) and self._is_our_order(path)

    def _mod_ok(self, game):
        return all(_sha_or_empty(Path(game) / i['path']) == i['sha256'] or self._mod_edited(game, i) for i in self.mod)

    def _mod_conflict(self, game):
        """우리 모드 자리에 있는 우리 것이 아닌 것들의 이름. 하나라도 있으면 그 폴더에 아무것도 넣지 않는다."""
        if self._spot(game, MOD_DIR) is None:
            return [MOD_ID + ' 폴더가 다른 곳으로 이어진 링크']
        return [Path(i['path']).name for i in self.mod if os.path.lexists(Path(game) / i['path'])
                and not self._is_ours(game, i) and not self._mod_edited(game, i)]

    def _free_name(self, game):
        """유저의 mod.json 을 남길 비어 있는 이름(전에 남긴 것을 덮지 않는다)."""
        folder, n = Path(game) / MOD_DIR, 1
        while os.path.lexists(folder / (MOD_KEPT if n == 1 else f'mod.user.{n}.json')):
            n += 1
        return folder / (MOD_KEPT if n == 1 else f'mod.user.{n}.json')

    def _kept_order(self, game):
        """되돌릴 때 남겨 둔 유저의 mod.json 가운데 가장 나중에 고친 것. 없으면 None."""
        kept = [p for p in (Path(game) / MOD_DIR).glob('mod.user*.json') if p.is_file() and self._is_our_order(p)]
        return max(kept, key=lambda p: p.stat().st_mtime_ns, default=None)

    def _put_mod(self, game, st, log):
        """모드 폴더(SE 가 DLL 자리를 쓰고 있으면 한국어 덧씌움과 이어 부르는 DLL 도). 실패하면 부른 쪽(_put_all)이 모두 되돌린다."""
        clash = self._mod_conflict(game)
        if clash:
            raise PatchError(NET_TEXT['mod_conflict'].replace('{names}', ', '.join(clash)))
        order, kept = Path(game) / MOD_DIR / 'mod.json', self._kept_order(game)
        if kept is not None and not order.exists():
            os.replace(kept, order)
            log('전에 정해 두신 모드 순서(mod.json)를 다시 씁니다.')
        if st['seat']:
            self._keep_aside(game, self.net['overlay'], log)
        known = self._cache_known(game)      # 지금 깔린 우리 모드가 만든 스크립트까지: 새 판의 표에는 없을 수 있다
        for item in [i for i in self.mod if not self._mod_edited(game, i)] + ([self.net['overlay']] if st['seat'] else []):
            src, dst = _safe(self.payload_root, item['src']), _safe(game, item['path'])
            if not src.is_file() or src.stat().st_size != item['size'] or file_sha256(src) != item['sha256']:
                raise PatchError('설치 자료의 확인값이 다릅니다: ' + item['src'])
            if _sha_or_empty(dst) == item['sha256']:
                continue
            dst.parent.mkdir(parents=True, exist_ok=True)
            stage = _spare(dst)
            _copy_new(src, stage)
            try:
                if file_sha256(stage) != item['sha256']:
                    raise PatchError('모드 파일 복사 확인에 실패했습니다: ' + dst.name)
                os.replace(stage, dst)
            finally:
                _drop(stage)
        if st['seat']:
            self._free_chain(game, log)
        self._drop_cache(known)
        log('[진행 98%] DefiladeSE 와 함께 쓰도록 모드 폴더를 넣었습니다: ' + MOD_DIR.replace('/', '\\') + ' (DefiladeSE 와 다른 모드는 그대로)')

    def _free_chain(self, game, log):
        """SE 를 손으로 깔며 우리 대리 DLL 을 libsentry_orig.dll 로 바꿔 둔 경우: 그 자리에 진짜 원래 파일(우리 보존본)을 둔다. 했으면 True."""
        keep, chain = Path(game) / SENTRY_KEEP, Path(game) / SE_CHAIN
        if _sha_or_empty(chain) not in self._proxies() or _sha_or_empty(keep) not in sentry_origs():
            return False
        os.replace(keep, chain)
        log('[진행 92%] DefiladeSE 가 이어 부르는 ' + SE_CHAIN + ' 를 원래 Sentry DLL 로 돌려놓았습니다.')
        return True

    def _keep_aside(self, game, item, log):
        """우리 자리(KR-AOS_Korean)에 있는 모르는 파일은 바꾸기 전에 백업 폴더에 그대로 보관한다."""
        path = _safe(game, item['path'])
        sha = _sha_or_empty(path)
        if not sha or self._is_ours(game, item):
            return
        kept = self._backup_root(game) / '보관한_사용자_파일' / f'{path.stem}_{sha[:12]}{path.suffix}'
        if _sha_or_empty(kept) != sha:
            kept.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, kept)
            if sha == '?' or file_sha256(kept) != sha:
                raise PatchError(f'바뀐 파일을 보관하지 못했습니다({path.name}).')
        log(f'{path.name} 이 이 한글패치의 것과 달라, 바꾸기 전에 보관했습니다: {kept.parent.name}\\{kept.name}')

    def _drop_mod_folder(self, game):
        """우리 모드 폴더와 mods 가 비었으면 지운다."""
        if self._spot(game, MOD_DIR) is None:
            return
        for folder in (Path(game) / MOD_DIR, Path(game) / 'mods'):
            try:
                folder.rmdir()
            except OSError:
                return

    def _cache_known(self, game):
        """모드가 사용자 폴더에 만드는 스크립트의 이름 → 내용 확인값들(이 판과 지금 깔린 우리 모드의 scripts.json)."""
        item = next(i for i in self.mod if i['path'].endswith('/scripts.json'))
        known = {}
        for path in [_safe(self.payload_root, item['src'])] + ([_safe(game, item['path'])] if self._is_ours(game, item) else []):
            for name, rows in json.loads(path.read_text(encoding='utf-8'))['scripts'].items():
                known.setdefault(name.replace('/', '__') + 'c', set()).update(r['r'] for r in rows.values())
        return known

    def _drop_cache(self, known):
        """사용자 폴더의 스크립트 가운데 우리가 만든 내용 그대로인 것만 지운다(다음에 켤 때 다시 만든다)."""
        user = user_dir()
        folder = self._spot(user, MOD_CACHE) if user is not None and user.is_dir() else None
        if folder is None or not folder.is_dir():
            return
        for name, shas in known.items():
            if _sha_or_empty(folder / name) in shas:
                _drop(folder / name)
        try:
            folder.rmdir()
        except OSError:
            pass

    def _remove_mod(self, game, log):
        """우리가 넣은 것만 걷는다. 유저가 고친 mod.json 은 본체를 걷은 뒤 이름만 바꿔 남긴다(SE 가 본체 없는 모드로 읽지 않게)."""
        if not self.mod or not self._mod_here(game):
            return
        known = self._cache_known(game)
        edited = [i for i in self.mod if self._mod_edited(game, i)]
        for item in self.mod:
            path = self._spot(game, item['path'])
            if self._is_ours(game, item):
                path.unlink()
            elif path is not None and path.is_file() and item not in edited:
                log('이 런처가 넣지 않은 파일은 남겼습니다: ' + item['path'])
        if edited and not (Path(game) / MOD_DIR / 'main.gd').exists():
            kept = self._free_name(game)
            os.rename(Path(game) / MOD_DIR / 'mod.json', kept)      # 그 사이 같은 이름이 생겼으면 덮지 않고 멈춘다
            log('바꾸신 모드 순서는 ' + kept.name + ' 로 남겼습니다(다시 설치하면 도로 씁니다).')
        self._drop_mod_folder(game)
        self._drop_cache(known)
        log('[진행 95%] DefiladeSE 용 한국어 모드 폴더(' + MOD_ID + ')를 지웠습니다.')

    @staticmethod
    def _from_steam(game, name):
        """[공개하지 않음] 이 파일이 Steam 이 내려 준 그대로인지 보는 자리. 공개본은 언제나 「모름」."""
        return False

    def new_exe_problem(self, game, exe_sha):
        """v1.5.13: 이 게임 실행 파일로 안전망이 동작하는가. 되면 '', 안 되면 까닭 한 마디.
        이 판이 아는 실행 파일이면 바로 ''. 모르는 새 실행 파일은 배포판에서만 확인한다(읽기만)."""
        if exe_sha in self.net['exe_sha256']:
            return ''
        exe, pck = Path(game) / EXE_NAME, Path(game) / PCK_NAME
        try:
            stamp = lambda f: (f.stat().st_size, f.stat().st_mtime_ns)
            key = (str(exe), exe_sha, stamp(exe), stamp(pck))
            if key not in self._exe_seen:
                self._exe_seen = {key: self._check_new_exe(game, exe, pck)}
            return self._exe_seen[key]
        except Exception as e:   # noqa: BLE001 — 확인을 못 하면 넣지 않는다
            return '확인하지 못함: ' + say(e)

    def _check_new_exe(self, game, exe, pck):
        # [공개하지 않음] 새 실행 파일 확인. 공개본은 언제나 넣지 않는 쪽이다.
        return '공개본에는 새 실행 파일을 확인하는 부분이 없음'

    def _font_ok(self, game):
        item = next((i for i in self.adds if i['path'] == f'{KR_DIR}/ko.ttf'), None)
        if item is None:
            return False
        dst = _safe(game, item['path'])
        return dst.is_file() and dst.stat().st_size == item['size'] and file_sha256(dst) == item['sha256']

    def _net_record(self, spec, st):
        mod = {'mod': {Path(i['path']).name: i['sha256'] for i in self.mod}} if st['se'] else {}
        if st['seat']:      # DLL 자리는 SE 가 씀: 우리 DLL 은 없고 덧씌움과 모드 폴더만 있다
            return {'installed': True, 'version': self.version, 'se': True, 'se_dll_sha256': st['cur'],
                    'overlay': self.net['overlay']['path'], 'overlay_sha256': self.net['overlay']['sha256'], **mod}
        return {**mod, 'installed': True, 'version': self.version, 'dll': SENTRY_DLL, 'dll_sha256': self.net['dll']['sha256'],
                'kept_original': SENTRY_KEEP, 'original_sha256': BUILDS[spec['build']]['sentry_sha'],
                'overlay': self.net['overlay']['path'], 'overlay_sha256': self.net['overlay']['sha256'],
                # 한글패치(pck)와 안전망이 함께 쓰는 파일: 되돌리기 때 둘 다 걷을 때만 지운다
                'shared_files': [f'{KR_DIR}/ko.ttf', f'{KR_DIR}/KR-AOS_NotoSansKR_OFL.txt']}

    def _install_net(self, game, spec, log, genuine=False, hold=None):
        """안전망을 켠다. pck 패치와 따로: 실패해도 원래 DLL 이름을 되돌리고 알림만 남긴다(한글패치 자체는 설치된 채).
        돌려줌: 설치 기록에 넣을 dict(넣다가 실패했으면 failed) 또는 None(짐에 안전망 없음). hold 는 _put_all 과 같다."""
        if self.net is None:
            return None
        st = self._net_state(game, spec)
        if st['state'] == 'on' and st['exe_ok']:
            log('DefiladeSE 용 모드가 이미 들어 있습니다.' if st['seat'] else '업데이트 안전망이 이미 켜져 있습니다.')
            self._clear_status(game)
            if not st['se'] and self._mod_here(game):
                try:
                    if hold is not None:
                        hold.append(self._net_undo(game, spec['build'], st))
                    self._remove_mod(game, log)      # SE 를 지운 뒤 남은 우리 모드 폴더
                except (OSError, PatchError) as e:
                    log('[알림] 쓰지 않는 모드 폴더(' + MOD_ID + ')를 다 지우지 못했습니다. 그대로 두어도 됩니다: ' + say(e))
            return self._net_record(spec, st)
        # 넣지 못해도 전에 넣은 것의 확인값은 기록에 남긴다(다음에 우리 것인지 가릴 수 있게)
        wrote = {k: v for k, v in self._receipt_net(game).items() if k in ('mod', 'overlay_sha256', 'se_dll_sha256')}
        if not st['addable']:
            self._clear_status(game)
            log('[알림] 업데이트 안전망은 건너뜁니다: ' + st['text'] + ' (한글패치 자체는 설치됨)')
            return {**wrote, 'installed': False, 'reason': st['text']}
        try:
            if genuine:
                self._genuine(game, log)
            self._put_all(Path(game), spec, st, log, hold)
        except Exception as e:   # noqa: BLE001 — 안전망 실패가 한글패치 설치를 망치지 않게
            undone = '넣지 못했습니다: ' if getattr(e, 'left', False) else '넣지 못해 원래대로 두었습니다: '
            log('[알림] 업데이트 안전망을 ' + undone + say(e) + ' (한글패치 자체는 설치됨)')
            return {**wrote, 'installed': False, 'reason': say(e), 'failed': True, 'left': getattr(e, 'left', False)}
        return self._net_record(spec, st)

    def _net_targets(self, game, build):
        """안전망을 넣으며 바뀔 수 있는 자리 전부 → 이 작업이 그 자리에 쓰는 내용의 해시들(되돌릴 때 우리 것인지 가림)."""
        game, kr = Path(game), Path(game) / KR_DIR
        kept = self._kept_order(game) if self.mod else None
        order = {_sha_or_empty(p) for p in (kept, game / MOD_DIR / 'mod.json') if p is not None} - {''}
        targets = {game / SENTRY_DLL: {self.net['dll']['sha256']}, game / SENTRY_KEEP: {BUILDS[build]['sentry_sha']}, game / SE_CHAIN: sentry_origs(),
                   _safe(game, self.net['overlay']['path']): {self.net['overlay']['sha256']}, kr / STATUS_NAME: (), kr / MERGED_NAME: (),
                   **{p: () for p in kr.glob('_kraos_*.tmp')}}
        if self.mod and self._spot(game, MOD_DIR) is not None:
            targets.update({game / i['path']: {i['sha256']} | (order if i['path'].endswith('/mod.json') else set()) for i in self.mod})
            targets.update({p: order for p in (kept, self._free_name(game)) if p is not None})
        return targets

    def _net_undo(self, game, build, st):
        """안전망을 만지기 전 모습을 보관한다. 돌려줌: (사본 치우기, 되돌리기). 되돌리기는 다 되돌렸으면 '' , 아니면 남은 것을 알리는 글을 준다."""
        folders = [f for f in (game / MOD_DIR, game / 'mods', game / KR_DIR) if not f.exists()]
        undo = _Undo(self._backup_root(game) / 'undo_put', self._net_targets(game, build))

        def back():
            failed, foreign = undo.back(self._only_sentry(game))
            aside = st.get('aside')      # 이름을 비켜 둔 모르는 보존본: 제자리에 같은 내용이 돌아왔으면 하나만 남긴다
            if aside is not None and _sha_or_empty(aside) not in ('', '?') and _sha_or_empty(aside) == _sha_or_empty(game / SENTRY_KEEP):
                _drop(aside)
            for folder in folders:      # 이 작업이 만든 빈 폴더만
                try:
                    folder.rmdir()
                except OSError:
                    pass
            return _undone_text(failed, foreign) if failed or foreign else ''
        return undo.close, back

    @staticmethod
    def _undo_held(hold):
        """보관해 둔 작업 전 모습으로 되돌린다. 돌려줌: 되돌리지 못한 것을 알리는 글(없으면 '')."""
        left = [back() for close, back in reversed(hold)]
        return ' '.join(x for x in left if x)

    def _put_all(self, game, spec, st, log, hold=None):
        """안전망 DLL(SE 가 그 자리를 쓰고 있지 않을 때)과 모드 폴더(SE 가 있을 때). 어느 단계에서 실패해도 전부 작업 전으로 돌린다.
        hold(목록)를 주면 작업 전 사본을 치우지 않고 거기에 넣는다: 부른 쪽이 설치 기록까지 쓴 다음 치우거나, 실패하면 되돌린다."""
        close, back = self._net_undo(game, spec['build'], st)
        try:
            self._clear_status(game)
            if st['state'] != 'se_off':
                self._put_net(game, spec, st, log)
            if st['se']:
                self._put_mod(game, st, log)
            else:
                self._remove_mod(game, log)      # SE 를 지운 뒤 남은 우리 모드 폴더
        except Exception as e:
            left = back()
            if left:
                error = PatchError(say(e) + ' ' + left + '.')
                error.left = True      # 작업 전 그대로가 아님
                raise error from e
            if st['state'] in ('none', 'steam_restored') and self._sentry_good(game):
                log('원래 Sentry DLL 이름을 되돌렸습니다.')
            raise
        if hold is None:
            close()
        else:
            hold.append((close, back))

    def _put_net(self, game, spec, st, log):
        dll, ov = self.net['dll'], self.net['overlay']
        src_dll, src_ov = _safe(self.payload_root, dll['src']), _safe(self.payload_root, ov['src'])
        for src, item in ((src_dll, dll), (src_ov, ov)):
            if not src.is_file() or src.stat().st_size != item['size'] or file_sha256(src) != item['sha256']:
                raise PatchError('설치 자료의 확인값이 다릅니다: ' + item['src'])
        want = BUILDS[spec['build']]['sentry_sha']
        cur, keep = game / SENTRY_DLL, game / SENTRY_KEEP
        stage = _spare(cur)
        ov_dst = _safe(game, ov['path'])
        ov_stage = _spare(ov_dst)
        try:      # 실패하면 부른 쪽(_put_all)이 작업 전 사본으로 모두 되돌린다
            self._keep_aside(game, ov, log)
            if not self._overlay_ok(game):
                ov_dst.parent.mkdir(parents=True, exist_ok=True)
                _copy_new(src_ov, ov_stage)
                if ov_stage.stat().st_size != ov['size'] or file_sha256(ov_stage) != ov['sha256']:
                    raise PatchError('한국어 덧씌움 복사 확인에 실패했습니다.')
                os.replace(ov_stage, ov_dst)
            _copy_new(src_dll, stage)
            if stage.stat().st_size != dll['size'] or file_sha256(stage) != dll['sha256']:
                raise PatchError('대리 DLL 복사 확인에 실패했습니다.')
            if st['state'] in ('none', 'steam_restored'):
                if file_sha256(cur) != want:
                    raise PatchError('원래 Sentry DLL 확인값이 지원 빌드와 다릅니다.')
                if keep.exists():
                    if file_sha256(keep) not in sentry_origs():      # 다른 패치가 남긴 파일일 수 있다: 덮지 않고 이름만 비켜 둔다
                        aside = keep.with_name(f'{keep.stem}_{datetime.now():%Y%m%d%H%M%S}{keep.suffix}')
                        os.rename(keep, aside)
                        st['aside'] = aside
                        log('모르는 ' + SENTRY_KEEP + ' 은 지우지 않고 ' + aside.name + ' 로 이름을 바꿔 두었습니다.')
                    else:
                        log('Steam이 되돌려 둔 원래 DLL 을 다시 보존합니다(남아 있던 보존본은 같은 파일로 바꿈).')
                os.replace(cur, keep)   # 원래 파일은 이름만 바꿔 보존(같은 폴더)
            elif file_sha256(keep) != want:
                raise PatchError('보존한 원래 Sentry DLL 확인값이 지원 빌드와 다릅니다.')
            elif file_sha256(cur) not in self._proxies():
                raise PatchError('쓰기 직전 Sentry DLL 이 바뀌었습니다(Steam 업데이트?).')
            os.replace(stage, cur)
            if file_sha256(cur) != dll['sha256'] or file_sha256(keep) != want:
                raise PatchError('업데이트 안전망 파일 확인에 실패했습니다.')
            log('[진행 98%] 업데이트 안전망을 넣었습니다: ' + SENTRY_DLL + ' → 한국어 로더(원래 파일은 ' + SENTRY_KEEP + ' 로 보존), '
                + KR_DIR + '\\' + OVERLAY_NAME)
        except Exception:
            _drop(stage)
            _drop(ov_stage)
            if st['state'] in ('none', 'steam_restored') and not cur.exists():
                try:            # 원래 DLL 은 새로 쓰지 않고 이름만 되돌리는 것이 가장 확실하다
                    os.replace(keep, cur)
                except OSError:
                    pass            # 부른 쪽이 사본으로 되돌린다
            raise

    def _only_sentry(self, game):
        """보존본이 하나뿐인 원래 Sentry DLL 인가(제자리의 DLL 이 확인된 원래 파일이 아님). 그러면 지우지 않는다."""
        return lambda path: Path(path).name == SENTRY_KEEP and not self._sentry_good(game)

    def _sentry_good(self, game):
        """제자리의 Sentry DLL 이 확인된 원래 파일인가(이 판이 아는 값이거나 Steam 받기 기록과 같음)."""
        return _sha_or_empty(Path(game) / SENTRY_DLL) in sentry_origs() or self._from_steam(game, SENTRY_DLL)

    def _remove_net(self, game, log):
        """안전망 걷기. 돌려줌: 해결하지 못한 문제 문장 목록(없으면 []).
        대리 DLL 이 있으면 보존본을 원래 이름으로 되돌리고, Steam 이 이미 원래 DLL 을 되돌렸으면 남은 보존본만 지운다."""
        if self.net is None:
            return []
        game = Path(game)
        cur, keep = game / SENTRY_DLL, game / SENTRY_KEEP
        c, k = _sha_or_empty(cur), _sha_or_empty(keep)
        proxies, origs = self._proxies(), sentry_origs()
        problems = []
        if c in proxies or not c:
            if k in origs:
                try:
                    os.replace(keep, cur)
                except OSError as e:
                    problems.append('원래 Sentry DLL 을 제자리에 돌려놓지 못했습니다: ' + say(e) + ' 보존본(' + SENTRY_KEEP + ')은 남겨 두었습니다.')
                    return problems      # 안전망이 그대로 살아 있으니 덧씌움·기록도 남긴다
                if _sha_or_empty(cur) != k:
                    problems.append('원래 Sentry DLL 이름 복원 확인에 실패했습니다. Steam에서 게임 파일 무결성을 검사해 주세요.')
                else:
                    log('[진행 92%] 원래 Sentry DLL 이름을 되돌렸습니다(' + SENTRY_KEEP + ' → ' + SENTRY_DLL + ').')
            elif c:
                problems.append('안전망 DLL 의 원래 파일 보존본(' + SENTRY_KEEP + ')이 없어 DLL 을 되돌리지 못했습니다. '
                                'Steam에서 게임 파일 무결성을 검사해 주세요(게임 파일이 원래대로 돌아옵니다).')
        elif k in origs and c not in origs and is_se_dll(cur):
            # 안전망을 넣은 뒤 DefiladeSE 가 그 자리에 자기 DLL 을 놓음: SE 의 DLL 은 두고, 원래 DLL 은 하나뿐인 보존본이라 지우지 않는다
            if not self._free_chain(game, log):      # 이름을 바꿔 둔 것이 우리 대리 DLL 이면 진짜 원래 파일로 바꿔 준다
                log('[진행 92%] DefiladeSE 가 ' + SENTRY_DLL + ' 을 쓰고 있어 그대로 두고, 원래 파일은 ' + SENTRY_KEEP + ' 로 남겨 두었습니다. '
                    'DefiladeSE 를 지운 뒤 Steam에서 게임 파일 무결성을 검사하면 원래대로 돌아옵니다.')
        elif k:
            if k in origs and self._sentry_good(game):
                keep.unlink()
                log('[진행 92%] Steam이 이미 원래 DLL 로 되돌려 두어 남은 보존본만 지웠습니다.')
            elif k in origs:
                log(SENTRY_DLL + ' 은 이 런처가 모르는 파일(다른 한글패치나 모드)이라 그대로 두고, 원래 파일 보존본(' + SENTRY_KEEP + ')도 남겼습니다. '
                    '원래대로 하려면 Steam에서 게임 파일 무결성을 검사해 주세요.')
            else:
                log('모르는 ' + SENTRY_KEEP + ' 은 지우지 않고 남겼습니다.')
        ov = _safe(game, self.net['overlay']['path'])
        if self._is_ours(game, self.net['overlay']):
            ov.unlink()
            log('[진행 94%] 한국어 덧씌움(' + OVERLAY_NAME + ')을 지웠습니다.')
        elif ov.is_file():
            log('이 런처가 넣지 않은 파일은 남겼습니다: ' + self.net['overlay']['path'])
        self._remove_mod(game, log)
        self._clear_status(game)
        for name in (LANGUAGE_NAME, FONT_NAME):
            if self._run_file(game, name):
                (game / KR_DIR / name).unlink()
        return problems

    # ---------------------------------------------------------------- v1.5.6 새 게임 빌드: 안전망만 설치
    def _run_file(self, game, name):
        """대리 DLL·모드가 게임을 켤 때 우리 폴더에 만드는 파일인가. 내용이 그때그때 달라 해시 대신 이름과 내용의 짜임을 함께 본다."""
        path = Path(game) / KR_DIR / name
        kind = re.sub(r'\.(?:\d+|mod)\.tmp$', '', name)      # 쓰다 만 임시 파일
        try:
            data = path.read_bytes() if self._spot(game, f'{KR_DIR}/{name}') is not None and path.is_file() else None
            if data is None:
                return False
            if kind != name and not data:
                return True
            if kind == STATUS_NAME:
                return data.lstrip().startswith(b'{"') and b'"result"' in data
            # [공개하지 않음] 합친 덧씌움(MERGED_NAME)이 우리 것인지 가리는 부분. 공개본은 우리 것으로 보지 않아 지우지 않는다.
            if kind in (LANGUAGE_NAME, FONT_NAME):
                key = 'language' if kind == LANGUAGE_NAME else 'font'
                return re.fullmatch(r'\s*\[ui\]\s*(?:%s="[^"\r\n]*"\s*)?' % key, data.decode('utf-8', 'replace')) is not None
        except OSError:
            pass
        return False

    def _clear_status(self, game):
        """대리 DLL 이나 모드가 게임을 켤 때 만든 것(직전 실행 기록·합친 덧씌움)을 지운다. 다음 실행 때 다시 만든다."""
        folder = Path(game) / KR_DIR
        for path in [folder / STATUS_NAME, folder / MERGED_NAME, *folder.glob('_kraos_*.tmp')]:
            if self._run_file(game, path.name):
                path.unlink(missing_ok=True)

    def net_run(self, game):
        """대리 DLL 이 직전 게임 실행에서 남긴 기록. 돌려줌: {'result': applied/partial/skipped, 'reason', 'text', 'missing', 'at'} 또는 None."""
        path = Path(game) / KR_DIR / STATUS_NAME
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            at = datetime.fromtimestamp(path.stat().st_mtime).isoformat(timespec='seconds')
        except (OSError, ValueError):
            return None
        if not isinstance(data, dict) or data.get('result') not in ('applied', 'partial', 'skipped'):
            return None
        reason, scripts = str(data.get('reason', '')), str(data.get('scripts') or '')
        alert = reason in RUN_ALERT or bool(scripts and scripts not in SCRIPTS_NEW and data['result'] != 'skipped')
        missing = data.get('missing') if isinstance(data.get('missing'), int) else 0
        if reason in RUN_ALERT:
            text = RUN_ALERT[reason].replace('{n}', str(data.get('failed') if isinstance(data.get('failed'), int) else '일부'))
            if data.get('language_failed'):
                text = text.replace('일부만 한국어입니다', '한국어가 켜지지 않았습니다')
        elif alert:
            text = SCRIPTS_ALERT.get(scripts, SCRIPTS_ALERT[''])
        elif data['result'] == 'applied':
            text = ('직전 실행: 새 게임 버전이라 번역 표에 있는 글만 한국어' if scripts else '직전 실행: 한글 적용됨') + (f'(새 문장 {missing}줄은 영어)' if missing else '')
            han = data.get('han') if isinstance(data.get('han'), int) else 0
            if han:
                text += f' · 그 가운데 {han}줄은 게임 원문에 한자가 있음'
        elif data['result'] == 'partial':
            text = f'직전 실행: 일부만 적용됨(새 문장 {missing}줄을 합치지 못해 반만 번역될 수 있음)'
        else:
            text = '직전 실행: ' + RUN_REASON.get(reason, '건너뜀(' + reason + ')') + (f'(빠진 줄 {missing}개)' if reason == 'keys_missing' else '')
        return {'result': data['result'], 'reason': reason, 'text': text, 'missing': missing, 'at': at, 'alert': alert}

    @staticmethod
    def _base_spec(build):
        s = BUILDS[build]
        return {'build': build, 'exe_sha': s['exe_sha'], 'exe_size': s['exe_size'], 'game_version': s['game_version']}

    def net_only_check(self, game, build):
        """지원 목록에 없는 Steam 빌드에 「안전망만 설치」를 할 수 있는가. 돌려줌: {'ok', 'reason', 'base'(호환 지원 빌드)}.
        조건: 지원 목록보다 뒤의 정상 숫자 빌드 + 이 판이 확인한 Steam 모듈·원래 Sentry DLL + 이 판이 아는 실행 파일
        또는 new_exe_problem 을 모두 통과한 새 실행 파일(v1.5.13)."""
        game, build = Path(game), str(build or '')
        no = lambda reason: {'ok': False, 'reason': reason, 'base': ''}
        if self.net is None:
            return no('이 판에는 업데이트 안전망이 없습니다.')
        if build in BUILDS:
            return no(f'지원 빌드({build})입니다. [패치 설치하기]로 전체 설치를 해 주세요.')
        if not build.isdigit():
            return no(f'Steam 설치 기록의 빌드 번호를 읽지 못했습니다({build or "빈 값"}). Steam에서 게임 설치 상태를 확인해 주세요.')
        if not is_newer_build(build):
            return no(build_message(build))
        if not (game / EXE_NAME).is_file() or not (game / PCK_NAME).is_file():
            return no('게임 파일(Defilade.exe·Defilade.pck)이 없습니다. Steam에서 게임 파일 무결성을 검사해 주세요.')
        exe_sha = file_sha256(game / EXE_NAME)
        problem = self.new_exe_problem(game, exe_sha)
        if problem:
            return no(f'새 게임 버전(빌드 {build})의 실행 파일(Defilade.exe)로는 안전망을 넣을 수 없습니다({problem}). 이 빌드용 새 판을 기다려 주세요.')
        base = ''      # [공개하지 않음] 호환 지원 빌드를 고르는 부분. 공개본은 언제나 「없음」
        if not base:
            return no(f'새 게임 버전(빌드 {build})의 Steam 모듈(steam_api64.dll·libgodotsteam)이 이 판에서 확인한 것과 달라 안전망을 넣을 수 없습니다. 이 빌드용 새 판을 기다려 주세요.')
        st = self._net_state(game, self._base_spec(base))
        if st['state'] == 'other_kr':
            return no(st['text'])
        if st['state'] in ('broken', 'unknown', 'missing'):
            return no(f'새 게임 버전(빌드 {build})의 Sentry DLL 상태 때문에 안전망을 넣을 수 없습니다: {st["text"]}')
        if not (st['state'] == 'on' or st['addable']):
            return no(f'안전망을 넣을 수 없는 상태입니다: {st["text"]}')
        return {'ok': True, 'reason': '', 'base': base, 'exe_sha': exe_sha}

    def install_net_only(self, game, log, ask=None):
        """v1.5.6: 지원 목록보다 새 게임 빌드에 업데이트 안전망만 넣는다(Defilade.pck 는 건드리지 않음).
        Steam 설치 완료·업데이트 대기 아님·게임 꺼짐·정품(서명·소유·가족 공유) 확인을 거친다. 실패하면 원래대로 둔다."""
        self.check_engine()
        with _operation_lock(game):
            game = Path(game)
            self._exe_seen = {}      # 전에 본 결과를 쓰지 않고 지금 파일로 다시 확인한다

            def steady():
                """게임 꺼짐·Steam 설치 완료·업데이트 대기 아님. 처음, 쓰기 직전, 쓴 뒤에 본다."""
                if game_running():
                    raise PatchError('Defilade가 실행 중입니다. 게임을 완전히 종료해 주세요.')
                now = steam_check(game)
                if not now['ok']:
                    raise PatchError(now['reason'])
                return now
            check = steady()
            build = str(check.get('build_id') or '')
            nc = self.net_only_check(game, build)
            if not nc['ok']:
                raise PatchError(nc['reason'])
            spec = self._base_spec(nc['base'])
            pck = game / PCK_NAME
            stamp = lambda: (pck.stat().st_size, pck.stat().st_mtime_ns)
            before = stamp()
            if check.get('note'):
                log(check['note'])
            log(f'[진행 5%] 새 게임 버전(Steam 빌드 {build}) — 업데이트 안전망만 설치합니다. Defilade.pck 는 건드리지 않습니다')
            log('[진행 10%] Steam 정품 확인')
            try:
                if nc['exe_sha'] not in self.net['exe_sha256']:
                    log('게임 실행 파일이 새것입니다. Steam 받기 기록의 확인값과 같고, 안전망을 부르는 방식도 그대로인 것을 확인했습니다.')
                steam_verify.verify(game, APP_ID, log)      # [공개하지 않음] 언제나 거부(steam_verify.py)
            except steam_verify.GenuineError as e:
                raise PatchError(str(e)) from e
            def same():
                if str(steady().get('build_id') or '') != build:
                    raise PatchError('설치 중 Steam 빌드가 바뀌었습니다.')
                if stamp() != before or _sha_or_empty(game / EXE_NAME) != nc['exe_sha']:
                    raise PatchError('작업 중 게임 파일이 바뀌었습니다(Steam 업데이트?).')
            same()
            root = self._backup_root(game)
            receipt = root / 'receipt.json'
            undo = _Undo(root / 'undo_all', {
                **self._net_targets(game, nc['base']), **{_safe(game, i['path']): {i['sha256']} for i in self.adds}, receipt: ()})
            try:
                log('[진행 40%] 한국어 표·글꼴을 넣습니다')
                self._put_kr_files(game, log)
                self._clear_status(game)
                st = self._net_state(game, spec)
                if st['state'] == 'on' and st['exe_ok']:
                    log('업데이트 안전망이 이미 켜져 있습니다.')
                elif not st['addable']:
                    raise PatchError('안전망을 넣을 수 없는 상태입니다: ' + st['text'])
                else:
                    log('[진행 60%] 업데이트 안전망을 넣습니다')
                    self._put_all(game, spec, st, log)
                same()
                st = self._net_state(game, spec)
                if st['state'] != 'on' or not self._kr_files_state(game):
                    raise PatchError('안전망 설치 확인에 실패했습니다.')
                _atomic_json(receipt, {
                    'phase': 'installed', 'mode': 'net_only', 'pck_patch': False, 'patch_version': self.version,
                    'manifest_sha256': self.manifest_hash, 'steam_build': build, 'base_build': nc['base'], 'exe_sha256': nc['exe_sha'],
                    'net': self._net_record(spec, st), 'updated_at': datetime.now().isoformat(timespec='seconds')})
            except Exception as e:
                failed, foreign = undo.back(self._only_sentry(game))
                self._drop_empty(game, root)
                self._drop_mod_folder(game)
                raise PatchError('안전망 설치 실패, ' + _undone_text(failed, foreign) + ': ' + say(e)) from e
            undo.close()
            log(f'[진행 100%] 업데이트 안전망을 설치했습니다(새 게임 버전 · 빌드 {build}). ' + PLAY_NOTE
                + ' 이 판에 번역이 있는 글은 한국어로, 게임 업데이트로 새로 생긴 글은 영어로 나옵니다.')

    @staticmethod
    def _drop_empty(game, root):
        """이번 작업이 만든 빈 폴더만 지운다."""
        for folder in (Path(game) / KR_DIR, root, root.parent):
            try:
                folder.rmdir()
            except OSError:
                pass

    def install_mode(self, game):
        receipt = self._receipt(game)
        if isinstance(receipt, dict) and receipt.get('phase') == 'installed':
            return 'net_only' if receipt.get('pck_patch') is False else 'full'
        return 

    def installed_info(self, game):
        receipt = self._receipt(game)
        if not isinstance(receipt, dict) or receipt.get('phase') != 'installed':
            return None
        version = receipt.get('patch_version', '')
        if version and receipt.get('manifest_sha256') == self.manifest_hash:
            version = self.version
        return {'version': version, 'at': receipt.get('updated_at', '')}

    def inspect(self, game):
        game = Path(game)
        state, version, spec = self._pck_state(game)
        kr_ok = self._kr_files_state(game)
        result = {'state': state, 'sha256': '', 'backup_ok': self.check_backup(game),
                  'pending_revert': _safe(self._backup_root(game), 'pck-revert.json').is_file(),
                  'known_build': state in ('original', 'patched'), 'known_patched': version if state == 'other_patch' else '',
                  'game_version': spec['game_version'] if spec and state in ('original', 'patched', 'other_patch') else '',
                  'files_build': spec['build'] if spec else '',
                  'kr_files': kr_ok,
                  'files': [{'path': EXE_NAME, 'state': state, 'text': f'지원 빌드 {spec["build"]} 실행 파일' if spec else '다른 빌드이거나 바뀐 파일'},
                            {'path': PCK_NAME, 'state': state, 'text': STATE_TEXT[state]},
                            {'path': KR_DIR + '\\', 'state': 'ok' if kr_ok else 'none',
                             'text': '한국어 표·글꼴 있음' if kr_ok else '없음 (설치할 때 넣습니다)'}]}
        if state == 'patched' and not kr_ok:
            older = (game / KR_DIR).is_dir() and (self.installed_info(game) or {}).get('version', '') not in ('', self.version)
            result['files'][2]['text'] = ('이전 판 한국어 표 · 설치하면 이 판으로 바꿈' if older
                                          else '한국어 표·글꼴 없음 · 다시 설치 필요')
        if self.net is not None:
            net = self._net_state(game, spec if state in ('original', 'patched', 'other_patch') else None)
            result.update({'net': net['state'], 'net_text': net['text'], 'net_addable': net['addable'],
                           'net_present': net['present'], 'net_exe_ok': net['exe_ok'], 'se': bool(net.get('se')), 'net_tell': bool(net.get('tell'))})
            text = net['text']
            if net['state'] == 'on' and state == 'original':
                text = '안전망 켜짐 · 게임 파일이 원본으로 돌아가 번역 표 글만 한국어(다시 설치 필요)'
                if net.get('seat'):
                    text = 'DefiladeSE와 함께 쓰는 중 · 게임 파일이 원본으로 돌아가 모드가 한국어를 맡고 있음(다시 설치 필요)'
            result['files'].append({'path': SENTRY_DLL, 'state': 'ok' if net['state'] == 'on' else net['state'], 'text': text})
            if net.get('se'):
                here = self._mod_ok(game)
                result['files'].append({'path': MOD_DIR.replace('/', '\\') + '\\', 'state': 'ok' if here else 'none',
                                        'text': 'DefiladeSE 용 한국어 모드 있음' if here else '넣지 않음' if net['tell'] else '없음 (설치할 때 넣습니다)'})
            run = result['net_run'] = self.net_run(game) if net['present'] else None
            if run and run['alert']:
                result['files'].append({'path': KR_DIR + '\\' + STATUS_NAME, 'state': 'partial', 'text': run['text']})
        result['install_mode'] = self.install_mode(game)
        return result

    # ---------------------------------------------------------------- 작업
    def _genuine(self, game, log):
        check = _preflight(game)
        if check.get('note'):
            log(check['note'])
        try:
            return steam_verify.verify(game, APP_ID, log)      # [공개하지 않음] 언제나 거부(steam_verify.py)
        except steam_verify.GenuineError as e:
            raise PatchError(str(e)) from e

    def verify_genuine(self, game, log):
        with _operation_lock(game):
            return self._genuine(game, log)

    def _put_kr_files(self, game, log):
        placed = []
        for item in self.adds:
            src = _safe(self.payload_root, item['src'])
            dst = _safe(game, item['path'])
            if not src.is_file() or src.stat().st_size != item['size'] or file_sha256(src) != item['sha256']:
                raise PatchError('설치 자료의 확인값이 다릅니다: ' + item['src'])
            if dst.is_file() and dst.stat().st_size == item['size'] and file_sha256(dst) == item['sha256']:
                continue
            self._keep_aside(game, item, log)
            dst.parent.mkdir(parents=True, exist_ok=True)
            temp = _spare(dst)
            _copy_new(src, temp)
            if temp.stat().st_size != item['size'] or file_sha256(temp) != item['sha256']:
                _drop(temp)
                raise PatchError('한국어 파일 복사 확인에 실패했습니다: ' + item['path'])
            try:
                os.replace(temp, dst)
            except OSError:
                _drop(temp)
                raise
            placed.append(item['path'])
        if placed:
            log('한국어 파일을 넣었습니다: ' + ', '.join(Path(p).name for p in placed))
        return placed

    def _remove_kr_files(self, game, log):
        for item in self.adds:
            dst = _safe(game, item['path'])
            if dst.is_file():
                if file_sha256(dst) == item['sha256']:
                    dst.unlink()
                else:
                    log('사용자가 바꾼 파일은 남겼습니다: ' + item['path'])
        folder = _safe(game, KR_DIR)
        try:
            folder.rmdir()
        except OSError:
            pass

    @staticmethod
    def _revert_plan(record, chunks):
        size = record['size_before']
        ranges = record['ranges']
        if not ranges or len(ranges) != len(chunks):
            raise PatchError('되돌리기 백업의 범위 수와 자료 수가 다릅니다.')
        plan = []
        for row, piece in zip(ranges, chunks):
            offset, length = row['offset'], row['length']
            if (type(offset) is not int or type(length) is not int or offset < 0
                    or length <= 0 or length != len(piece) or offset + length > size
                    or hashlib.sha256(piece).hexdigest() != row['sha256_old']):
                raise PatchError('되돌리기 백업의 범위 또는 내용이 올바르지 않습니다.')
            plan.append((offset, piece))
        plan.sort(key=lambda entry: entry[0])
        if any(a + len(piece) > b for (a, piece), (b, _) in zip(plan, plan[1:])):
            raise PatchError('되돌리기 백업의 범위가 겹칩니다.')
        return plan

    @staticmethod
    def _revert_hashes(handle, plan, size, current_size):
        """한 번 읽어 현재 파일과 되돌린 결과의 전체 해시를 같이 계산한다."""
        current, restored = hashlib.sha256(), hashlib.sha256()
        saved = []
        handle.seek(0)

        def unchanged(count):
            while count:
                block = handle.read(min(count, 4 * 1024 * 1024))
                if not block:
                    raise PatchError('되돌리기 중 파일 길이가 바뀌었습니다.')
                current.update(block)
                restored.update(block)
                count -= len(block)

        for offset, piece in plan:
            unchanged(offset - handle.tell())
            old = handle.read(len(piece))
            if len(old) != len(piece):
                raise PatchError('되돌리기 전에 백업 범위를 다 읽지 못했습니다.')
            current.update(old)
            restored.update(piece)
            saved.append(old)
        unchanged(size - handle.tell())
        tail = handle.read(current_size - size)
        if len(tail) != current_size - size or handle.read(1):
            raise PatchError('되돌리기 중 파일 길이가 바뀌었습니다.')
        current.update(tail)
        return current.hexdigest(), restored.hexdigest(), saved, tail

    @staticmethod
    def _write_revert(handle, plan, size):
        for offset, piece in plan:
            handle.seek(offset)
            if handle.write(piece) != len(piece):
                raise OSError('되돌리기 범위를 끝까지 쓰지 못했습니다.')
        handle.truncate(size)
        handle.flush()
        os.fsync(handle.fileno())

    def _revert_ranges(self, pck, record, chunks, log, *, allow_partial=False):
        pck = Path(pck)
        size = record['size_before']
        expected = record['sha256_before']
        appended = record.get('appended', 0)
        if type(appended) is not int or appended < 0:
            raise PatchError('되돌리기 백업의 덧붙임 크기가 올바르지 않습니다.')
        plan = self._revert_plan(record, chunks)
        journal = _safe(self._backup_root(pck.parent), 'pck-revert.json')
        identity = [size, expected, appended, [[offset, hashlib.sha256(piece).hexdigest()] for offset, piece in plan]]
        pending = None
        if journal.exists():
            pending = json.loads(journal.read_text(encoding='utf-8'))
            if pending.get('plan') != identity:
                raise PatchError('남은 되돌리기 작업 기록이 현재 백업과 다릅니다.')
        log('[진행 20%] 되돌린 결과의 전체 확인값을 먼저 계산합니다')
        with pck.open('r+b') as handle:
            original_stat = os.fstat(handle.fileno())
            current_size = original_stat.st_size
            if not size <= current_size <= size + appended:
                raise PatchError('Defilade.pck 가 백업할 때와 크기가 다릅니다.')
            current, restored, saved, tail = self._revert_hashes(handle, plan, size, current_size)
            if restored != expected:
                raise PatchError('되돌릴 결과가 원본과 다릅니다. Defilade.pck 를 바꾸지 않았습니다.')
            if current == expected:
                if pending is not None:
                    journal.unlink()
                return
            if pending is None:
                hashes = {r['offset']: (r['sha256_old'], r['sha256_new']) for r in record['ranges']}
                observed = [hashlib.sha256(piece).hexdigest() for piece in saved]
                known = (observed == [hashes[o][1] for o, _ in plan]
                         or (len(tail) == appended and appended and observed == [hashes[o][0] for o, _ in plan]))
                if not known and not allow_partial:
                    raise PatchError('Defilade.pck 가 이 런처가 고친 상태가 아닙니다.')
            else:
                log('이전 되돌리기 작업 기록을 확인해 원본 복구를 이어갑니다.')
            latest = pck.stat()
            if ((latest.st_dev, latest.st_ino, latest.st_size, latest.st_mtime_ns)
                    != (original_stat.st_dev, original_stat.st_ino, current_size, original_stat.st_mtime_ns)):
                raise PatchError('전체 확인 뒤 Defilade.pck 가 바뀌어 작업을 멈췄습니다.')
            if pending is None:
                _atomic_json(journal, {'plan': identity, 'sha256': current, 'size': current_size,
                                      'ranges': [piece.hex() for piece in saved], 'tail': tail.hex()})
            try:
                self._write_revert(handle, plan, size)
                log('[진행 40%] 되돌린 파일의 전체 확인값을 확인합니다')
                if file_sha256(pck) != expected:
                    raise PatchError('되돌린 pck 가 원본과 다릅니다.')
            except Exception:
                if pending is None:
                    undo = [(offset, piece) for (offset, _), piece in zip(plan, saved)]
                    self._write_revert(handle, [*undo, (size, tail)], current_size)
                    if file_sha256(pck) == current:
                        journal.unlink()
                raise
        journal.unlink()

    def _stale_backup(self, game, spec, log):
        """다른 빌드(게임 업데이트 전)의 백업이 남아 있으면 지우지 않고 이름을 바꿔 비켜 둔다."""
        root = self._backup_root(game)
        if not (root / 'backup.json').is_file() or self._backup(game, spec) is not None:
            return
        try:
            old = json.loads((root / 'backup.json').read_text(encoding='utf-8')).get('steam_build', 'old')
        except (OSError, ValueError):
            old = 'old'
        aside = root.parent / f'{BACKUP_SUB}.b{old}_{datetime.now():%Y%m%d%H%M%S}'
        os.replace(root, aside)
        log(f'이전 빌드의 백업을 {aside.name} 로 비켜 두었습니다(지우지 않음).')

    def install(self, game, log, ask=None):
        self.check_engine()
        with _operation_lock(game):
            game = Path(game)
            pck = game / PCK_NAME
            if _safe(self._backup_root(game), 'pck-revert.json').exists():
                raise PatchError('끝나지 않은 되돌리기 작업이 있습니다. [원래대로 되돌리기]를 먼저 눌러 주세요.')
            check = _preflight(game)
            spec = self.specs[check['build_id']]
            log(f'[진행 5%] 게임 파일 확인(Steam 빌드 {spec["build"]})')
            state, version, found = self._pck_state(game, spec)
            if state == 'missing':
                raise PatchError('Defilade.exe 또는 Defilade.pck 가 없습니다. Steam에서 게임 파일 무결성을 검사해 주세요.')
            if state == 'patched':
                placed, hold = self._put_kr_files(game, log), []
                net = self._install_net(game, spec, log, genuine=True, hold=hold)
                if net is not None and net.get('failed'):      # 새 판 기록을 쓰지 않는다: 전에 넣은 것이 그대로 있다
                    raise PatchError('이 판의 업데이트 안전망' + ('(DefiladeSE 용 모드)' if self._net_state(game, spec)['se'] else '') + '을 넣지 못했습니다: '
                                     + net['reason'] + ('' if net['left'] else ' 전에 설치한 한글패치와 설치 기록은 그대로입니다.'))
                st = self._net_state(game, spec)
                try:
                    self._write_receipt(game, spec, net)
                except Exception as e:
                    left = self._undo_held(hold)
                    raise PatchError('설치 기록을 쓰지 못했습니다: ' + say(e) + ' ' + (left or '작업 전 상태로 되돌렸습니다')
                                     + ('(한국어 파일은 이 판 것으로 바꿔 둠).' if placed else '.')) from e
                for close, _ in hold:
                    close()
                if self.net is None or st['state'] == 'on':
                    log('[진행 100%] 이미 설치되어 있습니다(한국어 파일 확인 완료).')
                else:
                    log('[진행 100%] 한글패치는 설치되어 있지만 업데이트 안전망은 넣지 않았습니다. ' + st['text'])
                return
            if state == 'unknown' or found is None or spec['build'] not in self._files_builds(game):
                raise PatchError(f'지원 원본과 다른 게임 파일입니다. 이 패치는 Defilade Steam 빌드 {builds_text()} 용입니다. '
                                 'Steam에서 게임 파일 무결성을 검사한 뒤 다시 시도해 주세요.')
            if state == 'other_patch':
                backup = self._backup(game, spec)
                if backup is None:
                    raise PatchError('이전 버전 한글패치가 적용되어 있지만 되돌릴 원본 백업이 없습니다. Steam에서 게임 파일 무결성을 검사해 주세요.')
                log(f'[진행 8%] 이전 버전 한글패치({version or "이전 판"})를 먼저 되돌립니다')
                self._revert_ranges(pck, *backup, log)
            log('[진행 10%] pck 전체 확인값 계산 중(수십 초 걸릴 수 있습니다)')
            before = file_sha256(pck, lambda r: log(f'[진행 {10 + int(r * 30)}%] pck 확인 중'))
            if before != spec['pck_sha']:
                raise PatchError('Defilade.pck 가 지원 원본과 다릅니다(SHA-256 불일치). Steam에서 게임 파일 무결성을 검사해 주세요.')
            log('[진행 42%] Steam 정품 확인')
            self._genuine(game, log)
            log('[진행 50%] 바꿀 부분 만들기(이 PC 의 게임 파일에서)')
            spans, notes, _ = compute(game, build=spec['build'])
            if spans_record(spans) != spec['ranges'] or append_record(spans, spec['pck_size']) != spec['append']:
                raise PatchError('이 PC 에서 만든 바뀐 부분이 빌드 때 확인한 값과 다릅니다. 설치하지 않았습니다.')
            tail = append_bytes(spans, spec['pck_size'])
            self._stale_backup(game, spec, log)
            root = self._backup_root(game)
            backup = self._backup(game, spec)
            if backup is not None and (backup[0].get('ranges') != spec['ranges']
                                       or int(backup[0].get('appended', 0)) != spec['append']['length']):
                # 이전 판(예: v1.0)의 백업. 위에서 pck 전체 SHA-256 이 원본임을 확인했으므로 이 판의 범위로 새로 만든다.
                log('[진행 55%] 이전 판의 백업을 이 판의 범위로 새로 만듭니다(게임 파일은 원본 확인 완료)')
                backup = None
            if backup is None:
                root.mkdir(parents=True, exist_ok=True)
                temp = _spare(root / 'ranges.bin')
                with temp.open('xb') as f:
                    for _, old, _ in spans:
                        f.write(old)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(temp, root / 'ranges.bin')
                _atomic_json(root / 'backup.json', {'pck': PCK_NAME, 'steam_build': spec['build'], 'size_before': spec['pck_size'],
                                                    'sha256_before': spec['pck_sha'], 'ranges': spec['ranges'],
                                                    'appended': spec['append']['length'],
                                                    'resources': notes, 'patch_version': self.version,
                                                    'created_at': datetime.now().isoformat(timespec='seconds')})
                backup = self._backup(game, spec)
                if backup is None:
                    raise PatchError('원본 백업 확인에 실패했습니다.')
                log('[진행 58%] 바뀔 부분의 원본을 백업했습니다: ' + str(root))
            self._put_kr_files(game, log)
            written, hold = False, []
            try:
                if _preflight(game)['build_id'] != spec['build']:
                    raise PatchError('설치 중 Steam 빌드가 바뀌었습니다.')
                with pck.open('r+b') as f:
                    if f.seek(0, os.SEEK_END) != spec['pck_size']:
                        raise PatchError('쓰기 직전 게임 파일 크기가 바뀌었습니다.')
                    for offset, old, new in spans:
                        if not old:
                            continue
                        f.seek(offset)
                        if f.read(len(old)) != old:
                            raise PatchError('쓰기 직전 원본이 바뀌었습니다.')
                    written = True
                    if tail:   # 덧붙일 스크립트를 먼저(끝에), 그다음 같은 자리 범위(파일 목록은 마지막 쪽)
                        f.seek(spec['pck_size'])
                        f.write(tail)
                    for offset, old, new in spans:
                        if not old:
                            continue
                        f.seek(offset)
                        f.write(new)
                    f.flush()
                    os.fsync(f.fileno())
                log('[진행 65%] 고친 부분을 썼습니다. 다시 읽어 확인합니다')
                self._read_back(game, spec)
                after = file_sha256(pck, lambda r: log(f'[진행 {66 + int(r * 30)}%] 결과 확인 중'))
                if after != spec['patched']:
                    raise PatchError('설치 결과 확인값이 기대와 다릅니다.')
                net = self._install_net(game, spec, log, hold=hold)   # 안전망 실패는 _install_net 이 스스로 되돌리고 알림만(예외 없음)
                st = self._net_state(game, spec)
                self._write_receipt(game, spec, net)      # 맨 마지막: 여기서 실패하면 안전망까지 함께 되돌린다
            except Exception as e:
                left = self._undo_held(hold)
                if written:
                    self._revert_ranges(pck, *self._backup(game, spec), log, allow_partial=True)
                    if file_sha256(pck) != spec['pck_sha']:
                        raise PatchError('원상 복구 확인에 실패했습니다. 백업을 보존했습니다. Steam 무결성 검사를 해 주세요.' + (' ' + left if left else '')) from e
                if _sha_or_empty(game / SENTRY_DLL) in self._proxies() or self._mod_here(game):
                    log('업데이트 안전망이 함께 쓰는 한국어 파일은 남겼습니다.')   # 안전망이 켜진 채 다시 설치하다 실패: 글꼴을 지우면 안전망이 꺼짐
                else:
                    self._remove_kr_files(game, log)
                if left:
                    raise PatchError('설치 실패: ' + say(e) + ' Defilade.pck 는 원본입니다. 업데이트 안전망: ' + left + '.') from e
                raise PatchError('설치 실패, 원본을 복구했습니다: ' + say(e)) from e
            for close, _ in hold:
                close()
            on = self.net is None or st['state'] == 'on'
            log('[진행 100%] 한글패치를 설치했습니다. ' + (PLAY_NOTE if on else PICK_NOTE + (' ' + st['text'] if st['tell'] else '')))

    def _read_back(self, game, spec):
        """[공개하지 않음] 고친 스크립트를 pck 에서 다시 읽어 크기·SHA-256 을 확인하는 부분."""
        raise PatchError(NOT_PUBLIC)

    def _write_receipt(self, game, spec, net=None):
        record = {'phase': 'installed', 'patch_version': self.version, 'manifest_sha256': self.manifest_hash,
                  'steam_build': spec['build'], 'pck_patch': True, 'updated_at': datetime.now().isoformat(timespec='seconds')}
        if net is not None:
            record['net'] = net   # v1.5 업데이트 안전망: 대리 DLL·원래 DLL 보존본·덧씌움과 함께 쓰는 파일(소유 기록)
        _atomic_json(self._backup_root(game) / 'receipt.json', record)

    def restore(self, game, log):
        """되돌리기 = pck 원본 바이트 되쓰기 + 업데이트 안전망 걷기(원래 Sentry DLL 이름 복원·덧씌움 제거) + 한국어 파일 제거.
        게임 업데이트로 pck 가 이미 새 원본이면(백업과 맞지 않음) 안전망이 있을 때만 pck 는 그대로 두고 안전망만 걷는다."""
        with _operation_lock(game):
            game = Path(game)
            pck = game / PCK_NAME
            if game_running():
                raise PatchError('Defilade가 실행 중입니다. 게임을 완전히 종료해 주세요.')
            net_present = self.net is not None and self._net_state(game)['present']
            pending_revert = _safe(self._backup_root(game), 'pck-revert.json').exists()
            if not pending_revert and self.install_mode(game) == 'net_only':
                # v1.5.6: 안전망만 설치한 상태(새 게임 빌드). 남은 옛 빌드 백업으로 새 pck 를 되쓰지 않도록 pck 복구는 부르지 않는다
                pck_note = 'Defilade.pck 는 안전망만 설치한 상태라 건드리지 않았습니다.'
            else:
                pck_note = self._restore_pck(game, pck, log, soft=net_present)
            did, again = pck_note or 'Defilade.pck 는 원본으로 되돌렸습니다.', ' [원래대로 되돌리기]를 다시 누르면 남은 것을 마저 되돌립니다.'
            try:
                problems = self._remove_net(game, log)
                if problems and not self._net_state(game)['present']:
                    self._remove_kr_files(game, log)
            except Exception as e:
                raise PatchError(did + ' 하지만 업데이트 안전망은 다 걷지 못했습니다: ' + say(e) + again) from e
            if problems:      # 되돌리지 못한 것이 있으면 「되돌림」으로 적지 않고 기록·보존본을 남긴다
                raise PatchError(did + ' 하지만 업데이트 안전망은 다 걷지 못했습니다: ' + ' '.join(problems)
                                 + (again if _sha_or_empty(game / SENTRY_KEEP) in sentry_origs() else ''))
            try:
                self._remove_kr_files(game, log)
                _atomic_json(self._backup_root(game) / 'receipt.json', {'phase': 'restored', 'updated_at': datetime.now().isoformat(timespec='seconds')})
            except OSError as e:
                raise PatchError(did + ' 업데이트 안전망도 걷었습니다. 하지만 한국어 파일이나 설치 기록을 정리하지 못했습니다: ' + say(e)) from e
            if pck_note:
                log('[진행 100%] 업데이트 안전망을 걷었습니다. ' + pck_note)
            else:
                log('[진행 100%] 원본으로 되돌렸습니다(pck SHA-256 원본과 같음' + (', 원래 Sentry DLL 이름 복원' if net_present else '') + ').')

    def can_reinstall(self, game, st=None):
        """다시 설치하기(v1.5.5): 이 판이 이미 설치되어(패치됨·한국어 파일 있음) 원본 백업이 있을 때만."""
        st = st or self.inspect(game)
        return st.get('state') == 'patched' and bool(st.get('kr_files')) and bool(st.get('backup_ok'))

    def reinstall(self, game, log, ask=None):
        """다시 설치하기(v1.5.5): 이 판이 설치된 상태에서 같은 판을 처음부터 다시 설치한다.
        Steam 설치 상태·정품을 먼저 확인한 뒤(실패하면 아무것도 바꾸지 않음) 백업 원본으로 되돌리고(pck 원본 SHA-256 확인),
        깨끗한 설치와 같은 순서로 다시 설치한다. 다시 설치가 실패하면 install 이 원본으로 복구하므로 게임은 원본 상태로 남는다."""
        self.check_engine()                 # 되돌린 뒤에 엔진이 없어 멈추는 일이 없게 맨 먼저
        game = Path(game)
        if game_running():
            raise PatchError('Defilade가 실행 중입니다. 게임을 완전히 종료해 주세요.')
        if not self.can_reinstall(game):
            raise PatchError('다시 설치하기는 이 판의 한글패치가 설치되어 있고 원본 백업이 있을 때만 쓸 수 있습니다.')
        log('[진행 2%] 다시 설치하기: Steam 설치 상태와 정품을 먼저 확인합니다')
        self.verify_genuine(game, log)
        log('[진행 5%] 백업해 둔 원본으로 먼저 되돌립니다')
        self.restore(game, lambda m: log(_rescale(m, 5, 45)))
        if self._pck_state(game)[0] != 'original':
            raise PatchError('되돌린 게임 파일이 원본으로 확인되지 않아 다시 설치를 멈췄습니다. Steam에서 게임 파일 무결성을 검사해 주세요.')
        log('[진행 45%] 원본으로 되돌렸습니다. 같은 판을 다시 설치합니다')
        try:
            self.install(game, lambda m: log(_rescale(m, 45, 100)), ask)
        except PatchError as e:
            clean = self._pck_state(game)[0] == 'original' and not (self.net is not None and self._net_state(game)['present'])
            raise PatchError('다시 설치하지 못했습니다. ' + ('게임은 원본 상태입니다(다시 [패치 설치하기]를 눌러 주세요): ' if clean else '') + str(e)) from e

    def _restore_pck(self, game, pck, log, soft=False):
        """pck 를 백업 원본으로. soft(안전망만 걷을 수 있음)면 되돌릴 수 없는 pck 는 그대로 두고 그 이유를 돌려준다. 되돌렸으면 ''."""
        def stop(message):
            if soft:
                return message + ' Defilade.pck 는 그대로 두었습니다(게임 업데이트로 새 파일이면 정상).'
            raise PatchError(message + ' Steam에서 게임 파일 무결성을 검사해 주세요.')
        backup = self._backup(game)
        if backup is None:
            if soft and not _safe(self._backup_root(game), 'pck-revert.json').exists():
                return 'Defilade.pck 원본 백업이 없어(게임 업데이트로 새 파일이면 정상) pck 는 그대로 두었습니다.'
            raise PatchError('검증된 원본 백업이 없습니다. Steam에서 게임 파일 무결성을 검사하면 원본으로 돌아갑니다.')
        record, chunks = backup
        try:
            self._revert_ranges(pck, record, chunks, log)
        except (PatchError, FileNotFoundError) as exc:
            if soft and not _safe(self._backup_root(game), 'pck-revert.json').exists():
                return stop(str(exc))
            raise
        return ''


def _rescale(msg, lo, hi):
    """다시 설치하기: 되돌리기·설치 단계의 「[진행 N%]」 를 전체 lo~hi% 구간으로 바꿔 적는다(진행 막대가 100% 에서 멈추지 않게)."""
    return re.sub(r'\[진행\s+(\d{1,3})%\]', lambda m: f'[진행 {lo + (hi - lo) * min(100, int(m.group(1))) // 100}%]', str(msg))


def reinstall(game, log, ask=None):
    return _backend().reinstall(game, log, ask)


def install_net_only(game, log, ask=None):
    return _backend().install_net_only(game, log, ask)


def net_only_check(game, build):
    return _backend().net_only_check(game, build)


def _backend():
    return Backend(resource_path('payload/manifest.json'), resource_path('payload'))


def inspect(game, log=None):
    return _backend().inspect(game)


def installed_info(game):
    return _backend().installed_info(game)


def install(game, log, ask=None):
    return _backend().install(game, log, ask)


def restore(game, log):
    return _backend().restore(game, log)


def import_backup(game, source, log):
    raise PatchError('Defilade 런처는 원본 파일 전체를 백업하지 않아 이 기능이 필요 없습니다. 되돌리기가 안 되면 Steam 무결성 검사를 이용해 주세요.')


def verify_genuine(game, log):
    return _backend().verify_genuine(game, log)


def sync_record(game, log=None):
    return False


def window_info():
    """창에 보일 값만(엔진·Backend 를 부르지 않음). 설치 결과 확인값은 짐에서 읽되 못 읽으면 빈칸 — 이유는 prepare() 가 알린다."""
    try:
        builds = json.loads(resource_path('payload/manifest.json').read_text(encoding='utf-8-sig'))['builds']
        patched = str(builds[STEAM_BUILD]['patched_pck_sha256'])
    except Exception:   # noqa: BLE001
        patched = ''
    return {'game_version': GAME_VERSION, 'steam_build': STEAM_BUILD, 'supported_builds': list(SUPPORTED_BUILDS),
            'builds_text': builds_text(), 'original_sha256': BUILDS[STEAM_BUILD]['pck_sha'], 'patched_sha256': patched}


def manifest_info():
    backend = _backend()
    main = backend.specs[STEAM_BUILD]
    return {'game_version': GAME_VERSION, 'steam_build': STEAM_BUILD, 'supported_builds': list(SUPPORTED_BUILDS),
            'builds_text': builds_text(), 'original_sha256': main['pck_sha'], 'patched_sha256': main['patched'],
            'builds': {b: {'game_version': s['game_version'], 'original_sha256': s['pck_sha'], 'patched_sha256': s['patched']}
                       for b, s in backend.specs.items()}}


def selftest(log_path=None, *unused):
    result = {'manifest': False, 'payload': False, 'engine': False}
    try:
        backend = _backend()
        result['manifest'] = True
        result['payload'] = all(_safe(backend.payload_root, item['src']).is_file() for item in backend.adds)
        result['net'] = backend.net is not None and all(
            _safe(backend.payload_root, backend.net[k]['src']).stat().st_size == backend.net[k]['size'] for k in ('dll', 'overlay')) and all(
            _safe(backend.payload_root, i['src']).stat().st_size == i['size'] for i in backend.mod) and len(backend.mod) == len(MOD_FILES)
        # [공개하지 않음] 설치 엔진 확인. 공개본에는 엔진이 없어 언제나 실패로 적는다.
        ready = prepare()
        result['ready'] = ready['ok']
        if not ready['ok']:
            result['error'] = ready['detail']
    except Exception as e:   # noqa: BLE001
        result['error'] = str(e)
    if log_path:
        _atomic_json(Path(log_path), result)
    return 0 if all(v is True for k, v in result.items() if k != 'error') and 'error' not in result else 1
