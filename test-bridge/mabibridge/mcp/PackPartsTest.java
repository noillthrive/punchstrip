package mabibridge.mcp;

import static mabibridge.mcp.McpTestCalls.arr;
import static mabibridge.mcp.McpTestCalls.note;
import static mabibridge.mcp.McpTestCalls.obj;
import static org.junit.Assert.*;

import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

import jp.fourthline.mmlTools.MMLBuilder;
import jp.fourthline.mmlTools.MMLEventList;
import org.junit.Before;
import org.junit.Test;

import com.google.gson.JsonObject;

public class PackPartsTest {
	private McpTestCalls m;

	@Before
	public void setup() throws Exception {
		m = new McpTestCalls("pack", false);
		m.ok("project_new", obj("title", "pack"));
	}

	private void add(int program) {
		m.ok("track_add", obj("name", "line", "program", program));
	}

	private void line(int count, int start) {
		JsonObject[] notes = new JsonObject[count];
		for (int i = 0; i < count; i++) {
			notes[i] = note(start + i * 24, 24, 48 + i % 5, 8 + i % 4);
		}
		m.put(1, "melody", notes);
	}

	private List<String> events() {
		var score = m.state.project().score();
		List<String> result = new ArrayList<>();
		result.add(score.getTempoEventList().toString());
		for (int p = 0; p < 4; p++) {
			for (var n : score.getTrack(0).getMMLEventAtIndex(p).getMMLNoteEventList()) {
				result.add((p == 3 ? "song" : "inst") + "/" + n.getTickOffset() + "/" + n.getTick() + "/"
						+ n.getNote() + "/" + n.getVelocity() + "/" + n.getTuningBase());
			}
		}
		Collections.sort(result);
		return result;
	}

	private JsonObject request() {
		return obj("track", 1, "rank", "Practice", "song_rule", "song_included");
	}

	@Test
	public void suggestionIsReplayableWithExplicitRankAndSongRule() {
		add(21);
		line(72, 0);
		var before = m.state.project().state();
		var notes = events();
		var suggestion = m.ok("score_fit_suggest", request());
		var calls = suggestion.getAsJsonArray("recommended");
		assertEquals(suggestion.toString(), 1, calls.size());
		var call = calls.get(0).getAsJsonObject();
		assertEquals("score_pack_parts", call.get("tool").getAsString());
		var dry = m.ok("score_pack_parts", request());
		assertTrue(dry.get("would_change").getAsBoolean());
		assertFalse(dry.get("changed").getAsBoolean());
		assertTrue(dry.get("snapshot_id").isJsonNull());
		assertArrayEquals(before, m.state.project().state());
		var done = m.ok("score_pack_parts", call.getAsJsonObject("args"));
		assertEquals(dry.get("rank_after"), done.get("rank_after"));
		assertEquals(suggestion.get("recommended_chars"), done.get("chars_after"));
		assertTrue(done.getAsJsonObject("rank_after").get("fits").getAsBoolean());
		assertEquals(done.get("rank_after"), m.ok("score_stats", request()).get("rank_limits"));
		assertEquals(notes, events());
		m.ok("restore", obj("id", done.get("snapshot_id").getAsInt()));
		assertArrayEquals(before, m.state.project().state());
	}

	@Test
	public void reserveAndPartialFitKeepGuitarDoublingHeldNotesSongAndTempos() {
		add(20);
		m.ok("track_set", obj("track", 1, "song_program", 100));
		line(140, 0);
		m.put(1, "chord1", note(0, 24, 48, 8), note(24, 24, 97), note(96, 456, 96), note(552, 24, 51));
		m.put(1, "song", note(0, 384, 60));
		m.ok("project_set_tempos", obj("tempos", arr(obj("tick", 0, "bpm", 100), obj("tick", 384, "bpm", 140))));
		var notes = events();
		var req = request();
		req.addProperty("dry_run", false);
		req.addProperty("reserve_melody", 30);
		var r = m.ok("score_pack_parts", req);
		assertTrue(r.toString(), r.get("changed").getAsBoolean());
		assertTrue(r.get("target_over_by").getAsInt() > 0);
		assertFalse(r.getAsJsonObject("rank_after").get("fits").getAsBoolean());
		assertEquals(notes, events());
		assertEquals(r.get("rank_after"), m.ok("score_stats", request()).get("rank_limits"));
	}

