package mabibridge.engine;

import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeSet;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import jp.fourthline.mmlTools.MMLNoteEvent;
import jp.fourthline.mmlTools.MMLScore;
import jp.fourthline.mmlTools.MMLTempoEvent;
import jp.fourthline.mmlTools.MMLTrack;
import mabibridge.midi.MeasureMap;

/**
 * {@code score_audit}: read-only static audit. Every finding carries a code, a severity (error = wrong in the game as
 * documented, warning = likely problem, info = a saving or a hint), track / part / measures and the tool that fixes
 * it. Only rules documented for this project are checked (in-game velocity floors, microphone cutoff and range, silent
 * written ranges, measured hold times); thresholds of the hygiene checks are parameters.
 */
public final class ScoreAudit {

	public static final String ERROR = "error";
	public static final String WARNING = "warning";
	public static final String INFO = "info";

	/** Drum 27 keys of class hat / ride (drum27_keys.json: 55 open hat, 57 pedal hat, 59 closed hat, 64 ride, 65 ride cup). */
	static final Set<Integer> HAT_RIDE_KEYS = Set.of(55, 57, 59, 64, 65);
	static final int KICK = 41;
	/** Layers that make the kick audible in the game: low tom 43, ghost snare 50. */
	static final Set<Integer> KICK_LAYERS = Set.of(43, 50);
	static final int PIANO = 21;
	static final int MIC_FEMALE = 121;
	/** velocity_floor names every sounding note of these instruments below this velocity. */
	private static final Map<Integer, Integer> FLOORS = Map.of(PIANO, 8, MIC_FEMALE, 9);

	/** The velocity below which velocity_floor warns about any note of this instrument, or null. */
	static Integer floor(int program) {
		return FLOORS.get(program);
	}
	static final int DRUM = 27;
	/** v commands per part from which velocity churn is reported. */
	static final int CHURN_MIN = 10;
	/** A note is reported when it is written this much longer than its instrument sounds ({@link HoldTime}). */
	static final double HOLD_MARGIN_SEC = 0.25;
	/** Longest notes shown per finding of that check. */
	static final int HOLD_EXAMPLES = 3;

	private static final Pattern V_CMD = Pattern.compile("v\\d{1,2}");

	/**
	 * Options. strayMaxLen: longest note counted as stray (ticks); strayIsolation: rest needed on both sides;
	 * examples: positions listed per finding; maxGap: max_gap_ticks of the micro-gap estimate (null = defaults).
	 */
	public record Options(int strayMaxLen, int strayIsolation, int examples, Integer maxGap) {}

	public static final Options DEFAULTS = new Options(12, 96, 10, null);

	/** One finding (grouped per code, track and part). */
	public record Finding(String code, String severity, int track, String part, int count, String firstPos,
			List<Integer> measures, String message, String fixTool, Map<String, Object> details) {}

	/** One audited track. */
	public record TrackLine(int track, String name, int program, String instrument, String type, Map<String, Integer> chars,
			boolean fits, Map<String, Integer> overByParts) {}

	/**
	 * Whether the instrument range check (out_of_range) ran. dlsLoaded: the Mabinogi DLS was read (score_audit reads it
	 * first unless dls: false); dlsError: why it could not be read; sources: where the checked ranges came from ("dls",
	 * "properties"); programsWithoutRange: programs of the checked parts with no known range (no out_of_range check for
	 * them); ran: at least one checked part had a range.
	 */
	public record RangeCheck(boolean ran, boolean dlsLoaded, String dlsError, List<String> sources,
			List<Integer> programsChecked, List<Integer> programsWithoutRange, String note) {}

	/** Response. */
	public record Result(String rank, String songRule, Options options, int tracksChecked, Map<String, Integer> counts,
			List<Finding> findings, List<TrackLine> tracks, RangeCheck rangeCheck, String text) {}

	private ScoreAudit() {}

