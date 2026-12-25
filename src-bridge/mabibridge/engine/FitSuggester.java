package mabibridge.engine;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import jp.fourthline.mmlTools.MMLNoteEvent;
import jp.fourthline.mmlTools.MMLScore;
import jp.fourthline.mmlTools.MMLTrack;
import mabibridge.midi.MeasureMap;

/**
 * {@code score_fit_suggest}: 글자 수 한도를 넘은 파트마다 {@link TransformOp} 후보 사다리를 <b>사본</b>에 하나씩 적용해
 * MML을 다시 만들어 보고(열린 악보는 바꾸지 않음), 사다리를 차례로 시험해 글자를 줄이는 단계만 누적한 계획을 만든다.
 * 수치는 {@code score_transform}과 같은 {@link TransformOp#apply}와 같은 생성기로 낸다.
 */
final class FitSuggester {

	/** 후보 사다리(가벼운 것부터). velocity_min_change의 delta 2 = ±1 세기 변화를 없앰(delta 1은 아무것도 바꾸지 않음). */
	static final List<TransformOp> LADDER = List.of(
			TransformOp.of(TransformOp.VELOCITY_MIN_CHANGE, Map.of("delta", 2)),
			TransformOp.of(TransformOp.VELOCITY_QUANTIZE, Map.of("step", 2)),
			TransformOp.of(TransformOp.LENGTH_GRID, Map.of("ticks", 12)),
			TransformOp.of(TransformOp.MIN_NOTE_LEN, Map.of("ticks", 12, "mode", "delete")),
			TransformOp.of(TransformOp.VELOCITY_QUANTIZE, Map.of("step", 3)),
			TransformOp.of(TransformOp.DROP_BELOW_VEL, Map.of("v", 2)),
			TransformOp.of(TransformOp.LENGTH_GRID, Map.of("ticks", 24)));

	/** 후보 하나(한 파트에만 적용). fitsAlone = 이 후보만으로 그 파트가 한도 안에 들어감. */
	public record Candidate(String op, Map<String, Object> params, int charsBefore, int charsAfter, int saved,
			int notesAffected, boolean fitsAlone, List<String> examples) {}

	/** 넘은 파트 하나. */
	public record PartFit(String part, int chars, int limit, int overBy, List<Candidate> candidates) {}

	/**
	 * 계획에 남긴 단계(누적). chars는 그 단계까지 적용한 뒤의 판정 글자 수, overPartsChars는 처음에 넘었던 파트들의
	 * 글자 수 합(단계를 남길지 정하는 값), overByParts는 그때 한도를 넘은 파트 → 넘은 글자 수, overTotal은 그 합.
	 */
	public record PlanStep(String op, Map<String, Object> params, List<String> parts, int notesAffected,
			Map<String, Integer> chars, int overPartsChars, boolean fits, Map<String, Integer> overByParts, int overTotal) {}

	/** 시험해 보고 버린 단계: 바뀐 음이 없거나 넘은 파트들의 글자 수 합이 줄지 않음(before → after). */
	public record Skipped(String op, Map<String, Object> params, int notesAffected, int overPartsCharsBefore,
			int overPartsCharsAfter, String reason) {}

	/**
	 * 계획. 사다리를 차례로 시험해 글자를 줄이는 단계만 누적한 것(steps)과 버린 단계(skipped). fits면 steps를 다 적용하면 한도 안,
	 * 아니면 남은 초과: overByParts(파트 → 넘은 글자 수), overTotal(합), remainingOverBy(= overTotal, 예전 이름).
	 * calls는 steps를 그대로 보낼 score_transform 인자들.
	 */
	public record Plan(boolean fits, List<PlanStep> steps, List<Skipped> skipped, Map<String, Integer> chars,
			Map<String, Integer> overByParts, int overTotal, int remainingOverBy, List<Map<String, Object>> calls,
			String note) {}

