package mabibridge.engine;

import static mabibridge.engine.EngineException.BAD_ARGUMENT;
import static mabibridge.engine.EngineException.details;

import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Properties;
import java.util.Set;

import jp.fourthline.mmlTools.MMLNoteEvent;
import jp.fourthline.mmlTools.MMLScore;
import jp.fourthline.mmlTools.MMLTempoEvent;
import jp.fourthline.mmlTools.MMLTrack;
import jp.fourthline.mmlTools.core.MMLException;
import jp.fourthline.mmlTools.core.MMLTicks;
import mabibridge.midi.MeasureMap;

/**
 * Lossless / near-lossless note hygiene: {@code score_swap_parts}, {@code score_close_gaps} (modes {@code gaps} and
 * {@code drum_fill}). Shared by {@code score_audit} and the zero-loss stage of {@code score_fit_suggest}.
 *
 * <p>Rules: onsets, pitches and velocities never change and no note is added or removed; only note lengths change.
 * Mode gaps only lengthens notes; drum_fill picks the cheapest hit length up to the next hit, so a hit may get longer
 * or shorter (never below {@link #DRUM_SHORTEN_FLOOR} ticks). A note is never extended across a tempo change (that
 * would put the tempo inside a sounding note), a velocity-0 note (the end padding of {@code score_finalize}) and the
 * note before it keep their lengths, and tuning notes are left alone.</p>
 */
public final class Hygiene {

	public static final String MODE_GAPS = "gaps";
	public static final String MODE_DRUM_FILL = "drum_fill";
	/** Percussion instrument types (drum, percussion, mobile percussion). */
	public static final Set<String> PERCUSSION_TYPES = Set.of("D", "P", "M");
	/**
	 * Programs whose hits keep their sound when lengthened, up to the release tail: drum 27 and snare drum 65. Measured
	 * on the DLS render (test DrumFillRenderTest): RMS of the difference -19 to -44 dB below the signal per
	 * drum key, -29 dB for a full kit, -40 dB for 65; big drum 66, small drum 67, cymbals 68 and hand bells change
	 * completely (about 0 dB), so they take mode gaps like other instruments.
	 */
	public static final Set<Integer> DRUM_FILL_PROGRAMS = Set.of(27, 65);
	/** The three instrument parts (the song part is never swapped). */
	static final List<Part> INSTRUMENT_PARTS = List.of(Part.MELODY, Part.CHORD1, Part.CHORD2);
	/** Microphone programs (the game cuts their notes at 3 seconds). */
	static final Set<Integer> MIC_PROGRAMS = Set.of(120, 121);
	/** Our limit for one microphone note (game cutoff 3 s). */
	public static final double MIC_MAX_SEC = 2.75;
	public static final double MIC_CUTOFF_SEC = 3.0;
	/** Largest max_gap_ticks accepted. */
	public static final int MAX_GAP_LIMIT = 768;

	public static final String DEFAULTS_RESOURCE = "/mabibridge/engine/gap_defaults.properties";

	/** One changed note length. */
	public record Change(String part, int tick, String pos, String name, int fromLen, int toLen) {}

	/** Number of changes that made a note longer ([0]) and shorter ([1]), optionally of one part only (null = all). */
	public static int[] directions(List<Change> changes, String part) {
		int[] d = new int[2];
		for (Change c : changes) {
			if (part == null || part.equals(c.part())) {
				d[c.toLen() > c.fromLen() ? 0 : 1]++;
			}
		}
		return d;
	}

	/**
	 * Result per part. maxGapTicks is null in drum_fill mode; strategy is "gaps", "unchanged" or the drum strategy that
	 * won: "fill" (to the next onset), "min_chars_l" (fewest characters under the default length), "min_chars_table".
	 */
	public record PartReport(String part, Integer maxGapTicks, int notes, int changed, int charsBefore, int charsAfter,
			boolean applied, String strategy, Map<String, Integer> skipped) {}

	/** Response of {@code score_close_gaps}. */
	public record GapResult(boolean ok, boolean dryRun, int track, String name, int program, String instrument, String mode,
			List<String> parts, int fromMeasure, int toMeasure, Map<String, PartReport> partReports, int notesChanged,
			int notesLengthened, int notesShortened,
			Map<String, Integer> charsBefore, Map<String, Integer> charsAfter, int charsSaved, boolean onsetsUnchanged,
			CharLimits.Evaluation rankBefore, CharLimits.Evaluation rankAfter, List<Change> sample,
			Integer snapshotId, Snapshots.SnapshotInfo snapshot, List<String> warnings, String note) {}

