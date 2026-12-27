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
import java.util.Random;

import org.junit.Assume;
import org.junit.BeforeClass;
import org.junit.Test;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;

import mabibridge.engine.BridgeEngine;

/**
 * The signature and marked tuning notes are written for the instrument of their track. Giving them to another one, or
 * taking a part out of what is played, is refused in a finished score; on purpose it is done, and then no note of the
 * score is another than before: the reply and score_audit say which notes these are and what the instrument would need.
 */
public class InstrumentUnderSignatureTest {

	private static final int LUTE = 0;
	private static final int FLUTE = 5;
	private static final int ONE_PITCH = 7;
	private static final int PIANO = 21;
	private static final int TUNED_CELLO = 26;
	private static final int DRUM = 27;
	private static final int BASS = 29;
	private static final int SNARE_DRUM = 65;
	private static final int XYLOPHONE = 77;
	private static final int CHORUS = 100;
	private static final int CHORUS_2 = 110;
	private static final int MIC = 121;
	private static final int EXCLUDED = -2;

	private static final String LUTE_WRITTEN = "59, 62, 67, 76";
	private static final String FLUTE_WRITTEN = "83, 86, 91, 88";
	private static final String TUNE = "MML@o3a16&a16&a16&a16r4.c1,,;";

	/** With the ranges of the game sounds, read once. */
	private static McpTestCalls m;

	@BeforeClass
	public static void setUp() throws Exception {
		Assume.assumeTrue("DLS", BridgeEngine.defaultDls().stream().anyMatch(Files::isRegularFile));
		m = new McpTestCalls("under-signature", true);
	}

	private static String part(int program) {
		return program == MIC || program == CHORUS || program == CHORUS_2 ? "song" : "melody";
	}

	/** One track for each instrument, each a bar longer than the one before. */
	private static void write(int... programs) {
		m.ok("project_new", obj("title", "t", "tempo", 120));
		for (int i = 1; i <= programs.length; i++) {
			m.ok("track_add", obj("name", "t" + i, "program", programs[i - 1]));
			m.put(i, part(programs[i - 1]), note(0, 96, 60, 12), note(384 * i, 96, 64, 12));
		}
	}

	private static String finish() {
		return m.ok("score_finalize", obj()).getAsJsonObject("signature").get("status").getAsString();
	}

	private static JsonObject onPurpose(JsonObject args) {
		JsonObject o = args.deepCopy();
		o.addProperty("change_finalized", true);
		return o;
	}

	private static JsonObject program(int track, int program) {
		return obj("track", track, "program", program);
	}

	private static JsonObject song(int track, int program) {
		return obj("track", track, "song_program", program);
	}

	private static List<String> warnings(JsonObject reply) {
		List<String> l = new ArrayList<>();
		if (reply.has("warnings")) {
			reply.getAsJsonArray("warnings").forEach(w -> l.add(w.getAsString()));
		}
		return l;
	}

	private static byte[] state() {
		return m.state.project().state();
	}

	/** Saves the score under a new name and returns the file. */
	private static Path save() {
		try {
			Path a = Files.createTempDirectory(m.tmp, "s").resolve("a.mmi");
			m.ok("project_save_as", obj("path", a.toString()));
			return a;
		} catch (java.io.IOException e) {
			throw new java.io.UncheckedIOException(e);
		}
	}

	private static List<String> lines(Path a) {
		try {
			return Files.readAllLines(a, StandardCharsets.UTF_8);
		} catch (java.io.IOException e) {
			throw new java.io.UncheckedIOException(e);
		}
	}

	private static List<String> saved() {
		return lines(save());
	}

	/** The saved score without the numbers of its instruments: the MML of every part and all the rest. */
	private static List<String> notes() {
		List<String> l = saved().stream().filter(x -> !x.matches("(program|songProgram)=.*")).toList();
		assertTrue(l.toString(), l.stream().anyMatch(x -> x.contains("MML@")));
		return l;
	}

	private static String mml(int track) {
		return m.ok("score_mml", obj("track", track)).get("mml").getAsString();
	}

	private static List<JsonObject> findings(String code) {
		List<JsonObject> l = new ArrayList<>();
		for (JsonElement e : m.ok("score_audit", obj()).getAsJsonArray("findings")) {
			if (e.getAsJsonObject().get("code").getAsString().equals(code)) {
				l.add(e.getAsJsonObject());
			}
		}
		return l;
	}

	private static String expected(JsonObject finding) {
		String s = finding.getAsJsonObject("details").getAsJsonArray("expected").toString();
		return s.substring(1, s.length() - 1).replace(",", ", ");
	}

