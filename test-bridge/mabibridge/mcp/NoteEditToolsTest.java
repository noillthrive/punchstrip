package mabibridge.mcp;

import static mabibridge.mcp.McpTestCalls.arr;
import static mabibridge.mcp.McpTestCalls.note;
import static mabibridge.mcp.McpTestCalls.obj;
import static org.junit.Assert.assertArrayEquals;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import org.junit.Before;
import org.junit.Test;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;

import mabibridge.engine.InstrumentTable;

/**
 * score_edit_notes (single notes by position) and the note filter of score_transform (all notes of a pitch or drum key):
 * what they change, that they change nothing else, and that a refused call leaves the score as it was.
 */
public class NoteEditToolsTest {

	/** Has a range (C4-B6) without the DLS. */
	private static final int FLUTE = 5;

	private McpTestCalls m;

	@Before
	public void setUp() throws Exception {
		m = new McpTestCalls("noteedit", false);
		m.ok("project_new", obj("title", "edit", "tempo", 120));
	}

	/** "pos name len vel" of every note of a part, silent ones included. */
	private List<String> notes(int track, String part) {
		List<String> l = new ArrayList<>();
		for (JsonElement e : m.ok("score_notes", obj("track", track, "part", part, "from_measure", 1, "to_measure", 400, "max", 5000))
				.getAsJsonArray("notes")) {
			JsonObject n = e.getAsJsonObject();
			l.add(n.get("pos").getAsString() + " " + n.get("name").getAsString() + " " + n.get("len") + " v" + n.get("vel"));
		}
		return l;
	}

	private JsonObject edit(String part, Object... edits) {
		return obj("track", 1, "part", part, "edits", arr(edits));
	}

	private static JsonObject with(JsonObject o, Object... kv) {
		obj(kv).entrySet().forEach(e -> o.add(e.getKey(), e.getValue()));
		return o;
	}

	private String mml() {
		return new String(m.state.project().state(), java.nio.charset.StandardCharsets.UTF_8);
	}

	/** The call is refused with {@code code}; MML, dirty flag and snapshots are what they were. */
	private JsonObject refused(String tool, JsonObject args, String code) {
		String before = mml() + m.ok("score_mml", obj()) + m.ok("project_info", obj()) + m.ok("snapshot_list", obj());
		JsonObject e = m.err(tool, args, code);
		assertEquals(tool + " " + args, before,
				mml() + m.ok("score_mml", obj()) + m.ok("project_info", obj()) + m.ok("snapshot_list", obj()));
		return e;
	}

	/** Four quarter notes that start 6 ticks before the beat (the first on it), then a free bar. */
	private void early() {
		m.ok("track_add", obj("name", "flute", "program", FLUTE));
		m.put(1, "melody", note(0, 90, 60, 12), note(90, 84, 62, 12), note(186, 84, 64, 12), note(282, 84, 65, 12), note(762, 96, 67, 12));
	}

	// ---- single notes ----

	@Test
	public void changesNotesAddressedByTheirGridPosition() {
		early();
		JsonObject a = with(edit("melody", obj("pos", "1:2:0", "set", obj("pitch", "D#4")), obj("pos", "1:3:0", "set", obj("vel", 15)),
				obj("pos", "1:4:0", "set", obj("len", 48)), obj("pos", "3:1:0", "set", obj("shift", -90))), "tolerance", 6);
		JsonObject r = Json.parseStrict(m.text("score_edit_notes", a)).getAsJsonObject();
		assertEquals(List.of("1:1:0 C4 90 v12", "1:1:90 D#4 84 v12", "1:2:90 E4 84 v15", "1:3:90 F4 48 v12", "2:4:0 G4 186 v12"),
				notes(1, "melody"));
		assertEquals("[\"0: 1:1:90 D4 84 v12 → 1:1:90 D#4 84 v12\",\"1: 1:2:90 E4 84 v12 → 1:2:90 E4 84 v15\","
				+ "\"2: 1:3:90 F4 84 v12 → 1:3:90 F4 48 v12\",\"3: 2:4:90 G4 96 v12 → 2:4:0 G4 186 v12\"]", r.get("changed").toString());
		JsonObject c = r.getAsJsonObject("chars").getAsJsonObject("melody");
		assertEquals(m.chars(1, "melody"), c.get("after").getAsInt());
		assertTrue(c.get("before").getAsInt() > 0);
		// the snapshot is the score before the change
		m.ok("restore", obj("id", r.getAsJsonObject("snapshot").get("id").getAsInt()));
		assertEquals("1:1:90 D4 84 v12", notes(1, "melody").get(1));
	}

