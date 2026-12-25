package mabibridge.mcp;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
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

/** What the reference tools answer for a MIDI file is what the file holds: repeats, untouched tracks, tempo at the start, one-track files. */
public class ReferenceReadingToolsTest {

	private ServerState state;
	private ToolRegistry tools;
	private Path tmp;

	@Before
	public void setUp() throws IOException {
		Path base = Path.of(System.getProperty("java.io.tmpdir"));
		Files.createDirectories(base);
		tmp = Files.createTempDirectory(base, "refread-");
		BridgeEngine engine = new BridgeEngine(BridgeEngine.Config.defaults().withSnapshots(tmp.resolve("snapshots"))
				.withDls(List.of(tmp.resolve("none.dls"))));
		state = new ServerState(engine, null);
		state.setCompareHook(CompareHooks.discover(engine));
		tools = ToolRegistry.standard();
	}

	/** The reply as sent (compact unless args ask for detail). Arguments are written with ' for ". */
	private JsonObject ok(String tool, String args) {
		JsonObject p = new JsonObject();
		p.addProperty("name", tool);
		p.add("arguments", json(args));
		JsonObject m = json("{'jsonrpc':'2.0','id':1,'method':'tools/call'}");
		m.add("params", p);
		McpServer s = new McpServer(state, tools, new ByteArrayInputStream(new byte[0]), new ByteArrayOutputStream(), "t");
		JsonObject r = s.handleMessage(m).getAsJsonObject("result");
		String text = r.getAsJsonArray("content").get(0).getAsJsonObject().get("text").getAsString();
		assertFalse(tool + ": " + text, r.has("isError") && r.get("isError").getAsBoolean());
		return Json.parseStrict(text).getAsJsonObject();
	}

	private static JsonObject json(String s) {
		return Json.parseStrict(s.replace('\'', '"')).getAsJsonObject();
	}

	// ------------------------------------------------------------------ files

	private static final int RES = 480;

	private static void on(Track t, long tick, int ch, int pitch) throws Exception {
		t.add(new MidiEvent(new ShortMessage(ShortMessage.NOTE_ON, ch - 1, pitch, 90), tick));
	}

	private static void off(Track t, long tick, int ch, int pitch) throws Exception {
		t.add(new MidiEvent(new ShortMessage(ShortMessage.NOTE_OFF, ch - 1, pitch, 0), tick));
	}

	private static void note(Track t, long tick, long len, int ch, int pitch) throws Exception {
		on(t, tick, ch, pitch);
		off(t, tick + len, ch, pitch);
	}

	private static void meta(Track t, long tick, int type, int... data) throws Exception {
		byte[] d = new byte[data.length];
		for (int i = 0; i < d.length; i++) {
			d[i] = (byte) data[i];
		}
		t.add(new MidiEvent(new MetaMessage(type, d, d.length), tick));
	}

	private static void tempo(Track t, long tick, double bpm) throws Exception {
		int us = (int) Math.round(60e6 / bpm);
		meta(t, tick, 0x51, us >> 16, us >> 8, us);
	}

	private static void signature(Track t, long tick, int num, int den) throws Exception {
		meta(t, tick, 0x58, num, Integer.numberOfTrailingZeros(den), 24, 8);
	}

	private static Sequence song() throws Exception {
		Sequence q = new Sequence(Sequence.PPQ, RES);
		Track c = q.createTrack();
		tempo(c, 0, 120);
		signature(c, 0, 4, 4);
		return q;
	}

	private JsonObject load(Sequence q, int format, String more) throws Exception {
		Path f = Files.createTempFile(tmp, "ref", ".mid");
		MidiSystem.write(q, format, f.toFile());
		return ok("reference_load", "{'path':'" + f.toString().replace("\\", "/") + "'" + more + "}");
	}

	/** "start+length:pitch" in source ticks. */
	private List<String> notes(int track) {
		JsonObject r = ok("reference_notes", "{'from_measure':1,'to_measure':500,'tracks':[" + track + "],'max':5000,'detail':true}");
		List<String> l = new ArrayList<>();
		for (JsonElement e : r.getAsJsonArray("notes")) {
			JsonObject n = e.getAsJsonObject();
			l.add(n.get("src_tick") + "+" + n.get("src_len") + ":" + n.get("pitch"));
		}
		return l;
	}

