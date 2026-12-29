@echo off
setlocal
pushd "%~dp0.."
if not exist reports\mali mkdir reports\mali
set "TMP=%CD%\reports\mali"
set "TEMP=%CD%\reports\mali"
where cl.exe >nul 2>&1
if errorlevel 1 (
    call "%ProgramFiles%\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat" >NUL
    if errorlevel 1 exit /b 1
)
cl.exe /nologo /std:c11 /W4 /WX /Zs tests\native\mali_layout.c
exit /b %ERRORLEVEL%
