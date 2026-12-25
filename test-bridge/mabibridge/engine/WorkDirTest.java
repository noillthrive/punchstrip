package mabibridge.engine;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;
import static org.junit.Assert.fail;

import java.nio.file.Files;
import java.nio.file.Path;

import org.junit.After;
import org.junit.Test;

/**
 * Relative paths are resolved against the folder run-bridge.cmd was started in, not against the JVM's own working
 * directory (bridge\runtime). The launcher hands the folder over in the environment ({@value WorkDir#LAUNCHER_ENV},
 * named by {@code -Dmabibridge.workdir.env}) because java.exe gets its command line in the ANSI code page; when the
 * folder is named but unusable, relative paths are refused instead of resolved against some other folder.
 */
public class WorkDirTest {

	/** Folder names a user may have: Hangul, an en dash, an accented letter, an emoji, spaces, &amp; and %. */
	static final String[] NAMES = { "한글 폴더", "a – b", "café", "emoji 🎵", "with space", "proj & co (1) !x",
			"pct%PATH%dir" };

	private final String before = System.getProperty(WorkDir.PROPERTY);
	private final String beforeEnv = System.getProperty(WorkDir.FROM_ENV);

	@After
	public void restore() {
		set(WorkDir.PROPERTY, before);
		set(WorkDir.FROM_ENV, beforeEnv);
	}

	private static void set(String k, String v) {
		if (v == null) {
			System.clearProperty(k);
		} else {
			System.setProperty(k, v);
		}
	}

	@Test
	public void relativePathsUseTheStartingFolder() throws Exception {
		Path start = EngineTestSupport.tmpDir("workdir-start");
		System.setProperty(WorkDir.PROPERTY, start.toString());
		assertEquals(start.normalize(), WorkDir.get());
		assertEquals(start.resolve("a").resolve("b.json"), WorkDir.absolute(Path.of("a", "b.json")));
		assertEquals(start.getParent().resolve("x.json"), WorkDir.absolute(Path.of("..", "x.json")).normalize());
		// the path guard (every tool path goes through it) uses the same base
		assertEquals(start.resolve("c.mmi"), PathGuard.requireLocal(Path.of("c.mmi"), false, "path"));
		// an absolute path is unchanged
		Path abs = start.getRoot().resolve("elsewhere").resolve("d.wav");
		assertEquals(abs, WorkDir.absolute(abs));
		// a drive root
		System.setProperty(WorkDir.PROPERTY, start.getRoot() + ".");
		assertEquals(start.getRoot(), WorkDir.get());
		System.setProperty(WorkDir.PROPERTY, start.getRoot().toString());
		assertEquals(start.getRoot(), WorkDir.get());
	}

	@Test
	public void everyUnicodeFolderName_works() throws Exception {
		Path base = EngineTestSupport.tmpDir("workdir-names");
		for (String n : NAMES) {
			Path start = Files.createDirectories(base.resolve(n));
			System.setProperty(WorkDir.PROPERTY, start.toString());
			assertEquals(n, start.resolve("rel.json"), WorkDir.absolute(Path.of("rel.json")));
			assertEquals(n, start.resolve("sub").resolve("x.mmi"), PathGuard.requireLocal(Path.of("sub", "x.mmi"), false, "path"));
		}
	}

	@Test
	public void withoutTheProperties_theProcessFolder() {
		System.clearProperty(WorkDir.PROPERTY);
		System.clearProperty(WorkDir.FROM_ENV);
		assertEquals(Path.of("").toAbsolutePath().normalize(), WorkDir.get());
		assertTrue(WorkDir.absolute(Path.of("z")).isAbsolute());
		assertTrue(WorkDir.state().known());
	}

	/** The launcher's hand-over: the variable named by -Dmabibridge.workdir.env (here PATH-like ones that exist). */
	@Test
	public void fromTheNamedEnvironmentVariable() {
		System.clearProperty(WorkDir.PROPERTY);
		String sysroot = System.getenv("SystemRoot");
		if (sysroot != null) {
			System.setProperty(WorkDir.FROM_ENV, "SystemRoot");
			assertEquals(Path.of(sysroot).normalize(), WorkDir.get());
			assertEquals("SystemRoot", WorkDir.state().source());
		}
		// a variable that is not set: unknown, relative paths refused, absolute ones still fine
		System.setProperty(WorkDir.FROM_ENV, "MABIBRIDGE_TEST_NO_SUCH_VARIABLE_42");
		assertFalse(WorkDir.state().known());
		refused(Path.of("rel.json"));
		Path abs = Path.of(System.getProperty("java.io.tmpdir")).toAbsolutePath();
		assertEquals(abs, WorkDir.absolute(abs));
		assertTrue(WorkDir.describe().startsWith("unknown"));
	}

	/**
	 * A folder that arrived damaged (the "?" of the ANSI code page), relative, missing, or empty makes the starting
	 * folder unknown: every relative path is refused with BAD_PATH, never resolved against the JVM's folder.
	 */
	@Test
	public void unusableStartingFolder_refusesRelativePaths() throws Exception {
		Path start = EngineTestSupport.tmpDir("workdir-bad");
		for (String bad : new String[] { start + "\\a ? b", "relative\\not-used", "", "  ",
				start.resolve("does-not-exist").toString() }) {
			System.setProperty(WorkDir.PROPERTY, bad);
			assertFalse(bad, WorkDir.state().known());
			refused(Path.of("rel.json"));
			try {
				PathGuard.requireLocal(Path.of("rel.mmi"), false, "path");
				fail("requireLocal accepted a relative path with an unknown starting folder: " + bad);
			} catch (EngineException e) {
				assertEquals(EngineException.BAD_PATH, e.code());
			}
			// the JVM's own folder is never used instead
			assertTrue(WorkDir.describe().contains("refused"));
		}
	}

	private static void refused(Path rel) {
		try {
			Path p = WorkDir.absolute(rel);
			fail("relative path resolved although the starting folder is unknown: " + p);
		} catch (EngineException e) {
			assertEquals(EngineException.BAD_PATH, e.code());
			assertTrue(e.getMessage(), e.getMessage().contains("절대 경로"));
		}
	}
}
