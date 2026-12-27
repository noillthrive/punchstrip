package mabibridge.mcp;

import static mabibridge.mcp.McpTestCalls.arr;
import static mabibridge.mcp.McpTestCalls.note;
import static mabibridge.mcp.McpTestCalls.obj;
import static org.junit.Assert.assertArrayEquals;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;
import java.util.TreeSet;

import org.junit.Before;
import org.junit.Test;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;

/**
 * Every tool that writes notes keeps what score_finalize made and the character limits of the rank it is given. The table
 * below names every registered tool, so a new one fails here until somebody has said on which side it stands and, for a
 * writing tool, how it is refused.
 */
public class WritingToolsGuardTest {

	/**
	 * How one writing tool can break a finished score: calls that touch the signature, move the common end, and make a
	 * part too long for the lowest rank. A list may be empty only with the reason why the tool cannot do it.
	 */
	private record Writer(List<JsonObject> signature, List<JsonObject> end, List<JsonObject> limit, String cannot) {}

	private static final Map<String, Writer> WRITERS = new TreeMap<>();
	private static final Map<String, String> OTHERS = new TreeMap<>();

	private static void other(String why, String... tools) {
		for (String t : tools) {
			OTHERS.put(t, why);
		}
	}

	private static JsonArray many(int from, int n) {
		JsonArray a = new JsonArray();
		for (int i = 0; i < n; i++) {
			a.add(note(from + i * 24L, 24, 60 + i % 5, 8 + i % 3));
		}
		return a;
	}

	/** Bars of the finished score of {@link #finished()}: 1 signature, 2 to 27 body; the common end is 27:2:0 (tick 10080). */
	private static final int FREE = 20 * 384;
	private static final int END = 10080;

