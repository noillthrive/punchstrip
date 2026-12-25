package mabibridge.mcp;

import static mabibridge.mcp.McpTestCalls.arr;
import static mabibridge.mcp.McpTestCalls.note;
import static mabibridge.mcp.McpTestCalls.obj;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;

import org.junit.Before;
import org.junit.Test;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;

import mabibridge.compare.CompareHookImpl;
import mabibridge.engine.BridgeEngine;
import mabibridge.engine.PathGuard;

/** score_diff: every difference in its class and nothing else; what is not a note is reported and nothing is shifted to fit. */
public class ScoreDiffToolsTest {

	private McpTestCalls m;
	private int files;

	@Before
	public void setUp() throws Exception {
		m = new McpTestCalls("scorediff", false);
	}

	/** Two tracks, seven notes; saved, and still open. */
	private Path score() {
		m.ok("project_new", obj("title", "one", "tempo", 120));
		m.ok("track_add", obj("name", "lead", "program", 0));
		m.ok("track_add", obj("name", "bass", "program", 0));
		m.put(1, "melody", note(0, 96, 60, 12), note(96, 96, 62, 12), note(192, 96, 64, 12), note(384, 96, 65, 12), note(480, 96, 67, 12));
		m.put(1, "chord1", note(0, 192, 48, 9));
		m.put(2, "melody", note(0, 384, 36, 10));
		return save();
	}

	private Path save() {
		Path p = m.tmp.resolve("v" + files++ + ".mmi");
		m.ok("project_save_as", obj("path", p.toString()));
		return p;
	}

	private void edit(int track, String part, Object... edits) {
		m.ok("score_edit_notes", obj("track", track, "part", part, "edits", arr(edits)));
	}

	private JsonObject diff(Path first, Path second) {
		return m.ok("score_diff", obj("first", first.toString(), "second", second.toString()));
	}

	private static void counts(JsonObject r, int same, int onlyFirst, int onlySecond, int changed, int length, int velocity, int pitch) {
		assertEquals(obj("same", same, "only_first", onlyFirst, "only_second", onlySecond, "changed", changed, "length", length, "velocity",
				velocity, "pitch", pitch), r.get("counts"));
		assertEquals(onlyFirst, r.getAsJsonArray("only_first").size());
		assertEquals(onlySecond, r.getAsJsonArray("only_second").size());
		assertEquals(changed, r.getAsJsonArray("changed").size());
		assertEquals(pitch, r.getAsJsonArray("pitch").size());
	}

	private static List<String> what(JsonObject r) {
		return r.getAsJsonArray("score_differences").asList().stream().map(JsonElement::getAsJsonObject).map(d -> d.get("what").getAsString()
				+ (d.has("track") && !d.get("track").isJsonNull() ? " " + d.get("track") : "")).toList();
	}

	private static JsonObject difference(JsonObject r, String what) {
		for (JsonElement e : r.getAsJsonArray("score_differences")) {
			if (e.getAsJsonObject().get("what").getAsString().equals(what)) {
				return e.getAsJsonObject();
			}
		}
		throw new AssertionError(what + " in " + r);
	}

	@Test
	public void everyDifferenceIsInItsClassAndNothingElse() {
		Path a = score();
		m.put(2, "chord1", note(768, 96, 40, 10)); // added
		edit(1, "melody", obj("pos", "1:2:0", "delete", true), obj("pos", "1:3:0", "set", obj("pitch", "F4")), obj("pos", "2:1:0", "set",
				obj("vel", 15)), obj("pos", "2:2:0", "set", obj("len", 48)));
		Path b = save();
		JsonObject r = diff(a, b);
		assertFalse(r.get("identical").getAsBoolean());
		counts(r, 3, 1, 1, 2, 1, 1, 1);
		assertEquals(0, r.getAsJsonArray("score_differences").size());
		JsonObject c = Json.parseStrict(m.text("score_diff", obj("first", a.toString(), "second", b.toString()))).getAsJsonObject();
		assertEquals(arr("트랙 1 melody 1:2:0 D4 96 v12"), c.get("only_first"));
		assertEquals(arr("트랙 2 chord1 3:1:0 E2 96 v10"), c.get("only_second"));
		assertEquals(2, c.getAsJsonArray("changed").size());
		assertTrue(c.toString(), c.getAsJsonArray("changed").get(0).getAsString().startsWith("트랙 1 melody 2:1:0 F4"));
		assertTrue(c.toString(), c.getAsJsonArray("changed").get(1).getAsString().startsWith("트랙 1 melody 2:2:0 G4"));
		assertTrue(c.toString(), c.getAsJsonArray("pitch").get(0).getAsString().startsWith("트랙 1 melody 1:3:0 E4"));
		// the other way round the sides change places
		counts(diff(b, a), 3, 1, 1, 2, 1, 1, 1);
		assertEquals("chord1", diff(b, a).getAsJsonArray("only_first").get(0).getAsJsonObject().get("part").getAsString());
	}

