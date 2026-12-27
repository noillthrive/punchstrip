package mabibridge.render;

import java.io.PrintStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Collection;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.NavigableMap;
import java.util.TreeMap;
import java.util.TreeSet;

import jp.fourthline.mabiicco.midi.InstClass;
import jp.fourthline.mabiicco.midi.MabiDLS;
import mabibridge.engine.BridgeEngine;
import mabibridge.engine.HoldTime;
import mabibridge.engine.InstrumentTable;
import mabibridge.engine.NoteSpec;
import mabibridge.engine.Project;

/**
 * Writes {@code src-bridge/mabibridge/engine/hold_time.properties}: renders one long note of every pitch of every melodic
 * instrument in the installed game files, measures when its sound is gone, and keeps the fewest pitches from which
 * {@link HoldTime#at} gives all of them back within {@link #TOLERANCE_SEC}. Every pitch is measured because many instruments have
 * a recording of its own for each, and neighbours can differ by a second. Takes less than a minute. From the repository root,
 * after {@code ant bridge-test} (it compiles this class), on one line:
 *
 * <pre>
 * java -Dmabiicco.test_mode -Djava.awt.headless=true -Duser.home=dest-bridge-test/home
 *   --add-exports java.desktop/com.sun.media.sound=ALL-UNNAMED
 *   -cp "dest-bridge-test/classes;dest-bridge;MabiIcco.jar;lib/gson/*;lib/flatlaf/*;lib/commons-compress/*"
 *   mabibridge.render.HoldTimeTable src-bridge/mabibridge/engine/hold_time.properties
 * </pre>
 */
public final class HoldTimeTable {

	/** Length of a measured note. A sound that is still there at its end holds. */
	static final int NOTE_SEC = 12;
	/** The sound is gone when it stays this far below its level at {@link #REF_SEC}. */
	static final double DROP_DB = 20;
	/** After the attack. */
	static final double REF_SEC = 0.3;
	/** A sound this far below its loudest moment at {@link #REF_SEC} was shorter than that: then the loudest moment is the reference. */
	static final double OVER_DB = 40;
	static final double TOLERANCE_SEC = 0.1;
	/** The tone keeps its level while it is within this of its level at {@link #REF_SEC}. */
	static final double STEADY_DB = 6;
	/** A tone sustains when it keeps its level for more than this share of the time until it is gone (an even fade: 0.3). */
	static final double STEADY_SHARE = 0.5;
	/** A sound that is over this early is no held tone. */
	private static final double SHORT_SEC = 0.5;
	private static final int VELOCITY = 10;
	private static final int NOTES_PER_RENDER = 12;
	private static final int TICKS_PER_SEC = 192; // tempo 120
	private static final int RATE = (int) SynthSettings.SAMPLE_RATE;

	private HoldTimeTable() {}

	/** A program whose notes are judged: every type but the percussion ones and "0". */
	static boolean melodic(InstrumentTable.Instrument i) {
		return "NKVC".contains(i.type());
	}

	static BridgeEngine engine(Path snapshots) {
		BridgeEngine e = new BridgeEngine(BridgeEngine.Config.defaults().withSnapshots(snapshots));
		e.ensureDls();
		return e;
	}

	/** Written pitches with a sample in the loaded game files; empty when the program has no instrument there. */
	static TreeSet<Integer> pitches(int program) {
		TreeSet<Integer> keys = new TreeSet<>();
		for (InstClass c : MabiDLS.getInstance().getAllInst()) {
			for (int k = NoteSpec.MIN_MIDI; k <= NoteSpec.MAX_MIDI && c.getProgram() == program; k++) {
				if (c.isValid4DLS(k - 12)) {
					keys.add(k);
				}
			}
		}
		return keys;
	}

	/**
	 * One measured pitch. gone: seconds from the written start of a held note until its sound is gone ({@link HoldTime#HOLDS}: not
	 * within the note); steady: share of the time from {@link #REF_SEC} to that end during which the tone keeps its level.
	 */
	record Tone(double gone, double steady) {}

