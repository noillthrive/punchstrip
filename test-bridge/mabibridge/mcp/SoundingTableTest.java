package mabibridge.mcp;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

import java.util.Map;
import java.util.TreeMap;

import org.junit.Before;
import org.junit.Test;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;

/**
 * What every instrument of the game sounds like, as an agent reads it: a note is written with score_put_notes and
 * score_notes says what is heard. One line of the pitch table that slips by an octave changes a result here. No DLS needed.
 */
public class SoundingTableTest {

	private McpTestCalls mcp;

	@Before
	public void setUp() throws Exception {
		mcp = new McpTestCalls("sounding-table", false);
	}

	/** Pitched instruments: heard where written, one octave higher, two octaves higher. */
	private static final int[][] OCTAVES = {
			{ 0, 1, 2, 3, 4, 5, 6, 18, 50, 51, 52 },
			{ 19, 21, 24, 53, 54, 55, 56, 80, 81, 82, 83, 84, 100, 120 },
			{ 22, 23, 25, 26, 77, 90, 91, 92, 93, 94, 110, 121 } };

	/** Bottles and hand bells: one pitch each, whatever is written. */
	private static final Map<Integer, String> ONE_PITCH = new TreeMap<>(Map.ofEntries(Map.entry(7, "C4"), Map.entry(8, "D4"),
			Map.entry(9, "E4"), Map.entry(10, "F4"), Map.entry(11, "G4"), Map.entry(12, "B3"), Map.entry(13, "A3"), Map.entry(69, "C5"),
			Map.entry(70, "D5"), Map.entry(71, "E5"), Map.entry(72, "F5"), Map.entry(73, "G5"), Map.entry(74, "A5"), Map.entry(75, "B5"),
			Map.entry(76, "C6")));

	/** What is heard for each written pitch: "72", "silent", or "-" (no pitch). */
	private String heard(int program, int... written) {
		mcp.ok("project_new", null);
		String part = mcp.ok("instruments", McpServerTest.obj("dls", false, "program", program)).getAsJsonArray("instruments").get(0)
				.getAsJsonObject().getAsJsonArray("allowed_parts").get(0).getAsString();
		mcp.ok("track_add", McpServerTest.obj("name", "t", "program", program));
		JsonArray notes = new JsonArray();
		for (int i = 0; i < written.length; i++) {
			notes.add(McpServerTest.obj("pos", (i + 1) + ":1:0", "len", "4", "pitch", written[i]));
		}
		JsonObject put = McpServerTest.obj("track", 1, "part", part);
		put.add("notes", notes);
		mcp.ok("score_put_notes", put);
		StringBuilder b = new StringBuilder();
		for (JsonElement e : mcp.ok("score_notes", McpServerTest.obj("track", 1, "part", part, "from_measure", 1, "to_measure",
				written.length)).getAsJsonArray("notes")) {
			JsonObject n = e.getAsJsonObject();
			b.append(b.length() == 0 ? "" : " ").append(n.get("silent").getAsBoolean() ? "silent" : n.get("sounding_pitch").isJsonNull()
					? "-" : n.get("sounding_pitch").getAsString());
		}
		return b.toString();
	}

	private String kind(int program) {
		return mcp.ok("instruments", McpServerTest.obj("dls", false, "program", program)).getAsJsonArray("instruments").get(0)
				.getAsJsonObject().getAsJsonObject("sounding").get("kind").getAsString();
	}

	@Test
	public void instrumentsHeardAtAFixedDistance() {
		for (int o = 0; o < OCTAVES.length; o++) {
			for (int program : OCTAVES[o]) {
				int c = 48 + 12 * o; // C3 lies inside every voice's range
				assertEquals("instrument " + program, c + " " + (c + 7), heard(program, 48, 55));
			}
		}
	}

	@Test
	public void bottlesAndBellsHaveOnePitch() {
		ONE_PITCH.forEach((program, name) -> {
			int p = mabibridge.musicxml.Manifest.pitch(name);
			assertEquals("instrument " + program, p + " " + p, heard(program, 48, 72));
		});
	}

	/** Bass, electric guitar and gayageum: the written pitch picks the set of tones; both sides of every border. */
	@Test
	public void instrumentsWithTwoSetsOfTones() {
		for (int program : new int[] { 20, 28 }) {
			assertEquals("instrument " + program, "72 87 40 48", heard(program, 48, 63, 64, 72));
		}
		assertEquals("60 67 silent silent 26 36", heard(29, 48, 55, 56, 61, 62, 72));
	}

	@Test
	public void drumsAndBirdsHaveNoPitch() {
		for (int program : new int[] { 27, 66, 67, 68 }) {
			assertEquals("instrument " + program, "- -", heard(program, 48, 60));
			assertEquals("instrument " + program, "unpitched", kind(program));
		}
		for (int program : new int[] { 14, 15, 16, 17 }) {
			assertEquals("instrument " + program, "- -", heard(program, 48, 60));
			assertEquals("instrument " + program, "sfx", kind(program));
		}
	}

	/** The lowest and highest written pitch that still sounds, and one semitone beyond each. */
	@Test
	public void voicesAndBassAreSilentOutsideTheirRange() {
		int[][] ranges = { { 29, 14, 103 }, { 80, 29, 61 }, { 81, 29, 61 }, { 82, 29, 61 }, { 83, 29, 61 }, { 84, 29, 61 }, { 90, 24, 57 },
				{ 91, 24, 57 }, { 92, 24, 57 }, { 93, 24, 57 }, { 94, 24, 57 }, { 100, 26, 58 }, { 110, 31, 60 }, { 120, 29, 61 },
				{ 121, 24, 57 } };
		for (int[] r : ranges) {
			String[] h = heard(r[0], r[1] - 1, r[1], r[2], r[2] + 1).split(" ");
			assertEquals("instrument " + r[0], "silent", h[0]);
			assertTrue("instrument " + r[0] + " " + h[1] + " " + h[2], !h[1].equals("silent") && !h[2].equals("silent"));
			assertEquals("instrument " + r[0], "silent", h[3]);
		}
	}
}
