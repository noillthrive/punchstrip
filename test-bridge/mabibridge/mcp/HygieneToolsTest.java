package mabibridge.mcp;

import static mabibridge.mcp.McpTestCalls.arr;
import static mabibridge.mcp.McpTestCalls.note;
import static mabibridge.mcp.McpTestCalls.obj;
import static org.junit.Assert.assertArrayEquals;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNotEquals;
import static org.junit.Assert.assertTrue;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;

import org.junit.Test;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;

/**
 * 0.8.0 hygiene tools on synthetic scores: score_swap_parts, score_close_gaps (gaps / drum_fill) and the rules they
 * keep (onsets never move, dry run changes nothing, tempo / velocity 0 / signature left alone), score_audit findings,
 * track_delete renumbering, score_notes out_json, and the zero-loss stage of score_fit_suggest.
 */
public class HygieneToolsTest {

	// ------------------------------------------------------------------ helpers

	private static JsonArray notes(McpTestCalls m, int track, String part) {
		return m.ok("score_notes", obj("track", track, "part", part, "from_measure", 1, "to_measure", 400))
				.getAsJsonArray("notes");
	}

	/** tick / pitch / vel of every note (the identity that the hygiene tools must keep). */
	private static List<String> identity(JsonArray ns) {
		List<String> l = new ArrayList<>();
		for (JsonElement e : ns) {
			JsonObject n = e.getAsJsonObject();
			l.add(n.get("tick").getAsInt() + ":" + n.get("pitch").getAsInt() + ":" + n.get("vel").getAsInt());
		}
		return l;
	}

	private static int[] lens(JsonArray ns) {
		int[] l = new int[ns.size()];
		for (int i = 0; i < l.length; i++) {
			l[i] = ns.get(i).getAsJsonObject().get("len").getAsInt();
		}
		return l;
	}

	private static byte[] saved(McpTestCalls m, String name) throws Exception {
		Path f = m.tmp.resolve(name);
		m.ok("project_save_as", obj("path", f.toString()));
		return Files.readAllBytes(f);
	}

	private static int snapshots(McpTestCalls m) {
		return m.ok("snapshot_list", null).getAsJsonArray("snapshots").size();
	}

	// ------------------------------------------------------------------ score_swap_parts

	@Test
	public void swapIsAnExactInvolution() throws Exception {
		McpTestCalls m = new McpTestCalls("swap", false);
		m.ok("project_new", obj("title", "swap"));
		m.ok("track_add", obj("name", "lute", "program", 0));
		m.put(1, "melody", note(0, 96, 60, 10), note(96, 96, 62, 10), note(192, 192, 64, 12), note(576, 96, 67, 12));
		m.put(1, "chord1", note(0, 384, 48, 8));
		m.put(1, "chord2", note(0, 48, 36, 8), note(48, 48, 43, 9), note(96, 96, 40, 8), note(384, 192, 41, 8));
		m.ok("project_set_tempos", obj("tempos", arr(obj("tick", 0, "bpm", 120), obj("tick", 384, "bpm", 100))));
		byte[] a = saved(m, "a.mmi");
		JsonArray mel = notes(m, 1, "melody");
		JsonArray c2 = notes(m, 1, "chord2");
		JsonObject s = m.ok("score_swap_parts", obj("track", 1, "a", "melody", "b", "chord2"));
		assertEquals(arr("melody", "chord2"), s.getAsJsonArray("swapped"));
		assertEquals(c2, notes(m, 1, "melody"));
		assertEquals(mel, notes(m, 1, "chord2"));
		assertEquals(4, s.getAsJsonObject("notes_after").get("melody").getAsInt());
		assertEquals(m.chars(1, "melody"), s.getAsJsonObject("chars_after").get("melody").getAsInt());
		assertEquals(m.chars(1, "chord2"), s.getAsJsonObject("chars_after").get("chord2").getAsInt());
		m.ok("score_swap_parts", obj("track", 1, "a", "chord2", "b", "melody"));
		assertArrayEquals("swapping back restores the score byte for byte", a, saved(m, "b.mmi"));
	}

	@Test
	public void swapRefusalsAndDryRun() throws Exception {
		McpTestCalls m = new McpTestCalls("swap-no", false);
		m.ok("project_new", obj("title", "swap"));
		m.ok("track_add", obj("name", "lute", "program", 0));
		m.ok("track_add", obj("name", "xylo", "program", 77));
		m.put(1, "melody", note(0, 96, 60, 10));
		m.put(1, "chord1", note(0, 96, 55, 10), note(96, 96, 57, 10));
		m.put(2, "melody", note(0, 96, 60, 8));
		byte[] a = saved(m, "a.mmi");
		m.err("score_swap_parts", obj("track", 1, "a", "melody", "b", "song"), "BAD_ARGUMENT");
		m.err("score_swap_parts", obj("track", 1, "a", "melody", "b", "melody"), "BAD_ARGUMENT");
		m.err("score_swap_parts", obj("track", 2, "a", "melody", "b", "chord1"), "BAD_ARGUMENT"); // xylophone: melody only
		m.err("score_swap_parts", obj("track", 3, "a", "melody", "b", "chord1"), "NO_TRACK");
		JsonObject d = m.ok("score_swap_parts", obj("track", 1, "a", "melody", "b", "chord1", "dry_run", true));
		assertTrue(d.get("dry_run").getAsBoolean());
		assertEquals(2, d.getAsJsonObject("notes_after").get("melody").getAsInt());
		assertFalse(m.ok("project_info", null).get("dirty").getAsBoolean());
		assertArrayEquals(a, saved(m, "b.mmi"));
	}

	// ------------------------------------------------------------------ score_close_gaps (gaps)

	/** Bass: 12-tick and 6-tick rests close (default 12 for the bass), a 24-tick rest stays; onsets never move. */
	@Test
	public void closeGapsKeepsOnsetsAndClosesOnlyShortRests() throws Exception {
		McpTestCalls m = new McpTestCalls("gaps", false);
		m.ok("project_new", obj("title", "gaps"));
		m.ok("track_add", obj("name", "bass", "program", 29));
		List<JsonObject> l = new ArrayList<>();
		for (int bar = 0; bar < 8; bar++) {
			long b = bar * 384L;
			l.add(note(b, 84, 40, 12)); // rest 12 -> closes
			l.add(note(b + 96, 90, 43, 12)); // rest 6 -> closes
			l.add(note(b + 192, 72, 45, 11)); // rest 24 -> stays
			l.add(note(b + 288, 84, 40, 12)); // rest 12 -> closes (the last note of the part stays)
		}
		m.put(1, "melody", l.toArray(JsonObject[]::new));
		JsonArray before = notes(m, 1, "melody");
		int snaps = snapshots(m);
		JsonObject r = m.ok("score_close_gaps", obj("track", 1, "dry_run", false));
		assertFalse(r.get("dry_run").getAsBoolean());
		assertTrue(r.get("onsets_unchanged").getAsBoolean());
		JsonObject pr = r.getAsJsonObject("part_reports").getAsJsonObject("melody");
		assertEquals(12, pr.get("max_gap_ticks").getAsInt());
		assertEquals(8 * 3 - 1, pr.get("changed").getAsInt());
		assertEquals(8 * 3 - 1, r.get("notes_changed").getAsInt());
		assertTrue(r.get("chars_saved").getAsInt() > 0);
		assertEquals(snaps + 1, snapshots(m));
		assertTrue(r.get("snapshot_id").getAsInt() > 0);
		JsonArray after = notes(m, 1, "melody");
		assertEquals(identity(before), identity(after));
		int[] la = lens(after);
		for (int i = 0; i < la.length; i++) {
			int k = i % 4;
			int want = (k == 2) ? 72 : (i == la.length - 1 ? 84 : 96);
			assertEquals("note " + i, want, la[i]);
		}
		assertEquals(m.chars(1, "melody"), r.getAsJsonObject("chars_after").get("melody").getAsInt());
		// the lute closes 12-tick rests at its default 12, keeps them with max_gap_ticks 6; the flute (wind: 6 ticks,
		// 45 ms, same-pitch re-attacks kept) closes only the 6-tick rest between different pitches
		m.ok("track_add", obj("name", "lute", "program", 0));
		m.put(2, "melody", note(0, 84, 60, 10), note(96, 90, 62, 10), note(192, 96, 64, 10));
		JsonObject d12 = m.ok("score_close_gaps", obj("track", 2));
		assertEquals(12, d12.getAsJsonObject("part_reports").getAsJsonObject("melody").get("max_gap_ticks").getAsInt());
		assertEquals(2, d12.get("notes_changed").getAsInt());
		JsonObject d6 = m.ok("score_close_gaps", obj("track", 2, "max_gap_ticks", 6));
		assertEquals(1, d6.get("notes_changed").getAsInt());
		m.ok("track_add", obj("name", "flute", "program", 5));
		m.put(3, "melody", note(0, 84, 72, 10), note(96, 90, 74, 10), note(192, 90, 74, 10), note(288, 96, 76, 10));
		JsonObject fl = m.ok("score_close_gaps", obj("track", 3, "max_gap_ticks", 12));
		JsonObject fsk = fl.getAsJsonObject("part_reports").getAsJsonObject("melody").getAsJsonObject("skipped");
		assertEquals(1, fl.get("notes_changed").getAsInt()); // 74 -> 76 (the 6-tick rest)
		assertEquals(1, fsk.get("rest_too_long_ms").getAsInt()); // 12 ticks at 120 bpm = 62.5 ms > 45 ms
		assertEquals(1, fsk.get("same_pitch").getAsInt()); // 74 -> 74 keeps its re-attack
		m.err("score_close_gaps", obj("track", 2, "max_gap_ticks", 0), "BAD_ARGUMENT");
		m.err("score_close_gaps", obj("track", 2, "max_gap_ticks", 769), "BAD_ARGUMENT");
		m.err("score_close_gaps", obj("track", 2, "from_measure", 3, "to_measure", 2), "BAD_ARGUMENT");
		// bar range: only notes starting in measure 2 of the bass change
		m.ok("restore", obj("id", r.get("snapshot_id").getAsInt()));
		JsonObject one = m.ok("score_close_gaps", obj("track", 1, "from_measure", 2, "to_measure", 2, "dry_run", false));
		assertEquals(3, one.get("notes_changed").getAsInt());
		for (JsonElement e : one.getAsJsonArray("sample")) {
			assertTrue(e.toString(), e.getAsJsonObject().get("pos").getAsString().startsWith("2:"));
		}
	}