	/** Response of {@code score_swap_parts}. */
	public record SwapResult(boolean ok, boolean dryRun, int track, String name, List<String> swapped,
			Map<String, Integer> notesBefore, Map<String, Integer> notesAfter, Map<String, Integer> charsBefore,
			Map<String, Integer> charsAfter, CharLimits.Evaluation rankBefore, CharLimits.Evaluation rankAfter,
			List<String> warnings) {}

	/** Outcome of one close-gaps run on a single-track work copy. notes = final notes per part (index = Part index). */
	record Outcome(List<List<MMLNoteEvent>> notes, Map<String, PartReport> reports, List<Change> changes, int changed) {}

	private Hygiene() {}

	// ======================================================================
	// defaults
	// ======================================================================

	/**
	 * Gap rule of one instrument family (gap_defaults.properties).
	 * maxGap: largest rest closed by default (ticks); slowBpm / slowMaxGap: below that tempo use slowMaxGap; altMaxGap:
	 * for the alt timbre set of region instruments (electric guitar written E4 and up); samePitchMaxGap: largest rest
	 * closed between two notes of the same pitch (wind, voices: 0 keeps the re-attack); maxMs: largest rest in
	 * milliseconds; capSec: a note is never lengthened past this many seconds (about 3 s samples, our 2.75 s limit).
	 */
	public record GapRule(int maxGap, Integer slowBpm, Integer slowMaxGap, Integer altMaxGap, Integer samePitchMaxGap,
			double maxMs, Double capSec) {

		/** Largest rest closed after a note of {@code writtenMidi} at {@code bpm}. */
		int maxGapFor(int program, int writtenMidi, int bpm) {
			if (altMaxGap != null && SoundingPitch.TIMBRE_ALT.equals(SoundingPitch.timbreOf(program, writtenMidi))) {
				return altMaxGap;
			}
			if (slowBpm != null && bpm < slowBpm) {
				return slowMaxGap;
			}
			return maxGap;
		}
	}

	private static Map<Integer, GapRule> gapRules;
	private static GapRule defaultRule;

	private static synchronized void loadRules() {
		if (gapRules != null) {
			return;
		}
		Properties p = new Properties();
		try (InputStream in = Hygiene.class.getResourceAsStream(DEFAULTS_RESOURCE)) {
			if (in == null) {
				throw new IllegalStateException("resource missing: " + DEFAULTS_RESOURCE);
			}
			p.load(new InputStreamReader(in, StandardCharsets.UTF_8));
		} catch (IOException e) {
			throw new IllegalStateException("cannot read " + DEFAULTS_RESOURCE, e);
		}
		Map<Integer, GapRule> m = new LinkedHashMap<>();
		GapRule dflt = null;
		for (String k : p.stringPropertyNames()) {
			GapRule r = parseRule(k, p.getProperty(k));
			if ("default".equals(k.trim())) {
				dflt = r;
				continue;
			}
			for (String prog : k.split(",")) {
				m.put(Integer.parseInt(prog.trim()), r);
			}
		}
		if (dflt == null) {
			throw new IllegalStateException(DEFAULTS_RESOURCE + ": no default");
		}
		defaultRule = dflt;
		gapRules = m;
	}

	/** "gap 12, slow 80 6, alt 6, same 0, ms 80, cap 2.75" (gap required). */
	static GapRule parseRule(String key, String v) {
		Integer gap = null;
		Integer slowBpm = null;
		Integer slowGap = null;
		Integer alt = null;
		Integer same = null;
		double ms = 80;
		Double cap = null;
		for (String f : v.split(",")) {
			String[] w = f.trim().split("\\s+");
			switch (w[0]) {
			case "gap" -> gap = Integer.parseInt(w[1]);
			case "slow" -> {
				slowBpm = Integer.parseInt(w[1]);
				slowGap = Integer.parseInt(w[2]);
			}
			case "alt" -> alt = Integer.parseInt(w[1]);
			case "same" -> same = Integer.parseInt(w[1]);
			case "ms" -> ms = Double.parseDouble(w[1]);
			case "cap" -> cap = Double.parseDouble(w[1]);
			default -> throw new IllegalStateException(DEFAULTS_RESOURCE + ": unknown field " + f + " in " + key);
			}
		}
		if (gap == null) {
			throw new IllegalStateException(DEFAULTS_RESOURCE + ": no gap in " + key);
		}
		return new GapRule(gap, slowBpm, slowGap, alt, same, ms, cap);
	}

