package mabibridge.mcp;

import static mabibridge.mcp.ToolRegistry.bool;
import static mabibridge.mcp.ToolRegistry.intArray;
import static mabibridge.mcp.ToolRegistry.integer;
import static mabibridge.mcp.ToolRegistry.noArgs;
import static mabibridge.mcp.ToolRegistry.props;
import static mabibridge.mcp.ToolRegistry.string;

import java.math.BigDecimal;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;

import mabibridge.engine.EngineException;
import mabibridge.midi.BeatChord;
import mabibridge.midi.DrumDraft;
import mabibridge.midi.Note;
import mabibridge.midi.ReferenceMidi;
import mabibridge.midi.ReferenceHints;
import mabibridge.midi.ReferenceMidiException;
import mabibridge.midi.VoiceDraft;
import mabibridge.midi.Warnings;

/** 참조 MIDI 도구. */
final class ReferenceTools {

	public static final String REFERENCE_LOAD_FAILED = "REFERENCE_LOAD_FAILED";
	static final int DEFAULT_MAX = 200;
	/** reference_notes with detail: true and no max (the default before the compact replies). */
	static final int DETAIL_MAX = 400;
	static final int MAX_MAX = 20000;
	static final int DEFAULT_MAX_BEATS = 96;
	/** Suspicious measures in the compact MusicXML report. */
	static final int SUSPICIOUS_SHOWN = 20;
	/** partial_tie sentences kept per suspicious measure in the compact reply (all of them in detail / out_json). */
	static final int TIE_SENTENCES_SHOWN = 3;
	/** Warning messages the compact reply shows (chosen by kind and priority, see {@link #byKind}). */
	static final int WARNINGS_SHOWN = 20;

	/** What the compact reference_load / reference_info reply keeps (said in both descriptions). */
	static final String SUMMARY_COMPACT = "짧은 응답(기본): 트랙마다 number·name·note_count·lowest_name·highest_name·first_measure·"
			+ "last_measure·drum·mabi_import_program·melody_score·melody_rank·role_guess·role_reason(채널 프로그램이 다른 트랙과 겹치면 "
			+ "program_ambiguous: true, 드럼과 다른 채널의 음이 섞여 있으면 pitched_note_count = 드럼 아닌 음 수), 템포(같은 틱의 뒤 템포에 "
			+ "밀려 울리지 않는 것은 overridden: true)는 12개를 넘으면 tempo_summary와 앞 12개, 박자·조표·마커 목록은 앞 16개, 경고 메시지는 "
			+ WARNINGS_SHOWN + "개(종류마다 하나씩 먼저 — 깨진 파일, 트랙이 실제로 내는 악기, 나머지 순), 버린 이벤트는 앞 10개(빈 트랙은 null 값을 뺀 한 줄), "
			+ "MusicXML 보고는 suspicious " + SUSPICIOUS_SHOWN + "마디(드문 이유가 있는 마디부터; 마디마다 partial_tie 설명은 " + TIE_SENTENCES_SHOWN + "개까지, 다른 설명은 두 가지만, "
			+ "details_total)와 이유마다 모든 마디 번호 suspicious_where·length_changes 앞 12개·omr_log.clef_not_recognised 앞 20개·warnings 10개, "
			+ "musicxml.tracks는 트랙마다 track·part·staff·type·notes·measures_with_notes(+ 비지 않은 skipped·fixed). 뺀 것은 omitted에 적는다. detail: true면 전체(트랙마다 "
			+ "포트·채널·프로그램 변경 기록, 역할 근거), out_json이면 전체를 파일로.";

	private ReferenceTools() {}

	static void register(ToolRegistry r) {
		r.add("reference_load", MusicXmlTools.DESCRIPTION, MusicXmlTools.schema(), ReferenceTools::load);

		r.add("reference_info",
				"연 참조의 요약(reference_load와 같은 내용, 다시 읽지 않음). 트랙마다 melody_score(0~1, 멜로디일 가능성)와 "
						+ "role_guess(melody·bass·chords·pad·drums·unknown)가 붙는다. derived = "
						+ "reference_regrid·reference_cleanup을 했는지와 원본 요약. 뒤 템포에 밀려 울리지 않는 템포는 overridden, 드럼과 음높이 음이 섞인 트랙은 "
						+ "pitched_note_count, 채널 프로그램이 겹치면 program_ambiguous. 짧은 응답은 긴 목록의 앞부분만 담고 뺀 것을 omitted에 적는다; detail: "
						+ "true면 포트·채널·프로그램 기록과 역할 근거까지.",
				Reply.args(props()).object(),
				(s, a) -> {
					JsonObject o = summary(s.requireReference());
					o.add("derived", ReferenceRegridTools.derived(s));
					if (s.referenceMusicXml() != null) {
						o.add("musicxml", s.referenceMusicXml());
					}
					return Reply.finish(s, a, o, ReferenceTools::compactSummary);
				});

		r.add("reference_notes",
				"참조의 음표를 마디 범위로 본다(tick·len·pos는 4분음표 = 96 기준). max개를 넘으면 앞에서부터 잘라 truncated: true이니 트랙이나 범위를 나누거나 "
						+ "out_json. 짧은 응답은 음마다 track·pitch·name·velocity15·tick·len·pos와 셋잇단으로 보이는 박(grid_hints); detail: "
						+ "true면 채널·원본 틱·페달과 모든 박의 힌트까지. tick·len은 6틱으로 반올림한 값이고, 셋잇단에는 exact_tick·exact_len도 붙는다(in_json이 읽음).",
				Reply.args(props()
						.add("tracks", intArray("볼 참조 트랙 번호들(1부터). 생략하면 전체(드럼 포함, drum 표시)"))
						.add("from_measure", integer("시작 마디(1부터)", 1, null))
						.add("to_measure", integer("끝 마디(포함)", 1, null))
						.add("max", integer("최대 음표 수(기본 " + DEFAULT_MAX + ", detail: true면 " + DETAIL_MAX + ", out_json을 주면 모두)", 1, MAX_MAX))
						.add("triplet_ratio", tripletRatioSchema())
						.add("straight_tol", straightTolSchema()))
						.object("from_measure", "to_measure"),
				ReferenceTools::notes);

		r.add("reference_chords",
				"참조에서 박마다 울리는 음이름(옥타브 무시)과 가장 낮은 음을 본다. 화음 진행을 파악할 때 쓴다. 드럼 채널은 뺀다. max_beats박을 넘으면 앞에서부터 잘라 "
						+ "truncated: true. detail: true면 박마다 음 목록(notes)과 모든 박의 grid_hints까지.",
				Reply.args(props()
						.add("from_measure", integer("시작 마디(1부터)", 1, null))
						.add("to_measure", integer("끝 마디(포함)", 1, null))
						.add("tracks", intArray("볼 참조 트랙 번호들. 생략하면 드럼 제외 전체"))
						.add("max_beats", integer("최대 박 수(기본 " + DEFAULT_MAX_BEATS + ", detail: true나 out_json을 주면 모두)", 1, MAX_MAX))
						.add("triplet_ratio", tripletRatioSchema())
						.add("straight_tol", straightTolSchema()))
						.object("from_measure", "to_measure"),
				ReferenceTools::chords);

		r.add("reference_voice_draft",
				"참조 트랙들의 음을 1~3성부(멜로디·화음1·화음2)로 나눈 초안을 만든다(읽기만). 같은 시작에서 가장 높은 음 → 1성부, 가장 낮은 음 → 마지막 성부, 나머지는 앞 음과 "
						+ "가까운 성부. 자리가 모자라면 새 음이름을 더하는 음을 남기고 나머지는 dropped. 드럼 트랙만 주면 GM 키를 드럼(27) 키로 옮긴다(mode: drum — 심벌·하이햇 "
						+ "→ 1, 스네어(없으면 킥) → 2, 남은 킥·탐 → 3성부; 없는 키는 untranslated, 넘친 타격은 overflow). voices[].notes는 "
						+ "score_put_notes에 pitch_mode: \"sounding\"으로 그대로, out_json 파일은 score_replace_range의 in_json으로 넣는다. 긴 "
						+ "곡은 16~32마디씩 부른다: max_notes를 넘으면 늦은 음부터 잘라 truncated: true. detail: true면 음마다 "
						+ "positions·source_tracks와 dropped 전부.",
				Reply.args(props()
						.add("tracks", intArray("나눌 참조 트랙 번호들(1부터, 1개 이상). 음높이 트랙과 섞인 드럼 채널 음은 뺀다"))
						.add("from_measure", integer("시작 마디(1부터)", 1, null))
						.add("to_measure", integer("끝 마디(포함)", 1, null))
						.add("voices", integer("성부 수 1~3(기본 3)", 1, VoiceDraft.MAX_VOICES))
						.add("home_pitches", intArray("성부마다 처음 기준음(MIDI, 길이 = voices). 기본 [72, 60, 48](2성부 [72, 48], 1성부 [72])"))
						.add("max_notes", integer("내보낼 최대 음 수(기본 " + DEFAULT_MAX_NOTES + ", detail: true면 " + DETAIL_MAX_NOTES + ", out_json이면 모두). 넘으면 늦은 "
								+ "음부터 자르고 truncated: true", 1, MAX_MAX))
						.add("use_pedal", bool("true면 음 길이를 pedal_end(서스테인 페달까지)로 본다(기본 false = note-off)")))
						.object("tracks", "from_measure", "to_measure"),
				ReferenceTools::voiceDraft);
	}