	@Test
	public void closeGapsDryRunChangesNothing() throws Exception {
		McpTestCalls m = new McpTestCalls("gaps-dry", false);
		m.ok("project_new", obj("title", "dry"));
		m.ok("track_add", obj("name", "piano", "program", 21));
		m.put(1, "melody", note(0, 84, 60, 10), note(96, 84, 62, 10), note(192, 96, 64, 10));
		byte[] a = saved(m, "a.mmi");
		int snaps = snapshots(m);
		JsonObject d = m.ok("score_close_gaps", obj("track", 1));
		assertTrue("dry_run defaults to true", d.get("dry_run").getAsBoolean());
		assertEquals(2, d.get("notes_changed").getAsInt());
		assertTrue(d.get("snapshot_id").isJsonNull());
		assertFalse(m.ok("project_info", null).get("dirty").getAsBoolean());
		assertEquals(snaps, snapshots(m));
		assertArrayEquals(a, saved(m, "b.mmi"));
		// the real call gives the numbers the dry run promised
		JsonObject r = m.ok("score_close_gaps", obj("track", 1, "dry_run", false));
		assertEquals(d.getAsJsonObject("chars_after"), r.getAsJsonObject("chars_after"));
	}

	/** Song part only when named; a microphone note is never lengthened past 2.75 s. */
	@Test
	public void closeGapsSongPartAndMicrophoneLimit() throws Exception {
		McpTestCalls m = new McpTestCalls("gaps-mic", false);
		m.ok("project_new", obj("title", "mic"));
		m.ok("track_add", obj("name", "mic", "program", 121));
		// tempo 120: 528 ticks = 2.75 s
		m.put(1, "song", note(0, 522, 45, 12), note(528, 528, 47, 12), note(1062, 90, 45, 12), note(1158, 96, 43, 12));
		JsonObject none = m.ok("score_close_gaps", obj("track", 1));
		assertEquals(0, none.getAsJsonArray("parts").size());
		assertEquals(0, none.get("notes_changed").getAsInt());
		JsonObject s = m.ok("score_close_gaps", obj("track", 1, "parts", arr("song"), "dry_run", false));
		JsonObject pr = s.getAsJsonObject("part_reports").getAsJsonObject("song");
		assertEquals(6, pr.get("max_gap_ticks").getAsInt());
		assertEquals(1, pr.getAsJsonObject("skipped").get("over_cap_sec").getAsInt());
		int[] l = lens(notes(m, 1, "song"));
		assertEquals(528, l[0]); // 522 + 6 = exactly 2.75 s
		assertEquals(528, l[1]); // would become 534 ticks = 2.78 s: stays
		assertEquals(96, l[2]);
	}

	/** A tempo change in the rest, a velocity-0 neighbour and the score_finalize signature are left alone. */
	@Test
	public void closeGapsLeavesTempoVelocityZeroAndSignature() throws Exception {
		McpTestCalls m = new McpTestCalls("gaps-keep", false);
		m.ok("project_new", obj("title", "keep"));
		m.ok("track_add", obj("name", "lute", "program", 0));
		m.put(1, "melody", note(0, 90, 60, 10), note(96, 90, 62, 10), note(192, 90, 64, 10), note(288, 90, 65, 0),
				note(384, 90, 67, 10), note(480, 96, 69, 10));
		m.ok("project_set_tempos", obj("tempos", arr(obj("tick", 0, "bpm", 120), obj("tick", 90, "bpm", 100))));
		JsonObject r = m.ok("score_close_gaps", obj("track", 1, "dry_run", false));
		JsonObject sk = r.getAsJsonObject("part_reports").getAsJsonObject("melody").getAsJsonObject("skipped");
		assertEquals(1, sk.get("tempo_change").getAsInt());
		assertEquals(2, sk.get("velocity_0").getAsInt());
		assertArrayEquals(new int[] { 90, 96, 90, 90, 96, 96 }, lens(notes(m, 1, "melody")));
		// signature: finalize, close everything closable, finalize again -> its own signature is recognised
		McpTestCalls f = new McpTestCalls("gaps-sig", false);
		f.ok("project_new", obj("title", "sig"));
		f.ok("track_add", obj("name", "lute", "program", 0));
		f.put(1, "melody", note(0, 90, 60, 10), note(96, 90, 62, 10), note(192, 192, 64, 10));
		JsonObject fin = f.ok("score_finalize", obj("end_padding", false));
		assertEquals("added", fin.getAsJsonObject("signature").get("status").getAsString());
		JsonArray sigBefore = notes(f, 1, "melody");
		f.ok("score_close_gaps", obj("track", 1, "max_gap_ticks", 768, "dry_run", false));
		JsonArray sigAfter = notes(f, 1, "melody");
		for (int i = 0; i < 4; i++) {
			assertEquals("signature note " + i, sigBefore.get(i), sigAfter.get(i));
		}
		JsonObject again = f.ok("score_finalize", obj("end_padding", false, "dry_run", true));
		assertEquals("already_present", again.getAsJsonObject("signature").get("status").getAsString());
	}

	/** The musical-rest, triplet-grid and unison-clash guards of mode gaps. */
	@Test
	public void closeGapsGuards() throws Exception {
		McpTestCalls m = new McpTestCalls("gaps-guards", false);
		m.ok("project_new", obj("title", "guards"));
		m.ok("track_add", obj("name", "lute", "program", 0)); // gap 12, 80 ms
		m.put(1, "melody",
				note(0, 16, 55, 10), note(16, 32, 57, 10), // triplet note, then a 6-tick rest: triplet_grid
				note(54, 24, 60, 10), note(90, 84, 62, 10), // 24-tick note before a 12-tick rest: musical_rest
				note(186, 192, 64, 10), note(390, 276, 65, 10), // 192 + 12: musical_rest; 276 + 12 = 288 clean: closes
				note(678, 84, 67, 10), note(768, 96, 69, 10)); // 84 + 6 would sound through chord1's G4: unison_clash
		m.put(1, "chord1", note(762, 6, 67, 8));
		JsonObject r = m.ok("score_close_gaps", obj("track", 1, "parts", arr("melody"), "dry_run", false));
		JsonObject sk = r.getAsJsonObject("part_reports").getAsJsonObject("melody").getAsJsonObject("skipped");
		assertEquals(sk.toString(), 1, sk.get("triplet_grid").getAsInt());
		assertEquals(sk.toString(), 2, sk.get("musical_rest").getAsInt());
		assertEquals(sk.toString(), 1, sk.get("unison_clash").getAsInt());
		int[] l = lens(notes(m, 1, "melody"));
		assertArrayEquals(new int[] { 16, 32, 24, 96, 192, 288, 84, 96 }, l);
		assertEquals(0, m.ok("score_stats", obj("track", 1)).getAsJsonArray("warnings").size());
	}

