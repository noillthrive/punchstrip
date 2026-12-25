package mabibridge.musicxml;

import static mabibridge.musicxml.Mx.*;
import static mabibridge.musicxml.MusicXmlReaderTest.NOTATION;
import static mabibridge.musicxml.MusicXmlReaderTest.load;
import static org.junit.Assert.assertEquals;

import java.util.List;

import org.junit.Test;

/** A {@code <transpose>} applies from the place in the bar where it stands. */
public class MidBarChangeTest {

	private static String transpose(int semitones, String staff) {
		return "<attributes><transpose" + (staff == null ? "" : " number=\"" + staff + "\"") + "><chromatic>" + semitones
				+ "</chromatic></transpose></attributes>";
	}

	@Test
	public void transposeInTheMiddleOfABar() {
		assertEquals(List.of("58@0+96", "58@96+96", "57@192+96", "57@288+96", "57@384+384"), load(score(NOTATION, part("P1", "Clarinet",
				measure(1, attrs(1, 0, "4/4", null, "G2"), transpose(-2, null), n("C4", 1), n("C4", 1), transpose(-3, null), n("C4", 1),
						n("C4", 1)),
				measure(2, n("C4", 4))))).notes(1));
	}

	/** At the end of a bar it is the next bar's; a second voice written after it still reads the bar from its start. */
	@Test
	public void transposeAtTheEndOfABarAndUnderASecondVoice() {
		assertEquals(List.of("60@0+384", "57@384+384"), load(score(NOTATION, part("P1", "Clarinet",
				measure(1, attrs(1, 0, "4/4", null, "G2"), n("C4", 4), transpose(-3, null)), measure(2, n("C4", 4))))).notes(1));
		assertEquals(List.of("60@0+192", "48@0+192", "57@192+192", "45@192+192"), load(score(NOTATION, part("P1", "Reed",
				measure(1, attrs(1, 0, "4/4", null, "G2"), n("C4", 2), transpose(-3, null), n("C4", 2), backup(4), note("C3", 2, 2, 1),
						note("C3", 2, 2, 1))))).notes(1));
	}

	@Test
	public void transposeOfOneStaff() {
		MusicXmlReaderTest.Loaded l = load(score(NOTATION, part("P1", "Two reeds",
				measure(1, attrs(1, 0, "4/4", 2, "G2", "G2"), transpose(-2, null), n("C4", 2), transpose(-3, "1"), n("C4", 2), backup(4),
						note("C4", 2, 5, 2), note("C4", 2, 5, 2)))));
		assertEquals(List.of("58@0+192", "57@192+192"), l.notes(1));
		assertEquals(List.of("58@0+192", "58@192+192"), l.notes(2));
	}
}
