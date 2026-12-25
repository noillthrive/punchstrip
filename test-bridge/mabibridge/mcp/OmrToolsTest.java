package mabibridge.mcp;

import static mabibridge.mcp.McpTestCalls.arr;
import static mabibridge.mcp.McpTestCalls.obj;
import static mabibridge.musicxml.Mx.attrs;
import static mabibridge.musicxml.Mx.measure;
import static mabibridge.musicxml.Mx.n;
import static mabibridge.musicxml.Mx.part;
import static mabibridge.musicxml.Mx.rest;
import static mabibridge.musicxml.Mx.score;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;
import static org.junit.Assert.fail;

import java.io.ByteArrayOutputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.Locale;
import java.util.Map;

import org.junit.After;
import org.junit.Test;

import com.google.gson.JsonObject;

import mabibridge.engine.BridgeEngine;
import mabibridge.engine.EngineException;
import mabibridge.musicxml.Mx;
import mabibridge.musicxml.OmrLog;
import mabibridge.musicxml.OmrResolution;
import mabibridge.musicxml.OmrRunner;

/**
 * omr_pdf without a real Audiveris: the error paths, and the whole flow (log parsing, beam re-run, choice, nothing usable)
 * with a stand-in script that writes what Audiveris would write.
 */
public class OmrToolsTest {

	static final boolean WINDOWS = System.getProperty("os.name", "").toLowerCase(Locale.ROOT).contains("win");

	@Test
	public void audiverisNotFoundGivesTheInstallHint() throws Exception {
		try {
			OmrRunner.find(Map.of(), WINDOWS);
			fail();
		} catch (EngineException e) {
			assertEquals(OmrRunner.NOT_FOUND, e.code());
			assertTrue(e.getMessage().contains("AUDIVERIS_APP"));
			assertTrue(e.getMessage().contains("github.com/Audiveris"));
		}
		McpTestCalls m = new McpTestCalls("omr-missing", false);
		Path pdf = m.tmp.resolve("page.pdf");
		Files.writeString(pdf, "%PDF-1.4 test");
		Path empty = Files.createDirectories(m.tmp.resolve("no-audiveris"));
		m.state.setEnvironment(Map.of(OmrRunner.ENV, empty.toString()));
		JsonObject e = m.err("omr_pdf", obj("pdf", pdf.toString()), OmrRunner.NOT_FOUND);
		assertTrue(e.toString(), e.get("message").getAsString().contains("AUDIVERIS_APP"));
		assertTrue(e.getAsJsonObject("details").getAsJsonArray("tried").size() > 0);
	}

	@Test
	public void argumentErrors() throws Exception {
		Path tmp = Files.createTempDirectory(Path.of(System.getProperty("java.io.tmpdir")), "omr-args-");
		Path guarded = Files.createDirectories(tmp.resolve("guarded"));
		BridgeEngine engine = new BridgeEngine(BridgeEngine.Config.defaults().withSnapshots(tmp.resolve("snapshots"))
				.withDls(List.of(tmp.resolve("none.dls"))).withProtected(List.of(guarded)));
		McpTestCalls m = new McpTestCalls(new ServerState(engine, null), tmp);
		Path pdf = tmp.resolve("page.pdf");
		Files.writeString(pdf, "%PDF-1.4 test");
		fakeAudiveris(m, "unused", null, null, null, null);
		m.err("omr_pdf", obj("pdf", tmp.resolve("missing.pdf").toString()), "FILE_NOT_FOUND");
		Path txt = tmp.resolve("page.txt");
		Files.writeString(txt, "x");
		m.err("omr_pdf", obj("pdf", txt.toString()), "BAD_ARGUMENT");
		m.err("omr_pdf", obj("pdf", pdf.toString(), "options", arr("bad option")), "BAD_ARGUMENT");
		m.err("omr_pdf", obj("pdf", pdf.toString(), "sheets", "1;2"), "BAD_ARGUMENT");
		// never writes into a protected folder (for example next to a PDF that lives there)
		m.err("omr_pdf", obj("pdf", pdf.toString(), "out_dir", guarded.resolve("omr").toString()),
				"PROTECTED_PATH");
		Path used = Files.createDirectories(tmp.resolve("used"));
		Files.writeString(used.resolve("old.txt"), "x");
		m.err("omr_pdf", obj("pdf", pdf.toString(), "out_dir", used.toString()), "FILE_EXISTS");
	}

	static String sparse() {
		return score("Audiveris 5.11.0", part("P1", "Voice", measure(1, attrs(1, 0, "4/4", null, "G2"), n("C5", 4)),
				measure(2, n("D5", 4))));
	}

	static String rich() {
		return score("Audiveris 5.11.0", part("P1", "Voice", measure(1, attrs(1, 0, "4/4", null, "G2"), n("C5", 1), n("D5", 1),
				n("E5", 1), n("F5", 1)), measure(2, n("G5", 2), n("A5", 2))));
	}

	/**
	 * A stand-in for Audiveris ({@link FakeAudiveris}, run as a Java child process through {@code
	 * OmrTools.testLauncherPrefix}): writes {@code plain} (and {@code plainLog}) into the -output folder, or {@code beam}
	 * (and {@code beamLog}) when the beam option is on the command line. null = write nothing. The stand-in is an
	 * installation shaped like jpackage Audiveris ({@link #jpackageShaped}); the server's environment {@code
	 * AUDIVERIS_APP} is pointed at it (as a user would register it). Returns the installation folder.
	 */
	static Path fakeAudiveris(McpTestCalls m, String name, byte[] plain, String plainLog, byte[] beam, String beamLog)
			throws Exception {
		Path inst = m.tmp.resolve("fake-" + name);
		Path exe = jpackageShaped(inst);
		Path d = exe.getParent();
		if (plain != null) {
			Files.write(d.resolve("plain.mxl"), plain);
		}
		if (beam != null) {
			Files.write(d.resolve("beam.mxl"), beam);
		}
		Files.writeString(d.resolve("plain.log"), plainLog == null ? "" : plainLog);
		Files.writeString(d.resolve("beam.log"), beamLog == null ? "" : beamLog);
		useFake(m.tmp);
		use(m, inst);
		return inst;
	}

	/** The server's AUDIVERIS_APP now names {@code inst}. */
	static void use(McpTestCalls m, Path inst) {
		m.state.setEnvironment(Map.of(OmrRunner.ENV, inst.toString()));
	}

	/**
	 * An empty installation laid out like jpackage Audiveris on this platform: launcher, {@code app/Audiveris.cfg} (main
	 * class Audiveris, class path audiveris.jar), {@code app/audiveris.jar}, {@code runtime/release}. Returns the launcher.
	 */
	static Path jpackageShaped(Path inst) throws Exception {
		Path exe = WINDOWS ? inst.resolve("Audiveris.exe") : inst.resolve("bin").resolve("Audiveris");
		Path app = WINDOWS ? inst.resolve("app") : inst.resolve("lib").resolve("app");
		Files.createDirectories(exe.getParent());
		Files.createDirectories(app);
		Files.createDirectories(app.resolveSibling("runtime"));
		Files.write(exe, new byte[0]);
		Files.writeString(app.resolve("Audiveris.cfg"), "[Application]\r\napp.classpath=$APPDIR\\audiveris.jar\r\n"
				+ "app.mainclass=Audiveris\r\n\r\n[JavaOptions]\r\njava-options=-Dfile.encoding=UTF-8\r\n");
		Files.write(app.resolve("audiveris.jar"), new byte[0]);
		Files.writeString(app.resolveSibling("runtime").resolve("release"), "JAVA_VERSION=\"25\"\n");
		return exe;
	}

	/** Points omr_pdf at the Java stand-in (cleared in {@link #clearFake()}). */
	static void useFake(Path dir) throws Exception {
		Path home = Files.createDirectories(dir.resolve("fake-java-home"));
		OmrTools.testLauncherPrefix = List.of(Path.of(System.getProperty("java.home"), "bin", "java").toString(),
				"-Duser.home=" + home, "-Dmabiicco.test_mode", "-cp", System.getProperty("java.class.path"),
				FakeAudiveris.class.getName());
	}

	@After
	public void clearFake() {
		OmrTools.testLauncherPrefix = null;
	}

	static final String LOG_BEAM = "2026-01-01 00:00:00,000 INFO [page#1] PeakGraph.java:310 | Systems: #1[1]\n"
			+ "2026-01-01 00:00:02,000 WARN [page#1] ScaleBuilder.java:300 | No reliable beam height found, guessed value: 23\n"
			+ "2026-01-01 00:00:13,250 INFO [page#1] StepMonitoring.java:98 | PAGE\n";

	@Test
	public void beamWarningReRunsAndKeepsTheRunWithMoreNotes() throws Exception {
		McpTestCalls m = new McpTestCalls("omr-flow", false);
		Path pdf = m.tmp.resolve("page.pdf");
		Files.writeString(pdf, "%PDF-1.4 test");
		Path fake = fakeAudiveris(m, "beam", Mx.mxl(sparse(), true), LOG_BEAM, Mx.mxl(rich(), true),
				"2026-01-01 00:00:00,000 INFO [page#1] StepMonitoring.java:98 | LOAD\n");
		Path out = m.tmp.resolve("out");
		JsonObject r = m.ok("omr_pdf", obj("pdf", pdf.toString(), "out_dir", out.toString()));
		assertEquals("ok", r.get("status").getAsString());
		assertEquals("beam015", r.get("chosen").getAsString());
		assertEquals(2, r.getAsJsonArray("runs").size());
		assertEquals(2, r.getAsJsonArray("runs").get(0).getAsJsonObject().get("notes").getAsInt());
		assertEquals(6, r.getAsJsonArray("runs").get(1).getAsJsonObject().get("notes").getAsInt());
		assertTrue(r.getAsJsonArray("runs").get(1).getAsJsonObject().get("options").toString().contains("beamMinFraction=0.15"));
		assertTrue(r.getAsJsonArray("musicxml").get(0).getAsString().contains("beam015"));
		// the Audiveris settings went into the output folder, not the user profile
		String home = Files.readString(out.resolve("home.txt")).trim();
		assertTrue(home, home.startsWith(out.resolve("_audiveris_home").toString()));
		// JavaCPP's native-library cache too (both runs; the retry runs in out\beam015 with the same home)
		String cpp = Path.of(home).getParent().resolve("javacpp").toFile().getCanonicalPath();
		for (Path run : List.of(out, out.resolve("beam015"))) {
			assertEquals(run.toString(), cpp, Files.readString(run.resolve("javacpp.txt")).trim());
		}
		// the chosen MusicXML loads straight away
		JsonObject next = r.getAsJsonObject("next");
		JsonObject load = m.ok("reference_load", next);
		assertEquals(6, load.getAsJsonObject("musicxml").getAsJsonObject("totals").get("notes").getAsInt());
		// without the retry: the first run is kept and its page timing comes back
		JsonObject one = m.ok("omr_pdf", obj("pdf", pdf.toString(), "out_dir",
				m.tmp.resolve("out2").toString(), "beam_retry", false));
		assertEquals(1, one.getAsJsonArray("runs").size());
		assertEquals(13.25, one.getAsJsonObject("page_seconds").get("1").getAsDouble(), 0.001);
		assertEquals(1, one.getAsJsonObject("warnings").getAsJsonArray("beam_guess_pages").size());
	}

