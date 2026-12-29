@echo off
setlocal
pushd "%~dp0.."
if not exist build\erhai mkdir build\erhai
pushd build\erhai
set "TMP=%CD%"
set "TEMP=%CD%"
where cl.exe >nul 2>&1
if errorlevel 1 (
  call "%ProgramFiles%\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat" >nul
  if errorlevel 1 exit /b 1
)
for %%s in (c5dee36fa8637bc6b558168fc0609f5ae8750547 8ba1bacd308cd8c9f370867ffa0f331450a854c4) do (
  cl.exe /nologo /std:c11 /W4 /WX /O2 /LD /FI"%~dp0..\tests\native\erhai_types.h" ..\..\refs\yzddmr6\onepluspad-2pro-macos\%%s\boot\darwin\ErhaiMemoryFdt.c /link /OUT:%%s.dll /EXPORT:em_parse_fdt
  if errorlevel 1 exit /b 1
)
exit /b 0