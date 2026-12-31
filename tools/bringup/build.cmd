@echo off
setlocal
if not exist "driver.rsp" exit /b 1
if not exist "clang\O80Transfer.obj" exit /b 1
set "TEMP=%CD%"
set "TMP=%CD%"
set "VSCMD_SKIP_SENDTELEMETRY=1"
call "%ProgramFiles%\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat" >nul
if errorlevel 1 exit /b 1
if not errorlevel 0 exit /b 1
cl.exe /nologo /std:c11 /W4 /WX /O2 /MT /c /Fomsvc\ @driver.rsp
if errorlevel 1 exit /b 1
if not errorlevel 0 exit /b 1
for %%F in (msvc clang) do (
  link.exe /nologo /dll /incremental:no /brepro /out:%%F\check.dll /def:extra.def %%F\*.obj /defaultlib:libcmt /defaultlib:oldnames
  if errorlevel 1 exit /b 1
  if not errorlevel 0 exit /b 1
  for %%T in (pauth transfer energy media dual) do (
    cl.exe /nologo /std:c11 /W4 /WX /O2 /MT /Fo%%F\%%T.obj /Fe:%%F\%%T.exe @include.rsp ..\..\..\tests\native\o80_%%T.c %%F\check.lib
    if errorlevel 1 exit /b 1
    if not errorlevel 0 exit /b 1
    echo Running %%F %%T
    %%F\%%T.exe
    if errorlevel 1 exit /b 1
    if not errorlevel 0 exit /b 1
  )
)
exit /b 0
