package mabibridge.mcp;

import static mabibridge.mcp.McpTestCalls.arr;
import static mabibridge.mcp.McpTestCalls.note;
import static mabibridge.mcp.McpTestCalls.obj;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.TreeSet;

import javax.sound.midi.MidiEvent;
import javax.sound.midi.MidiSystem;
import javax.sound.midi.Sequence;
import javax.sound.midi.ShortMessage;
import javax.sound.midi.Track;

import org.junit.Before;
import org.junit.Test;

import com.google.gson.JsonElement;
import com.google.gson.JsonObject;

import mabibridge.compare.CompareHookImpl;
import mabibridge.engine.BridgeEngine;
import mabibridge.engine.TransformOp;

/**
 * Notes with velocity 0 make no sound and keep time: the end padding of score_finalize, spacers. Every edit leaves them as
 * they are (or says so), score_notes calls them silent, and compare does not judge them.
 */
public class SilentNoteTest {

	/** One call per score_transform op that would change or delete the padding note if ops looked at silent notes. */
	private static final Map<String, List<JsonObject>> OPS = new LinkedHashMap<>();
	static {
		OPS.put("velocity_offset", List.of(obj("delta", 3), obj("delta", -3), obj("delta", 15)));
		OPS.put("velocity_quantize", List.of(obj("step", 3, "keep_if_single_level", false), obj("step", 5)));
		OPS.put("velocity_min_change", List.of(obj("delta", 15)));
		OPS.put("length_scale", List.of(obj("ratio", 2.0), obj("ratio", 0.5, "min_len_ticks", 6)));
		OPS.put("min_note_len", List.of(obj("ticks", 12, "mode", "delete"), obj("ticks", 12, "mode", "extend")));
		OPS.put("length_grid", List.of(obj("ticks", 36), obj("ticks", 96)));
		OPS.put("drop_below_vel", List.of(obj("v", 2), obj("v", 14)));
		OPS.put("velocity_set", List.of(obj("v", 5), obj("v", 15)));
		OPS.put("pitch_set", List.of(obj("pitch", 60)));
		OPS.put("delete", List.of(obj()));
	}

	private McpTestCalls m;
	private Path tmp;

	@Before
	public void setUp() throws Exception {
		Path base = Path.of(System.getProperty("java.io.tmpdir"));
		Files.createDirectories(base);
		tmp = Files.createTempDirectory(base, "silent-");
		BridgeEngine engine = new BridgeEngine(BridgeEngine.Config.defaults().withSnapshots(tmp.resolve("snapshots"))
				.withDls(List.of(tmp.resolve("none.dls"))));
		m = new McpTestCalls(new ServerState(engine, new CompareHookImpl(engine)), tmp);
	}

	/** A long lead and a short second track; score_finalize pads the short one. Returns measures_inserted. */
	private int finished() {
		m.ok("project_new", obj("title", "t", "tempo", 120));
		m.ok("track_add", obj("name", "lead", "program", 0));
		m.ok("track_add", obj("name", "short", "program", 0));
		m.put(1, "melody", note(0, 96, 60), note(768, 96, 62));
		m.put(2, "melody", note(0, 96, 67), note(96, 96, 65, 7));
		JsonObject f = m.ok("score_finalize", obj());
		assertEquals("done", f.getAsJsonObject("padding").get("status").getAsString());
		return f.getAsJsonObject("signature").get("measures_inserted").getAsInt();
	}

	private List<JsonObject> notes(int track, String part) {
		List<JsonObject> l = new ArrayList<>();
		for (JsonElement e : m.ok("score_notes", obj("track", track, "part", part, "from_measure", 1, "to_measure", 40))
				.getAsJsonArray("notes")) {
			l.add(e.getAsJsonObject());
		}
		return l;
	}

	/** "tick:len:pitch:vel" of the silent notes (velocity 0) of a part. */
	private String silent(int track, String part) {
		StringBuilder sb = new StringBuilder();
		for (JsonObject n : notes(track, part)) {
			if (n.get("vel").getAsInt() == 0) {
				sb.append(n.get("tick")).append(':').append(n.get("len")).append(':').append(n.get("pitch")).append(":0 ");
			}
		}
		return sb.toString().trim();
	}

	private static String warnings(JsonObject r) {
		return r.get("warnings").toString();
	}

	// ------------------------------------------------------------------ edits

