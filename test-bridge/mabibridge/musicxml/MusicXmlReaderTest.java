package mabibridge.musicxml;

import static mabibridge.musicxml.Mx.*;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;
import static org.junit.Assert.fail;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;

import org.junit.Test;

import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import mabibridge.engine.EngineException;
import mabibridge.midi.Note;
import mabibridge.midi.ReferenceMidi;

/** MusicXML reader: one fixture per handled element, the OMR rules and the manifest. Ticks below: quarter note = 96. */
public class MusicXmlReaderTest {

	static final String NOTATION = "Hand-written test 1.0";
	static final String OMR = "Audiveris 5.11.0";

	record Loaded(MusicXmlReader.Result result, ReferenceMidi ref) {
		Map<String, Object> report() {
			return result.report();
		}

		@SuppressWarnings("unchecked")
		List<Map<String, Object>> suspicious() {
			return (List<Map<String, Object>>) report().get("suspicious");
		}

		@SuppressWarnings("unchecked")
		Map<String, Object> track(int n) {
			return ((List<Map<String, Object>>) report().get("tracks")).get(n - 1);
		}

		/**
		 * "pitch@tick+len" per note of a track, in order, from the exact MIDI ticks scaled to a quarter = 96 (the reference
		 * tools' own 96-tick view snaps to the 6-tick MML grid, which would hide whether triplets are exact).
		 */
		List<String> notes(int track) {
			List<String> l = new ArrayList<>();
			long res = ref.resolution();
			for (Note n : ref.notes(track, 1, ref.measureCount())) {
				assertEquals("exact quarter fractions", 0, n.srcTick() * 96 % res);
				l.add(n.pitch() + "@" + n.srcTick() * 96 / res + "+" + n.srcLength() * 96 / res);
			}
			return l;
		}
	}

	static MusicXmlReader.Options opts(String source, String repeats) {
		return new MusicXmlReader.Options(source, repeats, "auto", "auto", "auto", null, false, 80);
	}

	static Loaded load(String xml) {
		return load(xml, opts("auto", "auto"), null);
	}

	static Loaded load(String xml, MusicXmlReader.Options o, String manifestJson) {
		return load(xml.getBytes(StandardCharsets.UTF_8), o, manifestJson);
	}

	static Loaded load(byte[] bytes, MusicXmlReader.Options o, String manifestJson) {
		Manifest m = manifestJson == null ? null
				: Manifest.parse(List.of(JsonParser.parseString(manifestJson).getAsJsonObject()));
		MusicXmlReader.Result r = MusicXmlReader.read(Path.of("fixture.musicxml"), bytes, o, m);
		try {
			return new Loaded(r, ReferenceMidi.load(Path.of("fixture.mid"), r.midi()));
		} catch (Exception e) {
			throw new AssertionError(e);
		}
	}

	static String scale() {
		return score(NOTATION, part("P1", "Flute",
				measure(1, attrs(2, 0, "4/4", null, "G2"), n("C4", 2), n("D4", 3), n("E4", 1), n("F4", 2), n("A4", 2, CHORD)),
				measure(2, attrs(6, null, null, null), n("G4", 2, triplet()), n("A4", 2, triplet()), n("B4", 2, triplet()),
						n("C5", 18, TIE_START)),
				measure(3, n("C5", 6, TIE_STOP), rest(18, 1, 1))));
	}

	// ------------------------------------------------------------------ elements

	@Test
	public void divisionsDotsChordsTupletsTies() {
		Loaded l = load(scale());
		assertEquals(List.of("60@0+96", "62@96+144", "64@240+48", "69@288+96", "65@288+96", "67@384+32", "69@416+32",
				"71@448+32", "72@480+384"), l.notes(1));
		assertEquals(3, l.ref().measureCount());
		assertEquals("notation", ((Map<?, ?>) l.report().get("source")).get("used"));
	}

	@Test
	public void backupForwardAndVoices() {
		Loaded l = load(score(NOTATION, part("P1", "Piano",
				measure(1, attrs(1, 0, "4/4", null, "G2"), n("C5", 2), n("E5", 2), backup(4), forward(1, 2),
						note("G4", 1, 2, 1), note("G4", 2, 2, 1)))));
		assertEquals(List.of("72@0+192", "67@96+96", "76@192+192", "67@192+192"), l.notes(1)); // same tick: higher first
	}

	@Test
	public void pickupTimeAndTempoChanges() {
		Loaded l = load(score(NOTATION, part("P1", "Flute",
				pickup(0, attrs(1, 0, "3/4", null, "G2"), tempo(90), n("E4", 1)),
				measure(1, n("C4", 3)),
				measure(2, attrs(null, null, "2/4", null), tempo(150), n("D4", 2)))));
		assertEquals(List.of("64@0+96", "60@96+288", "62@384+192"), l.notes(1));
		List<ReferenceMidi.TimeSignature> ts = l.ref().timeSignatures();
		assertEquals(3, ts.size());
		assertEquals("1/4 3/4 2/4", ts.get(0).numerator() + "/" + ts.get(0).denominator() + " " + ts.get(1).numerator() + "/"
				+ ts.get(1).denominator() + " " + ts.get(2).numerator() + "/" + ts.get(2).denominator());
		assertEquals(90.0, l.ref().tempos().get(0).bpm(), 0.01);
		assertEquals(150.0, l.ref().tempos().get(1).bpm(), 0.01);
		assertTrue(l.suspicious().isEmpty()); // a pickup is not suspicious
	}

	@Test
	public void transposeGivesSoundingPitch() {
		String clarinet = "<attributes><divisions>1</divisions><time><beats>4</beats><beat-type>4</beat-type></time><clef><sign>G</sign>"
				+ "<line>2</line></clef><transpose><diatonic>-1</diatonic><chromatic>-2</chromatic></transpose></attributes>";
		Loaded l = load(score(NOTATION, part("P1", "Clarinet in Bb", measure(1, clarinet, n("D5", 4)))));
		assertEquals(List.of("72@0+384"), l.notes(1));
	}

