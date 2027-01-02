"""Defilade 한글패치 런처 exe 만들기 + 설치 자료 감사 + 자체 점검 + 릴리즈 폴더 정리.

[공개본 안내] 배포한 exe 를 어떻게 묶는지 보여 주려고 공개한다. 이 저장소만으로는 끝까지 돌지 않는다.
  설치 자료(payload: 번역 표·글꼴·덧씌움·대리 DLL·모드), 보호된 게임 자료를 다루는 모듈, 정품 확인, 아이콘과 화면 그림,
  릴리즈 노트 틀, 제보 설정이 들어 있지 않기 때문이다. 뺀 자리마다 「[뺌]」이나 「[공개하지 않음]」이라고 적었다.

    <venv>\\Scripts\\python.exe build.py --release-dir <릴리즈 폴더> --build-root <작업 폴더> [--payload-dir <payload>] [--release-json <release.json>] [--no-run]

--no-run 은 만든 exe 의 자체 점검(exe 실행)을 건너뛴다(빌드 기록에 건너뜀으로 남음).
파일 버전 정보를 넣고, UPX 압축을 끄고, PATH 에 있는 개발 도구 폴더의 DLL 이 딸려 오지 않게 PATH 를 줄여 빌드한다.
부트로더는 PyInstaller 공식 소스로 직접 빌드해 넣은 venv 를 쓴다.

게임 폴더에는 쓰지 않는다. 빌드 기록·PyInstaller 작업은 <작업 폴더>\\launcher\\ 아래.
릴리즈 폴더에는 exe, RELEASE_NOTES.md, SHA256.txt, THIRD_PARTY_NOTICES.md 만 둔다.
"""
from pathlib import Path
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(HERE))
import kr_fonts  # noqa: E402