	/** One zero-loss step (no note added, removed, moved or re-pitched): its tool call and the state after it. */
	public record ZeroLossStep(String tool, Map<String, Object> args, int notesChanged, Map<String, Integer> chars,
			Map<String, Integer> overByParts, int overTotal, boolean fits) {}

	/**
	 * Zero-loss stage tried before the ladder: the part permutation (score_swap_parts) that cuts the overflow most, then
	 * packing before any length edits, with a second packing attempt after gap closing. If still over, try closing
	 * gaps on the original parts before swapping. Drums compare swaps and fill. calls = the same steps as {tool, args}.
	 */
	public record ZeroLoss(List<ZeroLossStep> steps, List<Map<String, Object>> calls, Map<String, Integer> chars,
			Map<String, Integer> overByParts, int overTotal, boolean fits, String note) {}

	/**
	 * 응답. plan = the lossy ladder on the unchanged track (as before 0.8.0). zeroLoss = the zero-loss stage;
	 * planAfterZeroLoss = the ladder computed after it (null when it is not needed). recommended = the calls to make in
	 * order ({tool, args}: zero-loss first, then score_transform), recommendedFits / recommendedChars = the result.
	 */
	public record FitSuggestion(int track, String name, String rank, String songRule, CharLimits.Evaluation before,
			List<String> over, List<PartFit> parts, Plan plan, List<Map<String, Object>> ladder, String text,
			ZeroLoss zeroLoss, Plan planAfterZeroLoss, List<Map<String, Object>> recommended, boolean recommendedFits,
			Map<String, Integer> recommendedChars) {}

	private FitSuggester() {}