	private static void refused(String tool, JsonObject args) {
		byte[] was = state();
		List<String> file = saved();
		JsonObject named = args.deepCopy();
		named.addProperty("name", "other"); // nothing of a refused call is done
		String why = m.err(tool, named, "FINALIZED").get("message").getAsString();
		assertTrue(why, why.contains("change_finalized: true") && why.contains("트랙 "));
		assertArrayEquals(was, state());
		assertEquals(file, saved());
	}

	/** Refused, then done on purpose: every note is still what and where it was. Returns what the reply says. */
	private static List<String> changed(JsonObject args) {
		refused("track_set", args);
		List<String> was = notes();
		List<String> said = warnings(m.ok("track_set", onPurpose(args)));
		assertEquals(args.toString(), was, notes());
		assertFalse("told about " + args, said.isEmpty());
		reopen();
		return said;
	}

	/** Opens the file it has just saved, by its path: two saves can have the same time stamp. */
	private static void reopen() {
		Path file = save();
		m.ok("project_open", obj("path", file.toString()));
		assertEquals(lines(file), saved());
	}

	private static void says(List<String> said, String code, String... facts) {
		String all = said.toString();
		assertTrue(code + " in " + all, said.stream().anyMatch(w -> w.startsWith(code + ": ") && java.util.Arrays.stream(facts).allMatch(w::contains)));
	}

	/** A default call on a score that has its signature changes no byte and names what does not fit. */
	private static void unchangedByFinalize(boolean misfit) {
		byte[] was = state();
		JsonObject r = m.ok("score_finalize", obj());
		assertEquals("already_present", r.getAsJsonObject("signature").get("status").getAsString());
		assertArrayEquals(was, state());
		assertEquals(warnings(r).toString(), misfit, warnings(r).toString().contains("signature_misfit"));
	}

	/** Four notes by hand that read as the signature, with their own loudness, another last note and no rest after them. */
	private static JsonArray byHand() {
		return arr(note(0, 24, 59, 5), note(24, 24, 62, 8), note(48, 24, 67, 12), note(72, 120, 64, 9), note(192, 96, 62, 11));
	}

	@Test
	public void notesByHandStayWhatTheyAre() {
		for (boolean beside : new boolean[] { false, true }) { // alone, and in another part beside a real signature
			if (beside) {
				write(LUTE);
				finish();
			} else {
				m.ok("project_new", obj("title", "t", "tempo", 120));
				m.ok("track_add", obj("name", "one", "program", LUTE));
			}
			String part = beside ? "chord1" : "melody";
			m.ok("score_put_notes", onPurpose(obj("track", 1, "part", part, "notes", byHand())));
			List<JsonObject> f = findings("signature_misfit");
			assertEquals(1, f.size());
			assertEquals(part, f.get(0).get("part").getAsString());
			assertEquals("warning", f.get(0).get("severity").getAsString());
			assertEquals(LUTE_WRITTEN, expected(f.get(0)));
			unchangedByFinalize(true);
			List<String> said = changed(program(1, FLUTE));
			says(said, "signature_misfit", "트랙 1 " + part, "1:1:0 59, 1:1:24 62, 1:1:48 67, 1:1:72 64", FLUTE_WRITTEN);
			unchangedByFinalize(true);
		}
	}

	/** One more note while the signature sounds, in an exported part or in one that is left out. */
	@Test
	public void aNoteBesideTheSignatureHidesNothing() {
		int[][] pairs = { { FLUTE, LUTE }, { LUTE, PIANO }, { LUTE, FLUTE }, { FLUTE, PIANO }, { LUTE, BASS }, { FLUTE, TUNED_CELLO }, { LUTE, DRUM } };
		for (boolean leftOut : new boolean[] { false, true }) {
			for (int[] pair : pairs) {
				write(pair[1]);
				finish();
				String want = expectedOf(1);
				write(pair[0]);
				if (leftOut) {
					m.ok("track_set", song(1, EXCLUDED));
				}
				finish();
				m.ok("score_put_notes", onPurpose(obj("track", 1, "part", leftOut ? "song" : "chord1", "notes", arr(note(0, 48, 65, 12)))));
				boolean same = want.equals(expectedOf(1));
				List<String> said = changed(program(1, pair[1]));
				says(said, same ? "signature_kept" : "signature_misfit", "트랙 1 melody", "1:1:0 ", same ? "" : want);
				List<JsonObject> f = findings("signature_misfit");
				assertEquals(same ? 0 : 1, f.size());
				if (!same) {
					assertEquals(want, expected(f.get(0)));
				}
			}
		}
	}

	/** The written pitches of the signature in the melody of this track. */
	private static String expectedOf(int track) {
		List<String> l = new ArrayList<>();
		for (JsonElement e : m.ok("score_notes", obj("track", track, "part", "melody", "from_measure", 1, "to_measure", 1)).getAsJsonArray("notes")) {
			l.add(e.getAsJsonObject().get("pitch").getAsString());
		}
		return String.join(", ", l);
	}

