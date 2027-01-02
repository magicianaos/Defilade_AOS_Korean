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
    if name.lower() == 'pip':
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
# 원문이 설치본에 들어 있지 않은 것(proxy_tools)과 다른 묶음 안에 든 것(zstd·WebView2·setuptools 하위 묶음), Fan_Translation_Notice.txt 는 손으로 넣은 파일을 그대로 쓴다.
# 빠진 것은 build.py 의 audit_licenses 가 빌드 전에 멈춘다.
print('License files:', len(list(out.iterdir())))
