package mabibridge.engine;

import static mabibridge.engine.EngineException.BAD_ARGUMENT;
import static mabibridge.engine.EngineException.details;

import java.util.ArrayList;
import java.util.Comparator;
import java.util.IdentityHashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.TreeSet;

import jp.fourthline.mmlTools.MMLEvent;
import jp.fourthline.mmlTools.MMLNoteEvent;
import mabibridge.midi.MeasureMap;

/**
 * {@code score_edit_notes}: changes single notes of one part where they stand. Each edit selects one existing note by its
 * position and changes, splits or deletes it. Every edit is worked out and checked against the result of all of them
 * before the score is touched; what only the generated MML can tell (a rest too short to write, a character limit) puts
 * the score back.
 */
public final class NoteEdits {

	/** Largest tolerance (ticks): an eighth note; more would reach the neighbours of ordinary notes. */
	public static final int MAX_TOLERANCE = 48;

	private NoteEdits() {}

	/** One edit. pitch (null = any) narrows the selection; exactly one of set, split (≥ 2 pieces), delete. */
	public record Edit(String pos, Object pitch, Change set, List<Piece> split, boolean delete) {}

	/**
	 * New values (null = as it is). The start moves to pos or by shift ticks; the end then stays where it is, unless len
	 * or keepLength says otherwise.
	 */
	public record Change(Object pitch, Integer vel, Object len, String pos, Integer shift, boolean keepLength) {
		boolean empty() {
			return pitch == null && vel == null && len == null && pos == null && shift == null;
		}
	}

	/**
	 * One piece of a split note. Starts at pos, or where the piece before it ends (the first: where the note started);
	 * lasts len, or until the pos of the next piece (the last: until the note ended). pitch and vel default to the note's.
	 */
	public record Piece(String pos, Object len, Object pitch, Integer vel) {}

	/** sounding: pitches are sounding pitches (score_put_notes pitch_mode). */
	public record Options(List<Edit> edits, int tolerance, boolean sounding, String timbre, boolean dryRun,
			Project.WriteOptions write) {}

	/** One edited note: before, and what stands there now (empty = deleted). */
	public record Changed(int edit, NoteView before, List<NoteView> after) {}

	/** Characters of a part before and after (parts whose count changed, and the edited one). */
	public record PartChars(int before, int after, Integer limit, int overBy) {}

	/** snapshot: taken before the change (null for a dry run). */
	public record Result(boolean ok, int track, String part, boolean dryRun, int edits, List<Changed> changed,
			Map<String, PartChars> chars, List<Integer> changedMeasures, Snapshots.SnapshotInfo snapshot,
			List<String> warnings) {}

	/** What an edit makes of its note. */
	private record Target(int tick, int len, int pitch, int vel) {
		int end() {
			return tick + len;
		}
	}

	private record Plan(int edit, String pos, MMLNoteEvent ref, NoteView before, List<Target> after) {}

	static Result run(Project p, int track, String partKey, Options o) {
		Part part = Part.of(partKey);
		List<MMLNoteEvent> notes = p.trackRef(track).getMMLEventAtIndex(part.index()).getMMLNoteEventList();
		if (o.edits() == null || o.edits().isEmpty()) {
			throw new EngineException(BAD_ARGUMENT, "edits가 비어 있음(수정을 하나 이상 줄 것)", details("argument", "edits"));
		}
		if (o.tolerance() < 0 || o.tolerance() > MAX_TOLERANCE) {
			throw new EngineException(BAD_ARGUMENT, "tolerance는 0~" + MAX_TOLERANCE + "틱: " + o.tolerance(),
					details("argument", "tolerance", "value", o.tolerance()));
		}
		FinishedGuard guard = new FinishedGuard(p, List.of(track), o.write());
		Planner planner = new Planner(p, track, part, notes, o, guard);
		List<Plan> plans = new ArrayList<>();
		Map<MMLNoteEvent, Integer> taken = new IdentityHashMap<>();
		for (int i = 0; i < o.edits().size(); i++) {
			Edit e = o.edits().get(i);
			Plan plan;
			try {
				plan = planner.plan(i, e);
			} catch (EngineException ex) {
				throw at(i, e.pos(), ex);
			}
			Integer other = taken.put(plan.ref(), i);
			if (other != null) {
				throw at(i, e.pos(), new EngineException(BAD_ARGUMENT, "수정 " + other + "번과 같은 음을 고름 — 한 음은 한 번에 하나만 고친다",
						details("other_edit", other)));
			}
			plans.add(plan);
		}
		collisions(notes, plans, planner);
		if (o.dryRun()) {
			return p.dryRun(() -> apply(p, track, part, plans, planner, guard, true));
		}
		return apply(p, track, part, plans, planner, guard, false);
	}