	@Test
	public void reserveCanMoveNotesOnAnAlreadyFittingTrackAndLeavesTuningAlone() {
		m.ok("track_import_mml", obj("mml", "MML@a16&a16&a16&a16;", "program", 0));
		line(44, 96);
		var notes = events();
		var req = request();
		assertFalse(m.ok("score_pack_parts", req).get("would_change").getAsBoolean());
		req.addProperty("reserve_melody", 50);
		req.addProperty("dry_run", false);
		var r = m.ok("score_pack_parts", req);
		assertTrue(r.toString(), r.get("changed").getAsBoolean());
		assertEquals(0, r.get("target_over_by").getAsInt());
		assertTrue(r.getAsJsonObject("chars_after").get("melody").getAsInt() <= 150);
		assertTrue(m.state.project().score().getTrack(0).getMMLEventAtIndex(0).getMMLNoteEventList().get(0).isTuningNote());
		assertEquals(notes, events());
		req.addProperty("reserve_melody", 201);
		m.err("score_pack_parts", req, "BAD_ARGUMENT");
	}

	@Test
	public void percussionStaysAndNoSnapshotForNoChange() {
		add(27);
		line(100, 0);
		var req = request();
		req.addProperty("dry_run", false);
		var before = m.state.project().state();
		var r = m.ok("score_pack_parts", req);
		assertFalse(r.get("changed").getAsBoolean());
		assertTrue(r.get("snapshot_id").isJsonNull());
		assertArrayEquals(before, m.state.project().state());
	}

	@Test
	public void partialPackingNeverSpreadsOverflow() {
		add(21);
		line(140, 0);
		for (int reserve : new int[] {0, 30}) {
			var req = request();
			req.addProperty("reserve_melody", reserve);
			var result = m.ok("score_pack_parts", req);
			var before = result.getAsJsonObject("rank_before");
			var after = result.getAsJsonObject("rank_after");
			assertTrue(result.get("would_change").getAsBoolean());
			for (String key : before.getAsJsonObject("parts").keySet()) {
				int old = before.getAsJsonObject("parts").getAsJsonObject(key).get("over_by").getAsInt();
				int now = after.getAsJsonObject("parts").getAsJsonObject(key).get("over_by").getAsInt();
				assertTrue(key + " overflow " + old + " -> " + now, now <= old);
			}
		}
	}
	private void tempoTrack(int program) throws Exception {
		add(program);
		line(16, 0);
		line(45, 384);
		m.put(1, "chord1", note(96, 192, 60, 12));
		m.ok("project_set_tempos", obj("tempos", arr(obj("tick", 0, "bpm", 120), obj("tick", 192, "bpm", 140))));
		var score = m.state.project().score();
		score.getTrack(0).setOptTempoOnlyMelody(true);
		score.generateAll();
	}

	private int soundingLength(int slot) {
		var text = m.state.project().score().getTrack(0).getMabiMMLArray()[slot];
		return new MMLEventList(text).getMMLNoteEventList().stream()
				.filter(n -> n.getTickOffset() == 96 && n.getVelocity() == 12)
				.findFirst().orElseThrow(() -> new AssertionError(m.state.project().score().getTrack(0).getMabiMML())).getTick();
	}