	/** Gap rule of the program that sounds a part. */
	public static GapRule gapRule(int soundingProgram) {
		loadRules();
		return gapRules.getOrDefault(soundingProgram, defaultRule);
	}

	/** Default max_gap_ticks for a part played by {@code soundingProgram} (normal timbre and tempo). */
	public static int defaultMaxGap(int soundingProgram, Part part) {
		return gapRule(soundingProgram).maxGap();
	}

	// ======================================================================
	// helpers
	// ======================================================================

	static boolean isPercussion(String type) {
		return type != null && PERCUSSION_TYPES.contains(type);
	}

	/** Track program handled by mode drum_fill (instead of gaps). */
	public static boolean isDrumFill(int program) {
		return DRUM_FILL_PROGRAMS.contains(program);
	}

	static String mode(String m) {
		String v = (m == null || m.isBlank()) ? MODE_GAPS : m.trim().toLowerCase(Locale.ROOT);
		if (!MODE_GAPS.equals(v) && !MODE_DRUM_FILL.equals(v)) {
			throw new EngineException(BAD_ARGUMENT, "mode는 \"gaps\" 또는 \"drum_fill\": " + m, details("mode", m));
		}
		return v;
	}

	/** Seconds between two ticks under the score's tempo list (120 before the first event). */
	public static double seconds(List<MMLTempoEvent> tempos, long from, long to) {
		double sec = 0;
		long cur = from;
		int bpm = MMLTempoEvent.searchOnTick(tempos, from);
		for (MMLTempoEvent e : tempos) {
			long t = e.getTickOffset();
			if (t <= from) {
				continue;
			}
			if (t >= to) {
				break;
			}
			sec += (t - cur) / 96.0 * 60.0 / bpm;
			cur = t;
			bpm = e.getTempo();
		}
		return sec + (to - cur) / 96.0 * 60.0 / bpm;
	}

	/** True when a tempo change lies in [lo, hi). */
	static boolean tempoIn(List<MMLTempoEvent> tempos, long lo, long hi) {
		for (MMLTempoEvent e : tempos) {
			long t = e.getTickOffset();
			if (t >= hi) {
				return false;
			}
			if (t >= lo) {
				return true;
			}
		}
		return false;
	}

	/** First tempo tick strictly after {@code tick}, or Long.MAX_VALUE. */
	static long nextTempo(List<MMLTempoEvent> tempos, long tick) {
		for (MMLTempoEvent e : tempos) {
			if (e.getTickOffset() > tick) {
				return e.getTickOffset();
			}
		}
		return Long.MAX_VALUE;
	}

	/** Characters of a note of {@code len} ticks written by MabiIcco's tick table ("c4&c16"), -1 if not writable. */
	static int noteChars(int len) {
		if (len <= 0) {
			return -1;
		}
		try {
			return new MMLTicks("c", len, true).toMMLText().length();
		} catch (MMLException | RuntimeException e) {
			return -1;
		}
	}

	/** Characters of a rest of {@code len} ticks ("r4r16"), 0 for 0, -1 if not writable. */
	static int restChars(int len) {
		if (len == 0) {
			return 0;
		}
		if (len < 0) {
			return -1;
		}
		try {
			return new MMLTicks("r", len, false).toMMLText().length();
		} catch (MMLException | RuntimeException e) {
			return -1;
		}
	}

	private static String name(MMLNoteEvent e) {
		return NoteSpec.pitchName(e.getNote() + 12);
	}

	static List<List<MMLNoteEvent>> deepCopy(List<List<MMLNoteEvent>> l) {
		List<List<MMLNoteEvent>> c = new ArrayList<>();
		for (List<MMLNoteEvent> p : l) {
			List<MMLNoteEvent> q = new ArrayList<>();
			for (MMLNoteEvent e : p) {
				q.add(e.clone());
			}
			c.add(q);
		}
		return c;
	}

	/** Note lists of the parts in {@code clashParts} other than {@code p} (empty when p does not take part). */
	static List<List<MMLNoteEvent>> others(List<Part> clashParts, Part p, List<List<MMLNoteEvent>> notes) {
		List<List<MMLNoteEvent>> l = new ArrayList<>();
		if (!clashParts.contains(p)) {
			return l;
		}
		for (Part q : clashParts) {
			if (q != p) {
				l.add(notes.get(q.index()));
			}
		}
		return l;
	}