	@Test
	public void clefOctaveChangeIsAlreadyInThePitchForNotationAndOmrFiles() {
		// <pitch> already holds a clef's small 8 (MusicXML rule; Audiveris 5.11 writes it so too): not applied again
		String body = part("P1", "Tenor", measure(1, attrs(1, 0, "4/4", null, "G2-1"), n("C4", 4)));
		assertEquals(List.of("60@0+384"), load(score(NOTATION, body)).notes(1));
		Loaded omr = load(score(OMR, body));
		assertEquals(List.of("60@0+384"), omr.notes(1));
		assertEquals(0, ((Map<?, ?>) omr.report().get("pitch_fixes")).get("clef_octave_applied_notes"));
		// "apply": the file wrote the pitch as if the clef had no small 8
		Loaded applied = load(score(OMR, body), new MusicXmlReader.Options("auto", "auto", "auto", "apply", "auto", null, false,
				80), null);
		assertEquals(List.of("48@0+384"), applied.notes(1));
		assertEquals(1, ((Map<?, ?>) applied.report().get("pitch_fixes")).get("clef_octave_applied_notes"));
	}

	@Test
	public void manifestClefIsTheTrueClefWhetherOrNotTheFileSawTheSmall8() {
		// the page shows treble-8vb; one file read the small 8 (pitch C3 written as the sounding octave), one did not (C4)
		String saw = part("P1", "Guitar", measure(1, attrs(1, 0, "4/4", null, "G2-1"), n("C3", 4)));
		String missed = part("P1", "Guitar", measure(1, attrs(1, 0, "4/4", null, "G2"), n("C4", 4)));
		String m = "{\"clef\": [{\"track\": 1, \"measure\": 1, \"clef\": \"treble8vb\"}]}";
		assertEquals(List.of("48@0+384"), load(score(OMR, saw)).notes(1));
		assertEquals(List.of("60@0+384"), load(score(OMR, missed)).notes(1));
		assertEquals(List.of("48@0+384"), load(score(OMR, saw), opts("auto", "auto"), m).notes(1));
		assertEquals(List.of("48@0+384"), load(score(OMR, missed), opts("auto", "auto"), m).notes(1));
		// and a plain treble entry undoes a small 8 the file saw by mistake
		assertEquals(List.of("60@0+384"), load(score(OMR, saw), opts("auto", "auto"),
				"{\"clef\": [{\"track\": 1, \"measure\": 1, \"clef\": \"treble\"}]}").notes(1));
	}

	/** An OMR file from a recogniser other than Audiveris with a small-8 clef gets a warning that names apply. */
	@Test
	public void otherRecognisersSmall8IsFlagged() {
		String saw = part("P1", "Guitar", measure(1, attrs(1, 0, "4/4", null, "G2-1"), n("C3", 4)));
		String w = String.valueOf(load(score("PhotoScore Ultimate 2020", saw)).report().get("warnings"));
		assertTrue(w, w.contains("PhotoScore") && w.contains("clef_octave: \"apply\""));
		assertFalse(String.valueOf(load(score(OMR, saw)).report().get("warnings")).contains("clef_octave: \"apply\""));
		assertFalse(String.valueOf(load(score(NOTATION, saw)).report().get("warnings")).contains("clef_octave: \"apply\""));
		String plain = part("P1", "Guitar", measure(1, attrs(1, 0, "4/4", null, "G2"), n("C4", 4)));
		assertFalse(String.valueOf(load(score("PhotoScore Ultimate 2020", plain)).report().get("warnings")).contains("apply"));
	}

	@Test
	public void octaveShiftIgnoredInNotationFilesAppliedToMeasureEndForOmr() {
		String body = part("P1", "Flute",
				measure(1, attrs(1, 0, "4/4", null, "G2"), n("C5", 1), octaveShift("down", 1), n("C5", 1), n("C5", 2)),
				measure(2, n("C5", 4)));
		assertEquals(List.of("72@0+96", "72@96+96", "72@192+192", "72@384+384"), load(score(NOTATION, body)).notes(1));
		// OMR: shift from the mark to the end of its measure (no stop element)
		Loaded omr = load(score(OMR, body));
		assertEquals(List.of("72@0+96", "84@96+96", "84@192+192", "72@384+384"), omr.notes(1));
		assertTrue(omr.suspicious().get(0).get("reasons").toString().contains("ottava_present"));
		// with a stop in the next measure the shift lasts until the stop
		String stopped = part("P1", "Flute",
				measure(1, attrs(1, 0, "4/4", null, "G2"), octaveShift("up", 1), n("C4", 4)),
				measure(2, n("C4", 2), octaveShift("stop", 1), n("C4", 2)));
		assertEquals(List.of("48@0+384", "48@384+192", "60@576+192"), load(score(OMR, stopped)).notes(1));
		assertEquals(List.of("60@0+384", "60@384+192", "60@576+192"), load(score(OMR, stopped),
				new MusicXmlReader.Options("auto", "auto", "ignore", "auto", "auto", null, false, 80), null).notes(1));
	}

	@Test
	public void graceAndCueNotesAreSkippedAndCounted() {
		String cue = "<note><cue/><pitch><step>B</step><octave>4</octave></pitch><duration>1</duration><voice>1</voice></note>";
		Loaded l = load(score(NOTATION, part("P1", "Flute",
				measure(1, attrs(1, 0, "4/4", null, "G2"), n("D5", 1, GRACE), n("C5", 2), cue, n("E5", 1)))));
		assertEquals(List.of("72@0+192", "76@288+96"), l.notes(1));
		Map<?, ?> skipped = (Map<?, ?>) l.track(1).get("skipped");
		assertEquals(1, skipped.get("grace"));
		assertEquals(1, skipped.get("cue"));
	}

	@Test
	public void unpitchedNotesGoToChannelTenWhenAKeyIsNamed() {
		String list = "<score-instrument id=\"P1-X1\"><instrument-name>Snare</instrument-name></score-instrument>"
				+ "<midi-instrument id=\"P1-X1\"><midi-channel>10</midi-channel><midi-unpitched>39</midi-unpitched></midi-instrument>";
		String hit = "<note><unpitched><display-step>C</display-step><display-octave>5</display-octave></unpitched>"
				+ "<duration>1</duration><instrument id=\"P1-X1\"/><voice>1</voice></note>";
		String perc = "<attributes><divisions>1</divisions><time><beats>4</beats><beat-type>4</beat-type></time><clef><sign>percussion"
				+ "</sign></clef></attributes>";
		Loaded l = load(score(NOTATION, partWithList("P1", "Drums", list, measure(1, perc, hit, hit, hit, hit)),
				part("P2", "Shaker", measure(1, perc, hit, hit, rest(2, 1, 1))), part("P3", "Flute", measure(1,
						attrs(1, 0, "4/4", null, "G2"), n("C5", 4)))));
		List<Note> drums = l.ref().notes(1, 1, 1);
		assertEquals(4, drums.size());
		assertEquals(10, drums.get(0).channel()); // MIDI channel 10 (1-based)
		assertEquals(38, drums.get(0).pitch());
		assertEquals("percussion", l.track(1).get("type"));
		assertEquals(4, ((Map<?, ?>) l.track(1).get("fixed")).get("unpitched_as_drums"));
		assertEquals(2, ((Map<?, ?>) l.track(2).get("skipped")).get("unpitched")); // no drum key named
	}

