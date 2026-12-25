package mabibridge;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;
import static org.junit.Assert.fail;

import java.nio.file.Path;
import java.util.List;

import org.junit.Test;

/**
 * The path options of the registered command line must be full paths, like the same settings in
 * environment variables. A relative value would resolve against the folder the agent app started the server in, so a
 * relative {@code --protect} would protect a different folder from one start to the next.
 */
public class MainPathOptionsTest {

	static final List<String> OPTIONS = List.of("--dls", "--protect", "--snapshots", "--log", "--render-dir");

	@Test
	public void relativeValuesAreRefusedWithOneLine() {
		for (String opt : OPTIONS) {
			for (String rel : new String[] { "rel", ".\\rel", "rel\\", "..\\rel", "\\no-drive", "C:no-backslash", "\"rel\"" }) {
				try {
					Main.Options.parse(new String[] { "serve", opt, rel });
					fail(opt + " " + rel + " accepted");
				} catch (Main.NotFullPath e) {
					assertTrue(e.getMessage(), e.getMessage().startsWith(opt + " must be a full path"));
					assertTrue(e.getMessage(), e.getMessage().endsWith("got: " + rel));
					assertEquals(1, e.getMessage().lines().count());
				}
			}
		}
		// a list for --dls with one relative entry is refused as a whole
		try {
			Main.Options.parse(new String[] { "--dls", "C:\\Nexon\\Mabinogi\\mp3;mp3" });
			fail("mixed --dls list accepted");
		} catch (Main.NotFullPath e) {
			assertTrue(e.getMessage(), e.getMessage().endsWith("got: mp3"));
		}
	}

	/** Every path in the usage text is one the options accept. */
	@Test
	public void usageShowsOnlyValuesTheOptionsAccept() {
		java.io.PrintStream old = System.err;
		java.io.ByteArrayOutputStream buf = new java.io.ByteArrayOutputStream();
		System.setErr(new java.io.PrintStream(buf, true, java.nio.charset.StandardCharsets.UTF_8));
		try {
			Main.usage();
		} finally {
			System.setErr(old);
		}
		String text = buf.toString(java.nio.charset.StandardCharsets.UTF_8);
		java.util.regex.Matcher m = java.util.regex.Pattern.compile("(--dls|--protect|--snapshots|--log|--render-dir) ([^\\s|\\]]+)")
				.matcher(text);
		int n = 0;
		while (m.find()) {
			n++;
			if (m.group(1).equals("--dls")) {
				Main.splitPaths(m.group(2));
			} else {
				Main.fullPath(m.group(1), m.group(2));
			}
		}
		assertTrue(text, n >= 6);
	}

	/** Each option's refusal shows an example that fits that option. */
	@Test
	public void eachOptionHasItsOwnExample() {
		String[][] expected = { { "--dls", "C:\\Nexon\\Mabinogi\\mp3" }, { "--protect", "C:\\Songs\\originals" },
				{ "--snapshots", "C:\\mabi-out\\snapshots" }, { "--log", "C:\\mabi-out\\bridge.log" },
				{ "--render-dir", "C:\\mabi-out\\render" } };
		for (String[] x : expected) {
			try {
				Main.Options.parse(new String[] { x[0], "rel" });
				fail(x[0]);
			} catch (Main.NotFullPath e) {
				assertTrue(e.getMessage(), e.getMessage().startsWith(x[0] + " must be a full path such as " + x[1] + " ("));
			}
		}
	}

	/** Spaces, quotes, trailing dots and mixed slashes give the same folder as the plain spelling. */
	@Test
	public void spacesAndQuotesAroundAValueAreDroppedOnce() {
		for (String opt : OPTIONS) {
			for (String v : new String[] { " C:\\Songs\\x", "C:\\Songs\\x ", " \"C:\\Songs\\x\" ", "C:\\Songs\\x\\",
					"C:/Songs\\x", "C:\\Songs\\x." }) {
				Main.Options o = Main.Options.parse(new String[] { opt, v });
				Path got = opt.equals("--dls") ? o.dls.get(0) : opt.equals("--protect") ? o.protect.get(0)
						: opt.equals("--snapshots") ? o.snapshots : opt.equals("--log") ? o.log : o.renderDir;
				assertEquals(opt + " [" + v + "]", Path.of("C:\\Songs\\x"), got);
			}
			for (String v : new String[] { "\"C:\\Songs\\x", "C:\\Songs\\x\"", "\"\"", " " }) {
				try {
					Main.Options.parse(new String[] { opt, v });
					fail(opt + " [" + v + "] accepted");
				} catch (Main.NotFullPath e) {
					assertEquals(1, e.getMessage().lines().count());
				}
			}
		}
	}

	@Test
	public void fullPathsAreTakenAsGiven() {
		Main.Options o = Main.Options.parse(new String[] { "serve", "--dls", "C:\\Nexon\\Mabinogi\\mp3, D:\\b.dls", "--protect",
				"C:\\Songs\\originals", "--protect", "\"C:\\With Space\\x\"", "--snapshots", "C:\\s\\..\\snaps", "--log",
				"C:\\logs\\bridge.log", "--render-dir", "\\\\host\\share\\render" });
		assertEquals(List.of(Path.of("C:\\Nexon\\Mabinogi\\mp3"), Path.of("D:\\b.dls")), o.dls);
		assertEquals(List.of(Path.of("C:\\Songs\\originals"), Path.of("C:\\With Space\\x")), o.protect);
		assertEquals(Path.of("C:\\snaps"), o.snapshots);
		assertEquals(Path.of("C:\\logs\\bridge.log"), o.log);
		assertEquals(Path.of("\\\\host\\share\\render"), o.renderDir);
	}
}
