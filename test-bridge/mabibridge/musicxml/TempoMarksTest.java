package mabibridge.musicxml;

import static mabibridge.musicxml.Mx.*;
import static mabibridge.musicxml.MusicXmlReaderTest.NOTATION;
import static mabibridge.musicxml.MusicXmlReaderTest.load;
import static org.junit.Assert.assertEquals;

import java.util.ArrayList;
import java.util.List;

import org.junit.Test;

import mabibridge.midi.ReferenceMidi;

/** Metronome texts, and the tempo and key in force when a repeat is played again. */
public class TempoMarksTest {

	private static String metronome(String unit, String dots, String per) {
		return "<direction><direction-type><metronome><beat-unit>" + unit + "</beat-unit>" + dots + "<per-minute>" + per
				+ "</per-minute></metronome></direction-type></direction>";
	}

	private static double bpm(String unit, String dots, String per) {
		List<ReferenceMidi.Tempo> l = load(score(NOTATION, part("P1", "Flute",
				measure(1, attrs(1, 0, "4/4", null, "G2"), metronome(unit, dots, per), n("C4", 4))))).ref().tempos();
		assertEquals(per, 1, l.size());
		return l.get(0).bpm();
	}

	@Test
	public void theFirstNumberOfAMetronomeText() {
		String[][] cases = { { "c. 120", "120" }, { "ca. 96", "96" }, { "ca.96", "96" }, { "ca 96", "96" }, { "120-126", "120" },
				{ "120 \u2013 126", "120" }, { "(132)", "132" }, { "92.5", "92.5" }, { "92,5", "92.5" }, { "88, 92", "88" },
				{ "60.", "60" }, { "72 (144)", "72" }, { "100", "100" } };
		for (String[] c : cases) {
			assertEquals(c[0], Double.parseDouble(c[1]), bpm("quarter", "", c[0]), 0.01);
		}
		assertEquals(120, bpm("quarter", "", "Allegro"), 0.01); // no number: the default
	}

	@Test
	public void theBeatUnitOfAMetronomeMark() {
		String dot = "<beat-unit-dot/>";
		assertEquals(90, bpm("quarter", dot, "c. 60"), 0.01);
		assertEquals(105, bpm("quarter", dot + dot, "60"), 0.01);
		assertEquals(60, bpm("eighth", "", "120"), 0.01);
		assertEquals(120, bpm("half", "", "60"), 0.01);
		assertEquals(240, bpm("breve", "", "30"), 0.01);
		assertEquals(40, bpm("32nd", "", "320"), 0.01);
		assertEquals(120, bpm("whole", "", "30"), 0.01);
		assertEquals(75, bpm("16th", "", "300"), 0.01);
	}

	/** A mark that shows one tempo and is played at another: the played one counts. */
	@Test
	public void aPlayedTempoBesideAMetronomeMark() {
		String both = metronome("quarter", "", "100").replace("</direction>", "<sound tempo=\"96\"/></direction>");
		List<ReferenceMidi.Tempo> l = load(score(NOTATION, part("P1", "Flute", measure(1, attrs(1, 0, "4/4", null, "G2"), both,
				n("C4", 4))))).ref().tempos();
		assertEquals(1, l.size());
		assertEquals(96, l.get(0).bpm(), 0.01);
	}

	/** A tempo the MIDI field cannot hold is written as the nearest one it can, not as its lowest bytes. */
	@Test
	public void aTempoOutOfRange() {
		assertEquals(3.58, load(score(NOTATION, part("P1", "Flute", measure(1, attrs(1, 0, "4/4", null, "G2"), tempo(1),
				n("C4", 4))))).ref().tempos().get(0).bpm(), 0.01);
	}

	// ------------------------------------------------------------------ repeats

	static final String FWD = barline("left", "<repeat direction=\"forward\"/>");
	static final String BACK = barline("right", "<repeat direction=\"backward\"/>");

	/** The tempo in force on every quarter; bars of one quarter. */
	private static List<Integer> tempos(String... bars) {
		ReferenceMidi r = scoreOf(bars).ref();
		List<Integer> l = new ArrayList<>();
		for (var note : r.notes(1, 1, r.measureCount())) {
			double t = 0;
			for (ReferenceMidi.Tempo x : r.tempos()) {
				t = x.srcTick() <= note.srcTick() ? x.bpm() : t;
			}
			l.add((int) Math.round(t));
		}
		return l;
	}

	private static MusicXmlReaderTest.Loaded scoreOf(String... bars) {
		String[] ms = new String[bars.length];
		for (int i = 0; i < bars.length; i++) {
			ms[i] = measure(i + 1, i == 0 ? attrs(1, 0, "1/4", null, "G2") : "", bars[i]);
		}
		return load(score(NOTATION, part("P1", "Flute", ms)));
	}

	private static String c(String... around) {
		return String.join("", around);
	}

	private static final String C = n("C4", 1);

	@Test
	public void theSecondPassHasTheTempoOfTheFirst() {
		// 120 | |: x | 60 y :| | 90 z
		assertEquals(List.of(120, 120, 60, 120, 60, 90), tempos(c(tempo(120), C), c(FWD, C), c(tempo(60), C, BACK), c(tempo(90), C)));
		// three passes, and a tempo the file does not state (120) before its first mark
		assertEquals(List.of(120, 60, 120, 60, 120, 60), tempos(c(FWD, C),
				c(tempo(60), C, BACK.replace("backward\"", "backward\" times=\"3\""))));
		// a mark at the start of the repeated bar needs nothing more
		MusicXmlReaderTest.Loaded own = scoreOf(c(FWD, tempo(100), C), c(tempo(60), C, BACK));
		assertEquals(4, own.ref().tempos().size());
	}

	/** A mark in the first ending is not in force in the second one: that ending was not played this time. */
	@Test
	public void aMarkInASkippedEnding() {
		String one = barline("left", "<ending number=\"1\" type=\"start\"/>");
		String two = barline("left", "<ending number=\"2\" type=\"start\"/>");
		assertEquals(List.of(100, 100, 50, 100, 100, 100), tempos(c(tempo(100), C), c(FWD, C),
				c(one, tempo(50), C, barline("right", "<ending number=\"1\" type=\"stop\"/>", "<repeat direction=\"backward\"/>")),
				c(two, C, barline("right", "<ending number=\"2\" type=\"stop\"/>")), C));
	}

	/** A mark after the last note of the repeat belongs to the bar that follows on the page. */
	@Test
	public void aMarkAtTheEndOfTheRepeat() {
		assertEquals(List.of(100, 100, 100, 100, 50), tempos(c(FWD, tempo(100), C), c(C, tempo(50), BACK), C));
	}

	@Test
	public void theSecondPassHasTheKeyOfTheFirst() {
		String two = "<attributes><key><fifths>2</fifths></key></attributes>";
		List<String> keys = scoreOf(C, c(FWD, C), c(two, C, BACK), C).ref().keySignatures().stream()
				.map(k -> k.srcTick() / 480 + ":" + k.sharpsFlats()).toList();
		assertEquals(List.of("0:0", "2:2", "3:0", "4:2"), keys);
	}
}
