package mabibridge.midi;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;
import java.util.TreeSet;

/**
 * A reference drum track (General MIDI keys) spread over the parts of one track of the game's drum set (27). Reads only.
 *
 * <p>The rule, for the hits of one tick:</p>
 * <ol>
 * <li>Every key is translated by the table of the drum set. A key without an entry is counted, not written.</li>
 * <li>Two hits that become the same key are one hit, the louder one (two parts of a track cut each other on the same key).</li>
 * <li>Melody takes the first of crash, ride, hat; chord 1 the snare (snare, rim, side stick), without one the kick.</li>
 * <li>What is left (kick, toms, snares, cymbals, in this order) goes to chord 2, then to a part that is still free. A hit
 * that finds none is counted, not written.</li>
 * <li>A hit lasts until the next hit of its part or the next hit of its key in any part, at most a quarter note, and never past
 * the last bar asked for (so score_replace_range takes the same bars).</li>
 * </ol>
 * <p>Nothing else is decided here: no hit is added, ticks are those of {@link ExactTicks}, velocities those of
 * {@link VoiceDraft#vel15}.</p>
 */
public final class DrumDraft {

	/** Longest hit. */
	public static final int MAX_LEN = MeasureMap.TPQN96;

	/** A key of the drum set: its class is kick, snare, tom, hat, crash or ride. */
	public record Key(int key, String kind) {}

	/** How many hits of one key, and the first and last position. */
	public record Count(int key, int count, String first, String last) {}

	/**
	 * @param inputNotes        drum notes read = notes written + merged + overflow + untranslated + skippedZeroLength
	 * @param merged            by set key: hits that fell on a hit of the same key
	 * @param overflow          by set key: hits without a free part
	 * @param untranslated      by General MIDI key: hits the set has no key for
	 * @param truncatedFromTick first tick left out because of maxNotes, or null
	 */
	public record Result(List<VoiceDraft.Voice> voices, int total, int inputNotes, int skippedZeroLength, List<Count> merged,
			List<Count> overflow, List<Count> untranslated, Long truncatedFromTick) {}

	private static final List<String> CYMBALS = List.of("crash", "ride", "hat");
	private static final List<String> BEATS = List.of("snare", "kick");
	private static final List<String> REST = List.of("kick", "tom", "snare", "crash", "ride", "hat");

	private record Hit(long tick, int key, Note note) {}

	private DrumDraft() {}

