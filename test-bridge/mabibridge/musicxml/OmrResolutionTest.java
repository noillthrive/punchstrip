package mabibridge.musicxml;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNotNull;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;

import java.util.List;
import java.util.Map;
import java.util.TreeMap;

import org.junit.Test;

/**
 * Resolution facts in Audiveris logs (image size, interline, pages removed for resolution) and the resolution plan built
 * from them. No Audiveris needed: the log lines have the shape of real Audiveris 5.11 logs.
 */
public class OmrResolutionTest {

	/** A dense score at 300 DPI: small page, staff spacing 10 px — Audiveris removes the page (two-line message). */
	static final String LOW = String.join("\n",
			"2026-01-01 10:00:00,000 INFO [band]                 Book.java:560  | 2 sheets in C:\\x\\band.pdf",
			"2026-01-01 10:00:00,100 INFO []                 Book.java:1929 | Book reaching PAGE on sheets:[#1#2]",
			"2026-01-01 10:00:01,000 INFO [band#1]            SheetStub.java:1278 | Loaded image #1 2083x2750 from C:\\x\\band.pdf",
			"2026-01-01 10:00:01,100 INFO [band#1]       StepMonitoring.java:98   | SCALE",
			"2026-01-01 10:00:01,200 WARN [band#1]            SheetStub.java:411  | band#1",
			" With a too low interline value of 10 pixels,",
			" either this sheet contains no multi-line staves,",
			" or the picture resolution is too low (try 300 DPI).",
			" This interline value is NOT RELIABLE!",
			"2026-01-01 10:00:01,300 INFO [band#1]            SheetStub.java:1194 | Sheet band#1 flagged as invalid.",
			"2026-01-01 10:00:01,300 WARN [band#1]                 Book.java:2044 | Error processing stub "
					+ "org.audiveris.omr.step.StepException: Sheet removed",
			"java.util.concurrent.ExecutionException: org.audiveris.omr.step.StepException: Sheet removed",
			"\tat org.audiveris.omr.sheet.SheetStub.doOneStep(SheetStub.java:519)",
			"2026-01-01 10:00:02,000 INFO [band#2]            SheetStub.java:1278 | Loaded image #2 2083x2750 from C:\\x\\band.pdf",
			"2026-01-01 10:00:02,100 INFO [band#2]            ScaleStep.java:65   | Scale{ small_interline(17,18,18) "
					+ "interline(14,15,15) line(2,2,3) beam(9)}",
			"2026-01-01 10:00:20,000 INFO [band#2]       StepMonitoring.java:98   | PAGE");

	/** An oversized page at 300 DPI (the pixel count printed with the locale's grouping). */
	static String large(String count, String max) {
		return String.join("\n",
				"2026-01-01 10:00:00,000 INFO [organ]                 Book.java:560  | 1 sheet in C:\\x\\organ.pdf",
				"2026-01-01 10:00:01,000 INFO [organ]            SheetStub.java:1278 | Loaded image #1 12750x16500 from C:\\x\\organ.pdf",
				"2026-01-01 10:00:01,100 WARN [organ]            SheetStub.java:411  | Too large image: " + count + " pixels (vs " + max
						+ " max)",
				"2026-01-01 10:00:01,100 INFO [organ]            SheetStub.java:1194 | Sheet organ flagged as invalid.");
	}

	@Test
	public void logFactsLowInterlineOverTwoLines() {
		OmrLog l = OmrLog.parse(LOW);
		assertEquals(Integer.valueOf(2), l.pages);
		assertEquals(new OmrLog.PageImage(2083, 2750), l.images.get(1));
		assertEquals(new OmrLog.PageImage(2083, 2750), l.images.get(2));
		OmrLog.Drop d = l.drops.get(1);
		assertNotNull(d);
		assertEquals(OmrLog.INTERLINE_TOO_LOW, d.cause());
		assertEquals(10, d.value());
		assertNull(d.limit());
		assertNull("page 2 was read", l.drops.get(2));
		// the main interline, not the small one
		assertEquals(Integer.valueOf(15), l.interlines.get(2));
		assertEquals(List.of(1), List.copyOf(l.invalidPages));
		assertTrue(l.note, l.parsed);
	}

