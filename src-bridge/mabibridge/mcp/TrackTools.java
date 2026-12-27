package mabibridge.mcp;

import static mabibridge.mcp.ToolRegistry.bool;
import static mabibridge.mcp.ToolRegistry.intArray;
import static mabibridge.mcp.ToolRegistry.integer;
import static mabibridge.mcp.ToolRegistry.props;
import static mabibridge.mcp.ToolRegistry.string;
import static mabibridge.mcp.ToolRegistry.stringEnum;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;

import mabibridge.engine.EngineException;
import mabibridge.engine.MmlImport;
import mabibridge.engine.NoteView;
import mabibridge.engine.Project;
import mabibridge.engine.TrackMerge;

/** {@code score_merge_tracks}, {@code track_import_mml} and {@code track_delete} (tracks are removed / inserted, so mapping is renumbered). */
final class TrackTools {

	private TrackTools() {}

	static void register(ToolRegistry r) {
		JsonObject pair = new JsonObject();
		pair.addProperty("type", "array");
		pair.addProperty("description", "[트랙 번호, 파트 \"melody\"|\"chord1\"|\"chord2\"]");
		pair.add("items", ToolRegistry.intOrString("트랙 번호 또는 파트 이름"));
		pair.addProperty("minItems", 2);
		pair.addProperty("maxItems", 2);

		r.add("score_merge_tracks",
				"같은 악기(program)의 트랙 2개 이상을 한 트랙(멜로디·화음1·화음2)으로 합친다. 원본 트랙은 지우므로(keep_sources: true면 남김) 뒤 트랙 번호가 "
						+ "당겨지고 compare 매핑도 따라간다(renumbered). 노래 파트는 옮기지 않는다. 먼저 스냅샷을 남긴다(dry_run: true면 세기만). strategy "
						+ "by_voice(기본): 시작 틱마다 높은 음부터 비어 있는 성부에 넣고, 자리가 모자라면 바깥 음을 남기고 안쪽 음을 뺀다(dropped). keep_parts: 음이 있는 "
						+ "파트를 순서대로 빈 파트에(3개를 넘으면 BAD_ARGUMENT). priority: order [[트랙, 파트], …]의 셋째까지 melody·chord1·chord2, "
						+ "넷째부터는 빈자리에만; order에 없는 파트는 뺀다. 시작과 음높이가 같은 음은 하나로(duplicates_merged), 한 성부 안 1~5틱 쉼표는 앞 음을 늘려 메운다. "
						+ "한도 초과는 over·rank_limits로 알린다. 마무리한 악보에서는 한도 초과가 늘면 OVER_LIMIT, 시그니처·끝 맞춤이 달라지면 FINALIZED로 거절한다.",
				props()
						.add("tracks", intArray("합칠 트랙 번호(1부터) 2개 이상. 순서가 keep_parts의 파트 순서"))
						.add("target", integer("결과를 담을 트랙(tracks 중 하나, 기본 첫째). 이름·음량·좌우·노래 파트는 이 트랙 것", 1, null))
						.add("strategy", stringEnum("by_voice(기본), keep_parts, priority", TrackMerge.BY_VOICE, TrackMerge.KEEP_PARTS,
								TrackMerge.PRIORITY))
						.add("order", ToolRegistry.array("strategy priority의 우선순위 [[트랙, 파트], …], 예 [[8, \"melody\"], [6, \"melody\"], "
								+ "[6, \"chord1\"]] — 첫째 → melody, 둘째 → chord1, 셋째 → chord2", pair))
						.add("rank", FitTools.rankArg())
						.add("song_rule", FitTools.songRuleArg())
						.add("change_finalized", FitTools.changeFinalizedArg())
						.add("dry_run", bool("true면 바꾸지 않고 결과만 센다(기본 false)"))
						.add("max_len_ticks", integer("합치기 전 음 길이 상한(틱, 6의 배수, 4분음표 = 96). 생략하면 그대로", 6, null))
						.add("keep_sources", bool("true면 원본 트랙(대상 말고)을 지우지 않고 그대로 둔다(기본 false)"))
						.object("tracks"),
				TrackTools::merge);

		r.add("track_import_mml",
				"MML 글 \"MML@멜로디,화음1,화음2[,노래];\"로 트랙을 더한다(MabiIcco의 MML 가져오기와 같은 해석). mml, sheets(자브키엘 악보집의 장들을 순서대로 "
						+ "이어 붙임), in_mml(파일)로 준다. 먼저 스냅샷을 남긴다. 글의 t 명령은 악보 전역 템포에 들어간다(tempo_changed, 경고 tempo_merged). "
						+ "BAD_ARGUMENT: MML@로 시작하지 않음, MML에 없는 글자, 파트 4개 넘음, 음이 하나도 없음, 노래 파트에 음이 있는데 노래 악기(V/C)도 "
						+ "song_program도 없음. 24트랙이 차 있으면 TOO_MANY_TRACKS. 시그니처나 조율음이 이 악기에 맞지 않거나, 마무리한 악보에서 머리 마디에 다른 음이 있거나 공통 끝을 넘으면 FINALIZED(change_finalized: true면 글 그대로 더하고 warnings로 알림), 한도를 "
						+ "넘으면 OVER_LIMIT(글의 템포로 길어지는 다른 트랙도 본다). 응답: track(새 번호), parts, rank_limits, fits, parse_warnings(건너뛴 토큰), "
						+ "renumbered(insert_at 뒤 트랙).",
				props()
						.add("mml", string("\"MML@멜로디,화음1,화음2[,노래];\"(파트 1~4개). sheets와 함께 주면 1장"))
						.add("sheets", ToolRegistry.array("자브키엘 악보집의 장들(MML@…; 문자열, 장 순서대로, 64장까지)",
								string("한 장의 MML@…;")))
						.add("in_mml", mmlFiles())
						.add("program", integer("악기 번호(instruments의 program)", 0, null))
						.add("name", string("트랙 이름(32자까지, 줄바꿈과 \"MML@\" 불가, 기본 Track<n>)"))
						.add("song_program", integer("노래 악기 번호. −1 = 코러스 없음(기본), −2 = 노래 제외, 그 밖은 코러스(C) 악기 100·110(MabiIcco처럼 노래·마이크 V는 받지 않음)", -2, null))
						.add("panpot", integer("좌우 위치 0~127(기본 64)", 0, 127))
						.add("volume", integer("음량 0~127(기본 100)", 0, 127))
						.add("insert_at", integer("새 트랙의 위치(1부터, 기본 맨 뒤). 그 자리 뒤 트랙 번호는 하나씩 밀림", 1, null))
						.add("rank", FitTools.rankArg())
						.add("song_rule", FitTools.songRuleArg())
						.add("change_finalized", FitTools.changeFinalizedArg())
						.object("program"),
				TrackTools::importMml);

		r.add("track_delete",
				"트랙 하나를 지운다. 먼저 스냅샷을 남긴다(restore로 악보·트랙별 song_rule·compare 매핑을 함께 되돌림). 뒤 트랙 번호가 하나씩 당겨지고 compare "
						+ "매핑과 트랙별 song_rule도 따라 바뀐다(renumbered: 옛 번호 → 새 번호, mapping_after).",
				props().add("track", integer("지울 트랙 번호(1부터)", 1, null)).object("track"),
				TrackTools::delete);
	}

