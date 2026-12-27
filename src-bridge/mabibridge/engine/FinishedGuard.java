package mabibridge.engine;

import static mabibridge.engine.EngineException.details;

import java.util.ArrayList;
import java.util.Collection;
import java.util.Collections;
import java.util.HashMap;
import java.util.HashSet;
import java.util.IdentityHashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.function.IntFunction;

import jp.fourthline.mmlTools.MMLNoteEvent;
import jp.fourthline.mmlTools.MMLTrack;
import mabibridge.midi.MeasureMap;

/**
 * What a tool that writes notes must leave as it is: what {@code score_finalize} put into a finished score (the opening
 * signature, the common end) and the character limits. Taken before the change, {@link #check} after it. Every such tool
 * runs its change through {@link Project#writeNotes}, which asks this class.
 *
 * <p><b>Unchanged</b> means, for the signature: while it sounds every track has the same notes as before, each one (start,
 * end, pitch, velocity) as many times as before, in whichever part; a merged track has every note of its sources, equal ones
 * merged or not, and a new track brings nothing but a signature of its own. For the end: the last note of the score ends
 * at the same tick, every track that ended there ({@link Finalize#PAD_LEN} ticks or less before it) still does, and every
 * silent padding note is still there with its start, length and velocity 0; a merged track may keep the end with a note of
 * any of its sources. {@code change_finalized} lifts these two and nothing else.</p>
 *
 * <p><b>Who plays them</b>: the signature and marked tuning notes are written for their instrument, so in a finished score a
 * change that gives them to another one, or takes a part with notes out of what is played, is refused as well; a new track
 * is held to that whatever the score holds. With {@code change_finalized} the call does what it was asked, no note is
 * changed for it, and the reply names the notes ({@link OpeningCues#touched}).</p>
 *
 * <p><b>End padding</b> is known by the note itself: silent, {@link Finalize#PAD_LEN} ticks long or less than twice that,
 * and the last of its track. It stays padding whether or not its track has other notes, wherever the other tracks end and
 * also without other tracks, so what was written before does not matter. Only a later note on its own track, possible when
 * its end is no longer the end of the score, makes it a silent note like any other.</p>
 *
 * <p>Nothing in a score says that score_finalize ran, so a finished score is known by its shape: it has the signature, or
 * silent end padding that meets another track. A signature counts whatever instrument it is for: one that was left under
 * another instrument still says that the score was finished. The end is common when two tracks end there, with or without padding. A
 * score without either has nothing to protect but the limits. A part that was over its limit already may stay over; only a
 * growing overflow counts. In a finished score it is refused; while a score is being written it is a warning, except for
 * the calls that ask for it ({@code strict}). A change of the tempo map writes the MML of every track anew, so then all
 * tracks are checked, not only the written ones.</p>
 */
final class FinishedGuard {

	/** A note as {@link #check} compares it. */
	private record Sound(int tick, int end, int note, int vel) {
		static Sound of(MMLNoteEvent e) {
			return new Sound(e.getTickOffset(), e.getEndTick(), e.getNote(), e.getVelocity());
		}
	}

	/** What {@link #check} found that does not stop the change: over = growing overflows, fewerRanks = see there, touched = {@link OpeningCues#touched}. */
	record Checked(List<String> over, List<String> fewerRanks, List<String> touched) {}

	private final Project p;
	private final Project.WriteOptions options;
	private final List<Map<String, Object>> signatures;
	private final long passageStart;
	private final long passageEnd;
	/** Two tracks or more end together at {@link #scoreEnd} in a finished score. */
	private final boolean commonEnd;
	/** The padding notes of all tracks, by identity. */
	private final Set<MMLNoteEvent> paddings = Collections.newSetFromMap(new IdentityHashMap<>());
	private final long scoreEnd;
	/** By old track number. */
	private final Map<Integer, Long> trackEnds = new HashMap<>();
	private final Map<Integer, Map<Sound, Integer>> passages = new HashMap<>();
	private final Map<Integer, List<Sound>> pads = new HashMap<>();
	private final Map<Integer, Map<Part, OpeningCues.Use>> uses = new HashMap<>();
	private final Map<Integer, CharLimits.Evaluation> limits = new HashMap<>();
	private final Map<Integer, CharLimits.Rank> lowest = new HashMap<>();
	private final Set<Integer> written;
	private final List<String> tempos;

