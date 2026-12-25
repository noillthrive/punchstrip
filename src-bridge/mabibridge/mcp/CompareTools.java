package mabibridge.mcp;

import static mabibridge.mcp.ToolRegistry.bool;
import static mabibridge.mcp.ToolRegistry.intArray;
import static mabibridge.mcp.ToolRegistry.integer;
import static mabibridge.mcp.ToolRegistry.props;
import static mabibridge.mcp.ToolRegistry.stringEnum;

import java.util.ArrayList;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeMap;
import java.util.function.Consumer;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;

import mabibridge.engine.EngineException;
import mabibridge.engine.Project;
import mabibridge.midi.ReferenceMidi;

/**
 * compare 계열 도구. 실제 비교는 {@link CompareHook}이 한다.
 * 연결 지점이 비어 있으면 세 도구 모두 {@code NOT_WIRED}를 돌려준다.
 */
final class CompareTools {

	private CompareTools() {}

	/** Measures detail kept in the compact reply when its one-line JSON is at most this long. */
	static final int MEASURES_INLINE = 12_000;
	/** Problem measures listed in the compact reply. */
	static final int PROBLEM_MEASURES = 20;
	/** Numbers left of a track list that is long even as ranges. */
	static final int LIST_SHOWN = 3;

	static final String COMPARE_COMPACT = "짧은 응답(기본): 마디마다의 상세(measures)는 그 JSON이 약 " + MEASURES_INLINE + "자 안이면 그대로, "
			+ "넘으면 problem_measures(문제 수가 많은 마디 " + PROBLEM_MEASURES + "개: 마디마다 melody 틀림·밀림·빠짐·더함·옥타브 수, "
			+ "문제 트랙 앞 6개(tracks_total), chord_missing(원곡 음이름이 빠진 박)·overlaps·crossings·range 수. crossings와 octave_shifted는 참고라 problems에 넣지 않음)와 measures_summary(검사 마디·문제 마디·깨끗한 마디 수)로 줄인다. "
			+ "melody_tracks는 트랙마다 track·melody_from·ref_notes·score_notes·counts·wrong_octave·octave_shift_main(pitch_mode·"
			+ "measure_offset은 맨 위와 다를 때만), range_checks는 위반이 있거나 검사 못 한 트랙만(track·instrument·low·high·checked·violations·note), chars는 트랙마다 글자 수만. 4개 이상 이어진 트랙 번호 목록(mapping_used·melody_from·union score_tracks·text)은 \"1-24\" 같은 "
			+ "범위 문자열(그래도 긴 목록은 25,000자를 넘을 때 앞 " + LIST_SHOWN + "개와 개수만). 그래도 25,000자를 넘으면 마디 상세를 요약하고, 다른 곳에도 있는 내용과 예시부터 넘지 않을 만큼만 뺀다(problem_measures는 5개까지). 뺀 것은 omitted에. 전체는 detail: true, out_json, "
			+ "또는 마디 범위를 좁혀서(상세가 짧아지면 그대로 나온다).";

	/** Compact compare reply (see {@link #COMPARE_COMPACT}). */
	static JsonObject compactCompare(JsonObject c) {
		return compactCompare(c, false);
	}

