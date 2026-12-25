package mabibridge.mcp;

import static mabibridge.mcp.ToolRegistry.array;
import static mabibridge.mcp.ToolRegistry.bool;
import static mabibridge.mcp.ToolRegistry.integer;
import static mabibridge.mcp.ToolRegistry.props;
import static mabibridge.mcp.ToolRegistry.string;
import static mabibridge.mcp.ToolRegistry.stringEnum;

import java.math.BigDecimal;
import java.nio.file.Path;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonPrimitive;

import mabibridge.engine.CharLimits;
import mabibridge.engine.Project;
import mabibridge.engine.TransformOp;

/**
 * 글자 수 한도 맞추기 도구: score_transform(일괄 변환), score_fit_suggest(줄이는 방법 제안, 읽기만),
 * score_split_sheets(장 나누기, 열린 악보는 읽기만). score_stats의 rank 인자·warnings는 {@link ScoreTools}.
 */
final class FitTools {

	private FitTools() {}

	static JsonObject rankArg() {
		return ToolRegistry.intOrString("작곡 랭크 \"1\"(기본, 가장 높음)~\"9\", \"A\"~\"F\", \"Practice\"");
	}

	/**
	 * rank 인자. 문자열은 그대로, JSON 정수(1~9 등)는 문자열로 바꾼다("rank": 1 → "1"). 그 밖(소수·불리언·배열)은
	 * BAD_ARGUMENT. 랭크 이름이 맞는지는 엔진이 본다.
	 */
	static String rank(Args a) {
		JsonElement e = a.raw("rank");
		if (e == null || e.isJsonNull()) {
			return null;
		}
		if (e.isJsonPrimitive() && e.getAsJsonPrimitive().isNumber()) {
			return String.valueOf(Args.toInt(e, "rank"));
		}
		if (!e.isJsonPrimitive() || !e.getAsJsonPrimitive().isString()) {
			throw Args.bad("rank는 정수(1~9) 또는 문자열(\"1\"~\"9\", \"A\"~\"F\", \"Practice\")이어야 함: " + e, "argument", "rank",
					"value", e.toString());
		}
		return e.getAsString();
	}

	/** For every tool that writes notes: rank, song_rule and change_finalized. */
	static Project.WriteOptions writeOptions(Args a) {
		return new Project.WriteOptions(rank(a), a.optString("song_rule"), a.optBool("change_finalized", false));
	}

	static JsonObject changeFinalizedArg() {
		return bool("true면 score_finalize의 시그니처·끝 맞춤도 바꾼다(기본 false = FINALIZED). 한도 초과는 그래도 OVER_LIMIT. 그 뒤 score_finalize를 다시 부른다");
	}

	static JsonObject songRuleArg() {
		return stringEnum("글자 수 기준(생략 = 트랙의 기준). song_excluded: 파트 한도 + 멜로디/3, 노래 없음. song_included: 랭크 표 그대로",
				ProjectTools.SONG_RULES);
	}

	private static JsonObject partsArg(String what) {
		return array(what, stringEnum("파트", ScoreTools.PARTS));
	}