	static Result run(Project p, Integer only, CharLimits.Rank rank, String rule, Options o, String dlsError) {
		MMLScore score = p.score();
		java.util.TreeSet<Integer> checked = new java.util.TreeSet<>();
		java.util.TreeSet<Integer> noRange = new java.util.TreeSet<>();
		java.util.TreeSet<String> sources = new java.util.TreeSet<>();
		MeasureMap map = p.measureMap();
		InstrumentTable table = p.engine().instrumentTable();
		List<Finding> out = new ArrayList<>();
		List<TrackLine> lines = new ArrayList<>();
		List<Map<String, Object>> signatures = Finalize.ownSignatures(p);
		List<OpeningCues.Cue> misfits = OpeningCues.misfits(p);
		int from = only == null ? 1 : only;
		int to = only == null ? score.getTrackCount() : only;
		for (int n = from; n <= to; n++) {
			MMLTrack t = score.getTrack(n - 1);
			InstrumentTable.Instrument inst = table.get(t.getProgram());
			String type = inst == null ? null : inst.type();
			String ru = rule == null ? p.ruleOf(n) : CharLimits.checkRule(rule);
			CharLimits.Evaluation ev = CharLimits.evaluate(t, rank, ru);
			Map<String, Integer> chars = new LinkedHashMap<>();
			for (Map.Entry<String, CharLimits.PartLimit> e : ev.parts().entrySet()) {
				chars.put(e.getKey(), e.getValue().chars());
			}
			lines.add(new TrackLine(n, t.getTrackName(), t.getProgram(), inst == null ? null : inst.name(), type, chars,
					ev.fits(), ev.overByParts()));
			Ctx c = new Ctx(n, t, inst, type, map, score.getTempoEventList(), o, out);
			rankAndSlots(c, score, ev, rank, ru, table);
			savings(c, score, ev, rank, ru, table);
			stray(c);
			velocityFloors(c);
			micNotes(c);
			heldTooLong(c, signatures);
			misfits(c, p, misfits);
			ranges(c, table, checked, noRange, sources);
			churn(c, ev);
			unison(c, p);
			tempoMid(c, score);
		}
		out.sort(Comparator.comparingInt((Finding f) -> sev(f.severity())).thenComparingInt(Finding::track)
				.thenComparing(f -> f.part() == null ? "" : f.part()).thenComparing(Finding::code));
		Map<String, Integer> counts = new LinkedHashMap<>();
		counts.put(ERROR, 0);
		counts.put(WARNING, 0);
		counts.put(INFO, 0);
		for (Finding f : out) {
			counts.merge(f.severity(), 1, Integer::sum);
		}
		StringBuilder text = new StringBuilder();
		text.append("error ").append(counts.get(ERROR)).append(", warning ").append(counts.get(WARNING)).append(", info ")
				.append(counts.get(INFO)).append("(랭크 ").append(rank.name()).append(")");
		List<String> over = new ArrayList<>();
		for (TrackLine l : lines) {
			if (!l.fits()) {
				over.add("T" + l.track() + " " + l.overByParts());
			}
		}
		text.append(over.isEmpty() ? ". 모든 트랙이 한 장에 듦" : ". 한도 초과: " + String.join(", ", over));
		boolean dls = dlsError == null;
		boolean ran = checked.size() > noRange.size();
		String note = "음역 검사: " + (sources.isEmpty() ? "음역을 아는 악기 없음" : String.join("·", sources) + " 음역")
				+ (dls ? "" : "(DLS를 읽지 않음: " + dlsError + ")")
				+ (noRange.isEmpty() ? "" : ", 음역을 모르는 악기 " + noRange + "는 out_of_range 검사를 하지 않음")
				+ (checked.isEmpty() ? " — 음이 있는 파트 없음" : "");
		if (!noRange.isEmpty() || !dls) {
			text.append(". ").append(note);
		}
		RangeCheck rc = new RangeCheck(ran, dls, dlsError, List.copyOf(sources), List.copyOf(checked), List.copyOf(noRange),
				note);
		return new Result(rank.name(), rule, o, lines.size(), counts, out, lines, rc, text.toString());
	}

	private static int sev(String s) {
		return switch (s) {
		case ERROR -> 0;
		case WARNING -> 1;
		default -> 2;
		};
	}

	/** Per-track context and a collector that groups positions per (code, part). */
	private static final class Ctx {
		final int n;
		final MMLTrack t;
		final InstrumentTable.Instrument inst;
		final String type;
		final MeasureMap map;
		final List<MMLTempoEvent> tempos;
		final Options o;
		final List<Finding> out;

		Ctx(int n, MMLTrack t, InstrumentTable.Instrument inst, String type, MeasureMap map, List<MMLTempoEvent> tempos,
				Options o, List<Finding> out) {
			this.n = n;
			this.t = t;
			this.inst = inst;
			this.type = type;
			this.map = map;
			this.tempos = tempos;
			this.o = o;
			this.out = out;
		}

		List<MMLNoteEvent> notes(Part p) {
			return t.getMMLEventAtIndex(p.index()).getMMLNoteEventList();
		}

		int prog(Part p) {
			return SoundingPitch.programFor(t.getProgram(), t.getSongProgram(), p, type);
		}