	@Test
	public void packingPreservesGeneratedTempoTail() throws Exception {
		tempoTrack(21);
		assertEquals(192, soundingLength(1));
		var req = request();
		req.addProperty("dry_run", false);
		var r = m.ok("score_pack_parts", req);
		assertTrue(r.toString(), r.get("changed").getAsBoolean());
		var track = m.state.project().score().getTrack(0);
		int slot = java.util.stream.IntStream.range(0, 3).filter(i -> track.getMMLEventAtIndex(i)
				.getMMLNoteEventList().stream().anyMatch(n -> n.getTickOffset() == 96 && n.getVelocity() == 12))
				.findFirst().orElseThrow();
		assertEquals(track.getMabiMML(), 192, soundingLength(slot));
	}

	@Test
	public void swappedTempoTailWarnsForPianoAndDrums() throws Exception {
		for (int program : new int[] {21, 27}) {
			for (boolean vZero : new boolean[] {false, true}) {
				m.ok("project_new", obj());
				try {
					MMLBuilder.setMMLVZeroTempo(vZero);
					tempoTrack(program);
					assertEquals(192, soundingLength(1));
					var r = m.ok("score_swap_parts", obj("track", 1, "a", "melody", "b", "chord1"));
					assertEquals(96, soundingLength(0));
					assertTrue(r.get("warnings").toString().contains("tempo"));
				} finally {
					MMLBuilder.setMMLVZeroTempo(false);
				}
			}
		}
	}

	@Test
	public void fitWarnsAboutSwapAcrossTempo() throws Exception {
		add(21);
		m.put(1, "melody", note(0, 192, 48), note(192, 192, 50));
		m.put(1, "chord1", note(96, 192, 60, 12));
		m.fill(1, "chord1", 384, 130, new int[] {60, 64, 67});
		m.ok("project_set_tempos", obj("tempos", arr(obj("tick", 0, "bpm", 120), obj("tick", 192, "bpm", 140))));
		var score = m.state.project().score();
		score.getTrack(0).setOptTempoOnlyMelody(true);
		score.generateAll();
		var f = m.ok("score_fit_suggest", request());
		assertEquals("score_swap_parts", f.getAsJsonArray("recommended").get(0).getAsJsonObject().get("tool").getAsString());
		assertTrue(f.get("text").getAsString().contains("tempo"));
	}
	@Test
	public void packBeforeClosingGaps() {
		add(21);
		for (int i = 0; i < 32; i++) m.put(1, "melody", note(i * 96, 84, 60 + i % 3, 12));
		var f = m.ok("score_fit_suggest", request());
		var calls = f.getAsJsonArray("recommended");
		assertEquals(f.get("text").toString(), "score_pack_parts", calls.get(0).getAsJsonObject().get("tool").getAsString());
		assertEquals(1, calls.size());
		replay(f);
	}

	@Test
	public void pitchedGapClosingCanMakeAWholePartSwapFit() {
		add(21);
		// Staggered, overlapping lines have no internal cut. The silent opening pins the block.
		JsonObject[] melody = new JsonObject[42], chord = new JsonObject[42];
		for (int i = 0; i < melody.length; i++) {
			melody[i] = note(i * 96, 84, 60 + i % 3, i == 0 ? 0 : 12);
			chord[i] = note(i * 96 + 48, 96, 48 + i % 3, 8 + i % 4);
		}
		m.put(1, "melody", melody);
		m.put(1, "chord1", chord);
		var f = m.ok("score_fit_suggest", request());
		assertTrue(f.get("text").getAsString(), f.getAsJsonObject("zero_loss").get("fits").getAsBoolean());
		assertFalse(f.get("text").getAsString().contains("tempo_boundary"));
		assertEquals(List.of("score_close_gaps", "score_swap_parts"), replay(f));
	}

