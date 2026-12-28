# punchstrip — mabiicco 브리지, 도구 47개 (브리지 0.8.2)

`run-bridge.cmd`를 인자 없이 실행하면 표준입출력(stdio) MCP 서버가 뜬다. 설치·등록(환경 변수 `MABIICCO_APP`·`MABI_DLS`, 프로젝트 파일, `smoke-test.cmd`, `claude mcp add`)은 `INSTALL.md`, 빌드는 `BUILD.md`, 소리 분석 서버 mabi-ear의 도구는 `analysis/README.md`. 아래 예의 경로 `C:\mabi-mcp\…`는 압축을 푼 곳의 예다.

> **클로드에게**: 마비노기 악기는 악보에 적은 음과 실제로 울리는 음이 다르다(피아노는 1옥타브, 바이올린은 2옥타브 위로 울린다 — 아래 "들리는 음" 절). **원곡 음높이를 옮겨 적을 때는 `score_put_notes`·`score_replace_range`에 `pitch_mode: "sounding"`을 쓴다.** 그러면 원곡 MIDI의 음 번호를 그대로 주어도 서버가 악기에 맞는 적을 음으로 바꿔 넣는다. 드럼 27은 두 모드 모두 같은 키 번호를 넣는다. `compare`는 기본이 들리는 음 기준이다.

> **서버 재시작**: jar를 다시 만든 뒤에는 떠 있는 MCP 서버를 **다시 띄운다**(클로드 코드 `/mcp`에서 다시 연결). 옛 서버는 이미 읽은 클래스는 옛 jar 것, 처음 쓰는 클래스는 새 jar에서 읽어 서로 맞지 않아 `NoClassDefFoundError`로 실패할 수 있다. 빌드하는 동안 서버를 쓰려면 jar 사본을 `McpClient --cp …`/`--jar …`로 띄운다(아래 "요청 파일 드라이버 McpClient").

> **요청 파일 예**: `bridge/examples/`의 합성 예 3개(`quickstart`, `timesig_tempo`, `fit_merge_import`; 요청 `.jsonl`과 응답 `.out.txt`). 아래 "요청 파일 드라이버 McpClient"로 돌린다. 곡이나 다른 사람의 악보는 넣지 않았다.

## 표기 규칙 (모든 도구 공통)

- **틱(tick)**: 4분음표 = 96. `tick`과 `len`은 **격자 위**여야 한다: 6의 배수(64분음표 격자) 또는 16의 배수(셋잇단 격자, — `tick`은 그 마디 시작 기준). 아니면 거부하고, `"align": true`면 가장 가까운 6의 배수로 맞춘다. 아래 "틱 격자".
- **위치(pos)**: `"마디:박:틱"`, 마디·박은 1부터. 예 `"28:3:48"`.
- **길이(len)**: 정수 틱 또는 MML 길이 문자열 `"4"`, `"8."`, `"4&16"`.
- **음높이(pitch)**: MIDI 번호(60 = C4) 또는 이름 `"C4"`, `"F#4"`, `"Bb3"`. 응답에는 `pitch`와 `name` 둘 다. `pitch`는 **적은 음**(악보에 적힌 음)이다.
- **들리는 음**: 악보 음표를 돌려주는 모든 응답(`score_notes`, 쓰기 응답의 `affected`, `OVERLAP`·`OUT_OF_RANGE` 오류의 음표, compare의 `overlaps`)의 음표마다 `sounding_pitch`(실제로 울리는 MIDI 번호)·`sounding_name`·`silent`가 붙는다. 노래 파트는 트랙의 노래 악기(`song_program`) 기준. 무음 구간에 적힌 음이나 세기 0 음(끝 맞춤 음 등)이면 `sounding_pitch`·`sounding_name`이 `null`이고 `silent: true`, 음높이가 없는 악기(드럼·북·심벌즈·새소리)는 둘 다 `null`이고 `silent: false`.
- **세기(vel)**: 0–15, 기본 8.
- **트랙**: 1부터. **파트**: `melody`(멜로디), `chord1`(화음1), `chord2`(화음2), `song`(노래).
- **경로**: 절대 경로를 쓴다. 상대 경로는 서버를 띄운 폴더 기준이라 헷갈린다. `run-bridge.cmd`는 띄운 폴더를 환경 변수 `PUNCHSTRIP_START_DIR`로 넘기므로(이름은 `-Dmabibridge.workdir.env`) 한글·en 대시·악센트·이모지가 든 폴더 이름도 그대로 닿는다. 그 폴더를 알 수 없으면(변수가 없거나 있는 폴더가 아님) 상대 경로는 모두 `BAD_PATH`로 거절하고 다른 폴더로 짐작하지 않는다. 시작 로그와 `--selfcheck`가 `starting folder`를 찍는다.
- **경로 규칙과 보호 폴더(0.8.0)**: 도구 인자의 모든 경로(읽는 파일, `path`, `out_json`·`out_path`·`out_midi`·`out_dir`, `manifest_path`, `omr_log`, `in_json`·`in_mml`, `omr_pdf`의 `pdf`·`out_dir`)는 로컬 드라이브 문자(`C:\…`)로 시작해야 한다. `\\서버\공유\…`·`\\localhost\C$\…` 같은 네트워크 경로는 읽기든 쓰기든 파일을 건드리기 전에 `NETWORK_PATH`로 거절한다. 네트워크 경로를 열기만 해도 Windows가 그 컴퓨터에 사용자 계정으로 로그인을 시도하기 때문이다. `NUL`·`CON`·`COM1` 같은 장치 이름은 `BAD_PATH`. 공유 폴더에서 일해야 하면 서버를 `--allow-network-paths`로 띄우거나 서버 환경에 `MABIBRIDGE_ALLOW_NETWORK_PATHS=1`을 둔다. 도구 인자로는 켤 수 없다.
- **0.7.x에서 올린 경우의 프로젝트 파일(0.8.0)**: 0.7은 서버를 띄운 폴더와 그 위에서도 `mabibridge-project.properties`를 찾았고 0.8.0은 찾지 않는다. `MABIBRIDGE_PROJECT`가 없고 설치 폴더 위에도 파일이 없는데 띄운 폴더나 그 위에 파일이 있으면, 그 파일의 보호 폴더가 말없이 빠지지 않도록 시작 로그에 `NOTICE: project file NOT used: …`를 찍고 파일을 쓰는 모든 도구(저장·렌더·`out_json`·`out_dir`·`omr_pdf`)를 `PROJECT_FILE_NOT_USED`로 거절한다(읽기와 메모리 안 편집은 된다). 메시지 한 줄에 무엇을 왜 읽지 않았는지와 고르는 법이 있다: 그 파일을 쓰려면 `MABIBRIDGE_PROJECT=<그 파일>`, 무시하려면 `MABIBRIDGE_PROJECT=none`으로 서버 등록을 고치고 다시 시작한다. 에이전트는 사용자에게 알리고 기다린다.
- **환경 변수의 경로(0.8.0)**: `JAVA_HOME`·`MABIICCO_APP`·`MABI_DLS`·`MABIBRIDGE_PROJECT`·`MABIBRIDGE_OUT`은 전체 경로여야 한다. 상대 경로면 서버가 한 줄로 알리고 시작하지 않는다(종료 코드 4 `JAVA_HOME`, 5 `MABIICCO_APP`, 2 나머지). 0.8.0 전에는 띄운 폴더 기준이었고, 바뀐 실행기에서는 설치 폴더 기준으로 말없이 풀려 보호 폴더 목록이 빠질 수 있었다.
- **보호 폴더**(`--protect`, 프로젝트 파일의 `protect`) 안에는 어느 도구도 쓰지 않는다(`PROTECTED_PATH`). 읽기는 된다. 철자가 아니라 같은 폴더인지로 비교한다: 쓰려는 곳에서 위로 올라가 처음 있는 폴더와 그 위 폴더들을 보호 폴더와 파일 시스템 수준(볼륨 번호와 파일 번호)에서 맞춰 본다. 그래서 대소문자, `..`, 끝의 점, 8.3 짧은 이름, 정션, 심볼릭 링크, `subst` 드라이브, 허용했을 때의 `\\localhost\C$\…` 철자로도 들어가지 못한다. 보장하지 않는 것은 둘이다: 사용자가 손으로 만든 파일 하드 링크(도구는 링크를 만들지 못한다)와, 검사와 쓰기 사이에 다른 프로그램이 폴더를 바꾸는 경우. 0.7.x까지는 철자로 비교해서 `\\localhost\C$\…`로 적은 경로가 보호를 피했다(0.8.0에서 고친 보안 결함).
- **제목·저자·트랙 이름**: `MML@`, 줄바꿈이나 다른 제어 문자(탭 포함), 짝이 깨진 유니코드 문자가 든 값은 `BAD_ARGUMENT`로 거절한다(`project_new`·`project_set`·`track_add`·`track_set`·`track_import_mml`·`score_split_sheets`의 `name`). MabiIcco가 악보를 다시 읽을 때 `MML@`부터 MML로 읽어 트랙이 사라지기 때문이다. `MML`·`mml@`·`MML @`는 쓸 수 있다.
- **오류**: 결과의 `isError: true`, 본문 `{"error": "<코드>", "message": "...", "details": {...}}`. 오류로 끝난 호출은 아무것도 바꾸지 않는다: 열린 악보, 음, `dirty`, `song_rule`, 비교 매핑, 스냅샷 목록이 부르기 전과 같고, 스냅샷 파일도 새로 생기지 않는다. 예외는 `applied: true`가 붙은 `IO_ERROR` 하나로, 도구의 변경은 적용됐고 `out_json` 파일만 쓰지 못한 것이니 같은 호출을 다시 부르지 않는다. 스키마에 없는 인자는 `BAD_ARGUMENT`로 거부한다. 새 코드: `PITCH_NOT_PRODUCIBLE`(pitch_mode sounding으로 준 음을 그 악기로 낼 수 없음). `NO_PROJECT`·`NO_REFERENCE`·`NO_SNAPSHOT`은 아직 열거나 읽지 않았을 때와 서버가 다시 시작됐을 때 나온다. 열린 악보, 읽은 참조, 스냅샷 번호는 서버와 함께 사라지고 스냅샷 파일은 남는다. `NO_PROJECT`와 `NO_SNAPSHOT`의 메시지에 그 폴더가 있으니 `project_open`으로 연다.
- **응답 크기(0.8.0)**: 곡이 길수록 커지는 응답은 기본이 **짧은 응답**이다 — 다음 할 일을 정하는 데 필요한 것(개수, 트랙마다 한 줄, 문제 많은 마디부터 몇 개, 사람이 읽는 `text`)만 담고, 뺀 것은 `omitted`에 "무엇을 뺐고 어떻게 얻는지"로 적는다(조용히 자르지 않음). 전체 구조는 `detail: true`로 응답에, 또는 `out_json`(로컬 드라이브의 `.json`, 보호 폴더 안이면 `PROTECTED_PATH`, 있는 파일은 `FILE_EXISTS` — `overwrite: true`)으로 파일에 받는다. 그때 응답은 짧은 응답에 `out_json`(쓴 절대 경로)·`out_json_bytes`를 더한 것. 대상: `reference_load`·`reference_info`(트랙마다 포트·채널 프로그램 기록, 역할 근거 → `detail`; 경고 메시지는 종류마다 하나씩 먼저 20개 — 깨진 파일, 트랙이 실제로 내는 악기, 나머지 순; 의심 마디는 드문 이유가 있는 마디부터 20개와 이유마다 모든 마디 번호 `suspicious_where`), `reference_notes`(기본 200음, 음마다 주요 값만)·`reference_chords`(기본 96박)·`reference_voice_draft`(기본 400음) — 셋 다 `detail: true`에 한도 인자가 없으면 0.8.0 전 기본(400음·모든 박·2000음), `compare`(마디마다 상세 → `problem_measures` 20개 요약, 상세가 약 12,000자 안이면 그대로; 4개 이상 이어진 트랙 번호 목록은 `"1-24"` 같은 범위 문자열), `compare_suggest_mapping`(후보 2개), `score_stats`·`score_mml`(트랙을 주지 않았을 때), `score_audit`(찾은 것 25개, 예시 3개, 지울 틱 40개 + `ticks_total`), `score_profile`(전체 profile은 `detail` 또는 `out_path`), `score_finalize`, `score_copy_range`(바뀌는 트랙만), `instruments`(악기마다 한 줄, `program`으로 하나만). `score_notes`는 `max`(기본 150)와 원래의 `out_json`. 개수 한도가 있는 도구는 `out_json`을 주면(한도 인자를 주지 않았을 때) 파일에 모두 쓰고 응답에는 기본 개수만 남긴다. `out_json`(과 `overwrite`)은 도구가 무엇을 하기 전에 검사한다: 거절되면(`PROTECTED_PATH`·`FILE_EXISTS`, 상위가 파일이거나 읽기 전용 파일이면 `BAD_PATH` 등) 악보·참조·스냅샷·디스크가 그대로다. 파일은 임시 이름으로 다 쓴 뒤 바꿔 넣으므로 반쯤 쓴 파일은 남지 않는다. 검사 뒤 쓰기만 실패하면(디스크 가득 참, 다른 프로그램의 잠금) `IO_ERROR`가 도구의 변경은 적용됐다고 알리고 응답을 `details.reply`에 담는다. 24트랙·162마디 곡과 그 악보 10쪽 인식 결과로 잰 기본 응답은 모두 25,000자 아래다. `reference_load`·`compare`·`compare_suggest_mapping`은 마지막에 크기를 재어, 어떤 악보나 매핑에서도 25,000자를 넘지 않게 한다: 설명·문제 마디를 줄이고, 범위로 줄일 수 없는 긴 트랙 번호 목록은 `"128, 127, 126 … (128개)"`처럼 앞 세 개와 개수로 적고, 그래도 넘으면 큰 필드부터 통째로 뺀다. 뺀 필드는 `omitted`에 이름으로 적는다. `compare`의 `summary`는 언제나 남고 `text`는 앞 3,000자를 남긴다. `compare_suggest_mapping`이 `tracks`나 `suggested_mapping`을 뺐으면 `text`가 `detail: true`나 `out_json`으로 받으라고 알린다. 도구 결과 글은 짧거나 평평한 값을 한 줄에 두는 배치(`Json.reply`)라 2칸 들여쓰기보다 약 40% 짧다.
- **음을 쓰는 도구의 공통 인자** (`score_put_notes`, `score_delete_notes`, `score_replace_range`, `score_copy_range`, `score_edit_notes`, `score_transform`, `score_merge_tracks`, `track_import_mml`): `rank`·`song_rule`은 글자 수를 볼 기준이다(기본 1랭크와 그 트랙의 기준). 잘못된 값은 아무것도 바꾸기 전에 `BAD_ARGUMENT`로 거절한다. `change_finalized: true`는 마무리한 악보의 시그니처나 끝을 일부러 바꿀 때만 준다(아래 "마무리한 악보 고치기"). 한도 초과는 이 인자로도 허용되지 않는다. 쓴 뒤 어느 파트의 한도 초과가 생기거나 늘면 `warnings`에 `rank_over: 트랙 1 melody 0 → 1729자(한도 1600) (랭크 1, song_excluded)`처럼 알린다. `score_edit_notes`와 음을 고른 `score_transform`(아래 "음 고르기")은 이때 쓰지 않고 `OVER_LIMIT`으로 거절하며, 마무리한 악보에서는 여덟 도구 모두 그렇다.
- **자동 스냅샷**: 스냅샷을 남긴 호출의 응답에는 그 파일 경로가 있다(`snapshot.path`, 없으면 `snapshot_path`).
- **쓰기 도구 공통 응답** (`score_put_notes`, `score_delete_notes`, `score_replace_range`): `ok`, `changed_measures`, `stats`(그 트랙의 글자 수), `compare_summary`(compare 모듈이 없거나 참조가 없으면 `null`), `compare_summary_note`(null인 이유), `added`, `deleted`, `aligned`, `affected`, `warnings`. `score_put_notes`·`score_replace_range`는 쓴 뒤 그 트랙에 같은 음 겹침이 있으면 `warnings`에 `"unison_clash: …"` 한 줄(개수·처음 위치 3곳)을 넣는다(아래 "글자 수 한도 맞추기"). `score_put_notes`·`score_replace_range`는 `pitch_mode`·`pitch_converted`도 돌려준다(아래 "악보 편집"). `in_json`으로 넣으면 음을 늘어놓지 않는 짧은 응답을 준다(아래 "파일로 넣기").

## 프로젝트

| 도구 | 설명 | 입력 예 |
|---|---|---|
| `project_new` | 새 악보를 만든다(열린 악보는 닫힘). `tempo`는 32–255 — 120이 아니면 틱 0 템포로 적고(저장 파일 `tempo=0T<bpm>`, 트랙 MML 첫머리 `t<bpm>`), **120(또는 생략)은 기본값이라 적지 않는다**(글자가 들지 않고 같게 연주됨, 템포 목록은 비고 `tempo=` 줄이 빈다); 어느 쪽이든 `project_info`의 `tempo_at_start`(틱 0에서 실제로 쓰는 템포)와 `tempo_at_start_default`(틱 0 템포가 없어 기본 120인가)가 알린다. 박자 목록 `time_signatures`(아래 "박자·템포 바꾸기")도 받는다. `time_signature`와 함께 주면 `BAD_ARGUMENT` | `{"title": "새 곡", "time_signature": "4/4", "tempo": 100}`, `{"title": "못갖춘마디", "time_signatures": [{"measure": 1, "signature": "1/16"}, {"measure": 2, "signature": "4/4"}]}` |
| `project_open` | .mmi를 연다(읽기만). 제목·저자·트랙 이름에 `MML@`가 든 파일은 그 부분만 `MML＠`(전각)로 바꿔 열고 `warnings`(`text_changed: …`)와 `dirty: true`로 알린다(파일은 그대로, `score_profile`도 같은 경고). 트랙을 온전히 읽지 못하는 파일(닫는 `;`가 없는 MML, 24트랙 초과, 맨 앞 BOM)은 `PARSE_FAILED` | `{"path": "C:\\mabi-mcp\\output\\편곡1.mmi"}` |
| `project_save_as` | 새 .mmi로 저장(기존 파일·보호 폴더는 거부). 쓰기 전에 저장할 내용을 다시 읽어 보고 악보가 그대로 돌아오지 않으면 `PARSE_FAILED`로 멈추고 아무것도 쓰지 않는다(`snapshot`·`restore`·미리 보기도 같음). `blind: true`면 열린 악보·경로·수정 상태는 그대로 두고 사본의 제목·저자·마커·가져온 원본 데이터를 지우고 트랙명은 악기 이름만 남긴다. 첫 16마디 또는 각 파트 첫 음부터 `score_finalize` 시그니처와 일치하는 구간이 있으면 거부하므로 넣기 전에 중립적인 파일 이름으로 저장한다. 끝 맞춤만 하려면 먼저 `score_finalize`에 `signature: false` | `{"path": "C:\\mabi-mcp\\output\\편곡2.mmi"}` |
| `project_info` | 악보 요약 + 참조 로드 여부, 매핑, 스냅샷 수. `tempos`는 적힌 템포 목록(비면 120), `tempo_at_start`·`tempo_at_start_default`는 틱 0의 실제 템포와 그것이 기본값인지. `time_signature`는 틱 0에서 실제로 쓰는 박자, `base_time`은 파일 머리말 `time=`, `time_signature_overridden`은 `[time-signature]`의 틱 0 항목이 머리말을 덮었는지(예: `time=1/4` + `0=4/4` → `"4/4"`, `"1/4"`, true. 예전에는 `"1/4"`를 보였다). 같은 필드가 `project_new`·`project_open`·`project_set*` 응답에도 | `{}` |
| `project_set` | 제목·작곡자를 바꾼다. 준 값만 바뀌고 둘 중 하나는 있어야 함, 빈 문자열은 지움, 줄바꿈·제어 문자 불가(`BAD_ARGUMENT`). 파일은 저장하지 않으니 `project_save_as`로 저장. 응답은 `project_info` | `{"title": "새 곡 v3"}`, `{"title": "새 곡", "author": "편곡자"}` |
| `project_set_time_signatures` | 박자 목록을 통째로 바꾼다. 음표·템포는 틱 그대로, `pos`만 새 박자로 다시 읽힌다. 응답은 `project_info` | `{"time_signatures": [{"measure": 1, "signature": "1/16"}, {"measure": 2, "signature": "4/4"}, {"measure": 91, "signature": "5/8"}, {"measure": 92, "signature": "4/4"}]}` |
| `project_set_tempos` | 템포 목록을 통째로 바꾼다. 항목마다 `tick` 또는 `pos`와 정수 `bpm`, 틱 0 항목 필수. 선택 `rank`·`song_rule`. 응답은 `project_info` | `{"tempos": [{"tick": 0, "bpm": 150}, {"pos": "10:1:0", "bpm": 160}, {"tick": 6888, "bpm": 150}]}` |

## 박자·템포 바꾸기

원곡에 못갖춘마디(곡 첫머리의 짧은 마디)나 5/8·3/4 같은 박자 바뀜, 템포 바뀜이 있으면 악보도 같은 박자·템포 목록을 가져야 `pos`·마디 번호·`compare`가 참조 MIDI와 맞는다. **순서: 박자 먼저(`project_set_time_signatures` 또는 `project_new`의 `time_signatures`), 그다음 템포(`project_set_tempos`), 그다음 음표.** 둘 다 열린 악보만 바꾸고 파일은 `project_save_as`로 저장한다(`.mmi`의 `time=`·`[time-signature]`·`tempo=`에 들어가고 다시 열면 그대로).

**`project_set_time_signatures`** — `time_signatures`: `[{"measure": 마디, "signature": "분자/분모"}, …]`, 목록 전체를 바꾼다.

- 마디 순서대로, **첫 항목은 1마디**(틱 0), 한 마디에 하나, 바로 앞 항목과 같은 박자는 빼고 준다. 마디는 1–10000.
- 마디 번호는 **앞 항목들의 박자로 센 이 악보의 마디**(1부터)다. 참조 MIDI의 `reference_info`가 알려 주는 박자 목록(`measure`·`signature`)을 그대로 옮기면 된다. 예(합성 목록): `1/16@1, 4/4@2, 5/8@11, 4/4@12, 3/4@13, 4/4@20` → 10:1:0 = 틱 3096, 11:1:0 = 3480, 12:1:0 = 3720, 13:1:0 = 4104, 20:1:0 = 6120.
- 박자는 MabiIcco가 받는 것만: 분자 1–32 또는 64, 분모 1·2·4·8·16·32·64. 박 하나는 분모 음표(5/8이면 8분음표 = 48틱, 1/16이면 24틱)이고 `pos`의 박도 그 단위로 센다(5/8 마디는 1–5박).
- **음표·템포·마커는 절대 틱 그대로 남는다.** 이미 넣은 음표의 `pos`는 새 박자로 다시 읽힌다(예: 4/4 하나일 때 10:1:24이던 음이 위 목록에서는 11:1:0). 그래서 박자는 음표를 넣기 전에 놓는다.
- 저장한 `.mmi`에서는 첫 항목이 기본 박자 `time=1/16`(`project_info`의 `time_signature`)이 되고, 나머지는 `[time-signature]` 절에 **틱을 열쇠로** 한 줄씩 들어간다(위 목록이면 `24=4/4`, `3480=5/8`, `3720=4/4`, …). MabiIcco 화면의 눈금자는 마디를 0부터 보여 주지만(도구의 11마디 = 눈금자 10) 표시만 다를 뿐 파일 내용은 같다.
- 틀리면 `BAD_ARGUMENT`, `details`에 `index`(0부터)·`entry`(그 항목)·`reason`. 악보는 바뀌지 않는다. 항목의 수는 JSON 정수만(`"1"`·`1.5` 거부), 모르는 키도 거부.

**`project_set_tempos`** — `tempos`: `[{"tick": 틱 | "pos": "마디:박:틱", "bpm": 정수}, …]`, 목록 전체를 바꾼다. 선택 인자 `rank`·`song_rule`은 글자 수를 볼 기준이고, 잘못된 값은 아무것도 바꾸기 전에 `BAD_ARGUMENT`로 거절한다. 템포는 모든 트랙의 MML에 들어가므로 모든 트랙의 한도를 보고, 어느 트랙이든 초과가 생기거나 늘면 `warnings`에 `rank_over`로, 전에 들던 낮은 랭크에 더는 들지 않으면 `fewer_ranks`로 알린다. 마무리한 악보에서는 `OVER_LIMIT`으로 거절한다.

- 항목마다 `tick`과 `pos` 중 **하나만**. `pos`는 **지금 박자 목록**으로 푼다(박자를 나중에 바꾸면 템포는 틱 그대로 남는다).
- **틱 0 항목이 꼭 있어야 한다**(곡 시작 템포). 틱 순서대로, 한 틱에 하나(`pos`로 푼 틱이 다른 항목과 같아도 거부). 틱은 음표와 같은 격자(6의 배수 또는 마디 시작 기준 16의 배수, 아래 "틱 격자"). **`bpm`은 32–255 정수**: MabiIcco 템포 대화상자가 받는 범위이고, 마비노기 쪽 해석기(`core/MelodyParser`)는 이 범위 밖의 `t`를 무시한다(MabiIcco 자료형 자체는 1–1000까지 담지만 게임에서는 조용히 무시되므로 거부한다). 밖이면 `BAD_ARGUMENT`이고 `details`에 `allowed_bpm: [32, 255]`. `project_new`의 `tempo`도 같은 범위.
- 틱 0 규칙 때문에 첫 템포가 늦게 오는 악보(예: 첫 템포가 768틱에 있는 악보)는 `project_open`으로 읽을 수는 있어도 그 `tempos` 목록을 그대로 다시 보낼 수는 없고, `[]`로 목록을 비울 수도 없다. 다시 보낼 때는 맨 앞에 `{"tick": 0, "bpm": <첫 템포의 bpm>}`(또는 원하는 시작 템포, 마비노기 기본은 120)을 직접 더한다.
- 템포는 악보 전역 목록 하나다. MabiIcco가 MML을 만들 때 **트랙마다** 이 목록을 복사해 `t` 명령을 넣으므로 모든 트랙의 MML에 들어간다: 멜로디·화음1·화음2 중 그 틱에 먼저 닿는 한 파트에 한 번, 노래 파트에는 따로 한 번. 멜로디 음이 템포 위치를 걸치면 같은 트랙의 다른 화음 파트(쉼표 자리)에 넣는다(예 출력에서 확인). **그 트랙의 마지막 음이 끝난 뒤의 템포는 그 트랙에 적지 않는다**(MabiIcco 규칙, 연주에는 영향 없음).
- 쓴 뒤 `score_stats`의 `tempo_mid_note`(템포 위치가 음 울림 안)·`tempo_end_differs`(끝 템포 ≠ 처음 템포)로 확인한다. `render_wav`와 `project_info`의 `total_sec`도 새 템포를 따른다.
- 틀리면 `BAD_ARGUMENT`, `details`에 `index`·`entry`·`reason`. 악보는 바뀌지 않는다.

**`project_new`의 `time_signatures`**: 위와 같은 형식·규칙. `time_signature`(박자 하나)와 함께 주면 `BAD_ARGUMENT`이고 열린 악보는 그대로다. `tempo`(틱 0의 BPM)와는 함께 쓸 수 있다.

**한계**: 마디 중간의 박자 변경은 놓을 수 없다(MabiIcco 박자는 마디 단위). 참조 MIDI에 그런 변경이 있으면 `reference_load`가 경고("마디 중간에 있음 — 그 앞 마디를 짧은 마디로 셈")를 내고 그 앞 마디를 짧게 세므로, 악보에서는 같은 마디 구조를 만들 수 없다(그 지점부터 마디 번호가 어긋날 수 있음).

## 틱 격자 — 64분음표와 셋잇단

MabiIcco는 MML 길이 `l1`–`l64`를 모두 쓴다(길이 n = 384 ÷ n틱, 소수는 버림, 점은 1.5배). 그래서 셋잇단도 그대로 적힌다: **2분 셋잇단 `l3` = 128틱, 4분 셋잇단 `l6` = 64틱, 8분 셋잇단 `l12` = 32틱, 16분 셋잇단 `l24` = 16틱.** 엔진은 MML을 만들 때마다 만든 MML을 다시 읽어 음표가 같은지 스스로 확인한다(`MMLTrack.generate`, 다르면 `MML_GENERATE_FAILED`).

**브리지가 받는 값**(`score_put_notes`·`score_replace_range`의 `tick`·`pos`·`len`, `project_set_tempos`의 `tick`·`pos`):

- `tick`: 6의 배수(64분음표 격자) **또는** 그 마디 시작에서 센 틱이 16의 배수(셋잇단 격자). 마디 시작 기준인 이유: 못갖춘마디가 있으면 마디 시작이 16의 배수가 아니다(1/16 마디 뒤 2마디 시작 = 틱 24, 4분 셋잇단은 24·88·152). 4/4·3/4·x/8 마디에서는 8분음표 위치가 모두 16의 배수이므로, 8분음표 자리에서 시작하는 2분·4분·8분·16분 셋잇단이 모두 들어간다. `pos`는 `"2:1:64"`·`"2:2:32"`처럼 박 안의 틱으로 준다.
- `len`: 6의 배수 또는 16의 배수. MML 길이 문자열 `"6"`(64)·`"12"`(32)·`"3"`(128)·`"24"`(16)도 된다.
- 둘 다 아니면(예: 4/4 마디 기준 40·50·100틱) 예전처럼 `BAD_NOTE`/`BAD_ARGUMENT`, `"align": true`면 가장 가까운 6의 배수로 맞춘다.