		/** Parts that carry notes and are played (song only with a song-capable instrument or song program). */
		List<Part> parts() {
			List<Part> l = new ArrayList<>();
			for (Part p : Part.values()) {
				if (!notes(p).isEmpty()) {
					l.add(p);
				}
			}
			return l;
		}

		void add(String code, String severity, Part part, List<MMLNoteEvent> hits, String message, String fix,
				Map<String, Object> extra) {
			if (hits.isEmpty()) {
				return;
			}
			TreeSet<Integer> ms = new TreeSet<>();
			List<Map<String, Object>> ex = new ArrayList<>();
			for (MMLNoteEvent e : hits) {
				ms.add(map.measureOf(e.getTickOffset()));
				if (ex.size() < o.examples()) {
					Map<String, Object> m = new LinkedHashMap<>();
					m.put("tick", e.getTickOffset());
					m.put("pos", map.position(e.getTickOffset()).toString());
					m.put("len", e.getTick());
					m.put("pitch", e.getNote() + 12);
					m.put("name", NoteSpec.pitchName(e.getNote() + 12));
					m.put("vel", e.getVelocity());
					ex.add(m);
				}
			}
			Map<String, Object> d = new LinkedHashMap<>();
			if (extra != null) {
				d.putAll(extra);
			}
			d.put("examples", ex);
			List<Integer> measures = new ArrayList<>(ms).subList(0, Math.min(o.examples(), ms.size()));
			MMLNoteEvent first = hits.get(0);
			out.add(new Finding(code, severity, n, part == null ? null : part.key(), hits.size(),
					map.position(first.getTickOffset()).toString(), List.copyOf(measures), message, fix, d));
		}

		void addPlain(String code, String severity, Part part, int count, String message, String fix,
				Map<String, Object> details) {
			out.add(new Finding(code, severity, n, part == null ? null : part.key(), count, null, List.of(), message, fix,
					details));
		}
	}

	// ======================================================================
	// (e) characters over the rank limit, slot inversion
	// ======================================================================

	/** Swap sequences tried for slot inversion: three transpositions and the two 3-cycles. */
	static final int[][][] SWAPS = { { { 0, 1 } }, { { 0, 2 } }, { { 1, 2 } }, { { 0, 1 }, { 1, 2 } }, { { 0, 1 }, { 0, 2 } } };

	/** Best swap sequence on a copy: {index into SWAPS or -1, overTotal after}. */
	static int[] bestSwap(MMLScore score, int n, List<List<MMLNoteEvent>> base, InstrumentTable.Instrument inst,
			CharLimits.Rank rank, String rule) {
		MMLScore work = TrackCopy.singleTrack(score, n - 1);
		MMLTrack wt = work.getTrack(0);
		int bestIdx = -1;
		int bestOver = Integer.MAX_VALUE;
		int bestFitsIdx = -1;
		for (int s = 0; s < SWAPS.length; s++) {
			boolean allowed = true;
			for (int[] sw : SWAPS[s]) {
				if (inst != null && (!inst.allowsPart(Part.ofIndex(sw[0])) || !inst.allowsPart(Part.ofIndex(sw[1])))) {
					allowed = false;
				}
			}
			if (!allowed) {
				continue;
			}
			List<List<MMLNoteEvent>> notes = new ArrayList<>(base);
			for (int[] sw : SWAPS[s]) {
				List<MMLNoteEvent> a = notes.get(sw[0]);
				notes.set(sw[0], notes.get(sw[1]));
				notes.set(sw[1], a);
			}
			TrackCopy.putNotes(wt, notes);
			TrackCopy.generate(work, "score_audit");
			CharLimits.Evaluation ev = CharLimits.evaluate(wt, rank, rule);
			if (ev.overTotal() < bestOver) {
				bestOver = ev.overTotal();
				bestIdx = s;
			}
			if (ev.fits() && bestFitsIdx < 0) {
				bestFitsIdx = s;
			}
		}
		if (bestFitsIdx >= 0) {
			return new int[] { bestFitsIdx, 0 };
		}
		return new int[] { bestIdx, bestOver };
	}

	static List<List<String>> swapNames(int idx) {
		List<List<String>> l = new ArrayList<>();
		for (int[] sw : SWAPS[idx]) {
			l.add(List.of(Part.ofIndex(sw[0]).key(), Part.ofIndex(sw[1]).key()));
		}
		return l;
	}