	static FitSuggestion suggest(MMLScore score, int track, CharLimits.Rank rank, String rule, List<Part> only,
			MeasureMap map, InstrumentTable table, FinishedGuard.Body body) {
		MMLTrack orig = score.getTrack(track - 1);
		CharLimits.Evaluation before = CharLimits.evaluate(orig, rank, rule);
		List<Part> over = new ArrayList<>();
		for (Part p : Part.values()) {
			if (before.over().contains(p.key()) && (only == null || only.contains(p))) {
				over.add(p);
			}
		}
		List<String> overKeys = keys(over);
		List<Map<String, Object>> ladder = new ArrayList<>();
		for (TransformOp op : LADDER) {
			Map<String, Object> m = new LinkedHashMap<>();
			m.put("op", op.op());
			m.put("params", op.params());
			ladder.add(m);
		}
		if (over.isEmpty()) {
			String text = before.fits() ? "트랙 " + track + "은(는) 랭크 " + rank.name() + " " + rule + " 기준 한도 안이라 줄일 필요가 없음"
					: "고른 파트(" + keys(only) + ")는 한도 안. 넘은 파트: " + before.over();
			Plan plan = new Plan(before.fits(), List.of(), List.of(), judged(before), before.overByParts(), before.overTotal(),
					before.overTotal(), List.of(), text);
			return new FitSuggestion(track, orig.getTrackName(), rank.name(), before.songRule(), before, overKeys, List.of(),
					plan, ladder, text, null, null, List.of(), before.fits(), judged(before));
		}

		MMLScore work = TrackCopy.singleTrack(score, track - 1);
		MMLTrack wt = work.getTrack(0);
		List<List<MMLNoteEvent>> base = TrackCopy.copyNotes(orig);

		List<PartFit> parts = new ArrayList<>();
		for (Part p : over) {
			CharLimits.PartLimit pl = before.parts().get(p.key());
			List<Candidate> cands = new ArrayList<>();
			for (TransformOp op : LADDER) {
				TrackCopy.putNotes(wt, base);
				List<TransformOp.Change> ch = op.apply(p.key(), wt.getMMLEventAtIndex(p.index()).getMMLNoteEventList(),
						map.measureStart(body.fromMeasure()), Long.MAX_VALUE, map);
				if (!generates(work)) {
					// the rung leaves a length MML cannot write (e.g. a 12-tick grid on triplet notes): report, do not fail
					List<String> ex = new ArrayList<>(examples(ch, 2));
					ex.add(0, NOT_WRITABLE);
					cands.add(new Candidate(op.op(), op.params(), pl.chars(), pl.chars(), 0, ch.size(), false, ex));
					continue;
				}
				CharLimits.Evaluation ev = CharLimits.evaluate(wt, rank, rule);
				CharLimits.PartLimit after = ev.parts().get(p.key());
				cands.add(new Candidate(op.op(), op.params(), pl.chars(), after.chars(), pl.chars() - after.chars(),
						ch.size(), after.overBy() == 0, examples(ch, 3)));
			}
			parts.add(new PartFit(p.key(), pl.chars(), pl.limit(), pl.overBy(), cands));
		}

		Plan plan = ladderPlan(work, wt, base, over, before, rank, rule, track, map, body);

		// zero-loss stage first (part swap, gap closing / drum fill), then the ladder from there
		InstrumentTable.Instrument inst = table == null ? null : table.get(orig.getProgram());
		ZeroLossRun zr = zeroLoss(score, track, base, before, rank, rule, only, inst, table, map);
		ZeroLoss zl = zr.result();
		List<List<MMLNoteEvent>> zlNotes = zr.notes();
		Plan after = null;
		List<Map<String, Object>> recommended = new ArrayList<>(zl.calls());
		boolean recFits;
		Map<String, Integer> recChars;
		if (zl.steps().isEmpty()) {
			for (Map<String, Object> c : plan.calls()) {
				recommended.add(call("score_transform", c));
			}
			recFits = plan.fits();
			recChars = plan.chars();
		} else if (zl.fits()) {
			recFits = true;
			recChars = zl.chars();
		} else {
			MMLScore w2 = TrackCopy.singleTrack(score, track - 1);
			MMLTrack wt2 = w2.getTrack(0);
			TrackCopy.putNotes(wt2, zlNotes);
			TrackCopy.generate(w2, "score_fit_suggest");
			CharLimits.Evaluation zev = CharLimits.evaluate(wt2, rank, rule);
			List<Part> over2 = new ArrayList<>();
			for (Part p : Part.values()) {
				if (zev.over().contains(p.key()) && (only == null || only.contains(p))) {
					over2.add(p);
				}
			}
			after = over2.isEmpty() ? null : ladderPlan(w2, wt2, zlNotes, over2, zev, rank, rule, track, map, body);
			if (after != null) {
				for (Map<String, Object> c : after.calls()) {
					recommended.add(call("score_transform", c));
				}
				recFits = after.fits();
				recChars = after.chars();
			} else {
				recFits = zev.fits();
				recChars = judged(zev);
			}
		}
		String note = plan.note();
		StringBuilder text = new StringBuilder();
		text.append("트랙 ").append(track).append(" 랭크 ").append(rank.name()).append(' ').append(before.songRule()).append(": ")
				.append(before.overText()).append("(합 ").append(before.overTotal()).append("자; ");
		for (int i = 0; i < parts.size(); i++) {
			PartFit pf = parts.get(i);
			if (i > 0) {
				text.append(", ");
			}
			text.append(pf.part()).append(' ').append(pf.chars()).append('/').append(pf.limit());
		}
		text.append("). ").append(note);
		if (!zl.steps().isEmpty()) {
			text.append(" / 음을 지우지 않는 단계 먼저: ").append(zl.note());
			if (after != null) {
				text.append(" 그 뒤 사다리: ").append(after.note());
			}
			text.append(" → recommended ").append(recommended.size()).append("번 호출, ").append(recFits ? "한도 안" : "한도 초과 남음");
		}
		if (recommended.stream().anyMatch(c -> c.get("tool").equals("score_transform"))) {
			text.append(". score_transform은 세기를 바꾸거나 음을 지울 수 있고 length_grid는 음 길이를 바꿈");
		}
		return new FitSuggestion(track, orig.getTrackName(), rank.name(), before.songRule(), before, overKeys, parts, plan,
				ladder, text.toString(), zl, after, recommended, recFits, recChars);
	}

