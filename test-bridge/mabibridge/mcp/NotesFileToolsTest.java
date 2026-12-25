package mabibridge.mcp;

import static mabibridge.mcp.McpTestCalls.arr;
import static mabibridge.mcp.McpTestCalls.note;
import static mabibridge.mcp.McpTestCalls.obj;
import static org.junit.Assert.assertArrayEquals;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import java.io.ByteArrayOutputStream;
import java.io.FilterInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.PrintStream;
import java.io.RandomAccessFile;
import java.nio.channels.FileChannel;
import java.nio.channels.FileLock;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.nio.file.StandardOpenOption;
import java.nio.file.attribute.FileTime;
import java.util.ArrayList;
import java.util.List;
import java.util.function.BiFunction;

import javax.sound.midi.MetaMessage;
import javax.sound.midi.MidiEvent;
import javax.sound.midi.MidiSystem;
import javax.sound.midi.Sequence;
import javax.sound.midi.ShortMessage;
import javax.sound.midi.Track;

import org.junit.Before;
import org.junit.Test;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;

import mabibridge.engine.BridgeEngine;
import mabibridge.engine.PathGuard;

/**
 * Notes and MML taken from a file (in_json, in_mml): the three pipes keep every note, the file is checked like the inline
 * argument, and an untrusted file can neither change the score, nor exhaust the server, nor be read back through an error.
 * All notes are made up here.
 */
public class NotesFileToolsTest {

	/** Notes of the long part in every pipe. */
	private static final int LONG = 1600;
	/** Text that must never come back from a file that is not notes. */
	private static final String SECRET = "hunter2-Zq7";

	private McpTestCalls m;
	private Path tmp;

	@Before
	public void setUp() throws Exception {
		tmp = Files.createTempDirectory(Path.of(System.getProperty("java.io.tmpdir")), "notesfile-");
		BridgeEngine engine = new BridgeEngine(BridgeEngine.Config.defaults().withSnapshots(tmp.resolve("snapshots"))
				.withDls(List.of(tmp.resolve("none.dls"))));
		engine.setAllowNetworkPaths(false);
		m = new McpTestCalls(new ServerState(engine, new mabibridge.compare.CompareHookImpl(engine)), tmp);
		m.ok("project_new", obj("title", "file"));
		m.ok("track_add", obj("name", "lute", "program", 0));
		m.ok("track_add", obj("name", "piano", "program", 21));
		m.ok("track_add", obj("name", "drums", "program", 27));
	}

	// ------------------------------------------------------------------ made-up notes

	/** {@code n} notes one after another: eighths, sixteenths, triplets, rests, changing velocity. */
	private static JsonArray melody(int n, int base) {
		return line(n, base, 32);
	}

	/** The same without triplets: tick and len of the inline reply of reference_notes are rounded to 6. */
	private static JsonArray even(int n, int base) {
		return line(n, base, 30);
	}

	private static JsonArray line(int n, int base, int third) {
		int[][] bar = { { 0, 48 }, { 48, 24 }, { 72, 24 }, { 96, third }, { 96 + third, third }, { 96 + 2 * third, third }, { 192, 48 },
				{ 252, 36 }, { 288, 90 } };
		JsonArray a = new JsonArray();
		for (int i = 0; i < n; i++) {
			int[] s = bar[i % bar.length];
			a.add(note(384L * (i / bar.length) + s[0], s[1], base + (i * 7) % 12, 5 + i % 10));
		}
		return a;
	}

	private static int measures(int n) {
		return (n + 8) / 9;
	}

	private Path json(String name, Object o) throws Exception {
		return text(name, o instanceof String s ? s : Json.pretty(o));
	}

	private Path text(String name, String s) throws Exception {
		Path p = tmp.resolve(name);
		Files.writeString(p, s, StandardCharsets.UTF_8);
		return p;
	}

	/** tick, len, pitch (written) and velocity of every note of a part, as score_notes gives them. */
	private List<String> written(int track, String part) {
		return read(track, part, "pitch");
	}

	private List<String> sounding(int track, String part) {
		return read(track, part, "sounding_pitch");
	}

	private List<String> read(int track, String part, String pitch) {
		List<String> l = new ArrayList<>();
		for (JsonElement e : m.ok("score_notes", obj("track", track, "part", part, "from_measure", 1, "to_measure", 2000, "max", 20000))
				.getAsJsonArray("notes")) {
			JsonObject n = e.getAsJsonObject();
			l.add(n.get("tick") + "/" + n.get("len") + "/" + n.get(pitch) + "/" + n.get("vel"));
		}
		return l;
	}

	private static List<String> keys(JsonArray notes) {
		List<String> l = new ArrayList<>();
		for (JsonElement e : notes) {
			JsonObject n = e.getAsJsonObject();
			l.add(n.get("tick") + "/" + n.get("len") + "/" + n.get("pitch") + "/" + n.get("vel"));
		}
		return l;
	}

	/** Track 1 = {@code LONG} notes of {@link #even}, track 2 = a short second line, track 3 = drums (keys 41 and 43 of the drum set 27). */
	private Path midi() throws Exception {
		Sequence seq = new Sequence(Sequence.PPQ, 96);
		JsonArray[] lines = { even(LONG, 60), even(20, 48), new JsonArray() };
		for (int i = 0; i < 40; i++) {
			lines[2].add(note(i * 48L, 24, i % 2 == 0 ? 41 : 43, 12));
		}
		for (int t = 0; t < lines.length; t++) {
			Track tr = seq.createTrack();
			byte[] name = ("line " + t).getBytes(StandardCharsets.US_ASCII);
			tr.add(new MidiEvent(new MetaMessage(3, name, name.length), 0));
			int ch = t == 2 ? 9 : t;
			for (JsonElement e : lines[t]) {
				JsonObject n = e.getAsJsonObject();
				long on = n.get("tick").getAsLong();
				int pitch = n.get("pitch").getAsInt();
				tr.add(new MidiEvent(new ShortMessage(ShortMessage.NOTE_ON, ch, pitch, n.get("vel").getAsInt() * 8), on));
				tr.add(new MidiEvent(new ShortMessage(ShortMessage.NOTE_OFF, ch, pitch, 0), on + n.get("len").getAsLong()));
			}
		}
		Path p = tmp.resolve("made-up.mid");
		MidiSystem.write(seq, 1, p.toFile());
		return p;
	}

	/** reference_notes of the whole made-up MIDI, all tracks, in a file. */
	private Path referenceFile() throws Exception {
		m.ok("reference_load", obj("path", midi().toString()));
		Path out = tmp.resolve("reference.json");
		m.ok("reference_notes", obj("from_measure", 1, "to_measure", 2000, "out_json", out.toString()));
		return out;
	}

	private String state() {
		return m.text("score_mml", obj("detail", true)) + m.text("project_info", null) + m.text("snapshot_list", null)
				+ m.text("project_info", null).contains("\"dirty\": true");
	}

	/** The reply without what MabiIcco's parser prints about tokens it skips (up to a megabyte on one line). */
	private String quietText(String tool, JsonObject args) {
		java.io.PrintStream err = System.err;
		System.setErr(new java.io.PrintStream(java.io.OutputStream.nullOutputStream()));
		try {
			return m.text(tool, args);
		} finally {
			System.setErr(err);
		}
	}

	private JsonObject refused(String tool, JsonObject args, String code) {
		String before = state();
		JsonObject e = m.err(tool, args, code);
		assertEquals("a refused call changed something: " + args, before, state());
		return e;
	}

	private static JsonObject file(Path p, Object... more) {
		JsonObject o = obj("track", 1, "part", "melody", "in_json", p.toString());
		JsonObject x = obj(more);
		x.entrySet().forEach(e -> o.add(e.getKey(), e.getValue()));
		return o;
	}

	private static JsonObject part(JsonObject reply, String part) {
		return reply.getAsJsonObject("parts").getAsJsonObject(part);
	}

	// ------------------------------------------------------------------ pipe 1: reference_notes -> score

	@Test
	public void referenceNotesGoStraightIntoAPart() throws Exception {
		Path f = referenceFile();
		// three tracks in the file: no guessing
		JsonObject e = refused("score_put_notes", file(f, "pitch_mode", "sounding"), "BAD_ARGUMENT");
		assertEquals(obj("1", LONG, "2", 20, "3", 40), e.getAsJsonObject("details").get("choices"));
		refused("score_put_notes", file(f, "pitch_mode", "sounding", "in_pick", 7), "BAD_ARGUMENT");
		refused("score_put_notes", file(f, "pitch_mode", "sounding", "in_pick", "melody"), "BAD_ARGUMENT");

		m.ok("compare_set_mapping", obj("mapping", obj("2", obj("melody_from", arr(1)))));
		JsonObject a = obj("track", 2, "part", "melody", "in_json", f.toString(), "in_pick", 1, "pitch_mode", "sounding");
		String reply = m.text("score_put_notes", a);
		assertTrue("reply of " + LONG + " notes: " + reply.length() + " characters\n" + reply, reply.length() < 1500);
		System.err.println("[notesfile] reply of a " + LONG + "-note call: " + reply.length() + " characters");
		JsonObject r = Json.parseStrict(reply).getAsJsonObject();
		JsonObject p = part(r, "melody");
		assertEquals(LONG, p.get("read").getAsInt());
		assertEquals(LONG, p.get("written").getAsInt());
		assertEquals(1, p.get("from").getAsInt());
		assertEquals(LONG + 60, r.get("notes_in_file").getAsInt());
		assertEquals("1:1:0", p.get("first").getAsString());
		assertEquals("178:3:0", p.get("last").getAsString());
		assertEquals(m.chars(2, "melody"), p.get("chars").getAsInt());
		assertEquals(0, p.get("chars_before").getAsInt());
		assertFalse(r.getAsJsonObject("compare_summary").get("skipped").getAsBoolean());
		// every note, at the pitch it has in the reference (the piano is written an octave lower)
		assertEquals(keys(even(LONG, 60)), sounding(2, "melody"));
		assertEquals(keys(even(LONG, 48)), written(2, "melody"));

		// drums by key, in both pitch modes
		m.ok("score_put_notes", obj("track", 3, "part", "melody", "in_json", f.toString(), "in_pick", 3, "pitch_mode", "sounding"));
		assertEquals(40, written(3, "melody").size());
		assertEquals("0/24/41/12", written(3, "melody").get(0));
		// a range replaced from the file, two parts at once
		m.ok("reference_notes", obj("from_measure", 1, "to_measure", 2, "tracks", arr(1, 2), "out_json", f.toString(), "overwrite", true));
		JsonObject two = m.ok("score_replace_range", obj("track", 2, "from_measure", 1, "to_measure", 2, "in_json", f.toString(),
				"in_pick", obj("melody", 2, "chord1", 1), "pitch_mode", "sounding"));
		assertEquals(18, part(two, "melody").get("written").getAsInt());
		assertEquals(18, two.getAsJsonObject("existing_notes").get("cleared").getAsInt());
		assertEquals(LONG, sounding(2, "melody").size());
		assertEquals(keys(even(18, 48)), sounding(2, "melody").subList(0, 18));
		assertEquals(keys(even(18, 60)), sounding(2, "chord1"));
	}

