package mabibridge.mcp;

import static mabibridge.mcp.ToolRegistry.array;
import static mabibridge.mcp.ToolRegistry.bool;
import static mabibridge.mcp.ToolRegistry.intOrString;
import static mabibridge.mcp.ToolRegistry.integer;
import static mabibridge.mcp.ToolRegistry.props;
import static mabibridge.mcp.ToolRegistry.string;
import static mabibridge.mcp.ToolRegistry.stringEnum;

import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Set;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;

import mabibridge.engine.EngineException;
import mabibridge.engine.NoteEdits;
import mabibridge.engine.NoteView;
import mabibridge.engine.Project;
import mabibridge.engine.ScoreDiff;

/** The correction round after listening: change single notes (score_edit_notes), show what differs (score_diff). */
final class NoteEditTools {

	/** Changed notes in the compact score_edit_notes reply. */
	static final int EDIT_LIST = 40;
	/** Notes per list in the compact score_diff reply. */
	static final int DIFF_LIST = 40;

	private NoteEditTools() {}

	static void register(ToolRegistry r) {
		r.add("score_edit_notes",
				"한 파트의 음을 하나씩 골라 그 자리에서 고친다(음높이·세기·길이·시작 바꾸기, 지우기, 여러 음으로 나누기). edits 하나 = 음 하나: pos로 고르고 "
						+ "set·split·delete 중 하나. 하나라도 안 되면 전체를 거절하고 악보는 그대로다. 몇 번째 수정인지(0부터) 알리는 오류: NO_NOTE(가까운 음을 알려 줌), "
						+ "AMBIGUOUS_NOTE(tolerance에 여럿), OVERLAP, OUT_OF_RANGE(split이 원래 음보다 긺), BAD_NOTE(격자·길이·세기), "
						+ "PITCH_NOT_PRODUCIBLE(음역 밖), FINALIZED(시그니처·끝 맞춤 음). 전체 결과에서 나는 오류: OVER_LIMIT(한도 초과가 늘어남), "
						+ "FINALIZED(맞춰 둔 곡 끝이 어긋남). 먼저 스냅샷을 남긴다(snapshot.path를 score_diff의 first로 주면 다른 음이 그대로인지 확인). 드럼 키나 "
						+ "음높이로 여러 음을 한꺼번에 바꾸려면 score_transform의 pitches.",
				Reply.changingArgs(props()
						.add("track", integer("트랙 번호(1부터)", 1, null))
						.add("part", stringEnum("파트", ScoreTools.PARTS))
						.add("edits", array("수정들. 예 [{\"pos\": \"5:1:0\", \"set\": {\"pitch\": \"D4\"}}, {\"pos\": \"6:1:0\", \"split\": [{\"len\": 96}, "
								+ "{\"pitch\": \"E4\"}]}, {\"pos\": \"7:3:0\", \"delete\": true}]", edit()))
						.add("tolerance", integer("pos 앞뒤 이 틱 안에서 시작하는 음도 찾는다(기본 0 = 정확히). 6틱 일찍 시작하게 만든 악기를 격자 위치로 고를 때 6", 0,
								NoteEdits.MAX_TOLERANCE))
						.add("pitch_mode", stringEnum("pitch의 뜻(고르는 pitch도): written(기본) 또는 sounding, score_put_notes와 같음", "written", "sounding"))
						.add("timbre", stringEnum("sounding일 때 구간 악기의 음색 세트(score_put_notes와 같음)", "default", "alt"))
						.add("dry_run", bool("true면 바뀔 것만 보고 악보는 그대로(기본 false)"))
						.add("rank", intOrString("한도를 볼 작곡 랭크(score_stats와 같음, 기본 \"1\")"))
						.add("song_rule", stringEnum("한도 기준(score_stats와 같음, 생략 = 트랙 기준)", ProjectTools.SONG_RULES))
						.add("change_finalized", FitTools.changeFinalizedArg()))
						.object("track", "part", "edits"),
				NoteEditTools::edit);

		r.add("score_diff",
				"악보 두 판을 음 하나하나 비교한다(읽기만, 참조 MIDI 불필요): first와 second(생략 = 열린 악보). 트랙은 순서대로, 음은 파트와 시작 위치로 짝짓는다. "
						+ "counts 다음에 목록: only_first, only_second, changed(시작·음높이가 같고 길이나 세기가 다름), pitch(시작만 같음). 트랙 수, 템포, 박자, "
						+ "앞머리(lead_in) 길이, 트랙 설정이 다르면 score_differences에 적고 음을 밀어 맞추지 않는다. 모두 같으면 identical true"
						+ "(제목·마커는 보지 않음).",
				Reply.args(props()
						.add("first", string("첫째 판 .mmi 절대 경로(스냅샷 파일도 됨)"))
						.add("second", string("둘째 판 .mmi 절대 경로. 생략 = 열린 악보")))
						.object("first"),
				NoteEditTools::diff);
	}