	/** Reason of a rung whose result MabiIcco cannot write (lengths under 6 ticks after the change). */
	static final String NOT_WRITABLE = "MML로 쓸 수 없는 길이가 생김(셋잇단 음에 6틱 격자 등)";

	/** Generates the work copy; false when the generator refuses the notes (the copy is then not usable). */
	private static boolean generates(MMLScore work) {
		try {
			TrackCopy.generate(work, "score_fit_suggest");
			return true;
		} catch (EngineException e) {
			if (EngineException.MML_GENERATE_FAILED.equals(e.code())) {
				return false;
			}
			throw e;
		}
	}

	private static Map<String, Object> call(String tool, Map<String, Object> args) {
		Map<String, Object> m = new LinkedHashMap<>();
		m.put("tool", tool);
		m.put("args", args);
		return m;
	}

	/**
	 * The ladder (greedy), after the signature of a finished score: every rung is tried on all {@code over} parts, up to the
	 * measure before the last note where it would else take the track away from the common end; it is kept only when the
	 * characters of those parts shrink (in a finished score: and none of them gets longer, which score_transform refuses),
	 * and the plan stops when the track fits. {@code start} = evaluation of {@code base}.
	 */
	private static Plan ladderPlan(MMLScore work, MMLTrack wt, List<List<MMLNoteEvent>> base, List<Part> over,
			CharLimits.Evaluation start, CharLimits.Rank rank, String rule, int track, MeasureMap map,
			FinishedGuard.Body body) {
		List<String> overKeys = keys(over);
		List<List<MMLNoteEvent>> cur = base;
		List<PlanStep> steps = new ArrayList<>();
		List<Integer> lastMeasures = new ArrayList<>(); // of each step; null = to the end
		List<Skipped> skipped = new ArrayList<>();
		CharLimits.Evaluation ev = start;
		int total = overTotal(start, over);
		for (TransformOp op : LADDER) {
			TrackCopy.putNotes(wt, cur);
			int n = rung(op, wt, over, map, body.fromMeasure(), null);
			Integer to = null;
			if (body.leaves(Finalize.trackEnd(wt))) {
				TrackCopy.putNotes(wt, cur);
				to = map.measureOf(lastStart(wt)) - 1;
				n = to < body.fromMeasure() ? 0 : rung(op, wt, over, map, body.fromMeasure(), to);
				if (body.leaves(Finalize.trackEnd(wt))) {
					TrackCopy.putNotes(wt, cur);
					n = 0;
				}
			}
			if (!generates(work)) {
				skipped.add(new Skipped(op.op(), op.params(), n, total, total, NOT_WRITABLE));
				continue;
			}
			CharLimits.Evaluation tryEv = CharLimits.evaluate(wt, rank, rule);
			int tryTotal = overTotal(tryEv, over);
			if (n == 0 || tryTotal >= total) {
				skipped.add(new Skipped(op.op(), op.params(), n, total, tryTotal,
						n == 0 ? "바뀐 음 없음" : (tryTotal == total ? "글자 수가 줄지 않음" : "글자 수가 늚")));
				continue;
			}
			if (body.finished() && longer(over, ev, tryEv)) {
				skipped.add(new Skipped(op.op(), op.params(), n, total, tryTotal, "길어지는 파트가 있음(마무리한 악보라 OVER_LIMIT)"));
				continue;
			}
			cur = TrackCopy.copyNotes(wt);
			ev = tryEv;
			total = tryTotal;
			steps.add(new PlanStep(op.op(), op.params(), overKeys, n, judged(ev), total, ev.fits(), ev.overByParts(),
					ev.overTotal()));
			lastMeasures.add(to);
			if (ev.fits()) {
				break;
			}
		}
		List<Map<String, Object>> calls = new ArrayList<>();
		for (int i = 0; i < steps.size(); i++) {
			PlanStep st = steps.get(i);
			Map<String, Object> c = new LinkedHashMap<>();
			c.put("track", track);
			c.put("parts", st.parts());
			if (body.fromMeasure() > 1) { // a finished score: its signature is not the transform's to change
				c.put("from_measure", body.fromMeasure());
			}
			if (lastMeasures.get(i) != null) {
				c.put("to_measure", lastMeasures.get(i));
			}
			c.put("op", st.op());
			c.put("params", st.params());
			calls.add(c);
		}
		String note;
		if (ev.fits()) {
			note = "사다리에서 글자를 줄이는 " + steps.size() + "단계를 " + overKeys + "에 차례로 적용하면 랭크 " + rank.name() + " "
					+ start.songRule() + " 한도 안(" + charsText(ev, over) + ")";
		} else {
			note = (steps.isEmpty() ? "사다리에서 글자를 줄이는 단계가 없어 그대로 "
					: "사다리에서 글자를 줄이는 " + steps.size() + "단계를 모두 적용해도 ") + ev.overText() + "(합 " + ev.overTotal() + "자, "
					+ charsText(ev, over) + "). score_split_sheets로 장을 나누거나 음을 줄일 것";
		}
		return new Plan(ev.fits(), steps, skipped, judged(ev), ev.overByParts(), ev.overTotal(), ev.overTotal(), calls,
				note);
	}

