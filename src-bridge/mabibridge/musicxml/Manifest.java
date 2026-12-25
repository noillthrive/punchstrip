package mabibridge.musicxml;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;

import mabibridge.engine.EngineException;

/**
 * Corrections manifest for a MusicXML load (usually an OMR export checked against the page by an agent with vision).
 * Every entry names a reference track ({@code track}, 1-based as the load report lists them, or {@code part} +
 * {@code staff}) and a measure range in file order ({@code from}/{@code to}, or {@code measure}).
 *
 * <pre>
 * {
 *   "clef":   [{"track": 2, "from": 1, "to": 25, "clef": "bass8vb"}],         // the clef on the page
 *   "ottava": [{"track": 2, "from": 51, "to": 51, "shift": "8vb"}],           // every 8va/8vb/15ma/15mb line
 *   "octave": [{"track": 4, "from": 86, "to": 97, "semitones": -12}],         // plain shift ±12/±24
 *   "time":   [{"measure": 106, "time": "2/4"}],                              // that measure's real time signature
 *   "drop":   [{"from": 139, "to": 139}],                                      // remove measures (all tracks)
 *   "rest":   [{"track": 1, "measure": 13}],                                   // empty a staff (or all) in measures
 *   "notes":  [{"track": 1, "measure": 13, "pitch": "A4", "beat": 1, "to": "A3"}], // one pitch, beat optional
 *   "tie":    [{"track": 3, "measure": 2, "pitch": "E5", "beat": 4.5}],           // join with the next same pitch
 *   "repeat": [{"track": 2, "from": 33, "to": 36, "source_from": 29}]          // measure-repeat sign: copy 29-32
 * }
 * </pre>
 *
 * <p>A manifest that names a track or measure that does not exist, or a note it cannot find, is rejected as a whole
 * ({@value #REJECTED}). When {@code ottava} is present it replaces every octave-shift mark of the file.</p>
 *
 * <p>Overlaps: two entries of the same kind on the same track and measure ({@code clef}, {@code ottava},
 * {@code octave}, {@code rest} — a track's rest also overlaps a rest of all tracks), two {@code time} or {@code drop}
 * entries for one measure, and two {@code notes} entries that hit the same note are rejected. Different kinds add up
 * ({@code clef}, then {@code ottava}, then {@code octave} on the same bar). {@code notes} entries are all matched against
 * the pitches after the other corrections and before any {@code notes} entry (no chaining). {@code tie} entries name the
 * pitch after every other correction (notes included) and merge that note with the next note of the same pitch that
 * starts where it ends (the fix for {@code partial_tie}); two on one note are rejected. {@code repeat} entries
 * (measure-repeat signs, which a recogniser reads as empty measures) fill measures {@code from}..{@code to} of a track
 * with the final notes (after every other correction, ties included) of measures {@code source_from}.. of the same
 * track or of {@code source_track}, shifted by {@code semitones} (default 0); chains are applied in order (a source
 * that is itself a repeat target is filled first), cycles, overlapping source and target, two entries on one target
 * measure, a target measure that also has rest, notes or tie entries, a dropped source or target measure, and source
 * and target measures of different lengths are rejected. A tie or repeat on a dropped measure is rejected; other
 * entries on a dropped measure have no effect. {@code manifest} and {@code manifest_path} together are merged under the same rules.</p>
 */
public final class Manifest {

	public static final String REJECTED = "MANIFEST_REJECTED";
	/** Largest shift of a repeat entry (four octaves). */
	public static final int MAX_REPEAT_SEMITONES = 48;

	/** Track reference before resolution. */
	public record TrackRef(Integer track, String part, Integer staff) {
		@Override
		public String toString() {
			return track != null ? "track " + track : "part " + part + " staff " + (staff == null ? 1 : staff);
		}
	}

	public record ClefFix(TrackRef ref, int from, int to, String name, Clef clef) {}

	public record OttavaFix(TrackRef ref, int from, int to, String shift, int semitones) {}

	public record OctaveFix(TrackRef ref, int from, int to, int semitones) {}

	public record TimeFix(int from, int to, String time, int beats, int beatType) {}

	public record DropFix(int from, int to) {}

	/** ref null = every track. */
	public record RestFix(TrackRef ref, int from, int to) {}

	/** beat null = every note of that pitch in the measure. */
	public record NoteFix(TrackRef ref, int measure, int pitch, Double beat, int to) {}

