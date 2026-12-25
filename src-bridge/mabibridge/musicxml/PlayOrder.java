package mabibridge.musicxml;

import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Set;
import java.util.TreeSet;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Play order of the measures of a score with repeat signs and numbered endings.
 *
 * <p>The score is cut into sections. A section starts at a {@code |:} or right after the section before it and runs to its
 * first {@code :|}; the endings that follow belong to it as long as they name passes it has not used yet. One pass counter
 * runs over the whole section, and each pass plays the endings that name it. The number of passes is the highest one the
 * endings name, or {@code times} when that is more (2 when neither says). A single ending that closes with {@code :|} is
 * skipped on one more pass (|: A [1, 2. B :| C is A B A B A C), unless {@code times} says otherwise. What the marks do not
 * settle is written to {@link #problems}: an ending without number or end, a pass that never comes, a measure that is
 * never played, a {@code |:} that another {@code |:} follows before its {@code :|}. Such a repeat inside a repeat is not
 * unrolled: the inner one is, the outer one is named there.</p>
 */
final class PlayOrder {

	/** An {@code <ending>} mark. atLeft: on the measure's left barline. */
	record Ending(boolean start, String number, String text, boolean atLeft) {}

	/** Repeat marks of one measure, all parts together. */
	static final class Marks {
		boolean forward, backward;
		int times; // stated on the :|, 0 = not stated
		final List<Ending> endings = new ArrayList<>();
	}

	/** An ending with the measures it covers and the passes that play it. */
	private static final class Bracket {
		int from, to;
		TreeSet<Integer> passes = new TreeSet<>();
	}

	private static final Pattern NUMBERS = Pattern.compile("(\\d{1,2})(?:\\s*[-\u2013]\\s*(\\d{1,2}))?");
	private static final int MAX_PROBLEMS = 8;

	/** File measures (1-based) in the order they are played. */
	final List<Integer> order = new ArrayList<>();
	/** Backward repeats that were not used. */
	final List<Integer> repeatsIgnored = new ArrayList<>();
	/** Measures inside repeats or endings that no pass plays. */
	final List<Integer> notPlayed = new ArrayList<>();
	/** Sentences for the reader of the report. */
	final List<String> problems = new ArrayList<>();
	int jumps;
	/** Set when unrolling stopped at the guard: its size, and the pass and measure it stopped at. */
	int cap, capPass, capMeasure;

	private final Marks[] ms;
	private final int n;
	private final List<Bracket> brackets = new ArrayList<>();
	private int steps;
	/** The measure whose |: cut the section off that is being played, although its own |: was not closed (0 = none). */
	private int reopenedAt;

	/**
	 * @param ms marks of measure 1..n (index 0 unused)
	 * @param unroll false: file order
	 * @param endings follow the numbered endings (false: they are ignored)
	 * @param pairedOnly use a {@code :|} only when a {@code |:} opened the section
	 */
	PlayOrder(Marks[] ms, boolean unroll, boolean endings, boolean pairedOnly) {
		this.ms = ms;
		this.n = ms.length - 1;
		if (unroll && endings) {
			readBrackets();
		}
		int s = 1;
		while (s <= n && cap == 0) {
			int j = s;
			while (j <= n && !(j > s && ms[j].forward) && !(ms[j].backward && usable(j, s, unroll, pairedOnly))) {
				j++;
			}
			if (j <= n && !(j > s && ms[j].forward)) {
				int end = sectionEnd(s, j);
				play(s, end, passes(s, j, end));
				s = end + 1;
			} else {
				reopenedAt = unroll && ms[s].forward && j <= n ? j : 0;
				play(s, j - 1, 1);
				reopenedAt = 0;
				s = j;
			}
		}
		if (problems.size() > MAX_PROBLEMS) {
			int more = problems.size() - MAX_PROBLEMS;
			problems.subList(MAX_PROBLEMS, problems.size()).clear();
			problems.add("도돌이표·괄호에서 확인할 곳이 " + more + "곳 더 있음");
		}
	}

	private boolean usable(int m, int sectionStart, boolean unroll, boolean pairedOnly) {
		if (unroll && (!pairedOnly || ms[sectionStart].forward)) {
			return true;
		}
		repeatsIgnored.add(m);
		return false;
	}

	/** Last measure of the section from s whose first :| is at back: the endings that belong to it included. */
	private int sectionEnd(int s, int back) {
		int end = back;
		Set<Integer> used = new HashSet<>(Set.of(1));
		int at = -1; // the ending that holds the :|
		for (int i = 0; i < brackets.size(); i++) {
			if (brackets.get(i).from <= back && back <= brackets.get(i).to) {
				at = i;
			}
		}
		if (at >= 0) {
			end = brackets.get(at).to;
			for (int i = at; i >= 0 && (i == at || brackets.get(i).from >= s && brackets.get(i).to + 1 == brackets.get(i + 1).from); i--) {
				used.addAll(brackets.get(i).passes);
			}
		} else {
			brackets.stream().filter(b -> b.from >= s && b.to <= back).forEach(b -> used.addAll(b.passes));
		}
		for (Bracket b : brackets) {
			if (b.from <= end) {
				continue;
			}
			boolean other = ms[b.from].forward || b.passes.stream().anyMatch(used::contains);
			for (int x = end + 1; x < b.from; x++) {
				other |= ms[x].forward || ms[x].backward;
			}
			if (other) {
				break;
			}
			end = b.to;
			used.addAll(b.passes);
		}
		return end;
	}

	private int passes(int s, int back, int end) {
		int named = 0;
		int stated = 0;
		for (int m = s; m <= end; m++) {
			stated = Math.max(stated, ms[m].backward ? ms[m].times : 0);
		}
		Bracket closing = null;
		for (Bracket b : brackets) {
			if (b.from >= s && b.to <= end) {
				named = Math.max(named, b.passes.last());
				closing = b;
			}
		}
		int total = Math.max(named, stated > 0 ? stated : 2);
		boolean only = closing != null && closing.from <= back && back <= closing.to && closing.passes.size() == closing.passes.last();
		return only && stated == 0 && !continues(closing, s) ? Math.max(total, closing.passes.last() + 1) : total;
	}

	/** Another ending of the section stands right before b. */
	private boolean continues(Bracket b, int s) {
		return brackets.stream().anyMatch(x -> x.from >= s && x.to + 1 == b.from);
	}

	private void play(int s, int end, int total) {
		int pass = 1;
		Set<Integer> played = new HashSet<>();
		int m = s;
		while (m <= end) {
			if (steps++ >= 20 * n + 100) {
				cap = 20 * n + 100;
				capPass = pass;
				capMeasure = m;
				return;
			}
			Bracket b = startingAt(m);
			if (b != null && !b.passes.contains(pass)) {
				m = b.to + 1;
				continue;
			}
			order.add(m);
			played.add(m);
			if (ms[m].backward && pass < total) {
				pass++;
				jumps++;
				m = s;
				continue;
			}
			m++;
		}
		check(s, end, pass, played);
	}

	/** Says what the section's marks ask for and the play order does not hold. */
	private void check(int s, int end, int lastPass, Set<Integer> played) {
		List<Integer> silent = new ArrayList<>();
		int stated = 0;
		boolean repeat = false;
		for (int m = s; m <= end; m++) {
			if (!played.contains(m)) {
				silent.add(m);
			}
			repeat |= ms[m].backward;
			stated = Math.max(stated, ms[m].backward ? ms[m].times : 0);
		}
		TreeSet<Integer> never = new TreeSet<>();
		boolean nested = false;
		for (Bracket b : brackets) {
			if (b.from >= s && b.from <= end) {
				never.addAll(b.passes.tailSet(lastPass, false));
				for (int m = b.from + 1; m <= b.to; m++) {
					nested |= ms[m].forward;
				}
			}
		}
		List<String> what = new ArrayList<>();
		if (nested) {
			what.add("괄호 안에서 다른 도돌이가 시작됨");
		} else if (reopenedAt > 0) {
			what.add("마디 " + s + "에서 시작한 도돌이가 닫히기 전에 마디 " + reopenedAt + "에서 다른 도돌이가 시작됨(바깥 도돌이는 펼치지 않음)");
		}
		if (!never.isEmpty()) {
			what.add("괄호에 적힌 " + never + "번째 연주가 나오지 않음");
		} else if (repeat && stated > lastPass && !brackets.isEmpty()) {
			what.add("times=" + stated + "인데 " + lastPass + "번만 연주됨");
		}
		if (!silent.isEmpty()) {
			what.add("마디 " + String.join(", ", MusicXmlReader.ranges(silent)) + "가 연주 순서에 없음");
			notPlayed.addAll(silent);
		}
		if (!what.isEmpty()) {
			problems.add("마디 " + (s == end ? s : s + "-" + end) + ": 도돌이표·괄호를 적힌 대로 펼치지 못함 — " + String.join(", ", what)
					+ ". 악보에서 순서를 확인할 것(repeats: \"ignore\"면 모든 마디를 적힌 순서로 한 번씩)");
		}
	}

	private Bracket startingAt(int m) {
		for (Bracket b : brackets) {
			if (b.from == m) {
				return b;
			}
		}
		return null;
	}

	// ---------------------------------------------------------------------- endings

	private void readBrackets() {
		for (int m = 1; m <= n; m++) {
			for (Ending e : ms[m].endings) {
				int from = e.atLeft() ? m : m + 1; // a start on the right barline opens the next measure
				if (!e.start() || from > n || startingAt(from) != null) {
					continue;
				}
				Bracket b = new Bracket();
				b.from = from;
				b.to = closedAt(from);
				Bracket prev = brackets.isEmpty() ? null : brackets.get(brackets.size() - 1);
				b.passes = numbers(e.number());
				if (b.passes.isEmpty()) {
					b.passes = numbers(e.text());
				}
				if (b.passes.isEmpty()) {
					b.passes.add(prev != null && prev.to + 1 == from ? prev.passes.last() + 1 : 1);
					problems.add("마디 " + from + "의 괄호에 번호가 없음 — " + b.passes.last() + "번 괄호로 봄");
				}
				if (b.to == 0) {
					b.to = guessEnd(from);
					if (b.to < n) {
						problems.add("마디 " + from + "의 " + b.passes + "번 괄호에 끝 표시가 없음 — 마디 " + b.to + "까지로 봄");
					}
				}
				brackets.add(b);
			}
		}
	}

	/** Measure where the ending that starts at from is closed, 0 = not closed before the next one starts. */
	private int closedAt(int from) {
		for (int x = from; x <= n; x++) {
			if (x > from && has(x, false, true)) {
				return x - 1;
			}
			if (x > from && has(x, true, true)) {
				return 0;
			}
			if (has(x, false, false)) {
				return x;
			}
			if (has(x, true, false)) {
				return 0;
			}
		}
		return 0;
	}

	/** An ending without an end mark: to its :|, else to the next ending or |:, else to the end of the piece. */
	private int guessEnd(int from) {
		for (int x = from; x <= n; x++) {
			if (x > from && (ms[x].forward || has(x, true, true))) {
				return x - 1;
			}
			if (ms[x].backward || has(x, true, false)) {
				return x;
			}
		}
		return n;
	}

	private boolean has(int m, boolean start, boolean atLeft) {
		return ms[m].endings.stream().anyMatch(e -> e.start() == start && e.atLeft() == atLeft);
	}

	/** Pass numbers in "1", "1, 2", "1-3", "1.", "1.2."; empty when there are none. */
	static TreeSet<Integer> numbers(String s) {
		TreeSet<Integer> l = new TreeSet<>();
		Matcher k = NUMBERS.matcher(s == null ? "" : s);
		while (k.find()) {
			int a = Integer.parseInt(k.group(1));
			int b = k.group(2) == null ? a : Integer.parseInt(k.group(2));
			for (int i = Math.max(1, a); i <= b; i++) {
				l.add(i);
			}
		}
		return l;
	}
}
