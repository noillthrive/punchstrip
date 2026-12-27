package mabibridge.mcp;

import static mabibridge.mcp.McpTestCalls.arr;
import static mabibridge.mcp.McpTestCalls.note;
import static mabibridge.mcp.McpTestCalls.obj;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

import java.util.ArrayList;
import java.util.List;

import org.junit.Test;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;

import mabibridge.engine.HoldTime;

/** {@code note_outlasts_sound} of score_audit: notes written past the end of a tone that keeps its level and then stops. Needs no sound file. */
public class HoldTimeToolsTest {

	private static final String CODE = "note_outlasts_sound";
	/** Ticks per second at the tempo of a new project (120). */
	private static final int SEC = 192;

	private static McpTestCalls score(int... programs) throws Exception {
		McpTestCalls m = new McpTestCalls("hold", false);
		m.ok("project_new", obj("title", "hold"));
		for (int p : programs) {
			m.ok("track_add", obj("name", "p" + p, "program", p));
		}
		return m;
	}

	private static List<JsonObject> found(McpTestCalls m, String code) {
		List<JsonObject> l = new ArrayList<>();
		for (JsonElement e : m.ok("score_audit", obj("dls", false)).getAsJsonArray("findings")) {
			if (e.getAsJsonObject().get("code").getAsString().equals(code)) {
				l.add(e.getAsJsonObject());
			}
		}
		return l;
	}

	private static JsonArray examples(JsonObject finding) {
		return finding.getAsJsonObject("details").getAsJsonArray("examples");
	}

	/** Shortest length (6-tick steps) at tempo 120 that is a quarter of a second longer than the sound. */
	private static int tooLong(int program, int pitch) {
		return (int) Math.ceil((HoldTime.seconds(program, pitch) + 0.25) * SEC / 6 - 1e-9) * 6;
	}

	@Test
	public void aHoldingInstrumentMayHold() throws Exception {
		McpTestCalls m = score(0, 5, 6, 18);
		for (int t = 1; t <= 4; t++) {
			m.put(t, "melody", note(0, 8 * SEC, 65));
		}
		assertEquals(List.of(), found(m, CODE));
	}

	/** Plucked and struck notes are written long so that they ring: that they fade is no finding, however long they are. */
	@Test
	public void aFadingInstrumentMayRing() throws Exception {
		int[] programs = { 0, 1, 2, 19, 21, 24, 28, 50, 51, 52, 77 }; // lutes, ukuleles, mandolins, lyre, piano, harp, gayageum, xylophone
		McpTestCalls m = score(programs);
		for (int t = 1; t <= programs.length; t++) {
			m.put(t, "melody", note(0, 8 * SEC, 60), note(8 * SEC, 8 * SEC, 80));
		}
		assertEquals(List.of(), found(m, CODE));
	}

	/** Low bass notes ring on and stop; the highest of its first set of sounds fade like a plucked string. */
	@Test
	public void theBassIsJudgedByPitch() throws Exception {
		McpTestCalls m = score(29);
		m.put(1, "melody", note(0, 5 * SEC, 50), note(6 * SEC, 5 * SEC, 28));
		JsonObject f = found(m, CODE).get(0);
		assertEquals(1, f.get("count").getAsInt());
		assertEquals("E1", examples(f).get(0).getAsJsonObject().get("name").getAsString());
	}

	@Test
	public void threeInstrumentsThatStopLowAndHigh() throws Exception {
		int[][] cases = { { 22, 30, 70 }, { 23, 14, 56 }, { 56, 40, 80 } }; // violin, cello, tuned whistle: about 2.9 s
		McpTestCalls m = score(22, 23, 56);
		for (int t = 1; t <= 3; t++) {
			m.put(t, "melody", note(0, 5 * SEC, cases[t - 1][1]), note(6 * SEC, 4 * SEC, cases[t - 1][2]));
		}
		List<JsonObject> l = found(m, CODE);
		assertEquals(3, l.size());
		for (int t = 1; t <= 3; t++) {
			JsonObject f = l.get(t - 1);
			assertEquals("warning", f.get("severity").getAsString());
			assertEquals(t, f.get("track").getAsInt());
			assertEquals("melody", f.get("part").getAsString());
			assertEquals(2, f.get("count").getAsInt());
			assertEquals("score_edit_notes", f.get("fix_tool").getAsString());
			for (int i = 0; i < 2; i++) {
				JsonObject e = examples(f).get(i).getAsJsonObject();
				assertEquals(i == 0 ? 5 : 4, e.get("sec").getAsDouble(), 0.05);
				assertEquals(HoldTime.seconds(cases[t - 1][0], cases[t - 1][1 + i]), e.get("sounds_sec").getAsDouble(), 0.06);
				assertEquals(2.9, e.get("sounds_sec").getAsDouble(), 0.2);
				String msg = f.get("message").getAsString();
				assertTrue(msg, msg.contains(e.get("pos").getAsString() + " " + e.get("name").getAsString() + " " + (i == 0 ? "5.0초" : "4.0초")));
			}
		}
	}