	private static Object load(ServerState s, Args a) {
		String p = a.reqString("path");
		Path path = ProjectTools.path(s, p, "path");
		if (mabibridge.musicxml.MxlFile.isMusicXml(path)) {
			return MusicXmlTools.load(s, a, path);
		}
		MusicXmlTools.refuseMusicXmlArgs(a);
		ReferenceMidi ref;
		byte[] bytes = null;
		try {
			try {
				bytes = java.nio.file.Files.readAllBytes(path);
			} catch (java.io.IOException io) {
				bytes = null; // ReferenceMidi.load(path) below reports the read failure in its own words
			}
			ref = bytes == null ? ReferenceMidi.load(path) : ReferenceMidi.load(path, bytes);
		} catch (ReferenceMidiException e) {
			Map<String, Object> d = new LinkedHashMap<>();
			d.put("path", p);
			if (e.trackNumber().isPresent()) {
				d.put("track", e.trackNumber().getAsInt());
			}
			e.location().ifPresent(l -> {
				d.put("file_offset", l.fileOffset());
				d.put("tick_before", l.tickBefore());
				d.put("location", l.toString());
			});
			d.put("previous_reference_kept", s.reference() != null);
			throw new EngineException(REFERENCE_LOAD_FAILED, e.getMessage(), d, e);
		}
		s.setReferenceOrigin(ref, bytes);
		JsonObject o = summary(ref);
		o.add("derived", ReferenceRegridTools.derived(s));
		return Reply.finish(s, a, o, ReferenceTools::compactSummary);
	}

	static final List<String> TRACK_KEYS = List.of("number", "name", "note_count", "lowest_name", "highest_name",
			"first_measure", "last_measure", "drum", "pitched_note_count", "mabi_import_program", "melody_score", "melody_rank", "role_guess",
			"role_reason");

	/** Compact reference_load / reference_info reply (see {@link #SUMMARY_COMPACT}). */
	static JsonObject compactSummary(JsonObject o) {
		if (o.has("tracks") && o.get("tracks").isJsonArray()) {
			JsonArray out = new JsonArray();
			for (JsonElement e : o.getAsJsonArray("tracks")) {
				JsonObject t = e.getAsJsonObject();
				JsonObject c = Reply.pick(t, TRACK_KEYS);
				for (String k : new ArrayList<>(c.keySet())) {
					if (c.get(k).isJsonNull()) {
						c.remove(k); // an empty track has no range, measures or rank
					}
				}
				if (Reply.num(t, "note_count") == 0) {
					c.remove("melody_score");
					c.remove("role_reason");
				}
				if (programAmbiguous(t)) {
					c.addProperty("program_ambiguous", true);
				}
				out.add(c);
			}
			o.add("tracks", out);
			Reply.omitted(o, "tracks[]", "트랙마다 ports·channels·note_channels·sent_program_changes·channel_programs·"
					+ "channel_programs_ignoring_ports·overrides_tracks(포트·채널 프로그램 기록), components·role_evidence(역할 근거), "
					+ "lowest·highest(MIDI 번호), sounding_ratio, end_tick, mabi_import_drum, name_from_meta를 뺌");
		}
		if (o.has("tempos") && o.get("tempos").isJsonArray() && o.getAsJsonArray("tempos").size() > 12) {
			JsonArray tp = o.getAsJsonArray("tempos");
			double min = Double.MAX_VALUE;
			double max = -Double.MAX_VALUE;
			Double first = null;
			for (JsonElement e : tp) {
				if (e.getAsJsonObject().has("overridden")) {
					continue; // never heard
				}
				double b = e.getAsJsonObject().get("bpm").getAsDouble();
				first = first == null ? b : first;
				min = Math.min(min, b);
				max = Math.max(max, b);
			}
			JsonObject ts = new JsonObject();
			ts.addProperty("count", tp.size());
			ts.addProperty("first_bpm", first);
			ts.addProperty("last_bpm", tp.get(tp.size() - 1).getAsJsonObject().get("bpm").getAsDouble());
			ts.addProperty("min_bpm", min);
			ts.addProperty("max_bpm", max);
			o.add("tempo_summary", ts);
			Reply.cap(o, "tempos", 12, "앞");
		}
		for (String k : new String[] { "time_signatures", "key_signatures", "markers" }) {
			Reply.cap(o, k, 16, "앞");
		}
		if (o.has("warnings") && o.get("warnings").isJsonObject()) {
			JsonObject w = o.getAsJsonObject("warnings");
			capNestedByKind(o, w, "warnings", "messages", WARNINGS_SHOWN);
			capNested(o, w, "warnings", "dropped_events", 10);
		}
		if (o.has("musicxml") && o.get("musicxml").isJsonObject()) {
			JsonObject mx = o.getAsJsonObject("musicxml");
			// suspicious: every shown measure keeps its tracks and reasons; its sentences are shortened to every partial_tie
			// sentence (each carries the tie entry to paste) and the first sentence of two other reasons
			int cutDetails = 0;
			if (mx.has("suspicious") && mx.get("suspicious").isJsonArray()) {
				for (JsonElement e : mx.getAsJsonArray("suspicious")) {
					JsonObject m = e.getAsJsonObject();
					if (m.has("details") && m.get("details").isJsonArray()) {
						JsonArray d = m.getAsJsonArray("details");
						JsonArray k = shortDetails(d);
						if (k.size() < d.size()) {
							cutDetails += d.size() - k.size();
							m.addProperty("details_total", d.size());
							m.add("details", k);
						}
					}
				}
				mx.add("suspicious_where", suspiciousWhere(mx.getAsJsonArray("suspicious")));
				int n = mx.getAsJsonArray("suspicious").size();
				if (n > SUSPICIOUS_SHOWN) {
					mx.add("suspicious", rarestFirst(mx.getAsJsonArray("suspicious"), SUSPICIOUS_SHOWN));
					Reply.omitted(o, "musicxml.suspicious", n + "마디 중 " + SUSPICIOUS_SHOWN + "마디만 보임(드문 이유가 있는 마디부터 골라 마디 "
							+ "순서로; 이유마다 모든 마디 번호는 suspicious_where에)");
				}
			}
			if (cutDetails > 0) {
				Reply.omitted(o, "musicxml.suspicious[].details", "마디마다 partial_tie 설명은 " + TIE_SENTENCES_SHOWN + "개까지, 다른 이유는 두 가지의 첫 설명만"
						+ "(details_total = 전체 수, " + cutDetails + "개 뺌)");
			}
			capNestedByKind(o, mx, "musicxml", "warnings", 10);
			if (mx.has("measures") && mx.get("measures").isJsonObject()) {
				capNested(o, mx.getAsJsonObject("measures"), "musicxml.measures", "length_changes", 12);
			}
			if (mx.has("omr_log") && mx.get("omr_log").isJsonObject()) {
				capNested(o, mx.getAsJsonObject("omr_log"), "musicxml.omr_log", "clef_not_recognised", 20);
			}
			if (mx.has("tracks") && mx.get("tracks").isJsonArray()) {
				JsonArray out = new JsonArray();
				for (JsonElement e : mx.getAsJsonArray("tracks")) {
					JsonObject t = e.getAsJsonObject();
					JsonObject c = Reply.pick(t, List.of("track", "part", "staff", "type", "notes", "measures_with_notes"));
					for (String k : new String[] { "skipped", "fixed" }) {
						if (t.has(k) && t.get(k).isJsonObject() && t.getAsJsonObject(k).size() > 0) {
							c.add(k, t.get(k));
						}
					}
					out.add(c);
				}
				mx.add("tracks", out);
				Reply.omitted(o, "musicxml.tracks[]", "part_name·lowest·highest·first_measure·last_measure(위 tracks에 같은 값)와 빈 skipped·fixed를 뺌");
			}
		}
		if (o.has("track_hints") && o.get("track_hints").isJsonObject() && o.getAsJsonObject("track_hints").has("rule")) {
			o.getAsJsonObject("track_hints").remove("rule");
			Reply.omitted(o, "track_hints.rule", "melody_score·role_guess를 정하는 규칙(가중치·이름 열쇠말·설명, 늘 같음)을 뺌");
		}
		Reply.toEnd(o, "omitted");
		budgetGuard(o);
		return o;
	}

