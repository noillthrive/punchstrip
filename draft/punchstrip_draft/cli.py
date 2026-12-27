"""Command line.

    python -P -X utf8 -m punchstrip_draft <audio> --out <dir> [options]
    python -P -X utf8 -m punchstrip_draft --url <URL> --out <dir> [--yt-dlp <path>] [options]
    python -P -X utf8 -m punchstrip_draft fetch-models [--models-dir <dir>]
    python -P -X utf8 -m punchstrip_draft check-game [--game-dir <dir>]
    python -P -X utf8 -m punchstrip_draft drop-stems <audio>   (free the separated stems of one recording)
-P keeps the current folder off the import path (see __main__.py); the launchers pass it.
Exit codes: see EPILOG. User errors print one plain message (no traceback); --debug shows the traceback.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .config import InputError, OutputError, SetupError, WorkerError, from_start, resolve

EPILOG = """하위 명령:
  fetch-models   모델 가중치(Demucs, Beat This)를 한 번 내려받습니다. 라이선스를 먼저 보여 줍니다.
  check-game     GAME 설치를 확인합니다(--game-dir).
  drop-stems     한 녹음의 분리된 스템을 캐시에서 지웁니다(<오디오>).

끝 코드:
  0  끝남
  1  예상하지 못한 내부 오류(--debug로 자세히)
  2  설정·입력 문제: 도구나 모델이 없음, 파일이 없거나 오디오가 아님, 소리나 박을 찾지 못함, --out에 쓸 수 없음
  3  매니페스트 오류(문제마다 한 줄; 아무것도 쓰지 않음)
  130  중단(Ctrl+C); 다시 실행하면 끝난 단계는 캐시에서 이어 갑니다