	@Test
	public void tabStaffUsesItsPitch() {
		String tab = "<attributes><divisions>1</divisions><time><beats>4</beats><beat-type>4</beat-type></time><clef><sign>TAB</sign>"
				+ "<line>5</line></clef><staff-details><staff-lines>6</staff-lines></staff-details></attributes>";
		String fret = notation("<technical><string>6</string><fret>0</fret></technical>");
		Loaded l = load(score(NOTATION, part("P1", "Guitar TAB", measure(1, tab, n("E2", 2, fret), n("A2", 2, fret)))));
		assertEquals(List.of("40@0+192", "45@192+192"), l.notes(1));
		assertEquals("tab", l.track(1).get("type"));
	}

	@Test
	public void timewiseScore() {
		String xml = "<?xml version=\"1.0\"?><score-timewise version=\"4.0\"><part-list><score-part id=\"P1\"><part-name>A</part-name>"
				+ "</score-part><score-part id=\"P2\"><part-name>B</part-name></score-part></part-list>"
				+ "<measure number=\"1\"><part id=\"P1\">" + attrs(1, 0, "2/4", null, "G2") + n("C5", 2) + "</part><part id=\"P2\">"
				+ attrs(1, 0, "2/4", null, "F4") + n("C3", 2) + "</part></measure>"
				+ "<measure number=\"2\"><part id=\"P1\">" + n("D5", 2) + "</part><part id=\"P2\">" + n("D3", 2) + "</part></measure>"
				+ "</score-timewise>";
		Loaded l = load(xml);
		assertEquals(List.of("72@0+192", "74@192+192"), l.notes(1));
		assertEquals(List.of("48@0+192", "50@192+192"), l.notes(2));
	}

	@Test
	public void partAndStaffNamesBecomeTrackNames() {
		Loaded l = load(score(NOTATION, part("P1", "Piano",
				measure(1, attrs(1, 0, "4/4", 2, "G2", "F4"), n("C5", 4), backup(4), note("C3", 4, 5, 2)))));
		assertEquals(2, l.ref().trackCount());
		assertEquals("Piano (P1 staff 1)", l.ref().track(1).name());
		assertEquals("Piano (P1 staff 2)", l.ref().track(2).name());
		assertEquals(List.of("48@0+384"), l.notes(2));
	}

	@Test
	public void compressedMxlWithAndWithoutContainer() throws Exception {
		String xml = scale();
		Loaded plain = load(xml);
		for (boolean container : new boolean[] { true, false }) {
			Loaded z = load(Mx.mxl(xml, container), opts("auto", "auto"), null);
			assertEquals(plain.notes(1), z.notes(1));
			assertEquals("mxl", z.report().get("format"));
			assertEquals("music/score.xml", z.report().get("entry"));
		}
	}

	@Test
	public void externalDtdIsNeverFetched() {
		// the DOCTYPE names an http URL; parsing must work offline and fast
		long t = System.nanoTime();
		load(scale());
		assertTrue((System.nanoTime() - t) / 1e9 < 10);
	}

	// ------------------------------------------------------------------ repeats

	static String repeatScore(String software, boolean voltas) {
		String fwd = barline("left", "<repeat direction=\"forward\"/>");
		if (!voltas) {
			return score(software, part("P1", "Flute",
					measure(1, attrs(1, 0, "1/4", null, "G2"), fwd, n("C4", 1)),
					measure(2, n("D4", 1), barline("right", "<repeat direction=\"backward\"/>")),
					measure(3, n("E4", 1))));
		}
		return score(software, part("P1", "Flute",
				measure(1, attrs(1, 0, "1/4", null, "G2"), fwd, n("C4", 1)),
				measure(2, barline("left", "<ending number=\"1\" type=\"start\"/>"), n("D4", 1),
						barline("right", "<ending number=\"1\" type=\"stop\"/>", "<repeat direction=\"backward\"/>")),
				measure(3, barline("left", "<ending number=\"2\" type=\"start\"/>"), n("E4", 1),
						barline("right", "<ending number=\"2\" type=\"discontinue\"/>")),
				measure(4, n("F4", 1))));
	}

	static List<Integer> pitches(Loaded l) {
		List<Integer> p = new ArrayList<>();
		for (Note n : l.ref().notes(1, 1, l.ref().measureCount())) {
			p.add(n.pitch());
		}
		return p;
	}

	@Test
	public void notationRepeatsAndVoltasAreUnrolled() {
		assertEquals(List.of(60, 62, 60, 62, 64), pitches(load(repeatScore(NOTATION, false))));
		Loaded v = load(repeatScore(NOTATION, true));
		assertEquals(List.of(60, 62, 60, 64, 65), pitches(v));
		assertEquals(List.of("1-2", "1", "3-4"), ((Map<?, ?>) v.report().get("measures")).get("order"));
		assertEquals(List.of(60, 62, 64, 65), pitches(load(repeatScore(NOTATION, true), opts("auto", "ignore"), null)));
	}

	@Test
	public void omrIgnoresVoltasAndUnpairedRepeats() {
		Loaded v = load(repeatScore(OMR, true));
		assertEquals(List.of(60, 62, 60, 62, 64, 65), pitches(v)); // paired repeat unrolled, endings ignored
		assertEquals(List.of("2-3"), ((Map<?, ?>) v.report().get("repeats")).get("endings_ignored"));
		// a backward repeat with no forward repeat is ignored for OMR (often a misread barline)
		String unpaired = score(OMR, part("P1", "Flute",
				measure(1, attrs(1, 0, "1/4", null, "G2"), n("C4", 1)),
				measure(2, n("D4", 1), barline("right", "<repeat direction=\"backward\"/>")),
				measure(3, n("E4", 1))));
		Loaded u = load(unpaired);
		assertEquals(List.of(60, 62, 64), pitches(u));
		assertEquals(List.of(2), ((Map<?, ?>) u.report().get("repeats")).get("repeats_ignored"));
		// repeats: unroll honours the voltas even for OMR
		assertEquals(List.of(60, 62, 60, 64, 65), pitches(load(repeatScore(OMR, true), opts("auto", "unroll"), null)));
	}

