"""[공개하지 않음] Steam 정품 확인.

배포판의 이 파일은 설치하기 전에 Steam 설치본과 게임 소유를 확인한다. 우회에 쓰일 수 있어 코드를 공개하지 않는다.
이 자리 파일은 다른 파일이 부르는 이름만 남긴 것이고, 확인을 통과시키지 않는다(verify 는 언제나 거부).

배포판의 이 파일이 하는 일 가운데 백신이나 보안 프로그램에 보일 수 있는 것은 README.md 의 표에 적었다.
"""
import sys
from pathlib import Path

LAUNCHER_GONE = ('런처 파일이 원래 자리에 없습니다. 런처를 끄고, 압축 파일은 일반 폴더에 푼 뒤 다시 켜 주세요. '
                 '파일이 보이지 않으면 홈페이지에서 다시 받아 주세요.')


class GenuineError(Exception):
    pass


def launcher_gone():
    """켜져 있는 런처 exe 가 원래 자리에서 없어졌는가(옮김·지워짐·압축 프로그램의 임시 폴더 정리)."""
    return bool(getattr(sys, 'frozen', False)) and not Path(sys.executable).is_file()


def verify(*args, **kwargs):
    raise GenuineError('공개본에는 정품 확인이 없어 설치할 수 없습니다. 배포한 런처를 써 주세요.')
