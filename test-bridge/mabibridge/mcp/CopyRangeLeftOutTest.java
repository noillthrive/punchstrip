package mabibridge.mcp;

import static mabibridge.mcp.McpTestCalls.arr;
import static mabibridge.mcp.McpTestCalls.note;
import static mabibridge.mcp.McpTestCalls.obj;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import org.junit.Before;
import org.junit.Test;

import com.google.gson.JsonObject;

import jp.fourthline.mmlTools.MMLNoteEvent;

/** score_copy_range says what it does not copy (notes ringing into the range) and carries the ensemble tuning mark over. */
public class CopyRangeLeftOutTest {

	private McpTestCalls m;

	@Before
	public void setUp() throws Exception {
		m = new McpTestCalls("leftout", false);
		m.ok("project_new", obj("title", "t", "tempo", 120));
	}

	/** tick:len:pitch:vel of one part, with :T for a tuning note. */
	private String part(int track, int part) {
		StringBuilder sb = new StringBuilder();
		for (MMLNoteEvent e : m.state.project().score().getTrack(track - 1).getMMLEventAtIndex(part).getMMLNoteEventList()) {
			sb.append(e.getTickOffset()).append(':').append(e.getTick()).append(':').append(e.getNote() + 12).append(':')
					.append(e.getVelocity()).append(e.isTuningNote() ? ":T " : " ");
		}
		return sb.toString().trim();
	}

	private static String warnings(JsonObject r) {
		return r.get("warnings").toString();
	}

	private static JsonObject bars(int from, int to, int dest) {
		return obj("from_measure", from, "to_measure", to, "dest_measure", dest);
	}

	@Test
	public void aNoteRingingIntoTheRangeIsReported() {
		m.ok("track_add", obj("name", "piano", "program", 0));
		m.ok("track_add", obj("name", "held", "program", 0));
		m.ok("track_add", obj("name", "clean", "program", 0));
		m.put(1, "melody", note(288, 192, 60), note(480, 96, 62));
		m.put(1, "chord1", note(0, 768, 48));
		m.put(2, "melody", note(96, 480, 55)); // nothing of this track starts in bar 2
		m.put(3, "melody", note(288, 96, 60), note(384, 96, 62)); // ends exactly at the bar line
		m.put(3, "chord1", note(288, 192, 60, 0)); // silent: nothing is missing from the copy
		for (boolean dry : new boolean[] { true, false }) {
			for (boolean detail : new boolean[] { false, true }) {
				JsonObject a = bars(2, 2, 4);
				a.addProperty("dry_run", dry);
				a.addProperty("detail", detail);
				JsonObject r = m.ok("score_copy_range", a);
				assertEquals(3, r.getAsJsonObject("totals").get("ringing_into_range").getAsInt());
				assertEquals(2, r.getAsJsonArray("tracks").get(0).getAsJsonObject().get("ringing_into_range").getAsInt());
				JsonObject held = r.getAsJsonArray("tracks").get(1).getAsJsonObject();
				assertEquals("a track with only a ringing note is listed too", 2, held.get("track").getAsInt());
				assertEquals(0, held.get("copied").getAsInt());
				assertEquals(1, held.get("ringing_into_range").getAsInt());
				String w = warnings(r);
				assertTrue(w, w.contains("ringing_into_range: 트랙 1 원본 범위 앞에서 시작해 범위 안까지 울리는 음 2개(melody 1:4:0 C4, chord1 1:1:0 C3)"));
				assertTrue(w, w.contains("ringing_into_range: 트랙 2 "));
				assertFalse(w, w.contains("ringing_into_range: 트랙 3 "));
			}
		}
		assertEquals("288:192:60:8 480:96:62:8 1248:96:62:8", part(1, 0));
		// from the bar where it starts, the note comes along
		JsonObject r = m.ok("score_copy_range", bars(1, 2, 7));
		assertEquals(0, r.getAsJsonObject("totals").get("ringing_into_range").getAsInt());
		assertFalse(warnings(r).contains("ringing_into_range"));
	}

	/** Eight tied c64 at the start: the tuning note of an ensemble opening. */
	private void tuned() {
		m.ok("project_new", obj("title", "t", "tempo", 120));
		m.ok("track_import_mml", obj("mml", "MML@l64c&c&c&c&c&c&c&cl4defgab,r1l4e,;", "program", 0, "name", "x"));
		assertTrue(part(1, 0), part(1, 0).startsWith("0:48:60:8:T "));
	}

	@Test
	public void theTuningMarkComesAlong() {
		for (String mode : new String[] { "replace", "merge" }) {
			for (int transpose : new int[] { 0, 2 }) {
				tuned();
				JsonObject a = bars(1, 1, 5);
				a.addProperty("mode", mode);
				a.addProperty("transpose", transpose);
				a.addProperty("velocity_delta", 1);
				JsonObject r = m.ok("score_copy_range", a);
				assertTrue(part(1, 0), part(1, 0).contains("1536:48:" + (60 + transpose) + ":9:T"));
				assertFalse(warnings(r).contains("tuning_mark_lost"));
				String mml = m.ok("score_mml", obj("track", 1)).get("mml").getAsString();
				assertEquals(mml, 2, (mml.split("(?:[cd]&){7}[cd]", -1).length - 1));
			}
		}
	}

	@Test
	public void aTuningNoteCutAtTheEndSaysThatItsMarkIsGone() {
		// starts 48 ticks before the bar line and lasts 96
		m.ok("track_import_mml", obj("mml", "MML@" + "r2.r8l64" + "c&".repeat(15) + "c,,;", "program", 0, "name", "x"));
		assertEquals("336:96:60:8:T", part(1, 0));
		JsonObject r = m.ok("score_copy_range", bars(1, 1, 5));
		assertEquals("336:96:60:8:T 1872:48:60:8", part(1, 0));
		assertEquals(1, r.getAsJsonObject("totals").get("truncated_at_end").getAsInt());
		assertTrue(warnings(r), warnings(r).contains("tuning_mark_lost: 트랙 1"));
	}

	@Test
	public void tracksArgumentLimitsTheReportToo() {
		m.ok("track_add", obj("name", "one", "program", 0));
		m.ok("track_add", obj("name", "two", "program", 0));
		m.put(1, "melody", note(288, 192, 60));
		m.put(2, "melody", note(384, 96, 60));
		JsonObject a = bars(2, 2, 4);
		a.add("tracks", arr(2));
		assertFalse(warnings(m.ok("score_copy_range", a)).contains("ringing_into_range"));
	}
}