	private static void rankAndSlots(Ctx c, MMLScore score, CharLimits.Evaluation ev, CharLimits.Rank rank, String rule,
			InstrumentTable table) {
		if (ev.fits()) {
			return;
		}
		Map<String, Object> d = new LinkedHashMap<>();
		d.put("over_by_parts", ev.overByParts());
		d.put("rank", ev.rank());
		d.put("song_rule", ev.songRule());
		c.addPlain("rank_over", WARNING, null, ev.overTotal(), "트랙 " + c.n + " " + ev.overText() + "(랭크 " + ev.rank()
				+ ", " + ev.songRule() + "): 한 장에 들지 않음", "score_fit_suggest", d);
		int[] best = bestSwap(score, c.n, TrackCopy.copyNotes(c.t), c.inst, rank, rule);
		if (best[0] < 0 || best[1] >= ev.overTotal()) {
			return;
		}
		Map<String, Object> s = new LinkedHashMap<>();
		s.put("swaps", swapNames(best[0]));
		s.put("over_total_before", ev.overTotal());
		s.put("over_total_after", best[1]);
		boolean fits = best[1] == 0;
		c.addPlain("slot_inversion", fits ? WARNING : INFO, null, swapNames(best[0]).size(),
				"파트 바꾸기 " + swapNames(best[0]) + "만으로(음은 그대로) " + (fits ? "트랙 " + c.n + "이 한 장에 듦"
						: "트랙 " + c.n + "의 초과가 " + ev.overTotal() + "자에서 " + best[1] + "자로 줆"),
				"score_swap_parts", s);
	}

	// ======================================================================
	// (f) micro gaps / drum fill savings
	// ======================================================================

	private static void savings(Ctx c, MMLScore score, CharLimits.Evaluation ev, CharLimits.Rank rank, String rule,
			InstrumentTable table) {
		boolean perc = Hygiene.isDrumFill(c.t.getProgram());
		List<Part> parts = Hygiene.parts(null, c.inst, true);
		if (parts.isEmpty()) {
			return;
		}
		MMLScore work = TrackCopy.singleTrack(score, c.n - 1);
		Hygiene.Outcome o = Hygiene.run(work, TrackCopy.copyNotes(c.t), parts, 0, Long.MAX_VALUE,
				perc ? null : c.o.maxGap(), perc ? Hygiene.MODE_DRUM_FILL : Hygiene.MODE_GAPS, true, table, c.map);
		if (o.changed() == 0) {
			return;
		}
		CharLimits.Evaluation after = CharLimits.evaluate(work.getTrack(0), rank, rule);
		for (Hygiene.PartReport r : o.reports().values()) {
			int saved = r.charsBefore() - r.charsAfter();
			if (!r.applied() || saved <= 0) {
				continue;
			}
			Map<String, Object> d = new LinkedHashMap<>();
			d.put("chars_before", r.charsBefore());
			d.put("chars_after", r.charsAfter());
			d.put("chars_saved", saved);
			int[] dir = Hygiene.directions(o.changes(), r.part());
			d.put("notes_changed", r.changed());
			d.put("notes_lengthened", dir[0]);
			d.put("notes_shortened", dir[1]);
			if (r.maxGapTicks() != null) {
				d.put("max_gap_ticks", r.maxGapTicks());
			} else {
				d.put("strategy", r.strategy());
			}
			d.put("track_fits_after", after.fits());
			String what = perc ? "drum_fill(드럼 타격 길이를 글자가 적게 고름)" : r.maxGapTicks() + "틱 이하 쉼표 메우기";
			String fix = perc ? "score_close_gaps mode drum_fill" : "score_close_gaps";
			boolean helps = !ev.fits() && ev.parts().get(r.part()).overBy() > 0;
			c.addPlain(perc ? "drum_fill_savings" : "micro_gaps", helps && after.fits() ? WARNING : INFO, Part.of(r.part()),
					r.changed(), what + "로 " + saved + "자 줄어듦(" + r.charsBefore() + " → " + r.charsAfter() + ")"
							+ (after.fits() && !ev.fits() ? ", 그러면 트랙이 한 장에 듦" : ""),
					fix, d);
		}
	}

	// ======================================================================
	// (a) stray notes
	// ======================================================================