	@Test
	public void everyTransformLeavesThePaddingAsItIs() {
		assertEquals("a new op needs a line in OPS", new TreeSet<>(TransformOp.OPS), new TreeSet<>(OPS.keySet()));
		for (Map.Entry<String, List<JsonObject>> e : OPS.entrySet()) {
			for (JsonObject params : e.getValue()) {
				finished();
				String pad = silent(2, "melody");
				assertEquals("1242:6:65:0", pad);
				JsonObject args = obj("track", 2, "op", e.getKey(), "params", params);
				args.addProperty("from_measure", 2); // the signature in bar 1 is not theirs to change
				if (e.getKey().equals("delete")) {
					args.addProperty("vel_max", 12);
				}
				JsonObject r = m.ok("score_transform", args);
				assertEquals(e.getKey() + params, pad, silent(2, "melody"));
				assertEquals(e.getKey() + params, 1, r.get("silent_kept").getAsInt());
				assertFalse(warnings(r).contains("silent_deleted"));
			}
		}
	}

	@Test
	public void theFitLadderLeavesThePaddingAsItIs() {
		finished();
		String pad = silent(2, "melody");
		int steps = 0;
		for (JsonElement e : m.ok("score_fit_suggest", obj("track", 2)).getAsJsonArray("ladder")) {
			JsonObject s = e.getAsJsonObject();
			m.ok("score_transform", obj("track", 2, "op", s.get("op").getAsString(), "params", s.get("params"), "from_measure", 2));
			assertEquals(s.toString(), pad, silent(2, "melody"));
			steps++;
		}
		assertTrue(steps >= 7);
	}

	@Test
	public void velocityOpsStillChangeWhatSounds() {
		finished();
		m.ok("score_transform", obj("track", 2, "op", "velocity_offset", "params", obj("delta", 3), "from_measure", 2));
		List<JsonObject> l = notes(2, "melody");
		int n = l.size();
		assertEquals(11, l.get(n - 3).get("vel").getAsInt());
		assertEquals(10, l.get(n - 2).get("vel").getAsInt());
		assertEquals(0, l.get(n - 1).get("vel").getAsInt());
	}

	/** A silent note is no level: with the padding as the only other velocity the part still has a single level. */
	@Test
	public void silentNotesAreNotAVelocityLevel() {
		m.ok("project_new", obj("title", "t"));
		m.ok("track_add", obj("name", "one", "program", 0));
		m.put(1, "melody", note(0, 96, 60, 8), note(96, 96, 62, 8), note(288, 6, 62, 0));
		JsonObject r = m.ok("score_transform", obj("track", 1, "op", "velocity_quantize", "params", obj("step", 3)));
		assertEquals(0, r.get("notes_affected").getAsInt());
	}

	/** velocity_min_change carried the 0 on to the next note and silenced it. */
	@Test
	public void minChangeDoesNotSilenceTheNoteAfterASilentOne() {
		m.ok("project_new", obj("title", "t"));
		m.ok("track_add", obj("name", "one", "program", 0));
		m.put(1, "melody", note(0, 96, 60, 8), note(96, 96, 62, 0), note(192, 96, 64, 10), note(288, 96, 65, 11));
		m.ok("score_transform", obj("track", 1, "op", "velocity_min_change", "params", obj("delta", 15)));
		List<Integer> v = new ArrayList<>();
		notes(1, "melody").forEach(n -> v.add(n.get("vel").getAsInt()));
		assertEquals(List.of(8, 0, 10, 10), v);
	}

	@Test
	public void deletingSilentNotesOnPurposeSaysSo() {
		finished();
		JsonObject r = m.ok("score_transform", obj("track", 2, "op", "drop_below_vel", "params", obj("v", 0), "change_finalized", true));
		assertEquals("", silent(2, "melody"));
		assertEquals(1, r.get("notes_affected").getAsInt());
		assertTrue(warnings(r), warnings(r).contains("silent_deleted: 세기 0 음 1개"));
	}

	@Test
	public void aNoteTurnedSilentIsReported() {
		finished();
		JsonObject r = m.ok("score_transform", obj("track", 2, "op", "velocity_offset", "params", obj("delta", -7), "from_measure", 2));
		assertTrue(warnings(r), warnings(r).contains("silenced: 1음"));
		m.ok("project_new", obj("title", "t"));
		m.ok("track_add", obj("name", "one", "program", 0));
		m.put(1, "melody", note(0, 96, 60, 2));
		r = m.ok("score_copy_range", obj("from_measure", 1, "to_measure", 1, "dest_measure", 3, "velocity_delta", -2));
		assertTrue(warnings(r), warnings(r).contains("silenced: 트랙 1 1음"));
	}

