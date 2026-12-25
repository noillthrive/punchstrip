package mabibridge.mcp;

import static mabibridge.mcp.McpTestCalls.arr;
import static mabibridge.mcp.McpTestCalls.obj;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;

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

/**
 * What {@code compare} tells its caller: the compact (default) reply and the detailed one agree on every count both have,
 * a score that equals its reference has no problem measure in either, and the reply says which measure offsets were used
 * and which were not tried.
 */
public class CompareReportingTest {

	private McpTestCalls m;

	@Before
	public void setUp() throws Exception {
		Path tmp = Files.createTempDirectory(Path.of(System.getProperty("java.io.tmpdir")), "compare-reporting-");
		BridgeEngine engine = new BridgeEngine(BridgeEngine.Config.defaults().withSnapshots(tmp.resolve("snapshots"))
				.withDls(List.of(tmp.resolve("none.dls"))));
		m = new McpTestCalls(new ServerState(engine, new mabibridge.compare.CompareHookImpl(engine)), tmp);
	}

	/** One note: start and length in quarter-note = 96 ticks. */
	private record N(int tick, int len, int pitch) {}

	/** Loads a reference with one track per list. {@code sigs}: {tick96, numerator, denominator}. */
	private void reference(int[][] sigs, List<List<N>> tracks) throws Exception {
		Sequence seq = new Sequence(Sequence.PPQ, 480);
		for (int t = 0; t < tracks.size(); t++) {
			Track tr = seq.createTrack();
			if (t == 0) {
				tr.add(new MidiEvent(new MetaMessage(0x51, new byte[] { 0x07, (byte) 0xA1, 0x20 }, 3), 0));
				for (int[] s : sigs) {
					tr.add(new MidiEvent(new MetaMessage(0x58, new byte[] { (byte) s[1], (byte) Integer.numberOfTrailingZeros(s[2]),
							24, 8 }, 4), s[0] * 5L));
				}
			}
			for (N n : tracks.get(t)) {
				tr.add(new MidiEvent(new ShortMessage(ShortMessage.NOTE_ON, t, n.pitch(), 90), n.tick() * 5L));
				tr.add(new MidiEvent(new ShortMessage(ShortMessage.NOTE_OFF, t, n.pitch(), 0), (n.tick() + n.len()) * 5L));
			}
		}
		Path f = Files.createTempFile(m.tmp, "ref", ".mid");
		MidiSystem.write(seq, 1, f.toFile());
		m.ok("reference_load", obj("path", f.toString()));
	}

	private static final int[][] FOUR_FOUR = { { 0, 4, 4 } };

	private void put(int track, String part, List<N> l, int transpose, int tickShift) {
		JsonArray a = new JsonArray();
		for (N n : l) {
			a.add(obj("tick", n.tick() + tickShift, "len", n.len(), "pitch", n.pitch() + transpose, "vel", 10));
		}
		m.ok("score_put_notes", obj("track", track, "part", part, "notes", a));
	}

	/** {@code perBar} notes a measure of 4/4, a line that does not repeat within a few measures. */
	private static List<N> line(int bars, int perBar, int base) {
		List<N> l = new ArrayList<>();
		int step = 384 / perBar;
		for (int i = 0; i < bars * perBar; i++) {
			l.add(new N(i * step, step, base + (i * 5 + i / 7) % 11));
		}
		return l;
	}

	private JsonObject compare(Object... args) {
		return Json.parseStrict(m.text("compare", obj(args))).getAsJsonObject();
	}

	private static int size(JsonObject o, String key) {
		return o.has(key) ? o.getAsJsonArray(key).size() : 0;
	}

	/** The problems of one measure of the detailed reply, counted here independently of the reply code. */
	private static int problems(JsonObject d) {
		int n = size(d, "overlaps") + size(d, "range");
		for (JsonElement e : d.getAsJsonArray("melody")) {
			JsonObject c = e.getAsJsonObject().getAsJsonObject("counts");
			n += c.get("wrong").getAsInt() + c.get("shifted").getAsInt() + c.get("missing").getAsInt() + c.get("extra").getAsInt();
		}
		for (JsonElement e : d.getAsJsonArray("chords")) {
			n += size(e.getAsJsonObject(), "missing") > 0 ? 1 : 0;
		}
		return n;
	}