	private static boolean longer(List<Part> parts, CharLimits.Evaluation was, CharLimits.Evaluation now) {
		return parts.stream().anyMatch(p -> now.parts().get(p.key()).chars() > was.parts().get(p.key()).chars());
	}

	private static int rung(TransformOp op, MMLTrack wt, List<Part> over, MeasureMap map, int from, Integer to) {
		int n = 0;
		for (Part p : over) {
			n += op.apply(p.key(), wt.getMMLEventAtIndex(p.index()).getMMLNoteEventList(), map.measureStart(from),
					to == null ? Long.MAX_VALUE : map.measureEnd(to), map).size();
		}
		return n;
	}

	/** Start of the first note that sounds to the end of the track. */
	private static long lastStart(MMLTrack t) {
		long end = Finalize.trackEnd(t);
		long start = end;
		for (Part p : Part.values()) {
			for (MMLNoteEvent e : t.getMMLEventAtIndex(p.index()).getMMLNoteEventList()) {
				if (end - e.getEndTick() <= Finalize.PAD_LEN) {
					start = Math.min(start, e.getTickOffset());
				}
			}
		}
		return start;
	}

	/** Zero-loss result and the notes after it. */
	private record ZeroLossRun(ZeroLoss result, List<List<MMLNoteEvent>> notes) {}

	/** A simulated prefix of the actual calls. Each alternative starts from the same untouched notes. */
	private record Stage(List<List<MMLNoteEvent>> notes, CharLimits.Evaluation ev, List<ZeroLossStep> steps,
			boolean changedSound) {
		Stage then(String tool, Map<String, Object> args, int count, List<List<MMLNoteEvent>> next,
				CharLimits.Evaluation after, boolean warn) {
			var seq = new ArrayList<>(steps);
			seq.add(new ZeroLossStep(tool, args, count, judged(after), after.overByParts(), after.overTotal(), after.fits()));
			return new Stage(next, after, seq, changedSound || warn);
		}

		Stage better(Stage other) {
			return other.ev.overTotal() < ev.overTotal() ? other : this;
		}
	}

	private static Stage swap(MMLScore score, int track, Stage start, int idx, CharLimits.Rank rank, String rule) {
		if (idx < 0) return start;
		var w = TrackCopy.singleTrack(score, track - 1);
		var wt = w.getTrack(0);
		// Compare the swap with the sound immediately before it, including any gap extensions.
		if (!start.steps.isEmpty()) {
			TrackCopy.putNotes(wt, start.notes);
			if (!generates(w)) return start;
		}
		var sounding = PartPacker.gameNotes(start.steps.isEmpty() ? score.getTrack(track - 1) : wt);
		Stage cur = start;
		for (var sw : ScoreAudit.swapNames(idx)) {
			var next = new ArrayList<>(cur.notes);
			java.util.Collections.swap(next, Part.of(sw.get(0)).index(), Part.of(sw.get(1)).index());
			TrackCopy.putNotes(wt, next);
			if (!generates(w)) return start;
			var args = Map.<String, Object>of("track", track, "a", sw.get(0), "b", sw.get(1));
			cur = cur.then("score_swap_parts", args, 0, next, CharLimits.evaluate(wt, rank, rule),
					!sounding.equals(PartPacker.gameNotes(wt)));
		}
		return cur;
	}