	/** The text of a finished flute as a lute: judged by itself, whatever the score it comes into has. */
	@Test
	public void anImportedSignatureIsJudgedByItself() {
		write(FLUTE);
		finish();
		String flute = mml(1);
		for (String into : new String[] { "empty", "padded", "signed", "signed with a note beside", "signed at another tempo" }) {
			switch (into) {
			case "empty" -> m.ok("project_new", obj("title", "t", "tempo", 120));
			case "padded" -> {
				write(LUTE, LUTE);
				m.ok("score_finalize", obj("signature", false));
			}
			default -> {
				write(LUTE);
				if (into.endsWith("tempo")) {
					m.ok("project_set_tempos", obj("tempos", arr(obj("tick", 0, "bpm", 60))));
				}
				finish();
				if (into.endsWith("beside")) {
					m.ok("score_put_notes", onPurpose(obj("track", 1, "part", "chord1", "notes", arr(note(0, 48, 65, 12)))));
				}
			}
			}
			JsonObject a = obj("mml", flute, "program", LUTE);
			refused("track_import_mml", a);
			int tracks = m.ok("track_list", obj()).getAsJsonArray("tracks").size();
			List<String> others = new ArrayList<>();
			for (int t = 1; t <= tracks; t++) {
				others.add(mml(t));
			}
			JsonObject r = m.ok("track_import_mml", onPurpose(a));
			for (int t = 1; t <= tracks; t++) {
				assertEquals(into, others.get(t - 1), mml(t));
			}
			assertTrue(into + expectedOf(tracks + 1), expectedOf(tracks + 1).startsWith(FLUTE_WRITTEN));
			says(warnings(r), "signature_misfit", "트랙 " + (tracks + 1) + " melody", "1:1:0 83", LUTE_WRITTEN);
			reopen();
			List<JsonObject> f = findings("signature_misfit");
			assertEquals(into, 1, f.size());
			assertEquals(LUTE_WRITTEN, expected(f.get(0)));
			assertEquals(tracks + 1, f.get(0).get("track").getAsInt());
			m.ok("track_set", program(tracks + 1, FLUTE)); // to the instrument they are for: nothing to ask
			assertEquals(into, List.of(), findings("signature_misfit"));
			assertEquals(List.of(), warnings(m.ok("track_import_mml", obj("mml", flute, "program", FLUTE))));
		}
	}

	/** Changes the instrument in the file, as a tool without this rule left it. */
	private static void damage(int from, int to) throws Exception {
		Path b = Files.createTempDirectory(m.tmp, "d").resolve("b.mmi");
		String text = String.join("\n", saved());
		assertTrue(text, text.contains("program=" + from));
		Files.writeString(b, text.replaceFirst("(?m)^program=" + from + "$", "program=" + to), StandardCharsets.UTF_8);
		m.ok("project_open", obj("path", b.toString()));
		assertEquals(to, m.ok("track_list", obj()).getAsJsonArray("tracks").get(0).getAsJsonObject().get("program").getAsInt());
	}

	/** A file that already has the signature of another instrument, only an octave off or silent. */
	@Test
	public void aFileWithTheOldSignatureIsNamedAndLeft() throws Exception {
		int[][] pairs = { { FLUTE, LUTE }, { LUTE, FLUTE }, { PIANO, FLUTE }, { FLUTE, TUNED_CELLO }, { XYLOPHONE, BASS }, { DRUM, LUTE }, { LUTE, DRUM } };
		for (int[] pair : pairs) {
			String what = pair[0] + " -> " + pair[1];
			write(pair[1]);
			finish();
			String want = expectedOf(1);
			write(pair[0], LUTE);
			finish();
			assertEquals(what, List.of(), findings("signature_misfit"));
			String was = expectedOf(1);
			damage(pair[0], pair[1]);
			List<JsonObject> f = findings("signature_misfit");
			assertEquals(what, 1, f.size());
			assertEquals(what, want, expected(f.get(0)));
			assertEquals(was, f.get(0).getAsJsonObject("details").getAsJsonArray("written").toString().replaceAll("[\\[\\]]", "").replace(",", ", "));
			assertEquals("1:1:0", f.get(0).get("first_pos").getAsString());
			unchangedByFinalize(true);
			m.ok("track_set", program(1, pair[0])); // back to its own instrument
			assertEquals(what, List.of(), findings("signature_misfit"));
		}
	}

