package mabibridge.engine;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNotNull;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;
import static org.junit.Assert.fail;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;

import org.junit.Assume;
import org.junit.Test;

/**
 * A project file that 0.7 found in or above the starting folder is no longer read; the server names it and
 * refuses writes until the user opts in or dismisses it. Relative environment values are refused instead of resolving
 * against bridge\runtime.
 */
public class ProjectNoticeTest {

	/** A code folder with no project file above it (only looked at, never written). */
	private static Path cleanCodeDir() {
		String sr = System.getenv("SystemRoot");
		Path p = Path.of(sr == null ? "C:\\Windows" : sr, "System32");
		Assume.assumeTrue("needs a folder without a project file above it", ProjectConfig.locate(null, null, p) == null);
		return p;
	}

	private static Path firstAbove(Path dir) {
		for (Path p = dir; p != null; p = p.getParent()) {
			if (Files.isRegularFile(p.resolve(ProjectConfig.FILE))) {
				return p.resolve(ProjectConfig.FILE);
			}
		}
		return null;
	}

	private static WorkDir.State at(Path dir) {
		return new WorkDir.State(dir, "test", null);
	}

	@Test
	public void legacyFileInOrAboveTheStartingFolder_isNamed() throws Exception {
		Path code = cleanCodeDir();
		for (String n : WorkDirTest.NAMES) {
			Path base = EngineTestSupport.tmpDir("legacy");
			Path start = Files.createDirectories(base.resolve(n).resolve("song"));
			// whatever lies above the test folder (a developer may keep a project file above the checkout)
			assertEquals(n, firstAbove(start), ProjectConfig.legacyCandidate(null, null, code, at(start)));
			Path above = start.getParent().resolve(ProjectConfig.FILE);
			Files.writeString(above, "protect = x\n", StandardCharsets.UTF_8);
			assertEquals(n, above, ProjectConfig.legacyCandidate(null, null, code, at(start)));
			Path here = start.resolve(ProjectConfig.FILE);
			Files.writeString(here, "render.dir = r\n", StandardCharsets.UTF_8);
			assertEquals(n, here, ProjectConfig.legacyCandidate(null, null, code, at(start)));
			// an explicit choice (a file or "none") ends the check; so does an unknown starting folder
			assertNull(ProjectConfig.legacyCandidate(null, here.toString(), code, at(start)));
			assertNull(ProjectConfig.legacyCandidate(null, "none", code, at(start)));
			assertNull(ProjectConfig.legacyCandidate("none", null, code, at(start)));
			assertNull(ProjectConfig.legacyCandidate(null, null, code, new WorkDir.State(null, "test", "unknown")));
			// the log line and the reply say what was ignored, why, and how to opt in
			assertTrue(ProjectConfig.legacyLogLine(here).contains(ProjectConfig.ENV + "=" + here));
			assertTrue(ProjectConfig.legacyReply(here).contains(ProjectConfig.ENV + "=none"));
		}
	}

	@Test
	public void legacyFileAboveTheInstall_isTheSameIn07And08() throws Exception {
		Path base = EngineTestSupport.tmpDir("legacy-install");
		Path code = Files.createDirectories(base.resolve("inst").resolve("x"));
		Path start = Files.createDirectories(base.resolve("work"));
		Files.writeString(start.resolve(ProjectConfig.FILE), "protect = y\n", StandardCharsets.UTF_8);
		Path installFile = ProjectConfig.locate(null, null, code);
		if (installFile == null) {
			Files.writeString(code.getParent().resolve(ProjectConfig.FILE), "protect = z\n", StandardCharsets.UTF_8);
		}
		// 0.7 looked above the install first: it would have used that file too, so nothing changed
		assertNull(ProjectConfig.legacyCandidate(null, null, code, at(start)));
	}