	@Test
	public void aNewStartKeepsTheEndOrTheLength() {
		early();
		m.ok("score_edit_notes", edit("melody", obj("pos", "2:4:90", "set", obj("pos", "2:3:0"))));
		assertEquals("2:3:0 G4 282 v12", notes(1, "melody").get(4));
		m.ok("score_edit_notes", edit("melody", obj("pos", "2:3:0", "set", obj("pos", "2:1:0", "keep_length", true))));
		assertEquals("2:1:0 G4 282 v12", notes(1, "melody").get(4));
		m.ok("score_edit_notes", edit("melody", obj("pos", "2:1:0", "set", obj("shift", 96, "len", "4", "pitch", 69, "vel", 9))));
		assertEquals("2:2:0 A4 96 v9", notes(1, "melody").get(4));
	}

	@Test
	public void splitsAndDeletes() {
		early();
		m.ok("score_edit_notes", edit("melody", obj("pos", "2:4:90", "split", arr(obj("len", 30), obj("pitch", "A4", "vel", 10, "len", 36),
				obj("pitch", "B4")))));
		assertEquals(List.of("2:4:90 G4 30 v12", "3:1:24 A4 36 v10", "3:1:60 B4 30 v12"), notes(1, "melody").subList(4, 7));
		// the pieces by position instead of length; the last one shorter than what is left
		m.ok("score_edit_notes", edit("melody", obj("pos", "1:1:0", "split", arr(obj(), obj("pos", "1:1:48", "pitch", "C5", "len", 24)))));
		assertEquals(List.of("1:1:0 C4 48 v12", "1:1:48 C5 24 v12"), notes(1, "melody").subList(0, 2));
		List<String> before = notes(1, "melody");
		JsonObject r = m.ok("score_edit_notes", edit("melody", obj("pos", "1:1:48", "pitch", "C5", "delete", true)));
		before.remove(1);
		assertEquals(before, notes(1, "melody"));
		assertEquals(0, r.getAsJsonArray("changed").get(0).getAsJsonObject().getAsJsonArray("after").size());
	}

	/** Edits are judged by the score they make together: a note may move into the room another edit of the call makes. */
	@Test
	public void editsOfOneCallMakeRoomForEachOther() {
		early();
		m.ok("score_edit_notes", edit("melody", obj("pos", "1:1:90", "set", obj("len", 180)), obj("pos", "1:2:90", "delete", true)));
		assertEquals(List.of("1:1:0 C4 90 v12", "1:1:90 D4 180 v12", "1:3:90 F4 84 v12", "2:4:90 G4 96 v12"), notes(1, "melody"));
	}

