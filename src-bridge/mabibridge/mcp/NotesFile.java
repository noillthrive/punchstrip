package mabibridge.mcp;

import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.io.PrintStream;
import java.nio.ByteBuffer;
import java.nio.CharBuffer;
import java.nio.channels.Channels;
import java.nio.channels.FileChannel;
import java.nio.channels.FileLock;
import java.nio.channels.OverlappingFileLockException;
import java.nio.charset.CharsetDecoder;
import java.nio.charset.CoderResult;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.NoSuchFileException;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.nio.file.attribute.BasicFileAttributes;
import java.nio.file.attribute.FileTime;
import java.util.ArrayList;
import java.util.Collections;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeMap;
import java.util.function.BiFunction;
import java.util.function.Supplier;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonNull;
import com.google.gson.JsonObject;
import com.google.gson.JsonParseException;
import com.google.gson.JsonParser;
import com.google.gson.JsonPrimitive;
import com.google.gson.Strictness;
import com.google.gson.stream.JsonReader;
import com.google.gson.stream.JsonToken;

import mabibridge.engine.EngineException;
import mabibridge.engine.NoteSpec;
import mabibridge.midi.MeasureMap;
import jp.fourthline.mmlTools.MMLEvent;

/**
 * Notes and MML text that a tool reads from a file instead of its arguments: {@code in_json} (+ {@code in_pick}) of
 * {@code score_put_notes} and {@code score_replace_range}, {@code in_mml} of {@code track_import_mml}.
 *
 * <p><b>Accepted note files</b> (the one place that defines them). JSON, UTF-8 with or without a byte order mark at its
 * start (Windows tools write one), one of:</p>
 * <ol>
 * <li>an array of notes: what the inline {@code notes} argument takes;</li>
 * <li>an object with {@code "notes": [...]}: a {@code reference_notes} or {@code score_notes} {@code out_json} file, or
 * the same by hand; {@code "part"}, when given, names the list;</li>
 * <li>an object with {@code "parts": {"melody": [...], "chord1": [...], "chord2": [...], "song": [...]}}: a
 * {@code score_notes} {@code out_json} file with part "all", or the same by hand;</li>
 * <li>an object with {@code "voices": [{"notes": [...]}, ...]}: a {@code reference_voice_draft} {@code out_json} file. Voice
 * numbers count from 1 in the order of the list.</li>
 * </ol>
 * Other members of the object are skipped. A member or a key of a note that is there twice is refused: which of the two
 * counts is anybody's guess. A note is told by its keys:
 * <ul>
 * <li>{@code velocity15} present: a {@code reference_notes} note. Read: track, tick, len, pitch, velocity15 (as vel). Its
 * tick and len are rounded to 6; {@code exact_tick} and {@code exact_len}, when there, are read in their place as long as
 * tick and len are still the rounded src_tick and src_len. In a file whose tick or len was edited the edit counts.</li>
 * <li>{@code sounding_pitch} present (null included): a {@code score_notes} note. Read: tick, len, vel, and the pitch
 * {@code pitch_mode} asks for: "written" = pitch, "sounding" = sounding_pitch. In "sounding" a silent note (sounding
 * pitch null, silent true) has nothing to copy: skipped and counted. {@code role} is not read: what a note is recognised
 * as is found anew in the score it goes to. A note of an instrument without pitch goes to
 * the drum set (27) by its key and is refused for any other target.</li>
 * <li>otherwise an inline note {tick | pos, len, pitch, vel?}; any other key is refused, as inline.</li>
 * </ul>
 *
 * <p>A file that holds notes of more than one reference track, part or voice is refused until {@code in_pick} says which
 * one: a number is a voice in a file of voices, else a reference track. Every note of the file is checked, also those of
 * a part, voice or track that is not picked: one that is no note at all (a value of the wrong kind, no place, no length)
 * refuses the file. What depends on the score (grid, bars, range of the instrument, overlaps) is checked for the picked
 * notes.</p>
 *
 * <p><b>The file is untrusted.</b></p>
 * <ul>
 * <li>Its path goes through {@link ProjectTools#path}, the check of every path that is read ({@code reference_load},
 * {@code project_open}).</li>
 * <li>It is read up to a cap and streamed, never built as one JSON tree. While it is read it is locked against writing
 * (on Windows other programs cannot get past that); a file that is being written, or changed all the same, is refused.</li>
 * <li>Nothing the file says comes back in a reply, an error or the log. A note is turned into numbers when it is read
 * ({@link Raw}), by the rules of the inline argument and at any length the file cap allows; no text of it goes further. An
 * error has a code, the note's index, a fixed sentence, and positions and pitches that were found to be some. A syntax
 * error gives line and column, an unknown key is not named, MML that does not parse is not quoted, and what MabiIcco's
 * parser prints about it is dropped ({@link #unprinted}).</li>
 * </ul>
 */
final class NotesFile {

	/** Largest note file read (bytes). {@value #MAX_NOTES} notes as reference_notes writes them (about 340 bytes each) fit. */
	static final int MAX_BYTES = 32 * 1024 * 1024;
	/** Most notes in one file, all tracks and parts together; for MML, most note, rest and tempo commands in one call. */
	static final int MAX_NOTES = 50_000;
	/** Largest MML text of one call, all files together (bytes): {@value #MAX_NOTES} commands fit. */
	static final int MAX_MML_BYTES = 1024 * 1024;
	/** Deepest nesting of the JSON (the out_json files need 5). */
	static final int MAX_DEPTH = 32;
	/** Overlapping pairs an error lists; tracks named when in_pick is missing. */
	static final int MAX_PAIRS = 5;
	static final int MAX_CHOICES = 40;

	/** {@code in_pick} for a file that holds one list. */
	static final String ONLY = "notes";

