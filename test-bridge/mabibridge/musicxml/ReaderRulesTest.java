package mabibridge.musicxml;

import static mabibridge.musicxml.Mx.*;
import static mabibridge.musicxml.MusicXmlReaderTest.NOTATION;
import static mabibridge.musicxml.MusicXmlReaderTest.OMR;
import static mabibridge.musicxml.MusicXmlReaderTest.load;
import static mabibridge.musicxml.MusicXmlReaderTest.pitches;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;

import org.junit.Test;

import mabibridge.midi.Note;
import mabibridge.midi.ReferenceMidi;

/**
 * Rules of the reader that only show in scores with something unusual in them. Each test holds the smallest score on both
 * sides of its rule and looks at the notes that come out. Ticks: quarter note = 96.
 */
public class ReaderRulesTest {

	/** One part in treble clef, a quarter note = 1. */
	private static String flute(String software, String time, String... bars) {
		return score(software, plain("P1", time, bars));
	}

	private static String plain(String id, String time, String... bars) {
		String[] ms = new String[bars.length];
		for (int i = 0; i < bars.length; i++) {
			ms[i] = measure(i + 1, i == 0 ? attrs(1, 0, time, null, "G2") : "", bars[i]);
		}
		return part(id, "Flute " + id, ms);
	}

	private static List<String> notes(String time, String... bars) {
		return load(flute(NOTATION, time, bars)).notes(1);
	}

	private static String v(int voice, String pitch, int duration, String... extra) {
		return note(pitch, duration, voice, 1, extra);
	}

	// ------------------------------------------------------------------ ties, and one pitch twice

	@Test
	public void aTieJoinsOnlyNotesThatMeet() {
		assertEquals(List.of("72@0+384"), notes("4/4", n("C5", 1, TIE_START) + n("C5", 3, TIE_STOP)));
		assertEquals(List.of("72@0+96", "72@192+192"), notes("4/4", n("C5", 1, TIE_START) + rest(1, 1, 1) + n("C5", 2, TIE_STOP)));
	}

	/** A tie that nothing continued is over: a later end of a tie on that pitch is reported as one without a start. */
	@Test
	public void aTieThatWasNotContinuedIsOver() {
		MusicXmlReaderTest.Loaded own = load(flute(NOTATION, "4/4", n("C5", 1, TIE_START) + n("C5", 1) + n("C5", 2, TIE_STOP)));
		assertEquals(List.of("72@0+96", "72@96+96", "72@192+192"), own.notes(1));
		assertEquals(Map.of("tie_without_start", 1), own.track(1).get("fixed"));
		MusicXmlReaderTest.Loaded other = load(flute(NOTATION, "4/4", v(1, "C5", 1, TIE_START) + backup(1) + rest(2, 2, 1) + v(2, "C5", 1)
				+ v(2, "C5", 1, TIE_STOP)));
		assertEquals(List.of("72@0+96", "72@192+96", "72@288+96"), other.notes(1));
		assertEquals(Map.of("tie_without_start", 1), other.track(1).get("fixed"));
	}

	@Test
	public void onePitchInTwoVoicesIsOneNoteAsLongAsTheLonger() {
		for (String bar : List.of(v(1, "C5", 1) + backup(1) + v(2, "C5", 3), v(1, "C5", 3) + backup(3) + v(2, "C5", 1))) {
			MusicXmlReaderTest.Loaded l = load(flute(NOTATION, "3/4", bar));
			assertEquals(List.of("72@0+288"), l.notes(1));
			assertEquals(Map.of("same_pitch_duplicates_merged", 1), l.track(1).get("fixed"));
		}
		// struck again while it sounds: the first one ends there
		assertEquals(List.of("72@0+96", "72@96+192"), notes("3/4", v(1, "C5", 3) + backup(2) + v(2, "C5", 2)));
	}

	// ------------------------------------------------------------------ marks that one part holds for all