	@Test
	public void everyRefusalNamesTheEditAndLeavesTheScore() {
		early();
		InstrumentTable.Range range = m.state.engine().instrumentTable().get(FLUTE).range();
		JsonObject good = obj("pos", "1:1:0", "set", obj("vel", 3));
		Map<JsonObject, String> bad = new LinkedHashMap<>();
		bad.put(obj("pos", "1:2:0", "set", obj("vel", 5)), "NO_NOTE");
		bad.put(obj("pos", "1:1:90", "pitch", "C5", "set", obj("vel", 5)), "NO_NOTE");
		bad.put(obj("pos", "1:1:90", "set", obj("len", 102)), "OVERLAP");
		bad.put(obj("pos", "1:2:90", "set", obj("shift", -96)), "OVERLAP");
		bad.put(obj("pos", "2:4:90", "set", obj("pos", "1:1:0")), "OVERLAP"); // covers every other note
		bad.put(obj("pos", "1:1:90", "set", obj("pitch", range.high() + 1)), "PITCH_NOT_PRODUCIBLE");
		bad.put(obj("pos", "1:1:90", "split", arr(obj("len", 48), obj("pitch", range.high() + 1))), "PITCH_NOT_PRODUCIBLE");
		bad.put(obj("pos", "1:1:90", "split", arr(obj("len", 48), obj("len", 48))), "OUT_OF_RANGE");
		bad.put(obj("pos", "1:1:90", "split", arr(obj(), obj("len", 48))), "BAD_ARGUMENT");
		bad.put(obj("pos", "1:1:90", "split", arr(obj("len", 48))), "BAD_ARGUMENT");
		bad.put(obj("pos", "1:1:90", "split", arr(obj("len", 48), obj("pos", "1:2:0"))), "OVERLAP");
		bad.put(obj("pos", "1:1:90", "set", obj("pos", "2:1:0")), "BAD_NOTE"); // the end stays: before the new start
		bad.put(obj("pos", "1:1:90", "set", obj("len", 7)), "BAD_NOTE");
		bad.put(obj("pos", "1:1:90", "set", obj("vel", 16)), "BAD_NOTE");
		bad.put(obj("pos", "1:1:90", "set", obj("pos", "1:2:5")), "BAD_NOTE");
		bad.put(obj("pos", "1:9:0", "set", obj("vel", 5)), "BAD_NOTE");
		bad.put(obj("pos", "1:1:90", "set", obj("shift", 82)), "BAD_NOTE");
		bad.put(obj("pos", "1:1:90", "set", obj("shift", 2)), "MML_GENERATE_FAILED"); // a rest of 2 ticks cannot be written
		bad.put(obj("pos", "1:1:90"), "BAD_ARGUMENT");
		bad.put(obj("pos", "1:1:90", "set", obj()), "BAD_ARGUMENT");
		bad.put(obj("pos", "1:1:90", "set", obj("vel", 5), "delete", true), "BAD_ARGUMENT");
		bad.put(obj("pos", "1:1:90", "set", obj("pos", "1:2:0", "shift", 6)), "BAD_ARGUMENT");
		bad.put(obj("pos", "1:1:90", "set", obj("vel", 5, "keep_length", true)), "BAD_ARGUMENT");
		bad.put(obj("pos", "1:1:90", "set", obj("velocity", 5)), "BAD_ARGUMENT");
		bad.put(obj("pos", "1:1:0", "set", obj("vel", 5)), "BAD_ARGUMENT"); // the same note twice
		bad.forEach((e, code) -> {
			for (boolean dry : new boolean[] { false, true }) {
				JsonObject x = refused("score_edit_notes", with(edit("melody", good, e), "dry_run", dry), code);
				assertTrue(e + ": " + x, x.get("message").getAsString().contains("수정 1번"));
			}
		});
		// what is nearest is said, so that the next call can be right
		assertTrue(refused("score_edit_notes", edit("melody", obj("pos", "1:2:0", "delete", true)), "NO_NOTE").get("message").getAsString()
				.contains("1:1:90 D4 84 v12"));
		JsonObject two = refused("score_edit_notes", with(edit("melody", good, obj("pos", "1:2:42", "delete", true)), "tolerance", 48),
				"AMBIGUOUS_NOTE");
		assertEquals(two.toString(), 2, two.getAsJsonObject("details").getAsJsonArray("candidates").size());
		assertTrue(two.toString(), two.get("message").getAsString().contains("수정 1번"));
		// the pitch decides between them
		m.ok("score_edit_notes", with(edit("melody", obj("pos", "1:2:42", "pitch", "E4", "delete", true)), "tolerance", 48));
		assertFalse(notes(1, "melody").contains("1:2:90 E4 84 v12"));
	}

	/** Alternating 16ths that fill the melody to just under the limit of rank 1 without a song part (1600). */
	private void full() {
		m.ok("track_add", obj("name", "lute", "program", 0));
		JsonObject[] l = new JsonObject[1595];
		for (int i = 0; i < l.length; i++) {
			l[i] = note(i * 24L, 24, i % 2 == 0 ? 60 : 62, 8);
		}
		m.put(1, "melody", l);
		int c = m.chars(1, "melody");
		assertTrue("built at " + c, c >= 1590 && c <= 1600);
	}

	@Test
	public void anEditThatGoesOverTheLimitIsRefused() {
		full();
		JsonObject e = refused("score_edit_notes", edit("melody", obj("pos", "2:1:0", "set", obj("vel", 15)), obj("pos", "3:1:0", "set",
				obj("vel", 13)), obj("pos", "4:1:0", "set", obj("vel", 14))), "OVER_LIMIT");
		assertTrue(e.toString(), e.getAsJsonObject("details").getAsJsonObject("parts").getAsJsonObject("melody").get("over_by").getAsInt() > 0);
		refused("score_transform", obj("track", 1, "op", "velocity_set", "params", obj("v", 15), "pitches", arr(60)), "OVER_LIMIT");
		// a part that is over already may be edited as long as it does not grow
		m.ok("score_edit_notes", with(edit("melody", obj("pos", "2:1:0", "delete", true)), "rank", "Practice"));
	}

