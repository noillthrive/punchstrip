package mabibridge.musicxml;

import static mabibridge.musicxml.Mx.attrs;
import static mabibridge.musicxml.Mx.measure;
import static mabibridge.musicxml.Mx.n;
import static mabibridge.musicxml.Mx.part;
import static mabibridge.musicxml.Mx.score;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;
import static org.junit.Assert.fail;

import java.io.ByteArrayOutputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.zip.Deflater;
import java.util.zip.ZipEntry;
import java.util.zip.ZipOutputStream;

import org.junit.Test;

import mabibridge.engine.EngineException;

/** Size discipline of the MusicXML reader: .mxl entries, plain files, XML nesting and entities. */
public class MxlLimitsTest {

	public static final String CONTAINER = "<container><rootfiles><rootfile full-path=\"s.musicxml\"/></rootfiles></container>";

	static String small() {
		return score("Finale v27", part("P1", "Flute", measure(1, attrs(1, 0, "4/4", null, "G2"), n("C5", 4))));
	}

	/** A zip of (name, bytes) pairs; {@code zeros} entries are given as a size in bytes of zeros. */
	public static byte[] zip(Object... entries) throws Exception {
		ByteArrayOutputStream bo = new ByteArrayOutputStream();
		try (ZipOutputStream z = new ZipOutputStream(bo)) {
			z.setLevel(Deflater.BEST_COMPRESSION);
			for (int i = 0; i < entries.length; i += 2) {
				z.putNextEntry(new ZipEntry((String) entries[i]));
				Object v = entries[i + 1];
				if (v instanceof Integer size) {
					byte[] chunk = new byte[1 << 20];
					for (int left = size; left > 0; left -= chunk.length) {
						z.write(chunk, 0, Math.min(left, chunk.length));
					}
				} else {
					z.write(v instanceof byte[] b ? b : String.valueOf(v).getBytes(StandardCharsets.UTF_8));
				}
				z.closeEntry();
			}
		}
		return bo.toByteArray();
	}

	static String expectFail(byte[] bytes) {
		try {
			MusicXmlReader.read(Path.of("t.mxl"), bytes, null, null);
			fail("loaded");
			return null;
		} catch (EngineException e) {
			assertEquals(MxlFile.LOAD_FAILED, e.code());
			return e.getMessage();
		}
	}

	static final int MB = 1024 * 1024;

	@Test
	public void bigSideEntriesBeforeTheScoreStopAtTheTotalLimit() throws Exception {
		// a small .mxl whose side entries inflate to far more than the score, those entries first
		byte[] bomb = zip("pad0.bin", 40 * MB, "pad1.bin", 40 * MB, "META-INF/container.xml", CONTAINER, "s.musicxml", small());
		assertTrue(bomb.length < 1 * MB);
		String m = expectFail(bomb);
		assertTrue(m, m.contains("64 MB") && m.contains("pad1.bin"));
	}

	@Test
	public void bigSideEntriesAfterTheScoreAreNeverRead() throws Exception {
		byte[] z = zip("META-INF/container.xml", CONTAINER, "s.musicxml", small(), "pad0.bin", 40 * MB, "pad1.bin", 40 * MB,
				"pad2.bin", 40 * MB);
		long t0 = System.nanoTime();
		MusicXmlReader.Result r = MusicXmlReader.read(Path.of("t.mxl"), z, null, null);
		assertEquals(1, r.noteCount());
		assertTrue("read past the score", (System.nanoTime() - t0) / 1e6 < 2000);
	}

	@Test
	public void scoreEntryContainerAndEntryCountAreCapped() throws Exception {
		// score entry over 32 MB (padding inside a comment)
		String big = small().replace("<part-list>", "<!--" + " ".repeat(33 * MB) + "--><part-list>");
		String m = expectFail(zip("META-INF/container.xml", CONTAINER, "s.musicxml", big));
		assertTrue(m, m.contains("s.musicxml") && m.contains("32 MB"));
		// container over 1 MB
		String bigContainer = CONTAINER.replace("<rootfiles>", "<!--" + " ".repeat(2 * MB) + "--><rootfiles>");
		m = expectFail(zip("META-INF/container.xml", bigContainer, "s.musicxml", small()));
		assertTrue(m, m.contains("container.xml") && m.contains("1 MB"));
		// more than 1000 entries before the score
		Object[] many = new Object[2 * 1001 + 4];
		for (int i = 0; i < 1001; i++) {
			many[2 * i] = "x" + i + ".txt";
			many[2 * i + 1] = "x";
		}
		many[2002] = "META-INF/container.xml";
		many[2003] = CONTAINER;
		many[2004] = "s.musicxml";
		many[2005] = small();
		m = expectFail(zip(many));
		assertTrue(m, m.contains("1000"));
	}

