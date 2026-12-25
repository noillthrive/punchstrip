package mabibridge.musicxml;

import static mabibridge.musicxml.Mx.CHORD;
import static mabibridge.musicxml.Mx.TIE_START;
import static mabibridge.musicxml.Mx.TIE_STOP;
import static mabibridge.musicxml.Mx.attrs;
import static mabibridge.musicxml.Mx.backup;
import static mabibridge.musicxml.Mx.measure;
import static mabibridge.musicxml.Mx.n;
import static mabibridge.musicxml.Mx.note;
import static mabibridge.musicxml.Mx.part;
import static mabibridge.musicxml.Mx.rest;
import static mabibridge.musicxml.Mx.score;
import static mabibridge.musicxml.MusicXmlReaderTest.OMR;
import static mabibridge.musicxml.MusicXmlReaderTest.load;
import static mabibridge.musicxml.MusicXmlReaderTest.opts;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;
import static org.junit.Assert.fail;

import java.util.List;
import java.util.Map;

import org.junit.Test;

import mabibridge.engine.EngineException;

/**
 * partial_tie: a chord whose ties were read for some notes and not others (organ sample: the lower notes of a left-hand
 * chord tied over the bar, the top note split into a short and a long note), and the manifest "tie" entry that joins
 * the two notes. Guards: notes in another voice, repeated notes with no tied partner, notation files.
 */
public class PartialTieTest {

	static final String NOTATION = "MuseScore 4.4.2";

	/** Beat 4 of bar 1: chord C4-E4-A4, ties read on C4 and E4 only; bar 2: the same chord as a whole note. */
	static String chordTie(String software) {
		return score(software, part("P1", "Organ",
				measure(1, attrs(2, 0, "4/4", null, "G2"), rest(6, 1, 1), n("C4", 2, TIE_START), n("E4", 2, CHORD, TIE_START),
						n("A4", 2, CHORD)),
				measure(2, n("C4", 8, TIE_STOP), n("E4", 8, CHORD, TIE_STOP), n("A4", 8, CHORD)),
				measure(3, rest(8, 1, 1))));
	}

	@SuppressWarnings("unchecked")
	static List<Map<String, Object>> partial(MusicXmlReaderTest.Loaded l) {
		return l.suspicious().stream().filter(s -> ((java.util.Collection<String>) s.get("reasons")).contains("partial_tie")).toList();
	}

	@Test
	public void chordWithOneTieMissingIsFlagged() {
		MusicXmlReaderTest.Loaded l = load(chordTie(OMR));
		List<String> notes = l.notes(1);
		assertTrue(notes.toString(), notes.containsAll(List.of("60@288+480", "64@288+480", "69@288+96", "69@384+384")));
		List<Map<String, Object>> p = partial(l);
		assertEquals(1, p.size());
		assertEquals(1, p.get(0).get("measure"));
		assertEquals(List.of(1), List.copyOf((java.util.Collection<Integer>) p.get(0).get("tracks")));
		String d = String.join(" | ", (List<String>) p.get(0).get("details"));
		assertTrue(d, d.contains("박 4 A4가 1+4박으로 나뉨"));
		assertTrue(d, d.contains("C4·E4"));
		assertTrue(d, d.contains("manifest tie {track: 1, measure: 1, pitch: \"A4\", beat: 4}"));
	}

	@Test
	public void guardsAgainstFalseAlarms() {
		// a notation file: no check (its ties are as written)
		assertTrue(partial(load(chordTie(NOTATION), opts("auto", "auto"), null)).isEmpty());
		// the top note in another voice, struck again over a tied note of voice 2: not a chord of one voice
		String voices = score(OMR, part("P1", "Piano",
				measure(1, attrs(2, 0, "4/4", null, "G2"), rest(6, 1, 1), n("A4", 2), backup(8), rest(6, 2, 1),
						note("C4", 2, 2, 1, TIE_START)),
				measure(2, n("A4", 8), backup(8), note("C4", 8, 2, 1, TIE_STOP)), measure(3, rest(8, 1, 1))));
		assertTrue(partial(load(voices)).isEmpty());
		// repeated notes with no tied partner at all
		String repeated = score(OMR, part("P1", "Flute",
				measure(1, attrs(2, 0, "4/4", null, "G2"), n("A4", 2), n("A4", 2), n("A4", 4)), measure(2, n("A4", 8))));
		assertTrue(partial(load(repeated)).isEmpty());
		// a tied partner that does not line up with the two notes (the held note started earlier, ends later)
		String offset = score(OMR, part("P1", "Organ",
				measure(1, attrs(2, 0, "4/4", null, "G2"), n("C4", 8, TIE_START)),
				measure(2, n("C4", 8, TIE_STOP), backup(8), rest(2, 1, 1), n("A4", 2, CHORD), n("A4", 4))));
		assertTrue(partial(load(offset)).isEmpty());
	}