"""


LANGS = ("ja", "en", "zh", "yue")       # the languages GAME 1.0 knows


def _common(ap):
    ap.add_argument("--models-dir", help="model cache (Demucs, Beat This weights)")
    ap.add_argument("--cache-dir", help="stage cache (decodes, stems, intermediate results)")


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    debug = "--debug" in argv
    argv = [x for x in argv if x != "--debug"]
    cmd = {"fetch-models": fetch_models, "drop-stems": drop_stems, "check-game": check_game_cmd}.get(argv[0] if argv else "")
    return _guard((lambda: cmd(argv[1:])) if cmd else (lambda: run_cmd(argv, debug)), debug)


MAX_PROBLEM_LINES = 50


def _guard(fn, debug: bool) -> int:
    """Run a command; user errors become one message and an exit code (tracebacks only with --debug)."""
    from .manifest import ManifestError
    try:
        return fn()
    except SystemExit as e:                     # argparse (usage errors exit 2, --help 0)
        return int(e.code or 0) if isinstance(e.code, int) or e.code is None else 2
    except ManifestError as e:
        if debug:
            raise
        lines = [x for x in str(e).splitlines() if x.strip()]
        src = f" ({e.source})" if getattr(e, "source", None) else ""
        print(f"매니페스트 오류{src}" + (":" if len(lines) == 1 else f" {len(lines)}개 (아무것도 쓰지 않았습니다):"),
              file=sys.stderr)
        for x in lines[:MAX_PROBLEM_LINES]:
            print(f"- {x}", file=sys.stderr)
        if len(lines) > MAX_PROBLEM_LINES:
            print(f"- … 그리고 {len(lines) - MAX_PROBLEM_LINES}개 더", file=sys.stderr)
        return 3
    except WorkerError as e:
        if debug:
            if e.tail:
                print(e.tail, file=sys.stderr)
            raise
        print(f"작업 실패: {e}. {e.hint()}", file=sys.stderr)
        return 2
    except OutputError as e:
        if debug:
            raise
        print(f"출력 문제: {e}", file=sys.stderr)
        return 2
    except SetupError as e:
        if debug:
            raise
        print(f"설정 문제: {e}", file=sys.stderr)
        return 2
    except InputError as e:
        if debug:
            raise
        print(f"입력 문제: {e}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("중단했습니다. 다시 실행하면 끝난 단계는 캐시에서 이어 갑니다.", file=sys.stderr)
        return 130
    except Exception as e:  # noqa: BLE001
        if debug:
            raise
        from .config import scrub
        print(f"내부 오류: {type(e).__name__}: {scrub(str(e))[:400]}. 자세한 내용은 --debug를 붙여 다시 실행하세요.",
              file=sys.stderr)
        return 1


def _writable_dir(d: Path) -> Path:
    """--out must be a folder we can write to (checked before minutes of work); nothing is left behind. Returns it as
    an absolute path (a relative --out is relative to the folder the tool was started in); messages show it as given."""
    shown, d = d, from_start(d)
    if d.exists() and not d.is_dir():
        raise SetupError(f"--out이 폴더가 아니라 파일입니다: {shown}")
    made = []
    p = d
    while not p.exists():
        if p.parent == p:                       # a drive or root that does not exist is its own parent
            raise SetupError(f"--out 폴더에 쓸 수 없습니다: {shown} (드라이브가 없습니다: {p})")
        made.append(p)
        p = p.parent
    try:
        d.mkdir(parents=True, exist_ok=True)
        import os
        import tempfile
        fd, t = tempfile.mkstemp(prefix=".write_test-", dir=d)   # a new file: never writes through a planted link
        os.close(fd)
        os.unlink(t)
    except OSError as e:
        raise SetupError(f"--out 폴더에 쓸 수 없습니다: {shown} ({type(e).__name__}: {e.strerror or e})") from None
    for x in made:                              # the run creates it again when it writes its outputs
        try:
            x.rmdir()
        except OSError:
            break
    return d


def run_cmd(argv, debug: bool = False) -> int:
    ap = argparse.ArgumentParser(prog="punchstrip_draft", formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog=EPILOG,
                                 description="녹음 하나 -> 역할별 참고 MIDI(roles.mid) + 구간별 보고서. punchstrip의 참고 MIDI 길로 이어집니다.")
    ap.add_argument("audio", nargs="?", help="wav / flac / mp3 / m4a / ogg")
    ap.add_argument("--out", required=True, help="output folder (roles.mid, draft_report.json/.md, excerpts/)")
    ap.add_argument("--url", help="(optional, off by default) fetch audio with a yt-dlp YOU installed")
    ap.add_argument("--yt-dlp", dest="yt_dlp", help="path of your yt-dlp executable (or env YT_DLP, or PATH)")
    ap.add_argument("--manifest", help="corrections manifest (JSON). Bar numbers: tempo_fold and meter_holds on "
                                       "the automatic grid (without one, on the grid of meter, tempo_bpm and a tempo_fold "
                                       "without bars alone); meter changes, note edits and reviewed on the corrected grid "
                                       "(see AGENTS.md and manifest.py)")
    ap.add_argument("--cpu", action="store_true", help="never use the GPU")
    ap.add_argument("--shifts", type=int, choices=(1, 2, 3, 4, 5),
                    help="Demucs random shifts averaged (default 2 on GPU, 1 on CPU; more = slower, slightly cleaner)")
    ap.add_argument("--game-dir", help="GAME folder (or env GAME_DIR)")
    ap.add_argument("--game-model", help="GAME model.pt (default <game-dir>/_models/GAME-1.0-large/model.pt)")
    ap.add_argument("--lang", default="ja", choices=LANGS,
                    help="the language that is sung: ja (default), en, zh, yue. GAME uses it to find where the sung notes "
                         "begin and end; for any other language give the most similar one. It is not the language of the "
                         "report (always Korean)")
    ap.add_argument("--lead-tracker", choices=("game", "ear"), default="game",
                    help="game (default) or ear = mabi-ear stem_melody_notes (weaker; when GAME is not installed)")
    ap.add_argument("--ear-python", help="mabi-ear's python.exe (or env MABIEAR_PYTHON)")
    ap.add_argument("--ear-pkg", help="folder that holds mabiear/ (punchstrip's analysis folder; or env MABIEAR_PKG)")
    ap.add_argument("--salience", action="store_true",
                    help="experimental: let the two-pitch salience test flag harmony bars too and write the lead_alt_experimental "
                         "track (measured: it did not find harmony bars on the duet benchmark)")
    ap.add_argument("--bass-merge", choices=("split", "merge", "none"), default="split",
                    help="same-pitch repeats: split (default: keep those struck again and octave leaps read as one pitch), merge (mabi-ear), none")
    ap.add_argument("--drums-normalise", action="store_true",
                    help="also write drums_norm: each bar replaced by the song's most common bar pattern it is close to")
    ap.add_argument("--drums-ghosts", action="store_true",
                    help="also write ghost-note hits on the snare key (off by default: measured to cost snare accuracy)")
    ap.add_argument("--drums-snare", choices=("prior", "all"), default="prior",
                    help="prior (default): drop low-confidence snares on a kick, and off-slot snares in blocks whose own "
                         "snares keep a steady backbeat; all = every snare hit as heard (before 0.8.0)")
    ap.add_argument("--drums-side-stick", choices=("confident", "all", "none"), default="confident",
                    help="confident (default): groove slots or a recurring strong stick sound, away from snares; "
                         "all = every side-stick hit (before 0.8.0); none = no side stick")
    ap.add_argument("--lead-snap", choices=("off", "key", "key+chord"), default="off",
                    help="lead notes sung between two semitones: off (default, as sung), key = the in-key one, "
                         "key+chord = also the chord tone when both are in the key")
    ap.add_argument("--try", dest="try_detectors", metavar="NAMES", action="append", default=[],
                    help="add detectors (repeatable, comma list or all). All of them are on by default, so naming one "
                         "changes nothing (it is not an error)")
    ap.add_argument("--no-try", metavar="NAMES", action="append", default=[],
                    help="switch detectors off, applied after --try (repeatable, comma list or all). All six are on by "
                         "default: hats (open hats heard as closed), crash (crashes the default misses), bass (low "
                         "re-struck bass notes left out), bass-octave (low bass notes an octave too high or too low), lead-low (lead "
                         "notes far below the song, usually speech or breath, are dropped), lead-alternatives (one more "
                         "GAME run; the report lists where another reading of the sung line exists, nothing is "
                         "changed). hats and crash "
                         "need a stereo recording (on mono they change nothing). Each can cost elsewhere: listen, and "
                         "switch off the one that hurts this song (draft/AGENTS.md 'Detectors')")
    ap.add_argument("--section-bars", type=int, help="bars per report section (default 4, or 8 for short bars)")
    ap.add_argument("--excerpts", type=int, default=4, help="number of excerpts (default 4)")
    ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--debug", action="store_true", help="show the Python traceback on errors")
    ap.add_argument("--version", action="version", version=f"punchstrip-draft {__version__}")
    _common(ap)
    a = ap.parse_args(argv)
    from . import manifest as MF
    from .pipeline import Options, run
    if bool(a.url) == bool(a.audio):
        ap.error("오디오 파일 하나 또는 --url 하나를 주세요.")
    from .detectors import TryError, select
    try:
        a.try_detectors = select(",".join(a.try_detectors), ",".join(a.no_try))
    except TryError as e:
        ap.error(str(e))
    if a.section_bars is not None and not 1 <= a.section_bars <= 32:
        ap.error("--section-bars는 1–32입니다.")
    if not 0 <= a.excerpts <= 12:
        ap.error("--excerpts는 0–12입니다.")
    if a.url:
        from .fetch_url import check_url
        check_url(a.url)                                   # before anything is written or started
    if a.cpu and a.shifts and a.shifts > 2:
        print("알림: --cpu에서 --shifts 3 이상은 분리만 수십 분 걸립니다.", file=sys.stderr)
    if a.audio and not from_start(a.audio).is_file():
        raise InputError(f"입력 파일이 없습니다: {a.audio}" if not from_start(a.audio).exists() else
                         f"입력이 파일이 아니라 폴더입니다: {a.audio}")
    try:
        return _run_checked(a, MF, Options, run, debug)
    except MF.ManifestError as e:
        e.source = Path(a.manifest).name if a.manifest else None
        raise


def _run_checked(a, MF, Options, run, debug) -> int:
    m = MF.load(from_start(a.manifest)) if a.manifest else {}   # the whole manifest is checked before any work
    out = _writable_dir(Path(a.out))
    paths = resolve(models_dir=a.models_dir, cache_dir=a.cache_dir, game_dir=a.game_dir, game_model=a.game_model,
                    ear_python=a.ear_python, ear_pkg=a.ear_pkg, yt_dlp=a.yt_dlp)
    audio = from_start(a.audio) if a.audio else None
    if a.url:
        from .fetch_url import NOTICE, fetch
        print(NOTICE, flush=True)
        audio = fetch(a.url, paths.yt_dlp, paths.cache_dir)
    opts = Options(cpu=a.cpu, lang=a.lang, lead=a.lead_tracker, harmony_salience=a.salience,
                   bass_mode=a.bass_merge, drums_normalise=a.drums_normalise, drums_ghosts=a.drums_ghosts, section_bars=a.section_bars,
                   drums_snare=a.drums_snare, drums_side_stick=a.drums_side_stick, lead_snap=a.lead_snap,
                   try_detectors=a.try_detectors,
                   n_excerpts=a.excerpts, manifest=m, quiet=a.quiet, shifts=a.shifts, debug=debug)
    run(Path(audio), out, paths, opts)
    return 0


LICENSES = [
    ("Demucs htdemucs_ft", "huggingface.co/adefossez/HTDemucs-ft",
     "코드 MIT. 가중치는 모델 카드에 라이선스가 없고 Demucs README도 '분명하지 않다'고 합니다: 비상업으로만 쓰세요."),
    ("Beat This! final0", "cloud.cp.jku.at (저자들의 공식 서버, beat_this가 직접 받는 곳)", "코드와 가중치 MIT."),
    ("GAME 1.0 large (따로 설치)", "github.com/openvpi/GAME 릴리스", "코드 MIT, 가중치 CC BY-NC-SA 4.0: 저작자를 표시하고 비상업으로만 쓰며, 고치거나 다시 배포할 때는 같은 라이선스로 내야 합니다."),
]


def fetch_models(argv) -> int:
    ap = argparse.ArgumentParser(prog="punchstrip_draft fetch-models",
                                 description="모델 가중치를 이 PC에 한 번 내려받습니다(아무것도 묶어 배포하지 않습니다).")
    _common(ap)
    a = ap.parse_args(argv)
    paths = resolve(models_dir=a.models_dir, cache_dir=a.cache_dir)
    print("내려받을 모델과 라이선스:")
    for name, src, lic in LICENSES:
        print(f"- {name}: {src}\n  {lic}")
    print(f"저장 위치: {paths.models_dir}")
    from .models import fetch
    try:
        for line in fetch(paths.models_dir):
            print(line)
    except Exception as e:  # noqa: BLE001
        print(f"내려받기 실패: {type(e).__name__}: {e}", file=sys.stderr)
        return 2
    print("GAME은 여기서 받지 않습니다. draft/AGENTS.md의 'GAME setup' 절을 따라 따로 설치하고 --game-dir로 알려 주세요.")
    return 0


def check_game_cmd(argv) -> int:
    ap = argparse.ArgumentParser(prog="punchstrip_draft check-game",
                                 description="GAME 설치를 확인합니다: 폴더, infer.py, 가상환경, 모델 파일, 그리고 그 가상환경에서 "
                                             "torch와 GAME 코드가 실제로 불러와지는지.")
    ap.add_argument("--game-dir", help="GAME folder (or env GAME_DIR)")
    ap.add_argument("--game-model", help="GAME model.pt (default <game-dir>/_models/GAME-1.0-large/model.pt)")
    _common(ap)
    a = ap.parse_args(argv)
    from .config import check_game
    paths = resolve(models_dir=a.models_dir, cache_dir=a.cache_dir, game_dir=a.game_dir, game_model=a.game_model)
    try:
        py, _, model = check_game(paths)
    except SetupError as e:
        print(f"설정 문제: {e}", file=sys.stderr)
        return 2
    print(f"GAME 준비됨: {paths.game_dir} (python {py.name}, 모델 {model.name})")
    return 0


def drop_stems(argv) -> int:
    ap = argparse.ArgumentParser(prog="punchstrip_draft drop-stems")
    ap.add_argument("audio")
    _common(ap)
    a = ap.parse_args(argv)
    from .cache import SongCache, sha256_file
    paths = resolve(cache_dir=a.cache_dir)
    audio = from_start(a.audio)
    if not audio.is_file():
        raise InputError(f"입력 파일이 없습니다: {a.audio}" if not audio.exists() else
                         f"입력이 파일이 아니라 폴더입니다: {a.audio}")
    n = SongCache(paths.cache_dir, sha256_file(audio)[:16]).drop_stems()
    print(f"지운 스템: {n / 2**20:.0f} MB")
    return 0
