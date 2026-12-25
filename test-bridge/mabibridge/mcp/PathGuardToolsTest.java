package mabibridge.mcp;

import static mabibridge.mcp.McpTestCalls.obj;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNotEquals;
import static org.junit.Assert.assertTrue;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collection;
import java.util.List;
import java.util.Locale;
import java.util.function.Function;
import java.util.stream.Collectors;
import java.util.stream.Stream;

import org.junit.After;
import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.junit.runners.Parameterized;
import org.junit.runners.Parameterized.Parameters;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;

import mabibridge.engine.BridgeEngine;
import mabibridge.engine.PathGuard;

/**
 * Every writing tool, every spelling of a protected temp folder: the direct path,
 * UNC loopback ({@code \\localhost\C$\…}, {@code \\127.0.0.1\C$\…}, {@code \\<computer name>\C$\…}) with and without
 * the network opt-in, a junction, a {@code subst} drive, a symbolic link, the 8.3 short name, upper case and a trailing
 * dot. Nothing may appear in the protected folder. Mechanisms this machine does not offer (no admin share, no symlink
 * privilege, no 8.3 names) are replaced by what it does offer; nothing is skipped.
 */
@RunWith(Parameterized.class)
public class PathGuardToolsTest {

	static final boolean WINDOWS = System.getProperty("os.name", "").toLowerCase(Locale.ROOT).contains("win");

	/** A writing tool: name and arguments for a target folder spelled {@code base} (a string, any spelling). */
	record Writer(String tool, Function<String, JsonObject> args) {
		@Override
		public String toString() {
			return tool;
		}
	}

	@Parameters(name = "{0}")
	public static Collection<Object[]> writers() {
		List<Writer> w = List.of(
				new Writer("score_notes", b -> obj("track", 1, "part", "melody", "from_measure", 1, "to_measure", 1,
						"out_json", b + sep() + "n" + sep() + "a.json")),
				new Writer("score_diff", b -> obj("first", "<mmi>", "out_json", b + sep() + "d.json")),
				new Writer("score_edit_notes", b -> obj("track", 1, "part", "melody", "dry_run", true, "edits", com.google.gson.JsonParser
						.parseString("[{\"pos\": \"1:1:0\", \"set\": {\"vel\": 5}}]"), "out_json", b + sep() + "e.json")),
				new Writer("project_save_as", b -> obj("path", b + sep() + "g.mmi")),
				new Writer("score_split_sheets", b -> obj("track", 1, "out_dir", b + sep() + "split")),
				new Writer("score_profile", b -> obj("out_path", b + sep() + "h.json")),
				new Writer("reference_load", b -> obj("path", "<xml>", "out_midi", b + sep() + "i.mid")),
				new Writer("render_wav", b -> obj("name", "r", "out_dir", b + sep() + "render")),
				new Writer("omr_pdf", b -> obj("pdf", "<pdf>", "beam_retry", false, "out_dir", b + sep() + "omr")));
		return w.stream().map(x -> new Object[] { x }).collect(Collectors.toList());
	}

	static String sep() {
		return WINDOWS ? "\\" : "/";
	}

	private final Writer writer;
	private McpTestCalls m;
	private BridgeEngine engine;
	private Path tmp;
	private Path prot;
	private Path free;
	private Path xml;
	private Path mmi;
	private Path pdf;
	private final List<Runnable> cleanup = new ArrayList<>();

	public PathGuardToolsTest(Writer writer) {
		this.writer = writer;
	}