	private static final String SHAPES = "받는 모양: 음표 배열, {\"notes\": [...]}, {\"parts\": {\"melody\": [...], ...}}, "
			+ "{\"voices\": [{\"notes\": [...]}, ...]}(reference_notes·score_notes·reference_voice_draft의 out_json 파일 그대로)";

	private static final Set<String> INLINE_KEYS = Set.of("tick", "pos", "len", "pitch", "vel");
	private static final Set<String> SCORE_KEYS = Set.of("tick", "pos", "len", "pitch", "name", "vel", "sounding_pitch",
			"sounding_name", "silent", "role");
	private static final Set<String> REFERENCE_KEYS = Set.of("track", "channel", "pitch", "name", "velocity", "velocity15",
			"tick", "len", "pos", "measure", "src_tick", "src_len", "exact_tick", "exact_len", "drum", "pedal_end", "pedal");
	/** The keys whose values are read. */
	private static final Set<String> KEPT = Set.of("tick", "pos", "len", "pitch", "vel", "velocity15", "sounding_pitch",
			"silent", "track", "drum", "src_tick", "src_len", "exact_tick", "exact_len");

	/** What the value of a key has to be, as an error says it. */
	private static final Map<String, String> WANTED = Map.ofEntries(
			Map.entry("tick", "tick은 0 이상의 정수(MML 틱, 4분음표 = 96)"),
			Map.entry("pos", "pos 형식은 \"마디:박:틱\"(예 \"28:3:48\")"),
			Map.entry("len", "len은 0보다 큰 정수 틱 또는 MML 길이(\"4\", \"8.\", \"4&16\")"),
			Map.entry("pitch", "pitch는 MIDI 번호 0–127 또는 음 이름(\"C4\", \"F#4\", \"Bb3\")"),
			Map.entry("sounding_pitch", "sounding_pitch는 음높이 또는 null"),
			Map.entry("silent", "silent는 true 또는 false"),
			Map.entry("drum", "drum은 true 또는 false"),
			Map.entry("vel", "vel은 0–15 정수"),
			Map.entry("velocity15", "velocity15는 0–15 정수"),
			Map.entry("track", "참조 음표(velocity15가 있는 음)에는 정수 track이 필요함"),
			Map.entry("src_tick", "src_tick은 0 이상의 정수"),
			Map.entry("src_len", "src_len은 0 이상의 정수"),
			Map.entry("exact_tick", "exact_tick은 0 이상의 정수"),
			Map.entry("exact_len", "exact_len은 0보다 큰 정수"));
	private static final int MAX_MIDI = 127;
	/** How far an instrument may sound from the written note, at the most (semitones); more is no pitch. */
	private static final int MAX_SHIFT = 48;
	/** Highest reference track number (a MIDI file has no more). */
	private static final int MAX_TRACK = 65535;

	/**
	 * One note of the file as numbers, null where it does not say. The text of the file ends here: nothing after this can
	 * repeat it.
	 */
	private static final class Raw {
		/** Index in its list. */
		final int index;
		/** The fixed sentence that says what is wrong with it, or null. */
		String problem;
		Integer track;
		Long tick;
		MeasureMap.Position pos;
		Long len;
		Integer pitch;
		Integer vel;
		/** A score_notes note. */
		boolean score;
		Integer sounding;
		boolean silent;
		boolean drum;
		Long srcTick;
		Long srcLen;
		Long exactTick;
		Long exactLen;

		Raw(int index) {
			this.index = index;
		}

		/** The tick, from pos when there is none; null when pos is not a place of this score. */
		Long at(MeasureMap map) {
			if (tick != null || pos == null) {
				return tick;
			}
			try {
				return map.tickOf(pos);
			} catch (IllegalArgumentException e) {
				return null;
			}
		}
	}

	/**
	 * What one part takes from the file.
	 *
	 * @param notes     the notes, each with its index in {@code list} ({@link NoteSpec#atIndex})
	 * @param list      the list they come from, as an error names it: "notes", "parts.chord1", "voices[1].notes", or "" for a
	 *                  bare array
	 * @param from      reference track number, voice number or part name, null when the file does not name it
	 * @param read      notes of that track, voice or part in the file
	 * @param silent    of those, left out because they make no sound (pitch_mode sounding)
	 * @param reference true for notes of a reference_notes or reference_voice_draft file (their pitch is a sounding pitch)
	 */
	record Taken(List<NoteSpec> notes, String list, JsonElement from, int read, int silent, boolean reference) {
		Taken with(List<NoteSpec> converted) {
			return new Taken(converted, list, from, read, silent, reference);
		}
	}

	private final Path path;
	/** List name → notes: {@link #ONLY}, part names, or voice numbers. */
	private final Map<String, List<Raw>> lists = new LinkedHashMap<>();
	private final Map<String, Taken> taken = new LinkedHashMap<>();
	private boolean parts;
	private boolean voices;
	private boolean array;
	private String part;
	private int total;
	private boolean truncated;
	/** Ticks per quarter of the src_tick values, null when the file does not say. */
	private Long resolution;
	private boolean drumSetKeys;
	private boolean gmKeys;

	private NotesFile(Path path) {
		this.path = path;
	}

	/** The file named by {@code in_json}, read and closed; null without it. {@code inline}: the argument it replaces. */
	static NotesFile open(ServerState s, Args a, String inline) {
		if (!a.has("in_json")) {
			if (a.has("in_pick")) {
				throw Args.bad("in_pick은 in_json과 함께 쓴다", "argument", "in_pick");
			}
			if (!a.has(inline)) {
				throw Args.bad(inline + " 또는 in_json이 필요함", "argument", inline);
			}
			return null;
		}
		if (a.has(inline)) {
			throw Args.bad(inline + "와 in_json 중 하나만 줄 것", "arguments", List.of(inline, "in_json"));
		}
		NotesFile f = new NotesFile(ProjectTools.path(s, a.reqString("in_json"), "in_json"));
		f.parse(bytes(f.path, "in_json", MAX_BYTES, MAX_BYTES));
		f.check(s.project().measureMap());
		return f;
	}