	/** Compact and detailed reply of the same call agree on every count that both have. Returns the compact one. */
	private JsonObject agree(Object... args) {
		JsonObject c = compare(args);
		JsonObject withDetail = obj(args);
		withDetail.addProperty("detail", true);
		JsonObject d = Json.parseStrict(m.text("compare", withDetail)).getAsJsonObject();
		assertTrue("long enough to be summarised", c.has("measures_summary"));
		for (String k : new String[] { "summary", "range", "score_range", "notes_skipped", "measure_offset_used", "sounding_warnings",
				"pitch_compare_skipped" }) {
			assertEquals(k, d.get(k), c.get(k));
		}
		JsonObject ms = c.getAsJsonObject("measures_summary");
		int with = 0;
		int listedBeats = 0;
		JsonObject[] byMeasure = new JsonObject[1000];
		for (JsonElement e : d.getAsJsonArray("measures")) {
			JsonObject x = e.getAsJsonObject();
			byMeasure[x.get("measure").getAsInt()] = x;
			with += problems(x) > 0 ? 1 : 0;
		}
		assertEquals(d.getAsJsonArray("measures").size(), ms.get("measures").getAsInt());
		assertEquals("with_problems", with, ms.get("with_problems").getAsInt());
		assertEquals("clean", ms.get("measures").getAsInt() - with, ms.get("clean").getAsInt());
		assertEquals("problem sentence of the text", with > 0, c.get("text").getAsString().contains("문제가 많은 마디"));
		for (JsonElement e : c.getAsJsonArray("problem_measures")) {
			JsonObject p = e.getAsJsonObject();
			JsonObject x = byMeasure[p.get("measure").getAsInt()];
			assertEquals(p.toString(), problems(x), p.get("problems").getAsInt());
			int beats = 0;
			for (JsonElement b : x.getAsJsonArray("chords")) {
				beats += size(b.getAsJsonObject(), "missing") > 0 ? 1 : 0;
			}
			assertEquals(p.toString(), beats, Reply.num(p, "chord_missing"));
			assertEquals(p.toString(), size(x, "overlaps"), Reply.num(p, "overlaps"));
			assertEquals(p.toString(), size(x, "crossings"), Reply.num(p, "crossings"));
			assertEquals(p.toString(), size(x, "range"), Reply.num(p, "range"));
			for (String k : new String[] { "wrong", "shifted", "missing", "extra", "octave_shifted" }) {
				int n = 0;
				for (JsonElement t : x.getAsJsonArray("melody")) {
					n += t.getAsJsonObject().getAsJsonObject("counts").get(k).getAsInt();
				}
				assertEquals(p + " " + k, n, Reply.num(p.getAsJsonObject("melody"), k));
			}
			listedBeats += beats;
		}
		if (with == size(c, "problem_measures")) { // all of them listed: they add up to the summary
			assertEquals(d.getAsJsonObject("summary").get("chord_missing_beats").getAsInt(), listedBeats);
		}
		return c;
	}

	private static final int BARS = 40;
	/** An instrument whose range (C5 to E7) is known without the game's sound files. */
	private static final int WHISTLE = 3;

	/** Two reference tracks as melody and chord part of one score track; the chord part is above the melody at times. */
	private void twoVoices(int transpose) throws Exception {
		List<N> a = line(BARS, 4, 64);
		List<N> b = line(BARS, 2, 60);
		reference(FOUR_FOUR, List.of(a, b));
		m.ok("project_new", obj("title", "t", "tempo", 120));
		m.ok("track_add", obj("name", "a", "program", 0));
		put(1, "melody", a, transpose, 0);
		put(1, "chord1", b, transpose, 0);
		m.ok("compare_set_mapping", obj("mapping", obj("1", obj("melody_from", arr(1)))));
	}

	@Test
	public void aScoreEqualToItsReferenceHasNoProblemMeasure() throws Exception {
		twoVoices(0);
		JsonObject c = agree("from_measure", 1, "to_measure", BARS);
		assertEquals(0, c.getAsJsonObject("measures_summary").get("with_problems").getAsInt());
		assertEquals(0, c.getAsJsonArray("problem_measures").size());
		assertTrue("the voices cross, which is no problem", c.getAsJsonObject("summary").get("crossings").getAsInt() > 0);
		assertEquals(0, c.getAsJsonObject("summary").get("chord_missing_beats").getAsInt());
	}

