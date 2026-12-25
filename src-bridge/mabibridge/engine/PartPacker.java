package mabibridge.engine;

import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;

import jp.fourthline.mmlTools.MMLEventList;
import jp.fourthline.mmlTools.MMLTempoEvent;
import jp.fourthline.mmlTools.MMLTrack;
import jp.fourthline.mmlTools.MMLNoteEvent;
import jp.fourthline.mmlTools.MMLScore;
import mabibridge.midi.MeasureMap;

/** Exchanges whole phrases between two instrument slots at a time. Never cuts or rebuilds a note. */
public final class PartPacker {
	private PartPacker() {}

	public record Result(boolean ok, int track, boolean dryRun, boolean changed, boolean wouldChange,
			int reserveMelody, int targetOverBy, int blocks, boolean notesUnchanged,
			Map<String, Integer> charsBefore, Map<String, Integer> charsAfter,
			CharLimits.Evaluation rankBefore, CharLimits.Evaluation rankAfter,
			Integer snapshotId, Snapshots.SnapshotInfo snapshot, String note) {}

	record Plan(List<List<MMLNoteEvent>> notes, CharLimits.Evaluation evaluation, int blocks, String reason) {}

	// A multiset, including velocity-zero events. Written pitch preserves both electric guitar tone sets
	// even where their sounding pitches coincide. Keep song events in a separate namespace.
	private record Key(boolean song, int tick, int length, int pitch, int velocity, boolean mute, Object tuning) {}

	private static Map<Key, Integer> inventory(List<List<MMLNoteEvent>> notes) {
		Map<Key, Integer> counts = new HashMap<>();
		for (int i = 0; i < notes.size(); i++) {
			for (MMLNoteEvent n : notes.get(i)) {
				Key k = new Key(i == Part.SONG.index(), n.getTickOffset(), n.getTick(), n.getNote(), n.getVelocity(),
						n.isMute(), n.getTuningBase());
				counts.merge(k, 1, Integer::sum);
			}
		}
		return counts;
	}

	static final String TEMPO_WARNING = "tempo_boundary: 파트 교환으로 게임 MML의 실제 발음이 바뀜. 템포 변경 뒤 음의 뒷부분이 무음이 되거나 다시 들릴 수 있음";

	// The editor keeps a tied note where the game generator can write a silent tail.
	// Compare audible events from both generated texts, allowing pre-existing silent tails.
	static Map<?, Integer> gameNotes(MMLTrack track) {
		var lines = new ArrayList<List<MMLNoteEvent>>();
		String[] text = track.getMabiMMLArray();
		for (int i = 0; i < text.length; i++) {
			int offset = track.getStartOffset(i) - track.getAttackDelayCorrect(i);
			var notes = new MMLEventList(text[i], null, offset).getMMLNoteEventList();
			notes.removeIf(n -> n.getVelocity() == 0);
			lines.add(notes);
		}
		return inventory(lines);
	}

	static void verify(List<List<MMLNoteEvent>> before, List<List<MMLNoteEvent>> after) {
		if (!inventory(before).equals(inventory(after))) {
			throw new EngineException(EngineException.MML_GENERATE_FAILED, "파트 재배치 검증 실패: 음 수·시작·길이·음높이·세기가 달라져 적용하지 않음");
		}
		for (var line : after) {
			for (int i = 1; i < line.size(); i++) {
				if (line.get(i - 1).getEndTick() > line.get(i).getTickOffset()) {
					throw new EngineException(EngineException.MML_GENERATE_FAILED, "파트 안에서 음이 겹쳐 적용하지 않음");
				}
			}
		}
	}

	private static int excess(CharLimits.Evaluation ev, int i, int reserve) {
		var p = ev.parts().get(Part.ofIndex(i).key());
		return p.chars() - p.limit() + (i == 0 ? reserve : 0);
	}

