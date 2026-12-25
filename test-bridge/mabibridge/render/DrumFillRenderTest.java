package mabibridge.render;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;
import static org.junit.Assert.fail;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;

import org.junit.Assume;
import org.junit.BeforeClass;
import org.junit.Test;

import mabibridge.engine.BridgeEngine;
import mabibridge.engine.EngineException;
import mabibridge.engine.Hygiene;
import mabibridge.engine.NoteSpec;
import mabibridge.engine.NoteView;
import mabibridge.engine.Project;

/**
 * What score_close_gaps mode drum_fill does to the sound, measured on the DLS render (sample for sample, before / after).
 *
 * <p>drum_fill picks the cheapest hit length up to the next hit, so short hits get longer and held hits get shorter
 * (never below {@link Hygiene#DRUM_SHORTEN_FLOOR} ticks). Either way the release starts at another time and the render
 * is NOT identical. The numbers stated in the docs are the constants below, each measured here on a named condition
 * (pattern A: short hits with rests; pattern B: hits held to the next one; a crash 60 spacing sweep) and checked within
 * {@value #TOLERANCE_DB} dB. The -15 dB bound holds for drum 27 and snare drum 65 on patterns A and B (tool lengths and
 * every hit cut to 24 ticks); in the crash sweep, cutting every hit to 24 ticks (which the tool does not do by itself)
 * reaches -13.7 dB. For big drum 66, small drum 67, cymbals 68 and a hand bell 69 the difference is about as loud as
 * the signal, so drum_fill refuses them. Skipped without the Mabinogi DLS.</p>
 */
public class DrumFillRenderTest {

	/** Largest accepted RMS of the difference relative to the signal (dB) for the drum_fill programs. */
	static final double BOUND_DB = -15.0;

	// The numbers stated in the drum_fill description, its warning (Project.DRUM_FILL_SOUND_NOTE) and bridge/README, each
	// measured here on a named condition (RMS of the difference relative to the signal, dB); the tests check them.
	static final double TOLERANCE_DB = 0.5;
	/** Pattern A (short hits with rests between, 132 bpm), every hit filled to the next one: per drum key {min, max}. */
	static final double[] SHORT_FILLED_PER_KEY = { -44.2, -19.3 };
	static final double SHORT_FILLED_KIT = -29.3;
	static final double SHORT_FILLED_SNARE65 = -40.4;
	/** Pattern B (each hit held to the next, spans 120/72/96/48/48 ticks, 132 bpm), the tool's lengths: per key. */
	static final double[] HELD_TOOL_PER_KEY = { -68.8, -25.1 };
	static final double HELD_TOOL_KIT = -32.5;
	static final double HELD_TOOL_SNARE65 = -93.9;
	/** Pattern B, every hit cut to the 24-tick floor (not something the tool does by itself): per key. */
	static final double[] HELD_CUT24_PER_KEY = { -49.0, -16.8 };
	static final double HELD_CUT24_KIT = -26.4;
	/** Crash 60 sweep ({@link #SWEEP_SPACINGS}): the tool's lengths, and every hit cut to 24 ticks. */
	static final double[] CRASH_SWEEP_TOOL = { -49.3, -24.5 };
	static final double[] CRASH_SWEEP_CUT24 = { -20.6, -13.7 };

	static Path tmp;

	@BeforeClass
	public static void setUp() throws IOException {
		Path base = Path.of(System.getProperty("java.io.tmpdir"));
		Files.createDirectories(base);
		tmp = Files.createTempDirectory(base, "drumfill-render-");
	}

	/** Hits with short lengths and rests between them (4 bars of 4/4, quarter = 96). */
	private static List<NoteSpec> groove(int[] keys, int[] lens, int vel) {
		List<NoteSpec> l = new ArrayList<>();
		int[] steps = { 0, 48, 96, 144, 168, 192, 264, 288, 336, 360 };
		for (int bar = 0; bar < 4; bar++) {
			for (int i = 0; i < steps.length; i++) {
				int k = keys[(bar + i) % keys.length];
				int len = lens[(bar * 3 + i) % lens.length];
				int next = (i + 1 < steps.length) ? steps[i + 1] : 384;
				len = Math.min(len, next - steps[i]);
				l.add(NoteSpec.at(bar * 384L + steps[i], len, k, vel));
			}
		}
		return l;
	}