	static NavigableMap<Integer, Tone> measure(BridgeEngine engine, InstrumentTable.Instrument inst, Collection<Integer> pitches,
			int noteSec, int velocity) {
		NavigableMap<Integer, Tone> out = new TreeMap<>();
		List<Integer> all = new ArrayList<>(pitches);
		String part = "V".equals(inst.type()) || "C".equals(inst.type()) ? "song" : "melody";
		int slot = noteSec + 1;
		for (int from = 0; from < all.size(); from += NOTES_PER_RENDER) {
			List<Integer> some = all.subList(from, Math.min(all.size(), from + NOTES_PER_RENDER));
			Project p = engine.newProject("hold " + inst.program(), null, "4/4", 120);
			p.addTrack("t", inst.program(), null, null, null);
			List<NoteSpec> notes = new ArrayList<>();
			for (int i = 0; i < some.size(); i++) {
				notes.add(NoteSpec.at((long) i * slot * TICKS_PER_SEC, noteSec * TICKS_PER_SEC, some.get(i), velocity));
			}
			p.putNotes(1, part, notes, "strict", false);
			OfflineRenderer.Audio au = WavRender.renderInMemory(engine, p,
					new WavRender.Request(null, null, null, null, null, 1.0, null, null, false)).get(0);
			for (int i = 0; i < some.size(); i++) {
				out.put(some.get(i), tone(au, i * slot, noteSec));
			}
		}
		return out;
	}

	/** Gone: start of the last 50 ms window (every 10 ms) that is not yet {@link #DROP_DB} below the reference. */
	private static Tone tone(OfflineRenderer.Audio au, int startSec, int noteSec) {
		double[] tenMs = new double[noteSec * 100];
		for (int t = 0; t < tenMs.length; t++) {
			tenMs[t] = energy(au, startSec * RATE + t * (RATE / 100), RATE / 100);
		}
		double[] power = new double[tenMs.length - 10]; // the key is let go at the end of the note
		double loudest = 0;
		for (int w = 0; w < power.length; w++) {
			power[w] = tenMs[w] + tenMs[w + 1] + tenMs[w + 2] + tenMs[w + 3] + tenMs[w + 4];
			loudest = Math.max(loudest, power[w]);
		}
		if (loudest == 0) {
			throw new IllegalStateException("a pitch with a sample rendered silent");
		}
		double ref = power[(int) Math.round(REF_SEC * 100)];
		double limit = (ref < loudest * Math.pow(10, -OVER_DB / 10) ? loudest : ref) * Math.pow(10, -DROP_DB / 10);
		int last = power.length - 1;
		while (power[last] < limit) {
			last--;
		}
		if (last == power.length - 1) {
			return new Tone(HoldTime.HOLDS, 1);
		}
		return new Tone((last + 1) / 100.0, last < SHORT_SEC * 100 ? 0 : steady(tenMs, last));
	}

	/** By means over 200 ms, so that vibrato does not decide. */
	private static double steady(double[] tenMs, int last) {
		int from = (int) Math.round(REF_SEC * 100);
		double limit = mean(tenMs, from) * Math.pow(10, -STEADY_DB / 10);
		int t = last;
		while (t > from && mean(tenMs, t) < limit) {
			t--;
		}
		return (t - from) / (double) (last - from);
	}

	private static double mean(double[] tenMs, int from) {
		double sum = 0;
		int to = Math.min(tenMs.length, from + 20);
		for (int t = from; t < to; t++) {
			sum += tenMs[t];
		}
		return sum / (to - from);
	}

	private static double energy(OfflineRenderer.Audio au, int frame, int frames) {
		double sum = 0;
		int end = Math.min(au.length(), (frame + frames) * SynthSettings.FRAME_BYTES);
		for (int i = frame * SynthSettings.FRAME_BYTES; i + 1 < end; i += 2) {
			double v = (short) ((au.pcm()[i] & 0xff) | (au.pcm()[i + 1] << 8));
			sum += v * v;
		}
		return sum;
	}

