package mabibridge.mcp;

import static mabibridge.mcp.McpTestCalls.arr;
import static mabibridge.mcp.McpTestCalls.note;
import static mabibridge.mcp.McpTestCalls.obj;
import static org.junit.Assert.assertArrayEquals;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;

import org.junit.Before;
import org.junit.Test;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonNull;
import com.google.gson.JsonObject;
import com.google.gson.JsonPrimitive;

import mabibridge.engine.NoteView;

/**
 * score_notes marks what the bridge recognises as no part of the music (role): the signature, marked tuning notes and the
 * end padding. The other notes read as they do without marks, and a file with marks is read like one without.
 */
public class ScoreNotesRoleTest {

	private static final int LUTE = 0;
	private static final int PIANO = 21;
	private static final int FLUTE = 5;
	private static final int BASS = 29;
	private static final int XYLOPHONE = 77;
	private static final int DRUM = 27;
	private static final int SNARE = 45;
	private static final int CRASH = 60;
	private static final int CHORUS = 100;
	private static final int MIC = 121;
	/** Track 5 has the marked tuning note at its start. */
	private static final int TUNED = 5;
	private static final String CUE = "opening_cue";
	private static final String TUNING = "tuning_mark";
	private static final String PADDING = "end_padding";

	private McpTestCalls m;

	@Before
	public void setUp() throws Exception {
		m = new McpTestCalls("roles", false);
	}

	/** Lute, piano in three parts, drums, a microphone and a lute with a tuning note; all but the piano end early. */
	private void write() {
		m.ok("project_new", obj("title", "t", "tempo", 120));
		int[] programs = { LUTE, PIANO, DRUM, MIC };
		for (int i = 0; i < programs.length; i++) {
			m.ok("track_add", obj("name", "t" + (i + 1), "program", programs[i]));
		}
		m.put(1, "melody", note(0, 96, 60, 12), note(96, 48, 62, 0), note(768, 96, 64, 9));
		m.put(2, "melody", note(0, 384, 72, 12), note(1536, 384, 74, 12));
		m.put(2, "chord1", note(0, 96, 60, 8), note(1536, 96, 62, 8));
		m.put(2, "chord2", note(0, 96, 48, 8));
		m.put(3, "melody", note(0, 24, 41, 12), note(384, 24, 43, 12), note(408, 24, 43, 12));
		m.put(4, "song", note(384, 96, 67, 12), note(480, 192, 69, 12));
		m.ok("track_import_mml", obj("name", "t5", "program", LUTE, "mml", "MML@o3a16&a16&a16&a16r4.c1,,;"));
	}

	private int finish() {
		JsonObject r = m.ok("score_finalize", obj("on_existing_tuning", "prepend"));
		assertEquals("added", r.getAsJsonObject("signature").get("status").getAsString());
		return r.getAsJsonObject("signature").get("measures_inserted").getAsInt();
	}

	private static JsonObject ask(int track, String part, Object... more) {
		JsonObject o = obj("track", track, "part", part, "from_measure", 1, "to_measure", 400);
		obj(more).asMap().forEach(o::add);
		return o;
	}

	private static List<JsonObject> notes(JsonObject reply) {
		List<JsonObject> l = new ArrayList<>();
		if (reply.has("parts")) {
			reply.getAsJsonObject("parts").asMap().values().forEach(p -> p.getAsJsonArray().forEach(n -> l.add(n.getAsJsonObject())));
		} else {
			reply.getAsJsonArray("notes").forEach(n -> l.add(n.getAsJsonObject()));
		}
		return l;
	}

	/** "track part tick len pitch vel" (moved by shift) → role or "" for every note of the score. */
	private Map<String, String> all(int shift) {
		Map<String, String> r = new TreeMap<>();
		for (int t = 1; t <= m.state.project().trackCount(); t++) {
			for (Map.Entry<String, JsonElement> p : m.ok("score_notes", ask(t, "all")).getAsJsonObject("parts").entrySet()) {
				for (JsonElement e : p.getValue().getAsJsonArray()) {
					JsonObject n = e.getAsJsonObject();
					r.put(t + " " + p.getKey() + " " + (n.get("tick").getAsInt() + shift) + " " + n.get("len") + " " + n.get("pitch") + " " + n.get("vel"),
							n.has("role") ? n.get("role").getAsString() : "");
				}
			}
		}
		return r;
	}