	@Test
	public void aReferenceFileSaysWhatItLacks() throws Exception {
		m.ok("reference_load", obj("path", midi().toString()));
		Path f = tmp.resolve("cut.json");
		m.ok("reference_notes", obj("from_measure", 1, "to_measure", 2000, "tracks", arr(1), "max", 30, "out_json", f.toString()));
		// one track in the file: nothing to choose. Written pitches without asking for it: said, not changed
		JsonObject r = m.ok("score_put_notes", file(f));
		String w = r.get("warnings").toString();
		assertTrue(w, w.contains("in_json_truncated") && w.contains("30음만"));
		assertTrue(w, w.contains("pitch_mode_default"));
		assertEquals(keys(even(30, 60)), written(1, "melody"));
		assertFalse(m.ok("score_put_notes", obj("track", 2, "part", "chord1", "in_json", f.toString(), "pitch_mode", "written"))
				.get("warnings").toString().contains("pitch_mode_default"));
	}

	// ------------------------------------------------------------------ triplets, and voices of a draft

	/** One track per line, 480 ticks per quarter; every note ends {@code gap} source ticks early. */
	private Path midi480(int gap, int channel, JsonArray... lines) throws Exception {
		Sequence seq = new Sequence(Sequence.PPQ, 480);
		for (JsonArray line : lines) {
			Track tr = seq.createTrack();
			for (JsonElement e : line) {
				JsonObject n = e.getAsJsonObject();
				long on = n.get("tick").getAsLong() * 5;
				int pitch = n.get("pitch").getAsInt();
				// velocity 0-127 whose value on the 0-15 scale is the same by both rules of the reference tools
				int vel = n.get("vel").getAsInt() * 8 + 4;
				tr.add(new MidiEvent(new ShortMessage(ShortMessage.NOTE_ON, channel, pitch, vel), on));
				tr.add(new MidiEvent(new ShortMessage(ShortMessage.NOTE_OFF, channel, pitch, 0), on + n.get("len").getAsLong() * 5 - gap));
			}
		}
		Path p = tmp.resolve("made-up-480.mid");
		MidiSystem.write(seq, 1, p.toFile());
		m.ok("reference_load", obj("path", p.toString()));
		return p;
	}

	@Test
	public void tripletsArriveExactlyThroughEveryPipe() throws Exception {
		JsonArray notes = melody(90, 60);
		for (int gap : new int[] { 0, 1 }) { // held to the next note, and one source tick short of it
			midi480(gap, 0, notes);
			// what an agent reads stays rounded to 6; the file has both
			JsonObject seen = m.ok("reference_notes", obj("from_measure", 1, "to_measure", 1, "detail", false)).getAsJsonArray("notes").get(4).getAsJsonObject();
			assertEquals("126/36", seen.get("tick") + "/" + seen.get("len"));
			assertFalse(seen.has("exact_tick"));
			Path f = tmp.resolve("r" + gap + ".json");
			m.ok("reference_notes", obj("from_measure", 1, "to_measure", 10, "out_json", f.toString()));
			m.ok("score_replace_range", obj("track", 1, "from_measure", 1, "to_measure", 10, "in_json", f.toString(), "in_pick",
					obj("melody", "notes"), "pitch_mode", "sounding"));
			assertEquals("reference_notes, gap " + gap, keys(notes), written(1, "melody"));

			Path d = tmp.resolve("d" + gap + ".json");
			JsonObject draft = m.ok("reference_voice_draft", obj("tracks", arr(1), "from_measure", 1, "to_measure", 10, "voices", 1, "out_json",
					d.toString()));
			assertEquals(keys(notes), keys(draft.getAsJsonArray("voices").get(0).getAsJsonObject().getAsJsonArray("notes")));
			m.ok("score_replace_range", obj("track", 1, "from_measure", 1, "to_measure", 10, "in_json", d.toString(), "in_pick",
					obj("chord1", 1), "pitch_mode", "sounding"));
			assertEquals("reference_voice_draft, gap " + gap, keys(notes), written(1, "chord1"));
		}
		Path s = tmp.resolve("s.json");
		m.ok("score_notes", obj("track", 1, "part", "melody", "from_measure", 1, "to_measure", 10, "out_json", s.toString()));
		m.ok("score_put_notes", obj("track", 1, "part", "chord2", "in_json", s.toString()));
		assertEquals("score_notes", keys(notes), written(1, "chord2"));
	}

	/** A script may change tick and len in a reference_notes file: what it wrote counts, not the exact values beside them. */
	@Test
	public void anEditedReferenceFileIsObeyed() throws Exception {
		midi480(0, 0, melody(9, 60));
		Path f = tmp.resolve("r.json");
		m.ok("reference_notes", obj("from_measure", 1, "to_measure", 1, "out_json", f.toString()));
		JsonObject o = Json.parseStrict(Files.readString(f)).getAsJsonObject();
		JsonArray l = o.getAsJsonArray("notes");
		assertEquals("[128,32]", "[" + l.get(4).getAsJsonObject().get("exact_tick") + "," + l.get(4).getAsJsonObject().get("exact_len") + "]");
		assertFalse("only where the rounding changed the note", l.get(0).getAsJsonObject().has("exact_tick"));
		l.get(3).getAsJsonObject().addProperty("len", 24);
		l.get(5).getAsJsonObject().addProperty("tick", 168);
		l.get(5).getAsJsonObject().addProperty("len", 12);
		m.ok("score_put_notes", file(json("e.json", o)));
		List<String> w = written(1, "melody");
		assertTrue(w.toString(), w.get(3).startsWith("96/24/") && w.get(4).startsWith("128/32/") && w.get(5).startsWith("168/12/"));
	}

	@Test
	public void aVoiceDraftFillsThreePartsInOneCall() throws Exception {
		JsonArray[] lines = { melody(200, 72), melody(200, 60), melody(200, 48) };
		midi480(0, 0, lines);
		Path f = tmp.resolve("draft.json");
		m.ok("reference_voice_draft", obj("tracks", arr(1, 2, 3), "from_measure", 1, "to_measure", 2000, "out_json", f.toString()));
		JsonObject to = obj("track", 2, "from_measure", 1, "to_measure", measures(200), "in_json", f.toString(), "in_pick",
				obj("melody", 1, "chord1", 2, "chord2", 3), "pitch_mode", "sounding");
		String reply = m.text("score_replace_range", to);
		assertTrue(reply.length() + reply, reply.length() < 1500);
		JsonObject r = Json.parseStrict(reply).getAsJsonObject();
		String[] parts = { "melody", "chord1", "chord2" };
		for (int i = 0; i < 3; i++) {
			assertEquals(keys(lines[i]), sounding(2, parts[i]));
			assertEquals(i + 1, part(r, parts[i]).get("from").getAsInt());
			assertEquals(200, part(r, parts[i]).get("written").getAsInt());
		}
		// one voice into one part; no guessing between voices
		m.ok("score_put_notes", file(f, "in_pick", 3, "pitch_mode", "sounding"));
		assertEquals(keys(lines[2]), sounding(1, "melody"));
		JsonObject c = file(f, "part", "chord1");
		assertEquals(obj("1", 200, "2", 200, "3", 200), refused("score_put_notes", c, "BAD_ARGUMENT").getAsJsonObject("details").get("choices"));
		for (Object pick : new Object[] { 0, 4, "melody" }) {
			JsonObject bad = c.deepCopy();
			bad.add("in_pick", arr(pick).get(0));
			refused("score_put_notes", bad, "BAD_ARGUMENT");
		}
		// written pitches without asking for it: said
		c.addProperty("in_pick", 2);
		assertTrue(m.ok("score_put_notes", c).get("warnings").toString().contains("pitch_mode_default"));

		// a bad note is named by its voice; a cut draft says so
		JsonObject o = Json.parseStrict(Files.readString(f)).getAsJsonObject();
		o.getAsJsonArray("voices").get(1).getAsJsonObject().getAsJsonArray("notes").get(5).getAsJsonObject().addProperty("len", 7);
		to.addProperty("in_json", json("bad.json", o).toString());
		assertEquals("voices[1].notes[5]", refused("score_replace_range", to, "BAD_NOTE").getAsJsonObject("details").get("file_note")
				.getAsString());
		m.ok("reference_voice_draft", obj("tracks", arr(1), "from_measure", 1, "to_measure", 2000, "voices", 1, "max_notes", 30, "out_json",
				f.toString(), "overwrite", true));
		assertTrue(m.ok("score_put_notes", file(f, "part", "chord2")).get("warnings").toString().contains("in_json_truncated"));
		// shapes that are not a draft
		for (String s : new String[] { "{\"voices\": 1}", "{\"voices\": [1]}", "{\"voices\": [{}]}", "{\"voices\": [{\"notes\": 1}]}",
				"{\"voices\": [{\"notes\": [], \"notes\": []}]}", "{\"voices\": [], \"voices\": []}", "{\"voices\": [], \"notes\": []}" }) {
			refused("score_put_notes", file(json("shape.json", s)), "PARSE_FAILED");
		}
		refused("score_put_notes", file(json("shape.json", "{\"voices\": []}")), "BAD_ARGUMENT");
	}

	// ------------------------------------------------------------------ a drum track with General MIDI keys

	/** Every hit of a drum line: {tick, General MIDI key...}. */
	private static JsonArray hits(int bar, int[]... groups) {
		JsonArray a = new JsonArray();
		for (int[] g : groups) {
			for (int i = 1; i < g.length; i++) {
				a.add(note(384L * (bar - 1) + g[0], 12, g[i], 5 + (g[i] + g[0] / 48) % 10));
			}
		}
		return a;
	}

	/** Kick 36, snare 38, side stick 37, hats 42 / 46 / 44, toms 45, 48, 50; a triplet in beat 2. */
	private static final int[][] BAR = { { 0, 36, 42 }, { 48, 42 }, { 96, 38, 36, 42 }, { 128, 42 }, { 160, 42, 45 }, { 192, 36, 46 },
			{ 240, 50, 48 }, { 288, 38, 42 }, { 336, 37, 44 } };

	private static JsonArray join(JsonArray... l) {
		JsonArray a = new JsonArray();
		for (JsonArray x : l) {
			a.addAll(x);
		}
		return a;
	}

	/** Drafts the loaded drum track into a file, puts it into the three parts of track 3 and returns both replies. */
	private JsonObject[] drums(int from, int to, Object... more) {
		Path f = tmp.resolve("drums.json");
		JsonObject a = obj("tracks", arr(1), "from_measure", from, "to_measure", to, "out_json", f.toString(), "overwrite", true, "detail", false);
		obj(more).entrySet().forEach(e -> a.add(e.getKey(), e.getValue()));
		String d = m.text("reference_voice_draft", a);
		String r = m.text("score_replace_range", obj("track", 3, "from_measure", from, "to_measure", to, "in_json", f.toString(), "in_pick",
				obj("melody", 1, "chord1", 2, "chord2", 3)));
		assertTrue(r.length() + r, r.length() < 1500);
		return new JsonObject[] { Json.parseStrict(d).getAsJsonObject(), Json.parseStrict(r).getAsJsonObject() };
	}

	/** The parts of the drum track, one list per part. */
	private List<List<String>> kit() {
		return List.of(written(3, "melody"), written(3, "chord1"), written(3, "chord2"));
	}

