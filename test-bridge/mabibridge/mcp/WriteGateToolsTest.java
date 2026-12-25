package mabibridge.mcp;

import static mabibridge.mcp.McpTestCalls.arr;
import static mabibridge.mcp.McpTestCalls.obj;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Collection;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeSet;
import java.util.function.BiFunction;
import java.util.stream.Collectors;
import java.util.stream.Stream;

import org.junit.After;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.junit.runners.Parameterized;
import org.junit.runners.Parameterized.Parameters;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;

import mabibridge.engine.BridgeEngine;
import mabibridge.engine.DlsLocator;
import mabibridge.engine.EngineException;
import mabibridge.engine.ProjectConfig;
import mabibridge.musicxml.Mx;

/**
 * The write gate (PROJECT_FILE_NOT_USED) covers every tool the bridge registers. The table
 * below has a case for each tool in {@link ToolRegistry#standard()}: a tool added later without a case fails
 * {@link #everyRegisteredToolHasACase}. With the gate on, a writing case must answer PROJECT_FILE_NOT_USED and create
 * nothing (the temp folder is listed before and after, with the starting folder and {@code user.home} pointed into it
 * during the call; the snapshot folder in the install is the documented exception);
 * a reading or in-memory case must still work. With the gate off the same arguments must succeed, and a writing case
 * must have written a file: the arguments are real, so a refusal really is the gate.
 */
@RunWith(Parameterized.class)
public class WriteGateToolsTest {

	/** One call: what it does, whether it writes a file, and its arguments for an output folder {@code out}. */
	record Case(String tool, String label, boolean writes, BiFunction<Fix, Path, JsonObject> args) {
		@Override
		public String toString() {
			return tool + " " + label;
		}
	}

	/** Inputs made before each case (gate off). */
	record Fix(Path tmp, Path mmi, Path xml, Path pdf, int snapshotId) {
	}

	private static final List<Case> CASES = new ArrayList<>();

	private static void w(String tool, String label, BiFunction<Fix, Path, JsonObject> args) {
		CASES.add(new Case(tool, label, true, args));
	}

	private static void r(String tool, String label, BiFunction<Fix, Path, JsonObject> args) {
		CASES.add(new Case(tool, label, false, args));
	}

	private static String json(Path out, String name) {
		return out.resolve(name).toString();
	}

	private static JsonObject with(JsonObject o, String k, JsonArray v) {
		o.add(k, v);
		return o;
	}

	private static JsonObject with(JsonObject o, String k, JsonObject v) {
		o.add(k, v);
		return o;
	}