	/** The reply or file without what this adds. */
	private static JsonObject plain(JsonObject reply) {
		JsonObject o = reply.deepCopy();
		o.remove("marked");
		notes(o).forEach(n -> n.remove("role"));
		return o;
	}

	private Path file(String name, JsonObject args) throws Exception {
		Path f = m.tmp.resolve(name + ".json");
		JsonObject a = args.deepCopy();
		a.addProperty("out_json", f.toString());
		a.addProperty("overwrite", true);
		m.ok("score_notes", a);
		return f;
	}

	private static JsonObject read(Path f) throws Exception {
		return Json.parseStrict(Files.readString(f, StandardCharsets.UTF_8)).getAsJsonObject();
	}

	private static JsonObject marked(int cue, int tuning, int padding) {
		return obj(CUE, cue, TUNING, tuning, PADDING, padding);
	}

	// ------------------------------------------------------------------ which notes

	/** What score_finalize added is what has a mark, and of the notes that were there only the tuning note has one. */
	@Test
	public void exactlyWhatIsNotTheMusicIsMarked() {
		write();
		Map<String, String> before = all(0);
		assertTrue(before.toString(), before.entrySet().stream().allMatch(e -> e.getValue().equals(e.getKey().startsWith(TUNED + " melody 0 ") ? TUNING : "")));
		int lead = finish() * 384;
		Map<String, String> was = new TreeMap<>();
		before.forEach((k, v) -> {
			String[] w = k.split(" ");
			w[2] = String.valueOf(Integer.parseInt(w[2]) + lead);
			was.put(String.join(" ", w), v);
		});
		Map<String, String> now = all(0);
		assertTrue(now.keySet().containsAll(was.keySet()));
		int[] cues = new int[6];
		int[] pads = new int[6];
		now.forEach((k, role) -> {
			String[] w = k.split(" ");
			int t = Integer.parseInt(w[0]);
			if (was.containsKey(k)) {
				assertEquals(k, was.get(k), role);
			} else if (Integer.parseInt(w[2]) < lead) {
				assertEquals(k, CUE, role);
				assertEquals(k, t == 4 ? "song" : "melody", w[1]);
				cues[t]++;
			} else {
				assertEquals(k, PADDING, role);
				assertEquals(k, "0", w[5]);
				pads[t]++;
			}
		});
		assertArrayEquals(new int[] { 0, 4, 4, 4, 4, 4 }, cues);
		assertArrayEquals(new int[] { 0, 1, 0, 1, 1, 1 }, pads);
	}

	/** Near the shape is not the shape: the pitches in another rhythm, the rhythm with other pitches, a note too many, off the bar. */
	@Test
	public void musicThatIsNoCueHasNoMark() {
		JsonObject[][] music = {
				{ note(768, 48, 59), note(816, 24, 62), note(840, 24, 67), note(864, 120, 76) },
				{ note(768, 24, 59), note(792, 24, 62), note(816, 24, 67), note(840, 96, 76) },
				{ note(768, 24, 59), note(792, 24, 62), note(816, 24, 66), note(840, 120, 76) },
				{ note(768, 24, 59), note(792, 24, 62), note(816, 24, 67), note(840, 120, 74) },
				{ note(792, 24, 59), note(816, 24, 62), note(840, 24, 67), note(864, 120, 76) } };
		for (JsonObject[] notes : music) {
			m.ok("project_new", obj("title", "t", "tempo", 120));
			m.ok("track_add", obj("name", "a", "program", LUTE));
			m.ok("track_add", obj("name", "b", "program", LUTE));
			m.put(1, "melody", note(0, 96, 60));
			m.put(1, "melody", notes);
			m.put(2, "melody", note(0, 96, 60), note(1536, 96, 62));
			assertFalse(m.text("score_notes", ask(1, "all")).contains("role"));
			finish();
			JsonObject r = m.ok("score_notes", ask(1, "melody"));
			assertEquals(marked(4, 0, 1), r.get("marked"));
			for (JsonObject n : notes(r)) {
				int tick = n.get("tick").getAsInt();
				assertEquals(n.toString(), tick < 384 || n.get("vel").getAsInt() == 0, n.has("role"));
			}
		}
	}

