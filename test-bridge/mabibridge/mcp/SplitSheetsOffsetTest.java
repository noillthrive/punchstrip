package mabibridge.mcp;

import static mabibridge.mcp.McpTestCalls.note;
import static mabibridge.mcp.McpTestCalls.obj;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.function.Consumer;

import org.junit.Before;
import org.junit.Test;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;

import jp.fourthline.mmlTools.MMLNoteEvent;
import jp.fourthline.mmlTools.MMLTempoEvent;
import jp.fourthline.mmlTools.MMLTrack;

/**
 * score_split_sheets on tracks whose MML does not start at tick 0 (start offset, start delta) or starts with a rest (attack
 * delay): every note of a sheet stands where the score has it, counted from the sheet's from_tick, or the call is refused.
 */
public class SplitSheetsOffsetTest {

	private McpTestCalls m;

	@Before
	public void setUp() throws Exception {
		m = new McpTestCalls("sheets", false);
	}

	private MMLTrack track() {
		return m.state.project().score().getTrack(0);
	}

	/** 16 bars; bar 1, 5, 9 and 13 empty, others 16ths (after a quarter rest in every third bar); held notes; tempo changes. */
	private void score(boolean song) {
		m.ok("project_new", obj("title", "t", "tempo", 100));
		m.ok("track_add", obj("name", "lead", "program", 0));
		List<JsonObject> mel = new ArrayList<>();
		List<JsonObject> chord = new ArrayList<>();
		List<JsonObject> sung = new ArrayList<>();
		for (int b = 0; b < 16; b++) {
			if (b % 4 == 0) {
				continue;
			}
			for (int i = b % 3 == 0 ? 4 : 0; i < 16; i++) {
				mel.add(note(b * 384 + i * 24, 24, 60 + (i * 7 + b) % 12, 8 + i % 3));
			}
			chord.add(note(b * 384 + 96, 192, 48 + b % 5));
			sung.add(note(b * 384 + 192, 96, 60 + b % 7));
		}
		m.put(1, "melody", mel.toArray(JsonObject[]::new));
		m.put(1, "chord1", chord.toArray(JsonObject[]::new));
		if (song) {
			m.put(1, "song", sung.toArray(JsonObject[]::new));
		}
		JsonArray tempos = new JsonArray();
		for (int[] t : new int[][] { { 0, 100 }, { 5 * 384, 132 }, { 9 * 384 + 96, 120 }, { 12 * 384, 90 } }) {
			tempos.add(obj("tick", t[0], "bpm", t[1]));
		}
		m.ok("project_set_tempos", obj("tempos", tempos));
	}

	/** Applies the change the MabiIcco editor would make, then saves and opens the file so that all text is made again. */
	private void moved(boolean song, Consumer<MMLTrack> change, int startOffset) {
		score(song);
		assertTrue(m.state.project().score().setStartOffsetAll(startOffset));
		change.accept(track());
		Path f = m.tmp.resolve("moved-" + System.nanoTime() + ".mmi");
		m.ok("project_save_as", obj("path", f.toString()));
		m.ok("project_open", obj("path", f.toString()));
	}

	/** {part, tick, len, pitch, vel, bpm} of every note, ticks minus {@code zero}, limited to [from, to). */
	private static String notes(MMLTrack t, List<MMLTempoEvent> tempos, long zero, long from, long to) {
		StringBuilder sb = new StringBuilder();
		for (int p = 0; p < 4; p++) {
			for (MMLNoteEvent e : t.getMMLEventAtIndex(p).getMMLNoteEventList()) {
				if (e.getTickOffset() >= from && e.getTickOffset() < to) {
					sb.append(p).append(' ').append(e.getTickOffset() - zero).append(' ').append(e.getTick()).append(' ')
							.append(e.getNote()).append(' ').append(e.getVelocity()).append(" t")
							.append(MMLTempoEvent.searchOnTick(tempos, e.getTickOffset())).append('\n');
				}
			}
		}
		return sb.toString();
	}

	private static String parsed(String mml) {
		MMLTrack t = new MMLTrack().setMML(mml);
		return notes(t, t.getGlobalTempoList(), 0, 0, Long.MAX_VALUE);
	}