	/** {@code summarize}: the measure details are summarized even when they are shorter than {@link #MEASURES_INLINE}. */
	private static JsonObject compactCompare(JsonObject c, boolean summarize) {
		if (c.has("measures") && c.get("measures").isJsonArray()) {
			JsonArray ms = c.getAsJsonArray("measures");
			if (summarize || Json.COMPACT.toJson(ms).length() > MEASURES_INLINE) {
				List<JsonObject> probs = new ArrayList<>();
				for (JsonElement e : ms) {
					JsonObject sum = problemMeasure(e.getAsJsonObject());
					if (sum.get("problems").getAsInt() > 0) {
						probs.add(sum);
					}
				}
				int withProblems = probs.size();
				probs.sort((x, y) -> x.get("problems").getAsInt() != y.get("problems").getAsInt()
						? Integer.compare(y.get("problems").getAsInt(), x.get("problems").getAsInt())
						: Integer.compare(x.get("measure").getAsInt(), y.get("measure").getAsInt()));
				JsonArray shown = new JsonArray();
				for (int i = 0; i < probs.size() && i < PROBLEM_MEASURES; i++) {
					shown.add(probs.get(i));
				}
				JsonObject ms0 = new JsonObject();
				ms0.addProperty("measures", ms.size());
				ms0.addProperty("with_problems", withProblems);
				ms0.addProperty("clean", ms.size() - withProblems);
				ms0.addProperty("shown", shown.size());
				ms0.addProperty("order", "문제 수가 많은 순(같으면 마디 순)");
				c.remove("measures");
				c.add("measures_summary", ms0);
				c.add("problem_measures", shown);
				Reply.omittedHow(c, "measures", "마디 " + ms.size() + "개의 상세(트랙마다 일치·틀림 음 목록, 화음·겹침·교차·음역 항목)를 "
						+ "problem_measures(문제 마디 " + withProblems + "개 중 " + shown.size() + "개 요약)로 줄임",
						"detail: true, out_json, 또는 from_measure·to_measure를 좁히면 상세가 그대로 나온다(약 " + MEASURES_INLINE + "자까지)");
			}
		}
		if (c.has("melody_tracks") && c.get("melody_tracks").isJsonArray()) {
			Reply.keepKeys(c, "melody_tracks", List.of("track", "melody_from", "ref_notes", "score_notes", "counts", "wrong_octave",
					"octave_shift_main", "measure_offset", "pitch_mode"), "트랙마다 match_parts·ignored_zero_length·matched_by_part·"
							+ "silent_notes·octave_shift_counts를 뺌(pitch_mode·measure_offset은 응답 맨 위와 다를 때만)");
			for (JsonElement e : c.getAsJsonArray("melody_tracks")) {
				JsonObject t = e.getAsJsonObject();
				if (t.has("pitch_mode") && t.get("pitch_mode").equals(c.get("pitch_mode"))) {
					t.remove("pitch_mode");
				}
				if (t.has("measure_offset") && t.get("measure_offset").equals(c.get("measure_offset_used"))) {
					t.remove("measure_offset");
				}
			}
		}
		if (c.has("range_checks") && c.get("range_checks").isJsonArray()) {
			JsonArray all = c.getAsJsonArray("range_checks");
			JsonArray keep = new JsonArray();
			for (JsonElement e : all) {
				JsonObject r = e.getAsJsonObject();
				boolean checked = !r.has("checked") || r.get("checked").getAsBoolean();
				if (Reply.num(r, "violations") > 0 || !checked) {
					keep.add(r);
				}
			}
			if (keep.size() < all.size()) {
				c.add("range_checks", keep);
				Reply.omitted(c, "range_checks", "위반 없는 트랙 " + (all.size() - keep.size()) + "개를 뺌(위반이 있거나 검사 못 한 트랙만)");
			}
			Reply.keepKeys(c, "range_checks", List.of("track", "instrument", "low", "high", "checked", "violations", "note"),
					"트랙마다 parts·program·range_source를 뺌");
		}
		if (c.has("chars") && c.get("chars").isJsonArray()) {
			Reply.keepKeys(c, "chars", List.of("track", "chars"), "트랙마다 song_excluded_over·song_included_over·song_not_allowed·"
					+ "default_rule를 뺌(넘은 트랙은 summary.chars_over)");
		}
		if (c.has("measure_offset_by_track") && c.get("measure_offset_by_track").isJsonNull()) {
			c.remove("measure_offset_by_track"); // one offset for every track: measure_offset_used
		}
		if (c.has("mapping_used") && c.get("mapping_used").isJsonObject()) {
			for (Map.Entry<String, JsonElement> e : c.getAsJsonObject("mapping_used").entrySet()) {
				if (e.getValue().isJsonObject()) {
					JsonObject m = e.getValue().getAsJsonObject();
					for (String k : new ArrayList<>(m.keySet())) {
						if (m.get(k).isJsonNull()) {
							m.remove(k);
						}
					}
				}
			}
		}
		// track lists (every reference mapped to every track) as ranges: "1-24" instead of 24 numbers, also in the text
		int lists = 0;
		if (c.has("mapping_used") && c.get("mapping_used").isJsonObject()) {
			for (Map.Entry<String, JsonElement> e : c.getAsJsonObject("mapping_used").entrySet()) {
				if (e.getValue().isJsonObject()) {
					lists += rangeLists(e.getValue().getAsJsonObject(), List.of("melody_from", "chords_from"));
				}
			}
		}
		if (c.has("melody_tracks") && c.get("melody_tracks").isJsonArray()) {
			for (JsonElement e : c.getAsJsonArray("melody_tracks")) {
				lists += rangeLists(e.getAsJsonObject(), List.of("melody_from"));
			}
		}
		if (c.has("summary") && c.getAsJsonObject("summary").has("union")
				&& c.getAsJsonObject("summary").get("union").isJsonObject()
				&& c.getAsJsonObject("summary").getAsJsonObject("union").has("tracks")) {
			for (JsonElement e : c.getAsJsonObject("summary").getAsJsonObject("union").getAsJsonArray("tracks")) {
				lists += rangeLists(e.getAsJsonObject(), List.of("score_tracks"));
			}
		}
		if (c.has("text") && c.get("text").isJsonPrimitive()) {
			String t = c.get("text").getAsString();
			String t2 = rangeText(t);
			if (!t2.equals(t)) {
				c.addProperty("text", t2);
				lists++;
			}
		}
		if (lists > 0) {
			Reply.omittedHow(c, "track_lists", "4개 이상 이어진 트랙 번호 목록(mapping_used·melody_tracks[].melody_from·"
					+ "summary.union.tracks[].score_tracks·text)은 \"1-24\" 같은 범위 문자열로 줄임 — 뺀 번호는 없음", Reply.HOW);
		}
		// measure details kept inline (a narrow range) but the whole reply is over the budget: summarize them too
		if (!summarize && c.has("measures") && Json.reply(c).length() >= FIT) {
			return compactCompare(c, true);
		}
		return fit(c, COMPARE_STEPS);
	}

	/** Length the compact replies aim for: the budget less room for out_json's path and size, which are added later. */
	static final int FIT = Reply.BUDGET - 600;

	/**
	 * Makes a reply shorter until it is under {@link #FIT}: one step after the other, none more than needed. Each step
	 * names in {@code omitted} what it took out. What a reply holds depends on the piece, on the mapping and on the PC
	 * (without the game's sound files every track has a range check that could not be made), so no list may count on another
	 * being short. {@link #LAST_STEPS} take whatever is left, so the budget holds even for a field no step knows.
	 */
	private static JsonObject fit(JsonObject c, List<Consumer<JsonObject>> steps) {
		List<Consumer<JsonObject>> all = new ArrayList<>(steps);
		all.addAll(LAST_STEPS);
		for (int i = 0; ; i++) {
			Reply.toEnd(c, "omitted");
			Reply.toEnd(c, "text");
			if (i == all.size() || Json.reply(c).length() < FIT) {
				return c;
			}
			all.get(i).accept(c);
		}
	}

	private static final String TO_FIT = "응답이 " + Reply.BUDGET + "자를 넘지 않게 ";

	/** Example positions in the melody sentences: "3음 빠짐(1:1:0 C4, …)". */
	private static final java.util.regex.Pattern TEXT_EXAMPLES = java.util.regex.Pattern
			.compile("(음 다름|음 박자 어긋남|음 빠짐|원곡에 없는 음 \\d+개)\\([^()]*\\)");
	/**
	 * The list of reference tracks after the union sentence. A mapping can name thousands: every pattern here that repeats
	 * a group once per track does it possessively (*+), because a greedy group recurses per track and overflows the stack.
	 */
	private static final java.util.regex.Pattern TEXT_UNION = java.util.regex.Pattern
			.compile("(합산\\(중복 제거\\) 일치: [^—]*?) — 참조 \\d+번 \\d+/\\d+\\([^()]*\\)(?:, 참조 \\d+번 \\d+/\\d+\\([^()]*\\))*+");