	/** The same error, naming the edit. */
	private static EngineException at(int edit, String pos, EngineException e) {
		Map<String, Object> d = new LinkedHashMap<>();
		d.put("edit", edit);
		d.put("edit_pos", pos);
		d.putAll(e.details());
		d.remove("index"); // of a note list; here the edit is what the caller knows
		Object reason = e.details().get("reason");
		return new EngineException(e.code(), "수정 " + edit + "번(0부터, " + pos + "): " + (reason == null ? e.getMessage() : reason), d, e);
	}

	private static final class Planner {
		final Project p;
		final int track;
		final Part part;
		final List<MMLNoteEvent> notes;
		final Options o;
		final FinishedGuard guard;
		final MeasureMap map;
		final int prog;

		Planner(Project p, int track, Part part, List<MMLNoteEvent> notes, Options o, FinishedGuard guard) {
			this.p = p;
			this.track = track;
			this.part = part;
			this.notes = notes;
			this.o = o;
			this.guard = guard;
			this.map = p.measureMap();
			this.prog = p.soundingProgram(track, part);
		}

		NoteView view(MMLNoteEvent e) {
			return NoteSpec.view(e, map).withSounding(prog);
		}

		NoteView view(Target t) {
			return new NoteView(t.tick(), map.position(t.tick()).toString(), t.len(), t.pitch(), NoteSpec.pitchName(t.pitch()), t.vel())
					.withSounding(prog);
		}

		Plan plan(int i, Edit e) {
			MMLNoteEvent ref = select(i, e);
			guard.checkNote(track, ref);
			if ((e.set() != null ? 1 : 0) + (e.split() != null ? 1 : 0) + (e.delete() ? 1 : 0) != 1) {
				throw new EngineException(BAD_ARGUMENT, "set, split, delete 중 하나만 줄 것");
			}
			List<Target> after = e.delete() ? List.of() : e.set() != null ? List.of(set(i, ref, e.set())) : split(i, ref, e.split());
			for (Target t : after) {
				if (t.len() < NoteSpec.TICK_UNIT) {
					throw new EngineException(EngineException.BAD_NOTE, "음 길이가 " + t.len() + "틱이 됨(가장 짧은 길이 " + NoteSpec.TICK_UNIT
							+ "틱)", details("len", t.len()));
				}
				if ((long) t.tick() + t.len() >= MMLEvent.MAX_TICK) {
					throw new EngineException(EngineException.BAD_NOTE, "곡 길이 한도(" + MMLEvent.MAX_TICK + "틱)를 넘음");
				}
				guard.checkPlace(track, t.tick(), t.end());
			}
			return new Plan(i, e.pos(), ref, view(ref), after);
		}

		private MMLNoteEvent select(int i, Edit e) {
			long at = NoteSpec.parsePos(map, e.pos(), i);
			Integer pitch = e.pitch() == null ? null : NoteSpec.parsePitch(e.pitch(), i);
			List<MMLNoteEvent> found = new ArrayList<>();
			for (MMLNoteEvent n : notes) {
				if (Math.abs(n.getTickOffset() - at) <= o.tolerance() && (pitch == null || pitch == asGiven(n))) {
					found.add(n);
				}
			}
			if (found.size() == 1) {
				return found.get(0);
			}
			boolean none = found.isEmpty();
			if (none) { // the two notes nearest to the position, in order
				found = notes.stream().sorted(Comparator.comparingLong(n -> Math.abs(n.getTickOffset() - at))).limit(2)
						.sorted(Comparator.comparingInt(MMLNoteEvent::getTickOffset)).toList();
			}
			List<NoteView> views = found.stream().map(this::view).toList();
			String text = String.join(", ", views.stream().map(NoteView::text).toList());
			if (none) {
				throw new EngineException(EngineException.NO_NOTE, "여기서 시작하는 " + (pitch == null ? "" : NoteSpec.pitchName(pitch) + " ")
						+ "음이 없음(tolerance " + o.tolerance() + ")" + (views.isEmpty() ? " — 파트가 비어 있음" : ". 가까운 음: " + text),
						details("part", part.key(), "tolerance", o.tolerance(), "nearest", views));
			}
			throw new EngineException(EngineException.AMBIGUOUS_NOTE, "tolerance " + o.tolerance() + "틱 안에 음이 " + found.size()
					+ "개: " + text + " — tolerance를 줄이거나 pitch를 함께 줄 것",
					details("part", part.key(), "tolerance", o.tolerance(), "candidates", views));
		}