	@Test
	public void aDryRunShowsTheChangeAndLeavesTheScore() {
		early();
		String before = mml();
		JsonObject a = edit("melody", obj("pos", "1:1:90", "set", obj("vel", 5)), obj("pos", "1:2:90", "delete", true));
		JsonObject d = m.ok("score_edit_notes", with(a.deepCopy(), "dry_run", true));
		assertEquals(before, mml());
		assertTrue(d.get("snapshot").isJsonNull());
		assertEquals(0, m.ok("snapshot_list", obj()).getAsJsonArray("snapshots").size());
		JsonObject r = m.ok("score_edit_notes", a);
		assertEquals(r.get("changed"), d.get("changed"));
		assertEquals(r.get("chars"), d.get("chars"));
	}

	@Test
	public void pitchesCanBeSoundingPitches() {
		m.ok("track_add", obj("name", "violin", "program", 22));
		m.ok("score_put_notes", with(obj("track", 1, "part", "melody", "notes", arr(note(0, 96, "A5"), note(96, 96, "B5"))), "pitch_mode",
				"sounding"));
		List<String> written = notes(1, "melody");
		JsonObject a = with(edit("melody", obj("pos", "1:1:0", "pitch", "A5", "set", obj("pitch", "B5"))), "pitch_mode", "sounding");
		m.ok("score_edit_notes", a);
		assertEquals(written.get(1).split(" ")[1], notes(1, "melody").get(0).split(" ")[1]);
		refused("score_edit_notes", edit("melody", obj("pos", "1:1:0", "pitch", "B5", "delete", true)), "NO_NOTE");
	}

	@Test
	public void theReplyIsCappedAndTheFileHasEveryNote() throws Exception {
		m.ok("track_add", obj("name", "lute", "program", 0));
		JsonObject[] l = new JsonObject[60];
		Object[] e = new Object[60];
		for (int i = 0; i < 60; i++) {
			l[i] = note(i * 96L, 96, 60);
			e[i] = obj("pos", (i / 4 + 1) + ":" + (i % 4 + 1) + ":0", "set", obj("vel", 12));
		}
		m.put(1, "melody", l);
		Path out = m.tmp.resolve("edits.json");
		JsonObject r = m.ok("score_edit_notes", with(edit("melody", e), "out_json", out.toString(), "detail", false));
		assertEquals(NoteEditTools.EDIT_LIST, r.getAsJsonArray("changed").size());
		assertEquals(60, r.get("changed_total").getAsInt());
		assertTrue(r.getAsJsonObject("omitted").has("changed"));
		JsonObject file = Json.parseStrict(Files.readString(out)).getAsJsonObject();
		assertEquals(60, file.getAsJsonArray("changed").size());
		assertEquals(12, file.getAsJsonArray("changed").get(59).getAsJsonObject().getAsJsonArray("after").get(0).getAsJsonObject().get("vel")
				.getAsInt());
	}

	// ---- a finished score ----

	/** A lead of three bars and a shorter second track, finished (lead-in, signature, padding of track 2). */
	private void finished() {
		m.ok("track_add", obj("name", "lead", "program", 0));
		m.ok("track_add", obj("name", "short", "program", 0));
		m.put(1, "melody", note(0, 96, 60, 12), note(96, 96, 62, 12), note(768, 96, 64, 12));
		m.put(1, "chord1", note(0, 96, 48, 9));
		m.put(2, "melody", note(0, 96, 67, 12), note(96, 96, 65, 12));
		JsonObject f = m.ok("score_finalize", obj());
		assertEquals("done", f.getAsJsonObject("padding").get("status").getAsString());
		assertEquals(1, f.getAsJsonObject("signature").get("measures_inserted").getAsInt());
	}