	/** Least useful first: what another field or the text also says, then examples, then whole lists. */
	private static final List<Consumer<JsonObject>> COMPARE_STEPS = List.of(
			c -> { // the tracks and the reason are in notes_skipped
				if (c.has("range_checks") && c.get("range_checks").isJsonArray()) {
					JsonArray kept = new JsonArray();
					for (JsonObject r : objects(c, "range_checks")) {
						if (!r.has("checked") || r.get("checked").getAsBoolean()) {
							kept.add(r);
						}
					}
					int left = size(c, "range_checks") - kept.size();
					if (left > 0) {
						c.add("range_checks", kept);
						Reply.omitted(c, "range_checks", TO_FIT + "음역을 검사 못 한 트랙 " + left + "개도 뺌(트랙과 이유는 notes_skipped)");
					}
				}
			},
			c -> {
				for (JsonObject w : objects(c, "sounding_warnings")) {
					w.remove("message");
					if (size(w, "positions") > 3) {
						JsonArray p = new JsonArray();
						for (int i = 0; i < 3; i++) {
							p.add(w.getAsJsonArray("positions").get(i));
						}
						w.add("positions", p);
					}
				}
				said(c, "sounding_warnings", "message와 4번째부터의 positions를 뺌");
			},
			c -> {
				if (size(c, "pitch_compare_skipped") > 0) {
					Reply.keepKeys(c, "pitch_compare_skipped", List.of("track", "instrument", "kind"), TO_FIT + "program·reason을 뺌");
				}
			},
			c -> bestOffsets(c, 9),
			c -> shortTrackLists(c),
			c -> fewerProblemMeasures(c, 5),
			c -> {
				if (size(c, "chars") > 0) {
					c.add("chars", new JsonArray());
					said(c, "chars", "트랙마다의 글자 수를 뺌(넘은 트랙은 summary.chars_over)");
				}
			},
			c -> text(c, TEXT_EXAMPLES.matcher(c.get("text").getAsString()).replaceAll("$1"), "멜로디 문장의 위치 예시를 뺌"),
			c -> {
				JsonObject u = c.has("summary") && c.getAsJsonObject("summary").has("union")
						&& c.getAsJsonObject("summary").get("union").isJsonObject() ? c.getAsJsonObject("summary").getAsJsonObject("union") : null;
				if (u != null && size(u, "tracks") > 0) {
					u.add("tracks", new JsonArray());
					said(c, "summary.union.tracks", "참조 트랙마다의 합산 일치를 뺌(전체 합산은 그대로)");
					text(c, TEXT_UNION.matcher(c.get("text").getAsString()).replaceAll("$1"), "참조 트랙마다의 합산 일치를 뺌");
				}
			});

	/** Characters of the text that stay while lists can still be taken out. */
	private static final int TEXT_KEPT = 3_000;

	/** After the steps of the tool, whatever the reply still holds. The numbers and {@code summary} are never touched. */
	private static final List<Consumer<JsonObject>> LAST_STEPS = List.of(
			c -> cutLongestLists(c),
			c -> cutText(c, TEXT_KEPT),
			c -> dropLargest(c),
			c -> cutText(c, 0));

	private static void said(JsonObject c, String field, String what) {
		if (c.has(field.split("[.\\[]")[0])) {
			Reply.omitted(c, field, TO_FIT + what);
		}
	}

	private static void text(JsonObject c, String shorter, String what) {
		String t = c.get("text").getAsString();
		if (shorter.length() < t.length()) {
			String before = c.has("omitted") && c.getAsJsonObject("omitted").has("text")
					? c.getAsJsonObject("omitted").get("text").getAsString().replace(TO_FIT, "").replace(" — " + Reply.HOW, "") : "";
			c.addProperty("text", shorter);
			Reply.omitted(c, "text", TO_FIT + (before.isEmpty() ? what : before.contains(what) ? before : before + "; " + what));
		}
	}

	private static final java.util.regex.Pattern TEXT_LIST = java.util.regex.Pattern
			.compile("(\\d+(?:-\\d+)?(?:·\\d+(?:-\\d+)?){" + (LIST_SHOWN - 1) + "})((?:·\\d+(?:-\\d+)?){6,}+)");

	/**
	 * Track lists that ranges do not shorten (descending, mixed, every second track): the first numbers and how many there
	 * are. The caller has the numbers: they are its own mapping.
	 */
	private static void shortTrackLists(JsonObject c) {
		int used = 0;
		if (c.has("mapping_used") && c.get("mapping_used").isJsonObject()) {
			for (Map.Entry<String, JsonElement> e : c.getAsJsonObject("mapping_used").entrySet()) {
				used += e.getValue().isJsonObject() ? shortLists(e.getValue().getAsJsonObject(), List.of("melody_from", "chords_from")) : 0;
			}
		}
		int melody = 0;
		for (JsonObject t : objects(c, "melody_tracks")) {
			melody += shortLists(t, List.of("melody_from"));
		}
		String what = "긴 트랙 번호 목록 %d개는 앞 " + LIST_SHOWN + "개와 개수만";
		if (used > 0) {
			said(c, "mapping_used", what.formatted(used));
		}
		if (melody > 0) {
			said(c, "melody_tracks[].melody_from", what.formatted(melody));
		}
		if (used + melody > 0 && c.has("omitted") && c.getAsJsonObject("omitted").has("track_lists")) {
			Reply.omitted(c, "track_lists", "4개 이상 이어진 트랙 번호 목록은 \"1-24\" 같은 범위 문자열로, 그래도 긴 목록은 앞 " + LIST_SHOWN + "개와 개수로 줄임");
		}
		text(c, TEXT_LIST.matcher(c.get("text").getAsString()).replaceAll(x -> x.group(1) + "…("
				+ numbers(List.of(x.group().split("·"))) + "개)"), "긴 트랙 번호 목록은 앞 " + LIST_SHOWN + "개와 개수만");
	}