	static int targetOver(CharLimits.Evaluation ev, int reserve) {
		return ev.overTotal() - ev.parts().get("melody").overBy() + Math.max(0, excess(ev, 0, reserve));
	}

	private record Cut(int a, int b, int measure, int pinned) {}
	private record Move(int a, int b, Cut start, Cut end, double transfer) {
		List<List<MMLNoteEvent>> apply(List<List<MMLNoteEvent>> lines) {
			var result = new ArrayList<>(lines);
			List<MMLNoteEvent> x = new ArrayList<>(lines.get(a));
			List<MMLNoteEvent> y = new ArrayList<>(lines.get(b));
			x.subList(start.a, end.a).clear();
			y.subList(start.b, end.b).clear();
			x.addAll(start.a, lines.get(b).subList(start.b, end.b));
			y.addAll(start.b, lines.get(a).subList(start.a, end.a));
			result.set(a, x);
			result.set(b, y);
			return result;
		}
	}

	/** A cut is legal when neither line has a note ringing across it. Exact end/start contact is legal. */
	private static List<Cut> cuts(List<MMLNoteEvent> a, List<MMLNoteEvent> b, MeasureMap map,
			List<MMLTempoEvent> pinnedTempos) {
		List<Cut> cuts = new ArrayList<>();
		int i = 0, j = 0, end = 0, pinned = 0;
		int sigA = 0, sigB = 0;
		while (i < a.size() || j < b.size()) {
			boolean first = j == b.size() || (i < a.size() && a.get(i).getTickOffset() <= b.get(j).getTickOffset());
			MMLNoteEvent n = first ? a.get(i) : b.get(j);
			if (n.getTickOffset() >= end) {
				cuts.add(new Cut(i, j, map.measureOf(n.getTickOffset()), pinned));
			}
			if (first && i >= sigA) sigA = i + Finalize.openingSignature(a, i, map);
			if (!first && j >= sigB) sigB = j + Finalize.openingSignature(b, j, map);
			if (Hygiene.tempoIn(pinnedTempos, n.getTickOffset() + 1L, n.getEndTick())
					|| n.isTuningNote() || n.getVelocity() == 0 || (first ? i < sigA : j < sigB)) {
				pinned++;
			}
			end = Math.max(end, n.getEndTick());
			if (first) {
				i++;
			} else {
				j++;
			}
		}
		cuts.add(new Cut(i, j, Integer.MAX_VALUE, pinned));
		return cuts;
	}

	/** Shortlist by estimated transfer only. Try bar-sized phrases and smaller exchanges for short/dense pieces. */
	private static List<Move> candidates(Plan plan, int a, int b, int reserve, MeasureMap map, MMLTrack track) {
		var ev = plan.evaluation;
		int need = excess(ev, a, reserve);
		int room = -excess(ev, b, reserve);
		var x = plan.notes.get(a);
		var y = plan.notes.get(b);
		if (need <= 0 || room <= 0 || x.isEmpty()) {
			return List.of();
		}
		double perA = (double) ev.parts().get(Part.ofIndex(a).key()).chars() / x.size();
		double perB = (double) ev.parts().get(Part.ofIndex(b).key()).chars() / Math.max(1, y.size());
		// Leave room for new rests and commands. Also try smaller blocks when the estimate is high.
		double target = Math.min(need + 12, room);
		double smaller = Math.min(target * 0.75, Math.max(1, room - 12));
		var cuts = cuts(x, y, map, (a == 0 || b == 0) && track.getOptTempoMelodyOnly()
				? track.getGlobalTempoList() : List.of());
		var moves = new LinkedHashSet<Move>();
		int last = cuts.size() - 1;
		for (int size : new int[] {4, 1, 2, 8, 16, 32}) {
			int j = 1;
			for (int i = 0; i < last; i++) {
				Cut start = cuts.get(i);
				while (j < last && cuts.get(j).measure < start.measure + size) {
					j++;
				}
				for (int k : new int[] {j, Math.min(i + size, last)}) {
					Cut end = cuts.get(k);
					if (start.pinned != end.pinned || start.a == end.a) {
						continue;
					}
					double transfer = (end.a - start.a) * perA - (end.b - start.b) * perB;
					moves.add(new Move(a, b, start, end, transfer));
				}
			}
		}
		var shortlist = new LinkedHashSet<Move>();
		for (double aim : new double[] { target, smaller }) {
			moves.stream().sorted(Comparator.comparingDouble(move -> Math.abs(move.transfer - aim)))
					.limit(4).forEachOrdered(shortlist::add);
		}
		return List.copyOf(shortlist);
	}

