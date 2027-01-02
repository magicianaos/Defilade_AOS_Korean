# 대리 DLL 빌드(Windows x64, Visual Studio 2022 C++ 도구, Python 의 SCons 4.11.1 필요).
# 이 폴더 옆(저장소 맨 위)에 godot-cpp 를 godot-4.5-stable(커밋 e83fd0904c13356ed1d4c3d09f8bb9132bdc6b77)로 받아 둔다.
# 런처에 넣는 DLL(v1.5.18·v1.5.20·v1.5.21·v1.5.22 가 같은 파일)은 같은 SCons 인자로 빌드했다(이 공개본에서는 작업 폴더·기록 폴더를 다루는 줄만 뺐다).
# 수동 설치 DLL(v1.5.19·v1.5.20·v1.5.21·v1.5.22 가 같은 파일)은 같은 godot-cpp 라이브러리에 kraos_proxy.cpp 하나를 cl 로 직접 컴파일해 링크했다. 그래서 이 파일로 만든 DLL 은 배포한 것과 바이트가 다르다.
# 결과: dll_proxy\bin\product\libsentry.windows.release.x86_64.dll
param([string]$Python = 'python')
$ErrorActionPreference = 'Stop'
if (-not (Test-Path (Join-Path $PSScriptRoot '..\godot-cpp\SConstruct'))) { throw 'godot-cpp 폴더가 없습니다.' }
Push-Location $PSScriptRoot
try {
    & $Python -B -c 'import sys; from SCons.Script import main; main()' platform=windows target=template_release arch=x86_64 build_profile=build_profile.json -j2
    if ($LASTEXITCODE -ne 0) { throw 'SCons 빌드 실패' }
} finally {
    Pop-Location
}