	@Test
	public void aDrumTrackGoesIntoThePartsOfTheDrumSet() throws Exception {
		midi480(0, 9, hits(1, BAR));
		JsonObject[] r = drums(1, 1);
		assertEquals("drum", r[0].get("mode").getAsString());
		// hats
		assertEquals(List.of("0/48/59/7", "48/48/59/8", "96/32/59/9", "128/32/59/9", "160/32/59/10", "192/96/55/5", "288/48/59/13", "336/48/57/6"),
				written(3, "melody"));
		// snare, else kick; the second of two toms
		assertEquals(List.of("0/96/41/11", "96/96/45/5", "192/48/41/5", "240/48/53/10", "288/48/45/9", "336/48/48/9"), written(3, "chord1"));
		// the kick under the snare, toms
		assertEquals(List.of("96/64/41/13", "160/80/43/13", "240/96/52/8"), written(3, "chord2"));
		assertEquals(17, r[0].get("total").getAsInt());
		assertEquals(17, r[0].get("input_notes").getAsInt());
		assertEquals(obj("55 open_hat", 1, "57 pedal_hat", 1, "59 closed_hat", 6), r[0].getAsJsonArray("voices").get(0).getAsJsonObject().get("keys"));
		assertEquals("[]", r[1].get("warnings").toString());

		// a hat under a crash stops where the next hat of another part starts: one key never sounds in two parts at once
		midi480(0, 9, hits(1, new int[] { 0, 49, 42 }, new int[] { 48, 42 }));
		drums(1, 1);
		assertEquals(List.of("0/48/60/14", "48/96/59/8"), written(3, "melody"));
		assertEquals(List.of("0/48/59/7"), written(3, "chord2"));
	}

	/** Keys the set lacks, a fourth hit at once and a doubled hit are counted by key and place; the other hits stay as they were. */
	@Test
	public void whatTheDrumSetCannotTakeIsCountedAndChangesNothingElse() throws Exception {
		int[][] third = BAR.clone();
		third[5] = new int[] { 192, 36, 49, 38 };
		JsonArray fits = join(hits(1, BAR), hits(2, BAR), hits(3, third));
		midi480(0, 9, fits);
		JsonObject plain = drums(1, 3)[0];
		List<List<String>> before = kit();
		assertEquals("{}{}{}", plain.get("untranslated").toString() + plain.get("overflow") + plain.get("merged"));

		JsonArray more = join(fits, hits(1, new int[] { 0, 35 }), hits(2, new int[] { 0, 39 }, new int[] { 96, 39 }),
				hits(3, new int[] { 48, 56 }, new int[] { 192, 46 }));
		midi480(0, 9, more);
		JsonObject d = drums(1, 3)[0];
		assertEquals(before, kit());
		assertEquals(obj("39", "2 (2:1:0~2:2:0)", "56", "1 (3:1:48)"), d.get("untranslated"));
		assertEquals(obj("55 open_hat", "1 (3:3:0)"), d.get("overflow"));
		assertEquals(obj("41 kick", "1 (1:1:0)"), d.get("merged"));
		JsonObject file = Json.parseStrict(Files.readString(Path.of(d.get("out_json").getAsString()))).getAsJsonObject();
		assertEquals(arr(obj("gm", 39, "count", 2, "first", "2:1:0", "last", "2:2:0"), obj("gm", 56, "count", 1, "first", "3:1:48", "last", "3:1:48")),
				file.get("untranslated"));
		assertEquals(more.size(), d.get("input_notes").getAsInt());
		assertEquals(more.size() - 5, d.get("total").getAsInt());
	}

	/** A whole song: every hit the set can play is in the parts exactly once, at its tick, and both replies stay short. */
	@Test
	public void everyHitOfALongDrumTrackArrivesOnce() throws Exception {
		JsonArray all = new JsonArray();
		for (int b = 1; b <= 100; b++) {
			all.addAll(hits(b, BAR));
			all.addAll(hits(b, new int[] { 192, 54 + b % 2 * 2 })); // tambourine and cowbell: not in the set
		}
		midi480(1, 9, all);
		java.util.Map<Integer, Integer> set = java.util.Map.of(36, 41, 38, 45, 37, 48, 42, 59, 46, 55, 44, 57, 45, 43, 48, 52, 50, 53);
		List<String> want = new ArrayList<>();
		for (JsonElement e : all) {
			JsonObject n = e.getAsJsonObject();
			Integer key = set.get(n.get("pitch").getAsInt());
			if (key != null) {
				want.add(n.get("tick") + "/" + key + "/" + n.get("vel"));
			}
		}
		JsonObject[] r = drums(1, 100);
		int size = Json.reply(r[0]).length();
		System.err.println("[notesfile] " + want.size() + " drum hits: draft reply " + size + ", score reply " + Json.reply(r[1]).length()
				+ " characters");
		assertTrue(size + "", size < 1500);
		assertEquals(1700, r[0].get("total").getAsInt());
		List<String> got = new ArrayList<>();
		java.util.Map<String, long[]> sounding = new java.util.HashMap<>();
		List<long[]> spans = new ArrayList<>();
		for (List<String> part : kit()) {
			for (String s : part) {
				String[] v = s.split("/");
				got.add(v[0] + "/" + v[2] + "/" + v[3]);
				spans.add(new long[] { Long.parseLong(v[0]), Long.parseLong(v[0]) + Long.parseLong(v[1]), Long.parseLong(v[2]) });
			}
		}
		java.util.Collections.sort(want);
		java.util.Collections.sort(got);
		assertEquals(want, got);
		// two parts never hold the same key at the same time, no hit is longer than a quarter
		spans.sort(java.util.Comparator.<long[]>comparingLong(x -> x[2]).thenComparingLong(x -> x[0]));
		for (int i = 0; i < spans.size(); i++) {
			long[] x = spans.get(i);
			assertTrue(x[1] - x[0] <= 96);
			assertTrue(i == 0 || spans.get(i - 1)[2] != x[2] || spans.get(i - 1)[1] <= x[0]);
		}
		assertEquals(2, r[0].getAsJsonObject("untranslated").size());
		assertEquals("50 (2:3:0~100:3:0)", r[0].getAsJsonObject("untranslated").get("54").getAsString());
		// some bars of it, again
		List<List<String>> whole = kit();
		assertEquals(17 * 4, drums(5, 8)[0].get("total").getAsInt());
		for (int i = 0; i < 3; i++) {
			assertEquals(whole.get(i).size(), kit().get(i).size());
		}
	}

	/** Hits of a reply by where they went; the sum is every hit that was read. */
	private static int hits(JsonObject draft) {
		int sum = 0;
		for (java.util.Map.Entry<String, JsonElement> e : draft.getAsJsonObject("hits").entrySet()) {
			sum += e.getValue().getAsInt();
		}
		assertEquals(draft.get("total"), draft.getAsJsonObject("hits").get("written"));
		return sum;
	}

	/** The longest reply: nearly every General MIDI key at once in every bar, more than any song has. It still adds up. */
	@Test
	public void theDrumReplyStaysShortAndAddsUpWhateverIsLeftOut() throws Exception {
		JsonArray all = new JsonArray();
		for (int b = 1; b <= 100; b++) {
			all.addAll(hits(b, BAR));
			int[] g = new int[46];
			g[0] = 36;
			for (int k = 1; k < g.length; k++) {
				g[k] = 35 + (b * 7 + k) % 47;
			}
			all.addAll(hits(b, g));
		}
		midi480(1, 9, all);
		JsonObject d = drums(1, 100)[0];
		System.err.println("[notesfile] longest drum reply: " + Json.reply(d).length() + " characters");
		assertTrue(Json.reply(d), Json.reply(d).length() < 2000);
		assertTrue(d.getAsJsonObject("omitted").has("untranslated") && d.getAsJsonObject("untranslated").size() == 5);
		assertEquals(all.size(), d.get("input_notes").getAsInt());
		assertEquals(all.size(), hits(d));
		JsonObject file = Json.parseStrict(Files.readString(Path.of(d.get("out_json").getAsString()))).getAsJsonObject();
		for (String k : new String[] { "untranslated", "overflow", "merged" }) {
			int sum = 0;
			for (JsonElement e : file.getAsJsonArray(k)) {
				sum += e.getAsJsonObject().get("count").getAsInt();
			}
			assertEquals(k, sum, d.getAsJsonObject("hits").get(k).getAsInt());
			assertTrue(k, sum > 0);
		}
		// cut by max_notes it counts what was read up to there
		JsonObject cut = m.ok("reference_voice_draft", obj("tracks", d.get("tracks"), "from_measure", 1, "to_measure", 100, "max_notes", 500,
				"detail", false));
		assertTrue(cut.toString().substring(0, 300), cut.get("truncated").getAsBoolean() && cut.get("input_notes").getAsInt() < all.size());
		assertEquals(cut.get("input_notes").getAsInt(), hits(cut));
	}

	@Test
	public void theDrumDraftIsChosenByTheTrackAndSaysWhereItBelongs() throws Exception {
		m.ok("reference_load", obj("path", midi().toString()));
		// beside a pitched track the drum notes stay out, as before
		JsonObject mixed = m.ok("reference_voice_draft", obj("tracks", arr(2, 3), "from_measure", 1, "to_measure", 2));
		assertFalse(mixed.has("mode"));
		assertEquals(16, mixed.get("skipped_drum").getAsInt());
		JsonObject one = obj("tracks", arr(3), "from_measure", 1, "to_measure", 2);
		for (Object[] x : new Object[][] { { "home_pitches", arr(72, 60, 48) }, { "use_pedal", true } }) {
			JsonObject a = one.deepCopy();
			obj(x).entrySet().forEach(e -> a.add(e.getKey(), e.getValue()));
			refused("reference_voice_draft", a, "BAD_ARGUMENT");
		}

		midi480(0, 9, hits(1, BAR));
		// inline, without a file; fewer parts: what does not fit is counted
		JsonObject a = obj("tracks", arr(1), "from_measure", 1, "to_measure", 1, "voices", 2, "detail", false);
		JsonObject two = m.ok("reference_voice_draft", a);
		assertEquals(16, two.get("total").getAsInt());
		assertEquals(obj("41 kick", "1 (1:2:0)"), two.get("overflow"));
		JsonObject parts = new JsonObject();
		for (JsonElement v : two.getAsJsonArray("voices")) {
			parts.add(v.getAsJsonObject().get("part_suggestion").getAsString(), v.getAsJsonObject().get("notes"));
		}
		m.ok("score_replace_range", obj("track", 3, "from_measure", 1, "to_measure", 1, "parts", parts));
		assertEquals("the second tom of beat 3 finds the melody free", 9, written(3, "melody").size());
		// max_notes leaves out whole ticks from the end and says so
		a.addProperty("voices", 3);
		a.addProperty("max_notes", 5);
		JsonObject cut = m.ok("reference_voice_draft", a);
		assertEquals(3, cut.get("total").getAsInt());
		assertEquals(96, cut.get("truncated_from_tick").getAsInt());
		assertTrue(cut.get("truncated").getAsBoolean());

		// the keys of the set on another instrument, and General MIDI keys on the set: done as asked, and said
		Path f = tmp.resolve("kit.json");
		m.ok("reference_voice_draft", obj("tracks", arr(1), "from_measure", 1, "to_measure", 1, "out_json", f.toString()));
		assertTrue(m.ok("score_put_notes", file(f, "in_pick", 2)).get("warnings").toString().contains("drum_keys"));
		midi480(0, 9, hits(1, new int[] { 0, 45 }));
		m.ok("reference_notes", obj("from_measure", 1, "to_measure", 1, "out_json", f.toString(), "overwrite", true));
		assertTrue(m.ok("score_put_notes", obj("track", 3, "part", "chord2", "in_json", f.toString())).get("warnings").toString()
				.contains("drum_keys"));
	}

	// ------------------------------------------------------------------ pipe 2: score_notes -> another part