	/** A part that would get longer stays unless skip_parts_that_grow is false. */
	@Test
	public void partsThatWouldGrowStay() throws Exception {
		McpTestCalls m = new McpTestCalls("gaps-grow", false);
		m.ok("project_new", obj("title", "grow"));
		m.ok("track_add", obj("name", "lute", "program", 0));
		List<JsonObject> l = new ArrayList<>();
		long t = 0;
		int[] p = { 60, 64, 67, 72, 67, 64 };
		for (int i = 0; i < 12; i++) {
			l.add(note(t, 96, p[i % p.length], 10));
			t += 102; // quarter + 64th rest: "c4r64" is shorter than "c4&c64"
		}
		m.put(1, "melody", l.toArray(JsonObject[]::new));
		int before = m.chars(1, "melody");
		JsonObject forced = m.ok("score_close_gaps", obj("track", 1, "skip_parts_that_grow", false));
		assertTrue("this case must grow: " + forced, forced.getAsJsonObject("chars_after").get("melody").getAsInt() > before);
		JsonObject d = m.ok("score_close_gaps", obj("track", 1));
		JsonObject pr = d.getAsJsonObject("part_reports").getAsJsonObject("melody");
		assertFalse(pr.get("applied").getAsBoolean());
		assertEquals(0, d.get("notes_changed").getAsInt());
		assertEquals(11, pr.getAsJsonObject("skipped").get("part_would_grow").getAsInt());
		assertTrue(d.getAsJsonArray("warnings").toString().contains("part_would_grow"));
		assertEquals(before, d.getAsJsonObject("chars_after").get("melody").getAsInt());
	}

	// ------------------------------------------------------------------ score_close_gaps (drum_fill)

	@Test
	public void drumFillRulesAndOnsets() throws Exception {
		McpTestCalls m = new McpTestCalls("drumfill", false);
		m.ok("project_new", obj("title", "drums"));
		m.ok("track_add", obj("name", "drums", "program", 27));
		m.ok("track_add", obj("name", "lute", "program", 0));
		m.ok("track_add", obj("name", "big drum", "program", 66));
		List<JsonObject> kick = new ArrayList<>();
		List<JsonObject> hat = new ArrayList<>();
		for (int bar = 0; bar < 8; bar++) {
			long b = bar * 384L;
			kick.add(note(b, 24, 41, 15));
			kick.add(note(b + 144, 24, 41, 15));
			kick.add(note(b + 192, 48, 41, 15));
			for (int i = 0; i < 8; i++) {
				hat.add(note(b + i * 48, i % 2 == 0 ? 12 : 24, 59, 15));
			}
		}
		m.put(1, "chord2", kick.toArray(JsonObject[]::new));
		m.put(1, "chord1", hat.toArray(JsonObject[]::new));
		m.put(3, "melody", note(0, 24, 60, 8), note(96, 24, 60, 8));
		m.err("score_close_gaps", obj("track", 1), "BAD_ARGUMENT"); // drums take drum_fill
		m.err("score_close_gaps", obj("track", 1, "mode", "drum_fill", "max_gap_ticks", 12), "BAD_ARGUMENT");
		m.err("score_close_gaps", obj("track", 2, "mode", "drum_fill"), "BAD_ARGUMENT"); // not percussion
		m.err("score_close_gaps", obj("track", 3, "mode", "drum_fill"), "BAD_ARGUMENT"); // big drum: length is audible
		m.err("score_close_gaps", obj("track", 1, "mode", "drum_fill", "parts", arr("song")), "BAD_ARGUMENT");
		m.err("score_close_gaps", obj("track", 1, "mode", "nope"), "BAD_ARGUMENT");
		m.ok("score_close_gaps", obj("track", 3)); // gaps mode is fine for the big drum
		JsonArray k0 = notes(m, 1, "chord2");
		JsonArray h0 = notes(m, 1, "chord1");
		JsonObject r = m.ok("score_close_gaps", obj("track", 1, "mode", "drum_fill", "dry_run", false,
				"skip_parts_that_grow", false));
		assertTrue(r.get("notes_changed").getAsInt() > 0);
		assertTrue(r.getAsJsonArray("warnings").toString().contains("drum_fill"));
		for (JsonArray[] pair : new JsonArray[][] { { k0, notes(m, 1, "chord2") }, { h0, notes(m, 1, "chord1") } }) {
			assertEquals(identity(pair[0]), identity(pair[1]));
			int[] l = lens(pair[1]);
			for (int i = 0; i + 1 < l.length; i++) {
				int span = pair[1].get(i + 1).getAsJsonObject().get("tick").getAsInt()
						- pair[1].get(i).getAsJsonObject().get("tick").getAsInt();
				assertTrue("within the span: " + l[i] + " <= " + span, l[i] >= 6 && l[i] <= span);
			}
			assertEquals("the last hit keeps its length", lens(pair[0])[l.length - 1], l[l.length - 1]);
		}
		// with the default guard no part gets longer
		m.ok("restore", obj("id", r.get("snapshot_id").getAsInt()));
		JsonObject g = m.ok("score_close_gaps", obj("track", 1, "mode", "drum_fill"));
		for (String part : new String[] { "melody", "chord1", "chord2" }) {
			JsonObject pr = g.getAsJsonObject("part_reports").getAsJsonObject(part);
			assertTrue(pr.toString(), pr.get("chars_after").getAsInt() <= pr.get("chars_before").getAsInt());
		}
	}

	// ------------------------------------------------------------------ score_audit

	private static JsonObject finding(JsonObject audit, String code, String severity, int track, String part) {
		for (JsonElement e : audit.getAsJsonArray("findings")) {
			JsonObject f = e.getAsJsonObject();
			if (f.get("code").getAsString().equals(code) && f.get("severity").getAsString().equals(severity)
					&& f.get("track").getAsInt() == track
					&& (part == null ? f.get("part").isJsonNull() : !f.get("part").isJsonNull() && f.get("part").getAsString().equals(part))) {
				return f;
			}
		}
		throw new AssertionError("no " + code + "/" + severity + " T" + track + " " + part + " in " + audit.get("findings"));
	}

