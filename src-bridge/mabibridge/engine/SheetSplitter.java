package mabibridge.engine;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import jp.fourthline.mmlTools.core.MMLException;
import jp.fourthline.mmlTools.MMLNoteEvent;
import jp.fourthline.mmlTools.MMLScore;
import jp.fourthline.mmlTools.MMLTempoEvent;
import jp.fourthline.mmlTools.MMLTrack;
import jp.fourthline.mmlTools.TimeSignature;
import mabibridge.midi.MeasureMap;

/**
 * {@code score_split_sheets}: 한 트랙을 글자 수 한도에 맞는 여러 장(악보)으로 나눈다. 열린 악보는 바꾸지 않는다.
 *
 * <p>장마다 그 마디 범위만 담은 트랙 하나짜리 사본을 0틱부터 다시 만들고(템포는 자른 자리에서 쓰던 템포를 0틱에 두고, 범위 안의
 * 템포 변경은 그만큼 당긴다. 박자도 같은 방법), MabiIcco 생성기로 MML을 만든다. 그래서 {@code t}·{@code v}·{@code o}·{@code l}은
 * 생성기가 장 처음에 다시 적는다.</p>
 *
 * <p>나누는 법(앞에서부터 욕심껏): 장의 첫 마디에서 마디를 하나씩 늘려 모든 파트가 한도 안인 가장 긴 범위를 찾는다. 그 끝에서 뒤로
 * 범위 길이의 절반까지 거슬러 가며 <b>어떤 파트의 음도 걸치지 않는</b> 마디 경계를 찾고, 있으면 거기서 자른다. 없으면 가장 긴 범위
 * 끝에서 자르고 걸친 음을 {@code cut_notes}로 알린다. 걸친 음은 앞 장에서 경계까지로 줄이고, {@code carry}면 남은 길이를 다음 장
 * 0틱에서 다시 친다.</p>
 *
 * <p>시작 위치(startOffset·startDelta)가 있는 트랙의 MML은 0틱이 아니라 그 자리에서 시작한다. 그래서 1장도 거기서 시작하고
 * ({@link #begin}), 그 뒤 장은 시작 위치 없이 마디 처음에서 시작한다. 어택 지연 보정은 모든 장에 그대로 남아 트랙 전체 MML과 같은
 * 만큼 늦게 시작한다. 그 쉼표는 악보에서 그 자리(장 시작보다 보정만큼 앞)에 쓰이던 템포로 흐른다. 이렇게 나눌 수 없는 설정이면
 * {@link #beginTick}이 거절한다.</p>
 *
 * <p>MML에는 6틱보다 짧은 길이가 없다. 그래서 그런 쉼표나 음이 남는 마디 경계({@link #cuttable})에서는 자르지 않고, 시작 위치가
 * 6틱 격자에서 벗어난 트랙처럼 자를 경계가 없으면 BAD_ARGUMENT로 거절한다.</p>
 */
final class SheetSplitter {

	/** 자른 자리에 걸친 음. keptLen = 앞 장에 남은 길이, carriedLen = 다음 장 처음에 다시 친 길이(carry가 아니면 0). */
	public record CutNote(String part, int tick, String pos, int pitch, String name, int len, int keptLen, int carriedLen) {}

	/**
	 * 장 하나. chars는 실제 MML 파트 글자 수, check는 랭크 판정, startBpm은 장 처음 템포, crossingCut은 끝 경계에 걸친 음이 있었는지.
	 */
	public record Sheet(int index, int fromMeasure, int toMeasure, long fromTick, long toTick, int startBpm, String mml,
			Map<String, Integer> chars, CharLimits.Evaluation check, boolean fits, boolean crossingCut,
			List<CutNote> cutNotes, String path) {

		Sheet withPath(String p) {
			return new Sheet(index, fromMeasure, toMeasure, fromTick, toTick, startBpm, mml, chars, check, fits, crossingCut,
					cutNotes, p);
		}
	}

	/** 응답. */
	public record SplitResult(int track, String name, String rank, String songRule, int lastMeasure, boolean carry,
			int sheetCount, boolean complete, Integer remainingFromMeasure, List<Sheet> sheets, Map<String, Integer> totals,
			List<String> warnings, String text) {

		SplitResult withSheets(List<Sheet> s) {
			return new SplitResult(track, name, rank, songRule, lastMeasure, carry, sheetCount, complete, remainingFromMeasure,
					List.copyOf(s), totals, warnings, text);
		}
	}