	@Test
	public void editsInTheBodyKeepTheSignatureAndThePadding() {
		finished();
		List<String> lead = notes(1, "melody");
		List<String> other = notes(2, "melody");
		assertTrue(other.get(other.size() - 1), other.get(other.size() - 1).endsWith("v0"));
		m.ok("score_edit_notes", edit("melody", obj("pos", "2:1:0", "set", obj("pitch", "E4", "vel", 14)), obj("pos", "2:2:0", "split",
				arr(obj("len", 48), obj("pitch", "F4")))));
		m.ok("score_edit_notes", with(edit("melody", obj("pos", "2:2:0", "set", obj("len", 144))), "track", 2));
		m.ok("score_edit_notes", edit("melody", obj("pos", "2:1:0", "set", obj("shift", -6)))); // an early start may reach into the lead-in
		m.ok("score_transform", obj("track", 1, "op", "velocity_set", "params", obj("v", 11), "pitches", arr("C3")));
		List<String> now = notes(1, "melody");
		assertEquals(lead.subList(0, 4), now.subList(0, 4));
		assertEquals(List.of("1:4:90 E4 102 v14", "2:2:0 D4 48 v12", "2:2:48 F4 48 v12", lead.get(6)), now.subList(4, 8));
		List<String> now2 = notes(2, "melody");
		assertEquals(other.subList(0, 5), now2.subList(0, 5));
		assertEquals(other.get(6), now2.get(6));
		JsonObject again = m.ok("score_finalize", obj("dry_run", true));
		assertEquals("already_present", again.getAsJsonObject("signature").get("status").getAsString());
		assertFalse(again.toString(), again.get("would_change").getAsBoolean());
	}

	@Test
	public void anEditThatTouchesTheSignatureOrThePaddingIsRefused() {
		finished();
		String pad = notes(2, "melody").get(6).split(" ")[0];
		JsonObject good = obj("pos", "2:1:0", "set", obj("vel", 5));
		for (Object[] x : new Object[][] { { 1, "melody", obj("pos", "1:1:0", "set", obj("vel", 5)) }, // a note of the signature
				{ 1, "melody", obj("pos", "1:1:24", "delete", true) }, { 1, "chord1", obj("pos", "2:1:0", "set", obj("pos", "1:1:48")) },
				{ 2, "melody", obj("pos", pad, "delete", true) }, // the silent end note
				{ 2, "melody", obj("pos", pad, "set", obj("vel", 8)) }, { 1, "melody", obj("pos", "4:1:0", "delete", true) }, // the common end
				{ 1, "melody", obj("pos", "4:1:0", "set", obj("len", 48)) }, { 1, "melody", obj("pos", "4:1:0", "set", obj("len", 192)) },
				{ 1, "chord1", obj("pos", "2:1:0", "set", obj("len", 1152)) } }) {
			JsonArray edits = "chord1".equals(x[1]) ? arr(x[2]) : arr(good, x[2]);
			JsonObject e = refused("score_edit_notes", obj("track", x[0], "part", x[1], "edits", edits), "FINALIZED");
			assertTrue(e.toString(), e.get("message").getAsString().contains("score_finalize"));
		}
		// the filter refuses too: G and E of the signature are of the pitches it asks for
		refused("score_transform", obj("track", 1, "op", "velocity_set", "params", obj("v", 5)), "FINALIZED");
		refused("score_transform", obj("track", 1, "op", "delete", "vel_min", 1), "FINALIZED");
		m.ok("score_transform", obj("track", 1, "op", "velocity_set", "params", obj("v", 5), "from_measure", 2));
	}

	/** The call works; the score is put back afterwards. */
	private void allowed(String tool, JsonObject args) {
		String before = mml();
		int id = m.ok("snapshot", obj("label", "before")).get("id").getAsInt();
		m.ok(tool, args);
		assertFalse("changed nothing: " + args, before.equals(mml()));
		m.ok("restore", obj("id", id));
		assertEquals(before, mml());
	}

	private static JsonObject one(int track, String part, JsonObject edit) {
		return obj("track", track, "part", part, "edits", arr(edit));
	}

	/** Every kind of change to the last note of a track, which starts at {@code pos} and has the pitch {@code pitch}. */
	private void everyChangeOfTheEndIsAllowed(int track, String part, String pos, int pitch) {
		for (JsonObject e : new JsonObject[] { obj("pos", pos, "set", obj("vel", 5)), obj("pos", pos, "set", obj("pitch", pitch + 1)),
				obj("pos", pos, "set", obj("len", 12)), obj("pos", pos, "delete", true), obj("pos", pos, "split",
						arr(obj("len", 12), obj("vel", 3))) }) {
			allowed("score_edit_notes", one(track, part, e));
		}
	}