	/** Repeat signs, numbered endings and times count for every part, whichever part they are written in. */
	@Test
	public void repeatMarksOfAnyPart() {
		String fwd = barline("left", "<repeat direction=\"forward\"/>");
		String one = barline("left", "<ending number=\"1, 2\" type=\"start\"/>");
		String oneEnd = barline("right", "<ending number=\"1, 2\" type=\"stop\"/>", "<repeat direction=\"backward\"/>");
		String two = barline("left", "<ending number=\"3\" type=\"start\"/>");
		String twoEnd = barline("right", "<ending number=\"3\" type=\"stop\"/>");
		String bare = plain("P1", "1/4", n("C4", 1), n("D4", 1), n("E4", 1), n("F4", 1));
		String marked = plain("P2", "1/4", fwd + n("C4", 1), one + n("D4", 1) + oneEnd, two + n("E4", 1) + twoEnd, n("F4", 1));
		for (String xml : List.of(score(NOTATION, bare, marked), score(NOTATION, marked, bare))) {
			MusicXmlReaderTest.Loaded l = load(xml);
			assertEquals(List.of(60, 62, 60, 62, 60, 64, 65), pitches(l));
			assertEquals(l.notes(1), l.notes(2));
		}
		String thrice = plain("P2", "1/4", fwd + n("C4", 1), n("D4", 1) + barline("right", "<repeat direction=\"backward\" times=\"3\"/>"),
				n("E4", 1), n("F4", 1));
		assertEquals(List.of(60, 62, 60, 62, 60, 62, 64, 65), pitches(load(score(NOTATION, bare, thrice))));
		String later = plain("P2", "1/4", n("C4", 1), fwd + n("D4", 1), n("E4", 1) + barline("right", "<repeat direction=\"backward\"/>"),
				n("F4", 1));
		assertEquals(List.of(60, 62, 64, 62, 64, 65), pitches(load(score(NOTATION, bare, later))));
	}

	/** Two parts that state a tempo at the same place: the first part's; a tempo only the second part has counts too. */
	@Test
	public void theTempoOfTheFirstPartThatHasOne() {
		List<ReferenceMidi.Tempo> t = load(score(NOTATION, plain("P1", "4/4", tempo(90) + n("C4", 4), n("C4", 4)),
				plain("P2", "4/4", tempo(150) + n("C4", 4), tempo(60) + n("C4", 4)))).ref().tempos();
		assertEquals(List.of("0:90", "384:60"), t.stream().map(x -> x.srcTick() * 96 / 480 + ":" + Math.round(x.bpm())).toList());
	}

	@Test
	public void aPartWithFewerBarsIsSilentAtTheEnd() {
		MusicXmlReaderTest.Loaded l = load(score(NOTATION, plain("P1", "4/4", n("C4", 4), n("D4", 4)), plain("P2", "4/4", n("E4", 4))));
		assertEquals(List.of("60@0+384", "62@384+384"), l.notes(1));
		assertEquals(List.of("64@0+384"), l.notes(2));
		assertTrue(l.report().get("warnings").toString().contains("P2"));
	}

	// ------------------------------------------------------------------ transposition, meters

	@Test
	public void aTranspositionWithOctaves() {
		String[][] cases = { { "-2", "-1", "58" }, { "-9", "", "63" }, { "0", "1", "84" }, { "3", "-2", "51" } };
		for (String[] c : cases) {
			String tr = "<attributes><transpose><chromatic>" + c[0] + "</chromatic>" + (c[1].isEmpty() ? "" : "<octave-change>" + c[1]
					+ "</octave-change>") + "</transpose></attributes>";
			assertEquals(List.of(c[2] + "@0+384"), notes("4/4", tr + n("C5", 4)));
		}
	}

	private static List<String> meters(MusicXmlReaderTest.Loaded l) {
		return l.ref().timeSignatures().stream().map(t -> t.srcTick() * 96 / l.ref().resolution() + ":" + t.numerator() + "/"
				+ t.denominator()).toList();
	}

	/** An empty bar lasts as long as its meter says, so the note after it shows how a meter was read. */
	@Test
	public void metersWrittenAsASum() {
		MusicXmlReaderTest.Loaded sum = load(flute(NOTATION, "3+2/8", "", n("C4", 2)));
		assertEquals(List.of("60@240+192"), sum.notes(1));
		assertEquals("0:5/8", meters(sum).get(0));
		String two = "<attributes><divisions>1</divisions><time><beats>3</beats><beat-type>8</beat-type><beats>1</beats>"
				+ "<beat-type>4</beat-type></time></attributes>";
		MusicXmlReaderTest.Loaded mixed = load(score(NOTATION, part("P1", "Flute", measure(1, two), measure(2, n("C4", 2)))));
		assertEquals(List.of("60@240+192"), mixed.notes(1));
		assertEquals("0:5/8", meters(mixed).get(0));
	}

