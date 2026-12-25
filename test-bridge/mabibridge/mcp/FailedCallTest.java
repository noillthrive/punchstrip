package mabibridge.mcp;

import static mabibridge.mcp.McpTestCalls.arr;
import static mabibridge.mcp.McpTestCalls.note;
import static mabibridge.mcp.McpTestCalls.obj;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNotEquals;
import static org.junit.Assert.assertTrue;

import java.nio.charset.StandardCharsets;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeSet;

import org.junit.Test;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonNull;
import com.google.gson.JsonObject;
import com.google.gson.JsonPrimitive;

import mabibridge.engine.EngineException;
import mabibridge.engine.Project;

/**
 * An error reply means that nothing happened, and a dry run never leaves a change. The sweep takes every argument of every
 * changing tool from its schema, so a new argument is covered without touching this test; a new tool must be put into
 * {@link #base} or {@link #READS} (else {@link #everyToolIsSorted} fails). Each bad call is made twice: through the server
 * (which undoes a failed call) and straight to the tool, which must have checked its arguments before it changed anything.
 */
public class FailedCallTest {

	/** Tools that do not change the open project, its snapshots or the mapping. */
	private static final Set<String> READS = Set.of("project_info", "track_list", "instruments", "snapshot_list", "reference_load",
			"reference_info", "reference_notes", "reference_chords", "reference_voice_draft", "reference_regrid", "reference_cleanup",
			"omr_pdf", "score_notes", "score_mml", "score_stats", "score_fit_suggest", "score_split_sheets", "score_audit", "compare",
			"compare_suggest_mapping", "render_wav", "score_profile", "score_diff");

	private McpTestCalls m;
	private int files;
	private int snapshot;
	private Path saved;

	private void server() throws Exception {
		m = new McpTestCalls("failed", false);
		m.state.setCompareHook(new mabibridge.compare.CompareHookImpl());
	}

	/** Three tracks, a snapshot of an earlier state, a mapping, song_rule settings, everything saved (dirty false). */
	private void score() {
		m.ok("project_new", obj("title", "t", "author", "a", "tempo", 100));
		m.ok("track_add", obj("name", "one", "program", 0));
		m.ok("track_add", obj("name", "two", "program", 1));
		m.ok("track_add", obj("name", "three", "program", 0));
		m.ok("score_put_notes", obj("track", 1, "part", "melody", "notes", arr(note(0, 90, 60), note(96, 90, 62), note(384, 90, 64))));
		m.ok("score_put_notes", obj("track", 1, "part", "chord1", "notes", arr(note(0, 96, 48))));
		m.ok("score_put_notes", obj("track", 2, "part", "melody", "notes", arr(note(0, 96, 67))));
		m.ok("track_set", obj("track", 2, "song_rule", "song_included"));
		snapshot = m.ok("snapshot", obj("label", "earlier")).get("id").getAsInt();
		m.ok("score_put_notes", obj("track", 3, "part", "melody", "notes", arr(note(0, 96, 72), note(192, 96, 74))));
		m.state.setMapping(Map.of(1, new MappingEntry(List.of(1), null, null, null, null), 3,
				new MappingEntry(List.of(2), null, null, null, null)));
		saved = m.tmp.resolve("saved" + files++ + ".mmi");
		m.ok("project_save_as", obj("path", saved.toString()));
	}

	/** Everything an error or a dry run must leave alone. */
	private String state() {
		Project p = m.state.project();
		StringBuilder sb = new StringBuilder("project " + System.identityHashCode(p) + " dirty " + p.dirty() + " source " + p.source()
				+ " rule " + p.songRule());
		for (int t = 1; t <= p.trackCount(); t++) {
			sb.append(' ').append(p.ruleOf(t));
		}
		sb.append("\nmapping ").append(m.state.mappingJson()).append("\nsnapshots ").append(m.state.engine().snapshots().list());
		return sb.append('\n').append(new String(p.state(), StandardCharsets.UTF_8)).toString();
	}