RELEASE_FILE = Path(sys.argv[sys.argv.index('--release-json') + 1]).resolve() if '--release-json' in sys.argv else HERE / 'release.json'
RELEASE = json.loads(RELEASE_FILE.read_text(encoding='utf-8'))
VERSION = RELEASE['version']
NAME = f'Defilade_KR_Patch_{VERSION}'
PAYLOAD_FILES = {'manifest.json', 'ko.json', 'ko.ttf', 'KR-AOS_NotoSansKR_OFL.txt', 'kraos_proxy.dll', '_kraos_overlay.pck', *kr_fonts.FILES, 'mod/main.gd', 'mod/mod.json', 'mod/scripts.json', 'mod/remap.pck', 'mod/battle.pck'}   # v1.5: 업데이트 안전망 2개, v1.5.15: 고를 수 있는 글꼴과 라이선스
SCRIPT_COUNT_TEXTS = ('launcher.py', 'ui/app.js', 'ui/index.html', 'licenses/Fan_Translation_Notice.txt', 'RELEASE_NOTES.template.md')   # 릴리즈 노트 틀은 이 저장소에 없다
# 파이썬 묶음 이름으로 찾을 수 없는, 다른 묶음 안에 든 것의 원문
EXTRA_LICENSES = ('Python_LICENSE.txt', 'zstd_LICENSE.txt', 'Microsoft_WebView2_LICENSE.txt', 'Microsoft_WebView2_NOTICE.txt', 'setuptools_vendored_LICENSES.txt')
RELEASE_ALLOWED = {f'{NAME}.exe', 'RELEASE_NOTES.md', 'SHA256.txt', 'THIRD_PARTY_NOTICES.md'}
FORBIDDEN_IN_EXE = ('defilade.pck', 'defilade.exe', '.gdc', '.gd', 'zh_cn.json', 'project.binary', 'steam_api64.dll',
                    'libsentry.windows.release.x86_64.dll', 'kraos_sentry_orig.dll', 'libgodotsteam.windows.template_release.x86_64.dll')


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda: f.read(4 * 1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def write_version_info(build_dir):
    """exe 속성 창에 보이는 제품명·제작자·설명·판(PyInstaller --version-file)."""
    nums = [int(x) for x in re.match(r'v?(\d+(?:\.\d+)*)', VERSION)[1].split('.')]
    quad = tuple((nums + [0, 0, 0, 0])[:4])
    fields = {'CompanyName': 'KR-AOS', 'ProductName': 'Defilade 한글패치 런처',
              'FileDescription': 'Defilade 한글패치 런처 (비공식 팬 번역)', 'FileVersion': '.'.join(map(str, quad)),
              'ProductVersion': '.'.join(map(str, quad)), 'InternalName': NAME, 'OriginalFilename': NAME + '.exe',
              'LegalCopyright': 'KR-AOS · 비공식 팬 제작물 · https://kr-aos.win'}
    strings = ', '.join('StringStruct(%r, %r)' % item for item in fields.items())
    text = ('VSVersionInfo(ffi=FixedFileInfo(filevers=%r, prodvers=%r, mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),\n'
            '  kids=[StringFileInfo([StringTable(%r, [%s])]), VarFileInfo([VarStruct(%r, [1042, 1200])])])\n') % (quad, quad, '041204B0', strings, 'Translation')
    path = build_dir / 'version_info.txt'
    path.write_text(text, encoding='utf-8')
    return path


def clean_build_env():
    """파이썬·윈도 폴더만 남긴 PATH. PyInstaller 는 PATH 에서 DLL 을 찾아 담으므로 다른 도구 폴더가 섞이지 않게 한다."""
    root = Path(os.environ['SystemRoot'])
    path = [Path(sys.executable).parent, Path(sys.base_prefix), root / 'System32', root, root / 'System32' / 'Wbem',
            root / 'System32' / 'WindowsPowerShell' / 'v1.0']
    return dict(os.environ, PATH=os.pathsep.join(map(str, path)))


def bootloader_sha():
    import PyInstaller
    return sha(Path(PyInstaller.__file__).parent / 'bootloader' / 'Windows-64bit-intel' / 'runw.exe')


def check_version_stamp(release):
    from changelog import CHANGELOG
    number = lambda v: (re.match(r'v?(\d+(?:\.\d+)*)', str(v)) or [None, None])[1]   # noqa: E731
    if number(release.get('version')) != number(CHANGELOG[0]['version']):
        raise SystemExit('빌드 중단: release.json 의 버전(%s)이 changelog.py 맨 위(%s)와 다릅니다.' % (release.get('version'), CHANGELOG[0]['version']))


def audit_payload(payload):
    import defilade_patch as D
    def require(condition, detail):
        if not condition:
            raise ValueError(f'설치 자료 감사 실패: {detail}')

    manifest = json.loads(D._safe(payload, 'manifest.json').read_text(encoding='utf-8'))
    want = ('Defilade', int(D.APP_ID), D.EXE_NAME, RELEASE['game_version'], RELEASE['steam_build'], RELEASE.get('payload_version', VERSION))
    got = tuple(manifest.get(k) for k in ('game', 'steam_appid', 'exe', 'game_version', 'steam_build', 'patch_version'))
    require(got == want, ('manifest 머리 값이 다름', got, want))
    require((D.GAME_VERSION, D.STEAM_BUILD) == (RELEASE['game_version'], RELEASE['steam_build']), "(D.GAME_VERSION, D.STEAM_BUILD) == (RELEASE['game_version'], RELEASE['steam_build'])")
    require(list(RELEASE.get('supported_builds', [RELEASE['steam_build']])) == list(D.SUPPORTED_BUILDS) == list(manifest['builds']), '지원 빌드 목록이 다름')
    for build, b in manifest['builds'].items():
        spec = D.BUILDS[build]
        require((b['pck_sha256'], b['pck_size'], b['exe_sha256'], b['game_version']) == (spec['pck_sha'], spec['pck_size'], spec['exe_sha'], spec['game_version']), build)
    actual = {p.relative_to(payload).as_posix() for p in payload.rglob('*') if p.is_file()}
    require(actual == PAYLOAD_FILES, ('예상하지 못한 payload 파일', sorted(actual ^ PAYLOAD_FILES)))
    for item in manifest['files']:
        f = D._safe(payload, item['src'])
        require(f.stat().st_size == item['size'] and sha(f) == item['sha256'], item['src'])
    ko = json.loads((payload / 'ko.json').read_text(encoding='utf-8'))
    require(len(ko['messages']) == manifest['translation_lines'] >= manifest.get('table_lines', 0) > 6000, "len(ko['messages']) == manifest['translation_lines'] >= manifest.get('table_lines', 0) > 6000")
    net = manifest.get('net') or {}
    require(net.get('version') == manifest['patch_version'], '업데이트 안전망 항목이 없거나 판이 다름')
    for key in ('dll', 'overlay'):
        f = D._safe(payload, net[key]['src'])
        require(f.stat().st_size == net[key]['size'] and sha(f) == net[key]['sha256'], key)
    require(net['dll']['sha256'] not in D.sentry_origs(), '안전망 DLL 이 게임 원래 파일과 같음')
    require(net['sentry_sha256'] == {b: D.BUILDS[b]['sentry_sha'] for b in manifest['builds']}, '원래 Sentry 확인값이 판별표와 다름')
    require(set(net['exe_sha256']) == {D.BUILDS[b]['exe_sha'] for b in manifest['builds']}, "set(net['exe_sha256']) == {D.BUILDS[b]['exe_sha'] for b in manifest['builds']}")
    # [공개하지 않음] 덧씌움 줄 수를 번역 표와 대조하는 검사
    require([i['path'] for i in manifest['mod']] == [f'{D.MOD_DIR}/{n}' for n in D.MOD_FILES], 'DefiladeSE 용 모드 항목이 없거나 다름')
    for i in manifest['mod']:
        f = D._safe(payload, i['src'])
        require(f.stat().st_size == i['size'] and sha(f) == i['sha256'], i['src'])
    total = sum((payload / n).stat().st_size for n in PAYLOAD_FILES)
    print(f'설치 자료 감사 통과: 번역 {len(ko["messages"])}줄 · 글꼴 · OFL · 업데이트 안전망(대리 DLL·덧씌움 {net["overlay"]["lines"]}줄) · 지원 빌드 {"·".join(manifest["builds"])} ({total / 1e6:.1f}MB)', flush=True)
    return manifest, total


def audit_licenses(versions, lic):
    """묶이는 파이썬 묶음마다 라이선스 원문(<이름>_…)이 licenses 폴더에 있어야 한다."""
    names = [p.name.lower() for p in lic.iterdir() if p.stat().st_size]
    absent = [n for n in versions if not any(f.startswith(tuple(n.lower().replace('-', '_') + s for s in ('_license', '_copying'))) for f in names)]
    absent += [n for n in EXTRA_LICENSES if n.lower() not in names]
    if absent:
        raise RuntimeError('라이선스 원문이 없는 묶음: %s' % absent)


def audit_script_count(manifest, texts):
    """안내 글에 적힌 「스크립트 N개」가 이 판이 실제로 고치는 수와 같아야 한다."""
    counts = sorted({len(b['resources']) for b in manifest['builds'].values()})
    want = '스크립트 %s개' % '~'.join(str(n) for n in dict.fromkeys((counts[0], counts[-1])))
    for path in texts:
        if want not in path.read_text(encoding='utf-8'):
            raise RuntimeError('%s 의 스크립트 수가 실제(%s)와 다름' % (path.name, want))


def stage_ui(build_dir):
    """화면 파일 + 홈페이지 목록(games.json)으로 다른 AOS 한글화 기본 목록을 만든다. [뺌] 목록 파일과 그림 3장은 이 저장소에 없다."""
    ui = build_dir / 'ui_stage'
    if ui.exists():
        shutil.rmtree(ui)
    shutil.copytree(HERE / 'ui', ui)
    site = REPO / 'site' / 'games.json'
    games = json.loads(site.read_text(encoding='utf-8')) if site.is_file() else []
    (ui / 'games.json').write_text(json.dumps(games, ensure_ascii=False, indent=1), encoding='utf-8')
    rows = [{k: str(g.get(k, '')) for k in ('slug', 'name_ko', 'name_en', 'status_label', 'version', 'game_version')} | {'last_patch_date': str(g.get('patch_date') or g.get('posted') or '')}
            for g in (games['games'] if isinstance(games, dict) else games)]
    # 이 런처의 판(release.json)이 홈페이지 목록보다 새것이면 디필레이드 줄만 이 판 문구로(홈페이지 반영 전에 빌드해도 최신으로 보이게)
    rel = RELEASE
    for row in rows:
        if row['slug'] == 'defilade':
            row.update({'version': rel['version'], 'last_patch_date': rel['release_date'].replace('-', '.'),
                        'game_version': f"Steam 앞서 해보기 {rel['game_version']} (빌드 {' · '.join(rel['supported_builds'])}) 지원"})
    (ui / 'catalog-fallback.js').write_text('window.LOCAL_CATALOG = ' + json.dumps(rows, ensure_ascii=False) + ';', encoding='utf-8')
    return ui, len(rows)


def render_notes(target, manifest, exe):
    template = (HERE / 'RELEASE_NOTES.template.md').read_text(encoding='utf-8')
    values = {'VERSION': VERSION, 'EXE_NAME': exe.name, 'EXE_SIZE': f'{exe.stat().st_size:,}', 'EXE_SHA256': sha(exe),
              'GAME_VERSION': manifest['game_version'], 'STEAM_BUILD': manifest['steam_build'],
              'BUILDS_TEXT': '·'.join(manifest['builds']), 'TABLE_LINES': f"{manifest['table_lines']:,}",
              'EXTRA_LINES': f"{manifest['extra_lines']:,}", 'TRANSLATION_LINES': f"{manifest['translation_lines']:,}",
              'BUILD_HASHES': '\n'.join(f"- Steam 빌드 {b}({x['game_version']}): 지원 원본 `Defilade.pck` SHA-256 `{x['pck_sha256']}` → 설치 결과 `{x['patched_pck_sha256']}`"
                                        for b, x in manifest['builds'].items()),
              'RELEASE_DATE': RELEASE.get('release_date', '')}
    for k, v in values.items():
        template = template.replace('{{' + k + '}}', v)
    assert '{{' not in template, '릴리즈 노트에 채우지 못한 자리가 있습니다'
    (target / 'RELEASE_NOTES.md').write_text(template, encoding='utf-8', newline='\n')


def render_notices(target, manifest):
    lic = HERE / 'licenses'
    versions = json.loads((lic / 'Dependency_Versions.json').read_text(encoding='utf-8'))
    parts = [f'# THIRD-PARTY NOTICES — Defilade AOS Korean {VERSION}', '',
             '이 런처는 비공식 팬 제작 한글패치입니다. 게임 원본 파일은 어떤 형태로도 동봉하지 않습니다. '
             '설치할 때 사용자 PC 의 Steam 정품 `Defilade.pck`(지원 빌드 ' + ', '.join(f"{b}: SHA-256 `{x['pck_sha256']}`" for b, x in manifest['builds'].items()) + ')에서 화면 글을 다루는 게임 스크립트(' + str(len(manifest['builds'][next(iter(manifest['builds']))]['resources'])) + '개)를 고칩니다.', '',
             '업데이트 안전망(v1.5): 게임 폴더의 Sentry 확장 DLL(`libsentry.windows.release.x86_64.dll`, 원래 SHA-256 ' + ', '.join(sorted({f"`{v}`" for v in manifest['net']['sentry_sha256'].values()})) + ')을 같은 폴더에서 `kraos_sentry_orig.dll` 로 이름만 바꿔 보존하고, 그 자리에 AOS 가 만든 대리 DLL(godot-cpp 사용, SHA-256 `' + manifest['net']['dll']['sha256'] + '`)을 둡니다. 대리 DLL 은 원래 DLL 을 그대로 불러 이어 주고, `KR-AOS_Korean\\_kraos_overlay.pck`(한국어 표만 든 덧씌움)와 `ko.ttf` 를 불러옵니다. 원래 DLL 파일은 동봉하지 않습니다.', '',
             '## 구성 요소', '| 구성 요소 | 용도 | 라이선스 |', '| --- | --- | --- |',
             '| ko.ttf (Noto Sans KR 2.004 가변 글꼴에서 굵기 600 을 고정한 수정본, 이름 「Noto Sans KR KR-AOS SemiBold」) | 게임 폴더 `KR-AOS_Korean\\ko.ttf` 로 설치되는 한글 글꼴 | SIL Open Font License 1.1 (© 2014-2021 Adobe, Reserved Font Name \'Source\') — 전문 아래 수록, 설치 때 `KR-AOS_Korean\\KR-AOS_NotoSansKR_OFL.txt` 로 함께 복사 |',
             *[f"| {f['file']} ({f['about']}) — 원본 파일 그대로 | 게임 설정 「한글 글꼴」 칸에서 고를 수 있는 글꼴, 게임 폴더 `KR-AOS_Korean` 에 설치 | SIL Open Font License 1.1 — 원문 아래 {f['ofl'][1]}, 글꼴과 함께 복사. 받은 곳 {f['url']} |" for f in kr_fonts.EXTRA],
             '| Python 3.11 런타임 | 런처 실행 | Python Software Foundation License 등 — 전문 수록 |',
             '| PyInstaller / pyinstaller-hooks-contrib | 단일 exe 만들기 | GPL 2.0 + 부트로더 예외 / Apache 2.0·GPL — 전문 수록 |',
             '| pywebview, bottle, pythonnet, clr_loader, cffi, pycparser, proxy_tools, typing_extensions, packaging, altgraph, pywin32-ctypes, setuptools(안에 함께 든 묶음 포함) | 런처 화면·실행 | 각 라이선스 전문 수록 |',
             '| Microsoft.Web.WebView2 1.0.3856.49 DLL (pywebview 에 동봉) | 런처 화면 | BSD 계열 — 전문·고지 수록 |',
             '| domJSON 0.1.2 (pywebview 에 동봉, © 2013 Alex Zaslavsky) | 런처 화면 | MIT |',
             '| pefile, pycryptodome, zstandard(Zstandard 1.6.0 포함) | 설치 | 각 라이선스 전문 수록 |',
             '| godot-cpp (godot-4.5-stable, 커밋 e83fd0904c13356ed1d4c3d09f8bb9132bdc6b77) | 업데이트 안전망 대리 DLL(`kraos_proxy.dll` → 게임 폴더 `libsentry.windows.release.x86_64.dll`)에 정적으로 링크 | MIT License (© 2017-present Godot Engine contributors) — 전문 아래 godot-cpp_LICENSE.md |',
             '| 런처 화면 그림(bg.jpg·card.jpg·logo.jpg) | AOS 런처 공용 틀 | AOS 한글화 런처 공용 자산(출처 기록 없음) |', '',
             '## 의존성 버전 기록', '```json', json.dumps(versions, indent=2, ensure_ascii=False), '```', '']
    absent = [f['ofl'][1] for f in kr_fonts.EXTRA if not (lic / f['ofl'][1]).is_file()]
    if absent:
        raise RuntimeError('고지문에 실을 글꼴 라이선스 원문이 없습니다: %s' % absent)
    for f in sorted(lic.iterdir()):
        if f.name in ('Dependency_Versions.json',):
            continue
        parts += [f'## {f.name}', '```', f.read_text(encoding='utf-8', errors='replace').rstrip(), '```', '']
    (target / 'THIRD_PARTY_NOTICES.md').write_text('\n'.join(parts), encoding='utf-8', newline='\n')


def audit_exe(exe):
    from PyInstaller.archive.readers import CArchiveReader
    archive = CArchiveReader(str(exe))
    names = [n.replace(chr(92), '/') for n in archive.toc]
    payload = sorted(n for n in names if n.startswith('payload/'))
    if payload != sorted('payload/' + n for n in PAYLOAD_FILES):
        raise RuntimeError('exe 안 설치 자료가 예상과 다릅니다: %s' % payload)
    bad = [n for n in names if n.lower().rsplit('/', 1)[-1] in FORBIDDEN_IN_EXE
           or (n.lower().endswith(('.gdc', '.pck')) and n not in ('payload/_kraos_overlay.pck', 'payload/mod/remap.pck', 'payload/mod/battle.pck'))]   # 덧씌움(한국어 표만)은 허용
    import defilade_patch as D
    # [공개하지 않음] 설치 엔진이 쓰는 파일이 정해 둔 것만 들어 있는지 확인
    absent = [n for n in (*D.ENGINE_FILES, 'release.json') if n not in names]
    if absent:
        raise RuntimeError('런처 준비 확인이 찾는 파일이 exe 안에 없습니다: %s' % absent)
    proxy = archive.extract(next(n for n in archive.toc if n.replace(chr(92), '/') == 'payload/kraos_proxy.dll'))
    if hashlib.sha256(proxy).hexdigest() in D.sentry_origs():
        raise RuntimeError('exe 안 안전망 DLL 이 게임 원래 Sentry DLL 입니다')
    if bad:
        raise RuntimeError('exe 안에 게임 파일로 보이는 것이 있습니다: %s' % bad[:5])
    # [뺌] 제보 설정 파일의 모양 확인. 아래 웹후크 주소 확인은 배포판과 같다
    for n in archive.toc:
        if n.endswith(('.py', '.json', '.js', '.html', '.txt', '.md')):
            blob = archive.extract(n)
            if b'discord.com/api/webhooks' in blob or b'discordapp.com/api/webhooks' in blob:
                raise RuntimeError('exe 안에 디스코드 웹후크 주소가 있습니다: %s' % n)
    print('exe 안 검사 통과: 게임 파일 0, 웹후크 주소 0, 설치 자료 %d개' % len(payload), flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--release-dir', required=True)
    parser.add_argument('--build-root', required=True)
    parser.add_argument('--payload-dir', default=None)
    parser.add_argument('--release-json', default=None)
    parser.add_argument('--size-limit-mb', type=float, default=30.0)
    parser.add_argument('--no-run', action='store_true')
    options = parser.parse_args()
    launcher_build = Path(options.build_root).resolve() / 'launcher'
    build_dir, dist_dir = launcher_build / 'build', launcher_build / 'dist'
    payload = Path(options.payload_dir).resolve() if options.payload_dir else launcher_build / 'payload'
    target = Path(options.release_dir)
    # [뺌] 제보 설정 파일 확인
    check_version_stamp(RELEASE)
    manifest, payload_size = audit_payload(payload)
    audit_licenses(json.loads((HERE / 'licenses' / 'Dependency_Versions.json').read_text(encoding='utf-8')), HERE / 'licenses')
    audit_script_count(manifest, [HERE / n for n in SCRIPT_COUNT_TEXTS])
    build_dir.mkdir(parents=True, exist_ok=True)
    ui, n_games = stage_ui(build_dir)
    print(f'다른 AOS 한글화 기본 목록: site\\games.json {n_games}개', flush=True)
    # [공개하지 않음] 배포판은 설치 엔진과 거기에 필요한 꾸러미도 함께 묶는다
    hidden = ['launcher_common.updater', 'launcher_common.cli', 'kr_fonts', 'defilade_patch', 'steam_verify', 'changelog']
    command = [sys.executable, '-m', 'PyInstaller', '--noconfirm', '--clean', '--onefile', '--windowed', '--noupx',
               '--version-file', str(write_version_info(build_dir)),
               '--name', NAME, '--distpath', str(dist_dir), '--workpath', str(build_dir / 'pyi'), '--specpath', str(build_dir),
               '--add-data', f'{payload}{os.pathsep}payload', '--add-data', f'{ui}{os.pathsep}ui',
               '--add-data', f'{HERE / "licenses"}{os.pathsep}licenses', '--add-data', f'{RELEASE_FILE}{os.pathsep}.',
               # [뺌] 제보 설정 파일, 빌드 훅 폴더
               '--paths', str(REPO), '--paths', str(HERE),      # [공개하지 않음] 설치 엔진 폴더
               *[x for h in hidden for x in ('--hidden-import', h)],
               # [뺌] --icon (출처 기록이 없는 아이콘 파일)
               '--collect-all', 'webview', '--collect-all', 'clr_loader', '--collect-all', 'pythonnet',
               str(HERE / 'launcher.py')]
    subprocess.run(command, check=True, env=clean_build_env())
    exe = dist_dir / (NAME + '.exe')
    if options.no_run:
        selftest = {'skipped': '--no-run: exe 를 실행하지 않음'}
    else:
        log = build_dir / 'frozen_selftest.json'
        result = subprocess.run([str(exe), '--selftest', '--log', str(log)])
        selftest = json.loads(log.read_text(encoding='utf-8')) if log.is_file() else {}
        checks = selftest.get('launcher_checks', {})
        if result.returncode != 0 or checks.get('launcher_common') is not True or selftest.get('launcher_version') != VERSION or selftest.get('engine') is not True or selftest.get('net') is not True or selftest.get('ready') is not True:
            raise RuntimeError('만든 exe 자체 점검 실패: %s' % json.dumps(selftest, ensure_ascii=False))
    if exe.stat().st_size > int(options.size_limit_mb * 1_000_000):
        raise RuntimeError('런처가 %sMB 제한을 넘었습니다 (%s바이트)' % (options.size_limit_mb, exe.stat().st_size))
    audit_exe(exe)
    target.mkdir(parents=True, exist_ok=True)
    released = target / exe.name
    shutil.copy2(exe, released)
    if sha(released) != sha(exe):
        raise RuntimeError('릴리즈 폴더로 복사한 exe 해시가 다릅니다')
    render_notes(target, manifest, released)
    render_notices(target, manifest)
    from launcher_common import make_sha256 as _ms
    _ms.make(released, target)
    extra = sorted({p.name for p in target.iterdir()} - RELEASE_ALLOWED)
    if extra:
        raise RuntimeError(f'릴리즈 폴더에 정해진 4개 밖의 파일이 있습니다: {extra}')
    report = {'filename': exe.name, 'size_bytes': exe.stat().st_size, 'sha256': sha(exe), 'payload_bytes': payload_size,
              'patched_pck_sha256': {b: x['patched_pck_sha256'] for b, x in manifest['builds'].items()}, 'frozen_selftest': selftest,
              'pyinstaller': __import__('PyInstaller').__version__, 'bootloader_runw_sha256': bootloader_sha(),
              'actual_game_install_verified': False, 'release_uploaded': False, 'website_uploaded': False}
    (build_dir / 'Build_Report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False, indent=1), flush=True)


if __name__ == '__main__':
    main()