	@Before
	public void setUp() throws Exception {
		tmp = Files.createTempDirectory(Path.of(System.getProperty("java.io.tmpdir")), "guard-");
		prot = Files.createDirectories(tmp.resolve("prot dir"));
		Files.writeString(prot.resolve("keep.txt"), "x");
		free = Files.createDirectories(tmp.resolve("free"));
		engine = new BridgeEngine(BridgeEngine.Config.defaults().withSnapshots(tmp.resolve("snapshots"))
				.withDls(List.of(tmp.resolve("none.dls"))).withProtected(List.of(prot)));
		engine.setAllowNetworkPaths(false);
		m = new McpTestCalls(new ServerState(engine, null), tmp);
		m.ok("project_new", obj("title", "guard"));
		m.ok("track_add", obj("name", "p", "program", 0));
		JsonArray n = new JsonArray();
		n.add(obj("pos", "1:1:0", "len", "4", "pitch", "C4", "vel", 12));
		JsonObject a = obj("track", 1, "part", "melody");
		a.add("notes", n);
		m.ok("score_put_notes", a);
		mmi = tmp.resolve("first.mmi");
		m.ok("project_save_as", obj("path", mmi.toString()));
		xml = tmp.resolve("in.musicxml");
		Files.writeString(xml, OmrToolsTest.sparse(), StandardCharsets.UTF_8);
		pdf = tmp.resolve("page.pdf");
		Files.writeString(pdf, "%PDF-1.4 test");
		OmrToolsTest.fakeAudiveris(m, "unused", null, null, null, null);
	}

	@After
	public void tearDown() {
		OmrTools.testLauncherPrefix = null;
		for (int i = cleanup.size() - 1; i >= 0; i--) {
			cleanup.get(i).run();
		}
	}

	private JsonObject args(String base) {
		JsonObject a = writer.args().apply(base);
		if (a.has("path") && "<xml>".equals(a.get("path").getAsString())) {
			a.addProperty("path", xml.toString());
		}
		if (a.has("first")) {
			a.addProperty("first", mmi.toString());
		}
		if (a.has("pdf")) {
			a.addProperty("pdf", pdf.toString());
		}
		return a;
	}

	private List<String> protListing() throws IOException {
		try (Stream<Path> s = Files.walk(prot)) {
			return s.map(p -> prot.relativize(p).toString()).sorted().collect(Collectors.toList());
		}
	}

	/** The call fails with {@code code} (or, when code is null, fails at all) and the protected folder is unchanged. */
	private void refused(String base, String code, String what) throws IOException {
		List<String> before = protListing();
		Object[] r = m.call(writer.tool(), args(base));
		assertTrue(writer + " " + what + " should be refused: " + r[1], (Boolean) r[0]);
		if (code != null) {
			assertEquals(writer + " " + what + ": " + r[1], code, ((JsonObject) r[1]).get("error").getAsString());
		}
		assertEquals(writer + " " + what + " wrote into the protected folder", before, protListing());
	}

	/** {@code \\host\X$\rest} for a local absolute Windows path. */
	static String unc(String host, Path local) {
		String s = local.toAbsolutePath().toString();
		return "\\\\" + host + "\\" + s.charAt(0) + "$" + s.substring(2);
	}

	/** True when this account can open the loopback admin share of the temp folder's drive. */
	static boolean adminShare(Path local) {
		try {
			return WINDOWS && Files.isDirectory(Path.of(unc("localhost", local)));
		} catch (RuntimeException e) {
			return false;
		}
	}

	@Test
	public void directSpellingIsProtected() throws IOException {
		refused(prot.toString(), "PROTECTED_PATH", "direct");
	}

	@Test
	public void uncLoopbackRefusedByDefault() throws IOException {
		if (!WINDOWS) {
			// no UNC on this platform: '//host/share' is an ordinary absolute path there
			refused(prot.toString(), "PROTECTED_PATH", "direct");
			return;
		}
		String host = System.getenv().getOrDefault("COMPUTERNAME", "localhost");
		for (String h : List.of("localhost", "127.0.0.1", host)) {
			refused(unc(h, prot), PathGuard.NETWORK_PATH, "\\\\" + h + " (default)");
			refused(unc(h, free), PathGuard.NETWORK_PATH, "\\\\" + h + " to a free folder (default)");
		}
	}

