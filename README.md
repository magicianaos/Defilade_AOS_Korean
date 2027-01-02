# Defilade 한글패치: 런처와 한글용 DLL 소스

> **먼저 알아 두실 것**
>
> - 게임 v0.1.287(Steam 빌드 27839213) 기준이고, 앞 빌드 27764010(v0.1.283)도 지원합니다. **런처 소스(`launcher/`, `launcher_common/`)는 v1.5.22 런처, 한글용 DLL 소스(`dll_proxy/`)는 v1.5.22 수동 설치판**에 대응합니다.
> - 수동 설치판의 DLL 은 v1.5.19 부터 같은 파일입니다. 그래서 DLL 이 스스로 적는 판 이름은 v1.5.19 입니다.
> - v1.5.22 런처에 들어 있는 DLL 은 v1.5.18 런처의 것과 같은 파일입니다. 그 소스는 이 저장소의 `v1.5.18` 태그에 있습니다.
> - 태그는 소스를 올리기 전에 만들어져 앞 판의 소스를 가리킵니다. `v1.5.19`, `v1.5.20`, `v1.5.21` 태그는 v1.5.18 소스, `v1.5.22` 태그는 v1.5.21 소스입니다. v1.5.22 소스는 `main` 에서 보세요.

Steam 게임 Defilade 의 비공식 한글패치(만든 곳: KR-AOS)에서 **런처와 한글용 DLL 의 코드**를 공개한 것입니다.
런처가 내 PC 에서 무엇을 하는지 직접 읽어 볼 수 있게 하려고 올립니다.