	Path path() {
		return path;
	}

	/** Notes in the file, all tracks and parts. */
	int total() {
		return total;
	}

	/** Part name → what it took, in call order. */
	Map<String, Taken> taken() {
		return Collections.unmodifiableMap(taken);
	}

	/** Puts the notes that will really be written (pitches converted) in place of the ones read. */
	void replaceTaken(String target, List<NoteSpec> notes) {
		taken.put(target, taken.get(target).with(notes));
	}

	/** A sentence when the file was itself cut (reference_notes with max and out_json), else null. */
	String truncatedWarning() {
		return !truncated ? null : "in_json_truncated: 파일이 만들어질 때 max로 잘렸음 — " + total
				+ "음만 들어 있음(max·max_notes 없이 out_json을 다시 쓸 것)";
	}

	/** A sentence when the keys of a drum part and the instrument of the target do not belong together, else null. */
	String drumWarning(String part, boolean drumSet) {
		if (drumSetKeys && !drumSet) {
			return "drum_keys: 드럼 초안(드럼 세트 27의 키)을 드럼이 아닌 악기의 " + part + " 파트에 넣음";
		}
		return gmKeys && drumSet ? "drum_keys: 참조 드럼 음의 키를 옮기지 않고 " + part + " 파트에 넣음 — General MIDI 키라면 reference_voice_draft의 "
				+ "드럼 초안을 쓸 것" : null;
	}

	// ------------------------------------------------------------------ choosing and converting

	/**
	 * The notes for score part {@code target}.
	 *
	 * @param pick     reference track number, voice number, part name, {@link #ONLY} or null (the file holds one list)
	 * @param sounding pitch_mode "sounding"
	 * @param drumSet  the target plays the drum set (27), whose keys are the same in both pitch modes
	 * @param map      the bars of the score, for notes that give pos
	 */
	List<NoteSpec> take(JsonElement pick, String target, boolean sounding, boolean drumSet, MeasureMap map) {
		Integer number = null;
		String name = null;
		if (pick != null && !pick.isJsonNull()) {
			if (!pick.isJsonPrimitive() || pick.getAsJsonPrimitive().isBoolean()) {
				throw Args.bad("in_pick은 참조 트랙 번호, 성부 번호 또는 파트 이름", "argument", "in_pick");
			}
			String t = pick.getAsString().trim();
			if (pick.getAsJsonPrimitive().isNumber() || t.matches("\\d{1,9}")) {
				number = Args.toInt(pick, "in_pick");
			} else if (!ONLY.equals(t)) {
				name = t;
			}
		}
		String key = listFor(number, name);
		Integer track = voices ? null : number;
		List<Raw> list = lists.get(key);
		Map<Integer, Integer> tracks = new TreeMap<>();
		int untracked = 0;
		for (Raw r : list) {
			if (r.track == null) {
				untracked++;
			} else {
				tracks.merge(r.track, 1, Integer::sum);
			}
		}
		if (track != null && !tracks.containsKey(track)) {
			throw choose("in_json에 참조 트랙 " + track + "의 음이 없음", tracks, list.size());
		}
		if (track == null && tracks.size() + (untracked > 0 ? 1 : 0) > 1) {
			throw choose("in_json에 참조 트랙이 여럿 — in_pick에 트랙 번호 하나를 줄 것", tracks, list.size());
		}
		List<NoteSpec> out = new ArrayList<>();
		int read = 0;
		int silent = 0;
		boolean reference = voices || !tracks.isEmpty();
		JsonElement from = voices ? new JsonPrimitive(Integer.valueOf(key)) : track != null || reference ? new JsonPrimitive(track != null ? track : tracks.keySet().iterator().next())
				: parts ? new JsonPrimitive(key) : part == null ? null : new JsonPrimitive(part);
		for (Raw r : list) {
			if (track != null && !track.equals(r.track)) {
				continue;
			}
			read++;
			NoteSpec n = spec(key, r, target, sounding, drumSet, map);
			if (n == null) {
				silent++;
			} else {
				out.add(n);
			}
		}
		taken.put(target, new Taken(out, where(key), from, read, silent, reference));
		return out;
	}

	/** The list as an error names it. */
	private String where(String key) {
		return array ? "" : parts ? "parts." + key : voices ? "voices[" + (Integer.parseInt(key) - 1) + "].notes" : ONLY;
	}

	/** The list {@code in_pick} means, or BAD_ARGUMENT naming what there is. */
	private String listFor(Integer number, String name) {
		if (voices && number != null) {
			if (!lists.containsKey(number.toString())) {
				throw choose("in_json에 성부 " + number + "이(가) 없음", null, total);
			}
			return number.toString();
		}
		if (name != null) {
			if (parts ? lists.containsKey(name) : name.equals(part)) {
				return parts ? name : ONLY;
			}
			throw choose("in_json에 파트 " + name + "이(가) 없음", null, total);
		}
		if (!parts && !voices) {
			return ONLY;
		}
		List<String> filled = new ArrayList<>();
		for (Map.Entry<String, List<Raw>> e : lists.entrySet()) {
			if (!e.getValue().isEmpty()) {
				filled.add(e.getKey());
			}
		}
		if (number != null || filled.size() > 1 || lists.isEmpty()) {
			throw choose(voices ? "in_json은 성부로 나뉜 파일 — in_pick에 성부 번호 하나를 줄 것"
					: "in_json은 파트로 나뉜 파일 — in_pick에 파트 이름 하나를 줄 것", null, total);
		}
		return filled.isEmpty() ? lists.keySet().iterator().next() : filled.get(0);
	}