	/** Shortens each listed track list (an array, or its range string) of more than 8 entries. Returns how many. */
	private static int shortLists(JsonObject o, List<String> keys) {
		int n = 0;
		for (String k : keys) {
			List<String> l = new ArrayList<>();
			if (size(o, k) > 0) {
				o.getAsJsonArray(k).forEach(e -> l.add(e.getAsString()));
			} else if (o.has(k) && o.get(k).isJsonPrimitive()) {
				l.addAll(List.of(o.get(k).getAsString().split(", ")));
			}
			if (l.size() > 8) {
				o.addProperty(k, String.join(", ", l.subList(0, LIST_SHOWN)) + " … (" + numbers(l) + "개)");
				n++;
			}
		}
		return n;
	}

	/** How many numbers a list of numbers and ranges ("1-24") holds. */
	private static int numbers(List<String> l) {
		int n = 0;
		for (String s : l) {
			int dash = s.indexOf('-');
			n += dash < 0 ? 1 : Integer.parseInt(s.substring(dash + 1)) - Integer.parseInt(s.substring(0, dash)) + 1;
		}
		return n;
	}

	/** Keeps the {@code max} best scores of measure_offset "auto" (in their order). */
	private static void bestOffsets(JsonObject c, int max) {
		if (!c.has("measure_offset_scores") || !c.get("measure_offset_scores").isJsonObject()) {
			return;
		}
		JsonObject all = c.getAsJsonObject("measure_offset_scores");
		if (all.size() <= max) {
			return;
		}
		List<String> best = new ArrayList<>(all.keySet());
		best.sort(java.util.Comparator.comparingInt((String k) -> -all.get(k).getAsInt()));
		Set<String> keep = new java.util.HashSet<>(best.subList(0, max));
		JsonObject kept = new JsonObject();
		for (String k : all.keySet()) {
			if (keep.contains(k)) {
				kept.add(k, all.get(k));
			}
		}
		c.add("measure_offset_scores", kept);
		said(c, "measure_offset_scores", "마디 차 " + all.size() + "개 중 점수가 높은 " + max + "개만");
	}

	/** The fewest problem measures (at least {@code min}) that keep the reply short enough. */
	private static void fewerProblemMeasures(JsonObject c, int min) {
		if (!c.has("problem_measures") || !c.get("problem_measures").isJsonArray()) {
			return;
		}
		JsonArray pm = c.getAsJsonArray("problem_measures");
		int before = pm.size();
		while (pm.size() > min && Json.reply(c).length() >= FIT) {
			pm.remove(pm.size() - 1);
			c.getAsJsonObject("measures_summary").addProperty("shown", pm.size());
			said(c, "problem_measures", "문제 마디 " + before + "개 중 " + pm.size() + "개만(문제 수가 많은 순)");
		}
	}

	/** Halves the longest remaining top-level list until the reply is short enough (no list below 5 entries). */
	private static void cutLongestLists(JsonObject c) {
		Map<String, Integer> all = new java.util.HashMap<>();
		while (Json.reply(c).length() >= FIT) {
			String longest = null;
			int len = 0;
			for (String k : c.keySet()) {
				int n = size(c, k) > 5 ? Json.reply(c.get(k)).length() : 0;
				if (n > len) {
					len = n;
					longest = k;
				}
			}
			if (longest == null) {
				return;
			}
			JsonArray a = c.getAsJsonArray(longest);
			int before = all.computeIfAbsent(longest, k -> a.size());
			int keep = Math.max(5, a.size() / 2);
			while (a.size() > keep) {
				a.remove(a.size() - 1);
			}
			said(c, longest, before + "개 중 앞 " + a.size() + "개만");
			Reply.toEnd(c, "text");
		}
	}

	/** Takes out the largest list or object that is left, one after the other, until the reply is short enough. */
	private static void dropLargest(JsonObject c) {
		while (Json.reply(c).length() >= FIT) {
			String largest = null;
			int len = 0;
			for (String k : c.keySet()) {
				int n = c.get(k).isJsonPrimitive() || c.get(k).isJsonNull() || k.equals("summary") || k.equals("omitted") ? 0
						: Json.reply(c.get(k)).length();
				if (n > len) {
					len = n;
					largest = k;
				}
			}
			if (largest == null) {
				return;
			}
			String field = largest;
			c.remove(field);
			if (c.has("omitted")) { // what was said about its parts
				c.getAsJsonObject("omitted").keySet().removeIf(k -> k.startsWith(field + "[") || k.startsWith(field + "."));
			}
			Reply.omitted(c, field, TO_FIT + "모두 뺌");
			Reply.toEnd(c, "text");
		}
	}

	/** Cuts the end of the text by what the reply is too long; {@code keep} characters stay. */
	private static void cutText(JsonObject c, int keep) {
		if (!c.has("text") || !c.get("text").isJsonPrimitive()) {
			return;
		}
		String t = c.get("text").getAsString();
		int over = Json.reply(c).length() - FIT + 200; // room for the omitted note
		int left = Math.max(keep, t.length() - over);
		if (left < t.length()) {
			text(c, t.substring(0, left) + "…", "문단의 뒤를 자름");
		}
	}

	/** Melody verdicts that are a problem. "octave_shifted" is part of matched (octave_tolerant), so it is shown but not one. */
	private static final List<String> MELODY_PROBLEMS = List.of("wrong", "shifted", "missing", "extra");