	/** An octave higher with octave_tolerant: every note counts as matched, so no measure has a problem. */
	@Test
	public void notesAcceptedAnOctaveOffAreNoProblem() throws Exception {
		twoVoices(12);
		JsonObject c = agree("from_measure", 1, "to_measure", BARS, "octave_tolerant", true);
		assertEquals(BARS * 4, c.getAsJsonObject("summary").getAsJsonObject("melody").get("octave_shifted").getAsInt());
		assertEquals(0, c.getAsJsonObject("measures_summary").get("with_problems").getAsInt());
		// without it the same notes are wrong in every measure
		c = agree("from_measure", 1, "to_measure", BARS);
		assertEquals(BARS, c.getAsJsonObject("measures_summary").get("with_problems").getAsInt());
	}

	@Test
	public void onlyTheMeasuresWithKnownDifferencesAreListed() throws Exception {
		twoVoices(0);
		m.ok("score_delete_notes", obj("track", 1, "part", "melody", "from_measure", 30, "to_measure", 30));
		m.ok("score_delete_notes", obj("track", 1, "part", "melody", "from_measure", 7, "to_measure", 7));
		put(1, "melody", List.of(new N(6 * 384, 96, 50), new N(6 * 384 + 96, 288, 51)), 0, 0); // two wrong notes instead of four
		m.ok("track_add", obj("name", "whistle", "program", WHISTLE));
		put(2, "melody", List.of(new N(11 * 384, 96, 60), new N(11 * 384 + 96, 96, 62)), 0, 0); // below its range
		JsonObject c = agree("from_measure", 1, "to_measure", BARS);
		assertEquals(2, c.getAsJsonObject("summary").get("range_violations").getAsInt());
		List<Integer> listed = new ArrayList<>();
		for (JsonElement e : c.getAsJsonArray("problem_measures")) {
			listed.add(e.getAsJsonObject().get("measure").getAsInt());
		}
		listed.sort(null);
		assertEquals(List.of(7, 12, 30), listed);
		assertEquals(BARS - 3, c.getAsJsonObject("measures_summary").get("clean").getAsInt());
		assertFalse(c.get("text").getAsString().contains("모두 악보에 들어 있습니다"));
	}

	// ---- compare_suggest_mapping

	private JsonObject suggest(Object... args) {
		return Json.parseStrict(m.text("compare_suggest_mapping", obj(args))).getAsJsonObject();
	}

	/** Reference track of the first suggestion for score track 1; the suggested mapping must name the same one. */
	private static int first(JsonObject s) {
		JsonObject c = s.getAsJsonArray("tracks").get(0).getAsJsonObject().getAsJsonArray("suggestions").get(0).getAsJsonObject();
		assertEquals(c.get("ref_track"), s.getAsJsonObject("suggested_mapping").getAsJsonObject("1").getAsJsonArray("melody_from").get(0));
		return c.get("ref_track").getAsInt();
	}

	private void newScore(List<N> melody, int transpose) {
		m.ok("project_new", obj("title", "t", "tempo", 120));
		m.ok("track_add", obj("name", "a", "program", 0));
		put(1, "melody", melody, transpose, 0);
	}

	/** Every {@code each}-th note of {@code top} as it is, the others a semitone up (so they match nothing). */
	private static List<N> partly(List<N> top, int count, int same) {
		List<N> l = new ArrayList<>();
		int step = top.size() / count;
		for (int i = 0; i < count; i++) {
			N n = top.get(i * step);
			l.add(new N(n.tick(), n.len(), n.pitch() + (i < same ? 0 : 25)));
		}
		return l;
	}

	/** The score track is the top line of a dense track: unrelated short tracks stay behind it, however well they match. */
	@Test
	public void aReducedPartFindsTheTrackItCameFrom() throws Exception {
		List<N> top = line(BARS, 8, 72);
		List<N> dense = new ArrayList<>(top);
		for (N n : top) {
			for (int k = 1; k < 4; k++) {
				dense.add(new N(n.tick(), n.len(), n.pitch() - 12 - 5 * k));
			}
		}
		// 2 of 40, 16 of 40 (matched - half of the missed > 0), 3 of 4 notes
		reference(FOUR_FOUR, List.of(partly(top, 40, 2), partly(top, 40, 16), partly(top, 4, 3), dense));
		newScore(top, 0);
		assertEquals(4, first(suggest("from_measure", 1, "to_measure", BARS)));
		// the part plays only in the first quarter of the song
		newScore(top.subList(0, top.size() / 4), 0);
		assertEquals(4, first(suggest("from_measure", 1, "to_measure", BARS)));
	}

