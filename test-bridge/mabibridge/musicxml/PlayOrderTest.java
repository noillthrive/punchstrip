package mabibridge.musicxml;

import static mabibridge.musicxml.Mx.*;
import static mabibridge.musicxml.MusicXmlReaderTest.NOTATION;
import static mabibridge.musicxml.MusicXmlReaderTest.OMR;
import static mabibridge.musicxml.MusicXmlReaderTest.load;
import static mabibridge.musicxml.MusicXmlReaderTest.opts;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.TreeSet;

import org.junit.Test;

import mabibridge.midi.Note;

/**
 * Repeats and numbered endings. Scores are written as a line of marks: a letter is a measure (its number in the file is its
 * place in the line), {@code |:} and {@code [1,2} stand before the measure they open, {@code ]} and {@code :|} (or
 * {@code :|3} with times) after the measure they close.
 */
public class PlayOrderTest {

	static String xml(String software, String line) {
		List<String> ms = new ArrayList<>();
		String left = "";
		String body = null;
		String right = "";
		for (String t : (line + " .").split(" ")) {
			boolean opens = t.startsWith("|:") || t.startsWith("[") || t.matches("[a-z.]");
			if (opens && body != null) {
				ms.add(measure(ms.size() + 1, ms.isEmpty() ? attrs(1, 0, "1/4", null, "G2") : "", left, body, right));
				left = "";
				body = null;
				right = "";
			}
			if (t.equals("|:")) {
				left += barline("left", "<repeat direction=\"forward\"/>");
			} else if (t.startsWith("[")) {
				left += barline("left", "<ending number=\"" + t.substring(1) + "\" type=\"start\"/>");
			} else if (t.equals("]")) {
				right += barline("right", "<ending number=\"0\" type=\"stop\"/>".replace("0", lastNumber(left)));
			} else if (t.startsWith(":|")) {
				right += barline("right", "<repeat direction=\"backward\"" + (t.length() > 2 ? " times=\"" + t.substring(2) + "\"" : "")
						+ "/>");
			} else if (!t.equals(".")) {
				body = n("C4", 1);
			}
		}
		return score(software, part("P1", "Flute", ms.toArray(new String[0])));
	}

	private static String lastNumber(String left) {
		int i = left.lastIndexOf("number=\"");
		return i < 0 ? "1" : left.substring(i + 8, left.indexOf('"', i + 8));
	}

	/** Letters of the measures in the order they are played. */
	static String played(MusicXmlReaderTest.Loaded l, String line) {
		String letters = line.replaceAll("[^a-z]", "");
		StringBuilder b = new StringBuilder();
		for (Object r : (List<?>) ((Map<?, ?>) l.report().get("measures")).get("order")) {
			String[] p = r.toString().split("-");
			for (int m = Integer.parseInt(p[0]); m <= Integer.parseInt(p[p.length - 1]); m++) {
				b.append(letters.charAt(m - 1));
			}
		}
		assertEquals("one note per played measure", b.length(), l.ref().notes(1, 1, l.ref().measureCount()).stream()
				.mapToInt(Note::channel).count());
		return b.toString();
	}

	private static void check(String line, String expected) {
		MusicXmlReaderTest.Loaded l = load(xml(NOTATION, line));
		assertEquals(line, expected, played(l, line));
		assertEquals(line, "[]", l.report().get("warnings").toString());
	}

	/** Expected order and a piece of the warning: what the reader took, and that it says so. */
	private static MusicXmlReaderTest.Loaded reported(String line, String expected, String warning) {
		MusicXmlReaderTest.Loaded l = load(xml(NOTATION, line));
		assertEquals(line, expected, played(l, line));
		String w = l.report().get("warnings").toString();
		assertTrue(line + " " + w, w.contains(warning));
		return l;
	}

	@Test
	public void threeAndMorePasses() {
		check("|: a [1 b ] :| [2 c ] :| [3 d ] e", "abacade");
		check("|: a [1,2 b ] :| [3 c ] d", "abab" + "acd");
		check("|: a [1,2 b ] :|3 [3 c ] d", "ababacd");
		check("|: a [1,3 b ] :| [2,4 c ] :| d", "abacabacd");
		check("|: a [1-3 b ] :| [4 c ] d", "abababacd");
		check("|: a b :|3 c", "abababc");
		check("|: a [1 b ] :|2 [2 c ] :|3 [3 d ] e", "abacade");
	}