	private void score(long[][] tickLenPitch) {
		ok("project_new", "{'title':'t','tempo':120}");
		ok("track_add", "{'name':'a','program':0}");
		StringBuilder b = new StringBuilder();
		for (long[] n : tickLenPitch) {
			b.append(b.length() == 0 ? "" : ",").append("{'tick':" + n[0] + ",'len':" + n[1] + ",'pitch':" + n[2] + "}");
		}
		ok("score_put_notes", "{'track':1,'part':'melody','notes':[" + b + "]}");
	}

	// ------------------------------------------------------------------ repeated notes

	/** Four repeated quarters whose note-ons stand before the note-off of the note before. */
	@Test
	public void repeatedNotesReachCompareAndTheVoiceDraft() throws Exception {
		Sequence q = song();
		Track t = q.createTrack();
		for (int i = 0; i < 4; i++) {
			on(t, i * RES, 1, 67);
		}
		for (int i = 0; i < 4; i++) {
			off(t, i * RES + RES, 1, 67);
		}
		JsonObject w = load(q, 1, "").getAsJsonObject("warnings");
		assertEquals(0, w.get("zero_length_notes").getAsInt());
		assertEquals(0, w.get("orphan_note_offs").getAsInt());
		assertEquals(0, w.get("retriggers").getAsInt());
		assertEquals(List.of("0+480:67", "480+480:67", "960+480:67", "1440+480:67"), notes(2));
		score(new long[][] { { 0, 96, 67 }, { 96, 96, 67 }, { 192, 96, 67 }, { 288, 96, 67 } });
		ok("compare_set_mapping", "{'mapping':{'1':{'melody_from':[2]}}}");
		JsonObject c = ok("compare", "{'from_measure':1,'to_measure':1}").getAsJsonObject("summary").getAsJsonObject("melody");
		assertEquals(c.toString(), 4, c.get("matched").getAsInt());
		assertEquals(c.toString(), 0, c.get("extra").getAsInt());
		assertEquals(4, ok("reference_voice_draft", "{'tracks':[2],'from_measure':1,'to_measure':1,'voices':1}").get("total").getAsInt());
		assertEquals(3, w.get("note_offs_after_note_on").getAsInt());
	}

	/** A note of length 0 is left out by the tools that count notes; the reply that leaves it out says how many. */
	@Test
	public void notesOfLengthZeroAreCountedWhereTheyAreLeftOut() throws Exception {
		Sequence q = song();
		Track t = q.createTrack();
		note(t, 0, 0, 1, 72);
		note(t, 480, 480, 1, 74);
		note(t, 1200, 0, 1, 76);
		JsonObject l = load(q, 1, "");
		assertEquals(2, l.getAsJsonObject("warnings").get("zero_length_notes").getAsInt());
		assertTrue(l.getAsJsonObject("warnings").get("messages").toString(),
				l.getAsJsonObject("warnings").get("messages").toString().contains("compare"));
		assertEquals(2, ok("reference_voice_draft", "{'tracks':[2],'from_measure':1,'to_measure':1,'voices':1}")
				.get("skipped_zero_length").getAsInt());
		score(new long[][] { { 96, 96, 74 } });
		ok("compare_set_mapping", "{'mapping':{'1':{'melody_from':[2]}}}");
		JsonObject s = ok("compare", "{'from_measure':1,'to_measure':1}").getAsJsonObject("summary");
		assertEquals(s.toString(), 2, s.get("ignored_zero_length").getAsInt());
	}

	// ------------------------------------------------------------------ cleanup and regrid