	/**
	 * Last guard of the compact summary (a dense OMR score: every measure suspicious, many partial_tie sentences): while
	 * the reply is over {@link Reply#BUDGET}, first each shown suspicious measure keeps one sentence (a partial_tie one
	 * when it has one), then the most common-reason measures are taken out of the shown list (at least 8 stay; every
	 * measure number stays in suspicious_where). Said in omitted.
	 */
	static void budgetGuard(JsonObject o) {
		if (Json.reply(o).length() < Reply.BUDGET || !o.has("musicxml") || !o.get("musicxml").isJsonObject()) {
			return;
		}
		JsonObject mx = o.getAsJsonObject("musicxml");
		if (!mx.has("suspicious") || !mx.get("suspicious").isJsonArray()) {
			return;
		}
		JsonArray sus = mx.getAsJsonArray("suspicious");
		for (JsonElement e : sus) {
			JsonObject m = e.getAsJsonObject();
			if (m.has("details") && m.getAsJsonArray("details").size() > 1) {
				JsonArray d = m.getAsJsonArray("details");
				JsonElement keep = d.get(0);
				for (JsonElement x : d) {
					if (x.getAsString().contains("manifest tie")) {
						keep = x;
						break;
					}
				}
				if (!m.has("details_total")) {
					m.addProperty("details_total", d.size());
				}
				JsonArray one = new JsonArray();
				one.add(keep);
				m.add("details", one);
			}
		}
		Reply.omitted(o, "musicxml.suspicious[].details", "응답이 " + Reply.BUDGET + "자를 넘지 않게 마디마다 설명 하나만(partial_tie가 있으면 "
				+ "그 tie 항목, details_total = 전체 수)");
		int before = sus.size();
		while (sus.size() > 8 && Json.reply(o).length() >= Reply.BUDGET) {
			sus = rarestFirst(sus, sus.size() - 1);
			mx.add("suspicious", sus);
		}
		if (sus.size() < before) {
			Reply.omitted(o, "musicxml.suspicious", "응답이 " + Reply.BUDGET + "자를 넘지 않게 " + sus.size() + "마디만 보임(드문 이유가 있는 마디부터; "
					+ "이유마다 모든 마디 번호는 suspicious_where에)");
		}
		Reply.toEnd(o, "omitted");
	}

	/**
	 * Short suspicious details: the partial_tie sentences (at most {@value #TIE_SENTENCES_SHOWN}, each carries its tie
	 * entry), then the first sentence of up to two other kinds (a kind = the sentence with its numbers removed), in their
	 * order.
	 */
	static JsonArray shortDetails(JsonArray d) {
		JsonArray k = new JsonArray();
		java.util.Set<String> kinds = new java.util.HashSet<>();
		int others = 0;
		int ties = 0;
		for (JsonElement e : d) {
			String t = e.getAsString();
			if (t.contains("manifest tie")) {
				if (ties++ < TIE_SENTENCES_SHOWN) {
					k.add(e);
				}
			} else if (others < 2 && kinds.add(kind(t))) {
				k.add(e);
				others++;
			}
		}
		return k;
	}

	/** reason → the measures flagged for it, as ranges ("1-20, 23"). */
	static JsonObject suspiciousWhere(JsonArray sus) {
		Map<String, List<Integer>> by = new java.util.TreeMap<>();
		for (JsonElement e : sus) {
			JsonObject m = e.getAsJsonObject();
			for (JsonElement r : m.getAsJsonArray("reasons")) {
				by.computeIfAbsent(r.getAsString(), x -> new ArrayList<>()).add(m.get("measure").getAsInt());
			}
		}
		JsonObject o = new JsonObject();
		by.forEach((r, ms) -> {
			ms.sort(null);
			o.addProperty(r, OmrTools.pageList(ms));
		});
		return o;
	}

	/**
	 * {@code max} measures of {@code sus}: those with the rarest reason first (a reason flagged on 8 measures before one
	 * flagged on all 72), returned in measure order.
	 */
	static JsonArray rarestFirst(JsonArray sus, int max) {
		Map<String, Integer> count = new HashMap<>();
		for (JsonElement e : sus) {
			for (JsonElement r : e.getAsJsonObject().getAsJsonArray("reasons")) {
				count.merge(r.getAsString(), 1, Integer::sum);
			}
		}
		List<JsonObject> l = new ArrayList<>();
		sus.forEach(e -> l.add(e.getAsJsonObject()));
		java.util.function.ToIntFunction<JsonObject> rarity = m -> {
			int best = Integer.MAX_VALUE;
			for (JsonElement r : m.getAsJsonArray("reasons")) {
				best = Math.min(best, count.get(r.getAsString()));
			}
			return best;
		};
		List<JsonObject> pick = new ArrayList<>(l);
		pick.sort(java.util.Comparator.comparingInt(rarity).thenComparingInt(m -> m.get("measure").getAsInt()));
		pick = new ArrayList<>(pick.subList(0, Math.min(max, pick.size())));
		pick.sort(java.util.Comparator.comparingInt(m -> m.get("measure").getAsInt()));
		JsonArray out = new JsonArray();
		pick.forEach(out::add);
		return out;
	}

	/** The kind of a message: its text with numbers, hex values and bracketed lists removed. */
	static String kind(String m) {
		return m.replaceAll("0x[0-9A-Fa-f]+", "#").replaceAll("\\([^()]*\\)", "()").replaceAll("\\[[^\\[\\]]*\\]", "[]")
				.replaceAll("\\d+", "#");
	}

	/** Messages that need an agent's action first: a damaged file, then the program a track really plays. */
	static int priority(String m) {
		if (m.contains("깨진") || m.contains("구조 문제") || m.contains("NOTHING") || m.contains("넣지 않음")) {
			return 0;
		}
		if (m.contains("가져오기 규칙") || m.contains("program")) {
			return 1;
		}
		return 2;
	}