	@Test
	public void scoreNotesCopyAPartAtTheSameSoundingPitch() throws Exception {
		m.ok("score_put_notes", obj("track", 1, "part", "melody", "notes", melody(LONG, 60)));
		m.ok("score_put_notes", obj("track", 1, "part", "chord1", "notes", melody(12, 48)));
		List<String> heard = sounding(1, "melody");
		assertEquals(LONG, heard.size());
		Path all = tmp.resolve("all.json");
		m.ok("score_notes", obj("track", 1, "part", "all", "from_measure", 1, "to_measure", 2000, "out_json", all.toString()));
		JsonObject to2 = obj("track", 2, "part", "melody", "in_json", all.toString(), "pitch_mode", "sounding");
		JsonObject e = refused("score_put_notes", to2, "BAD_ARGUMENT");
		assertEquals(obj("melody", LONG, "chord1", 12, "chord2", 0), e.getAsJsonObject("details").get("choices"));
		to2.addProperty("in_pick", "melody");
		assertEquals(LONG, part(m.ok("score_put_notes", to2), "melody").get("written").getAsInt());
		assertEquals(heard, sounding(2, "melody"));
		assertFalse("another instrument is written at another pitch", written(1, "melody").equals(written(2, "melody")));

		// one part in the file, into another project, as written
		Path one = tmp.resolve("one.json");
		m.ok("score_notes", obj("track", 2, "part", "melody", "from_measure", 1, "to_measure", 2000, "out_json", one.toString()));
		List<String> source = written(2, "melody");
		// and back from an instrument that is written an octave lower than it sounds
		m.ok("score_put_notes", obj("track", 1, "part", "chord2", "in_json", one.toString(), "pitch_mode", "sounding"));
		assertEquals(heard, sounding(1, "chord2"));
		m.ok("project_new", obj("title", "other"));
		m.ok("track_add", obj("name", "piano", "program", 21));
		refused("score_put_notes", file(one, "in_pick", "chord1"), "BAD_ARGUMENT");
		JsonObject r = m.ok("score_put_notes", file(one, "in_pick", "melody"));
		assertEquals("melody", part(r, "melody").get("from").getAsString());
		assertEquals(source, written(1, "melody"));
		// into a range: too long for it = nothing changes, and the first note outside is named
		JsonObject out = refused("score_replace_range", obj("track", 1, "from_measure", 1, "to_measure", 100, "in_json", one.toString(),
				"in_pick", obj("melody", "notes")), "OUT_OF_RANGE");
		assertEquals("notes[900]", out.getAsJsonObject("details").get("file_note").getAsString());
		assertEquals("101:1:0", out.getAsJsonObject("details").get("file_note_pos").getAsString());
	}

	@Test
	public void silentNotesAreCountedAndUnpitchedOnesNeedADrumSet() throws Exception {
		m.ok("score_put_notes", obj("track", 1, "part", "melody", "notes", arr(note(0, 96, 60), note(96, 96, 62, 0), note(192, 96, 64))));
		Path f = tmp.resolve("s.json");
		m.ok("score_notes", obj("track", 1, "part", "melody", "from_measure", 1, "to_measure", 1, "out_json", f.toString()));
		JsonObject p = part(m.ok("score_put_notes", obj("track", 2, "part", "melody", "in_json", f.toString(), "pitch_mode", "sounding")),
				"melody");
		assertEquals(3, p.get("read").getAsInt());
		assertEquals(2, p.get("written").getAsInt());
		assertEquals(1, p.get("skipped_silent").getAsInt());
		assertEquals(3, part(m.ok("score_put_notes", obj("track", 2, "part", "chord1", "in_json", f.toString())), "chord1").get("written")
				.getAsInt());

		JsonObject drum = obj("tick", 0, "pos", "1:1:0", "len", 24, "pitch", 41, "name", "F2", "vel", 12, "sounding_pitch",
				com.google.gson.JsonNull.INSTANCE, "sounding_name", com.google.gson.JsonNull.INSTANCE, "silent", false);
		Path d = json("d.json", obj("part", "melody", "notes", arr(drum)));
		m.ok("score_put_notes", obj("track", 3, "part", "melody", "in_json", d.toString(), "pitch_mode", "sounding"));
		assertEquals(List.of("0/24/41/12"), written(3, "melody"));
		JsonObject e = refused("score_put_notes", obj("track", 2, "part", "chord2", "in_json", d.toString(), "pitch_mode", "sounding"),
				"BAD_NOTE");
		assertEquals(0, e.getAsJsonObject("details").get("index").getAsInt());
	}

	// ------------------------------------------------------------------ pipe 3: a file made by a script

	@Test
	public void everyShapeOfAFileGivesWhatInlineGives() throws Exception {
		JsonArray notes = melody(LONG, 60);
		m.ok("score_put_notes", obj("track", 1, "part", "melody", "notes", notes));
		String mml = m.ok("score_mml", obj("track", 1)).get("mml").getAsString();
		Object[] shapes = { notes, obj("notes", notes), obj("made_by", "a script", "parts", obj("chord2", notes, "chord1", new JsonArray())),
				"\uFEFF" + Json.pretty(notes) };
		for (int i = 0; i < shapes.length; i++) {
			m.ok("track_add", obj("name", "copy" + i, "program", 0));
			Path f = json("shape" + i + ".json", shapes[i]);
			JsonObject r = m.ok("score_put_notes", obj("track", 4 + i, "part", "melody", "in_json", f.toString()));
			assertEquals(LONG, part(r, "melody").get("written").getAsInt());
			assertEquals(mml, m.ok("score_mml", obj("track", 4 + i)).get("mml").getAsString());
		}
		// a dry run counts the same and changes nothing
		Path f = json("dry.json", notes);
		m.ok("score_delete_notes", obj("track", 4, "part", "melody", "from_measure", 1, "to_measure", 2000));
		String before = state();
		JsonObject dry = m.ok("score_put_notes", obj("track", 4, "part", "melody", "in_json", f.toString(), "dry_run", true));
		assertTrue(dry.get("dry_run").getAsBoolean());
		assertEquals(LONG, part(dry, "melody").get("written").getAsInt());
		assertEquals(m.chars(1, "melody"), part(dry, "melody").get("chars").getAsInt());
		assertEquals(before, state());
		// all parts of a file in one call, and merge / align reported as counts
		Path three = json("three.json", obj("parts", obj("melody", melody(LONG, 60), "chord1", melody(LONG, 48), "chord2", melody(9, 40))));
		String reply = m.text("score_replace_range", obj("track", 4, "from_measure", 1, "to_measure", measures(LONG), "in_json", three.toString(),
				"in_pick", obj("melody", "melody", "chord1", "chord1", "chord2", "chord2")));
		assertTrue(reply.length() + reply, reply.length() < 1500);
		assertEquals(keys(melody(LONG, 48)), written(4, "chord1"));
		Path off = json("off.json", arr(note(1, 95, 60), note(97, 96, 62)));
		JsonObject al = m.ok("score_put_notes", obj("track", 4, "part", "chord2", "in_json", off.toString(), "align", true, "mode", "merge"));
		assertEquals(obj("count", 3, "max_ticks", 1), al.get("aligned"));
		assertEquals(2, part(al, "chord2").get("written").getAsInt());
		assertTrue(al.toString(), al.getAsJsonObject("existing_notes").size() > 0);
	}

	@Test
	public void mmlFilesImportLikeText() throws Exception {
		m.ok("score_put_notes", obj("track", 1, "part", "melody", "notes", melody(LONG, 60)));
		String mml = m.ok("score_mml", obj("track", 1)).get("mml").getAsString();
		JsonObject inline = m.ok("track_import_mml", obj("mml", mml, "program", 0));
		String reply = m.text("track_import_mml", obj("in_mml", text("a.mml", "\uFEFF" + mml + "\r\n").toString(), "program", 0));
		assertTrue(reply.length() + reply, reply.length() < 1500);
		JsonObject r = Json.parseStrict(reply).getAsJsonObject();
		assertEquals(LONG, r.get("notes").getAsInt());
		assertEquals("178:3:0", part(r, "melody").get("last").getAsString());
		assertEquals(inline.getAsJsonObject("parts").getAsJsonObject("melody").get("chars"), part(r, "melody").get("chars"));
		assertEquals(written(1, "melody"), written(r.get("track").getAsInt(), "melody"));
		// sheets in order, the second one going on in the first one's octave
		JsonArray sheets = arr("MML@o5l8cde,o3c,;", "MML@fga,r4,;");
		int a = m.ok("track_import_mml", obj("sheets", sheets, "program", 0)).get("track").getAsInt();
		int b = m.ok("track_import_mml", obj("in_mml", arr(text("s1.mml", "MML@o5l8cde,o3c,;").toString(),
				text("s2.mml", "MML@fga,r4,;").toString()), "program", 0)).get("track").getAsInt();
		assertEquals(written(a, "melody"), written(b, "melody"));
		assertEquals(6, written(b, "melody").size());
		// a file full of what the parser skips does not fill the reply
		String noise = quietText("track_import_mml", obj("in_mml", text("n.mml", "MML@c" + ("c" + "9".repeat(3000)).repeat(40) + ",,;").toString(),
				"program", 0));
		assertTrue(noise.length() + "", noise.length() < 2500);
	}

	// ------------------------------------------------------------------ the same checks as inline

	@Test
	public void aBadNoteChangesNothingAndIsNamedInTheFile() throws Exception {
		m.put(1, "melody", note(4800, 96, 60));
		JsonObject[] bad = { note(7, 96, 60), note(0, 95, 60), note(-6, 96, 60), note(0, 0, 60), note(0, 96, 200), note(0, 96, 5), note(0, 96, 60, 16),
				note(0, 96, "H9"), note(0, 96, "99999999999"), note(0, 96, "C99999999999"), obj("tick", 0, "len", "x", "pitch", 60),
				obj("tick", 0, "len", 96), obj("len", 96, "pitch", 60), obj("pos", "1:9:0", "len", 96, "pitch", 60),
				obj("tick", 0, "pos", "1:1:0", "len", 96, "pitch", 60), obj("tick", 1.5, "len", 96, "pitch", 60),
				obj("tick", 0, "len", arr(1), "pitch", 60), obj("tick", 0, "len", 96, "pitch", 60, "velo", 3),
				// numbers that used to wrap around to a note inside the score
				note(9223372036854775806L, 96, 60), obj("tick", 0, "len", 96, "pitch", 4294967356L), note(3840000, 96, 60) };
		int scoreSays = 0;
		for (int i = 0; i < bad.length; i++) {
			JsonArray l = melody(9, 60);
			l.set(5, bad[i]);
			JsonObject in = refused("score_put_notes", obj("track", 1, "part", "chord1", "notes", l), "BAD_NOTE");
			for (Object shape : new Object[] { l, obj("notes", l), obj("parts", obj("chord2", l)) }) {
				JsonObject f = refused("score_put_notes", obj("track", 1, "part", "chord1", "in_json", json("bad.json", shape).toString()),
						"BAD_NOTE");
				JsonObject d = f.getAsJsonObject("details");
				assertEquals(f.toString(), 5, d.get("index").getAsInt());
				assertTrue(f.toString(), d.get("file_note").getAsString().endsWith("[5]"));
				assertFalse(f.toString(), d.has("value"));
				if (d.has("part")) { // a note, but none for this score: the reason is the one of the inline argument
					assertEquals("chord1", d.get("part").getAsString());
					assertTrue(f.toString(), in.getAsJsonObject("details").get("reason").getAsString().startsWith(d.get("reason").getAsString()));
					scoreSays++;
				}
			}
		}
		assertEquals("off the grid (2), too low, no such beat, after the longest score (2): three shapes each", 6 * 3, scoreSays);
		// the index is the one in the file, also when other tracks' notes stand between
		Path f = referenceFile();
		JsonObject ref = Json.parseStrict(Files.readString(f)).getAsJsonObject();
		JsonArray all = ref.getAsJsonArray("notes");
		int at = -1;
		int seen = 0;
		for (int i = 0; i < all.size() && at < 0; i++) {
			if (all.get(i).getAsJsonObject().get("track").getAsInt() == 2 && ++seen == 11) {
				at = i;
			}
		}
		assertTrue(at > 11);
		all.get(at).getAsJsonObject().addProperty("len", 7);
		JsonObject e = refused("score_put_notes", file(json("odd.json", ref), "in_pick", 2, "part", "chord1"), "BAD_NOTE");
		assertEquals(at, e.getAsJsonObject("details").get("index").getAsInt());
		assertEquals("notes[" + at + "]", e.getAsJsonObject("details").get("file_note").getAsString());
		assertEquals("2:1:48", e.getAsJsonObject("details").get("file_note_pos").getAsString());
		assertTrue(e.toString(), e.get("message").getAsString().contains("notes[" + at + "], 2:1:48"));
		// a pitch the instrument does not have
		all.get(at).getAsJsonObject().addProperty("len", 24);
		all.get(at).getAsJsonObject().addProperty("pitch", 5);
		e = refused("score_put_notes", obj("track", 2, "part", "chord1", "in_json", json("odd2.json", ref).toString(), "in_pick", 2,
				"pitch_mode", "sounding"), "PITCH_NOT_PRODUCIBLE");
		assertEquals(at, e.getAsJsonObject("details").get("index").getAsInt());
	}