	private static JsonObject edit() {
		return props()
				.add("pos", string("고를 음의 시작 \"마디:박:틱\"(score_notes의 pos)"))
				.add("pitch", intOrString("고를 음의 음높이(여럿이 걸릴 때, 또는 확인용)"))
				.add("set", described(props()
						.add("pitch", intOrString("새 음높이"))
						.add("vel", integer("새 세기 0~15", 0, 15))
						.add("len", intOrString("새 길이(틱 또는 MML 길이)"))
						.add("pos", string("새 시작"))
						.add("shift", integer("시작을 옮길 틱(음수 = 일찍)"))
						.add("keep_length", bool("true면 pos·shift가 음을 통째로 옮긴다(기본은 끝을 그대로 두고 길이가 바뀜)"))
						.object(), "바꿀 값만"))
				.add("split", array("이어지는 음들로 나눔(원래 끝까지). 조각의 길이는 len 또는 다음 조각의 pos까지, 마지막은 생략하면 원래 끝까지", props()
						.add("pos", string("조각의 시작(첫 조각은 주지 않음, 생략 = 앞 조각의 끝)"))
						.add("len", intOrString("길이"))
						.add("pitch", intOrString("음높이(생략 = 원래)"))
						.add("vel", integer("세기(생략 = 원래)", 0, 15))
						.object()))
				.add("delete", bool("true면 지움"))
				.object("pos");
	}

	private static JsonObject described(JsonObject schema, String description) {
		schema.addProperty("description", description);
		return schema;
	}

	// ---- score_edit_notes ----

	private static Object edit(ServerState s, Args a) {
		Project p = s.project();
		int track = a.reqInt("track");
		String part = a.reqString("part");
		String[] pa = ScoreTools.pitchArgs(a);
		List<NoteEdits.Edit> edits = new ArrayList<>();
		boolean pitched = false;
		JsonArray given = a.reqArray("edits");
		for (int i = 0; i < given.size(); i++) {
			NoteEdits.Edit e = readEdit(given.get(i), i);
			pitched |= e.set() != null && e.set().pitch() != null
					|| e.split() != null && e.split().stream().anyMatch(x -> x.pitch() != null);
			edits.add(e);
		}
		if (pitched) {
			ScoreTools.exactRanges(s);
		}
		boolean dry = a.optBool("dry_run", false);
		NoteEdits.Result r = p.editNotes(track, part, new NoteEdits.Options(edits, a.optInt("tolerance", 0), "sounding".equals(pa[0]), pa[1],
				dry, FitTools.writeOptions(a)));
		JsonObject o = Json.tree(r).getAsJsonObject();
		if (!dry && s.reference() != null) {
			JsonElement c = s.compareSummary(r.changedMeasures()).summary();
			if (c.isJsonObject()) {
				o.add("compare_summary", Reply.pick(c.getAsJsonObject(), List.of("skipped", "reason", "text")));
			}
		}
		return Reply.finish(s, a, o, c -> compactEdit(c, r));
	}

	/** One line per changed note ("0: 5:1:0 C4 96 v12 → 5:1:0 D4 96 v12"), the first {@value #EDIT_LIST}. */
	private static JsonObject compactEdit(JsonObject o, NoteEdits.Result r) {
		JsonArray lines = new JsonArray();
		for (NoteEdits.Changed c : r.changed()) {
			lines.add(c.edit() + ": " + c.before().text() + " → "
					+ (c.after().isEmpty() ? "지움" : String.join(" + ", c.after().stream().map(NoteView::text).toList())));
		}
		o.add("changed", lines);
		if (o.get("snapshot").isJsonObject()) {
			o.add("snapshot", Reply.pick(o.getAsJsonObject("snapshot"), List.of("id", "path")));
		}
		o.addProperty("changed_measures", Reply.clip(OmrTools.pageList(r.changedMeasures()), 120));
		if (Reply.cap(o, "changed", EDIT_LIST, null) > 0) {
			o.addProperty("changed_total", r.changed().size());
		}
		return o;
	}

	private static final Set<String> EDIT_KEYS = Set.of("pos", "pitch", "set", "split", "delete");
	private static final Set<String> SET_KEYS = Set.of("pitch", "vel", "len", "pos", "shift", "keep_length");
	private static final Set<String> PIECE_KEYS = Set.of("pos", "len", "pitch", "vel");

