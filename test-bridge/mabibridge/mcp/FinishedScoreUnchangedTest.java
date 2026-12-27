package mabibridge.mcp;

import static mabibridge.mcp.McpTestCalls.arr;
import static mabibridge.mcp.McpTestCalls.note;
import static mabibridge.mcp.McpTestCalls.obj;
import static org.junit.Assert.assertArrayEquals;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;

import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Set;
import java.util.TreeSet;
import java.util.function.IntFunction;

import org.junit.Before;
import org.junit.Test;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;

/**
 * A finished score is refused a change exactly when the change is one of what score_finalize made. "Unchanged" is written
 * down here a second time, from the notes an agent reads, and every writing tool is held against it in both directions:
 * what passes left the signature and the common end as they were, and what is refused would have changed them. That holds
 * after any number of writes, so the calls are also made on what earlier calls left behind.
 */
public class FinishedScoreUnchangedTest {

	/** program: the instrument where it counts, under a sounding note of the signature; else 0. */
	private record Note(long tick, long len, int pitch, int vel, int program) {
		long end() {
			return tick + len;
		}
	}

	private record Call(String tool, JsonObject args) {}

	/** Ends of the fixtures: the lead's last note, one bar later when a signature bar stands before it. */
	private static final int LAST = 20 * 384;
	/** The signature sounds for 8 units of 24 ticks at tempo 120. */
	private static final int SIGNATURE = 192;
	private static final int PAD = 6;

	private McpTestCalls m;
	private boolean signed;

	@Before
	public void setUp() throws Exception {
		m = new McpTestCalls("unchanged", false);
	}

	/** Three tracks of one instrument; track 2 and 3 end with the lead when {@code together}. */
	private void finished(boolean together, JsonObject finalize) {
		finished(together, together, finalize);
	}

	private void finished(boolean second, boolean third, JsonObject finalize) {
		m.ok("project_new", obj("title", "t", "tempo", 120));
		for (String n : new String[] { "lead", "second", "third" }) {
			m.ok("track_add", obj("name", n, "program", 0));
		}
		m.put(1, "melody", note(0, 96, 60, 12), note(384, 90, 62, 12), note(1536, 48, 64, 11), note(LAST - 96, 96, 65, 12));
		m.put(1, "chord1", note(0, 96, 52, 9));
		m.put(2, "melody", note(0, 96, 67, 12), note(768, 96, 65, 10));
		m.put(3, "melody", note(384, 48, 48, 12), note(768, 96, 50, 9));
		if (second) {
			m.put(2, "melody", note(LAST - 48, 48, 67, 12));
		}
		if (third) {
			m.put(3, "melody", note(LAST - 192, 192, 48, 12));
		}
		m.ok("score_finalize", finalize);
		signed = !finalize.has("signature");
	}

	private List<List<Note>> read() {
		List<List<Note>> l = new ArrayList<>();
		JsonArray tracks = m.ok("track_list", obj()).getAsJsonArray("tracks");
		for (int t = 1; t <= tracks.size(); t++) {
			int program = tracks.get(t - 1).getAsJsonObject().get("program").getAsInt();
			List<Note> notes = new ArrayList<>();
			for (String part : new String[] { "melody", "chord1", "chord2" }) {
				for (JsonElement e : m.ok("score_notes", obj("track", t, "part", part, "from_measure", 1, "to_measure", 60, "max", 2000)).getAsJsonArray("notes")) {
					JsonObject o = e.getAsJsonObject();
					boolean counts = signed && o.get("tick").getAsLong() < SIGNATURE && o.get("vel").getAsInt() > 0;
					notes.add(new Note(o.get("tick").getAsLong(), o.get("len").getAsLong(), o.get("pitch").getAsInt(), o.get("vel").getAsInt(),
							counts ? program : 0));
				}
			}
			l.add(notes);
		}
		return l;
	}

	private static long end(List<Note> l) {
		return l.stream().mapToLong(Note::end).max().orElse(0);
	}

	private static long end(List<List<Note>> all, boolean score) {
		return all.stream().mapToLong(FinishedScoreUnchangedTest::end).max().orElse(0);
	}