		/** Pitch of a note the way the call gives pitches; a note that has none there matches nothing. */
		private int asGiven(MMLNoteEvent n) {
			int written = n.getNote() + 12;
			return o.sounding() && prog != 27 ? SoundingPitch.soundingOf(prog, written) : written;
		}

		/** The written pitch for one given pitch, inside the range of the instrument. */
		private int pitch(int i, Object given) {
			if (o.sounding()) {
				return ((Number) p.toWritten(track, part.key(), List.of(NoteSpec.at(0, 6, given).atIndex(i)), o.timbre()).get(0).pitch())
						.intValue();
			}
			int w = NoteSpec.parsePitch(given, i);
			p.checkWritten(track, part, w);
			return w;
		}

		private int vel(Integer v, int now) {
			if (v != null && (v < 0 || v > MMLNoteEvent.MAX_VOL)) {
				throw new EngineException(EngineException.BAD_NOTE, "세기는 0~15: " + v, details("vel", v));
			}
			return v == null ? now : v;
		}

		/** A position given for a start: on the grid, like the positions score_put_notes takes. */
		private int start(int i, String pos) {
			long t = NoteSpec.parsePos(map, pos, i);
			if (!NoteSpec.onGrid(map, t)) {
				throw new EngineException(EngineException.BAD_NOTE, "시작 " + pos + "이 격자 밖(" + NoteSpec.GRID_TEXT + "이 아님)", details("pos", pos));
			}
			return (int) Math.min(t, MMLEvent.MAX_TICK);
		}

		private int len(int i, Object len) {
			long l = NoteSpec.parseLen(len, i);
			if (l <= 0 || l >= MMLEvent.MAX_TICK || !NoteSpec.lenOnGrid(l)) {
				throw new EngineException(EngineException.BAD_NOTE, "len은 0보다 큰 6의 배수 또는 16의 배수: " + len, details("len", String.valueOf(len)));
			}
			return (int) l;
		}

		private Target set(int i, MMLNoteEvent ref, Change c) {
			if (c.empty()) {
				throw new EngineException(BAD_ARGUMENT, "set에 바꿀 값이 없음(pitch, vel, len, pos, shift 중 하나 이상)");
			}
			boolean moves = c.pos() != null || c.shift() != null;
			if (c.pos() != null && c.shift() != null) {
				throw new EngineException(BAD_ARGUMENT, "set의 pos와 shift 중 하나만 줄 것");
			}
			if (c.keepLength() && (!moves || c.len() != null)) {
				throw new EngineException(BAD_ARGUMENT, "keep_length는 pos나 shift와 함께, len 없이 쓴다");
			}
			long tick = ref.getTickOffset();
			if (c.pos() != null) {
				tick = start(i, c.pos());
			} else if (c.shift() != null) {
				tick += c.shift();
			}
			if (tick < 0 || tick >= MMLEvent.MAX_TICK) {
				throw new EngineException(EngineException.BAD_NOTE, "시작이 악보 밖으로 나감", details("tick", tick));
			}
			long len = c.len() != null ? len(i, c.len()) : c.keepLength() ? ref.getTick() : ref.getEndTick() - tick;
			if (len <= 0) {
				throw new EngineException(EngineException.BAD_NOTE, "새 시작 " + map.position(tick) + "이 음의 끝 " + map.position(ref.getEndTick())
						+ "보다 뒤임(끝은 그대로 둔다) — 길이를 지켜 통째로 옮기려면 keep_length: true, 아니면 len", details("tick", tick));
			}
			return new Target((int) tick, (int) len, c.pitch() == null ? ref.getNote() + 12 : pitch(i, c.pitch()),
					vel(c.vel(), ref.getVelocity()));
		}