	static {
		WRITERS.put("score_put_notes", new Writer(
				List.of(obj("track", 2, "part", "chord1", "notes", arr(note(0, 24, 60))), obj("track", 3, "part", "chord2", "notes", arr(note(96, 24, 48)))),
				List.of(obj("track", 2, "part", "chord1", "notes", arr(note(END, 96, 60))),
						obj("track", 1, "part", "chord1", "notes", arr(note(END - 48, 96, 60)))),
				List.of(obj("track", 2, "part", "melody", "notes", many(FREE, 48))), null));
		WRITERS.put("score_delete_notes", new Writer(
				List.of(obj("track", 2, "part", "melody", "from_measure", 1, "to_measure", 1), obj("track", 2, "part", "melody", "ticks", arr(24))),
				List.of(obj("track", 1, "part", "melody", "from_measure", 20, "to_measure", 30),
						obj("track", 2, "part", "melody", "from_measure", 20, "to_measure", 30)), // only the padding is there
				List.of(), "taking a note out writes a rest in its place, which is never longer"));
		WRITERS.put("score_replace_range", new Writer(
				List.of(obj("track", 1, "from_measure", 1, "to_measure", 2, "parts", obj("melody", arr(note(384, 96, 60)))),
						obj("track", 2, "from_measure", 1, "to_measure", 1, "parts", obj("chord1", arr(note(48, 24, 60))))),
				List.of(obj("track", 1, "from_measure", 27, "to_measure", 27, "parts", obj("melody", arr())),
						obj("track", 2, "from_measure", 26, "to_measure", 28, "parts", obj("melody", arr(note(END, 192, 60))))),
				List.of(obj("track", 2, "from_measure", 20, "to_measure", 24, "parts", obj("melody", many(FREE, 48)))), null));
		WRITERS.put("score_copy_range", new Writer(
				List.of(obj("from_measure", 2, "to_measure", 2, "dest_measure", 1), obj("from_measure", 2, "to_measure", 2, "dest_measure", 1,
						"tracks", arr(2), "mode", "merge")),
				List.of(obj("from_measure", 2, "to_measure", 3, "dest_measure", 27), obj("from_measure", 5, "to_measure", 5, "dest_measure", 27, "tracks",
						arr(1))),
				List.of(obj("from_measure", 2, "to_measure", 5, "dest_measure", 20, "tracks", arr(2))), null));
		WRITERS.put("score_edit_notes", new Writer(
				List.of(obj("track", 2, "part", "melody", "edits", arr(obj("pos", "1:1:0", "set", obj("vel", 3))))),
				List.of(obj("track", 1, "part", "melody", "edits", arr(obj("pos", "26:4:48", "set", obj("len", 192))))),
				List.of(obj("track", 2, "part", "melody", "edits", arr(split("2:1:0"), split("2:1:24"), split("2:1:48")))), null));
		WRITERS.put("score_transform", new Writer(
				List.of(obj("track", 2, "op", "velocity_offset", "params", obj("delta", -2)), // no filter: the call that used to pass
						obj("track", 2, "op", "velocity_offset", "params", obj("delta", -2), "to_measure", 1),
						obj("track", 2, "op", "pitch_set", "params", obj("pitch", 60), "vel_min", 1)),
				List.of(obj("track", 1, "op", "length_scale", "params", obj("ratio", 0.5), "from_measure", 2),
						obj("track", 2, "op", "drop_below_vel", "params", obj("v", 0))),
				List.of(obj("track", 2, "op", "length_scale", "params", obj("ratio", 0.5), "from_measure", 2)), null));
		WRITERS.put("score_merge_tracks", new Writer(
				List.of(obj("tracks", arr(2, 4), "max_len_ticks", 60)), // cuts the long last note of the signature
				// without the padding note of track 4, which would still hold the common end
				List.of(obj("tracks", arr(1, 4), "strategy", "priority", "order", arr(arr(1, "melody")), "max_len_ticks", 132)),
				List.of(obj("tracks", arr(2, 3))), null));
		WRITERS.put("track_import_mml", new Writer(
				List.of(obj("mml", "MML@cdef,,;", "program", 0)),
				List.of(obj("mml", "MML@" + "r1".repeat(30) + "c,,;", "program", 0)),
				List.of(obj("mml", "MML@r1" + "v8c64v9d64v10e64".repeat(80) + ",,;", "program", 0), // itself too long
						obj("mml", "MML@r1" + tempoText(16) + "c,,;", "program", 0, "insert_at", 1)), null)); // makes track 2 too long
		WRITERS.put("project_set_tempos", new Writer(List.of(), List.of(), List.of(obj("tempos", tempos(16))),
				"every note stays at its tick, but the tempo commands stand in the MML of every track"));
		WRITERS.put("track_set", new Writer(
				List.of(obj("track", 2, "program", 21), obj("track", 2, "program", 27, "name", "x")), // the signature is written for the instrument
				List.of(), List.of(obj("track", 2, "program", 121, "change_finalized", true)), // the parts of a voice have the lower limits
				"no note moves, so the common end stays"));
		String keeps = "moves or lengthens notes only where neither the signature nor the last note is";
		WRITERS.put("score_swap_parts", new Writer(List.of(), List.of(), List.of(),
				"changes no note; an overflow in one part is what makes room in another, so it is reported (rank_over)"));
		WRITERS.put("score_pack_parts", new Writer(List.of(), List.of(), List.of(), keeps + ", and never lets an overflow grow"));
		WRITERS.put("score_close_gaps", new Writer(List.of(), List.of(), List.of(obj("track", 5, "skip_parts_that_grow", false)),
				keeps + "; without that flag a part that would grow stays as it is"));

		other("reads", "project_info", "instruments", "snapshot_list", "snapshot", "track_list", "score_notes", "score_mml", "score_stats", "score_audit",
				"score_diff", "score_profile", "score_fit_suggest", "compare", "compare_suggest_mapping", "render_wav", "project_save_as",
				"reference_info", "reference_notes", "reference_chords", "reference_voice_draft");
		other("writes other files or the reference, not the open score", "score_split_sheets", "omr_pdf", "reference_load", "reference_regrid",
				"reference_cleanup", "compare_set_mapping");
		other("puts another score in place of the open one", "project_new", "project_open", "restore");
		other("makes the signature and the padding, with its own check of the limits", "score_finalize");
		other("changes settings or meter; every note stays at its tick, no MML gets longer", "project_set", "project_set_time_signatures", "track_add");
		other("takes a whole track away; the padding of the others still ends together", "track_delete");
	}

