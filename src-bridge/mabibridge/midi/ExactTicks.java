package mabibridge.midi;

import java.util.ArrayList;
import java.util.Collection;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;

/**
 * Start and length of reference notes on the score's grid (multiples of 6, or of 16 from the bar start), triplets kept.
 *
 * <p>{@link Note#tick96} and {@link Note#len96} are rounded to multiples of 6, as MabiIcco imports a MIDI file: an eighth
 * triplet at 32 becomes 30. That is right for finding and comparing notes; notes that go into a score need the real place.</p>
 *
 * <ul>
 * <li>A start moves from tick96 to the triplet point only when the source is on that point (as near as its resolution
 * can say) for every note of the line with that tick96, no other start is 6 ticks away on that side, and the bar has room
 * for a note of 6 behind it. So notes that share a tick96 share a tick here too, the order never changes, and what a
 * player played off the grid stays rounded to 6.</li>
 * <li>An end within one tick of a triplet point or of a multiple of 6 is that point; otherwise the length is len96. The
 * length is one the score can hold (the longest that fits). A start that moved forward takes no end with it past a
 * limit that tick96 and len96 kept: the next start of the line, the end of a bar, the place where the pedal is let go.</li>
 * </ul>
 */
public final class ExactTicks {

	/** Tick and length for the score. */
	public record At(long tick, long len) {}

	private static final int UNIT = 6;
	private static final int TRIPLET = 16;

	private final MeasureMap map;
	private final int resolution;
	/** tick96 of every start of the line → its place. */
	private final TreeMap<Long, Long> starts = new TreeMap<>();

	/**
	 * @param line       the notes that are read together (one track, or the tracks of one draft)
	 * @param map96      bars in ticks of 96 per quarter
	 * @param resolution ticks per quarter of the source
	 */
	public ExactTicks(Collection<Note> line, MeasureMap map96, int resolution) {
		this.map = map96;
		this.resolution = resolution;
		for (Note n : line) {
			long rounded = n.tick96();
			long point = triplet(n.srcTick(), rounded, Math.min(MeasureMap.TPQN96, resolution) - 1);
			boolean room = point <= rounded || map.measureEnd(map.measureOf(rounded)) - point >= UNIT;
			starts.merge(rounded, room ? point : rounded, (a, b) -> a.equals(b) ? a : rounded);
		}
		List<Long> back = new ArrayList<>();
		starts.forEach((rounded, place) -> {
			if (place != rounded.longValue() && starts.containsKey(rounded + (place > rounded ? UNIT : -UNIT))) {
				back.add(rounded);
			}
		});
		back.forEach(t -> starts.put(t, t));
	}

	/**
	 * The triplet point the source tick is on, or {@code rounded}.
	 *
	 * @param within largest distance, in 1/(96 × resolution) quarters
	 */
	private long triplet(long src, long rounded, long within) {
		long bar = map.measureStart(map.measureOf(rounded));
		long at = src * MeasureMap.TPQN96; // in 1/resolution ticks
		long point = bar + Math.round((at / (double) resolution - bar) / TRIPLET) * TRIPLET;
		return point % UNIT != 0 && Math.abs(at - point * resolution) <= within ? point : rounded;
	}

	/** Where a note with this start goes. */
	public long tick(Note n) {
		return starts.getOrDefault(n.tick96(), n.tick96());
	}

	/** Start and length of a note of the line. */
	public At at(Note n) {
		return at(n, false);
	}

	/** Start and length of a note of the line; with {@code pedal} it lasts until the pedal lets it go. */
	public At at(Note n, boolean pedal) {
		long src = pedal ? n.srcPedalEnd() : n.srcEnd();
		long end96 = pedal ? n.pedalEnd96() : n.end96();
		long tick = tick(n);
		long len = end96 - (pedal && n.pedal() ? tick : n.tick96());
		long rounded = MeasureMap.convTick96(src, resolution);
		if (rounded - n.tick96() >= UNIT) {
			long end = triplet(src, rounded, resolution);
			if (end != rounded || Math.abs(src * MeasureMap.TPQN96 - rounded * resolution) <= resolution) {
				len = Math.max(UNIT, end - tick);
			}
		}
		long limit = map.measureEnd(map.measureOf(end96 - 1));
		Map.Entry<Long, Long> next = starts.ceilingEntry(end96);
		if (next != null) {
			limit = Math.min(limit, next.getValue());
		}
		return new At(tick, fit(Math.min(len, limit - tick)));
	}

	/** The longest length up to {@code len} that the score's grid has, at least 6. */
	public static long fit(long len) {
		return Math.max(UNIT, Math.max(len / UNIT * UNIT, len / TRIPLET * TRIPLET));
	}
}
