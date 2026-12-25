package mabibridge.musicxml;

import static mabibridge.musicxml.Mx.*;
import static mabibridge.musicxml.MusicXmlReaderTest.OMR;
import static mabibridge.musicxml.MusicXmlReaderTest.load;
import static mabibridge.musicxml.MusicXmlReaderTest.opts;
import static org.junit.Assert.assertEquals;

import java.util.ArrayList;
import java.util.List;
import java.util.Set;
import java.util.TreeSet;

import org.junit.Test;

import mabibridge.engine.EngineException;

/**
 * What the entries of a corrections manifest do to the notes: clef names, keys and signs under a clef entry, octave lines,
 * beats, and measure-repeat signs. Ticks: quarter note = 96.
 */
public class ManifestRulesTest {

	/** One part in treble clef, a quarter note = 1. */
	private static String flute(int fifths, String time, String... bars) {
		String[] ms = new String[bars.length];
		for (int i = 0; i < bars.length; i++) {
			ms[i] = measure(i + 1, i == 0 ? attrs(1, fifths, time, null, "G2") : "", bars[i]);
		}
		return score(OMR, part("P1", "Flute", ms));
	}

	/** Track 1 under entries of one kind, written with single quotes. */
	private static List<String> with(String xml, String kind, String... entries) {
		return load(xml, opts("auto", "auto"), ("{'" + kind + "': [" + String.join(", ", entries) + "]}").replace('\'', '"')).notes(1);
	}

	private static String clef(int track, int from, int to, String name) {
		return "{'track': " + track + ", 'from': " + from + ", 'to': " + to + ", 'clef': '" + name + "'}";
	}

	private static List<Integer> pitches(List<String> notes) {
		return notes.stream().map(x -> Integer.valueOf(x.substring(0, x.indexOf('@')))).toList();
	}

	// ------------------------------------------------------------------ clefs

	/** The bottom line of the staff under every clef name. */
	@Test
	public void clefNames() {
		Object[][] cases = { { "treble", 64 }, { "bass", 43 }, { "alto", 53 }, { "tenor", 50 }, { "g2", 64 }, { "f4", 43 }, { "c3", 53 },
				{ "c4", 50 }, { "treble8va", 76 }, { "treble8vb", 52 }, { "bass15ma", 67 }, { "bass15mb", 19 }, { "alto8vb", 41 },
				{ "tenor8va", 62 } };
		String xml = flute(0, "4/4", n("E4", 4));
		for (Object[] c : cases) {
			assertEquals((String) c[0], List.of(c[1] + "@0+384"), with(xml, "clef", clef(1, 1, 1, (String) c[0])));
		}
	}

	/** A clef change inside a bar and in a later bar: every note is on the bottom line, read under the clef before it. */
	@Test
	public void theClefTheFileUsedAtThatPlace() {
		String bassClef = attrs(null, null, null, null, "F4");
		String xml = flute(0, "4/4", n("E4", 4), n("E4", 2) + bassClef + n("G2", 2), n("G2", 4));
		assertEquals(List.of(64, 64, 43, 43), pitches(load(xml).notes(1)));
		assertEquals(List.of(53, 53, 53, 53), pitches(with(xml, "clef", clef(1, 1, 3, "alto"))));
	}

	@Test
	public void theClefOfItsOwnStaff() {
		String xml = score(OMR, part("P1", "Piano", measure(1, attrs(1, 0, "4/4", 2, "G2", "F4"), n("E4", 4), backup(4),
				note("G2", 4, 5, 2))));
		assertEquals(List.of("53@0+384"), with(xml, "clef", clef(1, 1, 1, "alto")));
	}

	// ------------------------------------------------------------------ keys and signs under a clef entry

	private static final String FIFTHS = "FCGDAEB";

	/** What a key does to a step: sharps come from the left of F C G D A E B, flats from the right. */
	private static String inKey(char step, int octave, int fifths) {
		int i = FIFTHS.indexOf(step);
		return step + (i < fifths ? "#" : i >= 7 + fifths ? "b" : "") + octave;
	}