	private static NoteEdits.Edit readEdit(JsonElement e, int i) {
		String where = "수정 " + i + "번(0부터)";
		Args x = object(e, where, EDIT_KEYS);
		try {
			String pos = x.reqString("pos");
			NoteEdits.Change set = null;
			if (x.has("set")) {
				Args c = object(x.raw("set"), where + " set", SET_KEYS);
				set = new NoteEdits.Change(value(c, "pitch", i), c.optInt("vel"), value(c, "len", i), c.optString("pos"), c.optInt("shift"),
						c.optBool("keep_length", false));
			}
			List<NoteEdits.Piece> split = null;
			if (x.has("split")) {
				split = new ArrayList<>();
				for (JsonElement y : x.reqArray("split")) {
					Args c = object(y, where + " split 조각 " + split.size(), PIECE_KEYS);
					split.add(new NoteEdits.Piece(c.optString("pos"), value(c, "len", i), value(c, "pitch", i), c.optInt("vel")));
				}
			}
			return new NoteEdits.Edit(pos, value(x, "pitch", i), set, split, x.optBool("delete", false));
		} catch (EngineException ex) {
			if (ex.getMessage().startsWith(where)) {
				throw ex;
			}
			Map<String, Object> d = new java.util.LinkedHashMap<>(ex.details());
			d.put("edit", i);
			throw new EngineException(ex.code(), where + ": " + ex.getMessage(), d, ex);
		}
	}

	private static Object value(Args x, String key, int i) {
		return Args.numberOrString(x.raw(key), i, "edits", key);
	}

	private static Args object(JsonElement e, String where, Set<String> keys) {
		if (e == null || !e.isJsonObject()) {
			throw Args.bad(where + "은(는) 객체여야 함(키: " + new java.util.TreeSet<>(keys) + ")", "argument", "edits");
		}
		for (String k : e.getAsJsonObject().keySet()) {
			if (!keys.contains(k)) {
				throw Args.bad(where + "에 모르는 키 " + k + " (쓸 수 있는 키: " + new java.util.TreeSet<>(keys) + ")", "argument", "edits", "unknown", k);
			}
		}
		return new Args(e.getAsJsonObject());
	}

	// ---- score_diff ----

	private static Object diff(ServerState s, Args a) {
		Path first = ProjectTools.path(s, a.reqString("first").trim(), "first");
		String b = a.optString("second");
		if (b != null && b.isBlank()) {
			throw Args.bad("second가 비어 있음(열린 악보와 비교하려면 생략)", "argument", "second");
		}
		Path second = b == null ? null : ProjectTools.path(s, b.trim(), "second");
		ScoreDiff.Result r = ScoreDiff.run(s.engine(), first, second);
		return Reply.finish(s, a, Json.tree(r).getAsJsonObject(), o -> compactDiff(o, r));
	}

	private static JsonObject compactDiff(JsonObject o, ScoreDiff.Result r) {
		JsonArray d = new JsonArray();
		for (JsonElement e : o.getAsJsonArray("score_differences")) {
			d.add(withoutNulls(e.getAsJsonObject()));
		}
		o.add("score_differences", d);
		Reply.cap(o, "score_differences", DIFF_LIST, null);
		JsonArray tracks = new JsonArray();
		for (JsonElement e : o.getAsJsonArray("tracks")) {
			tracks.add(withoutNulls(e.getAsJsonObject()));
		}
		o.add("tracks", tracks);
		o.add("only_first", only(r.onlyFirst()));
		o.add("only_second", only(r.onlySecond()));
		JsonArray changed = new JsonArray();
		for (ScoreDiff.Pair p : r.changed()) {
			changed.add(place(p.track(), p.part()) + p.first().text() + " → " + p.second().len() + " v" + p.second().vel());
		}
		o.add("changed", changed);
		JsonArray pitch = new JsonArray();
		for (ScoreDiff.Pair p : r.pitch()) {
			boolean rest = p.first().len() == p.second().len() && p.first().vel() == p.second().vel();
			pitch.add(place(p.track(), p.part()) + p.first().text() + " → " + p.second().name()
					+ (rest ? "" : " " + p.second().len() + " v" + p.second().vel()));
		}
		o.add("pitch", pitch);
		for (String k : new String[] { "only_first", "only_second", "changed", "pitch" }) {
			Reply.cap(o, k, DIFF_LIST, null);
		}
		Reply.toEnd(o, "warnings");
		Reply.toEnd(o, "omitted");
		return o;
	}

	private static String place(int track, String part) {
		return "트랙 " + track + " " + part + " ";
	}

	private static JsonArray only(List<ScoreDiff.Only> l) {
		JsonArray a = new JsonArray();
		l.forEach(x -> a.add(place(x.track(), x.part()) + x.note().text()));
		return a;
	}

	private static JsonObject withoutNulls(JsonObject o) {
		JsonObject r = new JsonObject();
		o.entrySet().forEach(e -> {
			if (!e.getValue().isJsonNull()) {
				r.add(e.getKey(), e.getValue());
			}
		});
		return r;
	}
}
