# Troubleshooting

Part of the punchstrip-draft agent reference; the front page is [`AGENTS.md`](../AGENTS.md). File and folder names are
relative to the `draft` folder unless stated otherwise; `<punchstrip>` is the folder punchstrip was unpacked to.

| Message (start) | Cause and fix |
|---|---|
| `설정 문제: GAME(노래 -> 음표 모델) 폴더를 모릅니다` | give `--game-dir` / `GAME_DIR`, or run with `--lead-tracker ear` |
| `설정 문제: GAME 가상환경에 PyTorch가 없습니다` | step 3 of [GAME setup](install.md#game-setup) |
| `설정 문제: GAME 가상환경에 'click'`/`'lightning'`... | `<GAME folder>\.venv\Scripts\python.exe -m pip install -r <GAME folder>\requirements.txt` |
| `설정 문제: GAME 코드의 '...'을(를) 불러오지 못했습니다` | `--game-dir` is not a GAME v1.0.3 folder (with `infer.py`, `lib`, `inference`), or requirements are missing |
| `설정 문제: GAME 모델 파일이 너무 작습니다` / `zip 형식이 아닙니다` / `data.pkl` | wrong or broken `model.pt`; download v1.0.0 `GAME-1.0-large.zip` again (step 5) |
| `설정 문제: mabi-ear 패키지(...)를 찾지 못했습니다` | the `draft` folder is not next to punchstrip's `analysis`; give `--ear-pkg` / `MABIEAR_PKG` |
| `설정 문제: mabi-ear의 python.exe를 찾지 못했습니다` | run `C:\Windows\System32\cmd.exe /c <punchstrip>\analysis\run-ear.cmd --help` once, or give `--ear-python` / `MABIEAR_PYTHON` |
| `설정 문제: Demucs 가중치 ... 없습니다` / `Beat This 가중치가 없습니다` | run `fetch-models` (with the same `--models-dir`, if one is used) |
| `설정 문제: Demucs를 불러오지 못했습니다` | `draft\.venv` missing or broken: run `setup-draft.cmd` again |
| `입력 문제: ... 들리는 소리가 거의 없습니다` / `오디오로 읽지 못했습니다` | not music or not audio; convert to wav or flac |
| `입력 문제: 박을 거의 찾지 못했습니다` and other grid stops | almost no beat: no manifest entry helps. Every other grid stop lists the values of `grid.tempo_bpm` and `grid.meter` that give a grid, if it found any; one of the two is often enough. When this (or a failed GAME or mabi-ear stage that stops the run) goes on with `이 녹음은 왼쪽과 오른쪽 소리가 서로 지워져서`, the channels cancel: invert one channel, or export one side as a mono file, and run that file |
| `출력 문제: --out의 ...을(를) 바꿀 수 없습니다` | close the program that holds the file; `--out` is unchanged; re-run |
| `출력 문제: --out의 ...이(가) 보통 파일이 아닙니다` / `excerpts가 폴더가 아니거나 ... 링크입니다` | a folder or link sits where a result file or the `excerpts` folder goes; move it away (the tool never deletes it) |
| `설정 문제: draft\local.json을 읽지 못했습니다` | fix the JSON in `draft\local.json` (an object of path strings) or delete the file |
| `설정 문제: yt-dlp은(는) 실행 파일(.exe)이어야 합니다` | point `--yt-dlp` / `YT_DLP` to the official `yt-dlp.exe`, not a `.cmd` or other script |
| `설정 문제: mabi-ear의 python은(는)` / `GAME 가상환경의 python은(는) 실행 파일(.exe)이어야 합니다` | the setting names a script or a renamed file; point it at the venv's real `python.exe`, or rebuild that venv |
| `설정 문제: yt-dlp를 찾지 못했습니다: PATH 폴더에 ...이(가) 없습니다` | a bare name was given and no PATH folder holds it (the current folder is never searched); give the full path |
| `설정 문제: 캐시 폴더 안의 ...이(가) 링크나 정션...` / `폴더가 아닌 파일입니다` | something planted or copied into the cache; look at it, remove that link or file (the link only), or empty the cache folder; see the rules under [Cache](cache-and-security.md#cache) |
| `설정 문제: 캐시 폴더의 _url\...` / `_probe에 이 도구가 만들지 않은 것이 있습니다` | a link or a second file name inside that folder; delete that folder (it is only a download or a probe stamp) and run again |
| `알림: 다른 실행이 같은 녹음의 <stage> 단계를 계산하는 중이라 끝나기를 기다립니다` (also `GAME 설치를 확인하는`, `같은 주소의 소리를 내려받는`) | another run uses the same cache; this one waits and takes its result. Not an error |
| `... 캐시 폴더 안의 _locks\<name>.lock을(를) 잠글 수 없습니다` | the run could not get the lock and stopped before it changed anything; finished stages are still read from the cache. Make sure that no other run is going, delete the `_locks` folder and run again; if it comes back, check that the cache folder can be written, or give another one with `--cache-dir` |
| `알림: 캐시에 있던 <stage> 결과가 맞지 않아(...) 다시 계산합니다` | a cached stage result failed its check (a forged or damaged `result.json`, a decode whose duration does not match its `mix.wav`); the stage is computed again, nothing to do |
| `설정 문제: 캐시 폴더 안의 <id>\<stage>-...을(를) 지우지 못했습니다` | another program holds a file in that stage folder open, or the folder is not writable; close that program, delete the `<id>` folder inside the cache folder (that recording's intermediate results only) and run again |
| `설정 문제: 캐시에서 읽은 중간 결과가 서로 맞지 않습니다` | cached results of this recording do not fit together (copied from elsewhere or damaged); delete the `<id>` folder named in the message inside the cache folder and run again |
| `내부 오류: ...` | re-run with `--debug` and report the traceback. The line never shows the full cache or model folder path (`<캐시 폴더>`, `<모델 폴더>`). If it repeats for one recording only, deleting that recording's `<id>` folder in the cache usually clears it |
| `입력 문제: --url을 쓸 수 없습니다: 주소가 이 PC나 내부망을 가리킵니다` | the URL names this PC or the local network by address; only the user can allow that, by setting `PUNCHSTRIP_ALLOW_LOCAL_URL=1` |
| `입력 문제: --url을 쓸 수 없습니다` | copy the address again from the browser's address bar (no quotes, spaces or backslashes); see [Audio from a URL](cache-and-security.md#audio-from-a-url-optional-off-by-default) |
| `작업 실패: ...` | the log file named in the message, or re-run with `--debug` |
| `매니페스트 오류 ...` | fix each listed line; bar numbers: see "Which bar numbers" in [`manifest.md`](manifest.md). `박 단위를 이렇게 바꿀 수 없습니다` or `격자를 만들 수 없습니다`: the sound is fine, the named `grid` entry cannot be built on it; do what each line says (one line for every `tempo_fold` entry at fault): use the range it proposes or leave the entry out; where it only says `이 값을 고쳐 주세요`, leaving it out is not enough |
| `알림: mabi-ear 작업 'bass_raw'이(가) 실패했습니다(MabiEarTooOld). bass 없이 계속합니다` | exit 0, but the bass track is empty and the headline is `draft` (`ROLE_SKIPPED`): `--ear-pkg` / `MABIEAR_PKG` points to a mabi-ear older than this component; use the `analysis` folder of the same punchstrip tree and run again (the bass stage then runs, it is not taken from the cache) |
| `알림: ... 없이 계속합니다` (other) | a mabi-ear stage failed; the role is missing and the headline is `draft`; see the log named in the line |
| `알림: --out 안의 .publish-old-...은(는) ... 건드리지 않았습니다` | a folder in `--out` looks like an interrupted swap but its journal names something other than this tool's own results (or it holds other files or links); it was left untouched; look at it and delete it yourself. (The leftover of a run killed in its very first step is removed by the next run without this line.) |