	private static boolean sameCounts(List<Note> now, List<List<Note>> sources) {
		Set<Note> all = new java.util.HashSet<>();
		sources.forEach(all::addAll);
		if (!new java.util.HashSet<>(now).equals(all)) {
			return false;
		}
		for (Note n : all) {
			int least = sources.stream().mapToInt(s -> Collections.frequency(s, n)).max().orElse(0);
			int most = sources.stream().mapToInt(s -> Collections.frequency(s, n)).sum();
			int c = Collections.frequency(now, n);
			if (c < least || c > most) {
				return false;
			}
		}
		return true;
	}

	/** End padding by itself: silent, 6 to 11 ticks long, the last of its track. Nothing else of the score is asked. */
	private static boolean pad(Note n, List<Note> track) {
		return n.vel() == 0 && n.len() >= PAD && n.len() < 2 * PAD && n.end() == end(track);
	}

	/** What a change did to the signature, the padding or the common end, or null. {@code origin}: new track number to the old ones. */
	private String changed(List<List<Note>> was, List<List<Note>> now, IntFunction<List<Integer>> origin) {
		if (signed) {
			for (int t = 1; t <= now.size(); t++) {
				List<Note> bar = now.get(t - 1).stream().filter(n -> n.tick() < SIGNATURE).toList();
				List<List<Note>> old = origin.apply(t).stream().map(o -> was.get(o - 1).stream().filter(n -> n.tick() < SIGNATURE).toList()).toList();
				if (old.isEmpty()) {
					if (!bar.isEmpty() && bar.size() != 4) {
						return "track " + t + " is new and brings " + bar;
					}
				} else if (!sameCounts(bar, old)) {
					return "track " + t + " signature " + old + " -> " + bar;
				}
			}
		}
		for (int t = 1; t <= now.size(); t++) {
			List<Integer> old = origin.apply(t);
			if (old.size() == 1) {
				List<Note> before = was.get(old.get(0) - 1);
				for (Note n : before) {
					if (pad(n, before) && Collections.frequency(now.get(t - 1), n) < Collections.frequency(before, n)) {
						return "track " + t + " lost its padding " + n;
					}
				}
			}
		}
		long end = end(was, true);
		if (!signed && was.stream().noneMatch(l -> l.stream().anyMatch(n -> pad(n, l) && n.end() == end))) {
			return null; // a merge may take in the only padding; what is left is a score that never needed any
		}
		if (was.stream().filter(l -> end - end(l) <= PAD).count() < 2) {
			return null; // no common end
		}
		if (end(now, true) != end) {
			return "score end " + end + " -> " + end(now, true);
		}
		for (int t = 1; t <= now.size(); t++) {
			List<Integer> old = origin.apply(t);
			if (old.stream().anyMatch(o -> end - end(was.get(o - 1)) <= PAD) && end - end(now.get(t - 1)) > PAD) {
				return "track " + t + " ends at " + end(now.get(t - 1));
			}
		}
		return null;
	}

	private static JsonObject spec(Note n, int vel) {
		return note(n.tick(), (int) n.len(), n.pitch(), vel);
	}

	private void put(List<Call> l, int track, String part, JsonObject n) {
		for (String mode : new String[] { "strict", "merge" }) {
			l.add(new Call("score_put_notes", obj("track", track, "part", part, "mode", mode, "notes", arr(n))));
		}
	}