	private final MMLScore src;
	private final MMLTrack orig;
	private final int track;
	private final MeasureMap map;
	private final CharLimits.Rank rank;
	private final String rule;
	private final boolean carry;
	private final MMLScore work;
	private final MMLTrack wt;
	/** 이 트랙의 MML이 시작하는 악보 틱(시작 위치가 없으면 0)과 그 마디. 그 앞에는 음이 있을 수 없다. */
	private final long begin;
	private final int firstMeasure;
	/** 음이 있는 파트의 어택 지연 보정 가운데 가장 큰 값: 글은 장 시작보다 이만큼 앞에서 시작한다. */
	private final int delay;
	private final Map<Long, Built> cache = new HashMap<>();

	/** 만들어 본 범위. */
	record Built(int from, int to, CharLimits.Evaluation check, int[] chars, String mml, byte[] state, int startBpm,
			int tuningLost) {}

	SheetSplitter(MMLScore src, int track, MeasureMap map, CharLimits.Rank rank, String rule, boolean carry) {
		this.src = src;
		this.orig = src.getTrack(track - 1);
		this.track = track;
		this.map = map;
		this.rank = rank;
		this.rule = rule;
		this.carry = carry;
		this.begin = beginTick();
		this.firstMeasure = map.measureOf(begin);
		int d = 0;
		for (Part p : Part.values()) {
			if (!orig.getMMLEventAtIndex(p.index()).getMMLNoteEventList().isEmpty()) {
				d = Math.max(d, orig.getAttackDelayCorrect(p.index()));
			}
		}
		this.delay = d;
		this.work = TrackCopy.singleTrack(src, track - 1);
		this.wt = work.getTrack(0);
	}

	/**
	 * 음이 있는 파트들의 MML이 시작하는 악보 틱. 파트마다 다르거나(같은 마디에서 함께 시작하는 장을 만들 수 없음) 어택 지연 보정이
	 * 음수면(글이 그만큼 앞당겨져 마디 처음의 음이 잘림) BAD_ARGUMENT.
	 */
	private long beginTick() {
		Integer at = null;
		String why = null;
		for (Part p : Part.values()) {
			if (orig.getMMLEventAtIndex(p.index()).getMMLNoteEventList().isEmpty()) {
				continue;
			}
			int o = orig.getStartOffset(p.index());
			if (at != null && at != o) {
				why = "악기 파트와 노래 파트의 시작 위치(startDelta·startSongDelta)가 서로 달라 같은 마디에서 함께 시작하는 장으로 나눌 수 없음 — "
						+ "MabiIcco에서 두 시작 위치를 같게 한 뒤 다시 부를 것";
			}
			at = o;
			if (why == null && orig.getAttackDelayCorrect(p.index()) < 0) {
				why = "어택 지연 보정(attackDelayCorrect)이 음수라 글이 그만큼 앞당겨져, 마디 처음에서 시작하는 장은 첫 음이 잘림 — "
						+ "MabiIcco에서 보정을 0 이상으로 한 뒤 다시 부를 것";
			}
		}
		if (why != null) {
			throw refusal(why, null);
		}
		return at == null ? 0 : at;
	}

	private EngineException refusal(String why, EngineException cause) {
		return new EngineException(EngineException.BAD_ARGUMENT, "트랙 " + track + ": " + why, EngineException.details(
				"track", track, "start_offset", orig.getCommonStartOffset(), "start_delta", orig.getStartDelta(),
				"start_song_delta", orig.getStartSongDelta(), "attack_delay", orig.getAttackDelayCorrect(),
				"attack_song_delay", orig.getAttackSongDelayCorrect()), cause);
	}

