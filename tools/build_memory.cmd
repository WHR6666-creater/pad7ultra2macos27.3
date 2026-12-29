@echo off
setlocal
pushd "%~dp0.."
if not exist build\memory mkdir build\memory
pushd build\memory
set "TMP=%CD%"
set "TEMP=%CD%"
where cl.exe >nul 2>&1
if errorlevel 1 (
  call "%ProgramFiles%\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat" >nul
  if errorlevel 1 exit /b 1
)
cl.exe /nologo /std:c11 /W4 /WX /O2 /LD ..\..\drivers\handoff\JinghuMemory.c ..\..\drivers\handoff\JinghuPlatform.c /link /OUT:memory.dll /EXPORT:jh_plan /EXPORT:jh_log_read /EXPORT:jh_platform_check
if errorlevel 1 exit /b 1
cl.exe /nologo /std:c11 /W4 /WX /O2 /LD /I..\..\refs\UniXNU\DarwinBoot\e27fa7b0708023282b7bc9850e2b913efe96b51c\DarwinBootPkg\Driver ..\..\tests\native\boot_oracle.c /link /OUT:darwin.dll /EXPORT:jh_darwin /EXPORT:jh_darwin_tables
exit /b %ERRORLEVEL%