	/** For every writing tool calls near the signature, near the end and in between. */
	private List<Call> calls(List<List<Note>> s) {
		List<Call> l = new ArrayList<>();
		long end = end(s, true);
		int lastBar = (int) ((end - 1) / 384) + 1;
		Note first = s.get(s.size() > 1 ? 1 : 0).get(0);
		for (int t = 1; t <= s.size(); t++) {
			Note last = s.get(t - 1).stream().max(java.util.Comparator.comparingLong(Note::end)).orElseThrow();
			for (String part : new String[] { "melody", "chord1", "chord2" }) {
				for (int v : new int[] { 0, 1, 12 }) {
					put(l, t, part, spec(last, v)); // the pad made audible, doubled, or written again as it was
					put(l, t, part, note(first.tick(), (int) first.len(), first.pitch(), v)); // the signature's first note, once more
				}
				put(l, t, part, note(end - 96, 96, 72, 12));
				put(l, t, part, note(end - 48, 96, 72, 12));
				put(l, t, part, note(3000, 96, 72, 12));
				put(l, t, part, note(96, 96, 72, 0));
				l.add(new Call("score_delete_notes", obj("track", t, "part", part, "ticks", arr(last.tick()))));
				l.add(new Call("score_delete_notes", obj("track", t, "part", part, "ticks", arr(first.tick()))));
				l.add(new Call("score_delete_notes", obj("track", t, "part", part, "from_measure", 2, "to_measure", 4)));
				l.add(new Call("score_delete_notes", obj("track", t, "part", part, "from_measure", lastBar, "to_measure", lastBar)));
				l.add(allButTheEnd(t, part, lastBar));
				l.add(new Call("score_replace_range", obj("track", t, "from_measure", lastBar, "to_measure", lastBar, "parts",
						obj(part, arr(note(end - 96, 96, 60))))));
				l.add(new Call("score_replace_range", obj("track", t, "from_measure", lastBar, "to_measure", lastBar, "parts", obj(part, arr()))));
				l.add(new Call("score_replace_range", obj("track", t, "from_measure", 3, "to_measure", 3, "parts", obj(part, arr(note(768, 96, 60))))));
				l.add(new Call("score_replace_range", obj("track", t, "from_measure", 1, "to_measure", 1, "parts", obj(part, arr(note(288, 48, 60))))));
			}
			String pos = pos(last.tick());
			for (JsonObject set : new JsonObject[] { obj("vel", 12), obj("vel", 0), obj("len", 48), obj("len", 192), obj("pitch", 70) }) {
				l.add(new Call("score_edit_notes", obj("track", t, "part", "melody", "edits", arr(obj("pos", pos, "set", set)))));
				l.add(new Call("score_edit_notes", obj("track", t, "part", "melody", "edits", arr(obj("pos", pos(first.tick()), "set", set)))));
			}
			for (int from : new int[] { 1, 2, lastBar }) {
				l.add(new Call("score_transform", obj("track", t, "op", "velocity_offset", "params", obj("delta", -1), "from_measure", from)));
				l.add(new Call("score_transform", obj("track", t, "op", "length_scale", "params", obj("ratio", 0.5), "from_measure", from)));
				l.add(new Call("score_transform", obj("track", t, "op", "drop_below_vel", "params", obj("v", 0), "from_measure", from)));
				l.add(new Call("score_transform", obj("track", t, "op", "length_grid", "params", obj("ticks", 24), "from_measure", from)));
			}
			for (JsonObject set : new JsonObject[] { obj("program", 21), obj("program", 0), obj("song_program", 100), obj("panpot", 30, "name", "n") }) {
				set.addProperty("track", t);
				l.add(new Call("track_set", set));
			}
			l.add(new Call("score_transform", obj("track", t, "op", "length_scale", "params", obj("ratio", 0.5), "from_measure", 2, "to_measure", lastBar - 1)));
			l.add(new Call("score_swap_parts", obj("track", t, "a", "melody", "b", "chord1")));
			l.add(new Call("score_swap_parts", obj("track", t, "a", "chord1", "b", "chord2")));
			l.add(new Call("score_close_gaps", obj("track", t, "dry_run", false, "skip_parts_that_grow", false)));
			l.add(new Call("score_close_gaps", obj("track", t, "dry_run", false, "max_gap_ticks", 96)));
			l.add(new Call("score_pack_parts", obj("track", t, "dry_run", false, "rank", "Practice")));
			for (String mode : new String[] { "replace", "merge" }) {
				for (int[] c : new int[][] { { 3, 1 }, { 3, 10 }, { 3, lastBar }, { lastBar, 10 }, { 1, 2 }, { lastBar, lastBar + 2 } }) {
					l.add(new Call("score_copy_range", obj("from_measure", c[0], "to_measure", c[0], "dest_measure", c[1], "tracks", arr(t), "mode", mode)));
				}
			}
		}
		List<JsonArray> merges = s.size() == 3 ? List.of(arr(1, 2), arr(2, 3), arr(3, 1), arr(1, 2, 3)) : s.size() == 2 ? List.of(arr(1, 2), arr(2, 1)) : List.of();
		for (JsonArray tracks : merges) {
			for (String how : new String[] { "by_voice", "keep_parts" }) {
				l.add(new Call("score_merge_tracks", obj("tracks", tracks, "strategy", how)));
				l.add(new Call("score_merge_tracks", obj("tracks", tracks, "strategy", how, "max_len_ticks", 60)));
				l.add(new Call("score_merge_tracks", obj("tracks", tracks, "strategy", how, "keep_sources", true)));
			}
		}
		if (!merges.isEmpty()) {
			l.add(new Call("score_merge_tracks", obj("tracks", arr(1, 2), "strategy", "priority", "order", arr(arr(1, "melody")))));
			l.add(new Call("score_merge_tracks", obj("tracks", arr(1, 2), "strategy", "priority", "order", arr(arr(2, "melody")))));
			l.add(new Call("score_merge_tracks", obj("tracks", arr(1, 2), "strategy", "priority", "order", arr(arr(1, "melody")), "max_len_ticks", 60)));
		}
		String mine = m.ok("score_mml", obj("track", s.size() > 1 ? 2 : 1)).get("mml").getAsString();
		int bars = (int) (end / 384);
		for (String mml : new String[] { mine, mine.replaceFirst("^MML@([^,]*),[^,]*,", "MML@$1,c4,"), "MML@r1r1cdef,,;", "MML@cdef,,;",
				"MML@" + "r1".repeat(bars + 1) + "c,,;", "MML@" + "r1".repeat(bars - 1) + "c1,,;", "MML@t140r1t120r1c,,;" }) {
			l.add(new Call("track_import_mml", obj("mml", mml, "program", 0)));
		}
		l.add(new Call("project_set_tempos", obj("tempos", arr(obj("tick", 0, "bpm", 90), obj("tick", 1536, "bpm", 140)))));
		return l;
	}

