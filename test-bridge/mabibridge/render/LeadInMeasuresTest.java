package mabibridge.render;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeSet;

import org.junit.Assume;
import org.junit.Before;
import org.junit.BeforeClass;
import org.junit.Test;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import com.google.gson.JsonPrimitive;

import mabibridge.engine.BridgeEngine;
import mabibridge.engine.Finalize;
import mabibridge.engine.NoteRole;
import mabibridge.engine.NoteSpec;
import mabibridge.engine.NoteView;
import mabibridge.engine.Project;

/**
 * lead_in_measures in the meta of a render: the bars at its start that are the opening signature and nothing else. A
 * reader leaves these bars out of a comparison with a recording, so a bar with a note of the music is never one of them.
 * Skipped without the Mabinogi DLS.
 */
public class LeadInMeasuresTest {

	private static final int LUTE = 0;
	private static final int PIANO = 21;
	private static final int VIOLIN = 22;
	private static final int DRUM = 27;
	private static final int BAR = 384;
	private static final Project.WriteOptions ON_PURPOSE = new Project.WriteOptions(null, null, true);

	private static Path tmp;
	private static BridgeEngine engine;
	private static int files;

	@BeforeClass
	public static void setUp() throws IOException {
		Path base = Path.of(System.getProperty("java.io.tmpdir"));
		Files.createDirectories(base);
		tmp = Files.createTempDirectory(base, "lead-in-");
		engine = new BridgeEngine(BridgeEngine.Config.defaults().withSnapshots(tmp.resolve("snapshots")));
	}

	@Before
	public void dls() {
		boolean ok = BridgeEngine.defaultDls().stream().anyMatch(Files::isRegularFile);
		if (!ok) {
			System.err.println("[SKIP] LeadInMeasuresTest: no DLS " + BridgeEngine.defaultDls());
		}
		Assume.assumeTrue("no DLS", ok);
		engine.ensureDls();
	}

	private static Project score(String timeSignature, int bpm, int... programs) {
		Project p = engine.newProject("lead-in", null, timeSignature, bpm);
		for (int program : programs) {
			p.addTrack("t" + (p.trackCount() + 1), program, null, null, null);
		}
		return p;
	}

	private static void put(Project p, int track, String part, NoteSpec... notes) {
		p.putNotes(track, part, List.of(notes), "strict", false, ON_PURPOSE);
	}

	/** Two bars of music from the first beat, the second one held into the end. */
	private static Project music(int... programs) {
		Project p = score("4/4", 120, programs);
		for (int t = 1; t <= programs.length; t++) {
			boolean drums = programs[t - 1] == DRUM;
			put(p, t, "melody", NoteSpec.at(0, 96, drums ? 41 : 60, 12), NoteSpec.at(192, 96, drums ? 45 : 64, 12),
					NoteSpec.at(BAR, 288, drums ? 41 : 67, 12));
		}
		return p;
	}

	/** Returns the number of bars put in front. */
	private static int finish(Project p) {
		Finalize.Signature s = p.finalizeScore(new Finalize.Options(true, true, 12, "prepend", false, null, null)).signature();
		assertEquals("added", s.status());
		return s.measuresInserted();
	}

	/** The four notes of the figure from a bar start, in eighths of its length (24 ticks each, the last held for five). */
	private static NoteSpec[] figure(int bar, int... pitches) {
		int at = (bar - 1) * BAR;
		return new NoteSpec[] { NoteSpec.at(at, 24, pitches[0], 12), NoteSpec.at(at + 24, 24, pitches[1], 12),
				NoteSpec.at(at + 48, 24, pitches[2], 12), NoteSpec.at(at + 72, 120, pitches[3], 12) };
	}

	/** lead_in_measures of every file of one call, as the meta says it; the reply says the same. */
	private static List<String> leadIn(Project p, Integer from, Integer to, List<Integer> tracks, List<String> parts, String split) throws IOException {
		JsonArray l = WavRender.renderToFiles(engine, p, new WavRender.Request(from, to, tracks, parts, split, 0.0, "r" + ++files, tmp, false), null, "test")
				.getAsJsonArray("files");
		List<String> all = new ArrayList<>();
		for (int i = 0; i < l.size(); i++) {
			JsonObject f = l.get(i).getAsJsonObject();
			JsonObject meta = JsonParser.parseString(Files.readString(Path.of(f.get("meta_path").getAsString()), StandardCharsets.UTF_8)).getAsJsonObject();
			assertTrue("a meta without the field is one of an older bridge", meta.has("lead_in_measures"));
			assertEquals(meta.get("lead_in_measures"), f.get("lead_in_measures"));
			all.add(meta.get("lead_in_measures").toString());
		}
		return all;
	}

