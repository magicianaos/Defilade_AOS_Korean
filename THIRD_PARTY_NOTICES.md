# 외부 구성품과 라이선스

배포판에 쓰는 외부 구성품입니다. 저장소 맨 위의 `LICENSE`(MIT)는 KR-AOS 가 쓴 것에만 적용되고, 아래 구성품에는 적용되지 않습니다. 이 저장소에는 라이선스 원문만 있고, 글꼴과 라이브러리 파일은 없습니다.
원문은 `launcher/licenses/`, 버전 기록은 `launcher/licenses/Dependency_Versions.json` 에 있습니다.

| 구성품 | 쓰는 곳 | 라이선스 | 원문 파일 |
| --- | --- | --- | --- |
| Python 3.11 | 런처 실행 | PSF License 등 | `Python_LICENSE.txt` |
| pywebview 6.2.1 | 런처 창 | BSD-3-Clause | `pywebview_LICENSE` |
| Bottle 0.13.4 | 런처 창 | MIT | `bottle_LICENSE` |
| pythonnet 3.2.1 | 런처 창 | MIT | `pythonnet_LICENSE` |
| clr_loader 0.3.1 | 런처 창 | MIT | `clr_loader_LICENSE` |
| cffi 2.1.1 | 런처 창 | 원문 참고 | `cffi_LICENSE` |
| pycparser 3.12 | 런처 창 | BSD-3-Clause | `pycparser_LICENSE` |
| proxy-tools 0.1.0 | 런처 창 | BSD(아래 설명) | `proxy_tools_LICENSE.txt` |
| setuptools 65.5.0(안에 함께 든 묶음 포함) | 런처 실행 | MIT 등(묶음별) | `setuptools_LICENSE`, `setuptools_vendored_LICENSES.txt` |
| Microsoft.Web.WebView2 1.0.3856.49 DLL(pywebview 에 동봉) | 런처 창 | BSD 계열 | `Microsoft_WebView2_LICENSE.txt`, `Microsoft_WebView2_NOTICE.txt` |
| domJSON 0.1.2(pywebview 에 동봉, © 2013 Alex Zaslavsky) | 런처 창 | MIT | 따로 둔 원문 없음 |
| typing_extensions 4.16.0 | 런처 창 | PSF 계열 | `typing_extensions_LICENSE` |
| packaging 26.3 | 빌드 | Apache-2.0 또는 BSD-2-Clause | `packaging_LICENSE`, `packaging_LICENSE.APACHE`, `packaging_LICENSE.BSD` |
| PyInstaller 6.22.3 | exe 묶기 | GPL-2.0 과 부트로더 예외, 일부 Apache-2.0 | `pyinstaller_COPYING.txt` |
| pyinstaller-hooks-contrib 2026.10 | exe 묶기 | GPL·Apache-2.0(파일별) | `pyinstaller_hooks_contrib_LICENSE` |
| altgraph 0.17.5 | exe 묶기 | MIT | `altgraph_LICENSE` |
| pywin32-ctypes 0.2.3 | exe 묶기 | BSD-3-Clause | `pywin32_ctypes_LICENSE.txt` |
| pycryptodome 4.8.0 | 뺀 설치 코드 | BSD-2-Clause, 퍼블릭 도메인 | `pycryptodome_LICENSE`, `pycryptodome_LICENSE.rst` |
| zstandard 0.26.0 | 뺀 설치 코드 | BSD-3-Clause | `zstandard_LICENSE`, 안에 든 Zstandard 는 `zstd_LICENSE.txt` |
| pefile 2024.8.26 | 뺀 설치 코드 | MIT | `pefile_LICENSE` |
| godot-cpp(godot-4.5-stable, 커밋 e83fd0904c13356ed1d4c3d09f8bb9132bdc6b77) | 한글용 DLL 에 포함 | MIT | `godot-cpp_LICENSE.md` |
| Noto Sans KR 2.004(굵기를 고정하고 이름을 바꾼 수정본) | 기본 한글 글꼴 | SIL OFL 1.1 | `KR-AOS_NotoSansKR_OFL.txt` |
| Pretendard 1.3.9 SemiBold (© 2021 Kil Hyung-jin, Reserved Font Name 'Pretendard') | 고를 수 있는 글꼴 | SIL OFL 1.1 | `KR-AOS_Pretendard_OFL.txt` |
| IBM Plex Sans KR 1.001 SemiBold (© 2017 IBM Corp., Reserved Font Name 'Plex') | 고를 수 있는 글꼴 | SIL OFL 1.1 | `KR-AOS_IBMPlexSansKR_OFL.txt` |
| 나눔고딕 3.020 Bold (© 2010 NHN Corporation, Reserved Font Name 'Nanum' 등) | 고를 수 있는 글꼴 | SIL OFL 1.1 | `KR-AOS_NanumGothic_OFL.txt` |
| 나눔명조 2.032 ExtraBold (© 2010 NHN Corporation, Reserved Font Name 'Nanum' 등) | 고를 수 있는 글꼴 | SIL OFL 1.1 | `KR-AOS_NanumMyeongjo_OFL.txt` |
| 고운돋움 2.000 (© 2021 The Gowun Dodum Project Authors) | 고를 수 있는 글꼴 | SIL OFL 1.1 | `KR-AOS_GowunDodum_OFL.txt` |
| 도현 1.001 (© 2018 The Do Hyeon Project Authors) | 고를 수 있는 글꼴 | SIL OFL 1.1 | `KR-AOS_DoHyeon_OFL.txt` |
| Neo둥근모 1.601 (© 2017-2021 Eunbin Jeong (Dalgona.), Reserved Font Name 'Neo둥근모' 등) | 고를 수 있는 글꼴 | SIL OFL 1.1 | `KR-AOS_NeoDunggeunmo_OFL.txt` |

- **proxy-tools 0.1.0**: PyPI 배포본에는 라이선스 원문 파일이 없고, 배포 정보에는 MIT, 소스 머리말에는 Werkzeug 에서 가져온 BSD 라고 적혀 있습니다(저작권 표시: 2013 Armin Ronacher, 2014 Jonathan Tushman 이 고침). v1.5.21 까지는 배포판 고지문에 이 원문이 빠져 있었고, v1.5.22 부터 소스 머리말에 맞춰 BSD 원문과 저작권 표시를 실었습니다.
- Microsoft Edge WebView2 런타임, Visual Studio C++ 도구와 Windows SDK 는 Microsoft 의 조건을 따릅니다. 이 저장소에 넣지 않았습니다.
- SCons 4.11.1(MIT)은 DLL 빌드 도구입니다. 이 저장소에 넣지 않았습니다.
- v1.5.22 수동 설치 zip 에는 Sentry for Godot 2.4.0(MIT)의 DLL 하나가 들어 있고, 라이선스 원문은 그 zip 의 「라이선스_고지.txt」에 있습니다. 이 저장소에는 넣지 않았습니다.
- Defilade, Sentry DLL, Steam 관련 파일은 각 권리자의 것이며 이 저장소에 없습니다.