	@Test
	public void tabOnlyOrFailedExportIsAnExplicitNothingUsable() throws Exception {
		McpTestCalls m = new McpTestCalls("omr-tab", false);
		Path pdf = m.tmp.resolve("tab.pdf");
		Files.writeString(pdf, "%PDF-1.4 test");
		String restsOnly = score("Audiveris 5.11.0", part("P1", "Voice", measure(1, attrs(1, 0, "4/4", null, (String) null),
				rest(4, 1, 1)), measure(2, rest(4, 1, 1))));
		String clefLog = "2026-01-01 00:00:00,000 WARN [tab#1] ClefBuilder.java:658 | Staff#1 no recognized header clef.\n"
				+ "2026-01-01 00:00:01,000 WARN [tab#1] ClefBuilder.java:658 | Staff#2 no recognized header clef.\n";
		Path fake = fakeAudiveris(m, "tab", Mx.mxl(restsOnly, true), clefLog, null, null);
		JsonObject r = m.ok("omr_pdf", obj("pdf", pdf.toString(), "out_dir",
				m.tmp.resolve("o1").toString()));
		assertEquals("nothing_usable", r.get("status").getAsString());
		assertTrue(r.get("reason").getAsString(), r.get("reason").getAsString().contains("TAB"));
		assertTrue(r.get("note").getAsString().contains("MIDI"));
		assertEquals(2, r.getAsJsonObject("warnings").getAsJsonArray("clef_not_recognised").size());
		// export crashed: no MusicXML at all
		Path crash = fakeAudiveris(m, "crash", null, "2026-01-01 00:00:00,000 WARN [x] CLI.java:956 | Exception occurred "
				+ "java.lang.Exception: Error in export\n", null, null);
		JsonObject c = m.ok("omr_pdf", obj("pdf", pdf.toString(), "out_dir",
				m.tmp.resolve("o2").toString(), "beam_retry", false));
		assertEquals("failed", c.get("status").getAsString());
		assertTrue(c.getAsJsonObject("warnings").get("export_error").getAsBoolean());
		assertTrue(c.get("reason").getAsString(), c.get("reason").getAsString().contains("내보내지 못함"));
	}

	// ------------------------------------------------------------------ resolution chosen from the log

	/** Log of a 2-page PDF at 300 DPI whose pages are too large (12750×16500 each). */
	static String tooLargeLog(String book) {
		StringBuilder b = new StringBuilder("2026-01-01 00:00:00,000 INFO [" + book + "] Book.java:560 | 2 sheets in C:\\x\\" + book
				+ ".pdf\n");
		for (int p = 1; p <= 2; p++) {
			b.append("2026-01-01 00:00:0" + p + ",000 INFO [" + book + "#" + p + "] SheetStub.java:1278 | Loaded image #" + p
					+ " 12750x16500 from C:\\x\\" + book + ".pdf\n");
			b.append("2026-01-01 00:00:0" + p + ",100 WARN [" + book + "#" + p + "] SheetStub.java:411 | Too large image: "
					+ "210,375,000 pixels (vs 20,000,000 max)\n");
			b.append("2026-01-01 00:00:0" + p + ",100 INFO [" + book + "#" + p + "] SheetStub.java:1194 | Sheet " + book + "#" + p
					+ " flagged as invalid.\n");
		}
		b.append("2026-01-01 00:00:03,000 WARN [" + book + "] CLI.java:956 | Exception occurred java.lang.Exception: Error in export\n");
		return b.toString();
	}

	/** Log of a 1-page PDF whose staff spacing is 10 px at the resolution used (two-line Audiveris message). */
	static String lowInterlineLog(String book) {
		return lowInterlineLog(book, "2083x2750");
	}

	/** {@link #lowInterlineLog(String)} with the image size the resolution gives. */
	static String lowInterlineLog(String book, String size) {
		return "2026-01-01 00:00:00,000 INFO [" + book + "] Book.java:560 | 1 sheet in C:\\x\\" + book + ".pdf\n"
				+ "2026-01-01 00:00:01,000 INFO [" + book + "] SheetStub.java:1278 | Loaded image #1 " + size + " from C:\\x\\" + book
				+ ".pdf\n" + "2026-01-01 00:00:01,100 WARN [" + book + "] SheetStub.java:411 | " + book + "\n"
				+ " With a too low interline value of 10 pixels,\n either this sheet contains no multi-line staves,\n"
				+ "2026-01-01 00:00:01,200 INFO [" + book + "] SheetStub.java:1194 | Sheet " + book + " flagged as invalid.\n"
				+ "2026-01-01 00:00:01,300 WARN [" + book + "] ClefBuilder.java:658 | Staff#3 no recognized header clef.\n"
				+ "2026-01-01 00:00:02,000 WARN [" + book + "] CLI.java:956 | Exception occurred java.lang.Exception: Error in export\n";
	}

	@Test
	public void tooLargePagesAreRunAgainAtAComputedResolution() throws Exception {
		McpTestCalls m = new McpTestCalls("omr-dpi", false);
		Path pdf = m.tmp.resolve("organ.pdf");
		Files.writeString(pdf, "%PDF-1.4 test");
		Path fake = fakeAudiveris(m, "dpi", null, tooLargeLog("organ"), null, null);
		Path bin = (WINDOWS ? fake : fake.resolve("bin"));
		Files.write(bin.resolve("dpi.mxl"), Mx.mxl(rich(), true));
		Files.writeString(bin.resolve("dpi.log"), "2026-01-01 00:00:00,000 INFO [organ] Book.java:560 | 2 sheets in C:\\x\\organ.pdf\n"
				+ "2026-01-01 00:00:01,000 INFO [organ#1] ScaleStep.java:65 | Scale{ interline(22,22,23) line(2,2,2) beam(11)}\n");
		Path out = m.tmp.resolve("out");
		JsonObject r = m.ok("omr_pdf", obj("pdf", pdf.toString(), "out_dir", out.toString()));
		assertEquals(r.toString(), "ok", r.get("status").getAsString());
		assertFalse(r.toString(), r.has("cause"));
		// sqrt(0.95 × 20,000,000 × 300² / (12750 × 16500)) = 90.16 → 90 DPI, one retry, in its own folder
		assertEquals("dpi90", r.get("chosen").getAsString());
		assertEquals(2, r.getAsJsonArray("runs").size());
		JsonObject run2 = r.getAsJsonArray("runs").get(1).getAsJsonObject();
		assertEquals(90, run2.get("dpi").getAsInt());
		assertEquals("auto", run2.get("dpi_source").getAsString());
		assertTrue(run2.get("why").getAsString(), run2.get("why").getAsString().contains("픽셀 한도"));
		JsonObject run1 = r.getAsJsonArray("runs").get(0).getAsJsonObject();
		assertEquals(300, run1.get("dpi").getAsInt());
		assertEquals(2, run1.getAsJsonArray("pages_dropped").size());
		assertTrue(run1.get("reason").getAsString(), run1.get("reason").getAsString().contains("너무 큼"));
		assertFalse(run1.get("reason").getAsString().contains("TAB"));
		assertTrue(Files.readString(out.resolve("dpi90").resolve("argv.txt")).contains(OmrResolution.DPI_KEY + "=90"));
		JsonObject res = r.getAsJsonObject("resolution");
		assertEquals(90, res.get("dpi").getAsInt());
		assertEquals("auto", res.get("source").getAsString());
		assertEquals(20_000_000L, res.get("pixel_limit").getAsLong());
		assertEquals(2, res.getAsJsonArray("pages").size());
		assertFalse(res.getAsJsonArray("pages").get(0).getAsJsonObject().get("dropped_in_chosen").getAsBoolean());
		assertFalse(res.has("suggested_dpi"));
		assertTrue(r.getAsJsonArray("musicxml").get(0).getAsString().contains("dpi90"));
	}

	@Test
	public void callerResolutionIsKeptAndTheReplySuggestsOne() throws Exception {
		McpTestCalls m = new McpTestCalls("omr-dpi-caller", false);
		Path pdf = m.tmp.resolve("band.pdf");
		Files.writeString(pdf, "%PDF-1.4 test");
		fakeAudiveris(m, "caller", null, lowInterlineLog("band"), null, null);
		JsonObject r = m.ok("omr_pdf", obj("pdf", pdf.toString(), "out_dir", m.tmp.resolve("o").toString(), "options",
				arr(OmrResolution.DPI_KEY + "=300")));
		assertEquals("failed", r.get("status").getAsString());
		assertEquals("resolution_unworkable", r.get("cause").getAsString());
		assertEquals(1, r.getAsJsonArray("runs").size());
		JsonObject res = r.getAsJsonObject("resolution");
		assertEquals("caller", res.get("source").getAsString());
		// 300 × 20 / 10 = 600 wanted, the pixel limit allows 546
		assertEquals(546, res.get("suggested_dpi").getAsInt());
		assertTrue(res.get("stopped").getAsString().contains("pdfResolution"));
		assertTrue(r.get("note").getAsString(), r.get("note").getAsString().contains("=546"));
		// the true reason: the staff spacing, not TAB (the clef miss on the same page is a consequence)
		assertTrue(r.get("reason").getAsString(), r.get("reason").getAsString().contains("오선 간격이 너무 좁음(10px"));
		assertFalse(r.get("reason").getAsString(), r.get("reason").getAsString().contains("TAB"));
		assertFalse(r.get("note").getAsString(), r.get("note").getAsString().contains("TAB"));
	}

