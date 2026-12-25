package mabibridge.engine;

import java.nio.file.Path;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.TreeMap;
import java.util.TreeSet;

import jp.fourthline.mmlTools.MMLNoteEvent;
import jp.fourthline.mmlTools.MMLTempoEvent;
import jp.fourthline.mmlTools.MMLTrack;
import mabibridge.midi.MeasureMap;

/**
 * {@code score_diff}: two versions of a score, note by note. Tracks are matched by order, notes by part and start tick.
 * Nothing is shifted to fit: a different number of tracks, tempo map, time signature map, lead-in or track setting is a
 * {@link Difference} of its own, next to the note lists.
 */
public final class ScoreDiff {

	private ScoreDiff() {}

	/** A note as it is written. */
	public record Note(int tick, String pos, int len, int pitch, String name, int vel) {
		static Note of(MMLNoteEvent e, MeasureMap map) {
			NoteView v = NoteSpec.view(e, map);
			return new Note(v.tick(), v.pos(), v.len(), v.pitch(), v.name(), v.vel());
		}

		public String text() {
			return pos + " " + name + " " + len + " v" + vel;
		}
	}

	/** A note of one version only. */
	public record Only(int track, String part, Note note) {}

	/** Two notes at the same start. */
	public record Pair(int track, String part, Note first, Note second) {}

	/** Something about the scores (track null) or one track that is not a note. note: what it means for the lists, or null. */
	public record Difference(String what, Integer track, Object first, Object second, String note) {}

	/** One version: file (null = the open project), number of tracks and notes. */
	public record Side(String path, int tracks, int notes) {}

	/** Notes: same, only in one, same start and pitch but other length or velocity, same start but other pitch. */
	public record Counts(int same, int onlyFirst, int onlySecond, int changed, int length, int velocity, int pitch) {}

	/** A matched track. nameSecond null = the same name; differences = notes in any of the lists. */
	public record TrackLine(int track, String name, String nameSecond, int notesFirst, int notesSecond, int differences) {}

	/** A track the other version does not have; its notes are not in the lists. */
	public record Unmatched(int track, String onlyIn, String name, int notes) {}

	public record Result(boolean ok, boolean identical, Side first, Side second, List<Difference> scoreDifferences,
			List<Unmatched> unmatchedTracks, Counts counts, List<TrackLine> tracks, List<Only> onlyFirst, List<Only> onlySecond,
			List<Pair> changed, List<Pair> pitch, List<String> warnings) {}

	/** second null = the open project. Both are read only. */
	public static Result run(BridgeEngine engine, Path first, Path second) {
		Project open = second == null ? engine.project() : null; // NO_PROJECT before any file is read
		Project a = engine.openAside(first);
		Project b = second == null ? open : engine.openAside(second);
		List<String> warnings = new ArrayList<>();
		a.openWarnings().forEach(w -> warnings.add("first: " + w));
		if (second != null) {
			b.openWarnings().forEach(w -> warnings.add("second: " + w));
		}
		return compare(a, b, first.toString(), second == null ? null : second.toString(), warnings);
	}

	/** The lists while they are filled. */
	private static final class Lists {
		int same;
		int length;
		int velocity;
		final List<Only> onlyFirst = new ArrayList<>();
		final List<Only> onlySecond = new ArrayList<>();
		final List<Pair> changed = new ArrayList<>();
		final List<Pair> pitch = new ArrayList<>();

		int size() {
			return onlyFirst.size() + onlySecond.size() + changed.size() + pitch.size();
		}

		/** The notes of one part that start at one tick (a part has one; a damaged file could have more). */
		void add(int track, String part, List<Note> first, List<Note> second) {
			List<Note> a = new ArrayList<>(first);
			List<Note> b = new ArrayList<>(second);
			for (Note x : first) {
				Note y = b.stream().filter(z -> z.pitch() == x.pitch()).findFirst().orElse(null);
				if (y == null) {
					continue;
				}
				a.remove(x);
				b.remove(y);
				length += x.len() != y.len() ? 1 : 0;
				velocity += x.vel() != y.vel() ? 1 : 0;
				if (x.len() == y.len() && x.vel() == y.vel()) {
					same++;
				} else {
					changed.add(new Pair(track, part, x, y));
				}
			}
			while (!a.isEmpty() && !b.isEmpty()) {
				pitch.add(new Pair(track, part, a.remove(0), b.remove(0)));
			}
			a.forEach(x -> onlyFirst.add(new Only(track, part, x)));
			b.forEach(x -> onlySecond.add(new Only(track, part, x)));
		}
	}