	/** Splits and checks every sheet against the open score. Returns the reply. */
	private JsonObject check(String what, int begin, int delay) {
		List<MMLTempoEvent> tempos = m.state.project().score().getTempoEventList();
		assertEquals(what + ": the whole MML starts at the start mark", notes(track(), tempos, begin - delay, 0, Long.MAX_VALUE),
				parsed(track().getMabiMML()));
		JsonObject r = m.ok("score_split_sheets", obj("track", 1, "rank", "연습", "max_sheets", 64));
		JsonArray sheets = r.getAsJsonArray("sheets");
		assertTrue(what + ": " + sheets.size() + " sheets", sheets.size() > 2);
		assertTrue(r.get("complete").getAsBoolean());
		long at = begin;
		for (JsonElement x : sheets) {
			JsonObject s = x.getAsJsonObject();
			String w = what + " sheet " + s.get("index");
			long from = s.get("from_tick").getAsLong();
			assertEquals(w + " begins where the one before ends", at, from);
			at = s.get("to_tick").getAsLong();
			assertEquals(w, notes(track(), tempos, from - delay, from, at), parsed(s.get("mml").getAsString()));
			assertEquals(w, MMLTempoEvent.searchOnTick(tempos, from), s.get("start_bpm").getAsInt());
			assertFalse(w, s.get("crossing_cut").getAsBoolean());
		}
		assertEquals(what, begin > 0, r.get("warnings").toString().contains("start_offset: "));
		assertEquals(what, delay > 0, r.get("warnings").toString().contains("attack_delay: "));
		return r;
	}

	@Test
	public void sheetsStandWhereTheScoreHasThem() {
		for (int offset : new int[] { 0, 96, 384, 480, 1152 }) {
			for (int delta : new int[] { 0, 48, 384 }) {
				for (int delay : new int[] { 0, 6, 12 }) {
					String what = "offset " + offset + " delta " + delta + " delay " + delay;
					moved(false, t -> {
						t.setStartDelta(delta);
						t.setAttackDelayCorrect(delay);
					}, offset);
					JsonObject r = check(what, offset + delta, delay);
					assertEquals(what, (offset + delta) / 384 + 1,
							r.getAsJsonArray("sheets").get(0).getAsJsonObject().get("from_measure").getAsInt());
				}
			}
		}
	}

	@Test
	public void songAndInstrumentThatStartTogetherAreSplit() {
		moved(true, t -> {
			t.setStartDelta(-96);
			t.setStartSongDelta(-96);
		}, 480);
		check("both parts", 384, 0);
	}

	/** Milliseconds from score tick a to b; before the first tempo the game plays t120. */
	private static double ms(List<MMLTempoEvent> tempos, long a, long b) {
		double sum = 0;
		for (long t = a; t < b; t++) {
			sum += 60000.0 / 96 / MMLTempoEvent.searchOnTick(tempos, t);
		}
		return sum;
	}

	/** Start of every note in ms from the first character. The song (part 3) carries its own tempos, so it is read alone. */
	private static List<Long> played(String mml, boolean song) {
		String[] p = mml.substring(4, mml.length() - 1).split(",", -1);
		MMLTrack t = new MMLTrack().setMML(song ? "MML@" + p[3] + ",,;" : "MML@" + p[0] + "," + p[1] + "," + p[2] + ";");
		List<Long> l = new ArrayList<>();
		for (int i = 0; i < 3; i++) {
			for (MMLNoteEvent e : t.getMMLEventAtIndex(i).getMMLNoteEventList()) {
				l.add(Math.round(100 * ms(t.getGlobalTempoList(), 0, e.getTickOffset())));
			}
		}
		return l;
	}

	/** The same from the score, for a text that starts {@code delay} ticks before {@code from}. */
	private List<Long> expected(boolean song, long from, long to, int delay) {
		List<MMLTempoEvent> tempos = m.state.project().score().getTempoEventList();
		List<Long> l = new ArrayList<>();
		for (int i = song ? 3 : 0; i < (song ? 4 : 3); i++) {
			for (MMLNoteEvent e : track().getMMLEventAtIndex(i).getMMLNoteEventList()) {
				if (e.getTickOffset() >= from && e.getTickOffset() < to) {
					l.add(Math.round(100 * ms(tempos, from - delay, e.getTickOffset())));
				}
			}
		}
		return l;
	}

