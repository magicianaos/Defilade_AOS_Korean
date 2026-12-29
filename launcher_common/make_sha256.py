"""릴리즈에 같이 올릴 SHA256.txt 만들기 (자기 업데이트가 이 파일로 받은 exe 를 확인한다).

  python launcher_common\\make_sha256.py <런처.exe> [출력 폴더]

출력 폴더를 안 주면 exe 와 같은 폴더에 SHA256.txt 를 쓴다. 한 줄 형식: <sha256 64자>  <exe 파일 이름>
GitHub 릴리즈에는 exe 와 이 SHA256.txt 를 함께 올려야 업데이트 기능이 새 버전을 받을 수 있다.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from launcher_common.updater import file_sha256  # noqa: E402


def make(exe, out_dir=None):
    exe = Path(exe)
    if not exe.is_file() or exe.suffix.lower() != '.exe':
        raise SystemExit('exe 파일이 아닙니다: %s' % exe)
    target = Path(out_dir or exe.parent) / 'SHA256.txt'
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text('%s  %s\n' % (file_sha256(exe), exe.name), encoding='utf-8', newline='\n')
    return target


if __name__ == '__main__':
    if len(sys.argv) not in (2, 3):
        raise SystemExit(__doc__)
    print(make(*sys.argv[1:]))