	@Test
	public void manifestTieJoinsTheNotes() {
		MusicXmlReaderTest.Loaded l = load(chordTie(OMR), opts("auto", "auto"),
				"{\"tie\": [{\"track\": 1, \"measure\": 1, \"pitch\": \"A4\", \"beat\": 4}]}");
		List<String> notes = l.notes(1);
		assertTrue(notes.toString(), notes.contains("69@288+480"));
		assertFalse(notes.toString(), notes.contains("69@384+384"));
		assertTrue(partial(l).isEmpty());
		// without beat: every A4 that starts in bar 1
		MusicXmlReaderTest.Loaded l2 = load(chordTie(OMR), opts("auto", "auto"),
				"{\"tie\": [{\"track\": 1, \"measure\": 1, \"pitch\": \"A4\"}]}");
		assertTrue(l2.notes(1).contains("69@288+480"));
		// a chain of three pieces takes two entries (applied in order)
		String three = score(OMR, part("P1", "Flute",
				measure(1, attrs(2, 0, "4/4", null, "G2"), rest(6, 1, 1), n("A4", 2)), measure(2, n("A4", 8)), measure(3, n("A4", 8))));
		MusicXmlReaderTest.Loaded l3 = load(three, opts("auto", "auto"),
				"{\"tie\": [{\"track\": 1, \"measure\": 1, \"pitch\": \"A4\"}, {\"track\": 1, \"measure\": 2, \"pitch\": \"A4\"}]}");
		assertEquals(List.of("69@288+864"), l3.notes(1));
	}

	/** Loads, pastes every tie entry the report suggests into a manifest, loads again: accepted, and nothing left to say. */
	@SuppressWarnings("unchecked")
	private static MusicXmlReaderTest.Loaded paste(String xml, String repeats, String more) {
		java.util.regex.Pattern entry = java.util.regex.Pattern.compile("manifest tie (\\{[^}]*})");
		List<String> ties = new java.util.ArrayList<>();
		for (Map<String, Object> s : partial(load(xml, opts("auto", repeats), more.isEmpty() ? null : "{" + more + "}"))) {
			java.util.regex.Matcher m = entry.matcher(String.join(" ", (List<String>) s.get("details")));
			while (m.find()) {
				ties.add(m.group(1));
			}
		}
		assertFalse("something is suggested", ties.isEmpty());
		MusicXmlReaderTest.Loaded l = load(xml, opts("auto", repeats), "{\"tie\": " + ties + (more.isEmpty() ? "" : ", " + more) + "}");
		assertTrue(partial(l).toString(), partial(l).isEmpty());
		return l;
	}

	static final String FWD = Mx.barline("left", "<repeat direction=\"forward\"/>");
	static final String BACK = Mx.barline("right", "<repeat direction=\"backward\"/>");

	/** The bar with the half-read tie is the last one of a repeat: only its last pass goes on to the tied note. */
	@Test
	public void suggestedTieInTheLastBarOfARepeat() {
		String first = "%s"; // first note of the repeat
		String xml = score(OMR, part("P1", "Organ", measure(1, attrs(1, 0, "4/4", null, "G2"), FWD, first),
				measure(2, n("C5", 2), n("C5", 2, TIE_START), n("E5", 2, CHORD), BACK),
				measure(3, n("C5", 4, TIE_STOP), n("E5", 4, CHORD))));
		assertEquals(List.of("67@0+384", "72@384+192", "76@576+192", "72@576+192", "67@768+384", "72@1152+192", "76@1344+576",
				"72@1344+576"), paste(xml.formatted(n("G4", 4)), "auto", "").notes(1));
		// the repeat starts on the same pitch: struck again after the jump back, tied only into bar 3
		List<String> same = paste(xml.formatted(n("E5", 4)), "auto", "").notes(1);
		assertTrue(same.toString(), same.containsAll(List.of("76@576+192", "76@768+384", "76@1344+576")));
	}