	@Test
	public void copyRangeKeepsSilenceAndSaysWhenItClearsIt() {
		finished();
		JsonObject r = m.ok("score_copy_range", obj("from_measure", 1, "to_measure", 4, "dest_measure", 6, "velocity_delta", 3, "change_finalized", true));
		assertEquals("1242:6:65:0 3162:6:65:0", silent(2, "melody"));
		assertEquals(0, r.getAsJsonObject("totals").get("velocity_clamped").getAsInt());
		assertFalse(warnings(r).contains("silent_cleared"));
		r = m.ok("score_copy_range", obj("from_measure", 2, "to_measure", 2, "dest_measure", 4, "change_finalized", true));
		assertEquals("3162:6:65:0", silent(2, "melody"));
		assertTrue(warnings(r), warnings(r).contains("silent_cleared: 트랙 2 대상 범위에 있던 세기 0 음 1개"));
	}

	/** The other half of the finished score: an edit that takes the opening signature away on purpose says so. */
	@Test
	public void losingTheOpeningSignatureIsReported() {
		finished();
		JsonObject r = m.ok("score_transform", obj("track", 2, "op", "velocity_offset", "params", obj("delta", 1), "change_finalized", true));
		assertFalse(warnings(r).contains("signature_lost"));
		r = m.ok("score_transform", obj("track", 2, "op", "min_note_len", "params", obj("ticks", 48, "mode", "delete"), "change_finalized", true));
		assertTrue(warnings(r), warnings(r).contains("signature_lost: 트랙 2"));
		finished();
		r = m.ok("score_copy_range", obj("from_measure", 2, "to_measure", 2, "dest_measure", 1, "tracks", arr(1), "change_finalized", true));
		assertTrue(warnings(r), warnings(r).contains("signature_lost: 트랙 1"));
		assertFalse(warnings(r).contains("signature_lost: 트랙 2"));
	}

	// ------------------------------------------------------------------ reading

	@Test
	public void scoreNotesCallsThemSilentAndStillCountsThem() {
		for (int program : new int[] { 0, 27 }) {
			m.ok("project_new", obj("title", "t"));
			m.ok("track_add", obj("name", "one", "program", program));
			m.put(1, "melody", note(0, 96, 48, 8), note(96, 6, 48, 0));
			List<JsonObject> l = notes(1, "melody");
			assertEquals(2, l.size());
			assertFalse(l.get(0).get("silent").getAsBoolean());
			assertTrue("program " + program, l.get(1).get("silent").getAsBoolean());
			assertTrue(l.get(1).get("sounding_pitch").isJsonNull());
			assertEquals(48, l.get(1).get("pitch").getAsInt());
		}
	}

	/** Reference tracks: {tick, len, pitch} in 96 ticks per quarter. */
	private void reference(int[][]... tracks) throws Exception {
		Sequence seq = new Sequence(Sequence.PPQ, 96);
		for (int[][] notes : tracks) {
			Track t = seq.createTrack();
			for (int[] n : notes) {
				t.add(new MidiEvent(new ShortMessage(ShortMessage.NOTE_ON, 0, n[2], 100), n[0]));
				t.add(new MidiEvent(new ShortMessage(ShortMessage.NOTE_OFF, 0, n[2], 0), n[0] + n[1]));
			}
		}
		Path mid = Files.createTempFile(tmp, "ref", ".mid");
		MidiSystem.write(seq, 1, mid.toFile());
		m.ok("reference_load", obj("path", mid.toString()));
		m.ok("compare_set_mapping", obj("mapping", obj("1", obj("melody_from", arr(1)), "2", obj("melody_from", arr(2)))));
	}