	private static Project score(BridgeEngine engine, int program) {
		Project p = engine.newProject("drum fill render", null, "4/4", 132);
		p.addTrack("perc", program, null, null, null);
		if (program == 27) {
			p.putNotes(1, "melody", groove(new int[] { 45, 43, 45, 50, 47, 52, 53 }, new int[] { 12, 24, 6, 18, 12 }, 13), "strict",
					false);
			p.putNotes(1, "chord1", groove(new int[] { 59, 55, 57, 60, 64, 59 }, new int[] { 6, 12, 24, 12 }, 15), "strict", false);
			p.putNotes(1, "chord2", groove(new int[] { 41, 41, 48, 41 }, new int[] { 24, 12, 36 }, 15), "strict", false);
		} else {
			p.putNotes(1, "melody", groove(new int[] { 60, 62, 64, 65, 67 }, new int[] { 12, 24, 6, 18 }, 10), "strict", false);
		}
		return p;
	}

	private static OfflineRenderer.Audio render(BridgeEngine engine, Project p) {
		return WavRender.renderInMemory(engine, p, new WavRender.Request(null, null, null, null, null, 3.0, null, null, false))
				.get(0);
	}

	/** {max |a - b| in 16-bit units, RMS of (a - b) relative to the RMS of a in dB (-inf if identical)}. */
	static double[] diff(OfflineRenderer.Audio a, OfflineRenderer.Audio b) {
		assertEquals("same rendered length", a.length(), b.length());
		byte[] x = a.pcm();
		byte[] y = b.pcm();
		int max = 0;
		double sd = 0;
		double sa = 0;
		for (int i = 0; i + 1 < a.length(); i += 2) {
			int va = (short) ((x[i] & 0xff) | (x[i + 1] << 8));
			int vb = (short) ((y[i] & 0xff) | (y[i + 1] << 8));
			int d = Math.abs(va - vb);
			max = Math.max(max, d);
			sd += (double) d * d;
			sa += (double) va * va;
		}
		double rel = sd == 0 ? Double.NEGATIVE_INFINITY : 10 * Math.log10(sd / sa);
		return new double[] { max, rel };
	}

	/** Every hit of every part filled to the next onset (the last hit keeps its length). */
	private static void fillAll(Project p) {
		for (String part : p.partsOf(1)) {
			List<NoteView> ns = p.notes(1, part, 1, 4);
			if (ns.isEmpty()) {
				continue;
			}
			List<NoteSpec> filled = new ArrayList<>();
			for (int i = 0; i < ns.size(); i++) {
				NoteView n = ns.get(i);
				int len = i + 1 < ns.size() ? ns.get(i + 1).tick() - n.tick() : n.len();
				filled.add(NoteSpec.at(n.tick(), len, n.pitch(), n.vel()));
			}
			p.replaceRange(1, 1, 4, Map.of(part, filled), false);
		}
	}

	/** Held hits: each hit lasts until the next one (spans 120, 72, 96, 48, 48 ticks), so drum_fill shortens them. */
	static List<NoteSpec> heldGroove(int[] keys, int vel) {
		List<NoteSpec> l = new ArrayList<>();
		int[] steps = { 0, 120, 192, 288, 336 };
		for (int bar = 0; bar < 4; bar++) {
			for (int i = 0; i < steps.length; i++) {
				int next = (i + 1 < steps.length) ? steps[i + 1] : 384;
				l.add(NoteSpec.at(bar * 384L + steps[i], next - steps[i], keys[(bar + i) % keys.length], vel));
			}
		}
		return l;
	}

	private static Project heldScore(BridgeEngine engine, int program) {
		Project p = engine.newProject("drum fill held", null, "4/4", 132);
		p.addTrack("perc", program, null, null, null);
		if (program == 27) {
			p.putNotes(1, "melody", heldGroove(new int[] { 45, 43, 45, 50, 47 }, 13), "strict", false);
			p.putNotes(1, "chord1", heldGroove(new int[] { 59, 55, 57, 60, 64 }, 15), "strict", false);
			p.putNotes(1, "chord2", heldGroove(new int[] { 41, 41, 48, 41 }, 15), "strict", false);
		} else {
			p.putNotes(1, "melody", heldGroove(new int[] { 60, 62, 64 }, 10), "strict", false);
		}
		return p;
	}