	@Test
	public void auditFindsDocumentedProblems() throws Exception {
		McpTestCalls m = new McpTestCalls("audit", false);
		m.ok("project_new", obj("title", "audit"));
		m.ok("track_add", obj("name", "lute", "program", 0)); // 1
		m.ok("track_add", obj("name", "drums", "program", 27)); // 2
		m.ok("track_add", obj("name", "piano", "program", 21)); // 3
		m.ok("track_add", obj("name", "mic", "program", 121)); // 4
		m.ok("track_add", obj("name", "bass", "program", 29)); // 5
		m.ok("track_add", obj("name", "flute", "program", 5)); // 6
		m.ok("track_add", obj("name", "xylo", "program", 77)); // 7
		// (a) stray 12-tick note between long rests; (d) velocity churn
		List<JsonObject> mel = new ArrayList<>();
		for (int i = 0; i < 24; i++) {
			mel.add(note(i * 48L, 48, 60 + (i % 5), i % 2 == 0 ? 8 : 11));
		}
		m.put(1, "melody", mel.toArray(JsonObject[]::new));
		m.put(1, "chord1", note(0, 96, 48, 8), note(1536, 12, 50, 8), note(3072, 96, 48, 8));
		// (b) hats at v9 (inaudible) and v12 (quiet), kick without a layer
		m.put(2, "chord1", note(0, 48, 59, 9), note(48, 48, 59, 9), note(96, 48, 55, 12));
		m.put(2, "melody", note(0, 96, 41, 15), note(192, 96, 41, 15));
		m.put(3, "melody", note(0, 96, 60, 6), note(96, 96, 62, 10));
		// (c) microphone: v4, v7, 3.2 s, 2.8 s, a written pitch outside its window
		m.put(4, "song", note(0, 96, 45, 4), note(96, 96, 45, 7), note(192, 612, 45, 12), note(864, 540, 45, 12),
				note(1440, 96, 60, 12));
		// (g) bass in its silent window and (f) micro gaps
		m.put(5, "melody", note(0, 84, 40, 12), note(96, 84, 58, 12), note(192, 84, 40, 12), note(288, 96, 43, 12));
		m.put(6, "melody", note(0, 96, 100, 10), note(96, 96, 72, 10));
		m.put(7, "melody", note(0, 96, 60, 13));
		JsonObject a = m.ok("score_audit", null);
		assertEquals(7, a.get("tracks_checked").getAsInt());
		JsonObject s = finding(a, "stray_note", "warning", 1, "chord1");
		assertEquals(1, s.get("count").getAsInt());
		assertEquals(arr(1536), s.getAsJsonObject("details").getAsJsonArray("ticks"));
		assertEquals("score_delete_notes", s.get("fix_tool").getAsString());
		JsonObject ch = finding(a, "velocity_churn", "info", 1, "melody");
		assertTrue(ch.getAsJsonObject("details").get("v_commands").getAsInt() >= 10);
		assertEquals(2, finding(a, "velocity_floor", "error", 2, "chord1").get("count").getAsInt());
		assertEquals(1, finding(a, "velocity_floor", "info", 2, "chord1").get("count").getAsInt());
		assertEquals(2, finding(a, "kick_unlayered", "info", 2, "melody").get("count").getAsInt());
		assertEquals(1, finding(a, "velocity_floor", "warning", 3, "melody").get("count").getAsInt());
		assertEquals(1, finding(a, "velocity_floor", "error", 4, "song").get("count").getAsInt());
		assertEquals(1, finding(a, "velocity_floor", "warning", 4, "song").get("count").getAsInt());
		assertEquals(1, finding(a, "mic_note_too_long", "error", 4, "song").get("count").getAsInt());
		assertEquals(1, finding(a, "mic_note_too_long", "warning", 4, "song").get("count").getAsInt());
		assertEquals(1, finding(a, "mic_out_of_range", "error", 4, "song").get("count").getAsInt());
		assertEquals(1, finding(a, "silent_note", "error", 5, "melody").get("count").getAsInt());
		JsonObject mg = finding(a, "micro_gaps", "info", 5, "melody");
		assertEquals("score_close_gaps", mg.get("fix_tool").getAsString());
		assertTrue(mg.getAsJsonObject("details").get("chars_saved").getAsInt() > 0);
		assertEquals(1, finding(a, "out_of_range", "warning", 6, "melody").get("count").getAsInt());
		assertEquals(1, finding(a, "velocity_clipped", "info", 7, "melody").get("count").getAsInt());
		// errors first, counts add up
		JsonArray fs = a.getAsJsonArray("findings");
		assertEquals("error", fs.get(0).getAsJsonObject().get("severity").getAsString());
		JsonObject c = a.getAsJsonObject("counts");
		assertEquals(fs.size(), c.get("error").getAsInt() + c.get("warning").getAsInt() + c.get("info").getAsInt());
		// one track, read only
		JsonObject one = m.ok("score_audit", obj("track", 5, "stray_isolation_ticks", 48));
		assertEquals(1, one.get("tracks_checked").getAsInt());
		m.err("score_audit", obj("track", 9), "NO_TRACK");
		m.err("score_audit", obj("stray_max_len_ticks", 1), "BAD_ARGUMENT");
		m.err("score_audit", obj("rank", "Z"), "BAD_ARGUMENT");
	}

	// ------------------------------------------------------------------ score_audit: the fix named for unison_clash

	private static final String SHORTEN = "score_put_notes mode merge";
	private static final String DELETE = "score_delete_notes";

	/** The unison_clash finding of track 1. */
	private static JsonObject clash(McpTestCalls m) {
		return finding(m.ok("score_audit", obj("track", 1, "dls", false)), "unison_clash", "warning", 1, null);
	}

	/** A new score with one empty track. */
	private static McpTestCalls oneTrack(String name, int program) throws Exception {
		McpTestCalls m = new McpTestCalls(name, false);
		m.ok("project_new", obj("title", name));
		m.ok("track_add", obj("name", "t", "program", program));
		return m;
	}

	/** The unison_clash text of score_stats: what was found, without advice. */
	private static String statsMessage(McpTestCalls m) {
		return m.ok("score_stats", obj("track", 1)).getAsJsonArray("warnings").get(0).getAsJsonObject().get("message").getAsString();
	}

	/**
	 * The same drum key struck again in another part while the first still rings: both hits are music. The audit names no
	 * deleting tool, and the call it does name ends the clash with every note kept (tick, pitch, velocity).
	 */
	@Test
	public void auditKeepsBothAttacksOfARetrigger() throws Exception {
		McpTestCalls m = oneTrack("retrigger", 27);
		// the earlier hit is in melody twice (once right after another note), once in chord1
		m.put(1, "melody", note(0, 96, 41, 15), note(96, 96, 41, 13), note(432, 48, 41, 14));
		m.put(1, "chord1", note(48, 48, 41, 12), note(144, 48, 41, 11), note(384, 96, 41, 10));
		JsonObject f = clash(m);
		assertEquals(3, f.get("count").getAsInt());
		assertEquals(3, f.getAsJsonObject("details").get("retrigger").getAsInt());
		assertEquals(SHORTEN, f.get("fix_tool").getAsString());
		String msg = f.get("message").getAsString();
		assertTrue(msg, msg.startsWith(statsMessage(m)));
		assertFalse(msg, msg.contains(DELETE));
		assertTrue(msg, msg.contains("뒤 음이 앞 음을 끊는다") && msg.contains("둘 다 남기고") && msg.contains(SHORTEN));
		assertTrue(msg, msg.contains("그대로 두어도")); // percussion: only the ring is cut

		// follow it: parts[0] holds the earlier note, tick is the later attack
		List<String> mel = identity(notes(m, 1, "melody"));
		List<String> ch1 = identity(notes(m, 1, "chord1"));
		for (JsonElement e : f.getAsJsonObject("details").getAsJsonArray("examples")) {
			JsonObject x = e.getAsJsonObject();
			String part = x.getAsJsonArray("parts").get(0).getAsString();
			int later = x.get("tick").getAsInt();
			for (JsonElement ne : notes(m, 1, part)) {
				JsonObject n = ne.getAsJsonObject();
				int tick = n.get("tick").getAsInt();
				if (tick < later && later < tick + n.get("len").getAsInt()) {
					m.ok("score_put_notes", obj("track", 1, "part", part, "mode", "merge", "notes",
							arr(note(tick, later - tick, n.get("pitch").getAsInt(), n.get("vel").getAsInt()))));
				}
			}
		}
		assertEquals(mel, identity(notes(m, 1, "melody")));
		assertEquals(ch1, identity(notes(m, 1, "chord1")));
		assertArrayEquals(new int[] { 48, 48, 48 }, lens(notes(m, 1, "melody")));
		assertArrayEquals(new int[] { 48, 48, 48 }, lens(notes(m, 1, "chord1")));
		for (JsonElement e : m.ok("score_audit", obj("track", 1, "dls", false)).getAsJsonArray("findings")) {
			assertNotEquals("unison_clash", e.getAsJsonObject().get("code").getAsString());
		}
	}

	/** The same note written twice at one tick: one of the two is spare, the advice is to delete it, as before. */
	@Test
	public void auditStillDeletesADuplicateOfTheSameTick() throws Exception {
		McpTestCalls m = oneTrack("samestart", 0);
		m.put(1, "melody", note(0, 96, 60, 10), note(96, 96, 64, 10));
		m.put(1, "chord1", note(0, 48, 60, 8), note(96, 96, 67, 8));
		JsonObject f = clash(m);
		assertEquals(1, f.getAsJsonObject("details").get("same_start").getAsInt());
		assertEquals(0, f.getAsJsonObject("details").get("retrigger").getAsInt());
		assertEquals(DELETE, f.get("fix_tool").getAsString());
		assertEquals(statsMessage(m), f.get("message").getAsString());
	}

	/** Both kinds on one track: one finding, one sentence per kind, each with its own tool. */
	@Test
	public void auditKeepsTheAdviceForBothKindsApart() throws Exception {
		McpTestCalls m = oneTrack("bothkinds", 0);
		m.put(1, "melody", note(0, 96, 60, 10), note(192, 192, 64, 10), note(576, 192, 67, 10));
		m.put(1, "chord1", note(0, 96, 60, 8), note(288, 96, 64, 8), note(672, 96, 67, 8));
		JsonObject f = clash(m);
		assertEquals(3, f.get("count").getAsInt());
		assertEquals(SHORTEN, f.get("fix_tool").getAsString());
		String msg = f.get("message").getAsString();
		int same = msg.indexOf("같은 틱 1곳(type same_start)");
		int re = msg.indexOf("다시 치기 2곳(type retrigger)");
		assertTrue(msg, same > 0 && re > same);
		assertTrue(msg, msg.substring(same, re).contains(DELETE) && !msg.substring(same, re).contains(SHORTEN));
		assertTrue(msg, msg.substring(re).contains(SHORTEN) && !msg.substring(re).contains(DELETE));
		assertFalse(msg, msg.contains("타악기")); // the percussion remark is for percussion tracks only
	}