	// ------------------------------------------------------------------ OMR measure lengths

	@Test
	public void omrKeepsAShortMeasureWhenAllVoicesAgree() {
		String xml = score(OMR,
				part("P1", "A", measure(1, attrs(1, 0, "4/4", null, "G2"), n("C5", 4)), measure(2, n("D5", 2)),
						measure(3, n("E5", 4))),
				part("P2", "B", measure(1, attrs(1, 0, "4/4", null, "F4"), n("C3", 4)), measure(2, measureRest(4, 1, 1)),
						measure(3, n("E3", 4))));
		Loaded l = load(xml);
		assertEquals(List.of("72@0+384", "74@384+192", "76@576+384"), l.notes(1));
		assertEquals(List.of("48@0+384", "52@576+384"), l.notes(2)); // the whole-measure rest takes the short length
		assertEquals(2, l.ref().timeSignatures().get(1).numerator());
		assertEquals("[duration_mismatch]", l.suspicious().get(0).get("reasons").toString());
		assertEquals(2, l.suspicious().get(0).get("measure"));
	}

	@Test
	public void omrTrimsOnlyMeasuresWhoseVoicesDisagree() {
		String xml = score(OMR,
				part("P1", "A", measure(1, attrs(1, 0, "4/4", null, "G2"), n("C5", 4)), measure(2, n("D5", 4))),
				part("P2", "B", measure(1, attrs(1, 0, "4/4", null, "F4"), n("C3", 4)), measure(2, n("D3", 3), n("E3", 2))));
		Loaded l = load(xml);
		assertEquals(List.of("48@0+384", "50@384+288", "52@672+96"), l.notes(2)); // E3 trimmed at the barline
		assertEquals(1, ((Map<?, ?>) l.track(2).get("fixed")).get("trimmed_at_measure_end"));
		assertTrue(l.suspicious().get(0).get("reasons").toString().contains("voice_disagreement"));
		// notation files keep the longest voice instead
		Loaded n = load(xml, opts("notation", "auto"), null);
		assertEquals(List.of("48@0+384", "50@384+288", "52@672+192"), n.notes(2));
	}

	// ------------------------------------------------------------------ manifest

	/** OMR file whose staff 2 has no clef (read as treble), key G major. */
	static String omrMissedClef() {
		return score(OMR, part("P1", "Piano",
				measure(1, attrs(1, 1, "4/4", 2, "G2", null), n("G5", 4), backup(4),
						note("E4", 1, 5, 2), note("F#5", 1, 5, 2), note("F4", 1, 5, 2, accidental("natural")), note("F4", 1, 5, 2)),
				measure(2, n("C5", 2), octaveShift("down", 1), n("C5", 2), backup(4), note("G4", 4, 5, 2)),
				measure(3, n("E5", 4), backup(4), note("G4", 4, 5, 2)),
				measure(4, n("D5", 3), backup(3), note("G4", 3, 5, 2)),
				measure(5, n("C5", 4), backup(4), note("G4", 4, 5, 2)),
				measure(6, n("C5", 2), n("D5", 2), backup(4), note("G4", 2, 5, 2), note("G4", 2, 5, 2))));
	}

	@Test
	public void manifestClefRemapsFromTheClefTheFileUsed() {
		Loaded raw = load(omrMissedClef());
		assertEquals(List.of("64@0+96", "78@96+96", "65@192+96", "65@288+96"), raw.notes(2).subList(0, 4));
		assertTrue(raw.suspicious().get(0).get("reasons").toString().contains("clef_not_recognised"));
		// the page shows a bass clef with a small 8 below: bottom line G2 sounding G1
		Loaded fixed = load(omrMissedClef(), opts("auto", "auto"),
				"{\"clef\": [{\"track\": 2, \"measure\": 1, \"clef\": \"bass8vb\"}]}");
		// E4 (bottom line) -> G1; F#5 (top line, sharp from the key) -> A2 (no sharp on A); natural F4 -> A1 natural,
		// and the next F4 in the measure carries the natural
		assertEquals(List.of("31@0+96", "45@96+96", "33@192+96", "33@288+96"), fixed.notes(2).subList(0, 4));
		// the flagged measure says which manifest entry covers it
		assertEquals(List.of("clef"), fixed.suspicious().get(0).get("manifest"));
		assertFalse(raw.suspicious().get(0).containsKey("manifest"));
	}

	@Test
	public void manifestOttavaListReplacesTheFileMarks() {
		Loaded raw = load(omrMissedClef());
		assertEquals("84@576+192", raw.notes(1).get(2)); // file mark (8va) applied by the OMR rule
		Loaded fixed = load(omrMissedClef(), opts("auto", "auto"),
				"{\"ottava\": [{\"track\": 1, \"measure\": 2, \"shift\": \"8vb\"}]}");
		assertEquals(List.of("60@384+192", "60@576+192"), fixed.notes(1).subList(1, 3));
		@SuppressWarnings("unchecked")
		Map<String, Object> mf = (Map<String, Object>) fixed.report().get("manifest");
		assertTrue(mf.get("file_ottava_marks_replaced").toString().contains("track 1 m2 down"));
	}

	@Test
	public void manifestOctaveTimeDropRestAndNotes() {
		String json = "{\"octave\": [{\"track\": 1, \"measure\": 3, \"semitones\": 12}],"
				+ " \"time\": [{\"measure\": 4, \"time\": \"3/4\"}],"
				+ " \"drop\": [{\"measure\": 5}],"
				+ " \"rest\": [{\"track\": 2, \"measure\": 6}],"
				+ " \"notes\": [{\"track\": 1, \"measure\": 6, \"pitch\": \"D5\", \"beat\": 3, \"to\": \"B4\"}],"
				+ " \"comment\": \"made-up test\"}";
		Loaded raw = load(omrMissedClef());
		assertTrue(raw.suspicious().toString().contains("measure=4"));
		Loaded l = load(omrMissedClef(), opts("auto", "auto"), json);
		List<String> t1 = l.notes(1);
		assertEquals("88@768+384", t1.get(3)); // E5 + 12 in measure 3
		assertEquals("74@1152+288", t1.get(4)); // measure 4 (3/4)
		// measure 5 dropped: measure 6 starts at 1440
		assertEquals(List.of("72@1440+192", "71@1632+192"), t1.subList(5, 7));
		assertEquals(5, l.ref().measureCount());
		assertFalse(l.notes(2).toString().contains("@1440")); // track 2 measure 6 emptied
		for (Map<String, Object> s : l.suspicious()) {
			assertFalse("time override settles measure 4: " + s, s.get("measure").equals(4)
					&& s.get("reasons").toString().contains("duration_mismatch"));
		}
	}