	private static String leadIn(Project p) throws IOException {
		List<String> l = leadIn(p, null, null, null, null, null);
		assertEquals(1, l.size());
		for (int bar : barsWithMusic(p)) {
			assertFalse("bar " + bar + " has a note of the song: " + l, JsonParser.parseString(l.get(0)).getAsJsonArray().contains(new JsonPrimitive(bar)));
		}
		return l.get(0);
	}

	/** The bars in which a note of the song is written or held, read from the score and not from the render. */
	private static Set<Integer> barsWithMusic(Project p) {
		Set<Integer> bars = new TreeSet<>();
		for (int t = 1; t <= p.trackCount(); t++) {
			for (String part : p.partsOf(t)) {
				Map<Integer, NoteRole> roles = p.noteRoles(t, part);
				List<NoteView> notes = p.notes(t, part, 1, 400);
				for (int i = 0; i < notes.size(); i++) {
					NoteView n = notes.get(i);
					boolean cue = roles.get(n.tick()) == NoteRole.OPENING_CUE;
					boolean signature = cue && i < 4 && notes.get(0).tick() == 0; // a figure of its shape at a later place is music
					if (n.vel() > 0 && !signature && (cue || !roles.containsKey(n.tick()))) {
						for (int bar = p.measureMap().measureOf(n.tick()); bar <= p.measureMap().measureOf(n.tick() + n.len() - 1); bar++) {
							bars.add(bar);
						}
					}
				}
			}
		}
		return bars;
	}

	// ------------------------------------------------------------------ what is listed

	/** Whatever plays it: a clear attack, a bow, a drum set, several at once. */
	@Test
	public void theBarOfTheSignatureIsListed() throws Exception {
		for (int[] programs : new int[][] { { PIANO }, { VIOLIN }, { DRUM }, { PIANO, VIOLIN, DRUM } }) {
			Project p = music(programs);
			assertEquals("[]", leadIn(p));
			assertEquals(1, finish(p));
			assertEquals("[1]", leadIn(p));
		}
	}

	/** The render says what holds for what it plays: a range, some tracks, some parts. */
	@Test
	public void theChosenRangeTracksAndPartsDecide() throws Exception {
		Project p = music(PIANO, VIOLIN);
		put(p, 1, "chord1", NoteSpec.at(0, 192, 48, 10));
		finish(p);
		assertEquals(List.of("[1]"), leadIn(p, 1, 1, null, null, null));
		assertEquals(List.of("[1]"), leadIn(p, 1, 2, List.of(2), null, null));
		assertEquals(List.of("[]"), leadIn(p, 2, null, null, null, null));
		assertEquals(List.of("[]"), leadIn(p, null, null, List.of(1), List.of("chord1"), null));
		assertEquals(List.of("[1]", "[]", "[1]"), leadIn(p, null, null, null, null, "part"));
	}

	/** All the bars score_finalize puts in front, also the one the last note rings into and the silent one after it. */
	@Test
	public void everyBarOfTheLeadInIsListed() throws Exception {
		Project fast = score("4/4", 180, PIANO);
		put(fast, 1, "melody", NoteSpec.at(0, 96, 60, 12), NoteSpec.at(BAR, 96, 62, 12));
		assertEquals(2, finish(fast));
		assertEquals("[1,2]", leadIn(fast));

		Project shortBars = score("3/8", 180, VIOLIN);
		put(shortBars, 1, "melody", NoteSpec.at(0, 144, 60, 12), NoteSpec.at(144, 144, 62, 12));
		assertEquals(4, finish(shortBars)); // notes of the signature start in bars 1 and 2, the last one rings into bar 3
		assertEquals("[1,2,3,4]", leadIn(shortBars));
		assertEquals(List.of("[2,3,4]"), leadIn(shortBars, 2, null, null, null, null));
	}