	private static Object delete(ServerState s, Args a) {
		int n = a.reqInt("track");
		Project.TrackDeleteResult r = s.project().deleteTrack(n);
		JsonObject o = Json.tree(r).getAsJsonObject();
		o.add("mapping_after", remapMapping(s, k -> k == n ? 0 : (k > n ? k - 1 : k)));
		return o;
	}

	private static Object merge(ServerState s, Args a) {
		List<TrackMerge.OrderEntry> order = null;
		JsonElement oe = a.raw("order");
		if (oe != null) {
			if (!oe.isJsonArray()) {
				throw Args.bad("order는 [[트랙, 파트], …] 배열", "argument", "order");
			}
			order = new ArrayList<>();
			int i = 0;
			for (JsonElement e : oe.getAsJsonArray()) {
				if (!e.isJsonArray() || e.getAsJsonArray().size() != 2) {
					throw Args.bad("order[" + i + "]는 [트랙 번호, 파트 이름] 두 칸 배열: " + e, "index", i, "entry", e.toString());
				}
				JsonArray p = e.getAsJsonArray();
				int track = Args.toInt(p.get(0), "order[" + i + "][0]");
				JsonElement pe = p.get(1);
				if (!pe.isJsonPrimitive() || !pe.getAsJsonPrimitive().isString()) {
					throw Args.bad("order[" + i + "][1]은 파트 이름(melody, chord1, chord2): " + pe, "index", i, "entry",
							e.toString());
				}
				order.add(new TrackMerge.OrderEntry(track, pe.getAsString()));
				i++;
			}
		}
		Project p = s.project();
		TrackMerge.Result r = p.mergeTracks(a.optIntList("tracks"), a.optInt("target"), a.optString("strategy"), order,
				FitTools.writeOptions(a), a.optBool("dry_run", false), a.optInt("max_len_ticks"),
				a.optBool("keep_sources", false));
		JsonObject o = Json.tree(r).getAsJsonObject();
		if (!r.dryRun() && !r.removedTracks().isEmpty()) {
			o.add("mapping_after", remapMapping(s, n -> {
				int shift = 0;
				for (int rm : r.removedTracks()) {
					if (rm == n) {
						return 0;
					}
					if (rm < n) {
						shift++;
					}
				}
				return n - shift;
			}));
		}
		return o;
	}