	/** Track 2: a shuffle, sixteenth triplets, a note of length 0, note-ons before the note-offs of one tick. Track 3: a bass. */
	private static Sequence twoTracks() throws Exception {
		Sequence q = song();
		Track t = q.createTrack();
		meta(t, 0, 0x03, 'A');
		for (int i = 0; i < 16; i++) { // long-short: 2/3 + 1/3 of a beat, one pitch, each note-on before the note-off
			on(t, i * RES, 1, 67);
			if (i > 0) {
				off(t, i * RES, 1, 67);
			}
			on(t, i * RES + 320, 1, 67);
			off(t, i * RES + 320, 1, 67);
		}
		off(t, 16 * RES, 1, 67);
		for (int i = 0; i < 24; i++) {
			note(t, 8 * RES + i * 80, 79, 1, 80 + i % 3);
		}
		note(t, 9601, 0, 1, 90);
		t.add(new MidiEvent(new ShortMessage(ShortMessage.CONTROL_CHANGE, 0, 64, 127), 7777));
		meta(t, 6 * 4 * RES, 0x2F);
		Track u = q.createTrack();
		for (int i = 0; i < 16; i++) {
			note(u, i * RES, RES, 2, 43);
		}
		return q;
	}

	private String triplets(int track) {
		JsonObject g = ok("reference_notes", "{'from_measure':1,'to_measure':4,'tracks':[" + track + "]}").getAsJsonObject("grid_summary");
		return g.get("triplet") + " triplet, " + g.get("straight") + " straight";
	}

	/** Start and length of every note in beats: what stays equal when the file's resolution changes. */
	private List<String> beats(int track, int resolution) {
		List<String> l = new ArrayList<>();
		for (String n : notes(track)) {
			String[] x = n.split("[+:]");
			l.add(String.format("%.9f %.9f %s", Double.parseDouble(x[0]) / resolution, Double.parseDouble(x[1]) / resolution, x[2]));
		}
		return l;
	}

	/** Every way to clean one track leaves the notes, the grid, the counts and the length of everything else as they were. */
	@Test
	public void cleanupOfOneTrackLeavesTheOthersToTheTick() throws Exception {
		for (String how : new String[] { "'quantize':16", "'quantize':32,'top_line':true", "'min_length_ticks':1",
				"'fold_to_range':[48,72],'max_polyphony':1" }) {
			JsonObject before = load(twoTracks(), 1, "");
			List<String> other = notes(2);
			String grid = triplets(2);
			assertEquals("12 triplet, 4 straight", grid); // the beats of the sixteenth triplets count as straight
			ok("reference_cleanup", "{'track':3," + how + "}");
			assertEquals(how, other, notes(2));
			assertEquals(how, grid, triplets(2));
			// a second cleanup starts from the first one's result
			ok("reference_cleanup", "{'track':3,'fold_to_range':[60,72]}");
			assertEquals(how, other, notes(2));
			JsonObject after = ok("reference_info", "{}");
			for (String k : new String[] { "measure_count", "seconds", "tempos", "time_signatures", "resolution", "tick_length" }) {
				assertEquals(how + " " + k, before.get(k), after.get(k));
			}
			assertEquals(how, before.getAsJsonArray("tracks").get(1), after.getAsJsonArray("tracks").get(1));
			assertEquals(how, before.getAsJsonObject("warnings"), after.getAsJsonObject("warnings"));
		}
	}

	/** Resolutions that do not hold the 96-tick grid in whole ticks. */
	@Test
	public void cleanupKeepsTheOthersAtAnyResolution() throws Exception {
		for (int res : new int[] { 24, 96, 100, 220, 1024, 10080, 25600, 32767 }) {
			Sequence q = new Sequence(Sequence.PPQ, res);
			Track t = q.createTrack();
			Track u = q.createTrack();
			for (int i = 0; i < 12; i++) {
				note(t, (long) i * res / 3, res / 3, 1, 60 + i);
				note(u, (long) i * res / 2, res / 2, 2, 40 + i);
			}
			load(q, 1, "");
			JsonArray before = ok("reference_notes", "{'from_measure':1,'to_measure':9,'tracks':[1]}").getAsJsonArray("notes");
			String grid = triplets(1);
			List<String> beats = beats(1, res);
			ok("reference_cleanup", "{'track':2,'quantize':16}");
			assertEquals("resolution " + res, beats, beats(1, ok("reference_info", "{}").get("resolution").getAsInt()));
			assertEquals("resolution " + res, before,
					ok("reference_notes", "{'from_measure':1,'to_measure':9,'tracks':[1]}").getAsJsonArray("notes"));
			assertEquals("resolution " + res, grid, triplets(1));
			JsonArray cleaned = ok("reference_notes", "{'from_measure':1,'to_measure':9,'tracks':[2]}").getAsJsonArray("notes");
			for (int i = 0; i < 12; i++) {
				JsonObject n = cleaned.get(i).getAsJsonObject();
				assertEquals("resolution " + res, "48 " + i * 48, n.get("len") + " " + n.get("tick"));
			}
		}
	}