	/** What the warning says to do: the named pitches at the named places, and the score is finished for the new instrument. */
	@Test
	public void theNamedPitchesMakeItRight() {
		for (int[] pair : new int[][] { { FLUTE, LUTE }, { LUTE, BASS }, { LUTE, DRUM }, { DRUM, LUTE } }) {
			write(pair[0], LUTE);
			finish();
			changed(program(1, pair[1]));
			JsonArray want = findings("signature_misfit").get(0).getAsJsonObject("details").getAsJsonArray("expected");
			JsonArray edits = new JsonArray();
			for (int i = 0; i < 4; i++) {
				edits.add(obj("pos", "1:1:" + 24 * i, "set", obj("pitch", want.get(i).getAsInt())));
			}
			m.ok("score_edit_notes", onPurpose(obj("track", 1, "part", "melody", "edits", edits)));
			assertEquals(List.of(), findings("signature_misfit"));
			unchangedByFinalize(false);
			refused("track_set", program(1, FLUTE == pair[1] ? LUTE : FLUTE)); // held for the new instrument now
		}
	}

	/** Tied tuning marks inside notes that also read as the signature: named as both, and both stay. */
	@Test
	public void tuningMarksInsideTheFigureStay() {
		for (int to : new int[] { FLUTE, TUNED_CELLO, DRUM }) {
			m.ok("project_new", obj("title", "t", "tempo", 120));
			m.ok("track_import_mml", onPurpose(obj("mml", "MML@v5l16c-v8dv12gv9e&e&e&e&ev11l4dv7c,,;", "program", LUTE)));
			m.ok("track_add", obj("name", "two", "program", LUTE));
			m.put(2, "melody", note(768, 96, 67));
			m.ok("score_finalize", obj("signature", false));
			assertTrue(mml(1), mml(1).contains("e&e&e&e&e"));
			List<String> said = changed(program(1, to));
			says(said, "signature_misfit", "1:1:72 64");
			says(said, to == TUNED_CELLO ? "tuning_note_misfit" : to == DRUM ? "tuning_note_misfit" : "tuning_note_kept", "1:1:72 64");
			assertTrue(mml(1), mml(1).contains("&e&e&e&e"));
		}
	}

	/**
	 * A mark that is not heard as its note is named for as long as that is so: silent, a noise, another note, or in a part nobody
	 * plays. One that is heard in another octave than before is told in the reply to the change, as advice, and never again.
	 */
	@Test
	public void tuningNotesOfAFinishedScoreAreNamedAndStay() {
		for (JsonObject how : new JsonObject[] { obj("signature", false), obj("on_existing_tuning", "skip"), obj("on_existing_tuning", "prepend") }) {
			for (int to : new int[] { BASS, PIANO, FLUTE, XYLOPHONE, DRUM, SNARE_DRUM, ONE_PITCH, MIC }) {
				m.ok("project_new", obj("title", "t", "tempo", 120));
				m.ok("track_import_mml", obj("mml", TUNE, "program", LUTE));
				m.ok("track_import_mml", obj("mml", "MML@c1d1e1,,;", "program", LUTE));
				m.ok("score_finalize", how);
				String at = how.toString().contains("prepend") ? "2:1:0 57" : "1:1:0 57";
				List<String> said = changed(program(1, to));
				boolean octave = to == PIANO || to == XYLOPHONE;
				says(said, octave ? "tuning_note_advice" : "tuning_note_misfit", "트랙 1 melody의 조율음(" + at + ")",
						to == BASS || to == PIANO ? "음높이는 45" : to == FLUTE || to == XYLOPHONE ? "음높이는 " : to == MIC ? "아무도 연주하지 않는" : "낼 수 없음");
				assertEquals(said.toString(), !octave, said.toString().contains("tuning_note_misfit"));
				for (int again = 0; again < 2; again++) {
					List<JsonObject> f = findings("tuning_note_misfit");
					assertEquals(how + " " + to, octave ? 0 : 1, f.size());
					if (!octave) {
						assertEquals(to == BASS ? "45" : to == FLUTE ? "69" : to == MIC ? "57" : "", expected(f.get(0)));
						assertEquals(at.substring(0, 5), f.get(0).get("first_pos").getAsString());
					}
					String said2 = warnings(m.ok("score_finalize", how)).toString();
					assertEquals(said2, !octave, said2.contains("tuning_note_misfit: 트랙 1"));
					assertFalse(said2, said2.contains("tuning_note_advice"));
					reopen();
					at = findings("tuning_note_misfit").isEmpty() ? at : findings("tuning_note_misfit").get(0).get("first_pos").getAsString() + " 57";
				}
			}
		}
	}