	/** Merge the note of {@code pitch} starting in {@code measure} (at {@code beat}) with the next same-pitch note. */
	public record TieFix(TrackRef ref, int measure, int pitch, Double beat) {}

	/**
	 * Measures {@code from..to} of {@code ref} take the notes of measures {@code sourceFrom..} of {@code sourceTrack}
	 * (null = the same track), shifted by {@code semitones}.
	 */
	public record RepeatFix(TrackRef ref, int from, int to, int sourceFrom, Integer sourceTrack, int semitones) {}

	/** A clef: sign G/F/C, staff line, octave (−1 = sounds an octave lower than the plain clef). */
	public record Clef(char sign, int line, int octave) {
		/** Diatonic number (octave × 7 + step) of the bottom staff line. */
		int bottom() {
			int ref = sign == 'G' ? 32 : sign == 'F' ? 24 : 28;
			return ref - 2 * (line - 1);
		}

		boolean pitched() {
			return sign == 'G' || sign == 'F' || sign == 'C';
		}

		String label() {
			String base = sign == 'G' && line == 2 ? "treble" : sign == 'F' && line == 4 ? "bass"
					: sign == 'C' && line == 3 ? "alto" : sign == 'C' && line == 4 ? "tenor" : sign + "" + line;
			return base + (octave == -1 ? "8vb" : octave == 1 ? "8va" : octave == -2 ? "15mb" : octave == 2 ? "15ma" : "");
		}
	}

	public final List<ClefFix> clefs = new ArrayList<>();
	public final List<OttavaFix> ottavas = new ArrayList<>();
	public final List<OctaveFix> octaves = new ArrayList<>();
	public final List<TimeFix> times = new ArrayList<>();
	public final List<DropFix> drops = new ArrayList<>();
	public final List<RestFix> rests = new ArrayList<>();
	public final List<NoteFix> notes = new ArrayList<>();
	public final List<TieFix> ties = new ArrayList<>();
	public final List<RepeatFix> repeats = new ArrayList<>();
	/** True when the manifest has an "ottava" list (it then replaces the file's octave-shift marks). */
	public boolean hasOttava;

	private static final Set<String> TOP = Set.of("clef", "ottava", "octave", "time", "drop", "rest", "notes", "tie",
			"repeat", "comment");

	/** Parses one or more manifests (later lists are appended). Shape errors are collected in {@code problems}. */
	public static Manifest parse(List<JsonObject> sources) {
		return parse(sources, null);
	}

	/**
	 * Parses one or more manifests; their entries are merged into one list per kind (overlaps are rejected when the
	 * manifest is resolved against the score). {@code labels} name the sources in problem messages when there are several.
	 */
	public static Manifest parse(List<JsonObject> sources, List<String> labels) {
		Manifest m = new Manifest();
		List<String> problems = new ArrayList<>();
		for (int si = 0; si < sources.size(); si++) {
			JsonObject src = sources.get(si);
			int before = problems.size();
			parseOne(m, src, problems);
			if (sources.size() > 1 && labels != null && si < labels.size()) {
				for (int k = before; k < problems.size(); k++) {
					problems.set(k, labels.get(si) + ": " + problems.get(k));
				}
			}
		}
		if (!problems.isEmpty()) {
			throw rejected(problems);
		}
		return m;
	}