	static Result compare(Project a, Project b, String pathA, String pathB, List<String> warnings) {
		MeasureMap mapA = a.measureMap();
		MeasureMap mapB = b.measureMap();
		Lists l = new Lists();
		List<TrackLine> lines = new ArrayList<>();
		int both = Math.min(a.trackCount(), b.trackCount());
		for (int t = 1; t <= both; t++) {
			int before = l.size();
			for (Part p : Part.values()) {
				TreeMap<Integer, List<Note>> na = byTick(a, t, p, mapA);
				TreeMap<Integer, List<Note>> nb = byTick(b, t, p, mapB);
				TreeSet<Integer> ticks = new TreeSet<>(na.keySet());
				ticks.addAll(nb.keySet());
				for (int tick : ticks) {
					l.add(t, p.key(), na.getOrDefault(tick, List.of()), nb.getOrDefault(tick, List.of()));
				}
			}
			String nameA = a.trackRef(t).getTrackName();
			String nameB = b.trackRef(t).getTrackName();
			lines.add(new TrackLine(t, nameA, nameA.equals(nameB) ? null : nameB, notes(a, t), notes(b, t), l.size() - before));
		}
		List<Unmatched> rest = new ArrayList<>();
		Project longer = a.trackCount() > both ? a : b;
		for (int t = both + 1; t <= longer.trackCount(); t++) {
			rest.add(new Unmatched(t, longer == a ? "first" : "second", longer.trackRef(t).getTrackName(), notes(longer, t)));
		}
		List<Difference> diffs = differences(a, b, mapA, mapB, both, l.same);
		Counts counts = new Counts(l.same, l.onlyFirst.size(), l.onlySecond.size(), l.changed.size(), l.length, l.velocity, l.pitch.size());
		return new Result(true, diffs.isEmpty() && l.size() == 0, side(a, pathA), side(b, pathB), diffs, rest, counts, lines,
				l.onlyFirst, l.onlySecond, l.changed, l.pitch, List.copyOf(warnings));
	}

	private static Side side(Project p, String path) {
		int n = 0;
		for (int t = 1; t <= p.trackCount(); t++) {
			n += notes(p, t);
		}
		return new Side(path, p.trackCount(), n);
	}

	private static List<MMLNoteEvent> events(Project p, int track, Part part) {
		return p.trackRef(track).getMMLEventAtIndex(part.index()).getMMLNoteEventList();
	}

	private static int notes(Project p, int track) {
		int n = 0;
		for (Part x : Part.values()) {
			n += events(p, track, x).size();
		}
		return n;
	}

	private static TreeMap<Integer, List<Note>> byTick(Project p, int track, Part part, MeasureMap map) {
		TreeMap<Integer, List<Note>> m = new TreeMap<>();
		for (MMLNoteEvent e : events(p, track, part)) {
			m.computeIfAbsent(e.getTickOffset(), k -> new ArrayList<>()).add(Note.of(e, map));
		}
		return m;
	}

	// ---- what is not a note ----

	private static List<Difference> differences(Project a, Project b, MeasureMap mapA, MeasureMap mapB, int both, int same) {
		List<Difference> l = new ArrayList<>();
		if (a.trackCount() != b.trackCount()) {
			l.add(new Difference("track_count", null, a.trackCount(), b.trackCount(),
					"트랙은 순서대로 짝지음 — 중간에 넣거나 뺀 트랙이 있으면 그 뒤 트랙은 다른 트랙끼리 비교됨"));
		}
		List<Event> sa = signatures(mapA);
		List<Event> sb = signatures(mapB);
		boolean meters = !sa.equals(sb);
		List<Event> ta = tempos(a);
		List<Event> tb = tempos(b);
		if (!ta.equals(tb)) {
			l.add(new Difference("tempo", null, except(ta, tb, mapA, meters), except(tb, ta, mapB, meters), null));
		}
		if (meters) {
			l.add(new Difference("time_signature", null, except(sa, sb, mapA, true), except(sb, sa, mapB, true),
					"pos는 저마다 자기 박자로 센 위치, 짝은 틱으로 지음"));
		}
		LeadIn la = leadIn(a, mapA);
		LeadIn lb = leadIn(b, mapB);
		if (la.ticks() != lb.ticks()) {
			int moved = sameWhenMoved(a, b, both, lb.ticks() - la.ticks());
			// without a signature the empty opening bars only count as a lead-in when the music really moved with them
			if (la.signature() || lb.signature() || moved > same) {
				l.add(new Difference("lead_in", null, la.text(), lb.text(), "음을 밀어 맞추지 않았음 — second를 " + (la.ticks() - lb.ticks())
						+ "틱 밀면 같아지는 음 " + moved + "개(지금 " + same + "개)"));
			}
		}
		for (int t = 1; t <= both; t++) {
			Map<String, Object> x = settings(a.trackRef(t));
			Map<String, Object> y = settings(b.trackRef(t));
			for (String k : x.keySet()) {
				if (!Objects.equals(x.get(k), y.get(k))) {
					l.add(new Difference(k, t, x.get(k), y.get(k), null));
				}
			}
		}
		return l;
	}

