package mabibridge.render;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;

import org.junit.Assume;
import org.junit.Before;
import org.junit.Test;

import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import jp.fourthline.mabiicco.midi.InstClass;
import jp.fourthline.mabiicco.midi.MabiDLS;
import mabibridge.engine.BridgeEngine;
import mabibridge.engine.NoteSpec;
import mabibridge.engine.Project;

/**
 * Sound files that lack one instrument of the score (only some of the game's five files given): the render goes on, and
 * the reply and the meta file name every track that loses notes by it. Skipped without the Mabinogi DLS.
 */
public class MissingInstrumentRenderTest {

	private static final int LUTE = 0;
	private static final int BASS = 29;
	private static final int CHORUS = 100;

	private Path tmp;
	private BridgeEngine engine;

	@Before
	public void setUp() throws IOException {
		boolean dls = BridgeEngine.defaultDls().stream().anyMatch(Files::isRegularFile);
		if (!dls) {
			System.err.println("[SKIP] MissingInstrumentRenderTest: DLS 파일 없음 " + BridgeEngine.defaultDls());
		}
		Assume.assumeTrue("DLS 파일 없음", dls);
		Path base = Path.of(System.getProperty("java.io.tmpdir"));
		Files.createDirectories(base);
		tmp = Files.createTempDirectory(base, "missing-instrument-");
		engine = new BridgeEngine(BridgeEngine.Config.defaults().withSnapshots(tmp.resolve("snapshots")));
		engine.ensureDls();
	}

	private Project score() {
		Project p = engine.newProject("missing", null, "4/4", 120);
		p.addTrack("lute", LUTE, null, null, null);
		p.addTrack("bass", BASS, null, null, null);
		p.addTrack("lute and choir", LUTE, CHORUS, null, null);
		p.putNotes(1, "melody", List.of(NoteSpec.at(0, 96, 60, 12)), "strict", false);
		p.putNotes(2, "melody", List.of(NoteSpec.at(0, 96, 36, 12), NoteSpec.at(96, 96, 38, 12), NoteSpec.at(768, 96, 36, 12)), "strict", false);
		p.putNotes(3, "melody", List.of(NoteSpec.at(0, 96, 64, 12)), "strict", false);
		p.putNotes(3, "song", List.of(NoteSpec.at(0, 96, 60, 12)), "strict", false);
		return p;
	}

	private JsonObject render(Project p, String name, String split, List<Integer> tracks, Integer to) {
		return WavRender.renderToFiles(engine, p, new WavRender.Request(1, to, tracks, null, split, 0.5, name, tmp.resolve("out"), false), null, "t");
	}

	private static void without(int[] programs, Runnable r) {
		List<InstClass> all = MabiDLS.getInstance().getAllInst();
		List<InstClass> kept = List.copyOf(all);
		try {
			for (int p : programs) {
				assertTrue("the sound files have " + p, all.removeIf(i -> i.getProgram() == p));
			}
			r.run();
		} finally {
			all.clear();
			all.addAll(kept);
		}
	}

	@Test
	public void everyTrackThatLosesNotesIsNamed() {
		Project p = score();
		assertEquals("nothing is missing, nothing is said", 0, render(p, "all", "none", null, null).getAsJsonArray("warnings").size());
		without(new int[] { BASS, CHORUS }, () -> {
			JsonObject r = render(p, "part", "none", null, 1);
			String w = r.get("warnings").toString();
			assertEquals(w, 2, r.getAsJsonArray("warnings").size());
			assertTrue(w, w.contains("트랙 2: 악기 29(") && w.contains("melody 2음"));
			assertTrue(w, w.contains("트랙 3: 악기 100(") && w.contains("song 1음"));
			String skipped = r.get("skipped").toString();
			assertTrue(skipped, skipped.contains("\"track\":2") && skipped.contains("DLS"));
			assertFalse("it has notes: " + skipped, skipped.contains("음표 없음"));
			JsonObject meta = JsonParser.parseString(read(r)).getAsJsonObject();
			assertEquals(r.get("warnings"), meta.get("warnings"));

			// one file per track: the lost track has none, and is named all the same
			r = render(p, "tracks", "track", null, 1);
			assertEquals(2, r.getAsJsonArray("files").size());
			assertTrue(r.toString(), r.get("warnings").toString().contains("트랙 2: 악기 29("));
			assertTrue(r.toString(), r.get("skipped").toString().contains("DLS"));

			// only what was asked for: a track that loses nothing, a range without its notes
			assertEquals("[]", render(p, "one", "none", List.of(1), 1).get("warnings").toString());
			p.deleteNotes(2, "melody", 1, 1);
			r = render(p, "empty", "none", List.of(1, 2), 1);
			assertEquals("[]", r.get("warnings").toString());
			assertTrue(r.toString(), r.get("skipped").toString().contains("음표 없음"));
		});
	}

	private static String read(JsonObject reply) {
		try {
			return Files.readString(Path.of(reply.getAsJsonArray("files").get(0).getAsJsonObject().get("meta_path").getAsString()));
		} catch (IOException e) {
			throw new java.io.UncheckedIOException(e);
		}
	}
}