		private List<Target> split(int i, MMLNoteEvent ref, List<Piece> pieces) {
			if (pieces.size() < 2) {
				throw new EngineException(BAD_ARGUMENT, "split은 조각이 둘 이상(하나면 set)");
			}
			if (pieces.get(0).pos() != null) {
				throw new EngineException(BAD_ARGUMENT, "split의 첫 조각은 원래 음의 시작에서 시작함(pos 없이)");
			}
			List<Target> out = new ArrayList<>();
			int at = ref.getTickOffset();
			for (int k = 0; k < pieces.size(); k++) {
				Piece c = pieces.get(k);
				if (c.pos() != null) {
					int s = start(i, c.pos());
					if (s < at) {
						throw new EngineException(EngineException.OVERLAP, "split 조각 " + k + "의 시작 " + c.pos() + "이 앞 조각의 끝 " + map.position(at)
								+ "보다 앞임", details("piece", k));
					}
					at = s;
				}
				int end;
				if (c.len() != null) {
					end = (int) Math.min((long) at + len(i, c.len()), MMLEvent.MAX_TICK);
				} else if (k + 1 == pieces.size()) {
					end = ref.getEndTick();
				} else if (pieces.get(k + 1).pos() != null) {
					end = start(i, pieces.get(k + 1).pos());
				} else {
					throw new EngineException(BAD_ARGUMENT, "split 조각 " + k + "에 len이 없고 다음 조각에 pos도 없음", details("piece", k));
				}
				if (end > ref.getEndTick()) {
					throw new EngineException(EngineException.OUT_OF_RANGE, "split 조각 " + k + "의 끝 " + map.position(end) + "이 원래 음의 끝 "
							+ map.position(ref.getEndTick()) + "을 넘음(조각 길이의 합은 " + ref.getTick() + "틱까지)", details("piece", k, "len_available", ref.getTick()));
				}
				out.add(new Target(at, end - at, c.pitch() == null ? ref.getNote() + 12 : pitch(i, c.pitch()), vel(c.vel(), ref.getVelocity())));
				at = Math.max(at, end);
			}
			return out;
		}
	}

	/** The part as it will be: no two notes may overlap (one part sounds one note at a time). */
	private static void collisions(List<MMLNoteEvent> notes, List<Plan> plans, Planner c) {
		record Slot(Target t, int edit) {}
		Map<MMLNoteEvent, Plan> edited = new IdentityHashMap<>();
		plans.forEach(x -> edited.put(x.ref(), x));
		List<Slot> all = new ArrayList<>();
		for (MMLNoteEvent n : notes) {
			if (!edited.containsKey(n)) {
				all.add(new Slot(new Target(n.getTickOffset(), n.getTick(), n.getNote() + 12, n.getVelocity()), -1));
			}
		}
		plans.forEach(x -> x.after().forEach(t -> all.add(new Slot(t, x.edit()))));
		all.sort(Comparator.comparingInt(s -> s.t().tick()));
		List<Map<String, Object>> pairs = new ArrayList<>();
		String first = null;
		int edit = -1;
		Slot last = null; // the note that ends last so far
		for (Slot s : all) {
			if (last != null && s.t().tick() < last.t().end() && (s.edit() >= 0 || last.edit() >= 0)) {
				Slot mine = s.edit() >= 0 ? s : last;
				Slot other = mine == s ? last : s;
				if (pairs.size() < 10) {
					pairs.add(details("edit", mine.edit(), "new", c.view(mine.t()), "other", c.view(other.t()), "other_edit",
							other.edit() < 0 ? null : other.edit()));
				}
				if (first == null) {
					edit = mine.edit();
					first = c.view(mine.t()).text() + "이(가) " + (other.edit() < 0 ? "이웃 음 " : "수정 " + other.edit() + "번의 음 ") + c.view(other.t()).text()
							+ "와 겹침";
				}
			}
			if (last == null || s.t().end() > last.t().end()) {
				last = s;
			}
		}
		if (first != null) {
			throw at(edit, plans.get(edit).pos(), new EngineException(EngineException.OVERLAP, first + (pairs.size() > 1 ? "(모두 " + pairs.size()
					+ "쌍, details.pairs)" : ""), details("part", c.part.key(), "pairs", pairs)));
		}
	}