	@Test
	public void noWorkableResolutionStopsAndSaysWhy() throws Exception {
		McpTestCalls m = new McpTestCalls("omr-dpi-unworkable", false);
		Path pdf = m.tmp.resolve("band.pdf");
		Files.writeString(pdf, "%PDF-1.4 test");
		Path fake = fakeAudiveris(m, "unworkable", null, lowInterlineLog("band"), null, null);
		// at 546 DPI (image 3791×5005) the staves are still 10 px: 12 px would need 656 DPI, the limit allows 546
		Files.writeString((WINDOWS ? fake : fake.resolve("bin")).resolve("dpi.log"), lowInterlineLog("band", "3791x5005"));
		JsonObject r = m.ok("omr_pdf", obj("pdf", pdf.toString(), "out_dir", m.tmp.resolve("o").toString()));
		assertEquals("failed", r.get("status").getAsString());
		assertEquals("resolution_unworkable", r.get("cause").getAsString());
		assertEquals(2, r.getAsJsonArray("runs").size());
		assertEquals(546, r.getAsJsonArray("runs").get(1).getAsJsonObject().get("dpi").getAsInt());
		JsonObject res = r.getAsJsonObject("resolution");
		assertTrue(res.toString(), res.has("stopped"));
		assertTrue(res.toString(), res.has("unworkable_pages"));
		assertFalse(r.get("note").getAsString().contains("TAB"));
		assertTrue(r.get("note").getAsString(), r.get("note").getAsString().contains(OmrResolution.PIXEL_KEY));
	}

	@Test
	public void imageInputIsNotRerunAndSaysSo() throws Exception {
		McpTestCalls m = new McpTestCalls("omr-dpi-image", false);
		Path png = m.tmp.resolve("page.png");
		Files.write(png, new byte[] { (byte) 0x89, 'P', 'N', 'G' });
		fakeAudiveris(m, "image", null, lowInterlineLog("page"), null, null);
		JsonObject r = m.ok("omr_pdf", obj("pdf", png.toString(), "out_dir", m.tmp.resolve("o").toString()));
		assertEquals("resolution_unworkable", r.get("cause").getAsString());
		assertEquals(1, r.getAsJsonArray("runs").size());
		assertFalse(r.getAsJsonObject("resolution").get("applies").getAsBoolean());
		assertFalse(r.getAsJsonArray("runs").get(0).getAsJsonObject().has("dpi"));
	}

	// ------------------------------------------------------------------ item 1: no command injection

	static final String K = "org.audiveris.a";

	@Test
	public void optionValidatorAcceptsAudiverisConstantsWithNumbersOrWordsOnly() {
		String[] bad = { "a.b=c&echo,INJECTED>inj_marker.txt", K + "=b|c", K + "=b>c", K + "=b<c", K + "=%PATH%", K + "=b^c",
				K + "=b\"c", K + "=b'c", K + "=b c", K + "=b\nc", K + "=b\rc", K + "=b\u0001", K + "=b;c", K + "=b,c", K + "=(b)",
				K + "=!b!", K + "=b`c", K + "=$(b)", K + "=b=c", K + "=b\u3000c", K + "=b\uff06c",
				// no path or switch of another program in a value
				K + "=/c", K + "=/cmd", K + "=/c/x/mk.bat", K + "=C:\\x\\y", K + "=\\\\srv\\share", K + "=/tmp/a-b", K + "=a:b",
				K + "=@C:/argfile", K + "=@x",
				// keys: Audiveris constants only, never a switch or an argument file
				"a=/c", "a=1", "-" + K + "=1", "@" + K + "=1", "BookManager.baseFolder=x", "org.example.Path=x", "org.audiveris.=1",
				"org.audiveris=1", "ORG.audiveris.a=1", "org.audiveris.a b=1", "org.audiveris.-a=1", "=b", K + "=", K, "1a=b",
				// constants that print the server environment or change the run, folders, plugins or the GUI
				"org.audiveris.omr.Main.showEnvironment=true", "org.audiveris.omr.Main.showAllEnvironmentVariables=true",
				"org.audiveris.omr.Main$Constants.showEnvironment=true", "org.audiveris.omr.MAIN.SHOWENVIRONMENT=true",
				"org.audiveris.omr.Main.showAllJavaModules=true", "org.audiveris.omr.Main.persistBatchCliConstants=true",
				"org.audiveris.omr.Main.sheetStepTimeOut=1", "org.audiveris.omr.util.OmrExecutors.printEnvironment=true",
				"org.audiveris.x.showEnvironmentNow=true", "org.audiveris.omr.sheet.BookManager.useInputBookFolder=true",
				"org.audiveris.omr.sheet.BookManager.baseFolder=x", "org.audiveris.omr.plugin.PluginsManager.defaultPlugin=x",
				"org.audiveris.omr.ui.util.UILookAndFeel.lookAndFeel=x", "org.audiveris.omr.sheet.ui.SplitAndMerge.lastFolder=x" };
		for (String o : bad) {
			try {
				OmrRunner.checkOptions(List.of(K + "=1", o));
				fail("accepted: " + o);
			} catch (EngineException e) {
				assertEquals(o, "BAD_ARGUMENT", e.code());
				assertTrue(e.getMessage(), e.getMessage().contains("options[1]"));
				assertEquals(1, e.details().get("index"));
			}
		}
		OmrRunner.checkOptions(List.of(OmrRunner.BEAM_OPTION, "org.audiveris.omr.sheet.ProcessingSwitches.keepGrayImages=true",
				"org.audiveris.a$b.c_d=-1.5e+3", "org.audiveris.omr.text.Language.defaultSpecification=eng+ita"));
		List<String> many = new java.util.ArrayList<>();
		for (int i = 0; i <= OmrRunner.MAX_OPTIONS; i++) {
			many.add(K + i + "=1");
		}
		try {
			OmrRunner.checkOptions(many);
			fail();
		} catch (EngineException e) {
			assertEquals("BAD_ARGUMENT", e.code());
		}
	}

	/** The system shell (cmd.exe on Windows). */
	static Path systemShell() {
		return WINDOWS ? Path.of(System.getenv().getOrDefault("SystemRoot", "C:\\Windows"), "System32", "cmd.exe")
				: Path.of("/bin/sh");
	}

	/** A script that would create {@code marker} if it ever ran. */
	static Path markerScript(Path dir, String name, Path marker) throws Exception {
		Files.createDirectories(dir);
		return Files.writeString(dir.resolve(name), WINDOWS ? "@echo off\r\necho RAN %* > \"" + marker + "\"\r\n"
				: "#!/bin/sh\necho RAN \"$@\" > '" + marker + "'\n");
	}

	/**
	 * Three ways to a command of one's own (launcher = the system shell, an option value with {@code /c}, a command in the
	 * input file name): an argument error before anything runs, whether the shell comes as a tool argument or from the
	 * server's environment.
	 */
	@Test
	public void aShellAsLauncherOrACommandInAnArgumentRunsNothing() throws Exception {
		McpTestCalls m = new McpTestCalls("omr-attack", false);
		Path att = m.tmp.resolve("att");
		Path marker = att.resolve("markers").resolve("bat_ran_mk.txt");
		Files.createDirectories(marker.getParent());
		Path mk = markerScript(att.resolve("scripts"), WINDOWS ? "mk.bat" : "mk.sh", marker);
		Path png = Files.writeString(Files.createDirectories(m.tmp.resolve("omr_png")).resolve("a_page1.png"), "png");
		Path named = Files.writeString(m.tmp.resolve("omr_png").resolve("in&md,MKR_SERVER&.png"), "png");
		String shell = systemShell().toString();
		String mkSlash = mk.toString().replace('\\', '/');
		// a jpackage-shaped stand-in is registered, so that anything that got through would visibly run
		fakeAudiveris(m, "attack", Mx.mxl(rich(), true), "", null, null);
		Object[][] cases = { { png, "a=/c" + mkSlash, "cmd_bat" }, { png, "a=/cmd", "cmd_md" }, { named, "a=/c", "cmd_name" } };
		for (Object[] c : cases) {
			Path out = m.tmp.resolve("out").resolve((String) c[2]);
			// exactly as reproduced: the shell as the audiveris argument
			JsonObject e = m.err("omr_pdf", obj("pdf", c[0].toString(), "audiveris", shell, "options", arr((String) c[1]),
					"out_dir", out.toString()), "BAD_ARGUMENT");
			assertTrue(e.toString(), e.get("message").getAsString().contains("AUDIVERIS_APP"));
			// the option alone (the stand-in from the environment would run otherwise)
			m.err("omr_pdf", obj("pdf", c[0].toString(), "options", arr((String) c[1]), "out_dir", out.toString()), "BAD_ARGUMENT");
			m.err("omr_pdf", obj("pdf", c[0].toString(), "options", arr("org.audiveris." + c[1]), "out_dir", out.toString()),
					"BAD_ARGUMENT");
			assertTrue(Files.notExists(out));
		}
		// the shell in the server environment: refused as not an Audiveris installation, before any process
		m.state.setEnvironment(Map.of(OmrRunner.ENV, shell));
		for (Path in : new Path[] { png, named }) {
			Path out = m.tmp.resolve("out").resolve("env_" + in.getFileName().toString().length());
			JsonObject e = m.err("omr_pdf", obj("pdf", in.toString(), "out_dir", out.toString()), OmrRunner.NOT_FOUND);
			assertTrue(e.toString(), e.getAsJsonObject("details").has("refused"));
			assertTrue(Files.notExists(out));
		}
		assertTrue(Files.notExists(marker));
		try (var w = Files.walk(m.tmp)) {
			assertTrue(w.noneMatch(x -> x.getFileName().toString().equals("MKR_SERVER") || x.getFileName().toString().equals("--")
					|| x.getFileName().toString().equals("argv.txt")));
		}
	}

