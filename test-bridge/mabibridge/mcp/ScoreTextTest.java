package mabibridge.mcp;

import static mabibridge.mcp.McpTestCalls.arr;
import static mabibridge.mcp.McpTestCalls.note;
import static mabibridge.mcp.McpTestCalls.obj;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;
import static org.junit.Assert.fail;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.function.Consumer;

import org.junit.Test;

import com.google.gson.JsonObject;

import jp.fourthline.mmlTools.MMLNoteEvent;
import mabibridge.engine.EngineException;
import mabibridge.engine.Project;

/**
 * The score is kept as text (.mmi, snapshots, the undo of a dry run). No text that ends up in it may cost a note or a
 * track: MabiIcco's reader takes everything from "MML@" to the next ";" as MML, wherever it stands, and swallows the
 * error when the rest cannot be read.
 */
public class ScoreTextTest {

	/** Texts that would break the lines of the state, or not come back as given. */
	private static final String[] REFUSED = { "my MML@ song", "MML@", "x MML@ y;", "aMML@b", "MMML@", "a\nb", "a\rb", "a\r\nb",
			"a\nprogram=5", "a\tb", "a\u0000b", "a\u0085b", "half \uD83D", "\uDE00 half", "a\uD83Db" };

	/** Texts that look like the reader's keywords and are harmless. */
	private static final String[] FINE = { "mml@ song", "Mml@x;", "MML @x;", "MML\uFF20x;", "MML", "@x;", "a;b", ";", "[mml-score]",
			"[marker]", "title=x", "mml-track=x", "name=y", "program=5", "=", "\uB178\uB798 \uD83D\uDE00", "  lead  ", "a\u2028b", "\uFEFFx",
			"\uFFFD", "" };

	private static McpTestCalls calls() throws Exception {
		return new McpTestCalls("scoretext", false);
	}

	/** Three tracks, five notes. */
	private static McpTestCalls song(String title, String author, String first, String last) throws Exception {
		McpTestCalls m = calls();
		m.ok("project_new", obj("title", title, "author", author, "tempo", 100));
		m.ok("track_add", obj("name", first.isEmpty() ? "x" : first, "program", 0));
		m.ok("track_add", obj("name", "second", "program", 1));
		m.ok("track_add", obj("name", last.isEmpty() ? "x" : last, "program", 0));
		if (first.isEmpty()) {
			m.ok("track_set", obj("track", 1, "name", first));
		}
		if (last.isEmpty()) {
			m.ok("track_set", obj("track", 3, "name", last));
		}
		m.ok("score_put_notes", obj("track", 1, "part", "melody", "notes", arr(note(0, 96, 60), note(96, 96, 62))));
		m.ok("score_put_notes", obj("track", 1, "part", "chord1", "notes", arr(note(0, 96, 48))));
		m.ok("score_put_notes", obj("track", 2, "part", "melody", "notes", arr(note(0, 96, 67))));
		m.ok("score_put_notes", obj("track", 3, "part", "melody", "notes", arr(note(0, 96, 72))));
		return m;
	}

	private static String notes(Project p) {
		StringBuilder sb = new StringBuilder();
		for (int t = 0; t < p.trackCount(); t++) {
			for (int part = 0; part < 4; part++) {
				sb.append(t + 1).append('.').append(part);
				for (MMLNoteEvent e : p.score().getTrack(t).getMMLEventAtIndex(part).getMMLNoteEventList()) {
					sb.append(' ').append(e.getTickOffset()).append(':').append(e.getTick()).append(':').append(e.getNote())
							.append(':').append(e.getVelocity());
				}
				sb.append('\n');
			}
		}
		return sb.toString();
	}

	private static List<String> texts(Project p) {
		List<String> l = new ArrayList<>(List.of(p.score().getTitle(), p.score().getAuthor()));
		p.tracks().forEach(t -> l.add(t.name() + " / " + t.program()));
		return l;
	}

	private static String all(McpTestCalls m) {
		Project p = m.state.project();
		return texts(p) + "\n" + notes(p) + "dirty " + p.dirty() + " snapshots " + m.state.engine().snapshots().list();
	}

	private static String shown(String s) {
		StringBuilder sb = new StringBuilder();
		s.chars().forEach(c -> sb.append(c >= 32 && c < 127 ? String.valueOf((char) c) : String.format("\\u%04X", c)));
		return sb.toString();
	}

	// ---- what comes in ----

