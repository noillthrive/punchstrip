package mabibridge.mcp;

import static mabibridge.mcp.ToolRegistry.bool;
import static mabibridge.mcp.ToolRegistry.intArray;
import static mabibridge.mcp.ToolRegistry.integer;
import static mabibridge.mcp.ToolRegistry.notesArray;
import static mabibridge.mcp.ToolRegistry.props;
import static mabibridge.mcp.ToolRegistry.stringEnum;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;

import mabibridge.engine.EditResult;
import mabibridge.engine.NoteRole;
import mabibridge.engine.NoteSpec;
import mabibridge.engine.NoteView;
import mabibridge.engine.Project;

/** 악보 편집·MML·글자 수 도구. */
final class ScoreTools {

	static final String[] PARTS = { "melody", "chord1", "chord2", "song" };
	/** score_notes의 "all"(있는 파트 모두). */
	static final String PART_ALL = "all";
	static final String[] PARTS_ALL = { "melody", "chord1", "chord2", "song", PART_ALL };

	private ScoreTools() {}

	private static JsonObject track() {
		return integer("트랙 번호(1부터)", 1, null);
	}

	private static JsonObject part() {
		return stringEnum("파트: melody(멜로디), chord1(화음1), chord2(화음2), song(노래)", PARTS);
	}