	/**
	 * Number of leading notes that form a {@code score_finalize} signature (4) or 0: offsets 0, u, 2u, 3u, lengths u, u,
	 * u, 5u with u 12 / 24 / 48 and nothing else before 8u (the shape Finalize recognises as its own). Their lengths stay.
	 */
	static int signatureNotes(List<MMLNoteEvent> ns) {
		return signatureNotes(ns, 0, 0);
	}

	static int signatureNotes(List<MMLNoteEvent> ns, int first, int tick) {
		if (ns.size() - first < 4) {
			return 0;
		}
		int u = ns.get(first).getTick();
		if (u != 12 && u != 24 && u != 48) {
			return 0;
		}
		for (int i = 0; i < 4; i++) {
			MMLNoteEvent e = ns.get(first + i);
			if (e.getTickOffset() != tick + i * u || e.getTick() != (i == 3 ? 5 * u : u)) {
				return 0;
			}
		}
		return (ns.size() > first + 4 && ns.get(first + 4).getTickOffset() < tick + 8 * u) ? 0 : 4;
	}

	// ======================================================================
	// planning one part
	// ======================================================================

	/** Lengths treated as clean by the long-note rescue: one note value, straight or triplet. */
	static final Set<Integer> CLEAN = Set.of(6, 12, 18, 24, 36, 48, 72, 96, 144, 192, 288, 384, 16, 32, 64, 128);

	/** True when a note of another part with the same pitch sounds somewhere in [lo, hi). */
	static boolean clashes(List<List<MMLNoteEvent>> others, int note, long lo, long hi) {
		for (List<MMLNoteEvent> l : others) {
			for (MMLNoteEvent y : l) {
				if (y.getTickOffset() >= hi) {
					break;
				}
				if (y.getNote() == note && y.getEndTick() > lo) {
					return true;
				}
			}
		}
		return false;
	}

	/**
	 * Closes rests between a note (starting in [from, to)) and the next one by extending the note to the next onset.
	 * Cap: {@code override} or the instrument rule (tempo / timbre dependent). Guards, in order (skip reasons): tuning
	 * note, velocity 0 on either side, tempo change in the rest, same pitch (wind / voices), rest longer than the rule's
	 * milliseconds, musical rest (note shorter than twice the rest, a short note before a 12+ tick rest, a long note
	 * before a 12+ tick rest unless that rest only completes a clean length), triplet length with a non-triplet rest,
	 * unwritable length, past the rule's seconds cap, a new unison clash with {@code others}. Mutates {@code notes}.
	 */
	static List<Change> closeGapsPart(Part part, List<MMLNoteEvent> notes, long from, long to, Integer override,
			GapRule rule, int program, List<MMLTempoEvent> tempos, List<List<MMLNoteEvent>> others, MeasureMap map,
			Map<String, Integer> skipped) {
		List<Change> ch = new ArrayList<>();
		int sig = signatureNotes(notes);
		for (int i = sig; i + 1 < notes.size(); i++) {
			MMLNoteEvent e = notes.get(i);
			if (e.getTickOffset() < from || e.getTickOffset() >= to) {
				continue;
			}
			MMLNoteEvent n = notes.get(i + 1);
			int gap = n.getTickOffset() - e.getEndTick();
			int bpm = MMLTempoEvent.searchOnTick(tempos, e.getEndTick());
			int cap = override != null ? override : rule.maxGapFor(program, e.getNote() + 12, bpm);
			if (gap <= 0 || gap > cap) {
				continue;
			}
			int len = e.getTick();
			int newLen = n.getTickOffset() - e.getTickOffset();
			String why = null;
			if (e.isTuningNote()) {
				why = "tuning_note";
			} else if (e.getVelocity() == 0 || n.getVelocity() == 0) {
				why = "velocity_0";
			} else if (tempoIn(tempos, e.getEndTick(), n.getTickOffset())) {
				why = "tempo_change";
			} else if (rule.samePitchMaxGap() != null && n.getNote() == e.getNote() && gap > rule.samePitchMaxGap()) {
				why = "same_pitch";
			} else if (seconds(tempos, e.getEndTick(), n.getTickOffset()) * 1000.0 > rule.maxMs() + 1e-6) {
				why = "rest_too_long_ms";
			} else if (len < 2 * gap || (len <= 24 && gap >= 12)
					|| (len >= 192 && gap >= 12 && !(!CLEAN.contains(len) && CLEAN.contains(len + gap)))) {
				why = "musical_rest";
			} else if (len % 16 == 0 && len % 6 != 0 && gap % 16 != 0) {
				why = "triplet_grid";
			} else if (noteChars(newLen) < 0) {
				why = "not_writable";
			} else if (rule.capSec() != null && seconds(tempos, e.getTickOffset(), n.getTickOffset()) > rule.capSec() + 1e-9) {
				why = "over_cap_sec";
			} else if (clashes(others, e.getNote(), e.getEndTick(), n.getTickOffset())) {
				why = "unison_clash";
			}
			if (why != null) {
				skipped.merge(why, 1, Integer::sum);
				continue;
			}
			ch.add(new Change(part.key(), e.getTickOffset(), map.position(e.getTickOffset()).toString(), name(e), len, newLen));
			e.setTick(newLen);
		}
		return ch;
	}