	/** Without quantize the cleaned track keeps its own ticks too: a shuffle is not pushed onto a coarser grid. */
	@Test
	public void cleanupWithoutQuantizeDoesNotMoveNotes() throws Exception {
		Sequence q = song();
		Track t = q.createTrack();
		for (int i = 0; i < 16; i++) {
			note(t, i * RES, 320, 1, 67);
			note(t, i * RES + 320, 160, 1, 69);
			note(t, i * RES + 1, 319, 1, 60); // under the melody, one tick late
		}
		load(q, 1, "");
		JsonObject r = ok("reference_cleanup", "{'track':2,'top_line':true}");
		assertEquals(16, r.getAsJsonObject("counts").get("top_line_dropped").getAsInt());
		assertEquals("16 triplet, 0 straight", triplets(2));
		assertEquals(List.of("0+320:67", "320+160:69", "480+320:67"), notes(2).subList(0, 3));
		assertEquals(32, notes(2).size());
		// a top line is one voice to the tick: an overlap smaller than the 6-tick grid is cut too
		q = song();
		t = q.createTrack();
		note(t, 0, 484, 1, 67);
		note(t, 480, 480, 1, 69);
		load(q, 1, "");
		ok("reference_cleanup", "{'track':2,'top_line':true}");
		assertEquals(List.of("0+480:67", "480+480:69"), notes(2));
	}

	/** The most notes that sound at once in the loaded file, counted in its own ticks. */
	private int sounding(int track) {
		List<long[]> ns = new ArrayList<>();
		for (String n : notes(track)) {
			String[] x = n.split("[+:]");
			ns.add(new long[] { Long.parseLong(x[0]), Long.parseLong(x[0]) + Long.parseLong(x[1]) });
		}
		int max = 0;
		for (long[] a : ns) {
			max = Math.max(max, (int) ns.stream().filter(b -> b[0] <= a[0] && b[1] > a[0]).count());
		}
		return max;
	}

	/** What the cleanup reports about notes sounding together holds in the file it wrote, also below the 6-tick grid. */
	@Test
	public void thePolyphonyOfTheReplyIsThatOfTheFile() throws Exception {
		Sequence q = song();
		Track t = q.createTrack();
		note(t, 0, 484, 1, 67);
		note(t, 480, 480, 1, 69);
		load(q, 1, "");
		JsonObject r = ok("reference_cleanup", "{'track':2}"); // no limit: the overlap stays and is counted
		assertEquals(List.of("0+484:67", "480+480:69"), notes(2));
		assertEquals(2, r.get("max_simultaneous_before").getAsInt());
		assertEquals(2, r.get("max_simultaneous_after").getAsInt());
		for (String how : new String[] { "'max_polyphony':1", "'top_line':true" }) {
			load(q, 1, "");
			r = ok("reference_cleanup", "{'track':2," + how + "}");
			assertEquals(how, List.of("0+480:67", "480+480:69"), notes(2));
			assertEquals(how, 1, r.get("max_simultaneous_after").getAsInt());
			assertTrue(how + r, r.get("counts").toString().contains("_truncated\":1"));
		}
		// an overlap within the limit is not touched
		load(q, 1, "");
		r = ok("reference_cleanup", "{'track':2,'max_polyphony':2}");
		assertEquals(List.of("0+484:67", "480+480:69"), notes(2));
		assertEquals(0, r.getAsJsonObject("counts").get("polyphony_truncated").getAsInt());
	}