	static void register(ToolRegistry r) {
		r.add("score_notes",
				"악보 한 트랙·한 파트의 음표를 마디 범위로 본다(시작 틱이 범위 안인 음). part \"all\"이면 그 트랙에 있는 파트 모두를 parts로 나눠 준다. silent true "
						+ "= 소리 나지 않는 음(무음 구간에 적었거나 세기 0). role = 곡의 음이 아니라고 본 표시(opening_cue 시그니처, tuning_mark 조율음, "
						+ "end_padding 끝 맞춤; 개수는 marked) — 시그니처는 모양으로 알아보므로 앞쪽 16마디(또는 첫 음)의 닮은 가락에도 붙을 수 있다. 기본 " + DEFAULT_SCORE_NOTES
						+ "음까지고 넘으면 앞에서부터 잘라 truncated: true. out_json을 주면 모든 음을 파일에 쓰고 요약만 돌려준다 — mabi-ear "
						+ "lead_check·vocal_agreement의 notes_json과 score_put_notes의 in_json이 그대로 읽는다.",
				props()
						.add("track", track())
						.add("part", stringEnum("파트: melody(멜로디), chord1(화음1), chord2(화음2), song(노래), all(있는 파트 모두)",
								PARTS_ALL))
						.add("from_measure", integer("시작 마디(1부터)", 1, null))
						.add("to_measure", integer("끝 마디(포함)", 1, null))
						.add("pitches", pitchesArg("이 음높이(적은 음, 드럼은 키 번호)의 음만"))
						.add("out_json", Reply.outJson("음표 목록을 쓸 .json 파일", "응답은 음표 대신 개수와 쓴 경로"))
						.add("overwrite", bool("이미 있는 파일을 덮어쓸지(기본 false)"))
						.add("max", integer("응답에 담을 최대 음 수(기본 " + DEFAULT_SCORE_NOTES + ", 1~" + ReferenceTools.MAX_MAX + "). 넘으면 앞에서부터 "
								+ "자르고 truncated: true·returned·omitted. out_json을 주면 자르지 않고 모두 파일로", 1, ReferenceTools.MAX_MAX))
						.object("track", "part", "from_measure", "to_measure"),
				ScoreTools::notes);

		r.add("score_put_notes",
				"한 파트에 음표를 넣는다. 한 파트는 한 번에 한 음만 낸다. mode strict(기본)는 기존 음과 하나라도 겹치면 아무것도 넣지 않고 OVERLAP. merge는 겹친 기존 "
						+ "음을 자르거나 지우고 affected로 알린다. 틀리거나 격자 밖인 음은 BAD_NOTE(몇 번째인지 알림). 한도 초과가 늘면 경고 rank_over; 마무리한 악보에서는 "
						+ "OVER_LIMIT, 시그니처·끝 맞춤을 건드리면 FINALIZED로 거절한다. 거절하면 악보는 그대로다. 스냅샷은 남기지 않는다.",
				props()
						.add("track", track())
						.add("part", part())
						.add("notes", notesArray("넣을 음표들(또는 in_json)"))
						.add("in_json", ToolRegistry.string("notes 대신 음표를 읽을 .json: reference_notes·reference_voice_draft·score_notes의 out_json 파일 그대로, 또는 "
								+ "음표 배열·{\"notes\": […]}·{\"parts\": {\"melody\": […], …}}. 한 파트를 통째로 옮길 때 쓴다(응답은 개수·위치·글자 수만). "
								+ "pitch_mode sounding이면 score_notes 파일에서는 sounding_pitch를 읽는다"))
						.add("in_pick", pick("in_json에 트랙·성부·파트가 여럿일 때 넣을 하나: 참조 트랙 번호, 성부 번호(voices[]) 또는 파트 이름"))
						.add("mode", stringEnum("겹침 처리: strict(기본) 또는 merge", "strict", "merge"))
						.add("align", bool("격자 밖의 tick·len을 가까운 6의 배수로 맞출지(기본 false = BAD_NOTE)"))
						.add("pitch_mode", pitchMode())
						.add("timbre", timbre())
						.add("dry_run", bool("true면 넣어 본 결과(stats의 칸별 글자 수, chars_before, rank_limits, 경고, compare_summary)만 보고 악보는 그대로 둔다"
								+ "(기본 false, 스냅샷 없음)"))
						.add("rank", FitTools.rankArg())
						.add("song_rule", FitTools.songRuleArg())
						.add("change_finalized", FitTools.changeFinalizedArg())
						.object("track", "part"),
				ScoreTools::put);

		r.add("score_delete_notes",
				"한 파트의 음표를 지운다. 마디 범위(from_measure~to_measure, 시작 틱 기준) 또는 시작 틱 목록(ticks) 중 하나로 고른다. 음이 없는 틱은 경고로 알리고 건너뛴다. 마무리한 악보에서 "
						+ "시그니처·끝 맞춤을 건드리면 FINALIZED로 거절한다. 스냅샷은 남기지 않는다.",
				props()
						.add("track", track())
						.add("part", part())
						.add("from_measure", integer("시작 마디(ticks와 함께 쓰지 않음)", 1, null))
						.add("to_measure", integer("끝 마디(포함)", 1, null))
						.add("ticks", intArray("지울 음표의 시작 틱들(MML 틱)"))
						.add("rank", FitTools.rankArg())
						.add("song_rule", FitTools.songRuleArg())
						.add("change_finalized", FitTools.changeFinalizedArg())
						.object("track", "part"),
				ScoreTools::delete);

		r.add("score_replace_range",
				"한 트랙의 마디 범위에서, parts에 준 파트만 비우고 새 음표로 채운다. 편곡을 고칠 때 가장 많이 쓰는 도구. 거절하면 악보는 그대로다: 새 음이 범위를 벗어나면 "
						+ "OUT_OF_RANGE, 새 음끼리 겹치면 OVERLAP, 틀리거나 격자 밖인 음은 BAD_NOTE. 한도 초과가 늘면 경고 rank_over; 마무리한 악보에서는 "
						+ "OVER_LIMIT, 시그니처·끝 맞춤이 바뀌면 FINALIZED. 스냅샷은 남기지 않는다.",
				props()
						.add("track", track())
						.add("from_measure", integer("시작 마디(1부터)", 1, null))
						.add("to_measure", integer("끝 마디(포함)", 1, null))
						.add("parts", props()
								.add("melody", notesArray("멜로디 파트 새 음표(빈 배열이면 비우기만)"))
								.add("chord1", sameNotes("화음1 파트 새 음표(모양은 melody와 같음)"))
								.add("chord2", sameNotes("화음2 파트 새 음표"))
								.add("song", sameNotes("노래 파트 새 음표"))
								.object())
						.add("in_json", ToolRegistry.string("parts 대신 음표를 읽을 .json(score_put_notes의 in_json과 같음). in_pick이 필요"))
						.add("in_pick", ToolRegistry.typed("object", "바꿀 파트 → in_json에서 가져올 것: 참조 트랙 번호, 성부 번호, 파트 이름, 목록이 하나면 \"notes\". "
								+ "예 {\"melody\": 1, \"chord1\": 2, \"chord2\": 3}"))
						.add("align", bool("격자 밖의 tick·len을 가까운 6의 배수로 맞출지(기본 false = BAD_NOTE)"))
						.add("pitch_mode", pitchMode())
						.add("timbre", timbre())
						.add("rank", FitTools.rankArg())
						.add("song_rule", FitTools.songRuleArg())
						.add("change_finalized", FitTools.changeFinalizedArg())
						.object("track", "from_measure", "to_measure"),
				ScoreTools::replace);
		describe(r, "score_replace_range", "parts", "바꿀 파트 → 음표 배열. 적지 않은 파트는 그대로 둔다");

		r.add("score_copy_range",
				"마디 범위(from_measure~to_measure, 포함)를 dest_measure로 복사한다(트랙은 모두 또는 tracks, 파트는 모두). 먼저 스냅샷을 "
						+ "남긴다(dry_run: true면 세기만). mode replace(기본)는 대상 범위를 먼저 비우고, merge는 비우지 않고 겹친 음을 자르거나 "
						+ "지운다(merge_conflicts). 원본과 대상의 마디 길이(박자)가 다르면 BAD_ARGUMENT. transpose는 드럼·타악기를 옮기지 않고, 음역 밖이 된 음은 "
						+ "out_of_range대로 처리한다. velocity_delta는 0~15로 자르고 세기 0 음은 그대로 둔다. 템포와, 범위 앞에서 시작해 울리고 있는 "
						+ "음(ringing_into_range)은 복사하지 않는다. 한도 초과가 늘면 경고 rank_over; 마무리한 악보에서는 OVER_LIMIT, 시그니처·끝 맞춤이 바뀌면 "
						+ "FINALIZED로 거절한다. 짧은 응답은 바뀌는 트랙만.",
				Reply.changingArgs(props()
						.add("from_measure", integer("원본 시작 마디(1부터)", 1, null))
						.add("to_measure", integer("원본 끝 마디(포함)", 1, null))
						.add("dest_measure", integer("대상 시작 마디(1부터)", 1, null))
						.add("tracks", tracksArg())
						.add("transpose", integer("옮길 반음(−48~48, 기본 0). 드럼·타악기는 옮기지 않음", -48, 48))
						.add("velocity_delta", integer("세기에 더할 값(−15~15, 기본 0, 결과는 0~15로 자름)", -15, 15))
						.add("mode", stringEnum("replace(기본: 대상 범위를 비우고 복사) 또는 merge(비우지 않음)", "replace", "merge"))
						.add("out_of_range", stringEnum("옮긴 음이 음역 밖일 때: drop(기본, 뺌) 또는 fold(옥타브로 접음)", "drop", "fold"))
						.add("dry_run", bool("true면 바꾸지 않고 결과만 센다(기본 false)"))
						.add("rank", FitTools.rankArg())
						.add("song_rule", FitTools.songRuleArg())
						.add("change_finalized", FitTools.changeFinalizedArg()))
						.object("from_measure", "to_measure", "dest_measure"),
				ScoreTools::copyRange);

		r.add("score_mml",
				"마비노기용 MML(\"MML@멜로디,화음1,화음2[,노래];\")과 글자 수를 본다. track을 생략하면 모든 트랙 — 짧은 응답은 MML 합계 약 " + MML_BUDGET
						+ "자까지 담고 나머지 트랙은 chars만 준다(omitted). 전체는 track을 하나씩, detail: true, 또는 out_json.",
				Reply.args(props().add("track", track())).object(),
				(s, a) -> {
					Integer t = a.optInt("track");
					if (t != null) {
						return Reply.finish(s, a, Json.tree(s.project().mml(t).get(0)).getAsJsonObject(), c -> c);
					}
					JsonObject o = new JsonObject();
					o.add("tracks", Json.tree(s.project().mml(null)));
					return Reply.finish(s, a, o, ScoreTools::compactMml);
				});

		r.add("score_stats",
				"트랙의 글자 수, 한도, 연주 시간을 본다. track을 생략하면 모든 트랙. rank_limits = rank·song_rule 기준으로 파트마다 "
						+ "chars·limit·over_by. warnings = unison_clash(한 트랙의 다른 파트끼리 같은 음이 겹침 — 게임에서는 뒤 음이 앞 음을 끊음), "
						+ "tempo_mid_note(음이 울리는 중간에 템포가 바뀜). score_warnings = tempo_end_differs(마지막 템포 ≠ 처음 템포). "
						+ "silent_notes = 소리 없는 음높이에 적은 음, velocity_zero_notes = 세기 0 음(그중 곡 끝 맞춤은 end_padding_notes); score_notes는 둘 다 silent.",
				Reply.args(props().add("track", track()).add("rank", FitTools.rankArg()).add("song_rule", FitTools.songRuleArg())).object(),
				(s, a) -> {
					Integer t = a.optInt("track");
					String rank = FitTools.rank(a);
					String rule = a.optString("song_rule");
					if (t != null) {
						JsonObject one = FitTools.statsJson(s.project(), t, rank, rule);
						one.add("score_warnings", Json.tree(s.project().scoreWarnings()));
						return Reply.finish(s, a, one, c -> c);
					}
					com.google.gson.JsonArray arr = new com.google.gson.JsonArray();
					for (int i = 1; i <= s.project().trackCount(); i++) {
						arr.add(FitTools.statsJson(s.project(), i, rank, rule));
					}
					JsonObject o = new JsonObject();
					o.add("tracks", arr);
					o.add("score_warnings", Json.tree(s.project().scoreWarnings()));
					return Reply.finish(s, a, o, ScoreTools::compactStats);
				});
	}

