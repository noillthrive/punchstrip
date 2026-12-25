package mabibridge.mcp;

import static mabibridge.mcp.McpTestCalls.*;
import static org.junit.Assert.*;

import java.nio.file.Files;
import java.util.List;

import mabibridge.engine.BridgeEngine;
import org.junit.Before;
import org.junit.Test;

import com.google.gson.JsonObject;

public class FinishAndReviewCopyTest {
	private McpTestCalls m;

	@Before
	public void setup() throws Exception {
		m = new McpTestCalls("finish-copy", false);
		m.ok("project_new", obj("title", "private title", "author", "private author"));
	}

	private void add(int program) {
		m.ok("track_add", obj("name", "private track", "program", program));
	}

	@Test
	public void finalizeNeverAddsToOverfullSlots() {
		add(0);
		add(21);
		m.fill(1, "melody", 0, 210, new int[] {60, 64, 67, 72});
		m.put(2, "melody", note(4800, 96, 65));
		JsonObject r = m.ok("score_finalize", obj("rank", "Practice", "song_rule", "song_included"));
		assertTrue(r.getAsJsonArray("chars").get(0).getAsJsonObject().getAsJsonObject("added").get("melody").getAsInt() <= 0);
	}

	@Test
	public void paddingSkipsOverfullMelody() {
		add(0);
		add(21);
		m.fill(1, "melody", 0, 210, new int[] {60, 64, 67, 72});
		m.put(2, "melody", note(4800, 96, 65));
		JsonObject r = m.ok("score_finalize", obj("signature", false, "rank", "Practice", "song_rule", "song_included"));
		assertEquals("chord1", r.getAsJsonObject("padding").getAsJsonArray("tracks").get(0).getAsJsonObject().get("slot").getAsString());
	}

	@Test
	public void drumSoundingUsesKey() {
		add(27);
		m.ok("score_put_notes", obj("track", 1, "part", "melody", "pitch_mode", "sounding", "notes", arr(note(0, 24, 41))));
		assertEquals(41, notes("melody").getAsJsonArray("notes").get(0).getAsJsonObject().get("pitch").getAsInt());
	}

	private JsonObject notes(String part) {
		return m.ok("score_notes", obj("track", 1, "part", part, "from_measure", 1, "to_measure", 200));
	}

	@Test
	public void reviewCopyLeavesProjectAlone() throws Exception {
		add(21);
		m.put(1, "melody", note(0, 48, 62));
		var p = m.state.project();
		var bytes = p.state();
		var output = m.tmp.resolve("review.mmi");
		var save = obj("path", output.toString(), "blind", true);
		m.ok("project_save_as", save);
		m.err("project_save_as", save, "FILE_EXISTS");
		assertArrayEquals(bytes, p.state());
		assertNull(p.source());
		assertTrue(p.dirty());
		assertFalse(Files.readString(output).contains("private"));
		m.ok("project_open", obj("path", output.toString()));
		var score = m.state.project().score();
		assertEquals("", score.getTitle());
		assertEquals("", score.getAuthor());
		assertEquals(m.state.engine().instrumentTable().get(21).name(), score.getTrack(0).getTrackName());
		assertEquals(1, notes("melody").get("count").getAsInt());
	}

	@Test
	public void reviewRefusesSignatureAndProtectedFolder() {
		var output = m.tmp.resolve("review.mmi");
		var save = obj("path", output.toString(), "blind", true);
		var engine = new BridgeEngine(new BridgeEngine.Config(List.of(), List.of(m.tmp), m.tmp.resolve("snapshots")));
		var protectedServer = new McpTestCalls(new ServerState(engine, null), m.tmp);
		protectedServer.ok("project_new", obj());
		protectedServer.err("project_save_as", save, "PROTECTED_PATH");
		add(27);
		m.put(1, "melody", note(0, 48, 41));
		m.ok("score_finalize", obj());
		var before = m.state.project().state();
		m.err("project_save_as", save, "BAD_ARGUMENT");
		assertArrayEquals(before, m.state.project().state());
		assertFalse(Files.exists(output));
	}