	/** A tempo or time signature from a tick on. Compared like this; a position means another tick in another meter. */
	private record Event(long tick, String value) {}

	/** The events the other version does not have, as "2:1:0 t90"; with {@code ticks} (two meters) "2:1:0(384틱) t90". */
	private static List<String> except(List<Event> l, List<Event> other, MeasureMap map, boolean ticks) {
		return l.stream().filter(x -> !other.contains(x))
				.map(x -> map.position(x.tick()) + (ticks ? "(" + x.tick() + "틱) " : " ") + x.value()).toList();
	}

	/** The tempos in force: an event that repeats the tempo before it (120 at the start) changes nothing. */
	private static List<Event> tempos(Project p) {
		TreeMap<Integer, Integer> at = new TreeMap<>();
		p.score().getTempoEventList().forEach(e -> at.put(e.getTickOffset(), e.getTempo()));
		at.putIfAbsent(0, MMLTempoEvent.INITIAL_TEMPO);
		List<Event> l = new ArrayList<>();
		int now = -1;
		for (Map.Entry<Integer, Integer> e : at.entrySet()) {
			if (e.getValue() != now) {
				now = e.getValue();
				l.add(new Event(e.getKey(), "t" + now));
			}
		}
		return l;
	}

	private static List<Event> signatures(MeasureMap map) {
		return map.signatures().stream().map(s -> new Event(s.tick(), s.numerator() + "/" + s.denominator())).toList();
	}

	/** The bars before the music: those score_finalize put in for its signature, else the empty bars. */
	private record LeadIn(int measures, long ticks, boolean signature) {
		String text() {
			return measures + "마디(" + ticks + "틱" + (signature ? ", score_finalize 시그니처)" : ")");
		}
	}

	private static LeadIn leadIn(Project p, MeasureMap map) {
		List<Map<String, Object>> own = Finalize.ownSignatures(p);
		int bars;
		if (!own.isEmpty()) {
			int m = (Integer) own.get(0).get("measure");
			bars = m - 1 + Finalize.leadInMeasures(map.measureEnd(m) - map.measureStart(m), (Integer) own.get(0).get("unit_ticks"));
		} else {
			long first = Long.MAX_VALUE;
			for (int t = 1; t <= p.trackCount(); t++) {
				for (Part x : Part.values()) {
					List<MMLNoteEvent> l = events(p, t, x);
					first = l.isEmpty() ? first : Math.min(first, l.get(0).getTickOffset());
				}
			}
			bars = first == Long.MAX_VALUE ? 0 : map.measureOf(first) - 1;
		}
		return new LeadIn(bars, map.measureStart(bars + 1), !own.isEmpty());
	}

	/** Notes that would be the same if those of {@code a} started {@code shift} ticks later. */
	private static int sameWhenMoved(Project a, Project b, int both, long shift) {
		int n = 0;
		for (int t = 1; t <= both; t++) {
			for (Part p : Part.values()) {
				Map<Long, MMLNoteEvent> there = new HashMap<>();
				events(b, t, p).forEach(e -> there.put((long) e.getTickOffset(), e));
				for (MMLNoteEvent e : events(a, t, p)) {
					MMLNoteEvent o = there.get(e.getTickOffset() + shift);
					n += o != null && o.getNote() == e.getNote() && o.getTick() == e.getTick() && o.getVelocity() == e.getVelocity() ? 1 : 0;
				}
			}
		}
		return n;
	}

	private static Map<String, Object> settings(MMLTrack t) {
		Map<String, Object> m = new LinkedHashMap<>();
		m.put("name", t.getTrackName());
		m.put("program", t.getProgram());
		m.put("song_program", t.getSongProgram());
		m.put("panpot", t.getPanpot());
		m.put("volume", t.getVolume());
		m.put("start_offset", List.of(t.getCommonStartOffset(), t.getStartDelta(), t.getStartSongDelta()));
		m.put("attack_delay", List.of(t.getAttackDelayCorrect(), t.getAttackSongDelayCorrect()));
		return m;
	}
}