	/** Bars without a meter are as long as their notes, and none of them is reported as too long or too short. */
	@Test
	public void barsWithoutAMeter() {
		String free = "<attributes><time><senza-misura/></time></attributes>";
		MusicXmlReaderTest.Loaded l = load(flute(NOTATION, "3/4", n("C4", 3), free + n("D4", 5), n("E4", 2)));
		assertEquals(List.of("60@0+288", "62@288+480", "64@768+192"), l.notes(1));
		assertEquals("[]", ((Map<?, ?>) l.report().get("measures")).get("length_changes").toString());
		MusicXmlReaderTest.Loaded metered = load(flute(NOTATION, "3/4", n("C4", 3), n("D4", 5), n("E4", 2)));
		assertEquals(metered.notes(1), l.notes(1));
		assertEquals(2, ((List<?>) ((Map<?, ?>) metered.report().get("measures")).get("length_changes")).size());
	}

	// ------------------------------------------------------------------ octave lines of a recognised score

	private static String line(String type, int size, int staff, int number) {
		return octaveShift(type, staff).replace("size=\"8\" number=\"1\"", "size=\"" + size + "\" number=\"" + number + "\"");
	}

	@Test
	public void oneTwoAndThreeOctaves() {
		int[][] cases = { { 8, 12 }, { 15, 24 }, { 22, 36 } };
		for (int[] c : cases) {
			assertEquals(List.of(72 + c[1] + "@0+384"), load(flute(OMR, "4/4", line("down", c[0], 1, 1) + n("C5", 4))).notes(1));
			assertEquals(List.of(72 - c[1] + "@0+384"), load(flute(OMR, "4/4", line("up", c[0], 1, 1) + n("C5", 4))).notes(1));
		}
	}

	/** Each staff has its own lines, which start and end on it. */
	@Test
	public void anOctaveLineBelongsToItsStaff() {
		MusicXmlReaderTest.Loaded l = load(score(OMR, part("P1", "Piano",
				measure(1, attrs(1, 0, "4/4", 2, "G2", "G2"), line("down", 8, 1, 1), n("C5", 2), n("C5", 2), backup(4),
						note("C4", 2, 5, 2), note("C4", 2, 5, 2)),
				measure(2, line("down", 8, 2, 1), n("C5", 1), n("C5", 1), backup(2), note("C4", 1, 5, 2), line("stop", 8, 2, 1), note("C4", 1, 5, 2),
						note("C4", 2, 5, 2), backup(2), line("stop", 8, 1, 1), n("C5", 2)))));
		assertEquals(List.of("84@0+192", "84@192+192", "84@384+96", "84@480+96", "72@576+192"), l.notes(1));
		assertEquals(List.of("60@0+192", "60@192+192", "72@384+96", "60@480+96", "60@576+192"), l.notes(2));
	}

	/** Two lines at once: a stop ends the line with its number. */
	@Test
	public void anOctaveLineEndsAtTheStopWithItsNumber() {
		assertEquals(List.of("84@0+192", "96@192+96", "84@288+96", "84@384+192", "72@576+192"), load(flute(OMR, "4/4",
				line("down", 8, 1, 1) + n("C5", 2) + line("down", 15, 1, 2) + n("C5", 1) + line("stop", 15, 1, 2) + n("C5", 1),
				n("C5", 2) + line("stop", 8, 1, 1) + n("C5", 2))).notes(1));
	}

	// ------------------------------------------------------------------ dynamics

	/** Dynamics are per cent of velocity 90: the note's own, else the last one before it, else the default 80. */
	@Test
	public void dynamicsBecomeVelocities() {
		String loud = "<direction><direction-type><words>f</words></direction-type><sound dynamics=\"100\"/></direction>";
		String own = n("C4", 1).replace("<note>", "<note dynamics=\"50\">");
		ReferenceMidi r = load(flute(NOTATION, "4/4", n("C4", 1) + loud + n("C4", 1) + own + n("C4", 1), n("C4", 4))).ref();
		List<Integer> l = new ArrayList<>();
		for (Note x : r.notes(1, 1, 2)) {
			l.add(x.velocity());
		}
		assertEquals(List.of(80, 90, 45, 90, 90), l);
	}
}