	/** Changing tools with arguments that work on {@link #score}. */
	private Map<String, JsonObject> base() {
		Map<String, JsonObject> b = new LinkedHashMap<>();
		b.put("project_new", obj("title", "new", "author", "b", "tempo", 90, "song_rule", "song_included"));
		b.put("project_open", obj("path", saved.toString()));
		b.put("project_save_as", obj("path", m.tmp.resolve("as" + files++ + ".mmi").toString(), "blind", false));
		b.put("project_set", obj("title", "changed", "author", "changed"));
		b.put("project_set_time_signatures", obj("time_signatures", arr(obj("measure", 1, "signature", "3/4"))));
		b.put("project_set_tempos", obj("tempos", arr(obj("tick", 0, "bpm", 90))));
		b.put("track_add", obj("name", "new", "program", 0, "song_program", -1, "panpot", 10, "volume", 50));
		b.put("track_set", obj("track", 1, "name", "changed", "program", 1, "song_program", -2, "panpot", 10, "volume", 50, "song_rule",
				"song_included"));
		b.put("snapshot", obj("label", "x"));
		b.put("restore", obj("id", snapshot));
		b.put("score_put_notes", obj("track", 1, "part", "chord2", "notes", arr(note(0, 96, 48)), "mode", "strict", "align", false,
				"rank", "2", "song_rule", "song_excluded"));
		b.put("score_delete_notes", obj("track", 1, "part", "melody", "from_measure", 1, "to_measure", 1));
		b.put("score_edit_notes", obj("track", 1, "part", "melody", "edits", arr(obj("pos", "1:1:0", "set", obj("pitch", 61))), "tolerance", 0,
				"dry_run", false, "rank", "2", "song_rule", "song_excluded"));
		b.put("score_replace_range", obj("track", 1, "from_measure", 1, "to_measure", 1, "parts", obj("melody", arr(note(0, 48, 65))),
				"align", false));
		b.put("score_copy_range", obj("from_measure", 1, "to_measure", 1, "dest_measure", 3, "tracks", arr(1, 3), "transpose", 2,
				"velocity_delta", 1, "mode", "replace", "out_of_range", "drop", "rank", "2", "song_rule", "song_excluded"));
		b.put("score_merge_tracks", obj("tracks", arr(1, 3), "target", 1, "strategy", "by_voice", "max_len_ticks", 48, "keep_sources",
				false, "rank", "2", "song_rule", "song_excluded"));
		b.put("track_import_mml", obj("mml", "MML@t90cde;", "program", 0, "name", "new", "song_program", -1, "panpot", 10, "volume", 50,
				"insert_at", 1, "rank", "2", "song_rule", "song_excluded"));
		b.put("track_delete", obj("track", 1));
		b.put("score_transform", obj("track", 1, "parts", arr("melody"), "from_measure", 1, "to_measure", 2, "op", "velocity_offset",
				"params", obj("delta", 1)));
		b.put("score_finalize", obj("signature", true, "end_padding", true, "velocity", 12, "on_existing_tuning", "skip", "rank", "2",
				"song_rule", "song_excluded"));
		b.put("score_swap_parts", obj("track", 1, "a", "melody", "b", "chord1", "rank", "2", "song_rule", "song_excluded"));
		b.put("score_pack_parts", obj("track", 1, "dry_run", false, "reserve_melody", 0, "rank", "2", "song_rule", "song_excluded"));
		b.put("score_close_gaps", obj("track", 1, "parts", arr("melody"), "from_measure", 1, "to_measure", 2, "max_gap_ticks", 6, "mode",
				"gaps", "dry_run", false, "skip_parts_that_grow", true, "rank", "2", "song_rule", "song_excluded"));
		b.put("compare_set_mapping", obj("mapping", obj("2", obj("melody_from", arr(1)))));
		return b;
	}

	@Test
	public void everyToolIsSorted() throws Exception {
		server();
		score();
		Set<String> known = new TreeSet<>(READS);
		known.addAll(base().keySet());
		Set<String> all = new TreeSet<>();
		m.tools.tools().forEach(t -> all.add(t.name()));
		assertEquals("a new tool goes into base() when it can change the project, else into READS", all, known);
	}