	@Test
	public void theNextSectionStartsAfterTheLastEnding() {
		check("|: a [1 b ] :| [2 c ] d e :| f", "abacdedef");
		check("|: a [1 b ] :| [2 c ] [1 d ] :| [2 e ] f", "abacdef");
		check("|: a [1 b ] :| c d :| e", "abacdcde");
		check("|: a :| [1 b ] :| [2 c ] d", "aabcd");
	}

	@Test
	public void oneEndingIsSkippedOnTheLastPass() {
		check("|: a [1 b ] :| c", "abac");
		check("|: a [1,2 b ] :| c", "ababac");
		check("|: a [1,2 b ] :|2 c", "ababc");
	}

	@Test
	public void whatWasRightBeforeStaysRight() {
		check("|: a b :| c", "ababc");
		check("a b :| c d :| e", "ababcdcde");
		check("a |: b [1 c ] :| [2 d ] |: e :| f", "abcbdeef");
		check("|: a [1 b ] [2 c ] d :| e", "abdacde"); // endings in the middle of a repeat
		check("|: a [1 b c ] :| [2 d e ] f", "abcadef");
		check("|: a [1 b ] :| c [2 d ] e", "abacde"); // the second bracket starts a bar late
		check("|: a :| |: b :| c", "aabbc");
		// OMR auto: endings ignored, only a :| with its own |: is used
		String line = "a b :| |: c [1 d ] :| [2 e ] f :| g";
		assertEquals("abcdcdefg", played(load(xml(OMR, line)), line));
		assertEquals("abcdefg", played(load(xml(OMR, line), opts("auto", "ignore"), null), line));
	}

	@Test
	public void numbersWrittenInOtherWays() {
		check("|: a [1. b ] :| [2. c ] d", "abacd");
		check("|: a [1.2. b ] :| [3. c ] d", "ababacd");
		check("|: a :| [2 b ] c", "aabc"); // no bracket drawn over the first ending
	}

	/** Where an ending's marks stand: a barline without location, and a start on the barline before the ending. */
	@Test
	public void placesOfTheEndingMarks() {
		String line = "|: a [1 b ] :| [2 c ] d";
		assertEquals("abacd", played(load(xml(NOTATION, line).replace(" location=\"left\"", "").replace(" location=\"right\"", "")), line));
		String start = barline("left", "<ending number=\"2\" type=\"start\"/>");
		String moved = xml(NOTATION, line).replace(start, "");
		int b = moved.indexOf("</measure>", moved.indexOf("<measure number=\"2\""));
		assertEquals("abacd", played(load(moved.substring(0, b) + start.replace("left", "right") + moved.substring(b)), line));
	}

	@Test
	public void whatTheMarksDoNotSettleIsReported() {
		reported("|: a [1 b :| [2 c d", "abacd", "끝 표시가 없음");
		reported("|: a [ b ] :| [ c ] d", "abacd", "번호가 없음");
		MusicXmlReaderTest.Loaded gap = reported("|: a [1 b ] :| [3 c ] d", "abad", "[3]번째 연주가 나오지 않음");
		assertEquals(List.of("3"), ((Map<?, ?>) gap.report().get("repeats")).get("not_played"));
		reported("[1 a ] [2 b ] c", "ac", "마디 2가 연주 순서에 없음"); // the second time comes with a da capo
		reported("|: a [1 b ] :|5 [2 c ] d", "abacd", "times=5인데 2번만");
		reported("|: a [1 b |: c :| d ] :| [2 e ] f", "abccdef", "괄호 안에서 다른 도돌이가 시작됨");
		String w = load(xml(OMR, "|: a [1 b ] :| [3 c ] d")).report().get("warnings").toString();
		assertEquals("[]", w); // endings are not read in OMR files
	}

	/** A second |: while a repeat is open: the outer repeat is not unrolled, and the report names both measures. */
	@Test
	public void aRepeatInsideAnOpenRepeatIsReported() {
		String at12 = "마디 1에서 시작한 도돌이가 닫히기 전에 마디 2에서 다른 도돌이가 시작됨";
		reported("|: a |: b :| c :| d", "abbccd", at12);
		reported("|: a |: b :| c", "abbc", at12); // the outer one is never closed
		reported("|: a |: b |: c :| d :| e :| f", "abccddeef", "마디 2에서 시작한 도돌이가 닫히기 전에 마디 3에서");
		reported("|: a |: b [1 c ] :| [2 d ] e :| f", "abcbdeef", at12);
		reported("|: a [1 b ] [2 c ] |: d :| e :| f", "abddeef", "마디 4에서 다른 도돌이가 시작됨");
		reported("|: a [1 |: b :| c ] :| [2 d ] e", "abde", at12);
		// OMR files: only marks that pair are used, the outer pair is reported just the same
		String line = "|: a |: b :| c :| d";
		MusicXmlReaderTest.Loaded omr = load(xml(OMR, line));
		assertEquals("abbcd", played(omr, line));
		assertTrue(omr.report().get("warnings").toString().contains(at12));
		assertEquals("[]", load(xml(OMR, line), opts("auto", "ignore"), null).report().get("warnings").toString());
	}