	static {
		r("project_new", "memory", (f, o) -> obj("title", "gate"));
		r("project_open", "read", (f, o) -> obj("path", f.mmi().toString()));
		w("project_save_as", "blind", (f, o) -> obj("path", json(o, "review.mmi"), "blind", true));
		w("project_save_as", "write", (f, o) -> obj("path", json(o, "s.mmi")));
		r("project_info", "read", (f, o) -> obj());
		r("project_set", "memory", (f, o) -> obj("title", "t2"));
		r("project_set_time_signatures", "memory",
				(f, o) -> with(obj(), "time_signatures", arr(obj("measure", 1, "signature", "3/4"))));
		r("project_set_tempos", "memory", (f, o) -> with(obj(), "tempos", arr(obj("tick", 0, "bpm", 100))));
		r("track_add", "memory", (f, o) -> obj("name", "q", "program", 0));
		r("track_set", "memory", (f, o) -> obj("track", 1, "name", "r"));
		r("track_list", "read", (f, o) -> obj());
		r("instruments", "read", (f, o) -> obj("type", "V"));
		w("instruments", "out_json", (f, o) -> obj("type", "V", "out_json", json(o, "i.json")));
		// snapshots go to the install folder, which the project file never controlled: allowed while the gate is on
		r("snapshot", "install folder", (f, o) -> obj("label", "g"));
		r("restore", "memory", (f, o) -> obj("id", f.snapshotId()));
		r("snapshot_list", "read", (f, o) -> obj());
		r("reference_load", "read", (f, o) -> obj("path", f.xml().toString()));
		w("reference_load", "out_midi", (f, o) -> obj("path", f.xml().toString(), "out_midi", json(o, "r.mid")));
		w("reference_load", "out_json", (f, o) -> obj("path", f.xml().toString(), "out_json", json(o, "r.json")));
		r("reference_info", "read", (f, o) -> obj());
		w("reference_info", "out_json", (f, o) -> obj("out_json", json(o, "ri.json")));
		r("reference_notes", "read", (f, o) -> obj("from_measure", 1, "to_measure", 2));
		w("reference_notes", "out_json", (f, o) -> obj("from_measure", 1, "to_measure", 2, "out_json", json(o, "rn.json")));
		r("reference_chords", "read", (f, o) -> obj("from_measure", 1, "to_measure", 2));
		w("reference_chords", "out_json", (f, o) -> obj("from_measure", 1, "to_measure", 2, "out_json", json(o, "rc.json")));
		r("reference_voice_draft", "read", (f, o) -> with(obj("from_measure", 1, "to_measure", 2), "tracks", arr(1)));
		w("reference_voice_draft", "out_json",
				(f, o) -> with(obj("from_measure", 1, "to_measure", 2, "out_json", json(o, "rv.json")), "tracks", arr(1)));
		w("omr_pdf", "out_dir", (f, o) -> obj("pdf", f.pdf().toString(), "beam_retry", false, "out_dir", o.resolve("omr").toString()));
		w("omr_pdf", "default folder", (f, o) -> obj("pdf", f.pdf().toString(), "beam_retry", false, "overwrite", true));
		r("reference_regrid", "memory", (f, o) -> obj("bpm", 100, "first_downbeat_sec", 0.5));
		r("reference_cleanup", "memory", (f, o) -> obj("track", 1, "quantize", 16));
		r("score_notes", "read", (f, o) -> obj("track", 1, "part", "melody", "from_measure", 1, "to_measure", 2));
		w("score_notes", "out_json",
				(f, o) -> obj("track", 1, "part", "melody", "from_measure", 1, "to_measure", 2, "out_json", json(o, "n.json")));
		r("score_put_notes", "memory", (f, o) -> with(obj("track", 1, "part", "chord2"), "notes",
				arr(obj("pos", "1:1:0", "len", "4", "pitch", "E4", "vel", 12))));
		r("score_delete_notes", "memory", (f, o) -> obj("track", 1, "part", "melody", "from_measure", 2, "to_measure", 2));
		r("score_edit_notes", "memory", (f, o) -> with(obj("track", 1, "part", "melody"), "edits", arr(obj("pos", "1:1:0", "delete", true))));
		w("score_edit_notes", "out_json", (f, o) -> with(obj("track", 1, "part", "melody", "out_json", json(o, "e.json")), "edits",
				arr(obj("pos", "1:1:0", "delete", true))));
		r("score_diff", "read", (f, o) -> obj("first", f.mmi().toString()));
		w("score_diff", "out_json", (f, o) -> obj("first", f.mmi().toString(), "out_json", json(o, "d.json")));
		r("score_replace_range", "memory", (f, o) -> with(obj("track", 1, "from_measure", 2, "to_measure", 2), "parts",
				with(obj(), "chord1", arr(obj("pos", "2:1:0", "len", "2", "pitch", "G3")))));
		r("score_copy_range", "memory", (f, o) -> obj("from_measure", 1, "to_measure", 1, "dest_measure", 3));
		w("score_copy_range", "out_json",
				(f, o) -> obj("from_measure", 1, "to_measure", 1, "dest_measure", 3, "out_json", json(o, "cr.json")));
		r("score_mml", "read", (f, o) -> obj());
		w("score_mml", "out_json", (f, o) -> obj("out_json", json(o, "m.json")));
		r("score_stats", "read", (f, o) -> obj());
		w("score_stats", "out_json", (f, o) -> obj("out_json", json(o, "st.json")));
		r("score_merge_tracks", "memory", (f, o) -> with(obj(), "tracks", arr(1, 2)));
		r("track_import_mml", "memory", (f, o) -> obj("mml", "MML@c4d4e4;", "program", 0));
		r("track_delete", "memory", (f, o) -> obj("track", 2));
		r("score_transform", "memory", (f, o) -> with(obj("track", 1, "op", "velocity_offset"), "params", obj("delta", 1)));
		r("score_fit_suggest", "read", (f, o) -> obj("track", 1));
		w("score_split_sheets", "out_dir", (f, o) -> obj("track", 1, "out_dir", o.resolve("split").toString()));
		r("score_finalize", "memory", (f, o) -> obj());
		w("score_finalize", "out_json", (f, o) -> obj("out_json", json(o, "fin.json")));
		r("score_swap_parts", "memory", (f, o) -> obj("track", 1, "a", "melody", "b", "chord1"));
		r("score_pack_parts", "memory", (f, o) -> obj("track", 1, "dry_run", false));
		r("score_close_gaps", "memory", (f, o) -> obj("track", 1));
		r("score_audit", "read", (f, o) -> obj("dls", false));
		w("score_audit", "out_json", (f, o) -> obj("dls", false, "out_json", json(o, "au.json")));
		r("compare_set_mapping", "memory", (f, o) -> with(obj(), "mapping", obj("1", obj("melody_from", arr(1)))));
		r("compare", "read", (f, o) -> obj("from_measure", 1, "to_measure", 2));
		w("compare", "out_json", (f, o) -> obj("from_measure", 1, "to_measure", 2, "out_json", json(o, "c.json")));
		r("compare_suggest_mapping", "read", (f, o) -> obj("from_measure", 1, "to_measure", 2));
		w("compare_suggest_mapping", "out_json",
				(f, o) -> obj("from_measure", 1, "to_measure", 2, "out_json", json(o, "cs.json")));
		w("render_wav", "out_dir", (f, o) -> obj("name", "r", "out_dir", o.resolve("render").toString()));
		w("render_wav", "default folder", (f, o) -> obj("name", "r-" + o.getFileName(), "overwrite", true));
		r("score_profile", "read", (f, o) -> obj());
		w("score_profile", "out_path", (f, o) -> obj("out_path", json(o, "p.json")));
	}