	/**
	 * "Above the install folder" means above the folder as the launcher started it; a subst drive is
	 * not followed to its target. mabi-ear follows the same rule (test_portable.test_install_folder_is_taken_as_started_not_resolved).
	 */
	@Test
	public void substInstallIsTakenAsStarted() throws Exception {
		String sr = System.getenv("SystemRoot");
		Path subst = Path.of(sr == null ? "C:\\Windows" : sr, "System32", "subst.exe");
		Assume.assumeTrue("Windows subst drives only", Files.isRegularFile(subst));
		Path base = EngineTestSupport.tmpDir("subst-install");
		Path real = Files.createDirectories(base.resolve("real"));
		Path above = real.resolve(ProjectConfig.FILE);
		Files.writeString(above, "protect = C:\\nowhere-l1\n", StandardCharsets.UTF_8);
		Path code = Files.createDirectories(real.resolve("inst").resolve("bridge"));
		Path start = Files.createDirectories(base.resolve("start"));
		Path planted = start.resolve(ProjectConfig.FILE);
		Files.writeString(planted, "protect = C:\\nowhere-l1-start\n", StandardCharsets.UTF_8);
		assertEquals(above, ProjectConfig.locate(null, null, code));
		assertNull(ProjectConfig.legacyCandidate(null, null, code, at(start)));
		// a letter can look free and still be refused (taken by a device or by another session): try the next one
		String drive = null;
		for (char c = 'Z'; c > 'D' && drive == null; c--) {
			if (!Files.exists(Path.of(c + ":\\")) && ran(subst.toString(), c + ":", real.resolve("inst").toString())) {
				drive = c + ":";
			}
		}
		Assume.assumeTrue("no free drive letter", drive != null);
		try {
			Path viaDrive = Path.of(drive + "\\bridge");
			assertTrue(Files.isDirectory(viaDrive));
			assertNull(ProjectConfig.locate(null, null, viaDrive));
			assertEquals(planted, ProjectConfig.legacyCandidate(null, null, viaDrive, at(start)));
		} finally {
			run(subst.toString(), drive, "/D");
		}
		assertTrue(!Files.exists(Path.of(drive + "\\")));
	}

	private static void run(String... cmd) throws Exception {
		assertTrue(String.join(" ", cmd), ran(cmd));
	}

	private static boolean ran(String... cmd) throws Exception {
		Process p = new ProcessBuilder(cmd).redirectErrorStream(true).start();
		p.getInputStream().readAllBytes();
		return p.waitFor() == 0;
	}

	@Test
	public void writesAreRefusedWhileTheFileIsUndecided() throws Exception {
		Path tmp = EngineTestSupport.tmpDir("legacy-engine");
		BridgeEngine e = EngineTestSupport.engine(tmp);
		Path out = tmp.resolve("out.mmi");
		e.checkNotProtected(out);
		Path file = tmp.resolve(ProjectConfig.FILE);
		e.setUnusedProjectFile(file);
		try {
			e.checkNotProtected(out);
			fail("write accepted while an unused project file is pending");
		} catch (EngineException x) {
			assertEquals(EngineException.PROJECT_FILE_NOT_USED, x.code());
			assertTrue(x.getMessage(), x.getMessage().contains(file.toString()));
			assertTrue(x.getMessage(), x.getMessage().contains(ProjectConfig.ENV + "=none"));
			assertEquals(1, x.getMessage().lines().count());
		}
		// reads are not affected
		assertEquals(out, e.checkReadable(out, "path"));
		e.setUnusedProjectFile(null);
		e.checkNotProtected(out);
	}

	@Test
	public void relativeProjectSetting_isRefused() throws Exception {
		Path code = EngineTestSupport.tmpDir("rel-proj");
		assertNull(ProjectConfig.explicitProblem(null, null));
		assertNull(ProjectConfig.explicitProblem(null, "none"));
		assertNull(ProjectConfig.explicitProblem(null, "\"NONE\""));
		assertNull(ProjectConfig.explicitProblem(null, code.resolve(ProjectConfig.FILE).toString()));
		for (String rel : new String[] { "..\\" + ProjectConfig.FILE, "proj\\" + ProjectConfig.FILE, ProjectConfig.FILE,
				"\\no-drive\\" + ProjectConfig.FILE }) {
			String p = ProjectConfig.explicitProblem(null, rel);
			assertNotNull(rel, p);
			assertTrue(p, p.startsWith(ProjectConfig.ENV + " must be a full path"));
			try {
				ProjectConfig.locate(null, rel, code);
				fail("relative " + ProjectConfig.ENV + " accepted: " + rel);
			} catch (IllegalArgumentException x) {
				assertEquals(p, x.getMessage());
			}
		}
		assertTrue(ProjectConfig.explicitProblem("rel.properties", null).startsWith("-D" + ProjectConfig.PROPERTY));
	}

	@Test
	public void relativeDlsSetting_isRefused() throws Exception {
		Path dir = EngineTestSupport.tmpDir("rel-dls");
		assertNull(DlsLocator.envProblem(dir.toString()));
		assertNull(DlsLocator.envProblem(dir + ";" + dir.resolve("MSXspirit01.dls")));
		for (String rel : new String[] { "mp3", dir + ";mp3\\MSXspirit01.dls", "\"..\\mp3\"" }) {
			String p = DlsLocator.envProblem(rel);
			assertNotNull(rel, p);
			assertTrue(p, p.startsWith(DlsLocator.ENV + " must list full paths"));
			try {
				DlsLocator.locate(null, rel, List.of(), BridgeEngine.DEFAULT_DLS);
				fail("relative MABI_DLS accepted: " + rel);
			} catch (IllegalArgumentException x) {
				assertEquals(p, x.getMessage());
			}
		}
	}
}