	/** Written an octave off, the source matches only when moved: it still comes first, and the reply says what to do. */
	@Test
	public void aPartAnOctaveOffFindsItsTrackToo() throws Exception {
		List<N> top = line(BARS, 8, 72);
		List<N> bell = new ArrayList<>();
		for (N n : partly(top, 40, 6)) {
			bell.add(new N(n.tick(), n.len(), n.pitch() + 12));
		}
		reference(FOUR_FOUR, List.of(bell, top));
		newScore(top, 12);
		JsonObject s = suggest("from_measure", 1, "to_measure", BARS);
		assertEquals(2, first(s));
		JsonObject t = s.getAsJsonArray("tracks").get(0).getAsJsonObject();
		JsonObject c = t.getAsJsonArray("suggestions").get(0).getAsJsonObject();
		assertEquals(top.size(), c.get("octave_shift_matched").getAsInt());
		assertEquals(1, c.get("octave_shift").getAsInt());
		assertTrue(t.get("note").getAsString(), t.get("note").getAsString().contains("octave_tolerant"));
	}

	/** No reference track explains the part: the suggestion is still there, with a note that it hardly matches. */
	@Test
	public void aFirstSuggestionThatHardlyMatchesSaysSo() throws Exception {
		List<N> top = line(BARS, 8, 72);
		reference(FOUR_FOUR, List.of(partly(top, 60, 2), partly(top, 80, 1)));
		newScore(top, 0);
		JsonObject t = suggest("from_measure", 1, "to_measure", BARS).getAsJsonArray("tracks").get(0).getAsJsonObject();
		assertTrue(t.get("note").toString(), t.get("note").getAsString().contains("없을 수 있"));
		reference(FOUR_FOUR, List.of(top));
		t = suggest("from_measure", 1, "to_measure", BARS).getAsJsonArray("tracks").get(0).getAsJsonObject();
		assertTrue(t.toString(), !t.has("note") || t.get("note").isJsonNull());
	}

	// ---- measure offsets

	private static String notes(JsonObject c) {
		return c.getAsJsonArray("notes_skipped").toString();
	}

	private static int melody(JsonObject c, String key) {
		return c.getAsJsonObject("summary").getAsJsonObject("melody").get(key).getAsInt();
	}

	/** A four-bar loop after a one-bar intro in the reference; the score starts with the loop: score = reference - 1. */
	@Test
	public void autoOffsetFindsANegativeOffsetFromMeasureOne() throws Exception {
		List<N> loop = new ArrayList<>();
		List<N> ref = new ArrayList<>(List.of(new N(0, 384, 50)));
		for (int i = 0; i < 32 * 4; i++) {
			N n = new N(i * 96, 96, 55 + (i % 16) * 5 % 17 + i % 16);
			loop.add(n);
			ref.add(new N(n.tick() + 384, 96, n.pitch()));
		}
		reference(FOUR_FOUR, List.of(ref));
		newScore(loop, 0);
		m.ok("compare_set_mapping", obj("mapping", obj("1", obj("melody_from", arr(1)))));
		for (int from : new int[] { 1, 2 }) {
			JsonObject c = compare("from_measure", from, "to_measure", 33, "measure_offset", "auto");
			assertEquals(-1, c.get("measure_offset_used").getAsInt());
			assertEquals(arr(2, 33), c.get("range"));
			assertEquals(arr(1, 32), c.get("score_range"));
			assertEquals(128, melody(c, "matched"));
			assertEquals(0, melody(c, "missing") + melody(c, "extra") + melody(c, "wrong") + melody(c, "shifted"));
			assertEquals(0, c.getAsJsonObject("summary").get("chord_missing_beats").getAsInt());
			// the measure that was left out, and the note in it, are named in the notes and in the text
			assertEquals(notes(c), from == 1, notes(c).contains("참조 1마디에 대응하는 악보 마디가 없어") && notes(c).contains("음 1개"));
			assertEquals(from == 1, c.get("text").getAsString().contains("악보 시작 전 마디"));
		}
		// the suggestion takes the same offset, and its mapping works from measure 1
		JsonObject s = suggest("from_measure", 1, "to_measure", 33, "measure_offset", "auto");
		assertEquals(-1, s.get("measure_offset_used").getAsInt());
		assertTrue(notes(s), notes(s).contains("악보 시작 전 마디"));
		m.ok("compare_set_mapping", obj("mapping", s.get("suggested_mapping")));
		JsonObject c = compare("from_measure", 1, "to_measure", 33);
		assertEquals(-1, c.get("measure_offset_used").getAsInt());
		assertEquals(128, melody(c, "matched"));
		assertTrue(notes(c), notes(c).contains("악보 시작 전 마디"));
		// an offset given in the call is still checked against the range, and the refusal says which measure would do
		JsonObject e = m.err("compare", obj("from_measure", 1, "to_measure", 33, "measure_offset", -1), "BAD_ARGUMENT");
		assertTrue(e.toString(), e.get("message").getAsString().contains("from_measure를 2 이상"));
	}