	private static Stage pack(MMLScore score, int track, Stage cur, CharLimits.Rank rank, String rule,
			InstrumentTable.Instrument inst, MeasureMap map) {
		if (cur.ev.fits()) return cur;
		var plan = PartPacker.plan(score, track, cur.notes, cur.ev, inst, rank, rule, 0, map);
		if (plan.blocks() == 0) return cur;
		var args = Map.<String, Object>of("track", track, "rank", rank.name(), "song_rule", rule, "dry_run", false);
		return cur.then("score_pack_parts", args, 0, plan.notes(), plan.evaluation(), false);
	}

	private static Stage closeGaps(MMLScore score, int track, Stage cur, CharLimits.Rank rank, String rule,
			List<Part> parts, boolean perc, InstrumentTable table, MeasureMap map) {
		if (cur.ev.fits() || parts.isEmpty()) return cur;
		var w = TrackCopy.singleTrack(score, track - 1);
		String mode = perc ? Hygiene.MODE_DRUM_FILL : Hygiene.MODE_GAPS;
		// A discarded extension may have blocked a later part through unison_clash.
		// Re-run on the exact requested subset until no more parts drop out.
		while (!parts.isEmpty()) {
			var o = Hygiene.run(w, cur.notes, parts, 0, Long.MAX_VALUE, null, mode, true, table, map);
			var kept = o.reports().values().stream().filter(r -> r.applied() && r.charsAfter() < r.charsBefore())
					.map(r -> Part.of(r.part())).toList();
			if (kept.size() == parts.size()) {
				var args = Map.<String, Object>of("track", track, "parts", keys(kept), "mode", mode, "dry_run", false);
				return cur.then("score_close_gaps", args, o.changed(), o.notes(), CharLimits.evaluate(w.getTrack(0), rank, rule), false);
			}
			parts = kept;
		}
		return cur;
	}