	/** MML characters (sum over tracks) the compact all-track score_mml reply carries. */
	static final int MML_BUDGET = 16_000;

	/** Compact all-track score_mml: mml + chars per track while the MML fits, chars only after that. */
	static JsonObject compactMml(JsonObject o) {
		int used = 0;
		List<Integer> cut = new java.util.ArrayList<>();
		for (JsonElement e : o.getAsJsonArray("tracks")) {
			JsonObject t = e.getAsJsonObject();
			t.remove("parts");
			int len = t.has("mml") ? t.get("mml").getAsString().length() : 0;
			if (used + len > MML_BUDGET) {
				t.remove("mml");
				cut.add(t.get("track").getAsInt());
			} else {
				used += len;
			}
		}
		Reply.omitted(o, "tracks[].parts", "파트별 문자열(mml을 쉼표로 나눈 것)을 뺌");
		if (!cut.isEmpty()) {
			Reply.omittedHow(o, "tracks[].mml", "MML 합계가 약 " + MML_BUDGET + "자를 넘어 트랙 " + cut + "의 mml을 뺌(chars는 있음)",
					"score_mml에 track을 하나씩, detail: true, 또는 out_json");
		}
		return o;
	}

	/** Compact all-track score_stats: one line per track (chars, fit, time, sounding range), warnings capped. */
	static JsonObject compactStats(JsonObject o) {
		int cutWarnings = 0;
		JsonArray out = new JsonArray();
		for (JsonElement e : o.getAsJsonArray("tracks")) {
			JsonObject t = e.getAsJsonObject();
			JsonObject c = Reply.pick(t, List.of("track", "name", "program", "chars", "default_rule", "rank_text", "play_time_sec",
					"sounding", "sounding_name_min", "sounding_name_max", "silent_notes", "velocity_zero_notes", "end_padding_notes"));
			if (t.has("rank_limits") && t.get("rank_limits").isJsonObject()) {
				JsonObject rl = t.getAsJsonObject("rank_limits");
				c.add("fits", rl.get("fits"));
				c.add("over", rl.get("over"));
			}
			if (t.has("warnings") && t.get("warnings").isJsonArray()) {
				JsonArray w = t.getAsJsonArray("warnings");
				JsonArray k = new JsonArray();
				for (int i = 0; i < w.size() && i < 3; i++) {
					k.add(w.get(i));
				}
				cutWarnings += w.size() - k.size();
				c.add("warnings", k);
				if (w.size() > k.size()) {
					c.addProperty("warnings_total", w.size());
				}
			}
			out.add(c);
		}
		o.add("tracks", out);
		Reply.omitted(o, "tracks[]", "트랙마다 limits(두 기준의 파트별 한도)·rank_limits.parts(파트별 chars·limit·over_by)·sounding_pitch_min·"
				+ "sounding_pitch_max를 뺌(fits·over는 rank_limits에서)" + (cutWarnings > 0 ? "; 트랙마다 warnings는 앞 3개(모두 " + cutWarnings
						+ "개 뺌, warnings_total)" : "") + " — score_stats에 track을 주거나");
		Reply.toEnd(o, "score_warnings");
		Reply.toEnd(o, "omitted");
		return o;
	}

	/** An array of notes whose fields the schema has already described once. */
	private static JsonObject sameNotes(String what) {
		JsonObject a = notesArray(what);
		a.getAsJsonObject("items").getAsJsonObject("properties").entrySet().forEach(e -> e.getValue().getAsJsonObject().remove("description"));
		return a;
	}

