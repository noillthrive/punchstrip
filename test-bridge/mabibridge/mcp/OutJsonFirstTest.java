package mabibridge.mcp;

import static mabibridge.mcp.McpTestCalls.arr;
import static mabibridge.mcp.McpTestCalls.note;
import static mabibridge.mcp.McpTestCalls.obj;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;

import org.junit.Test;

import com.google.gson.JsonObject;

import mabibridge.engine.BridgeEngine;

/**
 * A refused {@code out_json} is found before the tool does anything: the score, the reference, the snapshots and the
 * disk stay exactly as they were (score_copy_range, score_finalize, reference_load and every other tool that takes it).
 */
public class OutJsonFirstTest {

	static McpTestCalls calls() throws Exception {
		Path tmp = Files.createTempDirectory(Path.of(System.getProperty("java.io.tmpdir")), "outjson-first-");
		Path guarded = Files.createDirectories(tmp.resolve("guarded"));
		BridgeEngine engine = new BridgeEngine(BridgeEngine.Config.defaults().withSnapshots(tmp.resolve("snapshots"))
				.withDls(List.of(tmp.resolve("none.dls"))).withProtected(List.of(guarded)));
		return new McpTestCalls(new ServerState(engine, new mabibridge.compare.CompareHookImpl(engine)), tmp);
	}

	@Test
	public void refusedOutJsonLeavesEverythingAsItWas() throws Exception {
		McpTestCalls m = calls();
		m.ok("project_new", obj("title", "out_json first", "tempo", 120));
		m.ok("track_add", obj("name", "T1", "program", 0));
		m.ok("score_put_notes", obj("track", 1, "part", "melody", "notes", arr(note(0, 96, 60))));
		Path a = ReplySizeTest.writeMidi(m.tmp.resolve("a.mid"));
		Path b = m.tmp.resolve("b.mid");
		Files.copy(a, b);
		m.ok("reference_load", obj("path", a.toString()));
		Path existing = m.tmp.resolve("existing.json");
		Files.writeString(existing, "{\"keep\": true}");
		Path guardedOut = m.tmp.resolve("guarded").resolve("x.json");
		String before = m.ok("score_notes", obj("track", 1, "part", "melody", "from_measure", 1, "to_measure", 8)).toString();
		String info = m.ok("project_info", obj()).toString();
		String snaps = m.ok("snapshot_list", obj()).toString();
		for (String out : new String[] { existing.toString(), guardedOut.toString(), m.tmp.resolve("x.txt").toString() }) {
			String code = out.endsWith(".txt") ? "BAD_PATH" : out.equals(existing.toString()) ? "FILE_EXISTS" : "PROTECTED_PATH";
			m.err("score_copy_range", obj("from_measure", 1, "to_measure", 1, "dest_measure", 2, "out_json", out), code);
			m.err("score_finalize", obj("out_json", out), code);
			m.err("reference_load", obj("path", b.toString(), "out_json", out), code);
		}
		assertEquals(before, m.ok("score_notes", obj("track", 1, "part", "melody", "from_measure", 1, "to_measure", 8)).toString());
		assertEquals(info, m.ok("project_info", obj()).toString());
		assertEquals("no snapshot was taken", snaps, m.ok("snapshot_list", obj()).toString());
		assertTrue(m.ok("reference_info", obj()).toString().contains("a.mid"));
		assertEquals("{\"keep\": true}", Files.readString(existing));
		assertTrue(Files.notExists(guardedOut));
		// overwrite goes with out_json on reference_load too (MIDI and MusicXML paths)
		JsonObject r = m.ok("reference_load", obj("path", b.toString(), "out_json", existing.toString(), "overwrite", true));
		assertEquals(existing.toString(), r.get("out_json").getAsString());
		assertTrue(Files.readString(existing).contains("b.mid"));
		m.err("reference_load", obj("path", b.toString(), "overwrite", true), "BAD_ARGUMENT");
	}

	private static boolean icacls(String... args) throws Exception {
		String sr = System.getenv("SystemRoot");
		Path exe = Path.of(sr == null ? "C:\\Windows" : sr, "System32", "icacls.exe");
		if (!Files.isRegularFile(exe)) {
			return false;
		}
		java.util.List<String> cmd = new java.util.ArrayList<>(List.of(exe.toString()));
		cmd.addAll(List.of(args));
		Process p = new ProcessBuilder(cmd).redirectErrorStream(true).start();
		p.getInputStream().readAllBytes();
		return p.waitFor() == 0;
	}