	/** Values that are wrong for most arguments (where one is right, the call may succeed). */
	private static List<JsonElement> badValues() {
		List<JsonElement> l = new ArrayList<>(List.of(new JsonObject(), new JsonArray(), arr(new JsonObject()), arr("zz"), arr(99),
				obj("zz", 1), obj("melody", 5)));
		for (Object v : new Object[] { true, "zz", "", "included", "S", "a\nb", "MML@", -99999, 99999, 0, 1.5, 99999999999L }) {
			l.add(v instanceof Boolean b ? new JsonPrimitive(b) : v instanceof Number n ? new JsonPrimitive(n) : new JsonPrimitive((String) v));
		}
		l.add(JsonNull.INSTANCE);
		return l;
	}

	/** Mistakes inside a list or an object, and combinations the tools refuse. */
	private static Map<String, List<JsonObject>> deeper() {
		Map<String, List<JsonObject>> d = new LinkedHashMap<>();
		JsonObject good = note(384, 96, 50);
		d.put("score_put_notes", List.of(obj("notes", arr(good, note(480, 5, 50))), obj("notes", arr(good, note(480, 96, 500))),
				obj("notes", arr(good, note(400, 96, 50))), obj("notes", arr(good, obj("tick", 480, "len", 96, "pitch", 50, "vel", 16))),
				obj("notes", arr(good, obj("tick", 480, "len", 96, "pitch", 50, "zz", 1))), obj("part", "chord1", "notes", arr(note(0, 96, 50))),
				obj("timbre", "alt"), obj("pitch_mode", "sounding", "timbre", "zz")));
		d.put("score_delete_notes", List.of(obj("ticks", arr(0)), obj("to_measure", 0), obj("from_measure", JsonNull.INSTANCE)));
		JsonObject first = obj("pos", "1:1:0", "set", obj("vel", 3));
		d.put("score_edit_notes", List.of(obj("edits", arr(first, obj("pos", "1:1:6", "delete", true))), obj("edits", arr(first, first)),
				obj("edits", arr(first, obj("pos", "1:2:0", "set", obj("shift", -90)))), obj("edits", arr(first, obj("pos", "1:2:0"))),
				obj("edits", arr(first, obj("pos", "1:2:0", "zz", 1))), obj("edits", arr(first, obj("pos", "1:2:0", "set", obj("vel", "x")))),
				obj("edits", arr(first, obj("pos", "1:2:0", "split", arr(obj("len", 5), new JsonObject())))), obj("timbre", "alt")));
		d.put("score_replace_range", List.of(obj("parts", obj("melody", arr(note(0, 96, 60)), "chord1", arr(note(3000, 96, 60)))),
				obj("parts", obj("melody", arr(note(0, 96, 60)), "zz", new JsonArray())),
				obj("parts", obj("melody", arr(note(0, 96, 60)), "chord1", arr(note(0, 96, 60), note(48, 96, 60)))), obj("timbre", "alt")));
		d.put("score_copy_range", List.of(obj("tracks", arr(1, 9)), obj("tracks", "some"), obj("to_measure", 0), obj("transpose", 49)));
		d.put("score_merge_tracks", List.of(obj("tracks", arr(1, 1)), obj("tracks", arr(1, 2)), obj("target", 2), obj("strategy", "priority"),
				obj("order", arr(arr(1, "melody"))), obj("strategy", "priority", "order", arr(arr(1, "melody"), arr(9, "zz")))));
		d.put("project_new", List.of(obj("time_signature", "9/5"), obj("time_signature", "3/4", "time_signatures",
				arr(obj("measure", 1, "signature", "4/4"))), obj("time_signatures", arr(obj("measure", 2, "signature", "4/4")))));
		d.put("project_set_time_signatures", List.of(obj("time_signatures", arr(obj("measure", 1, "signature", "3/4"),
				obj("measure", 3, "signature", "9/5")))));
		d.put("project_set_tempos", List.of(obj("tempos", arr(obj("tick", 0, "bpm", 90), obj("tick", 96, "bpm", 9000))),
				obj("tempos", arr(obj("tick", 96, "bpm", 90)))));
		d.put("score_transform", List.of(obj("params", obj("delta", 99)), obj("params", obj("zz", 1)), obj("params", new JsonObject()),
				obj("op", "length_scale", "params", obj("ratio", 99)), obj("parts", arr("melody", "zz")), obj("to_measure", 0),
				obj("pitches", arr(99)), obj("pitches", arr("zz")), obj("vel_min", 9, "vel_max", 8), obj("op", "delete", "params", new JsonObject()),
				obj("op", "velocity_set", "params", obj("v", 99)), obj("op", "pitch_set", "params", obj("pitch", 500))));
		d.put("track_import_mml", List.of(obj("mml", "MML@c,,,c;"), obj("mml", "MML@;"), obj("mml", "MML@c;x"), obj("sheets", arr("MML@c;", "zz")),
				obj("insert_at", 5)));
		d.put("score_close_gaps", List.of(obj("mode", "drum_fill"), obj("parts", arr("melody", "zz")), obj("to_measure", 0)));
		d.put("compare_set_mapping", List.of(obj("mapping", obj("1", obj("melody_from", arr(1)), "2", obj("melody_from", "zz")))));
		return d;
	}