	private static void parseOne(Manifest m, JsonObject src, List<String> problems) {
		{
			for (String k : src.keySet()) {
				if (!TOP.contains(k)) {
					problems.add("모르는 항목 \"" + k + "\" (쓸 수 있는 것: clef, ottava, octave, time, drop, rest, notes, tie, repeat, comment)");
				}
			}
			if (src.has("ottava")) {
				m.hasOttava = true;
			}
			int i = 0;
			for (JsonObject e : list(src, "clef", problems)) {
				String w = "clef[" + i++ + "]";
				keys(e, w, problems, "track", "part", "staff", "from", "to", "measure", "clef");
				TrackRef r = ref(e, w, problems, true);
				int[] rg = range(e, w, problems);
				String name = str(e, "clef", w, problems);
				Clef c = name == null ? null : clef(name);
				if (name != null && c == null) {
					problems.add(w + ": clef \"" + name + "\"를 모름(treble, bass, alto, tenor, 뒤에 8vb·8va·15mb·15ma를 붙일 수 있음)");
				}
				if (r != null && rg != null && c != null) {
					m.clefs.add(new ClefFix(r, rg[0], rg[1], name, c));
				}
			}
			i = 0;
			for (JsonObject e : list(src, "ottava", problems)) {
				String w = "ottava[" + i++ + "]";
				keys(e, w, problems, "track", "part", "staff", "from", "to", "measure", "shift");
				TrackRef r = ref(e, w, problems, true);
				int[] rg = range(e, w, problems);
				String s = str(e, "shift", w, problems);
				Integer semi = s == null ? null : shift(s);
				if (s != null && semi == null) {
					problems.add(w + ": shift \"" + s + "\"를 모름(8va, 8vb, 15ma, 15mb)");
				}
				if (r != null && rg != null && semi != null) {
					m.ottavas.add(new OttavaFix(r, rg[0], rg[1], s, semi));
				}
			}
			i = 0;
			for (JsonObject e : list(src, "octave", problems)) {
				String w = "octave[" + i++ + "]";
				keys(e, w, problems, "track", "part", "staff", "from", "to", "measure", "semitones");
				TrackRef r = ref(e, w, problems, true);
				int[] rg = range(e, w, problems);
				Integer semi = integer(e, "semitones", w, problems);
				if (semi != null && Math.abs(semi) != 12 && Math.abs(semi) != 24) {
					problems.add(w + ": semitones는 12, -12, 24, -24 중 하나");
					semi = null;
				}
				if (r != null && rg != null && semi != null) {
					m.octaves.add(new OctaveFix(r, rg[0], rg[1], semi));
				}
			}
			i = 0;
			for (JsonObject e : list(src, "time", problems)) {
				String w = "time[" + i++ + "]";
				keys(e, w, problems, "from", "to", "measure", "time");
				int[] rg = range(e, w, problems);
				String t = str(e, "time", w, problems);
				int[] bt = t == null ? null : timeSig(t);
				if (t != null && bt == null) {
					problems.add(w + ": time \"" + t + "\"는 \"분자/분모\"(분모 1·2·4·8·16·32·64)");
				}
				if (rg != null && bt != null) {
					m.times.add(new TimeFix(rg[0], rg[1], t, bt[0], bt[1]));
				}
			}
			i = 0;
			for (JsonObject e : list(src, "drop", problems)) {
				String w = "drop[" + i++ + "]";
				keys(e, w, problems, "from", "to", "measure");
				int[] rg = range(e, w, problems);
				if (rg != null) {
					m.drops.add(new DropFix(rg[0], rg[1]));
				}
			}
			i = 0;
			for (JsonObject e : list(src, "rest", problems)) {
				String w = "rest[" + i++ + "]";
				keys(e, w, problems, "track", "part", "staff", "from", "to", "measure");
				TrackRef r = ref(e, w, problems, false);
				int[] rg = range(e, w, problems);
				if (rg != null) {
					m.rests.add(new RestFix(r, rg[0], rg[1]));
				}
			}
			i = 0;
			for (JsonObject e : list(src, "notes", problems)) {
				String w = "notes[" + i++ + "]";
				keys(e, w, problems, "track", "part", "staff", "measure", "pitch", "beat", "to");
				TrackRef r = ref(e, w, problems, true);
				Integer meas = integer(e, "measure", w, problems);
				Integer from = pitchArg(e, "pitch", w, problems);
				Integer to = pitchArg(e, "to", w, problems);
				Double beat = null;
				if (e.has("beat")) {
					try {
						beat = e.get("beat").getAsDouble();
						if (beat < 1) {
							problems.add(w + ": beat는 1 이상(1 = 마디 첫 박, 4분음표 단위)");
							beat = null;
						}
					} catch (RuntimeException ex) {
						problems.add(w + ": beat는 수");
					}
				}
				if (r != null && meas != null && from != null && to != null) {
					m.notes.add(new NoteFix(r, meas, from, beat, to));
				}
			}
			i = 0;
			for (JsonObject e : list(src, "tie", problems)) {
				String w = "tie[" + i++ + "]";
				keys(e, w, problems, "track", "part", "staff", "measure", "pitch", "beat");
				TrackRef r = ref(e, w, problems, true);
				Integer meas = integer(e, "measure", w, problems);
				Integer pitch = pitchArg(e, "pitch", w, problems);
				Double beat = null;
				if (e.has("beat")) {
					try {
						beat = e.get("beat").getAsDouble();
						if (beat < 1) {
							problems.add(w + ": beat는 1 이상(1 = 마디 첫 박, 4분음표 단위)");
							beat = null;
						}
					} catch (RuntimeException ex) {
						problems.add(w + ": beat는 수");
					}
				}
				if (r != null && meas != null && pitch != null) {
					m.ties.add(new TieFix(r, meas, pitch, beat));
				}
			}
			i = 0;
			for (JsonObject e : list(src, "repeat", problems)) {
				String w = "repeat[" + i++ + "]";
				keys(e, w, problems, "track", "part", "staff", "from", "to", "measure", "source_from", "source_track", "semitones");
				TrackRef r = ref(e, w, problems, true);
				int[] rg = range(e, w, problems);
				Integer sf = integer(e, "source_from", w, problems);
				Integer st = e.has("source_track") ? integer(e, "source_track", w, problems) : null;
				boolean stBad = e.has("source_track") && st == null;
				Integer semi = e.has("semitones") ? integer(e, "semitones", w, problems) : Integer.valueOf(0);
				if (semi != null && Math.abs(semi) > MAX_REPEAT_SEMITONES) {
					problems.add(w + ": semitones는 -" + MAX_REPEAT_SEMITONES + "~" + MAX_REPEAT_SEMITONES);
					semi = null;
				}
				if (r != null && rg != null && sf != null && !stBad && semi != null) {
					m.repeats.add(new RepeatFix(r, rg[0], rg[1], sf, st, semi));
				}
			}
		}
	}