	/** Every row of up to five measures with |: and :| anywhere: the plain order without a warning, or a warning for each |: inside. */
	@Test
	public void everyRowOfRepeatMarksIsPlayedOrReported() {
		int nested = 0;
		for (int n = 1; n <= 5; n++) {
			for (int bits = 0; bits < 1 << 2 * n; bits++) {
				StringBuilder line = new StringBuilder();
				StringBuilder expected = new StringBuilder();
				List<String> inside = new ArrayList<>();
				int start = 0; // where a :| goes back to
				boolean open = false;
				for (int i = 0; i < n; i++) {
					String bar = String.valueOf((char) ('a' + i));
					boolean forward = (bits >> 2 * i & 1) == 1;
					boolean backward = (bits >> 2 * i + 1 & 1) == 1;
					line.append(forward ? "|: " : "").append(bar).append(backward ? " :| " : " ");
					expected.append(bar);
					if (forward) {
						if (open) {
							inside.add("마디 " + (start + 1) + "에서 시작한 도돌이가 닫히기 전에 마디 " + (i + 1) + "에서");
						}
						start = i;
						open = true;
					}
					if (backward) {
						expected.append("abcde", start, i + 1);
						start = i + 1;
						open = false;
					}
				}
				MusicXmlReaderTest.Loaded l = load(xml(NOTATION, line.toString().trim()));
				assertEquals(line.toString(), expected.toString(), played(l, line.toString()));
				List<?> w = (List<?>) l.report().get("warnings");
				assertEquals(line + " " + w, inside.size(), w.size());
				for (String s : inside) {
					assertTrue(line + " " + w, w.toString().contains(s));
				}
				nested += inside.isEmpty() ? 0 : 1;
			}
		}
		assertTrue(nested + " rows with a repeat inside a repeat", nested > 300);
	}

	/** Every way to share 2 to 4 passes among endings, with and without :| on the last one, before each kind of section. */
	@Test
	public void everyShareOfPassesPlaysEachEndingOnItsPasses() {
		int seen = 0;
		for (int total = 2; total <= 4; total++) {
			for (List<TreeSet<Integer>> share : shares(total)) {
				for (String after : new String[] { "", " z", " y z :|", " |: y z :|", " |: x [1 y ] :| [2 z ]", " x [1 y ] :| [2 z ]" }) {
					for (boolean closed : new boolean[] { true, false }) {
						StringBuilder line = new StringBuilder("|: a b");
						StringBuilder expected = new StringBuilder();
						for (int k = 0; k < share.size(); k++) {
							String nums = share.get(k).toString().replaceAll("[\\[\\] ]", "");
							boolean back = share.get(k).first() < total || closed;
							line.append(" [").append(nums).append(' ').append((char) ('c' + k)).append(" ]").append(back ? " :|" : "");
						}
						for (int pass = 1; pass <= total; pass++) {
							expected.append("ab");
							for (int k = 0; k < share.size(); k++) {
								expected.append(share.get(k).contains(pass) ? String.valueOf((char) ('c' + k)) : "");
							}
						}
						String tail = after.contains("[") ? "xyxz" : after.contains(":|") ? "yzyz" : after.trim();
						check(line + after, expected + tail);
						seen++;
					}
				}
			}
		}
		assertEquals((1 + 4 + 14) * 6 * 2, seen);
	}

	/** Partitions of 1..total into two or more endings, in the order of their first pass. */
	private static List<List<TreeSet<Integer>>> shares(int total) {
		List<List<TreeSet<Integer>>> l = new ArrayList<>(List.of(List.of()));
		for (int p = 1; p <= total; p++) {
			List<List<TreeSet<Integer>>> next = new ArrayList<>();
			for (List<TreeSet<Integer>> s : l) {
				for (int k = 0; k <= s.size(); k++) {
					List<TreeSet<Integer>> c = new ArrayList<>();
					s.forEach(x -> c.add(new TreeSet<>(x)));
					if (k == s.size()) {
						c.add(new TreeSet<>());
					}
					c.get(k).add(p);
					next.add(c);
				}
			}
			l = next;
		}
		l.removeIf(s -> s.size() < 2);
		return l;
	}
}
