package mabibridge.mcp;

import static mabibridge.mcp.ToolRegistry.array;
import static mabibridge.mcp.ToolRegistry.bool;
import static mabibridge.mcp.ToolRegistry.integer;
import static mabibridge.mcp.ToolRegistry.props;
import static mabibridge.mcp.ToolRegistry.stringEnum;

import com.google.gson.JsonObject;

import mabibridge.engine.Hygiene;
import mabibridge.engine.ScoreAudit;

/** 0.8.0 hygiene tools: score_swap_parts, score_close_gaps (gaps / drum_fill), score_audit. */
final class HygieneTools {

	private HygieneTools() {}

	private static final String[] SWAP_PARTS = { "melody", "chord1", "chord2" };

	static void register(ToolRegistry r) {
		r.add("score_swap_parts",
				"한 트랙의 두 악기 파트(melody·chord1·chord2) 음을 통째로 맞바꾼다. 음은 그대로고, 같은 두 파트로 다시 부르면 원래대로 돌아온다. 음이 많은 파트가 한도가 "
						+ "작은 칸에 들어 넘친 경우에 쓴다(드럼에서 촘촘한 하이햇이 chord1, 성긴 스네어가 melody). 노래 파트와 악기가 쓰지 않는 파트는 BAD_ARGUMENT. 게임 MML "
						+ "발음이 달라지면 경고 tempo_boundary, 한도를 넘는 파트가 생기면 rank_over. 응답: chars_before/after, rank_before/after. "
						+ "dry_run: true면 세기만.",
				props()
						.add("track", integer("트랙 번호(1부터)", 1, null))
						.add("a", stringEnum("바꿀 파트 하나", SWAP_PARTS))
						.add("b", stringEnum("바꿀 다른 파트", SWAP_PARTS))
						.add("dry_run", bool("true면 바꾼 결과만 세고 악보는 그대로(기본 false)"))
						.add("rank", FitTools.rankArg())
						.add("song_rule", FitTools.songRuleArg())
						.object("track", "a", "b"),
				(s, a) -> s.project().swapParts(a.reqInt("track"), a.reqString("a"), a.reqString("b"),
						a.optBool("dry_run", false), FitTools.rank(a), a.optString("song_rule")));

		r.add("score_pack_parts",
				"한 트랙의 melody·chord1·chord2 사이에서 구간을 맞바꿔 글자 수 초과를 줄인다. 음의 시작·길이·음높이·세기는 악보와 게임 MML 양쪽에서 그대로다. "
						+ "노래·조율음·시그니처·세기 0 음은 옮기지 않고 타악기는 건너뛴다. 어느 파트도 초과가 늘지 않고 전체 초과가 줄면 일부만이라도 적용한다. dry_run 기본 true(미리 "
						+ "보기): 적용하려면 dry_run: false, 그때 먼저 스냅샷을 남긴다. 응답: chars_before/after, rank_before/after, "
						+ "target_over_by(reserve_melody를 포함해 남은 초과), would_change, changed.",
				props()
						.add("track", integer("트랙 번호(1부터)", 1, null))
						.add("dry_run", bool("true(기본)면 미리 보기, false면 적용"))
						.add("reserve_melody", integer("멜로디에 비워 둘 글자 수(기본 0, score_finalize 전에는 예를 들어 30)", 0, null))
						.add("rank", FitTools.rankArg())
						.add("song_rule", FitTools.songRuleArg())
						.object("track"),
				(s, a) -> s.project().packParts(a.reqInt("track"), a.optBool("dry_run", true), FitTools.rank(a),
						a.optString("song_rule"), a.optInt("reserve_melody", 0)));

		r.add("score_close_gaps",
				"짧은 쉼표를 메워 글자를 줄인다. 음 시작·음높이·세기·음 수는 그대로고 길이만 바뀐다. dry_run 기본 true(미리 보기): 적용하려면 dry_run: false, 그때 "
						+ "먼저 스냅샷을 남긴다. mode gaps(기본, 음높이 악기): max_gap_ticks 이하인 쉼표를 앞 음을 늘려 메운다. 생략하면 악기별 "
						+ "기본값(피아노·베이스·하프·류트·현악 12틱, 관악·노래 6틱, 실로폰 24틱; 북·심벌즈·핸드벨·빈 병·새소리는 길이가 소리를 바꾸므로 0, 직접 주면 메우고 경고 "
						+ "default_gap_0). 음악적 쉼표는 언제나 남긴다: 80 ms(관악·노래·타악기 45 ms)보다 긴 것, 스타카토와 긴 음 뒤의 12틱 이상, 관악·노래의 같은 음 사이, "
						+ "셋잇단 길이의 어긋난 쉼표. unison_clash를 새로 만들지 않고, 울림이 긴 악기와 노래는 2.75초를 넘겨 늘리지 않는다. mode drum_fill(드럼 "
						+ "27·스네어드럼 65만, 다른 악기면 BAD_ARGUMENT): 타격 길이를 다음 타격 안에서 글자가 가장 적은 값으로 늘리거나 줄인다(24틱 아래로는 줄이지 않음). 잔향 "
						+ "꼬리가 조금 달라진다(잰 차이 신호 −19 dB 이하, 게임에서는 확인 전). 두 mode 모두 템포 변경을 넘지 않고, 세기 0 음과 그 앞 음·조율 음표는 건드리지 않으며, "
						+ "글자가 늘어나는 파트는 그대로 둔다. skip_parts_that_grow: false면 그런 파트도 바꾸고, 그때 마무리한 악보에서 한도 초과가 늘면 OVER_LIMIT로 거절한다(미리 보기도).",
				props()
						.add("track", integer("트랙 번호(1부터)", 1, null))
						.add("parts", array("다룰 파트(기본: 악기가 쓰는 melody·chord1·chord2, 노래 제외)",
								stringEnum("파트", ScoreTools.PARTS)))
						.add("from_measure", integer("시작 마디(기본 1). 이 범위에서 시작하는 음만 늘린다", 1, null))
						.add("to_measure", integer("끝 마디(포함, 기본 끝까지)", 1, null))
						.add("max_gap_ticks", integer("mode gaps에서 메울 가장 긴 쉼표(틱). 생략 = 악기별 기본값. 음악적 쉼표 규칙은 그대로", 1, 768))
						.add("mode", stringEnum("gaps(기본) 또는 drum_fill(드럼 27·스네어드럼 65 트랙)", Hygiene.MODE_GAPS, Hygiene.MODE_DRUM_FILL))
						.add("dry_run", bool("true(기본)면 결과만 보고 악보는 그대로. false면 적용"))
						.add("skip_parts_that_grow", bool("true(기본)면 글자가 늘어나는 파트는 그대로 둔다. false면 늘어나도 바꾼다"))
						.add("rank", FitTools.rankArg())
						.add("song_rule", FitTools.songRuleArg())
						.object("track"),
				(s, a) -> s.project().closeGaps(a.reqInt("track"), RenderTools.stringList(a, "parts"), a.optInt("from_measure"),
						a.optInt("to_measure"), a.optInt("max_gap_ticks"), a.optString("mode"), a.optBool("dry_run", true),
						a.optBool("skip_parts_that_grow", true), FitTools.rank(a), a.optString("song_rule")));

		r.add("score_audit",
				"악보를 고치지 않고 점검한다. 곡을 끝내기 전에 부른다. findings는 심각한 순이고(error = 게임에서 틀림, warning = 문제일 가능성, info = 글자 "
						+ "절약·힌트) 찾은 것마다 위치와 fix_tool(고치는 도구)이 있다. 검사: rank_over(한도 초과), slot_inversion(파트를 바꾸면 줄어듦), "
						+ "micro_gaps·drum_fill_savings(score_close_gaps로 줄일 글자), stray_note(긴 쉼표 사이의 짧은 음), "
						+ "velocity_floor(게임에서 안 들리는 세기), velocity_clipped(타악기·실로폰의 v12 이상), kick_unlayered(킥 41에 43·50을 겹치지 "
						+ "않음), mic_note_too_long(마이크 음 2.75초 넘음), note_outlasts_sound(악기 소리가 끊긴 뒤까지 적힌 음), mic_out_of_range·silent_note(소리 없는 적은 음), "
						+ "signature_misfit(score_finalize가 이 악기에 쓰는 음높이가 아닌 시그니처: expected)·tuning_note_misfit(이 악기나 파트에서 제 음으로 나지 않는 조율음), out_of_range(음역 "
						+ "밖), velocity_churn(v 명령이 많음), unison_clash, tempo_mid_note. 음역은 음원(DLS)으로 보고(처음 부르면 몇 초), 읽지 못하면 "
						+ "properties 음역으로 하고 range_check에 적는다. 짧은 응답은 findings 앞 " + AUDIT_FINDINGS + "개, 찾은 것마다 예시 3개와 지울 틱 " + AUDIT_TICKS
						+ "개까지.",
				Reply.args(props()
						.add("track", integer("트랙 번호(1부터). 생략 = 모든 트랙", 1, null))
						.add("rank", FitTools.rankArg())
						.add("song_rule", FitTools.songRuleArg())
						.add("stray_max_len_ticks", integer("stray_note: 이 길이(틱) 이하의 음만 본다(기본 12 = 32분음표)", 6, 96))
						.add("stray_isolation_ticks", integer("stray_note: 앞뒤 쉼표가 모두 이 길이(틱) 이상일 때(기본 96 = 4분음표)",
								48, 3072))
						.add("max_gap_ticks", integer("micro_gaps 추정에 쓸 max_gap_ticks(생략 = 악기별 기본값)", 1,
								Hygiene.MAX_GAP_LIMIT))
						.add("examples", integer("찾은 것마다 보여 줄 예시 위치 수(기본 10)", 1, 50))
						.add("dls", bool("음원(DLS)을 읽어 정확한 음역으로 검사할지(기본 true). false면 properties 음역만")))
						.object(),
				HygieneTools::audit);
	}

