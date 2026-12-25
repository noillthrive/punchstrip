package mabibridge.musicxml;

import static mabibridge.musicxml.Mx.*;
import static mabibridge.musicxml.MusicXmlReaderTest.OMR;
import static mabibridge.musicxml.MusicXmlReaderTest.load;
import static mabibridge.musicxml.MusicXmlReaderTest.opts;
import static org.junit.Assert.assertEquals;

import java.util.List;

import org.junit.Test;

/**
 * Accidentals under a manifest clef entry. The entry reads each note again from its place on the staff; a note without a
 * printed sign keeps the sign that a tie, a grace note or a cue note gives it. Two checks run through the cases: naming the
 * clef the file already has changes nothing, and another clef gives the right semitone.
 */
public class ClefEntryAccidentalTest {

	private static List<String> with(String xml, String clef, int from, int to) {
		return load(xml, opts("auto", "auto"), "{\"clef\": [{\"track\": 1, \"from\": " + from + ", \"to\": " + to + ", \"clef\": \""
				+ clef + "\"}]}").notes(1);
	}

	private static String one(int fifths, String bar1, String... more) {
		String[] ms = new String[more.length + 1];
		ms[0] = measure(1, attrs(1, fifths, "4/4", null, "G2"), bar1);
		for (int i = 0; i < more.length; i++) {
			ms[i + 1] = measure(i + 2, more[i]);
		}
		return score(OMR, part("P1", "Piano", ms));
	}

	private static String grace(String pitch, String... extra) {
		return n(pitch, 0, extra).replace("<note>", "<note><grace/>").replace("<duration>0</duration>", "");
	}

	@Test
	public void aSignHeldByATieOverTheBarline() {
		String x = one(0, n("A4", 2) + n("F#4", 2, accidental("sharp"), TIE_START), n("F#4", 2, TIE_STOP) + n("A4", 2));
		assertEquals(List.of("69@0+192", "66@192+384", "69@576+192"), load(x).notes(1));
		assertEquals(load(x).notes(1), with(x, "treble", 1, 2));
		assertEquals(List.of("48@0+192", "46@192+384", "48@576+192"), with(x, "bass", 1, 2)); // A#2 held
		// a natural against the key (two sharps), held the same way
		String nat = one(2, n("A4", 2) + n("F4", 2, accidental("natural"), TIE_START), n("F4", 2, TIE_STOP) + n("A4", 2));
		assertEquals(load(nat).notes(1), with(nat, "treble", 1, 2));
		assertEquals(List.of("48@0+192", "45@192+384", "48@576+192").subList(1, 2), with(nat, "bass", 1, 2).subList(1, 2));
	}

	/** The sign is the same as the file's key on the misread step, so {@code <alter>} alone cannot tell it from the key. */
	@Test
	public void aHeldSignThatLooksLikeTheKeyOfTheMisreadStep() {
		String x = one(2, n("A4", 2) + n("F#4", 2, accidental("sharp"), TIE_START), n("F#4", 4, TIE_STOP, TIE_START),
				n("F#4", 2, TIE_STOP) + n("F#4", 2));
		// bass clef: A#2 from bar 1 to the middle of bar 3; the last note is struck again in a new bar: A natural
		assertEquals(List.of("46@192+768", "45@960+192"), with(x, "bass", 1, 3).subList(1, 3));
	}

	private static final String FWD = barline("left", "<repeat direction=\"forward\"/>");
	private static final String BACK = barline("right", "<repeat direction=\"backward\"/>");

	private static String ending(int number, String bar, boolean back) {
		return barline("left", "<ending number=\"" + number + "\" type=\"start\"/>") + bar
				+ barline("right", "<ending number=\"" + number + "\" type=\"stop\"/>" + (back ? "<repeat direction=\"backward\"/>" : ""));
	}

	/** A whole F#4 on the first line but one of the staff: its sharp is printed unless a tie leads into it. */
	private static String whole(boolean tiedIn, boolean tiedOn) {
		List<String> x = new java.util.ArrayList<>();
		if (!tiedIn) {
			x.add(accidental("sharp"));
		}
		if (tiedOn) {
			x.add(TIE_START);
		}
		if (tiedIn) {
			x.add(TIE_STOP);
		}
		return n("F#4", 4, x.toArray(new String[0]));
	}

	/** Read again in bass clef every F#4 is an A#2, struck and held at the same places as without the entry. */
	private static void sharpInEveryPass(String xml, String repeats, int bars, String... expected) {
		List<String> file = load(xml, opts("auto", repeats), null).notes(1);
		if (expected.length > 0) {
			assertEquals(List.of(expected), file);
		}
		for (String clef : new String[] { "treble", "bass" }) {
			MusicXmlReaderTest.Loaded l = load(xml, opts("auto", repeats),
					"{\"clef\": [{\"track\": 1, \"from\": 1, \"to\": " + bars + ", \"clef\": \"" + clef + "\"}]}");
			assertEquals(clef, file.stream().map(x -> clef.equals("bass") ? x.replace("66@", "46@") : x).toList(), l.notes(1));
		}
	}

