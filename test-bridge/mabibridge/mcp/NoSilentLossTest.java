package mabibridge.mcp;

import static mabibridge.mcp.McpTestCalls.arr;
import static mabibridge.mcp.McpTestCalls.note;
import static mabibridge.mcp.McpTestCalls.obj;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.Set;
import java.util.TreeSet;
import java.util.stream.Stream;

import org.junit.Before;
import org.junit.Test;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;

import mabibridge.engine.BridgeEngine;

/** What a tool does beside its task, or no longer knows, is said in its reply: snapshot files, a restart, a second kind of clash. */
public class NoSilentLossTest {

	private McpTestCalls m;
	private Path mmlFile;

	@Before
	public void setUp() throws Exception {
		m = new McpTestCalls("no-silent-loss", false);
		mmlFile = Files.writeString(m.tmp.resolve("in.txt"), "MML@cdef,,;");
	}

	private void score() {
		m.ok("project_new", obj("title", "t", "tempo", 120));
		for (String n : new String[] { "one", "two", "three" }) {
			m.ok("track_add", obj("name", n, "program", 0));
		}
		m.put(1, "melody", note(0, 96, 60, 12), note(384, 90, 62, 12), note(768, 96, 64, 12));
		m.put(1, "chord1", note(0, 96, 55, 10));
		m.put(2, "melody", note(0, 96, 67, 12), note(1536, 96, 69, 12));
		m.put(3, "melody", note(0, 96, 48, 12));
	}

	/** Calls that change the score, with and without a snapshot of their own. */
	private List<Object[]> calls() {
		List<Object[]> l = new ArrayList<>();
		l.add(new Object[] { "score_put_notes", obj("track", 2, "part", "melody", "notes", arr(note(768, 96, 60))) });
		l.add(new Object[] { "score_delete_notes", obj("track", 1, "part", "melody", "ticks", arr(768)) });
		l.add(new Object[] { "score_replace_range", obj("track", 1, "from_measure", 2, "to_measure", 2, "parts", obj("melody", arr(note(384, 48, 60)))) });
		l.add(new Object[] { "score_edit_notes", obj("track", 1, "part", "melody", "edits", arr(obj("pos", "3:1:0", "set", obj("vel", 9)))) });
		l.add(new Object[] { "score_transform", obj("track", 1, "op", "velocity_offset", "params", obj("delta", -1)) });
		l.add(new Object[] { "score_copy_range", obj("from_measure", 1, "to_measure", 1, "dest_measure", 6) });
		l.add(new Object[] { "score_swap_parts", obj("track", 1, "a", "melody", "b", "chord1") });
		l.add(new Object[] { "score_close_gaps", obj("track", 1) });
		l.add(new Object[] { "score_pack_parts", obj("track", 1, "dry_run", false) });
		l.add(new Object[] { "score_merge_tracks", obj("tracks", arr(2, 3)) });
		l.add(new Object[] { "score_finalize", obj() });
		l.add(new Object[] { "track_import_mml", obj("mml", "MML@cdef,,;", "program", 0) });
		l.add(new Object[] { "track_import_mml", obj("in_mml", mmlFile.toString(), "program", 0) }); // answers more shortly
		l.add(new Object[] { "track_delete", obj("track", 2) });
		l.add(new Object[] { "snapshot", obj("label", "mine") });
		return l;
	}

	private List<JsonObject> snapshots() {
		List<JsonObject> l = new ArrayList<>();
		for (JsonElement e : m.ok("snapshot_list", obj()).getAsJsonArray("snapshots")) {
			l.add(e.getAsJsonObject());
		}
		return l;
	}

	@Test
	public void aReplyNamesTheFileOfTheSnapshotItsCallTook() {
		Set<String> took = new TreeSet<>();
		for (Object[] c : calls()) {
			for (boolean full : new boolean[] { false, true }) {
				score();
				int before = snapshots().size();
				JsonObject args = (JsonObject) c[1];
				String reply = full ? m.ok((String) c[0], args).toString() : m.text((String) c[0], args);
				List<JsonObject> now = snapshots();
				if (now.size() == before) {
					assertFalse(c[0] + reply, reply.contains("snapshot_path"));
					continue;
				}
				took.add((String) c[0]);
				assertTrue(c[0] + " says that it takes one", m.tools.get((String) c[0]).description().contains("스냅샷") || c[0].equals("snapshot"));
				String path = now.get(now.size() - 1).get("path").getAsString();
				assertTrue(Files.isRegularFile(Path.of(path)));
				JsonObject r = Json.parseStrict(reply).getAsJsonObject();
				String named = r.has("snapshot_path") ? r.get("snapshot_path").getAsString()
						: r.has("snapshot") && r.get("snapshot").isJsonObject() ? r.getAsJsonObject("snapshot").get("path").getAsString()
								: r.has("path") ? r.get("path").getAsString() : null;
				assertEquals(c[0] + (full ? " (detail) " : " ") + reply, path, named);
			}
		}
		assertEquals("the small edits take none", List.of("score_copy_range", "score_edit_notes", "score_finalize", "score_merge_tracks",
				"score_transform", "snapshot", "track_delete", "track_import_mml"), new ArrayList<>(took));
	}