	private static JsonArray examples(McpTestCalls m, JsonObject args) {
		return finding(m.ok("score_audit", args), "unison_clash", "warning", 1, null).getAsJsonObject("details").getAsJsonArray("examples");
	}

	/** Example ticks of one kind, in the order of the reply. */
	private static List<Integer> ticks(JsonArray examples, String type) {
		List<Integer> l = new ArrayList<>();
		for (JsonElement e : examples) {
			if (e.getAsJsonObject().get("type").getAsString().equals(type)) {
				l.add(e.getAsJsonObject().get("tick").getAsInt());
			}
		}
		return l;
	}

	/**
	 * Many clashes of one kind before a few of the other: the few stay visible in the short reply and in the full one, and
	 * the examples option decides how many are listed. Without a position the advice of the message cannot be followed.
	 */
	@Test
	public void auditListsPositionsOfBothKinds() throws Exception {
		for (String early : new String[] { "same_start", "retrigger" }) {
			String late = early.equals("same_start") ? "retrigger" : "same_start";
			McpTestCalls m = oneTrack("crowded-" + early, 0);
			List<Integer> first = new ArrayList<>();
			List<Integer> last = new ArrayList<>();
			for (int i = 0; i < 12; i++) {
				int at = i * 384 + ((i < 10 ? early : late).equals("retrigger") ? 48 : 0);
				m.put(1, "melody", note(i * 384L, 96, 60, 10));
				m.put(1, "chord1", note(at, 96, 60, 9));
				(i < 10 ? first : last).add(at);
			}
			JsonArray brief = examples(m, obj("track", 1, "dls", false, "detail", false));
			assertEquals(brief.toString(), 3, brief.size());
			assertFalse(brief.toString(), ticks(brief, early).isEmpty() || ticks(brief, late).isEmpty());
			JsonArray full = examples(m, obj("track", 1, "dls", false, "detail", true));
			assertEquals(full.toString(), 10, full.size());
			assertEquals(first.subList(0, 8), ticks(full, early));
			assertEquals(last, ticks(full, late));
			JsonArray all = examples(m, obj("track", 1, "dls", false, "detail", true, "examples", 50));
			assertEquals(all.toString(), 12, all.size());
			assertEquals(first, ticks(all, early));
			assertEquals(last, ticks(all, late));
			JsonArray two = examples(m, obj("track", 1, "dls", false, "detail", true, "examples", 2));
			assertEquals(first.subList(0, 1), ticks(two, early));
			assertEquals(last.subList(0, 1), ticks(two, late));
			// room for one: the kind that fix_tool is about
			JsonArray one = examples(m, obj("track", 1, "dls", false, "detail", true, "examples", 1));
			assertEquals(one.toString(), 1, one.size());
			assertEquals(one.toString(), 1, ticks(one, "retrigger").size());
		}
	}

	/** One kind only: the first ones by tick, as many as the examples option asks for. */
	@Test
	public void auditClashExamplesFollowTheOption() throws Exception {
		McpTestCalls m = oneTrack("manyretriggers", 0);
		List<Integer> at = new ArrayList<>();
		for (int i = 0; i < 12; i++) {
			m.put(1, "melody", note(i * 384L, 96, 60, 10));
			m.put(1, "chord1", note(i * 384L + 48, 96, 60, 9));
			at.add(i * 384 + 48);
		}
		assertEquals(at.subList(0, 10), ticks(examples(m, obj("track", 1, "dls", false, "detail", true)), "retrigger"));
		assertEquals(at, ticks(examples(m, obj("track", 1, "dls", false, "detail", true, "examples", 50)), "retrigger"));
		assertEquals(at.subList(0, 4), ticks(examples(m, obj("track", 1, "dls", false, "detail", true, "examples", 4)), "retrigger"));
	}

	/** A microphone note that is too long: the call named shortens it in place, and no note is lost by following it. */
	@Test
	public void auditShortensALongMicrophoneNoteInPlace() throws Exception {
		McpTestCalls m = oneTrack("longmic", 121);
		m.put(1, "song", note(0, 96, 45, 12), note(192, 612, 45, 12), note(864, 540, 43, 11), note(1440, 96, 45, 12)); // 3.19 s, 2.81 s
		List<String> before = identity(notes(m, 1, "song"));
		JsonObject a = m.ok("score_audit", obj("track", 1, "dls", false));
		for (String severity : new String[] { "error", "warning" }) {
			JsonObject f = finding(a, "mic_note_too_long", severity, 1, "song");
			assertEquals(SHORTEN, f.get("fix_tool").getAsString());
			String msg = f.get("message").getAsString();
			assertTrue(msg, msg.contains(SHORTEN) && msg.contains("2.75초 이하"));
			JsonObject n = f.getAsJsonObject("details").getAsJsonArray("examples").get(0).getAsJsonObject();
			m.ok("score_put_notes", obj("track", 1, "part", "song", "mode", "merge", "notes",
					arr(note(n.get("tick").getAsInt(), 528, n.get("pitch").getAsInt(), n.get("vel").getAsInt())))); // 2.75 s at 120
		}
		assertEquals(before, identity(notes(m, 1, "song")));
		assertArrayEquals(new int[] { 96, 528, 528, 96 }, lens(notes(m, 1, "song")));
		for (JsonElement e : m.ok("score_audit", obj("track", 1, "dls", false)).getAsJsonArray("findings")) {
			assertNotEquals("mic_note_too_long", e.getAsJsonObject().get("code").getAsString());
		}
	}

	/** A lone short note may be meant: the message asks to listen before it names the deleting tool. */
	@Test
	public void auditAsksToListenBeforeDeletingAStrayNote() throws Exception {
		McpTestCalls m = oneTrack("stray", 0);
		m.put(1, "melody", note(0, 96, 48, 8), note(1536, 12, 50, 8), note(3072, 96, 48, 8));
		JsonObject f = finding(m.ok("score_audit", obj("track", 1, "dls", false)), "stray_note", "warning", 1, "melody");
		assertEquals(DELETE, f.get("fix_tool").getAsString());
		String msg = f.get("message").getAsString();
		int listen = msg.indexOf("먼저 들어 본");
		assertTrue(msg, listen > 0 && msg.indexOf(DELETE) > listen);
	}

	/** Every mix of the two kinds, pitched and percussion: a deleting fix tool only when nothing was struck again. */
	@Test
	public void auditNamesADeletingToolOnlyWithoutARetrigger() throws Exception {
		for (int program : new int[] { 0, 27 }) {
			for (int same = 0; same <= 2; same++) {
				for (int re = 0; re <= 2; re++) {
					if (same + re == 0) {
						continue;
					}
					String id = "clash-" + program + "-" + same + "-" + re;
					McpTestCalls m = oneTrack(id, program);
					for (int i = 0; i < same + re; i++) {
						m.put(1, "melody", note(i * 384L, 96, 60, 10));
						m.put(1, "chord1", note(i * 384L + (i < same ? 0 : 48), 96, 60, 9));
					}
					JsonObject f = clash(m);
					assertEquals(id, same, f.getAsJsonObject("details").get("same_start").getAsInt());
					assertEquals(id, re, f.getAsJsonObject("details").get("retrigger").getAsInt());
					assertEquals(id, re > 0 ? SHORTEN : DELETE, f.get("fix_tool").getAsString());
					String msg = f.get("message").getAsString();
					assertEquals(id + ": " + msg, same > 0 && re > 0, msg.contains(DELETE));
					assertEquals(id + ": " + msg, re > 0, msg.contains(SHORTEN));
				}
			}
		}
	}

