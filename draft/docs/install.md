# Install, settings, models and licences

Part of the punchstrip-draft agent reference; the front page is [`AGENTS.md`](../AGENTS.md). File and folder names are
relative to the `draft` folder unless stated otherwise; `<punchstrip>` is the folder punchstrip was unpacked to.

## Install

Requirements: Windows 10/11 64-bit, Python 3.11 through the `py` launcher, at least 20 GB free disk on the drive of
the punchstrip folder (`setup-draft.ps1` stops below that). After setup the environment takes about 5 GB with the
GPU build of torch (4.9 GB measured; about 2 GB with `-Cpu`); the model weights add about 450 MB; GAME needs about
8.5 GB more in its own folder (its environment 7.8 GB, its model about 400 MB).
An NVIDIA GPU is optional and makes separation and GAME much faster.

1. **mabi-ear environment.** punchstrip-draft runs mabi-ear's tools in mabi-ear's own Python. If
   `analysis\.venv\Scripts\python.exe` does not exist yet, run `C:\Windows\System32\cmd.exe /c <punchstrip>\analysis\run-ear.cmd --help` once in the punchstrip
   folder.
2. **`C:\Windows\System32\cmd.exe /c <punchstrip>\draft\setup-draft.cmd`** creates `draft\.venv` and installs the pinned packages:
   - no switch: CUDA 12.8 build of torch (`requirements-torch-gpu.txt`, from download.pytorch.org);
   - `-Cpu`: CPU-only torch (`requirements-torch-cpu.txt`);
   - `-Dev`: also pytest (`requirements-dev.txt`; the tests are in the repository only);
   - `-FetchModels`: run `fetch-models` at the end;
   - `-Python 3.11`: the `py` launcher version (default 3.11).
   It installs torch first, then `requirements.txt` (pinned for Python 3.11 on Windows x64; `beat_this` comes from its
   official GitHub release archive, so git is not needed), then this package in editable mode, and prints whether CUDA
   is available. Re-running it is safe.