	@Parameters(name = "{0}")
	public static Collection<Object[]> cases() {
		return CASES.stream().map(c -> new Object[] { c }).collect(Collectors.toList());
	}

	private final Case c;
	private Path tmp;
	private Path snapshots;

	public WriteGateToolsTest(Case c) {
		this.c = c;
	}

	@After
	public void tearDown() {
		OmrTools.testLauncherPrefix = null;
	}

	/** True when the default sound banks are on this PC (render_wav then really renders with the gate off). */
	static boolean dlsHere() {
		return DlsLocator.locate(null).paths().stream().allMatch(Files::isRegularFile);
	}

	private McpTestCalls server(Path dir) throws Exception {
		Files.createDirectories(dir);
		snapshots = dir.resolve("snapshots");
		BridgeEngine.Config cfg = BridgeEngine.Config.defaults().withSnapshots(snapshots);
		if (!dlsHere()) {
			cfg = cfg.withDls(List.of(tmp.resolve("none.dls")));
		}
		BridgeEngine engine = new BridgeEngine(cfg);
		ServerState st = new ServerState(engine, CompareHooks.discover(engine));
		st.setRenderDir(dir.resolve("render-default"));
		return new McpTestCalls(st, dir);
	}

	private Fix setUp(McpTestCalls m) throws Exception {
		Path in = Files.createDirectories(m.tmp.resolve("in"));
		m.ok("project_new", obj("title", "gate"));
		m.ok("track_add", obj("name", "p", "program", 0));
		m.ok("track_add", obj("name", "p2", "program", 0));
		m.ok("score_put_notes", with(obj("track", 1, "part", "melody"), "notes",
				arr(obj("pos", "1:1:0", "len", "4", "pitch", "C5", "vel", 12), obj("pos", "2:1:0", "len", "4", "pitch", "D5", "vel", 12))));
		m.ok("score_put_notes", with(obj("track", 1, "part", "chord1"), "notes",
				arr(obj("pos", "1:1:0", "len", "2", "pitch", "E4", "vel", 10))));
		m.ok("score_put_notes", with(obj("track", 2, "part", "melody"), "notes",
				arr(obj("pos", "1:1:0", "len", "8", "pitch", "G4", "vel", 10))));
		Path mmi = in.resolve("base.mmi");
		m.ok("project_save_as", obj("path", mmi.toString()));
		Path xml = in.resolve("in.musicxml");
		Files.writeString(xml, OmrToolsTest.sparse(), StandardCharsets.UTF_8);
		m.ok("reference_load", obj("path", xml.toString()));
		Path pdf = in.resolve("page.pdf");
		Files.writeString(pdf, "%PDF-1.4 test");
		OmrToolsTest.fakeAudiveris(m, "gate", Mx.mxl(OmrToolsTest.rich(), true), "", null, null);
		int id = m.ok("snapshot", obj("label", "base")).get("id").getAsInt();
		return new Fix(m.tmp, mmi, xml, pdf, id);
	}

