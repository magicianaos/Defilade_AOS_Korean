"""런처 자기 업데이트 (여러 런처 공통: GitHub 우선 + 한 번 누르기 교체 마무리).

흐름
  켤 때 뒤 스레드에서 최신 릴리즈를 조회한다 — game_release_source(slug, repo):
    GitHub releases/latest 를 먼저(최대 3초) → GitHub 접속 실패·403/429·5xx·응답을 읽을 수 없을 때만 홈페이지 목록(kr-aos.win/hub/catalog.json).
    정상 GitHub 응답(같은 판·하위판·404·자산 누락)은 목록으로 덮지 않고 조용히 끝낸다. 전체 5초 마감을 같이 쓰고 늦은 응답은 버린다.
    저장소별 결과를 15분 캐시하고, 403/429 는 Retry-After / X-RateLimit-Reset 까지 다시 부르지 않는다.
  → 지금보다 높은 정식 버전이면 화면 위쪽에 「새 버전 vX.Y.Z가 있습니다 [업데이트]」
  → 사용자가 [업데이트]를 누르면 exe 와 SHA256.txt 를 받고(무진행 제한 + 전체 10분 상한, 진행률·취소), 크기·sha256 이 모두 맞을 때만 다음 단계
  → 새 exe 를 「--finish-update <옛 경로> <pid> --handoff <표>」로 실행하고, 새 exe 가 「준비됨」을 알린 뒤에만 옛 런처를 닫는다
  → 새 exe 가 옛 프로세스 종료를 기다린 뒤 옛 exe 를 .old 로 복사해 두고, 같은 이름으로 한 번에 바꿔 끼운 뒤 다시 켠다.
    다시 켠 런처는 창이 실제로 뜬 뒤(SelfUpdater.start_check 또는 confirm_started) 「시작됨」을 알린다.
    알리면 성공·확인됨 기록, 알리기 전에 꺼지면 .old 로 되돌리고 원래 런처를 다시 켠다. 끝까지 알리지 않고 살아만 있으면 「미확인」으로 따로 기록한다.
  → 업데이트 전에 우리 패치가 깔려 있었으면 옛 런처가 인계 기록(handoff/resume-<slug>.json)에 남기고,
    다시 켠 새 런처가 평소와 같은 확인(정품·원본 해시·게임 버전·게임 실행 중)을 거쳐 패치 설치를 이어간다(SelfUpdater.resume_install).
  → (첫 전환) 교체 마무리(새 exe)도 바꿔 끼우기에 성공하면 「방금 업데이트로 바뀜」 표시(handoff/updated-<slug>.json)를
    직접 남긴다. 인계 기록을 못 적는 옛 공개판에서 처음 올라와도, 다시 켠 새 런처가 이 표시 + 자기 상태 확인(이 판·이전 판 패치가
    깔려 있음)으로 같은 설치를 이어간다. 원본 그대로면 하지 않는다. 옛 런처 기록이 있으면 그쪽이 우선이고, 둘 다 있어도 한 번만.

원칙
  * 사용자가 버튼을 누르기 전에는 아무것도 받거나 바꾸지 않는다(자동 몰래 교체 금지).
  * 허용 주소(ALLOWED_HOSTS) 밖으로는 요청도 리다이렉트도 따라가지 않는다.
  * 네트워크·다운로드·해시는 이 모듈의 뒤 스레드에서만 한다. 화면 스레드는 state() 만 읽는다.
  * 옛 런처가 넘기는 「--finish-update <옛 경로> <pid>」(인계 표 없음) 형식도 계속 받는다.
"""
from __future__ import annotations

import email.utils
import hashlib
import hmac
import http.client
import json
import mmap
import os
import re
import secrets
import shutil
import struct
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import zlib
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from urllib.parse import quote, urlsplit

ALLOWED_HOSTS = ('api.github.com', 'github.com', 'objects.githubusercontent.com',
                 'release-assets.githubusercontent.com', 'kr-aos.win')
CHECK_TIMEOUT = 5.0                 # 조회 전체 마감(초). GitHub 와 홈페이지 목록이 나눠 쓴다
GITHUB_BUDGET = 3.0                 # 그중 GitHub 가 쓸 수 있는 최대 시간(초)
CACHE_TTL = 15 * 60                 # 저장소별 조회 결과 캐시(초)
BACKOFF = 60                        # 접속 실패·5xx·응답 깨짐 뒤 GitHub 를 다시 부르지 않는 시간(초)
RATE_LIMIT_DEFAULT = 15 * 60        # 403/429 인데 다시 불러도 되는 시각을 알려 주지 않을 때(초)
RATE_LIMIT_MAX = 60 * 60            # 서버가 알려 준 대기 시간의 상한(초)
DOWNLOAD_TOTAL = 10 * 60            # exe 받기 전체 상한(초). 무진행 제한은 read_timeout(기본 5초)
HANDOFF_TIMEOUT = 60.0              # 새 exe 가 「준비됨」을 알릴 때까지 옛 런처가 기다리는 시간(초)
CONFIRM_TIMEOUT = 30.0              # 바꿔 끼운 런처가 「시작됨」을 알릴 때까지 기다리는 시간(초). 넘으면 「미확인」으로 기록
CONFIRM_GRACE = 180.0               # 그 뒤에도 살아 있으면 이때까지 더 지켜본다(오류 창을 닫고 꺼지면 되돌림). 끝까지 살아 있으면 미확인으로 둠
EXIT_GRACE = 3.0                    # 옛 런처의 exit_fn 이 멈춰도 이 시간 뒤 강제 종료(초)
RESUME_MAX_AGE = 60 * 60            # 인계 기록(패치 설치 이어가기)을 믿는 시간(초)
UPDATED_MAX_AGE = 60 * 60           # 「방금 업데이트로 바뀜」 표시(새 런처가 직접 남김, 첫 전환 자동 설치)를 믿는 시간(초)
PATCHED_STATES = ('patched', 'other_patch')      # 런처 상태(status) 중 「우리 패치가 깔려 있음」
TARGET_SPARE = 32 * 1024 * 1024     # 교체 전 런처 폴더 드라이브에 남겨 둘 여유(.new + .old 복사 + 이만큼)
MAX_JSON = 1_000_000
MAX_SUMS = 64 * 1024
MAX_EXE = 300 * 1024 * 1024
SUMS_NAMES = ('sha256.txt', 'sha256sums.txt')
FINISH_FLAG = '--finish-update'
BUNDLE_PART_MAX = 32 * 1024 * 1024   # 이전 런처 확인 때 묶음 항목 하나를 푸는 상한
HANDOFF_FLAG = '--handoff'
FROM_FLAG = '--from-version'            # (첫 전환) 옛 런처의 판. 기록용일 뿐이고, 없는 옛 형식도 그대로 받는다
CONFIRM_ENV = 'KR_AOS_UPDATE_CONFIRM'   # 바꿔 끼운 뒤 다시 켠 런처가 「시작됨」을 적을 파일
PROBE_ENV = 'KR_AOS_UPDATE_PROBE'       # 릴리즈 점검 도구 전용: 1 이면 다시 켠 런처가 「시작됨」만 적고 화면 없이 끝난다
SAFE_ASSET = re.compile(r'[A-Za-z0-9][A-Za-z0-9._\-]{0,150}\.exe')     # 홈페이지 목록을 만드는 쪽과 같은 이름 규칙
REPO_PART = re.compile(r'[A-Za-z0-9_.\-]+')
TOKEN = re.compile(r'[A-Za-z0-9\-]{8,64}')

MESSAGES = {
    'network': '인터넷 연결을 확인할 수 없습니다.',
    'timeout': '업데이트 확인이 제한 시간 안에 끝나지 않았습니다.',
    'rate_limit': '조회 횟수 제한에 걸렸습니다. 잠시 뒤 다시 시도해 주세요.',
    'http': '업데이트 서버가 응답하지 않았습니다.',
    'not_found': '공개된 정식 릴리즈가 아직 없습니다.',
    'bad_response': '업데이트 서버의 응답을 읽을 수 없습니다.',
    'host_blocked': '허용되지 않은 주소라 받지 않았습니다.',
    'no_asset': '새 버전의 파일 목록이 아직 준비되지 않았습니다.',
    'size_mismatch': '받은 파일의 크기가 맞지 않아 버렸습니다.',
    'hash_mismatch': '받은 파일의 확인값(sha256)이 맞지 않아 버렸습니다.',
    'hash_missing': '확인값 파일에 이 파일의 값이 없어 받지 않았습니다.',
    'interrupted': '받는 도중 연결이 끊겼습니다.',
    'stalled': '서버가 응답을 멈춰 받기를 중단했습니다.',
    'too_slow': '받는 시간이 너무 오래 걸려 멈췄습니다. 잠시 뒤 다시 시도해 주세요.',
    'cancelled': '업데이트를 취소했습니다.',
    'disk': '업데이트를 받을 저장 공간이 부족합니다.',
    'disk_target': '런처가 있는 드라이브의 저장 공간이 부족해 업데이트하지 못했습니다. 지금 런처는 그대로 쓸 수 있습니다.',
    'busy': '설치·되돌리기 중에는 업데이트할 수 없습니다. 작업이 끝난 뒤 다시 눌러 주세요.',
    'busy_other': '다른 런처 창이 이미 업데이트하고 있습니다.',
    'not_frozen': '런처 exe 로 실행할 때만 업데이트할 수 있습니다.',
    'launch': '새 런처를 실행하지 못했습니다.',
    'handoff': '새 런처가 준비되지 않아 업데이트를 멈췄습니다. 지금 런처는 그대로 쓸 수 있습니다.',
    'no_write': '런처가 있는 폴더에 파일을 쓸 수 없어 업데이트하지 못했습니다.',
}


class UpdateError(Exception):
    def __init__(self, code, detail='', *, status=None, retry_at=None):
        super().__init__(detail or MESSAGES.get(code, code))
        self.code = code
        self.status = status            # HTTP 상태 번호(있을 때)
        self.retry_at = retry_at        # 403/429: 다시 불러도 되는 시각(time.time() 기준)

    @property
    def user_text(self):
        return MESSAGES.get(self.code, str(self))


# ------------------------------------------------------------------ 버전 비교
_VER = re.compile(r'v?(\d+)\.(\d+)(?:\.(\d+))?(?:-([0-9A-Za-z][0-9A-Za-z.\-]*))?')


def parse_version(text):
    """'v2.2.10' → (2, 2, 10, 1, ()) / 'v2.2.10-test2' → (2, 2, 10, 0, ((1,'test'),(0,2))). 읽을 수 없으면 None.
    접미사(-test2 등)가 붙은 판은 같은 숫자의 정식판보다 낮다."""
    m = _VER.fullmatch(str(text or '').strip())
    if not m:
        return None
    pre = m.group(4)
    ident = tuple((0, int(t)) if t.isdigit() else (1, t.lower()) for t in re.findall(r'\d+|[A-Za-z]+', pre)) if pre else ()
    return (int(m.group(1)), int(m.group(2)), int(m.group(3) or 0), 0 if pre else 1, ident)


def is_official(text):
    key = parse_version(text)
    return bool(key) and key[3] == 1


def is_newer(candidate, current):
    a, b = parse_version(candidate), parse_version(current)
    return bool(a and b and a > b)


def josa_ga(text):
    """'v2.2.10' 뒤에 붙는 주격 조사. 숫자는 읽는 소리 기준(0 영, 1 일, 3 삼, 6 육, 7 칠, 8 팔 은 받침 있음)."""
    last = str(text or '')[-1:]
    if last.isdigit():
        return '이' if last in '013678' else '가'
    if '가' <= last <= '힣':
        return '이' if (ord(last) - 0xAC00) % 28 else '가'
    return '가'