	/**
	 * Indexes of the {@code max} messages shown: one message of every kind first (kinds in priority order), then the
	 * others by priority and position; returned in their original order.
	 */
	static List<Integer> byKind(List<String> msgs, int max) {
		List<Integer> idx = new ArrayList<>();
		for (int i = 0; i < msgs.size(); i++) {
			idx.add(i);
		}
		idx.sort(java.util.Comparator.comparingInt((Integer i) -> priority(msgs.get(i))).thenComparingInt(i -> i));
		java.util.LinkedHashSet<Integer> pick = new java.util.LinkedHashSet<>();
		java.util.Set<String> seen = new java.util.HashSet<>();
		for (int i : idx) {
			if (pick.size() < max && seen.add(kind(msgs.get(i)))) {
				pick.add(i);
			}
		}
		for (int i : idx) {
			if (pick.size() < max) {
				pick.add(i);
			}
		}
		List<Integer> out = new ArrayList<>(pick);
		out.sort(null);
		return out;
	}

	/** {@link #capNested} for a list of messages, chosen by {@link #byKind} instead of by position. */
	static void capNestedByKind(JsonObject root, JsonObject holder, String label, String key, int max) {
		if (!holder.has(key) || !holder.get(key).isJsonArray() || holder.getAsJsonArray(key).size() <= max) {
			return;
		}
		JsonArray a = holder.getAsJsonArray(key);
		List<String> msgs = new ArrayList<>();
		for (JsonElement e : a) {
			msgs.add(e.isJsonPrimitive() ? e.getAsString() : e.toString());
		}
		JsonArray kept = new JsonArray();
		for (int i : byKind(msgs, max)) {
			kept.add(a.get(i));
		}
		java.util.Set<String> kinds = new java.util.HashSet<>();
		msgs.forEach(x -> kinds.add(kind(x)));
		holder.add(key, kept);
		Reply.omitted(root, label + "." + key, a.size() + "개 중 " + max + "개만 보임(" + (a.size() - max) + "개 뺌): 종류(" + kinds.size()
				+ "가지)마다 하나씩 먼저 — 깨진 파일, 트랙이 실제로 내는 악기, 나머지 순 — 그다음 같은 순서로, 원래 순서대로 보임");
	}

	/** Caps {@code holder[key]} and records it in {@code root.omitted} as "label.key". */
	static void capNested(JsonObject root, JsonObject holder, String label, String key, int max) {
		JsonObject tmp = new JsonObject();
		if (!holder.has(key) || !holder.get(key).isJsonArray()) {
			return;
		}
		tmp.add(key, holder.get(key));
		if (Reply.cap(tmp, key, max, "앞") > 0) {
			holder.add(key, tmp.get(key));
			Reply.omitted(root, label + "." + key, tmp.getAsJsonObject("omitted").get(key).getAsString()
					.replace(" — " + Reply.HOW, ""));
		}
	}

	/** True when the track's channel program is shared with or overridden by another track. */
	static boolean programAmbiguous(JsonObject t) {
		if (t.has("overrides_tracks") && t.get("overrides_tracks").isJsonArray() && t.getAsJsonArray("overrides_tracks").size() > 0) {
			return true;
		}
		if (t.has("channel_programs") && t.get("channel_programs").isJsonArray()) {
			for (JsonElement e : t.getAsJsonArray("channel_programs")) {
				JsonObject c = e.getAsJsonObject();
				if (c.has("ambiguous") && c.get("ambiguous").getAsBoolean()) {
					return true;
				}
			}
		}
		return false;
	}

	/** Compact grid hints: only the beats read as triplets (the others are straight or empty). */
	static void compactGrid(JsonObject o) {
		if (!o.has("grid_hints") || !o.get("grid_hints").isJsonArray()) {
			return;
		}
		JsonArray all = o.getAsJsonArray("grid_hints");
		JsonArray tri = new JsonArray();
		for (JsonElement e : all) {
			JsonObject g = e.getAsJsonObject();
			if (g.has("grid") && "triplet".equals(g.get("grid").getAsString())) {
				tri.add(Reply.pick(g, List.of("pos", "onsets", "straight_err", "triplet_err")));
			}
		}
		o.remove("grid_hints");
		o.add("grid_triplet_beats", tri);
		Reply.cap(o, "grid_triplet_beats", 48, "앞");
		Reply.omitted(o, "grid_hints", "박 " + all.size() + "개의 격자 힌트 중 triplet 박 " + tri.size() + "개만 grid_triplet_beats로 "
				+ "(나머지는 straight 또는 none, 개수는 grid_summary)");
	}

	/** reference_load·reference_info 응답. */
	static JsonObject summary(ReferenceMidi m) {
		JsonObject o = new JsonObject();
		o.addProperty("file", String.valueOf(m.file()));
		o.addProperty("format", m.format());
		o.addProperty("track_count", m.trackCount());
		if (m.splitChannels() != null) {
			o.add("split_by_channel", Json.tree(m.splitChannels()));
		}
		o.addProperty("resolution", m.resolution());
		o.addProperty("tick_length", m.tickLength());
		o.addProperty("seconds", m.seconds());
		o.addProperty("initial_bpm", m.initialBpm());
		o.addProperty("measure_count", m.measureCount());
		JsonArray tempos = Json.tree(m.tempos()).getAsJsonArray();
		for (int i = 0; i < tempos.size(); i++) {
			if (!m.tempoPlays(i)) {
				tempos.get(i).getAsJsonObject().addProperty("overridden", true); // a later tempo on the same tick plays
			}
		}
		o.add("tempos", tempos);
		o.add("time_signatures", Json.tree(m.timeSignatures()));
		o.add("key_signatures", Json.tree(m.keySignatures()));
		o.add("markers", Json.tree(m.markers()));
		JsonArray tracks = Json.tree(m.tracks()).getAsJsonArray();
		addTrackHints(m, tracks, o);
		o.add("tracks", tracks);
		Warnings w = m.warnings();
		JsonObject wj = new JsonObject();
		wj.add("messages", Json.tree(w.messages()));
		wj.add("dropped_events", Json.tree(w.droppedEvents()));
		wj.addProperty("unfinished_notes", w.unfinishedNotes());
		wj.addProperty("retriggers", w.retriggers());
		wj.addProperty("orphan_note_offs", w.orphanNoteOffs());
		wj.addProperty("note_offs_after_note_on", w.noteOffsAfterNoteOn());
		wj.addProperty("zero_length_notes", w.zeroLengthNotes());
		wj.addProperty("invalid_data_bytes", w.invalidDataBytes());
		wj.addProperty("abnormal_length", w.abnormalLength());
		wj.addProperty("byte_scan_problem", w.byteScanProblem());
		o.add("warnings", wj);
		return o;
	}

	private static Set<Integer> trackSet(ReferenceMidi m, List<Integer> tracks) {
		if (tracks == null || tracks.isEmpty()) {
			return null;
		}
		Set<Integer> set = new LinkedHashSet<>();
		for (int t : tracks) {
			if (t < 1 || t > m.trackCount()) {
				throw Args.bad("참조 트랙 " + t + "번이 없음(1~" + m.trackCount() + ")", "track", t, "track_count",
						m.trackCount());
			}
			set.add(t);
		}
		return set;
	}

	static void checkRange(int from, int to) {
		if (from < 1 || to < from) {
			throw Args.bad("마디 범위가 틀림: " + from + "~" + to + " (1 이상, from ≤ to)", "from_measure", from, "to_measure", to);
		}
	}