	/** Two one-staff parts, 7 bars of 4/4: part 1 has notes in 1-3, rests in 4-7 (a measure-repeat sign); part 2 rests. */
	static String repeatScore() {
		return score(OMR, part("P1", "Guitar", measure(1, attrs(1, 0, "4/4", null, "G2"), n("C4", 4)),
				measure(2, n("D4", 2), n("E4", 2)), measure(3, n("F4", 4)), measure(4, rest(4, 1, 1)), measure(5, rest(4, 1, 1)),
				measure(6, rest(4, 1, 1)), measure(7, n("B4", 4))),
				part("P2", "Bass", measure(1, attrs(1, 0, "4/4", null, "F4"), rest(4, 1, 1)), measure(2, rest(4, 1, 1)),
						measure(3, rest(4, 1, 1)), measure(4, rest(4, 1, 1)), measure(5, rest(4, 1, 1)), measure(6, rest(4, 1, 1)),
						measure(7, rest(4, 1, 1))));
	}

	static void repeatRejected(String json, String expect) {
		try {
			load(repeatScore(), opts("auto", "auto"), json);
			fail("manifest accepted: " + json);
		} catch (EngineException e) {
			assertEquals(Manifest.REJECTED, e.code());
			assertTrue(e.details().get("problems") + " should mention " + expect, e.details().get("problems").toString()
					.contains(expect));
		}
	}

	@Test
	public void repeatFillsMeasureRepeatSignsInChainOrderAfterTheOtherFixes() {
		// listed last-first: 6 repeats 4, which repeats 2; a clef fix on the source applies to the copies too
		Loaded l = load(repeatScore(), opts("auto", "auto"), "{\"repeat\": [{\"track\": 1, \"measure\": 6, \"source_from\": 4},"
				+ " {\"track\": 1, \"from\": 4, \"to\": 5, \"source_from\": 2}],"
				+ " \"octave\": [{\"track\": 1, \"measure\": 3, \"semitones\": -12}],"
				+ " \"clef\": [{\"track\": 1, \"from\": 1, \"to\": 7, \"clef\": \"treble\"}]}");
		assertEquals(List.of("60@0+384", "62@384+192", "64@576+192", "53@768+384", "62@1152+192", "64@1344+192", "53@1536+384",
				"62@1920+192", "64@2112+192", "71@2304+384"), l.notes(1));
		Map<?, ?> mf = (Map<?, ?>) l.report().get("manifest");
		assertEquals(3, ((Map<?, ?>) mf.get("applied")).get("repeat"));
		assertEquals(5, ((Map<?, ?>) l.report().get("pitch_fixes")).get("manifest_repeat_notes"));
		// from another track, an octave down
		Loaded b = load(repeatScore(), opts("auto", "auto"), "{\"repeat\": [{\"track\": 2, \"from\": 2, \"to\": 3, "
				+ "\"source_from\": 2, \"source_track\": 1, \"semitones\": -12}]}");
		assertEquals(List.of("50@384+192", "52@576+192", "53@768+384"), b.notes(2));
		assertEquals(5, b.notes(1).size());
	}

	/** An entry whose source has no notes empties its target with a warning that names it; every entry is listed. */
	@Test
	public void repeatFromAnEmptySourceIsReported() {
		Loaded l = load(repeatScore(), opts("auto", "auto"), "{\"rest\": [{\"track\": 1, \"measure\": 2}],"
				+ " \"repeat\": [{\"track\": 1, \"measure\": 6, \"source_from\": 4}, {\"track\": 1, \"measure\": 4, \"source_from\": 2}]}");
		String w = String.valueOf(l.report().get("warnings"));
		assertTrue(w, w.contains("manifest repeat[1]") && w.contains("마디 2-2") && w.contains("비웠음"));
		Map<?, ?> fixes = (Map<?, ?>) l.report().get("pitch_fixes");
		List<?> entries = (List<?>) fixes.get("manifest_repeat_entries");
		assertEquals(2, entries.size());
		for (Object o : entries) {
			assertEquals(0, ((Map<?, ?>) o).get("notes"));
		}
		assertTrue(w, w.contains("manifest repeat[0]"));
		// a source with notes: no warning, its count in the entry
		Loaded ok = load(repeatScore(), opts("auto", "auto"), "{\"repeat\": [{\"track\": 1, \"measure\": 4, \"source_from\": 2}]}");
		assertFalse(String.valueOf(ok.report().get("warnings")).contains("manifest repeat["));
		Map<?, ?> e0 = (Map<?, ?>) ((List<?>) ((Map<?, ?>) ok.report().get("pitch_fixes")).get("manifest_repeat_entries")).get(0);
		assertEquals("4-4", e0.get("measures"));
		assertEquals("2-2", e0.get("source_measures"));
		assertTrue(((Integer) e0.get("notes")) > 0);
	}

	@Test
	public void repeatEntriesThatCannotWorkAreRejected() {
		repeatRejected("{\"repeat\": [{\"track\": 1, \"from\": 3, \"to\": 4, \"source_from\": 2}]}", "겹침");
		repeatRejected("{\"repeat\": [{\"track\": 1, \"from\": 4, \"to\": 5, \"source_from\": 2}, {\"track\": 1, "
				+ "\"measure\": 5, \"source_from\": 1}]}", "함께 채움");
		repeatRejected("{\"repeat\": [{\"track\": 1, \"measure\": 4, \"source_from\": 5}, {\"track\": 1, \"measure\": 5, "
				+ "\"source_from\": 4}]}", "순환");
		repeatRejected("{\"repeat\": [{\"track\": 1, \"measure\": 4, \"source_from\": 2}], \"rest\": [{\"track\": 1, "
				+ "\"measure\": 4}]}", "rest도");
		repeatRejected("{\"repeat\": [{\"track\": 1, \"measure\": 4, \"source_from\": 2}], \"notes\": [{\"track\": 1, "
				+ "\"measure\": 4, \"pitch\": \"C4\", \"to\": \"D4\"}]}", "notes도");
		repeatRejected("{\"repeat\": [{\"track\": 1, \"measure\": 4, \"source_from\": 2}], \"drop\": [{\"measure\": 2}]}",
				"원본 마디 2는 drop");
		repeatRejected("{\"repeat\": [{\"track\": 1, \"measure\": 4, \"source_from\": 2}], \"time\": [{\"measure\": 4, "
				+ "\"time\": \"2/4\"}]}", "길이가 다름");
		repeatRejected("{\"repeat\": [{\"track\": 1, \"from\": 6, \"to\": 7, \"source_from\": 7}]}", "원본");
		repeatRejected("{\"repeat\": [{\"track\": 9, \"measure\": 4, \"source_from\": 2}]}", "track 9");
		repeatRejected("{\"repeat\": [{\"track\": 1, \"measure\": 4, \"source_from\": 2, \"semitones\": 60}]}", "semitones");
		repeatRejected("{\"repeat\": [{\"track\": 1, \"measure\": 4, \"source\": 2}]}", "모르는 키");
	}