	/** Everything after the signature and before the last bar: a padded track then has nothing but its padding. */
	private Call allButTheEnd(int track, String part, int lastBar) {
		return new Call("score_delete_notes", obj("track", track, "part", part, "from_measure", signed ? 2 : 1, "to_measure", lastBar - 1));
	}

	private static String pos(long tick) {
		return (tick / 384 + 1) + ":" + (tick % 384 / 96 + 1) + ":" + tick % 96;
	}

	/** New track numbers to old ones for a call on {@code n} tracks. */
	private static IntFunction<List<Integer>> origin(Call c, int n) {
		if (!c.tool().equals("score_merge_tracks")) {
			return t -> t <= n ? List.of(t) : List.of();
		}
		List<Integer> from = new ArrayList<>();
		c.args().getAsJsonArray("tracks").forEach(e -> from.add(e.getAsInt()));
		boolean keep = c.args().has("keep_sources");
		List<List<Integer>> now = new ArrayList<>();
		for (int t = 1; t <= n; t++) {
			if (t == from.get(0)) {
				now.add(from);
			} else if (keep || !from.contains(t)) {
				now.add(List.of(t));
			}
		}
		return t -> now.get(t - 1);
	}

	private final Set<String> passed = new TreeSet<>();
	private final Set<String> refused = new TreeSet<>();
	private final List<String> wrong = new ArrayList<>();

	private int snapshot() {
		return m.ok("snapshot", obj()).get("id").getAsInt();
	}

	/** One call on the notes {@code was}: null when it is refused, else the notes after it. {@code path}: the writes before it. */
	private List<List<Note>> step(String path, Call c, List<List<Note>> was) {
		byte[] state = m.state.project().state();
		Object[] r = m.call(c.tool(), c.args());
		if (!(Boolean) r[0]) {
			List<List<Note>> now = read();
			String what = changed(was, now, origin(c, was.size()));
			if (what != null) {
				wrong.add("passed: " + path + c + ": " + what);
			}
			passed.add(c.tool());
			return now;
		}
		assertArrayEquals(path + c, state, m.state.project().state());
		if (((JsonObject) r[1]).get("error").getAsString().equals("FINALIZED")) {
			refused.add(c.tool());
			int before = snapshot();
			JsonObject a = c.args().deepCopy();
			a.addProperty("change_finalized", true);
			Object[] on = m.call(c.tool(), a);
			boolean stopped = (Boolean) on[0]; // something else is wrong with the call, say an overlap
			assertFalse(c + " on purpose: " + on[1], stopped && ((JsonObject) on[1]).get("error").getAsString().equals("FINALIZED"));
			boolean nothing = java.util.Arrays.equals(state, m.state.project().state()); // an edit that names a note and leaves it as it is
			if (!stopped && !nothing && changed(was, read(), origin(c, was.size())) == null) {
				wrong.add("refused without a reason: " + path + c + ": " + r[1]);
			}
			m.ok("restore", obj("id", before));
		}
		return null;
	}