	private static Object notes(ServerState s, Args a) {
		ReferenceMidi m = s.requireReference();
		Range rg = range(m, a);
		int from = rg.from();
		int to = rg.to();
		boolean detail = a.optBool("detail", false);
		int max = strictInt(a, "max", detail ? DETAIL_MAX : DEFAULT_MAX);
		if (max < 1 || max > MAX_MAX) {
			throw Args.bad("max는 1~" + MAX_MAX, "max", max);
		}
		if (!a.has("max") && a.has("out_json")) {
			max = Integer.MAX_VALUE; // the file takes every note
		}
		double ratio = tripletRatio(a);
		double tol = straightTol(a);
		Set<Integer> tracks = trackSet(m, strictIntList(a, "tracks"));
		JsonArray out = new JsonArray();
		List<Note> selected = new ArrayList<>();
		int total = 0;
		int pedalCount = 0;
		Map<Integer, mabibridge.midi.ExactTicks> exact = new LinkedHashMap<>();
		for (Note n : m.notesAll(from, to)) {
			if (tracks != null && !tracks.contains(n.track())) {
				continue;
			}
			total++;
			selected.add(n);
			if (n.pedal()) {
				pedalCount++;
			}
			if (out.size() < max) {
				JsonObject j = noteJson(n);
				addExact(j, n, exact.computeIfAbsent(n.track(),
						t -> new mabibridge.midi.ExactTicks(m.notes(t, 1, Integer.MAX_VALUE), m.measureMap96(), m.resolution())));
				out.add(j);
			}
		}
		JsonObject o = new JsonObject();
		o.add("range", rangeJson(from, to));
		o.add("note", Json.tree(rg.note()));
		o.add("tracks", tracks == null ? Json.tree("all") : Json.tree(tracks));
		o.addProperty("total", total);
		o.addProperty("returned", out.size());
		o.addProperty("truncated", total > out.size());
		o.addProperty("pedal_notes", pedalCount);
		o.addProperty("resolution", m.resolution());
		o.add("notes", out);
		addGrid(o, m, selected, from, to, ratio, tol);
		final int total0 = total;
		// with out_json and no max the file takes every note; the reply still carries the default count
		final int replyMax = a.has("max") ? Integer.MAX_VALUE : DEFAULT_MAX;
		return Reply.finish(s, a, o, c -> {
			c.remove("resolution");
			JsonArray cn = new JsonArray();
			for (JsonElement e : c.getAsJsonArray("notes")) {
				if (cn.size() >= replyMax) {
					break;
				}
				JsonObject n = e.getAsJsonObject();
				JsonObject k = Reply.pick(n, List.of("track", "pitch", "name", "velocity15", "tick", "len", "pos"));
				if (n.get("drum").getAsBoolean()) {
					k.addProperty("drum", true);
				}
				if (n.get("pedal").getAsBoolean()) {
					k.add("pedal_end", n.get("pedal_end"));
				}
				cn.add(k);
			}
			c.add("notes", cn);
			Reply.omitted(c, "notes[]", "음마다 channel·velocity(0~127)·measure·src_tick·src_len·pedal을 뺌(drum·pedal_end는 해당할 때만)");
			if (total0 > cn.size()) {
				c.addProperty("returned", cn.size());
				c.addProperty("truncated", true);
				Reply.omittedHow(c, "notes", total0 + "음 중 앞 " + cn.size() + "음만", "max를 올리거나 tracks·마디 범위를 좁히거나 "
						+ "out_json(max를 주지 않으면 모든 음을 파일로)");
			}
			compactGrid(c);
			Reply.toEnd(c, "omitted");
			return c;
		});
	}

	static JsonArray rangeJson(int from, int to) {
		JsonArray r = new JsonArray();
		r.add(from);
		r.add(to);
		return r;
	}

	/**
	 * {@code exact_tick} and {@code exact_len}, only where the rounding to 6 changed the note (triplets). {@code tick},
	 * {@code len} and {@code pos} stay as they are everywhere else in the reference tools and in MabiIcco's import.
	 */
	private static void addExact(JsonObject o, Note n, mabibridge.midi.ExactTicks line) {
		mabibridge.midi.ExactTicks.At at = line.at(n);
		if (at.tick() != n.tick96() || at.len() != n.len96()) {
			o.addProperty("exact_tick", at.tick());
			o.addProperty("exact_len", at.len());
		}
	}

	/** 참조 음표. */
	static JsonObject noteJson(Note n) {
		JsonObject o = new JsonObject();
		o.addProperty("track", n.track());
		o.addProperty("channel", n.channel());
		o.addProperty("pitch", n.pitch());
		o.addProperty("name", n.pitchName());
		o.addProperty("velocity", n.velocity());
		o.addProperty("velocity15", n.velocity15());
		o.addProperty("tick", n.tick96());
		o.addProperty("len", n.len96());
		o.addProperty("pos", n.pos());
		o.addProperty("measure", n.measure());
		o.addProperty("src_tick", n.srcTick());
		o.addProperty("src_len", n.srcLength());
		o.addProperty("drum", n.isDrum());
		o.addProperty("pedal_end", n.pedalEnd96());
		o.addProperty("pedal", n.pedal());
		return o;
	}

	private static Object chords(ServerState s, Args a) {
		ReferenceMidi m = s.requireReference();
		Range rg = range(m, a);
		int from = rg.from();
		int to = rg.to();
		double ratio = tripletRatio(a);
		double tol = straightTol(a);
		Set<Integer> tracks = trackSet(m, strictIntList(a, "tracks"));
		List<BeatChord> beats = m.chordsByBeat(from, to, tracks == null ? null : new HashSet<>(tracks));
		// detail without max_beats: every beat (as before the compact default)
		int maxBeats = strictInt(a, "max_beats", a.has("out_json") || a.optBool("detail", false) ? Integer.MAX_VALUE : DEFAULT_MAX_BEATS);
		if (maxBeats < 1) {
			throw Args.bad("max_beats는 1 이상", "max_beats", maxBeats);
		}
		int beatTotal = beats.size();
		if (beats.size() > maxBeats) {
			beats = beats.subList(0, maxBeats);
		}
		JsonArray out = new JsonArray();
		for (BeatChord b : beats) {
			JsonObject o = new JsonObject();
			o.addProperty("pos", b.pos());
			o.addProperty("measure", b.measure());
			o.addProperty("beat", b.beat());
			o.addProperty("tick", b.tick96Start());
			o.addProperty("tick_end", b.tick96End());
			o.add("pitch_classes", Json.tree(b.pitchClasses()));
			o.addProperty("bass", b.bass());
			JsonArray ns = new JsonArray();
			for (Note n : b.notes()) {
				JsonObject x = new JsonObject();
				x.addProperty("track", n.track());
				x.addProperty("pitch", n.pitch());
				x.addProperty("name", n.pitchName());
				x.addProperty("tick", n.tick96());
				x.addProperty("len", n.len96());
				x.addProperty("pos", n.pos());
				ns.add(x);
			}
			o.add("notes", ns);
			out.add(o);
		}
		JsonObject o = new JsonObject();
		o.add("range", rangeJson(from, to));
		o.add("note", Json.tree(rg.note()));
		o.add("tracks", tracks == null ? Json.tree("all_non_drum") : Json.tree(tracks));
		o.addProperty("beat_count", out.size());
		o.addProperty("beat_total", beatTotal);
		o.addProperty("truncated", beatTotal > out.size());
		if (beatTotal > out.size()) {
			o.addProperty("truncated_at", out.size() == 0 ? null : out.get(out.size() - 1).getAsJsonObject().get("pos").getAsString());
		}
		o.add("beats", out);
		List<Note> starts = new ArrayList<>();
		for (Note n : m.notesAll(from, to)) {
			if (!n.isDrum() && (tracks == null || tracks.contains(n.track()))) {
				starts.add(n);
			}
		}
		addGrid(o, m, starts, from, to, ratio, tol);
		// with out_json and no max_beats the file takes every beat; the reply still carries the default count
		final int replyMax = a.has("max_beats") ? Integer.MAX_VALUE : DEFAULT_MAX_BEATS;
		return Reply.finish(s, a, o, c -> {
			JsonArray cb = new JsonArray();
			for (JsonElement e : c.getAsJsonArray("beats")) {
				if (cb.size() >= replyMax) {
					break;
				}
				JsonObject b = e.getAsJsonObject();
				JsonObject k = Reply.pick(b, List.of("pos", "pitch_classes", "bass"));
				List<JsonObject> ns = new ArrayList<>();
				b.getAsJsonArray("notes").forEach(x -> ns.add(x.getAsJsonObject()));
				ns.sort((x, y) -> Integer.compare(x.get("pitch").getAsInt(), y.get("pitch").getAsInt()));
				JsonArray names = new JsonArray();
				String prev = null;
				for (JsonObject n : ns) {
					String nm = n.get("name").getAsString();
					if (!nm.equals(prev)) {
						names.add(nm);
					}
					prev = nm;
				}
				k.add("names", names);
				cb.add(k);
			}
			c.add("beats", cb);
			Reply.omitted(c, "beats[]", "박마다 measure·beat·tick·tick_end와 notes[{track, pitch, name, tick, len, pos}]를 뺌 "
					+ "(names = 울리는 음이름, 낮은 음부터, 같은 음은 한 번)");
			if (beatTotal > cb.size()) {
				c.addProperty("beat_count", cb.size());
				c.addProperty("truncated", true);
				Reply.omittedHow(c, "beats", beatTotal + "박 중 앞 " + cb.size() + "박만", "max_beats를 올리거나 마디 범위를 좁히거나 "
						+ "out_json(max_beats를 주지 않으면 모두 파일로)");
			}
			compactGrid(c);
			Reply.toEnd(c, "omitted");
			return c;
		});
	}