	/** Nothing in a score says who wrote a note: the description calls the mark a recognition by shape because of this. */
	@Test
	public void musicOfTheVeryShapeIsRecognisedToo() {
		m.ok("project_new", obj("title", "t", "tempo", 120));
		m.ok("track_add", obj("name", "a", "program", LUTE));
		m.put(1, "melody", note(0, 96, 60), note(768, 24, 59), note(792, 24, 62), note(816, 24, 67), note(840, 120, 76), note(1152, 96, 60));
		assertEquals(marked(4, 0, 0), m.ok("score_notes", ask(1, "melody")).get("marked"));
	}

	/** The keys of the drum signature (snare, snare, snare, crash) at a bar start, in the rhythm of a signature with this unit. */
	private static JsonArray drumFigure(int tick, int unit) {
		return arr(note(tick, unit, SNARE, 12), note(tick + unit, unit, SNARE, 12), note(tick + 2 * unit, unit, SNARE, 12),
				note(tick + 3 * unit, 5 * unit, CRASH, 12));
	}

	/** On purpose: the tools that write notes ask about anything that looks like a signature, on any track. */
	private void figure(int track, String part, JsonArray notes) {
		m.ok("score_put_notes", obj("track", track, "part", part, "notes", notes.deepCopy(), "change_finalized", true));
	}

	private List<Integer> written(int track, String part, String role) {
		return notes(m.ok("score_notes", ask(track, part))).stream().filter(n -> n.has("role") && n.get("role").getAsString().equals(role))
				.map(n -> n.get("pitch").getAsInt()).toList();
	}

	/** Those keys are A2 A2 A2 C4 on any other instrument, and that is music: only what the drum set plays is a signature by them. */
	@Test
	public void theKeysOfTheDrumSignatureAreMusicOnAPitchedTrack() {
		for (int unit : new int[] { 12, 24, 48 }) {
			for (int bar : new int[] { 1, 3, 16 }) {
				m.ok("project_new", obj("title", "t", "tempo", 120));
				int[] programs = { LUTE, PIANO, BASS, MIC, DRUM, DRUM };
				for (int t = 1; t <= programs.length; t++) {
					m.ok("track_add", obj("name", "t" + t, "program", programs[t - 1]));
				}
				m.ok("track_set", obj("track", 6, "song_program", CHORUS));
				JsonArray figure = drumFigure(384 * (bar - 1), unit);
				String what = "unit " + unit + " bar " + bar;
				for (int t = 1; t <= 4; t++) {
					figure(t, t == 4 ? "song" : "melody", figure);
					String text = m.text("score_notes", ask(t, "all"));
					assertFalse(what + " track " + t + ": " + text, text.contains("role") || text.contains("marked"));
				}
				figure(5, "melody", figure);
				assertEquals(what, marked(4, 0, 0), m.ok("score_notes", ask(5, "all")).get("marked"));
				figure(6, "song", figure); // the voice of a drum track plays pitches
				assertFalse(what, m.ok("score_notes", ask(6, "all")).has("marked"));
			}
		}
	}

	/** The signature of the drum set is marked while the drum set plays it. Under a pitched instrument it is four notes like any other. */
	@Test
	public void theDrumSignatureIsMarkedOnTheDrumSet() {
		m.ok("project_new", obj("title", "t", "tempo", 120));
		m.ok("track_add", obj("name", "a", "program", DRUM));
		m.put(1, "melody", note(0, 96, 41, 12));
		finish();
		assertEquals(List.of(SNARE, SNARE, SNARE, CRASH), written(1, "melody", CUE));
		m.ok("track_set", obj("track", 1, "program", LUTE, "change_finalized", true));
		assertEquals(List.of(), written(1, "melody", CUE));
	}

	/** A signature that was left in the pitches of another instrument is still one, whichever pitched instrument plays it now. */
	@Test
	public void theSignatureOfAnotherPitchedInstrumentIsMarked() {
		for (int from : new int[] { LUTE, FLUTE, 20, PIANO, 26, 28, BASS, XYLOPHONE }) {
			for (int to : new int[] { LUTE, FLUTE, 20, 28, BASS, XYLOPHONE }) {
				m.ok("project_new", obj("title", "t", "tempo", 120));
				m.ok("track_add", obj("name", "a", "program", from));
				m.put(1, "melody", note(0, 96, 60, 12));
				finish();
				List<Integer> was = written(1, "melody", CUE);
				assertEquals(from + ": " + was, 4, was.size());
				m.ok("track_set", obj("track", 1, "program", to, "change_finalized", true));
				assertEquals(from + " -> " + to, was, written(1, "melody", CUE));
			}
		}
	}