	/**
	 * drum_fill never shortens a hit below this many ticks (a 16th note; a hit that is already shorter is never
	 * shortened). Shortening carries most of the savings (four real drum tracks: 331 characters with shortening, 113
	 * without) and this floor cost none of them; it bounds the worst case of one drum key with every held hit cut to 24
	 * ticks (DrumFillRenderTest).
	 */
	public static final int DRUM_SHORTEN_FLOOR = 24;

	/** Drum fill strategies: to the next onset; fewest characters under the default length; fewest tick-table characters. */
	static final String STRATEGY_FILL = "fill";
	static final String STRATEGY_L_AWARE = "min_chars_l";
	static final String STRATEGY_PLAIN = "min_chars_table";
	static final List<String> DRUM_STRATEGIES = List.of(STRATEGY_FILL, STRATEGY_L_AWARE, STRATEGY_PLAIN);

	private static int[] allTokenTicks;

	/** Every length of MabiIcco's tick table written as one token ("1".."64", dotted). */
	static synchronized int[] allTokenTicks() {
		if (allTokenTicks == null) {
			java.util.TreeSet<Integer> t = new java.util.TreeSet<>(
					jp.fourthline.mmlTools.core.MMLTickTable.getInstance().getTable().values());
			allTokenTicks = t.stream().mapToInt(Integer::intValue).toArray();
		}
		return allTokenTicks;
	}

	/** Standard single-token lengths (whole to 64th, plain and dotted) tried as hit lengths by min_chars_l. */
	static final int[] STANDARD_TICKS = { 384, 576, 192, 288, 96, 144, 48, 72, 24, 36, 12, 18, 6, 9 };

	/**
	 * Characters of a duration as MabiIcco writes it (tick-table decomposition, notes tied with '&amp;', rests repeated),
	 * when the default length is {@code d} ("8", "16", ...; null = none): a token of length d drops its digits ("c"),
	 * one of d dotted keeps only the dot ("c."). -1 if not writable, 0 for a rest of 0 ticks.
	 */
	static int durChars(int len, boolean note, String d) {
		if (len == 0 && !note) {
			return 0;
		}
		if (len <= 0) {
			return -1;
		}
		String text;
		try {
			text = new MMLTicks(note ? "c" : "r", len, note).toMMLText();
		} catch (MMLException | RuntimeException e) {
			return -1;
		}
		String[] tokens = note ? text.split("&") : text.substring(1).split("r");
		int cost = note ? tokens.length - 1 : 0;
		for (String t : tokens) {
			String num = note ? t.substring(1) : t;
			if (d != null && num.equals(d)) {
				cost += 1;
			} else if (d != null && num.equals(d + ".")) {
				cost += 2;
			} else {
				cost += 1 + num.length();
			}
		}
		return cost;
	}

	/** Tie-break of min_chars_table for equal cost: the previous hit's length, then no rest, then the longer length. */
	private static boolean better(int len, int best, int prev, int span) {
		if ((len == prev) != (best == prev)) {
			return len == prev;
		}
		if ((len == span) != (best == span)) {
			return len == span;
		}
		return len > best;
	}

	/** Length text of the first token MabiIcco writes for {@code len} ("4." for 144), or null. */
	static String firstToken(int len) {
		try {
			String t = new MMLTicks("c", len, true).toMMLText().split("&")[0];
			return t.substring(1);
		} catch (MMLException | RuntimeException e) {
			return null;
		}
	}

	/** Most frequent first-token length of the notes (the default length the optimizer will most likely use). */
	static String dominantLength(List<MMLNoteEvent> notes) {
		Map<String, Integer> count = new LinkedHashMap<>();
		for (MMLNoteEvent e : notes) {
			String t = firstToken(e.getTick());
			if (t != null) {
				count.merge(t, 1, Integer::sum);
			}
		}
		String best = null;
		int n = -1;
		for (Map.Entry<String, Integer> e : count.entrySet()) {
			if (e.getValue() > n) {
				best = e.getKey();
				n = e.getValue();
			}
		}
		return best;
	}

