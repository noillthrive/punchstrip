@echo off
rem Download the model weights once (prints each licence). Nothing is bundled with punchstrip-draft.
rem Agents and scripts: call draft\.venv\Scripts\python.exe -P -X utf8 -m punchstrip_draft fetch-models ... directly
rem (see AGENTS.md, "Command line"): cmd.exe parses the command line of a .cmd file, so & | < > ^ % in a path can
rem change the command before this file starts. This file passes the arguments on once, as given.
rem -P: the current folder is never on the import path (see run-draft.cmd)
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
"%~dp0.venv\Scripts\python.exe" -P -X utf8 -m punchstrip_draft fetch-models %*
exit /b %ERRORLEVEL%
