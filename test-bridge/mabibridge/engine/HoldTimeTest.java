package mabibridge.engine;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNotEquals;
import static org.junit.Assert.assertNotNull;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;

import java.util.ArrayList;
import java.util.List;
import java.util.stream.IntStream;

import org.junit.Test;

/** The table of hold times: every melodic instrument has a line with a class, and what stands between two pitches. */
public class HoldTimeTest {

	/** A new instrument needs a line: run mabibridge.render.HoldTimeTable (see the header of the table). */
	@Test
	public void everyMelodicInstrumentHasALineAndAClass() {
		int melodic = 0;
		for (InstrumentTable.Instrument i : InstrumentTable.load().list(null)) {
			boolean judged = "NKVC".contains(i.type());
			melodic += judged ? 1 : 0;
			assertEquals(i.program() + " " + i.name() + " (type " + i.type() + ")", judged, HoldTime.programs().contains(i.program()));
			for (int pitch : HoldTime.anchors(i.program()).keySet()) {
				assertNotNull(i.program() + " pitch " + pitch, HoldTime.kind(i.program(), pitch));
			}
		}
		assertEquals("no line without an instrument", melodic, HoldTime.programs().size());
	}

	/** The instruments known to sound past four seconds do, in their middle range, and the known short ones do not. */
	@Test
	public void theTableAgreesWithTheKnownInstruments() {
		for (int program : new int[] { 0, 3, 4, 5, 6, 18, 25, 53, 100, 110 }) {
			int middle = program == 3 ? 84 : program == 25 || program >= 100 ? 45 : program == 53 ? 50 : 65;
			assertTrue("program " + program, HoldTime.seconds(program, middle) > 4);
		}
		for (int program : new int[] { 22, 23, 26, 54, 55, 56, 20, 29, 80, 90, 120, 121 }) {
			double sec = HoldTime.seconds(program, 50);
			assertTrue("program " + program + ": " + sec, sec > 2.0 && sec < 3.9);
		}
		assertTrue("harp", HoldTime.seconds(24, 60) < 2);
	}

	/** Bowed, blown and sung tones and the electric guitar stop; plucked and struck ones fade; the bass does either, by pitch. */
	@Test
	public void theClassesAreThoseOfTheInstruments() {
		for (int program : new int[] { 20, 22, 23, 25, 26, 53, 54, 55, 56, 80, 81, 82, 83, 84, 90, 91, 92, 93, 94, 100, 110, 120, 121 }) {
			HoldTime.anchors(program).keySet().forEach(k -> assertEquals(program + " pitch " + k, HoldTime.Kind.SUSTAINS, HoldTime.kind(program, k)));
		}
		for (int program : new int[] { 1, 14, 15, 16, 17, 19, 21, 24, 28, 50, 52, 77 }) {
			HoldTime.anchors(program).keySet().forEach(k -> assertEquals(program + " pitch " + k, HoldTime.Kind.FADES, HoldTime.kind(program, k)));
		}
		for (int program : new int[] { 0, 3, 4, 5, 6, 7, 13, 18 }) {
			assertEquals("program " + program, HoldTime.Kind.HOLDS, HoldTime.kind(program, 80));
		}
		assertEquals(HoldTime.Kind.SUSTAINS, HoldTime.kind(29, 28));
		assertEquals(HoldTime.Kind.FADES, HoldTime.kind(29, 50));
		assertEquals(HoldTime.Kind.SUSTAINS, HoldTime.kind(29, 70));
	}

	@Test
	public void betweenTwoPitchesTheSecondsFollowTheirRatio() {
		var t = HoldTime.parse("# a\n1=fades 40:4.00 52:2.00 53:holds 60:holds\n2=none\n").get(1).seconds();
		assertEquals(4, HoldTime.at(t, 40), 0);
		assertEquals(4 / Math.sqrt(2), HoldTime.at(t, 46), 1e-9);
		assertEquals(2, HoldTime.at(t, 52), 0);
		assertEquals(HoldTime.HOLDS, HoldTime.at(t, 57), 0);
		assertNull("below the table", HoldTime.at(t, 39));
		assertNull("above the table", HoldTime.at(t, 61));
	}