	/** Two endings follow the bar with notes of different lengths: one entry, tied into each. */
	@Test
	public void suggestedTieIntoTwoEndings() {
		String xml = score(OMR, part("P1", "Organ",
				measure(1, attrs(1, 0, "4/4", null, "G2"), FWD, n("G4", 2), n("C5", 2, TIE_START), n("E5", 2, CHORD)),
				measure(2, Mx.barline("left", "<ending number=\"1\" type=\"start\"/>"), n("C5", 4, TIE_STOP), n("E5", 4, CHORD),
						Mx.barline("right", "<ending number=\"1\" type=\"stop\"/>", "<repeat direction=\"backward\"/>")),
				measure(3, Mx.barline("left", "<ending number=\"2\" type=\"start\"/>"), n("C5", 2, TIE_STOP), n("E5", 2, CHORD), n("G4", 2),
						Mx.barline("right", "<ending number=\"2\" type=\"stop\"/>"))));
		List<String> l = paste(xml, "unroll", "").notes(1);
		assertTrue(l.toString(), l.containsAll(List.of("76@192+576", "76@960+384")));
	}

	/** A longer note of the chord overlaps the note it is split from; the report has it cut, the entry still finds it. */
	@Test
	public void suggestedTieOnANoteThatWasCut() {
		String xml = score(OMR, part("P1", "Organ", measure(1, attrs(1, 0, "4/4", null, "G2"), n("C5", 2, TIE_START), n("E5", 3, CHORD),
				n("C5", 2, TIE_STOP), n("E5", 2, CHORD))));
		assertEquals(List.of("76@0+384", "72@0+384"), paste(xml, "auto", "").notes(1));
	}

	/** Bars that a manifest repeat fills take no tie entry: the source bar's entry is the one suggested, and it mends both. */
	@Test
	public void suggestedTieInTheSourceOfAManifestRepeat() {
		String two = n("C5", 2, TIE_START) + n("E5", 2, CHORD) + n("C5", 2, TIE_STOP) + n("E5", 2, CHORD);
		String xml = score(OMR, part("P1", "Organ", measure(1, attrs(1, 0, "4/4", null, "G2"), two), measure(2, rest(4, 1, 1))));
		assertEquals(List.of("76@0+384", "72@0+384", "76@384+384", "72@384+384"),
				paste(xml, "auto", "\"repeat\": [{\"track\": 1, \"from\": 2, \"to\": 2, \"source_from\": 1}]").notes(1));
	}

	/** Without beat every note of the pitch in the bar must have its neighbour, as before; a repeat does not hide a miss. */
	@Test
	public void aTieWithNoNeighbourInAnyPassIsStillRefused() {
		String xml = score(OMR, part("P1", "Organ", measure(1, attrs(1, 0, "4/4", null, "G2"), FWD, n("G4", 4)),
				measure(2, n("E5", 1), n("C5", 2), n("E5", 1), BACK), measure(3, n("E5", 4))));
		assertTrue(load(xml, opts("auto", "auto"), "{\"tie\": [{\"track\": 1, \"measure\": 2, \"pitch\": \"E5\", \"beat\": 4}]}").notes(1)
				.contains("76@1440+480"));
		try {
			load(xml, opts("auto", "auto"), "{\"tie\": [{\"track\": 1, \"measure\": 2, \"pitch\": \"E5\"}]}");
			fail("the E5 on beat 1 has no neighbour");
		} catch (EngineException e) {
			assertEquals(Manifest.REJECTED, e.code());
			assertTrue(e.getMessage(), e.getMessage().contains("박 1"));
		}
	}

	private static String tie(int measure) {
		return "{\"tie\": [{\"track\": 1, \"measure\": " + measure + ", \"pitch\": \"E5\", \"beat\": 1}]}";
	}