**확인한 것**(`test-bridge/mabibridge/engine/TripletGridTest`, 요청 파일 예 `c5_triplet`): 4분 셋잇단 C D E + F 2분음표 두 마디 → `MML@l6cdef2cdef2`, 8분·16분·2분 셋잇단 → `l12<cde l24fga … l3cde`, 1/16 못갖춘마디 뒤 셋잇단 → `r16l6>cdef2…`, 템포를 셋잇단 위치(틱 88)에 두기. 모두 `project_save_as` → `project_open` 뒤 틱·MML이 같다.

**엔진이 쓸 수 없는 것**: **6틱보다 짧은 길이**(음이든 쉼표든, 가장 짧은 MML 길이 `l64` = 6틱). 셋잇단 격자와 64분음표 격자를 섞으면 음 사이에 2·4틱 쉼표가 생길 수 있다(예: 셋잇단 음이 틱 152에서 끝나고 다음 음이 156에서 시작). 그러면 엔진이 MML을 만들지 못해 **`MML_GENERATE_FAILED`**("Undefined tick table: 4 — 6틱보다 짧은 음·쉼표는 MML로 쓸 수 없음 …", `details.errors[]`에 위치)이고 악보는 바뀌지 않는다. 셋잇단 뒤의 음은 셋잇단 격자 끝(박 경계 등)에 붙이거나 6틱 이상 띄운다. 6의 배수도 16의 배수도 아닌 7·10·70틱 같은 길이도 엔진은 `l54`·`l38`·`c8&c17`로 쓸 수 있지만(384 ÷ n 버림), 실수로 들어온 값을 잡으려고 브리지는 받지 않는다.

**그대로인 것**: `score_transform`의 틱 인자와 `length_scale` 반올림은 6틱 격자다(셋잇단 음에 `length_scale`·`length_grid`를 쓰면 6의 배수로 바뀐다). `reference_notes`의 `tick`·`len`은 6틱 반올림 값이다(위 "격자 힌트"). 셋잇단 음은 `out_json` 파일과 `detail: true`에 `exact_tick`·`exact_len`도 있고, `in_json`은 `tick`·`len`을 고치지 않은 음에 그 값을 쓴다. `reference_voice_draft`는 처음부터 정확한 틱을 준다.

## 트랙·악기

| 도구 | 설명 | 입력 예 |
|---|---|---|
| `track_add` | 트랙을 더한다(최대 24개). 응답 `track`이 새 번호. `song_program`(다른 트랙 악기의 노래 칸을 울릴 악기)은 MabiIcco처럼 **코러스(타입 C, 100·110)만** 받는다 — 노래·마이크(타입 V, 80–94·120·121)는 `BAD_ARGUMENT`(그 트랙의 `program`으로 둔다) | `{"name": "멜로디", "program": 0, "panpot": 64}` |
| `track_set` | 트랙 설정을 바꾼다(준 값만). 마무리한 악보에서 시그니처나 조율음을 내는 악기(`program`·`song_program`)를 바꾸거나 음이 있는 파트를 연주하지 않게 하면 `FINALIZED`로 거절하고, `change_finalized: true`면 음은 그대로 두고 바꾼다(아래 "마무리한 악보 고치기"). 한도 초과가 생기거나 늘면 `OVER_LIMIT`(기준은 `rank`) | `{"track": 1, "program": 18, "song_rule": "song_included"}` |
| `track_list` | 트랙 요약 목록. `sounding_range`는 실제 음역(예 `C4–G5`, 세기 0·무음·타악기 제외, 없으면 `null`) | `{}` |
| `track_delete` | 트랙 하나를 지운다(0.8.0). 뒤 트랙 번호가 당겨지고 트랙별 `song_rule`·compare 매핑도 따라 바뀐다(`renumbered`, `mapping_after`). 자동 스냅샷(`restore`가 악보·트랙별 `song_rule`·매핑을 함께 되돌림) | `{"track": 3}` |
| `track_import_mml` | `MML@멜로디,화음1,화음2[,노래];` 글(자브키엘 악보집은 `sheets`, 글 파일은 `in_mml`)로 트랙을 더한다. MabiIcco 자신의 해석기, 글의 `t`는 악보 전역 템포로. 아래 "MML 글 가져오기" | `{"mml": "MML@t90o5l4cdef,o4l2ce,o3l1c;", "program": 21, "name": "피아노"}`, `{"sheets": ["MML@v10o5l16cdef,o3l4c;", "MML@gab>c,eg;"], "program": 20, "insert_at": 2}` |
| `instruments` | 악기 목록과 음역, 악기마다 들리는 음(`sounding`)·들리는 음역(`sounding_range`). 처음엔 음원(DLS)을 읽어 몇 초 걸림 | `{"type": "N"}` 또는 `{"dls": false}` |

**세기 규칙 `velocity_rule`**: `instruments`의 악기마다와 트랙 요약마다 `velocity_rule`·`velocity_max`. MabiIcco `InstType.convertVelocityMML2Midi` 그대로: 일반·드럼·노래·코러스·모바일 타악기(타입 N·D·V·C·M)는 `"x8"`(v를 15에서 자르고 ×8, v15 = MIDI 120, `velocity_max` 15), **타악기 P(스네어드럼·큰북·작은북·심벌즈 65–68, 핸드벨 69–76)와 실로폰 K(77)는 `"x11"`**(v를 11에서 자르고 ×11, v11 = 121, `velocity_max` 11), 타입 0은 `"none"`. 그래서 실로폰 v11 ≈ 일반 v15, v9 ≈ v12, v7 ≈ v10 — 실로폰을 리드보다 "3 낮게" 적어도 실제로는 같거나 더 크다. 세기는 MIDI 값으로 비교한다.

**드럼 키 표 `drum_keys`**: `instruments`의 드럼(27) 항목에만 `drum_keys`(15개, 키 순서)·`drum_level_rule`·`drum_level_reference`·`drum_in_game`. 키마다 `key`, `gm`(이 키로 옮기는 General MIDI 키), `id`(kick, low_tom, snare, rim, side_stick, ghost, mid_tom, high_tom, open_hat, pedal_hat, closed_hat, crash, crash_choke, ride, ride_cup), `class`(kick·tom·snare·hat·crash·ride), `name_en`·`name_ko`, `dls_name`(DLS 샘플 이름), `mml`(o2f 등), `level_db_vs_kick`(같은 세기에서 킥 41 대비 K-가중 400 ms 소리 크기, dB: 로우 탐 43 +2.2, 미들 탐 52 +1.3, 하이 탐 53 +0.4, 림샷 47 +0.2, 스네어 45 −0.2, 크래시 60 −4.6, 사이드 스틱 48 −7.8, 고스트 50 −8.6, 오픈 하이햇 55 −10.8, 페달 하이햇 57 −13.1, 닫힌 하이햇 59 −14.0, 라이드 64 −16.8, 크래시 초크 62·라이드 컵 65는 `null` = 재지 않음), `peak_dbfs_v12`·`k400_db_v12`(v12 한 타 측정값), `suggested_vel`(킥 0·스네어 −2·탐 −3 dB 등을 목표로 한 보정 세기), `in_game_note`. 세기 v의 크기는 `level_db_vs_kick + 40·log10(v/12)`(v6 → v12 +12 dB, v12 → v15 +3.9 dB, 20·log이 아님). 하이햇·라이드는 v15로도 킥보다 10 dB 넘게 작다. **킥 41은 인게임에서 v15로도 작다**(게임 믹스·스피커가 30–120 Hz를 거의 내지 않음): 로우 탐 43(v9, 1·3박)이나 고스트 50을 겹친다. 우리 관례: 59 = 닫힌 하이햇(다른 사람식), 57 = 페달 하이햇(DLS 이름은 반대로 FootHihat·ClosedHihat). 표는 한 파일 `src-bridge/mabibridge/engine/drum27_keys.json`(jar에 들어감)에서만 읽고, mabi-ear `stem_drum_hits`도 같은 파일을 쓴다.

**트랙 요약**(`track_add`의 `summary`, `track_set`, `track_list`, `project_info.tracks`)에 필드 `sounding`(트랙 악기의 짧은 요약: `"+1옥타브"`, `"+2옥타브"`, `"적은 대로"`, `"구간별"`, `"고정음 C4"`, `"음높이 없음"`, `"효과음"`, `"미확인(적은 대로 가정)"`)과 `song_sounding`(노래 악기가 있으면 그 요약, 없으면 `null`).

**`instruments`의 악기마다**: `sounding` = `{kind, offset_semitones, summary, regions[{from, to, offset, timbre}], silent[{from, to}], fixed_pitch, fixed_name, verified, detail}`(`kind`: `offset`·`regions`·`fixed`·`unpitched`·`sfx`·`unknown`; `from`·`to`는 적은 음, `null`은 열린 끝), `sounding_range` = 연주 가능한 적은 음역(`range`)을 들리는 음으로 옮긴 범위의 목록 `[{timbre, written_low, written_high, low, high, low_name, high_name}]`(구간 악기는 세트마다 하나, 음높이 없는 악기(`kind` `unpitched`·`sfx`)는 빈 목록). 음역을 모르는 악기(`range`가 null — DLS에 없는 30–34 "10th" 악기 등)는 들리는 음 규칙은 있으므로 **끝값이 모두 null인 항목 하나**(`[{timbre: "default", written_low: null, written_high: null, low: null, high: null, low_name: null, high_name: null}]`)가 나온다. 빈 목록은 "음높이 없음", null 항목은 "음역 모름"으로 읽는다. 응답 끝에 `sounding_source`(표의 출처).

## 참조 MIDI

| 도구 | 설명 | 입력 예 |
|---|---|---|
| `reference_load` | 참고용 MIDI 또는 MusicXML(`.musicxml`·`.xml`·압축 `.mxl`, 0.8.0)을 연다. 깨진 MIDI면 트랙·오프셋을 알려 줌. MusicXML은 아래 "악보에서 참조 만들기" | `{"path": "C:\\music\\reference.mid"}`, `{"path": "C:\\omr\\duet.mxl", "manifest_path": "C:\\omr\\fix.json"}` |
| `omr_pdf` | 악보 PDF를 사용자가 설치한 Audiveris로 MusicXML로 바꾼다(0.8.0). 쪽이 너무 크거나 오선 간격이 좁아 빠지면 해상도를 로그에서 계산해 다시 돌린다(`resolution`). 로그의 경고·쪽마다 걸린 시간·`cause`(왜 그렇게 됐나)·`next`(이어서 부를 `reference_load` 인자). TAB·타악기뿐이면 `nothing_usable`·`cause: tab_or_percussion` | `{"pdf": "C:\\scores\\duet.pdf"}` |
| `reference_info` | 연 참조의 요약(다시 읽지 않음). 트랙마다 `melody_score`·`components`·`melody_rank`·`role_guess`(아래 "참조 힌트") | `{}` |
| `reference_notes` | 참조 음표를 마디 범위로(기본 최대 400개, 넘으면 `truncated`). `out_json` 파일은 `score_put_notes`의 `in_json`에 그대로 들어감. 음마다 `pedal_end`·`pedal`, 박마다 `grid_hints`(선택 `triplet_ratio`·`straight_tol`) | `{"tracks": [1, 2], "from_measure": 27, "to_measure": 34, "max": 400}`, `{"tracks": [14], "from_measure": 27, "to_measure": 34, "triplet_ratio": 0.6}` |
| `reference_chords` | 박마다 울리는 음이름 집합(드럼 제외). `grid_hints` | `{"from_measure": 27, "to_measure": 34}` |
| `reference_voice_draft` | 참조 트랙들의 음을 1–3성부(멜로디·화음1·화음2) 초안으로 나눈다(읽기만). `out_json` 파일은 `score_replace_range`의 `in_json`에 `pitch_mode: "sounding"`으로 그대로 들어감. 드럼 트랙만 주면 드럼 모드(아래) | `{"tracks": [18, 19], "from_measure": 27, "to_measure": 34, "voices": 3}` |
| `reference_regrid` | 음(과 다른 이벤트)을 벽시계 시각에서 고정 격자로 다시 놓고 템포 지도를 버린다. 원본은 남음, `reset: true`로 되돌림 | `{"bpm": 100, "first_downbeat_sec": 0.608, "offset_sec": 0.306}`, `{"reset": true}` |
| `reference_cleanup` | 참조 트랙 하나 정리(양자화 → 옥타브 접기 → 중복·겹침 → 윗줄 또는 성부 수 → 짧은 음). `dry_run` | `{"track": 2, "quantize": 16, "max_polyphony": 1, "min_length_ticks": 12, "fold_to_range": [28, 55]}` |

**MIDI를 읽는 규칙**(`reference_load`·`reference_info`):

- **형식 0 파일의 트랙 번호**: 트랙 하나에 여러 채널의 음이 섞인 형식 0 파일은 채널마다 트랙 하나로 나눠 읽는다(채널 번호 순, 이름 `Channel N`). `split_by_channel`(채널 번호 목록)과 경고가 어느 트랙이 어느 채널인지 알려 준다. 이런 파일을 트랙 하나로 보고 만든 비교 매핑은 번호가 맞지 않으므로 `compare_suggest_mapping`으로 다시 만든다.
- 같은 틱에서 다음 음의 켜짐이 앞 음의 꺼짐보다 먼저 적힌 파일은 그 꺼짐을 앞 음의 끝으로 읽고 `warnings.note_offs_after_note_on`에 개수를 적는다.
- `initial_bpm`은 틱 0의 마지막 템포다. 같은 틱의 뒤 템포에 덮여 적용되지 않는 항목에는 `tempos[].overridden: true`가 붙는다. `seconds`는 모든 트랙의 템포 이벤트로 계산한다.
- 마디선에서 6틱 미만으로 벗어난 박자 바꿈은 그 마디의 박자로 읽고 벗어난 틱을 경고에 적는다(`src_tick`은 파일의 값).
- 드럼과 다른 채널의 음이 한 트랙에 섞이면 `drum: true`는 그대로 두고, 역할과 멜로디 점수는 음높이 있는 음으로 매긴다(`pitched_note_count`와 경고).

### 참조 MIDI 다시 놓기·정리

AI 전사 MIDI는 마디마다 템포 이벤트가 있어도 오디오를 따르지 않는 일이 많다(곡은 고정 템포인데 MIDI 템포 지도는 몇 % 흔들림). 그러면 MIDI 마디·박 위치가 오디오 격자에서 1–2 16분 흔들린다. `reference_regrid`는 음마다 **MIDI 자신의 템포 지도로 잰 초** `sec = secondsAt(srcTick) + offset_sec`(오디오 시각 = MIDI 시각 + `offset_sec`)를 고정 격자 `tick = tick0 + (sec − first_downbeat_sec) / (60/bpm) × 96`에 놓는다(`tick0` = `measure_offset` 마디의 시작 틱). 음 끝도 같은 식. 시작이 0틱보다 6틱 넘게 앞인 음은 버리고(`dropped_before_start`), 그 사이면 0틱(`snapped_to_zero`). 음 아닌 이벤트(트랙 이름·프로그램·CC·포트·조표·마커)도 같은 식으로 옮기고(앞이면 0틱), 템포·박자는 `bpm`·`time_signature` 하나로 바꾼다. 결과는 4분음표 = 96틱 SMF로 다시 써서 다시 읽은 참조이므로 `reference_notes`·`reference_chords`·`reference_voice_draft`·`compare`가 그대로 쓴다(다시 읽을 때 MabiIcco 가져오기 규칙대로 6틱에 반올림). 양자화는 하지 않는다.

- 인자: `bpm`(20–400)·`first_downbeat_sec`(필수, reset이 아니면), `time_signature`("4/4"), `measure_offset`(1), `offset_sec`(0, −60에서 60; 렌더-원곡 정렬로 잰 MIDI 대비 오디오 늦음), `source`("wallclock"만), `reset`(true면 원본으로, 다른 인자 금지). 숫자는 JSON 수만(`"100"`은 `BAD_ARGUMENT`).
- 언제나 **원본에서** 다시 만든다(앞서 한 `reference_cleanup`은 버리고 `discarded_cleanups`로 알림). 원본 바이트는 서버 상태에 남고 `reference_load`가 새 파일을 열 때만 바뀐다.
- 응답: `regridded`, `params`, `notes_in`·`notes_written`·`dropped_before_start`·`dropped_zero_length`(뺀 길이 0 음)·`snapped_to_zero`·`overlaps_trimmed`(같은 트랙·채널·음높이가 겹치면 앞 음을 자름), `source_tempo_events`, `source_measure_count`, `measure_count`, `tracks[{number, name, note_count, drum}]`, `stats`, `text`.
- `stats`(틱, 4분 = 96): `onset_offset_from_16th`(음 시작의 가장 가까운 16분까지 거리 — `before_own_grid`는 MIDI 자기 격자 `srcTick×96/해상도`, `after_fixed_grid`는 새 격자, 둘 다 6틱 반올림 전, 중앙값·p90·최대, `within_6_ticks_pct_before/after`, 트랙별 `tracks[]`), `note_position_shift`(음마다 새 위치 − 자기 위치; `constant_shift_ticks` = 중앙값, `wander_before` = 그 차에서 중앙값을 뺀 흔들림), `barline_wander`(원본 마디 시작을 새 격자에 놓았을 때 자기 자리와의 차의 흔들림: `wander_before` 중앙값·p90·최대, `wander_before_sixteenths_max`; 다시 놓은 뒤는 마디줄이 고정 격자 그 자체라 `wander_after` 0).

`reference_cleanup`: `track`(필수) 한 트랙의 음만 바꾼 새 참조(다른 트랙·이벤트 그대로). 파일의 해상도를 유지하고, 96 격자를 담지 못하는 해상도면 담을 수 있는 가장 작은 배수로 올린다(32767을 넘으면 그대로). `quantize`가 없으면 그 트랙의 틱도 그대로다. 길이 0 음은 먼저 뺀다(`zero_length_dropped`). 순서 (1) `quantize` 16|32: 시작·끝을 가장 가까운 칸(24|12틱), 끝이 시작 이하면 한 칸 (2) `fold_to_range` [lo, hi](11 이상 차이): 밖의 음을 옥타브씩 안으로 (3) 같은 채널·음높이: 시작 차 ≤ `dedupe_ticks`(기본 0)면 하나로(끝은 긴 쪽, 세기는 큰 쪽), 겹치면 앞 음 끝을 뒤 음 시작으로 (4) `top_line: true`(시작 묶음마다 가장 높은 음, 더 높은 음이 울리는 동안 시작하는 낮은 음은 버림, 다음 줄 음에서 앞 음을 자름) 또는 `max_polyphony` N(1–16, 시작 틱마다 울리는 음이 N개를 넘으면 높은 N개만 — 넘친 새 음은 버리고 이어지던 음은 그 틱에서 자름; 다음 시작에 6틱보다 짧게 걸친 음은 한도를 넘을 때만 넘친 수만큼 낮은 음부터 자름; `top_line`과 함께 쓰면 `BAD_ARGUMENT`) (5) `min_length_ticks`(기본 0)보다 짧은 음 버림. `dry_run: true`면 수만 세고 바꾸지 않는다. 응답 `counts{notes_before, zero_length_dropped, quantized_changed, folded, duplicates_merged, overlaps_trimmed, top_line_dropped/truncated 또는 polyphony_dropped/truncated, too_short_dropped, notes_after}`, `max_simultaneous_before/after`(파일의 틱으로 셈, 몇 틱 겹친 이음도 두 음), `options`, `applied`, `derived`. 정리는 지금 참조(다시 놓은 것이든 원본이든)에 쌓이고 `derived.cleanups`에 차례로 기록된다.

`reference_load`·`reference_info`의 `derived`: `regridded`, `regrid`(값과 개수, 아니면 null), `cleanups[]`, `raw_kept`, `raw{file, resolution, split_by_channel(채널로 나눠 읽었을 때만), tempo_events, measure_count, seconds, restore}`.

## 악보에서 참조 만들기 — MusicXML과 PDF (0.8.0)

악보 PDF는 `omr_pdf`로 MusicXML을 만들고, `reference_load`로 열어 의심 마디 목록을 받은 뒤, 눈이 있는 모델에게 그 마디와 음자리표·8va 선만 물어 바로잡기 목록(manifest)으로 다시 연다. 그다음은 MIDI 참조와 똑같다(`reference_notes`·`reference_voice_draft`·`compare`). 악보 프로그램이 내보낸 MusicXML은 바로 `reference_load`로 연다.

**잰 정확도**(깨끗한 벡터 PDF 한 곡, 피아노 2대 23쪽, 악보 139마디(정답으로 쓴 사람이 만든 MIDI는 138마디), 그 MIDI와 음 시작·음높이 F1): Audiveris 결과 그대로 0.915, 이 브리지의 OMR 규칙으로 읽으면 0.925, 눈으로 읽은 바로잡기 목록을 더하면 0.986. 보표 24개 밴드 총보 10쪽(72마디, 음높이 있는 보표 19개): 그대로 0.730, 눈으로 읽은 음자리표를 더하면 0.819, 박자와 마디 되풀이 표시(`time`·`repeat`)까지 0.853. Audiveris는 TAB(줄 악보)과 드럼 보표를 읽지 못하고, 스캔한 종이 악보는 재지 않았다.

### 순서

1. `omr_pdf {"pdf": "<악보.pdf>"}` — 피아노 2대 23쪽 약 5분(쪽마다 11–26초), 보표 24개짜리 밴드 총보 10쪽 약 7분(546 DPI로 쪽마다 약 25초 + 빔 재실행). 해상도는 스스로 고른다(아래 "해상도"). `status`가 `ok`가 아니면 `cause`를 본다: `tab_or_percussion`이면 같은 곡의 MIDI·Guitar Pro·MusicXML을 구해야 하고, `resolution_unworkable`이면 `resolution`의 쪽마다 수치와 `suggested_dpi`를 본다. Audiveris 위치는 서버 환경 변수 `AUDIVERIS_APP`(또는 기본 설치 폴더 `%ProgramFiles%\Audiveris`)로만 정한다.
2. `reference_load`에 응답의 `next`를 그대로 준다. Audiveris 로그(같은 폴더의 `<이름>-<시각>.log`)도 함께 읽는다. 응답 `musicxml.tracks`가 참조 트랙 ↔ 파트·보표 대응이고, `musicxml.suspicious`가 그림에서 확인할 마디다.
3. 눈이 있는 모델에게 **보표 묶음(시스템)마다** 묻는다. 쪽을 150 dpi쯤으로 잘라 한 묶음씩 보여 주는 것이 좋다.
   - 보표마다 음자리표와 그 위아래의 작은 8·15
   - 8va·8vb·15ma 선이 어느 보표에서 몇 마디부터 몇 마디까지인지
   - 박자·조표가 바뀌는 마디
   - 마디 되풀이 표시(앞 마디를 되풀이하라는 빗금 표시 — 인식은 빈 마디로 읽는다)와 원본 마디
   - 그다음 `suspicious` 마디와 온음표 화음
4. 대답으로 manifest JSON을 쓴다(아래 형식). 음자리표는 곡 전체를 보표마다 구간으로 적고, 8va 선은 본 것을 모두 적는다.
5. `reference_load`를 `manifest_path`(또는 `manifest`)와 함께 다시 부른다. `suspicious[].manifest`에 바로잡기가 닿은 마디가 표시되므로 남은 마디만 다시 보면 된다. 음 하나가 틀렸으면 `notes`로 고친다. `partial_tie` 마디는 설명 끝에 붙여 넣을 `tie` 항목이 있다(그림에서 붙임줄이 정말 있는지 보고 넣는다). 짧은 응답에 보이지 않는 마디는 `suspicious_where`에서 번호를 보고 `out_json`으로 받는다.

### 읽는 규칙

- 파트·보표마다 참조 트랙 하나다. 이름은 `<파트 이름> (<파트 id> staff <n>)`.
- 길이는 `divisions`로 정확히 옮긴다(셋잇단도 실제 길이). 붙임줄은 한 음으로, 꾸밈음과 작은 음표는 빼고 센다(`skipped`). 스타카토를 줄이거나 아르페지오를 굴리지 않는다. 음높이 없는 타악기 음은 파트가 MIDI 드럼 키를 적었을 때만 10번 채널로 넣고(타악기 음뿐이면 드럼 참조로 열고 `warnings`에 적음), TAB 보표는 적힌 음높이를 쓴다. 마디 중간의 `<transpose>`는 적힌 자리부터 적용한다. `<transpose>`의 `<double/>`(옥타브 겹침)은 넣지 않고 `warnings`에 적는다. `<divisions>` 전에 길이가 나오면 기본값 1로 읽고 `warnings`와 `divisions_missing`에 적는다. 도돌이표 펼치기는 (마디 수 × 20 + 100)마디에서 멈추고 `repeats.stopped_at_cap`과 `warnings`에 적는다.
- 크기 한도: `.musicxml`·`.xml`·`.mxl` 파일 32 MB, `.mxl` 안 악보 32 MB·`container.xml` 1 MB·푼 크기 합계 64 MB·항목 1000개. `.mxl`에서는 `container.xml`과 그것이 가리키는 악보(없으면 META-INF 밖 첫 `.musicxml`·`.xml`)만 읽는다. XML은 요소 깊이 256까지, 바깥 DTD·엔터티는 읽지 않는다. 넘으면 `REFERENCE_LOAD_FAILED`에 한도를 적는다.
- 출처는 파일의 encoding software로 알아본다(`source: auto`, `omr`, `notation`).
- **악보 프로그램 파일**: 도돌이표와 번호 괄호를 모두 펼친다. 괄호는 몇 번까지 있어도 따라가고("1, 2" / "3", "1-3" / "4"), 연주 횟수는 가장 큰 괄호 번호와 `times` 중 큰 쪽이다. `|:` 없이 나온 뒤 `:|`는 마지막 괄호 다음 마디로 돌아가고, 되돌아간 마디는 처음의 템포와 조로 돌아간다. 번호나 끝 표시가 없는 괄호, 나올 차례가 없는 번호, 괄호와 맞지 않는 `times`, 괄호 안의 도돌이표, 앞 `|:`이 닫히기 전에 나온 `|:`(바깥 도돌이표는 펼치지 않음)는 마디 번호와 함께 `warnings`에 적는다. 적힌 음높이(`<pitch>` + `<transpose>`)를 그대로 쓴다. 8va 표시와 음자리표의 작은 8은 보이는 모양일 뿐이라 쓰지 않는다. 마디 길이는 가장 긴 성부.
- **악보 인식(OMR) 파일**:
  - 1·2번 괄호는 무시한다. 페달 선을 괄호로 잘못 읽는 일이 많다(시험한 곡에서 11개). 도돌이표는 앞뒤 짝이 맞을 때만 펼친다. 진짜 괄호가 있으면 `repeats: "unroll"`(위 악보 프로그램 파일과 같은 규칙).
  - 모든 성부가 같은 길이면 박자표와 달라도 그 길이로 둔다(2/4 마디가 4/4로 읽혀도 그대로 맞음). 성부끼리 엇갈리는 마디만 박자표 길이로 자르거나 채운다. 쉼표뿐인 성부는 그 마디 길이를 따른다.
  - 8va·8vb 표시는 멈춤 표시가 없으면 그 마디 끝까지 적용한다. Audiveris는 표시만 남기고 음높이를 바꾸지 않기 때문이다.
  - 음자리표의 작은 8(`<clef-octave-change>`)은 다시 적용하지 않는다. MusicXML 규칙대로 Audiveris 5.11도 작은 8을 읽었으면 `<pitch>`에 이미 낮춘 음높이를 적는다(밴드 총보에서 Audiveris가 작은 8을 읽은 기타 보표 둘(II·IV)에서 확인: 적용하면 한 옥타브 낮아 F1 0, 그대로 두면 0.92·0.94. 작은 8을 놓친 나머지 둘은 manifest `clef`로 고친다). Audiveris가 아닌 인식 프로그램의 파일에 작은 8이 붙은 음자리표가 있으면, 그 프로그램이 8을 음높이에 넣었는지는 확인되지 않았다는 경고와 함께 `clef_octave: "apply"`를 알린다. 읽지 못한 8(보통의 음자리표로 읽힘)은 manifest `clef`로 고친다.
  - 로그가 "no recognized header clef"라고 한 보표는 그 묶음 동안 높은음자리표로 읽힌 것으로 본다(Audiveris가 그렇게 계산한다). 그래서 manifest의 `clef`가 그 마디들도 맞게 다시 계산한다.
- 선택 인자: `repeats`(auto·unroll·ignore), `ottava`(auto·apply·ignore), `clef_octave`(auto = ignore·apply·ignore; `apply`는 작은 8 없이 음높이를 적은 파일에만), `measure_lengths`(auto·agreement·content·time_signature), `omr_log`, `out_midi`(바꾼 MIDI 저장)·`overwrite`.

### 응답 `musicxml`