	static void register(ToolRegistry r) {
		r.add("score_transform",
				"한 트랙의 파트들(기본 모두)과 마디 범위(기본 곡 전체)에서 시작하는 음에 변환 하나를 적용한다. 먼저 스냅샷을 남긴다(dry_run: true면 보기만). op와 "
						+ "params(틱은 6의 배수): velocity_offset {delta −15~15}(0~15로 자름), velocity_quantize {step 2~15, "
						+ "keep_if_single_level 기본 true}(가까운 배수로), velocity_min_change {delta 1~15}(앞 음과의 차이가 delta보다 작으면 앞 세기로), "
						+ "velocity_set {v 1~15}, drop_below_vel {v 0~14}(세기 ≤ v인 음을 지움), length_scale {ratio 0.1~4, "
						+ "min_len_ticks 6~384}, length_grid {ticks}(음 끝을 격자에), min_note_len {ticks, mode delete|extend}, "
						+ "pitch_set {pitch}(적은 음·드럼 키), delete {}(pitches·vel_min·vel_max 중 하나 필요). 길이를 바꾸는 op는 다음 음을 넘지 않는다. "
						+ "pitches·vel_min·vel_max로 음을 더 고른다(예 하이햇만 v15: pitches [57, 59], op velocity_set, v 15). 고르는 인자나 "
						+ "velocity_set·pitch_set·delete를 쓴 호출은 맞는 음이 없으면 NO_NOTE, 음역 밖이면 PITCH_NOT_PRODUCIBLE, 한도 초과가 늘면 "
						+ "OVER_LIMIT로 거절한다. 마무리한 악보에서는 어느 호출이든 OVER_LIMIT, 시그니처·끝 맞춤이 바뀌면 FINALIZED이므로 from_measure를 머리 마디 뒤로 "
						+ "준다. 세기 0 음은 그대로 두고 silent_kept로 센다(drop_below_vel {v: 0}만 지움).",
				props()
						.add("track", integer("트랙 번호(1부터)", 1, null))
						.add("parts", partsArg("바꿀 파트들(기본 모두)"))
						.add("from_measure", integer("시작 마디(기본 1)", 1, null))
						.add("to_measure", integer("끝 마디(포함, 기본 끝까지)", 1, null))
						.add("op", stringEnum("변환 이름", TransformOp.OPS.toArray(String[]::new)))
						.add("params", props().object())
						.add("pitches", ScoreTools.pitchesArg("이 음높이(적은 음, 드럼은 키 번호)의 음만 바꾼다"))
						.add("vel_min", integer("세기가 이 값 이상인 음만", 1, 15))
						.add("vel_max", integer("세기가 이 값 이하인 음만", 1, 15))
						.add("dry_run", bool("true면 결과만 보고 악보는 그대로(기본 false, 스냅샷 없음)"))
						.add("rank", rankArg())
						.add("song_rule", songRuleArg())
						.add("change_finalized", changeFinalizedArg())
						.object("track", "op"),
				FitTools::transform);
		describeOpen(r, "score_transform", "params",
				"op의 인자 객체. 예 {\"delta\": -2}, {\"step\": 2}, {\"ratio\": 0.75, \"min_len_ticks\": 12}, {\"ticks\": 12, \"mode\": \"delete\"}");

		r.add("score_fit_suggest",
				"글자 수 한도를 넘은 파트를 줄일 호출을 제안한다(읽기만). recommended를 차례로 그대로 부르면 recommended_chars가 된다(recommended_fits = "
						+ "한도에 드는가). 먼저 음을 지우거나 옮기지 않는 score_swap_parts → score_pack_parts → score_close_gaps(zero_loss; "
						+ "parts를 주면 앞의 둘은 생략), 그래도 넘으면 score_transform 사다리(velocity_min_change 2 → velocity_quantize 2 → "
						+ "length_grid 12 → min_note_len 12 delete → velocity_quantize 3 → drop_below_vel 2 → length_grid 24). "
						+ "사다리의 한 단계마다 글자 수 전/후, 바뀌는 음 수, 예시 위치도 준다. plan은 지금 악보에서 바로 센 사다리, plan_after_zero_loss는 앞 단계 뒤의 "
						+ "사다리, 모자라면 remaining_over_by. 같은 구현으로 사본에서 세므로 수치가 그대로 맞는다. 교환으로 게임 MML 발음이 달라지면 tempo_boundary로 알린다.",
				props()
						.add("track", integer("트랙 번호(1부터)", 1, null))
						.add("rank", rankArg())
						.add("song_rule", songRuleArg())
						.add("parts", partsArg("볼 파트들(기본 넘은 파트 모두)"))
						.object("track"),
				FitTools::fitSuggest);

		r.add("score_split_sheets",
				"한도를 넘는 트랙 하나를 여러 장(악보)으로 나눈다(열린 악보는 그대로). 장마다 모든 파트가 한도 안인 가장 긴 온마디 범위를 잡고, 음이 걸치지 않는 마디 경계에서 "
						+ "자른다(없으면 걸친 음을 cut_notes로 알림). 장은 0틱부터 다시 시작하고 그 자리의 템포를 처음에 적는다. 악기와 노래의 시작 위치가 다르거나 어택 지연 보정이 음수면 "
						+ "BAD_ARGUMENT. out_dir를 주면 장마다 <name>_장N.mmi를 새로 쓴다(이미 있으면 FILE_EXISTS, 보호 폴더 PROTECTED_PATH).",
				props()
						.add("track", integer("트랙 번호(1부터)", 1, null))
						.add("rank", rankArg())
						.add("song_rule", songRuleArg())
						.add("max_sheets", integer("최대 장 수(기본 8). 모자라면 complete false와 remaining_from_measure", 1, 64))
						.add("carry", bool("걸친 음의 남은 길이를 다음 장 처음에 다시 칠지(기본 true). false면 앞 장에서 잘린 채 끝남"))
						.add("out_dir", ToolRegistry.string("장 .mmi를 쓸 폴더(절대 경로를 권함; 상대 경로는 서버를 띄운 폴더 기준). 생략 = 파일을 쓰지 않음"))
						.add("name", string("파일 이름 앞머리(경로 글자와 \"MML@\" 불가). 기본 <제목>_t<트랙>"))
						.add("overwrite", bool("같은 이름 파일을 덮어쓸지(기본 false = FILE_EXISTS)"))
						.object("track"),
				FitTools::split);
	}

