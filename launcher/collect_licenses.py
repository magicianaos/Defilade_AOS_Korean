"""빌드 환경(venv)에 설치된 꾸러미의 라이선스 원문과 버전을 licenses 폴더에 모은다."""
from pathlib import Path
import importlib.metadata
import json
import sys

HERE = Path(__file__).resolve().parent
out = HERE / 'licenses'
out.mkdir(exist_ok=True)
versions = {}
for distribution in importlib.metadata.distributions():
    name = distribution.metadata['Name']
    if name.lower() in ('pip', 'setuptools'):
        continue
    versions[name] = distribution.version
    for item in distribution.files or []:
        if item.name.lower().startswith(('license','copying','notice')) and ('dist-info' in str(item) or name.lower() in str(item).lower()):
            source = Path(distribution.locate_file(item))
            if source.is_file():
                label = name.replace('-', '_') + '_' + item.name
                (out / label).write_bytes(source.read_bytes())
base = Path(sys.base_prefix)
for name in ('LICENSE.txt','LICENSE'):
    if (base / name).is_file():
        (out / 'Python_LICENSE.txt').write_bytes((base / name).read_bytes())
(out / 'Dependency_Versions.json').write_text(json.dumps(versions, indent=2), encoding='utf-8')
(out / 'Fan_Translation_Notice.txt').write_text('AOS 비공식 팬 번역입니다. Defilade(Steam) 구매가 필요합니다. 게임 통 파일을 배포하지 않으며, 설치할 때 사용자 PC 의 Defilade.pck 에서 화면 글을 다루는 게임 스크립트만 고칩니다(바뀌는 부분의 원본은 게임 폴더에 백업). 한글 표시는 함께 설치되는 ko.ttf(Noto Sans KR 굵기 600 고정 수정본, SIL Open Font License 1.1)를 사용하며, 게임 설정에서 함께 설치되는 다른 글꼴 7개(모두 SIL Open Font License 1.1, 원본 파일 그대로)로 바꿀 수 있습니다.', encoding='utf-8')
print('License files:', len(list(out.iterdir())))