	private static JsonArray tempos(int n) {
		JsonArray a = new JsonArray();
		for (int i = 0; i < n; i++) {
			a.add(obj("tick", i * 384L, "bpm", 120 + i));
		}
		return a;
	}

	/** One tempo change in every bar. */
	private static String tempoText(int n) {
		StringBuilder s = new StringBuilder();
		for (int i = 0; i < n; i++) {
			s.append("t").append(121 + i).append("r1");
		}
		return s.toString();
	}

	/** Every tool that writes notes or what stands between them in the MML. */
	static java.util.Set<String> writers() {
		return WRITERS.keySet();
	}

	private static JsonObject split(String pos) {
		return obj("pos", pos, "split", arr(obj("len", 6), obj("len", 6, "vel", 3), obj("len", 6, "vel", 14)));
	}

	private McpTestCalls m;

	@Before
	public void setUp() throws Exception {
		m = new McpTestCalls("guard", false);
	}

	/**
	 * Tracks 1 (makes the common end), 2 (nearly full for the lowest rank), 3 and 4 (short), 5 (small rests that cost
	 * characters to close), all of one instrument, finished for the lowest rank.
	 */
	private void finished() {
		m.ok("project_new", obj("title", "t", "tempo", 120));
		for (String n : new String[] { "lead", "full", "more", "short", "rests" }) {
			m.ok("track_add", obj("name", n, "program", 0));
		}
		m.put(1, "melody", note(0, 96, 60, 12), note(1536, 96, 62, 12), note(END - 528, 144, 64, 12));
		m.fill(2, "melody", 0, melodyLimit() - 45, new int[] { 60, 67, 62 });
		m.fill(3, "melody", 0, 120, new int[] { 61, 65, 63 });
		m.put(4, "melody", note(0, 96, 72, 12));
		JsonObject[] rests = new JsonObject[60];
		for (int i = 0; i < rests.length; i++) {
			rests[i] = note(i * 102L, 96, 60, 10);
		}
		m.put(5, "melody", rests);
		JsonObject f = m.ok("score_finalize", obj("rank", LOWEST));
		assertEquals(f.toString(), "added", f.getAsJsonObject("signature").get("status").getAsString());
		assertEquals(END, f.getAsJsonObject("padding").get("end_tick").getAsInt());
		assertTrue(m.ok("score_stats", obj("track", 2, "rank", LOWEST)).getAsJsonObject("rank_limits").get("fits").getAsBoolean());
	}

	private static final String LOWEST = "Practice";

	private int melodyLimit() {
		return melodyLimitOf(2);
	}

	private int melodyLimitOf(int track) {
		return m.ok("score_stats", obj("track", track, "rank", LOWEST)).getAsJsonObject("rank_limits").getAsJsonObject("parts").getAsJsonObject("melody")
				.get("limit").getAsInt();
	}

	private static JsonObject with(JsonObject args, String key, Object value) {
		JsonObject c = args.deepCopy();
		obj(key, value).entrySet().forEach(e -> c.add(e.getKey(), e.getValue()));
		return c;
	}

	private int snapshots() {
		return m.ok("snapshot_list", obj()).toString().split("\"id\"").length;
	}

	/** The call is refused, as a trial too, and nothing at all has changed: score, settings, snapshots, snapshot files. */
	private void refused(String tool, JsonObject args, String code) {
		byte[] before = m.state.project().state();
		boolean dirty = m.state.project().dirty();
		int list = snapshots();
		int files = m.state.engine().snapshots().dir().toFile().list() == null ? 0 : m.state.engine().snapshots().dir().toFile().list().length;
		boolean dry = m.tools.get(tool).propertyNames().contains("dry_run");
		for (JsonObject a : dry ? List.of(with(args, "dry_run", false), with(args, "dry_run", true)) : List.of(args)) {
			JsonObject e = m.err(tool, a, code);
			if (code.equals("FINALIZED")) {
				assertTrue(e.toString(), e.get("message").getAsString().contains("score_finalize"));
			}
			assertArrayEquals(tool + a, before, m.state.project().state());
			assertEquals(dirty, m.state.project().dirty());
			assertEquals(tool + " left a snapshot of a refused call", list, snapshots());
			String[] now = m.state.engine().snapshots().dir().toFile().list();
			assertEquals(tool + " left a file of a refused call", files, now == null ? 0 : now.length);
		}
	}