`format`(mxl·musicxml), `entry`(.mxl 안 악보 파일), `source`(software·detected·used), `options`, `ppq`, `tracks[{track, part, part_name, staff, type(pitched·tab·percussion), notes, lowest, highest, measures_with_notes, first_measure, last_measure, skipped, fixed}]`, `measures{in_file, played, order, labels, length_changes}`, `repeats{unrolled_jumps, endings_ignored, repeats_ignored, jumps_not_followed, stopped_at_cap, not_played(한 번도 연주되지 않는 마디, 있을 때만)}`, `pitch_fixes`, `omr_log{omr_log, log_parsed, omr_log_note, clef_not_recognised[{page, page_staff, track, measures}], beam_guess_pages}`, `manifest{applied, file_ottava_marks_replaced}`, `suspicious[{measure, tracks, reasons, details, manifest}]`, `totals`, `warnings`, `divisions_missing`(있을 때만). `log_parsed: false`면 로그를 쪽마다 나누지 못한 것이라 머리 음자리표 경고가 비어 있어도 "없음"이 아니라 "모름"이다. D.C.·D.S.·Coda는 따라가지 않고 `jumps_not_followed`에 적는다.

의심 마디의 이유: `duration_mismatch`(모든 성부가 같은데 박자표와 다른 길이), `voice_disagreement`(성부 길이가 엇갈려 맞춤), `clef_not_recognised`(로그가 머리 음자리표를 못 읽었다고 함, 또는 음자리표가 없음), `ottava_present`(8va 표시가 있음 — 범위가 맞는지 확인), `empty_between_full`(앞뒤 마디에는 음이 있는데 빔), `register_jump`(마디의 음역 가운데가 앞뒤 마디보다 15반음 넘게 다름), `partial_tie`(OMR만: 한 보표·한 성부의 화음에서 붙임줄을 일부 음만 읽어, 한 음이 짧은 음 + 같은 높이의 음으로 나뉘었는데 같은 화음의 다른 음은 그 자리를 하나로 이어 울림 — 설명에 박·음이름·이어진 음과 `tie` 항목, manifest `repeat`로 채운 마디면 항목 대신 고칠 원본 마디. 화음 음이 모두 붙임줄을 잃었거나 화음이 아닌 한 줄 선율은 짝이 없어 잡지 못한다. 다시 치는 음이 이어진 음 아래에서 정말 있는 경우는 헛경보가 된다). 옥타브만 틀린 마디는 이 검사들로 거의 잡히지 않는다. 그래서 3번의 질문이 필요하다.

### manifest 형식

마디는 파일 순서로 1부터(`from`·`to` 또는 `measure`), 트랙은 `musicxml.tracks`의 `track` 번호(또는 `part` + `staff`).

```json
{
  "clef":   [{"track": 2, "from": 1, "to": 25, "clef": "bass8vb"}, {"track": 2, "from": 26, "to": 55, "clef": "bass"}],
  "ottava": [{"track": 3, "from": 89, "to": 90, "shift": "8vb"}],
  "octave": [{"track": 4, "from": 86, "to": 97, "semitones": -12}],
  "time":   [{"measure": 106, "time": "2/4"}],
  "drop":   [{"measure": 139}],
  "rest":   [{"track": 1, "measure": 13}],
  "notes":  [{"track": 1, "measure": 13, "pitch": "A4", "beat": 1, "to": "A3"}],
  "tie":    [{"track": 2, "measure": 4, "pitch": "A4", "beat": 2.5}],
  "repeat": [{"track": 2, "from": 33, "to": 36, "source_from": 29}, {"track": 22, "from": 43, "to": 46, "source_from": 39}],
  "comment": "메모"
}
```

- `clef`: 그 마디들의 실제 음자리표. `treble`·`bass`·`alto`·`tenor`, 작은 8·15는 뒤에 `8vb`·`8va`·`15mb`·`15ma`. 파일이 계산에 쓴 음자리표(그 작은 8 포함)에서 오선 위 자리를 다시 읽고, 조표와 마디 안 임시표를 다시 적용한다(붙임줄로 다음 마디나 뒤 괄호까지 이어진 임시표, 꾸밈음과 작은 음표에 붙은 임시표 포함). 그래서 인식이 작은 8을 읽었든 못 읽었든 같은 음높이가 나온다 — 보이는 그대로 적으면 된다.
- `ottava`: 8va·8vb·15ma·15mb 선. 이 목록이 있으면 파일의 8va 표시는 모두 버리고 이것만 쓴다(`file_ottava_marks_replaced`가 둘을 맞대어 보여 줌).
- `octave`: 그냥 ±12·±24반음 옮기기. `time`: 그 마디의 실제 박자. `drop`: 모든 트랙에서 마디를 뺌. `rest`: 음을 비움(`track`을 빼면 모든 트랙). `notes`: 다른 바로잡기를 한 뒤 보이는 음높이 `pitch`를 `to`로(`beat`는 4분음표 단위로 1부터, 빼면 그 마디의 그 음 모두). `notes` 항목은 모두 `notes`를 적용하기 전 음높이에 맞춰 찾고 한꺼번에 바꾼다(D5→E5와 E5→G5를 함께 적어도 이어 바뀌지 않음). `tie`: 다른 바로잡기를 모두 한 뒤(`notes` 포함) 그 마디(`beat`)에서 시작하는 `pitch` 음을, 그 음이 끝나는 곳에서 시작하는 같은 높이의 다음 음과 하나로 잇는다(`partial_tie`를 고칠 때; 세 조각이면 항목 둘). 그런 음이나 다음 음이 없거나, 다음 음이 도돌이표로 되돌아간 뒤에만 있거나, 두 항목이 같은 음을 이으면 거절.
- `repeat`: 마디 되풀이 표시. 대상 마디 `from`–`to`를 원본 마디 `source_from`부터 같은 수의 마디 음으로 채운다(대상이 여러 번 연주되면 매번; 원본은 처음 연주 때의 음). 원본의 음은 다른 바로잡기를 모두 한 뒤(`clef`·`ottava`·`octave`·`notes`·`tie`)의 음이다. `source_track`을 주면 다른 트랙에서, `semitones`(−48에서 48, 기본 0)만큼 옮겨서 가져온다(서로 겹쳐 적은 보표). 원본 마지막 마디를 넘어 이어지는 음은 대상 끝에서 자른다. 이어진 되풀이(47–50이 43–46을, 43–46이 39–42를 되풀이)는 원본을 먼저 채운 뒤 차례로 푼다. 거절: 순환, 같은 트랙에서 원본과 대상이 겹침, 두 항목이 한 마디를 채움, 대상 마디에 `rest`·`notes`·`tie`가 있음(원본 마디를 고칠 것), 원본이나 대상 마디를 `drop`함, 원본과 대상 마디 길이가 다름(인식이 길이를 잘못 읽은 마디는 `time`으로 맞춘다 — 밴드 총보에서 4/4인 29·34·50마디가 8·5·4.5박으로 읽혔다), 보표 종류(음높이·타악기)가 다름. 대상 마디의 `clef`·`ottava`·`octave`는 효과가 없다(음이 원본으로 바뀜). `manifest.applied.repeat`(채운 보표·마디 수), `pitch_fixes.manifest_repeat_notes`, 항목마다 한 줄인 `pitch_fixes.manifest_repeat_entries`(`entry`, `track`, `measures`, `source_track`, `source_measures`, `notes`). 원본에 음이 없어 대상을 비운 항목(TAB 보표, `rest`로 지운 원본 등)은 `warnings`에 `manifest repeat[<번호>]` 한 줄로 알린다.
- 겹침 규칙: 같은 종류의 항목이 같은 트랙·마디에서 겹치면 거절한다(`clef`·`ottava`·`octave`·`rest` — 트랙 `rest`와 모든 트랙 `rest`도 겹침, `time`·`drop`은 같은 마디, `notes`는 같은 음을 바꾸는 두 항목). 다른 종류는 더해진다(`clef` → `ottava` → `octave`). `drop`한 마디에 적힌 `tie`·`repeat`는 거절하고, 다른 항목은 효과가 없다. `manifest`와 `manifest_path`를 함께 주면 합쳐서 같은 규칙으로 본다(문제 메시지에 어느 쪽인지 붙음).
- 없는 트랙·마디·음을 적거나 형식이 틀리거나 겹치면 통째로 `MANIFEST_REJECTED`(`details.problems`에 고칠 것 목록). 이전 참조는 그대로다. JSON 파일이 깨졌으면 위치(줄·칸)만 적는다.

### `omr_pdf`

입력: `pdf`(필수, `.pdf`·`.png`·`.jpg`·`.tif`, 읽기만), `out_dir`(생략하면 `<출력 폴더>/omr/<이름>-<시각>`, 보호 폴더 안이면 `PROTECTED_PATH`, 비어 있지 않으면 `FILE_EXISTS` — `overwrite: true`), `beam_retry`(기본 true), `options`(Audiveris `-option` 값 `"key=value"`, 32개까지), `sheets`(`"1-3 5"`, 1부터), `timeout_seconds`(기본 1800).