	/** 열린 객체(params): 어떤 키든 받는다(검증은 TransformOp). */
	private static void describeOpen(ToolRegistry r, String tool, String prop, String description) {
		JsonObject o = r.get(tool).inputSchema().getAsJsonObject("properties").getAsJsonObject(prop);
		o.addProperty("description", description);
		o.addProperty("additionalProperties", true);
	}

	private static Object transform(ServerState s, Args a) {
		Project p = s.project();
		Map<String, Object> params = new LinkedHashMap<>();
		JsonElement pe = a.raw("params");
		if (pe != null) {
			if (!pe.isJsonObject()) {
				throw Args.bad("params는 객체여야 함", "params", pe.toString());
			}
			for (Map.Entry<String, JsonElement> e : pe.getAsJsonObject().entrySet()) {
				params.put(e.getKey(), scalar(e.getKey(), e.getValue()));
			}
		}
		TransformOp op = TransformOp.of(a.reqString("op"), params);
		TransformOp.Filter filter = new TransformOp.Filter(ScoreTools.pitches(a), velocity(a, "vel_min"), velocity(a, "vel_max"));
		if (filter.velMin() != null && filter.velMax() != null && filter.velMin() > filter.velMax()) {
			throw Args.bad("vel_min이 vel_max보다 큼", "vel_min", filter.velMin(), "vel_max", filter.velMax());
		}
		boolean dry = a.optBool("dry_run", false);
		boolean strict = !filter.all() || SELECTED_OPS.contains(op.op());
		if (strict && TransformOp.PITCH_SET.equals(op.op())) {
			ScoreTools.exactRanges(s);
		}
		Project.Selected r = p.transform(a.reqInt("track"), RenderTools.stringList(a, "parts"), a.optInt("from_measure"),
				a.optInt("to_measure"), op, filter, strict, dry, writeOptions(a));
		if (!strict && !dry) {
			return r.result();
		}
		JsonObject o = Json.tree(r.result()).getAsJsonObject();
		if (strict) {
			o.addProperty("matched", r.matched());
			int shown = r.result().examples().size();
			if (shown < r.result().notesAffected()) {
				Reply.omittedHow(o, "examples", r.result().notesAffected() + "음 중 앞 " + shown + "음만", "score_notes의 pitches, 또는 score_diff(first = snapshot.path)");
			}
		}
		if (dry) {
			o.addProperty("dry_run", true);
		}
		if (r.result().snapshot() == null) {
			o.remove("snapshot_id");
		}
		return o;
	}