	private static double median(Collection<Tone> tones) {
		return tones.stream().mapToDouble(Tone::steady).sorted().skip(tones.size() / 2).findFirst().orElseThrow();
	}

	/**
	 * Which pitches sustain. An instrument whose pitches fade in the median fades as a whole: whoever writes for it expects that.
	 * In any other one a pitch goes by the median of the octave around it, so that a single recording decides nothing.
	 */
	static NavigableMap<Integer, HoldTime.Kind> kinds(NavigableMap<Integer, Tone> measured) {
		NavigableMap<Integer, Tone> ending = new TreeMap<>(measured);
		ending.values().removeIf(t -> t.gone() == HoldTime.HOLDS);
		NavigableMap<Integer, HoldTime.Kind> kinds = new TreeMap<>();
		boolean fades = !ending.isEmpty() && median(ending.values()) <= STEADY_SHARE;
		for (int k : measured.keySet()) {
			kinds.put(k, !ending.containsKey(k) ? HoldTime.Kind.HOLDS
					: fades || median(ending.subMap(k - 6, true, k + 6, true).values()) <= STEADY_SHARE ? HoldTime.Kind.FADES : HoldTime.Kind.SUSTAINS);
		}
		return kinds;
	}

	/** The fewest pitches, taken from the lowest up, that give every measured one back: its class, and the seconds within the tolerance. */
	static NavigableMap<Integer, Double> thin(NavigableMap<Integer, Tone> tones, NavigableMap<Integer, HoldTime.Kind> kinds) {
		NavigableMap<Integer, Double> measured = new TreeMap<>();
		tones.forEach((k, t) -> measured.put(k, t.gone()));
		NavigableMap<Integer, Double> kept = new TreeMap<>();
		Integer from = measured.firstKey();
		kept.put(from, measured.get(from));
		while (!from.equals(measured.lastKey())) {
			Integer to = measured.higherKey(from);
			for (Integer k : measured.tailMap(from, false).keySet()) {
				if (kinds.subMap(from, true, k, true).values().stream().distinct().count() == 1 && fits(measured, from, k)) {
					to = k;
				}
			}
			kept.put(to, measured.get(to));
			from = to;
		}
		return kept;
	}

	private static boolean fits(NavigableMap<Integer, Double> measured, int from, int to) {
		NavigableMap<Integer, Double> ends = new TreeMap<>(Map.of(from, measured.get(from), to, measured.get(to)));
		return measured.subMap(from, to).entrySet().stream().allMatch(e -> near(HoldTime.at(ends, e.getKey()), e.getValue(), TOLERANCE_SEC));
	}

	static boolean near(double a, double b, double tolerance) {
		return a == b || Math.abs(a - b) <= tolerance;
	}

	private static String text(double sec) {
		return sec == HoldTime.HOLDS ? HoldTime.HOLDS_TEXT : String.format(Locale.ROOT, "%.2f", sec);
	}