- **실행하는 프로그램은 도구 인자가 고르지 못한다.** 도구 인자는 AI가 웹 페이지·PDF·파일 이름에서 옮겨 온 글일 수 있으므로 믿지 않고, 서버 환경(사용자가 서버를 등록할 때 적는 값)과 사용자가 설치한 프로그램만 믿는다. 그래서:
  - Audiveris 위치는 서버 환경 변수 `AUDIVERIS_APP`(설치 폴더나 그 안의 `Audiveris.exe`), 없으면 기본 설치 폴더 `%ProgramFiles%\Audiveris`로만 정한다. 예전의 `audiveris` 인자는 없앴다(주면 `BAD_ARGUMENT`와 이 안내).
  - 그 값도 검사한다. 실행하는 파일은 실제 경로(링크·정션·짧은 이름·끝의 점이나 빈칸을 풀어 본 경로)가 적힌 경로와 같고, 이름이 `Audiveris.exe`이고, Windows 폴더 밖에 있고, 옆에 jpackage 설치 모양(`app\Audiveris.cfg`의 주 클래스 `Audiveris`와 `app\audiveris.jar`, `runtime\release`)이 있을 때만 쓴다. 아니면 `AUDIVERIS_NOT_FOUND`와 어느 규칙에 걸렸는지. `.bat`·`.cmd`·`cmd.exe` 같은 다른 프로그램은 실행하지 않는다.
  - 명령은 셸을 거치지 않는 인자 목록이다: `<Audiveris.exe> -batch -export -output <절대 경로> [-option k=v]... [-sheets n...] -- <입력 사본의 절대 경로>`. 입력 경로는 언제나 절대 경로이고 `--` 뒤에 오므로 `-`·`@`로 시작하는 스위치로 읽히지 않는다.
  - `_audiveris_home`은 호출마다 새로 만들고 Audiveris를 그 안에서 돌린 뒤(작업 폴더) 끝나면 링크를 따라가지 않고 지운다(0.8.0). 이름은 호출마다 새 임의 이름 `_audiveris_home-<12자리 16진수>`이고 원자적으로 만들므로, 출력 폴더에 이미 있던 폴더나 링크일 수 없다. 출력 폴더에 이미 있는 다른 `_audiveris_home*`(끊긴 실행이 남긴 것, 또는 `overwrite: true`로 남이 채운 폴더를 가리킨 경우)은 읽지도 지우지도 않고 응답 `leftover_homes`·`leftover_homes_note`에 적는다. 그래서 끊긴 실행이 남긴 폴더가 다음 호출을 막지 않는다. 시간 한도, 취소된 호출(`notifications/cancelled`: 응답 없이 끝남), 클라이언트가 stdin을 닫을 때(MCP 종료: 응답 없이 끝나고, 그 뒤에 차례가 온 omr_pdf는 Audiveris를 띄우지 않음), 서버의 정상 종료 때는 Audiveris의 프로세스 트리를 모두 끝내고 작업 폴더를 지운다. 서버가 강제로 끝나면(클라이언트가 프로세스를 죽임) 호출마다 함께 띄운 작은 감시 프로세스(`mabibridge.musicxml.ChildWatch`, 서버와 같은 java.exe, 작업 폴더 `bridge\runtime`)가 서버가 없어진 것을 보고 Audiveris를 끝내고 그 호출의 작업 폴더를 지운다. Audiveris는 `out_dir` 자체를 작업 폴더로 쓰지 않는다(Windows는 작업 폴더에서 DLL을 찾고, JavaCPP의 상대 캐시 경로도 작업 폴더 기준이다).
  - Audiveris는 사용자 파일이 아니라 출력 폴더 안의 사본 `_audiveris_home\input\score.<확장자>`를 읽는다(끝나면 지움). 그래서 파일 이름은 Audiveris 명령줄·책 이름·로그 어디에도 닿지 않는다. 0.8.0 첫 판에서는 콘솔 코드 페이지 밖 글자(예: 대시 `–`)가 있는 이름이 `?`로 넘어가 1초 안에 실패했고, 로그 문구를 담은 이름이 빠진 쪽을 꾸며 냈다. 결과(`score.mxl`·`.omr`·`score-<시각>.log`)는 입력 이름의 영문·숫자 부분(없으면 `score`)으로 바꿔 둔다. 출력 폴더 경로에 이 PC의 콘솔 코드 페이지로 적을 수 없는 글자가 있으면 돌리기 전에 `BAD_PATH`(그 글자와 이유).
  - 로그는 Audiveris 자신의 메시지 첫머리만 사실로 읽는다("Loaded image #n WxH", "Too large image: …"(WARN 줄), WARN 줄 다음 줄의 " With a too low/high interline value of N pixels", "Staff#n no recognized header clef" 등). 경로가 든 INFO 줄의 글자는 사실로 읽지 않는다.
  - `options`는 Audiveris 상수만: key는 `org.audiveris.`로 시작하고 영문자·숫자·`. _ $`만, value는 숫자나 낱말(영문자·숫자와 `. _ - +`만 — `/`·`\`·`:`·빈칸·따옴표·`& | < > ^ % ! ; , =`·줄바꿈 없이). 서버 환경을 로그에 찍거나 실행 방식·폴더·GUI·플러그인을 바꾸는 상수는 거절한다: `org.audiveris.omr.Main.*`(`showEnvironment`·`showAllEnvironmentVariables` 등), 이름에 `environment`가 든 상수(`OmrExecutors.printEnvironment`), `org.audiveris.omr.sheet.BookManager.*`, `org.audiveris.omr.plugin.*`, `.ui.` 패키지. 어기면 몇 번째 항목인지 적어 `BAD_ARGUMENT`. 예: `org.audiveris.omr.sheet.ScaleBuilder.beamMinFraction=0.15`.
  - 이 검사는 하드 링크를 가려내지 못한다(자바로는 원본과 구별되지 않음). Audiveris 위치를 사용자만 정하므로 실제로는 사용자가 설치 폴더에 다른 프로그램을 넣어 두었을 때만 해당한다.
  - `AUDIVERIS_APP`은 사용자만 바꿀 수 있는 폴더를 가리켜야 한다. 이 검사는 설치 모양을 볼 뿐 진짜 Audiveris인지는 증명하지 못한다.
  - 출처를 모르는 PDF·그림은 Audiveris에 든 라이브러리(PDFBox, ImageIO, JBIG2, Tesseract)가 읽는다. 그런 파일을 다른 프로그램으로 여는 것과 같은 위험이 있다.
  - 서버 환경을 로그에 찍거나 실행 방식을 바꾸는 상수는 `options`로 줄 수 없다(위 `options` 줄).
- `overwrite: true`: 같은 이름의 결과(입력 이름의 영문·숫자 부분 `.mxl`·`.omr`·로그)는 새로 쓰고, 다른 파일은 지우지 않고 그대로 둔다. 응답은 이번 실행이 쓴 파일만 가리킨다(실행 전 폴더 목록과 비교).
- `sheets`의 쪽이 모두 파일에 없으면 `BAD_ARGUMENT`(파일의 쪽 수), 일부만 없으면 `sheets_missing`.

- Audiveris를 `-batch -export -output <폴더>`로 돌린다. Audiveris의 설정·로그·임시 파일과 JavaCPP가 푸는 Tesseract·Leptonica 네이티브 라이브러리(`javacpp\`)는 출력 폴더 안 `_audiveris_home`에만 쓰고 호출이 끝나면 그 폴더를 지운다(`%APPDATA%`·`%LOCALAPPDATA%`·`TEMP`·`TMP`를 그 폴더로 돌리고 `JAVA_TOOL_OPTIONS`에 `-Dorg.bytedeco.javacpp.cachedir`를 더함. 0.8.0 전에는 첫 실행이 사용자 프로필에 `.javacpp\cache`를 만들었다 — 시간 한도로 멈춘 실행도 실제 `%TEMP%`에 남기지 않음). PDF 옆에는 아무것도 쓰지 않는다.
- **해상도**: Audiveris는 PDF를 `org.audiveris.omr.image.ImageLoading.pdfResolution`(기본 300 DPI)으로 그리고, 그림이 `org.audiveris.omr.step.LoadStep.maxPixelCount`(기본 2천만 픽셀) 넘거나 오선 간격이 `ScaleBuilder.minInterline`(11px) 미만·`maxInterline`(100px) 초과면 그 쪽을 뺀다("Too large image: … pixels (vs … max)", "With a too low interline value of … pixels"). `omr_pdf`는 로그의 "Loaded image #n WxH"·오선 간격·한도로 쪽마다 DPI당 넓이와 오선 간격을 알아내, 오선 간격 약 20px(18–22)이 되고 픽셀 수는 한도의 95% 안인 해상도를 계산해 `dpi<n>/` 폴더에 다시 돌린다(최대 2번, 시간 예산 = `timeout_seconds`의 2배). 한 번 돌릴 때 모든 쪽에 같은 해상도이고(Audiveris가 책마다 값 하나를 받음), 쪽 크기가 다르면 알려진 모든 쪽에 맞는 값 — 가장 큰 쪽이 위 한도, 오선이 가장 좁은 쪽이 아래 한도 — 을 고른다. 둘을 함께 맞출 수 없으면 한도 안의 가장 높은 해상도로 돌리고 `resolution.plan`·`unworkable_pages`에 그렇게 적는다. 한 쪽이 요구하는 해상도를 다른 쪽이 허락하지 않으면 `resolution.pages_disagree: true`이고 `note`가 `sheets`로 쪽을 나눠 돌리라고 말한다. 이 도구의 최대 1200 DPI로도 모자라면(아주 작은 쪽 그림) `resolution.dpi_cap_reached: true`이고, 픽셀 한도를 올려도 소용없다고 말한다. `plan`은 무엇이 해상도를 막았는지(쪽의 픽셀 한도, Audiveris의 오선 간격 상한, 이 도구의 최대 해상도)를 그대로 적는다. 픽셀 한도는 올리지 않는다(메모리·시간이 픽셀 수에 비례; 사용자가 `options`로 `LoadStep.maxPixelCount`를 줄 수는 있다). `options`에 `pdfResolution`을 주면 그 값을 쓰고 바꾸지 않으며, 쪽이 빠졌으면 `resolution.suggested_dpi`를 준다. 그림 파일(.png 등)은 해상도를 바꿀 수 없어 다시 돌리지 않는다. 잰 것: 보표 24개 밴드 총보(작은 쪽, 300 DPI에서 오선 10px) → 546 DPI 한 번, 큰 쪽 오르간 악보(300 DPI에서 2억 1천만 픽셀) → 90 DPI 한 번.
- 로그에 "No reliable beam height found"가 있거나 박자와 길이가 다른 마디가 음 있는 마디의 10%를 넘으면 `beamMinFraction=0.15`로 한 번 더 돌려(`beam015/`, 해상도를 바꿨으면 그 해상도로 `dpi<n>-beam015/`) 음이 많은 쪽을 고른다. 얇은 빔의 보컬 보표에서 이 옵션이 F1을 0.54 → 0.85로 올렸다.
- 응답: `status`(`ok`·`nothing_usable`·`failed`), `cause`(ok이고 빠진 쪽이 없으면 없음; `resolution_unworkable`·`pages_dropped`(ok이지만 쪽이 빠짐)·`tab_or_percussion`·`no_staff_lines`·`timed_out`·`no_pages`(PDF에 쪽이 없음)·`input_unreadable`(Audiveris가 파일을 열거나 쪽 그림을 불러오지 못함: 손상·암호·너무 큰 쪽)·`export_failed`·`no_notes` — `note`가 원인에 맞는 다음 할 일을 말한다. 원인은 고른 실행 하나가 아니라 모든 실행을 보고 정한다: 어느 실행이든 쪽을 읽어 TAB·타악기 보표만 찾았으면 `tab_or_percussion`(다른 실행이 해상도 때문에 쪽을 뺐어도), 어느 실행이든 시간 한도에 걸렸으면 `timed_out`(`resolution.timed_out_dpi` — 해상도는 맞았고 시간이 모자랐다). 음이 없으면 가장 멀리 간 실행을 고른다: 빠진 쪽이 적고, MusicXML을 냈고, 시간 한도까지 읽던 것), `resolution{dpi, source(default·auto·caller), scope, pixel_limit, runs[{label, dpi, pages_dropped}], pages[{page, first_cause, first_value, interline_px, pixels, dropped_in_chosen, cause}](30쪽까지), plan, unworkable_pages, suggested_dpi, stopped}`(그림 파일이면 `applies: false`), `musicxml`, `chosen`, `omr_log`, `runs[{label, options, dpi, dpi_source, why, exit_code, timed_out, seconds, mxl, notes, tracks, measures, suspicious_measures, duration_flags, clef_not_recognised, pages_dropped[{page, cause, value, limit}], usable, reason 또는 warning}]`, `warnings{clef_not_recognised[{page, staff}], beam_guess_pages, export_error, errors}`, `page_seconds`, `log_parsed`(false면 `log_note`), `sheets_missing`(있을 때만), `total_seconds`, `next{path, omr_log}`, `note`/`reason`.
- 로그의 쪽 표시는 책 이름(사본 이름 `score`, 예전 로그는 입력 파일 이름 — 빈칸·한글·`#`·괄호가 있어도)으로 읽고, 한 쪽짜리 입력(그림 한 장)의 `#` 없는 표시도 1쪽으로 읽는다. 쪽을 알 수 없는 줄이 있으면 `log_parsed: false`와 이유.
- Audiveris가 없으면 `AUDIVERIS_NOT_FOUND`와 설치 안내 한 줄. Windows는 windowsConsole MSI를 관리자 권한 없이 `msiexec /a <msi> /qn TARGETDIR=<폴더>`로 풀어도 된다(그때 `AUDIVERIS_APP`은 `<폴더>` 또는 `<폴더>\Audiveris`).

## 참조 힌트 — 멜로디 점수·격자·페달·성부 초안

편곡을 시작할 때 손으로 하던 일(어느 참조 트랙이 멜로디인지, 셋잇단이 어디 있는지, 페달로 이어지는 음이 실제로 얼마나 울리는지, 빽빽한 화음을 세 파트로 어떻게 나눌지)을 돕는 **읽기 전용 힌트**다. 악보와 참조를 바꾸지 않는다. 모두 단순 규칙이고 근거 수치를 같이 돌려주므로, 그대로 믿지 말고 확인해서 쓴다.

**멜로디 점수(`reference_load`·`reference_info`의 트랙마다)**: `melody_score`(0–1, 셋째 자리 반올림), `components`(`height`·`monophony`·`coverage`·`name_keyword`, 모두 0–1), `melody_rank`(드럼이 아니고 음이 있는 트랙 중 순위, 1 = 가장 높음, 그 밖은 `null`), `role_guess`, `role_reason`(한국어 이유), `role_evidence`(`notes_used`, `top_line_notes`, `mean_pitch`, `top_line_mean_pitch`, `mean_len_beats`, `polyphony_ratio`, `mean_group_size`, `note_monophony`, `measures_with_notes`, `instrument`, `matched_keyword`). 응답 끝 `track_hints`에 `melody_ranking`(트랙 번호, 점수 순), `roles`(역할별 트랙 번호), `rule`(가중치·열쇠말·규칙 글).

- **맨 윗선**: 같은 원본 틱에 시작한 음 묶음마다 가장 높은 음 하나. 보컬 트랙에 3도 화음을 붙여 적은 곡도 멜로디 줄로 보려고 높이·단선율을 맨 윗선으로 잰다.
- `height` = (맨 윗선 평균 음 − 48) / 36, 0–1로 자름(48 = C3 → 0, 84 = C6 → 1). 참조 MIDI 음은 원래 들리는 음이다.
- `monophony` = 맨 윗선 음 중 맨 윗선의 다른 음과 겹치지 않는 음의 비율(1/32음표 = 원본 해상도/8 이하로 겹친 것은 겹침으로 안 봄). 모든 음 기준 값은 `role_evidence.note_monophony`(참고용).
- `coverage` = 곡 전체 마디 중 이 트랙 음이 하나라도 시작하는 마디의 비율.
- `name_keyword` = 트랙 이름이나 악기 이름(GM, 첫 음 시점 프로그램)에 열쇠말이 있으면 1. 어디에 있어도 되는 것: `vocal` `voice` `melody` `lead` `main` `female` `women` `woman` `singer` `soprano` `보컬` `멜로디` `노래` `ボーカル` `メロディ` `歌`. 낱말 전체가 같아야 하는 짧은 것: `vo` `vox` `men` `man` `male` `sing`(대소문자 무시).
- `melody_score` = 0.35 × height + 0.30 × monophony + 0.20 × coverage + 0.15 × name_keyword. 드럼 트랙과 울리는 음이 없는 트랙은 0. 길이 0 음(원본 길이 0틱, 실제로 울리지 않음)은 모든 계산에서 뺀다.

**역할 `role_guess`**(위에서부터 처음 맞는 것):

| 순서 | 역할 | 규칙 |
|---|---|---|
| 1 | `drums` | 드럼 채널(10)에서만 소리를 냄(다른 채널의 음도 섞여 있으면 그 음으로 아래 규칙을 본다) |
| 2 | `unknown` | 울리는 음이 없거나, 음이 있는 마디가 곡의 5%(최소 2마디)보다 적음 |
| 3 | `bass` | 평균 음 < 48(C3)이고 단선율 > 0.8 |
| 4 | `melody` | 남은 트랙 중 묶음 평균(`mean_group_size`, 같은 시각에 시작하는 음 수의 평균) < 2.5(멜로디 + 화성 한 줄까지, 3음 블록 화음은 아님)이고 `melody_score` 1위이며 0.5 이상. 한 트랙만 |
| 5 | `pad` | 시작점(서로 다른 시작 틱)의 절반 넘게 그 순간 2음 이상 울리고, 평균 길이 ≥ 1박(4분음표) |
| 6 | `chords` | 시작점의 절반 넘게 2음 이상 |
| 7 | `unknown` | 그 밖 |

쉬운 말로: 드럼은 드럼, 낮고 한 음씩이면 베이스, 남은 것 중 가장 높고·한 줄이고·곡 내내 나오고·이름이 노래 같은 트랙이 멜로디, 여러 음을 같이 길게 누르면 패드, 같이 짧게 치면 화음이다. 1위와 2위의 점수 차가 작으면 순위는 쉽게 바뀐다 — `melody_ranking` 상위 몇 개를 `reference_notes`로 직접 들여다볼 것.

**페달(`reference_notes`의 음마다)**: `pedal_end`(96틱 기준 울림 끝, 배타)와 `pedal`(페달 때문에 note-off보다 길게 울리면 true). 서스테인 페달(CC64)은 같은 (포트, 채널)의 음에 걸린다(어느 트랙이 보냈든). note-off **바로 전**(같은 틱의 페달 이벤트는 note-off 뒤로 봄) 페달 값이 64 이상이면, 울림은 note-off 뒤 첫 해제(값 < 64)와 같은 (포트, 채널)·같은 음의 다음 시작 중 이른 쪽에서 끝난다(해제가 없으면 곡 끝). 페달이 없으면 `pedal_end = tick + len`이고, 항상 `pedal_end ≥ tick + len`. 응답에 `pedal_notes`(페달로 늘어난 음 수). 페달 이벤트는 지금처럼 `warnings.dropped_events`의 `CC#64(서스테인)`로도 센다(악보로는 가져오지 않음).

**격자 힌트(`reference_notes`·`reference_chords`)**: 짧은 응답(기본)은 triplet 박만 `grid_triplet_beats`(48개까지)로, `detail: true`면 `grid_hints` = 범위의 박마다 `{measure, beat, pos, onsets, grid, straight_err, triplet_err}`. `onsets`는 그 박 안의 서로 다른 시작 시각 수(같은 시각의 화음은 하나). 오차는 시작들이 격자의 가장 가까운 점까지의 평균 거리(96틱 기준, 박 끝 = 다음 박 시작도 격자 점): `straight_err`는 1/4박 격자(4분음표 박이면 24틱), `triplet_err`는 1/3박 격자(32틱). **6틱 반올림 전의 정확한 값**(원본 틱 × 96 / 해상도)을 쓴다(반올림하면 셋잇단 32·64틱이 30·66틱이 되어 흐려진다). 판정: 시작이 없으면 `none`, `triplet_err < triplet_ratio × straight_err`이고 `straight_err > straight_tol`이면 `triplet`, 아니면 `straight`. 선택 인자 `triplet_ratio`(기본 0.6, 0.05–1), `straight_tol`(기본 3.6틱 = 24틱의 15%, 0–24). 응답에 `grid_rule`(쓴 값과 설명), `grid_summary`(`straight`·`triplet`·`none` 개수와 `triplet_beats` 위치 목록). `reference_notes`는 고른 음 전부(`max`로 자르기 전)를, `reference_chords`는 범위에서 시작하는 드럼 아닌 음을 본다. 셋잇단으로 나온 박은 `score_put_notes`에 셋잇단 틱 그대로(8분 셋잇단 32, 4분 셋잇단 64, 그 마디 시작 기준) 넣을 수 있다(아래 "틱 격자"). `reference_notes`의 `tick`·`len`은 6틱으로 반올림한 값이라(32 → 30, 64 → 66) 셋잇단 박에서는 마디 시작 + 박 시작 + 32·64로 다시 계산해 넣는다.

**성부 초안 `reference_voice_draft`**: 입력 `tracks`(필수, 1개 이상), `from_measure`·`to_measure`(필수), `voices`(1–3, 기본 3), `home_pitches`(성부마다 처음 기준음 MIDI, 길이 = voices, 기본 `[72, 60, 48]`·2성부 `[72, 48]`·1성부 `[72]`), `max_notes`(기본 400, `out_json`이면 모두, 1–20000), `use_pedal`(true면 길이를 `pedal_end`까지로, 페달이 걸리지 않은 음은 그대로, 기본 false). 고른 트랙의 범위 음(시작 마디 기준, 들리는 MIDI 음, 96틱)을 시작 틱으로 묶어:

1. 같은 시작·같은 음이 여러 트랙에 있으면 하나만(긴 길이, 큰 세기) — 나머지는 `dropped`(`duplicate`). 드럼 채널 음(`skipped_drum`)과 길이 0 음(`skipped_zero_length`)은 넣지 않는다.
2. 묶음의 가장 높은 음 → 1성부. 2음 이상이고 성부가 2개 이상이면 가장 낮은 음 → 마지막 성부. 음이 하나뿐인 묶음은 1성부로 간다.
3. 나머지 음 → 비어 있는 가운데 성부 중 그 성부의 앞 음(없으면 기준음)과 가장 가까운 곳. 음이 성부보다 많으면 묶음에 **새 음이름**(옥타브 무시)을 더하는 음을 먼저 고르고(같으면 가까운 음), 남는 음은 `dropped`(`same_pitch_class` = 같은 음이름이 이미 있음, `no_free_voice` = 새 음이름이지만 빈 성부 없음, `voices_1` = 성부 1개라 가장 높은 음만).
4. 한 성부 안에서 음이 다음 시작을 넘으면 그 시작에서 끊는다(`trimmed` = 끊은 음 수). 그래서 성부 안에는 겹침이 없다.
5. 세기 `vel` = round(velocity / 127 × 15), 1–15로 자름.
6. 음 수가 `max_notes`를 넘으면 늦은 묶음부터 통째로 잘라 `truncated: true`, `truncated_from_tick`. 자르기는 4(끊기)보다 먼저 하므로 남긴 음은 잘린 음 때문에 끊기지 않는다. **잘랐을 때 `dropped`·`dropped_count`·`trimmed`·`groups`·`input_notes`·`skipped_*`와 `summary_text`는 돌려준 범위(`truncated_from_tick` 앞)만 센다.**

**응답**: `range`, `tracks`, `voices_requested`, `home_pitches`, `pitch_mode_hint: "sounding"`, `length_source`(`note_off`|`pedal_end`), `summary_text`(예 "3성부 초안: 멜로디 35음, 화음1 4음, 화음2 30음, 버린 음 2, 끊은 음 2"), `total`, `voices[]` = `{index, part_suggestion(melody|chord1|chord2), count, lowest, highest, notes[{tick, len, pitch, vel}], positions[], source_tracks[]}`, `dropped_count`, `dropped[{tick, pos, pitch, name, track, reason, reason_text}]`, `trimmed`, `truncated`, `truncated_from_tick`, `groups`(시작 틱 묶음 수), `input_notes`, `skipped_drum`, `skipped_zero_length`, `note_format`. **`voices[i].notes`는 `score_put_notes`가 받는 형식 그대로**라 검토 뒤 `{"track": N, "part": "<part_suggestion>", "pitch_mode": "sounding", "notes": <voices[i].notes>}`로 넣으면 된다. `score_put_notes`는 `tick`과 `pos`를 같이 받지 않으므로 위치 글은 같은 순서의 `positions[i]`에, 원래 참조 트랙은 `source_tracks[i]`에 따로 둔다. 틱은 참조 기준이라 악보가 원곡과 마디가 어긋나면(`compare`의 `measure_offset`) 그만큼 옮겨서 넣는다.

**마디 범위와 정수 인자(`reference_notes`·`reference_chords`·`reference_voice_draft` 공통)**: `to_measure`가 곡 끝(`reference_info`의 `measure_count`)을 넘으면 마지막 마디로 줄이고, 응답 `range`에 줄인 범위를, `note`에 `"to_measure를 79로 줄임(곡 끝, 준 값 200)"` 꼴의 한 줄을 적는다(줄이지 않았으면 `note: null`). `from_measure`가 곡 끝 뒤면 `BAD_ARGUMENT`. `from_measure`·`to_measure`·`max`·`tracks[]`·`voices`·`max_notes`·`home_pitches[]`는 **JSON 수만** 받는다(문자열 `"3"`·`["18"]`은 `BAD_ARGUMENT`, `2.0`처럼 정수 모양 소수는 받음, `2.5`는 거부).

**오류**: 참조가 없으면 `NO_REFERENCE`. `tracks` 없음·빈 배열·없는 트랙 번호, 마디 범위가 틀림(시작이 곡 끝 뒤 포함), 정수 인자가 JSON 수가 아님, `voices` 1–3 밖, `home_pitches` 길이 ≠ voices 또는 0–127 밖, `max_notes` 범위 밖, `use_pedal`이 true/false가 아님, `triplet_ratio`·`straight_tol`이 숫자가 아니거나 범위 밖, 모르는 인자는 `BAD_ARGUMENT`.

**한계**: 멜로디 점수와 역할은 트랙 전체 평균이라 한 트랙이 멜로디와 반주를 오가면 섞여 보이고, 멜로디는 한 트랙만 고른다. 격자는 박 단위라 박을 넘는 셋잇단(2분 셋잇단 등)은 못 본다. 성부 초안은 시작 틱이 같은 음만 묶으므로, 앞에서 이어지는 긴 음은 다음 묶음과 상관없이 끊기고, 음이 하나뿐인 묶음(아래 성부만 새로 치는 곳 포함)은 1성부로 가서 멜로디에 낮은 음이 섞일 수 있다. 악기 음역은 보지 않으므로 넣을 때 `PITCH_NOT_PRODUCIBLE`이 날 수 있다.

**드럼 모드**: 준 트랙이 모두 드럼 트랙이면 응답에 `mode: "drum"`이 붙고, General MIDI 키를 드럼 세트(27)의 키로 옮겨 세 파트에 나눈다(`home_pitches`·`use_pedal`은 거절). 멜로디 = 크래시, 없으면 라이드, 없으면 하이햇. 화음1 = 스네어·림·사이드 스틱, 없으면 킥. 나머지는 화음2, 그다음 비어 있는 파트. 길이는 같은 파트나 같은 키의 다음 타격까지, 길어도 4분음표 하나이고, 고른 마지막 마디를 넘지 않는다. 옮기는 키: 41←35·36, 43←41·43·45, 45←38, 47←40, 48←37, 52←47·48, 53←50, 55←46, 57←44, 59←42, 60←49·57, 62←52, 64←51·59, 65←53. 고스트 50으로 옮기는 키는 없다. `untranslated`(세트에 없는 키), `overflow`(한꺼번에 네 타격 이상), `merged`(같은 키로 겹쳐 더 센 하나로 합친 타격)를 키마다 개수와 처음 위치로 적는다. `hits`는 읽은 타격이 어디로 갔는지 센 표다: `written`(초안에 적은 타격)·`untranslated`·`overflow`·`merged`·`skipped_zero_length`(길이가 0이라 건너뛴 음). 다섯을 더하면 `input_notes`(읽은 드럼 음 수)와 같다. 세기는 그대로 옮기므로 하이햇·라이드는 나중에 v15로 올린다. 이미 세트의 키로 적힌 트랙은 `reference_notes`로 옮긴다. 한 파트에는 한 번에 한 타격만 들어가므로(`OVERLAP`), 함께 치는 타격은 파트별로 나눠 넣는다. 경고 `drum_keys`는 `in_json`을 읽는 `score_put_notes`·`score_replace_range`가 두 경우에 낸다: 드럼 모드 초안을 드럼 세트가 아닌 악기에 넣을 때, `reference_notes`의 드럼 음을 드럼 세트에 넣을 때. 키 번호를 보고 내는 경고가 아니므로, 이미 세트의 키로 적힌 트랙이면 무시한다.

## 악보 편집

| 도구 | 설명 | 입력 예 |
|---|---|---|
| `score_notes` | 한 트랙·파트의 음표를 마디 범위로. `pitches`를 주면 그 음높이(적은 음, 드럼은 키 번호)의 음만. `part: "all"`이면 `{"track", "part": "all", "range", "count"(합), "parts": {"melody": [...], "chord1": [...], "chord2": [...], "song": [...]}}` — 트랙 악기가 쓰는 파트(류트 등 N 타입은 melody·chord1·chord2, 실로폰 등은 melody), 노래 악기(`song_program` ≥ 0)가 있으면 song, 그리고 음이 들어 있는 파트. 파트 하나를 주면 예전과 같다(`notes`). `max`(0.8.0, 기본 150)를 넘으면 앞에서부터(파트 순서대로) 자르고 `truncated`·`returned`·`omitted`. `all`이면 `count_by_part`(자르기 전 파트별 음 수)·`truncated_parts`(잘린 파트, 하나도 안 남은 파트 포함)도 준다. `out_json`(0.8.0)을 주면 자르지 않고 같은 응답 전체를 그 `.json` 파일에 쓰고 요약(`count`, `count_by_part`, `out_json`, `bytes`)만 돌려준다 — mabi-ear `lead_check`·`vocal_agreement`의 `notes_json`으로 그대로 넘긴다. 절대 경로를 권함. 상대 경로는 서버를 띄운 폴더(MCP 클라이언트가 고른 폴더, 설치 폴더와 다를 수 있음) 기준이고 응답 `out_json`이 실제 절대 경로, 없는 상위 폴더는 만든다. 보호 폴더 `PROTECTED_PATH`, 있는 파일 `FILE_EXISTS`(`overwrite: true`). 곡이 아닌 것으로 알아본 음에는 `role`이 붙는다(아래 "곡이 아닌 음 표시") | `{"track": 1, "part": "melody", "from_measure": 27, "to_measure": 28}`, `{"track": 1, "part": "all", "from_measure": 1, "to_measure": 200, "out_json": "C:/mabi-mcp/output/notes/lead.json"}` |
| `score_put_notes` | 음표를 넣는다(`notes` 또는 `in_json`). strict는 겹치면 전부 거부, merge는 엔진 규칙으로 정리. `dry_run: true`면 넣어 본 칸별 글자 수(`stats.chars`, `chars_before`, `rank_limits` — `rank`·`song_rule`)만 보고 악보는 그대로(스냅샷 없음, `dirty` 그대로, `compare_summary`는 실제로 썼을 때의 값) | `{"track": 1, "part": "melody", "notes": [{"pos": "27:1:0", "len": "8", "pitch": "E5"}, {"tick": 10080, "len": 48, "pitch": 74, "vel": 10}], "mode": "strict"}` |
| `score_delete_notes` | 마디 범위 또는 시작 틱 목록으로 지운다 | `{"track": 1, "part": "chord2", "from_measure": 30, "to_measure": 31}` |
| `score_edit_notes` | 한 파트의 음을 하나씩 골라 그 자리에서 고친다(음높이·세기·길이·시작 바꾸기, 여러 음으로 나누기, 지우기). 자동 스냅샷. 아래 "음 하나씩 고치기" | `{"track": 1, "part": "melody", "tolerance": 6, "edits": [{"pos": "2:2:0", "set": {"pitch": "D#4", "vel": 14}}, {"pos": "3:1:0", "split": [{"len": 96}, {"pitch": "A4", "len": 48}, {"pitch": "B4"}]}, {"pos": "7:3:0", "delete": true}]}` |
| `score_diff` | 악보 두 판을 음 하나하나 비교한다(읽기만, 참조 MIDI 불필요). `first`는 `.mmi`나 스냅샷 파일, `second`를 생략하면 열린 악보. 아래 "음 하나씩 고치기" | `{"first": "C:/mabi-mcp/output/before.mmi"}` |
| `score_replace_range` | 범위 안에서 준 파트만 비우고 새로 채운다(`parts`, 또는 `in_json`과 `in_pick`). 가장 많이 씀 | `{"track": 1, "from_measure": 27, "to_measure": 27, "parts": {"melody": [{"pos": "27:1:0", "len": "2", "pitch": "E5"}], "chord1": []}}` |
| `score_copy_range` | 마디 범위를 다른 마디로 복사(트랙 모두 또는 `tracks`, 파트 모두). `transpose`(드럼·타악기는 그대로), `velocity_delta`, `mode` replace\|merge, `out_of_range` drop\|fold, `dry_run`. 자동 스냅샷(아래) | `{"from_measure": 18, "to_measure": 21, "dest_measure": 43}`, `{"from_measure": 30, "to_measure": 33, "dest_measure": 43, "tracks": [1, 2, 3], "transpose": 2, "velocity_delta": -1, "dry_run": true}` |
| `score_merge_tracks` | 같은 악기 트랙들을 한 트랙(멜로디·화음1·화음2)으로 합친다. `strategy` by_voice(기본)\|keep_parts\|priority(`order`), `max_len_ticks`, `dry_run`, `keep_sources`, `rank`·`song_rule`. 자동 스냅샷. 아래 "트랙 합치기" | `{"tracks": [6, 8]}`, `{"tracks": [6, 8], "strategy": "priority", "order": [[8, "melody"], [6, "melody"], [6, "chord1"]], "dry_run": true}` |
| `score_pack_parts` | 한 트랙의 세 악기 파트 사이에서 구간을 맞바꾼다. 음 길이까지 그대로. 기본 미리 보기 | `{"track": 1, "reserve_melody": 30, "dry_run": false}` |
| `score_swap_parts` | 한 트랙의 두 악기 파트(melody·chord1·chord2)를 통째로 맞바꾼다(게임 MML 발음이 바뀌면 `tempo_boundary` 경고, 같은 두 파트로 다시 부르면 원래대로). 노래 파트·악기가 쓰지 않는 파트는 거부, `dry_run`. 아래 "음 정리와 점검" | `{"track": 7, "a": "melody", "b": "chord1"}` |
| `score_close_gaps` | 채보가 남긴 짧은 쉼표를 메운다(0.8.0). 음 시작·음높이·세기·음 수는 그대로, 길이만 바뀜(gaps는 늘리기만, drum_fill은 늘리거나 24틱까지 줄임). `mode` gaps(기본)·drum_fill(드럼 27·스네어드럼 65), `max_gap_ticks`, `parts`, 마디 범위, `dry_run` 기본 true, 자동 스냅샷. 아래 "음 정리와 점검" | `{"track": 5}`, `{"track": 5, "dry_run": false}`, `{"track": 7, "mode": "drum_fill"}` |
| `score_mml` | 마비노기용 MML과 파트별 글자 수(track 생략 = 전체) | `{"track": 1}` |
| `score_stats` | 글자 수와 두 기준(노래 제외/포함)의 한도·초과, 들리는 음역. 고른 랭크의 파트별 한도·초과 글자(`rank_limits`)와 정적 검사(`warnings`: 같은 음 겹침·템포 위치) | `{"track": 1}`, `{"track": 3, "rank": "Practice", "song_rule": "song_included"}` |
| `score_audit` | 악보를 고치지 않고 점검한다(0.8.0). 찾은 것마다 code·severity(error·warning·info)·트랙·파트·마디·고치는 도구(`fix_tool`). 곡을 끝내기 전에 부른다. 아래 "음 정리와 점검" | `{}`, `{"track": 3, "rank": "Practice"}` |
| `score_finalize` | 다 만든 악보 마무리: 앞에 머리 마디 + 조율용 시그니처, 끝을 세기 0 음으로 맞춤. 뒤에는 마디 번호가 머리 마디 수만큼 커진다. 아래 "합주 마무리" | `{}`, `{"dry_run": true}`, `{"signature": false}` |

**곡이 아닌 음 표시 `role`(`score_notes`)**: 브리지가 곡이 아닌 것으로 알아본 음에만 마지막 키로 붙는다. `opening_cue`는 곡 앞 시그니처의 음(드럼 시그니처의 키는 드럼 세트에서만), `tuning_mark`는 MabiIcco가 조율음으로 표시한 음(자리와 상관없이), `end_padding`은 끝을 맞춘 세기 0 음이다. 음 하나에 하나만 붙고, 시그니처 안의 조율음은 `opening_cue`다. 표시된 음이 있으면 `count` 바로 뒤에 `marked: {opening_cue, tuning_mark, end_padding}`으로 개수를 적는다(0도 적음, `max`로 잘려도 고른 음 전체의 수). 시그니처는 모양으로 알아보므로 앞쪽 16마디(또는 파트의 첫 음)의 닮은 가락에도 붙을 수 있다. mabi-ear의 `lead_check`와 `vocal_agreement`는 이 가운데 곡 앞의 시그니처와 조율음만 빼고 견주며, 몇 개를 뺐는지 알린다. 곡 안에 있는 표시된 음은 곡의 음으로 견주고, `keep_marked: true`면 소리 나는 음을 모두 견준다.

**`pitch_mode`(`score_put_notes`·`score_replace_range`)**: `"written"`(기본, 지금까지와 같음) — `pitch`는 적을 음. `"sounding"` — `pitch`는 **들릴 음**이고, 서버가 트랙 악기(노래 파트는 노래 악기)의 표로 적을 음으로 바꿔 넣는다. 예: 피아노 트랙에 `{"pitch": 72}`(C5) → 적은 음 60(C4). 구간 악기(전자 기타 20·가야금 28·베이스 29)는 `timbre: "default"`(기본) | `"alt"`로 세트를 고른다(두 세트는 같은 들리는 음역을 덮는다. 예: 베이스 들리는 E2(40) → default 28 / alt 76). 바꾼 음이 악기 음역(DLS를 읽을 수 있으면 DLS 기준, 아니면 properties 기준) 밖이거나 무음 구간이거나 고정음·음높이 없음 악기면 아무것도 넣지 않고 **`PITCH_NOT_PRODUCIBLE`**(details: `track`, `part`, `index`, `tick`·`pos`(넣은 그대로: `pos`로 준 음은 `tick`이 null, `tick`으로 준 음은 `pos`가 null), `sounding_pitch`·`sounding_name`, `written_pitch`(구간 밖이면 null), `program`, `instrument`, `timbre`, `sounding`(describe), `producible`(낼 수 있는 들리는 음역, 세트별), `range_source`). `timbre`는 sounding일 때만, 그 악기의 세트 이름만 받는다(아니면 `BAD_ARGUMENT`). 응답에 `pitch_mode`, `pitch_converted`(바꾼 음 수, written이면 0), sounding이면 `timbre`·`range_source`.

**`score_copy_range`**: 입력 `from_measure`·`to_measure`(원본, 포함, 도구 번호 1부터)·`dest_measure`(대상 시작) 필수. `tracks`(정수 배열 또는 `"all"`, 기본 모든 트랙), `transpose`(−48에서 48 반음, 기본 0), `velocity_delta`(−15에서 15, 결과는 0–15로 자름, 세기 0 음은 0 그대로), `mode`(`"replace"` 기본 \| `"merge"`), `out_of_range`(`"drop"` 기본 \| `"fold"`), `dry_run`(기본 false), `rank`·`song_rule`(`score_stats`와 같음).
- 원본 범위에서 **시작하는** 음을 모든 파트(멜로디·화음1·화음2·노래)에서 값으로 먼저 읽고, 대상 위치 = 원본 + (대상 시작 틱 − 원본 시작 틱)에 넣는다. 원본·대상 범위가 겹쳐도 된다. 대상 범위 끝을 넘는 음은 끝에서 자른다(`truncated_at_end`). 원본 마디와 대상 마디의 길이(박자)가 하나라도 다르면 아무것도 바꾸지 않고 `BAD_ARGUMENT`(details `mismatch`). 템포는 복사하지 않는다(원본 안에 템포 변경이 있으면 경고 `tempo_not_copied`). 원본 범위 앞에서 시작해 범위 안까지 울리는 음도 복사하지 않고, 그 수(`ringing_into_range`)와 처음 다섯 위치를 경고로 알린다. 합주 조율음의 표시는 길이가 그대로면 함께 옮긴다.
- `transpose`는 옮길 수 있는 악기(타입 N·K·V·C, MabiIcco `InstType.allowTranspose`)에만. **드럼 D·타악기 P·모바일 M은 옮기지 않고**(`transposed: false`, `transpose_note`) 위치·세기만 바꾼다. 노래 파트는 노래 악기 기준. 옮긴 적은 음이 그 악기 음역(DLS를 읽었으면 DLS, 아니면 properties, 둘 다 없으면 MIDI 11–119) 밖이면 `drop`은 빼고(`dropped`, 처음 10개 `dropped_notes`), `fold`는 옥타브로 접어 넣는다(`folded`). 무음 구간(베이스 56–61)에 떨어진 음은 넣고 `silent`로 센다.
- `replace`는 대상 범위의 고른 트랙을 모든 파트에서 먼저 비운다(대상 범위에서 시작하는 음은 지움 `cleared`, 앞에서 들어오는 음은 대상 시작에서 자름 `truncated_before` — `score_replace_range`와 같은 규칙). `merge`는 비우지 않고 엔진 규칙(겹친 앞 음은 잘리고 뒤 음은 지워짐)으로 넣고 잘리거나 지워진 기존 음 수를 `merge_conflicts`로 알린다.
- 바꾸기 전에 스냅샷을 자동으로 남기고 `snapshot_id`(`restore`로 되돌림)를 준다(`score_transform`과 같음). `dry_run: true`면 실제로 바꿔 수와 글자 수를 센 뒤 원래 상태로 되돌린다(스냅샷 없음, `dirty` 그대로, `compare_summary` 없음).
- 응답: `dry_run`, `from_measure`, `to_measure`, `dest_measure`, `dest_to_measure`, `shift_ticks`, `mode`, `transpose`, `velocity_delta`, `out_of_range`, `tracks[{track, name, program, instrument, instrument_type, transposed, transpose_note, copied, copied_by_part, dropped, folded, velocity_clamped, truncated_at_end, silent, cleared, truncated_before, merge_conflicts, ringing_into_range, chars_before, chars_after, rank_limits, dropped_notes}]`, `totals`(같은 수의 합), `snapshot_id`·`snapshot`, `changed_measures`, `warnings`(`rank_over: 트랙 n …`, 같은 음 겹침 `unison_clash`, `dropped_out_of_range`, `silent_note`, `merge_conflicts`, `tempo_not_copied`, `ringing_into_range`, `silenced`(세기가 0이 된 음), `silent_cleared`(대상 범위에서 지운 세기 0 음), `signature_lost`(곡 앞 시그니처가 지워지거나 바뀜), `tuning_mark_lost`, 복사할 음이 없음), `compare_summary`(쓰기 도구 공통).

**쓰기 경고 `silent_note`**: 무음인 적은 음(베이스 56–61 = G#3–C#4와 14 미만·103 초과, 노래·마이크·코러스는 소리 나는 창 밖 — 아래 "들리는 음")에 적은 음이 있으면 막지 않고 `warnings`에 `"silent_note: …"` 한 줄(개수·위치)을 넣는다.

**쓰기 경고 `tuning_mark_lost`**: 이미 있던 합주 조율음(같은 음 붙임줄)이 새 음이나 자르는 자리에 걸려 짧아지면, 붙임줄 조각이 네 개 이상 남을 때만 조율음 표시를 유지한다. 그보다 적게 남으면 보통 음이 되고 이 경고가 붙는다(`score_put_notes` merge, `score_replace_range`, `score_copy_range`, `score_split_sheets`, `score_merge_tracks`의 `max_len_ticks`).

**`score_stats`의 트랙마다**(쓰기 응답의 `stats`도): `sounding`(요약), `sounding_pitch_min`·`sounding_name_min`·`sounding_pitch_max`·`sounding_name_max`(모든 파트 음의 들리는 음역, 노래 파트는 노래 악기 기준, 음높이 있는 음이 없으면 `null`), `silent_notes`(무음 구간에 적힌 음 수, 세기는 보지 않음), `velocity_zero_notes`(세기 0이라 소리가 나지 않는 음 수), `end_padding_notes`(그 가운데 곡 끝 맞춤 음 수).

### 파일로 넣기 `in_json`

음이 많으면 호출에 적지 않고 파일로 넣는다. `score_put_notes`는 `notes` 대신, `score_replace_range`는 `parts` 대신 `in_json`(UTF-8 JSON 파일)을 받는다. `reference_notes`·`score_notes`·`reference_voice_draft`의 `out_json` 파일을 그대로 읽고, 음 목록, `{"notes": [...]}`, `{"parts": {"melody": [...]}}`, `{"voices": [{"notes": [...]}]}`도 읽는다.

- `in_pick`: `score_put_notes`에서는 참조 트랙 번호·성부 번호(1부터)·파트 이름 가운데 하나(파일에 목록이 여럿일 때만 필요). `score_replace_range`에서는 언제나 필요하다: `{"melody": 1, "chord1": 2, "chord2": 3}`, 목록이 하나인 파일이면 `{"melody": "notes"}`.
- `score_notes` 파일에 `pitch_mode: "sounding"`을 주면 `sounding_pitch`를 읽고, 무음 음은 빼고 센다(`skipped_silent`). 음의 `role`은 읽지 않고 보통 음으로 넣는다.
- 응답: 파트마다 `from`·`read`·`written`·`first`·`last`·`chars_before`·`chars`·`limit`·`over_by`, 그리고 `notes_in_file`·`fits`·`changed_measures`. `max`로 잘린 파일이면 경고 `in_json_truncated`.
- 한도: 파일 32 MB, 음 50,000개.
- 거절하고 아무것도 바꾸지 않는 것: 고르지 않은 파트까지 포함해 형식이 틀린 음, 모르는 키, 두 번 적힌 키, 다른 프로그램이 잠근 파일(`IO_ERROR`, `locked: true`), 읽는 동안 바뀐 파일(`changed: true`). 오류는 자리(`file_note`, `file_note_pos`)와 정해진 이유만 적고 파일의 글은 옮기지 않는다.

### 음 하나씩 고치기 — `score_edit_notes`와 `score_diff`

**`score_edit_notes`**: `edits`의 항목 하나가 음 하나다. `pos`("마디:박:틱")로 고르고 `set`·`split`·`delete: true` 가운데 하나를 준다. 하나라도 안 되면 호출 전체를 거절하고 악보는 그대로다.

- **고르기**: `tolerance`(0–48틱, 기본 0) 안에서 시작하는 음도 찾는다. 6틱 일찍 적은 악기의 음을 격자 위치로 고를 때 6을 준다. 그 안에 음이 둘 이상이면 하나가 정확히 그 자리여도 `AMBIGUOUS_NOTE`이므로 `pitch`를 함께 준다.
- **`set`**: `pitch`, `vel`, `len`, 새 시작 `pos` 또는 `shift`(틱, 음수는 앞당김). 시작을 옮기면 끝은 그대로이고 길이가 바뀐다. `keep_length: true`면 음을 통째로 옮긴다. `pos`는 격자 위여야 하고 `shift`는 어떤 틱이든 된다. 2틱 쉼표처럼 MML로 적을 수 없으면 `MML_GENERATE_FAILED`.
- **`split`**: 원래 음을 끝까지 이어지는 여러 음으로 나눈다. 각 조각은 `len` 또는 다음 조각의 `pos`까지 이어지며, `pitch`·`vel`을 생략하면 원래 값을 따른다.
- **함께 판단**: 같은 호출의 다른 수정이 비운 자리로 옮길 수 있다. 음 하나에 수정은 하나다.
- **그 밖의 인자**: `pitch_mode`, `timbre`, `rank`, `song_rule`, `dry_run`, `detail`, `out_json`. 응답은 음마다 전과 후(`changed`), 글자 수 전과 후(`chars`), 바꾸기 전 스냅샷(`snapshot{id, path}`)이다.
- **오류**: `NO_NOTE`(가까운 음을 알려 준다), `AMBIGUOUS_NOTE`, `OVERLAP`, `PITCH_NOT_PRODUCIBLE`, `FINALIZED`는 `details.edit`에 몇 번째 수정인지(0부터) 적는다. 전체 결과에서 나는 `OVER_LIMIT`(한도 초과가 생기거나 늘어남)과 곡 끝이 어긋나는 `FINALIZED`에는 번호가 없다.

**`score_diff`**: 트랙은 순서대로, 음은 파트와 시작 틱으로 짝짓는다. `counts{same, only_first, only_second, changed, length, velocity, pitch}` 다음에 목록 `only_first`, `only_second`, `changed`(시작과 음높이가 같고 길이나 세기가 다름), `pitch`(시작만 같음)를 준다. 옮긴 음은 `only_first`와 `only_second`에 하나씩 나온다. 트랙 수, 템포, 박자, 머리 마디(`lead_in`), 트랙 설정이 다르면 `score_differences`에 적고 음을 밀어 맞추지 않는다. 마무리한 악보는 마무리한 판과 비교한다. 한쪽에만 있는 트랙의 음은 `unmatched_tracks`에 수만 적는다. 모두 같으면 `identical: true`다(제목과 마커는 보지 않는다).

**모든 킥에 로우 탐 겹치기**: ① `score_notes`에 `pitches: [41]`과 `out_json` ② 그 파일을 `in_json`으로 `score_put_notes`에 주어 빈 파트에 넣기 ③ 그 파트에 `score_transform` `{"op": "pitch_set", "pitches": [41], "params": {"pitch": 43}}`. ②의 응답에는 같은 음이 겹친다는 `unison_clash` 경고가 나오고 ③에서 사라진다.

## 글자 수 한도 맞추기

| 도구 | 설명 | 입력 예 |
|---|---|---|
| `score_transform` | 한 트랙의 파트들·마디 범위에 일괄 변환 하나를 적용한다(범위 안에서 시작하는 음만). 적용 전에 스냅샷을 자동으로 남기고 `snapshot_id`를 돌려준다(`restore`로 되돌림). `pitches`·`vel_min`·`vel_max`로 대상 음을 좁힐 수 있고, `dry_run: true`면 결과만 본다 | `{"track": 2, "op": "velocity_set", "params": {"v": 15}, "pitches": [57, 59], "from_measure": 9, "to_measure": 24}`, `{"track": 2, "op": "length_scale", "params": {"ratio": 0.75}}`, `{"track": 3, "parts": ["melody"], "from_measure": 27, "to_measure": 34, "op": "velocity_quantize", "params": {"step": 2}}` |
| `score_fit_suggest` | 한도를 넘은 파트를 줄이는 방법을 제안한다(읽기만). 후보마다 정확한 글자 수 전/후와 그것만으로 한도에 드는지, 글자를 줄이는 단계만 누적한 계획(`plan`)과 그대로 보낼 `score_transform` 인자(`plan.calls`). 음을 지우지 않는 단계를 먼저 본다 — `zero_loss`(파트 바꾸기·구간 재배치 후 필요하면 쉼표 메우기·재배치), `plan_after_zero_loss`, 차례로 부를 호출 `recommended[{tool, args}]`와 그 결과 `recommended_fits`·`recommended_chars` | `{"track": 3, "rank": "Practice"}` |
| `score_split_sheets` | 한도를 넘는 트랙을 여러 장(악보)으로 나눈다(열린 악보는 읽기만). 장마다 0틱부터 다시 만든 MML, 걸친 음, `out_dir`면 `<name>_장N.mmi` | `{"track": 3, "rank": "1", "out_dir": "C:/mabi-mcp/output/sheets", "name": "song_t3"}` |

**순서**: ① `score_stats`(`rank`)로 파트마다 얼마나 넘는지(`rank_limits.parts.<파트>.over_by`) 본다 → ② `score_fit_suggest`로 무엇을 줄이면 얼마나 줄어드는지 본다(악보는 그대로) → ③ 받아들일 수 있으면 `snapshot`을 남기고 `recommended`를 차례로 부른다(마지막 `score_transform` 단계는 세기·길이 변경이나 음 삭제 가능. 0.7.0까지의 `plan.calls`도 그대로 있다), 음악이 너무 상하면 ④ `score_split_sheets`로 장을 나눈다. 줄인 뒤에는 `render_wav`로 들어 보고, 마음에 안 들면 `restore`.

**`score_stats`의 모양(적어 둠)**: `track`을 주면 그 트랙의 **평평한 객체**(`track`, `chars`, `limits`, `rank_limits`, `warnings` … 가 맨 위, 그리고 `score_warnings`)이고, `track`을 생략하면 `{"tracks": [트랙마다 같은 객체], "score_warnings": [...]}`이다. 그래서 `rank_limits`는 트랙을 줄 때 `.rank_limits`, 전체일 때 `.tracks[i].rank_limits`로 읽는다.

**랭크(`rank`)**: JSON 정수도 받는다(`"rank": 1` = `"1"`, `1.0`도 됨, `1.5`·불리언은 `BAD_ARGUMENT`). `score_stats`·`score_fit_suggest`·`score_split_sheets` 공통. mmlTools `ComposeRank`가 읽는 랭크 표(`properties/rank.properties`, `ResourceLoader`)를 같은 방법으로 읽는다. 이름은 `ComposeRank.getRank()` 글자 그대로 `"1"`(기본, 가장 높음)부터 `"9"`까지, `"A"`–`"F"`, 연습 랭크(지역 설정에 따라 이름이 `"연습"` 또는 `"Practice"`, 둘 다 받음). 리소스 키 `"RANK_1"` 꼴도 받는다. 기준(`song_rule`)을 안 주면 트랙의 기본 기준: `track_set`의 `song_rule`, 없으면 **노래·마이크·코러스 악기(타입 V·C, 노래 칸만 씀) 트랙은 `song_included`**(노래 칸 한도가 걸리는 유일한 기준, 0.7.0), 그 밖은 프로젝트 기준(기본 `song_excluded`). 인자로 주면 그것이 이긴다. 그래서 마이크 트랙의 노래 칸은 기본으로 노래 한도(1랭크 1200자)로 판정되고 넘으면 `score_split_sheets`가 장을 나눈다. 한도: `song_included`는 표 그대로(노래 한도 = 멜로디 한도), `song_excluded`는 각 파트 + 멜로디/3(1랭크 1600/1200/900), 노래 파트는 실을 수 없어 `limit: null`·`song_not_allowed`. 판정 글자 수는 지금까지의 두 기준과 같다(멜로디가 비고 화음이 있으면 엔진이 넣는 빈 멜로디 문자열 길이).

**`score_stats` 트랙마다 더해진 필드**(예전 `chars`·`limits`·`rank_text` 등은 그대로): `rank_limits` = `{rank, rank_key, song_rule, parts: {melody|chord1|chord2|song: {chars, limit, over_by}}, over, fits, song_not_allowed}`(`over_by`는 넘지 않으면 0), `warnings` = 그 트랙 검사(`unison_clash`·`tempo_mid_note`)의 목록(없으면 빈 목록). 응답 맨 위에는 악보 전체 검사 `score_warnings`(`tempo_end_differs`, 없으면 빈 목록)가 한 번 붙는다(트랙 하나를 물으면 그 트랙 객체 맨 위, 모든 트랙이면 `tracks` 옆). 항목:

- `unison_clash` — `{code, track, kind, count, same_start, retrigger, examples[{tick, pos, pitch, name, parts, type}](최대 10개, 두 종류가 다 있으면 적어도 하나씩), message}`. 한 트랙 안에서 다른 두 파트가 **같은 적은 음**을 같은 틱에 시작하거나(`same_start`), 한쪽이 울리는 동안 다른 쪽이 같은 음을 시작한다(`retrigger`, `pos`·`parts[1]`이 뒤에 시작한 음). 마비노기는 악기 하나가 그 트랙의 파트를 모두 연주해서 **뒤 음이 앞 음을 끊는다**. **브리지 렌더(`render_wav`)는 파트를 다른 MIDI 채널로 울려서 이 끊김을 재현하지 못한다** — 렌더로 들리지 않으니 이 경고로 본다. 타악기 트랙(타입 D·P·M)도 세고 `kind: "drum"`(그 밖은 `"pitched"`). 노래 파트는 노래 악기(`song_program`)가 따로 있으면 다른 악기라 빼고, 노래 제외 트랙이면 뺀다.
- `tempo_mid_note` — `{code, track, count, items[{tick, pos, bpm, track, part, note}](최대 20개), message}`. 템포 변경 틱이 이 트랙 어떤 파트 음의 울림 안(시작 < 틱 < 끝)에 떨어진다. `note`는 다른 음표 응답과 같은 형식(`sounding_pitch`·`sounding_name`·`silent` 포함, 노래 파트는 노래 악기 기준).
- `tempo_end_differs`(`score_warnings`) — `{code, first_bpm, last_bpm, last_tick, last_pos, message}`. 마지막 템포 변경의 BPM이 처음 템포(0틱)와 다르다(장을 이어 연주할 때 다음 장 시작 템포를 확인). 악보 전체 검사라 트랙마다 되풀이하지 않는다.

**`score_transform`의 op와 `params`**(틱 인자는 6의 배수. 범위 밖 값·모르는 op·모르는 인자는 `BAD_ARGUMENT`. **형식도 엄격하다**: 정수·수 인자는 JSON 수만(`{"delta": "2"}`처럼 문자열로 주면 거부, 정수 인자에 `1.5`도 거부), `keep_if_single_level`은 JSON `true`/`false`만, `mode`는 문자열만 받는다. 거부된 호출은 스냅샷을 남기지 않는다):

| op | params | 하는 일 |
|---|---|---|
| `velocity_offset` | `delta` −15에서 15 | 세기에 더한다. 0–15로 자른다 |
| `velocity_quantize` | `step` 2–15, `keep_if_single_level` true(기본)·false | 세기를 **가장 가까운** step의 배수로(거리가 같으면 낮은 쪽, 0–15로 자름. 예 step 3: v8 → 9, v7 → 6 / step 4: v6 → 4). 세기 종류가 줄어 `v` 명령이 준다. `keep_if_single_level`이면 그 파트(범위 안)가 세기 하나만 쓸 때 아무것도 바꾸지 않는다(모두 v8인 파트를 v9로 바꾸면 `v` 명령만 하나 는다) |
| `velocity_min_change` | `delta` 1–15 | 앞 음(바뀐 뒤 값)과 세기 차이가 delta보다 **작으면** 앞 세기로 바꾼다. `delta: 2`면 ±1 변화가 없어진다(`delta: 1`은 아무것도 바꾸지 않음) |
| `length_scale` | `ratio` 0.1–4, `min_len_ticks` 6–384(기본 6) | 음 길이 × ratio를 6틱 단위로 반올림. min_len 아래로 줄이지 않고(원래 더 짧던 음은 늘리지 않음), 다음 음 시작을 넘지 않는다. 0.75면 끊어 치는 느낌(쉼표가 늘어 글자 수는 보통 는다) |
| `min_note_len` | `ticks` 6–384, `mode` `"delete"`·`"extend"` | ticks보다 짧은 음을 지우거나, 다음 음까지 자리가 있으면 ticks로 늘린다(자리가 없으면 그대로) |
| `length_grid` | `ticks` 6–384 | 음 끝을 그 마디 시작 기준 ticks 격자의 가장 가까운 점에 맞춘다(붙임줄·점음표 줄이기). 두 격자 점 한가운데면 **뒤 점**(반은 올림, 예 ticks 24에서 끝이 12 → 24). 시작보다 앞이면 다음 격자, 다음 음을 넘으면 그 앞 격자, 그래도 없으면 그대로 |
| `drop_below_vel` | `v` 0–14 | 세기 ≤ v인 음을 지운다. 세기 0 음은 기본으로 남기고, `v: 0`일 때만 지운다(경고 `silent_deleted`) |
| `velocity_set` | `v` 1–15 | 세기를 이 값으로 |
| `pitch_set` | `pitch` | 적은 음높이나 드럼 키를 이 값으로 |
| `delete` | 없음 | 고른 음을 지운다. `pitches`·`vel_min`·`vel_max` 가운데 하나가 꼭 있어야 한다 |

**음 고르기**: `pitches`(적은 음, 드럼은 키 번호. `[57, 59]`, `["C4"]`), `vel_min`·`vel_max`(1–15)는 모든 op에 쓸 수 있다. 이 셋이나 `velocity_set`·`pitch_set`·`delete`를 쓴 호출은 맞는 음이 없거나(`NO_NOTE`), 음역 밖이거나(`PITCH_NOT_PRODUCIBLE`), 마무리한 악보의 시그니처나 끝을 건드리거나(`FINALIZED`), 한도 초과가 생기거나 늘면(`OVER_LIMIT`) 아무것도 바꾸지 않고 거절한다. 성공하면 고른 음 수 `matched`와 `examples`(최대 40음)를 주고, 바뀐 것이 없으면 스냅샷도 `snapshot_id`도 없다. `OVER_LIMIT`은 `rank`(기본 1랭크)와 `song_rule`의 한도로 본다. 이 가운데 아무것도 쓰지 않은 호출은 초과를 `rank_over`로 알리기만 한다. 마무리한 악보에서는 어떤 호출이든 거절하므로 `from_measure`에 머리 마디 다음 마디를 준다.

"다음 음"은 같은 파트에서 바로 뒤에 시작하는 음(범위 밖이어도). 미세 조정 음(tuning note)은 길이 연산에서 건드리지 않는다. 세기 0 음(끝 맞춤 음 등)은 `drop_below_vel`의 `v: 0`을 빼면 어떤 연산에서도 바뀌지 않으며, 그대로 둔 수가 `silent_kept`다. `v: 0`도 끝 맞춤 음에는 `FINALIZED`다. `length_scale`의 반올림도 반은 올림(9틱 → 12)이다. 틱 인자의 범위는 모두 6–384(`min_len_ticks`, `min_note_len.ticks`, `length_grid.ticks`), 세기 인자는 `velocity_offset.delta` −15에서 15, `velocity_quantize.step` 2–15, `velocity_min_change.delta` 1–15, `drop_below_vel.v` 0–14, `length_scale.ratio` 0.1–4. 입력: `track`, `parts`(기본 모두), `from_measure`·`to_measure`(기본 처음·끝), `op`, `params`. **응답**: `ok`, `track`, `op`, `params`(기본값을 채운 값), `parts`, `from_measure`·`to_measure`(실제로 쓴 범위: 안 주면 1과 이 트랙에서 음이 시작하는 마지막 마디), `notes_affected`, `by_part`, `chars_before`·`chars_after`(실제 MML 파트 글자 수, MabiIcco 생성기로 다시 만듦)·`saved`, `snapshot_id`·`snapshot`, `check`(적용 후 `rank`·`song_rule` 기준 판정), `examples`(바뀐 음 최대 10개 `{part, tick, pos, name, change, from, to}`, change는 `velocity`·`length`·`deleted`), `silent_kept`, `warnings`(적용 후 `unison_clash`, `silenced`(이 연산으로 세기가 0이 된 음), `silent_deleted`, `signature_lost`(곡 앞 시그니처가 지워지거나 바뀜), 바뀐 음이 없으면 그렇다고). 검증 오류에서는 스냅샷을 남기지 않는다.

**`score_fit_suggest`**: 입력 `track`, `rank`, `song_rule`, `parts`(볼 파트, 기본 넘은 파트 모두). 넘은 파트마다 후보 사다리 **velocity_min_change 2 → velocity_quantize 2 → length_grid 12 → min_note_len 12 delete → velocity_quantize 3 → drop_below_vel 2 → length_grid 24**(음악이 덜 상하는 것부터)를 트랙 하나짜리 **사본**에 하나씩(그 파트에만) 적용하고 MML을 다시 만들어 본다. 응답: `before`(지금 판정), `over`, `parts[{part, chars, limit, over_by, candidates[{op, params, chars_before, chars_after, saved, notes_affected, fits_alone(이것만으로 그 파트가 한도 안), examples(3개, "마디:박:틱 음 변화")}]}]`, `plan{fits, steps[{op, params, parts, notes_affected, chars, over_parts_chars, fits, over_by_parts, over_total}], skipped[{op, params, notes_affected, over_parts_chars_before, over_parts_chars_after, reason}], chars, over_by_parts, over_total, remaining_over_by, calls, note}`. 필드: `chars` = 판정 글자 수(파트별), `over_parts_chars` = 처음에 넘었던 파트들의 글자 수 **합**(단계를 남길지 정하는 값), `over_by_parts` = 그때 한도를 넘은 파트 → 넘은 글자 수(넘은 파트만, 한도 안이면 빈 객체), `over_total` = `over_by_parts`의 합(한도 안이면 0), `remaining_over_by` = 계획 끝의 `over_total`과 같은 값(예전 이름, 처음에는 가장 많이 넘은 한 파트의 값이었음). 요약문(`text`·`note`)은 넘은 파트를 모두 적는다("한도 초과: melody 579자, chord1 336자(합 915자, …)"). 계획은 사다리를 차례로 넘은 파트 모두에 시험 적용해 **`over_parts_chars`가 줄 때만** 그 단계를 남기고 누적한다. 그대로이거나 늘면 그 단계의 효과를 버리고 `skipped`에 이유(`바뀐 음 없음`·`글자 수가 줄지 않음`·`글자 수가 늚`, 마무리한 악보에서 어느 파트가 길어지면 `길어지는 파트가 있음(…)`)와 함께 적고 다음 단계로 간다. 트랙 전체가 한도에 들면 멈춘다. `calls`는 남긴 단계 그대로의 `score_transform` 인자. 끝까지 안 되면 `fits: false`와 남은 `over_by_parts`·`over_total`), `ladder`, `text`. `score_transform`과 같은 구현·같은 생성기라 `calls`를 보내면 글자 수가 그대로 맞는다. 열린 악보는 바꾸지 않는다.

**`score_split_sheets`**: 입력 `track`, `rank`, `song_rule`, `max_sheets`(1–64, 기본 8), `carry`(기본 true), `out_dir`(절대 경로를 권함. 상대 경로는 **서버를 띄운 폴더** 기준이다. `run-bridge.cmd`는 JVM을 `bridge\runtime`에서 돌리고 띄운 폴더를 환경 변수 `PUNCHSTRIP_START_DIR`로 넘기므로(0.8.0), MCP 클라이언트가 서버를 띄운 폴더가 기준이다. McpClient는 설치 폴더에서 띄운다. 응답의 `sheets[].path`는 절대 경로), `name`(기본 `<제목>_t<트랙>`, 경로 글자 불가), `overwrite`(기본 false). 1마디부터 욕심껏: 마디를 하나씩 늘려 모든 파트가 한도 안인 가장 긴 범위를 찾고, 그 끝에서 범위 길이의 절반까지 거슬러 가며 **어떤 파트 음도 걸치지 않는 마디 경계**가 있으면 거기서 자른다. 없으면 가장 긴 범위 끝에서 자르고 걸친 음을 `cut_notes[{part, tick, pos, pitch, name, len, kept_len, carried_len}]`로 알린다(앞 장은 경계까지로 줄이고, `carry`면 남은 길이를 다음 장 0틱에서 다시 친다). 잘랐을 때 6틱보다 짧은 음이나 쉼표가 남는 마디선에서는 자르지 않는다. 시작 위치가 0틱이 아닌 트랙은 1장이 그 자리에서 시작하고(`from_tick`, 그 마디가 `from_measure`, 경고 `start_offset`) 다음 장부터는 마디선에서 시작한다. 어택 지연 보정이 양수인 트랙은 장마다 그만큼의 쉼표로 시작한다(경고 `attack_delay`. 쉼표가 그 자리 템포를 따르도록 `MML@t100r32…`처럼 템포 뒤에 오고, 저장한 장은 시작 표시 앞에 빈 마디가 생긴다). 장마다 그 범위만 담은 트랙 하나짜리 사본을 **0틱부터** 만들어(자른 자리의 템포를 0틱에 둠 — 120이면 적지 않음 —, 범위 안 템포·박자 변경은 그만큼 당김) MabiIcco 생성기로 MML을 만드므로 `t`·`v`·`o`·`l`은 장 처음에 다시 적힌다. 응답: `track`, `name`, `rank`, `song_rule`, `last_measure`, `carry`, `sheet_count`, `complete`, `remaining_from_measure`(max_sheets가 모자랄 때), `sheets[{index, from_measure, to_measure, from_tick, to_tick, start_bpm, mml, chars{melody, chord1, chord2, song}, check, fits, crossing_cut, cut_notes, path}]`, `totals`, `warnings`(1마디만으로도 넘는 장 등), `text`. 오류: `BAD_ARGUMENT`(음표 없음, name, max_sheets, 악기 파트와 노래 파트의 시작 위치가 다름, 음이 있는 파트의 어택 지연 보정이 음수, 자를 수 있는 마디선이 없음 — 트랙 시작이 6틱 격자를 벗어나 있으면 `startDelta`를 알려 줌), `PROTECTED_PATH`, `FILE_EXISTS`(하나라도 있으면 아무것도 쓰지 않음), `IO_ERROR`.

**한계**: 줄이는 연산은 글자 수만 보고 음악을 판단하지 않는다(줄인 뒤 들어 볼 것). 계획은 사다리 순서대로 한 번씩만 시험하고(글자를 줄이는 단계만 남김) 다른 순서·조합은 찾지 않는다. 장 나누기는 온마디 단위이고 1마디(시작 위치가 있는 트랙은 그 자리)부터 시작한다. 장 사본은 마커·마디선 종류를 옮기지 않는다.

## 음 정리와 점검 (0.8.0)

MIDI·스템 채보를 MabiIcco 생성기에 그대로 넣으면 생성기는 받은 음을 충실히 적는다: 음 사이 12틱짜리 쉼표, 한도가 작은 칸에 들어간 촘촘한 흐름, 한 파트 안의 잦은 세기 바꿈, 긴 쉼표 사이의 12틱 찌꺼기 음. 아래 도구는 음을 지우거나 옮기지 않고 이것을 줄이거나 알린다.

**`score_pack_parts`**는 한 트랙에서 한도를 넘은 파트와 여유 있는 파트의 구간을 맞바꾼다. `track` 필수, `rank`·`song_rule`은 `score_stats`와 같다. `reserve_melody`(기본 0)는 멜로디에 남길 글자 수다. 마무리 전에는 30 정도로 미리 보고 `dry_run: false`로 적용한다. 두 파트 모두 음을 끊지 않아도 되는 지점에서만 바꾸고, 이미 겹친 같은 음과 전자 기타 두 음색의 겹침까지 적은 음·시작·길이·세기·개수로 대조한다. 노래·조율 음표·시그니처·세기 0 음은 제자리에 두고 타악기는 건너뛴다. 템포는 그대로 두되 명령이 들어가는 파트가 바뀔 수 있다.

생성기로 다시 잰 `chars_before/after`, `rank_before/after`, 여유까지 포함한 초과 합 `target_over_by`를 본다. 파트별 초과가 늘지 않으면서 전체 초과가 줄어든 안만 남긴다. 한도 안에 든 뒤에 멜로디 여유를 확보한다. 게임 MML도 다시 읽어 실제로 소리 나는 음을 대조한다. 실제 변경 전 스냅샷은 `snapshot_id`로 되돌린다. `score_fit_suggest`는 음높이 악기에서 파트 교환과 구간 재배치를 먼저 시도한다(`parts`를 지정하면 둘 다 생략). 그래도 넘치면 `score_close_gaps`로 음을 늘려 쉼표를 메우고 구간 재배치를 다시 시도한다. 드럼은 교환과 `drum_fill`(길이 늘리기·줄이기)을 비교한다.

**`score_swap_parts`**: `{track, a, b}`(멜로디·화음1·화음2 중 둘). 두 파트의 음 목록을 통째로 바꾼다. 악보 음표는 그대로여도 템포가 바뀌는 지점에서 게임 MML의 음 뒷부분이 무음이 되거나 다시 들릴 수 있다. 이때 `tempo_boundary` 경고를 확인한다. 템포 명령이 들어가는 칸이 바뀔 수 있어 글자 수는 생성기로 다시 센다. 노래 칸, 악기가 쓰지 않는 칸(실로폰·타악기 P는 멜로디만)은 `BAD_ARGUMENT`. 응답 `chars_before/after`, `rank_before/after`, `notes_before/after`. 스냅샷은 남기지 않는다(같은 두 파트로 다시 부르면 원래대로 — 시험이 저장 바이트까지 확인).

**`score_close_gaps`**:
- `mode: "gaps"`(기본): 앞 음 끝과 다음 음 시작 사이 쉼표가 상한 이하이면 앞 음을 다음 음 시작까지 늘린다. 더 긴 쉼표는 그대로. 상한은 `max_gap_ticks`, 안 주면 그 칸을 울리는 악기 계열의 규칙(`src-bridge/mabibridge/engine/gap_defaults.properties`): 피아노 21(80 BPM 미만 6)·베이스 29(85 BPM 미만 6)·하프 24·리라 19·가야금 28·류트·만돌린·우쿨렐레·현악·전자 기타 맑은 세트 12틱, 전자 기타 튜닝 세트·축제 류트 50·관악·노래·마이크·코러스 6틱, 실로폰 24틱, 그 밖 6틱. 피시스 튜바와 짧은 원샷 표본(큰북 66·작은북 67·심벌즈 68·핸드벨 69–76·빈 병 7–13·새소리 카드 14–16)은 0이라 기본으로는 메우지 않는다. 이 표본들은 음 길이가 렌더를 크게 바꾸기 때문이다: 18틱 타격 사이 6틱 쉼표를 모두 메우면 차이 신호가 원래보다 큰북·작은북·심벌즈 5.9–8.9 dB, 핸드벨 5.2–8.6 dB, 빈 병 −0.4에서 4.2 dB, 새소리 카드 4.7–11.5 dB 작을 뿐이다(같은 시험에서 피아노 21, 베이스 15, 류트 11.5 dB, 짧은 새소리 카드 17은 84 dB라 기본값 6틱을 그대로 둔다, 시험 `GapsPercussionRenderTest`). `max_gap_ticks`를 직접 주면 그래도 메우고 경고 `default_gap_0`을 낸다. 파일 형식은 `<번호,번호,…>=gap N, slow B N, alt N, same N, ms M, cap S`.
- `gaps`의 지킴(상한과 무관하게 언제나, 건너뛴 이유 `skipped`): 쉼표가 규칙의 ms(기본 80, 관악·노래·타악기 45)보다 길면 그대로(`rest_too_long_ms`), 관악·노래는 같은 음 사이를 메우지 않음(다시 치기 유지, `same_pitch`), 음 길이 < 쉼표의 두 배 또는 24틱 이하 음 뒤 12틱 이상 쉼표(스타카토·팜뮤트) 또는 192틱 이상 음 뒤 12틱 이상 쉼표(메우면 깔끔한 길이가 되는 경우 말고)는 음악적 쉼표(`musical_rest`), 셋잇단 길이 뒤 셋잇단이 아닌 쉼표(`triplet_grid`), 다른 칸과 같은 음 겹침을 새로 만듦(`unison_clash`), 규칙의 `cap`(피아노·하프·리라·실로폰·노래·마이크 2.75초)을 넘김(`over_cap_sec`).
- `mode: "drum_fill"`: 드럼 27·스네어드럼 65 트랙만(이 둘은 gaps 대신 이것). 타격마다 다음 타격까지의 길이 가운데 MabiIcco가 가장 적은 글자로 적는 길이를 고른다. 전략 셋(다음 타격까지 채우기, 기본 길이 `l`을 고려한 최소, 길이표 최소)을 파트 전체에 적용해 생성기로 재고 파트마다 가장 짧은 것을 쓴다. 그래서 **짧은 타격은 길어지고, 다음 타격까지 길게 이어지던 타격은 짧아진다**. 24틱(16분음표) 아래로는 줄이지 않고, 원래 그보다 짧은 타격은 줄이지 않는다. 줄이기가 아낀 글자의 대부분이다: 실제 드럼 네 트랙에서 줄이기를 허용하면 331자, 늘리기만 하면 113자였고 24틱 하한은 한 자도 깎지 않았다. 응답의 `notes_lengthened`·`notes_shortened`가 방향별 수다.
- **drum_fill과 소리**: 음 시작·세기는 그대로지만 렌더가 표본 단위로 같지는 않다. 늘리면 릴리스(잔향 꼬리)가 늦게, 줄이면 일찍 시작한다. 아래 수는 모두 시험 `DrumFillRenderTest`가 이름 붙인 무늬에서 잰 DLS 렌더 차이 신호의 RMS(원래 대비)이고, 시험이 이 수를 ±0.5 dB로 확인한다. **무늬 A**(쉼표 사이 짧은 타격, 132 bpm)를 다음 타격까지 늘리면: 드럼 키마다 −19.3(크래시 60)에서 −44.2 dB(사이드 스틱 48), 로우 탐 43 −21.5, 라이드 64 −22.2, 킥 41 −37.2, 스네어 45 −34.9 dB, 드럼 세트 전체 −29.3 dB, 스네어드럼 65 −40.4 dB. **무늬 B**(타격이 다음 타격까지 이어짐, 간격 120·72·96·48·48틱)를 도구가 줄이면: 키마다 −25.1(크래시 60)에서 −68.8 dB, 세트 −32.5 dB, 스네어드럼 65 −93.9 dB. 같은 무늬 B를 모두 24틱으로 자르면(도구가 스스로 하지는 않음) 키마다 −16.8(크래시 60)에서 −49.0 dB, 세트 −26.4 dB. **크래시 60 간격 무늬**(72–432틱 간격, 다음 타격 6틱 전까지 이어짐, 120 bpm): 도구 길이 −24.5(168틱 간격 → 114틱)에서 −49.3 dB, 모두 24틱으로 자르면 −13.7에서 −20.6 dB. 큰북 66·작은북 67·심벌즈 68·핸드벨은 차이가 원래 소리만큼 커서(약 0 dB) drum_fill이 거부한다. 게임 클라이언트에서는 확인하지 않았다.
- 공통 규칙: 음 시작·음높이·세기·음 수는 절대 바뀌지 않는다(바뀌면 도구가 스스로 멈춤). 템포 변경을 넘어 늘리지 않는다(`tempo_change`), 세기 0 음(끝 맞춤)과 그 앞 음은 건드리지 않는다(`velocity_0`), 조율 음표(`tuning_note`)와 `score_finalize` 시그니처(칸 첫 네 음이 0·u·2u·3u, 길이 u·u·u·5u)는 그대로, 노래 칸은 `parts`에 `song`을 적을 때만이고 길이 상한은 위 `cap`. MML로 적을 수 없는 길이는 건너뛴다(`not_writable`). `skip_parts_that_grow`(기본 true)면 글자가 늘어나는 칸은 그대로 둔다(`part_would_grow`). false면 그런 칸도 바꾸며, 마무리한 악보에서 한도 초과가 늘면 미리 보기(`dry_run`)에서도 `OVER_LIMIT`으로 거절한다.
- `dry_run` 기본 **true**(미리 보기). `dry_run: false`면 바꾸기 전에 스냅샷(`snapshot_id`). 응답: `part_reports{<칸>: {max_gap_ticks, notes, changed, chars_before, chars_after, applied, strategy, skipped{이유: 수}}}`, `chars_before/after`, `chars_saved`, `notes_changed`, `rank_before/after`, `sample`(바뀐 음 처음 10개: `part, tick, pos, name, from_len, to_len`), `onsets_unchanged`, `warnings`, `note`.

**`score_audit`**(읽기만): 입력 `track`(생략 = 전체), `rank`·`song_rule`, `stray_max_len_ticks`(기본 12), `stray_isolation_ticks`(기본 96), `max_gap_ticks`, `examples`(기본 10), `dls`(기본 true). 찾은 것은 code·파트마다 하나로 묶어(`count`, `first_pos`, `measures`, `details.examples`) 심각한 것부터 준다. `first_pos`·`measures`는 음 위치가 있는 검사에만 있고, `rank_over`·`slot_inversion`·`micro_gaps`·`drum_fill_savings`·`velocity_churn`·`unison_clash`·`tempo_mid_note`는 위치를 `details`에 둔다. 게임 하한은 이 프로젝트 문서에 적힌 것만 쓴다.
- **음역 검사는 언제나 같은 기준**: `score_audit`은 처음 부를 때 마비노기 음원(DLS)을 읽어(`instruments`와 같음, 몇 초) 악기 음역을 DLS 기준으로 맞춘다. 그래서 앞에서 무엇을 불렀는지와 상관없이 결과가 같다. DLS를 읽지 못하거나 `dls: false`면 properties 음역만 쓰는데, 류트·피아노·베이스처럼 properties에 음역이 없는 악기는 `out_of_range`를 검사하지 못한다. 응답 `range_check`가 그것을 알린다: `ran`(음역 검사를 한 칸이 있는가), `dls_loaded`, `dls_error`, `sources`(`dls`·`properties`), `programs_checked`, `programs_without_range`(검사하지 않은 악기), `note`.

| code | severity | 뜻 | fix_tool |
|---|---|---|---|
| `rank_over` | warning | 고른 랭크 한도를 넘음(한 장에 안 듦) | `score_fit_suggest` |
| `slot_inversion` | warning(그것만으로 한도에 듦) / info(초과만 줆) | 파트만 바꾸면 되는 경우, `details.swaps` | `score_swap_parts` |
| `micro_gaps`·`drum_fill_savings` | info(넘친 칸이 그것으로 한도에 들면 warning) | `score_close_gaps` 기본값으로 줄어드는 글자 | `score_close_gaps` |
| `stray_note` | warning | 12틱 이하 음이 앞뒤 96틱 이상 쉼표 사이에 홀로(타악기 제외), `details.ticks`는 `score_delete_notes`에 그대로. 먼저 들어 보고 필요 없는 틱만 지운다 | `score_delete_notes` |
| `velocity_floor` | error / warning / info | 하이햇·라이드 v9 이하 안 들림(error)·v10–14 작음(info, 규칙 v15), 피아노 v8 미만(warning), 여성 마이크 121 v4 이하(error)·v5–8(warning, 화음 하한 9) | `score_transform velocity_offset` |
| `velocity_clipped` | info | x11 악기(타입 P·K)의 v12 이상: v11에서 잘림 | `score_transform velocity_offset` |
| `kick_unlayered` | info | 킥 41에 같은 틱의 로우 탐 43·고스트 50이 없음(게임에서 킥은 v15로도 작음) | `score_put_notes` |
| `mic_note_too_long` | error(3초 넘음) / warning(2.75–3초) | 마이크 120·121 음 길이(템포로 잰 초). 틱·음·세기는 그대로 두고 `len`만 2.75초 이하로 다시 넣는다 | `score_put_notes` `mode: "merge"` |
| `note_outlasts_sound` | warning | 크기를 유지하다가 끊기는 악기(현악·관악·노래·전자 기타, 베이스 대부분)의 음을 그 음높이에서 소리가 나는 시간보다 0.25초 이상 길게 적음. 시간은 렌더로 잰 표 `src-bridge/mabibridge/engine/hold_time.properties`. `details.examples`는 가장 긴 셋(`tick`, `pos`, `name`, `sec`, `sounds_sec`). 저절로 작아지는 악기(피아노·하프·실로폰 등)와 끝없이 이어지는 악기(류트 등), 타악기, 마이크 120·121, 세기 0 음, 조율음, 시그니처는 보지 않는다. 계속 이어져야 할 자리면 음을 나누고, 아니면 `len`을 줄인다 | `score_edit_notes` |
| `signature_misfit` | warning | 시그니처로 보이는 네 음이 `score_finalize`가 이 악기에 쓰는 음높이가 아니거나 연주하지 않는 파트에 있음(`details`의 `written`, `expected`, `expected_part`) | `score_edit_notes` |
| `tuning_note_misfit` | warning | 조율음이 제 음으로 들리지 않음: 소리 없는 음높이, 음높이가 없는 악기, 다른 음 하나만 내는 악기, 연주하지 않는 파트(`expected`는 제 음이 나는 적은 음높이, 낼 수 없으면 빈 목록) | `score_edit_notes` |
| `mic_out_of_range`·`silent_note` | error | 소리가 나지 않는 적은 음(마이크 창 밖, 베이스 56–61 등) | `score_copy_range transpose` |
| `out_of_range` | warning | 악기 음역(DLS, 읽지 못하면 properties — `range_check`) 밖 | `score_copy_range transpose` |
| `velocity_churn` | info | 파트 MML의 `v` 명령이 10개 이상: 개수·쓴 글자·키마다 세기가 하나인지 | `score_transform velocity_min_change` 또는 `score_replace_range` |
| `unison_clash`·`tempo_mid_note` | warning | `score_stats`의 같은 검사. 같은 음 겹침은 두 음이 같은 틱(`same_start`)이면 하나를 지우고, 울리는 중에 다시 치면(`retrigger`) 앞 음을 짧게 다시 넣는다 | `score_delete_notes` 또는 `score_put_notes` `mode: "merge"`·`project_set_tempos` |

응답: `counts{error, warning, info}`, `findings[]`, `tracks[{track, name, program, instrument, type, chars, fits, over_by_parts}]`, `range_check`, `text`. `drum_fill_savings`의 `details`는 `notes_changed`·`notes_lengthened`·`notes_shortened`.

## 트랙 합치기 `score_merge_tracks`

마비노기에서 트랙 하나 = 악기 하나, 파트는 멜로디·화음1·화음2(노래 파트는 노래 악기용) 세 개까지다. 같은 악기(`program`이 모두 같아야 함) 트랙 두 개 이상을 한 트랙에 담는다. **멜로디·화음1·화음2만 옮기고 노래 파트는 옮기지 않는다**(대상 트랙의 노래 파트는 그대로; 다른 원본 트랙에 노래 음이 있으면 그 트랙이 지워지면서 사라지므로 `BAD_ARGUMENT`, `keep_sources: true`면 경고만).

입력: `tracks`(필수, 2개 이상, 서로 다름), `target`(결과를 담을 트랙, `tracks` 중 하나, 기본 첫째 — 이름·음량·좌우·노래 설정은 이 트랙 것), `strategy`, `order`(priority 전용), `max_len_ticks`(합치기 전 음 길이 상한, 6의 배수), `rank`·`song_rule`(판정, `score_stats`와 같음, 기본 랭크 1·트랙 기준 → 악기 트랙 1600/1200/900자), `dry_run`(기본 false), `keep_sources`(기본 false).

- **`by_voice`(기본)**: 모든 원본 파트의 음을 모은다(같은 시작 틱·같은 음은 하나로 — 긴 쪽, 같으면 센 쪽을 남김, `duplicates_merged`). 시작 틱마다 그 틱의 음을 높은 음부터, 앞 음이 끝난(비어 있는) 성부에 melody → chord1 → chord2 순으로 넣는다. 비어 있는 성부보다 음이 많으면 **바깥 음부터**(맨 위, 맨 아래, 둘째 위, …) 남기고 안쪽 음을 뺀다(`reason` `more_than_free_voices`, 성부가 모두 울리는 중이면 `no_free_voice`). 그래서 "가장 높은 성부 → 멜로디"는 그 틱에 멜로디 성부가 비어 있을 때만이다(긴 음이 멜로디에 걸려 있으면 새 높은 음이 화음1로 간다).
- **`keep_parts`**: `tracks` 순서대로, 파트는 melody → chord1 → chord2 순으로 음이 있는 파트를 대상의 다음 빈 파트에 그대로 옮긴다. 음이 있는 파트가 3개를 넘으면 `BAD_ARGUMENT`(`details.non_empty_parts`), 악보는 그대로.
- **`priority`**: `order` = `[[트랙, 파트], …]`(파트는 melody·chord1·chord2, 트랙은 `tracks` 안, 중복 불가). 첫째 → melody, 둘째 → chord1, 셋째 → chord2 그대로. 넷째부터는 음마다 그 음 길이 전체가 비어 있는 첫 성부(melody → chord2)에 넣고, 없으면 뺀다(`no_free_voice`). 앞 쌍에 이미 넣은 음과 시작 틱·음높이가 같은 음은 하나로 친다(`duplicates_merged` — 게임에서는 한 음이 다른 음을 끊으므로). `order`에 없는 파트의 음은 뺀다(`not_in_order`).
- 한 성부 안에서 1–5틱 쉼표(MML로 쓸 수 없음 — 가장 짧은 길이 6틱)는 앞 음을 늘려 메운다(`gaps_closed`).
- 원본 트랙(대상 말고)은 지운다. 뒤 트랙 번호가 당겨지고(`renumbered`: `{"옛 번호": 새 번호 | null(지워짐)}`), compare 매핑 키와 트랙별 `song_rule`도 따라 바뀐다(`mapping_after`). `keep_sources: true`면 원본은 그대로 두고 대상만 바꾼다(복사).
- 바꾸기 전에 스냅샷을 자동으로 남긴다(`snapshot_id`, `restore`로 원본 트랙까지 되돌림). `dry_run: true`면 실제로 바꿔 세어 본 뒤 되돌린다(스냅샷 없음).
- 응답: `strategy`, `tracks`, `target`, `result_track`(지운 뒤 번호), `name`, `program`, `instrument`, `sources[{track, name, volume, panpot, notes, chars}]`, `parts{melody·chord1·chord2·song: {notes, chars, limit, over_by}}`, `fits`, `over`, `rank_limits`, `mapping[{from_track, from_part, to_part, notes}]`, `notes_in`, `notes_out`, `dropped_count`, `dropped_by_source{"T6 chord1": n}`, `dropped`(처음 20개 `{tick, pos, len, pitch, name, vel, from_track, from_part, reason}`), `duplicates_merged`, `length_capped`, `gaps_closed`, `max_len_ticks`, `keep_sources`, `removed_tracks`, `renumbered`, `snapshot_id`·`snapshot`, `warnings`(`rank_over`, 같은 음 겹침 `unison_clash`, `dropped`, `gaps_closed`, `volume_differs`(트랙 음량이 다르면 — 결과는 대상 음량), `song_not_merged`). `compare_summary`는 없다.
- 오류: `BAD_ARGUMENT`(트랙 1개·중복, 다른 악기, `target`이 `tracks` 밖, priority에 `order` 없음·다른 전략에 `order`, `order` 형식·노래 파트, `max_len_ticks`가 6의 배수가 아님, 원본 노래 파트, keep_parts 4파트 이상), `NO_TRACK`, `MML_GENERATE_FAILED`(되돌림).

## MML 글 가져오기 `track_import_mml`

다른 사람·전문가 악보는 트랙마다 `MML@멜로디,화음1,화음2[,노래];` 글로 온다. 글을 MabiIcco 자신의 해석기(`MMLTrack.setMML`, MML 가져오기 대화상자와 같음)로 읽어 트랙을 더한다.

입력: `mml`(한 장) 또는 `sheets`(자브키엘 악보집의 장들, 순서대로, 64장까지) — 둘 다 주면 `mml`이 1장. `program`(필수), `name`(기본 `Track<n>`), `song_program`(기본 −1), `panpot`, `volume`, `insert_at`(1부터, 기본 맨 뒤, 그 자리 뒤 트랙 번호가 하나씩 밀림 → `renumbered`·`mapping_after`), `rank`·`song_rule`(글자 수를 볼 기준), `change_finalized`.

글이 길면 `mml`·`sheets` 대신 `in_mml`에 파일 경로 하나 또는 장 순서대로 적은 경로 목록을 준다. 파일마다 UTF-8 글로 `MML@...;` 하나가 들어 있어야 하고, 한 번에 모두 합쳐 1 MB, 음·쉼표·템포 명령 50,000개까지다. 이때 `parse_warnings`는 처음 5개만, 파일의 글(`token`·`message`) 대신 명령의 종류 `command`(예: `volume`)로 적는다.

- **악보집**: 장마다 파트끼리 이어 붙인다(MabiIcco 악보집 가져오기 `MMLText.join`과 같음). MML은 앞에서부터 읽는 글이라, 뒤 장은 앞 장이 남긴 `o`·`l`·`v`·`t` 상태를 이어받는다(장 경계가 토큰 한가운데여도 붙여서 읽음). 그래서 2장짜리 `["MML@v10o5l16cdef,o3l4c;", "MML@gab>c,eg;"]` = `"MML@v10o5l16cdefgab>c,o3l4ceg;"`(음·글자 수 같음).
- 공백·줄바꿈은 지운다(`whitespace_removed`). `MML@`로 시작하지 않음, MML에 없는 글자(`a`–`g`, `n`, `r`, `t`, `o`, `l`, `v`, `<`, `>`, `&`, 숫자, `.`, `+`, `#`, `-`만 됨 — `details.bad_chars`), 파트 5개 이상, `;` 뒤에 글자(여러 트랙을 한 글로 줌), 음이 하나도 없음 → `BAD_ARGUMENT`, 악보는 그대로.
- 4번째(노래) 파트에 음이 있는데 악기가 노래·코러스(V/C)가 아니고 `song_program`(코러스 C 악기)도 없으면 `BAD_ARGUMENT`. 악기가 쓰지 않는 파트(실로폰의 화음 등)는 경고 `part_not_played`.
- **템포**: 글의 `t`는 MabiIcco 가져오기처럼 **악보 전역 템포 목록**에 들어간다(같은 틱은 바뀜, 모든 트랙에 적용). `tempos`(글 안 템포), `score_tempos_before`·`score_tempos_after`, `tempo_changed`, 경고 `tempo_merged`. 글이 0틱 템포 없이 시작하면 처음은 120(게임 기본)이다 — 예: 5마디에서 처음 `t94`가 나오면 1–4마디는 120.
- `parse_warnings`: MabiIcco 해석기(`MMLEventParser`)가 stderr에만 찍고 무시하거나 건너뛰는 토큰(`v` 0–15 밖, 숫자 없는 `o`·`l`·`t`·`v`, 템포 1–1000 밖·32–255 밖, 해석 실패한 음)을 `{part, sheet, index(그 장의 파트 안 글자 위치), token, message}`로(처음 30개, 수는 `parse_warning_count`). 건너뛴 음은 시간을 진행시키지 않는다.
- 더하기 전에 스냅샷을 자동으로 남긴다(`snapshot_id`).
- 응답: `track`(새 번호), `name`, `program`, `instrument`, `instrument_type`, `song_program`, `sheets`, `sheet_chars`(장마다 파트 글자 수), `parts{melody·chord1·chord2·song: {notes, input_chars, chars}}`(`chars` = MabiIcco가 다시 만든 MML 글자 수 — 줄여 쓰기 때문에 `input_chars`와 다를 수 있음), `notes`, `rank_limits`, `fits`, `tempos`, `score_tempos_before/after`, `tempo_changed`, `parse_warning_count`, `parse_warnings`, `whitespace_removed`, `renumbered`, `snapshot_id`·`snapshot`, `warnings`(`tempo_merged`, `rank_over`, `unison_clash`, `part_not_played`, `whitespace_removed`, `parse_warnings`).

## 합주 마무리 `score_finalize` — 시그니처와 끝 맞춤

곡을 다 만든 뒤 **한 번** 부른다. **시그니처와 끝 맞춤은 이 도구만 넣는다**(다른 도구는 넣지 않는다). 있는 음은 지우거나 바꾸지 않는다. 사용자가 원하지 않으면 `signature: false` 또는 `end_padding: false`.

| 입력 | 기본 | 뜻 |
|---|---|---|
| `signature` | true | 머리 마디와 시그니처 |
| `end_padding` | true | 끝을 세기 0 음으로 맞춤 |
| `velocity` | 12 | 시그니처 음 세기 1–15, 일반 악기(세기 규칙 x8) 기준. 세기 규칙이 다른 악기(x11: 실로폰 77 등)는 같은 MIDI 세기에 가장 가까운 값으로 바꿔 적는다(v12 → v9, 응답 `tracks[].velocities`·`velocity_rule`). 그 뒤 악기별 보정 `velocity_offset.<번호>`(시그니처 표 `signature_home.properties`: 마이크 121·120은 −3 — 목소리 샘플이 같은 세기의 악기보다 훨씬 커서 세 단계 낮게 적는다, 기본 v12 → v9; 드럼 27은 +3 — 스네어 세 번과 크래시 모두, 기본 v12 → v15)를 더하고 1–15로 자른다(`tracks[].velocity_offset`). 시그니처의 모든 음이 이 값을 따른다. 쓴 세기가 다르면 짧은 응답에도 `requested_velocity`와 `velocities`가 나온다. `score_audit`이 작다고 할 세기(피아노 21은 8 미만, 마이크 121은 9 미만)면 `velocity_note`로 알리고 적은 그대로 둔다 |
| `on_existing_tuning` | `"skip"` | 틱 0에 MabiIcco 조율음(같은 음 붙임줄 4개 이상)이 있을 때: `skip`(시그니처 안 넣음) \| `prepend`(그 앞에 넣음) |
| `dry_run` | false | 같은 보고만 하고 악보는 그대로(저장하면 바이트까지 같음) |
| `rank`, `song_rule` | `"1"`, 트랙 기준 | 글자 수 판정(`score_stats`와 같음) |

**시그니처란**: 사람이 만든 합주 악보는 곡 앞에 짧은 "조율" 구간을 둔다 — 연주가 시작되기 전에 모두가 같은 소리를 듣고, 누군가의 연주가 실패했으면 곡이 시작되기 전에 알 수 있게. 이 도구는 고정된 짧은 구간 **"bridge"**를 모든 트랙에 넣는다: 들리는 음 시·레·솔(B·D·G)을 짧게, 그다음 미(E)를 길게.

- **단위 u**(틱 0 템포 — 템포가 적혀 있지 않으면 기본 120, 응답 `signature.bpm`·`bpm_default`): 85 미만 32분음표(12틱), 170 미만 16분음표(24틱), 그 이상 8분음표(48틱). 0·u·2u에 B·D·G(길이 u), 3u에 E(길이 5u) — 구간은 8u에서 끝난다.
- **머리 마디**: 틱 0 박자의 온마디 n개(n × 마디 ≥ 8u + 96틱인 가장 작은 n ≥ 1; 4/4·120이면 1마디, 2/4면 2마디, 4/4·180이면 2마디)를 앞에 넣는다. 모든 음·템포 변경·박자 변경·마커가 그만큼 뒤로 밀린다(MabiIcco 자신의 마디 넣기 `MMLScore.addTicks`, 음의 위치·길이는 그대로 — 셋잇단 격자처럼 6틱 격자 밖의 위치도 그대로). 틱 0 템포·박자는 머리 마디에도 그대로 쓰인다. **그래서 이 도구 뒤에는 마디 번호가 n만큼 커진다**(응답 `signature.measures_inserted` — 언제나 1은 아니다). 곡 전체를 렌더하면 이 마디들(1부터 `measures_inserted`까지)이 메타의 `lead_in_measures`에 적힌다. 머리 마디에 곡의 음을 넣으면 목록은 그 마디 앞에서 끝난다. 틱 0 템포가 적혀 있으면 **같은 템포를 원래 첫 틱(머리 마디 끝)에도 둔다**: MabiIcco의 마디 지우기는 지운 범위 안의 템포를 함께 지우므로, 이것이 있어야 머리 마디를 지운 뒤 원래 템포가 틱 0에 남는다. 그 `t` 명령 값은 트랙마다 3–7자(잰 값)이고 글자 수 판정에 들어가며 `signature.lead_in_tempo{status, tick, bpm, chars_total, tracks[{track, chars, by_slot}], no_room, why}`로 알린다(템포가 기본 120이라 적혀 있지 않으면 넣지 않음). **머리 마디의 쉼표는 들어가는데 이 복사 때문에 한도를 넘는 칸이 생기면 복사만 빼고**(`status: "omitted"`, `no_room[{track, slot, chars, limit, over_by}]`) 머리 마디와 시그니처는 넣는다. 그때는 경고 `tempo_copy_omitted`가 붙는다: 나중에 MabiIcco에서 머리 마디를 지우면 시작 템포가 기본 120이 되므로 알려 준 값을 다시 넣어야 한다. 박자는 MabiIcco 마디 지우기가 틱 0 박자를 지우지 않으므로 따로 둘 것이 없다.
- **트랙마다**: 음높이 악기는 B·D·G를 한 옥타브 안에서 올라가고, E는 G보다 장6도 위(낼 수 없으면 G보다 단3도 아래). 옥타브는 **악기만으로** 정한다(트랙의 음과 무관해서 어느 악보에서나 같은 소리): 네 음을 모두 낼 수 있고(들리는 음 모드와 같은 표·음역 — 베이스 무음 구간 같은 무음 음은 고르지 않음) 네 음의 평균이 그 악기의 시그니처 기준음(`src-bridge/mabibridge/engine/signature_home.properties`, 악기 번호 → 들리는 MIDI 음)에 가장 가까운 것(같으면 높은 쪽, 표에 없는 악기는 낼 수 있는 들리는 음역의 가운데). 표의 처음 값은 손으로 만든 기준 구간과 같게 정했다: 플룻 B5 D6 G6 E6, 피아노 B4 D5 G5 E6, 류트 B3 D4 G4 E5, 베이스 B1 D2 G2 E3, 여성 마이크 121 B4 D5 G5 E5(남성 마이크 120은 C#5까지만 울려 D5를 못 내므로 가장 가까운 B3 D4 G4 E4). 노래·마이크·코러스 트랙은 같은 음을 노래 칸에. 드럼(27)은 스네어(45) 세 번 + 크래시(60), 세기는 모두 `velocity` + 3(기본 15) — 키는 드럼 키 표(`drum27_keys.json`)에서. 고정음·음높이 없는 악기(빈 병, 핸드벨, 타악기 P 등)는 건너뛰고 이유를 적는다. 칸은 멜로디가 한도에 들면 멜로디, 아니면 그 트랙의 다른 칸.
- **글자 수**: 머리 마디도 비지 않은 칸마다 글자(쉼표)를 더한다. **머리 마디의 쉼표만으로(템포 복사 없이도) 한도를 넘게 되는 칸이 하나라도 있으면 시그니처를 하나도 넣지 않고**(`status: "skipped"`, `lead_in_over[{track, slot, chars, limit, over_by}]`, 악보 그대로) 이유를 알린다. 아니면 들어가는 트랙마다 넣고, 자리가 없는 트랙은 건너뛰며 알린다(`status: "partial"`). 이미 한도를 넘던 칸은 `warnings`의 `already_over`로 알리고, 머리 마디로 초과가 늘어나면 시그니처를 생략한다. 초과한 칸에는 끝 맞춤도 넣지 않는다. 어느 트랙에도 못 넣으면 머리 마디도 넣지 않는다.
- **다시 부르면**: 이 도구의 시그니처를 알아보고(`status: "already_present"`) 다시 넣지 않는다. 시그니처가 없는 트랙(앞서 건너뛴 트랙, 뒤에 더한 트랙)은 `reason`에 이름으로, `tracks[]`에 `skipped`로 알린다. 악기에 맞지 않는 시그니처·조율음은 경고 `signature_misfit`·`tuning_note_misfit`으로 알리고 그대로 둔다. 악기를 바꾼 뒤 다시 불러 새 시그니처가 들어가면 전 악기의 네 음은 새 머리 마디만큼 뒤로 밀려 남고, 지울 때까지 계속 경고에 나온다.
- **`skipped`는 시그니처만**: 시그니처가 `skipped`·`existing_tuning`이어도(조율음이 있거나 자리가 없음) 끝 맞춤은 그대로 한다(`end_padding: false`가 아니면).
- **빼고 싶으면**: `signature: false`로 부르거나, 이미 넣었으면 그 전 스냅샷으로 `restore`(응답 `snapshot_id`). 저장한 뒤라면 MabiIcco에서 **넣은 머리 마디 수(`measures_inserted`)만큼 1마디를 지운다**(머리 마디에는 시그니처 말고 아무것도 없다). 위의 템포 복사 덕분에 템포·박자·마커·음은 finalize 전과 같아진다(시험 `FinalizeRemovalTest`가 저장 바이트까지 같음을 확인).

**끝 맞춤**: 사람 악보는 모든 파트가 같은 순간에 끝나도록 짧은 **무음 음(세기 0)**을 둔다 — 먼저 끝난 연주자가 합주 상태에서 먼저 빠지지 않게. T_end = 모든 트랙에서 가장 늦은 음 끝. 음이 있는 트랙의 마지막 음 끝이 T_end보다 6틱 넘게 이르면 세기 0 음 하나(길이 6틱, T_end에 끝남, 그 트랙 마지막 음의 높이)를 한도에 들고 글자가 가장 적게 드는 칸에 넣는다(노래·마이크·코러스는 노래 칸). 그 앞 쉼표가 1–5틱이라 MML로 쓸 수 없으면 마지막 음 바로 뒤에서 시작해 T_end까지(7–11틱). 넣을 칸이 없으면 건너뛰고 알린다. 세기 0 음은 MML(`v0`)·저장·다시 열기·`score_split_sheets`에서 그대로 남고, 다른 음의 세기는 바꾸지 않는다(그 칸의 마지막 음이라 뒤에 오는 음이 없다). 렌더에서는 소리가 없다. 다시 부르면 그 음을 알아보고 `already_present`로 알린다. **빼고 싶으면** 끝 맞춤을 넣은 트랙(`padding.tracks[].status: "added"`, 칸 `slot`)마다 그 칸의 마지막 음(세기 0, 위치 `pos`)을 지운다(`score_delete_notes`의 `ticks`에 `tick`, `change_finalized: true`).

**마무리한 악보 고치기**: 본문은 그대로 고치면 되고, 마디 번호는 머리 마디를 넣은 뒤의 번호다. 악보에는 마무리했다는 기록이 없어서, 끝 맞춤 음은 모양으로 알아본다. 세기 0이고 길이가 6–11틱인 그 트랙의 마지막 음이다. **마무리한 적이 없는 악보에서도, 손으로 넣은 음이라도** 이 모양이면 지키며, 바꾸려면 `change_finalized: true`가 있어야 한다.

- 음을 쓰는 여덟 도구(위 "음을 쓰는 도구의 공통 인자")는 모두 시그니처나 끝 맞춤 음을 건드리는 변경, 시그니처 안에 음을 넣는 변경, 함께 끝나는 자리를 움직이거나 트랙의 끝을 거기서 떼어 놓는 변경을 `FINALIZED`로 거절하고 아무것도 바꾸지 않는다. 처음부터 그 자리에 닿지 않은 트랙은 막지 않는다. 함께 끝나는 자리는 시그니처나 곡 끝의 끝 맞춤 음이 있는 악보에서 두 트랙 이상이 끝나는 곳이다. 다른 악기의 시그니처만 남은 악보도 마무리한 악보로 본다.
- `track_set`도 시그니처나 MabiIcco 조율음을 내는 악기를 바꾸거나, 음이 있는 파트가 연주·내보내기에서 빠지게 하면(연주할 악기가 없는 노래 파트를 노래 제외로 바꾸는 경우도 포함) `FINALIZED`로 거절한다. 시그니처도 조율음도 없는 트랙의 악기 변경과, 맞지 않던 시그니처를 제 악기로 되돌리는 변경은 그대로 통과한다.
- 트랙 전체에 `score_transform`을 쓸 때는 머리 마디 다음 마디를 `from_measure`로 준다. 없으면 시그니처에 닿아 거절된다. `score_fit_suggest`가 추천하는 호출에는 이 값이 들어 있고, 끝을 지켜야 하면 `to_measure`도 들어 있어서 받은 그대로 차례로 부르면 된다.
- `track_import_mml`로 더하는 트랙은 같은 시그니처로 시작하는 MML만 받는다. 글의 시그니처는 새 트랙의 악기에 `score_finalize`가 쓰는 음높이여야 하고, 조율음은 그 악기에서 제 음으로 들려야 한다. 이 두 가지는 마무리하지 않은 악보와 빈 악보에서도 본다. 다르면 `FINALIZED`, `change_finalized: true`면 글 그대로 더하고 `warnings`로 알린다.
- 한도 초과가 생기거나 늘면 `change_finalized: true`를 주어도 `OVER_LIMIT`으로 거절한다. 템포를 바꾸는 호출(`project_set_tempos`, 템포가 든 `track_import_mml`)은 모든 트랙의 한도를 본다. `rank`를 주지 않은 호출 뒤에 트랙이 전에 들던 낮은 랭크에 더는 들지 않으면 경고 `fewer_ranks`가 붙는다.
- 시그니처나 끝을 일부러 바꿀 때, 예를 들어 스스로 곡 끝에 닿는 가장 긴 트랙을 줄일 때는 같은 호출에 `change_finalized: true`를 주고, 다 고친 뒤 `score_finalize`를 다시 부른다. 남아 있는 시그니처는 다시 들어가지 않고 끝만 맞춘다. 함께 끝나는 자리는 다른 트랙의 끝 맞춤 음이 잡고 있어 그대로다.
- 악기를 바꾸는 호출은 음을 고치지 않는다. 경고에 나온 자리와 음높이로 `score_edit_notes`(`change_finalized: true`)를 부르거나, 마무리하기 전 악보에서 악기를 바꾸고 `score_finalize`를 부른다. `expected_part`가 지금 파트와 다르면 `expected_part`에 `score_put_notes`로 새로 적고 옛 음을 지운다. `expected`가 비었으면 음을 지우거나 다른 악기를 고른다. 이 호출들에도 `change_finalized: true`를 준다. 악기를 바꿀 때 나오는 경고: `signature_misfit`(맞지 않음)·`signature_kept`(새 악기에도 맞음), `tuning_note_misfit`·`tuning_note_kept`, `tuning_note_advice`(맞지만 전 악기와 다른 높이로 울림. 바꿀 때 한 번 알리는 참고), `part_unplayed`(이제 연주·내보내기에서 빠지는 파트).
- **막힐 줄 알았던 호출이 그대로 될 때**: 악보만 보고는 알 수 없는 경우가 둘 있다.
  - 시그니처 없이 마무리한 악보에서 `score_merge_tracks`로 합친 트랙의 그 자리에 빈 파트가 없으면, 하나뿐인 끝 맞춤 음이 빠질 수 있다(`dropped`에 `vel` 0으로 나온다). 그러면 마무리한 악보라는 표시가 남지 않아 곡 끝을 옮길 수 있고, 한도 초과도 경고만 한다. 합친 뒤 `score_finalize`를 다시 부른다.
  - 곡 끝을 `change_finalized: true`로 일부러 옮기면 다른 트랙의 예전 끝 맞춤 음은 곡 끝보다 앞에 남는다. 그 트랙에 뒤이어 음을 넣으면 예전 음은 보통 무음 음이 되어 더는 지키지 않고, 지워지지도 않는다. `score_finalize`를 다시 부르면 끝을 새로 맞춘다. 예전 음이 필요 없으면 지운다.

**응답**: `ok`, `dry_run`, `changed`(이번 호출이 악보를 바꿨는지 — dry_run이면 언제나 false), `would_change`(실제로 부르면 바뀌는지 — dry_run이 아니면 `changed`와 같음), `rank`, `signature{status(added·partial·skipped·already_present·existing_tuning·disabled), reason, bpm, bpm_default, unit_ticks, unit, measures_inserted, shift_ticks, measure_signature, passage_ticks, lead_in_over, lead_in_tempo, existing, tracks[{track, name, program, instrument, kind(pitched·voice·drums), status, slot, sounding(음 이름 4개 또는 snare·crash), written, velocities, requested_velocity, velocity_rule, velocity_offset, velocity_note, timbre, target_pitch, target_source(home_table·range_middle), chars_added, reason(자리가 없으면 "melody에 넣으면 melody 1612/1600자(12자 초과); …"처럼 칸마다), detail}]}`, `padding{status(done = 이번에 넣음·skipped = 넣은 것 없이 자리가 없는 트랙만·already_present = 전에 넣은 것이 있음·nothing_to_do·no_notes·disabled), end_tick, end_pos, tracks[{track, name, status(added·skipped·already_present·not_needed·no_notes), end_tick, slot, tick, pos, len, pitch, pitch_name, chars_added, reason, cost_by_slot}]}`, `chars[{track, name, song_rule, before, after, added, fits_before, fits_after, over_after}]`(칸별 실제 MML 글자 수), `snapshot_id`·`snapshot`(dry_run이 아니면 바꾸기 전에 자동으로 남김), `warnings`(`already_over`, `existing_tuning`, `signature_misfit`, `tuning_note_misfit`, `song_rule_voice` — 마이크·노래·코러스 트랙에 `song_rule: "song_excluded"`를 주면: 그 악기는 노래 칸만 연주해서 끌 수 없음; 같은 경고가 `score_stats`·`score_split_sheets`·`score_fit_suggest`·`score_copy_range`에도), `text`.

## 스냅샷

| 도구 | 설명 | 입력 예 |
|---|---|---|
| `snapshot` | 지금 상태를 저장(메모리 + `runtime/snapshots/*.mmi`) | `{"label": "27~34 편곡 전"}` |
| `restore` | 스냅샷으로 되돌린다. 트랙별 `song_rule`과 compare 매핑도 그때로(응답 `restored`, `mapping`) | `{"id": 1}` |
| `snapshot_list` | 스냅샷 목록 | `{}` |

**스냅샷 파일이 가는 곳**: `--snapshots <폴더>`를 주지 않으면 **브리지 클래스를 읽은 jar가 있는 폴더** 기준
`<jar 폴더>/bridge/runtime/snapshots/`(`Main.baseDir()`: jar의 부모 폴더, 클래스 폴더로 돌리면 그 부모 —
작업 폴더와 무관). 설치 폴더의 `MabiIccoBridge.jar`면 `<설치>/bridge/runtime/snapshots/`, **jar 사본**
(예: `bridge/runtime/copy1/MabiIccoBridge_copy1.jar`)이면 `bridge/runtime/copy1/bridge/runtime/snapshots/`이 된다(로그 기본값
`…/bridge/runtime/log/bridge.log`도 같다). 렌더 기본 폴더도 jar 폴더 기준(`MABIBRIDGE_OUT`이 없으면 프로젝트 파일의 `render.dir`, 그것도 없으면 `<jar 폴더>/output/render`)이라 사본에서는
엉뚱한 곳을 가리킨다. 사본에서는 `--snapshots`·`--render-dir`(또는 `render_wav`의 `out_dir`)를 직접 준다. 서버 시작 줄
(stderr, `McpClient`의 `.err`)의 "스냅샷 …"에 실제 폴더가 찍힌다.

## 비교 (compare 모듈 `mabibridge.compare`가 연결되어야 동작, 없으면 `NOT_WIRED`)

| 도구 | 설명 | 입력 예 |
|---|---|---|
| `compare_set_mapping` | 악보 트랙 ↔ 참조 트랙 대응표를 통째로 바꾼다 | `{"mapping": {"1": {"melody_from": [2], "chords_from": "all"}, "2": {"melody_from": [18], "match_parts": "any"}, "3": {"chords_from": [5, 6]}}}` |
| `compare` | 참조와 마디 범위로 비교(멜로디·화음·겹침·교차·음역·글자 수). 기본은 들리는 음 기준 | `{"from_measure": 27, "to_measure": 34, "tracks": [1, 2, 3]}`, `{"from_measure": 25, "to_measure": 32, "measure_offset": 2}` |
| `compare_suggest_mapping` | 매핑을 모르는 악보에서 악보 트랙마다 참조 트랙 후보 상위 3개를 제안한다(저장하지 않음) | `{"from_measure": 25, "to_measure": 32, "measure_offset": "auto", "octave_tolerant": true}` |

**compare·compare_suggest_mapping의 선택 인자**:

| 인자 | 뜻 | 기본 |
|---|---|---|
| `pitch_mode` | `"sounding"`: 악보 음을 악기별 들리는 음으로 바꿔 원곡(참조 MIDI는 원래 들리는 음)과 비교한다. 무음 구간 음은 비교에서 빼고 `silent_notes`로 센다. 고정음·음높이 없음·효과음 악기(빈 병·핸드벨·드럼·북·심벌즈·새소리) 트랙은 음높이 비교(멜로디 일치·화음 커버리지)를 하지 않고 `pitch_compare_skipped`에 이유를 적는다(타악기 타입 D·P·M 트랙은 pitch_mode와 무관하게 언제나 `kind: "drum"`으로 적힌다). `"written"`: 적은 음 그대로(예전 동작) | **`"sounding"`**(바뀐 유일한 기본값). 인자가 없으면 매핑 항목의 `pitch_mode`(모든 항목이 같은 값일 때), 그것도 없으면 sounding |
| `measure_offset` | 정수: **악보 마디 = 참조 마디 + 이 값**(악보가 원곡보다 2마디 늦게 시작하면 2). `from_measure`·`to_measure`는 **참조 마디**이고 악보 쪽은 offset을 더해 자른다. `"auto"`: −4에서 +4(`auto_offset_max`로 ±n) 중 맞은 음이 가장 많은 값(옥타브 무시: 음이름이 같고 시작 차 6틱 이하인 1:1 짝 수, 매핑의 멜로디 트랙들 합 — 매핑이 없으면 악보 트랙마다 가장 잘 맞는 참조 트랙의 합; 같으면 0에 가까운 값)을 찾는다. `"auto"`는 1마디부터 비교할 때도 음수 차를 찾고, 악보 시작보다 앞이 되는 참조 마디는 비교에서 뺀다(실제로 비교한 마디가 `range`, 뺀 것은 `notes_skipped`와 요약문). 매핑에 저장한 음수 차도 같다. 인자로 직접 준 음수 차로 악보 시작보다 앞이 되면 `BAD_ARGUMENT`이고 메시지가 쓸 수 있는 `from_measure`를 알려 준다 | 0(인자가 없으면 매핑 항목의 `measure_offset`, 항목마다 다르면 트랙마다 자기 값, 없으면 0) |
| `octave_tolerant` | true면 음이름이 같고 12의 배수만 다른 음(시작 차 6틱 이하)도 짝으로 인정해 `matched`로 세고, 그 수를 `octave_shifted`로 따로 적는다(틀린 음과 옥타브만 다른 음을 구분) | false |
| `auto_offset_max` | `measure_offset: "auto"`가 찾는 범위 ±n(1–64 JSON 정수). auto가 아닐 때 주면 `BAD_ARGUMENT`. 원곡 구간을 수십 마디 잘라낸 악보는 크게 준다(예: 64). **찾는 값은 범위 전체에 하나**다(구간마다 다른 차는 찾지 않음 — 잘린 악보는 구간마다 범위를 나눠 따로 부른다). 차 하나마다 짝짓기를 한 번 하므로 걸리는 시간은 후보 수(최대 2n + 1)에 비례한다 | 4 |

**auto 알림(`notes_skipped`와 compare의 요약문 "주의:")**: (1) 모든 후보 점수가 0이면 "measure_offset auto: −n\~+n의 모든 후보에서 맞는 음이 0개라 0으로 비교함(…)"(예전에는 말없이 0). (2) 고른 값이 ±n 끝이면 "찾는 범위(±n)의 끝이라 더 먼 마디 차가 맞을 수 있음". (3) 고른 차의 악보 쪽 범위가 악보의 마지막 음 마디를 넘으면 "악보 쪽 범위 a\~b마디가 악보의 마지막 음 마디(m)를 넘음". (4) 범위가 짧아 시험하지 못한 음수 차가 있으면 "시험하지 않은 마디 차(auto): …"와 그것까지 시험할 `to_measure`.

호출에서 준 값이 매핑 항목의 값보다 앞선다. 매핑 항목마다 `measure_offset`이 다르면 멜로디·화음·겹침·교차·음역을 트랙마다 자기 마디 차로 비교하고, 그 값을 `measure_offset_by_track`과 `notes_skipped`에 적는다(이때 `measure_offset_used`·`score_range`·`score_measure`는 차 0 기준). 매핑 항목마다 `pitch_mode`가 다르면 화음을 어느 기준으로 비교했는지 `notes_skipped`에 적는다. 응답 추가 필드: `pitch_mode`, `measure_offset_used`, `measure_offset_auto`, `measure_offset_scores`(auto일 때 차마다 점수, 아니면 null), `score_range`(악보 쪽 마디 범위), `octave_tolerant`, `pitch_compare_skipped[]`(`track`, `program`, `instrument`, `kind`(`fixed`·`unpitched`·`sfx`, 타악기는 `drum`), `reason`), `sounding_warnings[]`, `summary.silent_notes`, `summary.melody.octave_shifted`, `melody_tracks[]`의 `pitch_mode`·`measure_offset`·`silent_notes`·`octave_shift_main`(음이름이 같고 시작 차 6틱 이하인 짝에서 가장 많은 음높이 차 = 악보 − 원곡, 반음; 옥타브만 다른 wrong도 센다)·`octave_shift_counts`(차별 짝 수, 키 `"0"`, `"+12"`, `"-24"` …), `measures[]`의 `score_measure`(그 참조 마디에 해당하는 악보 마디)·`silent_notes`, 판정 항목의 `score_written`·`score_written_pitch`(`score`·`score_pitch`는 비교에 쓴 음 = sounding이면 들리는 음). `measures[].measure`와 `range`는 참조 마디이고, 요약문(`text`)은 마디 차가 있으면 "참조 25–32마디(악보 27–34마디)", "참조 27마디(악보 29마디)"처럼 두 번호를 함께 쓴다. 판정 항목의 `pos`는 참조 위치, `score_pos`는 악보 위치. 겹침·교차·음역 검사는 언제나 **적은 음** 기준이다(음역은 적은 음으로 정해져 있으므로).

**`sounding_warnings`(compare)**: `{code, track, program, instrument, count, positions(최대 10개, "마디:박:틱 적은 음"), timbres, message}`. `code`는 `"silent_note"`(무음 구간에 적혀 소리가 나지 않는 음, `count` = 음 수) 또는 `"timbre_mix"`(전자 기타·가야금·베이스 트랙에서 default·alt 두 세트를 함께 씀 — 음색이 다르니 알리는 정보, 의도일 수 있음. `timbres` = 세트별 음 수, `count`·`positions` = 적은 쪽). 비교 방식과 상관없이 악보 사실로 낸다.

**쓰기 응답의 `compare_summary`**: `pitch_mode`·`measure_offset_used`가 붙는다(`summary.union`도, 아래 "합산(중복 제거) 일치"). 호출 인자가 없으므로 매핑 항목의 `pitch_mode`(모든 항목이 같은 값일 때)와 `measure_offset`(항목마다 다르면 트랙마다 자기 값), 없으면 sounding·0을 쓴다. `measures`는 악보 마디이고, 마디 차를 빼서 참조 마디로 바꿔 비교한다(참조 1마디보다 앞이 되는 마디는 뺀다). `summary.silent_notes`, `summary.melody.octave_shifted`도 있다.

**매핑 항목**: `melody_from`(멜로디를 비교할 참조 트랙들), `chords_from`(화음 기준 참조 트랙들 또는 `"all"`, 생략하면 `"all"`), 선택 `pitch_mode`(`"sounding"`|`"written"`)·`measure_offset`(−64에서 64까지의 정수, `"auto"`는 안 됨)(compare 호출에 그 인자가 없을 때와 쓰기 응답의 compare_summary에 쓰임, 저장했을 때만 `mapping_used`·`project_info.mapping`에 나옴), `match_parts`: `"melody"`(기본)는 악보 트랙의 멜로디 파트와만 짝을 맞추고, `"any"`는 그 트랙의 melody·chord1·chord2·song 어느 파트든 같은 음·같은 시작(6틱 이내)이면 `matched`로 센다. 한 원곡 트랙(예: 스트링 화음)을 여러 파트에 나눠 담았을 때 쓴다. `"any"`여도 짝은 1:1이고, 멜로디가 아닌 파트의 음은 `wrong`·`shifted`·`extra`로 세지 않는다(다른 원곡 트랙을 담았을 수 있으므로). 결과의 `mapping_used`·`project_info.mapping`에 `match_parts`가 늘 적힌다.

**compare 판정 규칙**:
- 멜로디 일치: 참조 음마다 ① 같은 음·시작 차 ≤ 6틱 → `matched`, (octave_tolerant면 ①' 음이름 같고 옥타브만 다름·시작 차 ≤ 6틱 → `matched`이자 `octave_shifted`), ② 시작 차 ≤ 6틱·다른 음 → `wrong`, ③ 같은 음·시작 차 7–96틱 → `shifted`, 그 밖 → `missing`. 짝 없는 악보 멜로디 음은 `extra`. "같은 음"은 pitch_mode에 따라 들리는 음 또는 적은 음.
- **세기 0 음 제외**: 악보의 세기 0 음(끝 맞춤 음 등)은 비교와 매핑 제안에서 빼고, 뺀 수를 `notes_skipped`에 적는다(`score_notes`에는 `silent: true`로 들어 있다).
- **길이 0 음 제외**: 원곡 MIDI에서 켜자마자 꺼지는 음(원본 길이 `src_len` = 0, 실제로 울리지 않음)은 멜로디 짝짓기와 화음 비교에서 빼고 따로 센다. 여러 참조 트랙의 같은 시작·같은 음은 하나로 보므로, 같은 자리에 길이 0 음이 두 개 있으면 1로 센다.
- 화음 구성음: 박마다 원곡에서 울리는 음이름(옥타브 무시)과 악보 전체(타악기 트랙 제외)에서 울리는 음이름을 비교.

**compare 응답의 추가 필드**: `summary.ignored_zero_length`(멜로디 짝짓기에서 뺀 길이 0 음 수), `summary.chord_ignored_zero_length`(화음 비교에서 뺀 수, 박마다 센 합), `melody_tracks[].match_parts`·`ignored_zero_length`·`matched_by_part`(matched를 악보 파트별로, 예 `{"melody": 30, "chord1": 4, "chord2": 1}`), `measures[].melody[].ignored_zero_length`·`matched_by_part`, 판정 항목의 `part`(짝이 된 악보 음의 파트), `measures[].chords[].ignored_zero_length`. 요약문(`text`)은 화음 문장을 "27–34마디(32박) 모두 …"처럼 범위와 박 수를 함께 쓰고, 뺀 길이 0 음 수와 멜로디 아닌 파트에서 맞은 음 수를 적는다. 쓰기 도구의 `compare_summary.summary`에도 `ignored_zero_length`·`chord_ignored_zero_length`가 있다.

**합산(중복 제거) 일치 `summary.union`**: `summary.melody`는 매핑 항목(악보 트랙)마다 따로 센 합이라, 원곡 한 트랙(예: 리드)을 구간별로 여러 악보 트랙에 나눠 담거나 겹침(더블링) 트랙에도 매핑하면 같은 참조 음을 항목 수만큼 세어 분모가 늘어난다. `summary.union`은 참조 음을 한 번씩만 세고, 그 음을 `melody_from`에 둔 악보 트랙 중 **어느 하나에서든** `matched`(항목별 판정과 같은 규칙, `octave_tolerant`면 옥타브만 다른 짝 포함)였으면 맞은 것으로 센다.

- 형식: `{"tracks": [{"ref_track", "total", "matched_any", "ratio", "score_tracks"}], "total", "matched_any", "ratio", "entries"}`. `tracks`는 참조 트랙 번호 순(`score_tracks` = 그 참조 트랙을 `melody_from`에 둔 악보 트랙), `ratio` = matched_any ÷ total(소수 셋째 자리, total 0이면 `null`), `entries` = 센 매핑 항목 수. 길이 0 음은 빼고(항목별과 같음), 참조 마디 범위 안의 음만.
- 맨 위 `total`·`matched_any`는 **서로 다른 참조 트랙의 같은 시작·같은 음도 하나로** 센다(`melody_from`에 트랙 여럿을 줄 때와 같은 규칙). 그래서 `tracks[].total`의 합보다 작을 수 있다(피아노 왼손·오른손이 같은 음을 함께 치는 곳 등).
- 멜로디 비교를 하지 않았으면(참조 없음, 매핑의 `melody_from` 없음, 모든 항목이 음높이 비교 제외) `null`. 기존 `summary.melody`·`melody_tracks[]`의 수는 그대로다.
- 요약문(`text`): 멜로디 항목이 둘 이상이면 "합산(중복 제거) 일치: 원곡 N음 중 M음(P%)이 매핑한 악보 트랙 중 어디서든 일치(참조 트랙끼리 같은 시작·같은 음인 K음은 한 번만 셈) — 참조 1번 a/b(악보 트랙 1·2·3), …" 한 문장.
- 쓰기 도구의 `compare_summary.summary.union`도 같은 형식이고 바뀐 마디(참조 마디로 바꾼 것)만 센다. 두 문장 요약에는 합산 수가 항목별 수와 다를 때 "합산(중복 제거) 일치 19/19(100.0%)"를 덧붙인다.

**`compare_suggest_mapping`**: 입력 `from_measure`, `to_measure`(필수, 참조 마디), `tracks`(선택, 악보 트랙), 선택 인자 `pitch_mode`·`measure_offset`·`octave_tolerant`(위 표, 매핑 항목 값은 쓰지 않음). 악보 트랙마다 참조 트랙 전부(범위 안에 길이 있는 드럼 아닌 음이 있는 트랙)와 `match_parts: "any"` 규칙으로 짝을 맞춰 일치율 = 맞은(`matched`) 참조 음 ÷ 참조 음 수(길이 0 음 제외)를 계산한다. 참조 트랙 하나씩 따로 맞춘다(트랙끼리 악보 음을 다투지 않음). 응답: `range`, `match_parts`(`"any"`), `ref_tracks`(후보로 본 참조 트랙), `tracks[]`(`track`, `name`, `program`, `instrument`, `drum`, `score_notes`(범위 안 모든 파트 음 수), `suggestions[]`(아래 순위로 최대 3개, 맞은 음이 0인 트랙은 뺌: `ref_track`, `name`, `ratio`(소수 셋째 자리), `matched`, `total`, `by_part`, `ignored_zero_length`, `score`·`small_sample`·`rank_score`), `note`(제안이 없을 때 이유, 1위 후보도 악보 음을 조금만 덮거나 옥타브를 옮겨야만 맞을 때 그 사실), `small_sample_threshold`(그 트랙에 쓴 small_sample 기준 수, 후보를 매기지 않은 트랙은 `null`)), `suggested_mapping`(1위로 만든 대응표, 그대로 `compare_set_mapping`의 `mapping`에 넣을 수 있음), `notes_skipped`, `text`. 타악기 악보 트랙은 제안하지 않는다(sounding이면 고정음·음높이 없음·효과음 악기도). 추가: 응답 `pitch_mode`, `measure_offset_used`, `measure_offset_auto`, `measure_offset_scores`, `score_range`, `octave_tolerant`; `tracks[].sounding`(트랙 악기 요약); 후보마다 `octave_shift`(악보의 비교 음이 원곡보다 몇 옥타브 높은지, −2에서 +2. 비교 음을 옥타브 단위로 옮겨 엄격하게(같은 음) 맞춰 보고 가장 잘 맞는 차, 같으면 0에 가까운 쪽. **sounding에서 0이면 들리는 음이 원곡과 같다**)·`octave_shift_ratio`·`octave_shift_matched`(그 차에서의 일치율·맞은 수)·`octave_shifted`(matched 중 옥타브만 다른 짝, octave_tolerant일 때); `suggested_mapping` 항목에 `pitch_mode`·`measure_offset`. 그대로는 하나도 안 맞고 옥타브를 옮겨야만 맞는 악보 트랙은 그 후보들을 옮겨서 맞은 수(`octave_shift_matched`)로 순위를 매겨 보여 주고 `note`에 그렇다고 적는다. 그대로 맞는 후보가 있는 트랙에서도, 옥타브를 옮겨야만 맞는 참조 트랙이 악보 음의 3분의 1 이상을 덮으면 함께 보여 준다. 짧은 응답의 후보는 `octave_shift_matched`가 `matched`보다 클 때만 그 값을 적는다. **옥타브를 옮겨 적은(또는 옮겨 울리는) 편곡에서 트랙 짝을 찾을 때는 `octave_tolerant: true`**를 쓴다(일치율에 옥타브만 다른 짝도 들어가 제 짝이 1위가 된다). 오류: `NO_PROJECT`, `NO_REFERENCE`, `NO_TRACK`, `BAD_ARGUMENT`, `NOT_WIRED`.

**제안 순위**: 일치율(`ratio`)만으로 매기면 참조 음이 1–5개뿐인 짧은 트랙이 `1/1 = 100%`로 1위가 되어, 진짜 짝인 긴 트랙(예: 88음 중 87음 일치)이 2위로 밀린다. 그래서 후보마다
- `rank_score`(0–1) = 순위를 정하는 값. 악보 트랙의 음을 얼마나 덮는가(P, 멜로디 파트에 음이 8개 이상이면 멜로디 파트에서 맞은 비율과의 평균)를 무겁게, 참조 트랙의 음이 얼마나 쓰였는가(R)를 가볍게 본다: 1.25 × P × R ÷ (0.25 × P + R). 옥타브만 다른 짝은 0.75음으로 센다. 그래서 참조 트랙의 일부만 옮긴 파트도, 한 옥타브 옮겨 적은 파트도 제 짝을 찾는다
- `score` = `matched − 0.5 × (total − matched)`(맞은 음은 1점씩 더하고, 안 맞은 참조 음은 0.5점씩 뺀다)
- `small_sample` = `total < small_sample_threshold`, 기준 수 `small_sample_threshold` = `min(max(8, ceil(score_notes × 10%)), score_notes)`(악보 트랙 음이 8개보다 적으면 그 수가 상한이라, 악보 음을 모두 덮는 참조 트랙은 small_sample이 아니다. 예전에는 상한이 없어 5음짜리 플루트 트랙의 진짜 짝 `5/5`가 small_sample로 밀리고 `1/16`(score −6.5)이 1위가 됐다)

를 매기고, **`rank_score` 높은 순 → `matched` 많은 순 → `ratio` 높은 순 → 참조 번호 작은 순**으로 놓는다. 맨 뒤로 보내는 것은 `small_sample`이면서 맞은 음(옥타브만 다른 짝은 0.75음)이 그 참조 트랙 음의 3분의 1 이하인 후보뿐이다. `score`(언제나 `matched` 기준)와 `ratio`는 참고로 함께 보고한다. `small_sample` 후보는 `text`에 "참조 음이 적음"이라고 적는다.

**실로폰(77, 타입 K)**: 음높이가 있는 타악기라(들리는 음 +2옥타브) 일반 악기처럼 멜로디 비교·매핑 제안·`measure_offset: "auto"`·화음 커버리지·음역 검사에 넣는다(파트는 멜로디 하나뿐이라 성부 교차는 생기지 않는다). `tracks[].drum`은 false. 타악기로 빼는 타입은 드럼 D·타악기 P·모바일 타악기 M이다.

**성부 교차는 정보**: 위 파트 음이 아래 파트보다 낮아지는 곳은 전문 편곡에서도 흔하다. `summary.crossings`와 `measures[].crossings`는 그대로 세지만, 요약문(`text`)의 "문제가 많은 마디" 순위와 마디별 문제 목록에서는 빼고, "참고: 성부 교차 N곳(위 성부 음이 아래 성부보다 낮아지는 곳, 전문 편곡에서도 흔함)"으로 따로 한 문장 쓴다(없으면 "참고: 성부 교차 없음"). 상세 형식(하나로 맞춤): `참고: 성부 교차 N곳(위 성부 음이 아래 성부보다 낮아지는 곳, 전문 편곡에서도 흔함): 트랙 T K곳(처음 위치 설명[, 위치 설명…])[, 트랙 …][ 외 M개 트랙]` — 교차가 있는 트랙이 하나면 그 트랙 예시를 시작 순으로 3개까지, 여럿이면 많은 순 3트랙까지 트랙마다 첫 예시 하나. 위치 설명은 `마디:박:틱 멜로디 E4가 화음1 G4보다 낮음` 또는 `마디:박:틱 화음1 C4가 화음2 D4보다 낮음`. 교차 위치(`measures[].crossings[].pos`와 문장 속 "처음 27:4:78" 같은 위치)는 참조가 아니라 **악보 위치** 기준이다(마디 차가 있어도 악보 마디 번호. 교차가 담기는 `measures[]` 항목은 참조 마디). 쓰기 응답의 `compare_summary.text`도 문제 목록(음역 이탈·겹침·글자 수 등)에서 교차를 빼고, 교차가 있을 때만 둘째 문장 끝에 " — 참고: 성부 교차 N곳(전문 편곡에서도 흔함)"을 붙인다(두 문장 이내 유지).

**한계**: 마디 차는 곡 전체에서 하나(트랙마다 다른 값은 매핑 항목으로만)이고 박자 구성이 다르면 어긋날 수 있다(비교한 범위 안에서 박자가 다를 때만 `notes_skipped`에 알린다). `auto`는 기본 −4에서 +4만 본다(`auto_offset_max`로 ±64까지). 구간별로 다른 마디 차(`measure_offsets: [{from, to, offset}]`)는 아직 없다. 성부 교차는 적은 음 기준이다.

## 들리는 음 — 적은 음과 실제로 울리는 음

마비노기 악기는 악보에 적은 음과 실제로 울리는 음이 악기마다 다르다. 브리지는 이 표(`src-bridge/mabibridge/engine/sounding_pitch.properties`)로 쓰기(`pitch_mode`)·읽기(`sounding_*`)·비교(`compare`의 sounding)를 한다. 숫자는 적은 음의 MIDI 번호(MML `o4c` = 60).

| 들리는 음 | 악기 번호 |
|---|---|
| +2옥타브 | 22 바이올린, 23 첼로, 25 튜닝 바이올린, 26 튜닝 첼로, 77 실로폰, 90–94 여성의 목소리, 110 환상의 코러스(여성), 121 밀키웨이 마이크(여성) |
| +1옥타브 | 19 리라, 21 피아노, 24 하프, 53 축제 휘슬, 54 축제 플루트, 55 튜닝 플루트, 56 튜닝 휘슬, 80–84 남성의 음성, 100 환상의 코러스(남성), 120 밀키웨이 마이크(남성) |
| 적은 대로 | 0 류트, 1 우클렐레, 2 만돌린, 3 휘슬, 4 론카도라, 5 플룻, 6 샬루모, 18 피시스 튜바, 50 축제 류트, 51 축제 우쿨렐레, 52 축제 만돌린 |
| 구간별 | 20 전자 기타·28 가야금: 적은 음 63(D#4) 이하 +2옥타브(`default`, 맑은 음), 64(E4) 이상 −2옥타브(`alt`, 튜닝음 세트, 음색 다름) / 29 베이스: 55(G3) 이하 +1옥타브(`default`), 56–61(G#3–C#4) **무음**, 62(D4) 이상 −3옥타브(`alt`). 두 세트 모두 가장 낮은 소리가 D1(26)이다 |
| 고정음 | 7–13 빈 병(7 C4, 8 D4, 9 E4, 10 F4, 11 G4, 12 B3, 13 A3), 69–76 핸드벨(C5–C6) — 적은 음과 무관하게 한 음 |
| 음높이 없음 | 27 드럼, 65 스네어드럼, 66 큰북, 67 작은북, 68 심벌즈 |
| 효과음 | 14–17 새소리 카드 |
| 미확인 | 표에 없는 번호(모바일 `x.2`, 30–34): 적은 대로라고 가정하고 `verified: false` |

**소리 나는 적은 음 창**(0.7.0, 표의 `audible.<번호>=lo..hi`): 렌더로 적은 음 11–119를 하나씩 쳐 보아 무음이던 음. 베이스 29는 14–103 밖도 무음(56–61에 더해), 남성 음성 80–84·마이크 120은 29–61, 여성 목소리 90–94·마이크 121은 24–57, 코러스 100은 26–58, 110은 31–60 밖이 무음이다. 창 밖에 적은 음은 `pitch_mode` written이어도 음표마다 `silent: true`, `silent_notes`에 세고, 쓰면 `silent_note` 경고, `sounding`이면 `PITCH_NOT_PRODUCIBLE`. `instruments`의 `sounding`에 `audible_written{from, to, from_name, to_name}`(창이 없는 악기는 null)과 창 밖 구간이 `silent`에 더해진다. 일반 악기는 넣지 않았다(예: 플룻 5는 DLS 음역 60–95 밖 27–100도 렌더에서 울린다). 시험 `SilentRangeRenderTest`가 같은 렌더로 표를 다시 확인한다(DLS 없으면 SKIP).

출처: 악기마다 render_wav로 렌더한 WAV의 기본 주파수 측정과 MSXspirit01–05.dls 샘플 분석. 두 조사가 같은 결론이고 측정일은 2026-11-01(창은 2026-11-15). 렌더(Gervill + 마비노기 DLS) 기준이며 게임 클라이언트 소리로 확인하지는 않았다. 표를 고치는 방법은 `BUILD.md` "8. 들리는 음 표".

**클로드용 권고**: (1) 원곡 MIDI의 음을 옮겨 적을 때는 `pitch_mode: "sounding"`으로 넣는다(원곡 음 번호 그대로). (2) 적을 음을 직접 고를 때는 `instruments`의 `sounding_range`로 들리는 음역을 확인한다. (3) 베이스 56–61은 소리가 나지 않으니 쓰지 않는다(`silent_note` 경고). 베이스가 낼 수 있는 가장 낮은 소리는 D1(26)이라, 원곡의 더 낮은 음(5현 베이스의 B0–C#1)은 한 옥타브 올려 넣는다(`sounding`으로 그대로 넣으면 `PITCH_NOT_PRODUCIBLE`). (4) 전자 기타·가야금·베이스는 두 세트의 음색이 달라 한 트랙에서 섞으면 `timbre_mix`로 알려 준다. (5) 남의 편곡을 분석할 때는 `compare_suggest_mapping`에 `measure_offset: "auto"`와 `octave_tolerant: true`를 함께 주고, 후보의 `octave_shift`로 그 트랙이 원곡보다 몇 옥타브 높게 울리는지 본다.

## 렌더

| 도구 | 설명 | 입력 예 |
|---|---|---|
| `render_wav` | 지금 악보(또는 일부)를 오디오 장치 없이 WAV로 렌더하고 옆에 메타 JSON을 쓴다 | `{"from_measure": 27, "to_measure": 34, "split": "track", "name": "song_v2_27-34", "out_dir": "C:/mabi-mcp/output/render"}` |

**입력**(모두 선택):

| 인자 | 뜻 | 기본 |
|---|---|---|
| `from_measure`, `to_measure` | 마디 범위(1부터, 끝 포함) | 1마디부터 음표가 있는 마지막 마디까지 |
| `tracks` | 트랙 번호 배열 | 전체 |
| `parts` | `melody`·`chord1`·`chord2`·`song` 배열 | 전체 |
| `split` | `none`(파일 하나) · `track`(트랙마다) · `part`(트랙×파트마다) | `none` |
| `tail_sec` | 기준 끝 뒤 꼬리(여운)의 상한, 0–60초. 소리가 다 사라지면 더 일찍 끝 | 5.0 |
| `name` | 파일 이름 앞머리(경로·확장자 없이) | `<제목>_m<from>-<to>_<yyyyMMdd-HHmmss>`(곡 전체면 `_all_`) |
| `out_dir` | 출력 폴더 절대 경로 | 서버의 `--render-dir`(기본 `<MABIBRIDGE_OUT>\render`, 없으면 프로젝트 파일의 `render.dir`, 그것도 없으면 `<jar 폴더>\output\render`) |
| `overwrite` | 같은 이름 파일을 덮어쓸지 | false |

- 파일 이름: `<name>.wav`(none), `<name>__t02.wav`(track), `<name>__t02_chord1.wav`(part). 각 WAV 옆에 확장자만 `.json`인 메타.
- 범위 규칙 `start_in_range`: from 마디 시작 ≤ 음 시작 < to 마디 끝인 음만 넣고, 그 음의 끝(노트오프)은 범위를 넘어도 넣는다. 범위 앞에서 시작해 걸친 음은 넣지 않는다. 렌더 시각 0 = from 마디 시작.
- 길이: **기준 끝**(범위 끝과 마지막 노트오프 중 늦은 쪽)까지는 반드시 렌더하고, 그 뒤 활성 보이스가 없고 블록이 전부 0이면 멈춘다. `tail_sec`가 상한.
- 트랙 단위 뮤트/솔로는 무시한다. `split`이면 파일마다 신시사이저를 새로 연다(잔향·보이스 뺏기가 섞이지 않게).
- 포맷 44.1kHz · 16bit · 스테레오. 정규화·페이드 없음.

**응답**: `ok`, `split`, `out_dir`, `range`(`from_measure`, `to_measure`, `from_tick`, `to_tick`, `note_rule`, `note_start_offset_tick`, `track_mute_ignored`, `whole_song`, `range_sec`), `measures`(마디 수), `files[]`(`path`, `meta_path`, `tracks`, `parts`, `duration_sec`, `peak_dbfs`, `rms_dbfs`, `tail_sec_actual`, `notes`, `render_ms`, `lead_in_measures`), `skipped[]`(건너뛴 트랙과 이유: 음표가 없거나, 악기가 읽은 음원에 없음), `warnings[]`(읽은 음원에 악기가 없는 트랙마다 번호, 악기, 소리 나지 않은 음 수, 읽지 않은 음원. 메타 JSON에도 적는다), `render_ms`, `audio_sec`, `speed_x_realtime`.

**메타 JSON**(`schema: "mabibridge.render/1"`): `rendered_at`, `engine`, `project{title, source_path}`, `dls_files`, `audio{sample_rate, bits, channels, duration_sec, peak_dbfs, tail_sec_actual, rms_dbfs, frames, tail_sec_limit, end_base_sec, hit_tail_limit}`, `synth{class, midi_channels, large_mode, max_polyphony, load_default_soundbank, interpolation, control_rate, reverb, chorus, auto_gain_control, light_reverb, jitter_correction, latency, device_id}`, `range{...}`, `tempo_map[{tick, bpm}]`, `time_signatures[{tick, sig}]`, `measures[{measure, tick, start_sec, end_sec, sig, beats[]}]`(박 수는 그 마디의 박자표를 따른다, 시각은 렌더 시각), `lead_in_measures[]`(이 파일 앞머리에서 시그니처만 든 마디 번호, 없으면 `[]`), `tracks[{track, name, program, program_name, instrument_type, song_program, panpot, volume, parts{<파트>: {notes, channel}}}]`(그 파일에 든 트랙·파트만), `split`, `files[{path, tracks, parts}]`(같은 렌더 묶음의 모든 파일), `limitations[]`, `warnings[]`. 무음이면 `peak_dbfs`·`rms_dbfs`는 null.

**시그니처 마디 `lead_in_measures`**: 악보의 맨 처음에서 시작하는 시그니처를 찾아, 그 마지막 음과 뒤따르는 96틱 쉼이 닿는 마디까지 적는다. 곡의 음이 있는 첫 마디 앞에서 끝나고(조율음과 세기 0 음은 곡의 음으로 치지 않음), 뒤 마디에 있는 같은 가락은 곡이다. `split`이면 파일마다 따로 적는다. mabi-ear `align`이 이 목록을 읽어 그 마디를 원곡에 놓지 않는다. 목록이 메타에 없으면 이 필드를 쓰지 않는 예전 브리지가 만든 렌더다. 첫 마디의 음높이와 길이가 시그니처와 똑같으면 손으로 쓴 음악도 여기에 적힌다. 이때는 `align`에 `keep_lead_in: true`를 주어 그 마디를 다시 포함시킨다.

**오류**: `NO_PROJECT`, `NO_TRACK`, `BAD_ARGUMENT`(split·tail_sec·name·상대 경로 out_dir 등), `PROTECTED_PATH`(out_dir 또는 --render-dir이 보호 폴더 안), `FILE_EXISTS`(overwrite false인데 WAV나 JSON이 이미 있음. 렌더 전에 검사), `NOTHING_TO_RENDER`(고른 범위·트랙·파트에 음표 없음), `DLS_UNAVAILABLE`, `SYNTH_UNAVAILABLE`(신시사이저 열기 실패), `RENDER_FAILED`, `IO_ERROR`. 스택은 stderr.

**한계**: 자동 게인 때문에 split 파일의 합 ≠ 전체 파일(밸런스는 전체 파일 기준), 6.8ms보다 짧은 음은 안 울릴 수 있음, GUI WAV와 샘플 단위로 같지 않음, 모바일 타악기(타입 M)는 렌더마다 다를 수 있음, 악기마다 적은 음과 울리는 음이 다름(피아노·하프 +1옥타브, 바이올린 +2옥타브 등 — "들리는 음" 절). 자세한 것은 `BUILD.md` "7. 오프라인 WAV 렌더".

## 편곡 프로필

| 도구 | 설명 | 입력 예 |
|---|---|---|
| `score_profile` | 악보 하나의 "편곡 모양"을 수치로 뽑는다(원곡 MIDI 불필요). `.mmi`·3MLE `.mml`을 **읽기만** 하거나(현재 프로젝트는 그대로) 현재 프로젝트를 본다 | `{"path": "C:/scores/arrangement.mmi", "out_path": "C:/mabi-mcp/output/profile/arrangement.profile.json"}`, `{"from_measure": 29, "to_measure": 36}` |

**입력**(모두 선택): `path`(`.mmi` 또는 3MLE `.mml` 절대 경로. 보호 폴더 안 파일도 읽기는 된다. 생략 = 현재 프로젝트), `from_measure`·`to_measure`(생략 = 1마디부터 음표가 있는 마지막 마디까지), `out_path`(전체 JSON을 쓸 `.json` 절대 경로), `overwrite`(기본 false).

**응답**: `ok`, `out_path`(썼을 때만), `schema`(`"mabibridge.profile/1"`), `summary_text`(한국어 한 단락), `summary`(`file`, `range`, `tracks`, `tracks_with_notes`, `instruments[]`(트랙·이름·program·악기·역할·태그·음 수·적은/들리는 음역 글), `roles`, `role_text`, `chars_ratio_mean`·`chars_ratio_max`·`chars_over_rank1`, `low_parts_max`·`low_beats_ge3`, `track_polyphony_max`, `octave_correction[]`(요약), `silent_notes`, `timbre_mix_tracks`, `warnings`), 그리고 `out_path`가 없으면 `profile`(전체). 오류: `NO_PROJECT`, `BAD_ARGUMENT`(범위·상대 경로 out_path·모르는 인자), `BAD_PATH`(확장자), `FILE_NOT_FOUND`, `PARSE_FAILED`, `IO_ERROR`, `DLS_UNAVAILABLE`(`.mml`은 원본 파서가 음원 악기표를 쓰므로 DLS가 필요), `PROTECTED_PATH`(out_path가 보호 폴더 안), `FILE_EXISTS`.

**전체 JSON `mabibridge.profile/1`**:

- `file`: `path`, `name`, `format`(`mmi`/`mml`/`project`), `title`, `author`, `encoding`(3MLE의 Encoding=), `time_signature`(처음 박자. 0틱 박자 변경이 기본 박자보다 앞섬), `base_time`(파일의 time=), `time_signatures[]`, `tempos[{tick, pos, bpm}]`, `initial_tempo`, `measures`, `total_ticks`, `duration_sec`, `generated`(MabiIcco 규칙으로 MML을 다시 만들었는지).
- `range`: `from_measure`, `to_measure`, `from_tick`, `to_tick`, `measures`, `beats`, `whole_song`, `note_rule: "start_in_range"`(시작 틱이 범위 안인 음만 센다. 쉬는 마디·동시 발음·저음 겹침·보이싱은 범위 앞에서 시작해 걸친 음도 울리는 것으로 본다).
- `char_limits`: RANK_1(멜로디 1200, 화음1 800, 화음2 500, 노래 1200)과 노래 제외 기준(1600/1200/900). 글자 수는 **곡 전체** 기준(`scope: "whole_song"`).
- **글자 수 기준**: 파트마다 `chars_ratio`(노래 포함 한도 대비, 예전 그대로)·`chars_ratio_song_excluded`와 함께 `chars_ratio_default`(트랙의 `chars_rule` 기준)를 둔다. `tracks[].chars_rule`은 `score_stats` 기본과 같게 **노래 파트에 음이 있으면 `song_included`, 아니면 `song_excluded`**(1600/1200/900). `ensemble.chars_usage`(`mean_ratio`·`max_ratio`·`over_rank1`, `rule: "track_default"`)와 `summary`의 `chars_ratio_mean`·`chars_ratio_max`·`chars_over_rank1`(`chars_rule: "track_default"`), 요약문, `ProfileCli`의 `profiles.tsv`·`tracks.tsv` `chars_ratio_*` 열도 이 기준이다. 예전에는 노래 포함 한도로만 재서 `score_stats`로는 1랭크에 드는 악보가 159%로 보였다.
- `thresholds`: 저음 기준(들리는 음 < 48 = C3), 짧은 음(≤ 12틱), 화음 역할 기준(동시 발음 2.0), 베이스 기준(중앙값 ≤ 48).
- `tracks[]`: `track`, `name`, `program`, `instrument`, `instrument_type`, `sounding`(요약), `sounding_kind`, `song_program`, `song_program_name`, `song_sounding`, `panpot`, `volume`, `notes`, `written_range`·`sounding_range`(모든 파트, `{count, min, max, median, *_name}`, 들리는 쪽은 `silent`도), `velocity`(`mean`, `sd`, `histogram[16]`), `density`(마디당 음 수 `mean`·`mean_active`(음이 있는 마디만)·`max`·`max_measure`), `rest_measure_ratio`(울리는 음이 없는 마디 비율), `polyphony`(박마다 그 박 안의 최대 동시 발음 파트 수: `mean_active`·`mean`·`max`·`max_at`·`beats_active`·`beats`), `voicing`(`melody_chord1`·`chord1_chord2`·`melody_chord2`: 두 파트의 음 시작 시점마다 **들리는 음** 간격 = 위 파트 − 아래 파트, `samples`·`median`·`mean_abs`·`crossings`(음수 = 성부 교차)·`unisons`·`distribution`), `melody_range_width`(`written`·`sounding`, 반음), `low_register`(들리는 음 < 48이 울리는 박 수·비율), `timbre_sets`(구간 악기 20·28·29만: `default`·`alt`·`silent` 음 수), `role`(아래), `parts`.
- `tracks[].parts.<melody|chord1|chord2|song>`: `notes`, `notes_whole_song`, `program`(그 파트를 내는 악기, 노래는 노래 악기), `chars`·`chars_limit`·`chars_ratio`(RANK_1 대비), `chars_limit_song_excluded`·`chars_ratio_song_excluded`(노래 파트 제외), `chars_source`(3MLE 원문의 글자 수, 그 밖은 null), `written`, `sounding`(+ `silent`, `unpitched`, `timbre_sets`), `velocity`, `length`(`mean_ticks`, `short_ratio`), `density`, `rest_measure_ratio`. 음이 없는 파트는 수치가 null.
- `tracks[].role`: `role`(`melody`·`chord`·`bass`·`drums`·`song`·`sfx`·`empty`), `tags`(`lead` 주선율 추정, `low` 베이스가 아닌데 중앙값 ≤ 48, `song_part` 노래 파트가 있음), `reason`(근거 문장), `evidence`(타입, 중앙값, 동시 발음 평균, 밀도, 음 수). 규칙(단순): 범위에 음이 없으면 empty → 드럼(27·65–68)·타입 D·P(핸드벨 포함)면 drums → 효과음(14–17) sfx → 타입 V·C 노래 악기면 song → 나머지 음높이 악기 중 들리는 음 중앙값이 가장 낮고 ≤ 48인 트랙 하나가 bass → 동시 발음 평균 ≥ 2.0이면 chord, 아니면 melody. melody 중 밀도가 최대의 절반 이상인 트랙에서 들리는 음 중앙값이 가장 높은 것에 `lead`.
- `ensemble`: `track_count`, `tracks_with_notes`, `programs`, `instruments`, `program_counts`, `roles`(역할별 트랙 번호), `lead`, `role_text`, `low_register`(박마다 들리는 음 < 48이 울리는 (트랙, 파트) 수: `max_parts`·`max_at`·`mean_active`·`beats_with_low`·`beats_ge2`·`beats_ge3`·`histogram`), `polyphony_total`(트랙별 박 최대 동시 발음의 합), `octave_correction[]`, `chars_usage`(음이 있는 파트의 RANK_1 대비 비율 `mean_ratio`·`max_ratio`·`max_at`·`over_rank1`), `silent_notes`, `timbre_mix_tracks`.
- `ensemble.octave_correction[]`(편곡자가 들리는 음을 맞추려 옮겨 적었는지 볼 원재료, 트랙마다 주 악기 파트 한 줄 + 노래 악기가 다르면 노래 파트 한 줄): `track`, `parts`(`main`/`song`), `program`, `instrument`, `kind`, `sounding`, `notes`, `written_median`(+`_name`), `sounding_median`(+`_name`), `diff`(들리는 − 적은), `table_offset`(표의 오프셋, 구간 악기는 많이 쓴 세트의 오프셋), `matches_table`, `timbre_sets`, `dominant_set`, `estimate`·`estimate_text`(대강의 추정: 적은 대로 울리는 악기 `not_needed` / 위로 울리는 악기에서 들리는 음 중앙값 ≥ 86(D6)이면 `not_shifted_likely`, 적은 음 중앙값 ≤ 59(B3)이고 들리는 음 ≤ 84(C6)이면 `shifted_likely`, 그 밖 `unclear` / 구간 악기는 `set_default`·`set_alt`·`set_mix` / 고정음·음높이 없음 `n/a` / 표에 없는 악기 `unknown`). **표 오프셋은 들리는 음 표 그대로이므로 `diff`는 한 세트만 쓰면 항상 표와 같다.** 옮겨 적었는지는 `estimate`와 음역을 함께 보고 판단한다(근거가 약한 추정).
- `sounding_source`, `warnings`(MML 다시 만들기 실패, 3MLE 마커 등).

**3MLE `.mml`**: 원본 파서 `jp.fourthline.mmlTools.parser.MMLFile`(GUI의 열기와 같음)로 읽고 GUI처럼 MML을 다시 만든다. 그 파서는 트랙을 만들 때 DLS 악기표를 쓰므로 DLS가 필요하다. 파서가 `[Settings]`를 Shift_JIS로 읽어 한국어 제목이 깨지므로 제목·작성자는 파일의 `Encoding=`(ks_c_5601-1987 → CP949)으로 다시 읽는다. `[ChannelN]` 구역은 파일에 적힌 순서대로 `[3MLE EXTENSION]`의 트랙에 붙는다(원본 파서 규칙). `chars`는 MabiIcco가 다시 만든 MML 기준이고, 원문 글자 수는 `chars_source`.

**한계**: 역할은 단순 규칙이라 한 트랙이 멜로디와 반주를 오가면 평균으로 판정된다(예: 피아노가 오른손 멜로디 + 화음이면 chord). 베이스는 한 트랙만 고른다. 동시 발음은 박 단위 최대값이다. `estimate`는 음역 기준 추정일 뿐 원곡과 비교한 것이 아니다(원곡이 있으면 `compare_suggest_mapping`의 `octave_shift`를 본다).

일괄 실행(파일·폴더 여러 개 → `profiles.tsv`·`tracks.tsv`)은 `BUILD.md` "개발용 CLI"의 `ProfileCli`.

## 개발용 스모크 시험

이 절과 다음 절의 cmd 명령은 설치 폴더에서 실행한다. `java.exe`는 `JAVA_HOME`(JDK 17 폴더)으로 부른다. cmd는 이름만 적은 프로그램을 지금 폴더에서 먼저 찾기 때문이다.

```bat
"%JAVA_HOME%\bin\java.exe" -Dmabiicco.test_mode -Duser.home=bridge\runtime\home -cp "MabiIccoBridge.jar;lib\gson\*" mabibridge.mcp.McpSmoke
```

브리지를 자식 프로세스(`%SystemRoot%\System32\cmd.exe /c <설치>\bridge\run-bridge.cmd`)로 띄워 initialize부터 ping까지(`render_wav` 포함, `-Dmabibridge.smoke.render=false`로 끔) 실제로 주고받고 통과/실패 표를 찍는다. 작업 폴더는 `-Dmabibridge.smoke.out=<폴더>`(기본 `bridge/runtime/smoke`), 참조 MIDI 단계는 `-Dmabibridge.smoke.midi=<file.mid>`를 줄 때만. 설치 확인용 묶음은 루트의 `smoke-test.cmd`. 자식 stdout에 JSON-RPC 아닌 줄이나 CRLF가 하나라도 있으면 실패다. `--direct`를 주면 run-bridge.cmd 없이 같은 JVM 플래그와 클래스 경로(설치된 MabiIcco `MABIICCO_APP` + `MabiIccoBridge.jar` + Gson)로 직접 띄운다. 결과물은 `bridge/runtime/smoke/<시각>/`.

## 요청 파일 드라이버 McpClient

```bat
set CP=%MABIICCO_APP%\MabiIcco.jar;%MABIICCO_APP%\lib\flatlaf\*;%MABIICCO_APP%\lib\commons-compress\*;MabiIccoBridge.jar;lib\gson\*
"%JAVA_HOME%\bin\java.exe" -Dmabiicco.test_mode -Duser.home=bridge\runtime\home -cp "%CP%" mabibridge.mcp.McpClient bridge\examples\quickstart.jsonl --out output\quickstart.out.txt
```

(설치 폴더에서 실행한다.)

`McpClient <요청.jsonl | -> [--out 응답.txt] [--err 파일] [--timeout 초] [--jar 브리지.jar | --cp a;b] [--server-args 인자...]`. 브리지를 자식 프로세스로 띄우고(run-bridge.cmd와 같은 JVM 플래그와 클래스 경로, 작업 폴더 = 설치 폴더) `initialize`·`notifications/initialized`를 먼저 보낸 뒤, 요청 파일(UTF-8, 한 줄에 JSON 하나, 빈 줄과 `#`·`//` 줄은 건너뜀)을 한 줄씩 동기로 보낸다. 줄 형식은 단축형 `{"tool": "score_put_notes", "args": {...}}`(id 자동) 또는 완전한 JSON-RPC 요청(id가 없으면 알림). 출력은 요청마다 `=== [번호] 도구 — ok|isError` 머리줄과 결과 본문 JSON(껍데기를 벗긴 `content[0].text`), 끝에 "요청 n개, 오류 m개". 오류가 나도 끝까지 간다. `--out`을 주면 같은 내용을 UTF-8 파일에도 쓰고, 자식 stderr는 `--err`(기본 `<--out 파일>.err`, `--out`이 없으면 `bridge/runtime/client/<시각>.err`). 종료 코드 0 모두 성공, 1 오류 있음, 2 실행 실패. 인자 경로는 ASCII로(요청 파일 안의 경로는 UTF-8 그대로 된다).

**자식의 클래스 경로**:

- 기본: 설치된 MabiIcco(환경 변수 `MABIICCO_APP` = 그 `app` 폴더)의 `MabiIcco.jar;lib\flatlaf\*;lib\commons-compress\*` + 설치 폴더의 `MabiIccoBridge.jar;lib\gson\*` → `java -cp … mabibridge.Main`. `MABIICCO_APP`이 없거나 그 폴더에 `MabiIcco.jar`·`lib\flatlaf\`·`lib\commons-compress\`가 없으면 자식을 띄우지 않고 "MabiIcco is required: …"(MabiIcco가 필요하다는 것과 받는 곳)를 찍고 종료 코드 2.
- `--jar <경로>`: 설치 폴더의 `MabiIccoBridge.jar` 대신 그 브리지 jar(얼린 사본 등)를 넣는다. MabiIcco는 여전히 `MABIICCO_APP`에서.
- `--cp <a;b;…>`: 클래스 경로를 통째로 준다(`java -cp <a;b;…> mabibridge.Main`, `MABIICCO_APP`은 보지 않는다). 브리지 jar, MabiIcco jar, gson·flatlaf·commons-compress를 모두 적는다.
- 둘 다 주면, 또는 없는 파일이면 자식을 띄우지 않고 종료 코드 2. 경로는 드라이버를 띄운 폴더 기준으로 절대 경로로 바꾼다. 둘 중 하나를 주면 출력 첫 줄에 `# 자식: -cp … mabibridge.Main`이 찍힌다.
- 설치 폴더(자식 작업 폴더, `-Duser.home=<설치>/bridge/runtime/home`, 기본 `--err` 폴더)는 드라이버 클래스를 읽은 폴더이고, 그 폴더에 `bridge/run-bridge.cmd`가 없으면(설치 안 `bridge/runtime/…`의 사본) 위로 올라가며 찾는다.

**얼린 사본으로 돌리기**: jar를 다시 빌드하는 동안에도 분석을 돌리려면 브리지 jar 사본을 만들어 드라이버와 자식 모두 그 사본으로 띄운다(설치 폴더에서, cmd):

```bat
mkdir bridge\runtime\copy2\frozen
copy MabiIccoBridge.jar bridge\runtime\copy2\frozen\MabiIccoBridge_copy2.jar
set CP=%MABIICCO_APP%\MabiIcco.jar;%MABIICCO_APP%\lib\flatlaf\*;%MABIICCO_APP%\lib\commons-compress\*;bridge\runtime\copy2\frozen\MabiIccoBridge_copy2.jar;lib\gson\*
"%JAVA_HOME%\bin\java.exe" --add-exports java.desktop/com.sun.media.sound=ALL-UNNAMED -Djava.awt.headless=true -Dmabiicco.test_mode -Dmabiicco.ticktable=tickTable.dat "-Duser.home=%CD%\bridge\runtime\home" -Xmx1024m -cp "%CP%" mabibridge.mcp.McpClient - --out bridge\runtime\copy2\quickstart.out.txt --jar bridge\runtime\copy2\frozen\MabiIccoBridge_copy2.jar < bridge\examples\quickstart.jsonl
```

출력 첫 줄 `# 자식: -cp …MabiIccoBridge_copy2.jar;… mabibridge.Main`으로 자식이 사본으로 떴는지 확인한다. **사본 클래스 경로 주의**: java의 폴더 와일드카드 `lib\*`는 **그 폴더 바로 아래 jar만** 펼치고 하위 폴더에는 닿지 않는다. `--cp`로 직접 줄 때는 `lib\gson\*`(그리고 MabiIcco의 `lib\flatlaf\*;lib\commons-compress\*`)를 따로 적는다 — 없으면 `NoClassDefFoundError: com/google/gson/...`. `--cp`의 `폴더\*` 항목은 폴더가 있는지만 보고 그대로 넘긴다. 사본은 빌드가 다시 쓰지 않으므로 jar를 다시 만드는 동안에도 사본으로 띄운 드라이버·서버는 그대로 돈다. 대신 떠 있는 서버(사본이 아닌 jar로 띄운 것)는 빌드 뒤 다시 띄워야 한다(위 "서버 재시작").