	private static Result apply(Project p, int track, Part part, List<Plan> plans, Planner c, FinishedGuard guard, boolean dry) {
		int[] before = TrackCopy.mmlChars(p.trackRef(track));
		TreeSet<Integer> measures = new TreeSet<>();
		List<Changed> changed = new ArrayList<>();
		List<String> warnings = new ArrayList<>();
		List<NoteSpec.Resolved> written = new ArrayList<>();
		int cutTuning = 0;
		for (Plan x : plans) {
			List<NoteView> after = x.after().stream().map(c::view).toList();
			if (after.size() == 1 && after.get(0).equals(x.before())) {
				warnings.add("no_change: 수정 " + x.edit() + "번(" + x.pos() + ")은 이미 그 값임");
				continue;
			}
			changed.add(new Changed(x.edit(), x.before(), after));
			Project.addSpan(measures, c.map, x.before().tick(), x.before().tick() + x.before().len());
			for (Target t : x.after()) {
				Project.addSpan(measures, c.map, t.tick(), t.end());
				written.add(new NoteSpec.Resolved(x.edit(), t.tick(), t.len(), t.pitch(), t.vel()));
			}
			cutTuning += x.after().size() != 1 && x.ref().isTuningNote() ? 1 : 0;
		}
		Project.Written done;
		String label = dry || changed.isEmpty() ? null : "auto: score_edit_notes 트랙 " + track + " " + part.key() + " " + changed.size() + "음";
		try {
			done = p.writeNotes(guard, new Project.Write(() -> label, true, false, Project.Write.SAME, null), () -> {
				List<MMLNoteEvent> l = p.trackRef(track).getMMLEventAtIndex(part.index()).getMMLNoteEventList();
				for (Plan x : plans) {
					if (x.after().size() == 1) { // the note itself: a tuning mark stays on it
						Target t = x.after().get(0);
						x.ref().setTickOffset(t.tick());
						x.ref().setTick(t.len());
						x.ref().setNote(t.pitch() - 12);
						x.ref().setVelocity(t.vel());
						continue;
					}
					l.removeIf(e -> e == x.ref());
					x.after().forEach(t -> l.add(new MMLNoteEvent(t.pitch() - 12, t.len(), t.tick(), t.vel())));
				}
				l.sort(Comparator.comparingInt(MMLNoteEvent::getTickOffset));
			});
		} catch (EngineException e) {
			throw e.code().equals(EngineException.MML_GENERATE_FAILED) ? blame(e, plans) : e;
		}
		warnings.addAll(done.warnings());
		if (cutTuning > 0) {
			warnings.add(TuningMarks.lost("트랙 " + track, cutTuning));
		}
		warnings.addAll(Project.silentWarnings(part, c.prog, written, c.map));
		String unison = ScoreChecks.unisonWarning(p.unisonClash(track));
		if (unison != null) {
			warnings.add(unison);
		}
		int[] after = TrackCopy.mmlChars(p.trackRef(track));
		CharLimits.Evaluation limits = p.rankCheck(track, c.o.write().rank(), c.o.write().songRule());
		Map<String, PartChars> chars = new LinkedHashMap<>();
		for (Part x : Part.values()) {
			if (x == part || before[x.index()] != after[x.index()]) { // a tempo command can move to another part
				CharLimits.PartLimit l = limits.parts().get(x.key());
				chars.put(x.key(), new PartChars(before[x.index()], after[x.index()], l.limit(), l.overBy()));
			}
		}
		return new Result(true, track, part.key(), dry, plans.size(), changed, chars, List.copyOf(measures), done.snapshot(), warnings);
	}

	/** The generator names a position; the edit nearest to it is the one that made it unwritable. */
	private static EngineException blame(EngineException e, List<Plan> plans) {
		Object errors = e.details().get("errors");
		if (errors instanceof List<?> l && !l.isEmpty() && l.get(0) instanceof Map<?, ?> m && m.get("tick") instanceof Number tick) {
			Plan near = null;
			long best = Long.MAX_VALUE;
			for (Plan x : plans) {
				long d = Math.abs(x.before().tick() - tick.longValue());
				for (Target t : x.after()) {
					d = Math.min(d, Math.min(Math.abs(t.tick() - tick.longValue()), Math.abs(t.end() - tick.longValue())));
				}
				if (d < best) {
					best = d;
					near = x;
				}
			}
			return at(near.edit(), near.pos(), e);
		}
		return e;
	}
}