	public static void main(String[] args) throws Exception {
		if (args.length != 1) {
			System.err.println("usage: HoldTimeTable <file to write>");
			System.exit(2);
		}
		PrintStream log = System.err;
		System.setOut(log); // the engine prints there
		Path tmp = Files.createTempDirectory("hold-");
		BridgeEngine engine = engine(tmp);
		StringBuilder files = new StringBuilder();
		for (Path f : BridgeEngine.defaultDls()) {
			if (Files.isRegularFile(f)) {
				files.append("#   ").append(f.getFileName()).append(' ').append(Files.size(f)).append(" bytes\n");
			}
		}
		StringBuilder rows = new StringBuilder();
		int measuredCount = 0;
		int keptCount = 0;
		for (InstrumentTable.Instrument i : engine.instrumentTable().list(null)) {
			if (!melodic(i)) {
				continue;
			}
			TreeSet<Integer> pitches = pitches(i.program());
			rows.append(i.program()).append('=');
			if (pitches.isEmpty()) {
				rows.append(HoldTime.NONE_TEXT).append('\n');
				continue;
			}
			NavigableMap<Integer, Tone> measured = measure(engine, i, pitches, NOTE_SEC, VELOCITY);
			NavigableMap<Integer, HoldTime.Kind> kinds = kinds(measured);
			NavigableMap<Integer, Double> kept = thin(measured, kinds);
			measuredCount += measured.size();
			keptCount += kept.size();
			List<String> l = new ArrayList<>();
			HoldTime.Kind word = null;
			for (Map.Entry<Integer, Double> e : kept.entrySet()) {
				HoldTime.Kind kind = kinds.get(e.getKey());
				if (kind != HoldTime.Kind.HOLDS && kind != word) {
					l.add(kind.word());
					word = kind;
				}
				l.add(e.getKey() + ":" + text(e.getValue()));
			}
			rows.append(String.join(" ", l)).append('\n');
			log.println("[hold] program " + i.program() + ": " + measured.size() + " pitches, " + kept.size() + " kept" + summary(measured, kinds));
		}
		Files.writeString(Path.of(args[0]), HEADER.replace("{files}", files) + rows, StandardCharsets.UTF_8);
		log.println("[hold] " + measuredCount + " pitches measured, " + keptCount + " kept");
		System.exit(0);
	}

	/** ", share kept 0.70 (sustains 14-44, fades 45-55)": the median of the instrument and the class of each pitch range. */
	private static String summary(NavigableMap<Integer, Tone> measured, NavigableMap<Integer, HoldTime.Kind> kinds) {
		List<Tone> ending = measured.values().stream().filter(t -> t.gone() != HoldTime.HOLDS).toList();
		List<String> ranges = new ArrayList<>();
		int from = kinds.firstKey();
		for (int k : kinds.keySet()) {
			Integer next = kinds.higherKey(k);
			if (next == null || kinds.get(next) != kinds.get(k)) {
				ranges.add(kinds.get(k).word() + " " + from + "-" + k);
				from = next == null ? k : next;
			}
		}
		return ", share kept " + (ending.isEmpty() ? "-" : String.format(Locale.ROOT, "%.2f", median(ending))) + " (" + String.join(", ", ranges) + ")";
	}

	private static final String HEADER = """
			# How long a held note sounds, by instrument and written pitch (MabiIcco MCP bridge). Used by score_audit.
			#
			# <program>=<class> <written MIDI pitch>:<seconds> ...   (60 = C4)
			#   <seconds>  from the start of the note until its sound has fallen 20 dB below its level at 0.3 s and stays there
			#   holds      still sounding after 12 s
			#   none       in place of the list: the instrument has no sound in the game files, its notes are not judged
			#   <class>    of the pitches after it, up to the next class; pitches that hold need none:
			#     sustains   the tone keeps its level and then stops. score_audit judges these pitches only
			#     fades      the level falls from the start, as with a plucked or struck string
			# Between two pitches of one class the seconds follow the ratio of the two. Classes do not interpolate: between two pitches of
			# different classes, as outside the list, nothing is known and nothing is judged.
			#
			# The class is measured: the share of the time from 0.3 s to the end during which the tone stays within 6 dB of its level at
			# 0.3 s. An even fade gives 0.3, a tone that stops dead nearly 1. An instrument fades when the median of its pitches is 0.5 or
			# less; in any other one a pitch fades when the median of the octave around it is. A sound over within 0.5 s counts as fading.
			#
			# Generated, do not edit: mabibridge.render.HoldTimeTable (test-bridge) renders one 12-second note of every pitch the way
			# render_wav does and keeps the pitches needed to give all of them back within 0.1 s. Its class comment has the command.
			# Measured from these sound files of the game:
			{files}
			""";
}