	/** A part over its limit that fits after a swap; score_fit_suggest proposes the swap first and it works. */
	@Test
	public void slotInversionAuditAndZeroLossFit() throws Exception {
		McpTestCalls m = new McpTestCalls("slots", false);
		m.ok("project_new", obj("title", "slots"));
		m.ok("track_add", obj("name", "lute", "program", 0));
		JsonObject lim = m.ok("score_stats", obj("track", 1, "rank", "Practice")).getAsJsonObject("rank_limits")
				.getAsJsonObject("parts");
		int melLimit = lim.getAsJsonObject("melody").get("limit").getAsInt();
		int c1Limit = lim.getAsJsonObject("chord1").get("limit").getAsInt();
		assertTrue(melLimit > c1Limit + 10);
		m.fill(1, "chord1", 0, c1Limit + 8, new int[] { 60, 64, 67, 72 });
		m.put(1, "melody", note(0, 96, 48, 8));
		byte[] state = saved(m, "a.mmi");
		JsonObject a = m.ok("score_audit", obj("rank", "Practice"));
		JsonObject inv = finding(a, "slot_inversion", "warning", 1, null);
		assertEquals("score_swap_parts", inv.get("fix_tool").getAsString());
		assertEquals(0, inv.getAsJsonObject("details").get("over_total_after").getAsInt());
		finding(a, "rank_over", "warning", 1, null);
		JsonObject f = m.ok("score_fit_suggest", obj("track", 1, "rank", "Practice"));
		assertArrayEquals("fit_suggest reads only", state, saved(m, "b.mmi"));
		JsonObject zl = f.getAsJsonObject("zero_loss");
		assertTrue(zl.get("fits").getAsBoolean());
		JsonArray rec = f.getAsJsonArray("recommended");
		assertEquals("score_swap_parts", rec.get(0).getAsJsonObject().get("tool").getAsString());
		assertTrue(f.get("recommended_fits").getAsBoolean());
		assertTrue(f.get("plan_after_zero_loss").isJsonNull());
		for (JsonElement e : rec) {
			JsonObject c = e.getAsJsonObject();
			m.ok(c.get("tool").getAsString(), c.getAsJsonObject("args"));
		}
		JsonObject ev = m.ok("score_stats", obj("track", 1, "rank", "Practice")).getAsJsonObject("rank_limits");
		assertTrue(ev.get("fits").getAsBoolean());
		assertEquals(f.getAsJsonObject("recommended_chars").get("melody").getAsInt(),
				ev.getAsJsonObject("parts").getAsJsonObject("melody").get("chars").getAsInt());
	}

	/** A bass over its limit because of micro rests: the zero-loss stage closes them before any lossy rung. */
	@Test
	public void fitSuggestClosesGapsBeforeLossySteps() throws Exception {
		McpTestCalls m = new McpTestCalls("fit-gaps", false);
		m.ok("project_new", obj("title", "fit"));
		m.ok("track_add", obj("name", "bass", "program", 29));
		List<JsonObject> l = new ArrayList<>();
		int[] p = { 28, 31, 33, 35, 36, 38, 40, 43 };
		for (int i = 0; i < 64; i++) {
			l.add(note(i * 96L, 84, p[(i * 3) % p.length], 12)); // eighth-ish notes with a 12-tick rest
		}
		m.put(1, "melody", l.toArray(JsonObject[]::new));
		JsonObject lim = m.ok("score_stats", obj("track", 1, "rank", "Practice")).getAsJsonObject("rank_limits");
		assertFalse("the bass must be over the Practice limit: " + lim, lim.get("fits").getAsBoolean());
		// Restrict to the bass line so the planner cannot redistribute it before gap closing.
		JsonObject f = m.ok("score_fit_suggest", obj("track", 1, "rank", "Practice", "parts", arr("melody")));
		JsonObject zl = f.getAsJsonObject("zero_loss");
		JsonArray steps = zl.getAsJsonArray("steps");
		assertTrue(zl.toString(), steps.size() >= 1);
		JsonObject first = f.getAsJsonArray("recommended").get(0).getAsJsonObject();
		assertEquals("score_close_gaps", first.get("tool").getAsString());
		assertFalse(first.getAsJsonObject("args").get("dry_run").getAsBoolean());
		assertTrue(zl.get("over_total").getAsInt() < lim.getAsJsonObject("parts").getAsJsonObject("melody").get("over_by").getAsInt());
		// the old plan is still there, computed on the unchanged track
		assertTrue(f.getAsJsonObject("plan").has("calls"));
		int notesBefore = m.ok("score_notes", obj("track", 1, "part", "melody", "from_measure", 1, "to_measure", 100))
				.get("count").getAsInt();
		for (JsonElement e : f.getAsJsonArray("recommended")) {
			JsonObject c = e.getAsJsonObject();
			m.ok(c.get("tool").getAsString(), c.getAsJsonObject("args"));
		}
		JsonObject ev = m.ok("score_stats", obj("track", 1, "rank", "Practice")).getAsJsonObject("rank_limits");
		assertEquals(f.get("recommended_fits").getAsBoolean(), ev.get("fits").getAsBoolean());
		assertEquals(f.getAsJsonObject("recommended_chars").get("melody").getAsInt(),
				ev.getAsJsonObject("parts").getAsJsonObject("melody").get("chars").getAsInt());
		if (f.get("plan_after_zero_loss").isJsonNull()) {
			assertEquals("zero-loss only: no note deleted", notesBefore, m.ok("score_notes", obj("track", 1, "part", "melody",
					"from_measure", 1, "to_measure", 100)).get("count").getAsInt());
		}
	}

	/** Triplet notes: a ladder rung that leaves lengths MML cannot write is reported, score_fit_suggest does not fail. */
	@Test
	public void fitSuggestSurvivesUnwritableRungs() throws Exception {
		McpTestCalls m = new McpTestCalls("fit-trip", false);
		m.ok("project_new", obj("title", "triplets"));
		m.ok("track_add", obj("name", "lute", "program", 0));
		List<JsonObject> l = new ArrayList<>();
		int[] p = { 60, 64, 67, 72, 71, 69 };
		for (int i = 0; i < 120; i++) {
			l.add(note(i * 32L, 32, p[i % p.length], 8 + (i % 3))); // eighth-note triplets
		}
		m.put(1, "melody", l.toArray(JsonObject[]::new));
		JsonObject f = m.ok("score_fit_suggest", obj("track", 1, "rank", "Practice"));
		String all = f.toString();
		assertTrue(all, all.contains("MML로 쓸 수 없는 길이"));
		byte[] a = saved(m, "a.mmi");
		for (JsonElement e : f.getAsJsonArray("recommended")) {
			JsonObject c = e.getAsJsonObject();
			m.ok(c.get("tool").getAsString(), c.getAsJsonObject("args"));
		}
		assertTrue(a.length > 0);
	}

	// ------------------------------------------------------------------ track_delete

	@Test
	public void trackDeleteRenumbersRulesAndMapping() throws Exception {
		Path base = Path.of(System.getProperty("java.io.tmpdir"));
		Files.createDirectories(base);
		Path tmp = Files.createTempDirectory(base, "tdel-");
		mabibridge.engine.BridgeEngine engine = new mabibridge.engine.BridgeEngine(mabibridge.engine.BridgeEngine.Config
				.defaults().withSnapshots(tmp.resolve("snapshots")).withDls(List.of(tmp.resolve("none.dls"))));
		McpTestCalls m = new McpTestCalls(new ServerState(engine, new mabibridge.compare.CompareHookImpl(engine)), tmp);
		m.ok("project_new", obj("title", "del"));
		m.ok("track_add", obj("name", "one", "program", 0));
		m.ok("track_add", obj("name", "two", "program", 0));
		m.ok("track_add", obj("name", "three", "program", 21));
		m.put(2, "melody", note(0, 96, 60, 8));
		m.ok("track_set", obj("track", 3, "song_rule", "song_included"));
		javax.sound.midi.Sequence seq = new javax.sound.midi.Sequence(javax.sound.midi.Sequence.PPQ, 480);
		javax.sound.midi.Track t = seq.createTrack();
		t.add(new javax.sound.midi.MidiEvent(new javax.sound.midi.ShortMessage(javax.sound.midi.ShortMessage.NOTE_ON, 0, 60, 90), 0));
		t.add(new javax.sound.midi.MidiEvent(new javax.sound.midi.ShortMessage(javax.sound.midi.ShortMessage.NOTE_OFF, 0, 60, 0), 480));
		Path mid = m.tmp.resolve("ref.mid");
		javax.sound.midi.MidiSystem.write(seq, 1, mid.toFile());
		m.ok("reference_load", obj("path", mid.toString()));
		m.ok("compare_set_mapping", obj("mapping", obj("1", obj("melody_from", arr(1)), "3", obj("melody_from", arr(1)))));
		JsonObject r = m.ok("track_delete", obj("track", 2));
		assertEquals(2, r.get("track_count").getAsInt());
		assertEquals("two", r.getAsJsonObject("deleted").get("name").getAsString());
		JsonObject ren = r.getAsJsonObject("renumbered");
		assertTrue(ren.get("2").isJsonNull());
		assertEquals(2, ren.get("3").getAsInt());
		JsonObject map = r.getAsJsonObject("mapping_after");
		assertTrue(map.has("1") && map.has("2") && !map.has("3"));
		JsonArray tl = m.ok("track_list", null).getAsJsonArray("tracks");
		assertEquals("three", tl.get(1).getAsJsonObject().get("name").getAsString());
		assertEquals("song_included", tl.get(1).getAsJsonObject().get("song_rule").getAsString());
		m.err("track_delete", obj("track", 3), "NO_TRACK");
		m.ok("restore", obj("id", r.get("snapshot_id").getAsInt()));
		assertEquals(3, m.ok("track_list", null).getAsJsonArray("tracks").size());
	}