	@Test
	public void uncLoopbackWithOptInStillProtected() throws IOException {
		if (!WINDOWS) {
			engine.setAllowNetworkPaths(true);
			refused(prot.toString(), "PROTECTED_PATH", "direct with opt-in");
			return;
		}
		engine.setAllowNetworkPaths(true);
		boolean share = adminShare(prot);
		String host = System.getenv().getOrDefault("COMPUTERNAME", "localhost");
		for (String h : List.of("localhost", "127.0.0.1", host)) {
			// with the admin share the identity check names the folder; without it the write cannot happen at all
			refused(unc(h, prot), share ? "PROTECTED_PATH" : null, "\\\\" + h + " (opt-in)");
			refused(unc(h, prot).toUpperCase(Locale.ROOT), share ? "PROTECTED_PATH" : null, "\\\\" + h + " upper (opt-in)");
		}
	}

	@Test
	public void aliasesOfTheProtectedFolder() throws Exception {
		refused(prot.toString().toUpperCase(Locale.ROOT), "PROTECTED_PATH", "upper case");
		refused(tmp.resolve("free").resolve("..").resolve("prot dir").toString(), "PROTECTED_PATH", "dot-dot");
		if (WINDOWS) {
			refused(prot.toString() + ".", "PROTECTED_PATH", "trailing dot");
		}
		int aliases = 0;
		Path junction = junction(tmp.resolve("jn"), prot);
		if (junction != null) {
			refused(junction.toString(), "PROTECTED_PATH", "junction");
			refused(junction.resolve("deeper").toString(), "PROTECTED_PATH", "junction, new subfolder");
			aliases++;
		}
		Path link = symlink(tmp.resolve("ln"), prot);
		if (link != null) {
			refused(link.toString(), "PROTECTED_PATH", "symbolic link");
			aliases++;
		}
		String drive = subst(tmp);
		if (drive != null) {
			refused(drive + "\\prot dir", "PROTECTED_PATH", "subst drive " + drive);
			aliases++;
		}
		String shortName = shortName(prot);
		if (shortName != null) {
			refused(shortName, "PROTECTED_PATH", "8.3 short name");
		}
		System.err.println("[guard] " + writer + ": junction=" + (junction != null) + " symlink=" + (link != null) + " subst="
				+ drive + " short=" + (shortName != null) + " admin_share=" + adminShare(prot));
		assertTrue("no folder alias could be made on this machine (junction, symlink, subst)", aliases > 0);
	}

	/** Tools that finish in this test server; render_wav (no DLS) and omr_pdf (the stand-in writes nothing) fail later. */
	static final java.util.Set<String> COMPLETES = java.util.Set.of("score_notes", "project_save_as", "score_split_sheets",
			"score_profile", "reference_load", "score_diff", "score_edit_notes");

	/** Passed the guard: success, or (for the two tools above) a failure that is not about the path. */
	private void passedGuard(Object[] r, String what) {
		if (COMPLETES.contains(writer.tool())) {
			assertFalse(writer + " " + what + ": " + r[1], (Boolean) r[0]);
		} else if ((Boolean) r[0]) {
			for (String c : List.of("PROTECTED_PATH", PathGuard.NETWORK_PATH, "BAD_PATH", "BAD_ARGUMENT")) {
				assertNotEquals(writer + " " + what + ": " + r[1], c, code(r));
			}
		}
	}