	// ------------------------------------------------------------------ 인자(엄격한 정수, 마디 범위)

	/**
	 * 고른 마디 범위. to_measure가 곡 끝을 넘으면 마지막 마디로 줄이고 note에 적는다(아니면 note는 null).
	 */
	record Range(int from, int to, String note) {}

	/** from_measure·to_measure(필수, JSON 정수). from이 곡 끝 뒤면 BAD_ARGUMENT, to가 곡 끝 뒤면 마지막 마디로 줄인다. */
	static Range range(ReferenceMidi m, Args a) {
		int from = strictReqInt(a, "from_measure");
		int to = strictReqInt(a, "to_measure");
		checkRange(from, to);
		int last = m.measureCount();
		if (from > last) {
			throw Args.bad("시작 마디 " + from + "가 곡 끝(" + last + "마디) 뒤", "from_measure", from, "measure_count", last);
		}
		if (to > last) {
			return new Range(from, last, "to_measure를 " + last + "로 줄임(곡 끝, 준 값 " + to + ")");
		}
		return new Range(from, to, null);
	}

	/** JSON 수 중 정수만(2.0 같은 정수 모양 소수는 받음, 문자열 "3"·2.5는 BAD_ARGUMENT). */
	static int strictIntValue(JsonElement e, String k) {
		if (e != null && e.isJsonPrimitive() && e.getAsJsonPrimitive().isNumber()) {
			try {
				long v = new BigDecimal(e.getAsString()).longValueExact();
				if (v >= Integer.MIN_VALUE && v <= Integer.MAX_VALUE) {
					return (int) v;
				}
			} catch (ArithmeticException | NumberFormatException ex) {
				// 아래에서 거부
			}
		}
		throw Args.bad(k + "는 정수(JSON 수, 문자열 불가)여야 함: " + e, "argument", k, "value", String.valueOf(e));
	}

	static int strictReqInt(Args a, String k) {
		JsonElement e = a.raw(k);
		if (e == null) {
			throw Args.bad("인자 " + k + "가 필요함(정수)", "argument", k);
		}
		return strictIntValue(e, k);
	}

	static int strictInt(Args a, String k, int def) {
		JsonElement e = a.raw(k);
		return e == null ? def : strictIntValue(e, k);
	}

	/** JSON 정수 배열(없으면 null). */
	static List<Integer> strictIntList(Args a, String k) {
		JsonElement e = a.raw(k);
		if (e == null) {
			return null;
		}
		if (!e.isJsonArray()) {
			throw Args.bad(k + "는 정수 배열이어야 함", "argument", k, "value", e.toString());
		}
		List<Integer> l = new ArrayList<>();
		int i = 0;
		for (JsonElement x : e.getAsJsonArray()) {
			l.add(strictIntValue(x, k + "[" + i++ + "]"));
		}
		return l;
	}

	// ------------------------------------------------------------------ 힌트

	static final double TRIPLET_RATIO_MIN = 0.05;
	static final double TRIPLET_RATIO_MAX = 1.0;
	static final double STRAIGHT_TOL_MAX = 24.0;
	static final int DEFAULT_MAX_NOTES = 400;
	/** reference_voice_draft with detail: true and no max_notes (the default before the compact replies). */
	static final int DETAIL_MAX_NOTES = 2000;

	private static JsonObject tripletRatioSchema() {
		JsonObject o = ToolRegistry.typed("number", "셋잇단 판정: triplet_err < 이 값 × straight_err(기본 "
				+ ReferenceHints.DEFAULT_TRIPLET_RATIO + ", " + TRIPLET_RATIO_MIN + "~" + TRIPLET_RATIO_MAX + ")");
		o.addProperty("minimum", TRIPLET_RATIO_MIN);
		o.addProperty("maximum", TRIPLET_RATIO_MAX);
		return o;
	}

	private static JsonObject straightTolSchema() {
		JsonObject o = ToolRegistry.typed("number", "셋잇단 판정: straight_err가 이 틱보다 커야 함(기본 "
				+ ReferenceHints.DEFAULT_STRAIGHT_TOL + " = 24틱의 15%, 0~" + STRAIGHT_TOL_MAX + ")");
		o.addProperty("minimum", 0);
		o.addProperty("maximum", STRAIGHT_TOL_MAX);
		return o;
	}

	private static Double optNumber(Args a, String k) {
		JsonElement e = a.raw(k);
		if (e == null || e.isJsonNull()) {
			return null;
		}
		if (e.isJsonPrimitive() && e.getAsJsonPrimitive().isNumber()) {
			return new BigDecimal(e.getAsString()).doubleValue();
		}
		throw Args.bad(k + "는 숫자여야 함: " + e, "argument", k, "value", e.toString());
	}

	static double tripletRatio(Args a) {
		Double v = optNumber(a, "triplet_ratio");
		if (v == null) {
			return ReferenceHints.DEFAULT_TRIPLET_RATIO;
		}
		if (!(v >= TRIPLET_RATIO_MIN && v <= TRIPLET_RATIO_MAX)) {
			throw Args.bad("triplet_ratio는 " + TRIPLET_RATIO_MIN + "~" + TRIPLET_RATIO_MAX, "triplet_ratio", v);
		}
		return v;
	}

	static double straightTol(Args a) {
		Double v = optNumber(a, "straight_tol");
		if (v == null) {
			return ReferenceHints.DEFAULT_STRAIGHT_TOL;
		}
		if (!(v >= 0 && v <= STRAIGHT_TOL_MAX)) {
			throw Args.bad("straight_tol은 0~" + STRAIGHT_TOL_MAX + "틱", "straight_tol", v);
		}
		return v;
	}

	private static void addGrid(JsonObject o, ReferenceMidi m, List<Note> notes, int from, int to, double ratio,
			double tol) {
		List<ReferenceHints.GridHint> g = ReferenceHints.gridHints(m, notes, from, to, ratio, tol);
		JsonObject rule = new JsonObject();
		rule.addProperty("triplet_ratio", ratio);
		rule.addProperty("straight_tol", tol);
		rule.addProperty("straight_grid", "1/4박(4분음표 박이면 24틱)");
		rule.addProperty("triplet_grid", "1/3박(32틱)");
		rule.addProperty("text", "박 안 시작들(같은 시각은 하나로, 6틱 반올림 전 값)의 격자까지 평균 거리. "
				+ "triplet_err < triplet_ratio × straight_err 이고 straight_err > straight_tol이면 triplet");
		o.add("grid_rule", rule);
		o.add("grid_summary", Json.tree(ReferenceHints.gridSummary(g)));
		o.add("grid_hints", Json.tree(g));
	}

