# mabi-ear — 소리 분석 MCP 서버

MabiIcco 브리지(Java)가 만든 **렌더 WAV + 메타 JSON**과 **원곡 녹음**을 파일 경로로 받아
정렬(DTW)·크로마 유사도·온셋·풍성함·밸런스·믹스 안 크기를 계산하고 JSON/마크다운 파일로 쓴다. Java 서버와는
파일로만 주고받고 서로 부르지 않는다.

> 유사도는 '원곡과 닮았나'이고 '좋게 들리나'가 아니다.

## 1. 설치와 실행

설치 전체(다른 PC, 등록, 스모크 시험)는 `INSTALL.md`. 여기서는 mabi-ear만 적는다. Python 3.11(`py -3.11`, 확인 3.11.9).
가상환경·캐시·임시 폴더는 모두 `analysis\.venv`, `analysis\.cache` 안에만 생긴다(git 제외, 사용자 홈에 쓰지 않음).

**자동(권장)**: `run-ear.cmd`를 처음 실행하면 `py -3.11`이 있는지 보고, `.venv`를 만들고 `requirements.txt`(실행용 고정 버전)를
설치한 뒤 서버를 띄운다. 설치가 끝까지 성공하면 `.venv\mabiear-deps.ok`를 남기고, 중간에 실패하면 다음 실행에서 다시 설치한다.
설치 출력과 오류 안내는 stderr로 간다(stdout은 MCP 전용). 인터넷이 필요하고 약 120 MB를 받아 디스크를 약 620 MB 쓰므로, 클로드 코드에 등록하기 전에
터미널에서 `run-ear.cmd --help`로 한 번 띄워 둔다. 0.4.1부터 패키지를 편집 설치(`pip install -e .`)하지 않는다: `run-ear.cmd`는
`<python.exe> -I -X utf8 <설치>\analysis\run_ear.py`로 띄우고, `run_ear.py`가 옆의 `mabiear` 폴더를 읽는다(그래서 옛 편집 설치의 판 정보가 낡아도 상관없다).

- 이미 3.11 환경에 `requirements.txt`를 깔아 두었다면 `MABIEAR_PYTHON=<그 python.exe>`로 그것을 쓴다(venv를 만들지 않는다).
- 시험(pytest)용은 `requirements-dev.txt`(= `requirements.txt` + pytest와 그 의존성).

**수동**(PowerShell, `analysis` 폴더에서):

```powershell
$env:PIP_CACHE_DIR = "$PWD\.cache\pip"
$env:TMP = "$PWD\.cache\tmp"; $env:TEMP = $env:TMP; $env:TMPDIR = $env:TMP
$env:PYTHONUTF8 = "1"
New-Item -ItemType Directory -Force .cache\tmp | Out-Null
py -3.11 -I -m venv .venv
Set-Content -Encoding ascii .venv\pip.ini "[global]`r`ndisable-pip-version-check = true"
<설치>\analysis\.venv\Scripts\python.exe -I -m pip install -r requirements-dev.txt
Set-Content -Encoding ascii .venv\mabiear-deps.ok ok
```

- **pip은 언제나 `PIP_CACHE_DIR`를 설정한 채로** 부른다(`pip list`·`pip freeze`도). 설정하지 않으면 pip이
  `%LOCALAPPDATA%\pip\cache`(사용자 홈)에 버전 확인 파일과 HTTP 캐시를 만든다. `.venv\pip.ini`의
  `disable-pip-version-check`는 그중 버전 확인만 막는다(run-ear.cmd가 venv를 만들 때 같이 만든다).
- 경로에 한글이 있으면 `PYTHONUTF8=1`이 없을 때 `pip freeze` 등이 실패한다. 설치 경로는 영문을 권한다(`run_ear.py`가 경고).

**서버 실행**: `run-ear.cmd [--out-dir <절대경로>] [--protect <폴더>]... [--log <파일>]`
(안에서 `<python> -I -X utf8 run_ear.py`). `-I`라서 현재 폴더·`PYTHONPATH`와 무관하다.

| 실행 인자 | 기본값 |
|---|---|
| `--out-dir` | 환경 변수 `MABIBRIDGE_OUT`이 있으면 `<그 폴더>\analysis`, 그다음 프로젝트 파일(아래)의 `analysis.dir`, 아니면 `<설치>\output\analysis`(브리지의 `output\render` 옆, `io.default_out_dir`). 쓸 때 없으면 만든다 |
| `--protect` | 기본 보호 폴더에 더함(반복 가능). 전체 경로만(상대 경로면 시작하지 않음, 브리지와 같음) |
| `--log` | `analysis/.cache/ear.log` (stderr에도 같은 로그, 시작 줄에 출력 폴더와 패키지 위치). 전체 경로만 |
| `--allow-network-paths` | 없음. 도구 인자에 네트워크 경로(`\\서버\공유\…`)를 받는다. 환경 변수 `MABIBRIDGE_ALLOW_NETWORK_PATHS=1`과 같다(브리지와 같은 이름) |

`run-ear.cmd`가 설정하는 환경변수: `NUMBA_CACHE_DIR`, `LIBROSA_CACHE_DIR`(디스크 캐시는
`LIBROSA_CACHE_LEVEL=1`로 끔), `LIBROSA_DATA_DIR`, `MPLCONFIGDIR`, `PIP_CACHE_DIR`, `TMP`/`TEMP`/`TMPDIR`
→ 모두 `analysis\.cache\…`. `PYTHONUTF8=1`, `OPENBLAS_NUM_THREADS=1`(아래 4절). 다른 방법으로 띄워도
`mabiear/__init__.py`가 비어 있는 캐시 변수를 같은 값으로 채운다.

**등록**(PowerShell, `<설치>`는 압축을 푼 폴더 또는 저장소의 전체 경로. `cmd.exe`도 전체 경로로 적는다. 이름만 적으면 클라이언트에 따라 지금 연 프로젝트 폴더의 `cmd.exe`가 먼저 실행될 수 있다. `--`는 `'--'`로 감싼다):

```powershell
claude mcp add --transport stdio mabi-ear '--' C:\Windows\System32\cmd.exe /c <설치>\analysis\run-ear.cmd
```

드럼 27 키 표는 패키지 자료 `mabiear/data/drum27_keys.json`(브리지 `src-bridge/mabibridge/engine/drum27_keys.json`의 사본, 시험이 같은지 본다).

## 2. 공통 규칙

- 입력은 모두 **절대 경로**(한글·한자 경로 그대로 됨). 입력 파일은 절대 고치지 않는다.
- 도구마다 선택 인자 `out_dir`(절대 경로, 생략 = `--out-dir`), `name`(생략 = 렌더 WAV 파일 이름 앞머리),
  `overwrite`(기본 false).
- 출력 이름: `<name>_align.json`, `_chroma.json`, `_onset.json`, `_richness.json`, `_balance.json`, `_ab.json`,
  `_loudness.json`, `_report.md`, `_leadcheck.json`+`_leadcheck.md`(lead_check, `mode: "accompaniment"`면 `_support.json`+`_support.md`), `_vocal.json`+`_vocal.md`(vocal_agreement)
  (`audio_info`는 `save:true`일 때만 `_info.json`).
- 성공 응답: `{"ok": true, "out_path": "...", "summary_text": "<한국어 2~5줄>", "summary": {...}}`
- 스템 도구(`stem_drum_hits`·`stem_bass_notes`·`stem_melody_notes`·`stem_chords`·`structure_repeats`)는 `out_dir`·`name` 대신 `out_json`(.json으로 끝나는 절대 경로, 선택)과
  `overwrite`. `out_json`이 없으면 파일을 쓰지 않고 전체 결과를 응답 `result`에 담는다(`out_path: null`). 있으면 그 파일에
  `mabiear.stem_drums/1`·`mabiear.stem_bass/1`·`mabiear.stem_melody/1`·`mabiear.stem_chords/1`·`mabiear.structure/1` 문서를 쓰고 응답에는 `summary`만. 보호 폴더·입력 스템 폴더 안은 `PROTECTED_PATH`.
- `report`는 구간 단위 경고(`lead_margin_low`: `from_measure`·`to_measure`만 있음)를 마디 표 대신 밸런스 절에 범위로 적는다(이전엔 `KeyError: 'measure'`로 죽었음). 새 도구 셋은 분석이 아니라 **기계 작업**(폰용 변환·A/B 발췌·마디선 위상 검사)이라 에이전트 없이 요청 파일로 돌리는 용도.
- 도구는 받은 순서대로 한 번에 하나씩 실행한다. 긴 분석 중 다른 호출은 기다린다. 비교에 쓸 `from_measure`를 이미 알 때는 `align`과 그 결과 파일을 읽는 호출을 한꺼번에 보내도 된다.
- 실패 응답: MCP `isError: true` + `{"ok": false, "error": "<코드>", "message": "<한국어>", "details": {...}}`
- **인자 오류 코드**: 브리지와 같은 `BAD_ARGUMENT`. 0.2.0까지는 `INVALID_ARGS`였으므로 응답에
  `"error_alias": "INVALID_ARGS"`를 함께 넣는다(옛 이름을 보는 호출도 그대로 동작). 새 코드는 `error`만 본다.
- **선택 인자**는 쓰지 않으면 뺀다. `null`도 받지만, 입력 스키마에는 뜻이 따로 있는 두 곳에만 나온다: `align`의 `tempo_ratio_range`(`null` = 범위 제한 없음. 고정 인자를 하나라도 주면 `null`도 기본 범위)와
  `structure_repeats`의 `thresholds`(`null` = `"auto"`).
- **모르는 인자 이름은 오류**: 도구 서명에 없는 인자(`{"sav": true}`, 오타 `b_offset` 등)는 분석 전에 `BAD_ARGUMENT`,
  `details.unknown`(받은 모르는 이름들)·`details.allowed`(받을 수 있는 이름). 전에는 MCP SDK가 조용히 버렸다.