	/** As many bars as score_finalize says it has put in front, and not the rest the song itself begins with. */
	@Test
	public void theListIsAsLongAsTheLeadIn() throws Exception {
		Object[][] scores = { { "4/4", 60, 1 }, { "4/4", 120, 1 }, { "4/4", 170, 2 }, { "3/4", 180, 2 }, { "2/4", 120, 2 }, { "2/4", 180, 3 }, { "6/8", 180, 2 },
				{ "3/8", 120, 2 } };
		for (Object[] c : scores) {
			Project p = score((String) c[0], (Integer) c[1], PIANO);
			put(p, 1, "melody", NoteSpec.at(p.measureMap().measureStart(2), 96, 60, 12));
			assertEquals(c[2], finish(p));
			assertEquals(c[0] + " at " + c[1], c[2].equals(1) ? "[1]" : c[2].equals(2) ? "[1,2]" : "[1,2,3]", leadIn(p));
		}
	}

	/**
	 * Only the figure at the very start is the signature. The same figure right after it, in a track of its own that plays
	 * alone in that bar, is the song: it does not carry the list on, and a render that begins there does not begin with a lead-in.
	 */
	@Test
	public void aSecondFigureAfterTheSignatureIsMusic() throws Exception {
		List<String> seen = new ArrayList<>(); // all cases in one line, so that a failure shows each of them
		for (int unit : new int[] { 12, 24, 48 }) {
			Project p = score("4/4", 120, PIANO);
			put(p, 1, "melody", NoteSpec.at(BAR, 96, 60, 12));
			assertEquals(1, finish(p));
			p.addTrack("added later", LUTE, null, null, null);
			put(p, 2, "melody", figureOf(unit, BAR));
			assertEquals("opening_cue", p.noteRoles(2, "melody").get(BAR).key());
			assertEquals(Set.of(2, 3), barsWithMusic(p));
			seen.add(unit + ": all " + leadIn(p, null, null, null, null, null) + ", from bar 2 " + leadIn(p, 2, null, null, null, null) + ", tracks "
					+ leadIn(p, null, null, null, null, "track"));
		}
		assertEquals("12: all [[1]], from bar 2 [[]], tracks [[1], []]; 24: all [[1]], from bar 2 [[]], tracks [[1], []]; "
				+ "48: all [[1]], from bar 2 [[]], tracks [[1], []]", String.join("; ", seen));
	}

	/** The same inside a lead-in of several bars, in a bar where the signature still rings or that is its rest, and in the same part. */
	@Test
	public void aSecondFigureInsideTheLeadInIsMusic() throws Exception {
		Project fast = score("4/4", 180, PIANO);
		put(fast, 1, "melody", NoteSpec.at(0, 96, 60, 12));
		assertEquals(2, finish(fast));
		fast.addTrack("added later", LUTE, null, null, null);
		put(fast, 2, "melody", figureOf(24, BAR));
		assertEquals("[1]", leadIn(fast));
		assertEquals(List.of("[]"), leadIn(fast, 2, null, null, null, null));

		Project shortBars = score("3/8", 180, PIANO);
		put(shortBars, 1, "melody", NoteSpec.at(0, 144, 60, 12));
		assertEquals(4, finish(shortBars));
		shortBars.addTrack("added later", LUTE, null, null, null);
		put(shortBars, 2, "melody", figureOf(12, 2 * 144));
		assertEquals("[1,2]", leadIn(shortBars));
		assertEquals(List.of("[2]"), leadIn(shortBars, 2, null, null, null, null));
		assertEquals(List.of("[]"), leadIn(shortBars, 3, null, null, null, null));

		Project samePart = score("4/4", 120, PIANO);
		put(samePart, 1, "melody", NoteSpec.at(BAR, 96, 60, 12));
		finish(samePart);
		put(samePart, 1, "melody", figureOf(24, BAR));
		assertEquals("[1]", leadIn(samePart));
	}