	@Test
	public void aQuarterOfASecondIsAllowed() throws Exception {
		for (int[] c : new int[][] { { 22, 70 }, { 23, 40 }, { 55, 59 } }) {
			McpTestCalls m = score(c[0]);
			m.put(1, "melody", note(0, tooLong(c[0], c[1]) - 6, c[1]));
			assertEquals("program " + c[0], 0, found(m, CODE).size());
			m.ok("score_edit_notes", obj("track", 1, "part", "melody", "edits",
					arr(obj("pos", "1:1:0", "set", obj("len", tooLong(c[0], c[1]))))));
			assertEquals("program " + c[0], 1, found(m, CODE).size());
		}
	}

	/** 480 ticks: 2.5 s at 120, but 3.75 s when the tempo halves in their middle; and the other way round. */
	@Test
	public void aTempoChangeInsideTheNoteCounts() throws Exception {
		McpTestCalls m = score(22);
		m.put(1, "melody", note(0, 480, 60));
		assertEquals(0, found(m, CODE).size());
		m.ok("project_set_tempos", obj("tempos", arr(obj("tick", 0, "bpm", 120), obj("tick", 240, "bpm", 60))));
		assertEquals(3.8, examples(found(m, CODE).get(0)).get(0).getAsJsonObject().get("sec").getAsDouble(), 0.01);
		m.ok("project_set_tempos", obj("tempos", arr(obj("tick", 0, "bpm", 60))));
		assertEquals(1, found(m, CODE).size());
		m.ok("project_set_tempos", obj("tempos", arr(obj("tick", 0, "bpm", 60), obj("tick", 96, "bpm", 240))));
		assertEquals(0, found(m, CODE).size());
	}

	/** Struck again each note starts anew; a tie in the MML is one note that is not struck again. */
	@Test
	public void repeatedNotesAreJudgedOneByOne() throws Exception {
		McpTestCalls m = score(22);
		m.put(1, "melody", note(0, 480, 60), note(480, 480, 60), note(960, 480, 60));
		assertEquals(0, found(m, CODE).size());
		m.ok("track_import_mml", obj("mml", "MML@t120o4c1&c1,,;", "program", 22, "name", "tie"));
		List<JsonObject> l = found(m, CODE);
		assertEquals(1, l.size());
		assertEquals(2, l.get(0).get("track").getAsInt());
		assertEquals(4, examples(l.get(0)).get(0).getAsJsonObject().get("sec").getAsDouble(), 0.01);
	}

	/** A microphone note has its own message (the game cuts it at 3 s); a voice, which has none, gets this one. */
	@Test
	public void aMicrophoneNoteIsReportedOnce() throws Exception {
		McpTestCalls m = score(121, 90);
		m.put(1, "song", note(0, 5 * SEC, 45));
		m.put(2, "song", note(0, 5 * SEC, 45));
		assertEquals(1, found(m, "mic_note_too_long").size());
		assertEquals(1, found(m, "mic_note_too_long").get(0).get("track").getAsInt());
		assertEquals(1, found(m, CODE).size());
		assertEquals(2, found(m, CODE).get(0).get("track").getAsInt());
	}

	/** The song part is judged by the instrument that sings it. */
	@Test
	public void theSongPartHasItsOwnInstrument() throws Exception {
		McpTestCalls m = score();
		m.ok("track_add", obj("name", "t", "program", 5, "song_program", 100));
		m.put(1, "melody", note(0, 11 * SEC, 72));
		m.put(1, "song", note(0, 11 * SEC, 45));
		List<JsonObject> l = found(m, CODE);
		assertEquals(1, l.size());
		assertEquals("song", l.get(0).get("part").getAsString());
		assertEquals(100, l.get(0).getAsJsonObject("details").get("program").getAsInt());
	}