	// ------------------------------------------------------------------ score_notes out_json

	@Test
	public void scoreNotesOutJson() throws Exception {
		Path base = Path.of(System.getProperty("java.io.tmpdir"));
		Files.createDirectories(base);
		Path tmp = Files.createTempDirectory(base, "outjson-");
		Path prot = tmp.resolve("protected");
		Files.createDirectories(prot);
		mabibridge.engine.BridgeEngine engine = new mabibridge.engine.BridgeEngine(new mabibridge.engine.BridgeEngine.Config(
				List.of(tmp.resolve("none.dls")), List.of(prot), tmp.resolve("snapshots")));
		McpTestCalls m = new McpTestCalls("outjson", false);
		McpTestCalls p = new McpTestCalls(new ServerState(engine, null), tmp);
		for (McpTestCalls x : new McpTestCalls[] { m, p }) {
			x.ok("project_new", obj("title", "notes"));
			x.ok("track_add", obj("name", "lute", "program", 0));
			x.put(1, "melody", note(0, 96, 60, 8), note(96, 96, 62, 9));
			x.put(1, "chord1", note(0, 192, 48, 8));
		}
		JsonObject plain = p.ok("score_notes", obj("track", 1, "part", "all", "from_measure", 1, "to_measure", 2));
		Path out = tmp.resolve("sub").resolve("notes.json");
		JsonObject sum = p.ok("score_notes", obj("track", 1, "part", "all", "from_measure", 1, "to_measure", 2, "out_json",
				out.toString()));
		assertEquals(3, sum.get("count").getAsInt());
		assertFalse(sum.has("parts"));
		assertEquals(2, sum.getAsJsonObject("count_by_part").get("melody").getAsInt());
		assertEquals(out.toAbsolutePath().normalize().toString(), sum.get("out_json").getAsString());
		String text = Files.readString(out);
		assertEquals(text.getBytes(java.nio.charset.StandardCharsets.UTF_8).length, sum.get("bytes").getAsInt());
		assertEquals(plain, Json.parseStrict(text));
		p.err("score_notes", obj("track", 1, "part", "melody", "from_measure", 1, "to_measure", 2, "out_json", out.toString()),
				"FILE_EXISTS");
		JsonObject over = p.ok("score_notes", obj("track", 1, "part", "melody", "from_measure", 1, "to_measure", 2, "out_json",
				out.toString(), "overwrite", true));
		assertEquals(2, over.get("count").getAsInt());
		assertEquals(2, Json.parseStrict(Files.readString(out)).getAsJsonObject().getAsJsonArray("notes").size());
		Path inside = prot.resolve("x.json");
		p.err("score_notes", obj("track", 1, "part", "melody", "from_measure", 1, "to_measure", 2, "out_json",
				inside.toString()), "PROTECTED_PATH");
		assertFalse(Files.exists(inside));
		p.err("score_notes", obj("track", 1, "part", "melody", "from_measure", 1, "to_measure", 2, "out_json",
				tmp.resolve("x.txt").toString()), "BAD_PATH");
		p.err("score_notes", obj("track", 1, "part", "melody", "from_measure", 1, "to_measure", 2, "overwrite", true),
				"BAD_ARGUMENT");
		// relative paths resolve against the server's working directory (like score_split_sheets out_dir)
		Path relTarget = m.tmp.resolve("rel.json");
		String rel = Path.of("").toAbsolutePath().relativize(relTarget.toAbsolutePath()).toString();
		JsonObject r = m.ok("score_notes", obj("track", 1, "part", "chord1", "from_measure", 1, "to_measure", 2, "out_json", rel));
		assertEquals(relTarget.toAbsolutePath().normalize().toString(), r.get("out_json").getAsString());
		assertTrue(Files.isRegularFile(relTarget));
		assertNotEquals(0, Files.size(relTarget));
		// a relative path into folders that do not exist yet: resolved against the process working directory
		// (user.dir), not the install folder; the folders are created and the response names the absolute file
		Path deep = m.tmp.resolve("new1").resolve("new2").resolve("deep.json");
		String relDeep = Path.of(System.getProperty("user.dir")).toAbsolutePath().relativize(deep.toAbsolutePath()).toString();
		JsonObject d = m.ok("score_notes", obj("track", 1, "part", "melody", "from_measure", 1, "to_measure", 2, "out_json",
				relDeep));
		assertTrue(Path.of(d.get("out_json").getAsString()).isAbsolute());
		assertEquals(deep.toAbsolutePath().normalize().toString(), d.get("out_json").getAsString());
		assertTrue(Files.isRegularFile(deep));
	}

	// ------------------------------------------------------------------ held drum hits, restore, snapshots of the rules

	/** Held drum hits: each lasts until the next one, so drum_fill shortens them (never below 24 ticks). */
	@Test
	public void drumFillShortensHeldHitsNotBelowTheFloor() throws Exception {
		McpTestCalls m = new McpTestCalls("drumshort", false);
		m.ok("project_new", obj("title", "held"));
		m.ok("track_add", obj("name", "drums", "program", 27));
		List<JsonObject> kick = new ArrayList<>();
		List<JsonObject> snare = new ArrayList<>();
		int[] steps = { 0, 120, 192, 288, 336 };
		for (int bar = 0; bar < 8; bar++) {
			long b = bar * 384L;
			for (int i = 0; i < steps.length; i++) {
				int next = i + 1 < steps.length ? steps[i + 1] : 384;
				kick.add(note(b + steps[i], next - steps[i], 41, 15));
			}
			snare.add(note(b + 96, 30, 45, 13)); // 30 ticks, then a long rest: may be cut to 24, never below
			snare.add(note(b + 288, 18, 45, 13)); // already shorter than 24: never shortened
		}
		m.put(1, "melody", kick.toArray(JsonObject[]::new));
		m.put(1, "chord1", snare.toArray(JsonObject[]::new));
		JsonArray k0 = notes(m, 1, "melody");
		JsonArray s0 = notes(m, 1, "chord1");
		JsonObject audit = m.ok("score_audit", obj("track", 1, "dls", false));
		JsonObject r = m.ok("score_close_gaps", obj("track", 1, "mode", "drum_fill", "dry_run", false,
				"skip_parts_that_grow", false));
		int changed = r.get("notes_changed").getAsInt();
		assertTrue(r.toString(), r.get("notes_shortened").getAsInt() > 0);
		assertEquals(changed, r.get("notes_lengthened").getAsInt() + r.get("notes_shortened").getAsInt());
		assertTrue(r.get("note").getAsString(), r.get("note").getAsString().contains("줄임"));
		assertTrue(r.getAsJsonArray("warnings").toString().contains("24틱"));
		for (JsonArray[] pair : new JsonArray[][] { { k0, notes(m, 1, "melody") }, { s0, notes(m, 1, "chord1") } }) {
			assertEquals(identity(pair[0]), identity(pair[1]));
			int[] before = lens(pair[0]);
			int[] after = lens(pair[1]);
			for (int i = 0; i < after.length; i++) {
				assertTrue("hit " + i + ": " + before[i] + " -> " + after[i], after[i] >= Math.min(before[i], 24));
			}
		}
		for (JsonElement e : audit.getAsJsonArray("findings")) {
			JsonObject f = e.getAsJsonObject();
			if (f.get("code").getAsString().equals("drum_fill_savings")) {
				JsonObject d = f.getAsJsonObject("details");
				assertEquals(d.get("notes_changed").getAsInt(),
						d.get("notes_lengthened").getAsInt() + d.get("notes_shortened").getAsInt());
			}
		}
	}