	/** The figure of the signature with notes of {@code unit} ticks. */
	private static NoteSpec[] figureOf(int unit, int at) {
		return new NoteSpec[] { NoteSpec.at(at, unit, 59, 12), NoteSpec.at(at + unit, unit, 62, 12), NoteSpec.at(at + 2 * unit, unit, 67, 12),
				NoteSpec.at(at + 3 * unit, 5 * unit, 76, 12) };
	}

	/** A pickup in the lead-in ends the list before its bar; the bars of the signature in front of it stay. */
	@Test
	public void aPickupInALaterBarOfTheLeadInEndsTheList() throws Exception {
		Project fast = score("4/4", 180, PIANO, VIOLIN);
		put(fast, 1, "melody", NoteSpec.at(0, 96, 60, 12));
		put(fast, 2, "melody", NoteSpec.at(0, 96, 64, 12));
		assertEquals(2, finish(fast));
		assertEquals("[1,2]", leadIn(fast));
		put(fast, 2, "melody", NoteSpec.at(BAR + 288, 48, 62, 12));
		assertEquals("[1]", leadIn(fast));
		assertEquals(List.of("[1,2]", "[1]"), leadIn(fast, null, null, null, null, "track"));

		Project shortBars = score("3/8", 180, PIANO);
		put(shortBars, 1, "melody", NoteSpec.at(0, 144, 60, 12));
		assertEquals(4, finish(shortBars));
		assertEquals("[1,2,3,4]", leadIn(shortBars));
		put(shortBars, 1, "melody", NoteSpec.at(3 * 144 + 96, 48, 62, 12));
		assertEquals("[1,2,3]", leadIn(shortBars));
	}

	/**
	 * A figure written by hand in one bar where score_finalize would take two, then a rest of the song. Nothing in the score
	 * tells this rest from the end of a lead-in, so the list has as much of it as a lead-in would: bar 2 here, a bar without
	 * any note, and never bar 3 or the bar in which the music begins. A figure of shorter notes leaves room for its rest in
	 * its own bar, and then the rest of the song is not listed.
	 */
	@Test
	public void aRestAfterAFigureWrittenByHandIsListedAsFarAsALeadInReaches() throws Exception {
		for (int rests : new int[] { 0, 1, 2 }) {
			Project p = score("4/4", 180, PIANO);
			put(p, 1, "melody", NoteSpec.at(0, 48, 59, 12), NoteSpec.at(48, 48, 62, 12), NoteSpec.at(96, 48, 67, 12), NoteSpec.at(144, 240, 76, 12),
					NoteSpec.at((1 + rests) * BAR, 96, 60, 12));
			assertEquals("opening_cue", p.noteRoles(1, "melody").get(0).key());
			assertEquals(Set.of(2 + rests), barsWithMusic(p));
			assertEquals(rests + " bars of rest", rests == 0 ? "[1]" : "[1,2]", leadIn(p));
		}
		Project shorter = score("4/4", 180, PIANO);
		put(shorter, 1, "melody", figure(1, 59, 62, 67, 76));
		put(shorter, 1, "melody", NoteSpec.at(2 * BAR, 96, 60, 12));
		assertEquals("[1]", leadIn(shorter));
	}

	/** A tuning note and a silent note are no music, but without a signature they make no lead-in. */
	@Test
	public void tuningNotesAndSilentNotesStandBesideTheSignature() throws Exception {
		Project p = music(PIANO, LUTE);
		finish(p);
		p.deleteNotes(2, "melody", 1, 1, ON_PURPOSE);
		put(p, 2, "melody", NoteSpec.at(0, 96, 60, 0));
		assertEquals("[1]", leadIn(p));
		p.importMml(List.of("MML@o3a16&a16&a16&a16,,;"), LUTE, "tuning", null, null, null, null, ON_PURPOSE);
		assertEquals("tuning_mark", p.noteRoles(3, "melody").get(0).key());
		assertEquals("[1]", leadIn(p));
		assertEquals(List.of("[1]", "[]", "[]"), leadIn(p, null, null, null, null, "track"));
	}

	// ------------------------------------------------------------------ what is music