	/** Every hit cut to at most {@code len} ticks. */
	private static void cutAll(Project p, int len) {
		for (String part : p.partsOf(1)) {
			List<NoteView> ns = p.notes(1, part, 1, 4);
			if (ns.isEmpty()) {
				continue;
			}
			List<NoteSpec> cut = new ArrayList<>();
			for (NoteView n : ns) {
				cut.add(NoteSpec.at(n.tick(), Math.min(n.len(), len), n.pitch(), n.vel()));
			}
			p.replaceRange(1, 1, 4, Map.of(part, cut), false);
		}
	}

	/** Lengths of every note (all parts, in order). */
	private static List<Integer> lengths(Project p) {
		List<Integer> l = new ArrayList<>();
		for (String part : p.partsOf(1)) {
			for (NoteView n : p.notes(1, part, 1, 4)) {
				l.add(n.len());
			}
		}
		return l;
	}

	private static String db(double[] d) {
		return String.format("max|d| %.0f, rms(d) %s dB", d[0], d[0] == 0 ? "-inf" : String.format("%.1f", d[1]));
	}

	@Test
	public void drumFillChangesOnlyTheReleaseTail() {
		boolean dls = BridgeEngine.defaultDls().stream().anyMatch(Files::isRegularFile);
		if (!dls) {
			System.err.println("[SKIP] DrumFillRenderTest: DLS 파일 없음 " + BridgeEngine.defaultDls());
		}
		Assume.assumeTrue("DLS 파일 없음", dls);
		BridgeEngine engine = new BridgeEngine(BridgeEngine.Config.defaults().withSnapshots(tmp.resolve("snapshots")));
		engine.ensureDls();
		StringBuilder report = new StringBuilder();
		for (int program : new int[] { 27, 65, 66, 67, 68, 69 }) {
			Project p = score(engine, program);
			OfflineRenderer.Audio before = render(engine, p);
			assertTrue("audible " + program, before.peakDbfs() != null && before.peakDbfs() > -40);
			if (Hygiene.isDrumFill(program)) {
				// the tool (growth allowed so that every part changes), then every hit filled to the next onset
				Hygiene.GapResult r = p.closeGaps(1, null, null, null, null, Hygiene.MODE_DRUM_FILL, false, false, null, null);
				assertTrue("tool changed notes " + program, r.notesChanged() > 0);
				double[] dTool = diff(before, render(engine, p));
				p.restoreState(score(engine, program).state());
				fillAll(p);
				double[] dFill = diff(before, render(engine, p));
				report.append("program " + program + ": tool " + db(dTool) + "; full fill " + db(dFill) + "\n");
				near("pattern A filled, program " + program, program == 27 ? SHORT_FILLED_KIT : SHORT_FILLED_SNARE65, dFill[1]);
				assertTrue(program + " tool: " + db(dTool), dTool[1] <= BOUND_DB);
				assertTrue(program + " full fill: " + db(dFill), dFill[1] <= BOUND_DB);
			} else {
				fillAll(p);
				double[] dFill = diff(before, render(engine, p));
				report.append("program " + program + " (refused by drum_fill): full fill " + db(dFill) + "\n");
				assertTrue(program + " should be clearly audible: " + db(dFill), dFill[1] > BOUND_DB);
				try {
					score(engine, program).closeGaps(1, null, null, null, null, Hygiene.MODE_DRUM_FILL, true, true, null, null);
					fail("drum_fill should refuse program " + program);
				} catch (EngineException e) {
					assertEquals(EngineException.BAD_ARGUMENT, e.code());
				}
			}
		}
		// per drum key: one key at a time, every hit filled
		double[] perKey = { Double.POSITIVE_INFINITY, Double.NEGATIVE_INFINITY };
		for (int key : new int[] { 41, 43, 45, 47, 48, 50, 52, 53, 55, 57, 59, 60, 62, 64, 65 }) {
			Project p = engine.newProject("key", null, "4/4", 132);
			p.addTrack("perc", 27, null, null, null);
			p.putNotes(1, "melody", groove(new int[] { key }, new int[] { 12, 24, 6, 18 }, 15), "strict", false);
			OfflineRenderer.Audio before = render(engine, p);
			fillAll(p);
			double[] d = diff(before, render(engine, p));
			report.append("drum key " + key + ": " + db(d) + "\n");
			assertTrue("key " + key + ": " + db(d), d[1] <= BOUND_DB);
			perKey[0] = Math.min(perKey[0], d[1]);
			perKey[1] = Math.max(perKey[1], d[1]);
		}
		System.err.print("[DrumFillRenderTest]\n" + report);
		near("pattern A filled, per key", SHORT_FILLED_PER_KEY, perKey);
	}

