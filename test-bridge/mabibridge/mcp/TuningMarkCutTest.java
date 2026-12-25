package mabibridge.mcp;

import static mabibridge.mcp.McpTestCalls.arr;
import static mabibridge.mcp.McpTestCalls.note;
import static mabibridge.mcp.McpTestCalls.obj;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

import org.junit.Before;
import org.junit.Test;

import com.google.gson.JsonElement;
import com.google.gson.JsonObject;

import jp.fourthline.mmlTools.MMLNoteEvent;
import jp.fourthline.mmlTools.MMLTrack;

/**
 * An edit that shortens an existing ensemble tuning note (tied notes of one length) keeps the mark while four pieces are left;
 * otherwise the note stays as a plain one and the reply says so. It never fails.
 */
public class TuningMarkCutTest {

	private McpTestCalls m;

	@Before
	public void setUp() throws Exception {
		m = new McpTestCalls("tuningcut", false);
	}

	/** A tuning note of 8 tied l64 that starts {@code left} ticks before bar 2, a scale after it and a note at the start of bar 10. */
	private void open(int left) {
		m.ok("project_new", obj("title", "t", "tempo", 120));
		m.ok("track_import_mml", obj("mml", "MML@" + "r64".repeat((384 - left) / 6) + "l64" + "c&".repeat(7) + "cl4defgabr1r1g,,;",
				"program", 0, "name", "x"));
		m.put(1, "melody", note(9 * 384, 96, 50));
		m.ok("track_add", obj("name", "y", "program", 0));
		m.put(2, "melody", note(20 * 384, 96, 60));
		assertTrue(first(), first().endsWith(":48:T"));
	}

	private String first() {
		MMLNoteEvent e = m.state.project().score().getTrack(0).getMMLEventAtIndex(0).getMMLNoteEventList().get(0);
		return e.getTickOffset() + ":" + e.getTick() + (e.isTuningNote() ? ":T" : "");
	}

	private void cut(String what, int left, String tool, JsonObject args) {
		open(left);
		JsonObject r = m.ok(tool, args);
		boolean kept = left >= 24;
		assertEquals(what, 384 - left + ":" + left + (kept ? ":T" : ""), first());
		assertEquals(what + r.get("warnings"), !kept, r.get("warnings").toString().contains("tuning_mark_lost: 트랙 1 "));
		// the text plays the note as long as the score shows it
		MMLNoteEvent e = new MMLTrack().setMML(m.state.project().score().getTrack(0).getMabiMML()).getMMLEventAtIndex(0)
				.getMMLNoteEventList().get(0);
		assertEquals(what, left, e.getTick());
	}

	@Test
	public void everyEditThatCutsATuningNoteWorksAndSaysWhatBecameOfTheMark() {
		for (int left = 6; left <= 42; left += 6) {
			for (String mode : new String[] { "replace", "merge" }) {
				cut("copy " + mode + " " + left, left, "score_copy_range", obj("from_measure", 10, "to_measure", 10, "dest_measure", 2,
						"mode", mode));
			}
			cut("put " + left, left, "score_put_notes", obj("track", 1, "part", "melody", "mode", "merge", "notes",
					arr(note(384, 96, 50))));
			cut("replace " + left, left, "score_replace_range", obj("track", 1, "from_measure", 2, "to_measure", 2, "parts",
					obj("melody", arr(note(384, 96, 50)))));
			cut("merge tracks " + left, left, "score_merge_tracks", obj("tracks", arr(1, 2), "target", 1, "max_len_ticks", left));
		}
	}

	/** Every second bar line of the track is crossed by a tuning note; cut there, both pieces stay writable. */
	@Test
	public void sheetsCutThroughATuningNote() {
		for (int left : new int[] { 6, 18, 24, 30, 42 }) {
			for (boolean carry : new boolean[] { true, false }) {
				m.ok("project_new", obj("title", "t", "tempo", 120));
				String bar = "l64" + "c&".repeat(7) + "cl16defgabagfedcde"; // 48 + 14 x 24 = 384
				m.ok("track_import_mml", obj("mml", "MML@" + "r64".repeat((384 - left) / 6) + bar.repeat(20) + ",,;", "program", 0, "name",
						"x"));
				String what = "left " + left + " carry " + carry;
				JsonObject r = m.ok("score_split_sheets", obj("track", 1, "rank", "연습", "carry", carry, "max_sheets", 64));
				boolean first = true;
				for (JsonElement x : r.getAsJsonArray("sheets")) {
					var l = new MMLTrack().setMML(x.getAsJsonObject().get("mml").getAsString()).getMMLEventAtIndex(0).getMMLNoteEventList();
					assertEquals(what, !first && !carry ? 48 - left : 0, first ? 0 : l.get(0).getTickOffset());
					if (!first && carry) {
						assertEquals(what, 48 - left, l.get(0).getTick());
						assertEquals(what, 48 - left >= 24, l.get(0).isTuningNote());
					}
					first = false;
				}
				boolean lost = left < 24 || (carry && 48 - left < 24);
				assertEquals(what + r.get("warnings"), lost, r.get("warnings").toString().contains("tuning_mark_lost: 장 "));
			}
		}
	}
}