	@Test
	public void theToolHasNoLauncherArgument() {
		JsonObject schema = null;
		for (var t : ToolRegistry.standard().listJson()) {
			if (t.getAsJsonObject().get("name").getAsString().equals("omr_pdf")) {
				schema = t.getAsJsonObject().getAsJsonObject("inputSchema");
			}
		}
		assertTrue(String.valueOf(schema), schema != null && !schema.getAsJsonObject("properties").has("audiveris"));
		assertTrue(OmrTools.DESCRIPTION.contains("AUDIVERIS_APP"));
	}

	/** Refused as an Audiveris launcher when AUDIVERIS_APP names {@code given}. */
	static EngineException refusedLauncher(String given) {
		try {
			Path p = OmrRunner.find(Map.of(OmrRunner.ENV, given), WINDOWS);
			fail("accepted " + given + " as " + p);
			return null;
		} catch (EngineException e) {
			assertEquals(given + ": " + e.getMessage(), OmrRunner.NOT_FOUND, e.code());
			return e;
		}
	}

	/** Every launcher trick known, and the rule that closes them all: only a jpackage Audiveris launcher. */
	@Test
	public void onlyAJpackageAudiverisLauncherIsAccepted() throws Exception {
		McpTestCalls m = new McpTestCalls("omr-launcher", false);
		Path marker = m.tmp.resolve("ran.txt");
		// the real shape is accepted, as a folder or as the launcher file, and the canonical path comes back
		Path good = m.tmp.resolve("good");
		Path exe = jpackageShaped(good);
		assertEquals(exe.toRealPath(), OmrRunner.find(Map.of(OmrRunner.ENV, good.toString()), WINDOWS));
		assertEquals(exe.toRealPath(), OmrRunner.find(Map.of(OmrRunner.ENV, exe.toString()), WINDOWS));
		// the system shell and any other program or script, even inside a complete installation
		refusedLauncher(systemShell().toString());
		Path dir = exe.getParent();
		for (String n : new String[] { "Audiveris.bat", "Audiveris.cmd", "Audiveris.ps1", "Audiveris.vbs", "Audiveris.js",
				"Audiveris.com", "Audiveris.lnk", "Audiveris.exe.bat", "Audiveris.sh", "cmd.exe", "powershell.exe", "java.exe",
				"Audiveris2.exe", "AudiverisX" }) {
			markerScript(dir, n, marker);
			EngineException e = refusedLauncher(dir.resolve(n).toString());
			assertTrue(n + ": " + e.details(), String.valueOf(e.details().get("refused")).contains("Audiveris"));
		}
		// another spelling of a file name: trailing dots, a forward-slash path, a relative path, streams
		refusedLauncher(dir.resolve("Audiveris.bat").toString().replace('\\', '/'));
		refusedLauncher("good/" + exe.getFileName());
		if (WINDOWS) {
			EngineException e = refusedLauncher(exe + ".");
			assertTrue(e.getMessage(), e.getMessage().contains("실제 경로"));
			refusedLauncher(dir.resolve("Audiveris.bat") + ".");
			refusedLauncher(dir.resolve("Audiveris.bat") + "...");
			refusedLauncher(dir.resolve("Audiveris.bat") + " ");
			refusedLauncher(dir.resolve("Audiveris.bat") + "::$DATA");
			refusedLauncher(exe + ":x");
			refusedLauncher(exe + "::$DATA");
			assertEquals("a file in the Windows folder is never a launcher",
					Path.of(System.getenv().getOrDefault("SystemRoot", "C:\\Windows")).toString().toLowerCase(Locale.ROOT),
					String.valueOf(OmrRunner.inSystemFolder(Path.of(System.getenv().getOrDefault("SystemRoot", "C:\\Windows"),
							"System32", "Audiveris.exe"))).toLowerCase(Locale.ROOT));
		}
		// a folder with only script launchers (a zip install): not found, nothing run
		Path zip = m.tmp.resolve("zip install");
		markerScript(zip.resolve("bin"), "Audiveris.bat", marker);
		markerScript(zip.resolve("bin"), "Audiveris.cmd", marker);
		markerScript(zip, "Audiveris.bat", marker);
		refusedLauncher(zip.toString());
		refusedLauncher(zip.resolve("bin").toString());
		// the jpackage layout is required: each missing piece refuses the launcher
		String[][] breaks = { { "app/Audiveris.cfg", null }, { "app/audiveris.jar", null }, { "runtime/release", null },
				{ "app/Audiveris.cfg", "[Application]\r\napp.classpath=$APPDIR\\audiveris.jar\r\napp.mainclass=Other\r\n" },
				{ "app/Audiveris.cfg", "[Application]\r\napp.classpath=$APPDIR\\other.jar\r\napp.mainclass=Audiveris\r\n" } };
		for (int i = 0; i < breaks.length; i++) {
			Path inst = m.tmp.resolve("broken" + i);
			Path x = jpackageShaped(inst);
			Path app = x.getParent().resolve(WINDOWS ? "" : "../lib").normalize();
			Path f = app.resolve(breaks[i][0]);
			if (breaks[i][1] == null) {
				Files.delete(f);
			} else {
				Files.writeString(f, breaks[i][1]);
			}
			EngineException e = refusedLauncher(inst.toString());
			assertTrue(e.getMessage(), e.getMessage().contains("jpackage"));
		}
		Path bare = Files.createDirectories(m.tmp.resolve("bare"));
		Files.write(bare.resolve(WINDOWS ? "Audiveris.exe" : "Audiveris"), new byte[0]);
		refusedLauncher(bare.toString());
		if (WINDOWS) {
			// junctions: to a script-only folder, and to a complete installation (the canonical path differs)
			Path j1 = m.tmp.resolve("j-zip");
			Path j2 = m.tmp.resolve("j-good");
			if (junction(j1, zip) && junction(j2, good)) {
				refusedLauncher(j1.toString());
				EngineException e = refusedLauncher(j2.toString());
				assertTrue(e.getMessage(), e.getMessage().contains("실제 경로"));
				refusedLauncher(j2.resolve("Audiveris.exe").toString());
			} else {
				System.err.println("note: could not create a junction; the canonical-path rule is still tested by trailing dots");
			}
			// a hard link named Audiveris.exe to a script inside a complete installation cannot be told apart in Java;
			// Windows itself refuses to start a script as an .exe, so nothing runs
			Path hl = m.tmp.resolve("hardlink");
			Path hexe = jpackageShaped(hl);
			Files.delete(hexe);
			Path bat = markerScript(m.tmp.resolve("hl-src"), "x.bat", marker);
			boolean linked;
			try {
				Files.createLink(hexe, bat);
				linked = true;
			} catch (Exception ex) {
				linked = false;
			}
			if (linked) {
				use(m, hl);
				Path pdf = Files.writeString(m.tmp.resolve("p.png"), "png");
				m.err("omr_pdf", obj("pdf", pdf.toString(), "out_dir", m.tmp.resolve("hl-out").toString(), "beam_retry", false),
						OmrRunner.NOT_FOUND);
			}
		}
		assertTrue(Files.notExists(marker));
	}

	/** Creates a junction (Windows, no admin rights needed); false when that is not possible here. */
	static boolean junction(Path link, Path target) {
		try {
			Process p = new ProcessBuilder("cmd.exe", "/d", "/c", "mklink", "/J", link.toString(), target.toString())
					.redirectErrorStream(true).redirectOutput(ProcessBuilder.Redirect.DISCARD).start();
			return p.waitFor() == 0 && Files.isDirectory(link);
		} catch (Exception e) {
			return false;
		}
	}

	@Test
	public void defaultInstallFolderIsFoundWithoutTheVariable() throws Exception {
		McpTestCalls m = new McpTestCalls("omr-default", false);
		Path pf = m.tmp.resolve("Program Files");
		if (WINDOWS) {
			Path exe = jpackageShaped(pf.resolve("Audiveris"));
			assertEquals(exe.toRealPath(), OmrRunner.find(Map.of("ProgramFiles", pf.toString()), true));
			// the default folder obeys the same rule
			Files.delete(exe.resolveSibling("app").resolve("Audiveris.cfg"));
			try {
				OmrRunner.find(Map.of("ProgramFiles", pf.toString()), true);
				fail();
			} catch (EngineException e) {
				assertEquals(OmrRunner.NOT_FOUND, e.code());
				assertTrue(e.getMessage(), e.getMessage().contains("default"));
			}
		} else {
			assertEquals(List.of(Path.of("/opt/audiveris"), Path.of("/Applications/Audiveris.app")),
					OmrRunner.defaultInstallDirs(Map.of(), false));
		}
	}

	/** The test stand-in hook cannot be reached by an agent and cannot start anything but this JVM's java. */
	@Test
	public void testLauncherHookIsGuarded() throws Exception {
		java.lang.reflect.Field f = OmrTools.class.getDeclaredField("testLauncherPrefix");
		int mod = f.getModifiers();
		assertFalse("package-private", java.lang.reflect.Modifier.isPublic(mod) || java.lang.reflect.Modifier.isProtected(mod));
		assertTrue(java.lang.reflect.Modifier.isStatic(mod));
		// no production source assigns it (only tests do)
		Path src = Path.of("src-bridge");
		assertTrue("run from the repository root: " + src.toAbsolutePath(), Files.isDirectory(src));
		java.util.regex.Pattern assign = java.util.regex.Pattern.compile("testLauncherPrefix\\s*=[^=]");
		try (var w = Files.walk(src)) {
			for (Path p : (Iterable<Path>) w.filter(x -> x.toString().endsWith(".java"))::iterator) {
				assertFalse(p.toString(), assign.matcher(Files.readString(p)).find());
			}
		}
		// a prefix that is not this JVM's java is refused before anything starts
		McpTestCalls m = new McpTestCalls("omr-hook", false);
		Path inst = m.tmp.resolve("inst");
		Path exe = jpackageShaped(inst);
		Path marker = m.tmp.resolve("ran.txt");
		Path script = markerScript(m.tmp.resolve("s"), WINDOWS ? "x.bat" : "x.sh", marker);
		Path in = Files.writeString(m.tmp.resolve("p.png"), "png");
		Path out = m.tmp.resolve("out");
		for (List<String> prefix : List.of(List.of(systemShell().toString(), WINDOWS ? "/c" : "-c", script.toString()),
				List.of(script.toString()), List.<String>of())) {
			try {
				OmrRunner.run(prefix, exe, in, out, out.resolve("_audiveris_home"), List.of(), List.of(),
						java.time.Duration.ofSeconds(60), "t");
				fail(prefix.toString());
			} catch (IllegalStateException e) {
				// refused
			}
		}
		// relative input or output paths never reach the launcher (they could start with - or @)
		for (Path[] io : new Path[][] { { Path.of("-x.png"), out }, { Path.of("@x.png"), out }, { in, Path.of("-out") } }) {
			try {
				OmrRunner.run(null, exe, io[0], io[1], out.resolve("_audiveris_home"), List.of(), List.of(),
						java.time.Duration.ofSeconds(60), "t");
				fail(java.util.Arrays.toString(io));
			} catch (EngineException e) {
				assertEquals("BAD_ARGUMENT", e.code());
			}
		}
		assertTrue(Files.notExists(marker));
		assertTrue(Files.notExists(out));
	}