	private static JsonObject pitchMode() {
		return stringEnum("음표 pitch의 뜻. written(기본): 악보에 적을 음. sounding: 실제로 들릴 음 — 서버가 악기표로 적을 음을 구한다(드럼 27은 두 뜻이 같음). 원곡 음높이를 옮길 때 "
				+ "쓴다. 낼 수 없는 음이면 PITCH_NOT_PRODUCIBLE", "written", "sounding");
	}

	private static JsonObject timbre() {
		return stringEnum("sounding에서 전자 기타 20·가야금 28·베이스 29의 음색: default(기본, 맑은 음) 또는 alt(기타·가야금은 튜닝음)", "default", "alt");
	}

	static JsonObject pitchesArg(String what) {
		return ToolRegistry.array(what + ". 예 [57, 59], [\"C4\"]", ToolRegistry.intOrString("MIDI 번호 또는 음 이름"));
	}

	/** The written pitches of the argument pitches, or null when it is not given. */
	static java.util.Set<Integer> pitches(Args a) {
		if (!a.has("pitches")) {
			return null;
		}
		java.util.Set<Integer> l = new java.util.TreeSet<>();
		for (JsonElement e : a.reqArray("pitches")) {
			try {
				l.add(NoteSpec.parsePitch(Args.numberOrString(e, l.size(), "pitches", "pitch"), l.size()));
			} catch (mabibridge.engine.EngineException ex) {
				throw Args.bad("pitches는 MIDI 번호나 음 이름의 배열: " + e, "argument", "pitches", "value", String.valueOf(e));
			}
		}
		if (l.isEmpty()) {
			throw Args.bad("pitches가 비어 있음(생략하면 모든 음)", "argument", "pitches");
		}
		return l;
	}

	/** pitch_mode·timbre 인자. 잘못 주면 BAD_ARGUMENT. */
	static String[] pitchArgs(Args a) {
		String mode = a.optString("pitch_mode");
		String timbre = a.optString("timbre");
		if (mode == null) {
			mode = "written";
		}
		if (!"written".equals(mode) && !"sounding".equals(mode)) {
			throw Args.bad("pitch_mode는 \"written\" 또는 \"sounding\": " + mode, "pitch_mode", mode);
		}
		if (timbre != null && !"sounding".equals(mode)) {
			throw Args.bad("timbre는 pitch_mode \"sounding\"일 때만 쓴다", "timbre", timbre);
		}
		return new String[] { mode, timbre };
	}

	/** sounding이면 들리는 음 → 적을 음. 음역을 DLS 기준으로 보려고 DLS를 한 번 읽어 본다(실패하면 properties 음역). */
	private static List<NoteSpec> convert(ServerState s, Project p, int track, String part, List<NoteSpec> notes,
			String[] pa) {
		if (!"sounding".equals(pa[0])) {
			return notes;
		}
		exactRanges(s);
		return p.toWritten(track, part, notes, pa[1]);
	}

	/** Reads the DLS once, so that pitches are checked against the ranges of the game's sounds; without it the properties decide. */
	static void exactRanges(ServerState s) {
		try {
			s.engine().ensureDls();
		} catch (mabibridge.engine.EngineException e) {
			System.err.println("[mcp] 음역 검사: DLS를 읽지 못해 properties 음역으로 검사: " + e.getMessage());
		}
	}

	private static void addPitchInfo(JsonObject o, Project p, int track, String part, String[] pa, int converted) {
		o.addProperty("pitch_mode", pa[0]);
		o.addProperty("pitch_converted", "sounding".equals(pa[0]) ? converted : 0);
		if ("sounding".equals(pa[0])) {
			o.addProperty("timbre", pa[1] == null ? "default" : pa[1]);
			o.addProperty("range_source", p.rangeSourceOf(track, part));
		}
	}

	/** 중첩 객체 스키마에 description을 붙인다. */
	private static void describe(ToolRegistry r, String tool, String prop, String description) {
		r.get(tool).inputSchema().getAsJsonObject("properties").getAsJsonObject(prop).addProperty("description",
				description);
	}

	/** Notes in the score_notes reply when out_json is not given (max). */
	static final int DEFAULT_SCORE_NOTES = 150;

	private static Object notes(ServerState s, Args a) {
		JsonObject o = notesBody(s, a);
		String out = a.optString("out_json");
		if (out == null) {
			if (a.has("overwrite")) {
				throw Args.bad("overwrite는 out_json과 함께 쓴다", "argument", "overwrite");
			}
			Integer mx = a.optInt("max");
			int max = mx == null ? DEFAULT_SCORE_NOTES : mx;
			if (max < 1 || max > ReferenceTools.MAX_MAX) {
				throw Args.bad("max는 1~" + ReferenceTools.MAX_MAX, "max", max);
			}
			capNotes(o, max);
			return o;
		}
		java.nio.file.Path path = jsonOutPath(s, out, a.optBool("overwrite", false));
		byte[] bytes = Json.pretty(o).getBytes(java.nio.charset.StandardCharsets.UTF_8);
		try {
			java.nio.file.Path parent = path.getParent();
			if (parent != null) {
				java.nio.file.Files.createDirectories(parent);
			}
			java.nio.file.Files.write(path, bytes);
		} catch (java.io.IOException e) {
			throw new mabibridge.engine.EngineException(mabibridge.engine.EngineException.IO_ERROR,
					"out_json을 쓰지 못함: " + e.getMessage(), java.util.Map.of("path", path.toString()));
		}
		JsonObject sum = new JsonObject();
		for (String k : new String[] { "track", "part", "range", "count" }) {
			sum.add(k, o.get(k));
		}
		if (o.has("marked")) {
			sum.add("marked", o.get("marked"));
		}
		if (o.has("parts")) {
			JsonObject per = new JsonObject();
			for (Map.Entry<String, JsonElement> e : o.getAsJsonObject("parts").entrySet()) {
				per.addProperty(e.getKey(), e.getValue().getAsJsonArray().size());
			}
			sum.add("count_by_part", per);
		}
		sum.addProperty("out_json", path.toString());
		sum.addProperty("bytes", bytes.length);
		return sum;
	}