	@Test
	public void tieInADroppedMeasureIsRejectedNotCounted() {
		rejected("{\"drop\": [{\"measure\": 2}], \"tie\": [{\"track\": 1, \"measure\": 2, \"pitch\": \"C5\"}]}",
				"drop으로 뺀 마디");
	}

	static void rejected(String json, String expect) {
		try {
			load(omrMissedClef(), opts("auto", "auto"), json);
			fail("manifest accepted: " + json);
		} catch (EngineException e) {
			assertEquals(Manifest.REJECTED, e.code());
			assertTrue(e.details().get("problems") + " should mention " + expect, e.details().get("problems").toString()
					.contains(expect));
		}
	}

	@Test
	public void manifestNamingMissingThingsIsRejected() {
		rejected("{\"clef\": [{\"track\": 9, \"measure\": 1, \"clef\": \"bass\"}]}", "track 9");
		rejected("{\"octave\": [{\"track\": 1, \"from\": 5, \"to\": 40, \"semitones\": 12}]}", "5~40");
		rejected("{\"clef\": [{\"part\": \"P1\", \"staff\": 3, \"measure\": 1, \"clef\": \"bass\"}]}", "staff 3");
		rejected("{\"clef\": [{\"part\": \"P7\", \"measure\": 1, \"clef\": \"bass\"}]}", "part P7");
		rejected("{\"notes\": [{\"track\": 1, \"measure\": 2, \"pitch\": \"A0\", \"to\": \"B0\"}]}", "A0");
		rejected("{\"clef\": [{\"track\": 1, \"measure\": 1, \"clef\": \"banjo\"}]}", "banjo");
		rejected("{\"octave\": [{\"track\": 1, \"measure\": 1, \"semitones\": 7}]}", "semitones");
		rejected("{\"clefs\": []}", "clefs");
		rejected("{\"time\": [{\"measure\": 1, \"time\": \"3/5\"}]}", "3/5");
		rejected("{\"drop\": [{\"from\": 1, \"to\": 6}]}", "모든 마디");
		rejected("{\"clef\": [{\"track\": 2, \"from\": 1, \"to\": 2, \"clef\": \"bass\"}, {\"track\": 2, \"measure\": 2, "
				+ "\"clef\": \"treble\"}]}", "두 번");
	}

	@Test
	public void manifestPartAndStaffAddressing() {
		Loaded a = load(omrMissedClef(), opts("auto", "auto"), "{\"clef\": [{\"part\": \"P1\", \"staff\": 2, \"measure\": 1, "
				+ "\"clef\": \"bass 8vb\"}]}");
		Loaded b = load(omrMissedClef(), opts("auto", "auto"), "{\"clef\": [{\"part\": 1, \"staff\": 2, \"measure\": 1, "
				+ "\"clef\": \"bass_8vb\"}]}");
		assertEquals(a.notes(2), b.notes(2));
		assertEquals("31@0+96", a.notes(2).get(0));
	}

	// ------------------------------------------------------------------ OMR log

	@Test
	public void audiverisLogMapsMissedHeaderClefsToTracksAndMeasures() throws Exception {
		// two pages, staff 2 has a bass clef on page 1; page 2 starts without a clef element (carried over in the file)
		// but the log says its header clef was missed: Audiveris then pitched the notes as treble
		String xml = score(OMR, part("P1", "Piano",
				"<measure number=\"1\"><print/>" + attrs(1, 0, "4/4", 2, "G2", "F4") + n("C5", 4) + backup(4)
						+ note("G2", 4, 5, 2) + "</measure>",
				measure(2, n("C5", 4), backup(4), note("A2", 4, 5, 2)),
				"<measure number=\"3\"><print new-page=\"yes\"/>" + n("C5", 4) + backup(4) + note("E4", 4, 5, 2) + "</measure>",
				measure(4, n("C5", 4), backup(4), note("E4", 4, 5, 2))));
		Path dir = Files.createTempDirectory(Path.of(System.getProperty("java.io.tmpdir")), "omrlog-");
		Path log = dir.resolve("score-20260101T0000.log");
		Files.writeString(log, "2026-01-01 00:00:00,000 INFO [score] Book.java:1929 | Book reaching PAGE on sheets:[#1#2]\n"
				+ "2026-01-01 00:00:00,000 INFO [score#1] PeakGraph.java:310 | Systems: #1[1, 2]\n"
				+ "2026-01-01 00:00:09,500 INFO [score#1] StepMonitoring.java:98 | PAGE\n"
				+ "2026-01-01 00:00:10,000 INFO [score#2] PeakGraph.java:310 | Systems: #1[1, 2]\n"
				+ "2026-01-01 00:00:10,100 WARN [score#2] ClefBuilder.java:658 | Staff#2 no recognized header clef.\n"
				+ "2026-01-01 00:00:21,000 WARN [score#2] ScaleBuilder.java:300 | No reliable beam height found, guessed value: 23\n"
				+ "2026-01-01 00:05:00,000 INFO [score] ScoreExporter.java:164 | Score score exported\n");
		Path xmlPath = dir.resolve("score.musicxml");
		Files.writeString(xmlPath, xml);
		MusicXmlReader.Result r = MusicXmlReader.read(xmlPath, Files.readAllBytes(xmlPath), MusicXmlReader.Options.defaults(),
				Manifest.parse(List.of(JsonParser.parseString("{\"clef\": [{\"track\": 2, \"from\": 3, \"to\": 4, \"clef\": "
						+ "\"bass\"}]}").getAsJsonObject())));
		ReferenceMidi ref = ReferenceMidi.load(Path.of("x.mid"), r.midi());
		List<Integer> p = new ArrayList<>();
		for (Note n : ref.notes(2, 1, 4)) {
			p.add(n.pitch());
		}
		// E4 on the bottom line under the treble frame = G2 on the bottom line of a bass staff
		assertEquals(List.of(43, 45, 43, 43), p);
		@SuppressWarnings("unchecked")
		Map<String, Object> info = (Map<String, Object>) r.report().get("omr_log");
		assertTrue(String.valueOf(info.get("omr_log")).endsWith("score-20260101T0000.log"));
		assertTrue(info.get("clef_not_recognised").toString().contains("measures=3-4"));
		assertEquals(List.of(2), info.get("beam_guess_pages"));
		// and without the manifest the same measures are flagged
		MusicXmlReader.Result raw = MusicXmlReader.read(xmlPath, Files.readAllBytes(xmlPath), MusicXmlReader.Options.defaults(),
				null);
		assertTrue(raw.report().get("suspicious").toString().contains("clef_not_recognised"));
		OmrLog parsed = OmrLog.read(log);
		assertEquals(11.0, parsed.pageSeconds.get(2), 0.01);
		assertEquals(9.5, parsed.pageSeconds.get(1), 0.01);
	}