	@Test
	public void afterARestartTheMessageSaysWhatHappenedAndWhatToCall() throws Exception {
		score();
		m.ok("snapshot", obj());
		Path dir = m.state.engine().snapshots().dir();
		BridgeEngine.Config cfg = BridgeEngine.Config.defaults().withDls(List.of(m.tmp.resolve("none.dls")));
		McpTestCalls again = new McpTestCalls(new ServerState(new BridgeEngine(cfg.withSnapshots(dir)), null), m.tmp);
		for (String tool : new String[] { "project_info", "track_list", "score_stats", "project_save_as" }) {
			String s = again.err(tool, tool.equals("project_save_as") ? obj("path", m.tmp.resolve("x.mmi").toString()) : obj(), "NO_PROJECT")
					.get("message").getAsString();
			for (String part : new String[] { "다시 시작", "project_open", "project_new", dir.toString() }) {
				assertTrue(tool + ": " + s, s.contains(part));
			}
		}
		// the file it points at opens, and holds the score
		Path newest;
		try (Stream<Path> f = Files.list(dir)) {
			newest = f.max(java.util.Comparator.comparing(p -> p.getFileName().toString())).orElseThrow();
		}
		assertEquals(3, again.ok("project_open", obj("path", newest.toString())).getAsJsonArray("tracks").size());
		String s = again.err("restore", obj("id", 7), "NO_SNAPSHOT").get("message").getAsString();
		assertTrue(s, s.contains("다시 시작") && s.contains(dir.toString()));
		s = again.err("reference_info", obj(), "NO_REFERENCE").get("message").getAsString();
		assertTrue(s, s.contains("다시 시작") && s.contains("reference_load"));

		// nothing was ever written: no folder to point at
		McpTestCalls fresh = new McpTestCalls(new ServerState(new BridgeEngine(cfg.withSnapshots(m.tmp.resolve("not-there"))), null), m.tmp);
		s = fresh.err("project_info", obj(), "NO_PROJECT").get("message").getAsString();
		assertFalse(s, s.contains("not-there"));
	}

	/** {@code first} clashes of one kind, then {@code second} of the other, and what score_stats shows of them. */
	private JsonArray examples(boolean sameFirst, int first, int second) {
		m.ok("project_new", obj("title", "t", "tempo", 120));
		m.ok("track_add", obj("name", "one", "program", 0));
		JsonArray a = new JsonArray();
		JsonArray b = new JsonArray();
		for (int i = 0; i < first + second; i++) {
			boolean same = (i < first) == sameFirst;
			a.add(note(i * 96L, 48, 60 + i % 2));
			b.add(note(i * 96L + (same ? 0 : 24), 48, 60 + i % 2));
		}
		m.ok("score_put_notes", obj("track", 1, "part", "melody", "notes", a));
		m.ok("score_put_notes", obj("track", 1, "part", "chord1", "notes", b));
		JsonObject w = m.ok("score_stats", obj("track", 1)).getAsJsonArray("warnings").get(0).getAsJsonObject();
		assertEquals("unison_clash", w.get("code").getAsString());
		assertEquals(first + second, w.get("count").getAsInt());
		return w.getAsJsonArray("examples");
	}

	private static List<String> values(JsonArray a, String key) {
		List<String> l = new ArrayList<>();
		a.forEach(e -> l.add(e.getAsJsonObject().get(key).getAsString()));
		return l;
	}

	@Test
	public void statsShowsAnExampleOfEveryKindOfClash() {
		for (boolean sameFirst : new boolean[] { true, false }) {
			String one = sameFirst ? "same_start" : "retrigger";
			String other = sameFirst ? "retrigger" : "same_start";
			JsonArray e = examples(sameFirst, 14, 3);
			List<String> types = values(e, "type");
			assertEquals("the cap stays", 10, types.size());
			assertEquals(types.toString(), List.of(one, other), types.stream().distinct().toList());
			assertEquals(types.toString(), 9, types.indexOf(other));
			assertEquals("the first of its kind", 14 * 96 + (sameFirst ? 24 : 0), e.get(9).getAsJsonObject().get("tick").getAsInt());
			// where both kinds are among the first ten, or there is only one kind, the list is the first ten
			assertEquals(List.of(one, other), values(examples(sameFirst, 9, 8), "type").stream().distinct().toList());
			assertEquals(List.of(one), values(examples(sameFirst, 12, 0), "type").stream().distinct().toList());
			assertEquals(3, examples(sameFirst, 2, 1).size());
		}
	}
}