3. **`C:\Windows\System32\cmd.exe /c <punchstrip>\draft\fetch-models.cmd`** once: see [Model download](#model-download).
4. **GAME**: see [GAME setup](#game-setup).

To remove the component, delete `draft\.venv`, `draft\models`, `draft\.cache` and `draft\local.json` (or the whole
`draft` folder), and the GAME folder if GAME was installed for it (GAME lives in its own folder, wherever the user put
it). Nothing else on the PC is changed by it.

## Where things are found

Every setting is resolved in this order: **command-line option > environment variable > `draft\local.json` >
default**. No absolute path is built into the code.

| Setting | Option | Environment variable | `local.json` key | Default |
|---|---|---|---|---|
| model weights | `--models-dir` | `PUNCHSTRIP_DRAFT_MODELS` | `models_dir` | `draft\models` |
| stage cache | `--cache-dir` | `PUNCHSTRIP_DRAFT_CACHE` | `cache_dir` | `draft\.cache` |
| GAME folder | `--game-dir` | `GAME_DIR` | `game_dir` | none (required for the default lead tracker) |
| GAME model | `--game-model` | `GAME_MODEL` | `game_model` | `<GAME folder>\_models\GAME-1.0-large\model.pt` |
| mabi-ear package | `--ear-pkg` | `MABIEAR_PKG` | `ear_pkg` | the sibling `analysis` folder (`draft\..\analysis`) |
| mabi-ear python | `--ear-python` | `MABIEAR_PYTHON` | `ear_python` | `<mabi-ear package>\.venv\Scripts\python.exe` |
| yt-dlp | `--yt-dlp` | `YT_DLP` | `yt_dlp` | `yt-dlp.exe` in a PATH folder (never the current folder) |

`local.json` is optional, git-ignored and written by hand, for example
`{"game_dir": "D:\\tools\\GAME", "models_dir": "D:\\models\\draft"}`. Relative paths in it are relative to the `draft`
folder; a relative option or environment value is relative to the folder the tool was started in. Every setting is
made absolute before use. A `local.json` that exists but is not a JSON object of path strings stops every command with one
`설정 문제: draft\local.json을 읽지 못했습니다...` line (exit 2) instead of being ignored. Note that the shared
`MABIEAR_PYTHON` variable, if the user set it for the mabi-ear MCP server, is also used here.

## Model download

`draft\fetch-models.cmd` (= `<punchstrip>\draft\.venv\Scripts\python.exe -P -X utf8 -m punchstrip_draft fetch-models [--models-dir <dir>]`) prints the models
and their licences, then downloads into the models folder:

- Demucs `htdemucs_ft` from huggingface.co/adefossez/HTDemucs-ft (Hugging Face cache under `<models>\hf`);
- Beat This! `final0` from cloud.cp.jku.at, the authors' server (torch hub cache under `<models>\torch`).

The download happens on the user's machine; nothing is bundled with punchstrip. After that, runs are offline: a run
never downloads weights and stops with "먼저 fetch-models를 실행하세요" if they are missing. GAME is not downloaded
here. Exit code 2 when a download fails.

## GAME setup

GAME (openvpi, singing voice -> notes) is the default lead tracker. punchstrip-draft does not download it. Install it
once, in its own folder with its own virtual environment. It needs Python 3.12 and about 8 GB free disk. Commands
are for PowerShell.

1. Get the code: with git, `git clone --branch v1.0.3 https://github.com/openvpi/GAME.git`; without git, download the
   v1.0.3 "Source code (zip)" from the Releases page of github.com/openvpi/GAME and unpack it. The folder that holds
   `infer.py` is the GAME folder.
2. In the GAME folder: `py -3.12 -m venv <GAME folder>\.venv`.
3. PyTorch: `<GAME folder>\.venv\Scripts\python.exe -m pip install torch==2.8.0 --index-url https://download.pytorch.org/whl/cu128`
   with an NVIDIA GPU; replace `cu128` by `cpu` without one.
4. GAME's packages: `<GAME folder>\.venv\Scripts\python.exe -m pip install -r <GAME folder>\requirements.txt`.
5. Weights: from the Releases page download **v1.0.0** `GAME-1.0-large.zip` (about 370 MB) and unpack it into the GAME
   folder's `_models` folder, so that `_models\GAME-1.0-large\model.pt` exists. The ONNX files of the v1.0.3 release
   cannot be read by `infer.py`. Weights licence: **CC BY-NC-SA 4.0** (see [Models and licences](#models-and-licences)).
6. Check: `<punchstrip>\draft\.venv\Scripts\python.exe -P -X utf8 -m punchstrip_draft check-game --game-dir <GAME folder>`. It prints `GAME 준비됨: ...` and exits 0, or names
   what is missing and exits 2:
   - the folder, `infer.py`, the venv python (`.venv\Scripts\python.exe` or `.venv\bin\python`) and `model.pt` must
     exist;
   - `model.pt` must be at least 5 MB and a PyTorch checkpoint container (a zip with `<name>/data.pkl` and
     `<name>/data/`). Only its size and zip directory are read; nothing in it is unpickled or executed;
   - an import probe runs in GAME's python: `torch`, `click`, `lightning`, `lib.config.schema`, `inference.api`,
     `inference.slicer2`, `inference.data`, `inference.callbacks`. A passing probe is remembered in
     `<cache>\_probe\` (keyed by the python and `infer.py` file sizes and times).
7. Tell punchstrip-draft where it is: `--game-dir <GAME folder>` on every run, or `GAME_DIR`, or `"game_dir"` in
   `local.json`. Use `--game-model` / `GAME_MODEL` if `model.pt` is elsewhere.

A run with the default `--lead-tracker game` checks GAME (with the probe) right after decoding the input, before any
heavy work. GAME is run twice per song (seeds 0 and 1; seed 0 is the lead, the disagreement is a report signal), with
`--lang` as the language that is sung, and once more at a finer cut for `lead-alternatives` (see
[Detectors](detectors.md)). A failure of the first two stops the run with exit code 2; a failure of the third
costs only its list. When GAME's slicer finds no singing
at all (exit 0, no CSV), the lead is empty.

Without GAME: `--lead-tracker ear` uses mabi-ear's `stem_melody_notes` on the vocal stem as the lead (less accurate).

## Models and licences

No model is part of punchstrip or of this folder. Every weight file is downloaded by the user's own machine
(`fetch-models`, or the GAME release page by hand). Do not bundle any weights into a release, a zip or a repository.
Per model:

- **GAME 1.0 large**: the weights are under **CC BY-NC-SA 4.0**, a noncommercial licence. The code licence (MIT) was
  read in the GAME v1.0.3 source itself; the weights licence was read on a model card that mirrors the release and
  names Team OpenVPI, not on the official release page.
- **Demucs `htdemucs_ft`**: no licence is stated for the weights (the official model card has none, and the Demucs
  README calls their licence unclear). Treat them as **noncommercial only**, by caution.
- **Beat This! `final0`**: code and weights are **MIT** (the package's own documentation); commercial use is allowed
  under MIT's terms.

Because of the first two, use the component as a whole for noncommercial purposes only, as punchstrip itself.

| Model | Source | Licence | Attribution / redistribution |
|---|---|---|---|
| Demucs `htdemucs_ft` (Hybrid Transformer Demucs, fine-tuned) | huggingface.co/adefossez/HTDemucs-ft, fetched by the `demucs` package | code MIT; the weights' model card states no licence and the Demucs README calls it unclear | treat the weights as **noncommercial only**; do not redistribute them; credit "Demucs by Alexandre Défossez et al. (github.com/adefossez/demucs)" |
| Beat This! `final0` | cloud.cp.jku.at, the authors' server, fetched by the `beat_this` package | code and weights MIT | keep the MIT notice when redistributing; credit "Beat This! by CPJKU (github.com/CPJKU/beat_this)" |
| GAME 1.0 large | github.com/openvpi/GAME, release v1.0.0 | code MIT; weights **CC BY-NC-SA 4.0** | **attribution** (openvpi, github.com/openvpi/GAME), **noncommercial** only, and a modified or redistributed copy must carry the **same licence (ShareAlike)** |

Python packages in `draft\.venv` (pinned in `requirements*.txt`, downloaded by pip under their own licences): torch and
torchaudio 2.11 (BSD), demucs 4.1.0 (MIT), beat_this 1.1.0 (MIT), librosa (ISC), numpy and scipy (BSD), soundfile
(BSD), mido (MIT), PyAV (BSD; its bundled FFmpeg is LGPL), lameenc and soxr (LGPL), among others.

punchstrip-draft itself is part of punchstrip and follows the same PolyForm Noncommercial License 1.0.0 (`LICENSE` at
the punchstrip root).
