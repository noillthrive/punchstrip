package mabibridge.mcp;

import static mabibridge.mcp.ToolRegistry.bool;
import static mabibridge.mcp.ToolRegistry.integer;
import static mabibridge.mcp.ToolRegistry.props;
import static mabibridge.mcp.ToolRegistry.stringEnum;

import mabibridge.engine.EngineException;
import mabibridge.engine.Finalize;

/** score_finalize: tuning signature in a lead-in and silent end padding for a finished score. */
final class FinalizeTools {

	private FinalizeTools() {}

	static final String DESCRIPTION = "다 만든 악보를 합주용으로 마무리한다. 곡을 끝낸 뒤 한 번 부른다. 있는 음은 지우거나 바꾸지 않는다. (a) 시그니처: 곡 앞에 온마디 n개(measures_inserted, "
			+ "보통 1)를 넣고 모든 음·템포·박자·마커를 뒤로 민다 — 끝난 뒤에는 마디 번호가 n만큼 커진다. 그 마디에 트랙마다 들리는 음 B·D·G·긴 E의 \"bridge\" 시그니처를 "
			+ "넣는다(노래·마이크·코러스는 노래 파트에, 드럼은 스네어 3번과 크래시). 시작 템포는 원래 첫 틱에도 적는다(자리가 없으면 빼고 경고 tempo_copy_omitted: 나중에 "
			+ "머리 마디를 지우면 시작 템포를 다시 넣는다). 머리 마디의 쉼표만으로 한도를 넘는 파트가 생기면 시그니처를 하나도 넣지 않고, 자리가 없는 트랙은 건너뛰고 이유를 알린다. "
			+ "(b) 끝 맞춤: 가장 늦은 음 끝보다 6틱 넘게 일찍 끝나는 트랙에 세기 0 음 하나를 넣어 모두 같은 틱에 끝나게 한다. 사용자가 원하지 않는 쪽은 signature: "
			+ "false, end_padding: false. 다시 불러도 더 넣지 않는다(already_present). 악기에 맞지 않는 시그니처·조율음은 경고 signature_misfit·tuning_note_misfit으로 알리고 그대로 둔다. 그 뒤 쓰기 도구는 시그니처·끝 맞춤을 바꾸는 호출을 "
			+ "FINALIZED로, 한도 초과를 늘리는 호출을 OVER_LIMIT로 거절한다. 악보가 바뀔 때만 먼저 스냅샷을 남긴다. dry_run: true면 같은 보고만 "
			+ "한다(would_change).";

	static void register(ToolRegistry r) {
		r.add("score_finalize", DESCRIPTION,
				Reply.changingArgs(props()
						.add("signature", bool("머리 마디와 시그니처를 넣을지(기본 true)"))
						.add("end_padding", bool("끝을 세기 0 음으로 맞출지(기본 true)"))
						.add("velocity", integer("시그니처 모든 음의 세기 1~15(기본 12, 일반 악기 기준; 실로폰은 같은 크기가 되게 바꾸고, 드럼은 3 크게, 마이크는 3 작게). 쓴 세기가 "
								+ "다른 트랙은 requested_velocity·velocities로, score_audit가 작다고 할 세기는 velocity_note로 알림", 1, 15))
						.add("on_existing_tuning", stringEnum("틱 0에 MabiIcco 조율음이 이미 있을 때: skip(기본, 시그니처 안 넣음) 또는 "
								+ "prepend(그 앞에 넣음)", Finalize.TUNING_SKIP, Finalize.TUNING_PREPEND))
						.add("dry_run", bool("true면 바꾸지 않고 결과만 보고(기본 false)"))
						.add("rank", FitTools.rankArg())
						.add("song_rule", FitTools.songRuleArg()))
						.object(),
				FinalizeTools::run);
	}

	private static Object run(ServerState s, Args a) {
		try {
			s.engine().ensureDls();
		} catch (EngineException e) {
			System.err.println("[mcp] score_finalize: DLS를 읽지 못해 properties 음역으로 고름: " + e.getMessage());
		}
		Finalize.Options o = new Finalize.Options(a.optBool("signature", true), a.optBool("end_padding", true),
				a.optInt("velocity", Finalize.DEFAULT_VELOCITY), a.optString("on_existing_tuning"), a.optBool("dry_run", false),
				FitTools.rank(a), a.optString("song_rule"));
		return Reply.finish(s, a, Json.tree(s.project().finalizeScore(o)).getAsJsonObject(), FinalizeTools::compact);
	}

	/** The signature of this track has a note with another velocity than the one asked for. */
	private static boolean otherVelocity(com.google.gson.JsonObject track) {
		if (!track.has("velocities") || !track.get("velocities").isJsonArray()) {
			return false;
		}
		for (com.google.gson.JsonElement v : track.getAsJsonArray("velocities")) {
			if (v.getAsInt() != track.get("requested_velocity").getAsInt()) {
				return true;
			}
		}
		return false;
	}

	/** Compact score_finalize: per-track lines with the main values. */
	static com.google.gson.JsonObject compact(com.google.gson.JsonObject o) {
		for (String[] k : new String[][] { { "signature", "track,name,status,slot,sounding,chars_added,reason" },
				{ "padding", "track,name,status,slot,pos,pitch_name,chars_added,reason" } }) {
			if (o.has(k[0]) && o.get(k[0]).isJsonObject()) {
				com.google.gson.JsonObject sec = o.getAsJsonObject(k[0]);
				if (sec.has("tracks") && sec.get("tracks").isJsonArray()) {
					com.google.gson.JsonArray out = new com.google.gson.JsonArray();
					for (com.google.gson.JsonElement e : sec.getAsJsonArray("tracks")) {
						com.google.gson.JsonObject t = e.getAsJsonObject();
						com.google.gson.JsonObject c = Reply.pick(t, java.util.List.of(k[1].split(",")));
						if (otherVelocity(t)) {
							c.add("requested_velocity", t.get("requested_velocity"));
							c.add("velocities", t.get("velocities"));
						}
						if (t.has("velocity_note") && !t.get("velocity_note").isJsonNull()) {
							c.add("velocity_note", t.get("velocity_note"));
						}
						out.add(c);
					}
					sec.add("tracks", out);
				}
			}
		}
		Reply.omitted(o, "signature.tracks[]·padding.tracks[]", "트랙마다 program·instrument·kind·written·timbre·target_pitch·"
				+ "target_source·detail·velocity_rule·velocity_offset·쓴 그대로인 velocities(시그니처), end_tick·tick·len·pitch·cost_by_slot(끝 맞춤)을 뺌");
		Reply.keepKeys(o, "chars", java.util.List.of("track", "name", "after", "added", "fits_after", "over_after"),
				"트랙마다 song_rule·before·fits_before를 뺌");
		Reply.toEnd(o, "omitted");
		Reply.toEnd(o, "text");
		return o;
	}
}
