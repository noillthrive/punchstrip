package mabibridge.mcp;

import static mabibridge.mcp.McpTestCalls.arr;
import static mabibridge.mcp.McpTestCalls.obj;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Random;

import javax.sound.midi.MetaMessage;
import javax.sound.midi.MidiEvent;
import javax.sound.midi.MidiSystem;
import javax.sound.midi.Sequence;
import javax.sound.midi.ShortMessage;
import javax.sound.midi.Track;

import org.junit.Before;
import org.junit.Test;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;

import jp.fourthline.mmlTools.MMLScore;
import mabibridge.engine.BridgeEngine;

/**
 * The compact compare reply stays under {@value Reply#BUDGET} characters whatever the mapping: how many tracks it names and
 * in which order they stand. What had to go is named in {@code omitted}, and the totals are those of the detailed reply.
 * The suggestion reply is held to the same budget and sends its reader only to what it still holds.
 */
public class CompareBudgetTest {

	private McpTestCalls m;

	@Before
	public void setUp() throws Exception {
		Path tmp = Files.createTempDirectory(Path.of(System.getProperty("java.io.tmpdir")), "compare-budget-");
		BridgeEngine engine = new BridgeEngine(BridgeEngine.Config.defaults().withSnapshots(tmp.resolve("snapshots"))
				.withDls(List.of(tmp.resolve("none.dls"))));
		m = new McpTestCalls(new ServerState(engine, new mabibridge.compare.CompareHookImpl(engine)), tmp);
	}

	/** Reference MIDI of {@code tracks} tracks, two quarter notes each. */
	private Path manyTracks(int tracks) throws Exception {
		Sequence seq = new Sequence(Sequence.PPQ, 480);
		for (int t = 0; t < tracks; t++) {
			Track tr = seq.createTrack();
			for (int i = 0; i < 2; i++) {
				tr.add(new MidiEvent(new ShortMessage(ShortMessage.NOTE_ON, t % 9, 60 + i * (t % 5), 80), i * 480L));
				tr.add(new MidiEvent(new ShortMessage(ShortMessage.NOTE_OFF, t % 9, 60 + i * (t % 5), 0), i * 480L + 480));
			}
		}
		Path mid = m.tmp.resolve("many" + tracks + ".mid");
		MidiSystem.write(seq, 1, mid.toFile());
		return mid;
	}

	/** Track numbers 1..n in one of the orders a mapping can have. */
	private static List<Integer> order(String kind, int n, Random rnd) {
		List<Integer> l = new ArrayList<>();
		for (int i = 1; i <= n; i++) {
			l.add(i);
		}
		switch (kind) {
		case "descending" -> Collections.reverse(l);
		case "shuffled" -> Collections.shuffle(l, rnd);
		case "every second" -> l.removeIf(x -> x % 2 == 0);
		case "pairs, descending" -> { // 9, 10, 7, 8, ...: runs, but never an ascending list
			List<Integer> p = new ArrayList<>();
			for (int i = n - 1; i >= 1; i -= 2) {
				p.addAll(List.of(i, i + 1));
			}
			l = p;
		}
		default -> assertEquals("ascending", kind);
		}
		return l.isEmpty() ? new ArrayList<>(List.of(1)) : l;
	}

	/** A small compare reply that takes nothing out it does not name, and keeps the totals of the detailed one. */
	private void smallAndHonest(String label, JsonObject args) {
		String raw = m.text("compare", args);
		assertTrue(label + ": " + raw.length() + " chars", raw.length() < Reply.BUDGET);
		JsonObject c = Json.parseStrict(raw).getAsJsonObject();
		args.addProperty("detail", true);
		JsonObject full = m.ok("compare", args);
		JsonObject om = c.has("omitted") ? c.getAsJsonObject("omitted") : new JsonObject();
		for (String k : full.keySet()) {
			boolean named = om.keySet().stream().anyMatch(x -> x.equals(k) || x.startsWith(k + "[") || x.startsWith(k + "."));
			if (!c.has(k)) {
				assertTrue(label + ": " + k + " is gone", named || full.get(k).isJsonNull());
			} else if (full.get(k).isJsonArray() && full.getAsJsonArray(k).size() != c.getAsJsonArray(k).size()) {
				assertTrue(label + ": " + k + " is shorter", named);
			} else if (k.equals("mapping_used") && c.get(k).toString().contains("…")) {
				assertTrue(label + ": " + k + " has shortened lists", named);
			}
		}
		assertTrue(label, c.get("text").getAsString().equals(CompareTools.rangeText(full.get("text").getAsString())) || om.has("text"));
		assertTrue(label + " " + c.get("text"), c.get("text").getAsString().length() > 200);
		JsonObject s = c.getAsJsonObject("summary");
		JsonObject f = full.getAsJsonObject("summary");
		for (String k : f.keySet()) {
			if (!k.equals("union")) {
				assertEquals(label + " " + k, f.get(k), s.get(k));
			} else {
				assertEquals(label, f.getAsJsonObject(k).get("matched_any"), s.getAsJsonObject(k).get("matched_any"));
				assertEquals(label, f.getAsJsonObject(k).get("total"), s.getAsJsonObject(k).get("total"));
			}
		}
	}