	private static void stray(Ctx c) {
		if (Hygiene.isPercussion(c.type)) {
			return; // a lone short drum hit is a normal one-shot
		}
		for (Part p : c.parts()) {
			List<MMLNoteEvent> l = c.notes(p);
			List<MMLNoteEvent> hits = new ArrayList<>();
			for (int i = 0; i < l.size(); i++) {
				MMLNoteEvent e = l.get(i);
				if (e.getTick() > c.o.strayMaxLen() || e.getVelocity() == 0 || e.isTuningNote()) {
					continue;
				}
				long restBefore = (i == 0) ? e.getTickOffset() : e.getTickOffset() - l.get(i - 1).getEndTick();
				long restAfter = (i + 1 < l.size()) ? l.get(i + 1).getTickOffset() - e.getEndTick() : Long.MAX_VALUE;
				if (restBefore >= c.o.strayIsolation() && restAfter >= c.o.strayIsolation()) {
					hits.add(e);
				}
			}
			List<Integer> ticks = new ArrayList<>();
			for (MMLNoteEvent e : hits) {
				ticks.add(e.getTickOffset());
			}
			Map<String, Object> d = new LinkedHashMap<>();
			d.put("ticks", ticks);
			d.put("max_len_ticks", c.o.strayMaxLen());
			d.put("isolation_ticks", c.o.strayIsolation());
			c.add("stray_note", WARNING, p, hits, c.o.strayMaxLen() + "틱 이하의 음 " + hits.size() + "개가 앞뒤 " + c.o.strayIsolation()
					+ "틱 이상 쉼표 사이에 홀로 있음(채보 찌꺼기일 수 있음). 먼저 들어 본 뒤, 필요 없는 음의 틱만 details.ticks에서 골라 score_delete_notes로 지운다", "score_delete_notes", d);
		}
	}

	// ======================================================================
	// (b) documented in-game velocity floors, x11 clipping, kick layering
	// ======================================================================

	private static void velocityFloors(Ctx c) {
		for (Part p : c.parts()) {
			int prog = c.prog(p);
			List<MMLNoteEvent> l = c.notes(p);
			if (prog == DRUM) {
				List<MMLNoteEvent> mute = new ArrayList<>();
				List<MMLNoteEvent> quiet = new ArrayList<>();
				for (MMLNoteEvent e : l) {
					int key = e.getNote() + 12;
					if (!HAT_RIDE_KEYS.contains(key) || e.getVelocity() == 0) {
						continue;
					}
					if (e.getVelocity() <= 9) {
						mute.add(e);
					} else if (e.getVelocity() < 15) {
						quiet.add(e);
					}
				}
				c.add("velocity_floor", ERROR, p, mute, "하이햇·라이드 " + mute.size() + "타가 v9 이하: 게임에서 안 들림(만든 사람 시험, v12 작게, v15 분명)", "score_transform velocity_offset", Map.of("floor", 10));
				c.add("velocity_floor", INFO, p, quiet, "하이햇·라이드 " + quiet.size() + "타가 v10~v14: 게임에서 작게 들림(규칙: 하이햇·라이드는 v15)", "score_transform velocity_offset", Map.of("rule", 15));
			} else if (prog == PIANO) {
				List<MMLNoteEvent> low = new ArrayList<>();
				for (MMLNoteEvent e : l) {
					if (e.getVelocity() > 0 && e.getVelocity() < floor(PIANO)) {
						low.add(e);
					}
				}
				c.add("velocity_floor", WARNING, p, low, "피아노 음 " + low.size() + "개가 v7 이하: 반주 규칙 v8~v10보다 낮음(v9부터 섞이면 묻힘, 혼자·선율은 v12~v15)",
						"score_transform velocity_offset", Map.of("floor", 8));
			} else if (prog == MIC_FEMALE) {
				List<MMLNoteEvent> gone = new ArrayList<>();
				List<MMLNoteEvent> low = new ArrayList<>();
				for (MMLNoteEvent e : l) {
					if (e.getVelocity() == 0) {
						continue;
					}
					if (e.getVelocity() <= 4) {
						gone.add(e);
					} else if (e.getVelocity() < floor(MIC_FEMALE)) {
						low.add(e);
					}
				}
				c.add("velocity_floor", ERROR, p, gone, "여성 마이크 음 " + gone.size() + "개가 v4 이하: 게임에서 거의 안 들림", "score_transform velocity_offset", Map.of("floor", 9));
				c.add("velocity_floor", WARNING, p, low, "여성 마이크 음 " + low.size() + "개가 v5~v8: 화음 하한 v9보다 낮음(v6부터 확실히 작음, 리드는 v12 안팎)", "score_transform velocity_offset",
						Map.of("floor", 9));
			}
		}
		if ("P".equals(c.type) || "K".equals(c.type)) {
			for (Part p : c.parts()) {
				List<MMLNoteEvent> hi = new ArrayList<>();
				for (MMLNoteEvent e : c.notes(p)) {
					if (e.getVelocity() > 11) {
						hi.add(e);
					}
				}
				c.add("velocity_clipped", INFO, p, hi, "x11 악기(타입 " + c.type + ")의 음 " + hi.size() + "개가 v12 이상: v11(MIDI 121, 일반 악기 v15 정도)에서 잘려 "
						+ "v12~v15는 달라지지 않음",
						"score_transform velocity_offset", null);
			}
		}
		if (c.t.getProgram() == DRUM) {
			Set<Integer> layered = new HashSet<>();
			for (Part p : c.parts()) {
				for (MMLNoteEvent e : c.notes(p)) {
					if (KICK_LAYERS.contains(e.getNote() + 12) && e.getVelocity() > 0) {
						layered.add(e.getTickOffset());
					}
				}
			}
			for (Part p : c.parts()) {
				List<MMLNoteEvent> bare = new ArrayList<>();
				for (MMLNoteEvent e : c.notes(p)) {
					if (e.getNote() + 12 == KICK && e.getVelocity() > 0 && !layered.contains(e.getTickOffset())) {
						bare.add(e);
					}
				}
				c.add("kick_unlayered", INFO, p, bare, "킥(41) " + bare.size() + "타에 같은 틱의 로우 탐 43·고스트 50이 없음: 킥은 게임에서 v15로도 작음(게임이 30~120 Hz를 거의 못 냄)",
						"score_put_notes", null);
			}
		}
	}