	@Test
	public void unisonGapReplay() {
		add(21);
		m.put(1, "melody", note(0, 96, 60), note(102, 96, 62));
		m.put(1, "chord1", note(0, 96, 60), note(108, 84, 64));
		for (int i = 0; i < 15; i++) m.put(1, "chord1", note(204 + i * 96, 84, 64 + i % 3));
		var req = request();
		req.add("parts", arr("melody", "chord1"));
		var f = m.ok("score_fit_suggest", req);
		var step = f.getAsJsonObject("zero_loss").getAsJsonArray("steps").get(0).getAsJsonObject();
		assertEquals(arr("chord1"), step.getAsJsonObject("args").get("parts"));
		replay(f);
		assertEquals(108, m.state.project().score().getTrack(0).getMMLEventAtIndex(1).getMMLNoteEventList().get(0).getTick());
	}

	@Test
	public void replayEveryStepIncludingSecondPackAndTransforms() {
		for (int program : new int[] {21, 27}) {
			m.ok("project_new", obj());
			add(program);
			JsonObject[] notes = new JsonObject[100];
			for (int i = 0; i < notes.length; i++) notes[i] = note(i * 96, 84, 60 + i % 3, 8 + i % 4);
			m.put(1, "chord1", notes);
			var f = m.ok("score_fit_suggest", request());
			var tools = replay(f);
			assertEquals("score_swap_parts", tools.get(0));
			assertTrue(tools.contains("score_transform"));
			assertTrue(f.get("text").getAsString().contains("음 길이"));
			if (program == 21) {
				assertEquals(List.of("score_pack_parts", "score_close_gaps", "score_pack_parts"), tools.subList(1, 4));
			} else {
				assertEquals("score_close_gaps", tools.get(1));
				assertFalse(tools.contains("score_pack_parts"));
			}
		}
	}

	// A part and onset identify a note within each gap or transform call.
	private record Note(int pitch, int velocity, int length) {}

	private java.util.Map<String, Note> byOnset() {
		var map = new java.util.HashMap<String, Note>();
		var track = m.state.project().score().getTrack(0);
		for (int p = 0; p < 4; p++) {
			for (var n : track.getMMLEventAtIndex(p).getMMLNoteEventList()) {
				assertNull(map.put(p + "/" + n.getTickOffset(), new Note(n.getNote(), n.getVelocity(), n.getTick())));
			}
		}
		return map;
	}

	private List<String> replay(JsonObject f) {
		var tools = new ArrayList<String>();
		var steps = f.getAsJsonObject("zero_loss").getAsJsonArray("steps");
		var plan = steps.isEmpty() ? f.get("plan") : f.get("plan_after_zero_loss");
		for (var entry : f.getAsJsonArray("recommended")) {
			var call = entry.getAsJsonObject();
			String tool = call.get("tool").getAsString();
			int i = tools.size();
			var step = (i < steps.size() ? steps.get(i) :
					plan.getAsJsonObject().getAsJsonArray("steps").get(i - steps.size())).getAsJsonObject();
			var notes = events();
			var before = byOnset();
			m.ok(tool, call.getAsJsonObject("args"));
			assertEquals(tool, step.get("chars"), m.ok("score_stats", request()).get("chars"));
			if (tool.equals("score_swap_parts") || tool.equals("score_pack_parts")) {
				assertEquals(notes, events());
			} else {
				var after = byOnset();
				boolean gaps = tool.equals("score_close_gaps");
				assertTrue(before.keySet().containsAll(after.keySet()));
				if (gaps) assertEquals(before.size(), after.size());
				int changed = 0;
				for (var e : before.entrySet()) {
					var n = after.get(e.getKey());
					if (!e.getValue().equals(n)) changed++;
					if (n != null) assertEquals(e.getValue().pitch(), n.pitch());
					if (gaps) assertEquals(e.getValue().velocity(), n.velocity());
				}
				assertEquals(tool, step.get(gaps ? "notes_changed" : "notes_affected").getAsInt(), changed);
			}
			tools.add(tool);
		}
		assertEquals(f.get("recommended_chars"), m.ok("score_stats", request()).get("chars"));
		return tools;
	}
}
