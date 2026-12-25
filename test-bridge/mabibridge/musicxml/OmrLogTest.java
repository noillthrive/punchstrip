package mabibridge.musicxml;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.Map;
import java.util.Set;

import org.junit.Test;

/** Audiveris log page tags: book names with spaces, Hangul, '#' and brackets; one-sheet books; console output. */
public class OmrLogTest {

	/** A book log of a 2-sheet PDF whose name has a space and Hangul (shape of a real 5.11 log). */
	static final String SPACED = String.join("\n",
			"2026-01-01 10:00:00,000 INFO [피아노 duo]                 Book.java:560  | 2 sheets in C:\\x\\피아노 duo.pdf",
			"2026-01-01 10:00:00,100 INFO []                 Book.java:2525 | Book stored as C:\\x\\피아노 duo.omr",
			"2026-01-01 10:00:00,200 INFO []                 Book.java:1929 | Book reaching PAGE on sheets:[#1#2]",
			"2026-01-01 10:00:00,300 INFO [피아노 duo#1]       StepMonitoring.java:98   | LOAD",
			"2026-01-01 10:00:01,000 INFO [피아노 duo#1]            PeakGraph.java:310  | Systems: #1[1, 2, 3, 4] #2[5, 6, 7, 8]",
			"2026-01-01 10:00:02,000 WARN [피아노 duo#1]          ClefBuilder.java:658  | Staff#2 no recognized header clef.",
			"2026-01-01 10:00:12,300 INFO [피아노 duo#1]       StepMonitoring.java:98   | PAGE",
			"2026-01-01 10:00:12,400 INFO [피아노 duo#2]       StepMonitoring.java:98   | LOAD",
			"2026-01-01 10:00:13,000 WARN [피아노 duo#2]         ScaleBuilder.java:300  | No reliable beam height found, guessed value: 23",
			"2026-01-01 10:00:14,000 WARN [피아노 duo#2]          ClefBuilder.java:658  | Staff#6 no recognized header clef.",
			"2026-01-01 10:00:20,400 INFO [피아노 duo#2]       StepMonitoring.java:98   | PAGE",
			"2026-01-01 10:01:00,000 INFO []                 Book.java:999  | Exporting sheets:[#1#2]");

	@Test
	public void bookNameWithSpaceAndHangul() {
		OmrLog l = OmrLog.parse(SPACED);
		assertTrue(l.note, l.parsed);
		assertEquals("피아노 duo", l.book);
		assertEquals(Integer.valueOf(2), l.pages);
		assertEquals(List.of(new OmrLog.ClefMiss(1, 2), new OmrLog.ClefMiss(2, 6)), l.clefMisses);
		assertEquals(Set.of(2), l.beamGuessPages);
		assertEquals(List.of(List.of(1, 2, 3, 4), List.of(5, 6, 7, 8)), l.systems.get(1));
		assertEquals(Map.of(1, 12.0, 2, 8.0), l.pageSeconds);
	}

	@Test
	public void oneSheetBookHasNoSheetNumberInItsTags() {
		String log = String.join("\n",
				"2026-01-01 10:00:00,000 INFO [a_page1]                 Book.java:560  | 1 sheet in C:\\x\\a_page1.png",
				"2026-01-01 10:00:00,200 INFO []                 Book.java:1929 | Book reaching PAGE on sheets:[#1]",
				"2026-01-01 10:00:00,300 INFO [a_page1]       StepMonitoring.java:98   | LOAD",
				"2026-01-01 10:00:01,000 INFO [a_page1]            PeakGraph.java:310  | Systems: #1[1, 2] #2[3, 4]",
				"2026-01-01 10:00:02,000 WARN [a_page1]         ScaleBuilder.java:300  | No reliable beam height found, guessed value: 9",
				"2026-01-01 10:00:03,000 WARN [a_page1]          ClefBuilder.java:658  | Staff#3 no recognized header clef.",
				"2026-01-01 10:00:09,500 INFO [a_page1]       StepMonitoring.java:98   | PAGE");
		OmrLog l = OmrLog.parse(log);
		assertTrue(l.note, l.parsed);
		assertEquals(List.of(new OmrLog.ClefMiss(1, 3)), l.clefMisses);
		assertEquals(Set.of(1), l.beamGuessPages);
		assertEquals(2, l.systems.get(1).size());
		assertEquals(9.5, l.pageSeconds.get(1), 0.001);
	}

	@Test
	public void namesWithHashAndBracketsAndConsoleOutput() {
		String log = String.join("\n",
				"2026-01-01 10:00:00,000 INFO [my #2 [draft]]                 Book.java:560  | 3 sheets in x.pdf",
				"2026-01-01 10:00:01,000 WARN [my #2 [draft]#3]          ClefBuilder.java:658  | Staff#4 no recognized header clef.");
		OmrLog l = OmrLog.parse(log);
		assertTrue(l.note, l.parsed);
		assertEquals("my #2 [draft]", l.book);
		assertEquals(List.of(new OmrLog.ClefMiss(3, 4)), l.clefMisses);
		// console format (stdout.log): no timestamp, "Class line" instead of "Class.java:line"
		String console = String.join("\n", "INFO  []                      Main 259  | Running in batch mode",
				"WARN  [피아노 duo#10]               ClefBuilder 658  | Staff#6 no recognized header clef.",
				"WARN  [피아노 duo#11]              ScaleBuilder 300  | No reliable beam height found, guessed value: 23");
		OmrLog c = OmrLog.parse(console);
		assertTrue(c.note, c.parsed);
		assertEquals(List.of(new OmrLog.ClefMiss(10, 6)), c.clefMisses);
		assertEquals(Set.of(11), c.beamGuessPages);
		assertTrue(c.pageSeconds.isEmpty());
	}