	private static JsonObject mmlFiles() {
		JsonObject o = ToolRegistry.array("mml·sheets 대신 MML을 읽을 UTF-8 파일(한 파일에 MML@…; 하나), 악보집이면 장 순서대로 경로 배열. 응답은 짧게",
				string("경로"));
		JsonArray t = new JsonArray();
		t.add("string");
		t.add("array");
		o.add("type", t);
		return o;
	}

	private static Object importMml(ServerState s, Args a) {
		List<String> files = NotesFile.mml(s, a);
		if (files == null) {
			return importMml(s, a, inlineSheets(a));
		}
		try {
			return compactImport(s.project(), NotesFile.unprinted(() -> importMml(s, a, files)));
		} catch (EngineException e) {
			throw NotesFile.unquoted(e);
		} catch (IllegalArgumentException e) {
			throw Args.bad("in_mml: 너무 큰 수가 든 명령이 있어 MML을 해석할 수 없음", "argument", "in_mml");
		} catch (RuntimeException e) {
			// a fault of ours: the log gets its trace, but not its message, which may quote the text
			IllegalStateException x = new IllegalStateException("in_mml: " + e.getClass().getName());
			x.setStackTrace(e.getStackTrace());
			throw x;
		}
	}

	/** Parse warnings an in_mml reply shows. */
	private static final int WARNINGS_SHOWN = 5;

