package mabibridge.engine;

import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.Collections;
import java.util.Map;
import java.util.NavigableMap;
import java.util.Set;
import java.util.TreeMap;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * How long one note of an instrument sounds while it is held, and whether it stops or fades, by written pitch: resource
 * {@code /mabibridge/engine/hold_time.properties} (what the seconds mean, how they were measured and how to measure them
 * again stand in its header). Read once, needs no sound file. Percussion has no entry.
 */
public final class HoldTime {

	public static final String RESOURCE = "/mabibridge/engine/hold_time.properties";
	/** {@link #seconds}: the instrument sounds for as long as the note is written. */
	public static final double HOLDS = Double.POSITIVE_INFINITY;
	/** Value of a pitch that holds. */
	public static final String HOLDS_TEXT = "holds";
	/** Value of a program that has no sound in the game files the table was measured from. */
	public static final String NONE_TEXT = "none";

	/** How a held tone ends. */
	public enum Kind {
		/** It keeps its level and then stops. */
		SUSTAINS,
		/** Its level falls from the start. */
		FADES,
		/** It does not end. */
		HOLDS;

		/** As the table writes it. */
		public String word() {
			return name().toLowerCase(java.util.Locale.ROOT);
		}
	}

	/** One line: the seconds and the class of its pitches. */
	record Row(NavigableMap<Integer, Double> seconds, NavigableMap<Integer, Kind> kinds) {
		static final Row NONE = new Row(Collections.emptyNavigableMap(), Collections.emptyNavigableMap());

		/** Its own class, or the one both neighbours have. Classes do not interpolate: null between two different ones and outside. */
		Kind kindOf(int written) {
			Map.Entry<Integer, Kind> lo = kinds.floorEntry(written);
			Map.Entry<Integer, Kind> hi = kinds.ceilingEntry(written);
			return lo == null || hi == null || lo.getValue() != hi.getValue() ? null : lo.getValue();
		}

		/** Null where the class is. */
		Double secondsOf(int written) {
			return kindOf(written) == null ? null : at(seconds, written);
		}
	}

	private static Map<Integer, Row> table;

	private HoldTime() {}

	private static synchronized Map<Integer, Row> table() {
		if (table == null) {
			try (InputStream in = HoldTime.class.getResourceAsStream(RESOURCE)) {
				if (in == null) {
					throw new IllegalStateException("not on the class path: " + RESOURCE + " (ant bridge-compile copies it)");
				}
				table = parse(new String(in.readAllBytes(), StandardCharsets.UTF_8));
			} catch (IOException e) {
				throw new IllegalStateException("unreadable: " + RESOURCE, e);
			}
		}
		return table;
	}

	private static final Pattern LINE = Pattern.compile("(\\d+)=(.+)");
	private static final Pattern PITCH = Pattern.compile("(\\d+):(" + HOLDS_TEXT + "|\\d+(?:\\.\\d+)?)");

	/**
	 * Parses the table text. Nothing is passed over: a line that is not in the form of the header, a program named twice, and
	 * whatever {@link #row} refuses → IllegalStateException with the line.
	 */
	static Map<Integer, Row> parse(String text) {
		Map<Integer, Row> all = new TreeMap<>();
		for (String line : text.lines().map(String::strip).filter(l -> !l.isEmpty() && !l.startsWith("#")).toList()) {
			try {
				Matcher m = LINE.matcher(line);
				require(m.matches(), "not <program>=<list>");
				require(all.put(Integer.valueOf(m.group(1)), row(m.group(2))) == null, "a second line for the program");
			} catch (IllegalArgumentException e) {
				throw new IllegalStateException(RESOURCE + ": bad line " + line + " (" + e.getMessage() + ")", e);
			}
		}
		return Collections.unmodifiableMap(all);
	}

	/**
	 * Pitches in rising order, 0 to 127, each with seconds above zero or {@value #HOLDS_TEXT}. Seconds need a class before them, and
	 * a class word needs seconds after it: without them the line would say less than whoever wrote it meant.
	 */
	private static Row row(String value) {
		if (NONE_TEXT.equals(value)) {
			return Row.NONE;
		}
		Row row = new Row(new TreeMap<>(), new TreeMap<>());
		Kind kind = null;
		boolean used = true;
		for (String a : value.split("\\s+")) {
			Kind named = a.equals(Kind.SUSTAINS.word()) ? Kind.SUSTAINS : a.equals(Kind.FADES.word()) ? Kind.FADES : null;
			if (named != null) {
				require(used && named != kind, "a class without seconds of its own before " + a);
				kind = named;
				used = false;
				continue;
			}
			Matcher m = PITCH.matcher(a);
			require(m.matches(), "neither a class nor <pitch>:<seconds>: " + a);
			int pitch = Integer.parseInt(m.group(1));
			require(pitch <= 127 && (row.kinds().isEmpty() || pitch > row.kinds().lastKey()), "pitch out of order or above 127: " + a);
			boolean holds = HOLDS_TEXT.equals(m.group(2));
			double sec = holds ? HOLDS : Double.parseDouble(m.group(2));
			require(holds || (sec > 0 && sec < HOLDS), "seconds: " + a);
			require(holds || kind != null, "seconds without a class: " + a);
			used |= !holds;
			row.seconds().put(pitch, sec);
			row.kinds().put(pitch, holds ? Kind.HOLDS : kind);
		}
		require(used, "a class without seconds of its own at the end");
		return row;
	}

	private static void require(boolean ok, String what) {
		if (!ok) {
			throw new IllegalArgumentException(what);
		}
	}

	/** Programs with a line in the table, {@code none} included. */
	public static Set<Integer> programs() {
		return table().keySet();
	}

	/** The pitches of a program that stand in the table with their seconds; empty for {@code none} and for an unknown program. */
	public static NavigableMap<Integer, Double> anchors(int program) {
		return Collections.unmodifiableNavigableMap(table().getOrDefault(program, Row.NONE).seconds());
	}

	/** Seconds until the sound of a held note is gone, {@link #HOLDS}, or null when the table does not say (as {@link #kind}). */
	public static Double seconds(int program, int written) {
		return table().getOrDefault(program, Row.NONE).secondsOf(written);
	}

	/** How a held note of this pitch ends, or null when the table does not say: unknown program or pitch, or a pitch between two classes. */
	public static Kind kind(int program, int written) {
		return table().getOrDefault(program, Row.NONE).kindOf(written);
	}

	/**
	 * The value of a pitch between two anchors of one class: on a line in the logarithm of the seconds, because one sample played higher ends
	 * sooner by the ratio of the pitches. {@link #HOLDS} when either neighbour holds. Null outside the anchors.
	 */
	public static Double at(NavigableMap<Integer, Double> anchors, int written) {
		Map.Entry<Integer, Double> lo = anchors.floorEntry(written);
		Map.Entry<Integer, Double> hi = anchors.ceilingEntry(written);
		if (lo == null || hi == null) {
			return null;
		}
		if (lo.getKey().equals(hi.getKey())) {
			return lo.getValue();
		}
		if (lo.getValue() == HOLDS || hi.getValue() == HOLDS) {
			return HOLDS;
		}
		double part = (written - lo.getKey()) / (double) (hi.getKey() - lo.getKey());
		return lo.getValue() * Math.pow(hi.getValue() / lo.getValue(), part);
	}
}