	@Test
	public void aTuningMarkThatIsNotHeardIsNotImportedInSilence() {
		for (int program : new int[] { DRUM, SNARE_DRUM, ONE_PITCH, BASS, FLUTE, MIC }) {
			m.ok("project_new", obj("title", "t", "tempo", 120));
			JsonObject a = obj("mml", TUNE, "program", program);
			refused("track_import_mml", a);
			says(warnings(m.ok("track_import_mml", onPurpose(a))), "tuning_note_misfit", "트랙 1 melody의 조율음(1:1:0 57)");
			assertEquals(1, findings("tuning_note_misfit").size());
			assertTrue(mml(1), mml(1).contains("a16&a16&a16&a16") || mml(1).contains("&a"));
		}
		for (int program : new int[] { LUTE, PIANO, XYLOPHONE, 13 }) { // 13: the one pitch it has is this note
			m.ok("project_new", obj("title", "t", "tempo", 120));
			assertEquals(List.of(), warnings(m.ok("track_import_mml", obj("mml", TUNE, "program", program))));
			assertEquals(List.of(), findings("tuning_note_misfit"));
		}
	}

	/** A score stays a finished one when its only signature is for another instrument: the next change is asked about, too. */
	@Test
	public void theSignatureOfAnotherInstrumentStillProtectsTheScore() {
		for (int[] chain : new int[][] { { LUTE, DRUM, FLUTE }, { FLUTE, TUNED_CELLO, DRUM }, { DRUM, LUTE, FLUTE }, { LUTE, BASS, MIC }, { LUTE, MIC, DRUM },
				{ MIC, CHORUS, LUTE } }) {
			write(chain[0]);
			finish();
			for (int k = 1; k < chain.length; k++) {
				List<String> said = changed(program(1, chain[k]));
				assertTrue(said.toString(), said.toString().contains("signature_misfit: 트랙 1"));
				assertEquals(1, findings("signature_misfit").size());
				m.err("score_edit_notes", obj("track", 1, "part", part(chain[0]), "edits", arr(obj("pos", "1:1:0", "set", obj("pitch", 60)))), "FINALIZED");
			}
			assertEquals(List.of(), warnings(m.ok("track_set", program(1, chain[0])))); // home: nothing to ask
			unchangedByFinalize(false);
		}
	}

	@Test
	public void theLimitIsHeldUnderTheSignatureOfAnotherInstrument() {
		for (int middle : new int[] { PIANO, DRUM, BASS }) {
			write(LUTE);
			int limit = m.ok("score_stats", obj("track", 1, "rank", "Practice")).getAsJsonObject("rank_limits").getAsJsonObject("parts")
					.getAsJsonObject("melody").get("limit").getAsInt();
			m.fill(1, "melody", 480, limit - 60, new int[] { 60, 67, 62 });
			m.ok("score_finalize", obj("rank", "Practice"));
			changed(program(1, middle));
			byte[] was = state();
			JsonObject voice = obj("track", 1, "program", MIC, "rank", "Practice");
			m.err("track_set", voice, "FINALIZED");
			m.err("track_set", onPurpose(voice), "OVER_LIMIT");
			assertArrayEquals(was, state());
		}
	}

	/** The song part of a track without a song instrument is in its MML, though nobody plays it: leaving it out is asked about. */
	@Test
	public void anExportedSongPartIsNotLeftOutInSilence() {
		for (int program : new int[] { LUTE, FLUTE, DRUM }) {
			write(program);
			m.put(1, "song", note(0, 96, 52, 12), note(192, 96, 55, 10));
			finish();
			String was = mml(1);
			assertFalse(was, was.endsWith(",,;"));
			List<String> said = changed(song(1, EXCLUDED));
			says(said, "part_unplayed", "트랙 1 song 파트의 음 2개");
			assertEquals(was.substring(0, was.lastIndexOf(',')) + ";", mml(1));
			assertEquals(List.of(), warnings(m.ok("track_set", song(1, -1)))); // back: nothing to ask
			assertEquals(was, mml(1));
			assertEquals(List.of(), findings("signature_misfit"));
		}
	}

	/** Finished anew for its instrument, the score has a second signature: the one that was left over is still named. */
	@Test
	public void aNewSignatureHidesNoOldOne() {
		for (int[] pair : new int[][] { { FLUTE, DRUM }, { LUTE, DRUM }, { DRUM, LUTE }, { FLUTE, MIC }, { LUTE, BASS } }) {
			String what = pair[0] + " -> " + pair[1];
			write(pair[0]);
			finish();
			String old = expectedOf(1);
			changed(program(1, pair[1]));
			if (!finish().equals("added")) {
				assertEquals(what, 1, findings("signature_misfit").size()); // read as the signature here too, so there is still one
				continue;
			}
			for (int again = 0; again < 2; again++) {
				List<JsonObject> f = findings("signature_misfit");
				assertEquals(what, 1, f.size());
				assertEquals(what, "2:1:0", f.get(0).get("first_pos").getAsString());
				assertEquals(what, old, f.get(0).getAsJsonObject("details").getAsJsonArray("written").toString().replaceAll("[\\[\\]]", "").replace(",", ", "));
				unchangedByFinalize(true);
				reopen();
			}
			m.ok("score_delete_notes", onPurpose(obj("track", 1, "part", "melody", "from_measure", 2, "to_measure", 2)));
			assertEquals(what, List.of(), findings("signature_misfit"));
			unchangedByFinalize(false);
		}
		write(FLUTE);
		finish();
		changed(program(1, DRUM));
		finish();
		List<String> said = changed(program(1, LUTE)); // now neither is for it
		says(said, "signature_misfit", "1:1:0 45", LUTE_WRITTEN);
		says(said, "signature_misfit", "2:1:0 83", LUTE_WRITTEN);
		assertEquals(2, findings("signature_misfit").size());
	}