	// ======================================================================
	// (c) microphone: 3-second cutoff
	// ======================================================================

	private static void micNotes(Ctx c) {
		String shorten = ScoreChecks.FIX_SHORTEN + "로 같은 tick·pitch·vel을 유지하고 len만 2.75초 이하로 짧게 다시 넣는다";
		for (Part p : c.parts()) {
			int prog = c.prog(p);
			if (!Hygiene.MIC_PROGRAMS.contains(prog)) {
				continue;
			}
			List<MMLNoteEvent> cut = new ArrayList<>();
			List<MMLNoteEvent> longer = new ArrayList<>();
			for (MMLNoteEvent e : c.notes(p)) {
				if (e.getVelocity() == 0) {
					continue;
				}
				double sec = Hygiene.seconds(c.tempos, e.getTickOffset(), e.getEndTick());
				if (sec > Hygiene.MIC_CUTOFF_SEC + 1e-9) {
					cut.add(e);
				} else if (sec > Hygiene.MIC_MAX_SEC + 1e-9) {
					longer.add(e);
				}
			}
			c.add("mic_note_too_long", ERROR, p, cut, "마이크 음 " + cut.size() + "개가 3초를 넘어 게임에서 끊긴다. " + shorten,
					ScoreChecks.FIX_SHORTEN, Map.of("cutoff_sec", Hygiene.MIC_CUTOFF_SEC));
			c.add("mic_note_too_long", WARNING, p, longer, "마이크 음 " + longer.size() + "개가 2.75초에서 3초 사이로 우리 기준 2.75초를 넘는다. 게임은 3초에서 끊으므로 " + shorten,
					ScoreChecks.FIX_SHORTEN, Map.of("limit_sec", Hygiene.MIC_MAX_SEC));
		}
	}

	// ======================================================================
	// (h) notes written longer than the instrument sounds
	// ======================================================================

	/** One note of the check. sec: as written; sounds: when the tone stops. */
	private record Held(MMLNoteEvent note, double sec, double sounds) {}