	@Test
	public void overlapsAreRefusedWithAFewPairs() throws Exception {
		m.ok("score_put_notes", obj("track", 1, "part", "melody", "notes", melody(LONG, 60)));
		Path f = json("again.json", melody(LONG, 60));
		JsonObject e = refused("score_put_notes", file(f), "OVERLAP");
		assertEquals(5, e.getAsJsonObject("details").getAsJsonArray("pairs").size());
		assertEquals(LONG, e.getAsJsonObject("details").get("pairs_total").getAsInt());
		assertEquals("[0]", e.getAsJsonObject("details").get("file_note").getAsString());
		assertEquals(obj("index", 1, "pos", "1:1:48"), e.getAsJsonObject("details").getAsJsonArray("pairs").get(1));
		// notes of one file against each other (two voices on one track)
		JsonArray two = melody(20, 60);
		two.add(note(384, 24, 40));
		e = refused("score_put_notes", obj("track", 1, "part", "chord1", "in_json", json("two.json", two).toString()), "OVERLAP");
		assertEquals("input", e.getAsJsonObject("details").get("between").getAsString());
		assertEquals("2:1:0", e.getAsJsonObject("details").get("file_note_pos").getAsString());
		assertEquals(obj("a_index", 9, "b_index", 20, "pos", "2:1:0"), e.getAsJsonObject("details").getAsJsonArray("pairs").get(0));
	}

	@Test
	public void argumentsThatDoNotGoTogether() throws Exception {
		Path f = json("n.json", melody(3, 60));
		JsonArray n = melody(3, 60);
		Path mml = text("a.mml", "MML@c,,;");
		refused("score_put_notes", file(f, "notes", n), "BAD_ARGUMENT");
		refused("score_put_notes", file(f, "notes", new JsonArray()), "BAD_ARGUMENT");
		refused("score_put_notes", obj("track", 1, "part", "melody"), "BAD_ARGUMENT");
		refused("score_put_notes", obj("track", 1, "part", "melody", "notes", n, "in_pick", 1), "BAD_ARGUMENT");
		refused("score_put_notes", file(f, "in_pick", 1), "BAD_ARGUMENT");
		refused("score_put_notes", file(f, "in_pick", "melody"), "BAD_ARGUMENT");
		refused("score_put_notes", file(f, "in_pick", true), "BAD_ARGUMENT");
		JsonObject range = obj("track", 1, "from_measure", 1, "to_measure", 1);
		refused("score_replace_range", range, "BAD_ARGUMENT");
		range.addProperty("in_json", f.toString());
		refused("score_replace_range", range, "BAD_ARGUMENT"); // which part?
		range.add("in_pick", new JsonObject());
		refused("score_replace_range", range, "BAD_ARGUMENT");
		range.add("in_pick", obj("melody", "notes", "Melody", "notes"));
		refused("score_replace_range", range, "BAD_ARGUMENT");
		range.add("in_pick", obj("melody", "notes"));
		range.add("parts", obj("chord1", n));
		refused("score_replace_range", range, "BAD_ARGUMENT");
		range.remove("parts");
		assertEquals(3, part(m.ok("score_replace_range", range), "melody").get("written").getAsInt());
		refused("track_import_mml", obj("program", 0, "in_mml", mml.toString(), "mml", "MML@c,,;"), "BAD_ARGUMENT");
		refused("track_import_mml", obj("program", 0, "in_mml", mml.toString(), "sheets", arr("MML@c,,;")), "BAD_ARGUMENT");
		refused("track_import_mml", obj("program", 0, "in_mml", new JsonArray()), "BAD_ARGUMENT");
		refused("track_import_mml", obj("program", 0, "in_mml", arr(1)), "BAD_ARGUMENT");
	}

	// ------------------------------------------------------------------ an untrusted file

	@Test
	public void filesOverACapAreRefused() throws Exception {
		Path big = tmp.resolve("big.json");
		try (RandomAccessFile r = new RandomAccessFile(big.toFile(), "rw")) {
			r.setLength(NotesFile.MAX_BYTES + 1L);
		}
		JsonObject e = refused("score_put_notes", file(big), "BAD_ARGUMENT");
		assertEquals(NotesFile.MAX_BYTES, e.getAsJsonObject("details").get("max_bytes").getAsInt());
		assertTrue(e.toString(), e.get("message").getAsString().contains(String.valueOf(NotesFile.MAX_BYTES)));
		// one note too many, spread over two parts
		String n = "{\"tick\":0,\"len\":6,\"pitch\":60},";
		String half = "[" + n.repeat(NotesFile.MAX_NOTES / 2) + "{\"tick\":0,\"len\":6,\"pitch\":60}]";
		e = refused("score_put_notes", file(json("many.json", "{\"parts\":{\"melody\":" + half + ",\"chord1\":" + half + "}}"), "in_pick",
				"melody"), "BAD_ARGUMENT");
		assertEquals(NotesFile.MAX_NOTES, e.getAsJsonObject("details").get("max_notes").getAsInt());
		// nested too deep: as a note, as a skipped member; a very long value; a very long number; a very long name
		String deep = "[".repeat(100_000);
		e = refused("score_put_notes", file(json("deep1.json", deep)), "PARSE_FAILED");
		assertTrue(e.toString(), e.get("message").getAsString().contains(String.valueOf(NotesFile.MAX_DEPTH)));
		refused("score_put_notes", file(json("deep2.json", "{\"grid\":" + deep)), "PARSE_FAILED");
		refused("score_put_notes", file(json("long1.json", "[{\"tick\":0,\"len\":96,\"pitch\":\"" + "C".repeat(1_000_000) + "\"}]")), "BAD_NOTE");
		refused("score_put_notes", file(json("long2.json", "[{\"tick\":" + "9".repeat(1_000_000) + ",\"len\":96,\"pitch\":60}]")), "PARSE_FAILED");
		refused("score_put_notes", file(json("long3.json", "[{\"" + "k".repeat(1_000_000) + "\":0}]")), "BAD_NOTE");
		refused("score_put_notes", file(json("exp.json", "[{\"tick\":0,\"len\":96,\"pitch\":1e999999999}]")), "BAD_NOTE");
		refused("score_put_notes", file(json("exp2.json", "[{\"tick\":0,\"len\":1e-999999999,\"pitch\":60}]")), "BAD_NOTE");

		Path mml = tmp.resolve("big.mml");
		try (RandomAccessFile r = new RandomAccessFile(mml.toFile(), "rw")) {
			r.setLength(NotesFile.MAX_MML_BYTES + 1L);
		}
		e = refused("track_import_mml", obj("program", 0, "in_mml", mml.toString()), "BAD_ARGUMENT");
		assertEquals(NotesFile.MAX_MML_BYTES, e.getAsJsonObject("details").get("max_bytes").getAsInt());
		// the cap is for the call, not for each file
		String half2 = text("half.mml", "MML@" + " ".repeat(NotesFile.MAX_MML_BYTES / 2) + "c,,;").toString();
		refused("track_import_mml", obj("program", 0, "in_mml", arr(half2, half2)), "BAD_ARGUMENT");
		e = refused("track_import_mml", obj("program", 0, "in_mml", text("many.mml", "MML@" + "c".repeat(NotesFile.MAX_NOTES + 1) + ",,;")
				.toString()), "BAD_ARGUMENT");
		assertEquals(NotesFile.MAX_NOTES, e.getAsJsonObject("details").get("max_notes").getAsInt());
	}

	/** At the caps the server still answers in reasonable time. */
	@Test(timeout = 120_000)
	public void filesAtTheCapAreHandled() throws Exception {
		JsonArray notes = new JsonArray();
		for (int i = 0; i < NotesFile.MAX_NOTES; i++) {
			notes.add(note(i * 48L, 24, 60 + i % 12, 8));
		}
		long t0 = System.nanoTime();
		JsonObject r = m.ok("score_put_notes", file(json("cap.json", notes)));
		System.err.println("[notesfile] " + NotesFile.MAX_NOTES + " notes into one part: " + (System.nanoTime() - t0) / 1_000_000 + " ms");
		assertEquals(NotesFile.MAX_NOTES, part(r, "melody").get("written").getAsInt());
		// worst cases for the MML parser: a tempo command after every rest, and one endless token
		int n = NotesFile.MAX_NOTES / 5; // quadratic: 5 s at the cap (24,998)
		t0 = System.nanoTime();
		m.call("track_import_mml", obj("program", 0, "in_mml", text("t.mml", "MML@c" + "r64t99r64t98".repeat(n / 2) + ",,;").toString()));
		System.err.println("[notesfile] " + n + " tempo commands: " + (System.nanoTime() - t0) / 1_000_000 + " ms");
		t0 = System.nanoTime();
		for (String body : new String[] { "c" + "1".repeat(1_000_000), "c" + "&".repeat(1_000_000), "c" + "<>".repeat(500_000), "v" + "1".repeat(1_000_000)
				+ "c", "c" + ".".repeat(1_000_000), "c" + "v9".repeat(500_000) }) {
			String reply = quietText("track_import_mml", obj("program", 0, "in_mml", text("w.mml", "MML@" + body + ",,;").toString()));
			assertTrue(reply.length() + ": " + reply.substring(0, Math.min(500, reply.length())), reply.length() < 3000);
		}
		System.err.println("[notesfile] six 1 MB MML texts: " + (System.nanoTime() - t0) / 1_000_000 + " ms");
	}