	@Test
	public void everyRegisteredToolIsOnOneSide() {
		TreeSet<String> named = new TreeSet<>(WRITERS.keySet());
		named.addAll(OTHERS.keySet());
		TreeSet<String> registered = new TreeSet<>();
		m.tools.tools().forEach(t -> registered.add(t.name()));
		assertEquals("a new tool must say here whether it writes notes", registered, named);
		TreeSet<String> both = new TreeSet<>(WRITERS.keySet());
		both.retainAll(OTHERS.keySet());
		assertTrue(both.toString(), both.isEmpty());
		WRITERS.forEach((tool, w) -> {
			assertTrue(tool + " takes the rank its limits are checked for", m.tools.get(tool).propertyNames().contains("rank"));
			boolean all = !w.signature().isEmpty() && !w.end().isEmpty() && !w.limit().isEmpty();
			assertTrue(tool + ": a case for each refusal, or why it cannot happen", all || w.cannot() != null);
			boolean finalized = !w.signature().isEmpty() || !w.end().isEmpty();
			assertEquals(tool, finalized, m.tools.get(tool).propertyNames().contains("change_finalized"));
			String text = m.tools.get(tool).description();
			assertEquals(tool + " says that it refuses FINALIZED", finalized, text.contains("FINALIZED"));
			assertEquals(tool + " says that it refuses OVER_LIMIT", !w.limit().isEmpty(), text.contains("OVER_LIMIT"));
		});
	}

	@Test
	public void noWritingToolTouchesWhatFinalizeMade() {
		finished();
		WRITERS.forEach((tool, w) -> {
			w.signature().forEach(a -> refused(tool, a, "FINALIZED"));
			w.end().forEach(a -> refused(tool, a, "FINALIZED"));
		});
	}

	@Test
	public void onPurposeEveryOneOfThemDoes() {
		WRITERS.forEach((tool, w) -> {
			List<JsonObject> all = new ArrayList<>(w.signature());
			all.addAll(w.end());
			for (JsonObject a : all) {
				finished();
				byte[] before = m.state.project().state();
				m.ok(tool, with(a, "change_finalized", true));
				assertFalse(tool + a, java.util.Arrays.equals(before, m.state.project().state()));
			}
		});
	}

	@Test
	public void everyWritingToolChecksTheRankItIsGiven() {
		finished();
		WRITERS.forEach((tool, w) -> w.limit().forEach(a -> {
			refused(tool, with(a, "rank", LOWEST), "OVER_LIMIT");
			if (m.tools.get(tool).propertyNames().contains("change_finalized")) { // a permission for the signature and the end, not for this
				refused(tool, with(with(a, "rank", LOWEST), "change_finalized", true), "OVER_LIMIT");
			}
		}));
		WRITERS.forEach((tool, w) -> {
			for (JsonObject a : w.limit()) { // rank 1 has room, and the reply says what the change costs a lower rank
				finished();
				JsonObject r = m.ok(tool, a);
				boolean newTrack = tool.equals("track_import_mml") && !a.has("insert_at") || tool.equals("score_merge_tracks");
				if (!newTrack) {
					int track = tool.equals("score_close_gaps") ? 5 : a.has("insert_at") ? 3 : 2; // 3: pushed on by the new track
					assertTrue(tool + r.get("warnings"), r.get("warnings").toString().contains("fewer_ranks: 트랙 " + track));
				}
			}
		});
	}