	/** from~to마디 안의 마디 경계에서는 자를 수 없다는 거절. */
	private EngineException noPlaceToCut(int from, int to, EngineException cause) {
		return refusal(from + "~" + to + "마디를 장으로 나눌 수 없음 — 마디 경계에서 자르면 6틱(가장 짧은 길이)보다 짧은 쉼표나 음이 남아 "
				+ "MML로 적을 수 없음. " + (begin % NoteSpec.TICK_UNIT != 0
						? "시작 위치(틱 " + begin + ")가 6틱 격자에서 벗어나 있으니 MabiIcco에서 startDelta를 6의 배수로 한 뒤 다시 부를 것"
						: "마디 경계 근처 음의 시작·끝을 6틱 격자에 맞춘 뒤 다시 부를 것")
				+ (cause == null ? "" : " [" + cause.getMessage() + "]"), cause);
	}

	/** 경계 b에서 자를 수 있는가: 앞 장에 남는 음, 다음 장에서 다시 치는 음, 다음 장의 첫 쉼표가 모두 0이거나 6틱 이상. */
	private boolean cuttable(long b) {
		for (Part p : Part.values()) {
			for (MMLNoteEvent e : orig.getMMLEventAtIndex(p.index()).getMMLNoteEventList()) {
				if (e.getEndTick() <= b) {
					continue;
				}
				long kept = b - e.getTickOffset();
				if (kept > 0 && (tooShort(kept) || (carry && tooShort(e.getEndTick() - b)))) {
					return false;
				}
				if (kept <= 0 || carry) { // 다음 장의 첫 음
					if (tooShort(orig.getAttackDelayCorrect(p.index()) + Math.max(0, -kept))) {
						return false;
					}
					break;
				}
			}
		}
		return true;
	}

	private static boolean tooShort(long ticks) {
		return ticks > 0 && ticks < NoteSpec.TICK_UNIT;
	}

	/** 음이 있는 마지막 마디(모든 파트). 음이 없으면 0. */
	int lastMeasure() {
		long end = 0;
		for (Part p : Part.values()) {
			for (MMLNoteEvent e : orig.getMMLEventAtIndex(p.index()).getMMLNoteEventList()) {
				end = Math.max(end, e.getEndTick());
			}
		}
		return end == 0 ? 0 : map.measureOf(end - 1);
	}

	/** 경계 틱 b에 걸친 음(시작 &lt; b &lt; 끝). */
	List<CutNote> crossing(long b) {
		List<CutNote> l = new ArrayList<>();
		for (Part p : Part.values()) {
			for (MMLNoteEvent e : orig.getMMLEventAtIndex(p.index()).getMMLNoteEventList()) {
				if (e.getTickOffset() < b && e.getEndTick() > b) {
					int kept = (int) (b - e.getTickOffset());
					l.add(new CutNote(p.key(), e.getTickOffset(), map.position(e.getTickOffset()).toString(), e.getNote() + 12,
							NoteSpec.pitchName(e.getNote() + 12), e.getTick(), kept, carry ? e.getTick() - kept : 0));
				}
			}
		}
		return l;
	}