	/** The path check is the one of reference_load: same refusals, same links followed. */
	@Test
	public void pathsAreCheckedAsInReferenceLoad() throws Exception {
		Path f = json("ok.json", melody(3, 60));
		Path mid = midi();
		Path mml = text("ok.mml", "MML@c,,;");
		List<String> odd = new ArrayList<>();
		if (PathGuardToolsTest.WINDOWS) {
			odd.addAll(List.of("\\\\attacker.invalid\\share\\%s", "//attacker.invalid/share/%s", "\\\\localhost\\C$\\%s", "\\\\?\\C:\\%s",
					"\\\\?\\UNC\\attacker.invalid\\share\\%s", "\\\\.\\pipe\\%s", "C:\\%s:stream", "C:\\%s::$DATA", "C:\\nul\\%s", "C:\\con.%s",
					"COM1 .%s"));
		}
		odd.add("\0%s");
		List<String> codes = new ArrayList<>();
		for (String o : odd) {
			Object[] ref = m.call("reference_load", obj("path", o.replace("%s", "a.mid")));
			assertTrue(o, (Boolean) ref[0]);
			String code = ((JsonObject) ref[1]).get("error").getAsString();
			assertTrue(o + " " + code, List.of(PathGuard.NETWORK_PATH, "BAD_PATH").contains(code));
			codes.add(code);
			refused("score_put_notes", obj("track", 1, "part", "melody", "in_json", o.replace("%s", "a.json")), code);
			refused("score_replace_range", obj("track", 1, "from_measure", 1, "to_measure", 1, "in_json", o.replace("%s", "a.json"),
					"in_pick", obj("melody", "notes")), code);
			refused("track_import_mml", obj("program", 0, "in_mml", o.replace("%s", "a.mml")), code);
			refused("track_import_mml", obj("program", 0, "in_mml", arr(mml.toString(), o.replace("%s", "a.mml"))), code);
		}
		if (PathGuardToolsTest.WINDOWS) {
			assertEquals(List.of(PathGuard.NETWORK_PATH, PathGuard.NETWORK_PATH, PathGuard.NETWORK_PATH), codes.subList(0, 3));
		}
		// a folder link to a local folder is followed by both: no more and no less than reference_load reads
		Path link = tmp.resolveSibling(tmp.getFileName() + "-link");
		if (PathGuardToolsTest.WINDOWS && OmrToolsTest.junction(link, tmp)) {
			try {
				m.ok("reference_load", obj("path", link.resolve(mid.getFileName()).toString()));
				m.ok("score_put_notes", file(link.resolve(f.getFileName())));
				m.ok("track_import_mml", obj("program", 0, "in_mml", link.resolve(mml.getFileName()).toString()));
			} finally {
				Files.delete(link); // the junction, not the folder
			}
		}
		refused("score_put_notes", file(tmp.resolve("none.json")), "FILE_NOT_FOUND");
		refused("score_put_notes", file(tmp), "IO_ERROR");
		refused("track_import_mml", obj("program", 0, "in_mml", tmp.resolve("none.mml").toString()), "FILE_NOT_FOUND");
	}

	/** Whatever a file that is not notes says, an error does not repeat it. */
	@Test
	public void errorsNeverQuoteTheFile() throws Exception {
		String s = SECRET;
		String[] files = { s, "password=" + s, "\"" + s + "\"", "{\"" + s + "\": 1}", "{\"token\": \"" + s + "\"}", "{\"" + s + "\": }",
				"{\"a\": {\"" + s + "\": [tru]}}", "[\"" + s + "\"]", "[{\"" + s + "\": 1}]", "[{\"user\": \"" + s + "\"}]", "[[\"" + s + "\"]]",
				"{\"notes\": \"" + s + "\"}", "{\"notes\": {\"" + s + "\": []}}", "{\"notes\": [], \"notes\": [\"" + s + "\"]}",
				"{\"parts\": {\"" + s + "\": []}}", "{\"parts\": \"" + s + "\"}", "{\"part\": \"" + s + "\", \"notes\": [{\"" + s + "\": 1}]}",
				"{\"part\": \"" + s + "\", \"notes\": [], \"parts\": {}}", "[] " + s, "[{\"tick\": 0, \"" + s, "", "\u0000" + s,
				"[{\"velocity15\": 3, \"track\": \"" + s + "\", \"pitch\": 60}]", "# " + s + "\n[]", "[{\"tick\": 0, \"len\": 96, \"pitch\": " + s + "}]" };
		for (String x : files) {
			JsonObject args = file(text("x.json", x));
			String before = state();
			String reply = m.text("score_put_notes", args);
			assertFalse(x + " -> " + reply, reply.contains(s) || reply.contains("hunter") || reply.contains("Zq7"));
			String code = Json.parseStrict(reply).getAsJsonObject().get("error").getAsString();
			assertTrue(x + " -> " + reply, List.of("PARSE_FAILED", "BAD_NOTE").contains(code));
			assertEquals(before, state());
		}
		JsonObject e = refused("score_put_notes", file(text("line.json", "[\n  {\"tick\": 0,\n   " + s + "}]")), "PARSE_FAILED");
		assertEquals(3, e.getAsJsonObject("details").get("line").getAsInt());
		Path latin = tmp.resolve("latin.json");
		Files.write(latin, ("[] " + s + "\u00e9").getBytes(StandardCharsets.ISO_8859_1));
		assertFalse(refused("score_put_notes", file(latin), "PARSE_FAILED").toString().contains(s));
		Files.write(latin, ("MML@c,,;" + s + "\u00e9").getBytes(StandardCharsets.ISO_8859_1));
		assertFalse(refused("track_import_mml", obj("program", 0, "in_mml", latin.toString()), "PARSE_FAILED").toString().contains(s));

		for (String x : new String[] { s, "password: " + s, "MML@c,,;" + s, "MML@" + s + ",,;", "MML@,,;", "MML@c,,,," + s + ";", "",
				"MML@cv99999999999,,;", "MML@c" + s }) {
			String before = state();
			String reply = m.text("track_import_mml", obj("program", 0, "in_mml", text("x.mml", x).toString()));
			assertFalse(x + " -> " + reply, reply.contains("hunter") || reply.contains("Zq7") || reply.contains("99999"));
			assertEquals(x + " -> " + reply, "BAD_ARGUMENT", Json.parseStrict(reply).getAsJsonObject().get("error").getAsString());
			assertEquals(before, state());
		}
		e = m.err("track_import_mml", obj("program", 0, "in_mml", text("x.mml", "MML@ccc,cc!c,;").toString()), "BAD_ARGUMENT");
		assertEquals(obj("sheet", 1, "part", "chord1", "index", 2), e.getAsJsonObject("details").getAsJsonArray("bad_chars").get(0));
	}

	/** The reply of a call and everything the bridge printed during it. */
	private String said(String tool, JsonObject args) {
		PrintStream err = System.err;
		PrintStream out = System.out;
		ByteArrayOutputStream b = new ByteArrayOutputStream();
		PrintStream p = new PrintStream(b, true, StandardCharsets.UTF_8);
		System.setErr(p);
		System.setOut(p);
		try {
			String reply = m.text(tool, args);
			assertTrue("the log is part of this", b.toString(StandardCharsets.UTF_8).contains("tools/call") || b.size() == 0);
			return reply + "\n" + b.toString(StandardCharsets.UTF_8);
		} finally {
			System.setErr(err);
			System.setOut(out);
		}
	}

	/** A marker as a word (no note file has it) and one of digits (it passes as the text of a number). */
	private static final String WORD = "QZXQYXYZ";
	private static final String DIGITS = "31337";

	private void saysNothing(String tool, JsonObject args, String file) {
		String s = said(tool, args);
		assertFalse(file + " -> " + s, s.contains(WORD) || s.contains(DIGITS) || s.contains(WORD.substring(0, 4)));
	}

	/** Neither a reply nor the log repeats the file: not a value of a note, not a note, not a token of MML. */
	@Test
	public void nothingOfTheFileComesBack() throws Exception {
		m.put(1, "melody", note(0, 96, 60));
		// every value a note can have, with a marker in it, in each kind of note, picked and not picked
		JsonObject inline = note(384, 96, 60);
		JsonObject score = obj("tick", 384, "pos", "2:1:0", "len", 96, "pitch", 60, "name", "C4", "vel", 8, "sounding_pitch", 72,
				"sounding_name", "C5", "silent", false);
		JsonObject reference = obj("track", 1, "channel", 0, "pitch", 60, "name", "C4", "velocity", 64, "velocity15", 8, "tick", 384,
				"len", 96, "pos", "2:1:0", "measure", 2, "src_tick", 384, "src_len", 96, "exact_tick", 384, "exact_len", 96);
		Object[] marks = { WORD, DIGITS, "1:1:" + WORD, "1:" + DIGITS + ":0", DIGITS + ":1:0", "2:1:" + DIGITS, "4&" + DIGITS, "4&" + WORD,
				"C" + DIGITS, "C4" + WORD, 31337, 3133731337L, -31337, 31337.5, obj(WORD, DIGITS), arr(WORD), true };
		int refused = 0;
		for (JsonObject n : List.of(inline, score, reference)) {
			List<String> keys = new ArrayList<>(n.keySet());
			keys.add("pos");
			keys.add(WORD);
			for (String k : keys) {
				for (Object mark : marks) {
					JsonObject bad = n.deepCopy();
					JsonObject v = obj("v", mark);
					bad.add(k, v.get("v"));
					if (n == inline && k.equals("pos")) {
						bad.remove("tick");
					}
					String f = Json.pretty(obj("parts", obj("melody", arr(note(0, 96, 60), bad))));
					for (String mode : new String[] { "written", "sounding" }) {
						saysNothing("score_put_notes", obj("track", 2, "part", "chord1", "in_json", json("v.json", f).toString(), "pitch_mode",
								mode, "dry_run", true), f);
					}
					refused += (Boolean) m.call("score_put_notes", obj("track", 2, "part", "chord1", "in_json", tmp.resolve("v.json")
							.toString(), "dry_run", true))[0] ? 1 : 0;
					if (mark.equals(WORD) || mark.equals("1:" + DIGITS + ":0")) {
						f = Json.pretty(obj("parts", obj("melody", arr(note(0, 96, 60)), "chord1", arr(bad))));
						saysNothing("score_replace_range", obj("track", 2, "from_measure", 1, "to_measure", 1, "in_json", json("v.json", f)
								.toString(), "in_pick", obj("melody", "melody")), f);
					}
				}
			}
		}
		assertTrue("refused: " + refused, refused > 300);
		// a file that is no notes, and one whose head has marks
		for (String f : new String[] { WORD, "\"" + WORD + "\"", "{\"" + WORD + "\": " + DIGITS + "}", "[" + WORD + "]", "[1, \"" + WORD + "\"]",
				"{\"notes\": [], \"part\": \"" + WORD + "\", \"mode\": \"" + WORD + "\", \"resolution\": " + DIGITS + ", \"truncated\": true, \"total\": "
						+ DIGITS + "}",
				"{\"parts\": {\"" + WORD + "\": []}}", "{\"voices\": [{\"" + WORD + "\": 1}]}", "[{\"tick\": 0, \"" + WORD, "MML@" + WORD }) {
			saysNothing("score_put_notes", file(text("n.json", f)), f);
		}
		// errors about good notes: an index and a position, not the note
		m.put(1, "chord2", note(384, 90, 59, 13));
		Path good = json("good.json", arr(note(0, 96, 60), note(384, 90, 61, 11)));
		JsonObject e = refused("score_put_notes", file(good, "part", "chord2"), "OVERLAP");
		assertEquals(arr(obj("index", 1, "pos", "2:1:0")), e.getAsJsonObject("details").get("pairs"));
		e = refused("score_replace_range", obj("track", 1, "from_measure", 1, "to_measure", 1, "in_json", good.toString(), "in_pick",
				obj("melody", "notes")), "OUT_OF_RANGE");
		assertFalse(e.toString(), e.getAsJsonObject("details").has("note"));

		// MML: what the parser skips is counted and placed, in a reply that says ok
		int imported = 0;
		for (String body : new String[] { "cv31337c", "cc31337c", "cl31337c", "co31337c", "ct31337c", "cn31337c", "cr31337c", "cv99999931337c",
				"cn99999931337c", "cc4&31337d", "c<31337>31337c", "co99999931337c", "cl99999931337c", "ct99999931337c", "c31337", "31337" }) {
			for (String f : new String[] { "MML@" + body + ",,;", "MML@c," + body + ";", "MML@" + body + "!" + WORD + ";", body, "MML@c;" + body }) {
				saysNothing("track_import_mml", obj("program", 0, "in_mml", text("m.mml", f).toString()), f);
				if (m.ok("track_list", null).getAsJsonArray("tracks").size() > 3) {
					m.ok("track_delete", obj("track", 4));
					imported++;
				}
			}
		}
		assertTrue("imported: " + imported, imported > 15);
		JsonObject r = m.ok("track_import_mml", obj("program", 0, "in_mml", text("m.mml", "MML@cv31337cc31337,o4t31337d;").toString()));
		assertEquals(3, r.get("parse_warning_count").getAsInt());
		assertEquals(arr(obj("part", "melody", "sheet", 1, "index", 1, "command", "volume"),
				obj("part", "melody", "sheet", 1, "index", 8, "command", "note"),
				obj("part", "chord1", "sheet", 1, "index", 2, "command", "tempo")), r.get("parse_warnings"));
		// inline the caller gave the text: it is told what was wrong with it
		assertEquals("v31337", m.ok("track_import_mml", obj("program", 0, "mml", "MML@cv31337c,,;")).getAsJsonArray("parse_warnings").get(0)
				.getAsJsonObject().get("token").getAsString());
	}