	@Test
	public void logFactsTooLargeAnyGrouping() {
		for (String[] c : new String[][] { { "210,375,000", "20,000,000" }, { "210.375.000", "20.000.000" },
				{ "210\u00a0375\u00a0000", "20\u00a0000\u00a0000" }, { "210\u202f375\u202f000", "20\u202f000\u202f000" },
				{ "210'375'000", "20'000'000" }, { "210375000", "20000000" } }) {
			OmrLog l = OmrLog.parse(large(c[0], c[1]));
			OmrLog.Drop d = l.drops.get(1);
			assertNotNull(c[0], d);
			assertEquals(OmrLog.TOO_LARGE, d.cause());
			assertEquals(210_375_000L, d.value());
			assertEquals(Long.valueOf(20_000_000L), d.limit());
			assertEquals(20_000_000L, OmrResolution.pixelLimit(l, List.of()));
		}
	}

	@Test
	public void consoleFormatAndTooHigh() {
		String console = String.join("\n", "INFO  [big] Book 560 | 1 sheet in C:\\x\\big.png",
				"INFO  [big] SheetStub 1278 | Loaded image #1 1000x1400 from C:\\x\\big.png",
				"WARN  [big] SheetStub 411 | big", " With a too high interline value of 150 pixels,",
				" this sheet does not seem to contain multi-line staves.");
		OmrLog l = OmrLog.parse(console);
		assertEquals(OmrLog.INTERLINE_TOO_HIGH, l.drops.get(1).cause());
		assertEquals(150, l.drops.get(1).value());
	}

	@Test
	public void tooLargeWithUnknownInterlineTakesTheLargestResolutionUnderTheLimit() {
		Map<Integer, OmrResolution.Page> k = new TreeMap<>();
		OmrResolution.learn(k, OmrLog.parse(large("210,375,000", "20,000,000")), 300);
		OmrResolution.Plan p = OmrResolution.plan(k, 20_000_000L);
		// sqrt(0.95 × 20,000,000 × 300² / (12750 × 16500)) = 90.16
		assertEquals(Integer.valueOf(90), p.dpi());
		assertTrue(p.feasible());
		assertTrue(p.why(), p.why().contains("모름"));
		long px = OmrResolution.pixelsAt(k.get(1), 90);
		assertTrue(px + "", px < 20_000_000L);
	}

	@Test
	public void lowInterlineAimsAt20PixelsButStaysUnderThePixelLimit() {
		Map<Integer, OmrResolution.Page> k = new TreeMap<>();
		OmrResolution.learn(k, OmrLog.parse(LOW), 300);
		OmrResolution.Plan p = OmrResolution.plan(k, 20_000_000L);
		// page 1 wants 300 × 20 / 10 = 600 DPI; the pixel limit allows sqrt(0.95 × 2e7 × 300² / (2083 × 2750)) = 546.4
		assertEquals(Integer.valueOf(546), p.dpi());
		assertTrue(p.feasible());
		assertTrue(p.unworkable().isEmpty());
		assertEquals(Integer.valueOf(18), OmrResolution.interlineAt(k.get(1), 546));
		assertTrue(OmrResolution.pixelsAt(k.get(1), 546) < 20_000_000L);
		// page 2 (15 px at 300) gets 27 px: Audiveris reads up to 100
		assertEquals(Integer.valueOf(27), OmrResolution.interlineAt(k.get(2), 546));
		// a higher limit given by the caller lifts the bound: then the target is reached
		OmrResolution.Plan q = OmrResolution.plan(k, 40_000_000L);
		assertEquals(Integer.valueOf(600), q.dpi());
	}

	@Test
	public void noSingleResolutionIsACompromiseThatSaysSo() {
		Map<Integer, OmrResolution.Page> k = new TreeMap<>();
		// tiny staves (4 px at 300 DPI) on a full-size page: 12 px needs 900 DPI, the limit allows 546
		k.put(1, new OmrResolution.Page(1, 2083 * 2750 / 90000.0, 4 / 300.0));
		OmrResolution.Plan p = OmrResolution.plan(k, 20_000_000L);
		assertFalse(p.feasible());
		assertEquals(Integer.valueOf(546), p.dpi());
		assertEquals(List.of(1), p.unworkable());
		assertTrue(p.why(), p.why().contains("900"));
	}

	@Test
	public void pagesOfDifferentSizesShareOneResolution() {
		Map<Integer, OmrResolution.Page> k = new TreeMap<>();
		k.put(1, new OmrResolution.Page(1, 2550 * 3300 / 90000.0, 20 / 300.0)); // letter page, 20 px at 300: fine
		k.put(2, new OmrResolution.Page(2, 5100 * 6600 / 90000.0, Double.NaN)); // double-size page, too large at 300
		OmrResolution.Plan p = OmrResolution.plan(k, 20_000_000L);
		// page 2 bounds it: sqrt(0.95 × 2e7 / (5100 × 6600 / 90000)) = 225.9; page 1 still gets 15 px (≥ 12)
		assertEquals(Integer.valueOf(225), p.dpi());
		assertTrue(p.feasible());
		assertEquals(Integer.valueOf(15), OmrResolution.interlineAt(k.get(1), 225));
	}