	/** Notes that ring a few ticks into the next onset: only as many as are over the limit are cut there, the lowest first. */
	@Test
	public void onlyTheLowestTailsOverTheLimitAreCut() throws Exception {
		for (int tails = 1; tails <= 4; tails++) {
			for (int onsets = 1; onsets <= 2; onsets++) {
				for (int limit = tails; limit <= tails + onsets; limit++) { // the first chord itself is within the limit
					Sequence q = song();
					Track t = q.createTrack();
					int kept = Math.min(onsets, limit);
					int cut = tails + kept - limit;
					List<String> want = new ArrayList<>();
					for (int i = 0; i < tails; i++) {
						note(t, 0, 484, 1, 60 + 2 * i);
						want.add("0+" + (i < cut ? 480 : 484) + ":" + (60 + 2 * i));
					}
					for (int i = 0; i < onsets; i++) { // one below most tails, one above
						note(t, 480, 480, 1, 61 + 10 * i);
						if (i >= onsets - kept) {
							want.add("480+480:" + (61 + 10 * i));
						}
					}
					load(q, 1, "");
					JsonObject r = ok("reference_cleanup", "{'track':2,'max_polyphony':" + limit + "}");
					String what = tails + " tails, " + onsets + " onsets, limit " + limit;
					assertEquals(what, want.stream().sorted().toList(), notes(2).stream().sorted().toList());
					assertEquals(what, cut, r.getAsJsonObject("counts").get("polyphony_truncated").getAsInt());
				}
			}
		}
		// two onsets of one chord a few ticks apart: each cuts one more
		Sequence q = song();
		Track t = q.createTrack();
		note(t, 0, 484, 1, 60);
		note(t, 0, 484, 1, 64);
		note(t, 480, 480, 1, 69);
		note(t, 482, 478, 1, 71);
		load(q, 1, "");
		ok("reference_cleanup", "{'track':2,'max_polyphony':2}");
		assertEquals(List.of("0+480:60", "0+482:64", "480+480:69", "482+478:71"), notes(2).stream().sorted().toList());
	}

	@Test
	public void noLimitIsExceededInTheFileWhateverThePlaying() throws Exception {
		java.util.Random rnd = new java.util.Random(5);
		for (int k = 0; k < 60; k++) {
			Sequence q = song();
			Track t = q.createTrack();
			for (int v = 0; v < 4; v++) { // played by hand: every start and end a few ticks off
				long at = rnd.nextInt(12);
				for (int i = 0; i < 24; i++) {
					long len = 120 * (1 + rnd.nextInt(4));
					long s = Math.max(0, at + rnd.nextInt(25) - 12);
					note(t, s, Math.max(1, len + rnd.nextInt(41) - 20), 1, 40 + 12 * v + rnd.nextInt(12));
					at += len;
				}
			}
			for (String how : new String[] { "", ",'max_polyphony':1", ",'max_polyphony':2", ",'max_polyphony':3", ",'top_line':true",
					",'fold_to_range':[60,71],'max_polyphony':2", ",'fold_to_range':[60,71]", ",'quantize':32,'max_polyphony':2",
					",'dedupe_ticks':12,'min_length_ticks':12,'max_polyphony':3" }) {
				load(q, 1, "");
				int dry = ok("reference_cleanup", "{'track':2,'dry_run':true" + how + "}").get("max_simultaneous_after").getAsInt();
				int said = ok("reference_cleanup", "{'track':2" + how + "}").get("max_simultaneous_after").getAsInt();
				String what = "file " + k + how;
				assertEquals(what, said, dry);
				assertEquals(what, sounding(2), said);
				int limit = how.contains("top_line") ? 1 : how.contains("max_poly") ? how.charAt(how.indexOf("phony':") + 7) - '0' : 99;
				assertTrue(what + ": " + said, said <= limit);
			}
		}
	}