	/** One call, through the server or straight to the tool. Returns the error code, or null when it went well. */
	private String call(boolean server, String tool, JsonObject args) throws Exception {
		if (server) {
			JsonObject r = Json.parseStrict(m.text(tool, args)).getAsJsonObject();
			return r.has("error") && r.has("details") ? r.get("error").getAsString() : null;
		}
		ToolRegistry.Tool t = m.tools.get(tool);
		Args a = new Args(args);
		try {
			a.checkKnown(t.propertyNames());
			if (t.propertyNames().contains("out_json")) {
				Reply.precheck(m.state, a);
			}
			t.handler().call(m.state, a);
			return null;
		} catch (EngineException e) {
			return e.code();
		} catch (IllegalArgumentException e) {
			return EngineException.BAD_ARGUMENT;
		}
	}

	@Test
	public void noBadArgumentLeavesAChange() throws Exception {
		server();
		List<String> wrong = new ArrayList<>();
		int refused = 0;
		int dry = 0;
		score();
		for (String tool : base().keySet()) {
			Set<String> props = m.tools.get(tool).propertyNames();
			List<Boolean> modes = new ArrayList<>();
			modes.add(null);
			if (props.contains("dry_run")) {
				modes.add(true);
				modes.add(false);
			}
			for (Boolean mode : modes) {
				List<JsonObject> changes = new ArrayList<>();
				changes.add(new JsonObject());
				for (String k : props) {
					for (JsonElement v : badValues()) {
						changes.add(obj(k, v));
					}
				}
				changes.add(obj("no_such_argument", 1));
				changes.addAll(deeper().getOrDefault(tool, List.of()));
				for (JsonObject change : changes) {
					for (boolean server : new boolean[] { true, false }) {
						JsonObject args = base().get(tool);
						if (mode != null) {
							args.addProperty("dry_run", mode);
						}
						change.entrySet().forEach(e -> args.add(e.getKey(), e.getValue()));
						String what = tool + " " + args + (server ? "" : " (straight to the tool)");
						String before = state();
						String code = call(server, tool, args);
						if (change.entrySet().isEmpty()) {
							assertEquals("the plain call works: " + what, null, code);
						}
						boolean preview = args.has("dry_run") && args.get("dry_run").equals(new JsonPrimitive(true));
						boolean same = before.equals(state());
						if (!same && (code != null || preview)) {
							wrong.add((code == null ? "dry run" : code) + " but changed: " + what);
						}
						refused += code != null ? 1 : 0;
						dry += preview && code == null ? 1 : 0;
						if (!same) {
							score();
						}
					}
				}
			}
		}
		assertEquals(wrong.size() + " calls:\n" + String.join("\n", wrong.subList(0, Math.min(40, wrong.size()))), 0, wrong.size());
		assertTrue("the sweep really made its calls: refused " + refused + ", dry runs " + dry, refused > 5000 && dry > 200);
	}

	// ---- the reported cases by name ----

	private void refusedAndUnchanged(String tool, JsonObject args) throws Exception {
		for (boolean server : new boolean[] { true, false }) {
			score();
			String before = state();
			assertEquals(tool + " " + args, "BAD_ARGUMENT", call(server, tool, args));
			assertEquals(tool + " " + args + (server ? "" : " (straight to the tool)"), before, state());
		}
	}