	/** {@code written}: the tracks whose notes the tool changes (numbers before the change). */
	FinishedGuard(Project p, Collection<Integer> written, Project.WriteOptions options) {
		this.p = p;
		this.options = options;
		this.written = Set.copyOf(written);
		CharLimits.rank(options.rank()); // a wrong value is refused here, also when there is no track to judge by it
		CharLimits.checkRule(options.songRule());
		tempos = tempos(p);
		signatures = Finalize.signatures(p, true);
		long[] passage = passage(signatures, p.measureMap());
		passageStart = passage[0];
		passageEnd = passage[1];
		scoreEnd = scoreEnd(p);
		for (int t = 1; t <= p.trackCount(); t++) {
			MMLTrack tr = p.trackRef(t);
			List<MMLNoteEvent> pad = padding(tr);
			paddings.addAll(pad);
			pads.put(t, pad.stream().map(Sound::of).toList());
			trackEnds.put(t, Finalize.trackEnd(tr));
			passages.put(t, inPassage(tr));
			uses.put(t, OpeningCues.uses(p, t));
			limits.put(t, p.rankCheck(t, options.rank(), options.songRule()));
			lowest.put(t, lowestRank(t));
		}
		boolean padded = paddings.stream().anyMatch(e -> e.getEndTick() == scoreEnd);
		commonEnd = (!signatures.isEmpty() || padded) && trackEnds.values().stream().filter(this::atEnd).count() >= 2;
	}

	private static List<String> tempos(Project p) {
		return p.score().getTempoEventList().stream().map(e -> e.getTickOffset() + "=" + e.getTempo()).toList();
	}

	/** Near enough to the end of the score that score_finalize adds no padding. */
	private boolean atEnd(long trackEnd) {
		return trackEnd > 0 && scoreEnd - trackEnd <= Finalize.PAD_LEN;
	}

	/** {first tick, end tick} of the opening signature; {0, 0} without one. */
	private static long[] passage(List<Map<String, Object>> signatures, MeasureMap map) {
		long from = Long.MAX_VALUE;
		long to = 0;
		for (Map<String, Object> s : signatures) {
			long start = map.measureStart((Integer) s.get("measure"));
			from = Math.min(from, start);
			to = Math.max(to, start + 8L * (Integer) s.get("unit_ticks"));
		}
		return new long[] { signatures.isEmpty() ? 0 : from, to };
	}

	/**
	 * What a change of a whole track has to respect to be accepted: it starts at this measure and leaves the end of the
	 * track from {@code firstEnd} to {@code lastEnd}; in a {@code finished} score no part over its limit gets longer.
	 */
	record Body(int fromMeasure, long firstEnd, long lastEnd, boolean finished) {
		/** True when a track that now ends at {@code trackEnd} has left the end it had to keep. */
		boolean leaves(long trackEnd) {
			return trackEnd < firstEnd || trackEnd > lastEnd;
		}
	}

	/** After the opening signature (measure 1 without one); a track that makes the common end keeps it, exactly when it alone does. */
	static Body body(Project p, int track) {
		FinishedGuard g = new FinishedGuard(p, List.of(), Project.WriteOptions.DEFAULT);
		int from = g.passageEnd == 0 ? 1 : p.measureMap().measureOf(g.passageEnd - 1) + 1;
		if (!g.commonEnd) {
			return new Body(from, 0, Long.MAX_VALUE, g.finished());
		}
		boolean other = g.trackEnds.entrySet().stream().anyMatch(e -> e.getKey() != track && e.getValue() == g.scoreEnd);
		return new Body(from, !g.atEnd(g.trackEnds.get(track)) ? 0 : other ? g.scoreEnd - Finalize.PAD_LEN : g.scoreEnd, g.scoreEnd, true);
	}

