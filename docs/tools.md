# Tools of the two servers

Part of the agent reference; the front page is [`AGENTS.md`](../AGENTS.md).

The tables hold each tool's name, its required arguments and the first sentence of its own description, as the running
servers send them. The other arguments and their defaults are in the tool's input schema, which your client already has.
Full arguments, replies and rules: `bridge/README.md` and `analysis/README.md` in the install folder (Korean).

## Tables

<!-- tool table mabiicco: written by a script from the server's own list, do not edit -->
### mabiicco (47)

| Tool | Required arguments | Does (first sentence of the server's description) |
|---|---|---|
| `project_new` | — | 새 악보를 만든다(지금 열린 악보는 닫힌다. 저장하지 않은 변경은 사라지니 필요하면 먼저 snapshot이나 project_save_as) |
| `project_open` | `path` | .mmi 파일을 연다(읽기만, 원본 파일은 바꾸지 않는다) |
| `project_save_as` | `path` | 지금 악보를 새 .mmi 파일로 저장한다 |
| `project_info` | — | 열린 악보의 요약(제목, 박자, 템포, 길이, 트랙 표)과 참조 MIDI 로드 여부, 매핑, 스냅샷 수를 본다 |
| `project_set` | — | 열린 악보의 제목·작곡자를 바꾼다 |
| `project_set_time_signatures` | `time_signatures` | 박자 목록을 통째로 바꾼다 |
| `project_set_tempos` | `tempos` | 템포 목록을 통째로 바꾼다 |
| `track_add` | `name`, `program` | 트랙을 더한다(최대 24개) |
| `track_set` | `track` | 트랙의 이름·악기·노래 악기·좌우·음량·글자 수 기본 판정을 바꾼다 |
| `track_list` | — | 트랙 요약 목록(번호, 이름, 악기, 파트별 음표 수, 허용 파트, sounding_range = 실제로 울리는 최저음\~최고음 이름, 무음·타악기 제외) |
| `instruments` | — | 악기 목록: 번호(program), 이름, 타입, 쓰는 파트, 적은 음역(range_text), 적은 음과 울리는 음의 차이(sounding_text: 피아노 +1옥타브, 바이올린 +2옥타브 등), velocity_rule(x8 일반; x11 타악기 P·실로폰은 v11에서 잘림) |
| `snapshot` | — | 지금 악보 상태를 저장해 둔다(메모리 + 스냅샷 폴더의 .mmi) |
| `restore` | `id` | 스냅샷으로 악보를 되돌린다(그 뒤의 변경은 사라진다) |
| `snapshot_list` | — | 스냅샷 목록(id, label, time, path) |
| `reference_load` | `path` | 비교·참고용 MIDI(.mid) 또는 MusicXML(.musicxml·.xml·.mxl)을 연다(파일은 읽기만) |
| `reference_info` | — | 연 참조의 요약(reference_load와 같은 내용, 다시 읽지 않음) |
| `reference_notes` | `from_measure`, `to_measure` | 참조의 음표를 마디 범위로 본다(tick·len·pos는 4분음표 = 96 기준) |
| `reference_chords` | `from_measure`, `to_measure` | 참조에서 박마다 울리는 음이름(옥타브 무시)과 가장 낮은 음을 본다 |
| `reference_voice_draft` | `tracks`, `from_measure`, `to_measure` | 참조 트랙들의 음을 1\~3성부(멜로디·화음1·화음2)로 나눈 초안을 만든다(읽기만) |
| `omr_pdf` | `pdf` | 악보 PDF나 쪽 그림(.png·.jpg·.tif)을 사용자가 설치한 Audiveris(악보 인식)로 MusicXML(.mxl)로 바꾼다 |
| `reference_regrid` | — | 참조 MIDI의 음을 실제 시각(초)에 맞춰 고정 격자(bpm, first_downbeat_sec = measure_offset 마디의 시작)로 다시 놓고 템포 지도를 버린다 |
| `reference_cleanup` | `track` | 참조 MIDI 한 트랙의 음을 정리한다(다른 트랙은 그대로, 원본은 남아 reference_regrid의 reset: true로 되돌림) |
| `score_notes` | `track`, `part`, `from_measure`, `to_measure` | 악보 한 트랙·한 파트의 음표를 마디 범위로 본다(시작 틱이 범위 안인 음) |
| `score_put_notes` | `track`, `part` | 한 파트에 음표를 넣는다 |
| `score_delete_notes` | `track`, `part` | 한 파트의 음표를 지운다 |
| `score_replace_range` | `track`, `from_measure`, `to_measure` | 한 트랙의 마디 범위에서, parts에 준 파트만 비우고 새 음표로 채운다 |
| `score_copy_range` | `from_measure`, `to_measure`, `dest_measure` | 마디 범위(from_measure\~to_measure, 포함)를 dest_measure로 복사한다(트랙은 모두 또는 tracks, 파트는 모두) |
| `score_mml` | — | 마비노기용 MML("MML@멜로디,화음1,화음2[,노래];")과 글자 수를 본다 |
| `score_stats` | — | 트랙의 글자 수, 한도, 연주 시간을 본다 |
| `score_edit_notes` | `track`, `part`, `edits` | 한 파트의 음을 하나씩 골라 그 자리에서 고친다(음높이·세기·길이·시작 바꾸기, 지우기, 여러 음으로 나누기) |
| `score_diff` | `first` | 악보 두 판을 음 하나하나 비교한다(읽기만, 참조 MIDI 불필요): first와 second(생략 = 열린 악보) |
| `score_merge_tracks` | `tracks` | 같은 악기(program)의 트랙 2개 이상을 한 트랙(멜로디·화음1·화음2)으로 합친다 |
| `track_import_mml` | `program` | MML 글 "MML@멜로디,화음1,화음2[,노래];"로 트랙을 더한다(MabiIcco의 MML 가져오기와 같은 해석) |
| `track_delete` | `track` | 트랙 하나를 지운다 |
| `score_transform` | `track`, `op` | 한 트랙의 파트들(기본 모두)과 마디 범위(기본 곡 전체)에서 시작하는 음에 변환 하나를 적용한다 |
| `score_fit_suggest` | `track` | 글자 수 한도를 넘은 파트를 줄일 호출을 제안한다(읽기만) |
| `score_split_sheets` | `track` | 한도를 넘는 트랙 하나를 여러 장(악보)으로 나눈다(열린 악보는 그대로) |
| `score_finalize` | — | 다 만든 악보를 합주용으로 마무리한다 |
| `score_swap_parts` | `track`, `a`, `b` | 한 트랙의 두 악기 파트(melody·chord1·chord2) 음을 통째로 맞바꾼다 |
| `score_pack_parts` | `track` | 한 트랙의 melody·chord1·chord2 사이에서 구간을 맞바꿔 글자 수 초과를 줄인다 |
| `score_close_gaps` | `track` | 짧은 쉼표를 메워 글자를 줄인다 |
| `score_audit` | — | 악보를 고치지 않고 점검한다 |
| `compare_set_mapping` | `mapping` | compare가 쓸 대응표(악보 트랙 ↔ 참조 트랙)를 통째로 바꾼다 |
| `compare` | `from_measure`, `to_measure` | 악보를 참조와 마디 범위로 비교한다(읽기만): 멜로디 일치(compare_set_mapping의 매핑이 있는 트랙만), 빠진 화음 음, 겹침, 음역 이탈, 글자 수, 참고로 성부 교차 |
| `compare_suggest_mapping` | `from_measure`, `to_measure` | 매핑을 모르는 악보(남의 편곡 등)에서 악보 트랙마다 참조의 어느 트랙을 따르는지 제안한다(읽기만) |
| `render_wav` | — | 지금 악보(또는 마디·트랙·파트 일부)를 WAV(44.1kHz/16bit/스테레오)로 렌더하고, 옆에 같은 이름의 메타 JSON(마디·박 시각표, 트랙 설정, 파일별 시그니처 머리 마디 목록 lead_in_measures)을 쓴다 |
| `score_profile` | — | 악보 하나의 '편곡 모양'을 수치로 뽑는다(읽기만, 원곡 불필요): 악기 조합과 역할, 트랙·파트별 음 수·음역·세기·길이·밀도, 동시 발음, 화음 간격, 저음역 겹침, 글자 수 사용률, 템포·박자, 무음 구간 음 |
<!-- end of tool table mabiicco -->

<!-- tool table mabi-ear: written by a script from the server's own list, do not edit -->
### mabi-ear (19)

| Tool | Required arguments | Does (first sentence of the server's description) |
|---|---|---|
| `audio_info` | `path` | 오디오 파일(WAV/FLAC/MP3/OGG) 길이(초)·샘플레이트·채널·peak/RMS(dBFS) |
| `align` | `render_wav`, `render_meta`, `original_audio` | 렌더 WAV(+메타 JSON)를 원곡에 크로마 DTW로 정렬 |
| `chroma_compare` | `render_wav`, `render_meta`, `original_audio`, `align_json` | 정렬 결과(align_json)로 마디·박 단위 12음 크로마 코사인 유사도를 렌더와 원곡에서 비교 |
| `onset_compare` | `render_wav`, `render_meta`, `original_audio`, `align_json` | 온셋(음 시작) 비교: 원곡 온셋을 정렬표(align_json)로 렌더 시각으로 옮겨 마디별 허용 오차 tolerance_ms(50) F-점수, 어긋난 박 목록, 온셋 강도 곡선 상관 |
| `richness_compare` | `render_wav`, `render_meta`, `original_audio`, `align_json` | 풍성함 비교: 정렬표로 마디마다 음 시작 수 렌더/원곡과 비율 onset_ratio, 저·중·고 대역 세기 차, 가장 빈 마디 top_n |
| `balance` | `render_meta` | split이 track/part인 렌더 메타의 파일마다 마디별 RMS(dBFS)·K-가중 소리 크기(k_db, 저음을 귀처럼 작게 잼)·스펙트럼 중심 |
| `loudness_compare` | `pairs`, `render_meta`, `align_json` | 믹스 안 크기 비교(편곡 트랙 대 원곡 스템): 짝 pairs=[{name, ours, original}]마다 파트가 자기 쪽 믹스 안에서 차지하는 크기 level = 파트 LUFS − 믹스 LUFS(ITU-R BS.1770 K-가중)를 편곡과 원곡에서 재고 차이(편곡 − 원곡, LU)를 낸다 |
| `compare_renders` | `a_wav`, `a_meta`, `b_wav`, `b_meta` | 두 렌더(A, B)를 마디끼리(DTW 없이) 비교: 마디별 크로마 유사도와 RMS 차(B−A dB) |
| `report` | — | 분석 JSON(align/chroma/onset/richness/balance/ab 중 하나 이상)을 묶어 한국어 마크다운 보고서 |
| `stem_drum_hits` | `drum_stem_path`, `bpm`, `first_downbeat_sec` | 드럼 스템(WAV)의 타격을 찾아 킥·스네어·고스트·사이드 스틱·닫힌/오픈 하이햇·크래시·라이드·탐(로우/미들/하이)으로 나누고 MabiIcco 격자(bpm, first_downbeat_sec = measure_offset 마디 시작(초), grid 16\|32, 4분음표 = 96틱)에 놓는다 |
| `stem_bass_notes` | `bass_stem_path`, `bpm`, `first_downbeat_sec` | 베이스 스템(WAV)의 음을 pyin으로 찾아(들리는 MIDI 음, range_low\~range_high) MabiIcco 격자(bpm, first_downbeat_sec = measure_offset 마디 시작(초), grid 16\|32, 4분음표 = 96틱)에 놓는다 |
| `stem_melody_notes` | `stem_path`, `bpm`, `first_downbeat_sec` | 노래·리드 스템(WAV)의 멜로디를 한 줄(단선율)로 뽑아 MabiIcco 격자(bpm, first_downbeat_sec = measure_offset 마디 시작(초), grid 16\|32, 4분음표 = 96틱)에 놓는다 |
| `stem_chords` | `paths`, `bpm`, `first_downbeat_sec` | 화음 스템에서 박·마디마다 화음 추정: 근음, 종류, confidence 0\~1, 대안 2개 |
| `structure_repeats` | `paths`, `bpm`, `first_downbeat_sec` | 반복 구조: 믹스 하나 또는 스템 목록을 고정 마디 격자로 잘라 min_run_measures마디 이상 이어지는 반복을 찾는다: exact, harmony, transposed |
| `phone_version` | `wav` | 폰용 파일: WAV 하나를 모노 PCM_16(sample_rate Hz), peak(0\~1)로 맞춰 쓴다(normalize false면 peak보다 클 때만 줄임, 1.0 넘게 키우지 않음) |
| `excerpt_ab` | `render_wav`, `measures` | A/B 듣기 발췌: A = 렌더, B = 원곡을 같은 마디 구간으로 잘라 같은 길이(앞 lead_in_sec + 구간 + 뒤 tail_sec초, 끝을 넘으면 무음)로 쓴다 |
| `downbeat_check` | `audio`, `bpm` | 다운비트 위상 확인: 드럼 스템에서 온셋 피크를 찾아, 1마디 시작 후보마다 예측 다운비트 ±window_ms 안의 강한 피크 수 hits, 적중 비율 share, 1·3박 share, 모든 박 share, 중앙 어긋남 ms |
| `lead_check` | `original_audio`, `notes_json` | 악보 리드 음마다 원곡 대조: 울리는 동안 원곡에 있는 음이름을 찾아 agree / wrong(들린 음 heard_note) / uncertain(소리 약함·슬라이드·두 탐색 엇갈림)으로 판정(확신 0\~1) |
| `vocal_agreement` | `transcription_path`, `notes_json` | 노래 전사(GAME 등이 쓴 파일: CSV onset,offset,pitch 또는 같은 세 칸의 탭 구분 TXT; 초·실수 MIDI)와 악보 리드 음의 양방향 일치 |
<!-- end of tool table mabi-ear -->

## What a first sentence does not say: mabiicco

- `project_open`: `MML@` in its title, author or a track name is replaced (`warnings`, `dirty: true`; the file stays as it
  is); a file whose tracks cannot all be read is `PARSE_FAILED`.
- `project_save_as`: never an existing file or a protected folder. `blind` makes a review copy without names:
  [fitting and review copy](correcting-and-finishing.md#fitting-a-track-and-exporting-a-review-copy).
- `project_new`, `project_set`: title and author. `MML@`, line breaks and control characters are refused, in track names
  too. `project_set_tempos` takes 32–255.
- `track_add`, `track_set`: `program`, `song_program`, `panpot`, `volume`; `song_rule`, `rank` and `change_finalized` in
  `track_set` ([a finished score](correcting-and-finishing.md#editing-a-finalized-score)). `track_list` gives
  note counts and the `sounding_range` in note names. `track_delete`: later numbers and compare pairs shift; automatic
  snapshot.
- `track_import_mml`: from `MML@...;` text (`mml`, `sheets`) or text files (`in_mml`); `insert_at`.
- `reference_load`: a format 0 MIDI with several channels is read as one track per channel (`split_by_channel`), so a
  mapping made for it as one track no longer fits. For MusicXML (`.mxl`) the reply has the track map, `suspicious` measures
  and `partial_tie`; `repeats`, `ottava`, `clef_octave`, `measure_lengths`, `omr_log`, `manifest`/`manifest_path` and
  `out_midi` belong to [sheet music](sheet-music.md).
- `reference_info`: tracks, meters, tempos, role hints. `reference_notes`: its `out_json` file goes into `score_put_notes` as
  `in_json`. `reference_chords`: a chord per beat.
- `reference_voice_draft`: a draft in 1–3 voices, read only; drum tracks alone give the drum mode:
  [notes from a file](notes-from-files.md).
- `reference_regrid` lays a drifting MIDI on a fixed-tempo grid. `reference_cleanup` cleans one reference track
  (`quantize`, `dedupe_ticks`, `min_length_ticks`, `max_polyphony`, `top_line`, `fold_to_range`).
- `score_notes`: part `all` shares the 150-note default and reports `count_by_part` and `truncated_parts` when cut.
  `role` marks notes that are no part of the song (`opening_cue`, `tuning_mark`, `end_padding`; counts in `marked`). It goes by their
  shape: a tune of that shape near the start can carry the mark too.
- `score_put_notes` takes `notes` or `in_json` (with `in_pick`); `score_replace_range` takes `parts` or `in_json` with
  `in_pick`.
- `score_edit_notes`: change, split or delete single notes by position; automatic snapshot. `score_diff`: two `.mmi` files, or
  one and the open score. `score_copy_range` copies or moves measures (`mode`).
- `score_transform`: 10 batch operations (`velocity_offset`, `velocity_quantize`, `velocity_min_change`, `length_scale`,
  `min_note_len`, `length_grid`, `drop_below_vel`, `velocity_set`, `pitch_set`, `delete`); automatic snapshot. Velocity-0
  notes such as the end padding are left alone (`silent_kept`), except by `drop_below_vel` with `v: 0` (`FINALIZED` for the end padding).
- `score_fit_suggest`: note-preserving ways first; read only. `score_swap_parts` changes no note, `score_pack_parts` preserves
  every note and duration. `score_close_gaps` keeps the starts and changes lengths only (`drum_fill` for drums).
  `score_split_sheets` makes several sheets that fit (자브키엘).
- `score_merge_tracks`: tracks of one instrument into melody/chord1/chord2.
- `score_audit` finds velocities inaudible in game, microphone notes over 3 s, notes written longer than their instrument
  sounds, silent notes, a signature or tuning note that does not fit its instrument, stray notes, unison clashes and
  characters to save, each with its `fix_tool`.
- `score_finalize`: lead-in with the tuning signature, silent end padding; once:
  [signature and end padding](correcting-and-finishing.md#signature-and-end-padding-score_finalize).
- `compare`: notes, chords and range per measure. `compare_suggest_mapping`: highest `rank_score` first, `octave_shift` per
  candidate; `compare_set_mapping` stores the pairs.
- `render_wav`: 44.1 kHz WAV and a meta JSON, offline; `split` writes one file per track or part; `lead_in_measures` in the
  meta names the signature's measures for `align`. `score_profile`: the shape
  of an arrangement (range, velocity, density, voicing, roles).

## What a first sentence does not say: mabi-ear

- `audio_info` reads WAV, FLAC, MP3 and OGG, not m4a.
- `align`: a time map render <-> original. Known values can be fixed (`offset_sec` or `first_downbeat_sec`, `tempo_ratio` or
  `orig_bpm`); `detail: true` puts the measure table into the reply.
  It places no signature measure; `keep_lead_in` turns that off.
- `chroma_compare` (pitch-class profile), `onset_compare` (beats and hits), `richness_compare` (fullness): per measure, all from
  the same four files.
- `balance`: loudness per track or part, lead margin, buried parts, low-end crowding.
- `loudness_compare`: `pairs` is `[{name, ours, original}]`; each track's loudness inside its own mix against the same
  instrument's stem inside the original mix (LU).
- `compare_renders`: two renders measure by measure. `report`: one Markdown file from the JSON files above.
- `stem_bass_notes`: notes with `second_look: true` are ones that its pitch tracker missed, less certain: listen to them;
  `min_confidence: 0.5` leaves every uncertain note out.
- `stem_melody_notes`: `method: "ridge"` for instrument solos. `stem_chords`: a chord per beat. `structure_repeats`: groups of
  measures that repeat.
- `phone_version` writes next to its input (`폰용\`). `excerpt_ab` writes next to the render (`변형\폰용\`): the same measures of
  the render (A) and the original (B), or of two versions of a score (`b_wav`, `b_meta`); `join` puts all pairs into one file;
  it warns when the two are not on the same beat or a side is silent.
- `downbeat_check`: the phase of measure 1.
- `lead_check`: the pitch of every lead note, agree / wrong (with the heard pitch) / uncertain; on a stem also agreeing notes
  that are doubtful in time. `mode: "accompaniment"` for chord and accompaniment notes: evidence per note, no verdict. A
  signature or tuning note that `score_notes` marked at the start is left out (`keep_marked: true` compares it). The time map is `bpm` with
  `first_downbeat_sec`, or `render_meta` with `align_json`.
- `vocal_agreement`: both ways against a singing transcription (GAME CSV); the same time map, marked notes and `keep_marked`; `key`,
  `exclude_measures`.
- How to read the results: [comparing with the recording](listening.md).