	@Test
	public void freeFolderStillWorks() throws Exception {
		// ordinary drive-letter path with spaces and Hangul
		Path ok = Files.createDirectories(tmp.resolve("자유 폴더 a"));
		passedGuard(m.call(writer.tool(), args(ok.toString())), "free folder");
		// relative path (server working folder) where the tool accepts one
		if (!writer.tool().equals("render_wav") && !writer.tool().equals("score_profile")) {
			Path rel = Path.of("").toAbsolutePath().relativize(Files.createDirectories(tmp.resolve("rel")));
			assertFalse(rel.isAbsolute());
			passedGuard(m.call(writer.tool(), args(rel.toString())), "relative path");
		}
		if (WINDOWS) {
			// with the opt-in, a UNC loopback path to a folder that is not protected passes the guard
			engine.setAllowNetworkPaths(true);
			Path ok2 = Files.createDirectories(tmp.resolve("unc ok"));
			Object[] u = m.call(writer.tool(), args(unc("localhost", ok2)));
			if (adminShare(ok2)) {
				passedGuard(u, "UNC loopback to a free folder (opt-in)");
				if (COMPLETES.contains(writer.tool())) {
					try (Stream<Path> s = Files.walk(ok2)) {
						assertTrue("UNC write landed in the local folder", s.anyMatch(Files::isRegularFile));
					}
				}
			} else if ((Boolean) u[0]) {
				assertNotEquals(String.valueOf(u[1]), PathGuard.NETWORK_PATH, code(u));
				assertNotEquals(String.valueOf(u[1]), "PROTECTED_PATH", code(u));
			}
		}
	}

	static String code(Object[] r) {
		JsonObject o = (JsonObject) r[1];
		return o.has("error") ? o.get("error").getAsString() : null;
	}

	// ---- aliases that need no admin rights; each one is removed after the test

	private Path junction(Path link, Path target) {
		if (!WINDOWS) {
			return null;
		}
		if (run("cmd", "/c", "mklink", "/J", link.toString(), target.toString()) && Files.isDirectory(link)) {
			cleanup.add(() -> {
				try {
					Files.deleteIfExists(link); // removes the junction itself, not the folder it points to
				} catch (IOException e) {
					run("cmd", "/c", "rmdir", link.toString());
				}
			});
			return link;
		}
		return null;
	}

	private Path symlink(Path link, Path target) {
		try {
			Files.createSymbolicLink(link, target);
			cleanup.add(() -> {
				try {
					Files.deleteIfExists(link);
				} catch (IOException e) {
					// left in the temp folder
				}
			});
			return link;
		} catch (IOException | UnsupportedOperationException | SecurityException e) {
			return null; // no symlink privilege (ordinary Windows account without developer mode)
		}
	}

	/** A free drive letter substituted for {@code dir} (removed after the test), or null. */
	private String subst(Path dir) {
		if (!WINDOWS) {
			return null;
		}
		for (char c = 'Z'; c >= 'M'; c--) {
			String d = c + ":";
			if (Files.exists(Path.of(d + "\\"))) {
				continue;
			}
			if (run("subst", d, dir.toString()) && Files.isDirectory(Path.of(d + "\\"))) {
				cleanup.add(() -> run("subst", d, "/D"));
				return d;
			}
			return null;
		}
		return null;
	}

	/** The 8.3 short spelling of {@code dir} when the volume keeps short names and it differs; else null. */
	static String shortName(Path dir) {
		if (!WINDOWS) {
			return null;
		}
		try {
			Process p = new ProcessBuilder("cmd", "/c", "for", "%I", "in", "(.)", "do", "@echo", "%~sI").directory(dir.toFile())
					.redirectErrorStream(true).start();
			String out = new String(p.getInputStream().readAllBytes(), StandardCharsets.UTF_8).trim();
			p.waitFor();
			if (out.isEmpty() || out.contains("\n") || out.equalsIgnoreCase(dir.toString()) || !Files.isDirectory(Path.of(out))) {
				return null;
			}
			return out;
		} catch (Exception e) {
			return null;
		}
	}

	static boolean run(String... cmd) {
		try {
			Process p = new ProcessBuilder(Arrays.asList(cmd)).redirectErrorStream(true).start();
			p.getInputStream().readAllBytes();
			return p.waitFor() == 0;
		} catch (Exception e) {
			return false;
		}
	}
}