# ------------------------------------------------------------------ 주소 허용 목록
@dataclass(frozen=True)
class UrlPolicy:
    hosts: tuple = ALLOWED_HOSTS
    schemes: tuple = ('https',)
    ports: tuple | None = (443,)     # None 이면 포트 제한 없음(시험용 가짜 서버 전용)

    def check(self, url):
        try:
            p = urlsplit(str(url))
            host, port = (p.hostname or '').lower(), p.port
        except ValueError:
            raise UpdateError('host_blocked') from None
        if (p.scheme not in self.schemes or host not in self.hosts or p.username or p.password
                or (self.ports is not None and port not in (None, *self.ports))):
            raise UpdateError('host_blocked', '허용되지 않은 주소: ' + host)
        return str(url)


class _Redirect(urllib.request.HTTPRedirectHandler):
    def __init__(self, policy):
        self.policy = policy

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        self.policy.check(newurl)           # 리다이렉트도 허용 주소만
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def retry_at_from_headers(headers, now=None):
    """403/429 응답 머리글에서 다시 불러도 되는 시각(time.time() 기준)을 읽는다.
    Retry-After(초 또는 HTTP 날짜) → X-RateLimit-Reset(유닉스 초) → 없으면 RATE_LIMIT_DEFAULT. 대기는 1초~RATE_LIMIT_MAX 로 자른다."""
    now = time.time() if now is None else now
    get = (lambda k: (headers.get(k) or '').strip()) if headers is not None else (lambda k: '')
    wait = None
    ra = get('Retry-After')
    if ra.isdigit():
        wait = int(ra)
    elif ra:
        try:
            wait = email.utils.parsedate_to_datetime(ra).timestamp() - now
        except (TypeError, ValueError, IndexError, OverflowError):
            wait = None
    if wait is None:
        reset = get('X-RateLimit-Reset')
        if reset.isdigit():
            wait = int(reset) - now
    if wait is None:
        wait = RATE_LIMIT_DEFAULT
    return now + min(max(wait, 1), RATE_LIMIT_MAX)


def _open(url, policy, timeout, user_agent, accept=None):
    policy.check(url)
    headers = {'User-Agent': user_agent}
    if accept:
        headers['Accept'] = accept
    opener = urllib.request.build_opener(_Redirect(policy))
    try:
        response = opener.open(urllib.request.Request(url, headers=headers), timeout=timeout)
    except urllib.error.HTTPError as e:
        status = e.code
        code = 'rate_limit' if status in (403, 429) else 'not_found' if status == 404 else 'http'   # 404: 정식 릴리즈가 아직 없는 저장소(베타만 있음)도 여기
        retry_at = retry_at_from_headers(e.headers) if code == 'rate_limit' else None
        try:
            e.close()
        except Exception:                                         # noqa: BLE001
            pass
        raise UpdateError(code, 'HTTP %s' % status, status=status, retry_at=retry_at) from None
    except UpdateError:
        raise
    except (urllib.error.URLError, OSError, http.client.HTTPException, ValueError) as e:
        raise UpdateError('network', str(e)[:120]) from None
    try:
        policy.check(response.geturl())
    except UpdateError:
        response.close()
        raise
    return response


def fetch_bytes(url, policy, max_bytes, total_timeout, user_agent, accept=None):
    """작은 응답(JSON·확인값 파일)을 total_timeout 안에 읽는다. 크기 상한을 넘으면 버린다.
    read1 로 받은 만큼 바로 돌아와 매번 마감을 본다(바이트를 조금씩 흘려 보내는 서버가 마감을 늦추지 못하게)."""
    deadline = time.monotonic() + total_timeout
    response = _open(url, policy, max(0.05, total_timeout), user_agent, accept)
    chunks, total = [], 0
    reader = getattr(response, 'read1', None) or response.read
    with response:
        while True:
            if time.monotonic() > deadline:
                raise UpdateError('network', '제한 시간 초과')
            try:
                block = reader(65536)
            except (OSError, http.client.HTTPException) as e:
                raise UpdateError('network', str(e)[:120]) from None
            if not block:
                return b''.join(chunks)
            total += len(block)
            if total > max_bytes:
                raise UpdateError('bad_response', '응답이 너무 큽니다')
            chunks.append(block)


# ------------------------------------------------------------------ 릴리즈 정보와 출처
@dataclass
class Asset:
    name: str
    url: str
    size: int
    sha256: str = ''        # 출처가 해시를 직접 알려 주는 경우(허브 공개 목록). 있으면 SHA256.txt 를 따로 받지 않는다
    digest: str = ''        # GitHub 가 알려 주는 sha256(참고값). SHA256.txt 를 대신하지 않고, 있으면 그 값과 대조한다


@dataclass
class LatestRelease:
    tag: str
    prerelease: bool = False
    draft: bool = False
    assets: list = field(default_factory=list)
    page: str = ''
    origin: str = ''        # 어느 출처에서 왔나(github / catalog / github-cache)


def valid_repo(repo, owner=None):
    """'소유자/저장소' 형식인지. 각 칸은 영문·숫자·_.- 이고 '.'·'..' 는 안 된다. owner 를 주면 소유자도 같아야 한다."""
    parts = repo.split('/') if isinstance(repo, str) else []
    return (len(parts) == 2 and all(REPO_PART.fullmatch(x) and x not in ('.', '..') for x in parts)
            and (owner is None or parts[0] == owner))


def _digest(value):
    if isinstance(value, str) and value.startswith('sha256:') and re.fullmatch(r'[0-9a-fA-F]{64}', value[7:]):
        return value[7:].lower()
    return ''


def parse_release(data):
    if not isinstance(data, dict) or not isinstance(data.get('tag_name'), str):
        raise UpdateError('bad_response')
    assets = []
    for row in data.get('assets') or []:
        if not isinstance(row, dict):
            continue
        if 'state' in row and row.get('state') != 'uploaded':
            continue                                              # 아직 올리는 중이거나 깨진 자산
        size = row.get('size')
        if isinstance(row.get('name'), str) and isinstance(row.get('browser_download_url'), str) \
                and isinstance(size, int) and not isinstance(size, bool):
            assets.append(Asset(row['name'], row['browser_download_url'], size, digest=_digest(row.get('digest'))))
    return LatestRelease(tag=data['tag_name'].strip()[:60], prerelease=bool(data.get('prerelease')),
                         draft=bool(data.get('draft')), assets=assets, page=str(data.get('html_url') or '')[:300],
                         origin='github')


class ReleaseSource:
    """최신 릴리즈를 알려 주는 출처. fetch 는 LatestRelease 를 돌려주거나 UpdateError 를 낸다."""
    name = 'base'

    def fetch(self, policy, timeout, user_agent):
        raise NotImplementedError


class GitHubSource(ReleaseSource):
    name = 'github'

    def __init__(self, repo, api_base='https://api.github.com'):
        if not valid_repo(repo):
            raise ValueError('저장소 이름 형식이 아닙니다: %r' % (repo,))
        self.repo = repo
        self.url = '%s/repos/%s/releases/latest' % (api_base.rstrip('/'), repo)

    def fetch(self, policy, timeout, user_agent):
        raw = fetch_bytes(self.url, policy, MAX_JSON, timeout, user_agent, 'application/vnd.github+json')
        try:
            return parse_release(json.loads(raw.decode('utf-8-sig')))
        except ValueError:
            raise UpdateError('bad_response') from None


HUB_CATALOG_URL = 'https://kr-aos.win/hub/catalog.json'
OWNER = 'magicianaos'


class CatalogSource(ReleaseSource):
    """kr-aos.win 의 허브 공개 목록(/hub/catalog.json, schema 1)에서 한 게임의 최신 릴리즈(태그·exe 이름·크기·sha256)를 읽는다.
    game_release_source 에서는 GitHub 가 실패했을 때만 쓰는 예비 출처다.
    exe 주소는 목록의 repo·tag·자산 이름으로 만들며(허용 소유자 magicianaos 만), 받을 때 크기·sha256 을 목록 값과 대조한다.
    repo 를 주면 목록 행의 repo 가 정확히 같아야 한다. 행에 prerelease:false 가 명시돼 있지 않으면(옛 목록·베타) 후보로 내지 않는다."""
    name = 'catalog'

    def __init__(self, slug, url=HUB_CATALOG_URL, release_base='https://github.com', repo=None):
        if not re.fullmatch(r'[a-z0-9][a-z0-9-]*', slug or ''):
            raise ValueError('slug 형식이 아닙니다: %r' % (slug,))
        if repo is not None and not valid_repo(repo, OWNER):
            raise ValueError('허용된 저장소가 아닙니다: %r' % (repo,))
        self.slug, self.url, self.base, self.repo = slug, url, release_base.rstrip('/'), repo

    def fetch(self, policy, timeout, user_agent):
        raw = fetch_bytes(self.url, policy, 512 * 1024, timeout, user_agent)
        try:
            data = json.loads(raw.decode('utf-8-sig'))
            rows = data['games']
            if data.get('schema_version') != 1 or not isinstance(rows, list):
                raise ValueError('schema')
            row = next(r for r in rows if isinstance(r, dict) and r.get('slug') == self.slug)
        except (ValueError, KeyError, TypeError, StopIteration, UnicodeDecodeError):
            raise UpdateError('bad_response') from None
        repo, tag, asset, sha, size = (row.get('repo'), row.get('tag'), row.get('launcher_asset'), row.get('sha256'), row.get('size'))
        if (row.get('install_kind') != 'launcher_exe' or not valid_repo(repo, OWNER)
                or (self.repo is not None and repo != self.repo)
                or not isinstance(tag, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._\-]{0,59}', tag)
                or not isinstance(asset, str) or not SAFE_ASSET.fullmatch(asset)
                or not isinstance(sha, str) or not re.fullmatch(r'[0-9a-f]{64}', sha)
                or isinstance(size, bool) or not isinstance(size, int) or not 0 < size <= MAX_EXE):
            raise UpdateError('bad_response')
        url = '%s/%s/releases/download/%s/%s' % (self.base, repo, quote(tag, safe=''), quote(asset, safe=''))
        return LatestRelease(tag=tag, prerelease=row.get('prerelease') is not False, assets=[Asset(asset, url, size, sha)],
                             page='%s/%s/releases/tag/%s' % (self.base, repo, quote(tag, safe='')), origin='catalog')


class FallbackSource(ReleaseSource):
    """앞 출처가 실패(UpdateError)하면 다음 출처로 넘어간다. 게임 런처는 game_release_source 를 쓴다."""
    name = 'fallback'

    def __init__(self, *sources):
        self.sources = sources

    def fetch(self, policy, timeout, user_agent):
        error = UpdateError('network')
        for source in self.sources:
            try:
                return source.fetch(policy, timeout, user_agent)
            except UpdateError as e:
                error = e
        raise error


# ---- 마감이 있는 호출 + 같은 요청 합치기
class _Call:
    def __init__(self, fn):
        self.done = threading.Event()
        self.result = self.error = None

        def run():
            try:
                self.result = fn()
            except BaseException as e:                            # noqa: BLE001
                self.error = e
            finally:
                self.done.set()
        threading.Thread(target=run, name='update-fetch', daemon=True).start()


_INFLIGHT = {}
_INFLIGHT_LOCK = threading.Lock()


def _call_with_deadline(key, fn, budget):
    """fn 을 뒤 스레드에서 돌리고 budget 초까지만 기다린다. 늦게 온 응답은 이 호출의 결과로 쓰지 않는다.
    같은 key 의 요청이 아직 돌고 있으면 새로 시작하지 않고 그 요청을 기다린다(같은 저장소 중복 조회 금지)."""
    with _INFLIGHT_LOCK:
        call = _INFLIGHT.get(key)
        if call is None or call.done.is_set():                    # 끝난 채 남은 늦은 응답은 쓰지 않고 새로 묻는다
            call = _INFLIGHT[key] = _Call(fn)
    finished = call.done.wait(max(0.0, budget))
    if not finished:
        raise UpdateError('network', '제한 시간 초과')
    with _INFLIGHT_LOCK:
        if _INFLIGHT.get(key) is call:
            del _INFLIGHT[key]
    if call.error is not None:
        if isinstance(call.error, UpdateError):
            raise call.error
        raise UpdateError('network', repr(call.error)[:120])
    return call.result