	/** A rank or song_rule that does not exist is refused before anything changes, also where there is no track to judge by it. */
	@Test
	public void aWrongRankChangesNothingInAnEmptyScore() {
		m.ok("project_new", obj("title", "t", "tempo", 120));
		byte[] before = m.state.project().state();
		for (JsonObject bad : List.of(obj("rank", 99), obj("song_rule", "bogus"))) {
			m.err("project_set_tempos", merged(obj("tempos", tempos(2)), bad), "BAD_ARGUMENT");
			m.err("track_import_mml", merged(obj("mml", "MML@cdef,,;", "program", 0), bad), "BAD_ARGUMENT");
			WRITERS.forEach((tool, w) -> {
				List<JsonObject> all = new ArrayList<>(w.signature());
				all.addAll(w.end());
				all.addAll(w.limit());
				all.forEach(a -> assertTrue(tool + a + bad, (Boolean) m.call(tool, merged(a, bad))[0]));
			});
			assertArrayEquals(bad.toString(), before, m.state.project().state());
		}
		assertEquals(120, m.ok("project_info", obj()).get("tempo_at_start").getAsInt());
	}

	private static JsonObject merged(JsonObject a, JsonObject b) {
		JsonObject c = a.deepCopy();
		b.entrySet().forEach(e -> c.add(e.getKey(), e.getValue()));
		return c;
	}

	/** A track that is too long already may get shorter, stay as it is and be edited, only not longer. */
	@Test
	public void anOverflowMayShrinkInAFinishedScore() {
		finished();
		m.ok("score_put_notes", obj("track", 3, "part", "melody", "notes", many(FREE, 90))); // fits rank 1 only
		m.err("score_put_notes", obj("track", 3, "part", "melody", "notes", many(FREE - 480, 10), "rank", LOWEST), "OVER_LIMIT");
		JsonObject r = m.ok("score_delete_notes", obj("track", 3, "part", "melody", "ticks", arr(FREE + 89 * 24), "rank", LOWEST));
		assertFalse(r.toString(), r.has("warnings") && r.get("warnings").toString().contains("rank_over"));
		m.ok("score_edit_notes", obj("track", 3, "part", "melody", "edits", arr(obj("pos", "21:1:0", "set", obj("pitch", "D4"))), "rank", LOWEST));
	}

	/** While a score is being written an overflow is no reason to refuse: score_split_sheets needs the long track. */
	@Test
	public void anUnfinishedScoreMayGrowPastTheLimitAndSaysSo() {
		m.ok("project_new", obj("title", "t", "tempo", 120));
		m.ok("track_add", obj("name", "one", "program", 0));
		JsonObject r = m.ok("score_put_notes", obj("track", 1, "part", "melody", "notes", many(0, 300), "rank", LOWEST));
		assertTrue(r.get("warnings").toString(), r.get("warnings").toString().contains("rank_over: 트랙 1 melody"));
		r = m.ok("score_put_notes", obj("track", 1, "part", "chord1", "notes", arr(note(0, 96, 48)), "rank", LOWEST));
		assertFalse("only what grew", r.get("warnings").toString().contains("melody"));
	}

	/** A tempo command stands in every track: the track that gets too long is named by the number it has. */
	@Test
	public void aTempoChangeIsHeldAgainstEveryTrack() {
		finished();
		JsonObject e = m.err("track_import_mml", obj("mml", "MML@r1" + tempoText(16) + "c,,;", "program", 0, "insert_at", 1, "rank", LOWEST), "OVER_LIMIT");
		assertEquals(e.toString(), 2, e.getAsJsonObject("details").get("track").getAsInt());
		e = m.err("project_set_tempos", obj("tempos", tempos(16), "rank", LOWEST), "OVER_LIMIT");
		assertEquals(e.toString(), 2, e.getAsJsonObject("details").get("track").getAsInt());
		String w = m.ok("project_set_tempos", obj("tempos", tempos(2))).get("warnings").toString(); // rank 1 has room
		assertTrue(w, w.contains("fewer_ranks: 트랙 2") && !w.contains("rank_over"));
		// not finished: it is done and said
		m.ok("project_new", obj("title", "t", "tempo", 120));
		m.ok("track_add", obj("name", "one", "program", 0));
		m.fill(1, "melody", 0, melodyLimitOf(1) - 5, new int[] { 60, 67, 62 }); // some five bars
		assertTrue(m.ok("project_set_tempos", obj("tempos", tempos(16), "rank", LOWEST)).get("warnings").toString().contains("rank_over: 트랙 1"));
		m.ok("project_set_tempos", obj("tempos", tempos(1)));
		assertTrue(m.ok("track_import_mml", obj("mml", "MML@" + tempoText(16) + "c,,;", "program", 0, "insert_at", 1, "rank", LOWEST)).get("warnings")
				.toString().contains("rank_over: 트랙 2 "));
	}