	/**
	 * One-shot fill for percussion: every hit (starting in [from, to), not the last of the part, not before a velocity-0
	 * note) gets a length up to the next onset, never shorter than min(current length, {@link #DRUM_SHORTEN_FLOOR}).
	 * {@code fillAll}: exactly to the next onset where writable. Otherwise the length (the current one, the full span, or
	 * a standard length) with the fewest characters of note + following rest under the part's dominant default length,
	 * in two passes (the default is re-estimated after the first); ties keep the current length, then prefer the full
	 * span. So a hit may get longer or shorter.
	 */
	static List<Change> drumFillPart(Part part, List<MMLNoteEvent> notes, long from, long to, List<MMLTempoEvent> tempos,
			List<List<MMLNoteEvent>> others, MeasureMap map, String strategy, Map<String, Integer> skipped) {
		boolean fillAll = STRATEGY_FILL.equals(strategy);
		boolean plain = STRATEGY_PLAIN.equals(strategy);
		int[] chosen = new int[notes.size()];
		String d = plain ? null : dominantLength(notes);
		int passes = (fillAll || plain) ? 1 : 2;
		int sig = signatureNotes(notes);
		for (int pass = 0; pass < passes; pass++) {
			Map<String, Integer> sk = new LinkedHashMap<>();
			for (int i = 0; i < notes.size(); i++) {
				chosen[i] = notes.get(i).getTick();
			}
			int prevLen = -1;
			for (int i = sig; i + 1 < notes.size(); i++) {
				MMLNoteEvent e = notes.get(i);
				if (e.getTickOffset() < from || e.getTickOffset() >= to) {
					continue;
				}
				MMLNoteEvent n = notes.get(i + 1);
				if (e.isTuningNote()) {
					sk.merge("tuning_note", 1, Integer::sum);
					continue;
				}
				if (e.getVelocity() == 0 || n.getVelocity() == 0) {
					// the end padding of score_finalize and the hit before it stay as they are (same rule as gaps)
					sk.merge("velocity_0", 1, Integer::sum);
					continue;
				}
				int span = n.getTickOffset() - e.getTickOffset();
				long nt = nextTempo(tempos, e.getTickOffset());
				if (nt < e.getEndTick()) {
					sk.merge("tempo_change", 1, Integer::sum); // already sounds across a tempo change: leave it
					continue;
				}
				int upper = (int) Math.min(span, nt - e.getTickOffset());
				// no new unison clash: stop before another part's hit of the same key (keep the length if one already sounds)
				for (List<MMLNoteEvent> l : others) {
					for (MMLNoteEvent y : l) {
						if (y.getTickOffset() >= e.getTickOffset() + upper) {
							break;
						}
						if (y.getNote() == e.getNote() && y.getEndTick() > e.getEndTick()) {
							upper = Math.max(e.getTick(), Math.min(upper, y.getTickOffset() - e.getTickOffset()));
						}
					}
				}
				int best = -1;
				if (fillAll) {
					if (noteChars(upper) > 0 && restChars(span - upper) >= 0) {
						best = upper;
					}
				} else {
					int bestCost = Integer.MAX_VALUE;
					List<Integer> cands = new ArrayList<>();
					cands.add(e.getTick());
					cands.add(upper);
					for (int t : plain ? allTokenTicks() : STANDARD_TICKS) {
						cands.add(t);
					}
					for (int len : cands) {
						int rest = span - len;
						if (len < e.getTick() && len < DRUM_SHORTEN_FLOOR) {
							continue; // never shorten below the floor
						}
						if (len < NoteSpec.TICK_UNIT || len > upper || (rest > 0 && rest < NoteSpec.TICK_UNIT)) {
							continue;
						}
						int nc = durChars(len, true, d);
						int rc = durChars(rest, false, d);
						if (nc < 0 || rc < 0) {
							continue;
						}
						int cost = nc + rc;
						if (best < 0 || cost < bestCost || (plain && cost == bestCost && better(len, best, prevLen, span))) {
							best = len;
							bestCost = cost;
						}
					}
				}
				if (best < 0) {
					sk.merge("not_writable", 1, Integer::sum);
					continue;
				}
				chosen[i] = best;
				prevLen = best;
			}
			if (pass + 1 == passes) {
				skipped.putAll(sk);
			} else {
				Map<String, Integer> count = new LinkedHashMap<>();
				for (int len : chosen) {
					String t = firstToken(len);
					if (t != null) {
						count.merge(t, 1, Integer::sum);
					}
				}
				d = count.entrySet().stream().max(Map.Entry.comparingByValue()).map(Map.Entry::getKey).orElse(d);
			}
		}
		List<Change> ch = new ArrayList<>();
		for (int i = 0; i < notes.size(); i++) {
			MMLNoteEvent e = notes.get(i);
			if (chosen[i] != e.getTick()) {
				ch.add(new Change(part.key(), e.getTickOffset(), map.position(e.getTickOffset()).toString(), name(e),
						e.getTick(), chosen[i]));
				e.setTick(chosen[i]);
			}
		}
		return ch;
	}