	// Compare with the start of the pass. A different candidate is an alternative, not the previous step.
	private static boolean improves(CharLimits.Evaluation current, CharLimits.Evaluation next, int reserve) {
		for (var part : current.parts().entrySet()) {
			if (next.parts().get(part.getKey()).overBy() > part.getValue().overBy()) {
				return false;
			}
		}
		return targetOver(next, reserve) < targetOver(current, reserve);
	}

	static Plan plan(MMLScore score, int track, List<List<MMLNoteEvent>> base, CharLimits.Evaluation before,
			InstrumentTable.Instrument inst, CharLimits.Rank rank, String rule, int reserve, MeasureMap map) {
		if (inst == null || Hygiene.isPercussion(inst.type()) || Hygiene.isDrumFill(inst.program())) {
			return new Plan(base, before, 0, "타악기 또는 미등록 악기는 그대로 둠. 드럼은 drum_fill·score_swap_parts 사용");
		}
		var slots = Hygiene.parts(null, inst, false);
		if (slots.size() < 2) {
			return new Plan(base, before, 0, "연주할 수 있는 악기 파트가 두 개 미만");
		}
		Plan best = new Plan(base, before, 0, "안전하게 옮겨 초과를 줄이는 구간을 찾지 못함");
		if (targetOver(before, reserve) == 0) {
			return new Plan(base, before, 0, "이미 목표 한도 안");
		}
		MMLScore work = TrackCopy.singleTrack(score, track - 1);
		MMLTrack wt = work.getTrack(0);
		TrackCopy.putNotes(wt, base);
		TrackCopy.generate(work, "score_pack_parts");
		var sounding = gameNotes(wt);
		// Bounded greedy search. Each accepted exchange must reduce measured overflow, never worsen rank.
		for (int pass = 0; pass < 8 && targetOver(best.evaluation, reserve) > 0; pass++) {
			Plan current = best;
			// Finish real overruns first. Only spend spare capacity on the optional melody reserve.
			int goal = current.evaluation.fits() ? reserve : 0;
			for (Part a : slots) {
				for (Part b : slots) {
					for (Move move : candidates(current, a.index(), b.index(), goal, map, wt)) {
						var lines = move.apply(current.notes);
						TrackCopy.putNotes(work.getTrack(0), lines);
						try {
							TrackCopy.generate(work, "score_pack_parts");
						} catch (EngineException failed) {
							if (!EngineException.MML_GENERATE_FAILED.equals(failed.code())) {
								throw failed;
							}
							continue; // e.g. a new rest too short to encode around a tempo change
						}
						var ev = CharLimits.evaluate(work.getTrack(0), rank, rule);
						if (improves(current.evaluation, ev, goal)
								&& targetOver(ev, goal) < targetOver(best.evaluation, goal)
								&& sounding.equals(gameNotes(wt))) {
							verify(base, TrackCopy.copyNotes(work.getTrack(0)));
							best = new Plan(lines, ev, pass + 1, "음표 그대로 구간 재배치");
							if (targetOver(ev, reserve) == 0) {
								return best;
							}
						}
					}
				}
			}
			if (best == current) {
				break;
			}
		}
		return best;
	}
}