| 오류 코드 | 언제 |
|---|---|
| `BAD_ARGUMENT` (옛 이름 `INVALID_ARGS`, `error_alias`) | 모르는 인자 이름, 인자 형식·범위가 틀림(**느슨한 변환 안 함**: 정수 인자에 `"2"`·`true`·`2.0`, 숫자 인자에 `"12"`, true/false 인자에 `"true"`, 목록 인자에 `"[0.9,1.1]"` 같은 문자열은 MCP SDK가 바꾸기 전에 거절), 상대 경로, **경로 문법 오류**(제어문자 U+0000–U+001F, Windows에서 `< > " \| ? *`, 드라이브 뒤가 아닌 `:`, 쓰는 중에 난 WinError 123·NUL 오류 — 분석 전에 거절), balance에 split 없는 메타, 분석 JSON 형식이 다름 |
| `FILE_NOT_FOUND` | 입력 파일(또는 메타 files[]의 파트 WAV)이 없음 |
| `AUDIO_READ_FAILED` | soundfile이 못 읽음(m4a, 깨진 파일 등) |
| `META_INVALID` | 메타 `schema`가 `mabibridge.render/1`이 아니거나 `measures`가 없음/잘못됨 |
| `ALIGN_FAILED` | 0.5초 미만 오디오, DTW 실패, 템포 비율이 0.5–2 밖 |
| `PROTECTED_PATH` | 출력 폴더가 보호 폴더 안이거나 **원본 입력 파일(WAV·메타·원곡)의 폴더 안**. 뒤의 경우에는 써도 되는 폴더를 문장과 `details.use`로 알려 준다(알려 줄 곳이 없으면 `use`도 없다). `report`·`phone_version`·`excerpt_ab`는 입력 파일 옆에도 쓸 수 있다 |
| `PROJECT_FILE_NOT_USED` | 파일을 쓰려는데 0.7이 읽던 프로젝트 파일을 쓸지 아직 정하지 않았다(아래 "보호 폴더"). 사용자가 서버 등록에 `MABIBRIDGE_PROJECT`를 그 파일이나 `none`으로 적고 서버를 다시 시작한다 |
| `NETWORK_PATH` | 경로 인자(입력·출력 모두)나 메타 `files[].path`가 로컬 드라이브 문자로 시작하지 않음(`\\서버\공유`, `\\?\`, `\\.\`). 파일을 건드리기 전에 거절한다. 서버를 `--allow-network-paths`로 띄우거나 `MABIBRIDGE_ALLOW_NETWORK_PATHS=1`이면 받는다 |
| `EXISTS` | `overwrite:false`인데 출력 파일이 있음(파일은 그대로 둔다) |
| `INTERNAL` | 그 밖의 예외(로그에 traceback) |

보호 폴더(출력 금지): 프로젝트 파일 `mabibridge-project.properties`의 `protect` 항목(브리지와 같은 파일·같은 찾기 규칙,
`INSTALL.md` 부록; 0.8.0부터 서버를 띄운 폴더에서는 찾지 않는다)과 `--protect`. 0.7이 읽었을 자리(띄운 폴더나 그 위)에만 파일이 있으면 시작 로그에 `NOTICE: project file NOT used`를 남기고, 사용자가 `MABIBRIDGE_PROJECT=<그 파일>` 또는 `none`으로 정할 때까지 쓰는 도구를 `PROJECT_FILE_NOT_USED`로 거절한다(브리지와 같음). `MABIBRIDGE_PROJECT`·`MABIEAR_PYTHON`이 상대 경로면 시작하지 않는다. 실제 경로로 비교한 뒤, 쓰려는 곳에서 위로 올라가 처음 있는 폴더와 그 위 폴더들을 보호 폴더와 같은 파일인지(`os.path.samefile`: 볼륨 번호와 파일 번호)로 비교한다. 그래서 대소문자, `..`, 8.3 짧은 이름, 정션, 심볼릭 링크, `subst` 드라이브, 허용했을 때의 `\\localhost\C$\…` 철자로도 그 안에 쓰지 못한다. 보장하지 않는 것은 사용자가 손으로 만든 파일 하드 링크와, 검사와 쓰기 사이에 다른 프로그램이 폴더를 바꾸는 경우다. punchstrip 0.7.x에 들어 있던 0.5.0까지는 실제 경로 문자열만 비교해서 `\\localhost\C$\…`로 적은 출력 경로가 보호를 피했다. `NUL`·`CON` 같은 장치 이름은 `BAD_ARGUMENT`. 분석 JSON(align_json 등)은 같은 출력 폴더에 있어도 되지만 덮어쓰지 않는다.

## 3. 도구 19개 (버전 0.8.2)

| 도구 | 입력(필수 / 선택) | 출력 파일 · 요약 |
|---|---|---|
| `audio_info` | `path` / `save` | 길이, 샘플레이트, 채널, peak·RMS dBFS(채널별 포함). 원래 샘플레이트 그대로 블록 단위로 읽음 |
| `align` | `render_wav`, `render_meta`, `original_audio` / `search_sec:[a,b]`, `mapping:"auto"\|"path"\|"linear"`(기본 `auto`), `auto_median_beats`(0.5), `auto_max_beats`(1.0), `tempo_ratio_range:[최소,최대]\|null`(기본 `[0.9, 1.1]`, 0.5 ≤ 최소 < 최대 ≤ 2.0. `null`은 범위 제한 없음, 고정 인자와 함께면 기본 범위), `segments:[{render_from_sec, render_to_sec}, …]`(구간별 정렬), 고정(0.5.0): `offset_sec` 또는 `first_downbeat_sec`(+`measure_offset`), `tempo_ratio` 또는 `orig_bpm`(아래 "아는 것 고정"), `keep_lead_in`(false, 아래 "시그니처 마디"), `detail`(false) | `_align.json`: `fixed{given, anchor_render_sec, anchor_orig_sec, tempo_ratio, searched}`(고정했을 때), `offset_sec`(전역 직선에서 렌더 0초 = 원곡 몇 초; 경로나 구간별 지도를 썼을 때 첫 마디 시각은 `first_measure_orig_sec`로 본다), `tempo_ratio`(원곡 시간 ÷ 렌더 시간, 1보다 크면 렌더가 빠름), `ratio_at_bound`(비율이 `tempo_ratio_range` 끝에 걸렸으면 true, 요약에도), `first_measure_orig_sec`, `mapping_requested`·`mapping_used`, `path_deviation_sec{median, max, max_raw, max_at_render_sec, max_deviation_at_sec(최대 편차 위치, 원곡 초), max_raw_at_render_sec}`, `beat_sec`, `mapping_decision`(판정 근거·`text`·`mapping_reason`·`over_max`·`path_refused`), `mapping_reason`(요약에도), `beat_repairs{count, share, beats[], rule}`(몰린 박 고치기, 4절), `segments[]`·`orig_gaps`·`segment_candidates[]`·`local_offsets[]`(아래 "구간별 정렬"), `confidence{level, mean_path_cost, baseline_cost, warnings}`, `global_search`(범위 제한일 때), `measures[]{orig_start_sec, orig_end_sec, beats_orig, local_tempo_ratio, deviation_from_line_sec}`, `path`(렌더초, 원곡초. 직선을 쓰면 직선 위 점). 해당할 때만 `lead_in`·`not_placed`·`extrapolated`(아래 "시그니처 마디"), `outside_recording`(아래 "녹음 밖의 시간"), `stereo`. 답에는 마디 표를 싣지 않고 `summary.omitted.measures`로 알린다. `detail: true`면 앞의 40마디를 싣는다 |
| `chroma_compare` | 위 3개 + `align_json` / `from_measure`, `to_measure`, `missing_hi`(0.5), `missing_lo`(0.25), `top_n`(5) | `_chroma.json`: 마디별 `score`(박 코사인 평균), `measure_cos`, 박별 `cos`, `missing`·`added` 음이름, 12음 세기 profile, `bottom`(하위 마디), `mean_score`, `stereo`(좌우가 상쇄될 때만) |
| `onset_compare` | 위와 같음 / `tolerance_ms`(50), `top_n` | `_onset.json`: 마디별 `f`·`precision`·`recall`·`envelope_corr`, `mismatched_beats[]{measure, beat, orig_only_render_sec, render_only_sec}`, `bottom`, `mean_f`, `scored_measures`(평균에 든 마디 수), `nothing_to_compare{count, measures[]}`(답의 `summary`에는 `measures`(전체 마디 수)·`scored_measures`도 들어간다). 원곡에 온셋이 없는 마디는 비교할 것이 없어 `f`·`precision`·`recall`이 null이고 평균과 하위 목록에서 빠진다. 평균에 든 마디가 0이면 `mean_f`도 null이다. `stereo`(좌우가 상쇄될 때만) |
| `richness_compare` | `render_wav`, `render_meta`, `original_audio`, `align_json` / `from_measure`, `to_measure`, `low_hz`(250), `high_hz`(2000), `top_n`(3) | `_richness.json`: 마디별 `render_onsets`·`orig_onsets`·`onset_ratio`(렌더/원곡), `render_band_db`·`orig_band_db`·`band_db_diff`(렌더−원곡)·`band_db_rel`(전체 세기 차를 뺀 대역 모양 차) `{low, mid, high}`, `full_db_diff`(세 대역 합의 전대역 세기 차, 렌더−원곡 dB), `render_sec`(렌더 마디 [시작, 끝] 초), `orig_sec`(정렬표의 원곡 마디 [시작, 끝] 초), `summary{measures(마디 수), mean_onset_ratio, total_onset_ratio(= render_onsets / orig_onsets), render_onsets·orig_onsets(구간 합), level_offset_db(무음 마디를 뺀 마디별 full_db_diff의 중앙값), band_db_diff_mean, band_db_rel_mean, silent_measures[{measure, silent}], level_measures(세기를 잰 마디 수), emptiest}`, `emptiest`(가장 빈 마디 top_n), `stereo`(좌우가 상쇄될 때만) |
| `balance` | `render_meta`(split `track`/`part`) / `mix_wav`, `weighting`(`"k"`\|`"rms"`, 기본 `k`), `from/to_measure`, `buried_mode`(`"relative"`\|`"fixed"`, 기본 `relative`), `buried_margin_db`(12, relative용), `buried_db`(12, fixed용), `silence_db`(-60), `low_hz`(200), `low_min_db`(-40), `low_rel_db`(6), `low_min_parts`(3), `buried_include_unpitched`(false), `lead_part`(트랙 번호 또는 라벨 `"T1"`·`"T1/melody"`·`"T1 만돌린"`·트랙 이름), `margin_band`([2.0, 3.5]), `sections`(`[{name, from_measure, to_measure}]` 또는 `[{name, start_sec, end_sec}]`, `lead_part`와 함께만) | `_balance.json`: `weighting_used`, `parts[]`(`programs`, `instrument_types`, `pitched`, `unpitched`), 마디별 `active_parts`(쉬지 않는 파트 수 N)·`threshold_db`(그 마디 묻힘 기준)·`mix_rms_dbfs`·`mix_k_db`·파트별 `rms_dbfs`, `rel_mix_db`(RMS), `k_db`, `rel_mix_k_db`(K-가중), `centroid_hz`, `silent`, `warnings[]`(`buried`에 `rel_mix_db_used`(판정에 쓴 값: weighting k면 K-가중, rms면 RMS)·`weighting`·`rel_mix_db`(RMS, 파트 기록과 같은 뜻)·`rel_mix_k_db`·`rms_dbfs`·`k_db`·`threshold_db`·`active_parts`, `low_crowding`), `counts`(`active_part_measures`, `buried_ratio`, `low_crowding_parts_counted`, `lead_margin_low` 포함), `lead_margin{lead_part, margin_band, competitors, rule, sections[{name, from_measure, to_measure, measures, lead_margin_db, median_db, min_db, min_measure, measures_below_band, in_band, status(low\|ok\|high\|no_data), main_competitor}], measures[{measure, lead_k_db, top_other, top_other_k_db, margin_db, in_band}], warnings}`(`lead_part`가 없으면 null) |
| `loudness_compare` | `pairs`(`[{name, ours, original}]`; `ours`는 파일 경로나 렌더 메타의 트랙 번호, `original`은 스템 경로, 한쪽에 여러 파일이면 더함), `render_meta`, `align_json` / `ours_mix`, `original_mix`, `sections`(`[{name, from_measure, to_measure}]` 또는 `[{name, ranges: [[첫, 끝], …]}]`), `from/to_measure`, `window_measures`(구간이 없을 때 8, 0 = 끔), `threshold_lu`(6.0), `silent_below_lu`(-30), `top_n`(8) | `_loudness.json`: 짝과 구간마다 `ours_lu`·`original_lu`(편곡·원곡 쪽의 `level_lu`, 파트가 자기 믹스 안에서 차지하는 크기), `diff_lu`(편곡 − 원곡), `status`(`ok`\|`ours_louder`\|`ours_quieter`\|`ours_silent`\|`original_silent`\|`both_silent`\|`no_data`), `flag{kind, advice: "listen and decide"}`, 쪽마다 `part_lufs`·`mix_lufs`·`blocks`·`gated_blocks`; `whole_song`, `sections` 또는 `windows`, `flagged`(차이 큰 순, 이어서 한쪽 무음; 이웃 창을 합친 것 포함), `both_silent[]`(두 쪽 다 소리가 없는 곳), `no_data[]`(재지 못한 곳), `places`·`compared_places`(전체 자리 수와 실제로 비교한 자리 수), `mix`(믹스로 쓴 것과 샘플레이트·채널), `method`, `warnings`. 답의 `summary`에는 `both_silent_count`·`no_data_count`와 `flagged` 항목별 `ranges`도 들어간다 |
| `stem_drum_hits` | `drum_stem_path`, `bpm`, `first_downbeat_sec` / `time_signature`("4/4"), `grid`(16\|32, 기본 16), `measure_offset`(1 = 첫 다운비트가 도구 몇 마디인가), `sections:[{name, from_measure, to_measure}]`, `min_confidence`(0), `low_tom_layer`(false), `phase_search_ms`(60, 0이면 끔), `out_json`, `overwrite`, `detectors`(기본 끔, 준 것만 실행: `hats`·`crash`·`all`) | `grid`(bpm·위상 `phase_sec`·마디 틱), `tempo_check{given_bpm, comb_bpm, comb_off_pct, beat_track_bpm, beat_track_off_pct, warning}`(1% 넘게 다르면 경고), `levels{stem_top_k_db, kick_ref_db, kick_ref_source}`, `counts`(종류별), `sections[{name, from_measure, to_measure, counts, hits}]`, `crashes[{pos, tick, measure, beat, confidence, rel_kick_db, section, pickup}]`, `hits[{pos, tick, measure, beat, tick_in_beat, section, class, confidence(0~1), confidence_label, sec, grid("16th"\|"32nd"), grid_error_ticks, level_db, level_source, rel_kick_db, rel_db_class, band, jump_db, decay_ms, centroid_hz, f0_hz, flatness, key, key_name, velocity, velocity_capped, would(꺼져 있어도 붙는 검출기 판정; 늦은 울림이면 `crash_at`), detector·crash_db(검출기가 바꾼 타격), crash_from(늦은 울림으로 더한 크래시: 원래 후보 타격의 pos)}]`, `detectors{on, stereo, hats, crash, skipped}`, `placements[{tick, len 24, pitch = 드럼 키, vel, pos, class, confidence}]`(드럼 27 트랙 melody 파트에 그대로 `score_put_notes`), `low_tom_layer_added`, `shaker_beats`, `dropped`(교차 대역 정리·격자 중복·min_confidence·`before_start`), `notes`(한계), `stereo`(좌우가 상쇄될 때만) |
| `stem_bass_notes` | `bass_stem_path`, `bpm`, `first_downbeat_sec` / `time_signature`, `grid`(16\|32), `measure_offset`, `min_note_ticks`(12), `range_low`(23)·`range_high`(71)(들리는 MIDI 음), `min_confidence`(0), `out_json`, `overwrite`, `detectors`(기본 끔, 준 것만 실행: `bass`·`bass-octave`·`all`) | `notes[{pos, tick, measure, beat, tick_in_beat, len(틱), pitch(들리는 음), name, confidence, confidence_label, octave_ambiguous, octave_reasons, strength_db, stable, voiced, reattacks, sec, grid_error_ticks, second_look(pyin이 놓쳐 다시 들어 더한 음), detector(검출기가 바꾸거나 더한 음)}]`, `measure_roots[{measure, root, root_pc, share, lowest, lowest_pitch, notes, pitch_classes}]`, `placements[{tick, len, pitch, vel, pos, confidence}]`(`score_put_notes`에 `pitch_mode: "sounding"`), `detectors{on, measures_poorly_voiced, bass{ran, added, would_add, sign}, bass-octave{ran, lowered, would_lower, raised, would_raise, listed_19, would_list_19, listed_19_at[{pos, pitch, name, if_lower}], listed_12, would_list_12, listed_12_at[{pos, pitch, name, if_lower}], sign}}`, `pyin`, `counts`(첫 다운비트보다 앞이라 뺀 음 `dropped_before_start` 포함), `limits`, `stereo`(좌우가 상쇄될 때만) |
| `stem_melody_notes` | `stem_path`, `bpm`, `first_downbeat_sec` / `time_signature`, `grid`(16\|32), `range_low`(45)·`range_high`(86)(들리는 MIDI, 12 이상 차이), `min_note_ticks`(기본 한 칸), `method`(`"auto"` 기본\|`"salience"`\|`"pyin"`\|`"ridge"`), `triplets`·`from_sec`·`to_sec`(ridge만), `measure_offset`, `sections`, `min_confidence`(0), `merge_gap_ticks`(기본 한 칸), `out_json`, `overwrite` | `notes[{pos, tick, measure, beat, tick_in_beat, length_ticks, pitch, name, confidence, source, octave_ambiguous, octave_reasons, pyin_agree, stable, sec, sec_end, grid_error_ticks, merged}]`(한 줄, 겹침 없음), `placements`(score_put_notes, 세기 10/8), `coverage{voiced_pct, voiced_of_loud_pct, loud_pct, note_time_pct}`, `range{low, high, p5, p50, p95}`, `sections[{name, from/to_measure, notes, octave_ambiguous, low_confidence, range}]`(없으면 8마디씩, `sections_auto`), `per_measure`, `track{method, tuning_cents, pyin_voiced_pct, …}`, `counts{notes, octave_ambiguous, register_moves, merged, dropped_short, dropped_before_start, …}`, `limits`, `stereo`(좌우가 상쇄될 때만) |
| `stem_chords` | `paths`(WAV 1–12개를 더함), `bpm`, `first_downbeat_sec` / `subtract_paths`(믹스에서 뺄 스템, 같은 길이·시간축), `bass_stem_path`, `key`(`"auto"` 또는 `"F minor"`·`"C"`·`"F#m"`), `qualities`(기본 maj·min·dim·aug·sus2·sus4·7·maj7·m7), `voicing_range`([48, 72]), `voicing_size`(3\|4), `per_beat`(true), `time_signature`, `measure_offset`, `out_json`, `overwrite` | `measures[{measure, chord("Am", "C/E"), root, root_pc, quality, confidence, beat_share, bass_agree, inversion, bass, beats[], alternatives[2], voicing[MIDI], voicing_names}]`, `beats[{pos, chord, root, quality, confidence, bass_agree, bass}]`, `key{used, given, estimated, estimated_r, second}`, `placements`(마디 길이 화음), `counts{measures, no_chord_measures, low_confidence_measures, qualities, bass_agree_pct}`, `method`, `limits`, `stereo`(좌우가 상쇄될 때만) |
| `structure_repeats` | `paths`(믹스 하나 또는 스템들; 이름에 drum이 든 스템은 크로마에서 뺌), `bpm`, `first_downbeat_sec` / `time_signature`, `measure_offset`, `n_measures`, `min_run_measures`(4, 2–32), `thresholds`(`"auto"` 또는 `{chroma, mfcc}`), `source_measures`([첫, 끝]), `out_json`, `overwrite` | `copy_map[{target[a, b], source[c, d], kind(exact\|harmony\|transposed), transpose, measures, similarity}]`, `measure_hints[{measure, source, transpose, similarity, earlier}]`, `runs[]`(최대 400, `runs_total`), `thresholds{mode, chroma, mfcc, min_run_measures, distribution}`, `coverage{measures, active, copy_target_measures, copy_target_pct, by_kind}`, `per_measure[{measure, active, source, kind, transpose}]`, `limits`, `stereo`(좌우가 상쇄될 때만) |
| `phone_version` | `wav`, `out`(기본 `<입력 폴더>/폰용/<이름>_폰용.wav`), `sample_rate`(22050), `peak`(0.98), `normalize`(true: 피크를 정확히 peak로, false: 넘칠 때만 줄임), `overwrite` | 휴대폰용 모노 PCM_16 파일 경로, 길이, 피크, 크기. 모노로 섞어 지워지는 소리가 있으면 `stereo`(자리는 마디 대신 `seconds_at`) |
| `excerpt_ab` | `render_wav`, `measures`([시작, 끝] 또는 쌍 목록 ≤ 64), B는 `original_audio` **또는** `b_wav`+`b_meta`(둘 중 하나). 원곡이면 `grid`{bpm, measure1_sec, beats_per_measure, measure_offset} + `render_offset_sec`/`render_meta` **또는** `align_json`(둘 중 하나), `lead_in_sec`(1.0), `tail_sec`(0.5), `out_dir`(기본 `<렌더 폴더>/변형/폰용`), `name_prefix`, `label`, `phone`(true), `write_b`(true), `join`(`"only"`·`"also"`), `join_first`(`"A"`·`"B"`), `join_gap_sec`(0.6), `join_pair_gap_sec`(1.2), `a_label`·`b_label`(두 쪽의 이름), `float_wav`(false, `phone: false`와만), `overwrite` | 같은 타임라인·같은 길이의 A(우리 렌더)/B(원곡) 발췌 파일 목록(`<prefix>_<from>-<to>[_<label>]_A_우리_폰용.wav`, `…_B_원곡_폰용.wav`)과 시작 초 — 수작업 발췌와 샘플 단위 일치. `windows[]`에 `heard`·`max_drift_sec`·`silent`(아래 "같은 박인지 확인"), `join`이면 `summary.joined`(아래 "한 파일로 이어 듣기"). 모노로 섞인 파일에서 지워지는 소리가 있으면 `summary.stereo`. `phone: false`면 원본의 샘플레이트·채널·PCM 깊이를 지키고, 부동소수점 원본은 16비트 PCM으로 쓴다(`float_wav: true`면 32비트 부동소수점). 16비트 범위를 넘는 발췌는 피크 0.98로 줄이고 그 파일의 `gain_db`와 경고로 알린다 |
| `downbeat_check` | `audio`(드럼 스템 또는 믹스), `bpm`, `beats_per_measure`(4), `candidates`(마디 1 시작 초 목록) **또는** `search`{around_sec, step eighth\|sixteenth\|beat}, `window_ms`(60), `band`(low = 킥 \| full), `out_json`, `overwrite` | 후보마다 예측 첫 박 ±창 안의 킥 수·비율·중앙 오차, 박 1·3 비율, 무작위 위상 기준선, `best`, `confidence`(high/medium/low), `phase_histogram`(`best` 위상에서 16분음표 칸마다 센 강한 피크 수). 모든 박에 킥이 있으면 박 위상만 확정되고 첫 박은 미결. `stereo`(좌우가 상쇄될 때만, 자리는 마디 대신 `seconds_at`) |
| `lead_check` | `original_audio`, `notes_json` + 시간 지도(`bpm`+`first_downbeat_sec`(+`time_signature`, `measure_offset`) **또는** `render_meta`+`align_json`) / `mode`(`"voice"` 기본\|`"accompaniment"` = 화음·반주, 아래 "반주 음의 근거"), `source`(`"mix"` 기본\|`"stem"`), `pitch_mode`(`"sounding"`), `velocities`, `tick_shift`(0), `from_measure`·`to_measure`, `side_k`(`"auto"` 또는 0–2), `range_low`·`range_high`(생략 = 음들에서), `octave_shift`(12의 배수, 생략 = 자동), `pyin`(생략 = stem일 때 켬), `repet`(false), `sections`, `transcription`(노래 전사 파일, 선택)·`transcription_key`(`"auto"`)·`transcription_min_note_sec`(0.12), `keep_marked`(false), `detail`(false, 기본 mode만), `out_dir`, `name`, `overwrite` | 답은 짧다: 개수, 먼저 들어 볼 곳 `listen{wrong(확신이 큰 틀림 10음까지), timing(5곳까지)}`, 파일 경로, 뺀 것 `omitted`. `detail: true`면 구간과 틀림·보류 목록까지 싣는다. 파일은 어느 쪽이든 같다. `_leadcheck.json`: 음마다 `{index, pos, tick, measure, sec, sec_end, time_offset_ms, name, verdict(agree\|wrong\|uncertain), heard_pc, heard_name, heard_midi, heard_note, heard_confidence, heard_alternatives[], octave_relation, confidence, reasons[], transcription_pitch, transcription_agrees, evidence{voiced, level_rel_db, ridge_share_expected, s1_rel_expected, s2_rel_expected, s1_top, s2_top, ridge_top, steady_*, attack_ridge_top, pyin_*}}`, `summary{counts, transcription{notes_with_transcription, wrong_to_uncertain, uncertain_to_wrong, kept, ignored_short, ignored_out_of_key_slides, key}, sections[{name, from/to_measure, notes, agree, wrong, uncertain, wrong_at, uncertain_at}]}`, `wrong[]`, `uncertain[]`, `warnings[]`, `analysis{mode_used, side_k, side_k_fit_scores, octave_shift, tuning_cents, time_offset{global_offset_ms, phrases[], fit_at_global, fit_at_zero, at_search_edge}, ridge_band_midi, voiced_pct, …}`, `timing_sec`, `stereo`(좌우가 상쇄될 때만). 스템이면 음마다 `timing{…}`, `summary.timing{…}`, `summary.sections[].doubtful_at[]`, `doubtful[]`, `analysis.timing`(아래 "일치한 음의 박자"); `_leadcheck.md` = 구간 표 + 박자가 의심스러운 음 + 음마다 표 |
| `vocal_agreement` | `transcription_path`(GAME CSV `onset,offset,pitch` 또는 탭 TXT), `notes_json` + 시간 지도(lead_check와 같음) / `pitch_mode`, `velocities`, `tick_shift`, `from/to_measure`, `sections`, `key`(`"auto"`\|`"none"`\|`"D major"`), `min_note_sec`(0.12), `slide_cents`(40), `head_sec`(1.0), `onset_tolerance_ticks`(24), `exclude_measures`([[첫, 끝]], 녹음→악보에서 뺌), `keep_marked`(false), `out_dir`, `name`, `overwrite` | `_vocal.json`: `total{score_notes, voice_heard, agree, score_to_recording_pct, sung_notes, covered, recording_to_score_pct, transcribed_notes, ignored_short, ignored_out_of_key_slides, onset_offset_ms_median, octave_relation_score_minus_sung, sung_not_in_arrangement, sung_outside_range(마디 범위를 준 때, 그 밖에서 부른 음 수. `recording_to_score_pct`는 이 음도 악보에 없는 음으로 센다), outside_recording}`, `sections[]`(같은 수를 구간마다), `score_disagreements[]`(악보 음·노래 음), `recording_not_in_score[]`(노래 음·그 자리의 악보 음), `score_no_voice[]`, `key`, `rules`; `_vocal.md` |
| `compare_renders` | `a_wav`, `a_meta`, `b_wav`, `b_meta` / `from/to_measure`(A 번호), `top_n`, `b_measure_offset`(0) | `_ab.json`(기본 name `<A>_vs_<B>`): A의 n마디 ↔ B의 n+`b_measure_offset`마디끼리 박 코사인 평균 `score`, `rms_diff_db`(B−A), `only_a`·`only_b` 음이름. `measures[]`·`bottom[]`에 `measure`(A 번호)와 `b_measure`(B 번호), `b_measure_offset`, B에 짝이 없어 건너뛴 A 마디 `skipped_measures`·`skipped_count`. 오프셋이 있으면 요약문에 "27마디(B 29마디)"처럼 두 번호. `stereo`(좌우가 상쇄될 때만) |
| `report` | (`align_json`, `chroma_json`, `onset_json`, `richness_json`, `balance_json`, `ab_json`, `b_chroma_json`, `b_onset_json`, `b_balance_json` 중 하나 이상) / `title`, `out_path`(절대), `b_measure_offset` | `_report.md`: 주의 문장, 정렬 요약(경고, 직선/경로 판정 포함), 마디별 표(유사도·빠진 음·더한 음·온셋 F·음 시작 렌더/원곡·밸런스 경고·A/B), 하위 마디 목록, `## 풍성함` 절(`richness_json`: 음 시작 수·대역 모양 차·가장 빈 마디), 밸런스 절(가중 방식). 받은 결과마다 좌우 상쇄와 손상된 샘플 알림도 옮겨 적는다. 답의 `onset_measures`·`onset_scored_measures`(B는 앞에 `b_`)는 온셋 결과의 전체 마디 수와 그중 실제로 비교한 마디 수다. `b_*_json`(B 렌더를 원곡과 비교한 결과)을 주면 표에 A·B 열을 나란히 둔다 |

**정렬 의심 알림(`alignment`)**: `align_json`을 쓰는 도구(`excerpt_ab`·`chroma_compare`·`onset_compare`·`richness_compare`·`loudness_compare`·`lead_check`·`vocal_agreement`)는
답에 `alignment{confidence, mapping_used, mapping_reason, repeat_ambiguous, ratio_at_bound, repaired_beats{count, in_range, measures}, segments[], warnings[]}`를
싣고 `warnings`를 글로도 적는다(`excerpt_ab`를 제외한 도구는 결과 파일에도). 신뢰도가 낮음일 때는 언제나 알리고, 반복 구간, 비율이 범위 끝에 걸림, 고친 박, 의심스러운
구간, 건너뜀 후보, `search_sec` 밖의 마디, 정렬이 놓지 않은 마디(`not_placed`), 정렬을 연장해 추정한 마디(`extrapolated`)는 고른 마디에 걸릴 때만 알린다. 신뢰도가 낮음이면 그 마디가 원곡의 같은 대목인지 먼저 들어 본다. `excerpt_ab`에 `grid`를
주거나 `write_b: false`면 `alignment`는 `null`이다. `beat_repairs`가 없는 예전 정렬 파일은 읽을 때 몰린 박과 구간 경계 바로 밖의 잘못된 시각을 메모리에서 고치고, 고친 마디를
경고에 적는다. 파일은 바꾸지 않는다.

**같은 박인지 확인(`excerpt_ab`)**: `grid`에 `render_meta`를 함께 주면 B를 악보의 마디 길이대로 놓으므로 길이가 다른 마디 뒤에서도 같은 박에 맞는다. 그때
`beats_per_measure`는 빼도 되고(`bpm`은 4분음표 템포), 악보와 맞지 않는 값은 `BAD_ARGUMENT`다. `grid.measure_offset`(기본 1)은 `measure1_sec`에서 시작하는 악보
마디로, 악보에만 있는 머리 마디가 하나면 2를 준다. `grid`를 쓰면 두 파일을 견주어 `windows[].heard.result`에 `fits`(제자리), `elsewhere`(다른 자리가 더 맞음,
`shift_sec`), `unclear`(가리지 못함)를 적고 뒤의 둘이면 경고한다. `windows[].max_drift_sec`은 발췌 안의 마디선·박·템포 변화에서 A와 B가 가장 크게 벌어진 시간(초)이고,
반 박을 넘으면 경고한다. 고른 마디의 90% 이상이 무음이면 `windows[].silent`가 `"A"`·`"B"`·`"both"`로 적히고 경고한다(파일은 만든다, `phone: true`면 모노로 섞은
소리로 잰다). 구간별 정렬이 자른 자리에 걸치는 발췌는 거절하고 `details.measures`에 나눌 마디를 준다.

**고치기 전과 후(`excerpt_ab`의 `b_wav`)**: 원곡 대신 악보의 두 판을 견준다. 고치기 전 판이 `render_wav`+`render_meta`(A, 이때 둘 다 필수), 고친 판이
`b_wav`+`b_meta`(B)다. 두 판의 마디 번호가 같아야 하므로 머리 마디는 둘 다 있거나 둘 다 없어야 한다. `grid`·`render_offset_sec`·`align_json`은 거절한다.
템포나 박자가 다르면 긴 쪽 길이에 맞추고 경고한다. 따로 쓴 파일 이름은 `…_A_before_phone.wav`·`…_B_after_phone.wav`다.
`before`·`after`는 기본 이름일 뿐이다. 악기만 다른 두 판처럼 앞뒤가 없는 비교에는 `a_label: "piano"`, `b_label: "harp"`를 주면
`…_A_piano_phone.wav`와 `…_piano-harp_phone.wav`가 된다. 이름은 영문·숫자·빈칸·`_ . -`로 40자까지, 처음과 끝은 영문이나 숫자다. 빈칸은
`_`로 바뀌고, 두 이름이 같으면 거절한다. 원곡과 견줄 때도 쓸 수 있고, 준 이름은 답의 `labels{A, B}`에 있다.

**한 파일로 이어 듣기(`join`)**: `"only"`는 모든 쌍을 이어 붙인 파일 하나만, `"also"`는 따로 자른 파일도 쓴다. 쌍 안은 `join_gap_sec`, 쌍과 쌍 사이는
`join_pair_gap_sec`만큼 쉰다(0–10초). 먼저 나오는 쪽은 원곡, 두 판이면 A이고 `join_first`로 바꾼다. 이름은 `<prefix>[_<label>]_original-ours[_phone].wav`
(순서에 따라 `ours-original`·`before-after`·`after-before`)이고 마디가 들어가지 않으므로, 같은 폴더에 또 만들 때는 `label`을 바꾼다(ASCII만). `summary.joined.pairs[]`에
마디와 두 쪽의 시작(`A`·`B`의 `start_sec`, `m:ss.s`로 적은 `at`)이 있다. `A.bars`·`B.bars`는 마디마다 `[마디, 초, "m:ss.s"]`로, 이어 붙인 파일 안의 시각이다. 한쪽에 소리가
없어 무음을 채웠으면 `pad_start_sec`·`pad_end_sec`에 그 길이를 적는다. 두 쪽 모두 첫 마디 앞 `lead_in_sec`부터 들린다. 쌍마다 B의 크기를 A에 맞추고
더한 값을 `b_gain_db`에 적는다. 그래서 세기만 고친 곳은 귀로 구별되지 않는다. 무음인 쪽이 있으면 맞추지 않고(`null`) 경고한다. `write_b: false`와는 함께 쓸 수 없다.

**좌우 상쇄 알림(`stereo`)**: 분석 도구는 왼쪽과 오른쪽의 평균을 듣는다. 두 쪽이 서로 지워져 평균이 채널보다 6 dB 넘게 작으면, 결과에 `stereo` 블록이
생기고 답에 "경고: 좌우 상쇄"로 시작하는 줄이 붙는다. 음높이를 듣는 `stem_melody_notes`·`stem_bass_notes`·`stem_chords`·`lead_check`(기본 mode)·`chroma_compare`·
`structure_repeats`는 0.1초쯤 이상 이어지는 소리를 음이름과 함께 알린다. 시각·타격·크기를 읽는 `align`·`onset_compare`·`richness_compare`·`compare_renders`·
`stem_drum_hits`·`downbeat_check`는 마디 전체의 소리를 재어 음이름 없이 마디나 시각만 알린다(`chroma_compare`와 `structure_repeats`는 음이름을 짚지 못한 마디에서도 마디 전체를 잰다).
음과 판정은 알림이 있으나 없으나 같다. 블록이 없으면 찾지 못했거나 모노 파일이라는 뜻이고, 상쇄가 없다는 증거는 아니다.

- `signals[]{signal, files, range_midi, affected_pct, strongest, measures_at, measures_total, measures[{measure, bands[{note, hz, sec, loss_db}], bands_total}]}`:
  상쇄가 잡힌 신호마다 하나. `loss_db`는 두 채널 세기의 평균 대비 좌우 합산 평균의 세기(0 = 같은 위상, −3 = 한쪽에만 있거나 서로 무관, −60 = 바닥), `affected_pct`는 도구에
  맡긴 부분의 소리 가운데 상쇄되는 몫(그래서 고른 마디에 따라 달라진다), `sec`은 그 마디에서 상쇄되는 소리의 길이다. `measures`는 40마디까지, 마디마다 4대역까지 싣고 `measures_at`은 전부 싣는다.
- `range_midi`가 없는 신호는 마디 전체를 잰 것이고 `measures[{measure, loss_db}]`만 있다. 음이름을 댄 신호의 `whole_at`은 그 가운데 마디 전체로도 상쇄되는 마디다.
- `signal`의 이름: `original`·`render`, `compare_renders`의 `a`·`b`(`b`는 B의 마디 번호), `stem`·`bass`·`harmony`, `structure_repeats`의 `texture`(드럼 파일), `downbeat_check`와 `phone_version`의 `input`.
  `downbeat_check`는 마디 대신 `seconds_at`([[시작, 끝]], 초)에 적고, 답은 "0:04–0:08"처럼 쓴다. `align`은 신뢰도가 "높음"이 아니면 마디를 놓지 않은 원곡 구간에서 상쇄되는 초도
  두 번째 `original`의 `seconds_at`에 적는다. 맞는 자리가 거기 있을 수 있다.
- `handled`: 언제나 `"warned"`. 평균을 그대로 들었고 지워진 소리는 되살리지 않았다는 뜻이다.
- `not_measured[]`: 재지 못한 것. 채널이 셋 이상인 파일(`channels`, 함께 더한 다른 파일은 잰다)과 손상된 샘플이 든 마디(`measures_at`이나 `seconds_at`)다. 답의 줄은 "재지 않았다"라고 적는다. 모른다는 뜻이다.
- 소리로 치는 기준은 파일 전체에서 정한다. 큰 곳보다 30 dB 넘게 작은 곳은 쉬는 곳으로 보므로, 마디를 골라 물어도 전체를 물어도 같은 답이 나온다.
- 마디 전체가 상쇄되면 무음이라고 하지 않는다. `chroma_compare`·`compare_renders`·`richness_compare`와 `report`는 "좌우 상쇄로 무음처럼 읽힌 … 마디"로 따로 적는다.
  `one_sided_silence`와 `silent_measures`에는 그 마디도 들어 있다. 좌우 평균 소리를 기준으로 적는 값이기 때문이다.
- `limit`: 쓴 기준. `lead_check`에 `source: "mix"`로 `side_k`가 0보다 크면 대역마다 `loss_side_k_db`도 있다.
- 읽는 법: 그 마디의 그 음 부근에서는 "없음"·"틀림"·"약함"을 악보의 잘못으로 보지 않는다. 왼쪽과 오른쪽을 모노 파일 둘로 나눠 같은 도구를 각각 돌리거나 들어 본다.
  `phone: true`로 만든 발췌는 모노로 섞여 그 소리가 또 지워지므로, 들려줄 때는 `phone: false`로 만든다. `phone_version`과 `excerpt_ab`는 모노로 섞은 파일에서 지워지는 소리를
  스스로 알린다. `excerpt_ab`의 신호 이름은 `A <이름>`·`B <이름>`이고, 채널 수가 다른 두 쪽을 이어 모노가 된 파일도 알린다.

**손상된 샘플(`damaged`)**: 부동소수점 WAV에는 숫자가 아닌 값(NaN, 무한대)이 든 샘플이 있을 수 있다. 오디오를 여는 도구는 그 값만 0으로 바꾸어 듣고 파일은 고치지 않는다.
좌우를 함께 재는 분석(`lead_check`의 기본 mode, `stem_melody_notes`의 `ridge`, `stem_drum_hits`의 좌우 검사)은 그 순간의 모든 채널을 0으로 둔다. `lead_check`의 `accompaniment`는
그런 샘플이 창에 든 음을 판정하지 않는다(`bad_samples`). 답에는 "경고: 파일 전체에서 손상된 샘플을 찾았습니다(1초 단위 표시)"로 시작하는 줄이, 결과에는
`damaged[{file, seconds_at, handled}]`가 생긴다. 마디를 골라 물어도 파일 전체에서 찾은 자리를 적는다. `handled`는 `"values"`(그 값만), `"frames"`(그 순간의 모든 채널), `"left_out"`(판정하지 않음)의
목록이다. 이름이 같은 파일이 둘이면 `A/mix.wav`처럼 폴더를 붙여 가른다.

**녹음 밖의 시간(`outside_recording`)**: `first_downbeat_sec`는 녹음보다 앞이어도 된다(음수, 앞뒤로 36,000초까지). 0초보다 앞이나 녹음이 끝난 뒤에 놓인 부분은
개수, 비율, 평균 어디에도 넣지 않고, 답이 "1–2마디는 녹음 밖이라 세지 않았다"처럼 한 번 알린다. 그 자리는 스템 도구가 결과의 `grid` 안에, `align`은 결과 맨 위에 적는다.

- `stem_drum_hits`·`stem_bass_notes`·`stem_melody_notes`: 녹음된 첫 마디부터 센다. `note_time_pct`는 녹음된 시간으로 나눈다.
- `stem_chords`: 반 박 이상 녹음된 박만 센다. 앞이 잘린 마디는 화음을 지키고, 녹음 밖의 박은 `measures[].beats`에 `null`로 남는다.
- `structure_repeats`: 온전한 마디만 견준다. 반 박 넘게 잘린 첫 마디는 빼고 `cut_measure`에 적는다. 견줄 마디가 둘 미만인 `n_measures`나 전부 녹음 앞에 있는 `source_measures`는 `BAD_ARGUMENT`다.
- `lead_check`: 녹음에 조금이라도 걸친 음만 판정한다. `accompaniment`는 녹음 밖의 음을 까닭 `outside_recording`으로 목록에 남긴다. 녹음 안에 음이 하나도 없으면 `BAD_ARGUMENT`다.
- `vocal_agreement`: 0초보다 앞에서 끝난 악보 음을 뺀다. 녹음의 끝은 전사 파일로 알 수 없으므로 그 뒤의 음은 '목소리 없음'이다. 악보가 노래와 한 번도 겹치지 않으면 `BAD_ARGUMENT`다.
- `align`: 시작을 고정했을 때 직선이 녹음 밖에 놓는 마디와 박을 비용과 편차에서 뺀다.

**일치한 음의 박자(`lead_check`의 `timing`)**: '일치'는 음의 가운데쯤에서 음이름이 같다는 뜻이고, 옥타브와 시작·끝은 보지 않는다. `source: "stem"`이면 시작과
끝을 따로 재서, 일치하지만 박자가 의심스러운 음을 `doubtful[]`과 md의 "박자가 의심스러운 음"에 늦음, 먼저, 길게 남음, 다시 침, 첫머리 순으로 싣는다. 종류
안에서는 심한 것이 먼저다. md의 표는 앞의 셋이 10음까지, 다시 침과 첫머리가 5음까지다. "틀림 0"이어도 종류마다 앞의 몇 음은 들어 본다.

**먼저 들어 볼 곳**: 답은 종류마다 가장 심한 음을 하나씩 든다. 첫머리 다른 음이 있으면 그 가운데 가장 심한 둘까지가 맨 앞에 오고, 다른 종류가 하나씩 뒤따르고,
남는 자리는 `doubtful[]` 순서로 채워 다섯 곳까지 든다. 이때 md도 첫머리 다른 음이 무엇인지 한 문장으로 설명한 뒤 같은 곳들을 "먼저 들어 볼 곳" 표로 맨 위에 두고,
나머지를 "그다음"에 적는다.

| 표시(md의 이름) | 뜻 | 수 | 귀에도 그렇게 들리면 |
|---|---|---|---|
| `late`(늦게 닿음) | 음이 시작하고 반 칸이 넘어서야 목소리가 그 음에 닿는다 | ms | 음을 한 칸 늦게 시작하고 앞 음을 그만큼 늘인다 |
| `early`(먼저 닿음) | 음보다 반 칸 넘게 먼저 목소리가 그 음에 있다 | −ms | 한 칸 일찍 시작하고 앞 음을 줄인다 |
| `overhang`(길게 남음) | 음이 끝나기 반 칸 넘게 전에 목소리가 다른 음으로 가거나, 한 칸 넘게 전에 멎는다 | ms | 음을 줄인다 |
| `extra_attack`(이어진 소리에 다시 침) | 앞 음과 같은 높이인데 목소리는 3 dB의 꺼짐도 소리의 변화도 없이 이어진다 | dB | 두 음을 하나로 잇는다 |
| `start_pitch`(첫머리 다른 음) | 첫머리 반 칸 넘게 목소리가 다른 음에 있다 | ms, 음이름 | 두 음으로 나눠 적혀 있으면 목소리가 도착한 음 하나로 잇는다. 음마다 소리를 새로 내는 악기, 특히 마이크에서는 음절이 하나 더 들리기 때문이다. 이미 한 음이면 귀에 다르게 들리지 않는 한 그대로 둔다 |

- 한 칸은 그 자리 템포의 16분음표이고, 반 칸은 적어도 60 ms다. `late`·`early`는 목소리를 말한다. `late`면 적힌 음이 너무 이르다. 경계 하나가 틀리면 이웃한 두 음에
  표시가 붙는 일이 많다(앞 음은 `overhang`, 뒤 음은 `early`).
- 곡 전체의 일정한 치우침은 먼저 빼고 `summary.timing.constant_offset_ms`에 적는다. 음 시작의 3분의 2 이상이 한 값의 반 칸 안에 모이지 않으면 이 값은
  null이고, 늦음과 먼저는 표시하지 않으며, `offset_groups[{offset_ms, notes, from, to}]`에 찾은 치우침을 셋까지 적는다. 그때는 `align`과 묶음이 바뀌는 마디를 살펴
  시간 지도부터 고친다.
- `not_measured_at`은 일치인데 목소리가 그 음에 50 ms도 머물지 않은 음이라 음높이부터 들어 본다. `outside_recording_at`은 녹음의 처음이나 끝에 걸려 재지 못한 음이다. 앞의 `offset_groups`와 이 두 목록은 파일에 있고, 답에는 `detail: true`일 때 나온다. `clipped`(`"start"`·
  `"end"`·`"both"`)는 녹음이 음 안에서 시작하거나 끝난다는 뜻이고, 녹음된 쪽 끝은 그대로 잰다.
- 표시는 들어 볼 곳이지 곧장 고칠 곳이 아니다. 표시가 없다고 맞는 것도 아니다. 16분음표의 반만큼 어긋난 음은 절반쯤만 찾는다. `source: "mix"`면
  `summary.timing`은 `{measured: false, reason}`이다.

**마디 오프셋**(`b_measure_offset` = k): 두 렌더의 마디 번호가 다를 때(예: A가 27–34마디, B가 29–36마디면 k = 2)
A의 n마디를 B의 n+k마디와 짝짓는다. `from_measure`/`to_measure`는 A 번호. `report`는 k를 인자로 받거나,
생략하면 `ab_json`에 적힌 값을 쓴다(둘 다 있는데 다르면 `BAD_ARGUMENT`). 표의 마디 칸은 `27 (B 29)`, 하위 마디
목록은 A 쪽 `27마디(B 29마디)`, B 쪽 `B 29마디(A 27마디)`로 적는다. B 쪽 결과의 마디 x는 A x−k 줄에 놓는다.

기준값의 뜻
- **빠진 음**: 마디 평균 크로마를 최대 1로 맞췄을 때 원곡 ≥ `missing_hi`(0.5)이고 렌더 < `missing_lo`(0.25)인
  음이름. **더한 음**은 반대.
- **묻힘**: 마디 소리 크기 차(파트 − 믹스, 믹스는 `mix_wav`, 없으면 파트 합)가 그 마디 기준 `threshold_db` 이하.
  비교 값은 `weighting`으로 고른다: `"k"`(기본) = K-가중 `rel_mix_k_db`, `"rms"` = 예전 RMS `rel_mix_db`.
  마디 RMS가 `silence_db`(-60dBFS) 미만인 파트는 쉬는 것으로 보고 경고하지 않는다.
  - `buried_mode: "relative"`(기본): 그 마디에서 쉬지 않는 파트 수 N으로 기준 = −(10·log10(N) + `buried_margin_db`)
    dB. `buried_margin_db` 12면 1파트 −12, 4파트 −18, 8파트 −21, 13파트 −23. 크기가 비슷한 파트 N개는 각각
    믹스보다 약 10·log10(N) dB 작으므로, 파트가 많을수록 기준을 낮춘다.
  - `buried_mode: "fixed"`: 예전 방식, 기준 = −`buried_db`(12) 고정.
  - **무음높이 파트는 기본으로 묻힘 판정에서 뺀다**: 드럼(program 27)·타악기(65–68 스네어드럼·큰북·작은북·심벌즈)·
    `instrument_type` D·M(그리고 핸드벨이 아닌 P). **실로폰 77(K)과 핸드벨 69–76(P, 고정음)은 음높이 있는 파트**다
    (예전에는 타악기로 빼서, 인게임에서 리드를 덮는 실로폰이 묻힘·경쟁 판정에 나오지 않았다).
    마디별 RMS·`rel_mix_db`는 그대로 적고 `unpitched: true`로 표시하며, 뺀 파트는 `params.buried_skipped_parts`.
    N에는 센다(믹스에 들어 있으므로). `buried_include_unpitched: true`면 예전처럼 판정. 노래(V·C)는 그대로 판정한다.
- **저음 뭉침**: **음높이 있는 파트만** 센다. 드럼(program 27)·타악기(65–68)·`instrument_type` D(드럼)·M(무작위 타악기)·
  핸드벨이 아닌 P·노래(V·C, 또는 `parts`가 `song`뿐인 파일)는 뺀다(실로폰 K·핸드벨은 센다 — +2옥타브·C5 이상이라
  저역에는 거의 걸리지 않는다). 트랙 정보는 렌더 메타 `tracks[]`,
  거기 없으면 파트 WAV 옆 같은 이름 `.json` 메타(브리지의 트랙별 메타)에서 읽고, 둘 다 없으면 음높이 있는 것으로 센다.
  박마다 `low_hz`(200Hz) 저역통과(버터워스 4차, 앞뒤 필터) RMS가 `low_min_db`(-40dBFS) 이상이고 (센 파트 중) 그 박에서
  가장 센 파트와 `low_rel_db`(6dB) 안인 파트가 `low_min_parts`(3)개 이상. 예전 조건은 `low_min_parts: 2`(드럼은 계속 제외).
- **리드 여유(`lead_part`)**: 마디마다 리드의 K-가중 소리 크기(리드 파일이 여럿이면 — split part에서 `"T1"` — 힘을
  더해 하나로) − 같은 마디에서 가장 센 **다른 음높이 파트**의 K-가중 소리 크기. 경쟁자는 무음높이(드럼·북·심벌즈)를 뺀 모든 파트로
  노래·실로폰·핸드벨과 같은 트랙의 다른 파트(`"T1/melody"`일 때 `T1/chord1`)도 든다. 쉬는 파트(마디 RMS < `silence_db`)는 뺀다.
  구간 값은 마디 값의 평균이고 `margin_band`(기본 [2.0, 3.5] dB) 아래면 `status: "low"`·경고 `lead_margin_low`(인게임에서 리드
  묻힘 위험), 안이면 `in_band: true`, 위면 `"high"`. 인게임 볼륨은 연주자와의 거리로 정해지고 팬이 없으므로 모노 합으로 잰다.
  `sections`가 없으면 고른 범위 전체가 구간 하나(`"all"`), `start_sec`·`end_sec` 구간은 가운데가 그 안인 마디.
- **스템 단서(`stem_drum_hits`)**: 앞선 시제품 스크립트의 규칙을 옮겼다(학습 없음). 드럼 스템을 모노 44.1 kHz,
  STFT 2048/256으로 대역 세기 low 30–150, lowmid 80–300, body 150–400, noise 1.5–5k, high 6–16k, cym 3–16k Hz. 대역 플럭스
  봉우리를 대역 묶음마다 따로 찾아(같은 16분에 킥과 하이햇이 함께 남음) 나눈다: 저역 → 킥(기본)·탐(80–300 Hz가 가장 세고 −10 dB까지
  150 ms 이상, body가 저역보다 크지 않음; f0 < 110 로우·< 170 미들·그 위 하이), body+noise → 스네어(noise 점프 ≥ 5 dB, body ≥ 3 dB,
  감쇠 ≥ 50 ms)·사이드 스틱(짧고 body 약함)·고스트(스네어 모양인데 구간 스네어 90번째 백분위보다 10 dB 이상 작음; 구간은
  `sections`, 없으면 8마디씩), 고역 → 크래시(3–16k 감쇠 ≥ 450 ms·점프 ≥ 9 dB)·라이드(긴 감쇠·작은 점프·평탄도 < 0.2, 언제나
  낮은 신뢰도)·닫힌 하이햇(6–16k 감쇠 < 120 ms)·오픈 하이햇(120–450 ms). 하나 더함: 6–16k가 450 ms 넘게 울리고
  점프 ≥ 9 dB인데 3–16k가 빨리 떨어진 것(스네어와 함께 친 크래시)도 크래시. 교차 대역 정리로 저역의 스네어 몸통, 중·고역의
  킥 클릭, 스네어 줄을 오픈 하이햇으로 본 것을 뺀다(`dropped`). 첫 다운비트보다 16분음표의 절반 넘게 앞선 타격도 빼고
  `dropped.before_start`로 센다. 위상: 16분 격자 빗살 합을 ±`phase_search_ms`(2 ms 간격)에서
  최대로. 템포 확인: 같은 빗살을 비율 0.97–1.03(0.0005 간격)에서 찾은 `comb_bpm`과 librosa 템포. 격자: `grid` 16이면 24틱에
  맞추고 남은 차가 7틱을 넘거나 같은 종류가 같은 칸에 겹치면 12틱(32분), 32면 언제나 12틱. 세기: 소리 크기는 스템을 K-가중해
  타격 시작부터 100 ms(다른 대역 묶음 타격과 30 ms 안에 겹치면 자기 대역 크기 + 홀로 친 같은 종류의 (전대역 − 대역) 중앙값),
  스템 99.5번째 백분위 기준(`level_db`), `rel_kick_db` = 그 값 − 홀로 친 킥의 90번째 백분위. 키 세기 v = 15·10^((rel_kick_db −
  level_db_vs_kick)/40)을 반올림해 1–15(키 표 `src-bridge/mabibridge/engine/drum27_keys.json` — 브리지 `instruments`의
  `drum_keys`와 같은 파일). `placements`는 구간 기준으로 −14 dB보다 작은 타격·낮은 신뢰도이면서 −8 dB보다 작은 타격을 뺀다.
- **스템 단서(`stem_bass_notes`)**: 베이스 스템 모노 22050 Hz, pyin(2048/256, `range_low`–`range_high`), 30–500 Hz 대역
  플럭스 온셋. 음은 온셋(또는 소리 시작)부터 대역 세기가 봉우리보다 12 dB 떨어지거나, 음높이가 0.8반음 넘게 60 ms 바뀌거나,
  다음 온셋까지. 음높이는 유성 프레임 반올림 MIDI의 중앙값. 격자에 맞추고(16 → 24틱, 32 → 12틱) 같은 시작은 긴 쪽을,
  12틱 안에 이어지는 같은 음은 하나로 합친다(`reattacks`). `min_confidence`가 0.5보다 작으면(기본 0) **한 번 더 듣는다**. 스템의 가장 큰 소리에서 12 dB 안인데도 pyin이
  유성으로 보지 않은 구간에서, pyin이 짐작한 음높이가 105 ms 이상 머물고 신호가 그 높이로 되풀이되며(강도 0.70 이상), 2배음이나 3배음이 양옆 사이보다 8 dB 이상 솟아 있고
  그 자리에서 다른 음높이나 온셋이 시작하면 음으로 적는다. 더 짧은 소리가 같은 음높이의 음으로 이어지면 그 음의 첫머리로 본다. 이렇게 더한 음에는 `second_look: true`가 붙고
  `confidence_label`은 low, `confidence`는 0.5보다 작다. pyin이 찾은 음은 건드리지 않고 빈자리만 채우므로 같은 음의 약한 것과 뚜렷한 것이 나란히 남을 수 있다(둘 다 pyin 음이거나
  둘 다 `second_look`일 때만 합친다). 앞 음 안에서 시작한 음은 다음 빈 칸에 적되 `sec`은 소리가 난 시각 그대로 두므로 `grid_error_ticks`가 −12보다 작을 수 있다.
  `min_confidence`가 0.5 이상이면 더 듣지 않고, pyin 음 가운데 low인 것도 빠진다(`bass` 검출기가 더한 음은 그 뒤에 들어가므로 남는다). 파이썬 함수 `stems.bass_notes_sec`의 음에도
  `second_look`이 붙고, 첫머리를 되찾은 음에는 pyin이 잡은 시작 시각이 `tracked_t0`로 남는다. 옥타브 애매: 음 안 pyin 프레임 15% 이상이 ±12, 기본음이 2배음보다
  10 dB 넘게 약함, 한 옥타브 아래 대역이 기본음과 6 dB 안. 마디 근음: 마디 안 길이 × 세기, 첫 박 음 ×2, 가장 낮은 음 ×1.5로
  음이름을 더해 가장 큰 것.
- **검출기(`detectors`, 두 스템 도구에서는 기본 끔)**: 규칙과 문턱값 전부는 `mabiear/detect.py` 첫머리 설명에 있다.
  스템 도구는 `detectors`에 준 것만 실행한다. 판정은 꺼져 있어도 타격·음마다 계산해 `detectors.*.sign`(켜 볼 만한
  곡인지)에 쓰고, 켠 것만 결과를 바꾼다. 밑그림 도구 punchstrip-draft는 같은 규칙을 네 가지 모두 켜고 시작하며,
  곡에 맞지 않는 것은 `--no-try`로 끈다.
  - `hats`(드럼, 스테레오 스템): 닫힌 하이햇으로 잡힌 오픈 하이햇을 좌우 차이 신호의 꼬리로 오픈으로 바꾸고, 그 꼬리에서 생긴
    약한 가짜 타격(8분 사이 16분 자리)을 뺀다. 꼬리 속에서 좌우 차이 고역이 직전 40–10 ms의 골보다 10 dB 이상 다시 솟아 앞 타격
    봉우리의 4 dB 안까지 오르고, 30 ms 안에 스네어·킥·크래시·라이드가 없으면 하이햇이 닫히는 진짜 타격으로 보고 남긴다(인게임에서
    짧은 오픈 하이햇을 적는 유일한 방법이 "오픈 뒤 닫힌 타격"이다).
  - `crash`(드럼, 스테레오 스템): 좌우 차이 6–16 kHz가 40–430 ms 동안 높게 머무는 고역 타격이 후보다. 그 타격 자체의 심벌 소리
    (20–150 ms 좌우 차이 고역의 중앙값)를 곡의 뚜렷한 크래시(기본 검사가 찾은 크래시의 75번째 백분위, -4 dB보다 낮게
    잡지 않고 기본 크래시가 없으면 -4 dB)와 견주어, 약한 만큼 세기를 낮춰 적는다(작게 묻힌 진짜 크래시는 작은 크래시로).
    그 타격 자체의 소리가 제 40–430 ms 바닥값보다 6 dB 넘게 낮으면 그 타격에는 제 울림이 없고 뒤따르는 다른 소리가 바닥값을
    채운 것으로 보고 바꾸지 않는다(곡에 기본 크래시가 있든 없든 같다). 뚜렷한 크래시보다 12 dB 넘게 약해도 바꾸지 않는다(개발용
    여섯 곡의 후보는 기준에서 9.3 dB 안쪽이거나 14.8 dB 넘게 아래였고, 문턱은 그 사이다). 후보는 기준을 움직이지 않으므로 약한
    후보가 많아도 기준이 내려가지 않는다. 바꾼 타격의 `crash_db`는
    그 차이(0 = 뚜렷한 크래시만큼, 음수 = 그만큼 약함)이고, 세기는 키 표의 크래시 권장 세기 × 10^(crash_db/40)(넘지 않음)이다.
    울림이 그 타격보다 뚜렷이 늦게 시작하면(타격 뒤 60–350 ms에서 좌우 차이 고역이 6 dB 이상 솟고, 그 뒤 수준이 솟기 전 타격
    자체의 소리보다 4 dB 이상 높음) 그 타격은 크래시가 아니다. 솟는 곳 35 ms 안에 다른 타격(기본 검사의 크래시가 있으면 그것,
    없으면 가장 가까운 것)이 있으면 원래 타격은 그대로 두고 그 자리에 크래시를 더한다. 그 세기(`crash_db`)는 그 자리 울림의
    20–150 ms 소리를 뚜렷한 크래시와 견준 값과, 40–430 ms 바닥값을 뚜렷한 크래시의 바닥값(75번째 백분위, -7 dB보다 낮게 잡지
    않음)과 견준 값 중 약한 쪽이다. 그래서 300 ms쯤 안에 사라지는 짧은 울림은 작은 크래시가 된다. 그 칸에 적히는 스네어나 킥이 있으면
    (`placements`에서 빠지거나 `min_confidence`에 못 미치는 타격은 치지 않는다) 더한 크래시는 그 타격보다 크게 적지 않는다(그 타격 크기에 해당하는 기본 크래시 세기를 넘지 않는 선, 둘 이상이면 가장 작은
    것). 늦은 울림이 몇 개든 어떤 순서로 오든 같은 상한을 지킨다. 그 칸에 스네어도 킥도 없으면(하이햇, 라이드, 고스트 노트,
    사이드 스틱, `hats`가 뺀 타격) 울림의 세기 그대로 적는다. 크래시는 칸마다 하나다. 다른 늦은 울림이 이미 더한 크래시가 있으면
    둘 중 큰 세기를 남기고, 기본 검사의 크래시나 바꾼 후보가 있으면 더하지 않고 그 세기와 울림의 세기 중 큰 쪽을 남긴다. 그
    크래시는 기본 검사가 이미 스네어·킥과 함께 적은 것이기 때문이다. `would_add`와 추천도 새로 생기는 크래시를 칸마다 하나씩만
    센다. 한 시각에 타격이 여럿이면 크래시, 스네어·킥, 나머지 순으로 고른다. 그런 타격이 없으면 위의 규칙대로다. 개발용 여섯 곡에서 네 곡에 14번 있었고(그중 11번은 다음 박의 크래시나 스네어보다 69–104 ms 앞선 하이햇·라이드),
    사람이 받아 적은 악보가 있는 11번 중 9번은 크래시가 늦은 쪽 타격에 있었다.
  - `bass`(베이스): pyin이 음을 잘 못 잡는 마디(유성 비율 0.5 미만)의 빈 16분 칸에 다시 쳐진 아주 낮은 음(B1 이하)을 더한다.
  - `bass-octave`(베이스): 한 옥타브 어긋난 낮은 음을 올리거나 내린다. 옮긴 음에는 `octave_ambiguous`와 까닭 `octave_raised`·`octave_lowered`가 붙고, 개수는 `raised`·`lowered`(꺼져 있으면
    `would_raise`·`would_lower`)다. **올림**은 모든 마디의 MIDI 47 이하 음에 적용한다. 적힌 음의 3배음이 2배음·4배음보다 모두 8 dB 넘게 약하고, 5배음도 4·6배음 가운데 약한 쪽보다 크지 않으며,
    기본음이 2배음보다 크지 않을 때 올린다. 기본음이 3 dB 이내로 더 크면 6배음이 5·7배음보다 8 dB 이상 솟았을 때만 올린다. 위쪽 배음이 없는 사인파는 옥타브를 가릴 수 없어 그대로 둔다.
    **내림**은 `bass`처럼 pyin이 음을 잘 못 잡는 마디에서만 한다. MIDI 35–47 음 가운데 기본음이 2배음보다 12 dB 넘게 크고 한 옥타브 아래 음의 3배음이 따로 솟아 있는 음은 내린다(기본음이
    거의 사라진 낮은 음의 2배음을 읽은 경우). 파형 주기로도 본다. 이런 마디의 MIDI 35–47 음에서 두 배 주기가 0.03 넘게 더 뚜렷하면 한 옥타브 내린다. 차이가 그보다
    작지만 같은 쪽을 가리키는 음(두 봉우리를 정수 지연 사이로 포물선 보간해서, 두 배 주기 > 0.7이고 0.01 넘게 더 뚜렷함)은
    0.5초 안에 붙은 같은 음이 내려갔을 때 따라 내린다(한 소절에서 거듭 치는 같은 음은 같은 옥타브). 한 옥타브 아래 음의 3배음은 없고 적힌 음의 3배음이 살아 있으면 어느 규칙으로도 내리지 않는다. 진짜 높은 음은 두 주기가
    같게 나와 따라 내리지 않는다. 음 첫머리의 검사 창(6–128 ms)은 어택이 차지할 수 있다. 어택은 적힌 음의 주기로 되풀이되어
    한 옥타브 낮게 울리는 음도 두 검사에 다 걸리지 않는데, 그런 음은 창 전체가 음 안에 들어갈 때 60 ms 뒤에 같은 기울기 검사를
    다시 하고, 같은 쪽을 가리키면 위와 같이 옆의 내려간 같은 음을 따라 내린다(혼자서는 내리지 않는다). 검사 창은 음이 끝나는 곳
    (다음 음이 시작하는 곳, `bass`도 켰으면 `bass`가 더한 음이 시작하는 곳)에서 끊고, 남는 창이 60 ms보다 짧은 음(66 ms보다 짧은
    음)은 검사하지 않는다. 창이 다음 음까지 들어가면 다음 음을 읽기 때문이다. pyin이 내는 가장 짧은 음(69.7 ms)도 검사한다. 음높이를 한 옥타브와 5도 아래 음의 셋째 배음에서 읽었을 수 있는 음(세 배 주기가 > 0.7이고 한 배·두
    배·1.5배 주기보다 0.03 넘게 더 뚜렷하며, 그 낮은 음의 5배음 곧 적힌 음의 5/3 주파수가 적힌 음보다 31 dB 안쪽, 2·4배음 곧
    2/3·4/3 주파수가 24 dB 안쪽)은 옮기지 않고 적힌 대로 둔 채 들어 볼 곳으로 알린다. `octave_reasons`에
    `third_harmonic_suspect`, 개수는 `detectors.bass-octave.listed_19`(꺼져 있으면 `would_list_19`), 자리는 `listed_19_at`
    (`pos`, `pitch`, `name`, 19반음 아래 음 `if_lower`). 1.5배 주기 검사는 적힌 음보다 5도 낮은 음을, 5배음 검사는 5도·4도
    겹음과 배음 없는 12도 아래 소리를 걸러 낸다. 그래도 진짜 높은 음 밑에 5배음까지 있는 작은 베이스 음이 12도 아래에서 같이
    울리면 같은 모양이 나와(합성음에서 25–50 %가 통과), 옮기지 않고 알리기만 한다. 개발용 여섯 곡에서 두 곡에 13개였고, 모두
    적힌 음은 틀렸다(사람이 받아 적은 음과 19반음 아래 음이 11개 같고 2개는 반음 달랐다). 내린 음 바로 뒤(한 칸 안)에 같은 음으로 적힌 채
    남은 음도, 적힌 음의 주기와 두 배 주기가 모두 뚜렷하면(앞의 것이 더 뚜렷하고 둘 다 > 0.7) 옮기지 않고 알린다. `octave_reasons`에
    `octave_high_suspect`, 개수는 `listed_12`(꺼져 있으면 `would_list_12`), 자리는 `listed_12_at`(`if_lower`는 한 옥타브 아래 음). 사라져 가는
    진짜 높은 음도 같은 모양이라 들어 보고 정한다. 개발용 여섯 곡의 베이스 3,341음 중 8개였고, 받아 적은 악보가 있는 7개는 모두 한 옥타브 아래였다.
- **멜로디(`stem_melody_notes`)**: 노래 스템 모노 22050 Hz, CQT(hop 256 = 11.6 ms, MIDI 36–108, 반음에 3칸)를 로그 압축하고
  반 옥타브 중앙값 빼기로 희게 함(빼지 않으면 자음·심벌 번짐이 음역 꼭대기를 이김). 배음 합 `sal = Σ 0.84^(h−1)·W(배음 h)`, h 1–8, 그
  칸에 제 에너지가 없고 한 옥타브 위가 세면 깎음(0.55배까지; 하이패스로 기본음이 약한 보컬은 홀수 배음이 살아 있어 그대로 이김).
  비터비(무성 상태 하나): 프레임당 2/3반음까지는 공짜, 도약은 e^−6, 옥타브 도약(11–13반음)은 e^−4 더 — 겹친 보컬·옥타브 더블에서 가장
  센 줄을 지킨다. 유성 = 스템 크기(95번째 백분위 −28 dB 중심)와 배음 합 뾰족함(봉우리/중앙값, 2.2 중심) 로지스틱의 곱. `auto`는 pyin을
  둘째 의견으로만(같은 음 프레임 비율 `pyin_agree` → confidence ±0.05, 옥타브가 다르면 `pyin_other_octave` 표시; 음은 옮기지 않음 —
  평가 스템에서 pyin 옥타브가 더 자주 틀렸다). 음 나누기: 무성에서, 5프레임 중앙값 음높이가 0.6반음 넘게 6프레임(70 ms) 바뀔 때(비브라토는
  안 끊음), 같은 음높이 안의 온셋(스펙트럼 플럭스 봉우리 또는 6 dB 넘는 세기 골 뒤 재어택). 음높이 = 조율(소수 부분의 원형 평균)을 뺀 중앙값.
  음역 정리: 확실한 음들의 길이 가중 중앙값에서 9반음 넘게 떨어진 음은 그쪽 옥타브 배음 합이 자기의 0.5배 이상이면 옮김(`register_moved`).
  격자: 시작·끝을 칸에, 같은 시작은 confidence 큰 쪽, 겹치면 앞 음을 자름, 같은 음이 한 칸 안에서 온셋·세기 골 없이 이어지면 합침, 한 칸보다
  짧으면 뺌. `octave_ambiguous`: 한 옥타브 위·아래 배음 합이 0.8배 이상(`other_octave_strong`), pyin이 옥타브 다름, 음역 정리로 옮김.
- **화음(`stem_chords`)**: 스템 합(또는 믹스 − `subtract_paths`) 모노 22050 Hz, HPSS 화성 부분(margin 2)의 `chroma_cqt`(hop 512,
  36칸/옥타브) 박 평균, 박마다 최대 1. 템플릿 9종(근음 1, 3도·5도 0.8, 나머지 0.6) 코사인 − 종류 값(7화음 0.03, sus 0.04, dim·aug 0.05).
  조 가중: Krumhansl 추정(또는 `key`) 음계 안 화음 +0.04, 그중 으뜸·딸림·버금딸림 +0.02. 베이스 가중 +0.4 × 베이스 크로마(근음):
  `bass_stem_path`의 희게 한 배음 합(MIDI 24–60, 프레임마다 가장 센 후보 하나) — 없으면 화성 합의 MIDI 28–52(약함: 베이스 스템을 `paths`가
  아니라 `bass_stem_path`로 줄 것). 박 30 dB 아래는 "N". 박 사이 비터비(바꿈 값 0.08), 마디 화음 = 박 점수 합(첫 박 1.5배) 최대.
  confidence = (최선 − 근음이 다른 차선)/0.15. 보이싱: 밀집 배치, 첫 마디는 범위 가운데, 다음부터 앞 보이싱에서 가장 적게 움직임
  (3음 7화음은 5음을 뺌, 4음 3화음은 근음을 옥타브 위로 더함).
- **반복 구조(`structure_repeats`)**: 22050 Hz, hop 512. 크로마 = 드럼 아닌 파일 합(파일 하나면 HPSS 화성 부분)의 `chroma_cqt` 박
  평균(박마다 L2), 음색 = 전체 합의 MFCC 20 마디 평균(곡 전체로 z-점수, L2). `S_r(i, j)` = 박 코사인 평균(j를 r반음 올려 i와 비교),
  `S_mfcc`. 자동 문턱: 2마디 이상 떨어진 소리 있는 마디 쌍의 `S_0` 분포로 chroma = 중앙값 + 0.45 × (p99 − 중앙값)(0.80–0.97),
  mfcc = 중앙값 + 0.68 × (p99 − 중앙값)(0.30–0.80). 모든 마디가 비슷한 루프 곡에서는 두 문턱이 저절로 높아진다. 0.85처럼 정해 둔 값은 곡마다 맞지 않아서 `"auto"`가 기본이다. 대각선(마디 차 ≥ 2)에서 `S_0 ≥ chroma`가 `min_run_measures` 이상 이어지면 반복, 그 안에서
  `S_mfcc ≥ mfcc`도 이어지면 exact, 나머지 harmony; r ≠ 0에서 `S_r ≥ chroma`이고 `S_0`보다 0.05 크면 transposed. 복사 지도: 마디마다
  exact > harmony > transposed, 긴 반복, 높은 유사도, 앞 원본 순으로 하나, 원본이 한 마디씩 나아가면 한 항목으로 묶음.
- **아는 것 고정(`align`, 0.5.0)**: 직선 원곡 = a + b × 렌더에서 준 것은 그대로 쓰고 나머지만 찾는다. `offset_sec` = a(렌더 0초가
  원곡 몇 초), `first_downbeat_sec` = 렌더 `measure_offset`마디(생략하면 메타의 첫 마디) 시작의 원곡 시각(스템 도구와 같은 약속),
  `tempo_ratio` = b, `orig_bpm` = 원곡 BPM(렌더 템포가 하나일 때 b = 렌더 BPM ÷ orig_bpm). 비율만 주면 그 비율 하나로 전역 탐색 뒤
  오프셋만 다듬고(`fit_method: fixed_ratio+offset_search`), 시작만 주면 그 점을 지나는 직선의 비율을 `tempo_ratio_range` 안에서
  찾고(`fixed_offset+ratio_search`), 둘 다 주면 탐색 없이 그 직선(`fixed`; `mapping: auto`면 `linear`, `path`면 그 직선 ±1초 띠
  DTW). 언제나 띠 DTW 방식이고 `segments`와는 함께 쓰지 않는다. 반복 구간이 있는 곡은 `search_sec`으로 원곡을 좁힌다(시험: 8마디
  렌더가 비율만 고정하면 뒤 후렴 188.5초에 붙었고, `search_sec [55, 85]`로 65.16초 — 실제 65.21초). 전역 탐색은 고른 위치에서 2초
  넘게 떨어진 다른 위치 중 점수가 최고의 0.85 이상인 것을 3개까지 `alternatives[{offset_sec, score, score_ratio,
  first_measure_orig_sec, shift_sec(고른 위치에서 떨어진 초)}]`로 적고, 0.95 이상이 있으면 `repeat_ambiguous: true`, 경고(후보 시각과 `search_sec`으로 좁히라는 말),
  신뢰도 한 단계 낮춤(그 곡: 188.54초 0.929 대 65.16초 0.928).
- **음 단위 리드 대조(`lead_check`)**: 우리 렌더를 받아 적지 않고 악보 음을 그대로 쓴다. 원곡 22050 Hz, STFT 4096/128. 믹스는
  max(|mid| − k·|side|, 0)(k = `side_k`; `"auto"`는 0/0.3/0.5/0.8/1.0마다 악보 음 중 옥타브 창에서 이기는(q ≥ 0.85) 음의 비율을
  재고, 최고값에서 0.05 안에 드는 것 중 **가장 작은 k**(같으면 언제나 작은 쪽, 큰 k는 분명히 나아야 고름) — 시험 믹스에서 0.8은
  0.3–0.5보다 크게 나빴다), 스템은 모노. 주파수 31칸 중앙값으로 평탄화(log1p), 0.2반음 격자에서 배음 1–8 합(S1)과
  기본음을 뺀 2–10 합(S2). 원곡 리드의 옥타브 관계(−36에서 +24반음)와 조율(±0.5반음)은 악보 음이 가장 두드러지는 쌍으로 정하고, 음마다
  그 옥타브 창 [음 + 관계 − 6, + 5](음이름마다 후보 하나)에서 q[c] = (S1/S1 최대 + S2/S2 최대)/2를 잰다. 같은 창의 능선(무성 상태가
  있는 DP)이 그 음이름에 머문 비율도 본다. **시간 보정**: 시간 지도는 조금 틀릴 수 있으므로(시험 곡에서 준 첫 박이 실제보다 약 40ms 늦었다) 원곡에서 직접 고친다 —
  보정 d(−120에서 +120ms, 10ms 간격)마다 음의 판정 창을 d만큼 옮겨 기대 음이름의 대비(12음 후보의 중앙값 대비 S1·S2)를 재고, 음들의
  상위 80% 평균이 가장 큰 d(같으면 0에 가까운 쪽)가 전체 보정, 다시 구(0.4초 넘는 쉼 또는 3초마다 끊음, 4음 이상)마다 전체 보정
  ±40ms 안에서 같은 방법(전체 값 쪽으로 10ms당 0.008 끌림; 전체 보정은 0 쪽으로 0.002) — 조금 틀린 템포의 밀림도 구마다 따라간다. 결과 `analysis.time_offset
  {global_offset_ms, phrases[{first_note, last_note, offset_ms}], fit_at_global, fit_at_zero}`, 음마다 `time_offset_ms`(+ = 원곡이
  지도보다 늦음). 분석 창이 186ms라 이른 지도는 덜 고쳐진다(합성 시험: 60ms 이른 지도 → +10ms, 늦은 지도 → −80ms). 판정 창은 음의
  **가운데**(시작 15%·최소 30ms 뒤부터 끝 20%·최소 30ms 앞까지)라 남은 오차가 어느 쪽이든 옆 음으로 넘어가지 않는다. 판정은 그 창의 뒤쪽
  (첫 35%, 최대 120ms 뒤) 부분 우선: q ≥ 0.85(또는 능선 50% 이상이고
  q ≥ 0.78)면 일치, q < 0.78이고 다른 음이름이 0.1 넘게 높으면 틀림(들린 음 = 능선이 30% 넘게 머물고 q ≥ 0.85인 음이름, 아니면
  q가 가장 높은 것), 그 사이·소리 약함(능선 유성 프레임이 max(6, 25%)보다 적음)·능선만 다른 음(`ridge_other`)은 보류. 앞부분만 우리
  음이고 뒤가 다르면 `slide`, 다른 음에서 들어와 우리 음에 머물면 `scoop`(일치). pYIN(스템 기본)은 보류를 70% 이상으로 정하거나
  반대되는 판정을 보류로 내린다. 전체 믹스는 경고를 단다(아래 6절). **노래 전사와 교차 확인(`transcription`)**: `vocal_agreement`와 같은
  파일·믿음 규칙. 음마다 첫 1초(시간 보정 뒤)에 가장 많이 겹치는 전사 음 하나가 `transcription_pitch`이고, 그 음이 그 구간의
  min(30%, 60ms) 이상을 덮을 때만 판정에 쓴다(옆 음 끝이 살짝 걸친 것은 `transcription_covers: false`). 그 음이 악보 음이름이면
  '틀림'은 보류(`transcription_disagrees`). 그 음이 도구의 들린 음과 같은 다른 음이름이고 도구의 `heard_confidence` ≥ 0.6이며 이유가
  소리 약함뿐이 아닐 때만 '보류'가 틀림(`transcription_confirms`) — 약한 소리를 전사 하나로 틀림으로 올리지 않는다;
  바뀐 수는 `summary.transcription`. 주지 않으면 결과는 그대로다. 시간 보정이 ±120ms 끝에 닿으면 `time_offset.at_search_edge`와
  경고(align이나 first_downbeat_sec로 다시), `side_k`를 0.5보다 크게 직접 주면 경고.
- **반주 음의 근거(`lead_check`, `mode: "accompaniment"`)**: 화음에서는 여러 음이 함께 울리므로, 가장 센 음 하나를 고르는 대신 적힌 음마다 그 높이의 소리가 음의 시작에 있는지 잰다. 결과는
  근거일 뿐 판정이나 수정 지시가 아니다. 왼쪽과 오른쪽을 따로 재어 세기를 합치므로 좌우에서 지워지는 소리도 남는다. 평균에서 6 dB 이상 작아지는 음에는 `cancellation`이 붙고, 그 양은
  `mean_loss_db`다(기본 mode의 `stereo` 블록은 없다). 창은 시간 지도가 놓은 음의 시작부터 16분음표 길이까지(더 짧은 음은 그 끝까지)다.
  - `supported`(있음): 그 높이의 소리가 양옆 반음보다 6 dB 이상 솟고(`local_peak`), 녹음 전체의 가장 큰 값에서 50 dB 안이고, 그 순간의 가장 센 소리에서 20 dB 안이다. `inconclusive`(보류): 쟀지만
    조건을 채우지 못했다(`reasons`: `no_sound`·`quiet`·`under_stronger`·`no_separate_peak`). `not_measured`(재지 못함): 잴 수 없었다(`outside_recording`·`cut_by_edge`·`above_sample_rate`·`window_too_short`·`bad_samples`).
    보류와 재지 못함은 그 음이 연주되지 않았다는 근거가 아니다.
  - 낮은 음은 늘린 창으로 한 번 더 잴 때가 있다: 16분음표로는 이웃 반음과 가를 수 없는 음(120 BPM에서 D3 아래, 180 BPM에서 A3 아래)과, 양쪽 이웃보다 크지만 뚜렷이 갈리지 않아 보류가 된
    음(120 BPM에서 D3–G#3, 180 BPM에서 A3–D#4). 이때 `window`는 `lengthened`이고, 답은 음의 시작이 아니라 `window_sec` 구간 전체를 잰 결과다. 16분음표의 답은 `first_window`에 남는다.
  - `possible_sources`는 이 음이 2·3·4번째 배음일 수 있는 더 낮은 소리, `sources_not_checked`는 너무 낮아 가르지 못한 소리다. 무엇을 쟀고 어디에 답이 없는지는 `coverage`에 있다.
  - 이 mode에서 `source`는 파일이 무엇인지 적어 두기만 한다. `side_k`·`range_low`·`range_high`·`octave_shift`·`pyin`·`repet`·`sections`·`transcription`·`transcription_key`·
    `transcription_min_note_sec`를 기본값과 다르게 주거나 `detail: true`를 주면 `BAD_ARGUMENT`(`details.not_used_in_this_mode`)다.
- **함께 쓰는 법(노래 리드)**: 노래·리드 **스템 + 노래 전사**를 먼저 쓴다 — `vocal_agreement`로 구간별 일치를 보고, `lead_check`에
  `source: "stem"`과 `transcription`을 주어 음 단위로 확인한다. 박자도 스템에서만 잰다. 전체 믹스만 있으면 `lead_check` 결과는 **의심 목록**이다(confidence
  0.6 이하): 귀로 확인할 자리로 쓰고, 그 자리의 음은 `heard_note`보다 `heard_alternatives`까지 함께 읽는다(반주 화음 음이 들린 음으로
  잡히기 쉽다). `time_offset`이 크거나 끝에 닿았으면 시간 지도부터 고친다. **확신**: 들린 음은 두 탐색(S1·S2)과 능선이
  몇 개나 같은 음이름을 가리키는지로 `heard_confidence`(3개 0.9, 2개 0.6, 1개 0.35, 없음 0.2)와 `heard_alternatives`(다른 쪽이 가리킨
  음이름)를 단다. 믹스의 '틀림'은 의심 목록이라 confidence를 0.6(셋이 다 같지 않으면 0.45), heard_confidence를 0.6 이하로 묶고,
  스템에서도 셋이 다 같지 않으면 0.7 이하.
- **리드 받아 적기 `stem_melody_notes` `method: "ridge"`**: salience 방법의 음 줄을 그대로 쓰고, 음마다 STFT 배음 증거로 옥타브를
  다시 정한다. 후보(같은 음이름, 범위 안 옥타브)마다 뒤 3/4 구간의 평탄화 수준 − log 2(부분음 사이 ≈ 0)를 홀수 배음(1·3·5·7)과
  짝수 배음(2·4·6·8)에서 평균, 홀수/짝수 ≥ 0.6이고 수준 ≥ 최고의 0.5면 통과. 가장 낮은 통과 후보 L이 실제 소리이고, L의 비율이 0.9
  이상이면 L 하나(위 옥타브는 L의 짝수 배음일 뿐), 아니면 두 옥타브가 다 울린다고 보고 줄의 음역(길이 가중 70번째 백분위)에 가까운
  쪽(`both_octaves_sound`, octave_ambiguous). 한 음만 울리는데 음역보다 9반음 넘게 낮으면 스템에 샌 반주로 보고, 앞 음이 그대로
  울리면 앞 음을 늘리고, 아니면 그 자리에서 음역 ±8반음 안 배음이 온전한 가장 센 음으로 바꾸거나(`replaced_bleed_…`) 뺀다
  (`dropped_bleed[]`). 같은 음은 스템 온셋이 30ms 안에 있을 때만 다시 친다(`reattack`). `triplets`면 16분과 8분 셋잇단(32틱) 중
  가까운 격자.
- **노래 전사와 대조(`vocal_agreement`)**: mabi-ear는 전사 도구(GAME)를 돌리지 않고 그 출력 파일만 읽는다. 믿음 규칙 — 0.12초보다
  짧은 음과 조 밖이면서 반음에서 40센트 넘게 어긋난 음은 슬라이드라 뺀다. 악보→녹음: 리드 음의 첫 1초(짧으면 음 전체)에 겹치는
  전사 음 중 같은 음이름이 있으면 일치(겹치는 음이 없으면 '목소리 없음'으로 세지 않음). 녹음→악보: 전사 음의 시작을 같은 음이름
  리드 음이 덮으면(그 음 시작 24틱 전부터 끝까지) 일치. 전사는 한 줄이라 화음 구간에서는 다른 목소리를 들을 수 있다.
  편곡이 쓰지 않는 원곡 구간의 노래 음은 '악보에 없음'으로 세지 않고 `sung_not_in_arrangement`로 적는다. 편곡이 원곡의 같은 곳을 두 번
  쓰면 그곳의 노래 음을 쓰인 자리마다 따로 판정하므로 `sung_notes`가 노래 음 수보다 커질 수 있다.
  **`exclude_measures`**: 가사 없는 구간(허밍·보컬리즈처럼 악보 리드가 일부러 따라가지 않는 노래)이 있으면 그 마디를
  `[[첫, 끝]]`으로 빼야 녹음→악보 수치가 리드의 정확도를 뜻한다. 한 예(곡 하나의 측정값일 뿐): 6/8 곡에서 그런 구간 15마디를 뺐을 때 악보→녹음 472/482,
  녹음→악보 471/479(`key: "none"`), 믿음 규칙을 켜면(`key: "auto"`) 녹음→악보 471/476. 빼지 않으면 그 구간의 노래 음이 모두
  '악보에 없음'으로 세어진다.
- **음 목록과 시간 지도(lead_check·vocal_agreement)**: `notes_json` = 브리지 `score_notes` 응답을 저장한 파일(`part: "all"`의
  `parts`, 여러 트랙이면 응답의 목록, 또는 `{tick, len, pitch}` 목록). `sounding_pitch`가 있으면 그것(`pitch_mode: "written"`이면
  적은 음), `silent: true`(세기 0 음 포함)는 빼고 `inputs.notes.skipped.silent`로 센다. 브리지가 `role`로 표시한 머리 마디의 시그니처(`opening_cue`)와 조율음(`tuning_mark`)도 비교에서 뺀다. 그래서 표시가 있는 파일에는
  `from_measure: 2`를 주지 않아도 된다. 시그니처는 악보 첫 마디에서 시작하고 네 음이 표시 없는 첫 음보다 앞에 있을 때만 통째로 뺀다. 곡 안에 들어 있는 표시된 음은 곡의 음으로 보고 비교하며
  답에 그 자리를 알린다. 뺀 수와 자리는 `marked{left_out, kept, text}`에 있다. 표시는 모양을 보고 붙인 것이라, 마무리하지 않은 악보에서 한 파트만 저장한 파일의 첫 마디가 그 모양이면 곡의 네 음도
  빠진다. `keep_marked: true`면 소리 나는 음을 모두 견준다. 시간 지도는 격자(`bpm`·`first_downbeat_sec`·`measure_offset`·`time_signature`, 스템 도구와 같음)
  또는 `render_meta`(마디마다 틱) + `align_json`(마디·박의 원곡 시각, 박 사이는 직선이고 렌더의 템포가 마디나 박 안에서 바뀌면 그 자리에서 꺾는다). 음 목록·align JSON은 출력 폴더에 있어도 된다.
- **정렬 신뢰도**: `mean_path_cost`(경로 위 크로마 코사인 거리 평균, 0=같음) < 0.15이고 무작위 짝(baseline)의
  절반 미만이면 "높음", < 0.3이고 0.75배 미만이면 "보통", 아니면 "낮음".
- **보정 근거**: 사람이 만든 편곡 여러 개의 렌더에서, 예전 기준(12dB 고정, 두 파트 이상)은 쉬지 않는 파트·마디의 3분의 1
  남짓을 "묻힘"으로 알렸다. 파트 수에 맞춘 기준과 드럼·타악기 제외(지금 기본값)로 그런 거짓 경고가 크게 줄었다.

## 4. 분석 기본값

- 오디오 읽기: `soundfile`(libsndfile 1.2.2). WAV·FLAC·**MP3·OGG 읽힘**(확인함), **m4a는 미지원**(`AUDIO_READ_FAILED`).
  MP3와 OGG는 고른 마디만 읽어도 파일을 처음부터 이어서 푼 것과 같은 소리를 쓴다. 처음부터 이어서 푸는 동안 지나간 온전한 구간마다 확인값을 남기고, 다음에 건너뛰어 읽을 때는 확인값과 맞는 구간만 쓴다.
  아직 풀지 않은 뒤쪽을 물으면 밀려난 값이 없어도 처음부터 다시 풀 수 있다. 확인값이 밀려났거나 맞지 않을 때도 그렇다. 그래서 이런 파일은 WAV보다 조금 더 걸릴 수 있다.
  분석용으로 **채널 평균 모노 → 22050Hz 리샘플**(soxr_hq). `audio_info`만 원래 샘플레이트·채널.
- 크로마: `librosa.feature.chroma_cqt`, hop 512(약 23ms), 프레임마다 L2 정규화. 파일 최대 RMS보다 50dB 넘게
  작은(또는 -100dBFS 미만) 프레임은 12음이 같은 '평평한' 벡터로 둔다. 신호가 34초를 넘으면 30초 블록(앞뒤 2초
  겹침)으로 나눠 계산해 이어 붙인다(한 번에 계산한 것과 프레임 코사인 0.99 이상).
- **마디·박 경계 옮기기(`mapping`)**: 정렬로 얻은 직선(원곡 = `offset_sec` + `tempo_ratio` × 렌더)과 DTW 경로 중
  하나로 렌더 경계를 원곡 시각으로 옮긴다. 템포가 고정된 곡에서 경로를 쓰면 화음이 길게 이어지는 곳에서 경로가
  마디 경계를 끌어당긴다.
  - `"auto"`(기본): 경로를 구한 뒤 마디·박 경계마다 |경로 − 직선|(원곡 초)를 잰다. 경로 양 끝 1초 안 경계는
    CQT 가장자리 효과 때문에 뺀다(남는 경계가 3개 미만이면 모두 씀). **중앙값** = |편차| 중앙값,
    **최대** = 편차를 1마디 폭(박 수 + 1개 경계) 이동 중앙값으로 다듬은 뒤의 |최대|(한두 박짜리 경로 튐은 누르고
    여러 박 이어지는 편차는 남긴다; 다듬기 전 값은 `max_raw`). 박 길이 `beat_sec` = 렌더 메타 마디 표의 박 간격
    중앙값(렌더 템포) × `tempo_ratio`. 중앙값 ≤ `auto_median_beats`(0.5)박 **이고** 최대 ≤ `auto_max_beats`(1.0)박이면
    직선(`linear`). 중앙값이 넘으면 경로(`path`). 최대만 넘으면 두 가지를 본다 —
    ① 기준(1박)을 넘는 경계 묶음 중 2마디(`AUTO_SUSTAIN_MEASURES` × 마디당 박 수 경계) 넘게 이어지는 것이 있는가,
    ② 경계 편차(1마디 이동 중앙값 뒤)의 **90번째 백분위**가 `AUTO_P90_BEATS`(0.4박)를 넘는가(편차가 곡 곳곳에 퍼짐).
    둘 중 하나면 경로, 아니면(짧은 튐 몇 개뿐) 직선을 지킨다. 이유는 `mapping_reason`(요약에도)과
    `mapping_decision.over_max{boundaries, fraction, runs[{from_render_sec, to_render_sec, boundaries, spike, touches_edge("start"|"end"|null)}], spike_boundaries, sustain_boundaries, p90_beats, p90_threshold_beats, constant_render_tempo}`.
    합성 시험: 16마디 중 무음 마디 하나에서 경로가 2박 튀어도 직선, 120→90 점점 느려짐·104→136 템포 바뀜은 경로.
    몇 개의 렌더로 정한 기준이라 경계 근처(90번째 백분위 0.3–0.5박)면 `mapping`을 직접 주는 것이 안전하다.
    경로를 골랐어도 정렬 신뢰도가 낮음이면 직선을 쓴다: `mapping_used`는 `linear`, 까닭은 `mapping_decision.path_refused
    {confidence, repaired_beats, repaired_share, path_reason}`이고, 경고가 직선과 경로의 가장 큰 차이를 초 단위로 알린다. 원곡의 템포가 정말 바뀌는
    곡이면 `mapping: "path"`로 다시 정렬한다.
    요약문 예: "직선 정렬 선택(경로 편차 중앙 0.12박, 최대 0.40박; 기준 0.5/1박)"(최대만 넘어 직선이면 뒤에 이유).
  - `"path"`·`"linear"`: 지정한 대로(편차는 똑같이 재서 기록만 한다).
- **몰린 박 고치기(`beat_repairs`)**: 경로가 박 여러 개를 한곳에 몰아 놓으면, 곧 박의 원곡 길이가 직선으로 잰 길이의 0.33배에 못 미치면
  (0초이거나 거꾸로 가는 경우 포함) 그 박들을 앞뒤의 제대로 벌어진 박 사이에 고르게 나눈다. 고친 박은 `beats[{measure, beat(또는 "end"), was_sec, orig_sec}]`에
  적고 경고가 고친 마디를 알린다. 고친 박이 전체의 10%를 넘으면 신뢰도를 한 단계 낮춘다. 마디 표의 시각은 언제나 앞으로 가고, 구간(`segments`)이
  바뀌는 곳에서만 뛴다.
- **구간별 정렬(`segments`)**: 구간을 잘라낸 편곡(원곡 몇십 마디를 건너뛴 악보 등)은 직선 하나로 맞지 않는다.
  `segments: [{"render_from_sec": a, "render_to_sec": b}, …]`(시각 순서, 겹치지 않음, 각 2초 이상, 32개까지, 비율 범위 제한일 때만)를
  주면 구간마다 그 렌더 구간만으로 원곡 전체(`search_sec` 구간)에서 전역 탐색 + 다듬기를 따로 해 `segments[]`
  = `{render_from_sec, render_to_sec, offset_sec, tempo_ratio, ratio_fixed, ratio_source, ratio_at_bound, orig_from_sec, orig_to_sec, warp_score, second_peak_score, ambiguous, placed_by, confidence, confidence_notes}`를
  돌려준다. 원곡에서 10초보다 짧은 구간은 혼자 비율을 찾지 않고 시작 위치만 찾는다(`ratio_fixed: true`): 전역 비율이 범위 끝에 걸리지 않고
  짧은 구간들이 함께 고른 비율과 점수 차가 0.005 안이면 전역 비율(`ratio_source: "global"`), 아니면 함께 고른 비율(`"shared"`)을 쓴다. 긴 구간은
  스스로 찾은 비율(`"own"`)이다. 그다음 구간끼리 견준다. 앞뒤 구간 사이에 꼭 그 길이만큼의 원곡이 비어 있는데 다른 데 놓인 구간은, 빈자리의
  점수가 0.05 차이 안으로 비슷하면 그리로 옮기고(`placed_by: "neighbours"`, 원래 자리 `own_orig_from_sec`), 그보다 나쁘면 그대로 둔 채 신뢰도를 낮추고 빈자리를
  `neighbour_orig_from_sec`에 적는다. 구간 안
  마디·박·경로는 그 구간의 직선으로, 구간 밖은 전역 결과(직선 또는 경로)로 옮기고 `mapping_used: "segments"`. 구간은 [시작, 끝)
  반열림이고 경계에 걸린 마디 끝은 앞 구간으로 옮긴다. 경계가 마디·박 선에서 0.051초 안이면 그 선으로 맞추고, 마디 안에서 자르면
  경고가 그 마디를 알린다. 옮긴 원곡 시각이 앞으로 뛴 곳(어느 렌더 시각에도 대응하지 않는 원곡)은
  `orig_gaps: [[원곡 시작, 끝], …]`이고(다른 구간이 쓰는 원곡은 빼고 마디선에서 마디선까지), `onset_compare`는 그 안의 원곡 온셋을 뺀다.
  구간이 원곡의 순서를 바꾸거나 같은 곳을 두 번 써도 비교 도구들은 구간마다 자기 자리를 듣는다. 자른 자리가 마디 안에 있으면
  `chroma_compare`·`richness_compare`·`loudness_compare`는 그 마디를 편곡이 실제로 쓰는 원곡 조각들로 듣고, 조각은 그 마디(와 잘린 박)의
  `orig_parts [[시작, 끝], …]`에 적는다(`loudness_compare`는 `original_sec`). `lead_check`·`vocal_agreement`는 조각마다 그 조각의 시각을 쓰고,
  자른 자리를 넘어 이어지는 음은 그 자리까지로 판정한다. 구간 신뢰도는 `warp_score`(0.85 이상 높음, 0.7 이상 보통, 그 아래 낮음)에서
  시작해 `confidence_notes`의 까닭마다 한 단계씩 내린다: 짧아서 비율을 확인하지 못함, 비율이 범위 끝에 걸림(`ratio_at_bound`), 다른 비율이 0.02 넘게
  더 맞음, 다른 위치 점수가 97% 이상, 이웃 구간과 이어지지 않거나 원곡 순서가 나머지와 어긋남. 대목을 일부러 옮긴 편곡도 마지막 까닭이 붙으므로
  그때는 들어 보고 정한다. 이런 까닭이 있으면 경고가 그 구간을 알리고, 전체 신뢰도는 가장 낮은 구간의 신뢰도를 넘지 않는다.
- **시그니처 마디(`lead_in`)**: 렌더 메타의 `lead_in_measures`가 시그니처라고 적은 앞머리 마디는 어느 `mapping`에서나 원곡에 놓지 않고, 답에서 그 마디와 비교를 시작할 마디 번호를 알려 준다. **`chroma_compare`·`onset_compare`·`richness_compare`·`loudness_compare`는
  이 마디를 스스로 빼지 않는다.** `lead_check`와 `vocal_agreement`는 표시된 음을 뺀다(3절 "음 목록과 시간 지도"). 범위를 주지 않으면 시그니처까지 견주어 평균이 낮아지므로, 답이 말한 번호를 `from_measure`로 준다. `lead_in{measures, set_aside, source, text}`에서 `source`는
  `meta`(메타의 표시) 또는 `render`(소리로 판단)다. 렌더 전체가 시그니처이거나 `segments`로 준 구간에 든 마디는 곡의 마디로 놓는다. 목록이 비어 있으면 시그니처가 없다는 뜻이고 소리로 다시
  판단하지 않는다. `keep_lead_in: true`는 시그니처 판정만 끄고 그 마디를 곡의 마디로 놓는다.
  - 녹음에는 시그니처가 없어서, 시그니처까지 넣고 정렬하면 곡의 시작이 밀릴 수 있다. 그래서 `auto`와 `path`는 시그니처를 넣고 한 번, 빼고 한 번 정렬한 뒤, 곡의 첫 마디들(최대 8마디)이 녹음에서 들리는 자리에 더 가까운 쪽을 쓴다.
    틀릴 수 있는 경우는 6절에 있다.
  - 메타에 목록이 없는 렌더는 소리로 판단한다(`mapping: "linear"`는 판단하지 않음): `score_finalize`가 쓰는 리듬과 뒤의 쉼이 들리고, 원곡의 해당 위치와 맞는 정도가 뒤따르는 마디들보다 떨어지거나 원곡에 견줄 소리가
    없을 때 뺀다. 한계는 6절에 있다.
  - 경로는 음악이 있는 마디만 따라간다. 앞뒤의 쉬는 마디는 `not_placed{before, after, music_render_sec, text}`에 적고, 마디 표의 원곡 시각은 이웃 마디에서 이어 추정한 값이다(`linear`는 직선 그대로라 놓지 않는
    것은 시그니처뿐). 음악 뒤에 작게라도 울리는 마디는 정렬을 연장해 놓고 `extrapolated{measures, render_sec, text}`에 적는다. 원곡에 같은 대목이 있는지 들어 본다.
- **건너뜀 찾기(`segment_candidates`)**: `segments`를 주지 않아도(비율 범위 제한, 마디 8개 이상) 4마디 창을 2마디씩 옮기며
  전역 비율 그대로 원곡에서 가장 잘 맞는 위치를 찾는다(`local_offsets[]` = 창마다 `{measures, render_from_sec, render_to_sec, shift_sec, score_on_line, score_best, jump}`).
  최적 위치가 전역 직선에서 원곡 2초 넘게 떨어지고 그 점수가 직선 위 점수보다 0.05 넘게 높으면 후보로 보고(직선 위치와
  찾은 위치가 둘 다 원곡 구간 — `search_sec` 안, 오디오 안 — 에 통째로 들 때만, 창마다 `inside_window`), 이웃 후보 창을
  묶어 `segment_candidates[]` = `{measures, render_from_sec, render_to_sec, shift_sec, orig_from_sec, score_on_line, score_best, windows}`와
  경고("렌더 1–4마디(0.0–8.0초)는 전역 직선보다 원곡 −7.6초 떨어진 곳(원곡 1.0초\~)과 더 잘 맞는다(점수 0.85 → 1.00) …")를 낸다.
  후보의 `render_from_sec`·`render_to_sec`를 그대로 `segments`에 넣어 다시 정렬하면 된다(합성 시험: 렌더 12마디, 원곡에서 5마디 앞에
  4마디가 더 있음 → 후보 1–4마디, segments로 1–4마디 크로마 0.86 → 1.00). 띠 DTW 경로는 전역 직선 ±1초 안만 보므로 경로 자체에는
  큰 뜀이 나타나지 않는다 — 그래서 경로 대신 창마다 따로 찾는다. 창 길이·간격은 고정(4·2마디)이고 비율은 전역 값이라, 템포가 크게
  다른 구간이나 4마디보다 짧은 건너뜀은 못 볼 수 있다.
- 정렬(직선 구하기)은 두 방식이 있다. 경로는 직선 편차를 1초 이동 중앙값으로 다듬어 쓴다.
  - **비율 범위 제한(기본, `tempo_ratio_range: [0.9, 1.1]`)**: 렌더 템포는 메타로 정확히 아므로 비율을 좁게 묶는다.
    1. **전역 탐색**: 비율 격자(최소–최대, 0.005 간격, 기본 41개)마다 마디 표 범위의 렌더 크로마를 비율만큼 늘려
       원곡 프레임 간격으로 다시 뽑고(선형 보간 + L2 정규화), 12음 각각 FFT 상호상관으로 **모든 오프셋**의 코사인
       합을 구한다. 점수 = 코사인 합 ÷ 렌더 프레임 수(원곡 밖은 0). 최고점의 (오프셋, 비율)을 고른다(묶지 않음,
       원곡 프레임 1개 = 약 23ms 해상도).
    2. **다듬기**: 직선 변형 유사도(warp_score)를 범위 안에서 2단 격자로 최대화. 오프셋은 마디 표 가운데
       시각 기준으로 찾아 긴 렌더에서 오프셋과 비율이 얽히지 않게 한다. 이 직선이 `offset_sec`·`tempo_ratio`.
    3. **띠 DTW**: 그 직선에서 원곡 쪽 ±1초 띠 안에서만 경로를 찾는다(`librosa.sequence.dtw(C=코사인 거리,
       subseq=True)`, 띠 밖 칸은 비용 1000). 묶기 규칙은 아래와 같다. `path_fit`은 이 경로의 직선 적합(참고값).
    - JSON의 `global_search`에 전역 탐색 결과(비율별 최고 점수 `score_by_ratio`, 2초 넘게 떨어진 다음 봉우리
      `second_peak_score`)를 남긴다. `fit_method` = `global_search+warp_refine`.
  - **자유 DTW(고정 인자 없이 `tempo_ratio_range: null`, 예전 방식)**: `librosa.sequence.dtw(metric='cosine', subseq=True)`
    (렌더가 원곡 구간보다 길면 subseq 끔). k>1이면 찾은 원곡 구간 앞뒤 3초만 다시 더 작은 k로 DTW. 오프셋·템포
    비율은 마디 표 범위 경로의 직선 적합 뒤 warp_score가 커지는 쪽으로 (a, b)를 2단 격자 탐색.
    드럼 없는 성긴 렌더에서는 경로가 접혀 비율을 크게 틀릴 수 있다(아래 6절).
  - **묶기 규칙**(DTW 행렬 크기 제한): 두 쪽 중 긴 쪽 프레임 수가 3000을 넘으면 `k = ceil(max/3000)`개씩 시간 방향
    평균(두 쪽 같은 k).
- **정렬 경고**(`confidence.warnings`, 요약문 "경고:" 줄, 보고서 정렬 절): 비율이 범위 끝(0.0025 안)에 걸리면
  "끝에 걸렸다(아래 끝 0.9, ratio_at_bound)"(실제 비율이 범위 밖일 수 있음 — 범위를 넓히거나 null로 다시) +
  **`ratio_at_bound: true`** + **신뢰도 한 단계 낮춤**. 2초 넘게 떨어진 다른 위치의 전역 점수가 최고점의 97%
  이상이면 "반복 구간일 수 있음"(search_sec으로 좁혀 확인). `search_sec`을 줬고 마디 표의 원곡 범위가
  그 구간을 0.5초 넘게 벗어나면 "렌더 마디 범위가 원곡 1.5–16.7초(15.3초)로 옮겨져 search_sec 구간 0.0–6.0초(6.0초)를
  10.7초 벗어난다 …"(구간 밖 마디의 원곡 시각은 직선으로 늘린 값). `global_search.measures_outside_window_sec`에 벗어난 초(곡 전체 정렬에서도 기록만 함).
- **짧은 search_sec의 점수**: 전역 탐색 점수는 "코사인 합 ÷ 렌더 프레임 수"였다. 원곡 구간이 렌더보다
  짧으면 비율 b를 줄일수록 렌더가 줄어 구간 안에 더 많이 들어가 점수가 커지므로, 비율이 **조용히 범위 아래 끝(0.9)**
  으로 갔다(합성 시험: 정답 0.952에서 구간 [0,10] → 0.94, [0,6] → 0.900, [3,12] → 0.902). 원곡 프레임 수로 나누면
  반대로 렌더를 늘려 원곡의 다른 소리(앞 무음)까지 덮는 쪽(1.1)으로 쏠렸다. 지금은 렌더(× b)가 원곡 구간보다 길 때만
  **겹친 프레임의 평균 코사인**을 쓰고, 겹침이 원곡 구간의 50%보다 작은 위치는 뺀다(다듬기의 warp_score도 같은 규칙).
  구간이 렌더보다 길면 예전과 같다. `global_search.window_shorter_than_render`, `score_normalization`에 적힌다.
- 온셋: `librosa.onset.onset_detect(backtrack=False)`, hop 512로 찾고 시각은 2.9ms 간격으로 다시 읽는다(`params.time_step_ms`).
  원곡 온셋을 정렬 경로로 렌더 시각으로 옮겨 곡 전체에서 1:1로 짝짓고(허용 오차 안에서 짝이 가장 많게, 같으면 시간 차의 합이 작게),
  그다음 짝을 렌더 온셋이 든 마디에 넣어 센다. 그래서 정렬이 허용 오차보다 작게 밀려도 마디 첫 박을 잃지 않는다. F 값은 짝짓는 방법에 달려 있어,
  다른 버전으로 잰 값과 견주지 말고 두 렌더를 같은 버전으로 다시 잰다.
- RMS·스펙트럼 중심: 모노 RMS(dBFS, 진폭 1 사인파 = -3dBFS), `librosa.feature.spectral_centroid`(RMS 가중 평균).
- **K-가중 소리 크기(`k_db`)**: ITU-R BS.1770의 K-가중 필터(1단 고역 쉘프 약 1.7kHz 위 +4dB, 2단 RLB 고역통과
  약 38Hz) 2단 biquad. 아날로그 원형(libebur128과 같은 f0·Q·이득 값)을 미리 휜 주파수로 `scipy.signal.bilinear`해
  분석 샘플레이트(22050Hz)에서 계수를 계산하고 `sosfilt`(앞으로만)로 건다. 48kHz에서 BS.1770 표의 계수와 1e-9 안으로
  같다. `k_db` = −0.691 + 10·log10(마디 평균 제곱), 모노, 게이팅 없음(마디 단위). 1kHz 사인파에서 RMS dBFS와 거의
  같고(+0.04dB), 같은 RMS의 100Hz 사인파는 약 1.8dB, 50Hz는 약 4.6dB 작게 잰다. 쉬는 파트 판정(`silence_db`)과
  저음 뭉침은 그대로 RMS다.
  드럼·베이스 트랙에서 RMS와 K-가중 값의 차는 2dB 안팎이라 "킥이 가장 작게 들린다"는 귀의 판단을 다 설명하지는 못한다(아래 6절).
- **풍성함(`richness_compare`)**: 마디마다 (a) 음 시작 수 = `onset_compare`와 같은 검출(`onset.detect`)로 렌더는
  렌더 마디 [시작, 끝), 원곡은 정렬표의 원곡 마디 [시작, 끝) 안 온셋 수, `onset_ratio` = 렌더/원곡.
  (b) 대역 세기 = 마디 구간 `scipy.signal.welch`(nperseg 2048) 파워를 저(< `low_hz` 250Hz)·중·고(≥ `high_hz`
  2000Hz)로 나눈 평균 제곱 dB, `band_db_diff` = 렌더 − 원곡. 원곡은 마스터링으로 전체가 크므로 구간 전체 세기 차
  (`level_offset_db` = 마디별 전대역 차의 중앙값)를 뺀 `band_db_rel`(대역 모양 차)도 적는다. (c) 가장 빈 마디 =
  `onset_ratio` 오름차순(같으면 `band_db_rel` 평균 오름차순). 마디의 90% 이상이 렌더나 원곡에서 무음이면(녹음 밖도 무음, `chroma_compare`와 같은
  기준) 세기 비교에서 뺀다: 그 마디의 `silent`는 `render`·`original`·`both`, `band_db_diff`·`band_db_rel`·`full_db_diff`는 null이고,
  `summary.silent_measures`와 응답에서 그 마디들을 알린다. 음 시작 수는 그대로 센다.
- **믹스 안 크기(`loudness_compare`)**: 편곡 트랙과 같은 악기의 원곡 스템을 짝으로 놓고, 파트가 자기 쪽 믹스 안에서 차지하는
  크기를 두 쪽에서 비교한다. 크기는 ITU-R BS.1770 방식으로 잰다. `balance`와 같은 K-가중을 걸고, 채널 세기를 더하고, 구간
  시작부터 겹치지 않는 400ms 블록으로 나눠 −70 LUFS 아래 블록은 뺀다. 상대 게이트는 쓰지 않는다. `level_lu` = 파트 LUFS
  − 그쪽 믹스 LUFS이므로 렌더 음량과 원곡 마스터링의 차이는 지워진다. 믹스는 그쪽에 준 서로 다른 파일 모두의 합이고, 믹스 파일을 주면 그
  파일이다. 편곡 쪽 시간은 렌더 메타의 마디 표, 원곡 쪽은 정렬표의 마디별 원곡 시각이다. 구간별 정렬처럼 정렬표가 원곡의 한 부분을 건너뛰거나
  순서를 바꾸면 그 자리에서 구간을 끊어 재므로, 건너뛴 원곡은 재지 않는다. 믹스 파일이 잴 범위의 끝보다 400ms 넘게 일찍 끝나면 받지
  않는다. 두 쪽은 각자의 샘플레이트와 채널로 재고, 한쪽 안에서 샘플레이트가 다른 파일은 그쪽의 가장 높은 값으로 바꾸고 모노 파일은 양쪽 채널에
  놓는다. 곡 전체는 늘 재고, 구간을 주지 않으면 8마디 창으로도 잰다. 같은 쪽으로 기준을 넘은 이웃 창은 합쳐서 한 구간으로 다시 재고, 다시
  잰 결과가 창들과 다르면 합치지 않고 창마다 따로 알린다. 차이가 6 LU를 넘으면 "listen and decide"(들어 보고 판단) 표시가
  붙는다. 고치라는 뜻이 아니다. 스템은 모델이 나눈 것이라 악기 소리가 서로 조금씩 섞여 있고, 판단은 귀로 한다. 한쪽 파트에 게이트를 넘는
  블록이 없거나 믹스보다 30 LU 이상 작으면 숫자 대신 한쪽 무음으로 알린다. 한쪽이 −30 LU 이하이고 다른 쪽도 −24 LU 이하면 `both_silent`로
  적고 견주지 않는다. 이때는 `level_lu`와 구간의 모든 블록으로 잰 `heard_lu` 가운데 작은 값을 쓴다. `flagged`가 비어 있어도 전체 `places` 자리 가운데 실제로
  비교한 것은 `compared_places`뿐이다. 게임이 30–120Hz를 약하게 들려주는 정도를 반영하는 보정은 잰
  근거가 아직 없어 넣지 않았다.
- 메타 `beats`는 렌더 절대 초로 읽는다. 마디 시작이 0보다 큰데 첫 박이 0이면 마디 기준 상대값으로 보고 더한다.

## 5. 성능

- 서버 시작 → `initialize` 응답: 약 0.75초(무거운 import는 첫 도구 호출 때). 아래 숫자는 16코어 PC에서 잰 값.
- 첫 `align`(약 20초 렌더 대 약 3분 원곡): numba 캐시가 있으면 약 3.7초, 캐시가 비었으면(처음 설치 직후) 약 14초.
- 곡 전체 대 곡 전체(약 3분 대 약 3분): 약 5초, 최대 작업 집합 약 360MB, 최대 커밋 약 340MB(자유 DTW 때 측정.
  범위 제한 방식은 첫 호출 약 5초, 크로마 캐시 뒤 약 1.9초, 메모리는 다시 재지 않음).
- 범위 제한 정렬(약 20초 렌더 대 약 3분 원곡): 첫 호출 약 3.2초(대부분 원곡 크로마), 같은 서버의 다음 렌더 약 0.25초.
- **기억하는 값**: 서버는 켜져 있는 동안 파일에서 계산한 값을 메모리에 둔다(디스크에는 쓰지 않음). 작은 값에 32 MiB, 큰 값에 224 MiB, 합해서 256 MiB까지다. 각 공간이 차면 그 안에서 오래 쓰지 않은 것부터 버리고, 필요할 때 다시 계산한다.
  256 MiB는 기억하는 값만 센 양이다. 분석하는 동안 쓰는 메모리와, 다 쓴 뒤 프로세스가 아직 쥐고 있는 메모리는 여기에 더해진다.
- **첫 호출과 다음 호출**: 어디가 무음이고 어디서 좌우가 상쇄되는지 판단하려면 녹음 전체를 읽어야 한다. 이 판단은 서버를 켠 뒤 그 파일에 대한 첫 호출에서 하고, 파일이 바뀌지 않고 값이 남아 있는 동안 다시 쓴다.
  그래서 되풀이하는 분석은 파일 전체를 읽는 일을 일부 건너뛴다. 듣는 음역이 다른 도구를 부르거나 음역 인자를 바꾸면 그 음역으로 한 번 더 읽고, 파일 전체를 내보내는 `phone_version`은 부를 때마다 전부 읽는다.
- 좌우가 다른 약 260초 스테레오 파일(44.1 kHz)로 잰 `chroma_compare`: 첫 호출은 WAV 3.73초, MP3 3.96초, OGG 4.07초이고, 같은 파일의 다른 마디는 0.07초, 0.16초, 0.13초다.
  첫 호출은 이 판단이 없던 0.8.0보다 차례로 0.47초, 0.70초, 0.81초 길다. `phone_version`의 첫 호출은 0.64초, 1.02초, 1.22초 길다.

## 6. 알려진 한계

- **auto 판정의 한계**: 원곡 템포가 구간 가운데에서 갑자기 바뀌어도 직선이 그 사이를 가르면 편차가 기준 안에 들 수
  있다. 합성 시험(렌더 120BPM 8마디, 원곡 앞 4마디 120·뒤 4마디 100BPM)에서 중앙 0.35박·최대 0.63박 → 직선을 골라
  마디 시작이 최대 0.45초 틀렸다(경로는 0.04초 안). 원곡이 점점 느려지는 경우(120→90)와 104→136으로 빨라지는
  경우는 경로를 골랐다. 120→108BPM(중앙 0.21박)도 직선이며 최대 0.25초 틀린다. 템포가 바뀌는 곡이면
  `mapping: "path"`로 지정하거나 `auto_median_beats`를 낮춘다(0.3이면 120→100 예는 경로).
- **긴 렌더는 한 곳의 편차로 렌더 전체가 경로로 바뀔 수 있다**: 판정은 렌더 하나에 하나다. 2마디 미만의 짧은 튐만 있고
  편차의 90번째 백분위가 0.4박 이하면 직선을 지키지만(위 auto 규칙), 길게 이어지는 편차는 렌더 전체를 경로로 돌린다.
  템포가 고정된 곡임을 알면 긴 렌더는 `mapping: "linear"`를 직접 주거나, 구간별로 나눠 align 한다. 어디서 벗어났는지는
  `path_deviation_sec.max_deviation_at_sec`(원곡 초)·`max_at_render_sec`(렌더 초)로 본다.
- **음 시작 수는 원곡 쪽이 적게 잡히기 쉽다**: 마스터링된 원곡은 소리가 빽빽해 온셋 강도 곡선의 봉우리가 덜
  뚜렷하다. 깨끗한 렌더가 원곡보다 많게(비율 1 초과) 나오는 일이 흔하다. 비율의 절대값보다 마디 사이 순위와 버전 사이
  차이를 본다. 고역(≥2000Hz) 차는 원곡의 심벌·보컬 치찰음 영향이 크다.
- **K-가중은 주파수 모양만 반영한다**: 짧게 끊기는 타격음(킥·스틱)은 마디 평균 세기가 같아도 더 작게 들리고,
  마비노기 드럼 소리 자체의 크기 차이도 있다. 이런 시간 쪽 효과는 `k_db`에 들어 있지 않다.
- **자유 DTW는 드럼 없는 성긴 렌더에서 경로가 접힐 수 있다**: 그래서 정렬의 기본은 템포 비율 범위를 제한한 방식이다.
- **트랙 하나만 넣은 렌더는 범위 제한으로도 다른 위치에 붙을 수 있다**: 곡 안 반복 구간과 성긴 음 때문이고, 경고나 낮은
  신뢰도 없이 틀리는 경우도 있다. `search_sec`으로 좁히면 나아지지만 늘 맞지는 않는다. 트랙별 파일은 전체 믹스로 정렬한
  align_json을 쓰는 것이 안전하다.
- 일정한 화음이 길게 이어지면 DTW 경로가 블록 안에서 계단처럼 흔들려 마디 경계가 수십 ms 틀어질 수 있다
  (합성 시험에서 마디 1 시작 32ms). 화음이 바뀌는 곳은 정확하다. 오프셋·템포 비율은 직선 다듬기로 보정한다.
- 오디오 가장자리(렌더 시작·끝)는 CQT·온셋 창 때문에 첫 마디 온셋 F가 낮게 나오기 쉽다(0초에 시작하는 첫 음은 찾는다).
- 온셋 시각은 2.9ms 간격이라 허용 50ms는 거의 정렬 오차의 몫이다. 정렬 신뢰도가 "보통" 이하이면 온셋 F를
  리듬 판단에 쓰지 않는다.
- 묻힘 기준은 파트 수 N에 맞춰 낮추고 드럼·타악기는 기본으로 판정에서 뺀다. 그래서 드럼이 정말 안 들리는
  경우는 경고가 나오지 않는다 — 필요하면 `buried_include_unpitched: true`로 본다.
- 반주가 섞인 원곡 녹음과 악기 하나의 렌더를 비교하면 크로마 유사도는 원래 낮다(보컬·드럼·효과음). 절대값보다
  마디 사이 순위를 본다.
- mp3는 인코더 지연(수십 ms)이 있을 수 있다. 오프셋에 그대로 반영된다. MP3로 잰 값 몇 가지는 0.8.0과 조금 다르다. 0.8.0은 손실 압축 파일을 중간부터 읽을 때 그 부분의 첫머리를 잘못 읽었다.
- **바뀐 파일**: 파일이 바뀌면 새로 읽는다. 경로, 크기, 수정 시각, 파일 번호, 마지막 변경 시각이 모두 그대로면 바뀐 줄 알아채지 못하고, 기억한 값이 밀려나거나 서버를 다시 켤 때까지 예전 내용으로 답한다.
  NTFS에서는 메모리 매핑으로 고쳐 쓴 파일이나, 같은 크기로 아주 짧은 사이에 거듭 덮어쓴 파일이 그럴 수 있다. FAT32와 exFAT에는 변경 시각이 없어, 크기와 수정 시각을 그대로 두고 덮어쓴 파일도 그렇다. 새 이름으로 저장하면 새로 읽는다.
- `OPENBLAS_NUM_THREADS=1`: numpy의 OpenBLAS가 코어 수만큼 버퍼를 잡아 16코어에서 커밋이 약 500MB 늘어나는 것을
  막는다. 이 분석은 BLAS를 거의 쓰지 않아 속도 차이는 없었다.
- **시그니처 마디의 한계(`align`)**: 메타의 표시는 음의 모양으로 정한다. 첫 마디의 음높이와 길이가 시그니처와 똑같으면 손으로 쓴 음악이나 나중에 더한 트랙도 시그니처로 적히고, `keep_lead_in: true`로
  다시 정렬하면 돌아온다. `lead_in_measures`가 없는 렌더(0.8.0까지의 브리지, 다른 프로그램)는 소리로 판단하는데, 바이올린 하나처럼 천천히 커지는 소리만 있으면 시그니처를 알아듣지 못해 1마디가
  곡에 남는다. 원곡의 그 자리와 우연히 맞는 시그니처도 남고, 하프나 실로폰이 같은 리듬으로 시작하는 곡의 첫 마디는 거꾸로 빠질 수 있다. 지금 브리지로 다시 렌더하면 메타가 알려 준다.
- **곡이 시작하는 자리(`align`)**: 시그니처를 넣은 정렬과 뺀 정렬 가운데 하나를 고르는 기준(4절 "시그니처 마디")은 어림 규칙이라 틀릴 때가 있다. 이 항목과 아래 네 항목의 시각과 쌍의 수는 실제 녹음이 아니라 시작 지점을 아는 합성 렌더로 잰 값이다.
  - **틀릴 수 있는 경우**: 시험한 332쌍 가운데 곡의 시작이 0.8.0보다 40ms 넘게 늦어진 것은 `auto` 8쌍, `path` 34쌍이며, 대부분은 실제 시작에 더 가까워졌다. 332쌍 전체에서 0.8.0보다 실제에서 더 멀어진 것은 `path` 12쌍이고, 그중 40 BPM 바이올린 1쌍을 뺀 11쌍은 0.8.1보다도 멀어졌다(한 마디가 되풀이되는 드럼 5쌍은 0.8.0에서도 이미 20초 넘게 늦던 것이 더 늦어졌고, 40–84 BPM의 느린 바이올린 7쌍은 첫 마디가 최대 0.11초쯤 이르게 놓인다).
  - **대응**: 첫 마디를 들어 보고, 시작을 알면 `first_downbeat_sec`로 준다. 시그니처가 있는 렌더에서는 `measure_offset`에 곡의 첫 마디 번호(보통 2)를 함께 적는다(생략하면 시그니처 마디의 시작으로 본다).
- **곡이 이르게 놓이는 경우(`align`)**: 시그니처 마디가 있는 렌더에서 `auto`가 곡의 시작을 0.2초 넘게 이르게 놓을 수 있다. 되풀이되는 드럼에서는 시그니처 마디가 없어도 그럴 수 있다.
  - **틀릴 수 있는 경우**: 시험한 332쌍 가운데 0.2–2초 이르게 놓인 18쌍은 모두 0.8.0에서도 그랬다. 이 중 9쌍은 무음 없이 음악이 바로 시작하는 녹음이라 첫 마디가 0초보다 앞에 놓이며(첫 마디 도중에 시작하는 녹음이라면 그 자리가 맞으므로, 0초보다 앞선 첫 마디는 오류로 단정하지 말고 들어 본다), 나머지 9쌍은 3초 무음 뒤에 되풀이되는 드럼이 시작하는 녹음이다. 2초 넘게 이르게 놓인 14쌍도 모두 되풀이되는 드럼이다(아래 "한 마디가 되풀이되는 드럼"). 따로 시험한 120 BPM 합주에서는 무음이 0.085초 이하일 때 0.46–0.54초 일렀고, `linear`에서는 무음이 0.195초일 때까지 0.46–0.61초 일렀다.
  - **대응**: 시작을 알면 위처럼 `first_downbeat_sec`로 준다.
- **녹음의 빠르기가 도중에 바뀔 때(`align`)**: 시험한 144쌍에서 0.8.0보다 실제에서 멀어진 것은 `auto` 3쌍, `path` 5쌍이고, 0.8.1보다 멀어진 것은 `auto` 4쌍, `path` 3쌍이다.
  - **틀릴 수 있는 경우**: 대개 첫 몇 마디가 나머지보다 느린 녹음에서 곡의 시작이 늦게 잡힌다. 잰 예로 120 BPM 피아노는 0.39–0.40초, 84 BPM 피아노는 `path`에서 0.69초(0.8.1에서도 같았다), 첫 화음을 0.41초 더 길게 끈 166 BPM 곡은 0.37초 늦었으며, 더 크게 어긋나는 녹음도 있을 수 있다. 또 `auto`가 정렬 신뢰도가 낮아 직선으로 물러난 결과라도 곡의 첫 마디들에 더 가까우면 뽑히므로 뒤쪽 마디가 더 멀어질 수 있다(잰 예에서는 첫 마디의 0.21초 지연은 사라졌지만, 가장 크게 어긋난 마디의 오차가 0.25초에서 0.68초로 커졌다).
  - **대응**: `path`로도 정렬해 견주고, 첫 마디와 빠르기가 바뀐 뒤의 마디를 들어 본다.
- **한 마디가 되풀이되는 드럼(`align`)**: 어느 되풀이가 첫 마디인지는 소리만으로 알 수 없어, 곡의 시작이 한 마디 이상 밀리거나 버전마다 다른 자리가 뽑힐 수 있다.
  - **틀릴 수 있는 경우**: 녹음에 되풀이가 악보보다 많을 때와 드럼 첫머리에 앞 음악이 이어져 겹칠 때가 그렇다. 100 BPM 드럼 12마디 악보에서 똑같이 12번 되풀이한 녹음은 `auto`가 0.005초 안에 맞혔지만, 14번 되풀이한 녹음은 0.8.0, 0.8.1, 0.8.2 모두에서 두 마디(4.8초) 늦었다. 180 BPM 드럼 앞의 3.1초 음악이 첫 반 마디까지 이어진 녹음도 세 버전 모두에서 반 마디(0.67초) 늦었다. 넣은 정렬과 뺀 정렬이 모두 같은 틀린 되풀이에 놓이면 도구는 알아채지 못한다.
  - **고르는 규칙**: 넣은 쪽과 뺀 쪽이 서로 다른 되풀이에 놓이면 기본으로 넣은 쪽을 쓴다. 뺀 쪽을 쓰는 경우는 둘뿐이다. ① 뺀 쪽이 더 이른 되풀이에 놓였고, 견주는 마디(최대 8마디)의 시작이 모두 그 자리에서 0.023초 안이며 직선으로 물러나지 않았을 때, ② `auto`에서 넣은 쪽만 신뢰도가 낮아 직선으로 물러났을 때다.
  - **대응**: 첫 되풀이를 들어 보고, 시작을 알면 위처럼 `first_downbeat_sec`로 준다.
- **범위를 풀었을 때(`align`의 `tempo_ratio_range: null`)**:
  - **틀릴 수 있는 경우**: `first_downbeat_sec`를 함께 주면 `null`이어도 비율을 0.9–1.1에서만 찾는다(1.97배 느린 녹음에서 `null`로 두면 뒤쪽이 최대 19초까지 어긋났고, 범위를 직접 적으면 0.03초 안이었다). 또 녹음이 악보보다 많이 짧으면 "템포 비율이 0.5~2 밖"이라며 거절될 수 있다(12마디 악보에 5.8마디만 담긴 녹음 네 개가 모두 거절되었고, 범위를 직접 적으면 결과는 나왔지만 가장 크게 어긋난 마디의 오차가 0.7–1.2초였다).
  - **대응**: 두 경우 모두 `[0.5, 2.0]`처럼 범위를 직접 적는다.
- `phone_version`(출력 `out`을 안 주면 입력 WAV 옆 `폰용\`)과 `excerpt_ab`(`out_dir`를 안 주면 렌더 WAV 옆 `변형\폰용\`, `phone: false`면 `변형\`)는
  `--out-dir`·`MABIBRIDGE_OUT`이 아니라 입력 옆에 쓴다. 보호 폴더 규칙은 그대로 적용된다.
- **스템 단서의 한계**: 라이드와 오픈 하이햇은 둘 다 긴 고역 감쇠라 잘 갈리지 않는다(라이드는 언제나 낮은 신뢰도).
  쉐이커 같은 촘촘한 질감은 조용한 하이햇 여러 개로 나온다(`shaker_beats`로 표시). 탐은 80–300 Hz가 뚜렷하고 길 때만 —
  킥·스네어로 된 필은 탐으로 나누지 않는다. 울리는 크래시 밑의 하이햇, 크래시 바로 뒤의 크래시는 놓칠 수 있다. 다른 악기가
  스템에 샌 소리(오르골·피아노 어택)는 조용한 하이햇·사이드 스틱으로 나온다. 소리 크기는 스템 기준 상대값이고 키 표는 400 ms·
  v12 측정이라 세기 제안은 대략이다. 베이스: 같은 음높이로 붙어 이어지는 음은 사이 온셋이 약하면 앞 음에 붙는다(합성 시험에서
  쉼 없이 이어 친 G1 → F#1의 F#1 시작이 24틱 늦게 잡힘). 슬라이드·고스트 음·`min_note_ticks`보다 짧은 음은 빠진다. pyin은 곡
  전체(3분)에 약 30초 걸린다.
- **`stem_bass_notes`가 한 번 더 들은 음의 한계**: 심하게 일그러진 킥이나 배음이 있는 드럼의 꼬리가 약한 베이스 음으로 적힐 수 있다. 이런 음은 `second_look: true`이고 신뢰도가 낮으니 들어 보고,
  모두 빼려면 `min_confidence: 0.5`를 준다. `bass-octave`는 3배음이 없고 6배음이 센 음을, 맞게 적힌 음인데도 한 옥타브 올릴 수 있다.
- **lead_check의 한계(0.5.0 평가)**: 8마디 심은 음 시험(원곡 믹스와 보컬 스템 둘, 시간 지도 ±60ms·템포 ±0.5%와 그 조합까지)에서는
  틀린 음을 5–6개 찾고 멀쩡한 음을 틀림으로 한 적이 없었지만, 한 예로 밴드 곡 한 곡 전체를 **전체 믹스**로 보면 맞다고 본 음의 10% 가까이를 틀림으로 냈고(confidence는 모두 0.6 이하) — 반주의
  화음 음이 노래보다 세게 잡히는 곳이다 — 같은 곡을 **보컬 스템**으로 보면 1% 안팎이었다(곡 하나의 측정값이며 곡마다 다르다). 믹스
  결과는 의심 목록으로만 쓰고 스템과(있으면) 노래 전사로 확인한다.
  판정은 음이름만 본다. 시작과 끝은 스템에서 `timing`으로 따로 재고, 화음·밸런스는 보지 않는다. 화음 코러스·더블링 구간에서는 더 센 목소리를 듣는다.
- **반주 음의 근거(`mode: "accompaniment"`)의 한계**: `supported`는 악보가 맞다는 증거가 아니다. 밀렸거나 틀린 음도 다른 파트의 음이나 배음 위에 떨어지면 `supported`가 되고, 드문 일이 아니다.
  시간 지도가 수십 ms 어긋나거나 소리가 늦게 시작하면 답이 달라지므로 보류가 많으면 `align`이나 `first_downbeat_sec`부터 본다. 반음 간격으로 비슷한 크기로 울리는 두 음은 서로를 가린다. A4 = 440 Hz로만 잰다.
  가장 큰 값이 −60 dBFS보다 작은 녹음에서는 소리가 또렷해도 `supported`가 나오지 않고 "거의 무음이다"라고 경고한다. 파일의 소리를 키워 다시 묻는다.
- **좌우 상쇄 알림이 못 보는 것**: 같은 반음 자리의 더 큰 가운데 소리에 가려진 상쇄(130 Hz쯤 아래에서는 바로 옆 반음의 소리에 가려진 것도). 한쪽 채널에만 있는 소리는
  알리지 않는다. 좌우가 다른 저음 잡음도 알림을 낼 수 있어, C3 아래의 음이름은 실제 음이 아닐 수 있다. 마디 전체로 재는 알림은
  다른 소리 밑에서 한 파트만 지워지는 것, 짧은 타격, 마디의 일부만 지워지는 것, 파일에서 가장 큰 1초 구간보다 30 dB 넘게 작거나 −80 dBFS보다 작은 마디를 보지 못한다. 모노 녹음에서 뽑은 스템은 쉬는 곳의
  찌꺼기가 그 기준보다 크면 상쇄로 알릴 수 있다. 평균을 듣지만 상쇄를 확인하지 않는 도구는 우리 렌더만 읽는 `balance`다.
- **ridge 받아 적기의 한계**: 악기 솔로 8마디(참고로 쓴 다른 채보 50음과 대조)에서 같은 음 42(salience 41), 옥타브 틀림 1(3), 더한 음 3(6), 빠진 음
  6(2). 샌 반주를 빼다 그 자리의 약한 리드 음도 빠질 수 있고, 셋잇단 격자(`triplets`)는 이 솔로에서 오히려 나빴다(기본 끔).
- **전사 도구의 한계**: `stem_melody_notes`는 한 줄만 낸다. 화음 코러스·하모니·보컬 찹은 가장 센 줄로 접히거나 빠지고, 겹친
  보컬은 한 소절 통째로 옥타브가 틀릴 수 있다(`octave_ambiguous`를 본다). 노래가 쉬는 곳에서는 스템에 샌 다른 악기를 멜로디로 잡는다
  (confidence가 낮다). 70 ms보다 짧은 멜리스마는 이웃 음에 붙는다. 위치는 준 bpm·다운비트 그대로(위상 찾기 없음) — 노래가 일정하게
  늦으면 `grid_error_ticks`가 한쪽으로 쏠린다. 결과는 사람이 듣고 고칠 초안이다. `stem_chords`는 음이름 집합을 들으므로
  지속되는 멜로디 음이 화음에 들어가고(sus2·7화음으로 읽힘), 박보다 짧은 경과 화음은 평활에 묻힌다. 관계조(C/Am)·6화음(Am7 = C6)은
  조·베이스 가중이 가른다. 근음 정확도는 베이스 스템에 크게 기대고, 근음 아래로 걷는 자리바꿈 화음(예: Cmaj7/B)에서 틀리기 쉽다.
  도구의 `bass_agree`는 베이스 스템의 박별 크로마를 마디에서 더한 것(첫 박 1.5배)의 가장 센 음이름이 근음과 같은가 — 첫 박 쪽으로
  기운 마디 대표 베이스 음이다. `structure_repeats`는 고정 마디 격자 위에서만 맞다(반 마디 늦게 시작하는 프레이즈·템포 변화는
  대각선을 끊는다). 한 마디 루프와 짧은 전조 조각은 run이 아니라 `measure_hints`로만 나온다. 이미 옮긴 범위를
  `source_measures`로 주면 복사 지도가 그 범위를 원본으로 삼는다.

## 7. 시험

```bat
rem analysis 폴더에서, requirements-dev.txt를 깐 파이썬으로
rem 합성 신호 pytest(임시 폴더는 .cache\pytest-tmp). test_align_auto_richness.py = auto 정렬·richness·K-가중·stdio richness_compare. test_loudness.py = 믹스 안 크기(알려진 이득 차, 한쪽 여러 파일, 다른 샘플레이트·채널, 정렬표 적용, 한쪽 무음, 창 합치기와 그 일관성, 구간별 정렬, 빈 파일, 짧은 믹스, 기준값, 거절된 호출). test_align_segments.py = 짧은 search_sec·ratio_at_bound·auto 튐·구간별 정렬·건너뜀 찾기. test_align_times.py = 마디·박 시각 표(몰린 박·구간 경계·짧은 구간의 비율·첫 마디 시각). test_align_doubts.py = 정렬 의심 알림이 이를 쓰는 도구까지 전달되는가. test_align_consumers.py = 구간별 정렬을 읽는 도구들, 소리 없는 음. test_align_edges.py = 예전 파일의 구간 경계, 마디 안의 템포 변화와 자른 자리. test_excerpt_same_beat.py = excerpt_ab의 A와 B가 같은 박인가. test_excerpt_join.py = 이어 붙인 파일과 두 판 비교. test_onset_bar_lines.py = 조금 밀린 정렬과 마디 첫 박. test_richness_silence.py = 무음 마디. test_stems_drum_bass.py = 합성 드럼·베이스 스템(stem_drum_hits·stem_bass_notes, 드럼 키 표)·balance 실로폰 분류·리드 여유. test_melody_chords_structure.py = 합성 노래 스템(stem_melody_notes)·합성 화음 진행(stem_chords)·합성 곡 형식(structure_repeats)·모르는 인자 이름과 BAD_ARGUMENT 별칭. test_report_listen_downbeat.py = 구간 경고 보고서·phone_version·excerpt_ab·downbeat_check. test_portable.py = 다른 PC 기본값(출력 폴더·프로젝트 파일·보호 폴더·run_ear.py -I). test_tools.py·test_stdio.py = 도구 공통 규칙과 stdio 대화. test_ear050.py = align 고정 인자, lead_check(심은 틀린 음·맞는 줄·약한 구간·가운데/옆 믹스·render_meta+align 시간 지도), ridge 옥타브·샌 반주, vocal_agreement 양방향(합성 소리만). test_support.py = lead_check의 accompaniment mode. test_stereo_measures.py = 음높이를 읽지 않는 도구의 상쇄 알림(무음과 가르고 값은 그대로). test_playback_loss.py = 모노로 만든 듣기 파일이 잃는 소리. test_bass_open.py = stems.bass_notes_sec가 상쇄로 답하지 못한 초. test_audio_parts.py = 압축 파일의 한 부분과 전체가 같은 샘플인가. test_damaged_samples.py = 숫자가 아닌 샘플이 든 파일. test_kept.py = 기억한 값으로 답해도 처음과 같은 답인가, 기억하는 양의 한계, 바뀐 파일.
<설치>\analysis\.venv\Scripts\python.exe -X utf8 -m pytest -q
```

`pipe_check.py` 인자: 첫 `--` 앞은 이 스크립트 인자(실행기 `run-ear.cmd`와 `--call`·`--out`·`--stderr`·`--timeout`,
순서 자유), `--` 뒤는 서버 인자다. 예: `pipe_check.py run-ear.cmd --call ... -- --out-dir X --log Y`.
실행기를 `--` 바로 뒤에 써도 된다(`pipe_check.py --call ... --out ... -- run-ear.cmd --out-dir X --log Y`).

**요청 파일 드라이버**: `scripts\ear_requests.py <요청.jsonl> --out <응답.txt>`는 브리지 `McpClient`와 같은 요청 파일 형식
(한 줄에 `{"tool": "align", "args": {...}}`)을 `pipe_check.py`로 `run-ear.cmd`(실제 stdio 서버)에 보내고, 요청마다
`=== [번호] 도구 — ok|isError`와 결과 JSON을 응답 파일에 쓴다(서버 stderr는 `<응답>.err`, 인자 파일·원래 결과는
`.cache\ear_requests\`). 