	/** BAD_ARGUMENT with the tracks, voices or parts of the file and their note counts. */
	private EngineException choose(String message, Map<Integer, Integer> tracks, int notes) {
		Map<String, Object> c = new LinkedHashMap<>();
		if (parts || voices) {
			for (Map.Entry<String, List<Raw>> e : lists.entrySet()) {
				if (c.size() == MAX_CHOICES) {
					break;
				}
				c.put(e.getKey(), e.getValue().size());
			}
		} else if (tracks != null && !tracks.isEmpty()) {
			for (Map.Entry<Integer, Integer> e : tracks.entrySet()) {
				if (c.size() == MAX_CHOICES) {
					break;
				}
				c.put(String.valueOf(e.getKey()), e.getValue());
			}
		} else {
			c.put(part == null ? ONLY : part, notes);
		}
		return Args.bad(message + ". 파일에 있는 것과 음 수: choices", "argument", "in_pick", "in_json", path.toString(), "choices", c);
	}

	/** The note as it goes into {@code target}, or null when it makes no sound and sounding pitches are copied. */
	private NoteSpec spec(String key, Raw r, String target, boolean sounding, boolean drumSet, MeasureMap map) {
		Long tick = r.at(map); // of tick and pos the tick holds: in another project the same pos can be another place
		Long len = r.len;
		Integer pitch = r.pitch;
		gmKeys |= r.drum;
		if (r.exactTick != null && r.exactLen != null && rounded(r)) {
			tick = r.exactTick;
			len = r.exactLen;
		}
		if (tick == null) {
			throw bad(key, r, target, "마디 안에 없는 위치", map);
		}
		if (r.score && sounding) {
			if (r.sounding != null) {
				pitch = r.sounding;
			} else if (r.silent) {
				return null;
			} else if (!drumSet) {
				throw bad(key, r, target, "음높이가 없는 악기의 음이라 들리는 음으로 옮길 수 없음(pitch_mode \"written\"이면 적은 음 그대로)", map);
			}
		}
		return new NoteSpec(tick, null, len, pitch, r.vel).atIndex(r.index);
	}

	/** Are tick and len of a reference_notes note still what the tool wrote, src_tick and src_len rounded to 6? */
	private boolean rounded(Raw r) {
		if (resolution == null || resolution < 1 || resolution > Short.MAX_VALUE || r.srcTick == null || r.srcLen == null) {
			return false;
		}
		long tick = MeasureMap.convTick96(r.srcTick, resolution.intValue());
		long len = MeasureMap.convTick96(r.srcTick + r.srcLen, resolution.intValue()) - tick;
		return r.tick == tick && r.len == Math.max(NoteSpec.TICK_UNIT, len);
	}

	// ------------------------------------------------------------------ errors

	/** Details of an engine error that say nothing but numbers, names of the instrument table and the call's own arguments. */
	private static final List<String> SAID = List.of("track", "part", "index", "field", "reason", "between", "range_ticks",
			"sounding_pitch", "sounding_name", "written_pitch", "program", "instrument", "timbre", "sounding", "producible",
			"range_source");

	/** Refuses the file when any of its notes, picked or not, is not a note. */
	private void check(MeasureMap map) {
		for (Map.Entry<String, List<Raw>> e : lists.entrySet()) {
			for (Raw r : e.getValue()) {
				if (r.problem != null) {
					throw bad(e.getKey(), r, null, r.problem, map);
				}
			}
		}
	}

	private EngineException bad(String key, Raw r, String target, String reason, MeasureMap map) {
		Map<String, Object> d = new LinkedHashMap<>();
		if (target != null) {
			d.put("part", target);
		}
		d.put("index", r.index);
		d.put("reason", reason);
		return named(EngineException.BAD_NOTE, "음표 " + r.index + "번(0부터): " + reason, d, where(key), r.index, position(r.at(map), map));
	}

	/** An error of the note {@code list[index]} of the file: where it is there ({@code file_note} "parts.chord1[812]") and in the score. */
	private EngineException named(String code, String message, Map<String, Object> d, String list, int index, String pos) {
		String at = list + "[" + index + "]";
		d.put("in_json", path.toString());
		d.put("file_note", at);
		if (pos != null) {
			d.put("file_note_pos", pos);
			at += ", " + pos;
		}
		return new EngineException(code, message + " — in_json " + at, d);
	}

	/**
	 * An error of the engine about notes of the file, with where the note is in the file. Bodies of notes stay out: of an
	 * overlap the number of pairs is left and, for the first {@value #MAX_PAIRS}, index and position. An error that is not
	 * about a note, or says already where it is, comes back as it is.
	 */
	EngineException locate(EngineException e, MeasureMap map) {
		Taken t = taken.get(String.valueOf(e.details().get("part")));
		if (t == null || e.details().containsKey("file_note")) {
			return e;
		}
		Map<String, Object> d = new LinkedHashMap<>();
		for (String k : SAID) {
			if (e.details().containsKey(k)) {
				d.put(k, e.details().get(k));
			}
		}
		Object index = d.get("index");
		if (e.details().get("pairs") instanceof List<?> l) {
			List<Map<String, Object>> few = new ArrayList<>();
			for (Object o : l.subList(0, Math.min(MAX_PAIRS, l.size()))) {
				Map<String, Object> pair = new LinkedHashMap<>();
				for (String k : new String[] { "a_index", "b_index", "index" }) {
					if (o instanceof Map<?, ?> m && m.get(k) instanceof Integer n) {
						pair.put(k, n);
						pair.put("pos", position(t.notes(), n, map)); // where the later of the two begins
						index = few.isEmpty() ? n : index;
					}
				}
				few.add(pair);
			}
			d.put("pairs_total", l.size());
			d.put("pairs", few);
		}
		return index instanceof Integer n ? named(e.code(), e.getMessage(), d, t.list(), n, position(t.notes(), n, map))
				: new EngineException(e.code(), e.getMessage(), d);
	}