	/** Keeps the first {@code max} notes (over the parts in order); says what was cut and how to get it. */
	static void capNotes(JsonObject o, int max) {
		int total = o.get("count").getAsInt();
		if (total <= max) {
			return;
		}
		int left = max;
		if (o.has("parts")) {
			JsonObject counts = new JsonObject();
			JsonArray cut = new JsonArray();
			for (Map.Entry<String, JsonElement> e : o.getAsJsonObject("parts").entrySet()) {
				JsonArray l = e.getValue().getAsJsonArray();
				JsonArray k = new JsonArray();
				for (int i = 0; i < l.size() && left > 0; i++, left--) {
					k.add(l.get(i));
				}
				counts.addProperty(e.getKey(), l.size());
				if (k.size() < l.size()) {
					cut.add(e.getKey());
				}
				e.setValue(k);
			}
			o.add("count_by_part", counts);
			o.add("truncated_parts", cut);
		} else {
			JsonArray l = o.getAsJsonArray("notes");
			JsonArray k = new JsonArray();
			for (int i = 0; i < l.size() && i < max; i++) {
				k.add(l.get(i));
			}
			o.add("notes", k);
		}
		o.addProperty("returned", max);
		o.addProperty("truncated", true);
		Reply.omittedHow(o, "notes", total + "음 중 앞 " + max + "음만(파트 순서대로)", "max를 올리거나 마디 범위를 좁히거나 out_json(모든 음을 파일로)");
	}

	/**
	 * Output path of {@code out_json}: absolute, or relative to the folder the server was started in (WorkDir; like score_split_sheets
	 * out_dir); must end with .json; refused inside a protected folder; FILE_EXISTS unless overwrite.
	 */
	static java.nio.file.Path jsonOutPath(ServerState s, String out, boolean overwrite) {
		if (out.isBlank()) {
			throw Args.bad("out_json이 비어 있음", "argument", "out_json");
		}
		java.nio.file.Path p = ProjectTools.path(s, out.trim(), "out_json");
		if (!p.isAbsolute()) {
			p = mabibridge.engine.WorkDir.absolute(p);
		}
		p = p.normalize();
		java.nio.file.Path name = p.getFileName();
		if (name == null || !name.toString().toLowerCase(java.util.Locale.ROOT).endsWith(".json")) {
			throw new mabibridge.engine.EngineException(mabibridge.engine.EngineException.BAD_PATH,
					"out_json 파일 이름은 .json으로 끝나야 함", java.util.Map.of("path", p.toString()));
		}
		s.engine().checkNotProtected(p);
		if (java.nio.file.Files.isDirectory(p)) {
			throw new mabibridge.engine.EngineException(mabibridge.engine.EngineException.BAD_PATH,
					"out_json이 폴더임", java.util.Map.of("path", p.toString()));
		}
		if (java.nio.file.Files.exists(p) && !overwrite) {
			throw new mabibridge.engine.EngineException(mabibridge.engine.EngineException.FILE_EXISTS,
					"이미 있는 파일(overwrite: true면 덮어씀): " + p, java.util.Map.of("path", p.toString()));
		}
		return p;
	}

	private static JsonObject notesBody(ServerState s, Args a) {
		int track = a.reqInt("track");
		String part = a.reqString("part");
		int from = a.reqInt("from_measure");
		int to = a.reqInt("to_measure");
		java.util.Set<Integer> pitches = pitches(a);
		if (PART_ALL.equals(part)) {
			// 있는 파트 모두. 노래 파트는 노래 악기가 있을 때만(멜로디·화음은 언제나)
			List<String> keys = s.project().partsOf(track);
			JsonObject parts = new JsonObject();
			int count = 0;
			Map<NoteRole, Integer> marked = new java.util.EnumMap<>(NoteRole.class);
			for (String k : keys) {
				List<NoteView> l = only(s.project().notes(track, k, from, to), pitches);
				count += l.size();
				parts.add(k, noteList(s.project(), track, k, l, marked));
			}
			JsonObject o = new JsonObject();
			o.addProperty("track", track);
			o.addProperty("part", PART_ALL);
			o.add("range", ReferenceTools.rangeJson(from, to));
			o.addProperty("count", count);
			addMarked(o, marked);
			o.add("parts", parts);
			return o;
		}
		List<NoteView> l = only(s.project().notes(track, part, from, to), pitches);
		JsonObject o = new JsonObject();
		o.addProperty("track", track);
		o.addProperty("part", part);
		o.add("range", ReferenceTools.rangeJson(from, to));
		o.addProperty("count", l.size());
		Map<NoteRole, Integer> marked = new java.util.EnumMap<>(NoteRole.class);
		JsonArray notes = noteList(s.project(), track, part, l, marked);
		addMarked(o, marked);
		o.add("notes", notes);
		return o;
	}

	/** The notes as score_notes writes them: {@code role} only on a note that has one, so any other note reads as it always did. */
	private static JsonArray noteList(Project p, int track, String part, List<NoteView> l, Map<NoteRole, Integer> marked) {
		Map<Integer, NoteRole> roles = p.noteRoles(track, part);
		JsonArray a = new JsonArray();
		for (NoteView v : l) {
			JsonObject n = Json.tree(v).getAsJsonObject();
			NoteRole role = roles.get(v.tick());
			if (role != null) {
				n.addProperty("role", role.key());
				marked.merge(role, 1, Integer::sum);
			}
			a.add(n);
		}
		return a;
	}