	/** The rest of an attack delay lasts as long in every sheet as the score's tempo at its place makes it, like in the whole text. */
	@Test
	public void theAttackDelayRestPlaysAtTheTempoOfItsPlace() {
		int[][][] maps = { { { 0, 100 } }, { { 0, 60 }, { 5 * 384, 132 }, { 9 * 384 + 96, 120 }, { 10 * 384, 90 } },
				{ { 0, 120 }, { 2 * 384 - 6, 80 }, { 6 * 384 - 6, 200 }, { 6 * 384, 70 }, { 12 * 384, 120 } } };
		for (int[][] map : maps) {
			for (int offset : new int[] { 0, 384, 480 }) {
				for (int[] delay : new int[][] { { 0, 0 }, { 12, 12 }, { 6, 24 }, { 480, 0 } }) {
					moved(true, t -> {
						t.setAttackDelayCorrect(delay[0]);
						t.setAttackSongDelayCorrect(delay[1]);
					}, offset);
					JsonArray tempos = new JsonArray();
					for (int[] t : map) {
						tempos.add(obj("tick", t[0], "bpm", t[1]));
					}
					m.ok("project_set_tempos", obj("tempos", tempos));
					String what = java.util.Arrays.deepToString(map) + " offset " + offset + " delay " + delay[0] + "/" + delay[1];
					JsonObject r = m.ok("score_split_sheets", obj("track", 1, "rank", "연습", "max_sheets", 64, "out_dir",
							m.tmp.resolve("out").toString(), "overwrite", true));
					String whole = track().getMabiMML();
					for (int song = 0; song < 2; song++) {
						assertEquals(what, expected(song > 0, offset, Long.MAX_VALUE, delay[song]), played(whole, song > 0));
						for (JsonElement x : r.getAsJsonArray("sheets")) {
							JsonObject s = x.getAsJsonObject();
							assertEquals(what + " " + s.get("mml"), expected(song > 0, s.get("from_tick").getAsLong(),
									s.get("to_tick").getAsLong(), delay[song]), played(s.get("mml").getAsString(), song > 0));
						}
					}
					if (offset == 480 && map.length > 1) { // the saved sheets hold the same text, and their bar lines stay
						for (JsonElement x : r.getAsJsonArray("sheets")) {
							JsonObject s = x.getAsJsonObject();
							m.ok("project_open", obj("path", s.get("path").getAsString()));
							assertEquals(what, s.get("mml").getAsString(), track().getMabiMML());
							assertEquals(what, s.get("index").getAsInt() == 1 ? 96 : 0, track().getStartOffset(0) % 384);
						}
					}
				}
			}
		}
	}

	/** Every bar 16ths up to its last beat; every {@code restBar}th bar starts with a rest. Then the start mark is moved by delta. */
	private void offGrid(int delta, int restBar) {
		m.ok("project_new", obj("title", "t", "tempo", 120));
		m.ok("track_add", obj("name", "lead", "program", 0));
		List<JsonObject> mel = new ArrayList<>();
		for (int b = 0; b < 24; b++) {
			for (int i = b % restBar == restBar - 1 ? 4 : 0; i < 12; i++) {
				mel.add(note(b * 384 + i * 24, 24, 60 + (i * 7 + b) % 12, 8 + i % 3));
			}
		}
		m.put(1, "melody", mel.toArray(JsonObject[]::new));
		MMLTrack t = track();
		t.getMMLEventAtIndex(0).getMMLNoteEventList().forEach(e -> e.setTickOffset(e.getTickOffset() + delta));
		t.setStartDelta(delta);
		Path f = m.tmp.resolve("grid-" + System.nanoTime() + ".mmi");
		m.ok("project_save_as", obj("path", f.toString()));
		m.ok("project_open", obj("path", f.toString()));
		assertEquals(delta, track().getMMLEventAtIndex(0).getMMLNoteEventList().get(0).getTickOffset());
	}