	/** {@link #everyChangeOfTheEndIsAllowed} for the note as it is and made silent; silent ones by the filter too. */
	private void theEndIsFree(int track, String part, String pos, int pitch) {
		everyChangeOfTheEndIsAllowed(track, part, pos, pitch);
		int id = m.ok("snapshot", obj("label", "sounding")).get("id").getAsInt();
		m.ok("score_edit_notes", one(track, part, obj("pos", pos, "set", obj("vel", 0))));
		everyChangeOfTheEndIsAllowed(track, part, pos, pitch);
		allowed("score_transform", obj("track", track, "parts", arr(part), "op", "drop_below_vel", "params", obj("v", 0), "pitches", arr(pitch)));
		m.ok("restore", obj("id", id));
	}

	@Test
	public void aScoreThatWasNeverFinalizedHasNoEndToProtect() {
		early();
		theEndIsFree(1, "melody", "2:4:90", 67);
		// a second track that ends together with the first: still nobody's padding
		m.ok("track_add", obj("name", "lute", "program", 0));
		m.put(2, "melody", note(0, 96, 60, 12), note(762, 96, 62, 12));
		theEndIsFree(1, "melody", "2:4:90", 67);
		theEndIsFree(2, "melody", "2:4:90", 62);
		allowed("score_edit_notes", one(2, "melody", obj("pos", "2:4:90", "set", obj("len", 384))));
	}

	/** With equal ends the score would be the same with and without end_padding, so those stay together. */
	@Test
	public void aSignatureWithoutEndPaddingLeavesDifferentEndsFree() {
		m.ok("track_add", obj("name", "lead", "program", 0));
		m.ok("track_add", obj("name", "other", "program", 0));
		m.put(1, "melody", note(0, 96, 60, 12), note(768, 96, 64, 12));
		m.put(2, "melody", note(0, 96, 67, 12), note(576, 96, 65, 12));
		m.ok("score_finalize", obj("end_padding", false));
		theEndIsFree(1, "melody", "4:1:0", 64);
		theEndIsFree(2, "melody", "3:3:0", 65);
		refused("score_edit_notes", one(1, "melody", obj("pos", "1:1:0", "set", obj("vel", 5))), "FINALIZED");
	}

	private String lastPos(int track) {
		List<String> l = notes(track, "melody");
		return l.get(l.size() - 1).split(" ")[0];
	}

	/** Track 2 is padded; track 3 had no room for the padding in any part, track 4 came after score_finalize. */
	@Test
	public void aTrackThatWasNotPaddedKeepsItsOwnEnd() {
		for (String name : new String[] { "lead", "short", "crowded" }) {
			m.ok("track_add", obj("name", name, "program", 0));
		}
		m.put(1, "melody", note(0, 96, 60, 12), note(9600, 96, 64, 12));
		m.put(2, "melody", note(0, 96, 67, 12), note(96, 96, 65, 12));
		m.fill(3, "melody", 0, 300, new int[] { 60, 62 });
		m.fill(3, "chord1", 0, 200, new int[] { 52, 53 });
		m.fill(3, "chord2", 0, 100, new int[] { 48, 50 });
		List<String> status = new ArrayList<>();
		m.ok("score_finalize", obj("rank", "Practice")).getAsJsonObject("padding").getAsJsonArray("tracks")
				.forEach(t -> status.add(t.getAsJsonObject().get("status").getAsString()));
		assertEquals(List.of("not_needed", "added", "skipped"), status);
		m.ok("track_add", obj("name", "late", "program", 0));
		m.put(4, "melody", note(384, 96, 60, 12), note(480, 96, 62, 12));

		List<String> crowded = notes(3, "melody");
		String[] last = crowded.get(crowded.size() - 1).split(" ");
		theEndIsFree(3, "melody", last[0], last[1].equals("C4") ? 60 : 62);
		theEndIsFree(4, "melody", "2:2:0", 62);
		allowed("score_transform", obj("track", 4, "op", "delete", "pitches", arr(62)));

		// the common end and the padding of the others stay protected
		String end = lastPos(1);
		for (JsonObject a : new JsonObject[] { one(4, "melody", obj("pos", "2:2:0", "set", obj("len", 19200))),
				one(1, "melody", obj("pos", end, "delete", true)), one(1, "melody", obj("pos", end, "set", obj("len", 48))),
				one(2, "melody", obj("pos", lastPos(2), "delete", true)) }) {
			refused("score_edit_notes", a, "FINALIZED");
		}
	}