	/** What the parser prints is dropped, what another thread prints meanwhile is not. */
	@Test
	public void onlyTheImportIsSilent() throws Exception {
		PrintStream err = System.err;
		ByteArrayOutputStream b = new ByteArrayOutputStream();
		System.setErr(new PrintStream(b, true, StandardCharsets.UTF_8));
		try {
			NotesFile.unprinted(() -> {
				Thread other = new Thread(() -> System.err.println("다른 일"));
				other.start();
				try {
					other.join();
				} catch (InterruptedException e) {
					throw new IllegalStateException(e);
				}
				System.err.println(WORD);
				System.out.println(WORD);
				return null;
			});
			System.err.println("after");
		} finally {
			System.setErr(err);
		}
		assertEquals(List.of("다른 일", "after"), b.toString(StandardCharsets.UTF_8).lines().toList());
	}

	/** Two values under one name: no guessing which one counts. */
	@Test
	public void aNameThatIsThereTwiceIsRefused() throws Exception {
		String n = "\"tick\": 0, \"len\": 96, \"pitch\": 61";
		for (String twice : new String[] { "{" + n + ", \"pitch\": 999}", "{\"pitch\": 999, " + n + "}", "{" + n + ", \"pitch\": 61}",
				"{" + n + ", \"\\u0070itch\": 62}", "{" + n + ", \"vel\": 3, \"vel\": null}",
				"{" + n + ", \"sounding_pitch\": 73, \"name\": \"C4\", \"name\": \"C5\"}" }) {
			JsonObject e = refused("score_put_notes", file(text("t.json", "[{\"tick\": 96, \"len\": 96, \"pitch\": 60}, " + twice + "]")), "BAD_NOTE");
			assertEquals("[1]", e.getAsJsonObject("details").get("file_note").getAsString());
			assertTrue(e.toString(), e.get("message").getAsString().contains("두 번"));
		}
		for (String head : new String[] { "\"notes\": [], \"notes\": [{" + n + "}]", "\"part\": \"melody\", \"part\": \"song\", \"notes\": [{" + n + "}]",
				"\"resolution\": 96, \"notes\": [{" + n + "}], \"resolution\": 480", "\"parts\": {\"melody\": [], \"melody\": [{" + n + "}]}",
				"\"voices\": [{\"notes\": [], \"notes\": [{" + n + "}]}]", "\"truncated\": true, \"truncated\": false, \"notes\": [{" + n + "}]",
				"\"mode\": \"drum\", \"mode\": \"voice\", \"notes\": [{" + n + "}]" }) {
			refused("score_put_notes", file(text("t.json", "{" + head + "}")), "PARSE_FAILED");
		}
		assertEquals(1, part(m.ok("score_put_notes", file(text("t.json", "[{" + n + "}]"))), "melody").get("written").getAsInt());
	}

	/** Windows tools write a byte order mark at the start of a UTF-8 text. */
	@Test
	public void aByteOrderMarkIsAccepted() throws Exception {
		byte[] mark = { (byte) 0xEF, (byte) 0xBB, (byte) 0xBF };
		Path f = tmp.resolve("bom.json");
		Files.write(f, mark);
		Files.writeString(f, Json.pretty(obj("notes", melody(9, 60))), StandardOpenOption.APPEND);
		assertEquals(9, part(m.ok("score_put_notes", file(f)), "melody").get("written").getAsInt());
		assertEquals(keys(melody(9, 60)), written(1, "melody"));
		Path t = tmp.resolve("bom.mml");
		Files.write(t, mark);
		Files.writeString(t, "MML@cde,,;", StandardOpenOption.APPEND);
		assertEquals(3, m.ok("track_import_mml", obj("program", 0, "in_mml", t.toString())).get("notes").getAsInt());
		// one: the JSON reader would skip a second one by itself
		for (int more = 2; more <= 3; more++) {
			Files.writeString(f, "\uFEFF".repeat(more) + Json.pretty(melody(9, 60)));
			refused("score_put_notes", file(f, "part", "chord1"), "PARSE_FAILED");
			refused("score_replace_range", obj("track", 1, "from_measure", 1, "to_measure", 1, "in_json", f.toString(), "in_pick",
					obj("chord1", "notes")), "PARSE_FAILED");
			Files.writeString(t, "\uFEFF".repeat(more) + "MML@cde,,;");
			refused("track_import_mml", obj("program", 0, "in_mml", t.toString()), "BAD_ARGUMENT");
		}
	}

	private interface Change {
		void to(Path file) throws IOException;
	}

	/** The file is changed once, after its first bytes were read. */
	private static BiFunction<Path, InputStream, InputStream> changing(Change change) {
		return (path, in) -> new FilterInputStream(in) {
			private boolean done;

			@Override
			public int read(byte[] b, int off, int len) throws IOException {
				int n = super.read(b, off, done ? len : Math.min(len, 20));
				if (!done) {
					done = true;
					change.to(path);
				}
				return n;
			}
		};
	}

	/**
	 * Half of an old text and half of a new one can be a good file. Whatever another program does while the file is read, the
	 * score gets the text as it was, or nothing.
	 */
	@Test
	public void aFileThatChangesWhileItIsReadIsOneTextOrRefused() throws Exception {
		String text = "[{\"tick\": 0, \"len\": 96, \"pitch\": 60}]" + " ".repeat(40);
		String mml = "MML@cdefgab,cdefgab,cdefgab;" + " ".repeat(40);
		FileTime old = FileTime.fromMillis(1_600_000_000_000L);
		Change grows = p -> Files.writeString(p, "\n", StandardOpenOption.APPEND);
		// same size, same times: nothing but the text itself tells the two apart
		Change inPlace = p -> {
			byte[] b = Files.readString(p).replace("60", "61").replace("b", "a").getBytes(StandardCharsets.UTF_8);
			try (RandomAccessFile r = new RandomAccessFile(p.toFile(), "rw")) {
				r.write(b);
			} finally {
				Files.setLastModifiedTime(p, old);
			}
		};
		Change shrinks = p -> Files.writeString(p, Files.readString(p).trim());
		Change cut = p -> {
			try (RandomAccessFile r = new RandomAccessFile(p.toFile(), "rw")) {
				r.setLength(r.length() - 20);
			}
		};
		Change replaced = p -> {
			Path other = Files.writeString(p.resolveSibling("other"), "[] ");
			Files.move(other, p, StandardCopyOption.REPLACE_EXISTING);
		};
		Change touched = p -> Files.setLastModifiedTime(p, FileTime.fromMillis(1_700_000_000_000L));
		List<Change> all = List.of(grows, inPlace, shrinks, cut, replaced, touched);
		BiFunction<Path, InputStream, InputStream> normal = NotesFile.reading;
		try {
			for (Change c : all) {
				boolean stopped = c == grows || c == inPlace; // the system refuses the write; the others show in size or time
				if (stopped && !PathGuardToolsTest.WINDOWS) {
					continue; // a lock is only a request there
				}
				for (String route : new String[] { "score_put_notes", "score_replace_range", "track_import_mml" }) {
					String what = "change " + all.indexOf(c) + ", " + route;
					boolean sheet = route.equals("track_import_mml");
					Path f = text("moving" + (sheet ? ".mml" : ".json"), sheet ? mml : text);
					Files.setLastModifiedTime(f, old);
					JsonObject args = sheet ? obj("program", 0, "in_mml", f.toString()) : route.equals("score_put_notes") ? file(f)
							: obj("track", 1, "from_measure", 1, "to_measure", 1, "in_json", f.toString(), "in_pick", obj("melody", "notes"));
					boolean[] refusedToWriter = new boolean[1];
					NotesFile.reading = changing(p -> {
						try {
							c.to(p);
						} catch (IOException e) {
							refusedToWriter[0] = true;
						}
					});
					if (stopped) {
						JsonObject r = m.ok(route, args);
						List<String> got = written(sheet ? r.get("track").getAsInt() : 1, "melody");
						assertEquals(what, sheet ? 7 : 1, got.size());
						assertTrue(what + ": " + got, got.get(got.size() - 1).contains(sheet ? "/71/" : "/60/")); // as it was at first
						assertEquals(what, sheet ? mml : text, Files.readString(f));
						assertTrue(what, refusedToWriter[0]);
						if (sheet) {
							m.ok("track_delete", obj("track", r.get("track").getAsInt()));
						}
					} else {
						JsonObject e = refused(route, args, "IO_ERROR");
						assertTrue(what + ": " + e, e.getAsJsonObject("details").get("changed").getAsBoolean());
					}
					// the lock is gone with the call, and a file at rest is read
					NotesFile.reading = changing(p -> {});
					text("moving" + (sheet ? ".mml" : ".json"), sheet ? mml : text);
					m.ok("score_delete_notes", obj("track", 1, "part", "melody", "from_measure", 1, "to_measure", 9));
					JsonObject r = m.ok(route, args);
					if (sheet) {
						m.ok("track_delete", obj("track", r.get("track").getAsInt()));
					}
					m.ok("score_delete_notes", obj("track", 1, "part", "melody", "from_measure", 1, "to_measure", 9));
				}
			}
		} finally {
			NotesFile.reading = normal;
		}
	}

	/** A file that another handle has locked is being written: no half of it is read. */
	@Test
	public void aLockedFileIsRefused() throws Exception {
		Path f = json("locked.json", melody(3, 60));
		Path mml = text("locked.mml", "MML@cde,,;");
		try (FileChannel a = FileChannel.open(f, StandardOpenOption.WRITE); FileLock x = a.lock();
				FileChannel b = FileChannel.open(mml, StandardOpenOption.WRITE); FileLock y = b.lock()) {
			for (JsonObject e : List.of(refused("score_put_notes", file(f), "IO_ERROR"), refused("score_replace_range", obj("track", 1,
					"from_measure", 1, "to_measure", 1, "in_json", f.toString(), "in_pick", obj("melody", "notes")), "IO_ERROR"),
					refused("track_import_mml", obj("program", 0, "in_mml", mml.toString()), "IO_ERROR"))) {
				assertTrue(e.toString(), e.getAsJsonObject("details").get("locked").getAsBoolean());
			}
		}
		m.ok("score_put_notes", file(f));
		m.ok("track_import_mml", obj("program", 0, "in_mml", mml.toString()));
	}