	/** A track that brings the same signature (the MML of a finished track) is no change of it. */
	@Test
	public void theTextOfAFinishedTrackCanComeBack() {
		finished();
		String mml = m.ok("score_mml", obj("track", 4)).get("mml").getAsString();
		assertEquals(6, m.ok("track_import_mml", obj("mml", mml, "program", 0)).get("track").getAsInt());
	}

	/** What score_fit_suggest recommends for a finished score is accepted there: its steps start after the signature. */
	@Test
	public void theRecommendedCallsAreAccepted() {
		m.ok("project_new", obj("title", "t", "tempo", 120));
		m.ok("track_add", obj("name", "long", "program", 0));
		m.ok("track_add", obj("name", "xylophone", "program", 77)); // its signature has v9, which velocity_quantize would change
		m.put(1, "melody", note(20 * 384, 96, 60, 12));
		JsonArray notes = new JsonArray();
		for (int i = 0; i < 200; i++) {
			notes.add(note(i * 36L, 24, 60 + i % 5, 6 + (i * 7) % 5));
		}
		m.ok("score_finalize", obj("rank", "1"));
		notes.forEach(n -> n.getAsJsonObject().addProperty("tick", n.getAsJsonObject().get("tick").getAsLong() + 384));
		m.ok("score_put_notes", obj("track", 2, "part", "melody", "notes", notes));
		JsonObject s = m.ok("score_fit_suggest", obj("track", 2, "rank", LOWEST));
		int transforms = 0;
		for (JsonElement e : s.getAsJsonArray("recommended")) {
			JsonObject c = e.getAsJsonObject();
			transforms += c.get("tool").getAsString().equals("score_transform") ? 1 : 0;
			m.ok(c.get("tool").getAsString(), c.getAsJsonObject("args"));
		}
		assertTrue(s.get("recommended").toString(), transforms >= 2);
		assertEquals(s.getAsJsonObject("recommended_chars").get("melody").getAsInt(), m.chars(2, "melody"));
	}

	/** The one place that changes notes unguarded is score_finalize itself; the rest changes no note or replaces the score. */
	@Test
	public void nothingElseChangesTheScorePastTheGuard() throws Exception {
		java.util.regex.Pattern method = java.util.regex.Pattern.compile("^\t(?:[\\w.<>,\\[\\]?]+ )+(\\w+)\\(.*");
		TreeSet<String> found = new TreeSet<>();
		try (java.util.stream.Stream<java.nio.file.Path> files = java.nio.file.Files.walk(java.nio.file.Path.of("src-bridge"))) {
			for (java.nio.file.Path f : files.filter(x -> x.toString().endsWith(".java")).toList()) {
				String in = "";
				for (String line : java.nio.file.Files.readAllLines(f)) {
					java.util.regex.Matcher d = method.matcher(line);
					if (d.matches()) {
						in = d.group(1);
					} else if (line.matches(".*\\bmutate\\(.*") && !line.strip().startsWith("*")) {
						found.add(f.getFileName().toString().replace(".java", ".") + in);
					}
				}
			}
		}
		assertEquals(new TreeSet<>(List.of("Finalize.padding", "Finalize.placeSignature", "Finalize.signature", "Project.addTrack", "Project.deleteTrack",
				"Project.restoreState", "Project.setInfo", "Project.setTimeSignatures", "Project.writeNotes")), found);
	}
}