	// ======================================================================
	// one run on a work copy
	// ======================================================================

	/**
	 * Runs gap closing / drum fill on a single-track work copy (track 0 of {@code work}) starting from {@code base}
	 * notes. Parts whose characters would grow are left unchanged when {@code skipGrow}. Leaves the work copy holding
	 * the final notes, generated.
	 */
	static Outcome run(MMLScore work, List<List<MMLNoteEvent>> base, List<Part> parts, long from, long to,
			Integer maxGapOverride, String mode, boolean skipGrow, InstrumentTable table, MeasureMap map) {
		MMLTrack wt = work.getTrack(0);
		InstrumentTable.Instrument inst = table.get(wt.getProgram());
		String type = inst == null ? null : inst.type();
		List<MMLTempoEvent> tempos = work.getTempoEventList();
		TrackCopy.putNotes(wt, base);
		TrackCopy.generate(work, "score_close_gaps");
		int[] before = TrackCopy.mmlChars(wt);

		Map<String, PartReport> reports = new LinkedHashMap<>();
		List<List<MMLNoteEvent>> finalNotes = deepCopy(base);
		List<Change> changes = new ArrayList<>();
		int changed = 0;
		if (MODE_DRUM_FILL.equals(mode)) {
			// several whole-part strategies, then per part the fewest characters (MabiIcco's optimizer decides)
			Map<String, List<List<MMLNoteEvent>>> tries = new LinkedHashMap<>();
			Map<String, Map<Part, List<Change>>> chs = new LinkedHashMap<>();
			Map<String, int[]> chars = new LinkedHashMap<>();
			Map<Part, Map<String, Integer>> skips = new LinkedHashMap<>();
			for (String st : DRUM_STRATEGIES) {
				List<List<MMLNoteEvent>> t = deepCopy(base);
				Map<Part, List<Change>> c = new LinkedHashMap<>();
				List<Part> clashPs = ScoreChecks.clashParts(wt, type);
				for (Part p : parts) {
					Map<String, Integer> sk = new LinkedHashMap<>();
					c.put(p, drumFillPart(p, t.get(p.index()), from, to, tempos, others(clashPs, p, t), map, st, sk));
					if (STRATEGY_FILL.equals(st)) {
						skips.put(p, sk);
					}
				}
				TrackCopy.putNotes(wt, t);
				TrackCopy.generate(work, "score_close_gaps drum_fill");
				tries.put(st, t);
				chs.put(st, c);
				chars.put(st, TrackCopy.mmlChars(wt));
			}
			for (Part p : parts) {
				int i = p.index();
				int b = before[i];
				String strategy = "unchanged";
				int after = b;
				List<Change> pc = List.of();
				int tried = 0;
				for (String st : DRUM_STRATEGIES) {
					List<Change> c = chs.get(st).get(p);
					tried = Math.max(tried, c.size());
					int a = chars.get(st)[i];
					if (!c.isEmpty() && (skipGrow ? a < after : (pc.isEmpty() || a < after))) {
						strategy = st;
						after = a;
						pc = c;
						finalNotes.set(i, tries.get(st).get(i));
					}
				}
				Map<String, Integer> sk = new LinkedHashMap<>(skips.get(p));
				if (pc.isEmpty() && tried > 0) {
					sk.put("part_would_grow", tried);
				}
				reports.put(p.key(), new PartReport(p.key(), null, base.get(i).size(), pc.size(), b, after, !pc.isEmpty(),
						strategy, sk));
				changes.addAll(pc);
				changed += pc.size();
			}
		} else {
			List<List<MMLNoteEvent>> tried = deepCopy(base);
			Map<Part, List<Change>> chs = new LinkedHashMap<>();
			Map<Part, Map<String, Integer>> skips = new LinkedHashMap<>();
			Map<Part, Integer> gaps = new LinkedHashMap<>();
			List<Part> clashPs = ScoreChecks.clashParts(wt, type);
			for (Part p : parts) {
				int prog = SoundingPitch.programFor(wt.getProgram(), wt.getSongProgram(), p, type);
				GapRule rule = gapRule(prog);
				int mg = maxGapOverride != null ? maxGapOverride : rule.maxGap();
				Map<String, Integer> sk = new LinkedHashMap<>();
				chs.put(p, closeGapsPart(p, tried.get(p.index()), from, to, maxGapOverride, rule, prog, tempos,
						others(clashPs, p, tried), map, sk));
				skips.put(p, sk);
				gaps.put(p, mg);
			}
			TrackCopy.putNotes(wt, tried);
			TrackCopy.generate(work, "score_close_gaps");
			int[] after = TrackCopy.mmlChars(wt);
			for (Part p : parts) {
				int i = p.index();
				List<Change> pc = chs.get(p);
				boolean ok = !pc.isEmpty() && (!skipGrow || after[i] <= before[i]);
				Map<String, Integer> sk = new LinkedHashMap<>(skips.get(p));
				if (!pc.isEmpty() && !ok) {
					sk.put("part_would_grow", pc.size());
				}
				if (ok) {
					finalNotes.set(i, tried.get(i));
					changes.addAll(pc);
					changed += pc.size();
				}
				reports.put(p.key(), new PartReport(p.key(), gaps.get(p), base.get(i).size(), ok ? pc.size() : 0, before[i],
						ok ? after[i] : before[i], ok, ok ? "gaps" : "unchanged", sk));
			}
		}
		TrackCopy.putNotes(wt, finalNotes);
		TrackCopy.generate(work, "score_close_gaps");
		// exact final characters (a reverted part can move tempo commands only if lengths crossed tempo ticks, which they
		// never do; still report what the generator wrote)
		int[] fin = TrackCopy.mmlChars(wt);
		for (Map.Entry<String, PartReport> e : reports.entrySet()) {
			PartReport r = e.getValue();
			int i = Part.of(r.part()).index();
			e.setValue(new PartReport(r.part(), r.maxGapTicks(), r.notes(), r.changed(), before[i], fin[i], r.applied(),
					r.strategy(), r.skipped()));
		}
		checkOnsets(base, finalNotes);
		return new Outcome(finalNotes, reports, changes, changed);
	}