	// ------------------------------------------------------------------ every form

	@Test
	public void everyFormHasTheMarksAndTheirCount() throws Exception {
		write();
		finish();
		JsonObject one = m.ok("score_notes", ask(TUNED, "melody"));
		assertEquals(marked(4, 1, 1), one.get("marked"));
		JsonObject every = m.ok("score_notes", ask(TUNED, "all"));
		assertEquals(marked(4, 1, 1), every.get("marked"));
		assertEquals(one.get("notes"), every.getAsJsonObject("parts").get("melody"));
		for (String part : new String[] { "melody", "all" }) {
			JsonObject reply = m.ok("score_notes", ask(TUNED, part));
			Path f = file("form", ask(TUNED, part));
			assertEquals(reply, read(f));
			JsonObject said = m.ok("score_notes", ask(TUNED, part, "out_json", f.toString(), "overwrite", true));
			assertEquals(marked(4, 1, 1), said.get("marked"));
			assertFalse(said.has("notes") || said.has("parts"));
			// cut: the count is of all the notes that were asked for, like count
			JsonObject cut = m.ok("score_notes", ask(TUNED, part, "max", 2));
			assertEquals(2, notes(cut).size());
			assertTrue(notes(cut).stream().allMatch(n -> n.get("role").getAsString().equals(CUE)));
			assertEquals(marked(4, 1, 1), cut.get("marked"));
		}
		// a selection keeps the marks of its notes, also when it holds only some of a cue
		int first = notes(one).get(0).get("pitch").getAsInt();
		JsonObject pitch = m.ok("score_notes", ask(1, "melody", "pitches", arr(first)));
		assertEquals(marked(1, 0, 0), pitch.get("marked"));
		JsonObject music = m.ok("score_notes", obj("track", 1, "part", "melody", "from_measure", 2, "to_measure", 3));
		assertFalse(music.has("marked"));
		assertTrue(notes(music).size() > 0 && notes(music).stream().noneMatch(n -> n.has("role")));
	}

	/** The reply and the file as they are without marks: the notes of the engine and nothing else. */
	private void readsAsBefore(boolean finished) throws Exception {
		for (int t = 1; t <= m.state.project().trackCount(); t++) {
			List<String> parts = m.state.project().partsOf(t);
			JsonObject lists = new JsonObject();
			int count = 0;
			for (String part : parts) {
				List<NoteView> l = m.state.project().notes(t, part, 1, 400);
				count += l.size();
				lists.add(part, Json.tree(l));
				same(finished, ask(t, part), obj("track", t, "part", part, "range", arr(1, 400), "count", l.size(),
						"notes", Json.tree(l)));
			}
			same(finished, ask(t, "all"), obj("track", t, "part", "all", "range", arr(1, 400), "count", count,
					"parts", lists));
		}
	}

	private void same(boolean finished, JsonObject ask, JsonObject expected) throws Exception {
		String text = m.text("score_notes", ask);
		String file = Files.readString(file("same", ask), StandardCharsets.UTF_8);
		if (finished) {
			text = Json.reply(plain(Json.parseStrict(text).getAsJsonObject()));
			file = Json.pretty(plain(Json.parseStrict(file).getAsJsonObject()));
		}
		assertEquals(Json.reply(expected), text);
		assertEquals(Json.pretty(expected), file);
	}

	@Test
	public void nothingElseIsDifferent() throws Exception {
		write();
		m.ok("score_delete_notes", obj("track", TUNED, "part", "melody", "ticks", arr(0)));
		readsAsBefore(false);
		write();
		finish();
		readsAsBefore(true);
	}

	// ------------------------------------------------------------------ readers of the file

	/** A new score with the tracks of {@link #write} and no notes. */
	private void other() {
		m.ok("project_new", obj("title", "other", "tempo", 120));
		for (int program : new int[] { LUTE, PIANO, DRUM, MIC, LUTE }) {
			m.ok("track_add", obj("name", "x", "program", program));
		}
	}