	/**
	 * One measure of the detailed reply as a line of {@code problem_measures}. It counts what {@code summary} and the
	 * "문제가 많은 마디" sentence of the text count: {@code chords} lists every beat of the measure, so only a beat with a
	 * missing pitch class is a {@code chord_missing}; octave_shifted notes are matched notes and voice crossings are for
	 * information, so both are shown next to the problems of the measure and leave {@code problems} alone.
	 */
	static JsonObject problemMeasure(JsonObject m) {
		JsonObject sum = new JsonObject();
		sum.add("measure", m.get("measure"));
		if (m.has("score_measure") && !m.get("score_measure").equals(m.get("measure"))) {
			sum.add("score_measure", m.get("score_measure"));
		}
		int total = 0;
		Map<String, Integer> mel = new java.util.LinkedHashMap<>();
		JsonArray probTracks = new JsonArray();
		for (JsonObject tr : objects(m, "melody")) {
			JsonObject cnt = tr.has("counts") ? tr.getAsJsonObject("counts") : new JsonObject();
			int tp = 0;
			for (String k : MELODY_PROBLEMS) {
				int v = Reply.num(cnt, k);
				if (v > 0) {
					mel.merge(k, v, Integer::sum);
					tp += v;
				}
			}
			int octave = Reply.num(cnt, "octave_shifted");
			if (octave > 0) {
				mel.merge("octave_shifted", octave, Integer::sum);
			}
			if (tp > 0) {
				probTracks.add(tr.get("track"));
			}
			total += tp;
		}
		if (mel.size() > 0) {
			JsonObject mj = new JsonObject();
			mel.forEach(mj::addProperty);
			sum.add("melody", mj);
			if (probTracks.size() > 6) {
				JsonArray k = new JsonArray();
				for (int i = 0; i < 6; i++) {
					k.add(probTracks.get(i));
				}
				sum.addProperty("tracks_total", probTracks.size());
				probTracks = k;
			}
			if (probTracks.size() > 0) {
				sum.add("tracks", probTracks);
			}
		}
		int chordMissing = 0;
		for (JsonObject beat : objects(m, "chords")) {
			if (size(beat, "missing") > 0) {
				chordMissing++;
			}
		}
		total += count(sum, "chord_missing", chordMissing) + count(sum, "overlaps", size(m, "overlaps"));
		count(sum, "crossings", size(m, "crossings"));
		total += count(sum, "range", size(m, "range"));
		sum.addProperty("problems", total);
		return sum;
	}

	/** Writes {@code n} when it is not 0; returns it. */
	private static int count(JsonObject o, String key, int n) {
		if (n > 0) {
			o.addProperty(key, n);
		}
		return n;
	}

	/** Length of the array {@code o[key]} (0 when there is none). */
	private static int size(JsonObject o, String key) {
		return o.has(key) && o.get(key).isJsonArray() ? o.getAsJsonArray(key).size() : 0;
	}

	/** The objects of the array {@code o[key]} (none when there is no such array). */
	private static List<JsonObject> objects(JsonObject o, String key) {
		List<JsonObject> l = new ArrayList<>();
		if (o.has(key) && o.get(key).isJsonArray()) {
			o.getAsJsonArray(key).forEach(e -> l.add(e.getAsJsonObject()));
		}
		return l;
	}

	/** Replaces each listed int array of 4 or more numbers by its range string ("1-3, 5-24"). Returns how many. */
	static int rangeLists(JsonObject o, List<String> keys) {
		int n = 0;
		for (String k : keys) {
			if (!o.has(k) || !o.get(k).isJsonArray() || o.getAsJsonArray(k).size() < 4) {
				continue;
			}
			List<Integer> l = new ArrayList<>();
			for (JsonElement e : o.getAsJsonArray(k)) {
				if (!e.isJsonPrimitive() || !e.getAsJsonPrimitive().isNumber()) {
					l = null;
					break;
				}
				l.add(e.getAsInt());
			}
			if (l == null) {
				continue;
			}
			List<Integer> sorted = new ArrayList<>(l);
			sorted.sort(null);
			if (!sorted.equals(l) || new java.util.HashSet<>(l).size() != l.size()) {
				continue; // only plain ascending lists, so the order and every number stay readable
			}
			o.addProperty(k, OmrTools.pageList(l));
			n++;
		}
		return n;
	}

	private static final java.util.regex.Pattern DOT_LIST = java.util.regex.Pattern.compile("\\d+(?:·\\d+){3,}+");

	/** "1·2·3·4·5·7" in the text → "1-5·7" (runs of 3 or more ascending numbers become a range). */
	static String rangeText(String t) {
		java.util.regex.Matcher m = DOT_LIST.matcher(t);
		StringBuilder b = new StringBuilder();
		while (m.find()) {
			List<Integer> l = new ArrayList<>();
			for (String x : m.group().split("·")) {
				l.add(Integer.parseInt(x));
			}
			StringBuilder r = new StringBuilder();
			int i = 0;
			while (i < l.size()) {
				int j = i;
				while (j + 1 < l.size() && l.get(j + 1) == l.get(j) + 1) {
					j++;
				}
				if (r.length() > 0) {
					r.append('·');
				}
				r.append(j - i >= 2 ? l.get(i) + "-" + l.get(j) : j == i ? String.valueOf(l.get(i)) : l.get(i) + "·" + l.get(j));
				i = j + 1;
			}
			m.appendReplacement(b, java.util.regex.Matcher.quoteReplacement(r.toString()));
		}
		m.appendTail(b);
		return b.toString();
	}