	/** Same count, onset, pitch and velocity of every note; IllegalStateException otherwise (a bug, never user input). */
	static void checkOnsets(List<List<MMLNoteEvent>> a, List<List<MMLNoteEvent>> b) {
		for (int p = 0; p < a.size(); p++) {
			List<MMLNoteEvent> x = a.get(p);
			List<MMLNoteEvent> y = b.get(p);
			if (x.size() != y.size()) {
				throw new IllegalStateException("note count changed in part " + p);
			}
			for (int i = 0; i < x.size(); i++) {
				MMLNoteEvent m = x.get(i);
				MMLNoteEvent n = y.get(i);
				if (m.getTickOffset() != n.getTickOffset() || m.getNote() != n.getNote() || m.getVelocity() != n.getVelocity()) {
					throw new IllegalStateException("onset / pitch / velocity changed in part " + p + " at " + m.getTickOffset());
				}
				if (i + 1 < y.size() && n.getEndTick() > y.get(i + 1).getTickOffset()) {
					throw new IllegalStateException("overlap created in part " + p + " at " + n.getTickOffset());
				}
			}
		}
	}

	/** Parts to work on: given keys (validated) or the instrument's parts among melody/chord1/chord2. */
	static List<Part> parts(List<String> keys, InstrumentTable.Instrument inst, boolean allowSong) {
		List<Part> l = new ArrayList<>();
		if (keys == null) {
			for (Part p : INSTRUMENT_PARTS) {
				if (inst == null || inst.allowsPart(p)) {
					l.add(p);
				}
			}
			return l;
		}
		if (keys.isEmpty()) {
			throw new EngineException(BAD_ARGUMENT, "parts가 비어 있음(생략하면 악기가 쓰는 파트 모두)");
		}
		for (String k : keys) {
			Part p = Part.of(k);
			if (p == Part.SONG && !allowSong) {
				throw new EngineException(BAD_ARGUMENT, "mode drum_fill은 노래 파트를 다루지 않음", details("part", k));
			}
			if (!l.contains(p)) {
				l.add(p);
			}
		}
		l.sort((x, y) -> Integer.compare(x.index(), y.index()));
		return l;
	}
}
