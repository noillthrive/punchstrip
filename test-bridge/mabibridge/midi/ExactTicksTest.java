package mabibridge.midi;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;
import java.util.Map;
import java.util.Random;

import org.junit.Test;

import mabibridge.engine.NoteSpec;

/** The place of a reference note on the score's grid. Notes are made up. */
public class ExactTicksTest {

	private static final int[] RESOLUTIONS = { 24, 48, 96, 100, 120, 220, 384, 480, 960, 1000, 1024 };

	private static MeasureMap bars(int numerator, int denominator) {
		return MeasureMap.of(96, List.of(new MeasureMap.Signature(0, numerator, denominator)));
	}

	/** A note as ReferenceMidi makes it, held by the pedal until {@code pedalEnd}. */
	private static Note note(long start, long end, long pedalEnd, int pitch, int resolution, MeasureMap map) {
		Note n = note(start, end, resolution, map);
		return new Note(1, 1, pitch, "", 100, 12, start, end - start, n.tick96(), n.len96(), n.pos(), n.measure(), pedalEnd,
				Math.max(MeasureMap.convTick96(pedalEnd, resolution), n.end96()));
	}

	/** A note as ReferenceMidi makes it. */
	private static Note note(long start, long end, int resolution, MeasureMap map) {
		long t = MeasureMap.convTick96(start, resolution);
		long l = Math.max(6, MeasureMap.convTick96(end, resolution) - t);
		return new Note(1, 1, 60, "C4", 100, 12, start, end - start, t, l, map.position(t).toString(), map.measureOf(t));
	}

	private static List<String> places(List<Note> line, MeasureMap map, int resolution) {
		ExactTicks x = new ExactTicks(line, map, resolution);
		return line.stream().map(n -> x.at(n).tick() + "/" + x.at(n).len()).toList();
	}

	/** Three triplet eighths in every resolution, held to the end, a little short, and a little long. */
	@Test
	public void tripletsKeepTheirPlace() {
		for (int res : RESOLUTIONS) {
			MeasureMap map = bars(4, 4);
			List<Note> line = new ArrayList<>();
			for (int i = 0; i < 6; i++) {
				line.add(note(Math.round(i * res / 3.0), Math.round((i + 1) * res / 3.0), res, map));
			}
			assertEquals("resolution " + res, List.of("0/32", "32/32", "64/32", "96/32", "128/32", "160/32"), places(line, map, res));
		}
		MeasureMap map = bars(4, 4);
		for (int[] gate : new int[][] { { 159, 32 }, { 161, 32 }, { 156, 32 }, { 152, 30 }, { 80, 16 }, { 120, 24 } }) {
			List<Note> line = new ArrayList<>();
			for (int i = 0; i < 6; i++) {
				line.add(note(i * 160L, i * 160L + gate[0], 480, map));
			}
			for (String p : places(line, map, 480)) {
				assertEquals("gate " + gate[0], String.valueOf(gate[1]), p.substring(p.indexOf('/') + 1));
			}
		}
	}

	@Test
	public void onlyWhatTheSourceSaysIsMoved() {
		MeasureMap map = bars(4, 4);
		// played by hand near a triplet point: rounded to 6 as everywhere else
		assertEquals(List.of("30/30"), places(List.of(note(162, 300, 480, map)), map, 480));
		// a chord struck not quite together stays one chord (the first note ends at 64 in the source, where 32 is the longest that fits)
		assertEquals(List.of("30/32", "30/36"), places(List.of(note(160, 320, 480, map), note(157, 330, 480, map)), map, 480));
		// a start 6 ticks away leaves no room
		assertEquals(List.of("30/6", "36/60"), places(List.of(note(160, 180, 480, map), note(180, 480, 480, map)), map, 480));
		// triplet points count from the bar line: the second bar of 15/16 starts at 360
		MeasureMap odd = bars(15, 16);
		assertEquals(List.of("360/32", "392/32"), places(List.of(note(1800, 1960, 480, odd), note(1960, 2120, 480, odd)), odd, 480));
	}