	/** Every call of {@link #calls}, each on the score as it is now. */
	private void everyCallFromHere(String path) {
		int start = snapshot();
		List<List<Note>> was = read();
		for (Call c : calls(was)) {
			if (step(path, c, was) != null) {
				m.ok("restore", obj("id", start));
			}
		}
	}

	private void nothingWrong() {
		assertEquals(wrong.size() + " of them", "", String.join("\n", wrong.subList(0, Math.min(40, wrong.size()))));
	}

	private void everyCall(boolean together, JsonObject finalize) {
		finished(together, finalize);
		everyCallFromHere("");
		nothingWrong();
		assertEquals("every writing tool has a call that passes", new TreeSet<>(WritingToolsGuardTest.writers()), passed);
		Set<String> can = new TreeSet<>(WritingToolsGuardTest.writers());
		can.removeIf(t -> !m.tools.get(t).propertyNames().contains("change_finalized"));
		if (!signed) {
			can.remove("track_set"); // only the signature is written for an instrument
		}
		assertEquals("and, where it can touch them, one that is refused", can, refused);
	}

	private static final int LAST_BAR = LAST / 384 + 1; // with the lead-in bar

	/** Writes that leave little of a finished score for the guard to know it by, some of them on purpose. */
	private List<Call> thinning() {
		int lastBar = signed ? LAST_BAR : LAST_BAR - 1;
		List<Call> l = new ArrayList<>();
		for (int t = 1; t <= 3; t++) {
			l.add(allButTheEnd(t, "melody", lastBar));
		}
		l.add(new Call("score_transform", obj("track", 2, "op", "length_scale", "params", obj("ratio", 0.5), "from_measure", 2, "to_measure", lastBar - 1)));
		l.add(new Call("score_swap_parts", obj("track", 2, "a", "melody", "b", "chord1")));
		l.add(new Call("score_merge_tracks", obj("tracks", arr(1, 2))));
		l.add(new Call("score_merge_tracks", obj("tracks", arr(2, 3))));
		l.add(new Call("track_delete", obj("track", 1)));
		l.add(new Call("score_transform", obj("track", 1, "op", "length_scale", "params", obj("ratio", 0.5), "from_measure", lastBar, "change_finalized", true)));
		l.add(new Call("score_put_notes", obj("track", 1, "part", "chord2", "notes", arr(note(lastBar * 384L + 96, 96, 60)), "change_finalized", true)));
		return l;
	}

	/** Every call after each of the thinning writes. */
	private void everyCallAfterOneWrite(boolean together, JsonObject finalize) {
		finished(together, finalize);
		int start = snapshot();
		int made = 0;
		for (Call c : thinning()) {
			if (!(Boolean) m.call(c.tool(), c.args())[0]) {
				everyCallFromHere(c + ", then ");
				made++;
			}
			m.ok("restore", obj("id", start));
		}
		assertTrue("writes that passed: " + made, made >= 8);
		nothingWrong();
	}

	/** Three writes that pass, one on what the other left, picked by chance (the same ones in every run). */
	private void walks(boolean second, boolean third, JsonObject finalize, int n) {
		finished(second, third, finalize);
		int start = snapshot();
		java.util.Random pick = new java.util.Random(6);
		for (int i = 0; i < n; i++) {
			StringBuilder path = new StringBuilder();
			for (int k = 0; k < 3; k++) {
				List<List<Note>> was = read();
				List<Call> all = calls(was);
				Call c;
				do {
					c = all.get(pick.nextInt(all.size()));
				} while (signed && c.args().has("dest_measure") && c.args().get("from_measure").getAsInt() == 1 // a second signature is one too
						|| step(path.toString(), c, was) == null);
				path.append(c).append(", then ");
			}
			m.ok("restore", obj("id", start));
		}
		nothingWrong();
	}