	/**
	 * Every file and folder below the temp root, except the snapshot folder (the install's), plus the entries
	 * directly in the process folder. During a call the starting folder and {@code user.home} point into the temp root
	 * ({@link #watched}), so a write there is seen too.
	 */
	private Set<String> listing() throws IOException {
		Path root = Path.of(System.getProperty("java.io.tmpdir")).toAbsolutePath();
		Set<String> l;
		try (Stream<Path> s = Files.walk(root)) {
			l = s.filter(p -> !p.startsWith(snapshots)).map(Path::toString).collect(Collectors.toCollection(TreeSet::new));
		}
		try (Stream<Path> s = Files.list(Path.of("").toAbsolutePath())) {
			s.map(Path::toString).forEach(l::add);
		}
		return l;
	}

	/** One call with the starting folder ({@link mabibridge.engine.WorkDir}) and {@code user.home} inside {@code tmp}. */
	private Object[] watched(McpTestCalls m, JsonObject args) throws IOException {
		String wd = System.getProperty(mabibridge.engine.WorkDir.PROPERTY);
		String home = System.getProperty("user.home");
		System.setProperty(mabibridge.engine.WorkDir.PROPERTY, Files.createDirectories(tmp.resolve("start")).toString());
		System.setProperty("user.home", Files.createDirectories(tmp.resolve("home")).toString());
		try {
			return m.call(c.tool(), args);
		} finally {
			if (wd == null) {
				System.clearProperty(mabibridge.engine.WorkDir.PROPERTY);
			} else {
				System.setProperty(mabibridge.engine.WorkDir.PROPERTY, wd);
			}
			System.setProperty("user.home", home);
		}
	}

	@Test
	public void gateOnRefusesEveryWriteAndGateOffSucceeds() throws Exception {
		tmp = Files.createTempDirectory(Path.of(System.getProperty("java.io.tmpdir")), "gate-");
		Path planted = Files.createDirectories(tmp.resolve("start")).resolve(ProjectConfig.FILE);
		Files.writeString(planted, "protect = " + tmp + "\n", StandardCharsets.UTF_8);
		Files.createDirectories(tmp.resolve("home"));

		// gate on (a fresh server, set up with the gate off)
		McpTestCalls m = server(tmp.resolve("on-server"));
		Fix f = setUp(m);
		m.state.engine().setUnusedProjectFile(planted);
		Set<String> before = listing();
		Object[] r = watched(m, c.args().apply(f, tmp.resolve("on")));
		Set<String> created = new TreeSet<>(listing());
		created.removeAll(before);
		assertEquals(c + " created files with the gate on: " + r[1], Set.of(), created);
		if (c.writes()) {
			assertTrue(c + " should be refused: " + r[1], (Boolean) r[0]);
			assertEquals(c + ": " + r[1], EngineException.PROJECT_FILE_NOT_USED, ((JsonObject) r[1]).get("error").getAsString());
		} else {
			assertFalse(c + " should work with the gate on: " + r[1], (Boolean) r[0]);
		}

		// gate off: the same call on an identical fresh server succeeds, and a writing case writes a file
		m = server(tmp.resolve("off-server"));
		f = setUp(m);
		before = listing();
		r = watched(m, c.args().apply(f, tmp.resolve("off")));
		boolean renderWithoutDls = c.tool().equals("render_wav") && !dlsHere();
		created = new TreeSet<>(listing());
		created.removeAll(before);
		if (!renderWithoutDls) {
			assertFalse(c + " should work with the gate off: " + r[1], (Boolean) r[0]);
			boolean wroteFile = created.stream().anyMatch(p -> Files.isRegularFile(Path.of(p)));
			assertEquals(c + " wrote " + created, c.writes(), wroteFile);
		}
	}

	/** Not parameterized in spirit: runs once per case, but checks the table against the registry. */
	@Test
	public void everyRegisteredToolHasACase() {
		Map<String, Integer> have = new LinkedHashMap<>();
		for (Case x : CASES) {
			have.merge(x.tool(), 1, Integer::sum);
		}
		List<String> missing = new ArrayList<>();
		for (ToolRegistry.Tool t : ToolRegistry.standard().tools()) {
			if (!have.containsKey(t.name())) {
				missing.add(t.name());
			}
			// a tool that offers out_json must have an out_json case
			if (t.propertyNames().contains("out_json")
					&& CASES.stream().noneMatch(x -> x.tool().equals(t.name()) && x.label().equals("out_json"))) {
				missing.add(t.name() + " (out_json)");
			}
		}
		assertEquals("registered tools without a write-gate case in WriteGateToolsTest", List.of(), missing);
		Set<String> registered = ToolRegistry.standard().tools().stream().map(ToolRegistry.Tool::name)
				.collect(Collectors.toSet());
		assertTrue("cases for tools that are not registered: " + have.keySet(), registered.containsAll(have.keySet()));
	}
}