	@Test
	public void everyToolRefusesATextThatWouldBreakTheScore() throws Exception {
		McpTestCalls m = song("t", "a", "one", "three");
		McpTestCalls untitled = song("", "", "one", "three");
		int n = 0;
		for (String bad : REFUSED) {
			List<Object[]> l = new ArrayList<>();
			l.add(new Object[] { "project_new", obj("title", bad) });
			l.add(new Object[] { "project_new", obj("title", "ok", "author", bad) });
			l.add(new Object[] { "project_set", obj("title", bad) });
			l.add(new Object[] { "project_set", obj("title", "changed", "author", bad) });
			l.add(new Object[] { "track_add", obj("name", bad, "program", 0) });
			l.add(new Object[] { "track_set", obj("track", 1, "name", bad) });
			l.add(new Object[] { "track_set", obj("track", 1, "name", bad, "volume", 50) });
			l.add(new Object[] { "track_import_mml", obj("mml", "MML@cde;", "program", 0, "name", bad) });
			for (Object[] c : l) {
				String before = all(m);
				JsonObject e = m.err((String) c[0], (JsonObject) c[1], "BAD_ARGUMENT");
				assertFalse("details say which text: " + e, e.getAsJsonObject("details").entrySet().isEmpty());
				assertEquals(c[0] + " " + shown(bad), before, all(m));
				n++;
			}
			Path dir = untitled.tmp.resolve("sheets" + n);
			untitled.err("score_split_sheets", obj("track", 1, "out_dir", dir.toString(), "name", bad), "BAD_ARGUMENT");
			assertTrue("no sheet was written", Files.notExists(dir));
		}
		assertEquals(REFUSED.length * 8, n);
	}

	/** Every other text: the same score after save + open, after a dry run, after snapshot + restore, in split sheets. */
	@Test
	public void everyAcceptedTextComesBackWhole() throws Exception {
		for (String s : FINE) {
			cycle(s, "a", "one", "three");
			cycle("t", s, "one", "three");
			cycle("t", "a", s, "three");
			cycle("t", "a", "one", s);
			cycle(s, s, s, s);
		}
		cycle("MML", "@ x;", "MML", "@;");
	}

	private static void cycle(String title, String author, String first, String last) throws Exception {
		String what = shown(title + " | " + author + " | " + first + " | " + last);
		McpTestCalls m = song(title, author, first, last);
		Project p = m.state.project();
		String notes = notes(p);
		List<String> texts = texts(p);
		assertEquals(what, List.of(title, author, first + " / 0", "second / 1", last + " / 0"), texts);
		// dry runs
		m.ok("score_swap_parts", obj("track", 1, "a", "melody", "b", "chord1", "dry_run", true));
		m.ok("score_put_notes", obj("track", 2, "part", "melody", "notes", arr(note(384, 96, 60)), "dry_run", true));
		m.ok("score_copy_range", obj("from_measure", 1, "to_measure", 1, "dest_measure", 2, "dry_run", true));
		m.ok("score_merge_tracks", obj("tracks", arr(1, 3), "dry_run", true));
		m.ok("score_finalize", obj("dry_run", true));
		assertEquals(what + " after dry runs", notes, notes(p));
		assertEquals(what + " after dry runs", texts, texts(p));
		// snapshot + restore
		int id = m.ok("snapshot", obj("label", "MML@ label\nis not in the score")).get("id").getAsInt();
		m.ok("track_delete", obj("track", 2));
		m.ok("score_put_notes", obj("track", 1, "part", "melody", "notes", arr(note(768, 96, 60))));
		m.ok("restore", obj("id", id));
		assertEquals(what + " restored", notes, notes(p));
		assertEquals(what + " restored", texts, texts(p));
		// save + open, plain and blind, and split
		Path f = m.tmp.resolve("saved.mmi");
		m.ok("project_save_as", obj("path", f.toString()));
		m.ok("project_save_as", obj("path", m.tmp.resolve("blind.mmi").toString(), "blind", true));
		JsonObject sheets = m.ok("score_split_sheets", obj("track", 1, "out_dir", m.tmp.resolve("sheets").toString(), "name", "s"));
		JsonObject o = m.ok("project_open", obj("path", f.toString()));
		assertFalse(what + ": nothing to warn about", o.has("warnings"));
		assertFalse(o.get("dirty").getAsBoolean());
		assertEquals(what + " reopened", notes, notes(m.state.project()));
		assertEquals(what + " reopened", texts, texts(m.state.project()));
		m.ok("project_open", obj("path", m.tmp.resolve("blind.mmi").toString()));
		assertEquals(what + " blind copy", notes, notes(m.state.project()));
		m.ok("project_open", obj("path", sheets.getAsJsonArray("sheets").get(0).getAsJsonObject().get("path").getAsString()));
		assertEquals(what + " sheet", notes.lines().limit(4).toList(), notes(m.state.project()).lines().toList());
	}