	/** A note of length 0 makes no sound; rewriting the reference must not give it one, and says how many it left out. */
	@Test
	public void silentNotesDoNotBecomeAudible() throws Exception {
		Sequence q = song();
		Track t = q.createTrack();
		note(t, 0, 480, 1, 60);
		note(t, 960, 0, 1, 72);
		note(t, 1440, 480, 1, 62);
		load(q, 1, "");
		JsonObject c = ok("reference_cleanup", "{'track':2,'quantize':16,'top_line':true}").getAsJsonObject("counts");
		assertEquals(c.toString(), 3, c.get("notes_before").getAsInt());
		assertEquals(c.toString(), 1, c.get("zero_length_dropped").getAsInt());
		assertEquals(c.toString(), 2, c.get("notes_after").getAsInt());
		assertEquals(List.of("0+480:60", "1440+480:62"), notes(2));
		JsonObject g = ok("reference_regrid", "{'bpm':120,'first_downbeat_sec':0}");
		assertEquals(3, g.get("notes_in").getAsInt());
		assertEquals(2, g.get("notes_written").getAsInt());
		assertEquals(1, g.get("dropped_zero_length").getAsInt());
		assertEquals(List.of("0+96:60", "288+96:62"), notes(2));
	}

	/** Regrid at the file's own tempo keeps triplets, and so does a cleanup of another track after it. */
	@Test
	public void tripletsStayTripletsAfterRegridAndCleanup() throws Exception {
		load(twoTracks(), 1, "");
		ok("reference_regrid", "{'bpm':120,'first_downbeat_sec':0}");
		assertEquals("12 triplet, 4 straight", triplets(2));
		List<String> n = notes(2);
		ok("reference_cleanup", "{'track':3,'quantize':16}");
		assertEquals("12 triplet, 4 straight", triplets(2));
		assertEquals(n, notes(2));
	}

	// ------------------------------------------------------------------ tempo and meter at the start

	/** Several tempos on tick 0, in one track or in two: the last one plays, and every number of the reply is reckoned with it. */
	@Test
	public void theTempoThatPlaysAtTheStartIsTheInitialTempo() throws Exception {
		for (boolean twoTracks : new boolean[] { false, true }) {
			Sequence q = new Sequence(Sequence.PPQ, RES);
			Track c = q.createTrack();
			tempo(c, 0, 120);
			tempo(c, 0, 200);
			Track t = q.createTrack();
			tempo(twoTracks ? t : c, 0, 87);
			note(t, 0, 4 * RES, 1, 60);
			JsonObject r = load(q, 1, "");
			assertEquals(87.0, r.get("initial_bpm").getAsDouble(), 0.001);
			assertEquals(4 * 60 / 87.0, r.get("seconds").getAsDouble(), 0.0001);
			assertEquals(3, r.getAsJsonArray("tempos").size());
			assertTrue(r.getAsJsonArray("tempos").get(1).getAsJsonObject().get("overridden").getAsBoolean());
			assertFalse(r.getAsJsonArray("tempos").get(2).getAsJsonObject().has("overridden"));
			// a grid at the tempo the file plays at: one bar stays one bar
			ok("reference_regrid", "{'bpm':" + r.get("initial_bpm") + ",'first_downbeat_sec':0}");
			assertEquals(List.of("0+384:60"), notes(2));
		}
	}

	/** The tempo summary of a file with many tempos leaves out the ones that never play. */
	@Test
	public void theTempoSummaryLeavesOutTemposThatNeverPlay() throws Exception {
		Sequence q = new Sequence(Sequence.PPQ, RES);
		Track c = q.createTrack();
		tempo(c, 0, 240);
		tempo(c, 0, 90);
		for (int i = 1; i <= 14; i++) {
			tempo(c, i * RES, 90 + i);
		}
		note(c, 0, 16 * RES, 1, 60);
		JsonObject s = load(q, 1, "").getAsJsonObject("tempo_summary");
		assertEquals(90, s.get("first_bpm").getAsDouble(), 0.01);
		assertEquals(90, s.get("min_bpm").getAsDouble(), 0.01);
		assertEquals(104, s.get("max_bpm").getAsDouble(), 0.01);
		assertEquals(16, s.get("count").getAsInt());
	}