	@Test
	public void whatTheTableDoesNotKnowIsNotJudged() {
		assertNull("an unknown program", HoldTime.seconds(999, 60));
		assertNull("no sound in the game files", HoldTime.seconds(1024, 60));
		assertNull(HoldTime.kind(999, 60));
		assertNull(HoldTime.kind(1024, 60));
		assertTrue(HoldTime.programs().contains(1024));
		assertNull("drums", HoldTime.seconds(27, 60));
		assertFalse(HoldTime.programs().contains(66));
	}

	/** At a class change the time would be a mixture of two kinds of sound: such a pitch has neither class nor seconds. */
	@Test
	public void betweenTwoClassesNothingIsKnown() {
		HoldTime.Row r = HoldTime.parse("1=sustains 40:4.00 fades 50:2.00 sustains 60:3.00 70:3.00 80:holds fades 90:1.00").get(1);
		for (int between : new int[] { 41, 45, 49, 51, 55, 59, 71, 79, 81, 89 }) {
			assertNull("class of " + between, r.kindOf(between));
			assertNull("seconds of " + between, r.secondsOf(between));
		}
		assertEquals(List.of(HoldTime.Kind.SUSTAINS, HoldTime.Kind.FADES, HoldTime.Kind.SUSTAINS, HoldTime.Kind.SUSTAINS, HoldTime.Kind.HOLDS, HoldTime.Kind.FADES),
				IntStream.of(40, 50, 60, 65, 80, 90).mapToObj(r::kindOf).toList());
		assertEquals(List.of(4.0, 2.0, 3.0, 3.0, HoldTime.HOLDS, 1.0), IntStream.of(40, 50, 60, 65, 80, 90).mapToObj(r::secondsOf).toList());
	}

	/** score_audit asks only for the class, so a pitch without a sound must have none. */
	@Test
	public void noSilentPitchIsJudged() {
		for (int program : HoldTime.programs()) {
			for (int k = 0; k <= 127; k++) {
				if (SoundingPitch.soundingOf(program, k) == SoundingPitch.SILENT) {
					assertNotEquals(program + " pitch " + k, HoldTime.Kind.SUSTAINS, HoldTime.kind(program, k));
				}
			}
		}
	}

	/** Each of these would otherwise be read as nothing, or as something else than it says. */
	private static final String[] BAD = {
			// no list, or a class with nothing to it
			"1=", "1", "1 fades 40:2", "1=sustains", "1=fades", "1=sustains 40:holds", "1=28:holds fades", "1=sustains fades 40:2",
			"1=fades 40:2 fades 41:2", "1=none 40:2",
			// no class, or an unknown one
			"1=40:2", "1=rings 40:2", "1=holds 40:2", "1=Fades 40:2",
			// seconds
			"1=fades 40", "1=fades 40:", "1=fades 40:x", "1=fades 40:0", "1=fades 40:0.00", "1=fades 40:-2", "1=fades 40:NaN",
			"1=fades 40:Infinity", "1=40:Infinity", "1=fades 40:1e999", "1=fades 40:" + "9".repeat(400), "1=fades 40:2f",
			// pitches
			"1=fades 40:2 40:3", "1=fades 41:2 40:3", "1=fades -1:2", "1=fades 128:2", "1=fades +40:2", "1=fades 99999999999:2",
			// programs
			"x=fades 40:2", "-1=fades 40:2", "99999999999=none", "1=none\n1=40:holds", "1=none\n01=40:holds" };

	@Test
	public void aBadLineIsNamed() {
		List<String> accepted = new ArrayList<>();
		for (String bad : BAD) {
			try {
				HoldTime.parse("# a\n2=28:holds 56:holds fades 57:2.23 62:holds 63:1.70\n" + bad);
				accepted.add(bad);
			} catch (IllegalStateException e) {
				String line = bad.substring(bad.lastIndexOf('\n') + 1);
				assertTrue(e.getMessage(), e.getMessage().contains("bad line " + line + " ("));
			}
		}
		assertEquals(List.of(), accepted);
	}
}