	// ---- a file that already carries such a text ----

	/** A clean file with one text replaced, as MabiIcco itself (or an older bridge) writes it. */
	private static Path fileWith(McpTestCalls m, String file, String... fromTo) throws Exception {
		Path clean = m.tmp.resolve("clean-" + file);
		m.ok("project_save_as", obj("path", clean.toString()));
		String s = Files.readString(clean);
		for (int i = 0; i < fromTo.length; i += 2) {
			assertTrue(fromTo[i], s.contains(fromTo[i]));
			s = s.replace(fromTo[i], fromTo[i + 1]);
		}
		Path f = m.tmp.resolve(file);
		Files.writeString(f, s);
		return f;
	}

	@Test
	public void aFileWithSuchATextOpensWholeAndSaysSo() throws Exception {
		String[][] cases = { { "title=t", "title=my MML@ song" }, { "title=t", "title=MML@" }, { "title=t", "title=a MML@ b; c" },
				{ "author=a", "author=by MML@ me" }, { "name=one", "name=lead MML@" }, { "name=second", "name=MML@ second" },
				{ "name=three", "name=last MML@" }, { "title=t", "title=MML@MML@", "author=a", "author=MML@", "name=one", "name=MML@1",
						"name=second", "name=MML@2", "name=three", "name=MML@3" } };
		for (String[] c : cases) {
			String what = Arrays.toString(c);
			McpTestCalls m = song("t", "a", "one", "three");
			String notes = notes(m.state.project());
			Path f = fileWith(m, "bad.mmi", c);
			byte[] was = Files.readAllBytes(f);
			JsonObject o = m.ok("project_open", obj("path", f.toString()));
			assertEquals(what, notes, notes(m.state.project()));
			assertTrue(what + " says what it changed: " + o, o.has("warnings"));
			assertEquals(what, c.length / 2, o.getAsJsonArray("warnings").size());
			assertTrue(what + ": not what the file holds", o.get("dirty").getAsBoolean());
			List<String> want = new ArrayList<>(List.of("title=t", "author=a", "name=one", "name=second", "name=three"));
			for (int i = 0; i < c.length; i += 2) {
				want.set(want.indexOf(c[i]), c[i + 1].replace("MML@", "MML\uFF20"));
			}
			List<String> has = texts(m.state.project());
			for (int i = 0; i < want.size(); i++) {
				String w = want.get(i).substring(want.get(i).indexOf('=') + 1);
				assertEquals(what, i < 2 ? w : w + " / " + (i == 3 ? 1 : 0), has.get(i));
			}
			m.ok("score_swap_parts", obj("track", 1, "a", "melody", "b", "chord1", "dry_run", true));
			assertEquals(what, notes, notes(m.state.project()));
			Path again = m.tmp.resolve("again.mmi");
			m.ok("project_save_as", obj("path", again.toString()));
			o = m.ok("project_open", obj("path", again.toString()));
			assertFalse(what, o.has("warnings"));
			assertEquals(what, notes, notes(m.state.project()));
			assertTrue(what + ": the file itself is not touched", Arrays.equals(was, Files.readAllBytes(f)));
			// the other reader of .mmi files
			JsonObject pr = m.ok("score_profile", obj("path", f.toString(), "detail", true));
			assertTrue(what + " score_profile: " + pr.get("summary"), pr.toString().contains("text_changed"));
			assertEquals(what, 3, pr.getAsJsonObject("profile").getAsJsonArray("tracks").size());
		}
	}