	/** [from 마디 시작, to 마디 끝)을 0틱부터 담은 사본을 만들고 생성·판정한다. */
	Built build(int from, int to) {
		long key = ((long) from << 32) | to;
		Built b = cache.get(key);
		if (b != null) {
			return b;
		}
		long a = map.measureStart(from);
		long z = map.measureEnd(to);
		// 글이 시작하는 자리: 마디 처음. 1장만은 트랙의 시작 위치(마디 중간일 수 있음)이고 사본의 시작 위치로 남긴다
		long open = Math.max(a, begin);
		List<MMLTempoEvent> srcTempo = src.getTempoEventList();
		int startBpm = MMLTempoEvent.searchOnTick(srcTempo, open);
		// 템포: 글의 첫 틱(어택 지연 쉼표가 있으면 그 처음)에서 쓰던 템포를 0틱에, 그 뒤 변경은 당겨서
		long text = open - delay;
		int textBpm = MMLTempoEvent.searchOnTick(srcTempo, text);
		// zero = 사본의 0틱이 되는 악보 틱. 마디 처음보다 앞의 쉼표에 템포가 걸리면 그 템포를 둘 자리로 사본 앞에 빈 마디를 넣는다
		long zero = a;
		if (textBpm != MMLTempoEvent.INITIAL_TEMPO
				|| srcTempo.stream().anyMatch(te -> te.getTickOffset() > text && te.getTickOffset() < a)) {
			while (zero > text) {
				zero -= 4L * MeasureMap.TPQN96 * map.numeratorAt(from) / map.denominatorAt(from);
			}
		}
		setStart((int) (open - zero));
		List<MMLTempoEvent> tl = work.getTempoEventList();
		tl.clear();
		if (textBpm != MMLTempoEvent.INITIAL_TEMPO) {
			// 게임의 장은 늘 t120으로 시작하므로 120이면 적지 않는다
			tl.add(new MMLTempoEvent(textBpm, 0));
		}
		for (MMLTempoEvent te : srcTempo) {
			if (te.getTickOffset() > text && te.getTickOffset() < z) {
				tl.add(new MMLTempoEvent(te.getTempo(), (int) (te.getTickOffset() - zero)));
			}
		}
		// 박자: 자른 자리의 박자를 기본으로, 범위 안 변경은 당겨서
		setSignatures(a, z, zero);
		// 음: 범위 안에서 울리는 음을 잘라 담는다(앞 장에서 걸쳐 온 음은 carry일 때만)
		for (Part p : Part.values()) {
			List<MMLNoteEvent> dst = wt.getMMLEventAtIndex(p.index()).getMMLNoteEventList();
			for (MMLNoteEvent e : orig.getMMLEventAtIndex(p.index()).getMMLNoteEventList()) {
				if (e.getTickOffset() >= z) {
					break;
				}
				if (e.getEndTick() <= a || (e.getTickOffset() < a && !carry)) {
					continue;
				}
				long s = Math.max(e.getTickOffset(), a);
				long t = Math.min(e.getEndTick(), z);
				MMLNoteEvent c = e.clone();
				c.setTickOffset((int) (s - zero));
				c.setTick((int) (t - s));
				dst.add(c);
			}
		}
		int tuningLost = TuningMarks.dropBroken(work).getOrDefault(1, 0); // 경계에서 잘린 조율음
		try {
			TrackCopy.generate(work, "score_split_sheets " + from + "~" + to + "마디");
		} catch (EngineException e) { // 악보 전체의 글은 있으므로 자른 자리 때문이다
			throw noPlaceToCut(from, to, e);
		}
		CharLimits.Evaluation ev = CharLimits.evaluate(wt, rank, rule);
		b = new Built(from, to, ev, TrackCopy.mmlChars(wt), wt.getMabiMML(), work.getObjectState(), startBpm, tuningLost);
		cache.put(key, b);
		return b;
	}

	/** 사본의 음을 비우고 시작 위치를 lead틱으로 한다(보통 0). 어택 지연 보정은 원래 트랙 값 그대로다. */
	private void setStart(int lead) {
		for (Part p : Part.values()) {
			wt.getMMLEventAtIndex(p.index()).getMMLNoteEventList().clear();
		}
		int rest = lead % NoteSpec.TICK_UNIT; // startOffset은 6의 배수만 받는다. startDelta는 아무 값이나 된다
		wt.setStartOffset(lead - rest, wt.getGlobalTempoList());
		wt.setStartDelta(rest);
		wt.setStartSongDelta(rest);
	}

	/** zero = 사본의 0틱이 되는 악보 틱. */
	private void setSignatures(long a, long z, long zero) {
		List<MeasureMap.Signature> sigs = map.signatures();
		MeasureMap.Signature at = sigs.get(0);
		for (MeasureMap.Signature s : sigs) {
			if (s.tick() <= a) {
				at = s;
			}
		}
		work.getTimeSignatureList().clear();
		work.setBaseTime(at.numerator() + "/" + at.denominator());
		for (MeasureMap.Signature s : sigs) {
			if (s.tick() > a && s.tick() < z) {
				try {
					work.addTimeSignature(new TimeSignature(work, (int) (s.tick() - zero), s.numerator(), s.denominator()));
				} catch (MMLException e) {
					throw new EngineException(EngineException.MML_GENERATE_FAILED, "장 사본의 박자를 만들 수 없음: " + e, Map.of(), e);
				}
			}
		}
	}