	@Test
	public void aSilentNoteThatIsNotThePaddingCanBeEdited() {
		finished();
		m.put(2, "chord1", note(672, 48, 60, 0)); // between the last sounding note of track 2 and its padding
		everyChangeOfTheEndIsAllowed(2, "chord1", "2:4:0", 60);
		allowed("score_transform", obj("track", 2, "op", "drop_below_vel", "params", obj("v", 0), "pitches", arr(60)));
		refused("score_transform", obj("track", 2, "op", "drop_below_vel", "params", obj("v", 0), "pitches", arr(60, 65)), "FINALIZED");
		// the note that makes the common end, silent for a moment: it sounds again, but the end stays where it is
		m.ok("score_edit_notes", one(1, "melody", obj("pos", "4:1:0", "set", obj("vel", 0))));
		allowed("score_edit_notes", one(1, "melody", obj("pos", "4:1:0", "set", obj("vel", 12))));
		refused("score_edit_notes", one(1, "melody", obj("pos", "4:1:0", "delete", true)), "FINALIZED");
		String pad = notes(2, "melody").get(6).split(" ")[0];
		refused("score_edit_notes", one(2, "melody", obj("pos", pad, "set", obj("vel", 8))), "FINALIZED");
	}

	/** What the tool description says: an error about one note names its edit, one about the whole result does not. */
	@Test
	public void onlyErrorsAboutOneNoteNameAnEdit() {
		finished();
		assertEquals(0, refused("score_edit_notes", one(1, "melody", obj("pos", "1:1:0", "delete", true)), "FINALIZED")
				.getAsJsonObject("details").get("edit").getAsInt());
		assertFalse(refused("score_edit_notes", one(1, "melody", obj("pos", "4:1:0", "delete", true)), "FINALIZED")
				.getAsJsonObject("details").has("edit"));
		m.ok("project_new", obj("title", "full", "tempo", 120));
		full();
		assertFalse(refused("score_edit_notes", edit("melody", obj("pos", "2:1:0", "split", arr(obj("len", 6), obj("len", 6, "vel", 3),
				obj("vel", 14)))), "OVER_LIMIT").getAsJsonObject("details").has("edit"));
	}

	// ---- all notes of a pitch or drum key ----

	/** Two bars: closed hats 59 on eighths (chord1, v9), kick 41 and snare 45 (melody). */
	private void drums() {
		m.ok("track_add", obj("name", "drums", "program", 27));
		JsonObject[] hats = new JsonObject[16];
		for (int i = 0; i < 16; i++) {
			hats[i] = note(i * 48L, 24, i % 8 == 7 ? 57 : 59, 9);
		}
		m.put(1, "chord1", hats);
		m.put(1, "melody", note(0, 48, 41, 12), note(96, 48, 45, 13), note(192, 48, 41, 8), note(288, 48, 45, 13), note(384, 48, 41, 12));
	}

	@Test
	public void oneVelocityForADrumKeyInARange() {
		drums();
		List<String> melody = notes(1, "melody");
		JsonObject r = m.ok("score_transform", obj("track", 1, "from_measure", 2, "to_measure", 2, "op", "velocity_set", "params", obj("v", 15),
				"pitches", arr(59)));
		assertEquals(7, r.get("matched").getAsInt());
		assertEquals(7, r.get("notes_affected").getAsInt());
		List<String> hats = notes(1, "chord1");
		for (int i = 0; i < 16; i++) {
			assertTrue(i + " " + hats.get(i), hats.get(i).endsWith(i >= 8 && i % 8 != 7 ? " v15" : " v9"));
		}
		assertEquals(melody, notes(1, "melody"));
		// the older operations take the filter as well
		m.ok("score_transform", obj("track", 1, "op", "velocity_offset", "params", obj("delta", 2), "pitches", arr("F2"), "vel_max", 8));
		assertEquals(List.of("1:1:0 F2 48 v12", "1:3:0 F2 48 v10", "2:1:0 F2 48 v12"),
				notes(1, "melody").stream().filter(x -> x.contains("F2")).toList());
	}

	/** What the tool description says of the reply of a call that picks notes. */
	@Test
	public void theReplyCountsTheMatchesAndShowsFortyOfThem() {
		m.ok("track_add", obj("name", "lute", "program", 0));
		JsonObject[] l = new JsonObject[60];
		for (int i = 0; i < 60; i++) {
			l[i] = note(i * 96L, 96, 60, i < 5 ? 11 : 9);
		}
		m.put(1, "melody", l);
		JsonObject r = m.ok("score_transform", obj("track", 1, "op", "velocity_set", "params", obj("v", 11), "pitches", arr(60)));
		assertEquals(60, r.get("matched").getAsInt());
		assertEquals(55, r.get("notes_affected").getAsInt());
		assertEquals(40, r.getAsJsonArray("examples").size());
		assertTrue(r.getAsJsonObject("omitted").has("examples"));
	}