	/** A book name that itself ends in "#digits": its book-level lines are not sheet lines. */
	@Test
	public void bookNameEndingInHashDigitsIsNotASheetNumber() {
		String b = "피아노 [duo] #1";
		String log = String.join("\n",
				"2026-01-01 10:00:00,000 INFO [" + b + "]                 Book.java:560  | 23 sheets in C:\\x\\" + b + ".pdf",
				"2026-01-01 10:00:00,100 INFO [" + b + "#1]       StepMonitoring.java:98   | LOAD",
				"2026-01-01 10:00:01,000 WARN [" + b + "#1]          ClefBuilder.java:658  | Staff#2 no recognized header clef.",
				"2026-01-01 10:00:13,600 INFO [" + b + "#1]       StepMonitoring.java:98   | PAGE",
				"2026-01-01 10:00:13,700 INFO [" + b + "#10]       StepMonitoring.java:98   | LOAD",
				"2026-01-01 10:00:15,000 WARN [" + b + "#10]          ClefBuilder.java:658  | Staff#6 no recognized header clef.",
				"2026-01-01 10:00:26,800 INFO [" + b + "#10]       StepMonitoring.java:98   | PAGE",
				"2026-01-01 10:00:27,400 INFO [" + b + "]                 Book.java:999  | Exporting sheets:[#1#10]");
		OmrLog l = OmrLog.parse(log);
		assertTrue(l.note, l.parsed);
		assertEquals(b, l.book);
		assertEquals(Map.of(1, 13.5, 10, 13.1), l.pageSeconds);
		assertEquals(List.of(new OmrLog.ClefMiss(1, 2), new OmrLog.ClefMiss(10, 6)), l.clefMisses);
		// one image named "... #3": its only sheet is page 1, not page 3
		String one = "쪽 그림 [a] #3";
		String img = String.join("\n",
				"2026-01-01 10:00:00,000 INFO [" + one + "]                 Book.java:560  | 1 sheet in C:\\x\\" + one + ".png",
				"2026-01-01 10:00:02,000 WARN [" + one + "]          ClefBuilder.java:658  | Staff#1 no recognized header clef.",
				"2026-01-01 10:00:15,477 INFO [" + one + "]       StepMonitoring.java:98   | PAGE");
		OmrLog i = OmrLog.parse(img);
		assertTrue(i.note, i.parsed);
		assertEquals(Map.of(1, 15.477), i.pageSeconds);
		assertEquals(List.of(new OmrLog.ClefMiss(1, 1)), i.clefMisses);
		// the book's own tag with an unknown page count is book level, never sheet 3
		assertNull(OmrLog.sheetOf(one, one, null));
		assertEquals(Integer.valueOf(3), OmrLog.sheetOf(one + "#3", one, 5));
	}

	@Test
	public void unattributableLinesAreReportedNotCountedAsZero() throws Exception {
		// a multi-sheet book whose clef lines carry only the book tag: the page is unknown
		String log = String.join("\n",
				"2026-01-01 10:00:00,000 INFO [score]                 Book.java:560  | 3 sheets in x.pdf",
				"2026-01-01 10:00:01,000 WARN [score]          ClefBuilder.java:658  | Staff#1 no recognized header clef.",
				"2026-01-01 10:00:02,000 WARN [score]         ScaleBuilder.java:300  | No reliable beam height found, guessed value: 9");
		OmrLog l = OmrLog.parse(log);
		assertFalse(l.parsed);
		assertTrue(l.note, l.note.contains("2개") && l.note.contains("모름"));
		assertTrue(l.clefMisses.isEmpty());
		OmrLog empty = OmrLog.parse("");
		assertFalse(empty.parsed);
		OmrLog junk = OmrLog.parse("hello\nworld");
		assertFalse(junk.parsed);
		// the log file name gives the book when the log has no "sheets in" line (one-sheet input)
		Path dir = Files.createTempDirectory(Path.of(System.getProperty("java.io.tmpdir")), "omrlog-");
		Path f = dir.resolve("b page 6-20260101T1000.log");
		Files.writeString(f, "2026-01-01 10:00:01,000 WARN [b page 6]          ClefBuilder.java:658  | Staff#2 no recognized header "
				+ "clef.\n", StandardCharsets.UTF_8);
		OmrLog named = OmrLog.read(f);
		assertEquals("b page 6", named.book);
		assertNull(named.pages);
		assertFalse("pages unknown: a bare tag is not attributed", named.parsed);
	}
}