	/** A meter change a few ticks beside its bar line belongs to that bar line: listed bar, note bars and bar count agree. */
	@Test
	public void aMeterChangeBesideItsBarLineIsListedInItsBar() throws Exception {
		for (int beside : new int[] { -2, -1, 0, 1, 2, 9 }) {
			Sequence q = song();
			signature(q.getTracks()[0], 1920 + beside, 3, 4);
			signature(q.getTracks()[0], 1920 + 2 * 1440 + beside, 4, 4);
			Track t = q.createTrack();
			note(t, 0, 480, 1, 60);
			note(t, 1920, 480, 1, 62);
			note(t, 1920 + 2 * 1440, 1920, 1, 64);
			JsonObject r = load(q, 1, "");
			String m = "";
			for (JsonElement e : r.getAsJsonArray("time_signatures")) {
				JsonObject s = e.getAsJsonObject();
				m += s.get("measure") + ":" + s.get("numerator") + "@" + s.get("src_tick") + " ";
			}
			assertEquals("1:4@0 2:3@" + (1920 + beside) + " 4:4@" + (4800 + beside) + " ", m);
			assertEquals("beside " + beside, 4, r.get("measure_count").getAsInt());
			String bars = "";
			for (JsonElement e : ok("reference_notes", "{'from_measure':1,'to_measure':4,'tracks':[2]}").getAsJsonArray("notes")) {
				bars += e.getAsJsonObject().get("pos").getAsString() + " ";
			}
			assertEquals("beside " + beside, "1:1:0 2:1:0 4:1:0 ", bars);
			assertEquals(beside != 0, r.getAsJsonObject("warnings").get("messages").toString().contains("어긋나"));
			assertFalse(r.getAsJsonObject("warnings").get("messages").toString().contains("마디 중간"));
		}
		// half a bar early is a real short bar
		Sequence q = song();
		signature(q.getTracks()[0], 960, 3, 4);
		note(q.createTrack(), 960, 480, 1, 60);
		JsonObject r = load(q, 1, "");
		assertEquals(2, r.getAsJsonArray("time_signatures").get(1).getAsJsonObject().get("measure").getAsInt());
		assertTrue(r.getAsJsonObject("warnings").get("messages").toString().contains("마디 중간"));
	}

	// ------------------------------------------------------------------ several channels in one track

	/** Melody on channel 3, bass on 5, drums on 10; a program for a channel without notes. */
	private static void band(Track t) throws Exception {
		t.add(new MidiEvent(new ShortMessage(ShortMessage.PROGRAM_CHANGE, 2, 73, 0), 0));
		t.add(new MidiEvent(new ShortMessage(ShortMessage.PROGRAM_CHANGE, 4, 33, 0), 0));
		t.add(new MidiEvent(new ShortMessage(ShortMessage.PROGRAM_CHANGE, 6, 48, 0), 0));
		t.add(new MidiEvent(new ShortMessage(ShortMessage.PROGRAM_CHANGE, 9, 0, 0), 0));
		for (int i = 0; i < 32; i++) {
			note(t, i * RES, RES, 3, 72 + i % 5);
			note(t, i * RES, RES, 5, 36);
			note(t, i * RES, 60, 10, 36);
		}
		meta(t, 9 * 4 * RES, 0x2F);
	}

	private static List<String> column(JsonObject reply, String key) {
		List<String> l = new ArrayList<>();
		for (JsonElement e : reply.getAsJsonArray("tracks")) {
			l.add(String.valueOf(e.getAsJsonObject().get(key)).replace("\"", ""));
		}
		return l;
	}