	@Test
	public void identicalScoresHaveNoDifference() {
		Path a = score();
		JsonObject r = diff(a, a);
		assertTrue(r.get("identical").getAsBoolean());
		counts(r, 7, 0, 0, 0, 0, 0, 0);
		// without second: the open score, saved or not; it is left as it is
		String before = new String(m.state.project().state(), StandardCharsets.UTF_8) + m.ok("project_info", obj());
		assertTrue(m.ok("score_diff", obj("first", a.toString())).get("identical").getAsBoolean());
		assertEquals(before, new String(m.state.project().state(), StandardCharsets.UTF_8) + m.ok("project_info", obj()));
		edit(2, "melody", obj("pos", "1:1:0", "set", obj("vel", 11)));
		r = m.ok("score_diff", obj("first", a.toString()));
		counts(r, 6, 0, 0, 1, 0, 1, 0);
	}

	/** A snapshot is a version too. */
	@Test
	public void aSnapshotFileShowsWhatAnEditDid() {
		score();
		JsonObject e = m.ok("score_edit_notes", obj("track", 1, "part", "chord1", "edits", arr(obj("pos", "1:1:0", "set", obj("len", 96)))));
		counts(m.ok("score_diff", obj("first", e.getAsJsonObject("snapshot").get("path").getAsString())), 6, 0, 0, 1, 1, 0, 0);
	}

	@Test
	public void aDifferentTrackCountIsReported() {
		Path a = score();
		m.ok("track_add", obj("name", "third", "program", 0));
		m.put(3, "melody", note(0, 96, 72), note(96, 96, 74));
		JsonObject r = diff(a, save());
		assertFalse(r.get("identical").getAsBoolean());
		counts(r, 7, 0, 0, 0, 0, 0, 0);
		assertEquals(List.of("track_count"), what(r));
		assertEquals(2, difference(r, "track_count").get("first").getAsInt());
		assertEquals(3, difference(r, "track_count").get("second").getAsInt());
		JsonObject t = r.getAsJsonArray("unmatched_tracks").get(0).getAsJsonObject();
		assertEquals(obj("track", 3, "only_in", "second", "name", "third", "notes", 2), t);
	}

	@Test
	public void tempoTimeSignatureAndTrackSettingsAreReported() {
		Path a = score();
		m.ok("project_set_tempos", obj("tempos", arr(obj("tick", 0, "bpm", 120), obj("tick", 384, "bpm", 90))));
		m.ok("track_set", obj("track", 2, "name", "low", "panpot", 30));
		JsonObject r = diff(a, save());
		counts(r, 7, 0, 0, 0, 0, 0, 0);
		assertEquals(List.of("tempo", "name 2", "panpot 2"), what(r));
		assertEquals(arr("2:1:0 t90"), difference(r, "tempo").get("second"));
		m.ok("project_open", obj("path", a.toString()));
		m.ok("project_set_time_signatures", obj("time_signatures", arr(obj("measure", 1, "signature", "3/4"))));
		r = diff(a, save());
		counts(r, 7, 0, 0, 0, 0, 0, 0);
		assertEquals(List.of("time_signature"), what(r));
	}

	/** Tempo and time signature changes are compared by tick; the bar numbers of two meters say nothing about each other. */
	@Test
	public void theSameTickInAnotherMeterIsTheSameTempoChange() {
		score();
		m.ok("project_set_tempos", obj("tempos", arr(obj("tick", 0, "bpm", 120), obj("tick", 384, "bpm", 90))));
		Path a = save();
		m.ok("project_set_time_signatures", obj("time_signatures", arr(obj("measure", 1, "signature", "3/4"))));
		assertEquals(List.of("time_signature"), what(diff(a, save()))); // 2:1:0 and 2:2:0, both tick 384
		m.ok("project_set_tempos", obj("tempos", arr(obj("tick", 0, "bpm", 120), obj("tick", 288, "bpm", 90))));
		JsonObject r = diff(a, save()); // 2:1:0 in both, tick 384 and tick 288
		assertEquals(List.of("tempo", "time_signature"), what(r));
		assertEquals(arr("2:1:0(384틱) t90"), difference(r, "tempo").get("first"));
		assertEquals(arr("2:1:0(288틱) t90"), difference(r, "tempo").get("second"));
	}