	/** The tempo set lower after score_finalize makes the last note of the signature longer than a violin sounds. */
	@Test
	public void theSignatureAndThePaddingOfAFinishedScoreAreLeftOut() throws Exception {
		McpTestCalls m = score(22, 5);
		m.ok("project_set_tempos", obj("tempos", arr(obj("tick", 0, "bpm", 180))));
		m.put(1, "melody", note(0, 24, 60), note(96, 24, 62));
		m.put(2, "melody", note(0, 96, 72), note(96, 384, 74));
		m.ok("score_finalize", obj());
		m.ok("project_set_tempos", obj("tempos", arr(obj("tick", 0, "bpm", 40))));
		JsonArray violin = m.ok("score_notes", obj("track", 1, "part", "melody", "from_measure", 1, "to_measure", 9)).getAsJsonArray("notes");
		JsonObject last = violin.get(3).getAsJsonObject();
		assertTrue(last.toString(), last.get("len").getAsInt() / 96.0 * 60 / 40 >= HoldTime.seconds(22, last.get("pitch").getAsInt()) + 0.25);
		assertEquals("padding", 0, violin.get(violin.size() - 1).getAsJsonObject().get("vel").getAsInt());
		assertEquals(List.of(), found(m, CODE));
		JsonObject own = violin.get(5).getAsJsonObject();
		m.ok("score_edit_notes", obj("track", 1, "part", "melody", "edits", arr(obj("pos", own.get("pos").getAsString(), "set", obj("len", 288)))));
		assertEquals("a note of the song", own.get("pos"), found(m, CODE).get(0).get("first_pos"));
		assertEquals(1, found(m, CODE).get(0).get("count").getAsInt());
	}

	/** Velocity 0 makes no sound, however long: a note of the song, and the end padding drawn out. With a velocity the same note counts. */
	@Test
	public void aSilentNoteIsLeftOut() throws Exception {
		McpTestCalls m = score(22, 5);
		m.put(1, "melody", note(0, 5 * SEC, 60, 0), note(6 * SEC, 96, 62));
		m.put(2, "melody", note(0, 8 * SEC, 72));
		assertEquals(List.of(), found(m, CODE));
		m.ok("score_finalize", obj());
		JsonArray violin = m.ok("score_notes", obj("track", 1, "part", "melody", "from_measure", 1, "to_measure", 9)).getAsJsonArray("notes");
		JsonObject padding = violin.get(violin.size() - 1).getAsJsonObject();
		assertEquals("padding", 0, padding.get("vel").getAsInt());
		String pos = padding.get("pos").getAsString();
		m.ok("score_edit_notes", obj("track", 1, "part", "melody", "change_finalized", true, "edits", arr(obj("pos", pos, "set", obj("len", 5 * SEC)))));
		assertEquals(List.of(), found(m, CODE));
		m.ok("score_edit_notes", obj("track", 1, "part", "melody", "change_finalized", true, "edits", arr(obj("pos", pos, "set", obj("vel", 10)))));
		assertEquals(1, found(m, CODE).get(0).get("count").getAsInt());
		assertEquals(pos, found(m, CODE).get(0).get("first_pos").getAsString());
	}

	@Test
	public void aTuningNoteIsLeftOut() throws Exception {
		McpTestCalls m = score();
		m.ok("track_import_mml", obj("mml", "MML@t60l64" + "a&".repeat(63) + "ar1,,;", "program", 22, "name", "tuning"));
		assertEquals(List.of(), found(m, CODE));
		m.ok("track_import_mml", obj("mml", "MML@t60a1,,;", "program", 22, "name", "held"));
		assertEquals(1, found(m, CODE).size());
	}

	/** Percussion, an instrument without a sound in the game files and a program nobody knows: nothing to say, no error. */
	@Test
	public void whatTheTableDoesNotKnowIsSkipped() throws Exception {
		McpTestCalls m = score(27, 66, 1024, 22);
		for (int t = 1; t <= 4; t++) {
			m.put(t, "melody", note(0, 8 * SEC, 50));
		}
		assertEquals(1, found(m, CODE).size());
		m.state.project().score().getTrack(3).setProgram(999);
		assertEquals(List.of(), found(m, CODE));
	}

	@Test
	public void theThreeLongestAreShown() throws Exception {
		McpTestCalls m = score(22);
		int[] sec = { 4, 6, 8, 7, 5 };
		int at = 0;
		for (int s : sec) {
			m.put(1, "melody", note(at, s * SEC, 60));
			at += 9 * SEC;
		}
		m.put(1, "chord1", note(0, 4 * SEC, 48));
		List<JsonObject> l = found(m, CODE);
		assertEquals("one per part", 2, l.size());
		JsonObject f = l.stream().filter(x -> x.get("part").getAsString().equals("melody")).findFirst().orElseThrow();
		assertEquals(5, f.get("count").getAsInt());
		assertEquals(5, f.getAsJsonArray("measures").size());
		assertEquals("1:1:0", f.get("first_pos").getAsString());
		List<Integer> shown = new ArrayList<>();
		examples(f).forEach(e -> shown.add((int) Math.round(e.getAsJsonObject().get("sec").getAsDouble())));
		assertEquals(List.of(8, 7, 6), shown);
	}
}
