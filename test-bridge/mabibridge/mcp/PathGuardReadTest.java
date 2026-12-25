package mabibridge.mcp;

import static mabibridge.mcp.McpTestCalls.obj;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.Map;

import org.junit.After;
import org.junit.Test;

import com.google.gson.JsonObject;

import mabibridge.engine.BridgeEngine;
import mabibridge.engine.PathGuard;

/**
 * Paths a tool only reads (or hands to Audiveris) are refused on a network root by default too: a UNC path makes Windows
 * sign in to that host over SMB. Device names are refused. The opt-in comes from the environment or the start-up flag.
 */
public class PathGuardReadTest {

	@After
	public void clearFake() {
		OmrTools.testLauncherPrefix = null;
	}

	private static McpTestCalls server(Path tmp, boolean allow) {
		BridgeEngine engine = new BridgeEngine(BridgeEngine.Config.defaults().withSnapshots(tmp.resolve("snapshots"))
				.withDls(List.of(tmp.resolve("none.dls"))).withProtected(List.of(tmp.resolve("prot"))));
		engine.setAllowNetworkPaths(allow);
		return new McpTestCalls(new ServerState(engine, null), tmp);
	}

	@Test
	public void readPathsRefuseNetworkRoots() throws Exception {
		Path tmp = Files.createTempDirectory(Path.of(System.getProperty("java.io.tmpdir")), "guard-read-");
		McpTestCalls m = server(tmp, false);
		Path xml = tmp.resolve("in.musicxml");
		Files.writeString(xml, OmrToolsTest.sparse(), StandardCharsets.UTF_8);
		Path pdf = tmp.resolve("page.pdf");
		Files.writeString(pdf, "%PDF-1.4 test");
		Path mmi = tmp.resolve("a.mmi");
		m.ok("project_new", obj("title", "r"));
		m.ok("project_save_as", obj("path", mmi.toString()));
		OmrToolsTest.fakeAudiveris(m, "unused", null, null, null, null);
		// the same files by their local spelling are fine
		m.ok("project_open", obj("path", mmi.toString()));
		m.ok("reference_load", obj("path", xml.toString()));
		m.ok("score_profile", obj("path", mmi.toString()));
		m.ok("score_diff", obj("first", mmi.toString(), "second", mmi.toString()));
		String[] hosts = PathGuardToolsTest.WINDOWS ? new String[] { "localhost", "127.0.0.1", "attacker.invalid" }
				: new String[0];
		for (String h : hosts) {
			String code = PathGuard.NETWORK_PATH;
			m.err("project_open", obj("path", PathGuardToolsTest.unc(h, mmi)), code);
			m.err("reference_load", obj("path", PathGuardToolsTest.unc(h, xml)), code);
			m.err("score_profile", obj("path", PathGuardToolsTest.unc(h, mmi)), code);
			m.err("score_diff", obj("first", PathGuardToolsTest.unc(h, mmi)), code);
			m.err("score_diff", obj("first", mmi.toString(), "second", PathGuardToolsTest.unc(h, mmi)), code);
			m.err("reference_load", obj("path", xml.toString(), "omr_log", PathGuardToolsTest.unc(h, tmp.resolve("x.log"))), code);
			m.err("reference_load", obj("path", xml.toString(), "manifest_path", PathGuardToolsTest.unc(h, tmp.resolve("m.json"))),
					code);
			JsonObject e = m.err("omr_pdf", obj("pdf", PathGuardToolsTest.unc(h, pdf)), code);
			assertTrue(e.toString(), e.get("message").getAsString().contains(PathGuard.ENV));
		}
		if (PathGuardToolsTest.WINDOWS) {
			// a plain remote share is refused the same way, before any file access
			m.err("project_open", obj("path", "\\\\attacker.invalid\\share\\a.mmi"), PathGuard.NETWORK_PATH);
			m.err("omr_pdf", obj("pdf", pdf.toString(), "out_dir", "\\\\attacker.invalid\\share\\o"), PathGuard.NETWORK_PATH);
			m.err("render_wav", obj("out_dir", "\\\\attacker.invalid\\share\\o"), PathGuard.NETWORK_PATH);
			// device names
			m.ok("track_add", obj("name", "p", "program", 0));
			for (String dev : List.of("nul.json", "NUL", "con.json", "COM1.json", "lpt1 .json", "aux.x.json")) {
				m.err("score_notes", obj("track", 1, "part", "melody", "from_measure", 1, "to_measure", 1, "out_json",
						tmp.resolve(dev.endsWith(".json") ? dev : dev + "\\a.json").toString()), "BAD_PATH");
			}
			// \\?\ and \\.\ do not parse
			m.err("project_open", obj("path", "\\\\?\\" + mmi), "BAD_PATH");
			m.err("project_open", obj("path", "\\\\.\\" + mmi), "BAD_PATH");
		}
	}

	@Test
	public void optInLetsReadsThrough() throws Exception {
		Path tmp = Files.createTempDirectory(Path.of(System.getProperty("java.io.tmpdir")), "guard-read-in-");
		McpTestCalls m = server(tmp, true);
		Path mmi = tmp.resolve("a.mmi");
		m.ok("project_new", obj("title", "r"));
		m.ok("project_save_as", obj("path", mmi.toString()));
		if (PathGuardToolsTest.WINDOWS && PathGuardToolsTest.adminShare(tmp)) {
			m.ok("project_open", obj("path", PathGuardToolsTest.unc("localhost", mmi)));
		} else if (PathGuardToolsTest.WINDOWS) {
			Object[] r = m.call("project_open", obj("path", PathGuardToolsTest.unc("localhost", mmi)));
			assertTrue((Boolean) r[0]);
			assertFalse(r[1].toString(), r[1].toString().contains(PathGuard.NETWORK_PATH));
		}
	}

	@Test
	public void optInSources() {
		assertFalse(PathGuard.envAllows(Map.of()));
		assertFalse(PathGuard.envAllows(Map.of(PathGuard.ENV, "0")));
		assertFalse(PathGuard.envAllows(Map.of(PathGuard.ENV, "")));
		assertTrue(PathGuard.envAllows(Map.of(PathGuard.ENV, "1")));
		assertTrue(PathGuard.envAllows(Map.of(PathGuard.ENV, " TRUE ")));
		assertEquals("--allow-network-paths", PathGuard.FLAG);
		// no tool takes it as an argument
		for (ToolRegistry.Tool t : ToolRegistry.standard().tools()) {
			String schema = t.inputSchema().toString().toLowerCase(java.util.Locale.ROOT);
			assertFalse(t.name(), schema.contains("allow_network") || schema.contains("network_path"));
		}
	}

	@Test
	public void protectedByNeedsNoExistingFolder() {
		Path tmp = Path.of(System.getProperty("java.io.tmpdir"), "guard-none", "prot");
		assertEquals(tmp, BridgeEngine.protectedBy(tmp.resolve("a").resolve("b.json"), List.of(tmp)));
		assertNull(BridgeEngine.protectedBy(tmp.resolveSibling("free").resolve("b.json"), List.of(tmp)));
		if (PathGuardToolsTest.WINDOWS) {
			// a drive letter nobody uses: no exception, no match
			assertNull(BridgeEngine.protectedBy(Path.of("Q:\\nowhere\\x.json"), List.of(tmp)));
		}
	}
}