	/** How many of the counted notes have each role; nothing when none has one. */
	private static void addMarked(JsonObject o, Map<NoteRole, Integer> marked) {
		if (!marked.isEmpty()) {
			JsonObject m = new JsonObject();
			for (NoteRole role : NoteRole.values()) {
				m.addProperty(role.key(), marked.getOrDefault(role, 0));
			}
			o.add("marked", m);
		}
	}

	private static List<NoteView> only(List<NoteView> l, java.util.Set<Integer> pitches) {
		return pitches == null ? l : l.stream().filter(n -> pitches.contains(n.pitch())).toList();
	}

	private static JsonObject pick(String description) {
		return ToolRegistry.intOrString(description);
	}

	/** Runs a call that may take its notes from a file; an error about a note then says where the note is in the file, not what. */
	private static Object withFile(ServerState s, Args a, String inline,
			java.util.function.Function<NotesFile, Object> call) {
		Project p = s.project();
		NotesFile f = NotesFile.open(s, a, inline);
		if (f == null) {
			return call.apply(null);
		}
		try {
			return call.apply(f);
		} catch (mabibridge.engine.EngineException e) {
			throw f.locate(e, p.measureMap());
		}
	}

	/** The notes of one part from the file, as they will be written. */
	private static List<NoteSpec> fromFile(ServerState s, Project p, NotesFile f, JsonElement pick, int track, String target,
			String[] pa) {
		String part = mabibridge.engine.Part.of(target).key();
		boolean drumSet = p.soundingProgram(track, mabibridge.engine.Part.of(target)) == 27;
		f.take(pick, part, "sounding".equals(pa[0]), drumSet, p.measureMap());
		List<NoteSpec> notes = convert(s, p, track, part, f.taken().get(part).notes(), pa);
		f.replaceTaken(part, notes);
		return notes;
	}

	/** Warnings a reply to a file shows. */
	private static final int FILE_WARNINGS = 5;

	/**
	 * The reply of a call that took its notes from a file: enough to trust the result without reading the notes back.
	 * {@code written} is counted in the score after the change (same tick, length, pitch and velocity), not taken from the
	 * input. Lists that grow with the notes (changed notes, aligned notes, measures one by one) are counts and ranges.
	 */
	private static JsonObject fileReply(ServerState s, Args a, NotesFile f, EditResult r, Map<String, Integer> before,
			String[] pa) {
		Project p = s.project();
		int track = r.track();
		mabibridge.midi.MeasureMap map = p.measureMap();
		mabibridge.engine.CharLimits.Evaluation ev = p.rankCheck(track, FitTools.rank(a), a.optString("song_rule"));
		List<String> warnings = new java.util.ArrayList<>();
		if (f.truncatedWarning() != null) {
			warnings.add(f.truncatedWarning());
		}
		JsonObject parts = new JsonObject();
		int converted = 0;
		for (Map.Entry<String, NotesFile.Taken> e : f.taken().entrySet()) {
			String part = e.getKey();
			NotesFile.Taken t = e.getValue();
			converted += t.notes().size();
			JsonObject j = new JsonObject();
			if (t.from() != null) {
				j.add("from", t.from());
			}
			j.addProperty("read", t.read());
			int written = addWritten(j, p, map, track, part, t.notes(), a.optBool("align", false));
			if (t.silent() > 0) {
				j.addProperty("skipped_silent", t.silent());
			}
			j.addProperty("chars_before", before.get(part));
			mabibridge.engine.CharLimits.PartLimit l = ev.parts().get(part);
			j.addProperty("chars", r.stats().chars().get(part));
			if (l != null) {
				j.addProperty("limit", l.limit());
				j.addProperty("over_by", l.overBy());
			}
			parts.add(part, j);
			if (written + t.silent() != t.read()) {
				warnings.add("written_differs: " + part + " 파트에 넣은 " + t.notes().size() + "음 중 " + written + "음만 악보에 그대로 있음 — score_notes로 확인");
			}
			boolean drumSet = p.soundingProgram(track, mabibridge.engine.Part.of(part)) == DrumKeyTable.DRUM_PROGRAM;
			if (f.drumWarning(part, drumSet) != null) {
				warnings.add(f.drumWarning(part, drumSet));
			} else if (t.reference() && !a.has("pitch_mode") && !drumSet) {
				warnings.add("pitch_mode_default: 참조 음은 들리는 음인데 pitch_mode를 주지 않아 " + part + " 파트에 적은 음으로 넣음 — 원곡 높이로 울리게 하려면 \"sounding\"");
			}
		}
		warnings.addAll(r.warnings());
		JsonObject o = new JsonObject();
		o.addProperty("ok", true);
		o.addProperty("track", track);
		o.addProperty("in_json", f.path().toString());
		o.addProperty("notes_in_file", f.total());
		o.add("parts", parts);
		o.addProperty("fits", ev.fits());
		o.addProperty("changed_measures", Reply.clip(OmrTools.pageList(r.changedMeasures()), 120));
		if (!r.affected().isEmpty()) {
			Map<String, Integer> n = new java.util.TreeMap<>(); // cleared, removed, truncated
			r.affected().forEach(x -> n.merge(x.change(), 1, Integer::sum));
			o.add("existing_notes", Json.tree(n));
		}
		if (!r.aligned().isEmpty()) {
			JsonObject al = new JsonObject();
			al.addProperty("count", r.aligned().size());
			al.addProperty("max_ticks", r.aligned().stream().mapToLong(x -> Math.abs(x.to() - x.from())).max().getAsLong());
			o.add("aligned", al);
		}
		addPitchInfo(o, p, track, f.taken().keySet().iterator().next(), pa, converted);
		ServerState.CompareSummary c = s.compareSummary(r.changedMeasures());
		o.add("compare_summary", c.summary().isJsonObject() ? Reply.pick(c.summary().getAsJsonObject(), List.of("skipped", "reason", "text"))
				: c.summary());
		if (c.note() != null) {
			o.addProperty("compare_summary_note", c.note());
		}
		if (warnings.size() > FILE_WARNINGS) {
			o.addProperty("warnings_total", warnings.size());
			warnings = warnings.subList(0, FILE_WARNINGS);
		}
		o.add("warnings", Json.tree(warnings));
		return o;
	}