	@Test
	public void compareDoesNotCallThePaddingExtra() throws Exception {
		int off = finished();
		int[][] lead = { { 0, 96, 60 }, { 768, 96, 62 } };
		int[][] second = { { 0, 96, 67 }, { 96, 96, 65 } };
		reference(lead, second);
		for (String mode : new String[] { "sounding", "written" }) {
			JsonObject r = m.ok("compare", obj("from_measure", 1, "to_measure", 3, "measure_offset", off, "pitch_mode", mode));
			JsonObject s = r.getAsJsonObject("summary");
			assertEquals(mode + s, "{\"matched\":4,\"wrong\":0,\"shifted\":0,\"missing\":0,\"extra\":0",
					s.get("melody").toString().replaceAll(",\"octave.*", ""));
			assertEquals("the padding pitch is no chord note", 0, s.get("chord_extra_beats").getAsInt());
			assertTrue(r.get("notes_skipped").toString(), r.get("notes_skipped").toString().contains("세기 0 음 1개"));
		}
		JsonObject sug = m.ok("compare_suggest_mapping", obj("from_measure", 1, "to_measure", 3, "measure_offset", off));
		assertEquals(2, sug.getAsJsonArray("tracks").get(1).getAsJsonObject().get("score_notes").getAsInt());
	}

	/** A silent note stands for no reference note: neither matched nor wrong, the reference note is missing. */
	@Test
	public void compareDoesNotPairSilentNotes() throws Exception {
		m.ok("project_new", obj("title", "t"));
		m.ok("track_add", obj("name", "one", "program", 0));
		m.ok("track_add", obj("name", "two", "program", 0));
		m.put(1, "melody", note(0, 96, 60), note(96, 96, 62, 0), note(192, 96, 64, 0));
		m.put(1, "chord1", note(192, 96, 72));
		m.put(2, "melody", note(0, 96, 60));
		reference(new int[][] { { 0, 96, 60 }, { 96, 96, 62 }, { 192, 96, 65 } }, new int[][] { { 0, 96, 60 } });
		JsonObject r = m.ok("compare", obj("from_measure", 1, "to_measure", 1));
		JsonObject s = r.getAsJsonObject("summary");
		JsonObject c = s.getAsJsonObject("melody");
		assertEquals(c.toString(), 2, c.get("matched").getAsInt());
		assertEquals(c.toString(), 0, c.get("wrong").getAsInt());
		assertEquals(c.toString(), 2, c.get("missing").getAsInt());
		assertEquals(c.toString(), 0, c.get("extra").getAsInt());
		assertEquals("a silent melody note crosses nothing", 0, s.get("crossings").getAsInt());
		assertEquals(0, m.ok("compare", obj("from_measure", 1, "to_measure", 1, "measure_offset", "auto"))
				.get("measure_offset_used").getAsInt());
	}

	/** score_notes marks a note silent for its pitch or for its velocity; score_stats counts the two apart, the end padding by itself. */
	@Test
	public void theCountsOfScoreStatsAgreeWithTheMarksOfScoreNotes() {
		int lead = finished();
		m.ok("track_add", obj("name", "bass", "program", 29));
		m.put(3, "melody", note(384L * lead, 96, 58), note(384L * lead + 96, 96, 40, 0), note(384L * lead + 192, 96, 59, 0), note(384L * lead + 288, 96, 41));
		m.put(3, "chord1", note(384L * lead, 96, 30, 0));
		// {pitch without sound, velocity 0, of these the end padding}
		int[][] want = { { 0, 0, 0 }, { 0, 1, 1 }, { 2, 3, 0 } };
		for (boolean detail : new boolean[] { true, false }) {
			for (int t = 1; t <= 3; t++) {
				JsonObject st = m.ok("score_stats", obj("detail", detail)).getAsJsonArray("tracks").get(t - 1).getAsJsonObject();
				assertEquals("track " + t, want[t - 1][0], st.get("silent_notes").getAsInt());
				assertEquals("track " + t, want[t - 1][1], st.get("velocity_zero_notes").getAsInt());
				assertEquals("track " + t, want[t - 1][2], st.get("end_padding_notes").getAsInt());
				int marked = 0;
				int both = 0;
				for (String part : new String[] { "melody", "chord1" }) {
					for (JsonObject n : notes(t, part)) {
						marked += n.get("silent").getAsBoolean() ? 1 : 0;
						both += n.get("vel").getAsInt() == 0 && n.get("pitch").getAsInt() == 59 ? 1 : 0;
					}
				}
				assertEquals("track " + t, marked, want[t - 1][0] + want[t - 1][1] - both);
			}
		}
		String text = m.tools.get("score_stats").description();
		assertTrue(text, text.contains("silent_notes") && text.contains("velocity_zero_notes") && text.contains("end_padding_notes"));
	}
}