	/**
	 * @param notes       notes of the tracks in the bars wanted
	 * @param lastMeasure last bar wanted
	 * @param table       General MIDI key → key of the drum set
	 * @param voices      parts to use, 1 to 3
	 * @param maxNotes    most notes; later ticks are left out whole
	 */
	public static Result draft(List<Note> notes, int lastMeasure, MeasureMap map96, int resolution, Map<Integer, Key> table, int voices,
			int maxNotes) {
		List<Note> known = notes.stream().filter(n -> n.srcLength() > 0 && table.containsKey(n.pitch())).toList();
		ExactTicks grid = new ExactTicks(known, map96, resolution);
		TreeMap<Long, TreeMap<Integer, Note>> ticks = new TreeMap<>();
		List<Hit> merged = new ArrayList<>();
		for (Note n : known) {
			long tick = grid.tick(n);
			int key = table.get(n.pitch()).key();
			Note other = ticks.computeIfAbsent(tick, t -> new TreeMap<>()).putIfAbsent(key, n);
			if (other != null) {
				boolean louder = n.velocity() > other.velocity();
				if (louder) {
					ticks.get(tick).put(key, n);
				}
				merged.add(new Hit(tick, key, louder ? other : n));
			}
		}

		Map<Integer, String> kinds = new HashMap<>();
		table.values().forEach(k -> kinds.put(k.key(), k.kind()));
		List<TreeMap<Long, Hit>> parts = new ArrayList<>();
		for (int i = 0; i < voices; i++) {
			parts.add(new TreeMap<>());
		}
		List<Hit> overflow = new ArrayList<>();
		Map<Integer, TreeSet<Long>> written = new HashMap<>();
		ticks.forEach((tick, group) -> {
			Hit[] at = new Hit[VoiceDraft.MAX_VOICES];
			List<Hit> left = new ArrayList<>();
			group.forEach((key, n) -> left.add(new Hit(tick, key, n)));
			at[0] = takeFirst(left, kinds, CYMBALS);
			at[1] = voices > 1 ? takeFirst(left, kinds, BEATS) : null;
			for (int part : new int[] { 2, 1, 0 }) {
				if (part < voices && at[part] == null) {
					at[part] = takeFirst(left, kinds, REST);
				}
			}
			overflow.addAll(left);
			for (int i = 0; i < voices; i++) {
				if (at[i] != null) {
					parts.get(i).put(tick, at[i]);
					written.computeIfAbsent(at[i].key(), k -> new TreeSet<>()).add(tick);
				}
			}
		});

		long rangeEnd = map96.measureEnd(lastMeasure);
		List<Long> starts = new ArrayList<>();
		parts.forEach(p -> starts.addAll(p.keySet()));
		starts.sort(null);
		Long cut = starts.size() > maxNotes ? starts.get(maxNotes) : null;
		long limit = cut == null ? rangeEnd : cut;

		List<VoiceDraft.Voice> out = new ArrayList<>();
		int total = 0;
		for (int i = 0; i < voices; i++) {
			List<VoiceDraft.DraftNote> l = new ArrayList<>();
			for (Hit h : parts.get(i).headMap(limit).values()) {
				long end = Math.min(rangeEnd, h.tick() + MAX_LEN);
				Long next = parts.get(i).higherKey(h.tick());
				Long same = written.get(h.key()).higher(h.tick());
				end = Math.min(end, next == null ? end : next);
				end = Math.min(end, same == null ? end : same);
				l.add(new VoiceDraft.DraftNote(h.tick(), ExactTicks.fit(end - h.tick()), h.key(), VoiceDraft.vel15(h.note().velocity()),
						map96.position(h.tick()).toString(), h.note().track(), h.note().velocity()));
			}
			total += l.size();
			out.add(new VoiceDraft.Voice(i + 1, VoiceDraft.partFor(i, voices), List.copyOf(l)));
		}
		int input = 0;
		int zero = 0;
		List<Hit> unknown = new ArrayList<>();
		for (Note n : notes) {
			long tick = grid.tick(n);
			if (tick >= limit) {
				continue;
			}
			input++;
			if (n.srcLength() <= 0) {
				zero++;
			} else if (!table.containsKey(n.pitch())) {
				unknown.add(new Hit(tick, n.pitch(), n));
			}
		}
		return new Result(List.copyOf(out), total, input, zero, counts(merged, limit, map96), counts(overflow, limit, map96),
				counts(unknown, limit, map96), cut);
	}

	/** Takes the first hit out of {@code left}: by the order of the kinds, then the lower key. */
	private static Hit takeFirst(List<Hit> left, Map<Integer, String> kinds, List<String> order) {
		for (String kind : order) {
			for (Hit h : left) { // ascending keys
				if (kind.equals(kinds.get(h.key()))) {
					left.remove(h);
					return h;
				}
			}
		}
		return null;
	}

	private static List<Count> counts(List<Hit> hits, long limit, MeasureMap map96) {
		TreeMap<Integer, TreeMap<Long, Integer>> byKey = new TreeMap<>();
		for (Hit h : hits) {
			if (h.tick() < limit) {
				byKey.computeIfAbsent(h.key(), k -> new TreeMap<>()).merge(h.tick(), 1, Integer::sum);
			}
		}
		List<Count> out = new ArrayList<>();
		byKey.forEach((key, at) -> out.add(new Count(key, at.values().stream().mapToInt(Integer::intValue).sum(),
				map96.position(at.firstKey()).toString(), map96.position(at.lastKey()).toString())));
		return out;
	}
}
