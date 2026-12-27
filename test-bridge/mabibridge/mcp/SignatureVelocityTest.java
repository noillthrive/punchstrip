package mabibridge.mcp;

import static mabibridge.mcp.McpTestCalls.note;
import static mabibridge.mcp.McpTestCalls.obj;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import java.util.ArrayList;
import java.util.List;

import org.junit.Before;
import org.junit.Test;

import com.google.gson.JsonElement;
import com.google.gson.JsonObject;

import mabibridge.engine.Finalize;

/**
 * The velocity of score_finalize reaches every note of the signature, the drum hits too, and the reply names the written
 * velocities wherever an instrument needs others than the one asked for.
 */
public class SignatureVelocityTest {

	/** program, part, written velocity for v7 and for the default v12. */
	private static final Object[][] TRACKS = { { 0, "melody", 7, 12 }, { 27, "melody", 10, 15 }, { 77, "melody", 5, 9 }, { 121, "song", 4, 9 } };

	private McpTestCalls m;

	@Before
	public void setUp() throws Exception {
		m = new McpTestCalls("signature-velocity", false);
	}

	private void score(boolean tuning) {
		m.ok("project_new", obj("title", "t", "tempo", 120));
		if (tuning) {
			m.ok("track_import_mml", obj("mml", "MML@a16&a16&a16&a16r4.c1,,;", "program", 0));
		}
		for (int i = tuning ? 1 : 0; i < TRACKS.length; i++) {
			m.ok("track_add", obj("name", "t" + i, "program", (Integer) TRACKS[i][0]));
			m.put(i + 1, (String) TRACKS[i][1], note(0, 384, 45));
		}
	}

	private List<Integer> written(int track, String part) {
		List<Integer> l = new ArrayList<>();
		for (JsonElement e : m.ok("score_notes", obj("track", track, "part", part, "from_measure", 1, "to_measure", 1)).getAsJsonArray("notes")) {
			l.add(e.getAsJsonObject().get("vel").getAsInt());
		}
		return l;
	}

	private static JsonObject track(JsonObject reply, int t) {
		return reply.getAsJsonObject("signature").getAsJsonArray("tracks").get(t - 1).getAsJsonObject();
	}

	private static List<Integer> ints(JsonElement a) {
		List<Integer> l = new ArrayList<>();
		a.getAsJsonArray().forEach(e -> l.add(e.getAsInt()));
		return l;
	}

	/** Every kind of track, without and with a tuning note to go before, asked for v7 and for nothing. */
	@Test
	public void theOptionReachesEveryNote() {
		for (boolean tuning : new boolean[] { false, true }) {
			for (int asked : new int[] { 7, Finalize.DEFAULT_VELOCITY }) {
				score(tuning);
				JsonObject a = asked == 7 ? obj("velocity", 7) : obj();
				a.addProperty("on_existing_tuning", "prepend");
				JsonObject r = m.ok("score_finalize", a);
				for (int i = 0; i < TRACKS.length; i++) {
					int v = (Integer) TRACKS[i][asked == 7 ? 2 : 3];
					String what = "program " + TRACKS[i][0] + " asked " + asked + (tuning ? " before a tuning note" : "");
					assertEquals(what, List.of(v, v, v, v), written(i + 1, (String) TRACKS[i][1]));
					assertEquals(what, List.of(v, v, v, v), ints(track(r, i + 1).get("velocities")));
					assertEquals(what, asked, track(r, i + 1).get("requested_velocity").getAsInt());
				}
			}
		}
	}

	/** The crash follows the whole range, never louder than the snares before it. */
	@Test
	public void theCrashIsAsLoudAsTheSnares() {
		for (int v = 1; v <= 15; v++) {
			score(false);
			m.ok("score_finalize", obj("velocity", v));
			int w = Math.min(15, v + 3);
			assertEquals("velocity " + v, List.of(w, w, w, w), written(2, "melody"));
		}
	}

	/** Written as asked, however quiet; the reply says beforehand what score_audit will say about it, and only that. */
	@Test
	public void aQuietOneIsWrittenAndSaid() {
		int[] programs = { 0, 21, 27, 77, 120, 121 };
		for (int v = 1; v <= 15; v++) {
			m.ok("project_new", obj("title", "t", "tempo", 120));
			for (int i = 1; i <= programs.length; i++) {
				m.ok("track_add", obj("name", "t" + i, "program", programs[i - 1]));
				m.put(i, programs[i - 1] >= 120 ? "song" : "melody", note(0, 384, 45, 15));
			}
			for (boolean detail : new boolean[] { false, true }) {
				JsonObject r = m.ok("score_finalize", obj("velocity", v, "detail", detail, "dry_run", !detail));
				if (!detail) {
					continue;
				}
				java.util.Set<Integer> low = new java.util.TreeSet<>();
				for (JsonElement e : m.ok("score_audit", obj()).getAsJsonArray("findings")) {
					if (e.getAsJsonObject().get("code").getAsString().equals("velocity_floor")) {
						low.add(e.getAsJsonObject().get("track").getAsInt());
					}
				}
				java.util.Set<Integer> said = new java.util.TreeSet<>();
				for (int i = 1; i <= programs.length; i++) {
					if (!track(r, i).get("velocity_note").isJsonNull()) {
						said.add(i);
						assertTrue(track(r, i).toString(), track(r, i).get("velocity_note").getAsString().startsWith("v" + ints(track(r, i).get("velocities")).get(0)));
					}
				}
				assertEquals("v" + v, low, said);
			}
		}
		score(false);
		JsonObject r = m.ok("score_finalize", obj("velocity", 7, "detail", false));
		assertTrue(track(r, 4).get("velocity_note").getAsString().contains("v4") && track(r, 4).get("velocity_note").getAsString().contains("v9"));
		assertFalse(track(r, 1).has("velocity_note"));
	}

	/** The short reply says it too, only for the tracks where the two differ. */
	@Test
	public void theShortReplySaysWhatWasWritten() {
		score(false);
		JsonObject r = m.ok("score_finalize", obj("velocity", 7, "detail", false));
		assertFalse(track(r, 1).toString(), track(r, 1).has("velocities") || track(r, 1).has("requested_velocity"));
		for (int t = 2; t <= TRACKS.length; t++) {
			assertEquals(7, track(r, t).get("requested_velocity").getAsInt());
			assertEquals(TRACKS[t - 1][2], ints(track(r, t).get("velocities")).get(3));
		}
		String text = m.tools.get("score_finalize").inputSchema().getAsJsonObject("properties").getAsJsonObject("velocity").toString();
		assertTrue(text, !text.contains("크래시는 15"));
	}
}