	/**
	 * The reply of an import from a file: what tells that the text went in as meant (notes, first and last position and
	 * characters per part, tempo commands, where the parser skipped something), without lists that grow with the text and
	 * without the text itself.
	 */
	private static JsonObject compactImport(Project p, JsonObject full) {
		JsonObject o = Reply.pick(full, List.of("ok", "track", "name", "program", "instrument", "song_program", "sheets", "notes"));
		int track = full.get("track").getAsInt();
		JsonObject limits = full.getAsJsonObject("rank_limits").getAsJsonObject("parts");
		JsonObject parts = new JsonObject();
		for (Map.Entry<String, JsonElement> e : full.getAsJsonObject("parts").entrySet()) {
			JsonObject c = e.getValue().getAsJsonObject().deepCopy();
			if (Reply.num(c, "input_chars") == 0) {
				continue;
			}
			List<NoteView> l = p.notes(track, e.getKey(), 1, LAST_MEASURE);
			if (!l.isEmpty()) {
				c.addProperty("first", l.get(0).pos());
				c.addProperty("last", l.get(l.size() - 1).pos());
			}
			if (limits.has(e.getKey())) {
				c.addProperty("over_by", Reply.num(limits.getAsJsonObject(e.getKey()), "over_by"));
			}
			parts.add(e.getKey(), c);
		}
		o.add("parts", parts);
		o.add("fits", full.get("fits"));
		o.addProperty("tempo_commands", full.getAsJsonArray("tempos").size());
		o.add("tempo_changed", full.get("tempo_changed"));
		o.add("parse_warning_count", full.get("parse_warning_count"));
		JsonArray pw = new JsonArray();
		for (JsonElement e : full.getAsJsonArray("parse_warnings")) {
			if (pw.size() == WARNINGS_SHOWN) {
				break;
			}
			JsonObject w = Reply.pick(e.getAsJsonObject(), List.of("part", "sheet", "index"));
			w.addProperty("command", command(e.getAsJsonObject().get("token").getAsString().charAt(0)));
			pw.add(w);
		}
		o.add("parse_warnings", pw);
		for (String k : new String[] { "renumbered", "mapping_after" }) {
			if (full.has(k) && !full.getAsJsonObject(k).isEmpty()) {
				o.add(k, full.get(k));
			}
		}
		o.add("snapshot_id", full.get("snapshot_id"));
		o.add("warnings", full.get("warnings"));
		return o;
	}

	/** What kind of command a skipped token is, in a word of ours: the token is text of the file. */
	private static String command(char first) {
		return switch (Character.toLowerCase(first)) {
		case 'v' -> "volume";
		case 't' -> "tempo";
		case 'l' -> "length";
		case 'o', '<', '>' -> "octave";
		case '&' -> "tie";
		case 'r' -> "rest";
		default -> "note";
		};
	}

	/** A measure after the end of any score (for "to the end"). */
	static final int LAST_MEASURE = 1_000_000;

	private static List<String> inlineSheets(Args a) {
		List<String> sheets = new ArrayList<>();
		String mml = a.optString("mml");
		if (mml != null) {
			sheets.add(mml);
		}
		JsonElement se = a.raw("sheets");
		if (se != null) {
			if (!se.isJsonArray()) {
				throw Args.bad("sheets는 MML 문자열 배열", "argument", "sheets");
			}
			int i = 0;
			for (JsonElement e : se.getAsJsonArray()) {
				if (!e.isJsonPrimitive() || !e.getAsJsonPrimitive().isString()) {
					throw Args.bad("sheets[" + i + "]는 MML 문자열", "index", i);
				}
				sheets.add(e.getAsString());
				i++;
			}
			if (i == 0) {
				throw Args.bad("sheets가 비어 있음", "argument", "sheets");
			}
		}
		if (sheets.isEmpty()) {
			throw Args.bad("mml, sheets 또는 in_mml이 필요함(\"MML@멜로디,화음1,화음2[,노래];\")", "argument", "mml");
		}
		return sheets;
	}

	private static JsonObject importMml(ServerState s, Args a, List<String> sheets) {
		Project p = s.project();
		MmlImport.Result r = p.importMml(sheets, a.reqInt("program"), a.optString("name"), a.optInt("song_program"),
				a.optInt("panpot"), a.optInt("volume"), a.optInt("insert_at"), FitTools.writeOptions(a));
		JsonObject o = Json.tree(r).getAsJsonObject();
		if (!r.renumbered().isEmpty()) {
			int at = r.track();
			o.add("mapping_after", remapMapping(s, n -> n >= at ? n + 1 : n));
		}
		return o;
	}

	/** Renumbers the compare mapping keys (f returns 0 = the track was removed) and returns the new mapping JSON. */
	private static JsonObject remapMapping(ServerState s, java.util.function.IntUnaryOperator f) {
		Map<Integer, MappingEntry> old = s.mapping();
		if (old.isEmpty()) {
			return s.mappingJson();
		}
		Map<Integer, MappingEntry> m = new TreeMap<>();
		for (Map.Entry<Integer, MappingEntry> e : old.entrySet()) {
			int n = f.applyAsInt(e.getKey());
			if (n > 0) {
				m.put(n, e.getValue());
			}
		}
		s.setMapping(m);
		return s.mappingJson();
	}
}