	@Test
	public void restOnlyScoreIsNothingUsable() {
		try {
			load(score(OMR, part("P1", "Voice", measure(1, attrs(1, 0, "4/4", null, (String) null), rest(4, 1, 1)))));
			fail("expected NOTHING_USABLE");
		} catch (EngineException e) {
			assertEquals(MusicXmlReader.NOTHING_USABLE, e.code());
			assertTrue(e.getMessage().contains("쉼표뿐"));
			assertTrue(e.details().containsKey("report"));
		}
	}

	@Test
	public void notMusicXmlIsAClearError() {
		try {
			load("<?xml version=\"1.0\"?><html><body/></html>");
			fail();
		} catch (EngineException e) {
			assertEquals(MxlFile.LOAD_FAILED, e.code());
			assertTrue(e.getMessage().contains("score-partwise"));
		}
		try {
			load("<score-partwise><part-list>");
			fail();
		} catch (EngineException e) {
			assertEquals(MxlFile.LOAD_FAILED, e.code());
		}
		assertNull(Manifest.pitch("H4"));
		assertEquals(Integer.valueOf(61), Manifest.pitch("C#4"));
		assertEquals(Integer.valueOf(58), Manifest.pitch("Bb3"));
	}

	/** A note without a voice element (some OMR writers): pitch like "C5", duration, staff. */
	static String noVoice(String pitch, int duration, int staff) {
		return note(pitch, duration, 1, staff).replaceAll("<voice>[^<]*</voice>", "");
	}

	@Test
	public void omrNotesWithoutVoiceAreTimedPerStaff() {
		String xml = score(OMR, part("P1", "Piano",
				measure(1, attrs(1, 0, "4/4", 2, "G2", "F4"), noVoice("C5", 4, 1), backup(4), noVoice("C3", 4, 2)),
				measure(2, noVoice("D5", 2, 1), noVoice("E5", 2, 1), backup(4), noVoice("D3", 4, 2))));
		assertTrue(xml, !xml.contains("<voice>"));
		Loaded l = load(xml);
		assertEquals(List.of("72@0+384", "74@384+192", "76@576+192"), l.notes(1));
		assertEquals(List.of("48@0+384", "50@384+384"), l.notes(2));
		assertEquals(4, l.ref().timeSignatures().get(0).numerator());
		assertTrue(l.suspicious().toString(), l.suspicious().isEmpty());
	}

	// ------------------------------------------------------------------ item 6: manifest overlaps

	@Test
	public void manifestOverlapsOfTheSameKindAreRejected() {
		rejected("{\"ottava\": [{\"track\": 1, \"measure\": 2, \"shift\": \"8vb\"}, {\"track\": 1, \"from\": 1, \"to\": 2, "
				+ "\"shift\": \"8vb\"}]}", "ottava: track 1 마디 2에 두 항목이 겹침");
		rejected("{\"octave\": [{\"track\": 1, \"measure\": 3, \"semitones\": 12}, {\"track\": 1, \"measure\": 3, \"semitones\": 12}]}",
				"마디 3에 두 항목");
		rejected("{\"time\": [{\"measure\": 4, \"time\": \"3/4\"}, {\"measure\": 4, \"time\": \"2/4\"}]}", "박자가 두 번");
		rejected("{\"drop\": [{\"from\": 4, \"to\": 5}, {\"measure\": 5}]}", "마디 5가 두 번");
		rejected("{\"rest\": [{\"measure\": 6}, {\"track\": 2, \"measure\": 6}]}", "모든 트랙 rest와 겹침");
		rejected("{\"notes\": [{\"track\": 1, \"measure\": 6, \"pitch\": \"C5\", \"to\": \"D5\"}, {\"track\": 1, \"measure\": 6, "
				+ "\"pitch\": \"C5\", \"beat\": 1, \"to\": \"E5\"}]}", "같은 음");
		// different kinds on one bar still add up: ottava 8vb + octave +12 = unchanged
		Loaded l = load(omrMissedClef(), opts("auto", "auto"), "{\"ottava\": [{\"track\": 1, \"measure\": 3, \"shift\": \"8vb\"}],"
				+ " \"octave\": [{\"track\": 1, \"measure\": 3, \"semitones\": 12}]}");
		assertEquals("76@768+384", l.notes(1).get(3));
	}

	@Test
	public void manifestNotesDoNotChain() {
		// measure 6 of track 1 holds C5 then D5: C5→D5 and D5→E5 move each note once (not both to E5)
		Loaded l = load(omrMissedClef(), opts("auto", "auto"), "{\"notes\": [{\"track\": 1, \"measure\": 6, \"pitch\": \"C5\", "
				+ "\"to\": \"D5\"}, {\"track\": 1, \"measure\": 6, \"pitch\": \"D5\", \"to\": \"E5\"}]}");
		List<String> t1 = l.notes(1);
		assertTrue(t1.toString(), t1.get(t1.size() - 2).startsWith("74@") && t1.get(t1.size() - 1).startsWith("76@"));
		// the same two entries in the other order give the same result
		Loaded r = load(omrMissedClef(), opts("auto", "auto"), "{\"notes\": [{\"track\": 1, \"measure\": 6, \"pitch\": \"D5\", "
				+ "\"to\": \"E5\"}, {\"track\": 1, \"measure\": 6, \"pitch\": \"C5\", \"to\": \"D5\"}]}");
		assertEquals(t1, r.notes(1));
	}