	private static Object audit(ServerState s, Args a) {
		ScoreAudit.Options d = ScoreAudit.DEFAULTS;
		ScoreAudit.Options o = new ScoreAudit.Options(bounded(a, "stray_max_len_ticks", d.strayMaxLen(), 6, 96),
				bounded(a, "stray_isolation_ticks", d.strayIsolation(), 48, 3072), bounded(a, "examples", d.examples(), 1, 50),
				a.has("max_gap_ticks") ? bounded(a, "max_gap_ticks", 0, 1, Hygiene.MAX_GAP_LIMIT) : null);
		JsonObject r = Json.tree(s.project().audit(a.optInt("track"), FitTools.rank(a), a.optString("song_rule"), o,
				a.optBool("dls", true))).getAsJsonObject();
		return Reply.finish(s, a, r, HygieneTools::compactAudit);
	}

	static final int AUDIT_FINDINGS = 25;
	static final int AUDIT_TICKS = 40;

	/** Compact score_audit: the most severe findings first, examples and tick lists shortened. */
	static JsonObject compactAudit(JsonObject r) {
		int cutEx = 0;
		int cutTicks = 0;
		if (r.has("findings") && r.get("findings").isJsonArray()) {
			for (com.google.gson.JsonElement e : r.getAsJsonArray("findings")) {
				JsonObject f = e.getAsJsonObject();
				if (!f.has("details") || !f.get("details").isJsonObject()) {
					continue;
				}
				JsonObject d = f.getAsJsonObject("details");
				for (String[] k : new String[][] { { "examples", "3" }, { "ticks", String.valueOf(AUDIT_TICKS) } }) {
					if (d.has(k[0]) && d.get(k[0]).isJsonArray()) {
						com.google.gson.JsonArray l = d.getAsJsonArray(k[0]);
						int max = Integer.parseInt(k[1]);
						if (l.size() > max) {
							com.google.gson.JsonArray kept = new com.google.gson.JsonArray();
							for (int i = 0; i < max; i++) {
								kept.add(l.get(i));
							}
							if (k[0].equals("ticks")) {
								d.addProperty("ticks_total", l.size());
								cutTicks += l.size() - max;
							} else {
								cutEx += l.size() - max;
							}
							d.add(k[0], kept);
						}
					}
				}
			}
			Reply.cap(r, "findings", AUDIT_FINDINGS, "심각한 순 앞");
		}
		if (cutEx > 0 || cutTicks > 0) {
			Reply.omitted(r, "findings[].details", "예시 위치 " + cutEx + "개, 지울 틱 " + cutTicks + "개를 뺌(찾은 것마다 examples 앞 3개, ticks 앞 "
					+ AUDIT_TICKS + "개, ticks_total = 전체 수)");
		}
		Reply.toEnd(r, "omitted");
		Reply.toEnd(r, "text");
		return r;
	}

	private static int bounded(Args a, String k, int def, int min, int max) {
		int v = a.optInt(k, def);
		if (v < min || v > max) {
			throw Args.bad(k + "는 " + min + "~" + max + ": " + v, "argument", k, "value", v);
		}
		return v;
	}
}