	/** The end padding of a track (see the class comment). */
	static List<MMLNoteEvent> padding(MMLTrack tr) {
		List<MMLNoteEvent> pads = new ArrayList<>();
		long end = Finalize.trackEnd(tr);
		for (Part part : Part.values()) {
			for (MMLNoteEvent e : tr.getMMLEventAtIndex(part.index()).getMMLNoteEventList()) {
				if (e.getVelocity() == 0 && e.getEndTick() == end && e.getTick() >= Finalize.PAD_LEN && e.getTick() < 2 * Finalize.PAD_LEN) {
					pads.add(e);
				}
			}
		}
		return pads;
	}

	private static long scoreEnd(Project p) {
		long e = 0;
		for (int t = 1; t <= p.trackCount(); t++) {
			e = Math.max(e, Finalize.trackEnd(p.trackRef(t)));
		}
		return e;
	}

	private CharLimits.Rank lowestRank(int track) {
		String rule = options.songRule() == null ? p.ruleOf(track) : options.songRule();
		return CharLimits.lowestRank(p.trackRef(track), rule);
	}

	/** True when score_finalize made something here, whether or not the call means to change it. */
	private boolean finished() {
		return commonEnd || !signatures.isEmpty();
	}

	/** True when [start, end) sounds during the signature passage. */
	private boolean inPassage(long start, long end) {
		return start < passageEnd && end > passageStart;
	}

	/** The notes of the passage and how many there are of each. */
	private Map<Sound, Integer> inPassage(MMLTrack tr) {
		Map<Sound, Integer> s = new HashMap<>();
		for (Part part : Part.values()) {
			for (MMLNoteEvent e : tr.getMMLEventAtIndex(part.index()).getMMLNoteEventList()) {
				if (inPassage(e.getTickOffset(), e.getEndTick())) {
					s.merge(Sound.of(e), 1, Integer::sum);
				}
			}
		}
		return s;
	}

	/** Refuses a note that belongs to the signature or to the silent end padding (FINALIZED). */
	void checkNote(int track, MMLNoteEvent e) {
		checkPlace(track, e.getTickOffset(), e.getEndTick());
		if (!options.changeFinalized() && paddings.contains(e)) {
			throw padding(track);
		}
	}

	/** Refuses a new place for a note inside the signature passage (FINALIZED). */
	void checkPlace(int track, long start, long end) {
		if (!options.changeFinalized() && inPassage(start, end)) {
			throw signature(track);
		}
	}

	private static EngineException padding(int track) {
		return finalized(track, "score_finalize가 곡 끝을 맞추려고 둔 세기 0 음임 — 그대로 둔다");
	}

	private EngineException signature(int track) {
		MeasureMap map = p.measureMap();
		return finalized(track, "score_finalize의 시그니처(" + map.position(passageStart) + "부터 " + map.position(passageEnd)
				+ " 전까지)에 닿음 — 그 뒤만 고친다(마디 범위는 " + (map.measureOf(passageEnd - 1) + 1) + "마디부터)");
	}

	private static EngineException finalized(int track, String why) {
		return new EngineException(EngineException.FINALIZED, why + ". 일부러 바꾸려면 " + CHANGE, details("track", track));
	}

	/** How a call changes on purpose what score_finalize made. */
	private static final String CHANGE = "change_finalized: true를 주고, 다 고친 뒤 score_finalize를 다시 부를 것(시그니처가 남아 있으면 끝만 맞춤)";

	/**
	 * After the change: the signature and the common end are unchanged (FINALIZED, see the class comment for what that
	 * means), and no written track is further over its limit (OVER_LIMIT when that is refused).
	 *
	 * @param origin      new track number to the old ones it holds (none: a new track, several: merged)
	 * @param strict      refuse a growing overflow also when the score is not finished
	 * @param reportOnly  never refuse it: for a call that only trades places between the parts of a track, undone by the same
	 *                    call, where the overflow of one part is what makes room in another
	 */
	Checked check(IntFunction<List<Integer>> origin, boolean strict, boolean reportOnly) {
		List<String> touched = checkPlayers(origin);
		if (!options.changeFinalized()) {
			if (!signatures.isEmpty()) {
				checkSignature(origin);
			}
			checkPadding(origin);
			if (commonEnd) {
				checkEnds(origin);
			}
		}
		return checkLimits(origin, (strict || finished()) && !reportOnly, touched);
	}