	static EngineException rejected(List<String> problems) {
		Map<String, Object> d = new LinkedHashMap<>();
		d.put("problems", problems);
		return new EngineException(REJECTED, "바로잡기 목록(manifest)을 받지 않음 — 고칠 것 " + problems.size() + "개: "
				+ String.join("; ", problems.subList(0, Math.min(5, problems.size())))
				+ (problems.size() > 5 ? " …" : ""), d);
	}

	private static List<JsonObject> list(JsonObject src, String key, List<String> problems) {
		List<JsonObject> l = new ArrayList<>();
		if (!src.has(key) || key.equals("comment")) {
			return l;
		}
		JsonElement e = src.get(key);
		if (!e.isJsonArray()) {
			problems.add(key + "는 배열이어야 함");
			return l;
		}
		JsonArray a = e.getAsJsonArray();
		for (int i = 0; i < a.size(); i++) {
			if (!a.get(i).isJsonObject()) {
				problems.add(key + "[" + i + "]는 객체여야 함");
			} else {
				l.add(a.get(i).getAsJsonObject());
			}
		}
		return l;
	}

	private static void keys(JsonObject e, String where, List<String> problems, String... allowed) {
		Set<String> ok = Set.of(allowed);
		for (String k : e.keySet()) {
			if (!ok.contains(k)) {
				problems.add(where + ": 모르는 키 \"" + k + "\"");
			}
		}
	}

	private static TrackRef ref(JsonObject e, String where, List<String> problems, boolean required) {
		Integer t = e.has("track") ? integer(e, "track", where, problems) : null;
		String part = null;
		if (e.has("part")) {
			JsonElement p = e.get("part");
			part = p.isJsonPrimitive() ? p.getAsString() : null;
			if (part == null) {
				problems.add(where + ": part는 \"P1\" 같은 id 또는 1부터 센 번호");
			}
		}
		Integer staff = e.has("staff") ? integer(e, "staff", where, problems) : null;
		if (t != null && (part != null || staff != null)) {
			problems.add(where + ": track과 part·staff는 함께 쓰지 않음");
			return null;
		}
		if (t == null && part == null) {
			if (staff != null) {
				problems.add(where + ": staff는 part와 함께");
			} else if (required) {
				problems.add(where + ": track(또는 part + staff)이 필요함");
			}
			return null;
		}
		return new TrackRef(t, part, staff);
	}

	private static int[] range(JsonObject e, String where, List<String> problems) {
		Integer m = e.has("measure") ? integer(e, "measure", where, problems) : null;
		Integer from = e.has("from") ? integer(e, "from", where, problems) : null;
		Integer to = e.has("to") ? integer(e, "to", where, problems) : null;
		if (m != null) {
			if (from != null || to != null) {
				problems.add(where + ": measure와 from·to는 함께 쓰지 않음");
				return null;
			}
			return new int[] { m, m };
		}
		if (from == null) {
			problems.add(where + ": from(또는 measure)이 필요함");
			return null;
		}
		int t = to == null ? from : to;
		if (t < from) {
			problems.add(where + ": to(" + t + ") < from(" + from + ")");
			return null;
		}
		return new int[] { from, t };
	}