	/** All a voice has is its song part. */
	@Test
	public void aPartThatIsNoLongerPlayedIsNamedAndStays() {
		for (int program : new int[] { CHORUS, MIC }) {
			for (JsonObject how : new JsonObject[] { obj(), obj("signature", false) }) {
				write(program, LUTE);
				m.ok("score_finalize", how);
				if (!how.has("signature")) {
					m.ok("score_put_notes", onPurpose(obj("track", 2, "part", "chord1", "notes", arr(note(0, 48, 72, 12)))));
				}
				String was = mml(1);
				List<String> said = changed(song(1, EXCLUDED));
				says(said, "part_unplayed", "트랙 1 song 파트의 음 ");
				assertEquals("MML@,,;", mml(1));
				if (!how.has("signature")) {
					says(said, "signature_misfit", "트랙 1 song", "아무도 연주하지 않는");
					assertEquals(1, findings("signature_misfit").size());
					unchangedByFinalize(true);
				}
				m.ok("track_set", song(1, -1)); // back: nothing to ask
				assertEquals(was, mml(1));
			}
		}
	}

	/** A silent last note that the arranger wrote ends the track before and after, there and back. */
	@Test
	public void aSilentEndingStays() {
		for (boolean inSong : new boolean[] { false, true }) {
			write(LUTE);
			if (inSong) {
				m.ok("track_set", song(1, CHORUS));
			}
			m.put(1, inSong ? "song" : "melody", note(570, 6, inSong ? 38 : 62, 0));
			finish();
			List<String> was = saved();
			assertTrue(mml(1), mml(1).contains("v0"));
			List<String> said = changed(inSong ? song(1, EXCLUDED) : program(1, MIC));
			says(said, "part_unplayed", inSong ? "트랙 1 song" : "트랙 1 melody");
			m.ok("track_set", onPurpose(inSong ? song(1, CHORUS) : program(1, LUTE)));
			assertEquals(was, saved());
			assertEquals(List.of(), findings("signature_misfit"));
		}
	}

	/** A merged track has the signature of each of its sources. */
	@Test
	public void everyCopyOfAMergedTrackIsNamed() {
		write(FLUTE, FLUTE);
		finish();
		m.ok("score_merge_tracks", obj("tracks", arr(1, 2), "strategy", "keep_parts"));
		List<String> said = changed(program(1, LUTE));
		says(said, "signature_misfit", "트랙 1 melody", LUTE_WRITTEN);
		says(said, "signature_misfit", "트랙 1 chord1", LUTE_WRITTEN);
		assertEquals(2, findings("signature_misfit").size());
	}

	@Test
	public void anotherInstrumentIsRefused() {
		for (int[] tracks : new int[][] { { FLUTE }, { FLUTE, LUTE } }) {
			for (int program : new int[] { TUNED_CELLO, PIANO, XYLOPHONE, DRUM, SNARE_DRUM, MIC }) {
				write(tracks);
				assertEquals("added", finish());
				changed(program(1, program));
			}
		}
		write(CHORUS);
		finish();
		String voice = mml(1);
		m.ok("track_import_mml", obj("mml", voice, "program", LUTE, "song_program", CHORUS));
		changed(song(2, CHORUS_2)); // the song part is played by the song instrument
	}

	/** Neither a signature nor a tuning note is given to anyone, or the score is not finished: nothing to ask. */
	@Test
	public void theRestIsNotHeldBack() {
		write(FLUTE, LUTE);
		finish();
		for (JsonObject a : List.of(program(1, FLUTE), obj("track", 1, "panpot", 20), obj("track", 1, "volume", 90), obj("track", 1, "name", "n"), song(1, CHORUS),
				song(1, EXCLUDED), obj("track", 1, "song_rule", "song_included"))) {
			assertEquals(a.toString(), List.of(), warnings(m.ok("track_set", a)));
		}
		write(FLUTE, LUTE);
		m.ok("score_finalize", obj("signature", false)); // the end padding is silent on every instrument
		assertEquals(List.of(), warnings(m.ok("track_set", program(1, TUNED_CELLO))));
		write(FLUTE, LUTE);
		assertEquals(List.of(), warnings(m.ok("track_set", program(1, MIC)))); // not finished
	}

