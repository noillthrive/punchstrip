package mabibridge.musicxml;

import static mabibridge.musicxml.Mx.*;
import static mabibridge.musicxml.MusicXmlReaderTest.NOTATION;
import static mabibridge.musicxml.MusicXmlReaderTest.load;
import static org.junit.Assert.assertEquals;

import java.util.List;
import java.util.Map;

import org.junit.Test;

/** Ties on a pitch that two voices of a staff share: the note that a tie holds over the barline is not struck again. */
public class SharedPitchTieTest {

	private static MusicXmlReaderTest.Loaded two(String... bars) {
		String[] ms = new String[bars.length];
		for (int i = 0; i < bars.length; i++) {
			ms[i] = measure(i + 1, i == 0 ? attrs(1, 0, "4/4", null, "G2") : "", bars[i]);
		}
		return load(score(NOTATION, part("P1", "Piano", ms)));
	}

	private static List<String> notes(String... bars) {
		return two(bars).notes(1);
	}

	private static String v(int voice, String pitch, int duration, String... extra) {
		return note(pitch, duration, voice, 1, extra);
	}

	@Test
	public void bothVoicesTied() {
		MusicXmlReaderTest.Loaded l = two(v(1, "C5", 4, TIE_START) + backup(4) + v(2, "C5", 4, TIE_START),
				v(1, "C5", 2, TIE_STOP) + v(1, "D5", 2) + backup(4) + v(2, "C5", 2, TIE_STOP) + v(2, "B4", 2));
		assertEquals(List.of("72@0+576", "74@576+192", "71@576+192"), l.notes(1));
		assertEquals(Map.of("same_pitch_duplicates_merged", 1), l.track(1).get("fixed")); // no tie_without_start
	}

	@Test
	public void oneVoiceTiedWhicheverIsWrittenFirst() {
		String tail = v(1, "C5", 2, TIE_STOP) + v(1, "D5", 2) + backup(4) + v(2, "A4", 4);
		assertEquals(List.of("72@0+576", "69@384+384", "74@576+192"),
				notes(v(1, "C5", 4, TIE_START) + backup(4) + v(2, "C5", 4), tail));
		assertEquals(List.of("72@0+576", "69@384+384", "74@576+192"),
				notes(v(2, "C5", 4) + backup(4) + v(1, "C5", 4, TIE_START), tail));
	}

	@Test
	public void aChainOfTiesInTwoVoices() {
		assertEquals(List.of("72@0+1152"), notes(v(1, "C5", 4, TIE_START) + backup(4) + v(2, "C5", 4, TIE_START),
				v(1, "C5", 4, TIE_STOP, TIE_START) + backup(4) + v(2, "C5", 4, TIE_STOP), v(1, "C5", 4, TIE_STOP)));
	}

	/** The voices split or change their number at the barline. */
	@Test
	public void oneNoteTiedIntoTwoVoicesAndIntoAnotherVoice() {
		assertEquals(List.of("72@0+768"), notes(v(1, "C5", 4, TIE_START),
				v(1, "C5", 4, TIE_STOP) + backup(4) + v(2, "C5", 2, TIE_STOP)));
		assertEquals(List.of("72@0+1152"), notes(v(1, "C5", 4, TIE_START),
				v(1, "C5", 4, TIE_STOP, TIE_START) + backup(4) + v(2, "C5", 4, TIE_STOP), v(1, "C5", 4, TIE_STOP)));
		assertEquals(List.of("72@0+768"), notes(v(1, "C5", 4, TIE_START), v(3, "C5", 4, TIE_STOP)));
	}

	/** Voice 2 strikes the pitch while voice 1 holds it: struck there, then held as long as voice 1 is tied. */
	@Test
	public void aNoteStruckUnderATie() {
		String bar2 = v(1, "C5", 2, TIE_STOP) + v(1, "D5", 2);
		assertEquals(List.of("72@0+192", "72@192+384", "74@576+192"),
				notes(v(1, "C5", 4, TIE_START) + backup(4) + rest(2, 2, 1) + v(2, "C5", 2), bar2));
		assertEquals(List.of("72@0+96", "72@96+96", "72@192+384", "74@576+192"), notes(v(1, "C5", 4, TIE_START) + backup(4)
				+ rest(1, 2, 1) + v(2, "C5", 1) + v(2, "C5", 1) + rest(1, 2, 1), bar2));
		// struck right on the barline by voice 2: struck, and voice 1's half note still lasts two beats
		assertEquals(List.of("72@0+384", "72@384+192", "74@576+192"),
				notes(v(1, "C5", 4, TIE_START), v(2, "C5", 1) + rest(3, 2, 1) + backup(4) + bar2));
	}

	@Test
	public void whatWasRightBeforeStaysRight() {
		assertEquals(List.of("72@0+384", "72@384+384"), notes(v(1, "C5", 4), v(1, "C5", 4))); // no tie
		assertEquals(List.of("72@0+192", "72@192+96"), // an untied overlap is cut, as before
				notes(v(1, "C5", 4) + backup(4) + rest(2, 2, 1) + v(2, "C5", 1)));
		MusicXmlReaderTest.Loaded gap = two(v(1, "C5", 4), v(1, "C5", 4, TIE_STOP));
		assertEquals(List.of("72@0+384", "72@384+384"), gap.notes(1));
		assertEquals(Map.of("tie_without_start", 1), gap.track(1).get("fixed"));
		// a tie that was never closed does not reach a later bar
		assertEquals(List.of("72@0+384", "74@384+384", "72@768+384"),
				notes(v(1, "C5", 4, TIE_START), v(1, "D5", 4), v(1, "C5", 4, TIE_STOP)));
	}
}