	/** Any line: always on the grid, order kept, and no overlap that the notes rounded to 6 do not have. */
	@Test
	public void anyLineStaysPlayable() {
		Random r = new Random(20261224);
		int moved = 0;
		for (int round = 0; round < 3000; round++) {
			int res = RESOLUTIONS[r.nextInt(RESOLUTIONS.length)];
			MeasureMap map = bars(1 + r.nextInt(15), 1 << r.nextInt(5));
			List<Note> line = new ArrayList<>();
			long at = r.nextInt(res);
			for (int i = 0; i < 12; i++) {
				int cell = new int[] { 1, res / 8, res / 6, res / 4, res / 3, res / 2 }[r.nextInt(6)];
				at = r.nextBoolean() ? at + cell : at / Math.max(1, cell) * Math.max(1, cell) + cell;
				line.add(note(at, at + 1 + r.nextInt(res), res, map));
			}
			line.sort(Comparator.comparingLong(Note::tick96));
			ExactTicks x = new ExactTicks(line, map, res);
			for (Note a : line) {
				ExactTicks.At p = x.at(a);
				moved += p.tick() != a.tick96() ? 1 : 0;
				assertTrue(NoteSpec.onGrid(map, p.tick()) && NoteSpec.lenOnGrid(p.len()) && p.len() >= 6);
				assertTrue(Math.abs(p.tick() - a.tick96()) <= 2);
				for (Note b : line) {
					if (b.tick96() == a.tick96()) {
						assertEquals(p.tick(), x.tick(b));
					} else if (b.tick96() > a.tick96()) {
						assertTrue(x.tick(b) >= p.tick() + 6);
						assertTrue(b.tick96() < a.end96() || x.tick(b) >= p.tick() + p.len());
					}
				}
			}
		}
		assertTrue(moved + " moved", moved > 1000);
	}

	private static final Map<Integer, DrumDraft.Key> DRUMS = Map.of(36, new DrumDraft.Key(41, "kick"), 38, new DrumDraft.Key(45, "snare"),
			42, new DrumDraft.Key(59, "hat"), 49, new DrumDraft.Key(60, "crash"));

	private static List<String> parts(List<VoiceDraft.Voice> voices) {
		return voices.stream().flatMap(v -> v.notes().stream()).map(n -> n.tick() + "/" + n.len()).toList();
	}

	// A start that moves two ticks forward takes no end with it past the pedal, the bar or the last bar asked for.

	@Test
	public void aMovedStartKeepsThePedalEnd() {
		MeasureMap map = bars(4, 4);
		// the pedal is let go at the bar line
		assertEquals(List.of("32/352"), parts(VoiceDraft.draft(List.of(note(160, 320, 1920, 60, 480, map)), map, 480, 1, List.of(60), 9, true)
				.voices()));
		// pedalled triplets that the next chord takes over stay whole, and so do those without a pedal
		List<Note> line = List.of(note(0, 100, 160, 60, 480, map), note(160, 200, 640, 62, 480, map), note(640, 800, 800, 64, 480, map));
		assertEquals(List.of("0/32", "32/96", "128/32"), parts(VoiceDraft.draft(line, map, 480, 1, List.of(60), 9, true).voices()));
	}

	@Test
	public void aMovedStartKeepsTheBarEnd() {
		// the note ends off the grid, just before the bar line
		MeasureMap map = bars(4, 4);
		assertEquals(List.of("32/352"), places(List.of(note(160, 1910, 480, map)), map, 480));
	}

	@Test
	public void aStartStaysWhereTheBarHasNoRoomBehindIt() {
		MeasureMap tiny = bars(3, 32); // 36 ticks: 4 are left after 32, and the shortest note is 6
		assertEquals(List.of("30/6"), parts(DrumDraft.draft(List.of(note(160, 170, 170, 36, 480, tiny)), 1, tiny, 480, DRUMS, 3, 9).voices()));
		assertEquals(List.of("30/6"), places(List.of(note(160, 170, 480, tiny)), tiny, 480));
	}