	@Test
	public void aStartOffTheSixTickGridIsSplitOrRefusedWithTheReason() {
		for (int delta = 0; delta <= 18; delta++) {
			boolean shortRest = delta % 384 > 0 && delta < 6;
			offGrid(delta, 100);
			if (shortRest) { // every bar line leaves a rest of 1 to 5 ticks
				refused("delta " + delta, "startDelta");
			} else {
				check("delta " + delta, delta, 0);
			}
			offGrid(delta, 3); // every third bar line can be cut
			JsonObject r = check("delta " + delta + " with rests", delta, 0);
			for (JsonElement x : r.getAsJsonArray("sheets")) {
				int to = x.getAsJsonObject().get("to_measure").getAsInt();
				assertTrue("delta " + delta + " cut after bar " + to, !shortRest || to == 24 || to % 3 == 2);
			}
		}
	}

	/** Start on the grid, but every second bar line has a note that starts 4 ticks before it: those bar lines are left alone. */
	@Test
	public void aBarLineThatWouldLeaveAPieceTooShortIsNotCut() {
		m.ok("project_new", obj("title", "t", "tempo", 120));
		m.ok("track_import_mml", obj("mml", "MML@" + ("l48cl16" + "defgabagfedcdef" + "l32gl16" + "abagfedcbagfedc" + "l48cel32g").repeat(12)
				+ ",,;", "program", 0, "name", "x"));
		assertTrue(notes(track(), List.of(), 0, 380, 381).startsWith("0 380 24 "));
		JsonObject r = check("notes 4 ticks before the bar line", 0, 0);
		for (JsonElement x : r.getAsJsonArray("sheets")) {
			assertEquals(0, x.getAsJsonObject().get("to_measure").getAsInt() % 2);
		}
		// nowhere to cut at all
		m.ok("project_new", obj("title", "t", "tempo", 120));
		m.ok("track_import_mml", obj("mml", "MML@l48cl16defgabagfedcdefl32g" + "l16abagfedcbagfedcd".repeat(24) + ",,;", "program", 0,
				"name", "x"));
		refused("every bar line", "6틱");
	}

	private void refused(String what, String word) {
		String before = notes(track(), List.of(), 0, 0, Long.MAX_VALUE);
		JsonObject e = m.err("score_split_sheets", obj("track", 1, "rank", "연습"), "BAD_ARGUMENT");
		assertTrue(what + ": " + e, e.get("message").getAsString().contains(word));
		assertTrue(what + ": " + e, e.getAsJsonObject("details").has("start_offset"));
		assertEquals(before, notes(track(), List.of(), 0, 0, Long.MAX_VALUE));
	}

	@Test
	public void whatCannotBeSplitIsRefusedWithTheReason() {
		moved(true, t -> t.setStartSongDelta(48), 0);
		refused("song starts later than the instrument", "시작 위치");
		moved(true, t -> t.setStartDelta(384), 96);
		refused("instrument starts later than the song", "시작 위치");
		moved(false, t -> t.setAttackDelayCorrect(-6), 384);
		refused("text moved forward", "어택 지연");
		moved(true, t -> t.setAttackSongDelayCorrect(-6), 384);
		refused("song text moved forward", "어택 지연");
		// a setting of a part without notes does not matter
		moved(false, t -> {
			t.setStartSongDelta(48);
			t.setAttackSongDelayCorrect(-6);
		}, 96);
		check("empty song part", 96, 0);
	}

	@Test
	public void sheetFilesHoldTheSameText() {
		for (int offset : new int[] { 384, 480 }) {
			moved(false, t -> t.setStartDelta(16), offset);
			JsonObject r = m.ok("score_split_sheets", obj("track", 1, "rank", "연습", "max_sheets", 64, "out_dir",
					m.tmp.resolve("out" + offset).toString()));
			for (JsonElement x : r.getAsJsonArray("sheets")) {
				JsonObject s = x.getAsJsonObject();
				m.ok("project_open", obj("path", s.get("path").getAsString()));
				assertEquals(s.get("mml").getAsString(), m.ok("score_mml", obj("track", 1)).get("mml").getAsString());
				long lead = s.get("index").getAsInt() == 1 ? (offset + 16) % 384 : 0;
				assertEquals("bar lines stay: the start mark keeps its place in the bar", lead, track().getStartOffset(0));
			}
		}
	}
}