	@Test
	public void drumFillShortensHeldHitsWithinTheBound() {
		boolean dls = BridgeEngine.defaultDls().stream().anyMatch(Files::isRegularFile);
		if (!dls) {
			System.err.println("[SKIP] DrumFillRenderTest (held hits): DLS 파일 없음 " + BridgeEngine.defaultDls());
		}
		Assume.assumeTrue("DLS 파일 없음", dls);
		BridgeEngine engine = new BridgeEngine(BridgeEngine.Config.defaults().withSnapshots(tmp.resolve("snapshots-held")));
		engine.ensureDls();
		StringBuilder report = new StringBuilder();
		int floor = Hygiene.DRUM_SHORTEN_FLOOR;
		for (int program : new int[] { 27, 65 }) {
			Project p = heldScore(engine, program);
			List<Integer> lensBefore = lengths(p);
			OfflineRenderer.Audio before = render(engine, p);
			Hygiene.GapResult r = p.closeGaps(1, null, null, null, null, Hygiene.MODE_DRUM_FILL, false, false, null, null);
			assertTrue("tool shortened held hits " + program, r.notesShortened() > 0);
			assertEquals(r.notesChanged(), r.notesLengthened() + r.notesShortened());
			List<Integer> lensAfter = lengths(p);
			for (int i = 0; i < lensAfter.size(); i++) {
				assertTrue("hit " + i + " cut below the floor: " + lensBefore.get(i) + " -> " + lensAfter.get(i),
						lensAfter.get(i) >= Math.min(lensBefore.get(i), floor));
			}
			double[] dTool = diff(before, render(engine, p));
			p.restoreState(heldScore(engine, program).state());
			cutAll(p, floor);
			double[] dCut = diff(before, render(engine, p));
			report.append("program " + program + " held hits: tool (" + r.notesShortened() + " shorter, " + r.notesLengthened()
					+ " longer) " + db(dTool) + "; every hit cut to " + floor + " " + db(dCut) + "\n");
			assertTrue(program + " tool: " + db(dTool), dTool[1] <= BOUND_DB);
			assertTrue(program + " cut to the floor: " + db(dCut), dCut[1] <= BOUND_DB);
			near("pattern B tool, program " + program, program == 27 ? HELD_TOOL_KIT : HELD_TOOL_SNARE65, dTool[1]);
			if (program == 27) {
				near("pattern B cut to 24, kit", HELD_CUT24_KIT, dCut[1]);
			}
		}
		double[] keyTool = { Double.POSITIVE_INFINITY, Double.NEGATIVE_INFINITY };
		double[] keyCut = { Double.POSITIVE_INFINITY, Double.NEGATIVE_INFINITY };
		for (int key : new int[] { 41, 43, 45, 47, 48, 50, 52, 53, 55, 57, 59, 60, 62, 64, 65 }) {
			Project p = engine.newProject("key", null, "4/4", 132);
			p.addTrack("perc", 27, null, null, null);
			p.putNotes(1, "melody", heldGroove(new int[] { key }, 15), "strict", false);
			byte[] state = p.state();
			OfflineRenderer.Audio before = render(engine, p);
			p.closeGaps(1, null, null, null, null, Hygiene.MODE_DRUM_FILL, false, false, null, null);
			double[] dTool = diff(before, render(engine, p));
			p.restoreState(state);
			cutAll(p, floor);
			double[] dCut = diff(before, render(engine, p));
			report.append("drum key " + key + " held: tool " + db(dTool) + "; cut to " + floor + " " + db(dCut) + "\n");
			assertTrue("key " + key + " tool: " + db(dTool), dTool[1] <= BOUND_DB);
			assertTrue("key " + key + " cut: " + db(dCut), dCut[1] <= BOUND_DB);
			keyTool[0] = Math.min(keyTool[0], dTool[1]);
			keyTool[1] = Math.max(keyTool[1], dTool[1]);
			keyCut[0] = Math.min(keyCut[0], dCut[1]);
			keyCut[1] = Math.max(keyCut[1], dCut[1]);
		}
		System.err.print("[DrumFillRenderTest held]\n" + report);
		near("pattern B tool, per key", HELD_TOOL_PER_KEY, keyTool);
		near("pattern B cut to 24, per key", HELD_CUT24_PER_KEY, keyCut);
	}