	private Path json(String name, JsonElement e) throws Exception {
		Path f = m.tmp.resolve(name + ".json");
		Files.writeString(f, Json.pretty(e), StandardCharsets.UTF_8);
		return f;
	}

	/** What each reader makes of the file in a new score: its reply and the score after it. */
	private List<String> taken(Path f, int track, String part, boolean pick) {
		List<String> l = new ArrayList<>();
		for (String mode : new String[] { "written", "sounding" }) {
			for (boolean replace : new boolean[] { false, true }) {
				other();
				JsonObject a = obj("track", track, "in_json", f.toString(), "pitch_mode", mode);
				if (replace) {
					a.addProperty("from_measure", 1);
					a.addProperty("to_measure", 400);
					a.add("in_pick", obj(part, pick ? part : "notes"));
				} else {
					a.addProperty("part", part);
					if (pick) {
						a.addProperty("in_pick", part);
					}
				}
				l.add(m.ok(replace ? "score_replace_range" : "score_put_notes", a).toString());
				l.add(new String(m.state.project().state(), StandardCharsets.UTF_8));
			}
		}
		return l;
	}

	@Test
	public void everyReaderOfAFileTakesOneWithMarks() throws Exception {
		write();
		finish();
		List<JsonObject> files = new ArrayList<>();
		for (int t = 1; t <= 5; t++) {
			files.add(read(file("f" + t, ask(t, "all"))));
		}
		String[] main = { "melody", "melody", "melody", "song", "melody" };
		for (int t = 1; t <= 5; t++) {
			String part = main[t - 1];
			JsonObject all = files.get(t - 1);
			JsonArray list = all.getAsJsonObject("parts").getAsJsonArray(part);
			assertTrue(all.has("marked") && list.toString().contains(CUE));
			JsonObject bare = plain(all);
			JsonArray bareList = bare.getAsJsonObject("parts").getAsJsonArray(part);
			assertEquals(taken(json("bare", bare), t, part, true), taken(json("bare", all), t, part, true));
			assertEquals(taken(json("bare", obj("part", part, "notes", bareList)), t, part, false),
					taken(json("bare", obj("part", part, "notes", list, "marked", all.get("marked"))), t, part, false));
			assertEquals(taken(json("bare", bareList), t, part, false), taken(json("bare", list), t, part, false));
		}
	}

	/** A mark in a file says nothing to the score: not on a tuning note, not on any other, and whatever its value is. */
	@Test
	public void aMarkIsNotCarriedIntoAScore() throws Exception {
		write();
		finish();
		JsonObject f = read(file("src", ask(TUNED, "melody")));
		other();
		m.ok("score_put_notes", obj("track", 1, "part", "melody", "in_json", json("tuned", f).toString()));
		assertEquals("the signature is recognised by its shape, the tuning note is a plain note now", marked(4, 0, 1),
				m.ok("score_notes", ask(1, "melody")).get("marked"));

		JsonElement[] values = { new JsonPrimitive(CUE), new JsonPrimitive(PADDING), new JsonPrimitive("other"), new JsonPrimitive(7), JsonNull.INSTANCE,
				obj("a", arr(1)) };
		JsonObject n = obj("tick", 384, "pos", "2:1:0", "len", 96, "pitch", 60, "name", "C4", "vel", 12, "sounding_pitch", 60, "sounding_name", "C4", "silent",
				false);
		for (JsonElement v : values) {
			other();
			JsonObject x = n.deepCopy();
			x.add("role", v);
			m.ok("score_put_notes", obj("track", 1, "part", "melody", "in_json", json("odd", arr(x)).toString()));
			assertFalse(m.text("score_notes", ask(1, "melody")).contains("role"));
			Path saved = Files.createTempDirectory(m.tmp, "s").resolve("a.mmi");
			m.ok("project_save_as", obj("path", saved.toString()));
			String text = Files.readString(saved, StandardCharsets.UTF_8);
			assertFalse(text, text.contains("role") || text.contains(CUE));
		}
	}

	@Test
	public void theDescriptionNamesEveryRole() {
		String d = m.tools.get("score_notes").description();
		for (String word : new String[] { "role", "marked", CUE, TUNING, PADDING }) {
			assertTrue(word, d.contains(word));
		}
	}
}