	/** reference_load·reference_info의 트랙마다 힌트를 더한다. */
	private static void addTrackHints(ReferenceMidi m, JsonArray tracks, JsonObject o) {
		List<ReferenceHints.TrackHint> hints = m.trackHints();
		Map<String, List<Integer>> roles = new LinkedHashMap<>();
		for (String r : new String[] { "melody", "bass", "chords", "pad", "drums", "unknown" }) {
			roles.put(r, new ArrayList<>());
		}
		List<ReferenceHints.TrackHint> ranked = new ArrayList<>();
		for (int i = 0; i < hints.size() && i < tracks.size(); i++) {
			ReferenceHints.TrackHint h = hints.get(i);
			JsonObject t = tracks.get(i).getAsJsonObject();
			t.addProperty("melody_score", h.melodyScore());
			t.add("components", Json.tree(h.components()));
			t.add("melody_rank", Json.tree(h.melodyRank()));
			t.addProperty("role_guess", h.roleGuess());
			t.addProperty("role_reason", h.roleReason());
			t.add("role_evidence", Json.tree(h.evidence()));
			if (m.track(h.track()).drum() && m.pitchedNoteCount(h.track()) > 0) {
				t.addProperty("pitched_note_count", m.pitchedNoteCount(h.track()));
			}
			roles.get(h.roleGuess()).add(h.track());
			if (h.melodyRank() != null) {
				ranked.add(h);
			}
		}
		ranked.sort((x, y) -> Integer.compare(x.melodyRank(), y.melodyRank()));
		JsonArray rank = new JsonArray();
		for (ReferenceHints.TrackHint h : ranked) {
			rank.add(h.track());
		}
		JsonObject rule = new JsonObject();
		JsonObject w = new JsonObject();
		w.addProperty("height", ReferenceHints.W_HEIGHT);
		w.addProperty("monophony", ReferenceHints.W_MONOPHONY);
		w.addProperty("coverage", ReferenceHints.W_COVERAGE);
		w.addProperty("name_keyword", ReferenceHints.W_NAME);
		rule.add("weights", w);
		rule.add("name_keywords", Json.tree(ReferenceHints.NAME_KEYWORDS));
		rule.add("name_tokens", Json.tree(ReferenceHints.NAME_TOKENS));
		rule.addProperty("text", "맨 윗선 = 같은 시각에 시작한 음 묶음마다 가장 높은 음. melody_score = 0.35×높이(맨 윗선 평균 음 48→0, 84→1) "
				+ "+ 0.30×단선율(맨 윗선 음이 서로 겹치지 않는 비율) + 0.20×곡 덮음(음이 있는 마디 비율) + 0.15×이름 열쇠말. "
				+ "드럼·빈 트랙은 0. 역할 순서: 드럼 채널 → drums / 음이 없거나 음이 있는 마디가 곡의 5%(최소 2마디) 미만 → unknown / "
				+ "평균 음 < 48·단선율 > 0.8 → bass / 남은 트랙 중 묶음 평균 < 2.5이고 점수 1위·0.5 이상 → melody / "
				+ "시작점의 절반 넘게 2음 이상·평균 길이 ≥ 1박 → pad / 시작점의 절반 넘게 2음 이상 → chords / 그 밖 unknown");
		JsonObject hint = new JsonObject();
		hint.add("melody_ranking", rank);
		hint.add("roles", Json.tree(roles));
		hint.add("rule", rule);
		o.add("track_hints", hint);
	}

	private static JsonObject voiceHead(VoiceDraft.Voice v) {
		JsonObject o = new JsonObject();
		o.addProperty("index", v.index());
		o.addProperty("part_suggestion", v.partSuggestion());
		o.addProperty("count", v.notes().size());
		return o;
	}

	private static void addVoiceNotes(JsonObject o, VoiceDraft.Voice v) {
		JsonArray ns = new JsonArray();
		JsonArray pos = new JsonArray();
		JsonArray src = new JsonArray();
		for (VoiceDraft.DraftNote d : v.notes()) {
			JsonObject n = new JsonObject();
			n.addProperty("tick", d.tick());
			n.addProperty("len", d.len());
			n.addProperty("pitch", d.pitch());
			n.addProperty("vel", d.vel());
			ns.add(n);
			pos.add(d.pos());
			src.add(d.track());
		}
		o.add("notes", ns);
		o.add("positions", pos);
		o.add("source_tracks", src);
	}

	/** Entries of untranslated, overflow and merged the compact reply shows, each. */
	private static final int DRUM_COUNTS = 5;

	/** reference_voice_draft of drum tracks: {@link DrumDraft}. */
	private static Object drumDraft(ServerState s, Args a, ReferenceMidi m, Range rg, Set<Integer> tracks, int voices, int maxNotes) {
		List<Note> sel = m.notesAll(rg.from(), rg.to()).stream().filter(n -> tracks.contains(n.track())).toList();
		DrumDraft.Result r = DrumDraft.draft(sel, rg.to(), m.measureMap96(), m.resolution(), DrumKeyTable.fromGm(), voices, maxNotes);
		JsonObject o = new JsonObject();
		o.addProperty("mode", "drum");
		o.add("range", rangeJson(rg.from(), rg.to()));
		o.add("note", Json.tree(rg.note()));
		o.add("tracks", Json.tree(tracks));
		o.addProperty("input_notes", r.inputNotes());
		o.addProperty("total", r.total());
		// every hit is in one of these, whatever the lists below show
		JsonObject hits = new JsonObject();
		hits.addProperty("written", r.total());
		hits.addProperty("untranslated", sum(r.untranslated()));
		hits.addProperty("overflow", sum(r.overflow()));
		hits.addProperty("merged", sum(r.merged()));
		hits.addProperty("skipped_zero_length", r.skippedZeroLength());
		o.add("hits", hits);
		JsonArray vs = new JsonArray();
		for (VoiceDraft.Voice v : r.voices()) {
			JsonObject vj = voiceHead(v);
			Map<Integer, Integer> keys = new java.util.TreeMap<>();
			v.notes().forEach(n -> keys.merge(n.pitch(), 1, Integer::sum));
			JsonObject k = new JsonObject();
			keys.forEach((key, n) -> k.addProperty(key + " " + DrumKeyTable.id(key), n));
			vj.add("keys", k);
			addVoiceNotes(vj, v);
			vs.add(vj);
		}
		o.add("voices", vs);
		o.add("untranslated", drumCounts(r.untranslated(), "gm"));
		o.add("overflow", drumCounts(r.overflow(), "key"));
		o.add("merged", drumCounts(r.merged(), "key"));
		o.addProperty("skipped_zero_length", r.skippedZeroLength());
		o.addProperty("truncated", r.truncatedFromTick() != null);
		o.add("truncated_from_tick", Json.tree(r.truncatedFromTick()));
		o.addProperty("note_format", "voices[].notes = {tick, len, pitch, vel}: pitch는 드럼 세트(27) 키, vel = round(velocity/127×15). "
				+ "input_notes = hits의 합");
		return Reply.finish(s, a, o, c -> {
			boolean file = a.has("out_json");
			for (JsonElement e : c.getAsJsonArray("voices")) {
				JsonObject v = e.getAsJsonObject();
				v.remove("positions");
				v.remove("source_tracks");
				if (file) {
					v.remove("notes");
				}
			}
			if (file) {
				c.remove("note_format");
			}
			Reply.omitted(c, file ? "voices[].notes·positions·source_tracks" : "voices[].positions·source_tracks", "음마다의 값");
			for (String k : new String[] { "untranslated", "overflow", "merged" }) {
				// "59 closed_hat": "12 (3:3:0~40:1:0)", the most frequent first; the file has them as objects, by key
				c.add(k, Reply.sorted(c.getAsJsonArray(k), java.util.Comparator.comparingInt(x -> -x.get("count").getAsInt())));
				Reply.cap(c, k, DRUM_COUNTS, "많은 순서로");
				JsonObject by = new JsonObject();
				for (JsonElement e : c.getAsJsonArray(k)) {
					JsonObject n = e.getAsJsonObject();
					String first = n.get("first").getAsString();
					String last = n.get("last").getAsString();
					by.addProperty(n.has("gm") ? n.get("gm").getAsString() : n.get("key").getAsString() + " " + n.get("id").getAsString(),
							n.get("count") + " (" + first + (last.equals(first) ? "" : "~" + last) + ")");
				}
				c.add(k, by);
			}
			for (String k : new String[] { "note", "truncated_from_tick" }) {
				if (c.get(k).isJsonNull()) {
					c.remove(k);
				}
			}
			if (r.truncatedFromTick() != null) {
				Reply.omittedHow(c, "voices[].notes", "음이 max_notes를 넘어 틱 " + r.truncatedFromTick() + "부터 잘림",
						"max_notes를 올리거나 마디 범위를 나누거나 out_json");
			}
			Reply.toEnd(c, "omitted");
			return c;
		});
	}

