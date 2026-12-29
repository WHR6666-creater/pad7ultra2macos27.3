@echo off
setlocal
pushd "%~dp0.."
if not exist build\power mkdir build\power
pushd build\power
set "TMP=%CD%"
set "TEMP=%CD%"
where cl.exe >nul 2>&1
if errorlevel 1 (
    call "%ProgramFiles%\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat" >NUL
    if errorlevel 1 exit /b 1
)
cl.exe /nologo /std:c11 /W4 /WX /O2 /LD ..\..\drivers\power\JinghuPps.c ..\..\drivers\power\JinghuCharge.c ..\..\drivers\power\JinghuPdCapture.c /link /OUT:jinghu-pps.dll /EXPORT:jh_power_decode /EXPORT:jh_pps_check /EXPORT:jh_contract_check /EXPORT:jh_fixed5_overlap /EXPORT:jh_charge_event /EXPORT:jh_pd_capture
if errorlevel 1 exit /b 1
cl.exe /nologo /std:c++17 /permissive- /W4 /WX /O2 ..\..\tests\native\power_consumer.cpp JinghuPps.lib /Fe:power_consumer.exe
if errorlevel 1 exit /b 1
.\power_consumer.exe
exit /b %ERRORLEVEL%