	/** Compact compare_suggest_mapping reply: two candidates per track with their main numbers. */
	static JsonObject compactSuggest(JsonObject c) {
		if (c.has("tracks") && c.get("tracks").isJsonArray()) {
			for (JsonElement e : c.getAsJsonArray("tracks")) {
				JsonObject t = e.getAsJsonObject();
				if (t.has("suggestions") && t.get("suggestions").isJsonArray()) {
					JsonArray in = t.getAsJsonArray("suggestions");
					JsonArray out = new JsonArray();
					for (int i = 0; i < in.size() && i < 2; i++) {
						JsonObject x = in.get(i).getAsJsonObject();
						JsonObject y = Reply.pick(x, List.of("ref_track", "name", "ratio", "matched", "total", "octave_shift",
								"octave_shift_matched", "score", "small_sample", "rank_score"));
						if (Reply.num(x, "octave_shift_matched") <= Reply.num(x, "matched")) {
							y.remove("octave_shift_matched"); // only where moving the octave matches more, which the rank counts
						}
						out.add(y);
					}
					t.add("suggestions", out);
				}
				t.remove("small_sample_threshold");
			}
			Reply.omitted(c, "tracks[].suggestions", "트랙마다 3번째 후보와 후보마다 by_part·ignored_zero_length·octave_shift_ratio·"
					+ "octave_shifted, 트랙마다 small_sample_threshold를 뺌(octave_shift_matched는 matched보다 클 때만)");
		}
		fit(c, SUGGEST_STEPS);
		// the last steps may have cut tracks or taken out suggested_mapping: the text must not send the reader there
		JsonObject om = c.has("omitted") ? c.getAsJsonObject("omitted") : new JsonObject();
		String t = c.get("text").getAsString();
		if (om.has("tracks")) {
			t = t.replace(CANDIDATES_HERE, "트랙마다의 후보는 detail: true 또는 out_json으로 보세요.");
			if (om.has("text")) {
				om.addProperty("text", om.get("text").getAsString().replace(IN_SUGGESTIONS, ""));
			}
		}
		if (!c.has("suggested_mapping")) {
			t = t.replace(MAPPING_HERE, "1위로 만든 대응표는 detail: true 또는 out_json으로 보세요.");
		}
		c.addProperty("text", t);
		return c;
	}

	private static final String CANDIDATES_HERE = "트랙마다의 후보는 tracks에 있습니다.";
	private static final String IN_SUGGESTIONS = "(tracks[].suggestions에 있음)";
	/** Also the last sentence of the full text (MappingSuggester). */
	private static final String MAPPING_HERE = "1위로 만든 대응표가 suggested_mapping에 있습니다. 쓰려면 compare_set_mapping에 넣으세요.";

	private static final List<Consumer<JsonObject>> SUGGEST_STEPS = List.of(
			c -> bestOffsets(c, 9),
			c -> { // the text lists the candidates of tracks[].suggestions once more
				int at = c.get("text").getAsString().indexOf("): ");
				if (at > 0) {
					text(c, c.get("text").getAsString().substring(0, at + 1) + ": " + CANDIDATES_HERE + " " + MAPPING_HERE,
							"트랙마다의 후보 문장을 뺌" + IN_SUGGESTIONS);
				}
			},
			c -> {
				for (JsonObject t : objects(c, "tracks")) {
					while (size(t, "suggestions") > 1) {
						t.getAsJsonArray("suggestions").remove(1);
					}
				}
				said(c, "tracks[].suggestions", "트랙마다 1위 후보만(후보마다 by_part 등도 뺌)");
			});

	static void register(ToolRegistry r) {
		JsonObject mapping = new JsonObject();
		mapping.addProperty("type", "object");
		mapping.addProperty("description",
				"악보 트랙 번호(문자열 키 \"1\") → {\"melody_from\": [참조 트랙...], \"chords_from\": [참조 트랙...] 또는 \"all\"}. "
						+ "chords_from을 생략하면 \"all\"(드럼 제외 전체). match_parts는 \"melody\"(기본) 또는 \"any\". "
						+ "선택 pitch_mode·measure_offset은 compare 호출에 그 인자가 없을 때 쓴다. 빈 객체 {}는 매핑을 지운다");
		JsonObject entry = new JsonObject();
		entry.addProperty("type", "object");
		JsonObject ep = new JsonObject();
		ep.add("melody_from", intArray("이 트랙의 멜로디와 비교할 참조 트랙 번호들"));
		JsonObject chords = new JsonObject();
		chords.addProperty("description", "화음 검사에 쓸 참조 트랙 번호들 또는 \"all\"");
		JsonArray any = new JsonArray();
		JsonObject a1 = new JsonObject();
		a1.addProperty("type", "array");
		JsonObject items = new JsonObject();
		items.addProperty("type", "integer");
		a1.add("items", items);
		JsonObject a2 = new JsonObject();
		a2.addProperty("type", "string");
		JsonArray en = new JsonArray();
		en.add("all");
		a2.add("enum", en);
		any.add(a1);
		any.add(a2);
		chords.add("anyOf", any);
		ep.add("chords_from", chords);
		ep.add("match_parts", stringEnum("짝을 맞출 악보 파트. \"melody\"(기본)는 멜로디 파트만, \"any\"는 이 트랙의 "
				+ "melody·chord1·chord2·song 어느 파트든(한 원곡 트랙을 여러 파트에 나눠 담았을 때)", "melody", "any"));
		ep.add("pitch_mode", stringEnum("(선택) 이 트랙의 비교 방식. compare 호출에 pitch_mode가 없을 때 쓴다(쓰기 도구의 "
				+ "compare_summary도). 없으면 sounding", "sounding", "written"));
		ep.add("measure_offset", integer("(선택) 이 트랙의 마디 차(악보 마디 = 참조 마디 + 이 값). compare 호출에 measure_offset이 "
				+ "없을 때 쓴다(쓰기 도구의 compare_summary도). 없으면 0", -64, 64));
		entry.add("properties", ep);
		entry.addProperty("additionalProperties", false);
		mapping.add("additionalProperties", entry);

		r.add("compare_set_mapping",
				"compare가 쓸 대응표(악보 트랙 ↔ 참조 트랙)를 통째로 바꾼다. 멜로디 검사는 매핑이 있는 트랙만 한다.",
				props().add("mapping", mapping).object("mapping"),
				CompareTools::setMapping);

		r.add("compare",
				"악보를 참조와 마디 범위로 비교한다(읽기만): 멜로디 일치(compare_set_mapping의 매핑이 있는 트랙만), 빠진 화음 음, 겹침, 음역 이탈, 글자 수, 참고로 성부 "
						+ "교차. 악보가 원곡보다 몇 마디 늦게 시작하면 measure_offset(또는 \"auto\"). 끝의 text가 사람이 읽는 요약이다. 처음 부르면 음원(DLS)을 읽어 몇 초 "
						+ "걸린다. 짧은 응답은 마디 상세가 길면 문제가 많은 20마디(problem_measures)와 measures_summary로 줄이고 뺀 것을 omitted에 적는다; 전체는 "
						+ "detail: true, out_json, 또는 좁은 마디 범위. crossings와 octave_shifted는 참고라 problems에 세지 않는다. 이어진 트랙 번호는 "
						+ "\"1-24\" 같은 범위로 적기도 한다.",
				withOptions(Reply.args(props())
						.add("from_measure", integer("시작 마디(1부터, 참조 MIDI의 마디. 악보 쪽은 measure_offset을 더한 마디)", 1, null))
						.add("to_measure", integer("끝 마디(포함, 참조 마디)", 1, null))
						.add("tracks", intArray("검사할 악보 트랙 번호들. 생략하면 모든 트랙")))
						.object("from_measure", "to_measure"),
				CompareTools::compare);

		r.add("compare_suggest_mapping",
				"매핑을 모르는 악보(남의 편곡 등)에서 악보 트랙마다 참조의 어느 트랙을 따르는지 제안한다(읽기만). 쓰려면 suggested_mapping을 "
						+ "compare_set_mapping에 넣는다. 트랙의 어느 파트든 같은 음·같은 시작이면 일치로 세고, 후보는 rank_score(0~1) 순: 악보 트랙의 음을 얼마나 "
						+ "설명하는가가 위주, 참조 트랙이 얼마나 담겼는가(ratio)가 보조. 참조 음이 너무 적은 후보는 small_sample이고, 그중 거의 안 맞는 것은 맨 뒤에 둔다. "
						+ "octave_shift = 악보가 원곡보다 높게 울리는 옥타브 수, note = 1위를 조심해서 볼 이유. 마디가 어긋난 편곡은 measure_offset: \"auto\".",
				withOptions(Reply.args(props())
						.add("from_measure", integer("시작 마디(1부터, 참조 마디)", 1, null))
						.add("to_measure", integer("끝 마디(포함, 참조 마디)", 1, null))
						.add("tracks", intArray("제안할 악보 트랙 번호들. 생략하면 모든 트랙")))
						.object("from_measure", "to_measure"),
				CompareTools::suggestMapping);
	}