	/** Any mapping, in any order, up to every score track mapped to far more reference tracks than a song has. */
	@Test
	public void noMappingTakesTheCompareReplyOverTheBudget() throws Exception {
		Random rnd = new Random(7);
		m.ok("project_new", obj("title", "mappings", "tempo", 120));
		for (int t = 1; t <= MMLScore.MAX_TRACK; t++) {
			m.ok("track_add", obj("name", "s" + t, "program", 0));
			m.ok("score_put_notes", obj("track", t, "part", "melody", "notes", arr(obj("tick", 0, "len", 96, "pitch", 60 + t % 3, "vel", 10))));
		}
		for (int refs : new int[] { 2, 24, 128, 200, 500 }) {
			Path mid = manyTracks(refs);
			m.ok("reference_load", obj("path", mid.toString()));
			for (String kind : new String[] { "ascending", "descending", "shuffled", "every second", "pairs, descending" }) {
				for (int mapped : new int[] { 1, 1 + rnd.nextInt(MMLScore.MAX_TRACK), MMLScore.MAX_TRACK }) {
					JsonObject map = new JsonObject();
					boolean own = rnd.nextBoolean(); // each entry with its own offset and pitch mode
					for (int t = 1; t <= mapped; t++) {
						JsonArray melody = new JsonArray();
						order(kind, refs, rnd).forEach(melody::add);
						JsonArray chords = new JsonArray();
						order(kind, refs, rnd).forEach(chords::add);
						JsonObject e = obj("melody_from", melody, "chords_from", chords, "match_parts", t % 2 == 0 ? "any" : "melody");
						if (own) {
							e.addProperty("measure_offset", t % 4);
							e.addProperty("pitch_mode", t % 3 == 0 ? "written" : "sounding");
						}
						map.add(String.valueOf(t), e);
					}
					m.ok("compare_set_mapping", obj("mapping", map));
					smallAndHonest(refs + " " + kind + " " + mapped, obj("from_measure", 1, "to_measure", 1 + rnd.nextInt(3)));
				}
			}
		}
		// the mapping stays when another reference is loaded: every number it no longer has is a note of its own
		m.ok("reference_load", obj("path", manyTracks(2).toString()));
		smallAndHonest("a mapping of tracks that are gone", obj("from_measure", 1, "to_measure", 1));
	}

	/** Thousands of reference tracks in one mapping, in lists that ranges do not shorten: a small reply with its totals. */
	@Test
	public void aMappingOfThousandsOfTracksGetsAReplyToo() throws Exception {
		for (int[] size : new int[][] { { 1024, 3 }, { 2300, 2 } }) {
			m.ok("project_new", obj("title", "mappings", "tempo", 120));
			JsonArray refs = new JsonArray();
			order("descending", size[0], null).forEach(refs::add);
			JsonObject map = new JsonObject();
			for (int t = 1; t <= size[1]; t++) {
				m.ok("track_add", obj("name", "s" + t, "program", 0));
				m.ok("score_put_notes", obj("track", t, "part", "melody", "notes", arr(obj("tick", 0, "len", 96, "pitch", 60, "vel", 10))));
				map.add(String.valueOf(t), obj("melody_from", refs, "chords_from", refs));
			}
			m.ok("reference_load", obj("path", manyTracks(size[0]).toString()));
			m.ok("compare_set_mapping", obj("mapping", map));
			smallAndHonest(size[0] + " x " + size[1], obj("from_measure", 1, "to_measure", 1));
		}
	}

	/** No sentence that lists tracks is too long to be shortened, however many it lists and however the numbers stand. */
	@Test
	public void aTextThatListsAnyNumberOfTracksIsShortened() {
		int n = 100_000;
		List<String> union = new ArrayList<>();
		List<String> chords = new ArrayList<>();
		for (int i = 1; i <= n; i++) {
			union.add("참조 " + i + "번 1/2(악보 트랙 1)");
			chords.add(String.valueOf(i % 2 == 0 ? n + i : i % 10)); // short and long numbers in turn
		}
		String total = "합산(중복 제거) 일치: 원곡 2음 중 1음(50.0%)이 매핑한 악보 트랙 중 어디서든 일치";
		JsonObject c = obj("summary", obj("union", obj("matched_any", 1, "total", 2, "tracks", arr(obj("ref_track", 1)))),
				"text", total + " — " + String.join(", ", union) + ". 화음은 참조 " + String.join("·", chords) + "번 기준으로 모두 있습니다.");
		JsonObject r = CompareTools.compactCompare(c);
		assertEquals(total + ". 화음은 참조 1·100002·3…(" + n + "개)번 기준으로 모두 있습니다.", r.get("text").getAsString());
		assertEquals(1, r.getAsJsonObject("summary").getAsJsonObject("union").get("matched_any").getAsInt());
		assertTrue(r.getAsJsonObject("omitted").has("text"));
	}