	/** The key has the sharp of the misread step, so only the tie tells that the note in each ending is not natural. */
	@Test
	public void aTieIntoEveryEnding() {
		String bar1 = attrs(1, 2, "4/4", null, "G2") + FWD + whole(false, true);
		for (String software : new String[] { MusicXmlReaderTest.NOTATION, OMR }) {
			sharpInEveryPass(score(software, part("P1", "Piano", measure(1, bar1), measure(2, ending(1, whole(true, false), true)),
					measure(3, ending(2, whole(true, false), false)))), "unroll", 3, "66@0+768", "66@768+768");
			sharpInEveryPass(score(software, part("P1", "Piano", measure(1, bar1), measure(2, ending(1, whole(true, false), true)),
					measure(3, ending(2, whole(true, false), true)), measure(4, ending(3, whole(true, true), false)),
					measure(5, whole(true, false)))), "unroll", 5, "66@0+768", "66@768+768", "66@1536+1152");
			// one ending that the second pass skips
			sharpInEveryPass(score(software, part("P1", "Piano", measure(1, bar1), measure(2, ending(1, whole(true, false), true)),
					measure(3, whole(true, false)))), "unroll", 3, "66@0+768", "66@768+768");
		}
	}

	/** |: a [1 b ] :| [2 c d ] |: e :| f with every choice of ties between bars that follow each other on some pass. */
	@Test
	public void tiesBetweenBarsInAnyOrderOfPlaying() {
		for (int ties = 0; ties < 32; ties++) {
			boolean ab = (ties & 1) > 0;
			boolean ac = (ties & 2) > 0;
			boolean cd = (ties & 4) > 0;
			boolean de = (ties & 8) > 0;
			boolean ef = (ties & 16) > 0;
			sharpInEveryPass(score(MusicXmlReaderTest.NOTATION, part("P1", "Piano",
					measure(1, attrs(1, 2, "4/4", null, "G2"), FWD, whole(false, ab || ac)), measure(2, ending(1, whole(ab, false), true)),
					measure(3, barline("left", "<ending number=\"2\" type=\"start\"/>"), whole(ac, cd)),
					measure(4, whole(cd, de), barline("right", "<ending number=\"2\" type=\"stop\"/>")),
					measure(5, FWD, whole(de, ef), BACK), measure(6, whole(ef, false)))), "auto", 6);
		}
	}

	/** A bar the manifest drops still tells what its tie held. */
	@Test
	public void aTieOutOfADroppedBar() {
		String x = one(2, n("A4", 4), n("F#4", 4, accidental("sharp"), TIE_START), n("F#4", 4, TIE_STOP));
		assertEquals(List.of("49@0+384", "46@384+384"), load(x, opts("auto", "auto"),
				"{\"clef\": [{\"track\": 1, \"from\": 1, \"to\": 3, \"clef\": \"bass\"}], \"drop\": [{\"from\": 2, \"to\": 2}]}").notes(1));
	}

	/** The tie comes from a bar before the entry, whose clef the file read right. */
	@Test
	public void aTieIntoTheFirstBarOfTheEntry() {
		// page: treble in bar 1, bass from bar 2 with middle C# above the staff; the file kept treble: C#4 lies where A5 would
		String x = one(0, n("C#4", 4, accidental("sharp"), TIE_START), n("A5", 2, TIE_STOP) + n("A5", 2));
		assertEquals(List.of("61@0+576", "60@576+192"), with(x, "bass", 2, 2));
	}

	@Test
	public void aSignPrintedOnAGraceOrCueNote() {
		String cue = "<note><cue/><pitch><step>F</step><alter>1</alter><octave>4</octave></pitch><duration>1</duration>"
				+ "<voice>1</voice><accidental>sharp</accidental></note>";
		for (String first : new String[] { grace("F#4", accidental("sharp")) + n("G4", 1), cue }) {
			String x = one(0, first + n("F#4", 1) + n("B4", 1) + n("F#4", 1), n("F4", 4));
			assertEquals(load(x).notes(1), with(x, "treble", 1, 2));
			List<String> bass = with(x, "bass", 1, 2);
			assertEquals(List.of("46@96+96", "50@192+96", "46@288+96", "45@384+384"), bass.subList(bass.size() - 4, bass.size()));
		}
	}

	/** Only the file's alter knows the sign (it stands on something the file does not hold as a note). */
	@Test
	public void aSignOnlyTheFilesAlterKnows() {
		String x = one(-1, n("F#4", 2) + n("B4", 2));
		assertEquals(load(x).notes(1), with(x, "treble", 1, 1)); // B natural although the key has a flat on B
		assertEquals(List.of("46@0+192", "50@192+192"), with(x, "bass", 1, 1));
	}

	/** A key stated for the other staff only: notes that follow their own staff's (missing) key hold no hidden sign. */
	@Test
	public void aKeyOfOneStaffIsNotAHiddenSignOnTheOther() {
		String key1 = attrs(1, null, "4/4", 2, "G2", "G2").replace("<divisions>1</divisions>",
				"<divisions>1</divisions><key number=\"1\"><fifths>1</fifths></key>");
		String x = score(OMR, part("P1", "Piano", measure(1, key1, n("G4", 4), backup(4), note("F4", 2, 2, 2), note("A4", 2, 2, 2))));
		// the page: staff 2 is a treble clef with a small 8, one sharp: F#3 A3
		assertEquals(List.of("54@0+192", "57@192+192"), load(x, opts("auto", "auto"),
				"{\"clef\": [{\"track\": 2, \"measure\": 1, \"clef\": \"treble8vb\"}]}").notes(2));
	}

	/** Signs hold for their bar and line only; a printed sign outranks what came before. */
	@Test
	public void whatDidNotHoldBeforeStillDoesNot() {
		String x = one(0, n("F#4", 1, accidental("sharp")) + n("F#4", 1) + n("F4", 1, accidental("natural")) + n("F5", 1), n("F4", 4));
		assertEquals(load(x).notes(1), with(x, "treble", 1, 2));
		assertEquals(List.of("46@0+96", "46@96+96", "45@192+96", "57@288+96", "45@384+384"), with(x, "bass", 1, 2));
	}
}