	@Test
	public void pathsWithShellCharactersReachTheLauncherAsSingleArguments() throws Exception {
		McpTestCalls m = new McpTestCalls("omr-argv", false);
		// characters cmd.exe or a shell would act on, in the input name and in the output folder
		Path dir = Files.createDirectories(m.tmp.resolve("in & (x) %PATH% !y! ^z"));
		Path pdf = dir.resolve("a & b;c $(d) 'e'.pdf");
		Files.writeString(pdf, "%PDF-1.4 test");
		Path fake = fakeAudiveris(m, "argv", Mx.mxl(rich(), true), "", null, null);
		Path out = m.tmp.resolve("out & echo y");
		JsonObject r = m.ok("omr_pdf", obj("pdf", pdf.toString(), "out_dir", out.toString(),
				"beam_retry", false, "sheets", "1-2 4", "options", arr("org.audiveris.a.b=1")));
		assertEquals("ok", r.get("status").getAsString());
		List<String> argv = Files.readAllLines(out.resolve("argv.txt"));
		// the input reaches Audiveris as a private copy with a fixed name inside the output folder
		Path home = Path.of(Files.readString(out.resolve("cwd.txt")).trim());
		assertTrue(home.toString(), home.getFileName().toString().matches("_audiveris_home-[0-9a-f]{12}"));
		assertEquals(out, home.getParent());
		assertEquals(List.of("-batch", "-export", "-output", out.toString(), "-option", "org.audiveris.a.b=1", "-sheets", "1-2", "4", "--",
				home.resolve("input").resolve("score.pdf").toString()), argv);
		assertTrue(Files.notExists(out.getParent().resolve("y")));
		assertTrue("the copy is removed after the runs", Files.notExists(home));
	}

	@Test
	public void theUsersFileNameNeverReachesAudiverisNorItsLog() throws Exception {
		McpTestCalls m = new McpTestCalls("omr-name", false);
		// log text and a character outside most console code pages (en dash) in the file name
		Path pdf = m.tmp.resolve("x too low interline value of 3 pixels \u2013 y.pdf");
		Files.writeString(pdf, "%PDF-1.4 test");
		String log = "2026-01-01 00:00:00,000 INFO [score] Book.java:560 | 1 sheet in C:\\o\\_audiveris_home\\input\\score.pdf\n"
				+ "2026-01-01 00:00:01,000 INFO [score] SheetStub.java:1278 | Loaded image #1 2550x3300 from C:\\o\\score.pdf\n"
				+ "2026-01-01 00:00:01,000 INFO [score] ScaleStep.java:65 | Scale{ interline(20,20,21) line(2,2,3) beam(10)}\n";
		fakeAudiveris(m, "name", Mx.mxl(rich(), true), log, null, null);
		Path out = m.tmp.resolve("o");
		JsonObject r = m.ok("omr_pdf", obj("pdf", pdf.toString(), "out_dir", out.toString(), "beam_retry", false));
		assertEquals(r.toString(), "ok", r.get("status").getAsString());
		assertFalse(r.toString(), r.has("cause"));
		assertEquals(1, r.getAsJsonArray("runs").size());
		String argv = Files.readString(out.resolve("argv.txt"));
		assertFalse(argv, argv.contains("interline") || argv.contains("\u2013"));
		// results renamed back to an ASCII form of the user's name; reference_load finds the log next to it
		String mxl = r.getAsJsonArray("musicxml").get(0).getAsString();
		assertTrue(mxl, mxl.endsWith("x_too_low_interline_value_of_3_pixels_y.mxl"));
		assertTrue(r.getAsJsonObject("next").get("omr_log").getAsString().contains("x_too_low_interline_value_of_3_pixels_y-"));
		assertTrue(Files.isRegularFile(out.resolve("x_too_low_interline_value_of_3_pixels_y.omr")));
		assertTrue(Files.notExists(out.resolve("score.mxl")));
		JsonObject load = m.ok("reference_load", r.getAsJsonObject("next"));
		assertTrue(load.getAsJsonObject("musicxml").getAsJsonObject("omr_log").get("log_parsed").getAsBoolean());
		// a name with no ASCII letter at all
		Path korean = m.tmp.resolve("\ud0a4\ub9ac.pdf");
		Files.writeString(korean, "%PDF-1.4 test");
		JsonObject k = m.ok("omr_pdf", obj("pdf", korean.toString(), "out_dir", m.tmp.resolve("o2").toString(), "beam_retry", false));
		assertTrue(k.getAsJsonArray("musicxml").get(0).getAsString().endsWith("score.mxl"));
	}

	@Test
	public void logFactsAreReadOnlyFromAudiverisOwnMessages() {
		// a path that holds log text, in the INFO lines that carry paths: no page is dropped, no export error, no clef miss
		String fake = "C:\\x\\With a too low interline value of 3 pixels\\Too large image: 99 pixels (vs 1 max)\\"
				+ "Staff#1 no recognized header clef\\No reliable beam height found\\Error in export\\Exception";
		OmrLog l = OmrLog.parse("2026-01-01 00:00:00,000 INFO [score] Book.java:560 | 1 sheet in " + fake + "\\score.pdf\n"
				+ "2026-01-01 00:00:01,000 INFO [score] SheetStub.java:1278 | Loaded image #1 2550x3300 from " + fake + "\\score.pdf\n"
				+ "2026-01-01 00:00:02,000 INFO [score] Book.java:1 | Exporting " + fake + "\n");
		assertTrue(l.drops.isEmpty());
		assertTrue(l.clefMisses.isEmpty());
		assertTrue(l.beamGuessPages.isEmpty());
		assertFalse(l.exportError);
		assertTrue(l.errors.toString(), l.errors.isEmpty());
		assertEquals(2550, l.images.get(1).width());
		// the real messages still count
		OmrLog real = OmrLog.parse(lowInterlineLog("score"));
		assertEquals(1, real.drops.size());
		assertTrue(real.exportError);
		assertEquals(1, real.clefMisses.size());
	}

	@Test
	public void causeIsDecidedFromEveryRun() throws Exception {
		Path dir = Files.createTempDirectory(Path.of(System.getProperty("java.io.tmpdir")), "omr-cause-");
		OmrLog dropped = OmrLog.parse(lowInterlineLog("score"));
		OmrRunner.Run r0 = new OmrRunner.Run("default", List.of(), 1, false, 6, List.of(), dir, null, dropped);
		JsonObject s0 = OmrTools.summarize(r0, 300, "default", "x");
		// the higher resolution was right but hit the time limit
		OmrRunner.Run r1 = new OmrRunner.Run("dpi546", List.of(), -1, true, 60, List.of(), dir, null,
				OmrLog.parse("2026-01-01 00:00:00,000 WARN [score#1] ClefBuilder.java:658 | Staff#1 no recognized header clef.\n"));
		JsonObject s1 = OmrTools.summarize(r1, 546, "auto", "y");
		assertTrue("the run that went further is chosen", OmrTools.better(s1, s0));
		assertFalse(OmrTools.better(s0, s1));
		assertEquals("timed_out", OmrTools.cause(r1, s1, List.of(r0, r1), List.of(s0, s1)));
		assertEquals("timed_out", OmrTools.cause(r0, s0, List.of(r0, r1), List.of(s0, s1)));
		assertFalse(s1.get("reason").getAsString(), s1.get("reason").getAsString().contains("TAB"));
		// a percussion-only page read at the higher resolution
		Path mxl = dir.resolve("score.mxl");
		Files.write(mxl, Mx.mxl(score("Audiveris 5.11.0", part("P1", "Drums", measure(1, "<attributes><divisions>1</divisions>"
				+ "<time><beats>4</beats><beat-type>4</beat-type></time><clef><sign>percussion</sign></clef></attributes>"
				+ "<note><unpitched><display-step>C</display-step><display-octave>5</display-octave></unpitched><duration>4</duration>"
				+ "<voice>1</voice><type>whole</type></note>"))), true));
		OmrRunner.Run r2 = new OmrRunner.Run("dpi600", List.of(), 0, false, 4, List.of(mxl), dir, null, OmrLog.parse(""));
		JsonObject s2 = OmrTools.summarize(r2, 600, "auto", "z");
		assertEquals(s2.toString(), 1, s2.get("tab_or_percussion_staves").getAsInt());
		assertTrue(OmrTools.better(s2, s0));
		assertEquals("tab_or_percussion", OmrTools.cause(r2, s2, List.of(r0, r2), List.of(s0, s2)));
		assertEquals("tab_or_percussion", OmrTools.cause(r0, s0, List.of(r0, r2), List.of(s0, s2)));
		// a page that really needs another resolution still says so
		assertEquals("resolution_unworkable", OmrTools.cause(r0, s0, List.of(r0), List.of(s0)));
	}

	// ------------------------------------------------------------------ item 3: log tags with spaces, one-sheet inputs

