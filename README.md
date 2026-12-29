# Defilade 한글패치: 런처와 한글용 DLL 소스

> **먼저 알아 두실 것**
>
> - 이 소스는 게임 v0.1.281과 Steam 빌드 27745943을 지원하는 KR-AOS v1.5.18에 대응합니다.
> - v1.5.18 런처는 설치 안내를 게임 빌드별 스크립트 97~98개와 백업 약 2.3MB로 바로잡았습니다.

Steam 게임 Defilade 의 비공식 한글패치(만든 곳: KR-AOS)에서 **런처와 한글용 DLL 의 코드**를 공개한 것입니다.
런처가 내 PC 에서 무엇을 하는지 직접 읽어 볼 수 있게 하려고 올립니다.

- 이 소스만으로는 설치할 수 없고, 배포한 것과 같은 exe 도 만들 수 없습니다. 이유는 아래에 적었습니다.
- 한글패치는 [홈페이지의 게임 페이지](https://kr-aos.win/games/defilade)에서 받습니다.

## 하는 일

1. Steam 으로 설치한 Defilade 를 찾고, 정품인지와 지원하는 빌드인지 확인합니다.
2. 바꿀 부분의 원본을 게임 폴더 안에 보관한 뒤 `Defilade.pck` 에서 화면 글을 다루는 스크립트를 고칩니다. 빌드 27745943·27745522·27743284는 98개, 27690032 는 97개이고, 바뀌는 부분은 약 2.3MB 입니다(v1.5.18 설치 자료에서 센 값).
3. 번역 표, 글꼴, 한글용 DLL 을 넣습니다.
4. 런처 업데이트 전 패치 설치가 확인됐고(이전 런처의 기록이 없으면 새 런처가 이미 깔린 패치를 확인하고) 새 런처에서 게임 실행 여부와 설치 상태, 정품·지원 빌드 등 필요한 확인을 통과하면 새 패치 설치를 자동으로 시도합니다.
5. [원래대로 되돌리기]를 누르면 상태에 따라 다음과 같이 합니다.
   - 한글패치가 깔린 게임: 보관한 원본을 `Defilade.pck` 에 되쓰고, 파일 전체의 SHA-256이 원본과 같은지 쓰기 전과 쓴 뒤에 확인합니다. DLL 도 원래 것으로 돌리고 한국어 파일을 지웁니다.
   - 안전망(한글용 DLL 과 함께 넣는 파일)만 설치한 상태에서는 PCK를 그대로 둡니다. 백업과 맞지 않는 새 PCK는 안전망이 있으면 그대로 두고 안전망과 확인된 한국어 파일을 정리합니다. 안전망이 없으면 해당 복구 단계에서 오류를 안내합니다.
   - 사용자가 수정한 한국어 파일은 그대로 두며, 수정한 모드 순서 파일은 별도 이름으로 보존할 수 있습니다.

공개본에는 설치 자료가 없어서, 런처 창을 열면 「런처 파일이 없습니다: payload\manifest.json」이라는 안내가 나옵니다. 이 안내에 백신 이야기가 함께 나오지만, 공개본에서는 백신 때문이 아닙니다. 화면에도 공개본으로는 설치할 수 없다고 적어 두었습니다.

## 게임 폴더에서 바꾸는 파일

| 파일 | 바뀌는 내용 |
| --- | --- |
| `Defilade.pck` | 일부를 고치고, 자리에 안 들어가는 것은 파일 끝에 덧붙임 |
| `libsentry.windows.release.x86_64.dll` | 한글용 DLL 로 바꿈 |
| `kraos_sentry_orig.dll` | 원래 있던 위 DLL 의 이름을 바꿔 보존한 것 |
| `libsentry_orig.dll` | DefiladeSE 를 손으로 설치한 경우에만 다룸 |
| `KR-AOS_Korean\` | 번역 표, 글꼴과 글꼴 라이선스, 덧씌움 파일. 게임 실행 중에 상태 기록(`_kraos_status.json`)과 언어·글꼴 선택(`_kraos_language.cfg`, `_kraos_font.cfg`)이 생길 수 있음. 배포한 DLL 은 합친 표(`_kraos_merged.pck`)도 만들지만, 공개한 DLL 소스는 만들지 않음 |
| `KR-AOS_한글패치_백업\Defilade\` | 되돌리기용 원본 바이트, 설치 기록, 복구 중 임시 작업 기록 |
| `mods\KR_AOS_Korean\` | DefiladeSE 가 있을 때만 넣는 모드 |

경우에 따라 다음 파일도 생깁니다.

- `.aos-df-` 로 시작하는 파일: 설치하거나 되돌리는 동안 쓰는 임시 파일입니다. 끝나면 지웁니다. 중간에 꺼지거나 다른 프로그램이 파일을 잡고 있으면 남을 수 있습니다.
- `KR-AOS_한글패치_백업\Defilade\보관한_사용자_파일\`: 설치할 자리에 모르는 파일이 있을 때 먼저 복사해 두는 곳입니다.
- `KR-AOS_한글패치_백업\Defilade.b<빌드>_<시각>\`: 이전 게임 빌드의 백업을 이름만 바꿔 남긴 것입니다.
- `kraos_sentry_orig_<시각>.dll`: 같은 이름의 모르는 파일이 있을 때 이름만 바꿔 남긴 것입니다.
- `mods\KR_AOS_Korean\mod.user.json`(여러 개면 번호가 붙음): 사용자가 고친 모드 순서 파일을 되돌릴 때 남긴 것입니다.

게임 폴더 밖에서는 다음을 씁니다.

- 게임 설정 `display.cfg` 의 언어 값: 중국어 자리를 고른 상태면 영어로 바꿉니다. 한국어 선택은 위의 `_kraos_language.cfg` 에 따로 적습니다.
- `%APPDATA%\Godot\app_userdata\Defilade\kr_aos_korean`: DefiladeSE 용 모드가 만드는 파일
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
- 배포한 exe 에는 **코드 서명이 없습니다**(v1.5.17 과 v1.5.18 준비판에서 확인).

## 한글용 DLL 이 하는 일

`dll_proxy/src/kraos_proxy.cpp` 가 원래 Sentry DLL 자리에 들어가 다음을 합니다.

1. 이름을 바꿔 둔 원래 DLL 을 불러옵니다. 기능 이름 49개 가운데 48개는 그대로 이어 주고, 시작 함수 하나는 이 DLL 이 먼저 받아 원래 것을 부릅니다(`dll_proxy/src/kraos_proxy.cpp:87`, `dll_proxy/src/sentry_exports.def`).
2. 게임 엔진에 한국어 표와 글꼴을 얹습니다(`dll_proxy/src/kraos_proxy.cpp:276`).
3. 게임이 업데이트되어 새 영어 줄이 생기면 한국어 표와 합칩니다. **배포한 DLL 은 합친 표를 파일로 만들어 다시 얹지만, 공개한 소스에는 그 부분이 없습니다.** 공개한 소스는 이때 원래의 한국어 덧씌움만 쓰므로 새 줄이 반만 번역된 것처럼 보일 수 있습니다.
4. 게임의 언어 설정을 위에 적은 대로 바꿉니다(`dll_proxy/src/kraos_proxy.cpp:367`).
5. 결과를 `_kraos_status.json` 에 적습니다.

이 DLL 소스에는 인터넷 연결이나 다른 프로그램을 여는 코드가 없습니다. 원래 Sentry DLL 이 하는 일은 확인하지 않았습니다.

## 백신에 걸릴 수 있는 동작과 소스 위치

바이러스토탈 검사에서 경고가 나온 수입니다(2026-12-29 기준).

| 파일 | 경고한 엔진 / 검사한 엔진 |
| --- | --- |
| v1.5.17 런처 exe | 17 / 68 |
| v1.5.18 준비판 런처 exe | 17 / 70 |
| v1.5.17 수동 설치 zip | 0 / 66 |

원인은 조사하고 있으며 아직 모릅니다. 아래는 코드가 실제로 하는 일 가운데 백신이 눈여겨볼 수 있는 것입니다. 이 가운데 무엇이 경고의 원인인지는 확인하지 못했습니다.

| 동작 | 위치 |
| --- | --- |
| 게임 폴더의 DLL 을 바꿔 끼움 | `launcher/defilade_patch.py의 DLL 설치 처리` |
| 그 DLL 이 이름을 바꾼 원래 DLL 을 불러옴 | `dll_proxy/src/kraos_proxy.cpp:95` |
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

## v1.5.18에서 고친 런처 동작

- 이전 런처가 아직 실행 중이면 교체 대상 경로를 그 프로세스의 이미지 경로와 대조합니다. 인계 기록이 있으면 경로, 프로세스 번호, 크기, SHA-256도 대조합니다. 인계 기록 없이 넘어오는 예전 방식에서는 런처 파일 안의 제품 정보를 확인합니다.
- 되돌리기는 복구 범위와 겹침을 검사한 뒤 원본 전체 해시를 미리 확인합니다. 쓰기 전에 바뀔 바이트와 작업 기록을 저장합니다. 작업이 중단되어 기록이 남으면 [원래대로 되돌리기]를 다시 눌러 복구를 이어갈 수 있습니다.
- 설치 준비와 빌드 감사는 설치 자료 안의 경로가 지정 폴더를 벗어나는지 확인합니다. 빌드 감사의 검사는 최적화 모드에서도 동작합니다.

## 뺀 것과 이유

- **정품 확인**: 우회에 쓰일 수 있습니다. 공개본은 언제나 설치를 거부합니다.
- **보호된 게임 자료를 다루는 코드**: 게임 자료를 보호하려고 뺐습니다.
- **번역 표와 스크립트를 고치는 규칙**: 게임에서 나온 글과 코드가 들어 있습니다.
- **제보 기능과 서버 주소**: 서버 주소를 드러내지 않으려고 뺐습니다.
- **그림과 아이콘**: 출처 기록이 없습니다.

파일별 목록은 [제외목록.md](제외목록.md)에 있습니다. 코드 안에는 뺀 자리마다 「[뺌]」이나 「[공개하지 않음]」이라고 적었습니다.

## 같은 exe 를 만들 수 없는 이유

- 위에 적은 코드와 설치 자료가 없어서 `launcher/build.py` 가 끝까지 돌지 않습니다.
- 도구 버전은 적어 두었지만, 같은 입력으로 빌드해도 바이트까지 같은지는 확인하지 않았습니다.

그래서 이 소스로 배포한 exe 의 내용을 증명할 수는 없습니다. 받은 파일이 릴리즈에 올라온 파일과 같은지는 `SHA256.txt` 로 확인할 수 있지만, 누가 만들었는지까지 확인해 주지는 않습니다.

## 폴더

- `launcher/`: 런처 창, 설치·되돌리기, 빌드 파일, 외부 라이선스 원문
- `launcher_common/`: 런처 업데이트와 명령줄 기능
- `dll_proxy/`: 한글용 DLL 소스와 빌드 파일

시험은 저장소 맨 위에서 시작합니다(Windows, Python 3.11). 이전 런처를 가짜 프로세스 번호나 가짜 파일로 대신하는 일부 업데이트 시험은 v1.5.18의 교체 대상 검사에서 실패합니다. 모의 서버와 임시 폴더를 사용하며, 일부 항목은 Python 자식 프로세스를 실행합니다.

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