	/** Crash 60 sweep: hits every {@link #SWEEP_SPACINGS} ticks, each held until 6 ticks before the next (120 bpm, vel 12). */
	static final int[] SWEEP_SPACINGS = { 72, 120, 144, 168, 192, 240, 288, 336, 360, 432 };

	private static Project crashSweep(BridgeEngine engine, int spacing) {
		Project p = engine.newProject("crash sweep", null, "4/4", 120);
		p.addTrack("perc", 27, null, null, null);
		List<NoteSpec> l = new ArrayList<>();
		int n = Math.max(8, 3072 / spacing);
		for (int i = 0; i < n; i++) {
			l.add(NoteSpec.at((long) spacing * i, spacing - 6, 60, 12));
		}
		p.putNotes(1, "melody", l, "strict", false);
		return p;
	}

	@Test
	public void crashSweepMatchesTheStatedRange() {
		boolean dls = BridgeEngine.defaultDls().stream().anyMatch(Files::isRegularFile);
		if (!dls) {
			System.err.println("[SKIP] DrumFillRenderTest (crash sweep): DLS 파일 없음 " + BridgeEngine.defaultDls());
		}
		Assume.assumeTrue("DLS 파일 없음", dls);
		BridgeEngine engine = new BridgeEngine(BridgeEngine.Config.defaults().withSnapshots(tmp.resolve("snapshots-sweep")));
		engine.ensureDls();
		StringBuilder report = new StringBuilder();
		double[] tool = { Double.POSITIVE_INFINITY, Double.NEGATIVE_INFINITY };
		double[] cut = { Double.POSITIVE_INFINITY, Double.NEGATIVE_INFINITY };
		for (int sp : SWEEP_SPACINGS) {
			Project p = crashSweep(engine, sp);
			byte[] state = p.state();
			OfflineRenderer.Audio before = render(engine, p);
			Hygiene.GapResult r = p.closeGaps(1, null, null, null, null, Hygiene.MODE_DRUM_FILL, false, false, null, null);
			List<Integer> lens = lengths(p);
			double[] dTool = r.notesChanged() == 0 ? new double[] { 0, Double.NEGATIVE_INFINITY } : diff(before, render(engine, p));
			p.restoreState(state);
			cutAll(p, Hygiene.DRUM_SHORTEN_FLOOR);
			double[] dCut = diff(before, render(engine, p));
			report.append("crash 60 every " + sp + " held " + (sp - 6) + ": tool -> " + lens.get(0) + " (" + r.notesShortened()
					+ " shorter, " + r.notesLengthened() + " longer) " + db(dTool) + "; cut to 24 " + db(dCut) + "\n");
			if (r.notesChanged() > 0) {
				tool[0] = Math.min(tool[0], dTool[1]);
				tool[1] = Math.max(tool[1], dTool[1]);
			}
			cut[0] = Math.min(cut[0], dCut[1]);
			cut[1] = Math.max(cut[1], dCut[1]);
		}
		System.err.print("[DrumFillRenderTest crash sweep]\n" + report + "tool " + tool[0] + ".." + tool[1] + ", cut " + cut[0] + ".."
				+ cut[1] + "\n");
		near("crash sweep, tool lengths", CRASH_SWEEP_TOOL, tool);
		near("crash sweep, every hit cut to 24", CRASH_SWEEP_CUT24, cut);
	}

	/** Asserts a measured {min, max} against the stated one within {@link #TOLERANCE_DB}. */
	static void near(String what, double[] stated, double[] measured) {
		assertEquals(what + " min", stated[0], measured[0], TOLERANCE_DB);
		assertEquals(what + " max", stated[1], measured[1], TOLERANCE_DB);
	}

	static void near(String what, double stated, double measured) {
		assertEquals(what, stated, measured, TOLERANCE_DB);
	}
}