	/** Format 0 with drums and pitched channels: a track per channel, each usable by its number, and the reply says so. */
	@Test
	public void formatZeroWithSeveralChannelsIsReadAsOneTrackPerChannel() throws Exception {
		Sequence q = new Sequence(Sequence.PPQ, RES);
		Track t = q.createTrack();
		meta(t, 0, 0x03, 'S', 'o', 'n', 'g');
		tempo(t, 0, 120);
		signature(t, 0, 4, 4);
		band(t);
		JsonObject r = load(q, 0, "");
		assertEquals(0, r.get("format").getAsInt());
		assertEquals("[3,5,10]", r.get("split_by_channel").toString());
		assertEquals(List.of("melody", "bass", "drums"), column(r, "role_guess"));
		assertEquals(List.of("32", "32", "32"), column(r, "note_count"));
		assertEquals(List.of("false", "false", "true"), column(r, "drum"));
		assertEquals(List.of("73", "33", "0"), column(r, "mabi_import_program"));
		assertEquals(List.of("Channel 3", "Channel 5", "Channel 10"), column(r, "name"));
		assertEquals(9, r.get("measure_count").getAsInt());
		String said = r.getAsJsonObject("warnings").get("messages").toString();
		assertTrue(said, said.contains("트랙 1 = 채널 3, 트랙 2 = 채널 5, 트랙 3 = 채널 10(드럼)") && said.contains("Song")
				&& said.contains("메시지 1개는 뺌"));

		assertEquals(32, ok("reference_voice_draft", "{'tracks':[1],'from_measure':1,'to_measure':8,'voices':1}").get("total").getAsInt());
		long[][] n = new long[32][];
		for (int i = 0; i < 32; i++) {
			n[i] = new long[] { i * 96L, 96, 72 + i % 5 };
		}
		score(n);
		ok("compare_set_mapping", "{'mapping':{'1':{'melody_from':[1]}}}");
		JsonObject c = ok("compare", "{'from_measure':1,'to_measure':8}").getAsJsonObject("summary").getAsJsonObject("melody");
		assertEquals(c.toString(), 32, c.get("matched").getAsInt());

		// the rewriting tools see the same tracks
		List<String> bass = notes(2);
		List<String> drums = notes(3);
		ok("reference_cleanup", "{'track':1,'fold_to_range':[48,60]}");
		assertEquals(bass, notes(2));
		assertEquals(drums, notes(3));
		assertEquals("0+480:60", notes(1).get(0));
		JsonObject info = ok("reference_info", "{}");
		assertEquals(List.of("Channel 3", "Channel 5", "Channel 10"), column(info, "name"));
		assertEquals("[3,5,10]", info.getAsJsonObject("derived").getAsJsonObject("raw").get("split_by_channel").toString());
		assertEquals(96, ok("reference_regrid", "{'bpm':120,'first_downbeat_sec':0}").get("notes_written").getAsInt());
		assertEquals(32, notes(3).size());
	}

	/** Format 0 with one channel stays as it is. */
	@Test
	public void formatZeroWithOneChannelIsNotSplit() throws Exception {
		for (int ch : new int[] { 1, 10 }) {
			Sequence q = new Sequence(Sequence.PPQ, RES);
			Track t = q.createTrack();
			meta(t, 0, 0x03, 'S', 'o', 'n', 'g');
			t.add(new MidiEvent(new ShortMessage(ShortMessage.PROGRAM_CHANGE, 6, 48, 0), 0));
			note(t, 0, 480, ch, 60);
			JsonObject r = load(q, 0, "");
			assertFalse(r.has("split_by_channel"));
			assertEquals(List.of("Song"), column(r, "name"));
			assertEquals(List.of(String.valueOf(ch == 10)), column(r, "drum"));
		}
	}

	/** Drums and pitched notes in one of several tracks: the tracks keep their numbers, the pitched notes give the role. */
	@Test
	public void aTrackThatAlsoHoldsDrumsIsJudgedByItsPitchedNotes() throws Exception {
		Sequence q = song();
		Track t = q.createTrack();
		for (int i = 0; i < 32; i++) {
			note(t, i * RES, RES, 3, 72 + i % 5);
			note(t, i * RES, 60, 10, 36);
		}
		Track d = q.createTrack();
		note(d, 0, 60, 10, 38);
		JsonObject r = load(q, 1, "");
		assertFalse(r.has("split_by_channel"));
		assertEquals(List.of("unknown", "melody", "drums"), column(r, "role_guess"));
		assertEquals(List.of("false", "true", "true"), column(r, "drum"));
		assertEquals(List.of("null", "32", "null"), column(r, "pitched_note_count"));
		assertEquals("[2]", r.getAsJsonObject("track_hints").get("melody_ranking").toString().replaceAll("[^\\[\\]\\d,]", ""));
		assertTrue(r.getAsJsonObject("warnings").get("messages").toString().contains("드럼(채널 10) 음 32개와 다른 채널 음 32개"));
		assertEquals(32, ok("reference_voice_draft", "{'tracks':[2],'from_measure':1,'to_measure':8,'voices':1}").get("total").getAsInt());
	}
}