	private static boolean canCreateFileIn(Path dir) {
		try {
			Files.delete(Files.createTempFile(dir, "t", ".tmp"));
			return true;
		} catch (Exception e) {
			return false;
		}
	}

	/**
	 * The probe refuses exactly what the write would fail on. A folder where new folders may be made but
	 * no files (a typical drive root for an ordinary user): a target in a new sub-folder of it is accepted and written; a
	 * target directly in it is refused. A folder whose new sub-folders inherit "no files": refused, and the folders the
	 * probe made are gone again.
	 */
	@Test
	public void theProbeRefusesExactlyWhatTheWriteWouldFailOn() throws Exception {
		String user = System.getenv("USERNAME");
		org.junit.Assume.assumeTrue("Windows ACLs", PathGuardToolsTest.WINDOWS && user != null);
		McpTestCalls m = calls();
		m.ok("project_new", obj("title", "probe", "tempo", 120));
		m.ok("track_add", obj("name", "T1", "program", 0));
		m.ok("score_put_notes", obj("track", 1, "part", "melody", "notes", arr(note(0, 96, 60))));
		Path foldersOnly = Files.createDirectories(m.tmp.resolve("folders only"));
		Path noFilesBelow = Files.createDirectories(m.tmp.resolve("no files below"));
		org.junit.Assume.assumeTrue(icacls(foldersOnly.toString(), "/deny", user + ":(WD)"));
		try {
			org.junit.Assume.assumeTrue(icacls(noFilesBelow.toString(), "/deny", user + ":(OI)(CI)(WD)"));
			org.junit.Assume.assumeTrue("deny entry not effective", !canCreateFileIn(foldersOnly));
			m.err("score_stats", obj("out_json", foldersOnly.resolve("x.json").toString()), "BAD_PATH");
			Path deep = foldersOnly.resolve("new").resolve("deeper").resolve("x.json");
			JsonObject r = m.ok("score_stats", obj("out_json", deep.toString()));
			assertEquals(deep.toString(), r.get("out_json").getAsString());
			assertTrue(Files.readString(deep).startsWith("{"));
			m.err("score_stats", obj("out_json", noFilesBelow.resolve("a").resolve("b").resolve("x.json").toString()), "BAD_PATH");
			try (var l = Files.list(noFilesBelow)) {
				assertEquals("the probe's folders are removed again", 0, l.count());
			}
		} finally {
			icacls(foldersOnly.toString(), "/remove:d", user);
			icacls(noFilesBelow.toString(), "/remove:d", user);
		}
	}

	/**
	 * The write's temporary file has a short name of its own, and the probe tries a name as long as the
	 * target's. A long name that the folder takes is written; one too long for it is refused before the tool runs, with
	 * nothing changed and no folder left.
	 */
	@Test
	public void longNamesAreDecidedByTheProbe() throws Exception {
		McpTestCalls m = calls();
		m.ok("project_new", obj("title", "long names", "tempo", 120));
		m.ok("track_add", obj("name", "T1", "program", 0));
		m.ok("score_put_notes", obj("track", 1, "part", "melody", "notes", arr(note(0, 96, 60))));
		for (int n : new int[] { 236, 244, 250 }) {
			Path ok = m.tmp.resolve("n" + n).resolve("L".repeat(n) + ".json");
			JsonObject r = m.ok("score_stats", obj("out_json", ok.toString()));
			assertEquals(ok.toString(), r.get("out_json").getAsString());
			try (var l = Files.list(ok.getParent())) {
				assertEquals("only the file, no temporary file", 1, l.count());
			}
		}
		String before = m.ok("score_notes", obj("track", 1, "part", "melody", "from_measure", 1, "to_measure", 8)).toString();
		String snaps = m.ok("snapshot_list", obj()).toString();
		Path tooLong = m.tmp.resolve("toolong").resolve("deeper").resolve("M".repeat(252) + ".json");
		m.err("score_stats", obj("out_json", tooLong.toString()), "BAD_PATH");
		m.err("score_finalize", obj("out_json", tooLong.toString()), "BAD_PATH");
		assertEquals(before, m.ok("score_notes", obj("track", 1, "part", "melody", "from_measure", 1, "to_measure", 8)).toString());
		assertEquals("no snapshot was taken", snaps, m.ok("snapshot_list", obj()).toString());
		assertTrue("the probe's folders are removed again", Files.notExists(m.tmp.resolve("toolong")));
		assertEquals(Reply.TEMP_PREFIX.length() + 16 + Reply.TEMP_SUFFIX.length(), Reply.tempName().length());
	}

