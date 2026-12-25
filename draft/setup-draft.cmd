@echo off
rem punchstrip-draft setup (see setup-draft.ps1 for the options: -Cpu, -Dev, -FetchModels, -Python 3.11).
rem It takes switches only, no file names; the arguments are passed on once, as given.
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
rem the Windows PowerShell of this PC by its full path, never a "powershell" file in the current folder
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup-draft.ps1" %*
exit /b %ERRORLEVEL%