	private static String position(List<NoteSpec> notes, int index, MeasureMap map) {
		for (NoteSpec n : notes) {
			if (n.index() == index) {
				return position(n.tick(), map);
			}
		}
		return null;
	}

	/** "28:3:48", or null when the tick is none a score can have. */
	private static String position(Long tick, MeasureMap map) {
		return tick == null || tick < 0 || tick >= MMLEvent.MAX_TICK ? null : map.position(tick).toString();
	}

	/** PARSE_FAILED: not JSON, or JSON that holds no notes. Says where, never what. */
	private EngineException failed(String what, Integer line, Integer column) {
		Map<String, Object> d = new LinkedHashMap<>();
		d.put("path", path.toString());
		if (line != null) {
			d.put("line", line);
			d.put("column", column);
		}
		return new EngineException(EngineException.PARSE_FAILED, "in_json: " + what + (line == null ? "" : " (" + line + "줄 " + column
				+ "번째 글자)") + ". " + SHAPES, d);
	}

	private static final Pattern AT = Pattern.compile("at line (\\d{1,9}) column (\\d{1,9})");

	/** The library's message quotes names of the file (its "path"): only line and column are taken from it. */
	private EngineException notJson(Exception e) {
		for (Throwable t = e; t != null; t = t.getCause()) {
			String text = String.valueOf(t.getMessage());
			Matcher m = AT.matcher(text);
			if (m.find()) {
				return failed(text.startsWith("Nesting limit") ? "JSON이 너무 깊이 겹침(한도 " + MAX_DEPTH + "겹)" : "JSON이 아님",
						Integer.valueOf(m.group(1)), Integer.valueOf(m.group(2)));
			}
		}
		return failed("JSON이 아님", null, null);
	}

	private static EngineException tooMuch(String arg, Path path, String what, String key, int limit) {
		Map<String, Object> d = new LinkedHashMap<>();
		d.put("path", path.toString());
		d.put(key, limit);
		return new EngineException(EngineException.BAD_ARGUMENT, arg + ": " + what, d);
	}

	// ------------------------------------------------------------------ reading

	/** What tells one state of a file from the next. Windows gives no key; there the time of creation stands in for it. */
	private record Seen(long size, FileTime modified, FileTime created, Object key) {
		static Seen of(Path p) throws IOException {
			BasicFileAttributes a = Files.readAttributes(p, BasicFileAttributes.class);
			return new Seen(a.size(), a.lastModifiedTime(), a.creationTime(), a.fileKey());
		}
	}

	/** Every file is read through this, so that a test can change the file while it is read. */
	static BiFunction<Path, InputStream, InputStream> reading = (path, in) -> in;

	/**
	 * The file's bytes; refused above {@code left} (what remains of {@code max}) without reading further.
	 *
	 * <p>Half of an old text and half of a new one can still be a valid one, so nobody may write the file while it is read: a
	 * shared lock on all of it, any later length included, makes Windows refuse the writes of every other handle. What a
	 * lock does not stop (cutting the file off, putting another one in its place) shows in {@link Seen}.</p>
	 */
	private static byte[] bytes(Path path, String arg, int left, int max) {
		byte[] b;
		Seen before;
		try (FileChannel c = FileChannel.open(path, StandardOpenOption.READ); FileLock lock = c.tryLock(0, Long.MAX_VALUE, true)) {
			if (lock == null) {
				throw new OverlappingFileLockException(); // this is how the lock of another handle of this program shows
			}
			before = Seen.of(path);
			b = reading.apply(path, Channels.newInputStream(c)).readNBytes(left + 1);
		} catch (OverlappingFileLockException e) {
			throw new EngineException(EngineException.IO_ERROR, arg + " 파일을 다른 프로그램이 쓰는 중 — 다 쓰인 뒤에 다시 부를 것",
					Map.of("path", path.toString(), "locked", true));
		} catch (NoSuchFileException e) {
			throw new EngineException(EngineException.FILE_NOT_FOUND, arg + " 파일이 없음: " + path, Map.of("path", path.toString()));
		} catch (IOException e) {
			throw new EngineException(EngineException.IO_ERROR, arg + " 파일을 읽을 수 없음: " + path, Map.of("path", path.toString()));
		}
		if (b.length > left) {
			throw tooMuch(arg, path, "파일이 너무 큼(한도 " + max + "바이트)", "max_bytes", max);
		}
		Seen after;
		try {
			after = Seen.of(path);
		} catch (IOException e) {
			after = null;
		}
		if (!before.equals(after) || b.length != before.size()) {
			throw new EngineException(EngineException.IO_ERROR, arg + " 파일이 읽는 동안 바뀜 — 다 쓰인 뒤에 다시 부를 것",
					Map.of("path", path.toString(), "changed", true));
		}
		return b;
	}

	/** {@code at} + 3 when there is a UTF-8 byte order mark (Windows tools write one at the start of a text), else {@code at}. */
	private static int bom(byte[] b, int at) {
		return b.length >= at + 3 && b[at] == (byte) 0xEF && b[at + 1] == (byte) 0xBB && b[at + 2] == (byte) 0xBF ? at + 3 : at;
	}