- 이 소스만으로는 설치할 수 없고, 배포한 것과 같은 exe 도 만들 수 없습니다. 이유는 아래에 적었습니다.
- 한글패치는 [홈페이지의 게임 페이지](https://kr-aos.win/games/defilade)에서 받습니다.

## 런처가 하는 일

1. Steam 으로 설치한 Defilade 를 찾고, 정품인지와 지원하는 빌드인지 확인합니다.
2. 바꿀 부분의 원본을 게임 폴더 안에 보관한 뒤 `Defilade.pck` 에서 화면 글을 다루는 스크립트를 고칩니다. 빌드 27839213 과 27764010 모두 98개이고, 바뀌는 부분은 약 2.3MB 입니다(v1.5.22 설치 자료에서 센 값).
3. 번역 표, 글꼴, 한글용 DLL 을 넣습니다.
4. 런처 업데이트 전 패치 설치가 확인됐고(이전 런처의 기록이 없으면 새 런처가 이미 깔린 패치를 확인하고) 새 런처에서 게임 실행 여부와 설치 상태, 정품·지원 빌드 등 필요한 확인을 통과하면 새 패치 설치를 자동으로 시도합니다.
5. [원래대로 되돌리기]를 누르면 상태에 따라 다음과 같이 합니다.
   - 한글패치가 깔린 게임: 보관한 원본을 `Defilade.pck` 에 되쓰고, 파일 전체의 SHA-256이 원본과 같은지 쓰기 전과 쓴 뒤에 확인합니다. DLL 도 원래 것으로 돌리고 한국어 파일을 지웁니다.
   - 안전망(한글용 DLL 과 함께 넣는 파일)만 설치한 상태에서는 PCK를 그대로 둡니다. 백업과 맞지 않는 새 PCK는 안전망이 있으면 그대로 두고 안전망과 확인된 한국어 파일을 정리합니다. 안전망이 없으면 해당 복구 단계에서 오류를 안내합니다.
   - 사용자가 수정한 한국어 파일은 그대로 두며, 수정한 모드 순서 파일은 별도 이름으로 보존할 수 있습니다.

v1.5.22 수동 설치판은 런처 없이 세 개(`KR-AOS_Korean` 폴더, `libsentry.windows.release.x86_64.dll`, `kraos_sentry_orig.dll`)를 게임 폴더에 복사해 덮어쓰는 판입니다. `Defilade.pck` 와 `Defilade.exe` 를 고치지 않고, 게임을 켤 때 한글용 DLL 이 고친 스크립트를 이용자 폴더에 만들어 게임이 읽게 합니다. 자세한 것은 아래 「한글용 DLL 이 하는 일」에 있습니다.

DefiladeSE(다른 분이 만든 모드 도구)와 함께 쓰는 수동 설치판에는 DLL 이 없습니다. 번역 표 폴더와 모드 폴더를 복사하면 DefiladeSE 가 모드를 읽고, 모드가 고친 스크립트를 이용자 폴더에 만듭니다. 이 모드는 게임 스크립트의 차이 자료를 담고 있어 공개하지 않습니다. DefiladeSE 자체는 들어 있지 않습니다.

공개본에는 설치 자료가 없어서, 런처 창을 열면 「런처 파일이 없습니다: payload\manifest.json」이라는 안내가 나옵니다. 이 안내에 백신 이야기가 함께 나오지만, 공개본에서는 백신 때문이 아닙니다. 화면에도 공개본으로는 설치할 수 없다고 적어 두었습니다.

## 게임 폴더에서 바꾸는 파일

| 파일 | 바뀌는 내용 |
| --- | --- |
| `Defilade.pck` | 일부를 고치고, 자리에 안 들어가는 것은 파일 끝에 덧붙임 |
| `libsentry.windows.release.x86_64.dll` | 한글용 DLL 로 바꿈 |
| `kraos_sentry_orig.dll` | 런처: 원래 있던 위 DLL 의 이름을 바꿔 보존한 것. 수동 설치판(v1.5.21 부터): Sentry 가 공개한 [Sentry for Godot 2.4.0](https://github.com/getsentry/sentry-godot/releases/tag/2.4.0) 의 같은 DLL 을 이름만 바꿔 넣은 것(지원하는 두 빌드의 원래 DLL 과 SHA-256 이 같음) |
| `libsentry_orig.dll` | DefiladeSE 를 손으로 설치한 경우에만 다룸 |
| `KR-AOS_Korean\` | 번역 표, 글꼴과 글꼴 라이선스, 덧씌움 파일. 게임 실행 중에 상태 기록(`_kraos_status.json`)과 언어·글꼴 선택(`_kraos_language.cfg`, `_kraos_font.cfg`)이 생길 수 있음. 배포한 DLL 은 합친 표(`_kraos_merged.pck`)도 만들지만, 공개한 DLL 소스는 만들지 않음. 수동 설치판은 스크립트 자료(`scripts.json`, `remap.pck`, `battle.pck`)와 파일 목록(`files.txt`)도 넣고, 전투 프로세스의 상태 기록(`_kraos_status_battle.json`)도 생김 |
| `KR-AOS_한글패치_백업\Defilade\` | 되돌리기용 원본 바이트, 설치 기록, 복구 중 임시 작업 기록 |
| `mods\KR_AOS_Korean\` | DefiladeSE 와 함께 쓰는 모드. 런처는 DefiladeSE 가 있을 때만 넣고, DefiladeSE용 수동 설치판에도 들어 있음 |

경우에 따라 다음 파일도 생깁니다.

- `.aos-df-` 로 시작하는 파일: 설치하거나 되돌리는 동안 쓰는 임시 파일입니다. 끝나면 지웁니다. 중간에 꺼지거나 다른 프로그램이 파일을 잡고 있으면 남을 수 있습니다.
- `KR-AOS_한글패치_백업\Defilade\보관한_사용자_파일\`: 설치할 자리에 모르는 파일이 있을 때 먼저 복사해 두는 곳입니다.
- `KR-AOS_한글패치_백업\Defilade.b<빌드>_<시각>\`: 이전 게임 빌드의 백업을 이름만 바꿔 남긴 것입니다.
- `kraos_sentry_orig_<시각>.dll`: 같은 이름의 모르는 파일이 있을 때 이름만 바꿔 남긴 것입니다.
- `mods\KR_AOS_Korean\mod.user.json`(여러 개면 번호가 붙음): 사용자가 고친 모드 순서 파일을 되돌릴 때 남긴 것입니다.

게임 폴더 밖에서는 다음을 씁니다.

- 게임 설정 `display.cfg` 의 언어 값: 중국어 자리를 고른 상태면 영어로 바꿉니다. 한국어 선택은 위의 `_kraos_language.cfg` 에 따로 적습니다.
- `%APPDATA%\Godot\app_userdata\Defilade\kr_aos_korean`: DefiladeSE 용 모드가 만드는 파일
- `%APPDATA%\Godot\app_userdata\Defilade\kr_aos_scripts_defilade`: 수동 설치판의 DLL 이 만드는, 글이 한국어로 나오게 고친 스크립트 98개. 한글패치를 지운 뒤에는 이 폴더도 지워도 됩니다
- `%APPDATA%\Godot\app_userdata\Defilade\kr_aos_scripts_defilade_se`: DefiladeSE용 수동 설치판의 모드가 만드는 스크립트
- `%LOCALAPPDATA%\KR-AOS\Defilade`: 런처 설정과 기록, 게임 목록 사본
- `%LOCALAPPDATA%\KR-AOS\updates`: 받은 새 런처(받는 중에는 `.part`), 새 버전 확인 결과, 잠금 파일, 업데이트 기록
- 런처 exe 가 있는 폴더: 런처를 업데이트할 때 쓰기 시험 파일(`.kr-aos-write-<번호>.tmp`), `.new`, `.old.tmp`, `.old`. 교체 후 이전 런처 사본은 `.old`로 보관하며, 이전 런처로 되돌릴 때 이 파일을 사용합니다.

**기록에는 이 PC 의 실제 폴더 경로가 남을 수 있습니다.** 런처 설정과 기록(`launcher.json`, `launcher_log.txt`), 업데이트 기록(`finish_update.log`, `last_update.json`)에는 Steam, 게임, 런처의 위치가 그대로 적힐 수 있고, 거기에 Windows 사용자 이름이 들어 있을 수 있습니다. 남에게 보내기 전에 열어서 확인해 주세요.

## 인터넷에 연결하는 곳

| 주소 | 언제 | 이유 |
| --- | --- | --- |
| `api.github.com` | 런처를 켤 때 조회합니다. 15분 이내의 유효한 조회 캐시가 있거나 요청 제한·접속 또는 응답 오류 후 재시도 대기 중이면 GitHub에 다시 묻지 않습니다. | 새 버전이 있는지 확인 |
| `kr-aos.win/hub/catalog.json` | 위에서 접속 실패, 요청 제한(403·429), 서버 오류(5xx), 읽을 수 없는 답이 나왔거나 그 때문에 기다리는 동안. 「릴리즈 없음」(404) 같은 정상 답이면 쓰지 않음. 조회 마감까지 시간이 남아 있을 때만 이 목록을 확인합니다. | 새 버전이 있는지 확인 |
| `github.com`, `objects.githubusercontent.com`, `release-assets.githubusercontent.com` | [업데이트]를 눌렀을 때 | 새 런처 exe 받기. GitHub에서 찾았으면 `SHA256.txt` 또는 `SHA256SUMS.txt`를 받고, 두 파일이 있으면 `SHA256.txt`를 먼저 씁니다. GitHub 응답에 파일 해시도 있으면 체크섬 파일의 값과 대조합니다. 허브(위의 `catalog.json`)에서 찾았으면 목록의 해시를 씁니다. |
| `kr-aos.win/games.json` | 창이 초기화될 때 조회합니다. 5분 이내의 메모리 캐시를 재사용할 수 있고, 조회에 실패하면 저장한 목록이나 동봉 목록을 사용합니다. 공개본에는 동봉 목록이 없습니다. 그래서 공개본은 조회에 성공해도 받은 목록을 쓰지 못하고, 저장한 목록이 없으면 이 칸이 비어 있습니다. | 다른 한글화 목록 |
| 제보 중계 서버 | 배포판에서 제보를 [보내기] 했을 때 | 게임·패치 버전과 적은 글 보내기. 공개본에는 이 기능과 주소가 없음 |

- 새 버전 확인과 받기는 위 주소 밖으로 넘어가면 멈춥니다. 다른 한글화 목록(`games.json`)은 마지막 주소가 https 인지만 보고, 어느 사이트로 넘어갔는지는 확인하지 않습니다(`launcher/launcher.py의 다른 한글화 목록 조회`).
- 파이썬 소스로 켜도 새 버전 확인은 합니다. 런처를 바꾸는 업데이트는 배포한 exe 에서만 됩니다.
- 홈페이지 같은 링크 단추는 기본 브라우저로 엽니다.

### 업데이트 확인이 보장하는 범위

- 받은 파일의 **크기와 SHA-256** 이 배포한 곳에 적힌 값과 같은지 확인합니다. 받다가 깨지거나 받은 뒤 바뀐 파일은 걸러 냅니다.
- **누가 만든 파일인지는 따로 확인하지 않습니다.** 파일과 해시를 같은 배포 경로에서 받기 때문에, 그 경로에서 둘 다 바뀌면 알아내지 못합니다.
- 배포한 exe 에는 **코드 서명이 없습니다**(v1.5.22 런처 exe 에서 확인).

## 한글용 DLL 이 하는 일

`dll_proxy/src/kraos_proxy.cpp` 가 원래 Sentry DLL 자리에 들어가 다음을 합니다.

1. `kraos_sentry_orig.dll`(원래 Sentry DLL)을 불러옵니다. 기능 이름 49개 가운데 48개는 그대로 이어 주고, 시작 함수 하나는 이 DLL 이 먼저 받아 원래 것을 부릅니다(`dll_proxy/src/kraos_proxy.cpp:91`, `dll_proxy/src/sentry_exports.def`).
2. 게임 엔진에 한국어 표와 글꼴을 얹습니다(`dll_proxy/src/kraos_proxy.cpp:290`).
3. 게임이 업데이트되어 새 영어 줄이 생기면 한국어 표와 합칩니다. **배포한 DLL 은 합친 표를 파일로 만들어 다시 얹지만, 공개한 소스에는 그 부분이 없습니다.** 공개한 소스는 이때 원래의 한국어 덧씌움만 쓰므로 새 줄이 반만 번역된 것처럼 보일 수 있습니다.
4. 게임의 언어 설정을 위에 적은 대로 바꿉니다(`dll_proxy/src/kraos_proxy.cpp:588`).
5. **화면 글 한글화**: `KR-AOS_Korean\scripts.json` 이 있으면(수동 설치판 v1.5.19 부터), 게임이 첫 스크립트를 읽기 전에 화면 글을 다루는 스크립트 98개를 준비합니다(`dll_proxy/src/kraos_proxy.cpp:505`, `dll_proxy/src/script_store.hpp`). 스크립트 하나를 조립하는 함수는 `dll_proxy/src/script_rules.hpp:53` 의 `assemble_script` 입니다.
   - 이용자의 게임 파일에서 원본 스크립트를 읽고 SHA-256 이 아는 값인지 확인합니다. 자료에는 게임의 원래 스크립트가 들어 있지 않고 「원본의 몇 번째부터 몇 번째까지 그대로 둔다」는 번호와 KR-AOS 가 새로 쓴 부분만 있습니다. 새로 쓴 부분에는 게임 코드와 같은 짧은 조각(이름, 기호, 짧은 문장)이 있을 수 있습니다. 이 자료는 게임 코드 조각과 번역이 섞여 있어 이 저장소에는 넣지 않았습니다.
   - 둘을 합친 결과를 위에 적은 이용자 폴더에 만들고, 그 SHA-256 도 확인합니다. 만든 파일은 켤 때마다 다시 확인하고, 게임이 꺼질 때까지 다른 프로그램이 바꾸지 못하게 열어 둡니다.
   - **하나라도 맞지 않으면 하나도 쓰지 않고** 게임 원본 스크립트를 그대로 씁니다. 게임 업데이트로 스크립트가 바뀌었을 때도 이렇게 됩니다.
   - 혼자 하는 전투를 계산하는 화면 없는 프로세스에는 보고서 글에 필요한 6개만 씁니다.
6. 결과를 `_kraos_status.json`(전투 프로세스는 `_kraos_status_battle.json`)에 적습니다.

이 DLL 소스에는 인터넷 연결이나 다른 프로그램을 여는 코드가 없습니다. 원래 Sentry DLL 이 하는 일은 확인하지 않았습니다.

## 백신에 걸릴 수 있는 동작과 소스 위치

**런처 exe 는 여러 백신에서 탐지로 표시됩니다.** 앞 판인 v1.5.21 런처 exe 는 2026-12-30 검사에서 백신 67개 가운데 15개가 경고했습니다. v1.5.22 파일의 결과는 아래 바이러스토탈 주소에서 볼 수 있습니다.

| 파일 | 바이러스토탈 |
| --- | --- |
| v1.5.22 런처 exe | [검사 결과](https://www.virustotal.com/gui/file/b96bc0356fb77475a283019ee6ac172216f08951df17547622d924ce97c6100e) |
| v1.5.22 런처 zip | [검사 결과](https://www.virustotal.com/gui/file/d91d766682351f6ae3b31753112b4fd469d85cf5deeeeb95044b39668c3684f0) |
| v1.5.22 수동 설치 zip | [검사 결과](https://www.virustotal.com/gui/file/3a11a6bc9144afa8fc27a6e211a23cc2deadc4f1607f9d77f7f8a0d96e03763d) |
| v1.5.22 DefiladeSE용 수동 설치 zip | [검사 결과](https://www.virustotal.com/gui/file/447bf1412cbfe23b20bfaf4bfb943b6aaafaaf401ce8c995ddbb3574f1c18d8a) |
| v1.5.22 맥 시험판 zip | [검사 결과](https://www.virustotal.com/gui/file/669b251a90120b4bdb7038b3ac225dd0fc863f13f527c00adf780b35b8384c13) |
| 수동 설치판의 한글용 DLL(v1.5.19~v1.5.22 가 같은 파일) | 2026-12-29 에 1 / 66 (Cynet) |

원인은 조사하고 있으며 아직 모릅니다. 아래는 코드가 실제로 하는 일 가운데 백신이 눈여겨볼 수 있는 것입니다. 이 가운데 무엇이 경고의 원인인지는 확인하지 못했습니다.

| 동작 | 위치 |
| --- | --- |
| 게임 폴더의 DLL 을 바꿔 끼움 | `launcher/defilade_patch.py의 DLL 설치 처리` |
| 그 DLL 이 `kraos_sentry_orig.dll`(원래 Sentry DLL)을 불러옴 | `dll_proxy/src/kraos_proxy.cpp:99` |
| (수동 설치판) 게임이 켜질 때 고친 스크립트 파일을 이용자 폴더에 만들고 게임이 그것을 읽게 함 | `dll_proxy/src/script_store.hpp`, `dll_proxy/src/kraos_proxy.cpp:505` |
| 새 런처 exe 를 인터넷에서 받음 | `launcher_common/updater.py의 download_update` |
| 켜져 있는 런처를 새 exe 로 바꾸고 다시 켬 | `launcher_common/updater.py의 finish_update`, `launcher_common/updater.py의 _relaunch_and_confirm` |
| 이전 런처가 꺼지기를 기다리려고 프로세스를 엶 | `launcher_common/updater.py의 _ParentWaiter` |
| 교체 전, 준비를 거부하거나 제때 응답하지 않은 자식 프로세스의 종료를 시도함 | `launcher_common/updater.py의 _kill` |
| 교체 후 새 런처가 실행되지 않거나 시작을 알리기 전에 꺼지면 이전 런처 복구를 시도함. 살아 있으나 응답이 없으면 유예 시간까지 지켜보고 계속 실행 중이면 미확인으로 남김. | `launcher_common/updater.py의 _relaunch_and_confirm` |
| 창이 닫히지 않고 멈추면 이전 런처가 스스로를 강제로 끝냄 | `launcher_common/updater.py의 SelfUpdater._apply` |
| 같은 게임에 두 번 설치하지 않도록 Windows 잠금(뮤텍스)을 만듦 | `launcher/defilade_patch.py의 _operation_lock` |
| `tasklist` 로 게임이 켜져 있는지 확인 | `launcher/defilade_patch.py의 game_running` |
| 레지스트리와 Steam 폴더 목록에서 게임 위치를 찾음 | `launcher/defilade_patch.py의 steam_manifests` |
| exe 하나로 묶여 있어 켤 때 임시 폴더에 풀림 | `launcher/build.py의 main` |
| 정품 확인: 실행 중인 프로그램 조회, 파일 서명 확인, 런처를 한 번 더 실행, PowerShell 실행, 이 PC 의 Steam 기록 읽기, Steam 에 게임 소유 묻기 | 공개하지 않음 |

## v1.5.18 이후 고친 런처 동작

- (v1.5.22) 런처가 하는 일은 v1.5.21 과 같습니다. 지원 빌드와 안내 글을 고치고, 빠져 있던 라이선스 원문을 넣고, 빌드할 때 그 둘을 확인하는 검사를 더했습니다.
- (v1.5.21) 런처 동작은 v1.5.20 과 같습니다. 수동 설치 방법만 바뀌었습니다.
- (v1.5.20) 되돌릴 때 이전 판이 넣은 한국어 파일도 지웁니다. 사용자가 바꾼 파일은 그대로 남깁니다.
- 이전 런처가 아직 실행 중이면 교체 대상 경로를 그 프로세스의 이미지 경로와 대조합니다. 인계 기록이 있으면 경로, 프로세스 번호, 크기, SHA-256도 대조합니다. 인계 기록 없이 넘어오는 예전 방식에서는 런처 파일 안의 제품 정보를 확인합니다.
- 되돌리기는 복구 범위와 겹침을 검사한 뒤 원본 전체 해시를 미리 확인합니다. 쓰기 전에 바뀔 바이트와 작업 기록을 저장합니다. 작업이 중단되어 기록이 남으면 [원래대로 되돌리기]를 다시 눌러 복구를 이어갈 수 있습니다.
- 설치 준비와 빌드 감사는 설치 자료 안의 경로가 지정 폴더를 벗어나는지 확인합니다. 빌드 감사의 검사는 최적화 모드에서도 동작합니다.

## 뺀 것과 이유

- **정품 확인**: 우회에 쓰일 수 있습니다. 공개본은 언제나 설치를 거부합니다.
- **보호된 게임 자료를 다루는 코드**: 게임 자료를 보호하려고 뺐습니다.
- **번역 표와 스크립트를 고치는 규칙, 스크립트 자료를 만드는 도구**: 게임에서 나온 글과 코드가 들어 있습니다.
- **제보 기능과 서버 주소**: 서버 주소를 드러내지 않으려고 뺐습니다.
- **그림과 아이콘**: 출처 기록이 없습니다.

파일별 목록은 [제외목록.md](제외목록.md)에 있습니다. 코드 안에는 뺀 자리마다 「[뺌]」이나 「[공개하지 않음]」이라고 적었습니다.

## 같은 exe 를 만들 수 없는 이유

- 위에 적은 코드와 설치 자료가 없어서 `launcher/build.py` 가 끝까지 돌지 않습니다.
- 도구 버전은 적어 두었지만, 같은 입력으로 빌드해도 바이트까지 같은지는 확인하지 않았습니다.

그래서 이 소스로 배포한 exe 의 내용을 증명할 수는 없습니다. 받은 파일이 릴리즈에 올라온 파일과 같은지는 `SHA256.txt` 로 확인할 수 있지만, 누가 만들었는지까지 확인해 주지는 않습니다.

## 한글용 DLL 빌드해 보기

Windows, Visual Studio 2022 C++ 도구, Python, SCons 4.11.1 이 필요합니다. 저장소 맨 위에 godot-cpp 를 `godot-cpp` 폴더로 받고(버전은 `dll_proxy/build_proxy.ps1` 에 적음) 저장소 맨 위에서 실행합니다.

```
powershell -ExecutionPolicy Bypass -File dll_proxy\build_proxy.ps1
```

- 결과는 `dll_proxy\bin\product\libsentry.windows.release.x86_64.dll` 입니다. 배포한 DLL 과 빌드 방법이 조금 다르고 뺀 부분도 있어서 **바이트가 같지 않습니다.**
- 이 DLL 만으로는 한국어가 나오지 않습니다. 번역 표와 스크립트 자료(`KR-AOS_Korean` 폴더)는 이 저장소에 없습니다.

DLL 의 작은 시험은 「x64 Native Tools Command Prompt for VS 2022」에서 `dll_proxy\tests` 폴더로 가서 실행합니다.

```
cl /nologo /std:c++17 /utf-8 /EHsc /I..\src script_rules_test.cpp
.\script_rules_test.exe
cl /nologo /std:c++17 /utf-8 /EHsc /I..\src table_merge_test.cpp
.\table_merge_test.exe
```

`script_rules_test.exe` 를 인수 없이 돌리면 작은 확인만 합니다. 스크립트를 실제로 조립하는 시험에는 게임 스크립트로 만든 자료가 필요해서 이 저장소만으로는 돌릴 수 없습니다.

## 폴더

- `launcher/`: 런처 창, 설치·되돌리기, 빌드 파일, 외부 라이선스 원문
- `launcher_common/`: 런처 업데이트와 명령줄 기능
- `dll_proxy/`: 한글용 DLL 소스와 빌드 파일

시험은 저장소 맨 위에서 시작합니다(Windows, Python 3.11). **233개 가운데 40개 안팎이 실패합니다**(2026-12-30에 돌린 결과). 대부분은 이전 런처를 가짜 프로세스 번호나 가짜 파일로 대신하는 업데이트 시험이고, v1.5.18에서 넣은 교체 대상 검사가 그 가짜를 거부하기 때문입니다. 받다가 끊기는 상황을 흉내 내는 내려받기 시험 두 개는 될 때도 있고 안 될 때도 있습니다. 모의 서버와 임시 폴더를 사용하며, 일부 항목은 Python 자식 프로세스를 실행합니다.

```
py -3 -m unittest launcher_common/tests/test_cli.py launcher_common/tests/test_updater.py launcher_common/tests/test_update_flow.py launcher_common/tests/test_first_transition.py launcher_common/tests/test_review_fixes.py
cd launcher
py -3 -m unittest tests.test_steam_discovery
```

실제 Steam 설정을 읽는 시험 하나는 `KR_AOS_READ_REAL_STEAM`이 `1`일 때만 실행합니다. 아래 명령은 저장소 맨 위에서 실행하세요. 이 시험은 Steam 레지스트리와 라이브러리 목록을 읽습니다.

```
$env:KR_AOS_READ_REAL_STEAM = '1'
py -3 -m unittest launcher_common/tests/test_cli.py
Remove-Item Env:KR_AOS_READ_REAL_STEAM
```

## 라이선스

KR-AOS 가 쓴 코드와 문서에는 [MIT 라이선스](LICENSE)를 적용합니다. 저작권자는 AOS (KR-AOS), 2026 입니다.

저장소 맨 위 MIT 라이선스는 KR-AOS가 작성한 부분에 적용됩니다. 게임, 글꼴, 외부 구성품은 각각에 적용되는 조건을 따릅니다.

- **게임**: Defilade 와 그 안의 파일, 이름, 글은 게임 권리자의 것입니다. 이 저장소는 게임을 고치거나 배포할 권한을 주지 않습니다.
- **글꼴**: SIL Open Font License 1.1 을 따릅니다.
- **외부 구성품**: Python, pywebview, godot-cpp 등은 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)에 적은 조건을 따릅니다. `launcher/licenses/` 의 원문도 각 저작권자의 것입니다.