	/** change_finalized is for the signature, not for the limits. */
	@Test
	public void theLimitIsARefusalOfItsOwn() {
		write(LUTE, LUTE);
		int limit = m.ok("score_stats", obj("track", 1, "rank", "Practice")).getAsJsonObject("rank_limits").getAsJsonObject("parts").getAsJsonObject("melody")
				.get("limit").getAsInt();
		m.fill(1, "melody", 480, limit - 60, new int[] { 60, 67, 62 });
		m.ok("score_finalize", obj("rank", "Practice"));
		byte[] was = state();
		JsonObject voice = obj("track", 1, "program", MIC, "rank", "Practice"); // a voice has no third of the melody to add
		m.err("track_set", voice, "FINALIZED");
		m.err("track_set", onPurpose(voice), "OVER_LIMIT");
		assertArrayEquals(was, state());
		assertTrue(warnings(m.ok("track_set", onPurpose(program(1, MIC)))).toString().contains("fewer_ranks: 트랙 1"));
	}

	/** Every instrument, with and without the ranges of the game sounds: what score_finalize wrote is never named, and what a change names is that. */
	@Test
	public void everyInstrumentIsToldItsOwn() throws Exception {
		McpTestCalls with = m;
		List<Integer> programs = new ArrayList<>();
		m.ok("instruments", obj("detail", true)).getAsJsonArray("instruments").forEach(i -> programs.add(i.getAsJsonObject().get("program").getAsInt()));
		assertTrue(programs.toString(), programs.size() > 60);
		try {
			for (McpTestCalls calls : List.of(with, new McpTestCalls("under-signature-plain", false))) {
				m = calls;
				int signed = 0;
				for (int from = 0; from < programs.size(); from += 24) {
					int[] some = programs.subList(from, Math.min(programs.size(), from + 24)).stream().mapToInt(Integer::intValue).toArray();
					m.ok("project_new", obj("title", "t", "tempo", 120));
					for (int t = 1; t <= some.length; t++) {
						m.ok("track_add", obj("name", "n" + t, "program", some[t - 1]));
						m.put(t, "melody", note(0, 96, 60, 12));
					}
					JsonArray fresh = m.ok("score_finalize", obj("detail", true)).getAsJsonObject("signature").getAsJsonArray("tracks");
					assertEquals(List.of(), findings("signature_misfit"));
					unchangedByFinalize(false);
					write(new int[some.length]); // lutes
					finish();
					List<String> was = notes();
					for (int t = 1; t <= some.length; t++) {
						JsonObject f = fresh.get(t - 1).getAsJsonObject();
						if (some[t - 1] == LUTE) {
							continue;
						}
						List<String> said = warnings(m.ok("track_set", onPurpose(program(t, some[t - 1]))));
						if (f.get("status").getAsString().equals("added")) {
							signed++;
							String want = f.getAsJsonArray("written").toString().replaceAll("[\\[\\]]", "").replace(",", ", ");
							boolean same = want.equals(LUTE_WRITTEN) && f.get("slot").getAsString().equals("melody");
							says(said, same ? "signature_kept" : "signature_misfit", "트랙 " + t, same ? "" : want);
						} else {
							says(said, "signature_misfit", "트랙 " + t, "낼 수 없음");
						}
					}
					assertEquals(was, notes());
				}
				assertTrue("tracks with a signature: " + signed, signed > 50);
			}
		} finally {
			m = with;
		}
	}

	/** Everything score_audit says about a cue that is played: which, where and what the instrument would need. */
	private static List<String> misfits() {
		List<String> l = new ArrayList<>();
		m.ok("score_audit", obj()).getAsJsonArray("findings").forEach(f -> l.add(f.toString()));
		l.removeIf(x -> !x.contains("_misfit\"") || x.contains("아무도 연주하지 않는"));
		return l;
	}