	/** compare·compare_suggest_mapping 공통 선택 인자. */
	private static ToolRegistry.Props withOptions(ToolRegistry.Props p) {
		return p.add("pitch_mode", stringEnum("sounding(기본): 악보 음을 들리는 음으로 바꿔 비교(무음·고정음·효과음은 뺌). written: 적은 음 그대로. 생략 = 매핑 항목의 값",
				"sounding", "written"))
				.add("measure_offset", ToolRegistry.intOrString("악보 마디 = 참조 마디 + 이 값(기본 0; 악보가 2마디 늦게 시작하면 2). \"auto\" = "
						+ "±auto_offset_max 안에서 맞은 음이 가장 많은 값(measure_offset_used). 생략 = 매핑 항목의 값"))
				.add("auto_offset_max", integer("\"auto\"가 찾는 범위 ±n(기본 4). 구간을 잘라낸 악보면 늘린다", 1, 64))
				.add("octave_tolerant", bool("true면 옥타브만 다른 음도 짝으로 인정하고 octave_shifted로 따로 센다(기본 false)"));
	}

	/** 도구 인자 → 선택 인자. measure_offset은 정수 또는 "auto". from + offset이 1보다 작으면 BAD_ARGUMENT. */
	static CompareOptions options(Args a, int from) {
		String mode = a.optString("pitch_mode");
		if (mode != null && !MappingEntry.PITCH_SOUNDING.equals(mode) && !MappingEntry.PITCH_WRITTEN.equals(mode)) {
			throw Args.bad("pitch_mode는 \"sounding\" 또는 \"written\": " + mode, "pitch_mode", mode);
		}
		Integer off = null;
		boolean auto = false;
		JsonElement mo = a.raw("measure_offset");
		if (mo != null) {
			if (mo.isJsonPrimitive() && mo.getAsJsonPrimitive().isString()
					&& "auto".equalsIgnoreCase(mo.getAsString().trim())) {
				auto = true;
			} else {
				off = Args.toInt(mo, "measure_offset");
				if (off < -64 || off > 64) {
					throw Args.bad("measure_offset은 −64~64 또는 \"auto\": " + off, "measure_offset", off);
				}
				if (from + off < 1) {
					throw Args.bad("악보 쪽 시작 마디(from_measure + measure_offset = " + (from + off) + ")가 1보다 작음 — from_measure를 "
									+ (1 - off) + " 이상으로",
							"from_measure", from, "measure_offset", off);
				}
			}
		}
		Boolean tol = a.has("octave_tolerant") ? a.optBool("octave_tolerant", false) : null;
		Integer max = null;
		JsonElement am = a.raw("auto_offset_max");
		if (am != null) {
			if (!am.isJsonPrimitive() || !am.getAsJsonPrimitive().isNumber()) {
				throw Args.bad("auto_offset_max는 1~64 정수(JSON 수): " + am, "auto_offset_max", am.toString());
			}
			max = Args.toInt(am, "auto_offset_max");
			if (max < 1 || max > 64) {
				throw Args.bad("auto_offset_max는 1~64 정수: " + max, "auto_offset_max", max);
			}
			if (!auto) {
				throw Args.bad("auto_offset_max는 measure_offset \"auto\"일 때만 쓴다", "auto_offset_max", max);
			}
		}
		return new CompareOptions(mode, off, auto, tol, max);
	}