	/** Operations that came with the note filter and refuse like it. */
	private static final java.util.Set<String> SELECTED_OPS = java.util.Set.of(TransformOp.VELOCITY_SET, TransformOp.PITCH_SET,
			TransformOp.DELETE);

	private static Integer velocity(Args a, String k) {
		Integer v = a.optInt(k);
		if (v != null && (v < 1 || v > 15)) {
			throw Args.bad(k + "은 1~15: " + v, "argument", k, "value", v);
		}
		return v;
	}

	private static Object scalar(String k, JsonElement v) {
		if (v == null || v.isJsonNull()) {
			return null;
		}
		if (v.isJsonPrimitive()) {
			JsonPrimitive p = v.getAsJsonPrimitive();
			if (p.isNumber()) {
				return new BigDecimal(p.getAsString()).doubleValue();
			}
			// 문자열·참거짓은 그대로 넘기고 TransformOp가 인자마다 형식을 검사한다("2"처럼 수를 문자열로 주면 BAD_ARGUMENT)
			if (p.isString()) {
				return p.getAsString();
			}
			if (p.isBoolean()) {
				return p.getAsBoolean();
			}
		}
		throw Args.bad("params." + k + "는 수·문자열·true/false", "param", k, "value", v.toString());
	}

	private static Object fitSuggest(ServerState s, Args a) {
		int track = a.reqInt("track");
		JsonObject o = Json.tree(s.project().fitSuggest(track, rank(a), a.optString("song_rule"),
				RenderTools.stringList(a, "parts"))).getAsJsonObject();
		String w = s.project().voiceRuleWarning(track, a.optString("song_rule"));
		if (w != null) {
			com.google.gson.JsonArray ws = new com.google.gson.JsonArray();
			ws.add(w);
			o.add("warnings", ws);
		}
		return o;
	}

	private static Object split(ServerState s, Args a) {
		Path out = null;
		String od = a.optString("out_dir");
		if (od != null && !od.isBlank()) {
			out = ProjectTools.path(s, od.trim(), "out_dir");
			if (!out.isAbsolute()) {
				// 상대 경로는 서버를 띄운 폴더 기준(WorkDir: run-bridge.cmd가 넘긴 폴더, 없으면 작업 폴더)
				out = mabibridge.engine.WorkDir.absolute(out).normalize();
			}
		}
		int track = a.reqInt("track");
		JsonObject o = Json.tree(s.project().splitSheets(track, rank(a), a.optString("song_rule"),
				a.optInt("max_sheets", 8), a.optBool("carry", true), out, a.optString("name"), a.optBool("overwrite", false)))
				.getAsJsonObject();
		String w = s.project().voiceRuleWarning(track, a.optString("song_rule"));
		if (w != null) {
			o.getAsJsonArray("warnings").add(w);
		}
		return o;
	}

	/** score_stats 응답에 붙이는 rank_limits·warnings(트랙 하나). */
	static JsonObject statsJson(Project p, int track, String rank, String rule) {
		JsonObject o = Json.tree(p.statsOf(track)).getAsJsonObject();
		CharLimits.Evaluation ev = p.rankCheck(track, rank, rule);
		o.add("rank_limits", Json.tree(ev));
		com.google.gson.JsonArray ws = Json.tree(p.trackWarnings(track)).getAsJsonArray();
		String w = p.voiceRuleWarning(track, rule);
		if (w != null) {
			JsonObject x = new JsonObject();
			x.addProperty("code", "song_rule_voice");
			x.addProperty("track", track);
			x.addProperty("message", w);
			ws.add(x);
		}
		o.add("warnings", ws);
		return o;
	}

	static List<String> rankNames() {
		return CharLimits.rankNames();
	}
}
