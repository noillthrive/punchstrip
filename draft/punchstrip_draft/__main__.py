"""Entry point: ``python -P -X utf8 -m punchstrip_draft ...`` (the launchers and draft/AGENTS.md start it this way).

The tool never loads anything from the folder it is started in. An agent may start it in whatever project folder is
open, which may be a repository downloaded from anywhere:
- ``-P`` (or ``-I``) keeps that folder off the import path. Without it Python puts the current folder first, and a
  planted ``json.py`` or ``punchstrip_draft\\`` there runs before this file does, so only the command line can fix it.
- Before any library is imported, this file records the starting folder and moves to the install folder of this
  component. Libraries that read files from "the current folder" (numba reads ``.numba_config.yaml``, which can move
  its cache of compiled, pickled code) then see only the install folder. Relative paths on the command line and in
  environment variables still mean "relative to the starting folder" (``config.from_start``).
- If ``-P`` was left out, the starting folder is also taken off ``sys.path`` here, which protects every module
  imported from now on (the libraries are imported only when a command runs).
"""
import os
import sys

from . import config

_start = os.getcwd()
config.set_start_dir(_start)
_norm = os.path.normcase(os.path.abspath(_start))
sys.path[:] = [p for p in sys.path if os.path.normcase(os.path.abspath(p or os.curdir)) != _norm]
os.chdir(config.COMPONENT_DIR)

from .cli import main  # noqa: E402  (after leaving the starting folder, on purpose)

sys.exit(main())