	@Test
	public void trackRangeUsesSoundingPitch() {
		add(20);
		add(21);
		m.put(1, "melody", note(0, 24, 48), note(24, 24, 84));
		m.put(2, "melody", note(0, 24, 60), note(24, 24, 67), note(48, 6, 48, 0));
		var tracks = m.ok("track_list", obj()).getAsJsonArray("tracks");
		assertEquals("C4–C5", tracks.get(0).getAsJsonObject().get("sounding_range").getAsString());
		assertEquals("C5–G5", tracks.get(1).getAsJsonObject().get("sounding_range").getAsString());
	}

	@Test
	public void truncatedPartsShowOriginalCounts() {
		add(21);
		JsonObject[] line = new JsonObject[151];
		for (int i = 0; i < line.length; i++) line[i] = note(i * 24, 24, 60);
		m.put(1, "melody", line);
		m.put(1, "chord1", note(0, 48, 62));
		JsonObject all = notes("all");
		assertEquals(150, all.get("returned").getAsInt());
		assertEquals(obj("melody", 151, "chord1", 1, "chord2", 0), all.get("count_by_part"));
		assertEquals(arr("melody", "chord1"), all.get("truncated_parts"));
	}

	@Test
	public void blindAllowsDescendingPickup() {
		add(21);
		m.put(1, "melody", note(0, 48, 71), note(48, 48, 62), note(96, 48, 67), note(144, 240, 64), note(384, 96, 72));
		m.put(1, "chord1", note(0, 384, 55));
		m.ok("project_save_as", obj("path", m.tmp.resolve("pickup.mmi").toString(), "blind", true));
	}

	@Test
	public void blindRejectsShiftedSignature() throws Exception {
		add(21);
		m.put(1, "melody", note(0, 48, 60));
		m.ok("score_finalize", obj());
		var score = m.state.project().score();
		score.addTicks(0, true);
		score.addTicks(0, true);
		score.generateAll();
		m.put(1, "melody", note(0, 96, 55));
		m.err("project_save_as", obj("path", m.tmp.resolve("shifted.mmi").toString(), "blind", true), "BAD_ARGUMENT");
	}

	@Test
	public void finishedReviewThenNormalSave() {
		add(21);
		add(0);
		m.put(1, "melody", note(0, 96, 60));
		m.put(2, "melody", note(0, 384, 64));
		var original = m.state.project().state();
		int id = m.ok("snapshot", obj()).get("id").getAsInt();
		var plain = m.ok("score_finalize", obj("signature", false));
		assertEquals("done", plain.getAsJsonObject("padding").get("status").getAsString());
		var review = m.tmp.resolve("review.mmi").toString();
		m.ok("project_save_as", obj("path", review, "blind", true));
		m.ok("restore", obj("id", id));
		assertArrayEquals(original, m.state.project().state());
		m.ok("score_finalize", obj());
		var normal = m.tmp.resolve("finished.mmi").toString();
		m.ok("project_save_as", obj("path", normal));

		m.ok("project_open", obj("path", review));
		var score = m.state.project().score();
		assertEquals("", score.getAuthor());
		assertEquals(2, notes("all").get("count").getAsInt());
		assertTrue(score.getTrack(0).getMMLEventList().stream().flatMap(l -> l.getMMLNoteEventList().stream())
				.anyMatch(n -> n.getVelocity() == 0 && n.getEndTick() == 384));
		m.ok("project_open", obj("path", normal));
		assertEquals("private author", m.state.project().score().getAuthor());
		assertEquals(6, notes("all").get("count").getAsInt());
		m.err("project_save_as", obj("path", m.tmp.resolve("signed.mmi").toString(), "blind", true), "BAD_ARGUMENT");
	}
}
