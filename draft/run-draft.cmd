@echo off
rem Run punchstrip-draft from its own .venv. For people at a command prompt, e.g.
rem   run-draft.cmd song.flac --out out\song --game-dir C:\path\to\GAME
rem Agents and scripts: call draft\.venv\Scripts\python.exe -P -X utf8 -m punchstrip_draft ... directly instead (see
rem AGENTS.md, "Command line"). cmd.exe parses the command line of a .cmd file, so & | < > ^ % in a file name, URL or
rem path can change or break the command before this file even starts; no batch file can undo that.
rem This file passes the arguments on once, as given; nothing in it re-reads them.
rem -P: the current folder is never on the import path (a planted json.py there would run); the tool then leaves the
rem current folder before loading any library, and relative paths stay relative to it (punchstrip_draft\__main__.py).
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
"%~dp0.venv\Scripts\python.exe" -P -X utf8 -m punchstrip_draft %*
exit /b %ERRORLEVEL%