	/** The rhythm alone is no signature, and the keys of the drum figure are music on a pitched track. */
	@Test
	public void musicInTheRhythmOfTheFigureIsNotListed() throws Exception {
		for (int[] pitches : new int[][] { { 60, 64, 67, 72 }, { 59, 62, 66, 76 }, { 45, 45, 45, 60 } }) {
			Project p = score("4/4", 120, PIANO);
			put(p, 1, "melody", figure(1, pitches));
			put(p, 1, "melody", NoteSpec.at(BAR, 96, 60, 12));
			assertEquals("[]", leadIn(p));
		}
	}

	/** The list ends at the first bar with music: the same figure later on is part of the song. */
	@Test
	public void aFigureInMidSongIsNotListed() throws Exception {
		Project p = score("4/4", 120, PIANO);
		put(p, 1, "melody", NoteSpec.at(0, 96, 60, 12), NoteSpec.at(3 * BAR, 96, 64, 12));
		put(p, 1, "melody", figure(3, 59, 62, 67, 76));
		assertEquals("opening_cue", p.noteRoles(1, "melody").get(2 * BAR).key());
		assertEquals("[]", leadIn(p));
		int figure = 2 * BAR; // score_finalize adds no signature where there is one
		p.deleteNotes(1, "melody", List.of(figure, figure + 24, figure + 48, figure + 72), ON_PURPOSE);
		finish(p);
		put(p, 1, "melody", figure(4, 59, 62, 67, 76));
		assertEquals("opening_cue", p.noteRoles(1, "melody").get(3 * BAR).key());
		assertEquals("[1]", leadIn(p));
	}

	/** One note of the song anywhere in the bar, in whatever track or part, and the bar is music in every file that plays it. */
	@Test
	public void aNoteOfTheSongInTheBarKeepsItOut() throws Exception {
		for (NoteSpec note : List.of(NoteSpec.at(336, 48, 60, 12), NoteSpec.at(0, BAR, 48, 1), NoteSpec.at(360, 96, 60, 12))) {
			Project p = music(PIANO, VIOLIN);
			finish(p);
			p.addTrack("no signature", LUTE, null, null, null);
			put(p, 3, "chord1", note);
			assertEquals("[]", leadIn(p));
			assertEquals(List.of("[1]", "[1]", "[]"), leadIn(p, null, null, null, null, "track"));
			assertEquals(List.of("[1]"), leadIn(p, null, null, List.of(1, 2), null, null));
		}
	}

	/** One track with the signature beside one without it, whose first note comes with the music. */
	@Test
	public void eachTrackFileSpeaksForItself() throws Exception {
		Project p = music(PIANO, VIOLIN);
		finish(p);
		p.deleteNotes(2, "melody", 1, 1, ON_PURPOSE);
		assertEquals(List.of("[1]", "[]"), leadIn(p, null, null, null, null, "track"));
		assertEquals("[1]", leadIn(p));
	}

	/** The attack delay correction moves the sound of a track. A note is in the bar it is written in and in the bar it sounds in. */
	@Test
	public void aNoteMovedOverTheBarLineIsInBothBars() throws Exception {
		Project p = music(PIANO, VIOLIN);
		finish(p);
		p.addTrack("no signature", LUTE, null, null, null);
		put(p, 3, "melody", NoteSpec.at(BAR, 96, 60, 12));
		p.score().getTrack(2).setAttackDelayCorrect(6);
		assertEquals("[1]", leadIn(p));
		p.score().getTrack(2).setAttackDelayCorrect(-6); // sounds from the end of bar 1
		assertEquals("[]", leadIn(p));
		p.deleteNotes(3, "melody", 2, 2, ON_PURPOSE);
		put(p, 3, "melody", NoteSpec.at(BAR - 48, 48, 60, 12));
		p.score().getTrack(2).setAttackDelayCorrect(48); // sounds from the start of bar 2
		assertEquals("[]", leadIn(p));
		assertEquals(List.of("[1]", "[1]", "[]"), leadIn(p, null, null, null, null, "track"));
	}

	/** Played early, the first note of the signature is cut at the start of the render and no longer known for what it is. */
	@Test
	public void aSignatureCutAtTheStartOfTheRenderIsNotListed() throws Exception {
		Project p = music(PIANO, VIOLIN);
		finish(p);
		p.score().getTrack(1).setAttackDelayCorrect(-6);
		assertEquals(List.of("[1]", "[]"), leadIn(p, null, null, null, null, "track"));
	}
}
