@echo off
setlocal
pushd "%~dp0.."
if not exist build\input mkdir build\input
pushd build\input
set "TMP=%CD%"
set "TEMP=%CD%"
where cl.exe >nul 2>&1
if errorlevel 1 (
    call "%ProgramFiles%\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat" >NUL
    if errorlevel 1 exit /b 1
)
cl.exe /nologo /std:c11 /W4 /WX /O2 /LD ..\..\drivers\display\JinghuGop.c ..\..\drivers\input\JinghuThp.c ..\..\drivers\input\JinghuHid.c ..\..\drivers\input\JinghuRaw.c ..\..\drivers\input\JinghuPogo.c /link /OUT:jinghu-io.dll /EXPORT:jh_gop_validate /EXPORT:jh_thp_init /EXPORT:jh_thp_frame /EXPORT:jh_hid_encode /EXPORT:jh_raw_decode /EXPORT:jh_raw_filter /EXPORT:jh_pogo_frame /EXPORT:jh_pogo_drop
exit /b %ERRORLEVEL%