	/** A staff read in the wrong clef has the key's signs on the wrong steps; under the entry it is the key's scale. */
	@Test
	public void everyKeyUnderAClefEntry() {
		for (int k = -7; k <= 7; k++) {
			String bar = "";
			for (String s : "E4 F4 G4 A4 B4 C5 D5".split(" ")) {
				bar += n(inKey(s.charAt(0), s.charAt(1) - '0', k), 1);
			}
			Set<Integer> scale = new TreeSet<>();
			for (int x : new int[] { 0, 2, 4, 5, 7, 9, 11 }) {
				scale.add(Math.floorMod(7 * k + x, 12));
			}
			for (String clef : List.of("bass", "alto")) {
				Set<Integer> heard = new TreeSet<>();
				for (int p : pitches(with(flute(k, "7/4", bar), "clef", clef(1, 1, 1, clef)))) {
					heard.add(p % 12);
				}
				assertEquals(k + " " + clef, scale, heard);
			}
		}
	}

	/** Treble A is C in the bass clef: natural until two sharps are stated in the middle of bar 1. */
	@Test
	public void aKeyCountsFromWhereItStands() {
		String two = attrs(null, 2, null, null);
		assertEquals(List.of("48@0+192", "49@192+192", "49@384+384"),
				with(flute(0, "4/4", n("A4", 2) + two + n("A4", 2), n("A4", 4)), "clef", clef(1, 1, 2, "bass")));
	}

	/**
	 * A printed sign holds for its line to the end of the bar, not for the octave above, the other staff or the next bar.
	 * One sharp in the key: the file's F sharps without a sign look like the key's, and are A's in the bass clef.
	 */
	@Test
	public void aPrintedSignHoldsForItsLineInItsBar() {
		String signed = n("F#4", 1, accidental("sharp"));
		assertEquals(List.of(46, 46, 57, 46, 45), pitches(with(flute(1, "4/4", signed + n("F#4", 1) + n("F#5", 1) + n("F#4", 1), n("F#4", 4)),
				"clef", clef(1, 1, 2, "bass"))));
		String piano = score(OMR, part("P1", "Piano", measure(1, attrs(1, 1, "2/4", 2, "G2", "G2"), signed, n("F#4", 1), backup(2),
				note("F#4", 2, 5, 2))));
		MusicXmlReaderTest.Loaded l = load(piano, opts("auto", "auto"), ("{'clef': [" + clef(1, 1, 1, "bass") + ", " + clef(2, 1, 1, "bass")
				+ "]}").replace('\'', '"'));
		assertEquals(List.of("46@0+96", "46@96+96"), l.notes(1));
		assertEquals(List.of("45@0+192"), l.notes(2));
	}

	/** The printed sign decides, also when the recogniser left the alteration out of the pitch. */
	@Test
	public void namesOfPrintedSigns() {
		Object[][] cases = { { "sharp", 66 }, { "natural-sharp", 66 }, { "flat", 64 }, { "natural-flat", 64 }, { "natural", 65 },
				{ "double-sharp", 67 }, { "sharp-sharp", 67 }, { "flat-flat", 63 } };
		for (Object[] c : cases) {
			assertEquals((String) c[0], List.of(c[1] + "@0+384"),
					with(flute(0, "4/4", n("F4", 4, accidental((String) c[0]))), "clef", clef(1, 1, 1, "treble")));
		}
	}

	// ------------------------------------------------------------------ octave lines, beats

	@Test
	public void octaveLineNames() {
		Object[][] cases = { { "8va", 84 }, { "8vb", 60 }, { "15ma", 96 }, { "15mb", 48 }, { "8", 84 }, { "8ba", 60 }, { "15", 96 },
				{ "15ba", 48 } };
		for (Object[] c : cases) {
			assertEquals((String) c[0], List.of(c[1] + "@0+384"), with(flute(0, "4/4", n("C5", 4)), "ottava",
					"{'track': 1, 'measure': 1, 'shift': '" + c[0] + "'}"));
		}
	}