	/**
	 * Scores by chance, finished or not, and every tool that gives a track an instrument, several times over: no note is another
	 * one after it, and in a score with a signature no change is let through that makes another one a misfit.
	 */
	@Test
	public void noToolChangesANoteForAnInstrument() {
		int[] programs = { LUTE, FLUTE, PIANO, TUNED_CELLO, DRUM, BASS, SNARE_DRUM, XYLOPHONE, CHORUS, CHORUS_2, MIC };
		int asked = 0;
		int later = 0;
		for (int seed = 1; seed <= 80; seed++) {
			Random r = new Random(seed);
			String what = "seed " + seed;
			m.ok("project_new", obj("title", "t", "tempo", 60 + r.nextInt(120)));
			int tracks = 1 + r.nextInt(3);
			for (int t = 1; t <= tracks; t++) {
				int program = programs[r.nextInt(programs.length)];
				if (r.nextInt(4) == 0) {
					m.ok("track_import_mml", onPurpose(obj("mml", TUNE, "program", program)));
				} else {
					m.ok("track_add", obj("name", "t" + t, "program", program));
				}
				if (r.nextBoolean() && part(program).equals("melody")) {
					m.ok("track_set", song(t, r.nextBoolean() ? CHORUS : EXCLUDED));
				}
				for (String part : new String[] { "melody", "chord1", "song" }) {
					if (r.nextInt(3) == 0 && !part.equals(part(program))) {
						continue;
					}
					List<JsonObject> l = new ArrayList<>();
					int tick = 768;
					for (int i = 0; i < 3 + r.nextInt(8); i++) {
						int len = 12 << r.nextInt(4);
						l.add(note(tick, len, 40 + r.nextInt(45), r.nextInt(16)));
						tick += len + 24 * r.nextInt(3);
					}
					if (r.nextInt(4) == 0) {
						l.add(note(tick + 48, 6, 60, 0));
					}
					m.ok("score_put_notes", onPurpose(obj("track", t, "part", part, "notes", arr(l.toArray()))));
				}
			}
			if (r.nextInt(3) == 0) {
				m.ok("project_set_tempos", obj("tempos", arr(obj("tick", 0, "bpm", 100), obj("tick", 960, "bpm", 90))));
			}
			boolean signed = r.nextInt(4) > 0 && m.ok("score_finalize", obj("signature", r.nextInt(4) > 0, "on_existing_tuning", r.nextBoolean() ? "skip" : "prepend"))
					.getAsJsonObject("signature").get("status").getAsString().equals("added");
			if (r.nextInt(3) == 0) {
				m.ok("score_put_notes", onPurpose(obj("track", 1, "part", "chord2", "notes", arr(note(0, 48, 65, 12)))));
			}
			int switched = 0;
			for (int k = 0; k < 6; k++) {
				int t = 1 + r.nextInt(tracks);
				JsonObject a = r.nextInt(3) > 0 ? program(t, programs[r.nextInt(programs.length)]) : song(t, new int[] { EXCLUDED, -1, CHORUS, CHORUS_2 }[r.nextInt(4)]);
				byte[] state = state();
				List<List<String>> was = events();
				List<String> text = notes();
				List<String> named = signed ? misfits() : List.of();
				Object[] plain = m.call("track_set", a);
				if ((Boolean) plain[0]) {
					asked++;
					later += switched++ > 0 ? 1 : 0;
					assertEquals(what, "FINALIZED", ((JsonObject) plain[1]).get("error").getAsString());
					assertArrayEquals(what, state, state());
					assertFalse(what + " " + a + plain[1], warnings(m.ok("track_set", onPurpose(a))).isEmpty());
				} else if (signed) {
					List<String> now = misfits();
					now.removeAll(named);
					assertEquals(what + " " + a, List.of(), now);
				}
				assertEquals(what + " " + a, was, events());
				assertEquals(what + " " + a, text, notes());
				byte[] now = state();
				m.ok("score_audit", obj());
				assertArrayEquals(what, now, state());
			}
			List<List<String>> was = events();
			String one = mml(1);
			if (one.matches("MML@.*[a-g].*")) {
				m.ok("track_import_mml", onPurpose(obj("mml", one, "program", programs[r.nextInt(programs.length)], "song_program", CHORUS)));
				List<List<String>> now = events();
				assertEquals(what, was, now.subList(0, was.size()));
			}
		}
		assertTrue("refused " + asked + ", after an earlier change " + later, asked > 100 && later > 50);
	}

	/** Every note of every part of every track, played or not, and the saved text of the parts. */
	private static List<List<String>> events() {
		List<List<String>> all = new ArrayList<>();
		int tracks = m.ok("track_list", obj()).getAsJsonArray("tracks").size();
		for (int t = 1; t <= tracks; t++) {
			List<String> l = new ArrayList<>();
			for (String part : new String[] { "melody", "chord1", "chord2", "song" }) {
				for (JsonElement e : m.ok("score_notes", obj("track", t, "part", part, "from_measure", 1, "to_measure", 60, "max", 2000)).getAsJsonArray("notes")) {
					JsonObject n = e.getAsJsonObject();
					l.add(part + " " + n.get("tick") + " " + n.get("len") + " " + n.get("pitch") + " v" + n.get("vel"));
				}
			}
			all.add(l);
		}
		return all;
	}
}