	@Test
	public void copyRangeWithABadSongRule() throws Exception {
		server();
		refusedAndUnchanged("score_copy_range", obj("from_measure", 1, "to_measure", 1, "dest_measure", 3, "song_rule", "included"));
	}

	@Test
	public void copyRangeDryRunWithABadSongRule() throws Exception {
		server();
		refusedAndUnchanged("score_copy_range",
				obj("from_measure", 1, "to_measure", 1, "dest_measure", 3, "dry_run", true, "song_rule", "included"));
	}

	@Test
	public void putNotesWithABadRankOrSongRule() throws Exception {
		server();
		JsonArray notes = arr(note(0, 96, 48));
		refusedAndUnchanged("score_put_notes", obj("track", 1, "part", "chord2", "notes", notes, "rank", "S"));
		refusedAndUnchanged("score_put_notes", obj("track", 1, "part", "chord2", "notes", notes, "song_rule", "included"));
		// the same call without the mistake is not refused as an overlap with itself
		m.ok("score_put_notes", obj("track", 1, "part", "chord2", "notes", notes));
	}

	@Test
	public void putNotesDryRunWithABadRankOrSongRule() throws Exception {
		server();
		JsonArray notes = arr(note(0, 96, 48));
		refusedAndUnchanged("score_put_notes", obj("track", 1, "part", "chord2", "notes", notes, "dry_run", true, "rank", "S"));
		refusedAndUnchanged("score_put_notes", obj("track", 1, "part", "chord2", "notes", notes, "dry_run", true, "song_rule", "included"));
	}

	/** Notes and tempos past the longest score (MMLEvent.MAX_TICK, 10000 measures of 4/4). */
	@Test
	public void placesPastTheLongestScore() throws Exception {
		server();
		for (int measure : new int[] { 10001, 99999, 6000000 }) {
			refusedAndUnchanged("score_copy_range", obj("from_measure", 1, "to_measure", 1, "dest_measure", measure));
			refusedAndUnchanged("score_copy_range", obj("from_measure", 1, "to_measure", 1, "dest_measure", measure, "dry_run", true));
			refusedAndUnchanged("project_set_tempos", obj("tempos", arr(obj("tick", 0, "bpm", 90),
					obj("tick", 384L * (measure - 1), "bpm", 91))));
		}
	}

	@Test
	public void newProjectWithABadSongRuleKeepsTheOpenOne() throws Exception {
		server();
		refusedAndUnchanged("project_new", obj("title", "x", "song_rule", "included"));
	}

	/** {@code detail} is read when the reply is put together, after the change. */
	@Test
	public void aBadDetailIsRefusedBeforeTheChange() throws Exception {
		server();
		refusedAndUnchanged("score_copy_range", obj("from_measure", 1, "to_measure", 1, "dest_measure", 3, "detail", "yes"));
		refusedAndUnchanged("score_finalize", obj("detail", "yes"));
	}

	/** The dry runs that edit the open score and take it back: the same reply twice, the dirty flag and song rules too. */
	@Test
	public void aDryRunLeavesNothing() throws Exception {
		server();
		score();
		Object[][] calls = { { "score_put_notes", obj("track", 1, "part", "chord2", "notes", arr(note(0, 96, 48))) },
				{ "score_copy_range", obj("from_measure", 1, "to_measure", 1, "dest_measure", 3) },
				{ "score_merge_tracks", obj("tracks", arr(1, 3)) }, { "score_finalize", new JsonObject() },
				{ "score_swap_parts", obj("track", 1, "a", "melody", "b", "chord1") } };
		for (Object[] c : calls) {
			JsonObject a = ((JsonObject) c[1]).deepCopy();
			a.addProperty("dry_run", true);
			String before = state();
			JsonObject first = m.ok((String) c[0], a);
			assertEquals(c[0] + " dry run", before, state());
			assertEquals(c[0] + " says the same again", first, m.ok((String) c[0], a));
			assertFalse(c[0] + " saved state is not dirty", m.state.project().dirty());
			m.ok((String) c[0], (JsonObject) c[1]);
			assertNotEquals(c[0] + " the real call does change", before, state());
			score();
		}
	}
}
