package mabibridge.engine;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNotNull;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;
import static org.junit.Assert.fail;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;

import org.junit.Test;

/**
 * Every path-valued setting goes through {@link PathSetting}, and the value that is checked is the
 * value that takes effect. mabi-ear has the same rule and the same cases ({@code analysis/tests/test_path_settings.py}).
 */
public class PathSettingTest {

	private static final String B = "\\";

	/** Spellings of one folder that Windows opens as that folder. */
	static List<String> spellings(Path d) {
		String s = d.toString();
		List<String> l = new ArrayList<>(List.of(" " + s, s + " ", "  " + s + "  ", "\"" + s + "\"", " \"" + s + "\" ",
				"\" " + s + " \"", s + B, s + B + B));
		if (PathSetting.WINDOWS) {
			l.addAll(List.of(s + ".", s + ". .", s.replace(B, "/"), s.replaceFirst("\\\\", "/"), s + B + "x" + B + "..",
					s + B + ".", s.substring(0, 3) + s.substring(3).replaceFirst("\\\\", ".\\\\")));
		}
		return l;
	}

	static Path tmp() throws Exception {
		return Files.createTempDirectory("pathsetting").toAbsolutePath();
	}

	@Test
	public void spellingsOfOneFolderNormaliseToIt() throws Exception {
		Path d = tmp().resolve("guard");
		for (String sp : spellings(d)) {
			assertEquals(sp, d, PathSetting.full("--protect", sp, "C:\\Songs\\originals"));
		}
	}

	@Test
	public void valuesThatNameNoUsableFolderAreRefused() {
		for (String raw : new String[] { "\"C:\\x", "C:\\x\"", "C:\\a\"b\\c", "", "   ", "\"\"", "\" \"", "C:\\...\\x",
				"C:\\x\\ . ", "C:\\a|b", "C:\\a?b", "C:\\a:b" }) {
			try {
				PathSetting.full("--protect", raw, "C:\\Songs\\originals");
				fail("accepted: [" + raw + "]");
			} catch (PathSetting.Bad e) {
				assertFalse(raw, e.relative());
				assertEquals(raw, 1, e.getMessage().lines().count());
				assertTrue(e.getMessage(), e.getMessage().startsWith("--protect "));
			}
		}
	}

	@Test
	public void relativeValuesAreRefusedUnlessABaseIsGiven() throws Exception {
		Path base = tmp();
		for (String raw : new String[] { "rel", ".\\rel", "\\no-drive", "C:rel", " \"rel\" " }) {
			try {
				PathSetting.full("--log", raw, "C:\\mabi-out\\bridge.log");
				fail("accepted: " + raw);
			} catch (PathSetting.Bad e) {
				assertTrue(raw, e.relative());
				assertTrue(e.getMessage(), e.getMessage().contains("such as C:\\mabi-out\\bridge.log"));
			}
		}
		for (String raw : new String[] { "rel", ".\\rel", " \"rel\" ", "rel." }) {
			assertEquals(raw, base.resolve("rel"), PathSetting.of("protect.1", raw, base, ""));
		}
	}

	/** The whole way, from the option to a refused write: the option's value is the protected folder. */
	@Test
	public void commandLineProtectWithSpacesProtectsTheFolder() throws Exception {
		Path guard = Files.createDirectories(tmp().resolve("guard"));
		for (String sp : spellings(guard)) {
			List<Path> dirs = new ArrayList<>();
			for (Path p : mabibridge.MainAccess.protect("--protect", sp)) {
				dirs.add(p);
			}
			assertEquals(sp, List.of(guard), dirs);
			assertNotNull(sp, PathGuard.protectedBy(guard.resolve("sub").resolve("x.mmi"), dirs));
		}
	}

	@Test
	public void projectFileEntriesAreNormalised() throws Exception {
		Path t = tmp();
		Path a = t.resolve("a");
		Path b = t.resolve("b");
		Path f = Files.createDirectories(t.resolve("proj")).resolve(ProjectConfig.FILE);
		Files.writeString(f, "protect = \"" + a + "\" ; " + b + ". ;; \nprotect.x =  rel\\.  \nanalysis.dir = \" "
				+ t.resolve("ana") + " \"\n", StandardCharsets.UTF_8);
		ProjectConfig.Loaded l = ProjectConfig.load(f);
		assertEquals(List.of(a, b, t.resolve("proj").resolve("rel")), l.protect());
		assertEquals(List.of(), l.errors());
		assertEquals(t.resolve("ana"), l.analysisDir());
	}

	@Test
	public void projectFileProtectEntryThatNamesNoFolderStopsTheStart() throws Exception {
		Path f = Files.createDirectories(tmp().resolve("proj")).resolve(ProjectConfig.FILE);
		Files.writeString(f, "protect.1 = C:\\ok\nprotect.2 = \"C:\\x\n", StandardCharsets.UTF_8);
		ProjectConfig.Loaded l = ProjectConfig.load(f);
		assertEquals(List.of(Path.of("C:\\ok")), l.protect());
		assertEquals(1, l.errors().size());
		assertTrue(l.errors().get(0), l.errors().get(0).contains("protect.2"));
		String old = System.getProperty(ProjectConfig.PROPERTY);
		System.setProperty(ProjectConfig.PROPERTY, " \"" + f + "\" ");
		try {
			String p = ProjectConfig.startProblem();
			assertNotNull(p);
			assertTrue(p, p.contains("would not be protected"));
			assertEquals(p, mabibridge.MainAccess.envProblem());
		} finally {
			if (old == null) {
				System.clearProperty(ProjectConfig.PROPERTY);
			} else {
				System.setProperty(ProjectConfig.PROPERTY, old);
			}
		}
	}