	@Test
	public void paddedAndSigned() {
		everyCall(false, obj());
	}

	/** Nothing was padded, because the tracks end together already: the end is as common as with padding. */
	@Test
	public void signedAndEndingTogetherWithoutPadding() {
		everyCall(true, obj());
	}

	@Test
	public void paddedWithoutASignature() {
		everyCall(false, obj("signature", false));
	}

	/** The tracks end where they end: only the signature is there to protect. */
	@Test
	public void signedWithDifferentEnds() {
		everyCall(false, obj("end_padding", false));
	}

	@Test
	public void afterOneWritePaddedAndSigned() {
		everyCallAfterOneWrite(false, obj());
	}

	@Test
	public void afterOneWritePaddedWithoutASignature() {
		everyCallAfterOneWrite(false, obj("signature", false));
	}

	@Test
	public void threeWritesInARow() {
		walks(false, false, obj("signature", false), 200);
		walks(false, true, obj("signature", false), 200);
		walks(false, false, obj(), 200);
		walks(true, true, obj(), 200);
	}

	/** Silent, short and the last of its track: that is all it takes, whatever happened to the rest before. */
	@Test
	public void aPaddingNoteStaysOneWhateverElseGoes() {
		List<Call> before = List.of(new Call("score_delete_notes", obj("track", 2, "part", "melody", "ticks", arr(0, 768))), // nothing else on its track
				new Call("track_delete", obj("track", 3)), // no second track with padding
				new Call("score_transform", obj("track", 1, "op", "length_scale", "params", obj("ratio", 0.5), "from_measure", 20, "change_finalized", true)),
				new Call("score_put_notes", obj("track", 1, "part", "melody", "notes", arr(note(LAST, 96, 60)), "change_finalized", true)));
		for (Call c : before) {
			finished(false, obj("signature", false));
			Note pad = read().get(1).stream().filter(n -> n.vel() == 0).findFirst().orElseThrow();
			m.ok(c.tool(), c.args());
			JsonObject loud = obj("track", 2, "part", "melody", "mode", "merge", "notes", arr(spec(pad, 12)));
			m.err("score_put_notes", loud, "FINALIZED");
			loud.addProperty("change_finalized", true);
			m.ok("score_put_notes", loud);
		}
		finished(false, obj("signature", false)); // two writes: no note but the padding, and one other track
		Note pad = read().get(1).stream().filter(n -> n.vel() == 0).findFirst().orElseThrow();
		m.ok("score_delete_notes", obj("track", 2, "part", "melody", "ticks", arr(0, 768)));
		m.ok("track_delete", obj("track", 3));
		m.err("score_delete_notes", obj("track", 2, "part", "melody", "ticks", arr(pad.tick())), "FINALIZED");
		m.err("score_transform", obj("track", 1, "op", "length_scale", "params", obj("ratio", 0.5), "from_measure", 20), "FINALIZED");
	}

	/** The padding note itself, written over by a merge at the same place. */
	@Test
	public void thePaddingStaysSilentUnderAMerge() {
		finished(false, obj());
		Note pad = read().get(1).stream().filter(n -> n.vel() == 0).findFirst().orElseThrow();
		JsonObject loud = obj("track", 2, "part", "melody", "mode", "merge", "notes", arr(spec(pad, 12)));
		m.err("score_put_notes", loud, "FINALIZED");
		loud.addProperty("change_finalized", true);
		m.ok("score_put_notes", loud);
		// both tracks end with a sound of their own now, and still together
		m.err("score_transform", obj("track", 1, "op", "length_scale", "params", obj("ratio", 0.5), "from_measure", LAST / 384 + 1), "FINALIZED");
	}

	@Test
	public void aSecondSignatureNoteIsAChange() {
		finished(false, obj());
		Note first = read().get(1).get(0);
		assertEquals(12, first.vel());
		m.err("score_put_notes", obj("track", 2, "part", "chord1", "notes", arr(spec(first, 12))), "FINALIZED");
		assertNull(changed(read(), read(), t -> List.of(t)));
	}