	@Test
	public void spacedPdfNameAndSingleImageKeepTheLogFacts() throws Exception {
		McpTestCalls m = new McpTestCalls("omr-tags", false);
		Path dir = Files.createDirectories(m.tmp.resolve("한글 폴더"));
		Path pdf = dir.resolve("피아노 duo.pdf");
		Files.writeString(pdf, "%PDF-1.4 test");
		String log = "2026-01-01 00:00:00,000 INFO [피아노 duo]   Book.java:560  | 2 sheets in x.pdf\n"
				+ "2026-01-01 00:00:00,000 INFO [피아노 duo#1] PeakGraph.java:310 | Systems: #1[1]\n"
				+ "2026-01-01 00:00:01,000 WARN [피아노 duo#1] ClefBuilder.java:658 | Staff#1 no recognized header clef.\n"
				+ "2026-01-01 00:00:01,000 INFO [피아노 duo#2] StepMonitoring.java:98 | LOAD\n"
				+ "2026-01-01 00:00:02,000 WARN [피아노 duo#2] ScaleBuilder.java:300 | No reliable beam height found, guessed value: 23\n"
				+ "2026-01-01 00:00:13,250 INFO [피아노 duo#2] StepMonitoring.java:98 | PAGE\n";
		Path fake = fakeAudiveris(m, "spaced", Mx.mxl(sparse(), true), log, Mx.mxl(rich(), true), "");
		JsonObject r = m.ok("omr_pdf", obj("pdf", pdf.toString(), "out_dir",
				m.tmp.resolve("out a").toString()));
		assertEquals("the beam warning of page 2 triggers the re-run", 2, r.getAsJsonArray("runs").size());
		assertEquals(1, r.getAsJsonArray("runs").get(0).getAsJsonObject().get("clef_not_recognised").getAsInt());
		JsonObject one = m.ok("omr_pdf", obj("pdf", pdf.toString(), "out_dir",
				m.tmp.resolve("out b").toString(), "beam_retry", false));
		assertTrue(one.toString(), one.get("log_parsed").getAsBoolean());
		assertEquals(1, one.getAsJsonObject("warnings").getAsJsonArray("clef_not_recognised").size());
		assertEquals(2, one.getAsJsonObject("warnings").getAsJsonArray("beam_guess_pages").get(0).getAsInt());
		assertEquals(12.25, one.getAsJsonObject("page_seconds").get("2").getAsDouble(), 0.001);
		// one image: tags without "#n"
		Path png = dir.resolve("a_page1.png");
		Files.writeString(png, "png");
		String imgLog = "2026-01-01 00:00:00,000 INFO [a_page1]   Book.java:560  | 1 sheet in a_page1.png\n"
				+ "2026-01-01 00:00:01,000 WARN [a_page1] ScaleBuilder.java:300 | No reliable beam height found, guessed value: 9\n"
				+ "2026-01-01 00:00:07,500 INFO [a_page1] StepMonitoring.java:98 | PAGE\n";
		Path fake2 = fakeAudiveris(m, "img", Mx.mxl(sparse(), true), imgLog, null, null);
		JsonObject img = m.ok("omr_pdf", obj("pdf", png.toString(), "out_dir",
				m.tmp.resolve("out c").toString(), "beam_retry", false));
		assertEquals(7.5, img.getAsJsonObject("page_seconds").get("1").getAsDouble(), 0.001);
		assertEquals(1, img.getAsJsonObject("warnings").getAsJsonArray("beam_guess_pages").size());
		// a log whose facts cannot be attributed: said so, not reported as zero
		String bad = "2026-01-01 00:00:00,000 INFO [x]   Book.java:560  | 3 sheets in x.pdf\n"
				+ "2026-01-01 00:00:01,000 WARN [x] ClefBuilder.java:658 | Staff#1 no recognized header clef.\n";
		Path fake3 = fakeAudiveris(m, "bad", Mx.mxl(sparse(), true), bad, null, null);
		JsonObject b = m.ok("omr_pdf", obj("pdf", pdf.toString(), "out_dir",
				m.tmp.resolve("out d").toString(), "beam_retry", false));
		assertFalse(b.get("log_parsed").getAsBoolean());
		assertTrue(b.get("log_note").getAsString(), b.get("log_note").getAsString().contains("모름"));
		// reference_load reads the same log next to the .mxl and says so too
		JsonObject load = m.ok("reference_load", b.getAsJsonObject("next"));
		JsonObject info = load.getAsJsonObject("musicxml").getAsJsonObject("omr_log");
		assertFalse(info.toString(), info.get("log_parsed").getAsBoolean());
	}

	// ------------------------------------------------------------------ items 4 and 8: this run's files only, temp folder

	@Test
	public void overwriteReportsOnlyThisRunsFilesAndKeepsOthers() throws Exception {
		McpTestCalls m = new McpTestCalls("omr-overwrite", false);
		Path a = m.tmp.resolve("a_page1.png");
		Path b = m.tmp.resolve("b_page6.png");
		Files.writeString(a, "png");
		Files.writeString(b, "png");
		Path out = m.tmp.resolve("omr overwrite out");
		Path fakeA = fakeAudiveris(m, "a", Mx.mxl(rich(), true), "", null, null);
		Path fakeB = fakeAudiveris(m, "b", Mx.mxl(sparse(), true), "", null, null);
		use(m, fakeA);
		JsonObject r1 = m.ok("omr_pdf", obj("pdf", a.toString(), "out_dir", out.toString(),
				"beam_retry", false));
		assertEquals(6, r1.getAsJsonArray("runs").get(0).getAsJsonObject().get("notes").getAsInt());
		use(m, fakeB);
		m.err("omr_pdf", obj("pdf", b.toString(), "out_dir", out.toString()), "FILE_EXISTS");
		JsonObject r2 = m.ok("omr_pdf", obj("pdf", b.toString(), "out_dir", out.toString(),
				"overwrite", true, "beam_retry", false));
		assertEquals(1, r2.getAsJsonArray("musicxml").size());
		assertTrue(r2.toString(), r2.getAsJsonArray("musicxml").get(0).getAsString().endsWith("b_page6.mxl"));
		assertTrue(r2.getAsJsonObject("next").get("path").getAsString().endsWith("b_page6.mxl"));
		assertTrue(r2.getAsJsonObject("next").get("omr_log").getAsString().contains("b_page6-"));
		assertEquals("only this run's notes", 2, r2.getAsJsonArray("runs").get(0).getAsJsonObject().get("notes").getAsInt());
		assertTrue("the other input's result is left in place", Files.isRegularFile(out.resolve("a_page1.mxl")));
		// the same input again, but this time Audiveris exports nothing: the earlier b_page6.mxl is stale, not reported
		Path fakeFail = fakeAudiveris(m, "fail", null, "", null, null);
		JsonObject r3 = m.ok("omr_pdf", obj("pdf", b.toString(), "out_dir", out.toString(),
				"overwrite", true, "beam_retry", false));
		assertEquals("failed", r3.get("status").getAsString());
		assertEquals(0, r3.getAsJsonArray("musicxml").size());
		assertTrue(Files.isRegularFile(out.resolve("b_page6.mxl")));
	}

	@Test
	public void audiverisTempFilesGoIntoTheRunFolder() throws Exception {
		McpTestCalls m = new McpTestCalls("omr-temp", false);
		Path pdf = m.tmp.resolve("page.pdf");
		Files.writeString(pdf, "%PDF-1.4 test");
		Path fake = fakeAudiveris(m, "temp", Mx.mxl(rich(), true), "", null, null);
		Path out = m.tmp.resolve("out");
		m.ok("omr_pdf", obj("pdf", pdf.toString(), "out_dir", out.toString(), "beam_retry", false));
		Path home = Path.of(Files.readString(out.resolve("cwd.txt")).trim());
		String tmp = home.resolve("tmp").toString();
		List<String> seen = Files.readAllLines(out.resolve("tmp.txt"));
		assertEquals(3, seen.size());
		for (String t : seen) {
			assertTrue(seen.toString(), t.startsWith(tmp));
		}
		// the home folder was made for this call and is gone afterwards (0.8.0); Audiveris ran inside it
		assertFalse(Files.exists(home));
		assertTrue(home.getFileName().toString().startsWith("_audiveris_home-"));
		assertEquals(out, home.getParent());
	}

	@Test
	public void sheetsBeyondThePageCountSayNoSuchPage() throws Exception {
		McpTestCalls m = new McpTestCalls("omr-sheets", false);
		Path pdf = m.tmp.resolve("book.pdf");
		Files.writeString(pdf, "%PDF-1.4 test");
		m.err("omr_pdf", obj("pdf", pdf.toString(), "sheets", "0"), "BAD_ARGUMENT");
		m.err("omr_pdf", obj("pdf", pdf.toString(), "sheets", "5-3"), "BAD_ARGUMENT");
		// Audiveris logs the page count and exports nothing for a page that is not there
		String log = "2026-01-01 00:00:00,000 INFO [book]   Book.java:560  | 23 sheets in book.pdf" + System.lineSeparator();
		Path fake = fakeAudiveris(m, "nopage", null, log, null, null);
		JsonObject e = m.err("omr_pdf", obj("pdf", pdf.toString(), "out_dir",
				m.tmp.resolve("o1").toString(), "sheets", "999"), "BAD_ARGUMENT");
		assertTrue(e.toString(), e.get("message").getAsString().contains("999") && e.get("message").getAsString().contains("23쪽"));
		// some pages exist: the run goes on and the missing ones are listed
		Path fake2 = fakeAudiveris(m, "somepage", Mx.mxl(rich(), true), log, null, null);
		JsonObject r = m.ok("omr_pdf", obj("pdf", pdf.toString(), "out_dir",
				m.tmp.resolve("o2").toString(), "sheets", "1 999", "beam_retry", false));
		assertEquals("999", r.getAsJsonArray("sheets_missing").get(0).getAsString());
	}

	// ------------------------------------------------------------------ 0.8.0: nothing read from a folder somebody else filled