	/** Offset of the first byte that is not UTF-8, or -1. */
	private static int notUtf8(byte[] b) {
		CharsetDecoder d = StandardCharsets.UTF_8.newDecoder();
		ByteBuffer in = ByteBuffer.wrap(b);
		CharBuffer out = CharBuffer.allocate(8192);
		while (true) {
			CoderResult c = d.decode(in, out, true);
			if (c.isError()) {
				return in.position();
			}
			if (c.isUnderflow()) {
				return -1;
			}
			out.clear();
		}
	}

	private void parse(byte[] b) {
		int bad = notUtf8(b);
		if (bad >= 0) {
			throw failed("UTF-8 글이 아님(" + bad + "번째 바이트)", null, null);
		}
		int skip = bom(b, 0);
		if (bom(b, skip) > skip) {
			throw failed("파일 앞의 BOM은 하나만 받음", null, null); // the reader would skip a second one
		}
		JsonReader r = new JsonReader(new InputStreamReader(new ByteArrayInputStream(b, skip, b.length - skip),
				StandardCharsets.UTF_8));
		r.setStrictness(Strictness.STRICT);
		r.setNestingLimit(MAX_DEPTH);
		try {
			document(r);
			if (r.peek() != JsonToken.END_DOCUMENT) {
				throw failed("JSON 값 뒤에 남은 글자가 있음", null, null);
			}
		} catch (IOException | JsonParseException | IllegalStateException | NumberFormatException e) {
			throw notJson(e);
		}
	}

	/** The members of the file that are read. */
	private static final Set<String> HEAD = Set.of(ONLY, "parts", "voices", "mode", "resolution", "part", "truncated");

	private void document(JsonReader r) throws IOException {
		if (r.peek() == JsonToken.BEGIN_ARRAY) {
			array = true;
			lists.put(ONLY, list(r));
			return;
		}
		if (r.peek() != JsonToken.BEGIN_OBJECT) {
			throw failed("음표 파일이 아님", null, null);
		}
		boolean notes = false;
		Set<String> seen = new HashSet<>();
		r.beginObject();
		while (r.hasNext()) {
			String k = r.nextName();
			if (HEAD.contains(k) && !seen.add(k)) {
				throw failed(k + "이(가) 두 번 있음", null, null);
			}
			switch (k) {
			case ONLY -> {
				if (r.peek() != JsonToken.BEGIN_ARRAY) {
					throw failed("notes는 음표 배열 하나여야 함", null, null);
				}
				notes = true;
				lists.put(ONLY, list(r));
			}
			case "parts" -> {
				if (r.peek() != JsonToken.BEGIN_OBJECT) {
					throw failed("parts는 파트 이름 → 음표 배열인 객체 하나여야 함", null, null);
				}
				parts = true;
				parts(r);
			}
			case "voices" -> {
				if (r.peek() != JsonToken.BEGIN_ARRAY) {
					throw failed("voices는 {\"notes\": [...]} 배열 하나여야 함", null, null);
				}
				voices = true;
				voices(r);
			}
			case "mode" -> drumSetKeys = r.peek() == JsonToken.STRING ? r.nextString().equals("drum") : skip(r) != null;
			case "resolution" -> resolution = r.peek() == JsonToken.NUMBER ? count(r) : skipped(r);
			case "part" -> {
				String p = r.peek() == JsonToken.STRING ? r.nextString() : skip(r);
				part = p != null && List.of(ScoreTools.PARTS).contains(p) ? p : null;
			}
			case "truncated" -> truncated = r.peek() == JsonToken.BOOLEAN ? r.nextBoolean() : skip(r) != null;
			default -> r.skipValue();
			}
		}
		r.endObject();
		int kinds = (notes ? 1 : 0) + (parts ? 1 : 0) + (voices ? 1 : 0);
		if (kinds != 1) {
			throw failed(kinds > 1 ? "notes·parts·voices 중 둘 이상이 함께 있음" : "notes도 parts도 voices도 없음", null, null);
		}
	}

	private void voices(JsonReader r) throws IOException {
		r.beginArray();
		while (r.hasNext()) {
			String number = String.valueOf(lists.size() + 1);
			if (lists.size() == MAX_CHOICES) {
				throw failed("voices가 너무 많음(" + MAX_CHOICES + "개까지)", null, null);
			}
			if (r.peek() != JsonToken.BEGIN_OBJECT) {
				throw failed("voices 안은 {\"notes\": [...]} 객체여야 함", null, null);
			}
			r.beginObject();
			while (r.hasNext()) {
				if (!ONLY.equals(r.nextName())) {
					r.skipValue();
				} else if (lists.containsKey(number) || r.peek() != JsonToken.BEGIN_ARRAY) {
					throw failed("voices[" + (lists.size()) + "]의 notes는 음표 배열 하나여야 함", null, null);
				} else {
					lists.put(number, list(r));
				}
			}
			r.endObject();
			if (!lists.containsKey(number)) {
				throw failed("voices[" + lists.size() + "]에 notes가 없음", null, null);
			}
		}
		r.endArray();
	}

	private void parts(JsonReader r) throws IOException {
		r.beginObject();
		while (r.hasNext()) {
			String k = r.nextName();
			if (!List.of(ScoreTools.PARTS).contains(k) || lists.containsKey(k) || r.peek() != JsonToken.BEGIN_ARRAY) {
				throw failed("parts 안은 " + String.join("·", ScoreTools.PARTS) + "마다 음표 배열 하나여야 함", null, null);
			}
			lists.put(k, list(r));
		}
		r.endObject();
	}

	private static String skip(JsonReader r) throws IOException {
		r.skipValue();
		return null;
	}

	private static Long skipped(JsonReader r) throws IOException {
		r.skipValue();
		return null;
	}