	/** A range too short for the larger negative offsets: the reply names the ones it did not try. */
	@Test
	public void autoOffsetNamesTheOffsetsItDidNotTry() throws Exception {
		List<N> l = line(8, 4, 60);
		reference(FOUR_FOUR, List.of(l));
		newScore(l, 0);
		JsonObject c = compare("from_measure", 1, "to_measure", 3, "measure_offset", "auto");
		assertEquals(0, c.get("measure_offset_used").getAsInt());
		assertTrue(notes(c), notes(c).contains("시험하지 않은 마디 차(auto): -4부터 -3 "));
		assertTrue(notes(suggest("from_measure", 1, "to_measure", 3, "measure_offset", "auto")).contains("시험하지 않은 마디 차"));
		assertFalse(notes(compare("from_measure", 1, "to_measure", 5, "measure_offset", "auto")).contains("시험하지 않은"));
	}

	/** Track 1 follows the reference two measures late, track 2 in time, each with its own offset in the mapping. */
	private void mixedOffsets(List<N> a, List<N> b) throws Exception {
		reference(FOUR_FOUR, List.of(a, b));
		newScore(List.of(), 0);
		put(1, "melody", a, 0, 2 * 384);
		m.ok("track_add", obj("name", "b", "program", 0));
		put(2, "melody", b, 0, 0);
		m.ok("compare_set_mapping", obj("mapping", obj("1", obj("melody_from", arr(1), "measure_offset", 2), "2",
				obj("melody_from", arr(2), "measure_offset", 0))));
	}

	@Test
	public void tracksWithTheirOwnOffsetAreComparedWithIt() throws Exception {
		mixedOffsets(line(BARS, 4, 72), line(BARS, 2, 48));
		JsonObject c = agree("from_measure", 1, "to_measure", BARS);
		assertEquals(BARS * 6, melody(c, "matched"));
		assertEquals(0, c.getAsJsonObject("summary").get("chord_missing_beats").getAsInt());
		assertEquals(0, c.getAsJsonObject("summary").get("chord_extra_beats").getAsInt());
		assertEquals(0, c.getAsJsonObject("measures_summary").get("with_problems").getAsInt());
		// what was used is in the reply: a field, a note, the text
		assertEquals(obj("1", 2, "2", 0), c.get("measure_offset_by_track"));
		assertTrue(notes(c), notes(c).contains("매핑 항목마다 다름: +2: 트랙 1, 0: 트랙 2"));
		assertTrue(c.get("text").getAsString().contains("매핑 항목마다 다름"));
		// one selected track has one offset, whatever the other entries say
		JsonObject one = compare("from_measure", 1, "to_measure", BARS, "tracks", arr(1));
		assertEquals(2, one.get("measure_offset_used").getAsInt());
		assertEquals(arr(3, BARS + 2), one.get("score_range"));
		assertFalse(one.has("measure_offset_by_track"));
		// an offset in the call is for every track
		JsonObject call = compare("from_measure", 1, "to_measure", BARS, "measure_offset", 0);
		assertFalse(call.has("measure_offset_by_track"));
		assertFalse(notes(call).contains("매핑 항목마다 다름"));
	}