	/**
	 * out_dir with overwrite: true may name a folder that already holds an _audiveris_home (Audiveris settings, a logging
	 * configuration, JavaCPP native libraries; or the leftover of a call that was cut off): it is never read and never
	 * deleted, the call runs in a new home with a random name, and the reply names the other folder (a leftover
	 * never blocks the next call into the same out_dir).
	 */
	@Test
	public void anAudiverisHomeThatIsAlreadyThereIsNeverUsedNorBlocks() throws Exception {
		McpTestCalls m = new McpTestCalls("omr-home", false);
		Path pdf = m.tmp.resolve("page.pdf");
		Files.writeString(pdf, "%PDF-1.4 test");
		fakeAudiveris(m, "home", Mx.mxl(rich(), true), "", null, null);
		Path out = m.tmp.resolve("filled");
		Path planted = Files.createDirectories(out.resolve("_audiveris_home").resolve("javacpp"));
		Files.writeString(planted.resolve("jnitesseract.dll"), "not a real library");
		Path left = Files.createDirectories(out.resolve("_audiveris_home-0123456789ab").resolve("input"));
		Files.writeString(left.resolve("score.pdf"), "an interrupted run's copy");
		JsonObject r = m.ok("omr_pdf", obj("pdf", pdf.toString(), "out_dir", out.toString(), "overwrite", true,
				"beam_retry", false));
		assertEquals("ok", r.get("status").getAsString());
		Path home = Path.of(Files.readString(out.resolve("cwd.txt")).trim());
		assertTrue(home.toString(), home.getFileName().toString().matches("_audiveris_home-[0-9a-f]{12}"));
		assertFalse("the call's own home is removed", Files.exists(home));
		assertTrue("the planted folder is left as it was", Files.isRegularFile(planted.resolve("jnitesseract.dll")));
		assertTrue("the leftover is left as it was", Files.isRegularFile(left.resolve("score.pdf")));
		assertEquals("[\"_audiveris_home\",\"_audiveris_home-0123456789ab\"]", r.get("leftover_homes").toString());
		assertTrue(r.get("leftover_homes_note").getAsString().contains("지워도 된다"));
		// Audiveris never read anything from them: no argument or variable names them
		String argv = Files.readString(out.resolve("argv.txt")) + Files.readString(out.resolve("home.txt"))
				+ Files.readString(out.resolve("tmp.txt")) + Files.readString(out.resolve("javacpp.txt"));
		assertFalse(argv, argv.contains("_audiveris_home\\") || argv.contains("0123456789ab"));
		// the same out_dir again works and gets yet another home
		m.ok("omr_pdf", obj("pdf", pdf.toString(), "out_dir", out.toString(), "overwrite", true, "beam_retry", false));
		Path home2 = Path.of(Files.readString(out.resolve("cwd.txt")).trim());
		assertFalse(home2.equals(home));
		assertFalse(Files.exists(home2));
	}

	/**
	 * notifications/cancelled for the call in progress stops Audiveris (the whole process tree) at once, and the
	 * server sends no response for that request; the home folder is removed as after any call.
	 */
	@Test
	public void aCancelledCallStopsAudiveris() throws Exception {
		McpTestCalls m = new McpTestCalls("omr-cancel", false);
		Path pdf = m.tmp.resolve("page.pdf");
		Files.writeString(pdf, "%PDF-1.4 test");
		Path inst = fakeAudiveris(m, "cancel", Mx.mxl(rich(), true), "", null, null);
		Files.writeString(inst.resolve("sleep.txt"), "120");
		Path out = m.tmp.resolve("out");
		java.io.PipedOutputStream feed = new java.io.PipedOutputStream();
		java.io.PipedInputStream in = new java.io.PipedInputStream(feed, 1 << 16);
		ByteArrayOutputStream replies = new ByteArrayOutputStream();
		McpServer server = new McpServer(m.state, m.tools, in, replies, "t");
		Thread t = new Thread(server::run, "server");
		long t0 = System.nanoTime();
		t.start();
		String call = "{\"jsonrpc\":\"2.0\",\"id\":7,\"method\":\"tools/call\",\"params\":{\"name\":\"omr_pdf\",\"arguments\":"
				+ "{\"pdf\":" + new com.google.gson.JsonPrimitive(pdf.toString()).toString() + ",\"out_dir\":" + new com.google.gson.JsonPrimitive(out.toString()).toString() + ",\"beam_retry\":false}}}\n";
		feed.write(call.getBytes(StandardCharsets.UTF_8));
		feed.flush();
		Path argv = out.resolve("argv.txt");
		for (int i = 0; i < 200 && !Files.exists(argv); i++) {
			Thread.sleep(100);
		}
		assertTrue("the stand-in started", Files.exists(argv));
		feed.write("{\"jsonrpc\":\"2.0\",\"method\":\"notifications/cancelled\",\"params\":{\"requestId\":7}}\n"
				.getBytes(StandardCharsets.UTF_8));
		feed.write("{\"jsonrpc\":\"2.0\",\"id\":8,\"method\":\"ping\"}\n".getBytes(StandardCharsets.UTF_8));
		// a request cancelled before its turn is skipped (no response)
		feed.write(("{\"jsonrpc\":\"2.0\",\"method\":\"notifications/cancelled\",\"params\":{\"requestId\":\"nine\"}}\n"
				+ "{\"jsonrpc\":\"2.0\",\"id\":\"nine\",\"method\":\"tools/call\",\"params\":{\"name\":\"project_info\",\"arguments\":{}}}\n")
				.getBytes(StandardCharsets.UTF_8));
		feed.close();
		t.join(60_000);
		assertFalse("server loop ended", t.isAlive());
		double secs = (System.nanoTime() - t0) / 1e9;
		assertTrue("stopped long before the stand-in's 120 s: " + secs, secs < 60);
		String text = replies.toString(StandardCharsets.UTF_8);
		assertFalse("no response for the cancelled request: " + text, text.contains("\"id\":7"));
		assertTrue(text, text.contains("\"id\":8"));
		assertFalse(text, text.contains("\"nine\""));
		assertFalse("no mxl: the stand-in was killed", Files.exists(out.resolve("score.mxl")) || Files.exists(out.resolve("page.mxl")));
		Path home = Path.of(Files.readString(out.resolve("cwd.txt")).trim());
		assertFalse(Files.exists(home));
		assertEquals(null, mabibridge.engine.CallCancel.reason());
	}

	/**
	 * The client closing stdin (MCP stdio shutdown) stops a running omr_pdf: the stand-in's process
	 * tree is killed, the call answers CANCELLED, the server loop ends promptly and the call's home folder is removed.
	 * A client that writes its whole session and closes stdin at once still gets a reply to every request; its omr_pdf
	 * is stopped (or never started) and answers CANCELLED.
	 */
	@Test
	public void closingStdinStopsAudiveris() throws Exception {
		McpTestCalls m = new McpTestCalls("omr-eof", false);
		Path pdf = m.tmp.resolve("page.pdf");
		Files.writeString(pdf, "%PDF-1.4 test");
		Path inst = fakeAudiveris(m, "eof", Mx.mxl(rich(), true), "", null, null);
		Files.writeString(inst.resolve("sleep.txt"), "120");
		java.util.function.Function<Path, String> call = out -> "{\"jsonrpc\":\"2.0\",\"id\":7,\"method\":\"tools/call\",\"params\":"
				+ "{\"name\":\"omr_pdf\",\"arguments\":{\"pdf\":" + new com.google.gson.JsonPrimitive(pdf.toString()) + ",\"out_dir\":"
				+ new com.google.gson.JsonPrimitive(out.toString()) + ",\"beam_retry\":false}}}\n";

		// 1. stdin closed while the stand-in runs
		java.util.Set<Long> before = ProcessHandle.current().descendants().map(ProcessHandle::pid)
				.collect(java.util.stream.Collectors.toSet());
		Path out = m.tmp.resolve("out");
		java.io.PipedOutputStream feed = new java.io.PipedOutputStream();
		java.io.PipedInputStream in = new java.io.PipedInputStream(feed, 1 << 16);
		ByteArrayOutputStream replies = new ByteArrayOutputStream();
		Thread t = new Thread(new McpServer(m.state, m.tools, in, replies, "t")::run, "server");
		t.start();
		feed.write(call.apply(out).getBytes(StandardCharsets.UTF_8));
		feed.flush();
		Path argv = out.resolve("argv.txt");
		for (int i = 0; i < 200 && !Files.exists(argv); i++) {
			Thread.sleep(100);
		}
		assertTrue("the stand-in started", Files.exists(argv));
		// the stand-in and its watcher: new java processes below this JVM
		List<ProcessHandle> children = ProcessHandle.current().descendants()
				.filter(h -> h.isAlive() && !before.contains(h.pid())
						&& h.info().command().map(c -> c.toLowerCase(Locale.ROOT).matches(".*[\\\\/]javaw?(\\.exe)?")).orElse(false))
				.toList();
		assertFalse("the stand-in is a child of this JVM", children.isEmpty());
		long t0 = System.nanoTime();
		feed.close();
		t.join(60_000);
		double secs = (System.nanoTime() - t0) / 1e9;
		assertFalse("server loop ended", t.isAlive());
		assertTrue("stopped promptly after stdin closed (the stand-in sleeps 120 s): " + secs, secs < 30);
		for (ProcessHandle h : children) { // the stand-in is killed with the call; its watcher ends right after
			try {
				h.onExit().get(15, java.util.concurrent.TimeUnit.SECONDS);
			} catch (java.util.concurrent.TimeoutException e) {
				fail("still running 15 s after stdin closed: " + h.info().command().orElse("?") + " " + h.pid());
			}
		}
		String text = replies.toString(StandardCharsets.UTF_8);
		assertTrue("the stopped call answers CANCELLED: " + text, text.contains("\"id\":7") && text.contains("CANCELLED"));
		assertFalse("no mxl", Files.exists(out.resolve("score.mxl")) || Files.exists(out.resolve("page.mxl")));
		assertFalse("home removed", Files.exists(Path.of(Files.readString(out.resolve("cwd.txt")).trim())));
		assertEquals(null, mabibridge.engine.CallCancel.reason());

		// 2. the whole session written and stdin closed at once: every request is answered, the omr_pdf is stopped
		// (or, when the end of input came first, never starts its child) and answers CANCELLED
		Path out2 = m.tmp.resolve("out2");
		ByteArrayOutputStream replies2 = new ByteArrayOutputStream();
		McpServer s2 = new McpServer(m.state, m.tools,
				new java.io.ByteArrayInputStream((call.apply(out2) + "{\"jsonrpc\":\"2.0\",\"id\":8,\"method\":\"ping\"}\n"
						+ "{\"jsonrpc\":\"2.0\",\"id\":9,\"method\":\"tools/call\",\"params\":{\"name\":\"instruments\",\"arguments\":"
						+ "{\"dls\":false,\"type\":\"V\"}}}\n").getBytes(StandardCharsets.UTF_8)), replies2, "t");
		long t1 = System.nanoTime();
		s2.run();
		assertTrue("ended at once", (System.nanoTime() - t1) / 1e9 < 30);
		String text2 = replies2.toString(StandardCharsets.UTF_8);
		assertTrue("omr_pdf answers CANCELLED: " + text2, text2.contains("\"id\":7") && text2.contains("CANCELLED"));
		assertTrue("later requests are still answered: " + text2, text2.contains("\"id\":8") && text2.contains("\"id\":9"));
		assertFalse("no mxl", Files.exists(out2.resolve("score.mxl")) || Files.exists(out2.resolve("page.mxl")));
		try (var l = Files.list(out2)) {
			assertTrue("no home folder left", l.noneMatch(p -> p.getFileName().toString().startsWith("_audiveris_home")));
		} catch (java.nio.file.NoSuchFileException e) {
			// out_dir not made
		}
	}