	private static long barEnd(MeasureMap map, long end) {
		return map.measureEnd(map.measureOf(end - 1));
	}

	/**
	 * Any line, bars of odd lengths and cut-off bars included: what ended before the next note, a bar line, the end of the
	 * range or the place where the pedal is let go still does, and nothing is cut by more than the grid asks for.
	 */
	@Test
	public void noEndCrossesALimitItKept() {
		Random r = new Random(20261225);
		int moved = 0;
		int atLimit = 0;
		for (int round = 0; round < 4000; round++) {
			int res = RESOLUTIONS[r.nextInt(RESOLUTIONS.length)];
			List<MeasureMap.Signature> sigs = new ArrayList<>(List.of(new MeasureMap.Signature(0, 1 + r.nextInt(15), 1 << r.nextInt(6))));
			if (r.nextBoolean()) { // the bar before it is cut off
				sigs.add(new MeasureMap.Signature(6L * (1 + r.nextInt(100)), 1 + r.nextInt(7), 1 << r.nextInt(6)));
			}
			MeasureMap map = MeasureMap.of(96, sigs);
			List<Note> line = new ArrayList<>();
			long at = r.nextInt(res);
			for (int i = 0; i < 12; i++) {
				int cell = Math.max(1, new int[] { 1, res / 8, res / 6, res / 4, res / 3, res / 2 }[r.nextInt(6)]);
				at = r.nextBoolean() ? at + cell : at / cell * cell + cell;
				long end = at + 1 + r.nextInt(res);
				line.add(note(at, end, r.nextBoolean() ? end : end + r.nextInt(2 * res), new int[] { 36, 38, 42, 49 }[r.nextInt(4)], res, map));
			}
			line.sort(Comparator.comparingLong(Note::tick96));
			ExactTicks x = new ExactTicks(line, map, res);
			for (Note a : line) {
				ExactTicks.At p = x.at(a);
				long end = p.tick() + p.len();
				moved += p.tick() > a.tick96() ? 1 : 0;
				atLimit += p.tick() > a.tick96() && end == barEnd(map, a.end96()) ? 1 : 0;
				assertTrue("bar", end <= barEnd(map, a.end96()));
				assertTrue("cut too much: " + a + " -> " + p, end >= a.end96() - 8);
				for (Note b : line) {
					assertTrue("next", b.tick96() < a.end96() || end <= x.tick(b));
				}
			}
			for (int voices = 1; voices <= 3; voices++) {
				List<VoiceDraft.Voice> draft = VoiceDraft.draft(line, map, res, voices, VoiceDraft.defaultHomes(voices), 99, true).voices();
				for (VoiceDraft.Voice v : draft) {
					long before = 0;
					for (VoiceDraft.DraftNote d : v.notes()) {
						long end = d.tick() + d.len();
						assertTrue("overlap", d.tick() >= before);
						before = end;
						boolean kept = false;
						for (Note a : line) { // one of the notes it stands for lets it last so long
							boolean pedal = !a.pedal() || end <= Math.max(a.pedalEnd96(), d.tick() + 6)
									|| Math.abs(end * res - a.srcPedalEnd() * 96) <= res;
							kept |= x.tick(a) == d.tick() && a.pitch() == d.pitch() && pedal && end <= barEnd(map, a.pedalEnd96());
						}
						assertTrue("pedal or bar: " + d, kept);
					}
				}
			}
			int last = line.get(11).measure();
			for (VoiceDraft.Voice v : DrumDraft.draft(line, last, map, res, DRUMS, 3, 99).voices()) {
				long before = 0;
				for (VoiceDraft.DraftNote d : v.notes()) {
					assertTrue("overlap", d.tick() >= before);
					before = d.tick() + d.len();
				}
				assertTrue("range", before <= map.measureEnd(last));
			}
		}
		assertTrue(moved + " moved, " + atLimit + " to a bar line", moved > 1000 && atLimit > 20);
	}
}
