package mabibridge.render;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNotNull;
import static org.junit.Assert.assertTrue;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.TreeSet;

import org.junit.Assume;
import org.junit.BeforeClass;
import org.junit.Test;

import mabibridge.engine.BridgeEngine;
import mabibridge.engine.HoldTime;
import mabibridge.engine.InstrumentTable;

/** The table of hold times against the installed game files. Skipped without the Mabinogi DLS. */
public class HoldTimeRenderTest {

	private static BridgeEngine engine;

	@BeforeClass
	public static void setUp() throws IOException {
		boolean dls = BridgeEngine.defaultDls().stream().anyMatch(Files::isRegularFile);
		if (!dls) {
			System.err.println("[SKIP] HoldTimeRenderTest: DLS 파일 없음 " + BridgeEngine.defaultDls());
		}
		Assume.assumeTrue("DLS 파일 없음", dls);
		engine = HoldTimeTable.engine(Files.createTempDirectory(Path.of(System.getProperty("java.io.tmpdir")), "hold-"));
	}

	/** Program and pitch that do not stand in the table: it gives them from their neighbours. */
	private static final int[][] BETWEEN = { { 1, 45 }, { 20, 44 }, { 21, 37 }, { 22, 50 }, { 23, 35 }, { 24, 33 }, { 25, 36 }, { 29, 32 },
			{ 55, 61 }, { 90, 28 } };

	/** Pitches between those of the table, played louder and shorter than when it was made. */
	@Test
	public void theTableGivesThePitchesBetweenItsOwn() {
		StringBuilder off = new StringBuilder();
		for (int[] c : BETWEEN) {
			assertTrue(c[0] + " " + c[1] + " stands in the table", !HoldTime.anchors(c[0]).containsKey(c[1]));
			double rendered = HoldTimeTable.measure(engine, engine.instrumentTable().get(c[0]), List.of(c[1]), 9, 13).get(c[1]).gone();
			double table = HoldTime.seconds(c[0], c[1]);
			System.err.println(String.format("[hold] program %d pitch %d: table %.2f, render %.2f", c[0], c[1], table, rendered));
			if (!HoldTimeTable.near(table, rendered, 0.15)) {
				off.append(String.format(" %d:%d table %.2f render %.2f", c[0], c[1], table, rendered));
			}
		}
		assertEquals("", off.toString());
	}

	/** The classes of the bass, which has both, and of an instrument on either side come out the same. */
	@Test
	public void theClassesFollowFromTheSound() {
		for (int program : new int[] { 24, 29, 55 }) {
			HoldTimeTable.kinds(HoldTimeTable.measure(engine, engine.instrumentTable().get(program), HoldTimeTable.pitches(program), 9, 13))
					.forEach((k, kind) -> assertEquals(program + " pitch " + k, kind, HoldTime.kind(program, k)));
		}
	}

	/** The table knows every pitch with a sample, and "none" means that the game files have no such instrument. */
	@Test
	public void theTableCoversTheSamples() {
		for (InstrumentTable.Instrument i : engine.instrumentTable().list(null)) {
			if (HoldTimeTable.melodic(i)) {
				TreeSet<Integer> pitches = HoldTimeTable.pitches(i.program());
				assertEquals("program " + i.program(), pitches.isEmpty(), HoldTime.anchors(i.program()).isEmpty());
				if (!pitches.isEmpty()) {
					assertEquals("program " + i.program(), pitches.first(), HoldTime.anchors(i.program()).firstKey());
					assertEquals("program " + i.program(), pitches.last(), HoldTime.anchors(i.program()).lastKey());
					pitches.forEach(k -> assertNotNull(i.program() + " pitch " + k, HoldTime.kind(i.program(), k)));
				}
			}
		}
	}
}