	/** Adds written, first and last (positions of the first and last note put) and returns written. */
	private static int addWritten(JsonObject j, Project p, mabibridge.midi.MeasureMap map, int track, String part,
			List<NoteSpec> notes, boolean align) {
		int lo = Integer.MAX_VALUE;
		int hi = -1;
		List<NoteSpec.Resolved> rs = new java.util.ArrayList<>();
		for (NoteSpec n : notes) {
			NoteSpec.Resolved r = n.resolve(map, align, n.index(), null);
			rs.add(r);
			lo = Math.min(lo, r.tick());
			hi = Math.max(hi, r.tick());
		}
		int written = 0;
		if (hi >= 0) {
			Map<Integer, NoteView> there = new java.util.HashMap<>();
			for (NoteView v : p.notes(track, part, map.measureOf(lo), map.measureOf(hi))) {
				there.put(v.tick(), v);
			}
			for (NoteSpec.Resolved r : rs) {
				NoteView v = there.get(r.tick());
				if (v != null && v.len() == r.len() && v.pitch() == r.pitch() && v.vel() == r.vel()) {
					written++;
				}
			}
		}
		j.addProperty("written", written);
		if (hi >= 0) {
			j.addProperty("first", map.position(lo).toString());
			j.addProperty("last", map.position(hi).toString());
		}
		return written;
	}

	private static Object put(ServerState s, Args a) {
		return withFile(s, a, "notes", f -> put(s, a, f));
	}

	private static Object put(ServerState s, Args a, NotesFile f) {
		Project p = s.project();
		String part = a.reqString("part");
		int track = a.reqInt("track");
		String[] pa = pitchArgs(a);
		List<NoteSpec> notes = f != null ? fromFile(s, p, f, a.raw("in_pick"), track, part, pa)
				: convert(s, p, track, part, Args.notes(a.reqArray("notes"), part), pa);
		String mode = a.optString("mode");
		boolean align = a.optBool("align", false);
		String rank = FitTools.rank(a);
		String rule = a.optString("song_rule");
		p.rankCheck(track, rank, rule); // refuses a bad rank or song_rule before anything is put
		if (f != null) {
			Map<String, Integer> before = p.statsOf(track).chars();
			boolean dry = a.optBool("dry_run", false);
			java.util.function.Supplier<JsonObject> work = () -> fileReply(s, a, f, p.putNotes(track, part, notes, mode, align, FitTools.writeOptions(a)), before, pa);
			JsonObject o = dry ? p.dryRun(work) : work.get();
			if (dry) {
				o.addProperty("dry_run", true);
			}
			return o;
		}
		if (a.optBool("dry_run", false)) {
			// put, measure, put the score back (state bytes and dirty flag)
			Map<String, Integer> before = p.statsOf(track).chars();
			JsonObject o = p.dryRun(() -> {
				EditResult r = p.putNotes(track, part, notes, mode, align, FitTools.writeOptions(a));
				JsonObject j = editResponse(s, r); // compared as put, before it is taken back
				j.add("rank_limits", Json.tree(p.rankCheck(track, rank, rule)));
				return j;
			});
			o.addProperty("dry_run", true);
			o.add("chars_before", Json.tree(before));
			addPitchInfo(o, p, track, part, pa, notes.size());
			return o;
		}
		EditResult r = p.putNotes(track, part, notes, mode, align, FitTools.writeOptions(a));
		JsonObject o = editResponse(s, r);
		if (rank != null || rule != null) {
			o.add("rank_limits", Json.tree(p.rankCheck(track, rank, rule)));
		}
		addPitchInfo(o, p, track, part, pa, notes.size());
		return o;
	}

	private static Object delete(ServerState s, Args a) {
		Project p = s.project();
		int track = a.reqInt("track");
		String part = a.reqString("part");
		boolean byRange = a.has("from_measure") || a.has("to_measure");
		boolean byTicks = a.has("ticks");
		if (byRange == byTicks) {
			throw Args.bad("from_measure·to_measure 또는 ticks 중 하나만 줄 것");
		}
		EditResult r;
		if (byRange) {
			r = p.deleteNotes(track, part, a.reqInt("from_measure"), a.reqInt("to_measure"), FitTools.writeOptions(a));
		} else {
			r = p.deleteNotes(track, part, a.optIntList("ticks"), FitTools.writeOptions(a));
		}
		return editResponse(s, r);
	}

	private static Object replace(ServerState s, Args a) {
		return withFile(s, a, "parts", f -> f == null ? replaceInline(s, a) : replaceFrom(s, a, f));
	}

	private static Object replaceFrom(ServerState s, Args a, NotesFile f) {
		Project p = s.project();
		JsonObject picks = a.reqObject("in_pick");
		int track = a.reqInt("track");
		String[] pa = pitchArgs(a);
		Map<String, List<NoteSpec>> m = new LinkedHashMap<>();
		for (Map.Entry<String, JsonElement> e : picks.entrySet()) {
			if (m.containsKey(mabibridge.engine.Part.of(e.getKey()).key())) {
				throw Args.bad("같은 파트가 두 번 들어 있음: " + e.getKey(), "argument", "in_pick");
			}
			m.put(mabibridge.engine.Part.of(e.getKey()).key(), fromFile(s, p, f, e.getValue(), track, e.getKey(), pa));
		}
		if (m.isEmpty()) {
			throw Args.bad("in_pick이 비어 있음(바꿀 파트를 하나 이상 줄 것)", "argument", "in_pick");
		}
		Map<String, Integer> before = p.statsOf(track).chars();
		EditResult r = p.replaceRange(track, a.reqInt("from_measure"), a.reqInt("to_measure"), m, a.optBool("align", false),
				FitTools.writeOptions(a));
		return fileReply(s, a, f, r, before, pa);
	}

