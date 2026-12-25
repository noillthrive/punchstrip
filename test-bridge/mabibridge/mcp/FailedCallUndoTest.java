package mabibridge.mcp;

import static mabibridge.mcp.McpTestCalls.arr;
import static mabibridge.mcp.McpTestCalls.note;
import static mabibridge.mcp.McpTestCalls.obj;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNotEquals;
import static org.junit.Assert.assertSame;
import static org.junit.Assert.assertTrue;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.nio.charset.StandardCharsets;
import java.util.List;
import java.util.Map;

import org.junit.Before;
import org.junit.Test;

import com.google.gson.JsonObject;

import mabibridge.engine.EngineException;
import mabibridge.engine.Project;

/**
 * The server's net under the argument checks: a tool that fails halfway, for a reason no check foresees, leaves the open
 * project, its dirty flag, the song rules, the mapping and the snapshot list as they were ({@link McpServer#callTool}).
 */
public class FailedCallUndoTest {

	private McpTestCalls m;
	private McpServer server;

	@Before
	public void open() throws Exception {
		m = new McpTestCalls("undo", false);
		server = new McpServer(m.state, m.tools, new ByteArrayInputStream(new byte[0]), new ByteArrayOutputStream(), "t");
		m.ok("project_new", obj("title", "t", "tempo", 100));
		m.ok("track_add", obj("name", "one", "program", 0));
		m.ok("track_add", obj("name", "two", "program", 0));
		// measure 1: a triplet note that ends 128 ticks in; measure 3: a note 132 ticks in (a rest of 4 ticks cannot be written)
		m.ok("score_put_notes", obj("track", 1, "part", "melody", "notes", arr(note(64, 64, 60), note(900, 60, 62))));
		m.ok("score_put_notes", obj("track", 2, "part", "melody", "notes", arr(note(0, 96, 67))));
		m.state.setMapping(Map.of(1, new MappingEntry(List.of(1), null, null, null, null)));
		m.ok("snapshot", obj("label", "earlier"));
		m.ok("project_save_as", obj("path", m.tmp.resolve("saved.mmi").toString()));
		assertFalse(m.state.project().dirty());
	}

	private String state() {
		Project p = m.state.project();
		return "dirty " + p.dirty() + " source " + p.source() + " rules " + p.songRule() + " " + p.ruleOf(1) + "\n"
				+ m.state.mappingJson() + "\n" + m.state.engine().snapshots().list() + "\n"
				+ new String(p.state(), StandardCharsets.UTF_8);
	}

	/** Everything a tool can do before it fails. */
	private void work(boolean newProject) {
		m.ok("score_put_notes", obj("track", 1, "part", "chord1", "notes", arr(note(0, 96, 48))));
		m.ok("track_set", obj("track", 1, "name", "changed", "song_rule", "song_included"));
		m.ok("snapshot", obj("label", "of the failed call"));
		m.ok("track_delete", obj("track", 2));
		m.state.setMapping(Map.of());
		if (newProject) {
			m.ok("project_new", obj("title", "another"));
		}
	}

	private JsonObject run(ToolRegistry.Handler h) {
		JsonObject r = server.callTool(new ToolRegistry.Tool("t", "t", ToolRegistry.noArgs(), h), new JsonObject());
		assertTrue(String.valueOf(r), r.get("isError").getAsBoolean());
		return Json.parseStrict(r.getAsJsonArray("content").get(0).getAsJsonObject().get("text").getAsString()).getAsJsonObject();
	}

	@Test
	public void whateverAToolThrowsTheScoreIsAsBefore() {
		Throwable[] all = { new EngineException(EngineException.MML_GENERATE_FAILED, "x"), new IllegalArgumentException("x"),
				new IllegalStateException("x"), new java.io.IOException("x"), new OutOfMemoryError("x"), new StackOverflowError() };
		int n = 0;
		for (Throwable t : all) {
			for (boolean newProject : new boolean[] { false, true }) {
				String before = state();
				Project open = m.state.project();
				run((s, a) -> {
					work(newProject);
					assertNotEquals(before, state());
					if (t instanceof Error e) {
						throw e;
					}
					throw (Exception) t;
				});
				assertEquals(t + ", new project " + newProject, before, state());
				assertSame(open, m.state.project());
				assertEquals("counted", ++n, server.undone);
			}
		}
		m.ok("score_put_notes", obj("track", 2, "part", "melody", "notes", arr(note(96, 96, 65)))); // and it goes on working
	}

	/** out_json could not be written after the work was done: the reply says "applied", so the change stays. */
	@Test
	public void aChangeReportedAsAppliedStays() {
		String before = state();
		JsonObject r = run((s, a) -> {
			work(false);
			throw new EngineException(EngineException.IO_ERROR, "x", Map.of("applied", true));
		});
		assertTrue(r.getAsJsonObject("details").get("applied").getAsBoolean());
		assertNotEquals(before, state());
		assertEquals(1, m.state.project().trackCount());
		assertEquals(0, server.undone);
	}

	/** A real one: the copied note leaves a rest that MML cannot write. No automatic snapshot was taken for it. */
	@Test
	public void aCopyThatCannotBeWrittenAsMml() {
		int snapshots = m.state.engine().snapshots().size();
		for (boolean dry : new boolean[] { false, true }) {
			String before = state();
			JsonObject args = obj("from_measure", 1, "to_measure", 1, "dest_measure", 3, "tracks", arr(1), "mode", "merge", "dry_run", dry);
			JsonObject r = server.callTool(m.tools.get("score_copy_range"), args);
			String text = r.getAsJsonArray("content").get(0).getAsJsonObject().get("text").getAsString();
			assertTrue(text, r.get("isError").getAsBoolean());
			assertTrue(text, text.contains("MML_GENERATE_FAILED"));
			assertEquals("dry_run " + dry, before, state());
		}
		assertEquals("the call itself left nothing to take back", 0, server.undone);
		assertEquals(snapshots, m.state.engine().snapshots().size());
	}

	/** The net is not what makes a bad argument harmless. */
	@Test
	public void aBadArgumentHasNothingToUndo() {
		for (JsonObject args : List.of(obj("track", 1, "part", "chord1", "notes", arr(note(0, 96, 48)), "rank", "S"),
				obj("track", 1, "part", "chord1", "notes", arr(note(0, 96, 48)), "song_rule", "included"))) {
			assertTrue(server.callTool(m.tools.get("score_put_notes"), args).get("isError").getAsBoolean());
		}
		assertEquals(0, server.undone);
	}

	/** Before any project is open: a failed project_new leaves none open. */
	@Test
	public void withNoProjectOpen() throws Exception {
		m = new McpTestCalls("undo", false);
		server = new McpServer(m.state, m.tools, new ByteArrayInputStream(new byte[0]), new ByteArrayOutputStream(), "t");
		run((s, a) -> {
			m.ok("project_new", obj("title", "x"));
			throw new IllegalStateException("x");
		});
		m.err("project_info", new JsonObject(), "NO_PROJECT");
		assertEquals(0, m.state.engine().snapshots().list().size());
	}
}