	@Test
	public void rootfileChoiceIsUnchanged() throws Exception {
		// container after the score, a decoy .xml before it
		String decoy = score("Finale v27", part("P1", "Decoy", measure(1, attrs(1, 0, "4/4", null, "G2"), n("C5", 1), n("D5", 1),
				n("E5", 2))));
		assertEquals(1, MusicXmlReader.read(Path.of("t.mxl"), zip("a.xml", decoy, "s.musicxml", small(), "META-INF/container.xml",
				CONTAINER), null, null).noteCount());
		// container names a missing entry: the first .musicxml/.xml outside META-INF
		assertEquals(3, MusicXmlReader.read(Path.of("t.mxl"), zip("META-INF/container.xml", CONTAINER, "a.xml", decoy), null, null)
				.noteCount());
		// no container
		assertEquals(1, MusicXmlReader.read(Path.of("t.mxl"), zip("s.musicxml", small(), "a.xml", decoy), null, null).noteCount());
	}

	@Test
	public void plainFileSizeIsCappedBeforeReading() throws Exception {
		Path dir = Files.createTempDirectory(Path.of(System.getProperty("java.io.tmpdir")), "mxl-big-");
		Path f = dir.resolve("big.musicxml");
		Files.writeString(f, small().replace("<part-list>", "<!--" + " ".repeat(33 * MB) + "--><part-list>"));
		try {
			MxlFile.readFile(f);
			fail();
		} catch (EngineException e) {
			assertEquals(MxlFile.LOAD_FAILED, e.code());
			assertTrue(e.getMessage(), e.getMessage().contains("32 MB"));
		}
		Path ok = dir.resolve("ok.musicxml");
		Files.writeString(ok, small());
		assertEquals(1, MusicXmlReader.read(ok, MxlFile.readFile(ok), null, null).noteCount());
	}

	@Test
	public void deepNestingAndEntityExpansionAreRefused() {
		String deep = small().replace("<part-list>", "<x>".repeat(300) + "</x>".repeat(300) + "<part-list>");
		String m = expectFail(deep.getBytes(StandardCharsets.UTF_8));
		assertTrue(m, m.toLowerCase().contains("depth") || m.contains("256"));
		// nesting MusicXML actually uses still loads
		String fine = small().replace("<part-list>", "<x>".repeat(100) + "</x>".repeat(100) + "<part-list>");
		assertEquals(1, MusicXmlReader.read(Path.of("t.musicxml"), fine.getBytes(StandardCharsets.UTF_8), null, null).noteCount());
		// billion laughs: never expanded (load fails or the entity text is absent)
		StringBuilder dtd = new StringBuilder("<!DOCTYPE score-partwise [<!ENTITY a0 \"lol\">");
		for (int i = 1; i <= 10; i++) {
			dtd.append("<!ENTITY a").append(i).append(" \"").append(("&a" + (i - 1) + ";").repeat(10)).append("\">");
		}
		dtd.append("]>");
		String laughs = small().replaceFirst("<!DOCTYPE[^>]*>", java.util.regex.Matcher.quoteReplacement(dtd.toString()))
				.replace("<part-name>Flute",
				"<part-name>&a10;Flute");
		try {
			MusicXmlReader.Result r = MusicXmlReader.read(Path.of("t.musicxml"), laughs.getBytes(StandardCharsets.UTF_8), null,
					null);
			assertTrue(!String.valueOf(r.report()).contains("lollol"));
		} catch (EngineException e) {
			assertEquals(MxlFile.LOAD_FAILED, e.code());
		}
	}
}