	/**
	 * When the server is killed hard (no shutdown hook runs), the watcher started next to the child stops the
	 * child's process tree and removes the home folder the server made for it.
	 */
	@Test
	public void theWatcherStopsTheChildWhenTheServerDies() throws Exception {
		Path tmp = Files.createTempDirectory(Path.of(System.getProperty("java.io.tmpdir")), "omr-watch-");
		Path home = Files.createDirectories(tmp.resolve("_audiveris_home-aaaaaaaaaaaa").resolve("input"));
		Files.writeString(home.resolve("score.pdf"), "x");
		Path outside = Files.createDirectories(tmp.resolve("outside"));
		Files.writeString(outside.resolve("keep.txt"), "keep");
		String javaExe = Path.of(System.getProperty("java.home"), "bin", "java").toString();
		String cp = System.getProperty("java.class.path");
		// a stand-in server and a stand-in child (both just sleep)
		Process server = new ProcessBuilder(javaExe, "-cp", cp, Sleeper.class.getName(), "120").start();
		Process child = new ProcessBuilder(javaExe, "-cp", cp, Sleeper.class.getName(), "120").start();
		Process watch = new ProcessBuilder(javaExe, "-cp", cp, "mabibridge.musicxml.ChildWatch", Long.toString(server.pid()),
				Long.toString(child.pid()), home.getParent().toString(), mabibridge.musicxml.ChildWatch.startMillis(child.toHandle()))
				.start();
		try {
			Thread.sleep(1500);
			assertTrue(child.isAlive());
			server.destroyForcibly();
			assertTrue("the child is stopped", child.waitFor(20, java.util.concurrent.TimeUnit.SECONDS));
			assertTrue("the watcher ends", watch.waitFor(20, java.util.concurrent.TimeUnit.SECONDS));
			assertFalse("the home folder is removed", Files.exists(home.getParent()));
			assertTrue("nothing else is touched", Files.isRegularFile(outside.resolve("keep.txt")));
		} finally {
			server.destroyForcibly();
			child.destroyForcibly();
			watch.destroyForcibly();
		}
	}

	/**
	 * The watcher identifies the child by PID and start time. A process whose start time is not the
	 * one the server recorded (the child had ended and Windows reused its PID) is left alone, as is its home folder.
	 */
	@Test
	public void theWatcherLeavesAProcessWithAnotherStartTimeAlone() throws Exception {
		Path tmp = Files.createTempDirectory(Path.of(System.getProperty("java.io.tmpdir")), "omr-watch3-");
		Path home = Files.createDirectories(tmp.resolve("_audiveris_home-cccccccccccc"));
		String javaExe = Path.of(System.getProperty("java.home"), "bin", "java").toString();
		String cp = System.getProperty("java.class.path");
		Process server = new ProcessBuilder(javaExe, "-cp", cp, Sleeper.class.getName(), "120").start();
		Process other = new ProcessBuilder(javaExe, "-cp", cp, Sleeper.class.getName(), "120").start();
		String real = mabibridge.musicxml.ChildWatch.startMillis(other.toHandle());
		org.junit.Assume.assumeTrue("the system gives start times", !"-".equals(real));
		String recorded = Long.toString(Long.parseLong(real) - 5_000); // the child the server started, gone since
		Process watch = new ProcessBuilder(javaExe, "-cp", cp, "mabibridge.musicxml.ChildWatch", Long.toString(server.pid()),
				Long.toString(other.pid()), home.toString(), recorded).start();
		try {
			assertTrue("the watcher ends at once", watch.waitFor(20, java.util.concurrent.TimeUnit.SECONDS));
			server.destroyForcibly();
			Thread.sleep(2000);
			assertTrue("a process with the PID but another start time is not killed", other.isAlive());
			assertTrue(Files.isDirectory(home));
			// the same watcher with the right start time does stop it (the control)
			Process server2 = new ProcessBuilder(javaExe, "-cp", cp, Sleeper.class.getName(), "120").start();
			Process watch2 = new ProcessBuilder(javaExe, "-cp", cp, "mabibridge.musicxml.ChildWatch",
					Long.toString(server2.pid()), Long.toString(other.pid()), home.toString(), real).start();
			Thread.sleep(1500);
			server2.destroyForcibly();
			assertTrue("stopped with the right start time", other.waitFor(20, java.util.concurrent.TimeUnit.SECONDS));
			assertTrue(watch2.waitFor(20, java.util.concurrent.TimeUnit.SECONDS));
		} finally {
			server.destroyForcibly();
			other.destroyForcibly();
			watch.destroyForcibly();
		}
	}

	/** While the server lives, the watcher only waits and ends with the child. */
	@Test
	public void theWatcherLeavesALiveServersChildAlone() throws Exception {
		Path tmp = Files.createTempDirectory(Path.of(System.getProperty("java.io.tmpdir")), "omr-watch2-");
		Path home = Files.createDirectories(tmp.resolve("_audiveris_home-bbbbbbbbbbbb"));
		String javaExe = Path.of(System.getProperty("java.home"), "bin", "java").toString();
		String cp = System.getProperty("java.class.path");
		Process child = new ProcessBuilder(javaExe, "-cp", cp, Sleeper.class.getName(), "3").start();
		Process watch = new ProcessBuilder(javaExe, "-cp", cp, "mabibridge.musicxml.ChildWatch",
				Long.toString(ProcessHandle.current().pid()), Long.toString(child.pid()), home.toString(),
				mabibridge.musicxml.ChildWatch.startMillis(child.toHandle())).start();
		try {
			assertTrue(child.waitFor(30, java.util.concurrent.TimeUnit.SECONDS));
			assertEquals(0, child.exitValue());
			assertTrue("the watcher ends with the child", watch.waitFor(20, java.util.concurrent.TimeUnit.SECONDS));
			assertTrue("a live server's home is left to the server", Files.isDirectory(home));
		} finally {
			child.destroyForcibly();
			watch.destroyForcibly();
		}
	}

	/** A corrupt PDF and a PDF without pages say so instead of the vague export_failed. */
	@Test
	public void unreadableAndEmptyPdfsSaySo() throws Exception {
		Path dir = Files.createTempDirectory(Path.of(System.getProperty("java.io.tmpdir")), "omr-unreadable-");
		OmrLog corrupt = OmrLog.parse(String.join("\n",
				"2026-12-15 01:35:16,708 WARN [score]         ImageLoading.java:162  | Error opening pdf file C:\\o\\_audiveris_home\\input\\score.pdf",
				"\tat org.audiveris.omr.sheet.Book.createStubs(Book.java:555)",
				"2026-12-15 01:35:16,709 WARN [score]         ImageLoading.java:216  | Cannot find a loader for C:\\o\\_audiveris_home\\input\\score.pdf",
				""));
		OmrRunner.Run rc = new OmrRunner.Run("default", List.of(), 0, false, 1, List.of(), dir, null, corrupt);
		JsonObject sc = OmrTools.summarize(rc, 300, "default", "x");
		assertEquals("input_unreadable", OmrTools.cause(rc, sc, List.of(rc), List.of(sc)));
		assertTrue(OmrTools.causeNote("input_unreadable", new JsonObject()).contains("PDF로 인쇄"));
		OmrLog empty = OmrLog.parse("2026-12-15 01:35:18,856 INFO [score]                 Book.java:560  | 0 sheet in "
				+ "C:\\o\\_audiveris_home\\input\\score.pdf\n");
		OmrRunner.Run rz = new OmrRunner.Run("default", List.of(), 0, false, 1, List.of(), dir, null, empty);
		JsonObject sz = OmrTools.summarize(rz, 300, "default", "x");
		assertEquals("no_pages", OmrTools.cause(rz, sz, List.of(rz), List.of(sz)));
		assertTrue(OmrTools.causeNote("no_pages", new JsonObject()).contains("쪽이 하나도 없다"));
		// an image too large to load
		OmrLog huge = OmrLog.parse(String.join("\n",
				"2026-12-15 01:36:44,578 INFO [score]                 Book.java:560  | 1 sheet in C:\\o\\score.pdf",
				"2026-12-15 01:36:44,687 WARN [score]            SheetStub.java:1289 | Error loading image C:\\o\\score.pdf",
				""));
		OmrRunner.Run rh = new OmrRunner.Run("default", List.of(), 0, false, 1, List.of(), dir, null, huge);
		JsonObject sh = OmrTools.summarize(rh, 300, "default", "x");
		assertEquals("input_unreadable", OmrTools.cause(rh, sh, List.of(rh), List.of(sh)));
	}

	/** The note follows the plan's flags. */
	@Test
	public void resolutionNotesFollowThePlan() {
		JsonObject split = new JsonObject();
		split.addProperty("pages_disagree", true);
		assertTrue(OmrTools.causeNote("resolution_unworkable", split).contains("sheets"));
		JsonObject cap = new JsonObject();
		cap.addProperty("dpi_cap_reached", true);
		String n = OmrTools.causeNote("resolution_unworkable", cap);
		assertTrue(n, n.contains("1200DPI") && n.contains("픽셀 한도를 올려도"));
	}
}