	/** Range violations and crossings are listed in the reference measure of their own track, and the write summary too. */
	@Test
	public void measureListAndWriteSummaryFollowTheTrackOffsets() throws Exception {
		List<N> a = line(BARS, 4, 72);
		mixedOffsets(a, line(BARS, 2, 48));
		m.ok("track_set", obj("track", 1, "program", WHISTLE));
		m.ok("score_delete_notes", obj("track", 1, "part", "melody", "from_measure", 12, "to_measure", 12)); // reference measure 10
		m.ok("score_delete_notes", obj("track", 1, "part", "melody", "from_measure", 20, "to_measure", 20)); // reference measure 18
		JsonArray low = new JsonArray();
		for (int i = 0; i < 4; i++) {
			low.add(obj("tick", 11 * 384 + i * 96, "len", 96, "pitch", 61, "vel", 10));
		}
		JsonObject w = m.ok("score_put_notes", obj("track", 1, "part", "melody", "notes", low)).getAsJsonObject("compare_summary");
		// score measure 12 is reference measure 10 for track 1 and 12 for track 2: 4 + 2 reference notes
		JsonObject mel = w.getAsJsonObject("summary").getAsJsonObject("melody");
		assertEquals(w.toString(), 4, mel.get("wrong").getAsInt());
		assertEquals(w.toString(), 2, mel.get("matched").getAsInt());
		assertEquals(w.toString(), 0, mel.get("missing").getAsInt() + mel.get("extra").getAsInt());
		assertEquals(w.toString(), 6, w.getAsJsonObject("summary").getAsJsonObject("union").get("total").getAsInt());
		assertEquals(w.toString(), 4, w.getAsJsonObject("summary").get("range_violations").getAsInt());
		assertTrue(w.get("text").getAsString(), w.get("text").getAsString().contains("트랙마다 다름"));

		JsonObject c = agree("from_measure", 1, "to_measure", BARS);
		List<Integer> listed = new ArrayList<>();
		for (JsonElement e : c.getAsJsonArray("problem_measures")) {
			JsonObject p = e.getAsJsonObject();
			listed.add(p.get("measure").getAsInt());
			assertEquals(p.toString(), p.get("measure").getAsInt() == 10 ? 4 : 0, Reply.num(p, "range"));
		}
		listed.sort(null);
		assertEquals(List.of(10, 18), listed);
	}

	// ---- meters

	/** One 5/8 measure among 4/4: the same in score and reference, also after score_finalize put a measure in front. */
	@Test
	public void metersThatAgreeInTheRangeAreNotReported() throws Exception {
		List<N> l = new ArrayList<>();
		for (int i = 0; i < 74; i++) {
			l.add(new N(i * 48, 48, 60 + i * 5 % 11));
		}
		reference(new int[][] { { 0, 4, 4 }, { 4 * 384, 5, 8 }, { 4 * 384 + 240, 4, 4 } }, List.of(l));
		m.ok("project_new", obj("title", "t", "tempo", 120, "time_signatures", arr(obj("measure", 1, "signature", "4/4"),
				obj("measure", 5, "signature", "5/8"), obj("measure", 6, "signature", "4/4"))));
		m.ok("track_add", obj("name", "a", "program", 0));
		put(1, "melody", l, 0, 0);
		m.ok("compare_set_mapping", obj("mapping", obj("1", obj("melody_from", arr(1)))));
		assertFalse(notes(compare("from_measure", 1, "to_measure", 10)).contains("박자 구성"));
		int lead = m.ok("score_finalize", obj()).getAsJsonObject("signature").get("measures_inserted").getAsInt();
		assertTrue(lead > 0);
		JsonObject c = compare("from_measure", 1, "to_measure", 10, "measure_offset", lead);
		assertEquals(74, melody(c, "matched"));
		assertFalse(notes(c), notes(c).contains("박자 구성"));
		assertFalse(c.get("text").getAsString().contains("박자 구성"));
		assertFalse(notes(suggest("from_measure", 1, "to_measure", 10, "measure_offset", lead)).contains("박자 구성"));
		// a real difference in the range is still said, one after the range is not
		m.ok("project_new", obj("title", "t", "tempo", 120));
		m.ok("track_add", obj("name", "a", "program", 0));
		put(1, "melody", l, 0, 0);
		assertTrue(notes(compare("from_measure", 1, "to_measure", 10)).contains("박자 구성"));
		assertFalse(notes(compare("from_measure", 1, "to_measure", 4)).contains("박자 구성"));
	}
}
