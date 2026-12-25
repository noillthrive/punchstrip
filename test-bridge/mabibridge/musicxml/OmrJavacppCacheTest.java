package mabibridge.musicxml;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNull;

import java.nio.file.Path;

import org.junit.Test;

/** Spelling of the JavaCPP cache folder handed to Audiveris through JAVA_TOOL_OPTIONS (split at blanks). */
public class OmrJavacppCacheTest {

	static final String SEP = java.io.File.separator;

	@Test
	public void relativeToTheRunFolderSoBlanksAndHangulDoNotMatter() {
		Path out = Path.of(System.getProperty("java.io.tmpdir"), "피아노 duo", "out");
		Path home = out.resolve("_audiveris_home");
		assertEquals("_audiveris_home" + SEP + "javacpp", OmrRunner.javacppCacheArg(out, home));
		// the beam retry runs in out/beam015 with the same home
		assertEquals(".." + SEP + "_audiveris_home" + SEP + "javacpp", OmrRunner.javacppCacheArg(out.resolve("beam015"), home));
	}

	@Test
	public void absoluteOnlyWhenPlain() {
		if (!SEP.equals("\\")) {
			return; // one root on this platform: always relative
		}
		assertEquals("D:\\x\\javacpp", OmrRunner.javacppCacheArg(Path.of("C:\\o"), Path.of("D:\\x")));
		assertNull(OmrRunner.javacppCacheArg(Path.of("C:\\o"), Path.of("D:\\a b")));
		assertNull(OmrRunner.javacppCacheArg(Path.of("C:\\o"), Path.of("D:\\한글")));
	}
}