	/** Loads with a tie entry that must be refused because its only neighbour stands after a jump back. */
	private static void refusedAtTheJump(String xml, int measure) {
		try {
			fail("measure " + measure + ": " + load(xml, opts("auto", "auto"), tie(measure)).notes(1));
		} catch (EngineException e) {
			assertEquals(Manifest.REJECTED, e.code());
			assertTrue(e.getMessage(), e.getMessage().contains("되돌아가는 곳은 잇지 않음"));
		}
	}

	/** |: a b :| c with a whole E5 or G5 in each bar: an entry joins a note to the bar written next or is refused. */
	@Test
	public void aTieEntryNeverJoinsOverAJumpBack() {
		for (int bits = 0; bits < 8; bits++) {
			String[] p = new String[3];
			for (int i = 0; i < 3; i++) {
				p[i] = (bits >> i & 1) == 0 ? "E5" : "G5";
			}
			for (String software : new String[] { OMR, NOTATION }) {
				String xml = score(software, part("P1", "Piano", measure(1, attrs(1, 0, "4/4", null, "G2"), FWD, n(p[0], 4)),
						measure(2, n(p[1], 4), BACK), measure(3, n(p[2], 4))));
				for (int bar = 1; bar <= 3; bar++) {
					if (!p[bar - 1].equals("E5")) {
						continue;
					}
					if (bar < 3 && p[bar].equals("E5")) {
						List<String> l = load(xml, opts("auto", "auto"), tie(bar)).notes(1);
						assertEquals(bits + " " + l, bar == 1 ? 3 : 4, l.size());
						assertTrue("struck again after the jump: " + l, l.stream().anyMatch(x -> x.contains("@768+")));
					} else if (bar == 2 && p[0].equals("E5")) {
						refusedAtTheJump(xml, bar);
					} else {
						try {
							fail(load(xml, opts("auto", "auto"), tie(bar)).notes(1).toString());
						} catch (EngineException e) {
							assertEquals(Manifest.REJECTED, e.code());
						}
					}
				}
			}
		}
		// a bar repeated by itself, and one that the file's own tie carries over the jump into the middle of the first bar
		refusedAtTheJump(score(OMR, part("P1", "Piano", measure(1, attrs(1, 0, "4/4", null, "G2"), FWD, n("E5", 4), BACK),
				measure(2, n("G5", 4)))), 1);
		refusedAtTheJump(score(OMR, part("P1", "Piano", measure(1, attrs(1, 0, "4/4", null, "G2"), FWD, n("E5", 2, TIE_STOP), n("E5", 2)),
				measure(2, n("E5", 4, TIE_START), BACK), measure(3, n("G5", 4)))), 2);
	}

	/** A chord that ends the repeat with one open tie, before a first bar that takes only that tie: nothing to suggest. */
	@Test
	public void noTieIsSuggestedOverAJumpBack() {
		String xml = score(OMR, part("P1", "Organ",
				measure(1, attrs(1, 0, "4/4", null, "G2"), FWD, n("C5", 4, TIE_STOP), n("E5", 4, CHORD)),
				measure(2, n("C5", 4, TIE_START), n("E5", 4, CHORD), BACK), measure(3, n("G4", 4))));
		assertTrue(load(xml).notes(1).contains("72@384+768")); // the file's own tie is read as it is written
		assertEquals(List.of(), partial(load(xml)));
		refusedAtTheJump(xml, 2);
	}

	@Test
	public void manifestTieRejections() {
		String[] bad = { "{\"tie\": [{\"track\": 1, \"measure\": 1, \"pitch\": \"B4\"}]}", // no such note
				"{\"tie\": [{\"track\": 1, \"measure\": 2, \"pitch\": \"A4\"}]}", // nothing starts where it ends
				"{\"tie\": [{\"track\": 1, \"measure\": 1, \"pitch\": \"A4\"}, {\"track\": 1, \"measure\": 1, \"pitch\": \"A4\", \"beat\": 4}]}",
				"{\"tie\": [{\"track\": 9, \"measure\": 1, \"pitch\": \"A4\"}]}", // no such track
				"{\"tie\": [{\"track\": 1, \"measure\": 1, \"pitch\": \"A4\", \"to\": \"B4\"}]}" }; // unknown key
		for (String m : bad) {
			try {
				load(chordTie(OMR), opts("auto", "auto"), m);
				fail(m);
			} catch (EngineException e) {
				assertEquals(m, Manifest.REJECTED, e.code());
			}
		}
	}
}