def _wait_call(fn, budget, cancel=None):
    """fn 을 뒤 스레드에서 돌리고 budget 초까지만 기다린다(취소를 0.1초마다 본다). 늦은 결과는 버린다."""
    call = _Call(fn)
    end = time.monotonic() + max(0.0, budget)
    while not call.done.wait(min(0.1, max(0.0, end - time.monotonic()))):
        if cancel is not None and cancel.is_set():
            raise UpdateError('cancelled')
        if time.monotonic() >= end:
            raise UpdateError('network', '제한 시간 초과')
    if call.error is not None:
        if isinstance(call.error, UpdateError):
            raise call.error
        raise UpdateError('network', repr(call.error)[:120])
    return call.result


def _release_to_cache(release):
    return {'tag': release.tag, 'prerelease': release.prerelease, 'draft': release.draft, 'page': release.page,
            'assets': [{'name': a.name, 'url': a.url, 'size': a.size, 'digest': a.digest} for a in release.assets]}


def _release_from_cache(data):
    try:
        assets = [Asset(str(a['name']), str(a['url']), a['size'], digest=_digest('sha256:' + str(a.get('digest') or '')))
                  for a in data['assets'] if isinstance(a, dict) and isinstance(a.get('size'), int) and not isinstance(a.get('size'), bool)]
        if not isinstance(data['tag'], str):
            raise TypeError
        return LatestRelease(tag=data['tag'][:60], prerelease=bool(data.get('prerelease')), draft=bool(data.get('draft')),
                             assets=assets, page=str(data.get('page') or '')[:300], origin='github-cache')
    except (KeyError, TypeError, AttributeError):
        return None


class GitHubFirstSource(ReleaseSource):
    """GitHub releases/latest 를 먼저 보고, GitHub 에 닿지 못할 때(접속 실패·403/429·5xx·응답 깨짐)만 예비 출처(홈페이지 목록)를 본다.

    * 정상 GitHub 응답(200 이면 같은 판·하위판·자산 누락도, 404 정식 릴리즈 없음)은 예비 출처로 덮지 않는다.
    * 전체 마감(timeout, 기본 5초)을 같이 쓰고 GitHub 는 그중 최대 github_budget(3초). 늦은 응답은 버린다.
    * 저장소별 결과를 cache_dir 에 ttl(15분) 동안 저장해 같은 PC 의 중복 조회를 합친다.
      403/429 는 Retry-After / X-RateLimit-Reset 까지, 접속 실패·5xx·응답 깨짐은 BACKOFF 동안 GitHub 를 다시 부르지 않는다.
    cache_dir 가 None 이면 SelfUpdater 가 자기 업데이트 폴더 아래 cache 로 정해 준다(그 전에는 캐시 없이 동작)."""
    name = 'github_first'

    def __init__(self, github, catalog=None, *, cache_dir=None, github_budget=GITHUB_BUDGET, ttl=CACHE_TTL, backoff=BACKOFF):
        self.github, self.catalog = github, catalog
        self.sources = tuple(s for s in (github, catalog) if s is not None)
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self.github_budget, self.ttl, self.backoff = github_budget, ttl, backoff
        self.last_route = ''            # 마지막 조회가 어떻게 끝났나(기록·시험용)

    # ---- 캐시
    def _cache_path(self):
        if self.cache_dir is None:
            return None
        return self.cache_dir / ('github-%s.json' % re.sub(r'[^A-Za-z0-9_.\-]', '__', self.github.repo))

    def _read_cache(self):
        path = self._cache_path()
        if path is None:
            return {}
        try:
            if path.stat().st_size > MAX_JSON:
                return {}
            data = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return {}
        if not isinstance(data, dict) or data.get('v') != 1 or data.get('repo') != self.github.repo:
            return {}
        return data

    def _write_cache(self, **data):
        path = self._cache_path()
        if path is None:
            return
        data.update(v=1, repo=self.github.repo, checked=time.time())
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_name(path.name + '.%d.tmp' % os.getpid())
            tmp.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
            os.replace(tmp, path)
        except OSError:
            pass

    @staticmethod
    def _until(value, now, limit):
        return isinstance(value, (int, float)) and not isinstance(value, bool) and now < value <= now + limit + 60

    # ---- 조회
    def fetch(self, policy, timeout, user_agent):
        deadline = time.monotonic() + timeout
        now = time.time()
        cache = self._read_cache()
        checked = cache.get('checked')
        # 예전 조건(now - 60 <= checked)은 거꾸로라 60초 만에 풀렸다. 미래 시각(시계가 뒤로 감)은 60초까지만 봐준다
        fresh = (cache.get('kind') in ('release', 'not_found') and isinstance(checked, (int, float))
                 and not isinstance(checked, bool) and checked <= now + 60 and now - checked < self.ttl)
        if self._until(cache.get('blocked_until'), now, RATE_LIMIT_MAX):
            reason = 'rate_limit_wait'
        elif self._until(cache.get('backoff_until'), now, self.backoff):
            reason = 'backoff_wait'
        elif fresh and cache['kind'] == 'not_found':
            self.last_route = 'cache:not_found'
            raise UpdateError('not_found', 'HTTP 404 (15분 캐시)', status=404)
        elif fresh and _release_from_cache(cache.get('release') or {}) is not None:
            self.last_route = 'cache:release'
            return _release_from_cache(cache['release'])
        else:
            budget = max(0.05, min(self.github_budget, timeout * 0.6))       # 예비 출처 몫을 남긴다(기본 5초 중 3초)
            try:
                release = _call_with_deadline(('github', self.github.url),
                                              lambda: self.github.fetch(policy, budget, user_agent), budget)
            except UpdateError as e:
                if e.code == 'not_found':
                    self._write_cache(kind='not_found')
                    self.last_route = 'github:not_found'
                    raise
                if e.code == 'rate_limit':
                    self._write_cache(blocked_until=e.retry_at or now + RATE_LIMIT_DEFAULT)
                elif e.code in ('network', 'bad_response') or (e.code == 'http' and (e.status is None or 500 <= e.status <= 599)):
                    self._write_cache(backoff_until=now + self.backoff)
                else:                                             # 주소 차단·그 밖의 4xx: GitHub 의 정상 답으로 보고 조용히 끝
                    self.last_route = 'github:%s' % e.code
                    raise
                reason = e.code
            else:
                self._write_cache(kind='release', release=_release_to_cache(release))
                self.last_route = 'github:ok'
                return release
        remaining = deadline - time.monotonic()
        if self.catalog is None or remaining <= 0.05:
            self.last_route = 'github:%s (예비 없음)' % reason
            raise UpdateError('rate_limit' if reason.startswith('rate_limit') else 'network', 'GitHub 실패(%s), 예비 출처를 볼 시간 없음' % reason)
        self.last_route = 'catalog (GitHub %s)' % reason
        return _call_with_deadline(('catalog', self.catalog.url, self.catalog.slug),
                                   lambda: self.catalog.fetch(policy, remaining, user_agent), remaining)


def game_release_source(slug, repo, *, cache_dir=None, api_base='https://api.github.com', catalog_url=HUB_CATALOG_URL,
                        release_base='https://github.com'):
    """게임 런처가 쓰는 공통 출처: GitHub releases/latest 우선 → 실패할 때만 홈페이지 허브 목록.
    slug 는 허브 목록(/hub/catalog.json)의 slug, repo 는 'magicianaos/<저장소>'."""
    return GitHubFirstSource(GitHubSource(repo, api_base), CatalogSource(slug, catalog_url, release_base, repo=repo),
                             cache_dir=cache_dir)


def pick_assets(release, prefix=''):
    """exe 한 개와 SHA256.txt 한 개를 고른다. 없거나 exe 가 여러 개면 업데이트 대상이 아니다(zip 은 보지 않는다)."""
    exes = [a for a in release.assets if SAFE_ASSET.fullmatch(a.name) and a.name.startswith(prefix)]
    sums = [a for a in release.assets if a.name.lower() in SUMS_NAMES]
    if len(exes) == 1 and re.fullmatch(r'[0-9a-f]{64}', exes[0].sha256 or ''):
        return exes[0], None                         # 해시가 출처에 들어 있음(허브 공개 목록)
    if len(exes) != 1 or not sums:
        raise UpdateError('no_asset')
    sums.sort(key=lambda a: a.name.lower() != 'sha256.txt')        # 둘 다 있으면 표준 이름(SHA256.txt) 먼저
    return exes[0], sums[0]


def parse_sums(text, name):
    """확인값 파일에서 exe(name)의 (sha256, 크기 또는 None)을 읽는다. 두 형식을 모두 읽는다.
      형식 A (우리가 앞으로 내는 표준, sha256sum 방식):  <해시 64자>  <파일 이름>        — 한 줄, 여러 파일이면 여러 줄
      형식 B (옛 SHA256.txt):                               <파일 이름>  <N> bytes  줄 + 해시만 있는 줄
    B 는 이 exe 의 크기 줄이 있고 단독 해시가 정확히 하나일 때만 인정하고, 그 크기는 릴리즈 목록의 크기와 대조된다.
    이름 없이 해시 한 줄만 있는 파일도(해시가 정확히 하나, 다른 파일 줄 없음) 인정한다."""
    want = name.casefold()
    base = lambda t: re.split(r'[\\/]', t.strip())[-1].casefold()      # noqa: E731
    bare, sized, other_named = [], {}, False
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        m = re.fullmatch(r'([0-9a-fA-F]{64})\s+\*?(.+)', line)
        if m:
            if base(m.group(2)) == want:
                return m.group(1).lower(), None
            other_named = True
            continue
        if re.fullmatch(r'[0-9a-fA-F]{64}', line):
            bare.append(line.lower())
            continue
        m = re.fullmatch(r'(.+?)\s+(\d+)\s*bytes?', line, re.IGNORECASE)
        if m:
            sized[base(m.group(1))] = int(m.group(2))
    if len(set(bare)) == 1 and not other_named and (want in sized or not sized):
        return bare[0], sized.get(want)
    raise UpdateError('hash_missing')