	@Test
	public void aPitchOrADeletionForEveryMatch() {
		drums();
		m.ok("score_transform", obj("track", 1, "op", "pitch_set", "params", obj("pitch", 59), "pitches", arr(57)));
		assertEquals(16, notes(1, "chord1").stream().filter(x -> x.contains(" B3 ")).count());
		m.ok("score_transform", obj("track", 1, "op", "delete", "pitches", arr(41), "vel_max", 8));
		assertEquals(List.of("1:1:0 F2 48 v12", "1:2:0 A2 48 v13", "1:4:0 A2 48 v13", "2:1:0 F2 48 v12"), notes(1, "melody"));
	}

	/** Kicks with a low tom under them: the kicks by key into a file, the file into a free part, that part to key 43. */
	@Test
	public void aSecondDrumUnderEveryKick() {
		drums();
		Path f = m.tmp.resolve("kicks.json");
		JsonObject n = m.ok("score_notes", obj("track", 1, "part", "melody", "from_measure", 1, "to_measure", 2, "pitches", arr(41), "out_json",
				f.toString()));
		assertEquals(3, n.get("count").getAsInt());
		m.ok("score_put_notes", obj("track", 1, "part", "chord2", "in_json", f.toString()));
		m.ok("score_transform", obj("track", 1, "parts", arr("chord2"), "op", "pitch_set", "params", obj("pitch", 43), "pitches", arr(41)));
		assertEquals(List.of("1:1:0 G2 48 v12", "1:3:0 G2 48 v8", "2:1:0 G2 48 v12"), notes(1, "chord2"));
	}

	@Test
	public void theFilterRefusesWhatItCannotDo() {
		drums();
		JsonObject none = refused("score_transform", obj("track", 1, "op", "velocity_set", "params", obj("v", 15), "pitches", arr(60)), "NO_NOTE");
		assertTrue(none.toString(), none.get("message").getAsString().contains("59(B3) 14"));
		refused("score_transform", obj("track", 1, "op", "velocity_offset", "params", obj("delta", 1), "vel_min", 14), "NO_NOTE");
		refused("score_transform", obj("track", 1, "op", "delete"), "BAD_ARGUMENT");
		refused("score_transform", obj("track", 1, "op", "velocity_set", "params", obj("v", 0), "pitches", arr(59)), "BAD_ARGUMENT");
		refused("score_transform", obj("track", 1, "op", "pitch_set", "params", obj("pitch", "zz"), "pitches", arr(59)), "BAD_ARGUMENT");
		refused("score_transform", obj("track", 1, "op", "delete", "vel_min", 9, "vel_max", 8), "BAD_ARGUMENT");
		refused("score_transform", obj("track", 1, "op", "delete", "pitches", arr()), "BAD_ARGUMENT");
		m.ok("track_add", obj("name", "flute", "program", FLUTE));
		m.put(2, "melody", note(0, 96, 60));
		int high = m.state.engine().instrumentTable().get(FLUTE).range().high();
		refused("score_transform", obj("track", 2, "op", "pitch_set", "params", obj("pitch", high + 1), "pitches", arr(60)),
				"PITCH_NOT_PRODUCIBLE");
	}

	@Test
	public void aDryRunOfATransformLeavesTheScore() {
		drums();
		String before = mml();
		int kept = 0;
		for (JsonObject a : List.of(obj("track", 1, "op", "velocity_set", "params", obj("v", 15), "pitches", arr(59)),
				obj("track", 1, "op", "velocity_offset", "params", obj("delta", 1)))) {
			JsonObject d = m.ok("score_transform", with(a.deepCopy(), "dry_run", true));
			assertTrue(d.get("dry_run").getAsBoolean());
			assertFalse(d.has("snapshot_id"));
			assertEquals(before, mml());
			assertEquals(kept, m.state.engine().snapshots().list().size());
			JsonObject r = m.ok("score_transform", a);
			kept++;
			assertEquals(r.get("chars_after"), d.get("chars_after"));
			assertEquals(r.get("examples"), d.get("examples"));
			m.ok("restore", obj("id", r.get("snapshot_id").getAsInt()));
			assertArrayEquals(before.getBytes(java.nio.charset.StandardCharsets.UTF_8), m.state.project().state());
		}
	}
}