	@Test
	public void tooHighInterlineLowersTheResolution() {
		Map<Integer, OmrResolution.Page> k = new TreeMap<>();
		OmrLog l = OmrLog.parse(String.join("\n", "INFO  [big] Book 560 | 1 sheet in C:\\x\\big.pdf",
				"INFO  [big] SheetStub 1278 | Loaded image #1 2550x3300 from C:\\x\\big.pdf", "WARN  [big] SheetStub 411 | big",
				" With a too high interline value of 150 pixels,"));
		OmrResolution.learn(k, l, 300);
		OmrResolution.Plan p = OmrResolution.plan(k, 20_000_000L);
		assertEquals(Integer.valueOf(40), p.dpi());
	}

	@Test
	public void optionsAndLimits() {
		List<String> o = List.of("org.audiveris.omr.sheet.ScaleBuilder.beamMinFraction=0.15", OmrResolution.DPI_KEY + "=150",
				OmrResolution.PIXEL_KEY + "=30000000");
		assertTrue(OmrResolution.callerSetsDpi(o));
		assertFalse(OmrResolution.callerSetsDpi(List.of("org.audiveris.x=1")));
		assertEquals(Long.valueOf(150), OmrResolution.optionValue(o, OmrResolution.DPI_KEY));
		assertEquals(30_000_000L, OmrResolution.pixelLimit(OmrLog.parse(""), o));
		assertEquals(OmrResolution.DEFAULT_PIXEL_LIMIT, OmrResolution.pixelLimit(OmrLog.parse(""), List.of()));
		assertNull(OmrResolution.plan(new TreeMap<>(), 20_000_000L).dpi());
	}

	/** A tiny page that 1200 DPI cannot fix names no page "-1" and does not blame the pixel limit. */
	@Test
	public void theResolutionCapIsNamedAsSuch() {
		Map<Integer, OmrResolution.Page> k = new TreeMap<>();
		// a 1 x 1.4 inch page whose staff spacing is 2 px at 300 DPI: 12 px would need 1800 DPI
		k.put(1, new OmrResolution.Page(1, 1.0 * 1.4, 2 / 300.0));
		OmrResolution.Plan p = OmrResolution.plan(k, 20_000_000L);
		assertFalse(p.feasible());
		assertEquals(Integer.valueOf(OmrResolution.MAX_DPI), p.dpi());
		assertTrue(p.capReached());
		assertFalse(p.pagesDisagree());
		assertFalse(p.why(), p.why().contains("-1"));
		assertFalse(p.why(), p.why().contains("픽셀 한도"));
		assertTrue(p.why(), p.why().contains("가장 높은 해상도는 1200DPI"));
	}

	/** One page needs more than another allows: the plan says so and points to sheets. */
	@Test
	public void pagesThatNeedDifferentResolutionsPointToSheets() {
		Map<Integer, OmrResolution.Page> k = new TreeMap<>();
		k.put(1, new OmrResolution.Page(1, 210_375_000 / 90000.0, Double.NaN));     // a huge organ page: <= 90 DPI
		k.put(2, new OmrResolution.Page(2, 2083 * 2750 / 90000.0, 10 / 300.0));    // dense staves: >= 360 DPI
		OmrResolution.Plan p = OmrResolution.plan(k, 20_000_000L);
		assertFalse(p.feasible());
		assertTrue(p.pagesDisagree());
		assertFalse(p.capReached());
		assertEquals(List.of(2), p.unworkable());
		assertTrue(p.why(), p.why().contains("sheets"));
		assertTrue(p.why(), p.why().contains("1쪽은 픽셀 한도"));
	}

	/** The ceiling of a page bounded by Audiveris's largest interline is not called the pixel limit. */
	@Test
	public void anInterlineCeilingIsNotCalledThePixelLimit() {
		Map<Integer, OmrResolution.Page> k = new TreeMap<>();
		k.put(1, new OmrResolution.Page(1, 1.0, 60 / 300.0));                       // huge staves on a small page
		OmrResolution.Plan p = OmrResolution.plan(k, 20_000_000L);
		assertTrue(p.why(), p.feasible());
		assertFalse(p.why(), p.why().contains("픽셀 한도"));
	}
}