	private static Object replaceInline(ServerState s, Args a) {
		Project p = s.project();
		JsonObject parts = a.reqObject("parts");
		Map<String, List<NoteSpec>> m = new LinkedHashMap<>();
		for (Map.Entry<String, JsonElement> e : parts.entrySet()) {
			if (e.getValue() == null || e.getValue().isJsonNull()) {
				continue;
			}
			if (!e.getValue().isJsonArray()) {
				throw Args.bad("parts." + e.getKey() + "는 음표 배열이어야 함", "part", e.getKey());
			}
			m.put(e.getKey(), Args.notes(e.getValue().getAsJsonArray(), e.getKey()));
		}
		int track = a.reqInt("track");
		String[] pa = pitchArgs(a);
		int converted = 0;
		String firstPart = null;
		for (Map.Entry<String, List<NoteSpec>> e : m.entrySet()) {
			List<NoteSpec> c = convert(s, p, track, e.getKey(), e.getValue(), pa);
			converted += c.size();
			e.setValue(c);
			if (firstPart == null) {
				firstPart = e.getKey();
			}
		}
		EditResult r = p.replaceRange(track, a.reqInt("from_measure"), a.reqInt("to_measure"), m, a.optBool("align", false),
				FitTools.writeOptions(a));
		JsonObject o = editResponse(s, r);
		addPitchInfo(o, p, track, firstPart == null ? "melody" : firstPart, pa, converted);
		return o;
	}

	private static JsonObject tracksArg() {
		JsonObject items = new JsonObject();
		items.addProperty("type", "integer");
		JsonObject o = new JsonObject();
		com.google.gson.JsonArray t = new com.google.gson.JsonArray();
		t.add("array");
		t.add("string");
		o.add("type", t);
		o.add("items", items);
		o.addProperty("description", "복사할 트랙 번호 목록(1부터) 또는 \"all\"(기본, 모든 트랙)");
		return o;
	}

	private static Object copyRange(ServerState s, Args a) {
		List<Integer> tracks = null;
		JsonElement te = a.raw("tracks");
		if (te != null && !te.isJsonNull()) {
			if (te.isJsonPrimitive() && te.getAsJsonPrimitive().isString()) {
				if (!"all".equals(te.getAsString())) {
					throw Args.bad("tracks는 정수 배열 또는 \"all\": " + te, "argument", "tracks", "value", te.toString());
				}
			} else {
				tracks = a.optIntList("tracks");
			}
		}
		Project p = s.project();
		mabibridge.engine.RangeCopy.Result r = p.copyRange(a.reqInt("from_measure"), a.reqInt("to_measure"),
				a.reqInt("dest_measure"), tracks, a.optInt("transpose", 0), a.optInt("velocity_delta", 0),
				a.optString("mode"), a.optString("out_of_range"), a.optBool("dry_run", false),
				FitTools.writeOptions(a));
		JsonObject o = Json.tree(r).getAsJsonObject();
		if (!r.dryRun()) {
			ServerState.CompareSummary c = s.compareSummary(r.changedMeasures());
			o.add("compare_summary", c.summary());
			if (c.note() == null) {
				o.add("compare_summary_note", com.google.gson.JsonNull.INSTANCE);
			} else {
				o.addProperty("compare_summary_note", c.note());
			}
		}
		return Reply.finish(s, a, o, ScoreTools::compactCopy);
	}

	/** Compact score_copy_range: only the tracks the copy touched, without their limit tables. */
	static JsonObject compactCopy(JsonObject o) {
		if (o.has("tracks") && o.get("tracks").isJsonArray()) {
			JsonArray all = o.getAsJsonArray("tracks");
			JsonArray keep = new JsonArray();
			int cutDropped = 0;
			for (JsonElement e : all) {
				JsonObject t = e.getAsJsonObject();
				boolean touched = false;
				for (String k : new String[] { "copied", "dropped", "folded", "velocity_clamped", "truncated_at_end", "silent", "cleared",
						"truncated_before", "merge_conflicts", "ringing_into_range" }) {
					touched |= Reply.num(t, k) > 0;
				}
				if (!touched) {
					continue;
				}
				t.remove("rank_limits");
				t.remove("chars_before");
				if (t.has("dropped_notes") && t.get("dropped_notes").isJsonArray() && t.getAsJsonArray("dropped_notes").size() > 10) {
					JsonArray d = t.getAsJsonArray("dropped_notes");
					JsonArray k = new JsonArray();
					for (int i = 0; i < 10; i++) {
						k.add(d.get(i));
					}
					cutDropped += d.size() - 10;
					t.add("dropped_notes", k);
				}
				keep.add(t);
			}
			o.add("tracks", keep);
			Reply.omitted(o, "tracks", "트랙 " + all.size() + "개 중 바뀌는 것이 있는 " + keep.size() + "개만, 트랙마다 rank_limits·chars_before를 뺌"
					+ (cutDropped > 0 ? ", dropped_notes는 트랙마다 앞 10개(" + cutDropped + "개 뺌)" : ""));
		}
		Reply.toEnd(o, "omitted");
		return o;
	}

	/** 쓰기 도구 공통 응답: EditResult + compare_summary(연결 지점이 채운다). */
	static JsonObject editResponse(ServerState s, EditResult r) {
		JsonObject o = Json.tree(r).getAsJsonObject();
		ServerState.CompareSummary c = s.compareSummary(r.changedMeasures());
		o.add("compare_summary", c.summary());
		if (c.note() == null) {
			o.add("compare_summary_note", com.google.gson.JsonNull.INSTANCE);
		} else {
			o.addProperty("compare_summary_note", c.note());
		}
		return o;
	}
}