	@Test
	public void drumFillLeavesTheHitBeforeAVelocityZeroPad() throws Exception {
		McpTestCalls m = new McpTestCalls("drumpad", false);
		m.ok("project_new", obj("title", "pad"));
		m.ok("track_add", obj("name", "drums", "program", 27));
		m.put(1, "melody", note(0, 12, 45, 13), note(96, 12, 45, 13), note(192, 12, 45, 13), note(762, 6, 45, 0));
		JsonObject r = m.ok("score_close_gaps", obj("track", 1, "mode", "drum_fill", "dry_run", false,
				"skip_parts_that_grow", false));
		JsonArray after = notes(m, 1, "melody");
		assertEquals("the hit before the velocity-0 pad keeps its length", 12, lens(after)[2]);
		assertEquals("the pad keeps its length", 6, lens(after)[3]);
		assertEquals(1, r.getAsJsonObject("part_reports").getAsJsonObject("melody").getAsJsonObject("skipped")
				.get("velocity_0").getAsInt());
	}

	@Test
	public void gapsLeavesShortSamplesAloneUnlessAsked() throws Exception {
		McpTestCalls m = new McpTestCalls("gapsperc", false);
		m.ok("project_new", obj("title", "perc"));
		m.ok("track_add", obj("name", "big drum", "program", 66));
		m.ok("track_add", obj("name", "bell", "program", 70));
		for (int t = 1; t <= 2; t++) {
			m.put(t, "melody", note(0, 18, 60, 8), note(24, 18, 60, 8), note(48, 18, 62, 8), note(72, 18, 60, 8));
		}
		for (int t = 1; t <= 2; t++) {
			JsonObject d = m.ok("score_close_gaps", obj("track", t));
			assertEquals(0, d.get("notes_changed").getAsInt());
			assertEquals(0, d.getAsJsonObject("part_reports").getAsJsonObject("melody").get("max_gap_ticks").getAsInt());
			JsonObject f = m.ok("score_close_gaps", obj("track", t, "max_gap_ticks", 6, "skip_parts_that_grow", false));
			assertEquals(3, f.get("notes_changed").getAsInt());
			assertTrue(f.getAsJsonArray("warnings").toString(), f.getAsJsonArray("warnings").toString().contains("default_gap_0"));
		}
	}

	/** track_delete then restore must put song_rule and the mapping back on the same tracks. */
	@Test
	public void restoreAfterTrackDeleteKeepsRulesAndMapping() throws Exception {
		Path base = Path.of(System.getProperty("java.io.tmpdir"));
		Files.createDirectories(base);
		Path tmp = Files.createTempDirectory(base, "tdelrestore-");
		mabibridge.engine.BridgeEngine engine = new mabibridge.engine.BridgeEngine(mabibridge.engine.BridgeEngine.Config
				.defaults().withSnapshots(tmp.resolve("snapshots")).withDls(List.of(tmp.resolve("none.dls"))));
		McpTestCalls m = new McpTestCalls(new ServerState(engine, new mabibridge.compare.CompareHookImpl(engine)), tmp);
		m.ok("project_new", obj("title", "restore"));
		String[][] tracks = { { "A lute", "0" }, { "B piano", "21" }, { "D bass", "29" }, { "E flute", "5" } };
		for (String[] t : tracks) {
			m.ok("track_add", obj("name", t[0], "program", Integer.parseInt(t[1])));
		}
		for (int t = 1; t <= 4; t++) {
			m.put(t, "melody", note(0, 96, 48 + t * 3, 8));
		}
		m.ok("track_set", obj("track", 4, "song_rule", "song_included"));
		javax.sound.midi.Sequence seq = new javax.sound.midi.Sequence(javax.sound.midi.Sequence.PPQ, 480);
		for (int k = 0; k < 2; k++) {
			javax.sound.midi.Track t = seq.createTrack();
			t.add(new javax.sound.midi.MidiEvent(new javax.sound.midi.ShortMessage(javax.sound.midi.ShortMessage.NOTE_ON, k, 60 + k, 90), 0));
			t.add(new javax.sound.midi.MidiEvent(new javax.sound.midi.ShortMessage(javax.sound.midi.ShortMessage.NOTE_OFF, k, 60 + k, 0), 480));
		}
		Path mid = tmp.resolve("ref2.mid");
		javax.sound.midi.MidiSystem.write(seq, 1, mid.toFile());
		m.ok("reference_load", obj("path", mid.toString()));
		m.ok("compare_set_mapping", obj("mapping", obj("2", obj("melody_from", arr(1)), "4", obj("melody_from", arr(2),
				"measure_offset", 3))));
		JsonObject del = m.ok("track_delete", obj("track", 1));
		JsonArray mid1 = m.ok("track_list", null).getAsJsonArray("tracks");
		assertEquals("song_included", mid1.get(2).getAsJsonObject().get("song_rule").getAsString()); // E flute is now 3
		JsonObject rest = m.ok("restore", obj("id", del.get("snapshot_id").getAsInt()));
		assertTrue(rest.getAsJsonArray("restored").toString(), rest.getAsJsonArray("restored").toString().contains("song_rules"));
		assertTrue(rest.getAsJsonArray("restored").toString().contains("compare_mapping"));
		JsonArray tl = m.ok("track_list", null).getAsJsonArray("tracks");
		assertEquals(4, tl.size());
		assertEquals("D bass", tl.get(2).getAsJsonObject().get("name").getAsString());
		assertEquals("song_excluded", tl.get(2).getAsJsonObject().get("song_rule").getAsString());
		assertEquals("E flute", tl.get(3).getAsJsonObject().get("name").getAsString());
		assertEquals("song_included", tl.get(3).getAsJsonObject().get("song_rule").getAsString());
		JsonObject map = rest.getAsJsonObject("mapping");
		assertEquals(arr(1), map.getAsJsonObject("2").getAsJsonArray("melody_from"));
		assertEquals(3, map.getAsJsonObject("4").get("measure_offset").getAsInt());
		assertFalse(map.has("1") || map.has("3"));
		// a song_rule set after a snapshot is undone by restoring it (later changes vanish)
		int snap = m.ok("snapshot", obj("label", "before rule")).get("id").getAsInt();
		m.ok("track_set", obj("track", 3, "song_rule", "song_included"));
		m.ok("restore", obj("id", snap));
		assertEquals("song_excluded",
				m.ok("track_list", null).getAsJsonArray("tracks").get(2).getAsJsonObject().get("song_rule").getAsString());
	}

	/** score_audit's range check no longer depends on whether something loaded the DLS earlier in the session. */
	@Test
	public void auditRangeCheckIsStated() throws Exception {
		McpTestCalls m = new McpTestCalls("auditrange", false);
		m.ok("project_new", obj("title", "range"));
		m.ok("track_add", obj("name", "lute", "program", 0));
		m.put(1, "melody", note(0, 96, 108, 8)); // C8: above the lute's DLS range
		JsonObject off = m.ok("score_audit", obj("dls", false));
		JsonObject rc = off.getAsJsonObject("range_check");
		assertFalse(rc.get("dls_loaded").getAsBoolean());
		assertEquals("dls: false", rc.get("dls_error").getAsString());
		assertEquals(arr(0), rc.getAsJsonArray("programs_without_range"));
		assertFalse(rc.get("ran").getAsBoolean());
		assertTrue(off.get("text").getAsString().contains("out_of_range 검사를 하지 않음"));
		boolean dls = mabibridge.engine.BridgeEngine.defaultDls().stream().anyMatch(Files::isRegularFile);
		if (!dls) {
			System.err.println("[SKIP] auditRangeCheckIsStated (DLS part): DLS 파일 없음");
			return;
		}
		// a fresh server with the DLS: the first call already checks the lute's range
		McpTestCalls d = new McpTestCalls("auditrange-dls", true);
		d.ok("project_new", obj("title", "range"));
		d.ok("track_add", obj("name", "lute", "program", 0));
		d.put(1, "melody", note(0, 96, 108, 8));
		JsonObject on = d.ok("score_audit", obj());
		JsonObject rc2 = on.getAsJsonObject("range_check");
		assertTrue(rc2.toString(), rc2.get("dls_loaded").getAsBoolean() && rc2.get("ran").getAsBoolean());
		assertEquals(arr("dls"), rc2.getAsJsonArray("sources"));
		finding(on, "out_of_range", "warning", 1, "melody");
	}
}
