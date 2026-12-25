package mabibridge.mcp;

import static mabibridge.mcp.McpTestCalls.arr;
import static mabibridge.mcp.McpTestCalls.note;
import static mabibridge.mcp.McpTestCalls.obj;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.regex.Pattern;

import javax.sound.midi.MidiEvent;
import javax.sound.midi.MidiSystem;
import javax.sound.midi.Sequence;
import javax.sound.midi.ShortMessage;
import javax.sound.midi.Track;

import org.junit.Before;
import org.junit.Test;

import com.google.gson.JsonObject;

import mabibridge.compare.CompareHookImpl;
import mabibridge.engine.BridgeEngine;
import mabibridge.engine.NoteSpec;
import mabibridge.engine.Project;

/** compare_summary of the editing tools: a dry run compares like the real call, and no text promises something for later. */
public class EditReplyNoteTest {

	/** Wording of an unfinished tool ("to be implemented", "not yet connected"). */
	private static final Pattern LEFTOVER = Pattern.compile("구현 예정|구현할 예정|미구현|아직 구현|아직 연결|미연결|not implemented|TODO");

	private McpTestCalls m;
	private Path tmp;

	@Before
	public void setUp() throws Exception {
		Path base = Path.of(System.getProperty("java.io.tmpdir"));
		Files.createDirectories(base);
		tmp = Files.createTempDirectory(base, "editnote-");
		m = new McpTestCalls(state(true), tmp);
		start();
	}

	private ServerState state(boolean withCompare) {
		BridgeEngine engine = new BridgeEngine(BridgeEngine.Config.defaults().withSnapshots(tmp.resolve("snapshots"))
				.withDls(List.of(tmp.resolve("none.dls"))));
		return new ServerState(engine, withCompare ? new CompareHookImpl(engine) : null);
	}

	private void start() {
		m.ok("project_new", obj("title", "t", "tempo", 120));
		m.ok("track_add", obj("name", "one", "program", 0));
		m.put(1, "melody", note(0, 96, 60));
	}

	private void reference() throws Exception {
		Sequence seq = new Sequence(Sequence.PPQ, 96);
		Track t = seq.createTrack();
		for (int i = 0; i < 4; i++) {
			t.add(new MidiEvent(new ShortMessage(ShortMessage.NOTE_ON, 0, 60 + i, 100), i * 96));
			t.add(new MidiEvent(new ShortMessage(ShortMessage.NOTE_OFF, 0, 60 + i, 0), i * 96 + 96));
		}
		Path mid = tmp.resolve("ref.mid");
		MidiSystem.write(seq, 1, mid.toFile());
		m.ok("reference_load", obj("path", mid.toString()));
	}

	/** The same call dry and real: same summary, same note. Returns the dry reply. */
	private JsonObject sameSummary() {
		JsonObject a = obj("track", 1, "part", "melody", "notes", arr(note(96, 96, 61), note(192, 96, 70)));
		JsonObject dryArgs = a.deepCopy();
		dryArgs.addProperty("dry_run", true);
		JsonObject dry = m.ok("score_put_notes", dryArgs);
		JsonObject real = m.ok("score_put_notes", a);
		assertEquals(real.get("compare_summary"), dry.get("compare_summary"));
		assertEquals(real.get("compare_summary_note"), dry.get("compare_summary_note"));
		m.ok("score_delete_notes", obj("track", 1, "part", "melody", "ticks", arr(96, 192)));
		return dry;
	}

	@Test
	public void aDryRunComparesLikeTheRealCall() throws Exception {
		assertEquals(ServerState.NOTE_NO_REFERENCE, sameSummary().get("compare_summary_note").getAsString());
		reference();
		assertEquals(ServerState.NOTE_NO_MAPPING, sameSummary().get("compare_summary_note").getAsString());
		m.ok("compare_set_mapping", obj("mapping", obj("1", obj("melody_from", arr(1)))));
		JsonObject dry = sameSummary();
		assertTrue(dry.get("compare_summary_note").isJsonNull());
		JsonObject c = dry.getAsJsonObject("compare_summary").getAsJsonObject("summary").getAsJsonObject("melody");
		assertEquals("the notes put for the trial are compared", 2, c.get("matched").getAsInt());
		assertEquals(1, c.get("wrong").getAsInt());
	}

	private static void clean(String where, String text) {
		assertFalse(where + ": " + text, LEFTOVER.matcher(text).find());
	}

	@Test
	public void noReplyPromisesSomethingForLater() {
		for (ToolRegistry.Tool t : m.tools.tools()) {
			clean(t.name(), t.description() + t.inputSchema());
		}
		for (boolean compare : new boolean[] { true, false }) {
			m = new McpTestCalls(state(compare), tmp);
			start();
			for (boolean dry : new boolean[] { true, false }) {
				Object[][] calls = {
						{ "score_put_notes", obj("track", 1, "part", "melody", "notes", arr(note(96, 96, 62)), "dry_run", dry) },
						{ "score_copy_range", obj("from_measure", 1, "to_measure", 1, "dest_measure", 3, "dry_run", dry) },
						{ "score_swap_parts", obj("track", 1, "a", "melody", "b", "chord1", "dry_run", dry) },
						{ "score_finalize", obj("dry_run", dry) }, { "score_close_gaps", obj("track", 1, "dry_run", dry) },
						{ "score_pack_parts", obj("track", 1, "dry_run", dry) } };
				for (Object[] c : calls) {
					clean((String) c[0], m.text((String) c[0], (JsonObject) c[1]));
				}
			}
			clean("replace", m.text("score_replace_range", obj("track", 1, "from_measure", 5, "to_measure", 5, "parts",
					obj("melody", arr(note(4 * 384, 96, 60))), "change_finalized", true)));
			clean("delete", m.text("score_delete_notes", obj("track", 1, "part", "melody", "from_measure", 5, "to_measure", 5, "change_finalized", true)));
			clean("transform", m.text("score_transform", obj("track", 1, "op", "velocity_offset", "params", obj("delta", 1), "change_finalized", true)));
			clean("import", m.text("track_import_mml", obj("mml", "MML@cde,,;", "program", 0, "name", "x", "change_finalized", true)));
			clean("compare", m.text("compare", obj("from_measure", 1, "to_measure", 2)));
			clean("suggest", m.text("compare_suggest_mapping", obj("from_measure", 1, "to_measure", 2)));
			clean("engine", m.state.project().putNotes(1, "chord2", List.of(NoteSpec.at(0, 96, "C3", 8)), "merge", false,
					new Project.WriteOptions(null, null, true)).toString());
		}
	}
}