	/** A write that fails after the probe passed removes the folders it created. */
	@Test
	public void aFailedWriteRemovesTheFoldersItMade() throws Exception {
		McpTestCalls m = calls();
		m.ok("project_new", obj("title", "failed write", "tempo", 120));
		Path target = m.tmp.resolve("made").resolve("deeper").resolve("N".repeat(260) + ".json");
		JsonObject args = obj("out_json", target.toString());
		try {
			Reply.finish(m.state, new Args(args), obj("a", 1), x -> x);
			org.junit.Assert.fail("a name of 265 characters was written");
		} catch (mabibridge.engine.EngineException e) {
			assertEquals(mabibridge.engine.EngineException.IO_ERROR, e.code());
		}
		assertTrue("the folders the write made are removed", Files.notExists(m.tmp.resolve("made")));
	}

	/**
	 * In a folder where files can be created but not deleted, the probe refuses (the final rename would
	 * fail too) and leaves no file behind.
	 */
	@Test
	public void theProbeLeavesNothingWhereFilesCannotBeDeleted() throws Exception {
		String user = System.getenv("USERNAME");
		org.junit.Assume.assumeTrue("Windows ACLs", PathGuardToolsTest.WINDOWS && user != null);
		McpTestCalls m = calls();
		m.ok("project_new", obj("title", "no delete", "tempo", 120));
		Path noDelete = Files.createDirectories(m.tmp.resolve("no delete"));
		try {
			org.junit.Assume.assumeTrue(icacls(noDelete.toString(), "/deny", user + ":(OI)(IO)(DE)"));
			org.junit.Assume.assumeTrue(icacls(noDelete.toString(), "/deny", user + ":(DC)"));
			m.err("score_stats", obj("out_json", noDelete.resolve("x.json").toString()), "BAD_PATH");
			try (var l = Files.list(noDelete)) {
				assertEquals("no probe file is left", List.of(), l.toList());
			}
		} finally {
			icacls(noDelete.toString(), "/remove:d", user);
		}
	}

	/**
	 * A parent that is a file, and a read-only file with overwrite, are found before the tool runs (BAD_PATH); a
	 * folder whose path passes is written through a temporary file, so no half-written out_json is ever left.
	 */
	@Test
	public void unwritableOutJsonIsFoundBeforeTheToolRuns() throws Exception {
		McpTestCalls m = calls();
		m.ok("project_new", obj("title", "out_json write", "tempo", 120));
		m.ok("track_add", obj("name", "T1", "program", 0));
		m.ok("score_put_notes", obj("track", 1, "part", "melody", "notes", arr(note(0, 96, 60))));
		Path afile = m.tmp.resolve("afile.txt");
		Files.writeString(afile, "x");
		Path ro = m.tmp.resolve("readonly.json");
		Files.writeString(ro, "{\"keep\": 1}");
		ro.toFile().setReadOnly();
		try {
			String before = m.ok("score_notes", obj("track", 1, "part", "melody", "from_measure", 1, "to_measure", 8)).toString();
			String snaps = m.ok("snapshot_list", obj()).toString();
			for (String out : new String[] { afile.resolve("sub").resolve("x.json").toString(), afile.resolve("x.json").toString(),
					ro.toString() }) {
				m.err("score_copy_range", obj("from_measure", 1, "to_measure", 1, "dest_measure", 2, "out_json", out, "overwrite", true),
						"BAD_PATH");
				m.err("score_finalize", obj("out_json", out, "overwrite", true), "BAD_PATH");
			}
			assertEquals(before, m.ok("score_notes", obj("track", 1, "part", "melody", "from_measure", 1, "to_measure", 8)).toString());
			assertEquals("no snapshot was taken", snaps, m.ok("snapshot_list", obj()).toString());
			assertEquals("{\"keep\": 1}", Files.readString(ro));
			try (var l = Files.list(m.tmp)) {
				assertTrue("no probe or temporary file is left", l.noneMatch(p -> p.getFileName().toString().endsWith(".tmp")));
			}
			// a good path: written whole, no temporary file next to it
			Path good = m.tmp.resolve("new folder").resolve("out.json");
			JsonObject r = m.ok("score_copy_range", obj("from_measure", 1, "to_measure", 1, "dest_measure", 2, "out_json", good.toString()));
			assertEquals(good.toString(), r.get("out_json").getAsString());
			assertTrue(Files.readString(good).startsWith("{"));
			try (var l = Files.list(good.getParent())) {
				assertEquals(1, l.count());
			}
		} finally {
			ro.toFile().setWritable(true);
		}
	}
}