	/** The number an agent knows the track by: a refused call leaves the old ones. */
	private static int known(int track, List<Integer> old) {
		return old.size() == 1 ? old.get(0) : track;
	}

	/** What the change gave to another instrument: refused, or the warnings of a call that may. A merge keeps the instrument and carries no song part. */
	private List<String> checkPlayers(IntFunction<List<Integer>> origin) {
		List<String> warnings = new ArrayList<>();
		for (int t = 1; t <= p.trackCount(); t++) {
			List<Integer> old = origin.apply(t);
			if (old.size() > 1 || old.size() == 1 && !finished()) {
				continue;
			}
			List<OpeningCues.Touched> l = OpeningCues.touched(p, t, old.isEmpty() ? null : uses.get(old.get(0)));
			if (!l.isEmpty() && !options.changeFinalized()) {
				throw new EngineException(EngineException.FINALIZED, l.get(0).why()
						+ ". 일부러 하려면 change_finalized: true를 줄 것(음은 하나도 바꾸지 않고 응답 warnings에 알림). 새 악기의 것이 필요하면 마무리하기 전 악보에서 악기를 바꾸고 score_finalize",
						details("track", known(t, old)));
			}
			l.forEach(x -> warnings.add(x.warning()));
		}
		return warnings;
	}

	private void checkSignature(IntFunction<List<Integer>> origin) {
		Set<Integer> signed = new HashSet<>();
		for (Map<String, Object> s : Finalize.signatures(p, true)) {
			if (signatures.stream().anyMatch(b -> b.get("measure").equals(s.get("measure")) && b.get("unit_ticks").equals(s.get("unit_ticks")))) {
				signed.add((Integer) s.get("track"));
			}
		}
		Set<Integer> had = new HashSet<>();
		for (Map<String, Object> s : signatures) { // in a part nobody plays it is no one's
			if (uses.get((Integer) s.get("track")).entrySet().stream().anyMatch(e -> e.getKey().key().equals(s.get("slot")) && e.getValue().played())) {
				had.add((Integer) s.get("track"));
			}
		}
		for (int t = 1; t <= p.trackCount(); t++) {
			List<Integer> old = origin.apply(t);
			Map<Sound, Integer> now = inPassage(p.trackRef(t));
			if (old.isEmpty() ? !now.isEmpty() && !(signed.contains(t) && total(now) == SIGNATURE_NOTES) : !sameSounds(now, old)) {
				throw signature(known(t, old));
			}
			if (!signed.contains(t) && old.stream().anyMatch(had::contains)) {
				throw finalized(known(t, old), "score_finalize의 시그니처가 더는 읽히지 않게 됨 — 아무것도 바꾸지 않음");
			}
		}
	}

	/** B, D, G and the long E. */
	private static final int SIGNATURE_NOTES = 4;

	private static int total(Map<Sound, Integer> m) {
		return m.values().stream().mapToInt(Integer::intValue).sum();
	}

	/** One source: every note exactly as often. Several (merged): at least as often as in one of them, at most as in all. */
	private boolean sameSounds(Map<Sound, Integer> now, List<Integer> old) {
		Map<Sound, Integer> least = new HashMap<>();
		Map<Sound, Integer> most = new HashMap<>();
		for (int o : old) {
			passages.get(o).forEach((s, n) -> {
				least.merge(s, n, Math::max);
				most.merge(s, n, Integer::sum);
			});
		}
		return now.keySet().equals(most.keySet()) && now.entrySet().stream()
				.allMatch(e -> e.getValue() >= least.get(e.getKey()) && e.getValue() <= most.get(e.getKey()));
	}

	private void checkPadding(IntFunction<List<Integer>> origin) {
		for (int t = 1; t <= p.trackCount(); t++) {
			List<Integer> old = origin.apply(t);
			List<Sound> had = old.size() == 1 ? pads.get(old.get(0)) : List.of();
			List<Sound> has = notes(p.trackRef(t));
			if (had.stream().anyMatch(s -> Collections.frequency(has, s) < Collections.frequency(had, s))) {
				throw padding(known(t, old));
			}
		}
	}