	private static ZeroLossRun zeroLoss(MMLScore score, int track, List<List<MMLNoteEvent>> base,
			CharLimits.Evaluation before, CharLimits.Rank rank, String rule, List<Part> only, InstrumentTable.Instrument inst,
			InstrumentTable table, MeasureMap map) {
		boolean perc = Hygiene.isDrumFill(score.getTrack(track - 1).getProgram());
		List<Part> parts = table == null ? List.of() : Hygiene.parts(null, inst, false).stream()
				.filter(p -> only == null || only.contains(p)).toList();
		Stage start = new Stage(base, before, List.of(), false);
		Stage best = start;
		if (only == null) {
			int[] sw = ScoreAudit.bestSwap(score, track, base, inst, rank, rule);
			if (sw[1] < before.overTotal()) best = swap(score, track, start, sw[0], rank, rule);
		}
		if (perc && !best.ev.fits()) {
			// Keep the drum comparison (none, swap, fill, both), but replay any swaps before filling.
			Stage filled = closeGaps(score, track, start, rank, rule, parts, true, table, map);
			best = best.better(filled);
			if (only == null && filled != start && !best.ev.fits()) {
				int[] sw = ScoreAudit.bestSwap(score, track, filled.notes, inst, rank, rule);
				Stage swapped = swap(score, track, start, sw[0], rank, rule);
				best = best.better(closeGaps(score, track, swapped, rank, rule, parts, true, table, map));
			}
		} else if (!perc) {
			if (only == null) best = pack(score, track, best, rank, rule, inst, map);
			Stage filled = closeGaps(score, track, best, rank, rule, parts, false, table, map);
			Stage packed = filled != best && only == null ? pack(score, track, filled, rank, rule, inst, map) : filled;
			boolean fromStart = best == start;
			best = best.better(packed);
			if (only == null && !best.ev.fits()) {
				// A pinned block can prevent packing even when the shortened parts fit in another order.
				Stage gaps = fromStart ? filled : closeGaps(score, track, start, rank, rule, parts, false, table, map);
				if (gaps != start) {
					int[] sw = ScoreAudit.bestSwap(score, track, gaps.notes, inst, rank, rule);
					best = best.better(gaps);
					if (sw[1] < best.ev.overTotal()) best = best.better(swap(score, track, gaps, sw[0], rank, rule));
				}
			}
		}
		var steps = best.steps;
		var calls = steps.stream().map(st -> call(st.tool(), st.args())).toList();
		var ev = best.ev;
		String note;
		if (steps.isEmpty()) {
			note = "음을 지우거나 옮기지 않는 단계(파트 바꾸기, 쉼표 메우기, 구간 재배치)로는 초과가 줄지 않음";
		} else {
			StringBuilder sb = new StringBuilder();
			for (ZeroLossStep st : steps) {
				sb.append(sb.length() == 0 ? "" : " → ").append(st.tool()).append(st.args().containsKey("a")
						? " " + st.args().get("a") + "↔" + st.args().get("b") : st.args().containsKey("parts") ? " " + st.args().get("parts") : "");
			}
			note = sb + ": 초과 " + before.overTotal() + "자 → " + ev.overTotal() + "자" + (ev.fits() ? "(한도 안)" : "")
					+ ", 음 시작·음높이·세기·음 수는 그대로";
			if (steps.stream().anyMatch(st -> st.tool().equals("score_close_gaps"))) {
				note += perc ? ". score_close_gaps(drum_fill)는 음 길이를 늘리거나 줄임" : ". score_close_gaps는 음 길이를 늘림";
			}
		}
		if (best.changedSound) {
			note += ". " + PartPacker.TEMPO_WARNING;
		}
		return new ZeroLossRun(new ZeroLoss(steps, calls, judged(ev), ev.overByParts(), ev.overTotal(), ev.fits(), note), best.notes);
	}

	/** 넘은 파트들의 판정 글자 수 합. */
	private static int overTotal(CharLimits.Evaluation ev, List<Part> over) {
		int t = 0;
		for (Part p : over) {
			t += ev.parts().get(p.key()).chars();
		}
		return t;
	}

	static Map<String, Integer> judged(CharLimits.Evaluation ev) {
		Map<String, Integer> m = new LinkedHashMap<>();
		for (Map.Entry<String, CharLimits.PartLimit> e : ev.parts().entrySet()) {
			m.put(e.getKey(), e.getValue().chars());
		}
		return m;
	}

	private static String charsText(CharLimits.Evaluation ev, List<Part> parts) {
		StringBuilder sb = new StringBuilder();
		for (Part p : parts) {
			CharLimits.PartLimit pl = ev.parts().get(p.key());
			if (sb.length() > 0) {
				sb.append(", ");
			}
			sb.append(p.key()).append(' ').append(pl.chars()).append('/').append(pl.limit());
		}
		return sb.toString();
	}

	static List<String> examples(List<TransformOp.Change> ch, int n) {
		List<String> l = new ArrayList<>();
		for (int i = 0; i < Math.min(n, ch.size()); i++) {
			TransformOp.Change c = ch.get(i);
			String what = switch (c.change()) {
			case "velocity" -> "v" + c.from() + "→v" + c.to();
			case "length" -> c.from() + "→" + c.to() + "틱";
			default -> "지움";
			};
			l.add(c.pos() + " " + c.name() + " " + what);
		}
		return l;
	}

	private static List<String> keys(List<Part> ps) {
		List<String> l = new ArrayList<>();
		if (ps != null) {
			for (Part p : ps) {
				l.add(p.key());
			}
		}
		return l;
	}
}