	/** Other ways the reader leaves out a track of a file: refused, and the open score stays. */
	@Test
	public void aFileThatIsNotReadWholeIsRefused() throws Exception {
		McpTestCalls m = song("t", "a", "one", "three");
		Path clean = fileWith(m, "base.mmi");
		String s = Files.readString(clean).replace("\r\n", "\n");
		int first = s.indexOf("mml-track=");
		int second = s.indexOf("mml-track=", first + 1);
		String block = s.substring(first, second);
		List<String[]> files = new ArrayList<>();
		files.add(new String[] { "a track's MML without its ';'", s.replaceFirst(";\n", "\n") });
		files.add(new String[] { "the last track's MML without its ';'", new StringBuilder(s).deleteCharAt(s.lastIndexOf(';')).toString() });
		files.add(new String[] { "the MML ends in the name", s.replaceFirst(";\nname=one", "\nname=o;ne") });
		files.add(new String[] { "25 tracks", s.substring(0, first) + block.repeat(25) });
		files.add(new String[] { "a byte order mark before the section line", "\uFEFF" + s + "[time-signature]\n384=3/4\n" });
		String before = all(m);
		for (String[] x : files) {
			Path f = m.tmp.resolve("broken" + files.indexOf(x) + ".mmi");
			Files.writeString(f, x[1]);
			assertFalse(x[0], x[1].equals(s));
			m.err("project_open", obj("path", f.toString()), "PARSE_FAILED");
			assertEquals(x[0], before, all(m));
			m.err("score_profile", obj("path", f.toString()), "PARSE_FAILED");
		}
		// 24 tracks, MML over several lines and long names are fine
		Path f = m.tmp.resolve("full.mmi");
		String wide = block.replace("MML@", "MML@\n ").replace(";", "\n;").replace("name=one", "name=" + "n".repeat(31) + "\uD83D\uDE00");
		Files.writeString(f, s.substring(0, first) + wide.repeat(24));
		m.ok("project_open", obj("path", f.toString()));
		assertEquals(24, m.state.project().trackCount());
		assertEquals("n".repeat(31), m.state.project().tracks().get(23).name());
		m.ok("score_swap_parts", obj("track", 1, "a", "melody", "b", "chord1", "dry_run", true));
		assertEquals(24, m.state.project().trackCount());
	}

	// ---- the net: whatever put such a text into the open score ----

	@Test
	public void aStateThatWouldNotComeBackIsAnErrorBeforeAnythingChanges() throws Exception {
		List<Consumer<Project>> ways = List.of(p -> p.score().setTitle("x MML@ y"), p -> p.score().setAuthor("MML@"),
				p -> p.score().getTrack(0).setTrackName("lead MML@"), p -> p.score().getTrack(2).setTrackName("MML@ last"),
				p -> p.score().getTrack(1).setTrackName("a\nmml-track=MML@c,,;"));
		for (int i = 0; i < ways.size(); i++) {
			McpTestCalls m = song("t", "a", "one", "three");
			ways.get(i).accept(m.state.project());
			String before = all(m);
			Path f = m.tmp.resolve("no.mmi");
			Object[][] tools = { { "project_save_as", obj("path", f.toString()) }, { "snapshot", obj("label", "x") },
					{ "score_put_notes", obj("track", 1, "part", "melody", "notes", arr(note(768, 96, 60)), "dry_run", true) },
					{ "score_put_notes", obj("track", 1, "part", "melody", "notes", arr(note(768, 96, 60))) },
					{ "score_swap_parts", obj("track", 1, "a", "melody", "b", "chord1", "dry_run", true) },
					{ "score_copy_range", obj("from_measure", 1, "to_measure", 1, "dest_measure", 2, "dry_run", true) },
					{ "score_merge_tracks", obj("tracks", arr(1, 3), "dry_run", true) }, { "score_finalize", obj("dry_run", true) },
					{ "score_transform", obj("track", 1, "op", "velocity_offset", "params", obj("delta", 1)) },
					{ "track_delete", obj("track", 2) } };
			for (Object[] t : tools) {
				m.err((String) t[0], (JsonObject) t[1], "PARSE_FAILED");
				assertEquals("way " + i + " " + t[0], before, all(m));
			}
			assertTrue("nothing was written", Files.notExists(f));
		}
	}

	/** restoreState with bytes that do not read back whole: an error, and the open score stays. */
	@Test
	public void damagedStateBytesNeverReplaceTheScore() throws Exception {
		McpTestCalls m = song("t", "a", "one", "three");
		Project p = m.state.project();
		String good = new String(p.state(), StandardCharsets.UTF_8);
		String before = all(m);
		for (String bad : new String[] { "", "garbage", good.replaceFirst("title=t", "title=MML@ t"),
				good.replaceFirst("name=one", "name=MML@"), good.replaceFirst("name=three", "name=MML@"),
				good.replaceFirst("program=0", "program=x"), good.replaceFirst(",;", ","), good.replace("time=4/4", "time=4") }) {
			assertFalse(bad.equals(good));
			try {
				p.restoreState(bad.getBytes(StandardCharsets.UTF_8));
				fail("restored without a word: " + bad);
			} catch (EngineException e) {
				assertEquals("PARSE_FAILED", e.code());
			}
			assertEquals(before, all(m));
		}
		p.restoreState(good.getBytes(StandardCharsets.UTF_8));
		assertEquals(notes(p), before.substring(before.indexOf('\n') + 1, before.indexOf("dirty")));
	}
}