	private void checkEnds(IntFunction<List<Integer>> origin) {
		long now = scoreEnd(p);
		for (int t = 1; t <= p.trackCount(); t++) {
			long end = Finalize.trackEnd(p.trackRef(t));
			List<Integer> old = origin.apply(t);
			long was = old.stream().mapToLong(trackEnds::get).max().orElse(-1);
			boolean leaves = atEnd(was) && !atEnd(end);
			boolean moves = now != scoreEnd && (now > scoreEnd ? end == now : end != was);
			if (leaves || moves) { // a track that never came to the common end keeps its own
				MeasureMap map = p.measureMap();
				throw finalized(known(t, old), "트랙 " + known(t, old) + "의 끝이 " + (was < 0 ? "" : map.position(was) + "에서 ") + map.position(end)
						+ (was < 0 ? "이라" : "로 바뀌어") + " 함께 끝나던 곡 끝(" + map.position(scoreEnd) + ")과 어긋남");
			}
		}
		if (now != scoreEnd) { // no single track to name
			MeasureMap map = p.measureMap();
			throw finalized(1, "곡 끝이 " + map.position(now) + "로 바뀌어 함께 끝나던 곡 끝(" + map.position(scoreEnd) + ")과 어긋남");
		}
	}

	private static List<Sound> notes(MMLTrack tr) {
		List<Sound> l = new ArrayList<>();
		for (Part part : Part.values()) {
			tr.getMMLEventAtIndex(part.index()).getMMLNoteEventList().forEach(e -> l.add(Sound.of(e)));
		}
		return l;
	}

	private Checked checkLimits(IntFunction<List<Integer>> origin, boolean refuse, List<String> touched) {
		List<String> warnings = new ArrayList<>();
		List<String> fewer = new ArrayList<>();
		boolean all = !tempos.equals(tempos(p));
		for (int t = 1; t <= p.trackCount(); t++) {
			List<Integer> old = origin.apply(t);
			if (!all && !old.isEmpty() && old.stream().noneMatch(written::contains)) {
				continue;
			}
			List<CharLimits.Evaluation> before = old.stream().map(limits::get).toList();
			CharLimits.Evaluation now = p.rankCheck(t, options.rank(), options.songRule());
			Map<String, Object> over = new LinkedHashMap<>();
			List<String> text = new ArrayList<>();
			for (Map.Entry<String, CharLimits.PartLimit> e : now.parts().entrySet()) {
				String part = e.getKey();
				CharLimits.PartLimit l = e.getValue();
				if (l.overBy() <= before.stream().mapToInt(b -> b.parts().get(part).overBy()).max().orElse(0)) {
					continue;
				}
				int chars = before.stream().mapToInt(b -> b.parts().get(part).chars()).max().orElse(0);
				over.put(part, details("chars_before", chars, "chars", l.chars(), "limit", l.limit(), "over_by", l.overBy()));
				text.add(part + " " + chars + " → " + l.chars() + "자(한도 " + l.limit() + ")");
			}
			if (!over.isEmpty() && refuse) {
				throw new EngineException(EngineException.OVER_LIMIT, "글자 수 한도를 넘게 됨: 트랙 " + known(t, old) + " " + String.join(", ", text)
						+ " — 자리를 먼저 만들 것(score_fit_suggest)", details("track", known(t, old), "rank", now.rank(), "parts", over));
			}
			if (!over.isEmpty()) {
				warnings.add("rank_over: 트랙 " + t + " " + String.join(", ", text) + " (랭크 " + now.rank() + ", " + now.songRule() + ")");
			} else if (finished() && options.rank() == null && old.size() == 1) {
				CharLimits.Rank was = lowest.get(old.get(0));
				CharLimits.Rank low = lowestRank(t);
				if (was != null && low != null && CharLimits.ranks().indexOf(low) > CharLimits.ranks().indexOf(was)) {
					fewer.add("fewer_ranks: 트랙 " + t + "은 랭크 " + was.name() + "부터 들었는데 이제 랭크 " + low.name()
							+ "부터 듦 — 더 낮은 랭크로 연주할 악보면 rank를 주고 부를 것");
				}
			}
		}
		return new Checked(warnings, fewer, touched);
	}
}