	SplitResult split(int maxSheets) {
		int last = lastMeasure();
		if (last == 0) {
			throw new EngineException(EngineException.BAD_ARGUMENT, "트랙 " + track + "에 음표가 없어 나눌 것이 없음",
					EngineException.details("track", track));
		}
		List<Sheet> sheets = new ArrayList<>();
		List<String> warnings = new ArrayList<>();
		if (begin > 0) {
			warnings.add("start_offset: 이 트랙은 시작 위치가 " + map.position(begin) + "(틱 " + begin
					+ ")라 1장도 거기서 시작함(트랙 전체 MML과 같음, from_tick)");
		}
		if (orig.getAttackDelayCorrect() > 0 || orig.getAttackSongDelayCorrect() > 0) {
			warnings.add("attack_delay: 어택 지연 보정(악기 " + orig.getAttackDelayCorrect() + "틱, 노래 "
					+ orig.getAttackSongDelayCorrect() + "틱)이 있어 모든 장이 트랙 전체 MML처럼 그만큼의 쉼표로 시작함");
		}
		int a = firstMeasure;
		Integer remaining = null;
		while (a <= last) {
			if (sheets.size() >= maxSheets) {
				remaining = a;
				break;
			}
			int best = 0;
			for (int c = a; c <= last; c++) {
				if (c < last && !cuttable(map.measureEnd(c))) {
					continue;
				}
				CharLimits.Evaluation ev = build(a, c).check();
				if (ev.fits()) {
					best = c;
					continue;
				}
				if (best == 0 && c > a) {
					throw noPlaceToCut(a, c, null);
				}
				if (best == 0) {
					best = a;
					warnings.add("장 " + (sheets.size() + 1) + ": " + a + "마디 하나만으로도 한도를 넘음(" + ev.over() + ")");
				}
				break;
			}
			int cut = best;
			if (best < last) {
				int floor = Math.max(a, best - (best - a) / 2);
				for (int c = best; c >= floor; c--) {
					if (crossing(map.measureEnd(c)).isEmpty() && cuttable(map.measureEnd(c)) && build(a, c).check().fits()) {
						cut = c;
						break;
					}
				}
			}
			List<CutNote> cutNotes = (cut < last) ? crossing(map.measureEnd(cut)) : List.of();
			Built b = build(a, cut);
			if (b.tuningLost() > 0) {
				warnings.add(TuningMarks.lost("장 " + (sheets.size() + 1), b.tuningLost()));
			}
			Map<String, Integer> chars = new LinkedHashMap<>();
			for (Part p : Part.values()) {
				chars.put(p.key(), b.chars()[p.index()]);
			}
			sheets.add(new Sheet(sheets.size() + 1, a, cut, Math.max(map.measureStart(a), begin), map.measureEnd(cut), b.startBpm(), b.mml(),
					chars, b.check(), b.check().fits(), !cutNotes.isEmpty(), List.copyOf(cutNotes), null));
			a = cut + 1;
		}
		Map<String, Integer> totals = new LinkedHashMap<>();
		for (Part p : Part.values()) {
			int sum = 0;
			for (Sheet s : sheets) {
				sum += s.chars().get(p.key());
			}
			totals.put(p.key(), sum);
		}
		if (remaining != null) {
			warnings.add("max_sheets " + maxSheets + "장으로 끝까지 나누지 못함: " + remaining + "~" + last + "마디가 남음");
		}
		StringBuilder text = new StringBuilder();
		text.append("트랙 ").append(track).append(' ').append(firstMeasure).append('~').append(last).append("마디를 랭크 ").append(rank.name()).append(' ')
				.append(rule).append(" 기준 ").append(sheets.size()).append("장으로: ");
		for (int i = 0; i < sheets.size(); i++) {
			Sheet s = sheets.get(i);
			if (i > 0) {
				text.append(", ");
			}
			text.append(s.index()).append("장 ").append(s.fromMeasure()).append('~').append(s.toMeasure()).append("마디");
			if (s.crossingCut()) {
				text.append("(걸친 음 ").append(s.cutNotes().size()).append("개)");
			}
			if (!s.fits()) {
				text.append("(한도 넘음)");
			}
		}
		text.append(remaining == null ? "." : ". 끝까지 나누지 못함(" + remaining + "마디부터 남음).");
		return new SplitResult(track, orig.getTrackName(), rank.name(), rule, last, carry, sheets.size(), remaining == null,
				remaining, sheets, totals, warnings, text.toString());
	}

	/** 장 i(1부터)의 사본 상태 바이트(.mmi 내용). */
	byte[] stateOf(Sheet s) {
		return build(s.fromMeasure(), s.toMeasure()).state();
	}
}