	private static Integer integer(JsonObject e, String k, String where, List<String> problems) {
		if (!e.has(k)) {
			problems.add(where + ": " + k + "가 필요함");
			return null;
		}
		try {
			double d = e.get(k).getAsDouble();
			if (d != Math.rint(d)) {
				throw new NumberFormatException();
			}
			return (int) d;
		} catch (RuntimeException ex) {
			problems.add(where + ": " + k + "는 정수");
			return null;
		}
	}

	private static String str(JsonObject e, String k, String where, List<String> problems) {
		if (!e.has(k) || !e.get(k).isJsonPrimitive()) {
			problems.add(where + ": " + k + "가 필요함(문자열)");
			return null;
		}
		return e.get(k).getAsString();
	}

	private static Integer pitchArg(JsonObject e, String k, String where, List<String> problems) {
		if (!e.has(k) || !e.get(k).isJsonPrimitive()) {
			problems.add(where + ": " + k + "가 필요함(음이름 \"A4\" 또는 MIDI 번호)");
			return null;
		}
		JsonElement v = e.get(k);
		Integer p = v.getAsJsonPrimitive().isNumber() ? Integer.valueOf(v.getAsInt()) : pitch(v.getAsString());
		if (p == null || p < 0 || p > 127) {
			problems.add(where + ": " + k + " \"" + v.getAsString() + "\"를 음높이로 읽을 수 없음");
			return null;
		}
		return p;
	}

	private static final Pattern PITCH = Pattern.compile("^([A-Ga-g])([#♯x]{0,2}|[b♭]{0,2})(-?\\d)$");
	private static final int[] STEP_SEMI = { 9, 11, 0, 2, 4, 5, 7 }; // A B C D E F G

	/** "C4" = 60, "F#2", "Bb3", "F♯2". Null if not a pitch name. */
	public static Integer pitch(String s) {
		Matcher m = PITCH.matcher(s.trim());
		if (!m.matches()) {
			return null;
		}
		int step = STEP_SEMI[Character.toUpperCase(m.group(1).charAt(0)) - 'A'];
		int alter = 0;
		for (char c : m.group(2).toCharArray()) {
			alter += (c == '#' || c == '♯') ? 1 : c == 'x' ? 2 : -1;
		}
		return 12 * (Integer.parseInt(m.group(3)) + 1) + step + alter;
	}

	/** Clef name: treble, bass, alto, tenor, optionally followed by 8vb, 8va, 15mb, 15ma (separators ignored). */
	public static Clef clef(String name) {
		String n = name.toLowerCase(Locale.ROOT).replaceAll("[\\s_\\-]", "");
		int oct = 0;
		for (String[] suf : new String[][] { { "8vb", "-1" }, { "8va", "1" }, { "15mb", "-2" }, { "15ma", "2" } }) {
			if (n.endsWith(suf[0])) {
				oct = Integer.parseInt(suf[1]);
				n = n.substring(0, n.length() - suf[0].length());
				break;
			}
		}
		return switch (n) {
			case "treble", "g", "g2" -> new Clef('G', 2, oct);
			case "bass", "f", "f4" -> new Clef('F', 4, oct);
			case "alto", "c3" -> new Clef('C', 3, oct);
			case "tenor", "c4" -> new Clef('C', 4, oct);
			default -> null;
		};
	}

	/** 8va → +12, 8vb → −12, 15ma → +24, 15mb → −24 (true pitch minus written pitch). */
	static Integer shift(String s) {
		return switch (s.toLowerCase(Locale.ROOT).replaceAll("[\\s_\\-]", "")) {
			case "8va", "8" -> 12;
			case "8vb", "8ba" -> -12;
			case "15ma", "15" -> 24;
			case "15mb", "15ba" -> -24;
			default -> null;
		};
	}

	/** "2/4" → {2, 4}; null if the denominator is not a power of two up to 64. */
	static int[] timeSig(String s) {
		String[] p = s.trim().split("/");
		if (p.length != 2) {
			return null;
		}
		try {
			int b = Integer.parseInt(p[0].trim());
			int t = Integer.parseInt(p[1].trim());
			if (b < 1 || b > 64 || t < 1 || t > 64 || Integer.bitCount(t) != 1) {
				return null;
			}
			return new int[] { b, t };
		} catch (NumberFormatException e) {
			return null;
		}
	}
}
