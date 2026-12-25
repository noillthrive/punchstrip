package mabibridge.render;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;

import org.junit.Assume;
import org.junit.BeforeClass;
import org.junit.Test;

import mabibridge.engine.BridgeEngine;
import mabibridge.engine.Hygiene;
import mabibridge.engine.NoteSpec;
import mabibridge.engine.Project;

/**
 * Why score_close_gaps mode gaps closes nothing by default on short one-shot samples (big drum 66, small drum 67,
 * cymbals 68, hand bells 69-76, empty bottles 7-13, bird cards 14-16): on the DLS render, closing every 6-tick rest of
 * 18-tick hits at 120 bpm leaves a difference signal only 0 to 12 dB below the original (66-68 -5.9 to
 * -8.9 dB, bells -5.2 to -8.6, bottles -4.2 to +0.4, bird cards 14-16 -4.7 to -11.5; for comparison piano 21 -21, bass 29
 * -15, lute 0 -11.5 dB; the short bird card 17 -84 dB, so it keeps the default gap).
 * The test checks that the default closes nothing on them, that an explicit max_gap_ticks still closes the rests with
 * the warning default_gap_0, and that the render difference stays above -15 dB (clearly audible). Skipped without the
 * Mabinogi DLS (the default check runs anyway).
 */
public class GapsPercussionRenderTest {

	/** The bound of DrumFillRenderTest: a change below it counts as small. */
	static final double AUDIBLE_DB = -15.0;
	static final int[] SHORT_SAMPLES = { 66, 67, 68, 69, 70, 71, 72, 73, 74, 75, 76, 7, 8, 9, 10, 11, 12, 13 };

	static Path tmp;

	@BeforeClass
	public static void setUp() throws IOException {
		Path base = Path.of(System.getProperty("java.io.tmpdir"));
		Files.createDirectories(base);
		tmp = Files.createTempDirectory(base, "gaps-perc-render-");
	}

	static List<NoteSpec> hits(int pitch) {
		List<NoteSpec> l = new ArrayList<>();
		for (int i = 0; i < 32; i++) {
			l.add(NoteSpec.at(i * 24L, 18, pitch + (i % 4 == 3 ? 2 : 0), 10));
		}
		return l;
	}

	private static Project score(BridgeEngine engine, int prog) {
		Project p = engine.newProject("gaps", null, "4/4", 120);
		p.addTrack("t", prog, null, null, null);
		p.putNotes(1, "melody", hits(60), "strict", false);
		return p;
	}

	@Test
	public void defaultClosesNothingOnShortSamples() throws IOException {
		BridgeEngine engine = new BridgeEngine(BridgeEngine.Config.defaults().withSnapshots(tmp.resolve("s1"))
				.withDls(List.of(tmp.resolve("none.dls"))));
		for (int prog : new int[] { 66, 67, 68, 69, 70, 76, 7, 13, 14, 16 }) {
			assertEquals("default gap of " + prog, 0, Hygiene.gapRule(prog).maxGap());
			Hygiene.GapResult r = score(engine, prog).closeGaps(1, null, null, null, null, Hygiene.MODE_GAPS, true, true, null,
					null);
			assertEquals("program " + prog + " changed by default", 0, r.notesChanged());
		}
		assertTrue(Hygiene.gapRule(0).maxGap() > 0);
		assertTrue("the short bird card 17 keeps the default (render difference -84 dB)", Hygiene.gapRule(17).maxGap() > 0);
	}

	@Test
	public void forcedGapsChangeShortSamplesAudibly() {
		boolean dls = BridgeEngine.defaultDls().stream().anyMatch(Files::isRegularFile);
		if (!dls) {
			System.err.println("[SKIP] GapsPercussionRenderTest: DLS 파일 없음 " + BridgeEngine.defaultDls());
		}
		Assume.assumeTrue("DLS 파일 없음", dls);
		BridgeEngine engine = new BridgeEngine(BridgeEngine.Config.defaults().withSnapshots(tmp.resolve("snapshots")));
		engine.ensureDls();
		StringBuilder rep = new StringBuilder();
		WavRender.Request req = new WavRender.Request(null, null, null, null, null, 3.0, null, null, false);
		for (int prog : new int[] { 66, 67, 68, 69, 70, 71, 72, 73, 74, 75, 76, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 0, 21, 29 }) {
			Project p = score(engine, prog);
			OfflineRenderer.Audio before = WavRender.renderInMemory(engine, p, req).get(0);
			Hygiene.GapResult r = p.closeGaps(1, null, null, null, 6, Hygiene.MODE_GAPS, false, false, null, null);
			double[] d = DrumFillRenderTest.diff(before, WavRender.renderInMemory(engine, p, req).get(0));
			rep.append(String.format("program %d: %d closed, rms(d) %.1f dB%n", prog, r.notesChanged(), d[1]));
			boolean shortSample = java.util.Arrays.stream(SHORT_SAMPLES).anyMatch(x -> x == prog);
			if (shortSample) {
				assertEquals("program " + prog, 31, r.notesChanged());
				assertTrue("program " + prog + " warning " + r.warnings(),
						r.warnings().stream().anyMatch(w -> w.startsWith("default_gap_0")));
				assertTrue("program " + prog + " should be clearly audible: " + d[1], d[1] > AUDIBLE_DB);
			} else if (prog == 21) {
				assertTrue("piano stays small: " + d[1], d[1] < AUDIBLE_DB);
			}
		}
		System.err.print("[GapsPercussionRenderTest]\n" + rep);
	}
}