	/** A shortened suggestion reply: its text and what omitted says about it name a field only when the reply holds all of it. */
	private static void pointsAtWhatIsThere(String label, JsonObject c, boolean allTracks) {
		assertTrue(label, Json.reply(c).length() < Reply.BUDGET);
		String text = c.get("text").getAsString();
		String said = c.getAsJsonObject("omitted").has("text") ? c.getAsJsonObject("omitted").get("text").getAsString() : null;
		if (said != null) {
			assertEquals(label + ": " + text, allTracks, text.contains("tracks에 있습니다"));
			assertEquals(label + ": " + said, allTracks, said.contains("tracks"));
			assertTrue(label + ": " + said, said.contains("detail: true 또는 out_json"));
		}
		assertEquals(label + ": " + text, c.has("suggested_mapping"), text.contains("suggested_mapping"));
		if (!allTracks || !c.has("suggested_mapping")) {
			assertTrue(label + ": " + text, text.contains("detail: true 또는 out_json"));
		}
	}

	@Test
	public void aShortSuggestionReplyPointsOnlyAtWhatItHolds() throws Exception {
		m.ok("project_new", obj("title", "suggestions", "tempo", 120));
		for (int t = 1; t <= MMLScore.MAX_TRACK; t++) {
			m.ok("track_add", obj("name", "s" + t, "program", 0));
			m.ok("score_put_notes", obj("track", t, "part", "melody", "notes", arr(obj("tick", 0, "len", 96, "pitch", 60, "vel", 10))));
		}
		List<String> seen = new ArrayList<>();
		for (int name : new int[] { 6200, 1000, 300, 200, 10 }) { // the longer the names of the reference tracks, the more has to go
			Sequence seq = new Sequence(Sequence.PPQ, 480);
			for (int i = 0; i < 53; i++) {
				Track tr = seq.createTrack();
				tr.add(new MidiEvent(new MetaMessage(3, "n".repeat(name).getBytes(), name), 0));
				tr.add(new MidiEvent(new ShortMessage(ShortMessage.NOTE_ON, 0, 60, 80), 0));
				tr.add(new MidiEvent(new ShortMessage(ShortMessage.NOTE_OFF, 0, 60, 0), 480));
			}
			Path mid = m.tmp.resolve("names" + name + ".mid");
			MidiSystem.write(seq, 1, mid.toFile());
			m.ok("reference_load", obj("path", mid.toString()));
			JsonObject args = obj("from_measure", 1, "to_measure", 1, "pitch_mode", "written");
			JsonObject c = Json.parseStrict(m.text("compare_suggest_mapping", args)).getAsJsonObject();
			int left = c.has("tracks") ? c.getAsJsonArray("tracks").size() : 0;
			seen.add(left == 0 ? "none" : left < MMLScore.MAX_TRACK ? "some" : c.getAsJsonObject("omitted").has("text") ? "all" : "full text");
			pointsAtWhatIsThere("names of " + name, c, left == MMLScore.MAX_TRACK);
		}
		assertEquals(List.of("none", "some", "all", "all", "full text"), seen);
		// a mapping too large to stay, with and without the tracks (one: a short list is never cut, only taken out)
		JsonObject full = m.ok("compare_suggest_mapping", obj("from_measure", 1, "to_measure", 1, "pitch_mode", "written", "tracks", arr(1)));
		for (boolean tracks : new boolean[] { true, false }) {
			JsonObject c = full.deepCopy();
			c.getAsJsonObject("suggested_mapping").addProperty("x", "y".repeat(Reply.BUDGET));
			if (!tracks) {
				c.getAsJsonArray("tracks").forEach(t -> t.getAsJsonObject().addProperty("note", "y".repeat(Reply.BUDGET)));
			}
			c = CompareTools.compactSuggest(c);
			assertTrue(c.getAsJsonObject("omitted").has("suggested_mapping"));
			assertEquals(tracks, c.has("tracks"));
			pointsAtWhatIsThere("no mapping, tracks " + tracks, c, tracks);
		}
	}

	/** A field no step knows does not break the budget either: the largest go first, the totals and the text stay. */
	@Test
	public void theLastStepTakesWhatIsLeft() {
		JsonObject c = obj("summary", obj("melody", obj("matched", 7)), "text", "문단. ".repeat(3000));
		for (int i = 0; i < 5; i++) {
			c.add("field" + i, arr(obj("x", "y".repeat(3000 * (i + 1))), i));
		}
		JsonObject r = CompareTools.compactCompare(c);
		assertTrue(Json.reply(r).length() + " chars", Json.reply(r).length() < Reply.BUDGET);
		assertEquals(obj("melody", obj("matched", 7)), r.get("summary"));
		assertTrue(r.get("text").getAsString().length() >= 3000);
		assertTrue("the smallest one fits", r.has("field0"));
		for (int i = 0; i < 5; i++) {
			assertTrue("field" + i, r.has("field" + i) != r.getAsJsonObject("omitted").has("field" + i));
		}
	}
}