	/** An entry with a beat takes the note that starts there, one without a beat every note of that pitch in the bar. */
	@Test
	public void theBeatOfAnEntry() {
		String four = flute(0, "4/4", n("A4", 1) + n("A4", 1) + n("A4", 1) + n("A4", 1));
		String a = "{'track': 1, 'measure': 1, 'pitch': 'A4'";
		assertEquals(List.of(69, 69, 72, 69), pitches(with(four, "notes", a + ", 'beat': 3, 'to': 'C5'}")));
		assertEquals(List.of(72, 72, 72, 72), pitches(with(four, "notes", a + ", 'to': 'C5'}")));
		assertEquals(List.of("69@0+96", "69@96+192", "69@288+96"), with(four, "tie", a + ", 'beat': 2}"));
		assertEquals(List.of("69@0+288", "69@288+96"), with(four, "tie", a + ", 'beat': 2}", a + ", 'beat': 1}"));
		// a triplet's beat written with two decimals is near enough; the middle between two notes is no note
		String triplet = score(OMR, part("P1", "Flute", measure(1, attrs(3, 0, "1/4", null, "G2"), n("A4", 1, triplet()),
				n("A4", 1, triplet()), n("A4", 1, triplet()))));
		assertEquals(List.of(69, 72, 69), pitches(with(triplet, "notes", a + ", 'beat': 1.33, 'to': 'C5'}")));
		assertEquals(List.of(69, 69, 72), pitches(with(triplet, "notes", a + ", 'beat': 1.67, 'to': 'C5'}")));
		for (String[] e : new String[][] { { "notes", ", 'beat': 2.5, 'to': 'C5'}" }, { "tie", ", 'beat': 2.5}" } }) {
			String code = "accepted";
			try {
				with(four, e[0], a + e[1]);
			} catch (EngineException x) {
				code = x.code();
			}
			assertEquals(e[0], Manifest.REJECTED, code);
		}
	}

	/**
	 * Two notes start where the note of a tie entry ends: it goes on as the longer one. The shorter one is voice 2's, which
	 * the recogniser wrote over its own first note; the same entry joins those two.
	 */
	@Test
	public void aTieEntryGoesOnAsTheLongestNote() {
		String xml = flute(0, "4/4", note("C5", 3, 2, 1) + backup(1) + note("C5", 1, 2, 1) + backup(3) + n("C5", 2) + note("C5", 2, 3, 1));
		assertEquals(List.of("72@0+192", "72@192+192"), load(xml).notes(1));
		assertEquals(List.of("72@0+384"), with(xml, "tie", "{'track': 1, 'measure': 1, 'pitch': 'C5', 'beat': 1}"));
	}

	// ------------------------------------------------------------------ measure-repeat signs

	/** A note held past the last source bar ends with the last bar that is filled; inside the filled bars it is held. */
	@Test
	public void aHeldNoteInARepeatedBar() {
		String xml = flute(0, "4/4", n("C4", 4, TIE_START), n("C4", 2, TIE_STOP) + n("D4", 2), rest(4, 1, 1), rest(4, 1, 1), n("B4", 4));
		assertEquals(List.of("60@0+576", "62@576+192", "60@768+384", "71@1536+384"),
				with(xml, "repeat", "{'track': 1, 'measure': 3, 'source_from': 1}"));
		assertEquals(List.of("60@0+576", "62@576+192", "60@768+576", "62@1344+192", "71@1536+384"),
				with(xml, "repeat", "{'track': 1, 'from': 3, 'to': 4, 'source_from': 1}"));
	}

	/** A filled bar inside a repeat is filled every time it is played, a source bar is read once. */
	@Test
	public void aRepeatedBarThatIsPlayedTwice() {
		String fwd = barline("left", "<repeat direction=\"forward\"/>");
		String back = barline("right", "<repeat direction=\"backward\"/>");
		List<String> l = new ArrayList<>(with(flute(0, "2/4", n("C4", 2), fwd + n("D4", 2), rest(2, 1, 1) + back, n("B4", 2)), "repeat",
				"{'track': 1, 'measure': 3, 'source_from': 1}"));
		assertEquals(List.of("60@0+192", "62@192+192", "60@384+192", "62@576+192", "60@768+192", "71@960+192"), l);
		assertEquals(List.of("62@0+192", "62@192+192", "62@384+192", "62@576+192", "71@768+192"), with(flute(0, "2/4", fwd + n("D4", 2),
				rest(2, 1, 1) + back, n("B4", 2)), "repeat", "{'track': 1, 'measure': 2, 'source_from': 1}"));
	}
}