	private static Object setMapping(ServerState s, Args a) {
		s.requireCompareHook();
		JsonObject m = a.reqObject("mapping");
		ReferenceMidi ref = s.reference();
		Map<Integer, MappingEntry> out = new TreeMap<>();
		for (Map.Entry<String, JsonElement> e : m.entrySet()) {
			int scoreTrack;
			try {
				scoreTrack = Integer.parseInt(e.getKey().trim());
			} catch (NumberFormatException ex) {
				throw Args.bad("mapping 키는 악보 트랙 번호(\"1\" 등): " + e.getKey(), "key", e.getKey());
			}
			if (scoreTrack < 1) {
				throw Args.bad("악보 트랙 번호는 1 이상: " + scoreTrack, "key", e.getKey());
			}
			if (!e.getValue().isJsonObject()) {
				throw Args.bad("mapping." + e.getKey() + "는 객체 {melody_from, chords_from}", "key", e.getKey());
			}
			Args v = new Args(e.getValue().getAsJsonObject());
			v.checkKnown(Set.of("melody_from", "chords_from", "match_parts", "pitch_mode", "measure_offset"));
			List<Integer> melody = refTracks(ref, v.optIntList("melody_from"), e.getKey() + ".melody_from");
			List<Integer> chords;
			JsonElement c = v.raw("chords_from");
			if (c == null || (c.isJsonPrimitive() && "all".equals(c.getAsString()))) {
				chords = null;
			} else if (c.isJsonArray()) {
				chords = refTracks(ref, v.optIntList("chords_from"), e.getKey() + ".chords_from");
			} else {
				throw Args.bad("chords_from은 참조 트랙 번호 배열 또는 \"all\"", "key", e.getKey());
			}
			String matchParts = v.optString("match_parts");
			if (matchParts != null && !MappingEntry.MATCH_MELODY.equals(matchParts)
					&& !MappingEntry.MATCH_ANY.equals(matchParts)) {
				throw Args.bad("match_parts는 \"melody\" 또는 \"any\": " + matchParts, "key", e.getKey());
			}
			String pitchMode = v.optString("pitch_mode");
			if (pitchMode != null && !MappingEntry.PITCH_SOUNDING.equals(pitchMode)
					&& !MappingEntry.PITCH_WRITTEN.equals(pitchMode)) {
				throw Args.bad("pitch_mode는 \"sounding\" 또는 \"written\": " + pitchMode, "key", e.getKey());
			}
			Integer offset = v.optInt("measure_offset");
			if (offset != null && (offset < -64 || offset > 64)) {
				throw Args.bad("measure_offset은 −64~64 정수(항목에는 \"auto\"를 쓸 수 없음): " + offset, "key", e.getKey());
			}
			out.put(scoreTrack, new MappingEntry(melody, chords, matchParts, pitchMode, offset));
		}
		s.setMapping(out);
		JsonObject o = new JsonObject();
		o.addProperty("ok", true);
		o.add("mapping", s.mappingJson());
		if (ref == null) {
			o.addProperty("note", "참조 MIDI가 아직 없어 참조 트랙 번호는 검사하지 않았음");
		}
		return o;
	}

	private static List<Integer> refTracks(ReferenceMidi ref, List<Integer> l, String where) {
		if (l == null) {
			return List.of();
		}
		List<Integer> out = new ArrayList<>(new LinkedHashSet<>(l));
		if (ref != null) {
			for (int t : out) {
				if (t < 1 || t > ref.trackCount()) {
					throw Args.bad(where + ": 참조 트랙 " + t + "번이 없음(1~" + ref.trackCount() + ")", "track", t);
				}
			}
		}
		return out;
	}

	private static Object compare(ServerState s, Args a) {
		CompareHook hook = s.requireCompareHook();
		Project p = s.project();
		ReferenceMidi ref = s.requireReference();
		int from = a.reqInt("from_measure");
		int to = a.reqInt("to_measure");
		ReferenceTools.checkRange(from, to);
		Set<Integer> tracks = new LinkedHashSet<>();
		List<Integer> req = a.optIntList("tracks");
		if (req == null || req.isEmpty()) {
			for (int i = 1; i <= p.trackCount(); i++) {
				tracks.add(i);
			}
		} else {
			for (int t : req) {
				if (t < 1 || t > p.trackCount()) {
					throw new EngineException(EngineException.NO_TRACK, "트랙 " + t + "번이 없음(1~" + p.trackCount() + ")",
							Map.of("track", t, "track_count", p.trackCount()));
				}
				tracks.add(t);
			}
		}
		// 음역 검사에 DLS가 필요하다. 실패하면 compare가 properties 음역으로 대신한다.
		try {
			s.engine().ensureDls();
		} catch (EngineException e) {
			System.err.println("[mcp] compare: DLS를 읽지 못함(properties 음역으로 대신): " + e.getMessage());
		}
		CompareOptions opt = options(a, from);
		try {
			Object r = hook.compare(p, ref, s.mapping(), from, to, java.util.Collections.unmodifiableSet(tracks), opt);
			return Reply.finish(s, a, Json.tree(r).getAsJsonObject(), CompareTools::compactCompare);
		} catch (IllegalArgumentException e) {
			throw Args.bad(e.getMessage());
		}
	}

	private static Object suggestMapping(ServerState s, Args a) {
		CompareHook hook = s.requireCompareHook();
		Project p = s.project();
		ReferenceMidi ref = s.requireReference();
		int from = a.reqInt("from_measure");
		int to = a.reqInt("to_measure");
		ReferenceTools.checkRange(from, to);
		CompareOptions opt = options(a, from);
		try {
			Object r = hook.suggestMapping(p, ref, from, to, java.util.Collections.unmodifiableSet(scoreTracks(p, a)), opt);
			return Reply.finish(s, a, Json.tree(r).getAsJsonObject(), CompareTools::compactSuggest);
		} catch (IllegalArgumentException e) {
			throw Args.bad(e.getMessage());
		}
	}

	/** 도구 인자 tracks(생략하면 모든 트랙). 없는 번호는 NO_TRACK. */
	private static Set<Integer> scoreTracks(Project p, Args a) {
		Set<Integer> tracks = new LinkedHashSet<>();
		List<Integer> req = a.optIntList("tracks");
		if (req == null || req.isEmpty()) {
			for (int i = 1; i <= p.trackCount(); i++) {
				tracks.add(i);
			}
		} else {
			for (int t : req) {
				if (t < 1 || t > p.trackCount()) {
					throw new EngineException(EngineException.NO_TRACK, "트랙 " + t + "번이 없음(1~" + p.trackCount() + ")",
							Map.of("track", t, "track_count", p.trackCount()));
				}
				tracks.add(t);
			}
		}
		return tracks;
	}
}
