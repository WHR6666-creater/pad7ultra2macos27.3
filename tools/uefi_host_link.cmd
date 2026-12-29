@echo off
setlocal
if not exist "host_buffers.obj" exit /b 1
if not exist "fdt_policy.obj" exit /b 1
if not exist "window.obj" exit /b 1
set "TEMP=%CD%"
set "TMP=%CD%"
set "VSCMD_SKIP_SENDTELEMETRY=1"
call "%ProgramFiles%\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat" >nul
if errorlevel 1 exit /b 1
link.exe /nologo /dll /incremental:no /brepro /machine:x64 /out:compare.dll host_buffers.obj window.obj video.obj o1.obj gop.obj fdt_policy.obj /export:jh_uefi_fdt_policy /export:jh_darwin_tables /export:jh_uefi_table_probe /export:jh_uefi_video /export:jh_gop_validate /export:mu_dynamic_oracle /defaultlib:libcmt /defaultlib:oldnames
exit /b %ERRORLEVEL%