	private static int sum(List<DrumDraft.Count> counts) {
		return counts.stream().mapToInt(DrumDraft.Count::count).sum();
	}

	private static JsonArray drumCounts(List<DrumDraft.Count> counts, String key) {
		JsonArray l = new JsonArray();
		for (DrumDraft.Count n : counts) {
			JsonObject o = new JsonObject();
			o.addProperty(key, n.key());
			if (key.equals("key")) {
				o.addProperty("id", DrumKeyTable.id(n.key()));
			}
			o.addProperty("count", n.count());
			o.addProperty("first", n.first());
			o.addProperty("last", n.last());
			l.add(o);
		}
		return l;
	}

	private static Object voiceDraft(ServerState s, Args a) {
		ReferenceMidi m = s.requireReference();
		List<Integer> tl = strictIntList(a, "tracks");
		if (tl == null || tl.isEmpty()) {
			throw Args.bad("tracks가 필요함(참조 트랙 번호 1개 이상)", "argument", "tracks");
		}
		Set<Integer> tracks = trackSet(m, tl);
		Range rg = range(m, a);
		int from = rg.from();
		int to = rg.to();
		int voices = strictInt(a, "voices", VoiceDraft.MAX_VOICES);
		if (voices < 1 || voices > VoiceDraft.MAX_VOICES) {
			throw Args.bad("voices는 1~" + VoiceDraft.MAX_VOICES, "voices", voices);
		}
		boolean drums = tracks.stream().allMatch(t -> m.track(t).drum() && m.pitchedNoteCount(t) == 0);
		if (drums && (a.has("home_pitches") || a.optBool("use_pedal", false))) {
			throw Args.bad("드럼 트랙에는 home_pitches·use_pedal을 쓰지 않음", "argument", a.has("home_pitches") ? "home_pitches" : "use_pedal");
		}
		List<Integer> homes = strictIntList(a, "home_pitches");
		if (homes == null) {
			homes = VoiceDraft.defaultHomes(voices);
		} else {
			if (homes.size() != voices) {
				throw Args.bad("home_pitches 길이(" + homes.size() + ")가 voices(" + voices + ")와 다름", "home_pitches", homes,
						"voices", voices);
			}
			for (int h : homes) {
				if (h < 0 || h > 127) {
					throw Args.bad("home_pitches는 MIDI 0~127", "home_pitches", homes);
				}
			}
		}
		int maxNotes = strictInt(a, "max_notes", a.optBool("detail", false) ? DETAIL_MAX_NOTES : DEFAULT_MAX_NOTES);
		if (maxNotes < 1 || maxNotes > MAX_MAX) {
			throw Args.bad("max_notes는 1~" + MAX_MAX, "max_notes", maxNotes);
		}
		if (!a.has("max_notes") && a.has("out_json")) {
			maxNotes = Integer.MAX_VALUE; // the file takes every note
		}
		if (drums) {
			return drumDraft(s, a, m, rg, tracks, voices, maxNotes);
		}
		boolean usePedal = a.optBool("use_pedal", false);
		List<Note> sel = new ArrayList<>();
		for (Note n : m.notesAll(from, to)) {
			if (tracks.contains(n.track())) {
				sel.add(n);
			}
		}
		VoiceDraft.Result r = VoiceDraft.draft(sel, m.measureMap96(), m.resolution(), voices, homes, maxNotes, usePedal);
		JsonObject o = new JsonObject();
		o.add("range", rangeJson(from, to));
		o.add("note", Json.tree(rg.note()));
		o.add("tracks", Json.tree(tracks));
		o.addProperty("voices_requested", voices);
		o.add("home_pitches", Json.tree(r.homePitches()));
		o.addProperty("pitch_mode_hint", "sounding");
		o.addProperty("length_source", r.lengthSource());
		o.addProperty("summary_text", r.summaryText());
		JsonArray vs = new JsonArray();
		int total = 0;
		for (VoiceDraft.Voice v : r.voices()) {
			JsonObject vj = voiceHead(v);
			Integer lo = null;
			Integer hi = null;
			for (VoiceDraft.DraftNote d : v.notes()) {
				lo = lo == null ? d.pitch() : Math.min(lo, d.pitch());
				hi = hi == null ? d.pitch() : Math.max(hi, d.pitch());
			}
			vj.add("lowest", Json.tree(lo));
			vj.add("highest", Json.tree(hi));
			addVoiceNotes(vj, v);
			total += v.notes().size();
			vs.add(vj);
		}
		o.addProperty("total", total);
		o.add("voices", vs);
		o.addProperty("dropped_count", r.dropped().size());
		o.add("dropped", Json.tree(r.dropped()));
		o.addProperty("trimmed", r.trimmed());
		o.addProperty("truncated", r.truncated());
		o.add("truncated_from_tick", Json.tree(r.truncatedFromTick()));
		o.addProperty("groups", r.groups());
		o.addProperty("input_notes", r.inputNotes());
		o.addProperty("skipped_drum", r.skippedDrum());
		o.addProperty("skipped_zero_length", r.skippedZeroLength());
		o.addProperty("note_format", "voices[].notes = {tick, len, pitch, vel}: 4분음표 = 96틱, pitch는 들리는 MIDI 번호, "
				+ "vel = round(velocity/127×15)(1~15). score_put_notes에 pitch_mode: \"sounding\"으로 넣는다. "
				+ "positions[i]는 notes[i]의 \"마디:박:틱\"(참조 기준), source_tracks[i]는 원래 참조 트랙");
		return Reply.finish(s, a, o, c -> {
			for (JsonElement e : c.getAsJsonArray("voices")) {
				JsonObject v = e.getAsJsonObject();
				v.remove("positions");
				v.remove("source_tracks");
			}
			Reply.omitted(c, "voices[].positions·source_tracks", "음마다 \"마디:박:틱\"과 원래 참조 트랙(notes와 같은 순서)을 뺌 — notes만으로 "
					+ "score_put_notes에 넣을 수 있다");
			if (!a.has("max_notes") && c.get("total").getAsInt() > DEFAULT_MAX_NOTES) {
				// out_json without max_notes: every note went to the file; the reply keeps the voice lines only
				for (JsonElement e : c.getAsJsonArray("voices")) {
					e.getAsJsonObject().remove("notes");
				}
				Reply.omittedHow(c, "voices[].notes", "음이 " + DEFAULT_MAX_NOTES + "개를 넘어 응답에서 뺌(out_json 파일에 모두 있음)",
						"out_json 파일을 읽거나 마디 범위를 나눠 부를 것");
			}
			c.addProperty("note_format", c.get("note_format").getAsString().replaceAll("\\. positions\\[i\\].*$", ""));
			Reply.cap(c, "dropped", 20, "앞");
			if (c.get("truncated").getAsBoolean()) {
				Reply.omittedHow(c, "voices[].notes", "음이 max_notes를 넘어 틱 " + c.get("truncated_from_tick") + "부터 잘림",
						"max_notes를 올리거나 마디 범위를 나누거나 out_json");
			}
			Reply.toEnd(c, "omitted");
			return c;
		});
	}
}