	@Test
	public void aTimeSignatureChangeAtAnotherTickIsListed() {
		score();
		m.ok("project_set_time_signatures", obj("time_signatures", arr(obj("measure", 1, "signature", "4/4"), obj("measure", 3, "signature",
				"2/4"))));
		Path a = save();
		m.ok("project_set_time_signatures", obj("time_signatures", arr(obj("measure", 1, "signature", "3/4"), obj("measure", 3, "signature",
				"2/4"))));
		JsonObject d = difference(diff(a, save()), "time_signature");
		assertEquals(arr("1:1:0(0틱) 4/4", "3:1:0(768틱) 2/4"), d.get("first"));
		assertEquals(arr("1:1:0(0틱) 3/4", "3:1:0(576틱) 2/4"), d.get("second"));
	}

	@Test
	public void aLeadInIsReportedAndNotShiftedAway() {
		Path a = score();
		m.ok("score_finalize", obj());
		JsonObject r = diff(a, save());
		assertTrue(what(r).toString(), what(r).contains("lead_in"));
		JsonObject d = difference(r, "lead_in");
		assertTrue(d.toString(), d.get("note").getAsString().contains("-384틱") && d.get("note").getAsString().contains("7개"));
		assertTrue(r.toString(), r.getAsJsonObject("counts").get("same").getAsInt() < 7);
		// a removed opening note is a removed note and no lead-in
		m.ok("project_open", obj("path", a.toString()));
		for (Object[] x : new Object[][] { { 1, "melody" }, { 1, "chord1" }, { 2, "melody" } }) {
			m.ok("score_delete_notes", obj("track", x[0], "part", x[1], "from_measure", 1, "to_measure", 1));
		}
		r = diff(a, save());
		assertEquals(List.of(), what(r));
		counts(r, 2, 5, 0, 0, 0, 0, 0);
	}

	@Test
	public void longListsAreCappedAndTheFileHasAll() throws Exception {
		m.ok("project_new", obj("title", "long", "tempo", 120));
		m.ok("track_add", obj("name", "lute", "program", 0));
		Path empty = save();
		JsonObject[] l = new JsonObject[100];
		for (int i = 0; i < l.length; i++) {
			l[i] = note(i * 48L, 48, 60 + i % 5);
		}
		m.put(1, "melody", l);
		Path out = m.tmp.resolve("diff.json");
		JsonObject r = m.ok("score_diff", obj("first", empty.toString(), "out_json", out.toString(), "detail", false));
		assertEquals(100, r.getAsJsonObject("counts").get("only_second").getAsInt());
		assertEquals(NoteEditTools.DIFF_LIST, r.getAsJsonArray("only_second").size());
		assertTrue(r.toString(), r.getAsJsonObject("omitted").has("only_second"));
		assertEquals(100, Json.parseStrict(Files.readString(out)).getAsJsonObject().getAsJsonArray("only_second").size());
	}

	@Test
	public void badFilesAndPathsAreRefusedWithTheUsualCodes() throws Exception {
		Path a = score();
		m.err("score_diff", obj(), "BAD_ARGUMENT");
		m.err("score_diff", obj("first", m.tmp.resolve("none.mmi").toString()), openError(m.tmp.resolve("none.mmi")));
		Path bad = Files.writeString(m.tmp.resolve("bad.mmi"), "not a score");
		m.err("score_diff", obj("first", a.toString(), "second", bad.toString()), openError(bad));
		if (PathGuardToolsTest.WINDOWS) {
			m.err("score_diff", obj("first", "\\\\attacker.invalid\\share\\a.mmi"), PathGuard.NETWORK_PATH);
			m.err("score_diff", obj("first", a.toString(), "second", "\\\\attacker.invalid\\share\\a.mmi"), PathGuard.NETWORK_PATH);
		}
		// nothing is written into a protected folder; reading a score there is fine
		Path prot = Files.createDirectories(m.tmp.resolve("protected"));
		Path kept = Files.copy(a, prot.resolve("kept.mmi"));
		BridgeEngine engine = new BridgeEngine(BridgeEngine.Config.defaults().withSnapshots(m.tmp.resolve("snapshots2"))
				.withDls(List.of(m.tmp.resolve("none.dls"))).withProtected(List.of(prot)));
		McpTestCalls g = new McpTestCalls(new ServerState(engine, new CompareHookImpl(engine)), m.tmp);
		assertTrue(g.ok("score_diff", obj("first", kept.toString(), "second", a.toString())).get("identical").getAsBoolean());
		g.err("score_diff", obj("first", kept.toString(), "second", a.toString(), "out_json", prot.resolve("d.json").toString()),
				"PROTECTED_PATH");
		assertFalse(Files.exists(prot.resolve("d.json")));
		// no second and no open score
		g.err("score_diff", obj("first", a.toString()), "NO_PROJECT");
	}

	/** What project_open says about the same file. */
	private String openError(Path p) {
		Object[] r = m.call("project_open", obj("path", p.toString()));
		return ((JsonObject) r[1]).get("error").getAsString();
	}
}