	/** A whole number of the file's head. */
	private static Long count(JsonReader r) throws IOException {
		String n = r.nextString();
		return n.matches("\\d{1,9}") ? Long.valueOf(n) : null;
	}

	private List<Raw> list(JsonReader r) throws IOException {
		List<Raw> l = new ArrayList<>();
		r.beginArray();
		while (r.hasNext()) {
			if (++total > MAX_NOTES) {
				throw tooMuch("in_json", path, "음표가 너무 많음(한 파일에 모든 트랙·파트를 합쳐 " + MAX_NOTES + "개까지)", "max_notes", MAX_NOTES);
			}
			l.add(note(r, l.size()));
		}
		r.endArray();
		return l;
	}

	/** One note, turned into numbers. What is wrong with it is said by {@link #check}, when the whole file has been read. */
	private Raw note(JsonReader r, int index) throws IOException {
		Raw n = new Raw(index);
		if (r.peek() != JsonToken.BEGIN_OBJECT) {
			r.skipValue();
			n.problem = "음표는 객체 {tick 또는 pos, len, pitch, vel?}여야 함";
			return n;
		}
		JsonObject o = new JsonObject();
		Set<String> seen = new HashSet<>();
		boolean inlineOnly = true;
		boolean scoreOnly = true;
		boolean referenceOnly = true;
		boolean twice = false;
		r.beginObject();
		while (r.hasNext()) {
			String k = r.nextName();
			boolean inline = INLINE_KEYS.contains(k);
			boolean score = SCORE_KEYS.contains(k);
			boolean reference = REFERENCE_KEYS.contains(k);
			inlineOnly &= inline;
			scoreOnly &= score;
			referenceOnly &= reference;
			twice |= (inline || score || reference) && !seen.add(k); // any other key is refused as it is
			if (!KEPT.contains(k)) {
				r.skipValue();
				continue;
			}
			switch (r.peek()) {
			case NULL -> {
				r.nextNull();
				o.add(k, JsonNull.INSTANCE);
			}
			case STRING, NUMBER, BOOLEAN -> o.add(k, JsonParser.parseReader(r)); // one plain value, as the inline argument has it
			default -> {
				r.skipValue();
				o.add(k, new JsonArray()); // refused by the same check as inline
			}
			}
		}
		r.endObject();
		boolean reference = o.has("velocity15");
		boolean score = !reference && o.has("sounding_pitch");
		String wrong = read(n, o, reference, score);
		if (twice) {
			n.problem = "음표에 같은 키가 두 번 있음";
		} else if (!(reference ? referenceOnly : score ? scoreOnly : inlineOnly)) {
			n.problem = "음표에 모르는 키가 있음(쓸 수 있는 키: " + String.join(", ", new java.util.TreeSet<>(reference ? REFERENCE_KEYS
					: score ? SCORE_KEYS : INLINE_KEYS)) + ")";
		} else if (wrong != null) {
			n.problem = WANTED.get(wrong);
		} else if (n.tick == null && (reference || n.pos == null)) {
			n.problem = reference ? WANTED.get("tick") : "tick 또는 pos가 필요함";
		} else if (!reference && !score && n.tick != null && n.pos != null) {
			n.problem = "tick과 pos 중 하나만 줘야 함";
		}
		return n;
	}

	private static final Pattern POS = Pattern.compile("\\s*(\\d+)\\s*:\\s*(\\d+)\\s*:\\s*(\\d+)\\s*");

	/**
	 * The values as numbers, by the functions that read the inline argument: what is a length, a pitch or a number there is
	 * one here.
	 *
	 * @return the first key whose value is not what {@link #WANTED} says, or null
	 */
	private static String read(Raw n, JsonObject o, boolean reference, boolean score) {
		String k = null;
		try {
			n.tick = whole(o, k = "tick", 0);
			JsonElement pos = o.get(k = "pos");
			if (pos != null && !pos.isJsonNull()) {
				Matcher m = POS.matcher(pos.isJsonPrimitive() && pos.getAsJsonPrimitive().isString() ? pos.getAsString() : "");
				wanted(m.matches());
				n.pos = new MeasureMap.Position(Integer.parseInt(m.group(1)), Integer.parseInt(m.group(2)), Long.parseLong(m.group(3)));
			}
			n.len = NoteSpec.parseLen(Args.numberOrString(o.get(k = "len"), n.index, "", k), n.index);
			wanted(n.len > 0);
			n.pitch = NoteSpec.parsePitch(Args.numberOrString(o.get(k = "pitch"), n.index, "", k), n.index);
			wanted(n.pitch >= 0 && n.pitch <= MAX_MIDI);
			Long vel = whole(o, k = reference ? "velocity15" : "vel", 0);
			wanted(vel == null || vel <= 15);
			n.vel = vel == null ? null : vel.intValue();
			if (score) {
				n.score = true;
				JsonElement sounding = o.get(k = "sounding_pitch");
				if (!sounding.isJsonNull()) {
					n.sounding = NoteSpec.parsePitch(Args.numberOrString(sounding, n.index, "", k), n.index);
					wanted(n.sounding >= -MAX_SHIFT && n.sounding <= MAX_MIDI + MAX_SHIFT);
				}
				n.silent = flag(o, k = "silent");
			}
			if (reference) {
				Long track = whole(o, k = "track", 0);
				wanted(track != null && track <= MAX_TRACK);
				n.track = track.intValue();
				n.drum = flag(o, k = "drum");
				n.srcTick = whole(o, k = "src_tick", 0);
				n.srcLen = whole(o, k = "src_len", 0);
				n.exactTick = whole(o, k = "exact_tick", 0);
				n.exactLen = whole(o, k = "exact_len", 1);
			}
			return null;
		} catch (EngineException | IllegalArgumentException | ArithmeticException e) {
			return k; // the message of e quotes the value
		}
	}

