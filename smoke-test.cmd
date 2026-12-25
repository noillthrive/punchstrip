@echo off
rem punchstrip: smoke test for the mabiicco MCP bridge (run it from cmd or PowerShell; an agent may run it).
rem   1. bridge\run-bridge.cmd --version
rem   2. bridge\run-bridge.cmd --selfcheck          (classes, resources, DLS files, a 1-second render in memory)
rem   3. McpSmoke: starts bridge\run-bridge.cmd as an MCP server and talks to it over stdio
rem      (initialize, tools/list, project_new, track_add, score_put_notes, render_wav, project_save_as, ...),
rem      writing into output\smoke\<time>\
rem Uses the same environment as the server: MABIICCO_APP, MABI_DLS, JAVA_HOME. Prints PASS or FAIL at the end.
rem The install folder must be writable. Paths containing "%" are not supported.
rem Nothing is run or read from the folder this file is started in: Windows programs are called by their full path,
rem java.exe comes from JAVA_HOME or a PATH folder, and the Java step runs in bridge\runtime.
rem ---- launcher prelude: the same lines in all six punchstrip launchers (checked by release-tools\test_launchers.py)
rem Nothing is run or read from the folder this file is started in: an agent app starts it in whatever folder the
rem user opened, which may be a repository downloaded from anywhere. Every program is called by its full path.
setlocal EnableExtensions DisableDelayedExpansion
rem a bare program name is looked up in the PATH folders only, never in the current folder (cmd.exe rule)
set "NoDefaultCurrentDirectoryInExePath=1"
rem the starting folder, the base of relative paths, handed over in the environment: Windows passes the environment
rem as UTF-16, so any folder name arrives intact (java.exe gets its command line in the ANSI code page, where an en
rem dash, an accent or an emoji become "?")
for %%I in (".") do set "PUNCHSTRIP_START_DIR=%%~fI"
rem ---- end of the launcher prelude
set "SYS32=%SystemRoot%\System32"
for %%I in ("%~dp0.") do set "ROOT=%%~fI"
set "OUT=%ROOT%\output\smoke"
if not exist "%OUT%" mkdir "%OUT%" >nul 2>&1
set "FAILED=0"
rem show the UTF-8 logs readably, restore the console code page at the end
set "OLDCP="
for /f "tokens=2 delims=:" %%c in ('call "%SYS32%\chcp.com"') do set "OLDCP=%%c"
if defined OLDCP set "OLDCP=%OLDCP: =%"
if defined OLDCP set "OLDCP=%OLDCP:.=%"
"%SYS32%\chcp.com" 65001 >nul

echo [1/3] run-bridge.cmd --version
call "%ROOT%\bridge\run-bridge.cmd" --version
if errorlevel 1 goto fail1
goto step2
:fail1
set "FAILED=1"
echo       FAIL: --version did not run, see the [run-bridge] message above
goto done

:step2
echo.
echo [2/3] run-bridge.cmd --selfcheck, full log in output\smoke\selfcheck.log
call "%ROOT%\bridge\run-bridge.cmd" --selfcheck > "%OUT%\selfcheck.log" 2>&1
set "SC=%ERRORLEVEL%"
"%SYS32%\findstr.exe" /b /c:"[selfcheck] OK" /c:"[selfcheck] FAIL" /c:"[selfcheck] SKIP" /c:"[selfcheck] WARN" /c:"[selfcheck] PASS" /c:"[selfcheck]      hint" /c:"[selfcheck] info DLS" /c:"[selfcheck] info project" /c:"[run-bridge]" "%OUT%\selfcheck.log"
if not "%SC%"=="0" set "FAILED=1"

echo.
echo [3/3] scripted MCP session with a render, McpSmoke, output in output\smoke\^<time^>
rem java.exe as run-bridge.cmd finds it: JAVA_HOME, else the first one in a PATH folder (where.exe "$PATH:"), and
rem the Java step runs in bridge\runtime (pushd/popd), never in the folder this file was started in
set "JAVA_EXE="
if defined JAVA_HOME set "JAVA_EXE=%JAVA_HOME:"=%\bin\java.exe"
pushd "%ROOT%\bridge\runtime"
if not defined JAVA_EXE for /f "delims=" %%J in ('call "%SYS32%\where.exe" $PATH:java.exe 2^>nul') do if not defined JAVA_EXE set "JAVA_EXE=%%~fJ"
if not defined JAVA_EXE goto nojava
"%JAVA_EXE%" -Dmabiicco.test_mode "-Duser.home=%ROOT%\bridge\runtime\home" "-Dmabibridge.smoke.out=%OUT%" -cp "%ROOT%\MabiIccoBridge.jar;%ROOT%\lib\gson\*" mabibridge.mcp.McpSmoke > "%OUT%\session.log" 2>&1
set "MS=%ERRORLEVEL%"
popd
"%SYS32%\findstr.exe" /c:"| " /c:"# " "%OUT%\session.log"
if not "%MS%"=="0" set "FAILED=1"
goto done
:nojava
popd
set "FAILED=1"
echo       FAIL: java.exe was not found (JAVA_HOME, or java.exe in a PATH folder)

:done
echo.
if defined OLDCP "%SYS32%\chcp.com" %OLDCP% >nul
if "%FAILED%"=="0" goto pass
echo FAIL  - logs in output\smoke; see INSTALL.md (6. smoke test)
exit /b 1
:pass
echo PASS  - logs in output\smoke
exit /b 0