	/** {@code silent} and {@code drum} decide what is written and what is warned of: a text or a number there is no answer. */
	@Test
	public void aFlagThatIsNoBooleanRefusesTheFile() throws Exception {
		JsonObject score = obj("tick", 0, "pos", "1:1:0", "len", 96, "pitch", 60, "name", "C4", "vel", 0, "sounding_pitch",
				com.google.gson.JsonNull.INSTANCE, "sounding_name", com.google.gson.JsonNull.INSTANCE, "silent", true);
		JsonObject reference = obj("track", 1, "tick", 0, "len", 96, "pitch", 60, "velocity15", 8, "drum", true);
		for (JsonObject n : List.of(score, reference)) {
			String k = n == score ? "silent" : "drum";
			JsonArray good = arr(n);
			m.ok("score_put_notes", obj("track", 3, "part", "melody", "in_json", json("f.json", good).toString(), "pitch_mode", "sounding",
					"dry_run", true));
			for (Object flag : new Object[] { "true", "false", "", 1, 0, arr("true"), com.google.gson.JsonNull.INSTANCE }) {
				JsonObject bad = n.deepCopy();
				bad.add(k, obj("v", flag).get("v"));
				JsonObject e = refused("score_put_notes", obj("track", 3, "part", "melody", "in_json", json("f.json", arr(n, bad)).toString(),
						"pitch_mode", "sounding"), "BAD_NOTE");
				assertEquals("[1]", e.getAsJsonObject("details").get("file_note").getAsString());
				assertTrue(e.toString(), e.getAsJsonObject("details").get("reason").getAsString().startsWith(k));
				Path f = json("f.json", obj("voices", arr(obj("notes", good), obj("notes", arr(bad)))));
				e = refused("score_put_notes", obj("track", 3, "part", "melody", "in_json", f.toString(), "in_pick", 1), "BAD_NOTE");
				assertEquals("voices[1].notes[0]", e.getAsJsonObject("details").get("file_note").getAsString());
				refused("score_replace_range", obj("track", 3, "from_measure", 1, "to_measure", 1, "in_json", f.toString(), "in_pick",
						obj("melody", 1)), "BAD_NOTE");
			}
		}
	}

	/** A member of the head with a value of another kind says nothing; the notes are read. */
	@Test
	public void oddValuesInTheHeadAreSkipped() throws Exception {
		for (String k : new String[] { "resolution", "total", "truncated", "mode", "part" }) {
			for (Object v : new Object[] { "x", "480", 1.5, true, arr(1, arr(2)), obj("a", obj("b", 1)), com.google.gson.JsonNull.INSTANCE }) {
				Path f = json("head.json", obj(k, v, "notes", melody(9, 60), "after", 1));
				assertEquals(k + ": " + v, 9, part(m.ok("score_put_notes", file(f, "dry_run", true)), "melody").get("written").getAsInt());
			}
		}
	}

	/** A note that is none refuses the file, also in a part, a voice or a track that is not asked for. */
	@Test
	public void aBadNoteThatIsNotPickedRefusesTheFile() throws Exception {
		JsonArray good = melody(9, 60);
		Object[] bad = { note(0, 96, 999), note(0, 96, "H4"), note(0, 0, 60), obj("tick", 0, "len", "x", "pitch", 60), note(-6, 96, 60), note(0, 96, 60, 16),
				obj("pos", "1-1-0", "len", 96, "pitch", 60), obj("tick", 0, "len", 96), obj("len", 96, "pitch", 60), 5, arr(), "note",
				obj("tick", 0, "len", 96, "pitch", 60, "velo", 3) };
		for (Object b : bad) {
			JsonArray l = melody(4, 48);
			l.set(3, obj("v", b).get("v"));
			Path f = json("p.json", obj("parts", obj("melody", good, "chord1", l)));
			JsonObject e = refused("score_put_notes", file(f, "in_pick", "melody"), "BAD_NOTE");
			assertEquals("parts.chord1[3]", e.getAsJsonObject("details").get("file_note").getAsString());
			e = refused("score_replace_range", obj("track", 1, "from_measure", 1, "to_measure", 1, "in_json", f.toString(), "in_pick",
					obj("melody", "melody")), "BAD_NOTE");
			assertEquals("parts.chord1[3]", e.getAsJsonObject("details").get("file_note").getAsString());
		}
		JsonObject ref = Json.parseStrict(Files.readString(referenceFile())).getAsJsonObject();
		JsonArray all = ref.getAsJsonArray("notes");
		JsonObject last = all.get(all.size() - 1).getAsJsonObject();
		assertTrue(last.get("track").getAsInt() != 2);
		Path f = json("r.json", ref);
		m.ok("score_put_notes", file(f, "in_pick", 2, "dry_run", true));
		last.addProperty("len", "x");
		JsonObject e = refused("score_put_notes", file(json("r.json", ref), "in_pick", 2), "BAD_NOTE");
		assertEquals("notes[" + (all.size() - 1) + "]", e.getAsJsonObject("details").get("file_note").getAsString());
		JsonObject v = all.get(0).getAsJsonObject().deepCopy();
		JsonObject w = v.deepCopy();
		w.remove("track");
		e = refused("score_put_notes", file(json("v.json", obj("voices", arr(obj("notes", arr(v)), obj("notes", arr(v, w))))), "in_pick", 1),
				"BAD_NOTE");
		assertEquals("voices[1].notes[1]", e.getAsJsonObject("details").get("file_note").getAsString());
		// what only the score or the instrument could mind is no matter of a part that stays out
		JsonArray odd = arr(note(1, 95, 60), note(2, 95, 60), note(3840000, 96, 5), obj("pos", "1:9:0", "len", 96, "pitch", 127));
		m.ok("score_put_notes", file(json("o.json", obj("parts", obj("melody", good, "chord1", odd))), "in_pick", "melody"));
	}

	/** What is a length, a pitch or a place inline is one in a file, however long its text is. */
	@Test
	public void longValuesAreReadAsInline() throws Exception {
		String pad = " ".repeat(31);
		String ties = String.join("&", java.util.Collections.nCopies(23, "16"));
		assertEquals(68, ties.length());
		JsonObject[] odd = { obj("tick", 0, "len", ties, "pitch", 60), obj("tick", 0, "len", pad + ties + pad, "pitch", 60), note(0, 96, pad + "C#4" + pad),
				note(0, 96, pad + pad + "061"), note(0, 96, "C" + "#".repeat(2000) + "b".repeat(2001) + "4"), obj("tick", 0, "len", "4" + ".".repeat(20_000), "pitch", 60),
				obj("tick", 0, "len", String.join("&", java.util.Collections.nCopies(20_000, "64")), "pitch", 60), obj("tick", "0" + pad, "len", 96, "pitch", 60, "vel", pad + "9"),
				obj("pos", "0".repeat(500) + "1" + pad + ":" + pad + "2:" + "0".repeat(500) + "48" + pad, "len", 96.0, "pitch", 60) };
		for (JsonObject n : odd) {
			m.ok("score_put_notes", obj("track", 1, "part", "melody", "notes", arr(n)));
			m.ok("score_put_notes", file(json("long.json", arr(n)), "part", "chord1"));
			assertEquals(n.toString().substring(0, 40), written(1, "melody"), written(1, "chord1"));
			assertEquals(1, written(1, "chord1").size());
			for (String part : new String[] { "melody", "chord1" }) {
				m.ok("score_delete_notes", obj("track", 1, "part", part, "from_measure", 1, "to_measure", 2000));
			}
		}
		m.ok("score_put_notes", file(json("long.json", arr(odd[0]))));
		assertEquals(List.of("0/552/60/8"), written(1, "melody"));
	}

	/** Refusals of the three routes for a long file fit the reply they refuse to give. */
	@Test
	public void refusalsOfALongFileAreShort() throws Exception {
		int n = 1500;
		int most = 0;
		String worst = null;
		List<Object[]> calls = new ArrayList<>();
		m.ok("score_put_notes", obj("track", 1, "part", "melody", "notes", melody(n, 60)));
		Path f = json("n.json", melody(n, 60));
		calls.add(new Object[] { "OVERLAP", file(f) });
		JsonArray twice = melody(n / 2, 60);
		twice.addAll(melody(n / 2, 60));
		calls.add(new Object[] { "OVERLAP", file(json("twice.json", twice), "part", "chord1") });
		JsonArray last = melody(n, 60);
		last.set(n - 1, obj("tick", 0, "len", 96, "pitch", 60, "sounding_pitch", 5, "velo", 3));
		calls.add(new Object[] { "BAD_NOTE", file(json("last.json", obj("parts", obj("melody", melody(n, 60), "chord2", last))), "part", "chord1",
				"in_pick", "melody") });
		last.set(n - 1, obj("tick", 60000, "len", 96, "pitch", 11));
		calls.add(new Object[] { "PITCH_NOT_PRODUCIBLE", obj("track", 2, "part", "chord1", "pitch_mode", "sounding", "in_json",
				json("low.json", last).toString()) });
		JsonArray tracks = new JsonArray();
		for (int i = 0; i < n; i++) {
			tracks.add(obj("track", 10_000 + i % 60, "tick", i * 48, "len", 48, "pitch", 60, "velocity15", 8));
		}
		calls.add(new Object[] { "BAD_ARGUMENT", file(json("tracks.json", tracks), "part", "chord1") });
		calls.add(new Object[] { "OUT_OF_RANGE", obj("track", 1, "from_measure", 1, "to_measure", 2, "in_json", f.toString(), "in_pick",
				obj("chord1", "notes")) });
		calls.add(new Object[] { "OVERLAP", obj("track", 1, "from_measure", 1, "to_measure", 200, "in_json", tmp.resolve("twice.json").toString(),
				"in_pick", obj("chord1", "notes")) });
		calls.add(new Object[] { "PARSE_FAILED", file(text("half.json", Files.readString(f).substring(0, 5000))) });
		String mml = "c4".repeat(n);
		for (String x : new String[] { "MML@" + mml + "!".repeat(50) + "," + mml + ";", mml, "MML@,,," + mml + ";", "MML@;" + mml }) {
			calls.add(new Object[] { "BAD_ARGUMENT", obj("program", 0, "in_mml", text("m" + calls.size() + ".mml", x).toString()) });
		}
		for (Object[] c : calls) {
			JsonObject args = (JsonObject) c[1];
			String tool = args.has("in_mml") ? "track_import_mml" : args.has("from_measure") ? "score_replace_range" : "score_put_notes";
			String before = state();
			String reply = m.text(tool, args);
			assertEquals(reply, c[0], Json.parseStrict(reply).getAsJsonObject().get("error").getAsString());
			assertEquals(before, state());
			assertTrue(reply.length() + ": " + reply, reply.length() < 1500);
			if (reply.length() > most) {
				most = reply.length();
				worst = tool + " " + c[0];
			}
			System.err.println("[notesfile] refusal " + tool + " " + c[0] + ": " + reply.length() + " characters");
		}
		System.err.println("[notesfile] longest refusal of a " + n + "-note file: " + most + " characters (" + worst + ")");
	}

	@Test
	public void theFileIsOnlyRead() throws Exception {
		Path f = json("keep.json", melody(9, 60));
		byte[] before = Files.readAllBytes(f);
		m.ok("score_put_notes", file(f));
		assertArrayEquals(before, Files.readAllBytes(f));
		Files.delete(f); // and closed
	}
}