	/** A whole number of at least {@code min}, or null when there is none. */
	private static Long whole(JsonObject o, String k, long min) {
		if (!o.has(k) || o.get(k).isJsonNull()) {
			return null;
		}
		long v = Args.toLong(o.get(k), k);
		wanted(v >= min);
		return v;
	}

	/** false when the key is not there. */
	private static boolean flag(JsonObject o, String k) {
		if (!o.has(k)) {
			return false;
		}
		wanted(o.get(k).isJsonPrimitive() && o.getAsJsonPrimitive(k).isBoolean());
		return o.get(k).getAsBoolean();
	}

	private static void wanted(boolean so) {
		if (!so) {
			throw new IllegalArgumentException();
		}
	}

	// ------------------------------------------------------------------ MML

	/** The MML texts named by {@code in_mml} (one path, or paths in sheet order), one per file; null without it. */
	static List<String> mml(ServerState s, Args a) {
		if (!a.has("in_mml")) {
			return null;
		}
		for (String k : new String[] { "mml", "sheets" }) {
			if (a.has(k)) {
				throw Args.bad(k + "와 in_mml 중 하나만 줄 것", "arguments", List.of(k, "in_mml"));
			}
		}
		JsonElement e = a.raw("in_mml");
		List<JsonElement> given = e.isJsonArray() ? e.getAsJsonArray().asList() : List.of(e);
		List<String> out = new ArrayList<>();
		int left = MAX_MML_BYTES;
		int commands = 0;
		for (JsonElement g : given) {
			if (!g.isJsonPrimitive() || !g.getAsJsonPrimitive().isString() || g.getAsString().isBlank()) {
				throw Args.bad("in_mml은 파일 경로 또는 경로 배열", "argument", "in_mml");
			}
			Path p = ProjectTools.path(s, g.getAsString(), "in_mml");
			byte[] b = bytes(p, "in_mml", left, MAX_MML_BYTES);
			left -= b.length;
			int bad = notUtf8(b);
			if (bad >= 0) {
				throw new EngineException(EngineException.PARSE_FAILED, "in_mml: UTF-8 글이 아님(" + bad + "번째 바이트)",
						Map.of("path", p.toString(), "byte", bad));
			}
			int skip = bom(b, 0);
			String t = new String(b, skip, b.length - skip, StandardCharsets.UTF_8);
			for (int i = 0; i < t.length(); i++) {
				char c = Character.toLowerCase(t.charAt(i));
				if ((c >= 'a' && c <= 'g') || c == 'n' || c == 'r' || c == 't') {
					commands++;
				}
			}
			if (commands > MAX_NOTES) {
				throw tooMuch("in_mml", p, "음·쉼표·템포 명령이 너무 많음(한 번에 " + MAX_NOTES + "개까지)", "max_notes", MAX_NOTES);
			}
			out.add(t);
		}
		if (out.isEmpty()) {
			throw Args.bad("in_mml이 비어 있음", "argument", "in_mml");
		}
		return out;
	}

	/**
	 * An error about MML that came from a file, without the text: of its details, numbers stay and the strings of
	 * {@link #NAMES} (the start of the text, what follows it and the characters around a bad one are quotes).
	 */
	static EngineException unquoted(EngineException e) {
		String message = e.getMessage();
		if (e.details().get("bad_chars") instanceof List<?> l && !l.isEmpty()) {
			message = "MML에 쓸 수 없는 글자가 있음 " + unquoted(l.get(0)) + "(공백을 뺀 순서)";
		}
		Map<String, Object> d = new LinkedHashMap<>();
		((Map<?, ?>) unquoted(e.details())).forEach((k, v) -> d.put(String.valueOf(k), v));
		return d.equals(e.details()) ? e : new EngineException(e.code(), "in_mml: " + message, d);
	}

	/** Details of an MML import whose strings come from the call or the instrument table, not from the text. */
	private static final Set<String> NAMES = Set.of("part", "argument", "type", "path", "rank", "song_rule");

	private static Object unquoted(Object v) {
		if (v instanceof Map<?, ?> m) {
			Map<Object, Object> o = new LinkedHashMap<>();
			m.forEach((k, x) -> {
				if (NAMES.contains(k) || !(x instanceof String)) {
					o.put(k, NAMES.contains(k) ? x : unquoted(x));
				}
			});
			return o;
		}
		if (v instanceof List<?> l) {
			List<Object> o = new ArrayList<>();
			for (Object x : l) {
				if (!(x instanceof String)) {
					o.add(unquoted(x));
				}
			}
			return o;
		}
		return v instanceof Number || v instanceof Boolean ? v : null;
	}

	/**
	 * Does {@code work} without the prints of this thread: MabiIcco's parser writes each token it skips to System.err, which
	 * is the bridge's log. Other threads print as before.
	 */
	static synchronized <T> T unprinted(Supplier<T> work) {
		PrintStream err = System.err;
		PrintStream out = System.out;
		Thread me = Thread.currentThread();
		System.setErr(withoutThread(err, me));
		System.setOut(withoutThread(out, me));
		try {
			return work.get();
		} finally {
			System.setErr(err);
			System.setOut(out);
		}
	}

	private static PrintStream withoutThread(PrintStream to, Thread silent) {
		return new PrintStream(new OutputStream() {
			@Override
			public void write(int b) {
				if (Thread.currentThread() != silent) {
					to.write(b);
				}
			}

			@Override
			public void write(byte[] b, int off, int len) {
				if (Thread.currentThread() != silent) {
					to.write(b, off, len);
				}
			}

			@Override
			public void flush() {
				to.flush();
			}
		}, true, StandardCharsets.UTF_8);
	}
}
