@echo off
setlocal
pushd "%~dp0..\build\xnu-window"
if errorlevel 1 exit /b 1
set "TMP=%CD%"
set "TEMP=%CD%"
set "VSCMD_SKIP_SENDTELEMETRY=1"
call "%ProgramFiles%\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat" >nul
if errorlevel 1 exit /b 1
cl.exe /nologo /std:c11 /W4 /WX /O2 /LD /I. ..\..\tests\native\xnu_window_view.c /link /OUT:windows-only.dll /EXPORT:jh_window_oracle
exit /b %ERRORLEVEL%