	/**
	 * Only tones that keep their level and then stop: such a note leaves a hole in a line that is meant to be held. A plucked or
	 * struck note is written long so that it rings, and that it fades is how the instrument works. Also left out: microphones
	 * ({@link #micNotes} has the tighter rule of the game for them), notes of velocity 0 (the end padding among them), tuning notes
	 * and the notes of the opening signature, and whatever {@link HoldTime} knows nothing about (percussion, silent pitches).
	 */
	private static void heldTooLong(Ctx c, List<Map<String, Object>> signatures) {
		for (Part p : c.parts()) {
			int prog = c.prog(p);
			if (Hygiene.MIC_PROGRAMS.contains(prog)) {
				continue;
			}
			long sigFrom = -1;
			long sigTo = -1;
			for (Map<String, Object> s : signatures) {
				if (s.get("track").equals(c.n) && s.get("slot").equals(p.key())) {
					sigFrom = c.map.measureStart((Integer) s.get("measure"));
					sigTo = sigFrom + 8L * (Integer) s.get("unit_ticks");
				}
			}
			List<Held> held = new ArrayList<>();
			for (MMLNoteEvent e : c.notes(p)) {
				int written = e.getNote() + 12;
				if (e.getVelocity() == 0 || e.isTuningNote() || (e.getTickOffset() >= sigFrom && e.getTickOffset() < sigTo)
						|| HoldTime.kind(prog, written) != HoldTime.Kind.SUSTAINS) {
					continue;
				}
				double sounds = HoldTime.seconds(prog, written);
				double sec = Hygiene.seconds(c.tempos, e.getTickOffset(), e.getEndTick());
				if (sec >= sounds + HOLD_MARGIN_SEC - 1e-9) {
					held.add(new Held(e, sec, sounds));
				}
			}
			if (held.isEmpty()) {
				continue;
			}
			TreeSet<Integer> measures = new TreeSet<>();
			held.forEach(h -> measures.add(c.map.measureOf(h.note().getTickOffset())));
			List<Map<String, Object>> examples = new ArrayList<>();
			List<String> text = new ArrayList<>();
			held.stream().sorted(Comparator.comparingDouble(Held::sec).reversed()).limit(Math.min(HOLD_EXAMPLES, c.o.examples()))
					.forEach(h -> {
						int tick = h.note().getTickOffset();
						String name = NoteSpec.pitchName(h.note().getNote() + 12);
						Map<String, Object> m = new LinkedHashMap<>();
						m.put("tick", tick);
						m.put("pos", c.map.position(tick).toString());
						m.put("name", name);
						m.put("sec", tenth(h.sec()));
						m.put("sounds_sec", tenth(h.sounds()));
						examples.add(m);
						text.add(m.get("pos") + " " + name + " " + m.get("sec") + "초(소리는 약 " + m.get("sounds_sec") + "초)");
					});
			Map<String, Object> d = new LinkedHashMap<>();
			d.put("program", prog);
			d.put("examples", examples);
			c.out.add(new Finding("note_outlasts_sound", WARNING, c.n, p.key(), held.size(),
					c.map.position(held.get(0).note().getTickOffset()).toString(),
					List.copyOf(new ArrayList<>(measures).subList(0, Math.min(c.o.examples(), measures.size()))),
					"음 " + held.size() + "개가 악기 소리보다 길게 적혀 있다. 가장 긴 것: " + String.join(", ", text)
							+ ". 렌더로 재면 그 뒤로는 소리가 끊긴다. 계속 이어져야 할 자리면 들어 보고, 음을 나누어 다시 소리 내거나 오래 울리는 악기로 받쳐 줄 수 있다",
					"score_edit_notes", d));
		}
	}

	private static double tenth(double sec) {
		return Math.round(sec * 10) / 10.0;
	}

	// ======================================================================
	// (i) a signature or a tuning note that is not the one of the instrument that plays it
	// ======================================================================

	private static void misfits(Ctx c, Project p, List<OpeningCues.Cue> misfits) {
		for (OpeningCues.Cue x : misfits) {
			if (x.track() == c.n) {
				c.add(x.code(), WARNING, x.part(), x.notes(), x.text(p, 0), "score_edit_notes",
						Map.of("program", c.prog(x.part()), "written", x.written(), "expected_part", x.to().key(), "expected", x.expected()));
			}
		}
	}

	// ======================================================================
	// (c)(g) silent written pitches, instrument range
	// ======================================================================

	private static void ranges(Ctx c, InstrumentTable table, java.util.Set<Integer> checked, java.util.Set<Integer> noRange,
			java.util.Set<String> sources) {
		for (Part p : c.parts()) {
			int prog = c.prog(p);
			boolean mic = Hygiene.MIC_PROGRAMS.contains(prog);
			InstrumentTable.Instrument pi = table.get(prog);
			InstrumentTable.Range rg = pi == null ? null : pi.range();
			if (!c.notes(p).isEmpty()) {
				checked.add(prog);
				if (rg == null || (rg.low() == null && rg.high() == null)) {
					noRange.add(prog);
				} else {
					sources.add(pi.rangeSource());
				}
			}
			List<MMLNoteEvent> silent = new ArrayList<>();
			List<MMLNoteEvent> outside = new ArrayList<>();
			for (MMLNoteEvent e : c.notes(p)) {
				int w = e.getNote() + 12;
				if (e.getVelocity() == 0) {
					continue;
				}
				if (SoundingPitch.soundingOf(prog, w) == SoundingPitch.SILENT) {
					silent.add(e);
				} else if (rg != null && ((rg.low() != null && w < rg.low()) || (rg.high() != null && w > rg.high()))) {
					outside.add(e);
				}
			}
			Map<String, Object> d = new LinkedHashMap<>();
			d.put("program", prog);
			int[] win = SoundingPitch.audibleWindow(prog);
			if (win != null) {
				d.put("audible_written", List.of(win[0], win[1]));
			}
			c.add(mic ? "mic_out_of_range" : "silent_note", ERROR, p, silent, "음 " + silent.size() + "개가 악기 " + prog + "의 무음 자리에 적힘"
					+ (mic ? "(마이크 음역 밖)" : "") + ": " + SoundingPitch.detail(SoundingPitch.rule(prog)), "score_copy_range transpose", d);
			if (rg != null) {
				Map<String, Object> r = new LinkedHashMap<>();
				r.put("program", prog);
				r.put("range", List.of(rg.lowName() == null ? "" : rg.lowName(), rg.highName() == null ? "" : rg.highName()));
				r.put("range_source", pi.rangeSource());
				c.add("out_of_range", WARNING, p, outside, "음 " + outside.size() + "개가 악기 음역 " + rg.lowName() + "~" + rg.highName() + "(" + pi.rangeSource() + ") 밖", "score_copy_range transpose", r);
			}
		}
	}

