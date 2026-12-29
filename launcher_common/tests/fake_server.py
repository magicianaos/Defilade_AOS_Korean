"""모의 시험용 가짜 GitHub 서버(내 PC 127.0.0.1 에서만 열림). 실제 인터넷·실제 릴리즈는 건드리지 않는다."""
from __future__ import annotations

import hashlib
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

REPO = 'aos/Fake_Launcher'


class FakeGitHub:
    def __init__(self, tag='v2.2.10', exe_name=None, exe_bytes=None):
        self.tag = tag
        self.exe_name = exe_name or ('Fake_KR_Patch_%s.exe' % tag)
        self.exe_bytes = exe_bytes if exe_bytes is not None else (b'MZ' + bytes(range(256)) * 4096)   # 약 1MB 가짜 exe
        self.prerelease = False
        self.draft = False
        self.with_sums = True
        self.sums_hash = None            # None 이면 진짜 값, 문자열이면 그 값(어긋난 값 시험)
        self.declared_size = None        # 릴리즈 JSON 에 적힌 크기 (None 이면 진짜 크기)
        self.api_status = 200            # 403 이면 조회 제한
        self.api_delay = 0               # 응답을 이 시간(초) 늦춤 (멈춘 서버 시험)
        self.api_redirect = None         # 조회가 다른 주소로 넘어감
        self.api_headers = {}            # 조회 응답에 더할 머리글(Retry-After, X-RateLimit-Reset 등)
        self.api_raw = None              # 조회 응답 본문을 이 바이트로 바꿈(깨진 JSON 시험)
        self.with_digest = False         # GitHub 처럼 자산에 digest(sha256:...)를 적음
        self.digest_override = None      # digest 를 이 값으로(어긋난 값 시험)
        self.exe_state = None            # 자산 state (None 이면 칸 없음, 'starter' 면 올리는 중)
        self.extra_assets = []           # 더 붙일 자산 [{'name':..., 'size':...}]
        self.stall_after = 0             # exe_mode='stall': 이 바이트만큼 보내고 멈춤
        self.exe_mode = 'ok'             # ok / cut(받다가 끊김) / nocl_short(길이 없이 짧게) / slow / stall(보내다 멈춤) / redirect
        self.sums_mode = 'ok'            # ok / trickle(SHA256.txt 를 0.3초마다 1바이트씩) / hang(SHA256.txt 응답 전에 오래 멈춤)
        self.requests = []
        self.extra = {}
        self._server = None

    # ---- 시작·끝
    @property
    def base(self):
        return 'http://127.0.0.1:%d' % self._server.server_address[1]

    def start(self):
        fake = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'

            def log_message(self, *a):
                pass

            def do_GET(self):
                fake.requests.append(self.path)
                if self.path.startswith('/repos/'):
                    return fake._api(self)
                if self.path in fake.extra:                   # 임의 경로(허브 목록 등)
                    body = fake.extra[self.path]
                    self.send_response(200); self.send_header('Content-Length', str(len(body))); self.end_headers(); self.wfile.write(body)
                    return
                if self.path.startswith('/dl/') or '/releases/download/' in self.path:
                    return fake._download(self)
                self.send_error(404)

        self._server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self._server.daemon_threads = True
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return self

    def stop(self):
        self._server.shutdown()
        self._server.server_close()

    def downloads(self):
        return [p for p in self.requests if p.startswith('/dl/')]

    def api_calls(self):
        return [p for p in self.requests if p.startswith('/repos/')]

    # ---- 응답
    def release_json(self):
        exe = {'name': self.exe_name, 'browser_download_url': '%s/dl/%s' % (self.base, self.exe_name),
               'size': self.declared_size if self.declared_size is not None else len(self.exe_bytes)}
        if self.with_digest or self.digest_override:
            exe['digest'] = self.digest_override or 'sha256:' + hashlib.sha256(self.exe_bytes).hexdigest()
        if self.exe_state is not None:
            exe['state'] = self.exe_state
        assets = [exe]
        if self.with_sums:
            assets.append({'name': 'SHA256.txt', 'browser_download_url': '%s/dl/SHA256.txt' % self.base, 'size': 100})
        for extra in self.extra_assets:
            assets.append({'name': extra['name'], 'browser_download_url': '%s/dl/%s' % (self.base, extra['name']), 'size': extra.get('size', 10)})
        return {'tag_name': self.tag, 'prerelease': self.prerelease, 'draft': self.draft, 'assets': assets,
                'html_url': '%s/release' % self.base}

    def sums_text(self):
        return '%s  %s\n' % (self.sums_hash or hashlib.sha256(self.exe_bytes).hexdigest(), self.exe_name)

    def _api(self, h):
        if self.api_delay:
            time.sleep(self.api_delay)
        if self.api_redirect:
            h.send_response(302); h.send_header('Location', self.api_redirect); h.send_header('Content-Length', '0'); h.end_headers()
            return
        if self.api_status != 200:
            h.send_response(self.api_status)
            for k, v in self.api_headers.items():
                h.send_header(k, v)
            h.send_header('Content-Length', '0'); h.end_headers()
            return
        body = self.api_raw if self.api_raw is not None else json.dumps(self.release_json()).encode()
        try:
            h.send_response(200); h.send_header('Content-Type', 'application/json'); h.send_header('Content-Length', str(len(body))); h.end_headers()
            h.wfile.write(body)
        except OSError:                                  # 시간 초과로 클라이언트가 먼저 끊은 경우
            pass

    def _download(self, h):
        if h.path.endswith('SHA256.txt'):
            body = self.sums_text().encode()
            if self.sums_mode == 'hang':
                time.sleep(6)
            h.send_response(200); h.send_header('Content-Length', str(len(body))); h.end_headers()
            try:
                if self.sums_mode == 'trickle':
                    for i in range(len(body)):
                        h.wfile.write(body[i:i + 1]); h.wfile.flush(); time.sleep(0.3)
                else:
                    h.wfile.write(body)
            except OSError:
                pass
            return
        data, mode = self.exe_bytes, self.exe_mode
        if mode == 'redirect':
            h.send_response(302); h.send_header('Location', 'http://evil.invalid/x.exe'); h.send_header('Content-Length', '0'); h.end_headers()
            return
        h.send_response(200)
        if mode == 'nocl_short':                       # 길이를 알리지 않고 절반만 보낸 뒤 정상 종료
            h.send_header('Connection', 'close'); h.end_headers()
            h.wfile.write(data[:len(data) // 2]); h.close_connection = True
            return
        h.send_header('Content-Length', str(len(data)))
        h.end_headers()
        try:
            if mode == 'cut':                          # 길이는 다 알려 놓고 절반만 보내고 끊음
                h.wfile.write(data[:len(data) // 2]); h.wfile.flush(); h.close_connection = True
                h.connection.close()
            elif mode == 'stall':                      # 조금 보내고 연결은 연 채로 멈춤(무진행)
                h.wfile.write(data[:self.stall_after]); h.wfile.flush(); time.sleep(8)
            elif mode == 'slow':
                for i in range(0, len(data), 64 * 1024):
                    h.wfile.write(data[i:i + 64 * 1024]); h.wfile.flush(); time.sleep(0.15)
            else:
                h.wfile.write(data)
        except OSError:
            pass