def file_sha256(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda: f.read(4 * 1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


# ------------------------------------------------------------------ 잠금 파일(같은 PC 의 두 창·두 마무리 프로세스가 겹치지 않게)
class _FileLock:
    def __init__(self, path):
        self.path, self._f = Path(path), None

    def acquire(self):
        """잠금을 잡으면 True, 다른 프로세스·다른 창이 쥐고 있으면 False. 잠금 파일을 만들 수 없으면 막지 않는다(True)."""
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            f = open(self.path, 'a+b')
        except OSError:
            return True
        try:
            f.seek(0)
            if sys.platform == 'win32':
                import msvcrt
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            f.close()
            return False
        self._f = f
        return True

    def release(self):
        f, self._f = self._f, None
        if f is None:
            return
        try:
            f.seek(0)
            if sys.platform == 'win32':
                import msvcrt
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        finally:
            f.close()


def _read_json(path, limit=64 * 1024):
    try:
        p = Path(path)
        if p.stat().st_size > limit:
            return {}
        data = json.loads(p.read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_json(path, data):
    """임시 이름에 쓴 뒤 한 번에 바꿔 끼운다(읽는 쪽이 반쯤 쓴 파일을 보지 않게)."""
    try:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + '.%d.tmp' % os.getpid())
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
        os.replace(tmp, p)
        return True
    except OSError:
        return False


# ------------------------------------------------------------------ 받기
@dataclass
class Staged:
    path: Path
    sha256: str
    size: int
    version: str = ''


def default_updates_root():
    return Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'KR-AOS' / 'updates'


def probe_local_appdata():
    """릴리즈 점검 모드에서 LOCALAPPDATA가 설정됐으면 점검용 경로를 돌려준다."""
    value = os.environ.get('LOCALAPPDATA')
    return Path(value) if os.environ.get(PROBE_ENV) == '1' and value else None


def download_update(release, exe, sums, *, policy, dest_dir, user_agent, progress=None, cancel=None,
                    read_timeout=CHECK_TIMEOUT, total_timeout=DOWNLOAD_TOTAL):
    """exe 를 받아 크기·sha256 이 모두 맞을 때만 dest_dir 에 남긴다. 어긋나면 받은 조각을 지우고 UpdateError.
    read_timeout 은 무진행 제한(그 시간 동안 한 바이트도 안 오면 'stalled'), total_timeout 은 받기 전체 상한('too_slow').
    SHA256.txt 받기도 전체 상한·취소 안에 든다."""
    started = time.monotonic()
    if not isinstance(exe.name, str) or not SAFE_ASSET.fullmatch(exe.name):
        raise UpdateError('no_asset', '받을 파일 이름이 올바르지 않습니다')      # 폴더 밖 경로·절대 경로를 막는다(직접 부르는 경우까지)
    if not 0 < exe.size <= MAX_EXE:
        raise UpdateError('size_mismatch')
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    final, part, marker = dest_dir / exe.name, dest_dir / (exe.name + '.part'), dest_dir / 'ready.json'

    def stop_check():
        if cancel is not None and cancel.is_set():
            raise UpdateError('cancelled')
        if time.monotonic() - started > total_timeout:
            raise UpdateError('too_slow')

    if sums is None:                                 # 출처가 준 해시(exe.sha256)로 확인한다
        want, want_size = exe.sha256.lower(), None
    else:
        stop_check()
        budget = max(0.05, min(read_timeout, total_timeout - (time.monotonic() - started)))
        raw = _wait_call(lambda: fetch_bytes(sums.url, policy, MAX_SUMS, budget, user_agent), budget, cancel)
        stop_check()
        want, want_size = parse_sums(raw.decode('utf-8-sig', errors='replace'), exe.name)
        if exe.digest and exe.digest != want:
            raise UpdateError('hash_mismatch', 'GitHub 가 알려 준 확인값과 SHA256.txt 의 값이 다릅니다')
    if want_size is not None and want_size != exe.size:
        raise UpdateError('size_mismatch')           # 확인값 파일에 적힌 크기와 릴리즈 목록의 크기가 다름
    if shutil.disk_usage(dest_dir).free < exe.size * 3 + 64 * 1024 * 1024:
        raise UpdateError('disk')
    for old in (final, part, marker):
        old.unlink(missing_ok=True)
    digest, received = hashlib.sha256(), 0
    try:
        response = _open(exe.url, policy, read_timeout, user_agent)
        with response, part.open('wb') as out:
            declared = response.headers.get('Content-Length')
            if declared and declared.isdigit() and int(declared) != exe.size:
                raise UpdateError('size_mismatch')
            promised = bool(declared and declared.isdigit())
            reader = getattr(response, 'read1', None) or response.read     # read1: 받은 만큼 바로 돌아옴(취소·상한을 자주 본다)
            while True:
                if cancel is not None and cancel.is_set():
                    raise UpdateError('cancelled')
                if time.monotonic() - started > total_timeout:
                    raise UpdateError('too_slow')
                try:
                    block = reader(256 * 1024)
                except TimeoutError:
                    raise UpdateError('stalled') from None
                except (OSError, http.client.HTTPException):
                    raise UpdateError('interrupted') from None
                if not block:
                    break
                received += len(block)
                if received > exe.size:
                    raise UpdateError('size_mismatch')
                out.write(block)
                digest.update(block)
                if progress:
                    progress(received, exe.size)
            out.flush()
            os.fsync(out.fileno())
        if received != exe.size:
            # 크기를 약속받고도 덜 왔으면 연결이 끊긴 것(http.client 는 이때 오류 없이 EOF 로 보여 준다), 약속이 없었으면 크기 불일치
            raise UpdateError('interrupted' if promised and received < exe.size else 'size_mismatch')
        if not hmac.compare_digest(digest.hexdigest(), want):
            raise UpdateError('hash_mismatch')
        os.replace(part, final)
    except BaseException:
        part.unlink(missing_ok=True)
        final.unlink(missing_ok=True)
        raise
    marker.write_text(json.dumps({'name': final.name, 'size': received, 'sha256': want, 'version': release.tag,
                                  'at': datetime.now().isoformat(timespec='seconds')}, ensure_ascii=False), encoding='utf-8')
    return Staged(final, want, received, release.tag)


# ------------------------------------------------------------------ 새 exe 쪽: 교체 마무리
def _flags():
    return (0x00000008 | 0x00000200) if sys.platform == 'win32' else 0      # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP


def _child_env(extra=None):
    env = dict(os.environ)
    env['PYINSTALLER_RESET_ENVIRONMENT'] = '1'   # 단일 exe(onefile)가 다른 단일 exe 를 띄울 때 옛 압축 해제 폴더를 물려받지 않게
    env.pop(CONFIRM_ENV, None)
    if extra:
        env.update(extra)
    return env


def spawn(command, popen=None, cwd=None, extra_env=None):
    return (popen or subprocess.Popen)(command, env=_child_env(extra_env), creationflags=_flags(), close_fds=True, cwd=cwd,
                                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _exit_code(proc):
    """프로세스가 끝났으면 종료 코드, 살아 있으면 None (진짜 Popen·시험용 가짜 모두)."""
    try:
        return proc.wait(timeout=0)
    except subprocess.TimeoutExpired:
        return None


def _kill(proc):
    try:
        proc.kill()
    except Exception:                                             # noqa: BLE001
        pass


def _k32():
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL('kernel32', use_last_error=True)
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    k32.WaitForSingleObject.restype = wintypes.DWORD
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    k32.GetExitCodeProcess.restype = wintypes.BOOL
    k32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, wintypes.LPDWORD]
    k32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    return k32


def _last_error():
    import ctypes
    return ctypes.get_last_error()


ERROR_ACCESS_DENIED = 5
STILL_ACTIVE = 259


def wait_for_pid_exit(pid, timeout):
    """pid 프로세스가 끝나기를 기다린다. 끝났거나 이미 없으면 True, 시간이 지나도 살아 있으면 False."""
    waiter = _ParentWaiter(pid)
    try:
        return waiter.wait(timeout)
    finally:
        waiter.close()


class _ParentWaiter:
    """옛 런처 프로세스를 「준비됨」을 알리기 전에 잡아 둔다(Windows 는 SYNCHRONIZE 핸들 — pid 재사용에도 안전).
    권한이 없어 SYNCHRONIZE 로 못 열면(ERROR_ACCESS_DENIED) 「이미 끝남」으로 보지 않고 조회 권한(QUERY_LIMITED)으로 다시 연다.
    그것도 거부되면 denied=True — 마무리 쪽은 아무것도 바꾸지 않고 거부한다(12-21 검토 9번)."""

    def __init__(self, pid, wait_fn=None, k32=None, *, query_image=False):
        self.pid, self.fn, self.handle, self.k32 = int(pid), wait_fn, None, None
        self.denied, self.polling = False, False
        if wait_fn is None and sys.platform == 'win32' and self.pid > 0:
            self.k32 = k32 or _k32()
            access = 0x00100000 | (0x00001000 if query_image else 0)
            self.handle = self.k32.OpenProcess(access, False, self.pid)
            if not self.handle and _last_error() == ERROR_ACCESS_DENIED:
                self.handle = self.k32.OpenProcess(0x00001000, False, self.pid)   # PROCESS_QUERY_LIMITED_INFORMATION
                self.polling = bool(self.handle)
                self.denied = not self.handle

    def image(self):
        if not self.handle or not self.k32:
            return None
        import ctypes
        from ctypes import wintypes
        buffer = ctypes.create_unicode_buffer(32768)
        size = wintypes.DWORD(len(buffer))
        if self.k32.QueryFullProcessImageNameW(self.handle, 0, buffer, ctypes.byref(size)):
            return Path(buffer.value).resolve()
        return None

    def _alive_by_exit_code(self):
        import ctypes
        from ctypes import wintypes
        code = wintypes.DWORD(0)
        if not self.k32.GetExitCodeProcess(self.handle, ctypes.byref(code)):
            return False
        return code.value == STILL_ACTIVE

    def wait(self, timeout):
        if self.fn is not None:
            return bool(self.fn(self.pid, timeout))
        if self.pid <= 0:
            return True
        if sys.platform == 'win32':
            if self.denied:
                return False                                      # 확인할 수 없음 — 끝났다고 보지 않는다(부르는 쪽이 거부)
            if not self.handle:
                return True                                       # 이미 없음
            if self.polling:
                end = time.monotonic() + max(0.0, timeout)
                while self._alive_by_exit_code():
                    if time.monotonic() >= end:
                        return False
                    time.sleep(0.05)
                return True
            return self.k32.WaitForSingleObject(self.handle, max(0, int(timeout * 1000))) == 0
        end = time.monotonic() + timeout
        while True:
            try:
                os.kill(self.pid, 0)
            except ProcessLookupError:
                return True
            except PermissionError:
                pass
            if time.monotonic() >= end:
                return False
            time.sleep(0.05)

    def close(self):
        if self.handle and self.k32:
            self.k32.CloseHandle(self.handle)
        self.handle = None


def _retry(action, deadline, sleep=time.sleep):
    """잠겨 있는 동안(PermissionError 등) deadline 까지 다시 시도한다. 끝까지 안 되면 마지막 오류를 올린다."""
    while True:
        try:
            return action()
        except OSError:
            if time.monotonic() >= deadline:
                raise
            sleep(0.25)


def _write_result(root, **data):
    """<root>/last_update.json. slug(받은 폴더 이름 = 게임)를 같이 적어 그 게임 런처만 읽게 한다.
    confirmed: 다시 켠 런처가 「시작됨」을 알렸는지(True/False). ok 는 교체가 끝나 새 판이 쓰이고 있는지."""
    try:
        root.mkdir(parents=True, exist_ok=True)
        data['at'] = datetime.now().isoformat(timespec='seconds')
        _write_json(root / 'last_update.json', data)
    except OSError:
        pass


def _copy_fsync(src, dst):
    """복사한 뒤 디스크까지 내려 쓴다(교체 직후 전원이 끊겨도 반쯤 쓴 exe 가 남지 않게)."""
    with Path(src).open('rb') as fin, Path(dst).open('wb') as fout:
        shutil.copyfileobj(fin, fout, 4 * 1024 * 1024)
        fout.flush()
        os.fsync(fout.fileno())


def _log_to(root, message):
    try:
        root.mkdir(parents=True, exist_ok=True)
        with (root / 'finish_update.log').open('a', encoding='utf-8') as f:
            f.write('[%s] %s\n' % (datetime.now().strftime('%Y-%m-%d %H:%M:%S'), message))
    except OSError:
        pass


def _roots(updates_root):
    """updates_root 는 폴더 하나 또는 여러 개(이전 공개판이 쓰던 폴더까지 받기). 없으면 기본 폴더."""
    if updates_root is None:
        return [default_updates_root()]
    if isinstance(updates_root, (str, os.PathLike)):
        return [Path(updates_root)]
    roots = [Path(r) for r in updates_root if r]
    return roots or [default_updates_root()]


def _inside(path, root):
    try:
        return root.resolve() in path.parents
    except OSError:
        return False


# 종료 코드: 0 교체·재실행 성공 / 1 교체하다 실패했거나 새 판이 바로 꺼져 원래 exe 로 복구 / 2 실행 조건 위반(아무것도 안 바꿈) / 3 옛 런처가 안 끝나 시간 초과(아무것도 안 바꿈)
FINISH_OK, FINISH_RESTORED, FINISH_REFUSED, FINISH_TIMEOUT = 0, 1, 2, 3


def disk_free(path):
    return shutil.disk_usage(path).free


def _target_identity(path, pid):
    size = path.stat().st_size
    return {'path': str(path), 'pid': pid, 'size': size, 'sha256': file_sha256(path)}

def _bundle_parts(data):
    """PyInstaller 묶음(exe 바이트)의 항목을 (이름, 종류, 내용을 꺼내는 함수)로 차례로 준다. 묶음이 아니면 ValueError."""
    at = data.rfind(b'MEI\x0c\x0b\x0a\x0b\x0e')                    # 묶음 끝 표식(88바이트)
    if at < 0:
        raise ValueError('PyInstaller 묶음이 아님')
    _magic, length, toc_at, toc_size = struct.unpack('!8sIII', data[at:at + 20])
    start = at + 88 - length
    if start < 0 or start + toc_at + toc_size > at:
        raise ValueError('묶음 목록 위치가 올바르지 않음')
    toc, i = data[start + toc_at:start + toc_at + toc_size], 0
    while i < len(toc):
        size, pos, packed, _full, zipped, kind = struct.unpack('!iIIIBc', toc[i:i + 18])
        if size < 18:
            raise ValueError('묶음 목록이 손상됨')

        def read(begin=start + pos, count=packed, zipped=zipped):
            raw = data[begin:begin + count]
            return zlib.decompressobj().decompress(raw, BUNDLE_PART_MAX) if zipped else raw
        yield toc[i + 18:i + size].rstrip(b'\0').decode('utf-8', 'replace'), kind, read
        i += size

def _is_previous_launcher(old, new):
    """old 가 new 와 같은 제품의 이전 런처인지 파일 내용으로 본다. 파일 이름은 보지 않는다(「… (1).exe」처럼 바꿔 쓰는 경우가 많음).
      1) PyInstaller 묶음 안에 이 자기 업데이트 모듈(launcher_common.updater)이 들어 있음
      2) 실행 스크립트나 payload/manifest.json 에 new 의 배포 이름 앞부분(예 Defilade_KR_Patch_)이 적혀 있음 —
         이전 런처는 이 값(asset_prefix)으로 새 exe 를 고르므로, 정상 업데이트라면 반드시 맞는다"""
    name = re.fullmatch(r'(.+[_-])v?\d+(?:\.\d+)+(?:[-_][A-Za-z][A-Za-z0-9.-]*)?\.exe', new.name, re.I)
    if not name:
        return False
    prefix, module, product = name[1].encode('utf-8'), False, False
    try:
        with old.open('rb') as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as data:
            for part, kind, read in _bundle_parts(data):
                if kind == b'z':
                    module = module or b'launcher_common.updater' in read()
                elif kind == b's' or part.replace('\\', '/') == 'payload/manifest.json':
                    product = product or prefix in read()
    except (OSError, ValueError, struct.error, zlib.error):
        return False
    return module and product


def finish_update(old_path, pid, *, new_path=None, updates_root=None, handoff=None, from_version='', wait_timeout=60.0,
                  confirm_timeout=CONFIRM_TIMEOUT, confirm_grace=CONFIRM_GRACE, popen=None, wait_fn=None,
                  replace_fn=os.replace, sleep=time.sleep):
    """새 exe(업데이트 폴더 안의 검증본)가 옛 exe 를 같은 이름으로 바꿔 끼운다.
    handoff 표가 있으면 준비가 끝난 뒤 <root>/handoff/<표>.json 에 「ready」를 적는다(옛 런처는 그걸 본 뒤에만 닫힌다).
    바꿔 끼우기에 성공하면 다시 켜기 전에 「방금 업데이트로 바뀜」 표시(<첫 폴더>/handoff/updated-<slug>.json)를 직접 남긴다.
    옛 런처가 인계 기록을 적지 못하는 옛 형식(--finish-update <경로> <pid>)이어도 다시 켠 새 런처가 이 표시로 패치 설치를 이어간다(12-21)."""
    roots = _roots(updates_root)
    new = Path(new_path) if new_path else (Path(sys.executable) if getattr(sys, 'frozen', False) else None)
    try:
        new_resolved = new.resolve() if new is not None and new.is_file() else None
    except OSError:
        new_resolved = None
    root = next((r for r in roots if new_resolved is not None and _inside(new_resolved, r)), None)
    log_root = root or roots[0]
    log = lambda m: _log_to(log_root, m)         # noqa: E731
    hfile = (root / 'handoff' / (handoff + '.json')) if (root is not None and handoff and TOKEN.fullmatch(handoff)) else None

    def refuse(message, code='launch'):
        log('거부: ' + message)
        if hfile is not None:
            _write_json(hfile, {'state': 'refused', 'code': code, 'reason': message[:200]})
        return FINISH_REFUSED

    lock, slug, waiter = None, '', None
    try:
        if new_resolved is None:
            return refuse('새 exe 를 찾을 수 없음')
        if root is None:
            return refuse('새 exe 가 업데이트 받는 폴더 밖에 있음 (%s)' % new_resolved)
        new = new_resolved
        marker = _read_json(new.parent / 'ready.json')
        if not marker:
            return refuse('확인 기록(ready.json) 없음')
        digest = file_sha256(new)
        if marker.get('name') != new.name or marker.get('sha256') != digest or marker.get('size') != new.stat().st_size:
            return refuse('새 exe 가 받을 때 확인한 파일과 다름')
        old = Path(old_path)
        if old.suffix.lower() != '.exe' or not old.is_file() or old.resolve() == new:
            return refuse('바꿀 옛 exe 경로가 올바르지 않음 (%s)' % old)
        old = old.resolve()
        version = marker.get('version', '')
        slug = new.parent.name if new.parent.parent == root.resolve() else ''      # 받은 폴더 <root>/<slug>/ 의 이름
        lock = _FileLock(root / 'locks' / ('finish-%s.lock' % hashlib.sha1(str(old).casefold().encode('utf-8')).hexdigest()[:16]))
        if not lock.acquire():
            lock = None
            return refuse('다른 업데이트가 같은 런처를 바꾸는 중', 'busy_other')
        waiter = _ParentWaiter(pid, wait_fn, query_image=True)
        image = None if waiter.denied else waiter.image()
        # 12-21 이전 런처(인계 확인 없는 옛 형식)는 새 exe 를 띄우고 1.5초쯤 뒤 닫혀, 여기 오기 전에 이미 끝나 있을 수 있다.
        # 그때는 견줄 프로세스가 없으므로 아래의 인계 기록·파일 내용 확인으로만 가린다. 살아 있으면 반드시 같은 파일이어야 한다.
        if waiter.denied or (image != old and not (image is None and waiter.wait(0))):
            return refuse('바꿀 파일과 실행 중인 옛 런처 이미지가 다릅니다')
        identity = _target_identity(old, pid)
        if hfile is not None and hfile.exists():
            ticket = _read_json(hfile)
            if ticket.get('state') != 'target' or ticket.get('target') != identity:
                return refuse('옛 런처 경로·크기·해시·프로세스가 인계 기록과 다릅니다')
        elif not _is_previous_launcher(old, new):
            return refuse('바꿀 파일이 이 제품의 이전 런처가 아닙니다')
        probe = old.with_name('.kr-aos-write-%d.tmp' % os.getpid())
        try:
            probe.write_bytes(b'')
            probe.unlink()
        except OSError as e:
            return refuse('런처 폴더에 쓸 수 없음: %s' % e, 'no_write')
        try:                                                      # .new 복사 + .old 복사가 들어갈 자리(12-21 검토 3번). 옛 런처를 닫기 전에 본다
            need, free = new.stat().st_size + old.stat().st_size + TARGET_SPARE, disk_free(old.parent)
        except OSError as e:
            return refuse('런처 폴더의 여유 공간을 확인하지 못함: %s' % e, 'no_write')
        if free < max(need, new.stat().st_size * 2 + TARGET_SPARE):
            return refuse('런처 폴더 드라이브의 여유 공간 부족 (남은 %d MiB)' % (free // (1024 * 1024)), 'disk_target')
        try:
            if waiter.denied:
                return refuse('옛 런처 프로세스(pid %s)를 확인할 권한이 없음' % pid)
            if hfile is not None:
                _write_json(hfile, {'state': 'ready', 'pid': os.getpid(), 'at': datetime.now().isoformat(timespec='seconds')})
                log('인계 준비 완료: 옛 런처(pid %s)가 닫히기를 기다림' % pid)
            end = time.monotonic() + wait_timeout
            while not waiter.wait(max(0.0, min(0.25, end - time.monotonic()))):
                if hfile is not None and _read_json(hfile).get('state') == 'abort':
                    log('옛 런처가 인계를 취소함(설치·되돌리기 시작 등). 아무것도 바꾸지 않음')
                    return FINISH_REFUSED
                if time.monotonic() >= end:
                    log('옛 런처(pid %s)가 %s초 안에 끝나지 않아 교체하지 않음' % (pid, wait_timeout))
                    _write_result(root, ok=False, confirmed=False, slug=slug, version=version,
                                  error='이전 런처가 종료되지 않아 업데이트하지 못했습니다.')
                    return FINISH_TIMEOUT                         # 옛 런처가 아직 살아 있으므로 다시 띄우지 않는다
            if hfile is not None and _read_json(hfile).get('state') == 'abort':      # 끝나는 순간에 적은 취소도 지킨다
                log('옛 런처가 인계를 취소함(종료 직전). 아무것도 바꾸지 않음')
                return FINISH_REFUSED
        finally:
            waiter.close()
        backup, tmp = old.with_name(old.name + '.old'), old.with_name(old.name + '.new')
        backup_tmp = old.with_name(old.name + '.old.tmp')
        deadline = time.monotonic() + wait_timeout
        # 1) 새 exe 를 옆자리(.new)에 복사·디스크까지 쓰기·확인 → 2) 옛 exe 를 .old.tmp 로 복사·확인한 뒤 .old 로 바꿔 끼움
        #    → 3) .new 를 옛 이름으로 한 번에 바꿔 끼움. 옛 경로와 기존 .old 에는 언제나 온전한 파일이 있다.
        #    백신이 막 만든 파일을 잠깐 쥐는 경우가 많아 복사·해시도 다시 시도한다(12-21 검토 3번).
        try:
            _retry(lambda: tmp.unlink(missing_ok=True), deadline, sleep)
            _retry(lambda: _copy_fsync(new, tmp), deadline, sleep)
            if _retry(lambda: file_sha256(tmp), deadline, sleep) != digest:
                raise OSError('복사한 파일의 확인값이 다릅니다')
            if _target_identity(old, pid) != identity:
                raise OSError('종료 후 옛 런처의 파일이 바뀌었습니다')
            old_digest = identity['sha256']
            _retry(lambda: backup_tmp.unlink(missing_ok=True), deadline, sleep)
            _retry(lambda: _copy_fsync(old, backup_tmp), deadline, sleep)
            if _retry(lambda: file_sha256(backup_tmp), deadline, sleep) != old_digest:
                raise OSError('백업(.old)의 확인값이 다릅니다')
            _retry(lambda: replace_fn(backup_tmp, backup), deadline, sleep)
            def replace_target():
                if _target_identity(old, pid) != identity:
                    raise ValueError('교체 직전에 옛 런처의 파일이 바뀌었습니다')
                replace_fn(tmp, old)

            _retry(replace_target, deadline, sleep)
        except BaseException as e:                                # noqa: BLE001  어떤 실패든 원래 exe 유지가 우선
            log('교체 실패, 원래 exe 그대로: %s' % e)
            for leftover in (tmp, backup_tmp):
                try:
                    leftover.unlink(missing_ok=True)
                except OSError:
                    pass                                          # 임시 자리가 정리되지 않아도 원래 exe·기존 .old 는 그대로다
            locked = isinstance(e, PermissionError)
            _write_result(root, ok=False, confirmed=False, slug=slug, version=version,
                          error='이전 런처 파일이 잠겨 있어 교체하지 못했습니다.' if locked else '교체 중 오류가 나 원래 버전으로 계속합니다.')
            _drop_resume(root, slug)
            try:
                verified = _target_identity(old, pid) == identity
            except OSError:
                verified = False
            if verified:
                _relaunch_plain(old, popen, log)
                return FINISH_RESTORED
            return refuse('교체 대상이 바뀌어 다시 실행하지 않았습니다')
        log('교체 완료: %s (백업 %s)' % (old, backup.name))
        flag_root = roots[0]                                      # 다시 켠 런처가 업데이트 표시를 확인하는 폴더
        if _write_updated(flag_root, slug, from_version, version):
            log('「방금 업데이트로 바뀜」 표시를 남김 (%s → %s)' % (from_version or '이전 판', version))
        return _relaunch_and_confirm(old, backup, root, version, popen, log, confirm_timeout, replace_fn, sleep,
                                     slug=slug, confirm_grace=confirm_grace, flag_root=flag_root)
    except Exception as e:                                        # noqa: BLE001
        log('예기치 못한 오류: %r' % (e,))
        return FINISH_REFUSED
    finally:
        if waiter is not None:
            waiter.close()
        if lock is not None:
            lock.release()


def _relaunch_plain(path, popen, log):
    try:
        spawn([str(path)], popen, str(path.parent))
        return True
    except OSError as e:
        log('런처 재실행 실패: %s' % e)
        return False


def _relaunch_and_confirm(old, backup, root, version, popen, log, confirm_timeout, replace_fn, sleep, *, slug='',
                          confirm_grace=CONFIRM_GRACE, flag_root=None):
    """바꿔 끼운 런처를 켜고 「시작됨」 기록(창이 실제로 뜬 뒤 적힘)을 기다린다.
    * 적으면 성공·확인됨(confirmed=True).
    * 켜지 못했거나 적기 전에 꺼지면 .old 로 되돌리고 원래 런처를 다시 켠다.
    * confirm_timeout 안에 못 적어도 살아 있으면 「미확인」으로 기록하고 confirm_grace 까지 더 지켜본다
      (그사이 꺼지면 되돌림, 끝까지 살아 있으면 ok=True·confirmed=False — 사용자가 쓰는 창을 강제로 닫지 않는다)."""
    confirm = root / 'handoff' / ('confirm-%s.json' % secrets.token_hex(12))
    try:
        confirm.parent.mkdir(parents=True, exist_ok=True)
        confirm.unlink(missing_ok=True)
    except OSError:
        pass
    confirmed, late = False, False
    try:
        proc = spawn([str(old)], popen, str(old.parent), {CONFIRM_ENV: str(confirm)})
    except OSError as e:
        log('새 런처 실행 실패: %s' % e)
        proc, why = None, '새 버전 런처를 실행하지 못해'
    else:
        why = None
        start = time.monotonic()
        end, grace_end = start + confirm_timeout, start + max(confirm_timeout, confirm_grace)
        while True:
            if confirm.is_file():
                confirmed = True
                break
            if _exit_code(proc) is not None:
                if confirm.is_file():                             # 「시작됨」을 적고 바로 끝난 경우(점검 도구 모드)
                    confirmed = True
                    break
                why = '새 버전 런처가 시작을 알리기 전에 꺼져'
                break
            now = time.monotonic()
            if now >= end and not late:
                late = True
                log('새 런처가 %s초 안에 「시작됨」을 적지 않음(실행 중). 미확인으로 기록하고 계속 지켜봄' % confirm_timeout)
                _write_result(root, ok=True, confirmed=False, slug=slug, version=version, note='시작 미확인(지켜보는 중)')
            if now >= grace_end:
                break
            sleep(0.1)
    if why is None and confirmed:
        confirm.unlink(missing_ok=True)
        log('새 런처 시작 확인: %s%s' % (version, ' (늦게 확인)' if late else ''))
        _write_result(root, ok=True, confirmed=True, slug=slug, version=version)
        return FINISH_OK
    if why is None:
        log('새 런처 시작 미확인(실행 중이라 그대로 둠): %s' % version)
        _write_result(root, ok=True, confirmed=False, slug=slug, version=version, note='시작 미확인(실행 중이라 그대로 둠)')
        return FINISH_OK
    log('%s .old 로 되돌림' % why)
    _drop_resume(root, slug)
    _drop_updated(flag_root or root, slug)                        # 되돌린 원래 판이 「방금 업데이트됨」으로 설치를 이어가지 않게
    try:
        _retry(lambda: replace_fn(backup, old), time.monotonic() + 15, sleep)
    except OSError as e:
        log('되돌리기도 실패: %s (원래 파일은 %s 에 있습니다)' % (e, backup))
        _write_result(root, ok=False, confirmed=False, slug=slug, version=version, restore_path=str(backup),
                      error='%s 되돌리려 했지만 실패했습니다. 원래 파일: %s' % (why, backup))
        return FINISH_RESTORED
    _write_result(root, ok=False, confirmed=False, slug=slug, version=version, error='%s 원래 버전으로 되돌렸습니다.' % why)
    _relaunch_plain(old, popen, log)
    return FINISH_RESTORED


# ---- 다시 켠 런처 쪽: 「시작됨」 알리기 (창이 실제로 뜬 뒤)
_PENDING_CONFIRM = None         # 적을 자리(창이 뜨면 confirm_started 가 적음)
_STARTED_BY_UPDATE = False      # 이 프로세스가 업데이트 마무리 프로세스가 다시 켠 런처인가(패치 설치 이어가기 조건)
_CONFIRM_NAME = re.compile(r'confirm-[A-Za-z0-9\-]{8,64}\.json')


def _confirm_path_ok(p, roots):
    """「시작됨」 자리가 업데이트 폴더(roots) 안의 handoff\confirm-*.json 인지."""
    try:
        resolved = p.resolve()
    except OSError:
        return False
    return (resolved.parent.name == 'handoff' and bool(_CONFIRM_NAME.fullmatch(resolved.name))
            and any(resolved.parent.parent == Path(r).resolve() for r in roots))


def _write_confirm(p):
    return _write_json(p, {'state': 'started', 'pid': os.getpid(), 'at': datetime.now().isoformat(timespec='seconds')})


def _confirm_started(defer=True, roots=None):
    """main() 맨 앞(finish_update_main)에서 불린다. 업데이트 마무리 프로세스가 다시 켠 런처면 「시작됨」 자리를 받아 둔다.
    * 점검 도구 모드(PROBE_ENV=1): 바로 적고 0 을 돌려줘 화면 없이 끝나게 한다.
    * defer=True(기본): 적지 않고 보관 → 창이 실제로 뜬 뒤 confirm_started() 가 적는다.
      SelfUpdater.start_check() 가 confirm_started() 를 부르므로, 창의 init() 에서 업데이트 조회를 시작하는 런처는 따로 할 일이 없다.
    * defer=False: 옛 동작(바로 적음).
    그 밖에는 None."""
    global _PENDING_CONFIRM, _STARTED_BY_UPDATE
    path = os.environ.pop(CONFIRM_ENV, None)
    if not path:
        return None
    probe = os.environ.pop(PROBE_ENV, None) == '1'
    p = Path(path)
    if not _confirm_path_ok(p, _roots(roots)):
        return 0 if probe else None
    _STARTED_BY_UPDATE = True
    if probe or not defer:
        _write_confirm(p)
        return 0 if probe else None
    _PENDING_CONFIRM = p
    return None


def confirm_started():
    """창이 실제로 뜬 뒤 부른다(여러 번 불러도 한 번만 적음). 적었으면 True."""
    global _PENDING_CONFIRM
    p, _PENDING_CONFIRM = _PENDING_CONFIRM, None
    return bool(p is not None and _write_confirm(p))


def started_by_update():
    """이 런처가 [업데이트]로 바뀐 뒤 마무리 프로세스가 다시 켠 것인지."""
    return _STARTED_BY_UPDATE


def _resume_path(root, slug):
    return Path(root) / 'handoff' / ('resume-%s.json' % slug)


_SLUG = re.compile(r'[A-Za-z0-9][A-Za-z0-9._\-]{0,63}')


def _drop_resume(root, slug):
    """교체를 못 했거나 되돌렸으면 패치 설치 이어가기 기록도 버린다(원래 판이 다시 켜져 설치하지 않게)."""
    if slug and _SLUG.fullmatch(slug):
        try:
            _resume_path(root, slug).unlink(missing_ok=True)
        except OSError:
            pass


# ---- 「방금 업데이트로 바뀜」 표시 (첫 전환에서도 자동 설치)
# 교체 마무리(새 exe)가 바꿔 끼우기에 성공하면 직접 남긴다. 옛 런처가 인계 기록(resume)을 적지 못하는 옛 공개판이어도
# 다시 켠 새 런처가 이 표시 + 자기 상태 확인(이전 판 또는 이 판 패치가 깔려 있음)으로 설치를 이어간다.
def _updated_path(root, slug):
    return Path(root) / 'handoff' / ('updated-%s.json' % slug)


def _write_updated(root, slug, from_version, to_version):
    if not (slug and _SLUG.fullmatch(slug)):
        return False
    return _write_json(_updated_path(root, slug), {'v': 1, 'slug': slug, 'from_version': str(from_version or ''),
                                                   'to_version': str(to_version or ''), 'at': time.time()})


def _drop_updated(root, slug):
    if slug and _SLUG.fullmatch(slug):
        try:
            _updated_path(root, slug).unlink(missing_ok=True)
        except OSError:
            pass


def _same_version(a, b):
    return str(a or '').strip().lstrip('vV') == str(b or '').strip().lstrip('vV')


def _fresh(at, max_age):
    return isinstance(at, (int, float)) and not isinstance(at, bool) and -60 <= time.time() - at <= max_age


def finish_update_main(argv, defer_confirm=True, **kwargs):
    """main() 맨 앞에서 부른다. argv 에 --finish-update 가 있으면 교체를 마무리하고 종료 코드를 돌려준다. 없으면 None.
    받는 형식: --finish-update <옛 경로> <pid> [--handoff <표>]  (표 없는 옛 형식도 그대로 받는다)
    updates_root 에는 폴더 여러 개를 줄 수 있다(이전 공개판이 받던 폴더까지 인정).
    다시 켜진 런처의 「시작됨」은 창이 뜬 뒤 적힌다(defer_confirm=False 면 옛 동작대로 바로)."""
    if FINISH_FLAG not in argv:
        return _confirm_started(defer_confirm, kwargs.get('updates_root'))
    rest = argv[argv.index(FINISH_FLAG) + 1:]
    try:
        old, pid = rest[0], int(rest[1])
    except (IndexError, ValueError):
        _log_to(_roots(kwargs.get('updates_root'))[0], '거부: --finish-update 인자가 올바르지 않음')
        return FINISH_REFUSED
    handoff, from_version = None, ''
    if HANDOFF_FLAG in rest[2:]:
        i = rest.index(HANDOFF_FLAG, 2)
        if i + 1 >= len(rest) or not TOKEN.fullmatch(rest[i + 1]):
            _log_to(_roots(kwargs.get('updates_root'))[0], '거부: --handoff 인자가 올바르지 않음')
            return FINISH_REFUSED
        handoff = rest[i + 1]
    if FROM_FLAG in rest[2:]:
        i = rest.index(FROM_FLAG, 2)
        value = rest[i + 1] if i + 1 < len(rest) else ''
        from_version = value if len(value) <= 40 and parse_version(value) is not None else ''
    return finish_update(old, pid, handoff=handoff, from_version=from_version, **kwargs)


# ------------------------------------------------------------------ 패치 설치 자동 이어가기
RESUME_TEXT = {
    'run': '새 버전으로 바뀌었습니다. 패치를 새 버전으로 설치하는 중…',
    'already': '새 버전으로 바뀌었습니다. 설치된 패치가 이미 새 버전과 같습니다.',
    'running': '새 버전으로 바뀌었습니다. 게임이 실행 중이라 패치를 자동으로 설치하지 않았습니다. 게임을 끈 뒤 패치 설치 버튼을 눌러 주세요.',
    'check_failed': '새 버전으로 바뀌었습니다. 설치 상태를 확인하지 못해 패치를 자동으로 설치하지 않았습니다. (%s)',
    'blocked': '새 버전으로 바뀌었습니다. 패치를 자동으로 설치하지 않았습니다. (%s)',
}


def patch_installed_from_status(st, states=PATCHED_STATES):
    """런처 status() 결과로 「우리 패치가 깔려 있음」을 판단한다(patched = 이 판, other_patch = 이전 판)."""
    return isinstance(st, dict) and st.get('state') in states


def resume_decision(status_fn, running_fn=None, *, patched_states=PATCHED_STATES, require_patched=False):
    """패치 설치를 이어갈지 정한다(설치는 하지 않음). 게임 실행 중·확인 실패·설치할 수 없는 상태면 이유와 함께 하지 않는다.
    require_patched=True(「방금 업데이트로 바뀜」 표시만 있고 옛 런처 기록은 없을 때): 상태를 먼저 한 번 읽어
    그 상태가 patched_states(이 판 또는 이전 판 패치가 깔려 있음)가 아니면 아무 알림 없이 하지 않는다(reason 'not_patched').
    원본 그대로인 PC 에 업데이트만으로 패치를 깔지 않기 위해서다. 상태를 읽지 못하면 이유만 알린다."""
    def out(reason, detail=''):
        text = RESUME_TEXT[reason]
        return {'run': reason == 'run', 'text': (text % detail[:160]) if '%s' in text else text, 'reason': reason}
    if require_patched:
        try:
            first = status_fn()
        except Exception as e:                                    # noqa: BLE001
            return out('check_failed', str(e) or e.__class__.__name__)
        if not isinstance(first, dict):
            return out('check_failed', '상태를 읽을 수 없음')
        if first.get('state') == 'error':
            return out('check_failed', str(first.get('reason') or first.get('message') or '상태 확인 오류'))
        if first.get('state') not in patched_states:
            return {'run': False, 'text': '', 'reason': 'not_patched'}
        status_fn = lambda: first                                 # noqa: E731  상태 확인(해시 계산 등)은 한 번만
    try:
        if running_fn is not None and running_fn():
            return out('running')
    except Exception as e:                                        # noqa: BLE001
        return out('check_failed', '게임 실행 여부 확인 실패: %s' % e)
    try:
        st = status_fn()
    except Exception as e:                                        # noqa: BLE001
        return out('check_failed', str(e) or e.__class__.__name__)
    if not isinstance(st, dict):
        return out('check_failed', '상태를 읽을 수 없음')
    state = st.get('state')
    if state == 'busy':
        return out('blocked', '다른 작업이 진행 중입니다')
    if st.get('build_ok') is False or st.get('version_ok') is False:          # 상태가 「지원하지 않는 게임 버전」을 밝힌 경우
        return out('blocked', '지원하지 않는 게임 버전입니다%s' % (' (Steam 빌드 %s)' % st['steam_build'] if st.get('steam_build') else ''))
    if st.get('can_install') is True:
        return out('run')
    if state == 'patched':
        return out('already')
    reason = st.get('reason') or st.get('message') or ('설치할 수 있는 상태가 아닙니다: %s' % (state or '알 수 없음'))
    if state in ('error',) and not st.get('reason'):
        return out('check_failed', str(reason))
    return out('blocked', str(reason))


# ------------------------------------------------------------------ 옛 런처 쪽: 화면용 상태 + 뒤 스레드 작업
class SelfUpdater:
    """화면은 state() 로 읽기만 하고, start_check/start_download/cancel/dismiss 는 모두 즉시 돌아온다.

    patch_installed: 인자 없는 함수 → 지금 이 PC 에 우리 패치가 깔려 있으면 True. 주면 [업데이트]로 넘어가기 직전에
      그 결과를 인계 기록(handoff/resume-<slug>.json)에 적고, 다시 켠 새 런처가 resume_install() 로 패치 설치를 이어간다.
    patched_states: 이 런처의 status() 상태 이름 중 「우리 패치가 깔려 있음(이 판·이전 판)」. 옛 런처 기록 없이
      「방금 업데이트로 바뀜」 표시만 있을 때(첫 전환) 이 상태일 때만 설치를 이어간다. 기본 ('patched', 'other_patch'),
      상태 이름이 다른 런처는 자기 이름을 준다(예: ('patched', 'previous')).
    exit_grace: exit_fn 이 멈춰도 이 시간 뒤 강제 종료한다(hard_exit, 기본 os._exit)."""

    def __init__(self, *, slug, current_version, source, asset_prefix='', updates_root=None, exe_path=None,
                 policy=None, log=None, timeout=CHECK_TIMEOUT, busy=None, popen=None, exit_fn=None, user_agent=None,
                 finisher_wait=1.0, handoff_timeout=HANDOFF_TIMEOUT, download_total=DOWNLOAD_TOTAL,
                 patch_installed=None, exit_grace=EXIT_GRACE, hard_exit=None, patched_states=PATCHED_STATES):
        self.slug, self.current, self.source, self.prefix = slug, current_version, source, asset_prefix
        self.root = Path(updates_root) if updates_root else default_updates_root()
        self.policy = policy or UrlPolicy()
        self.exe = Path(exe_path) if exe_path else (Path(sys.executable) if getattr(sys, 'frozen', False) else None)
        self.timeout, self.busy, self.popen, self.exit_fn = timeout, busy, popen, exit_fn
        self.finisher_wait = finisher_wait          # 옛 인자(고정 대기). 지금은 새 exe 의 「준비됨」 신호를 handoff_timeout 까지 기다린다
        self.handoff_timeout, self.download_total = handoff_timeout, download_total
        self.user_agent = user_agent or 'KR-AOS-Launcher/%s' % str(current_version).lstrip('v')
        self._log = log or (lambda m: None)
        self._lock = threading.Lock()
        self._cancel = threading.Event()
        self._checking = False
        self._gen = 0
        self._s = {'phase': 'idle', 'latest': '', 'percent': 0, 'error': '', 'notice': '', 'notice_kind': 'bad', 'error_code': ''}
        self._release = self._assets = None
        self.patch_installed, self.exit_grace, self._hard_exit = patch_installed, exit_grace, hard_exit or os._exit
        self.patched_states = tuple(patched_states or PATCHED_STATES)
        if getattr(source, 'cache_dir', 0) is None:                    # GitHub 우선 출처: 저장소별 15분 캐시를 이 폴더 아래에
            source.cache_dir = self.root / 'cache'
        by_update = started_by_update()
        self._resume = self._take_resume() if by_update else None      # 옛 런처가 남긴 인계 기록(우선)
        self._updated = self._take_updated() if by_update else None    # 교체 마무리가 남긴 「방금 업데이트로 바뀜」 표시(첫 전환)

    # ---- 화면 쪽
    def state(self):
        with self._lock:
            s = dict(self._s)
        phase, latest = s['phase'], s['latest']
        out = {'show': False, 'text': '', 'button': '', 'action': '', 'cancel': False, 'progress': None, 'kind': 'info',
               'poll': phase in ('idle', 'checking', 'downloading', 'applying'), 'phase': phase, 'latest': latest,
               'current': self.current, 'error_code': s['error_code']}
        if phase == 'available':
            out.update(show=True, text='새 버전 %s%s 있습니다' % (latest, josa_ga(latest)), button='업데이트', action='start')
        elif phase == 'downloading':
            out.update(show=True, text='새 버전 %s 받는 중… %d%%' % (latest, s['percent']), cancel=True, progress=s['percent'])
        elif phase == 'applying':
            out.update(show=True, text='새 버전 %s 로 바꾸려고 런처를 다시 시작합니다…' % latest, progress=100)
        elif phase == 'failed':
            out.update(show=True, text='업데이트하지 못했습니다: %s' % s['error'], button='다시 시도', action='start', kind='bad')
        elif s['notice']:
            out.update(show=True, text=s['notice'], button='확인', action='dismiss', kind=s['notice_kind'] or 'bad')
        return out

    def set_notice(self, text, kind='bad'):
        """배너에 알림 한 줄([확인]으로 닫음). kind: info / bad."""
        with self._lock:
            self._s.update(notice=str(text or ''), notice_kind=kind)

    def start_check(self):
        confirm_started()                   # 창의 init() 에서 불리므로 「창이 떴다」는 신호로 쓴다(따로 부르지 않은 런처도 그대로 동작)
        with self._lock:
            if self._checking or self._s['phase'] != 'idle':
                return
            self._checking, self._s['phase'] = True, 'checking'
            self._gen += 1
            gen = self._gen
        threading.Thread(target=self._check, args=(gen,), name='update-check', daemon=True).start()
        timer = threading.Timer(self.timeout + 0.5, self._check_deadline, args=(gen,))   # 화면 상태는 출처와 따로 마감
        timer.daemon = True
        timer.start()

    def _check_deadline(self, gen):
        with self._lock:
            expired = self._gen == gen and self._s['phase'] == 'checking'
            if expired:
                self._gen += 1                                    # 늦게 오는 결과는 버린다
                self._checking = False
                self._s.update(phase='none', error_code='timeout')
        if expired:
            self._log('업데이트 조회가 %.1f초 안에 끝나지 않아 넘어감' % self.timeout)

    def start_download(self):
        with self._lock:
            if self._s['phase'] not in ('available', 'failed') or not self._release:
                return {'ok': False, 'error': '받을 새 버전이 없습니다.'}
            if self.exe is None:
                return {'ok': False, 'error': MESSAGES['not_frozen']}
            if self.busy and self.busy():
                return {'ok': False, 'error': MESSAGES['busy']}
            lock = _FileLock(self.root / 'locks' / ('%s.lock' % self.slug))
            if not lock.acquire():
                return {'ok': False, 'error': MESSAGES['busy_other']}
            self._cancel.clear()
            self._s.update(phase='downloading', percent=0, error='')
        threading.Thread(target=self._download_and_apply, args=(lock,), name='update-download', daemon=True).start()
        return {'ok': True}

    def cancel(self):
        self._cancel.set()
        return {'ok': True}

    def dismiss(self):
        with self._lock:
            self._s['notice'] = ''
            if self._s['phase'] == 'failed':
                self._s.update(phase='available', error='')
        return {'ok': True}

    @property
    def applying(self):
        return self._s['phase'] == 'applying'

    # ---- 뒤 스레드
    def _set(self, **kw):
        with self._lock:
            self._s.update(kw)

    def _set_if(self, gen, **kw):
        """조회 결과는 그 조회가 아직 유효하고(마감 전) 상태가 「확인 중」일 때만 반영한다."""
        with self._lock:
            if self._gen != gen or self._s['phase'] != 'checking':
                return False
            self._s.update(kw)
            return True

    def _check(self, gen=None):
        if gen is None:
            with self._lock:
                gen = self._gen
        try:
            self._consume_last_result()
            self._cleanup()
            release = self.source.fetch(self.policy, self.timeout, self.user_agent)
            route = getattr(self.source, 'last_route', '')
            if release.prerelease or release.draft or not is_official(release.tag) or not is_newer(release.tag, self.current):
                self._log('업데이트 없음 (최신 %s, 지금 %s%s)' % (release.tag, self.current, ', ' + route if route else ''))
                return self._set_if(gen, phase='none')
            assets = pick_assets(release, self.prefix)
            with self._lock:
                if self._gen != gen or self._s['phase'] != 'checking':
                    self._log('늦게 온 조회 결과라 버림: %s' % release.tag)
                    return
                self._release, self._assets = release, assets
                self._s.update(phase='available', latest=release.tag)
            self._log('새 버전 발견: %s (%s)' % (release.tag, route or release.origin))
        except UpdateError as e:
            self._log('업데이트 조회 끝(조용히 넘어감): %s %s' % (e.code, e))
            self._set_if(gen, phase='none', error_code=e.code)
        except Exception as e:                                    # noqa: BLE001
            self._log('업데이트 조회 오류(조용히 넘어감): %r' % (e,))
            self._set_if(gen, phase='none', error_code='unknown')
        finally:
            with self._lock:
                if self._gen == gen:
                    self._checking = False

    def _download_and_apply(self, lock=None):
        try:
            exe, sums = self._assets
            staged = download_update(self._release, exe, sums, policy=self.policy, dest_dir=self.root / self.slug,
                                     user_agent=self.user_agent, cancel=self._cancel, read_timeout=self.timeout,
                                     total_timeout=self.download_total,
                                     progress=lambda got, total: self._set(percent=min(100, got * 100 // max(1, total))))
            self._apply(staged)
        except UpdateError as e:
            self._log('업데이트 실패: %s %s' % (e.code, e))
            if e.code == 'cancelled':
                self._set(phase='available', percent=0, error='')
            else:
                self._set(phase='failed', error=e.user_text, error_code=e.code)
        except Exception as e:                                    # noqa: BLE001
            self._log('업데이트 오류: %r' % (e,))
            self._set(phase='failed', error='예상하지 못한 오류가 났습니다.', error_code='unknown')
        finally:
            if lock is not None:
                lock.release()

    def _apply(self, staged):
        if self.busy and self.busy():
            raise UpdateError('busy')
        if file_sha256(staged.path) != staged.sha256:             # 받은 뒤 바뀌었는지 실행 직전에 한 번 더
            staged.path.unlink(missing_ok=True)
            raise UpdateError('hash_mismatch')
        self._set(phase='applying', percent=100)
        self._write_resume(staged)
        token = secrets.token_hex(12)
        hfile = self.root / 'handoff' / (token + '.json')
        try:
            old = self.exe.resolve()
            if not _write_json(hfile, {'state': 'target', 'target': _target_identity(old, os.getpid())}):
                raise OSError('옛 런처 인계 기록을 저장하지 못했습니다')
            command = [str(staged.path), FINISH_FLAG, str(old), str(os.getpid()), HANDOFF_FLAG, token]
            if parse_version(self.current) is not None:
                command += [FROM_FLAG, str(self.current)]            # 「방금 업데이트로 바뀜」 표시에 적을 옛 판(기록용)
            child = spawn(command, self.popen, str(staged.path.parent))
        except OSError as e:
            _drop_resume(self.root, self.slug)
            raise UpdateError('launch', str(e)) from None
        try:
            end = time.monotonic() + self.handoff_timeout
            while True:
                info = _read_json(hfile)
                if info.get('state') == 'ready':
                    break
                if info.get('state') == 'refused':
                    _kill(child)
                    code = info.get('code') if info.get('code') in MESSAGES else 'launch'
                    raise UpdateError(code, '새 런처가 거부: %s' % str(info.get('reason', ''))[:160])
                code = _exit_code(child)
                if code is not None:
                    info = _read_json(hfile)
                    if info.get('state') == 'refused' and info.get('code') in MESSAGES:
                        raise UpdateError(info['code'], '새 런처가 거부: %s' % str(info.get('reason', ''))[:160])
                    raise UpdateError('launch', '새 런처가 준비 전에 끝남(종료 코드 %s)' % code)
                if time.monotonic() >= end:
                    _kill(child)                                  # 아직 아무것도 바꾸지 않은 상태(준비 전)라 멈춰도 안전
                    raise UpdateError('handoff')
                time.sleep(0.05)
            if self.busy and self.busy():                          # 그사이 설치·되돌리기가 시작됐으면 인계를 취소하고 창을 열어 둔다
                _write_json(hfile, {'state': 'abort'})
                raise UpdateError('busy')
        except UpdateError:
            if _read_json(hfile).get('state') != 'abort':
                hfile.unlink(missing_ok=True)
            _drop_resume(self.root, self.slug)
            raise
        self._log('새 런처가 준비됐습니다. 이 런처를 종료합니다.')
        if self.exit_fn:
            # exit_fn(창 닫기 등)이 화면 스레드 대기에 걸려도 새 런처가 기다리다 포기하지 않게 강제 종료 타이머를 먼저 건다(12-21 검토 5번)
            # exit_fn 이 정상으로 돌아오면(시험·창 없는 사용) 타이머를 거두고, 돌아오지 못하고 멈춰 있을 때만 강제 종료한다
            timer = threading.Timer(max(0.0, self.exit_grace), self._hard_exit, (0,))
            timer.daemon = True
            timer.start()
            try:
                self.exit_fn()
            finally:
                timer.cancel()

    def _consume_last_result(self):
        """지난 업데이트 결과를 한 번 읽고 지운다. slug 가 적힌 결과는 그 게임 런처만 읽는다(같은 폴더를 쓰는 다른 게임 런처는 건드리지 않음)."""
        path = self.root / 'last_update.json'
        data = _read_json(path)
        if not data:
            return
        if data.get('slug') and data.get('slug') != self.slug:
            return
        try:
            path.unlink()
        except OSError:
            return
        if data.get('ok') is False and data.get('restore_path'):   # 되돌리기까지 실패: 되돌렸다고 말하지 않고 남은 이전 판 파일을 알려 준다
            self._set(notice='업데이트를 끝내지 못했고 이전 런처로 되돌리지도 못했습니다. 이전 런처는 같은 폴더의 「%s」 파일로 남아 있습니다.'
                             % Path(str(data['restore_path'])).name[:80], notice_kind='bad')
        elif data.get('ok') is False:
            self._set(notice='이전 업데이트가 끝나지 않아 원래 버전으로 계속합니다. (%s)' % str(data.get('error', ''))[:120], notice_kind='bad')

    # ---- 패치 설치 자동 이어가기
    def _write_resume(self, staged):
        """[업데이트]로 넘어가기 직전(옛 런처): 지금 우리 패치가 깔려 있으면 인계 기록에 남긴다. 아니면 기록을 지운다."""
        if self.patch_installed is None:
            return
        try:
            installed = self.patch_installed() is True
        except Exception as e:                                    # noqa: BLE001  확인 실패는 「깔려 있지 않음」으로(자동 설치 안 함)
            self._log('패치 설치 여부 확인 실패(이어가기 안 함): %r' % (e,))
            installed = False
        path = _resume_path(self.root, self.slug)
        if not installed:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
            return
        _write_json(path, {'v': 1, 'slug': self.slug, 'patch_installed': True, 'from_version': str(self.current),
                           'to_version': str(staged.version), 'sha256': staged.sha256, 'at': time.time()})
        self._log('인계 기록: 우리 패치가 깔려 있음 → 새 런처가 설치를 이어감')

    def _take_resume(self):
        """다시 켠 새 런처: 인계 기록을 한 번 읽고 지운다. 이 게임·이 판·1시간 안·「설치돼 있었음」일 때만 돌려준다."""
        path = _resume_path(self.root, self.slug)
        data = _read_json(path)
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
        if (data.get('v') == 1 and data.get('slug') == self.slug and data.get('patch_installed') is True
                and _same_version(data.get('to_version'), self.current) and _fresh(data.get('at'), RESUME_MAX_AGE)):
            self._log('인계 기록 확인: 업데이트 전에 패치가 깔려 있었음(%s → %s)' % (data.get('from_version'), self.current))
            return data
        if data:
            self._log('인계 기록이 이 런처와 맞지 않아 버림')
        return None

    def _take_updated(self):
        """다시 켠 새 런처: 교체 마무리가 남긴 「방금 업데이트로 바뀜」 표시를 한 번 읽고 지운다.
        이 게임·이 판(to_version = 지금 판)·1시간 안일 때만 돌려준다. 표시는 게임마다 파일이 따로라 다른 게임 것은 건드리지 않는다."""
        path = _updated_path(self.root, self.slug)
        data = _read_json(path)
        if not data:
            return None
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
        if data.get('v') == 1 and data.get('slug') == self.slug and _same_version(data.get('to_version'), self.current) \
                and _fresh(data.get('at'), UPDATED_MAX_AGE):
            self._log('방금 업데이트로 바뀜 표시 확인(%s → %s)' % (data.get('from_version') or '이전 판', self.current))
            return data
        self._log('방금 업데이트로 바뀜 표시가 이 런처와 맞지 않아 버림')
        return None

    @property
    def resume_pending(self):
        """패치 설치를 이어갈 차례인가(init() 이 화면에 알려 준다). 옛 런처 기록 또는 「방금 업데이트로 바뀜」 표시가 있을 때."""
        return self._resume is not None or self._updated is not None

    def resume_install(self, status_fn, running_fn=None, *, patched_states=None):
        """다시 켠 새 런처: 평소와 같은 확인을 거쳐 설치를 이어갈지 정한다. 한 번만 동작한다(두 기록이 다 있어도 한 번).
        status_fn: 런처의 status()(정품·원본 해시·게임 버전 확인 결과, can_install 포함), running_fn: 게임 실행 중이면 True.
        * 옛 런처 기록(resume)이 있으면 그것을 따른다(업데이트 전에 패치가 깔려 있었음).
        * 기록 없이 「방금 업데이트로 바뀜」 표시만 있으면(첫 전환) 지금 상태가 patched_states(이 판·이전 판 패치)일 때만 이어가고,
          원본 그대로면 알림 없이 하지 않는다(reason 'not_patched').
        반환 {'run': 이어서 설치할지, 'text': 화면 알림, 'reason': 기록용 코드, 'via': 'record'|'updated'}. 알림은 배너(set_notice)에도 띄운다.
        실제 설치는 화면이 평소 설치 흐름(start('install'))으로 시작하므로 정품·해시·버전 확인이 그대로 한 번 더 돈다."""
        record, flag = self._resume, self._updated
        self._resume = self._updated = None
        if record is None and flag is None:
            return {'run': False, 'text': '', 'reason': 'none'}
        states = tuple(patched_states or self.patched_states)
        via = 'record' if record is not None else 'updated'
        decision = resume_decision(status_fn, running_fn, patched_states=states, require_patched=record is None)
        decision['via'] = via
        self._log('패치 설치 이어가기(%s): %s (%s)' % ('옛 런처 기록' if via == 'record' else '방금 업데이트로 바뀜 표시',
                                                '설치 시작' if decision['run'] else '하지 않음', decision['reason']))
        if decision['text']:
            self.set_notice(decision['text'], 'info' if decision['reason'] in ('run', 'already') else 'bad')
        return decision

    def _cleanup(self):
        """지난 업데이트가 남긴 조각·받은 exe·오래된 인계 기록을 지운다. 다른 창이 받는 중(잠금)이면 건드리지 않는다."""
        lock = _FileLock(self.root / 'locks' / ('%s.lock' % self.slug))
        if not lock.acquire():
            return
        try:
            folder = self.root / self.slug
            try:
                for item in folder.iterdir():
                    if item.is_file():
                        try:
                            item.unlink(missing_ok=True)
                        except OSError:
                            pass                                  # 실행 중인 마무리 exe 등은 잠겨 있어 남는다
            except OSError:
                pass
            try:
                limit = time.time() - 24 * 3600
                for item in (self.root / 'handoff').iterdir():
                    if item.is_file() and item.stat().st_mtime < limit:
                        item.unlink(missing_ok=True)
            except OSError:
                pass
        finally:
            lock.release()