	// ======================================================================
	// (d) velocity churn
	// ======================================================================

	private static void churn(Ctx c, CharLimits.Evaluation ev) {
		c.t.mmlRank();
		String[] mml = Project.splitMml(c.t.getMabiMML());
		boolean perc = Hygiene.isPercussion(c.type);
		for (Part p : Part.values()) {
			String s = mml[p.index()];
			Matcher m = V_CMD.matcher(s);
			int count = 0;
			int chars = 0;
			while (m.find()) {
				count++;
				chars += m.group().length();
			}
			if (count < CHURN_MIN) {
				continue;
			}
			// one velocity per pitch (key)? then regrouping keys into parts removes the changes
			Map<Integer, Integer> velOf = new LinkedHashMap<>();
			boolean perKey = true;
			for (MMLNoteEvent e : c.notes(p)) {
				Integer v = velOf.putIfAbsent(e.getNote(), e.getVelocity());
				if (v != null && v != e.getVelocity()) {
					perKey = false;
				}
			}
			long levels = c.notes(p).stream().map(MMLNoteEvent::getVelocity).distinct().count();
			Map<String, Object> d = new LinkedHashMap<>();
			d.put("v_commands", count);
			d.put("chars_spent", chars);
			d.put("part_chars", s.length());
			d.put("velocity_levels", levels);
			d.put("one_velocity_per_key", perKey && levels > 1);
			String hint;
			String fix;
			if (perc && perKey && levels > 1) {
				hint = "키마다 세기가 하나뿐: 세기가 다른 키를 서로 다른 파트로 나누면(같은 순간에 겹치지 않는 곳) 대부분 없어짐 — "
						+ "score_notes로 읽어 score_replace_range로 옮긴다";
				fix = "score_replace_range";
			} else {
				hint = "velocity_min_change·velocity_quantize로 작은 변화를 없앨 수 있음(세기가 바뀜)";
				fix = "score_transform velocity_min_change";
			}
			boolean over = ev.parts().get(p.key()).overBy() > 0;
			c.addPlain("velocity_churn", INFO, p, count, "v 명령 " + count + "개가 " + s.length() + "자 중 " + chars + "자" + (over ? "(한도를 넘은 파트)" : "") + ". " + hint, fix, d);
		}
	}

	// ======================================================================
	// existing static checks: unison clash, tempo inside a note
	// ======================================================================

	private static void unison(Ctx c, Project p) {
		ScoreChecks.UnisonClash u = p.unisonClash(c.n);
		if (u.count() == 0) {
			return;
		}
		Map<String, Object> d = new LinkedHashMap<>();
		d.put("kind", u.kind());
		d.put("same_start", u.sameStart());
		d.put("retrigger", u.retrigger());
		d.put("examples", u.examples(c.o.examples()));
		String advice = ScoreChecks.unisonAdvice(u);
		c.addPlain("unison_clash", WARNING, null, u.count(), ScoreChecks.unisonWarning(u) + (advice == null ? "" : ". " + advice),
				ScoreChecks.unisonFixTool(u), d);
	}

	private static void tempoMid(Ctx c, MMLScore score) {
		List<ScoreChecks.TempoMidNote> tm = ScoreChecks.tempoMidNotes(score, c.map, c.n, c.type);
		if (tm.isEmpty()) {
			return;
		}
		Map<String, Object> d = new LinkedHashMap<>();
		d.put("items", tm.subList(0, Math.min(c.o.examples(), tm.size())));
		c.addPlain("tempo_mid_note", WARNING, null, tm.size(), "템포 변경 " + tm.size() + "곳이 트랙 " + c.n + " 음의 울림 안(처음 " + tm.get(0).pos() + ")", "project_set_tempos", d);
	}
}
