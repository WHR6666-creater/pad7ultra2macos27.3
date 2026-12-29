@echo off
setlocal
if not exist "jinghu.def" exit /b 1
if not exist "sources.rsp" exit /b 1
if not exist "clang\JinghuBoot.obj" exit /b 1
set "TEMP=%CD%"
set "TMP=%CD%"
set "VSCMD_SKIP_SENDTELEMETRY=1"
call "%ProgramFiles%\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat" >nul
if errorlevel 1 exit /b 1
cl.exe /nologo /std:c11 /W4 /WX /O2 /MT /c /Fomsvc\ @sources.rsp
if errorlevel 1 exit /b 1
for %%F in (msvc clang) do (
  link.exe /nologo /dll /incremental:no /brepro /out:%%F\board.dll /def:jinghu.def %%F\*.obj /defaultlib:libcmt /defaultlib:oldnames
  if errorlevel 1 exit /b 1
  cl.exe /nologo /std:c++17 /permissive- /W4 /WX /O2 /MT /Fo%%F\power-test.obj /Fe:%%F\power-test.exe ..\..\..\tests\native\power_consumer.cpp %%F\board.lib
  if errorlevel 1 exit /b 1
  %%F\power-test.exe
  if errorlevel 1 exit /b 1
)
exit /b 0