	/** 0.8.0: a project file named explicitly that is missing, a folder or not UTF-8 text stops the start. */
	@Test
	public void explicitProjectFileThatCannotBeUsedStopsTheStart() throws Exception {
		Path t = tmp();
		Path folder = Files.createDirectories(t.resolve("a_folder"));
		Path bad = Files.createDirectories(t.resolve("bad")).resolve(ProjectConfig.FILE);
		Files.write(bad, new byte[] { 'p', '=', 'C', ':', '\\', 'x', '\n', (byte) 0xff, (byte) 0xfe, (byte) 0xfa, '\n' });
		Object[][] cases = { { t.resolve("nowhere").resolve(ProjectConfig.FILE), "does not exist" },
				{ folder, "not a file" }, { bad, "cannot be read" } };
		String old = System.getProperty(ProjectConfig.PROPERTY);
		try {
			for (Object[] c : cases) {
				System.setProperty(ProjectConfig.PROPERTY, " \"" + c[0] + "\" ");
				String p = ProjectConfig.startProblem();
				assertNotNull(c[0].toString(), p);
				assertTrue(p, p.contains((String) c[1]) && p.contains(c[0].toString()));
				assertEquals(p, mabibridge.MainAccess.envProblem());
			}
			System.setProperty(ProjectConfig.PROPERTY, " none ");
			assertNull(ProjectConfig.startProblem());
			Path ok = Files.createDirectories(t.resolve("ok")).resolve(ProjectConfig.FILE);
			Files.writeString(ok, "protect = " + t.resolve("guard") + "\n", StandardCharsets.UTF_8);
			System.setProperty(ProjectConfig.PROPERTY, ok.toString());
			assertNull(ProjectConfig.startProblem());
		} finally {
			if (old == null) {
				System.clearProperty(ProjectConfig.PROPERTY);
			} else {
				System.setProperty(ProjectConfig.PROPERTY, old);
			}
		}
	}

	/**
	 * Any failure while looking at an explicit project file ends in the one-line stop, never in an
	 * exception: a file locked by another process, Windows device names, a name too long for the file system, a path
	 * through a file. mabi-ear has the same cases ({@code test_path_settings.py}).
	 */
	@Test
	public void projectFileThatCannotEvenBeLookedAtIsAOneLineStop() throws Exception {
		Path t = tmp();
		Path locked = Files.createDirectories(t.resolve("locked")).resolve(ProjectConfig.FILE);
		Files.writeString(locked, "protect = " + t.resolve("guard") + "\n", StandardCharsets.UTF_8);
		Path plain = t.resolve("plain.txt");
		Files.writeString(plain, "x", StandardCharsets.UTF_8);
		List<String> paths = new ArrayList<>(List.of(plain.resolve(ProjectConfig.FILE).toString(),
				t.resolve("a".repeat(300)).resolve(ProjectConfig.FILE).toString()));
		if (PathSetting.WINDOWS) {
			paths.addAll(List.of("C:\\NUL", "C:\\CON\\" + ProjectConfig.FILE, "C:\\NUL\\" + ProjectConfig.FILE,
					"C:\\COM1"));
		}
		String old = System.getProperty(ProjectConfig.PROPERTY);
		try (java.nio.channels.FileChannel ch = java.nio.channels.FileChannel.open(locked,
				java.nio.file.StandardOpenOption.WRITE); java.nio.channels.FileLock lock = ch.lock()) {
			if (PathSetting.WINDOWS) {
				paths.add(locked.toString());       // a whole-file lock: Windows refuses the read
			}
			for (String raw : paths) {
				System.setProperty(ProjectConfig.PROPERTY, raw);
				String p;
				try {
					p = ProjectConfig.startProblem();
				} catch (RuntimeException e) {
					throw new AssertionError(raw + " threw " + e, e);
				}
				assertNotNull(raw, p);
				assertFalse(raw + ": " + p, p.contains("\n"));
				assertTrue(raw + ": " + p, p.startsWith("-D" + ProjectConfig.PROPERTY + " "));
			}
		} finally {
			if (old == null) {
				System.clearProperty(ProjectConfig.PROPERTY);
			} else {
				System.setProperty(ProjectConfig.PROPERTY, old);
			}
		}
	}

	@Test
	public void environmentValuesAreNormalised() throws Exception {
		Path t = tmp();
		assertEquals(List.of(t.resolve("a"), t.resolve("b")), DlsLocator.envPaths(" \"" + t.resolve("a") + "\" ; " + t.resolve("b") + ". ;"));
		assertNotNull(DlsLocator.envProblem("\"C:\\x"));
		assertEquals(t.resolve("o").toString(), mabibridge.MainAccess.checkOutEnv(" \"" + t.resolve("o") + ".\" "));
		Path f = Files.createDirectories(t.resolve("p")).resolve(ProjectConfig.FILE);
		assertEquals(f, ProjectConfig.locate(null, " \"" + f + "\" ", null));
		assertNull(ProjectConfig.locate(null, " \"none\" ", null));
		assertTrue(ProjectConfig.explicitProblem(null, "\"C:\\x").contains("quote"));
	}
}
