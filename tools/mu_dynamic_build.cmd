@echo off
setlocal
pushd "%~dp0..\build\mu_dynamic" || exit /b 1
set "TMP=%CD%"
set "TEMP=%CD%"
where cl.exe >nul 2>&1
if errorlevel 1 (
  call "%ProgramFiles%\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat" >nul
  if errorlevel 1 exit /b 1
)
cl.exe /nologo /std:c11 /W4 /WX /O2 /LD /I. ..\..\tests\native\mu_dynamic_oracle.c ..\..\drivers\handoff\JinghuDynamic.c ..\..\drivers\handoff\JinghuMemory.c /link /OUT:mu_dynamic.dll /EXPORT:mu_dynamic_oracle /EXPORT:jh_dynamic_validate /EXPORT:jh_plan
exit /b %ERRORLEVEL%