	/**
	 * What score_fit_suggest recommends for a track that makes the common end passes as it is given and leaves the end
	 * alone, also where the other track ends a little earlier, so that this one alone holds the end of the score.
	 */
	@Test
	public void theRecommendedCallsKeepTheEnd() {
		boolean bounded = false;
		for (int[] len : new int[][] { { 108, 108 }, { 102, 96 }, { 108, 102 }, { 102, 102 }, { 96, 102 }, { 108, 96 } }) {
			for (String part : new String[] { "melody", "chord1" }) {
				bounded |= recommended(len[0], len[1], part);
			}
		}
		assertTrue(bounded);
	}

	/** A step that shortens one part and lengthens another is OVER_LIMIT in a finished score, so it is not recommended there. */
	@Test
	public void noRecommendedCallLengthensAPart() {
		m.ok("project_new", obj("title", "t", "tempo", 120));
		m.ok("track_add", obj("name", "long", "program", 0));
		m.ok("track_add", obj("name", "other", "program", 0));
		JsonArray messy = new JsonArray();
		JsonArray dotted = new JsonArray(); // one character a note; on a grid of 24 ticks the first 40 need a rest each
		for (int i = 0; i < 1300; i++) {
			dotted.add(note(384 + Math.min(i, 40) * 36L + Math.max(0, i - 40) * 24L, i < 40 ? 36 : 24, i % 2 == 0 ? 60 : 62, 12));
		}
		for (int i = 0; i < 640; i++) {
			messy.add(note(384 + i * 48L, 30, 72 + i % 5, 12));
		}
		m.ok("score_put_notes", obj("track", 1, "part", "melody", "notes", messy));
		m.ok("score_put_notes", obj("track", 1, "part", "chord1", "notes", dotted));
		m.put(2, "melody", note(384, 96, 60, 12));
		m.ok("score_finalize", obj());
		JsonObject s = m.ok("score_fit_suggest", obj("track", 1));
		for (JsonElement e : s.getAsJsonArray("recommended")) {
			JsonObject c = e.getAsJsonObject();
			Object[] r = m.call(c.get("tool").getAsString(), c.getAsJsonObject("args"));
			assertFalse(c.toString() + r[1], (Boolean) r[0]);
		}
		assertFalse(s.toString(), s.getAsJsonArray("recommended").isEmpty());
		assertEquals(s.getAsJsonObject("recommended_chars").get("chord1").getAsInt(), m.chars(1, "chord1"));
	}

	private boolean recommended(int mine, int other, String part) {
		String what = mine + "/" + other + " " + part + " ";
		m.ok("project_new", obj("title", "t", "tempo", 120));
		m.ok("track_add", obj("name", "long", "program", 0));
		m.ok("track_add", obj("name", "other", "program", 0));
		m.put(2, "melody", note(LAST - 96, other, 60, 12));
		m.put(1, "melody", note(LAST - 96, mine, 62, 12)); // a grid of 24 ticks would move this end
		m.ok("score_finalize", obj());
		JsonArray notes = new JsonArray();
		for (int i = 0; i < 70; i++) {
			notes.add(note(384 + i * 96L, 60, 60 + i % 5, 12));
		}
		m.ok("score_put_notes", obj("track", 1, "part", part, "notes", notes));
		boolean bounded = false;
		JsonObject s = m.ok("score_fit_suggest", obj("track", 1, "rank", "Practice"));
		assertFalse(what, s.getAsJsonArray("recommended").isEmpty());
		for (JsonElement e : s.getAsJsonArray("recommended")) {
			List<List<Note>> was = read();
			JsonObject c = e.getAsJsonObject();
			bounded |= c.getAsJsonObject("args").has("to_measure");
			Object[] r = m.call(c.get("tool").getAsString(), c.getAsJsonObject("args"));
			assertFalse(what + c + r[1], (Boolean) r[0]);
			assertNull(what, changed(was, read(), t -> List.of(t)));
		}
		assertEquals(what, s.getAsJsonObject("recommended_chars").get(part).getAsInt(), m.chars(1, part));
		return bounded;
	}
}