	/** A notes entry on a dropped bar has no effect like every other kind; a unison overlap is said once. */
	@Test
	public void manifestNotesOnADroppedBarHaveNoEffectAndOverlapsAreListedOnce() {
		Loaded dropOnly = load(omrMissedClef(), opts("auto", "auto"), "{\"drop\": [{\"measure\": 6}]}");
		Loaded both = load(omrMissedClef(), opts("auto", "auto"), "{\"drop\": [{\"measure\": 6}], \"notes\": [{\"track\": 1, "
				+ "\"measure\": 6, \"pitch\": \"C5\", \"to\": \"D5\"}, {\"track\": 1, \"measure\": 6, \"pitch\": \"B7\", \"to\": \"C8\"}]}");
		assertEquals(dropOnly.notes(1), both.notes(1));
		assertEquals(dropOnly.notes(2), both.notes(2));
		// two entries hitting a note that sounds twice (two voices in unison): one problem line, not two
		String xml = score(OMR, part("P1", "Voice", measure(1, attrs(1, 0, "4/4", null, "G2"), note("C5", 2, 1, 1),
				note("E5", 2, 1, 1), backup(4), forward(2, 2), note("E5", 2, 2, 1))));
		try {
			load(xml, opts("auto", "auto"), "{\"notes\": [{\"track\": 1, \"measure\": 1, \"pitch\": \"E5\", \"beat\": 3, \"to\": "
					+ "\"F5\"}, {\"track\": 1, \"measure\": 1, \"pitch\": \"E5\", \"beat\": 3, \"to\": \"G5\"}]}");
			fail();
		} catch (EngineException e) {
			assertEquals(Manifest.REJECTED, e.code());
			List<?> p = (List<?>) e.details().get("problems");
			assertEquals(p.toString(), 1, p.stream().filter(x -> x.toString().contains("같은 음")).count());
		}
	}

	@Test
	public void twoManifestSourcesAreMergedUnderTheSameRules() {
		JsonObject a = JsonParser.parseString("{\"octave\": [{\"track\": 1, \"measure\": 3, \"semitones\": 12}]}").getAsJsonObject();
		JsonObject b = JsonParser.parseString("{\"octave\": [{\"track\": 1, \"measure\": 3, \"semitones\": 12}]}").getAsJsonObject();
		Manifest m = Manifest.parse(List.of(a, b), List.of("manifest_path", "manifest"));
		try {
			MusicXmlReader.read(Path.of("fixture.musicxml"), omrMissedClef().getBytes(StandardCharsets.UTF_8), opts("auto", "auto"),
					m);
			fail("the same entry in both sources was applied twice");
		} catch (EngineException e) {
			assertEquals(Manifest.REJECTED, e.code());
		}
		// shape problems name their source
		JsonObject bad = JsonParser.parseString("{\"octave\": [{\"track\": 1, \"measure\": 3, \"semitones\": 7}]}").getAsJsonObject();
		try {
			Manifest.parse(List.of(a, bad), List.of("manifest_path", "manifest"));
			fail();
		} catch (EngineException e) {
			assertTrue(e.details().toString(), e.details().get("problems").toString().contains("manifest: octave[0]"));
		}
	}

	// ------------------------------------------------------------------ item 7: notes before any <divisions>

	@Test
	public void missingDivisionsIsReadAsOneWithAWarning() {
		String xml = score(NOTATION, part("P1", "Flute", measure(1, attrs(null, 0, "4/4", null, "G2"), n("C5", 480))),
				part("P2", "Oboe", measure(1, attrs(1, 0, "4/4", null, "G2"), n("C5", 4))));
		Loaded l = load(xml);
		assertEquals(List.of("P1"), l.report().get("divisions_missing"));
		assertTrue(l.report().get("warnings").toString(), l.report().get("warnings").toString().contains("P1: <divisions>"));
		assertEquals("72@0+" + 480 * 96, l.notes(1).get(0)); // MusicXML default: one division = one quarter
		Loaded ok = load(scale());
		assertNull(ok.report().get("divisions_missing"));
	}

	// ------------------------------------------------------------------ item 10: rare corners

	@Test
	public void percussionOnlyWithDrumKeysLoadsAsDrumsAndSaysSo() {
		String list = "<score-instrument id=\"P1-X1\"><instrument-name>Snare</instrument-name></score-instrument>"
				+ "<midi-instrument id=\"P1-X1\"><midi-channel>10</midi-channel><midi-unpitched>39</midi-unpitched></midi-instrument>";
		String hit = "<note><unpitched><display-step>C</display-step><display-octave>5</display-octave></unpitched>"
				+ "<duration>1</duration><instrument id=\"P1-X1\"/><voice>1</voice></note>";
		String perc = "<attributes><divisions>1</divisions><time><beats>4</beats><beat-type>4</beat-type></time><clef><sign>percussion"
				+ "</sign></clef></attributes>";
		Loaded l = load(score(NOTATION, partWithList("P1", "Drums", list, measure(1, perc, hit, hit, hit, hit))));
		assertEquals(4, l.ref().notes(1, 1, 1).size());
		assertTrue(l.report().get("warnings").toString(), l.report().get("warnings").toString().contains("드럼(10번 채널) 참조로 엶"));
	}

	@Test
	public void transposeDoubleIsNotAShift() {
		String horn = "<attributes><divisions>1</divisions><time><beats>4</beats><beat-type>4</beat-type></time><clef><sign>G</sign>"
				+ "<line>2</line></clef><transpose><diatonic>0</diatonic><chromatic>0</chromatic><double/></transpose></attributes>";
		Loaded l = load(score(NOTATION, part("P1", "Bass doubled", measure(1, horn, n("C4", 4)))));
		assertEquals(List.of("60@0+384"), l.notes(1)); // the written line, not an octave down
		assertTrue(l.report().get("warnings").toString().contains("<double/>"));
	}

	@Test
	public void repeatCapIsReported() {
		String body = part("P1", "Flute", measure(1, attrs(1, 0, "4/4", null, "G2"), barline("left", "<repeat direction=\"forward\"/>"),
				n("C4", 4)), measure(2, n("D4", 4)), measure(3, n("E4", 4), barline("right",
						"<repeat direction=\"backward\" times=\"200\"/>")));
		Loaded l = load(score(NOTATION, body));
		Map<?, ?> rep = (Map<?, ?>) l.report().get("repeats");
		assertEquals(160, rep.get("stopped_at_cap"));
		assertTrue(l.report().get("warnings").toString().contains("한도(160마디)"));
		Loaded ok = load(scale());
		assertNull(((Map<?, ?>) ok.report().get("repeats")).get("stopped_at_cap"));
	}
}
