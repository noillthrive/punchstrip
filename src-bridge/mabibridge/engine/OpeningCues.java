package mabibridge.engine;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.EnumMap;
import java.util.List;
import java.util.Map;
import java.util.stream.IntStream;

import jp.fourthline.mmlTools.MMLNoteEvent;
import mabibridge.midi.MeasureMap;

/**
 * Notes that are written for the instrument that plays them: the signature of score_finalize and the tuning notes MabiIcco
 * marks. Under another instrument they may be silent or octaves off. This class changes no note: it says which notes these
 * are and what the instrument that plays them now would need, and the caller decides.
 *
 * <p>Nothing in a score says who wrote a note. The signature is known by its shape at the start of a bar
 * ({@link Finalize#signaturesAt}) and by reading as B, D, G, E on its instrument or, left over from another one, on any.
 * A part can hold several, the one of its instrument and one that was left over; each is judged by itself. Music can look
 * the same, so what is found here is a reason to ask or to warn and never one to change a note.</p>
 *
 * <p>Whether a cue fits is read from the score alone. What a tuning note sounded like on the instrument before is known
 * only while the instrument changes, so that is advice in the reply to the change and nothing score_audit could find.</p>
 */
final class OpeningCues {

	/** The {@link #player} of a part that nobody plays. */
	static final int NOBODY = -3;

	/**
	 * The signature or the tuning notes of one part. at, written: tick and written pitch, note for note; player: who plays the
	 * part now; to, expected: the part and the written pitches the instrument of the track needs, empty when it cannot play them.
	 */
	record Cue(int track, Part part, boolean signature, List<MMLNoteEvent> notes, List<Integer> at, List<Integer> written, int player, Part to,
			List<Integer> expected) {

		boolean fits() {
			return player != NOBODY && written.equals(expected);
		}

		String code() {
			return (signature ? "signature_" : "tuning_note_") + (fits() ? "kept" : "misfit");
		}

		/** shift: how far the notes have moved since they were read. */
		String text(Project p, int shift) {
			MeasureMap map = p.measureMap();
			int program = p.soundingProgram(track, to);
			return "트랙 " + track + " " + part.key() + "의 " + (signature ? "시그니처로 보이는 네 음" : "조율음") + "("
					+ String.join(", ", IntStream.range(0, at.size()).mapToObj(i -> map.position(at.get(i) + shift) + " " + written.get(i)).toList()) + "): "
					+ (fits() ? "악기 " + program + "에도 맞는 음높이임"
							: (player == NOBODY ? "이제 아무도 연주하지 않는 파트에 있음" : "악기 " + program + "에 맞지 않음") + (expected.isEmpty() ? ", 이 트랙에서는 낼 수 없음"
									: ", 악기 " + program + "에 맞는 적은 음높이는 " + (to == part ? "" : to.key() + " 파트의 ") + String.join(", ", expected.stream().map(String::valueOf).toList())));
		}

		/** What a reply says about notes that stay as they are. */
		String warning(Project p, int shift) {
			return code() + ": " + text(p, shift) + ". 음은 적힌 그대로 둠" + (fits() ? "" : " — 고치려면 score_edit_notes(change_finalized: true), 또는 마무리하기 전 악보에서 악기를 바꾸고 score_finalize");
		}
	}

	private OpeningCues() {}

	/** The instrument that plays this part, or {@link #NOBODY} where the instrument of the track does not use it or the song part is left out of the export. */
	static int player(Project p, int track, Part part) {
		if (part == Part.SONG && p.trackRef(track).isExcludeSongPart()) {
			return NOBODY;
		}
		int program = p.soundingProgram(track, part);
		InstrumentTable.Instrument i = p.engine().instrumentTable().get(program);
		return (i == null ? part != Part.SONG : i.allowsPart(part)) ? program : NOBODY;
	}

	/** player: see {@link #player}. exported: its notes are in the MML of the track, which also holds a song part that the instrument does not play. */
	record Use(int player, boolean exported) {
		boolean played() {
			return player != NOBODY;
		}
	}

	/** Who plays each part that has notes, and whether it is exported. */
	static Map<Part, Use> uses(Project p, int track) {
		Map<Part, Use> m = new EnumMap<>(Part.class);
		for (Part part : Part.values()) {
			if (!notes(p, track, part).isEmpty()) {
				m.put(part, new Use(player(p, track, part), part != Part.SONG || !p.trackRef(track).isExcludeSongPart()));
			}
		}
		return m;
	}

	private static List<MMLNoteEvent> notes(Project p, int track, Part part) {
		return p.trackRef(track).getMMLEventAtIndex(part.index()).getMMLNoteEventList();
	}

	/** Every signature of a part, four notes each, whatever instrument it is for. */
	static List<List<MMLNoteEvent>> signatures(Project p, int track, Part part) {
		List<MMLNoteEvent> all = notes(p, track, part);
		return Finalize.signaturesAt(p, track, part, true).stream().map(first -> all.subList(first, first + 4)).toList();
	}

	/** The notes of a part that MabiIcco marks as tuning notes and that sound. */
	static List<MMLNoteEvent> tuningNotes(Project p, int track, Part part) {
		return notes(p, track, part).stream().filter(n -> n.isTuningNote() && n.getVelocity() > 0).toList();
	}

	/** Every signature and the tuning notes of each part, whether they fit or not. */
	private static List<Cue> of(Project p, int track) {
		InstrumentTable table = p.engine().instrumentTable();
		InstrumentTable.Instrument inst = table.get(p.trackRef(track).getProgram());
		Part home = inst != null && Project.isVoiceType(inst.type()) ? Part.SONG : Part.MELODY;
		List<Cue> l = new ArrayList<>();
		for (Part part : Part.values()) {
			int player = player(p, track, part);
			Part to = player == NOBODY ? home : part;
			int by = player(p, track, to);
			for (List<MMLNoteEvent> signature : signatures(p, track, part)) {
				l.add(cue(track, part, true, signature, player, to, by == NOBODY ? List.of() : signature(table, by)));
			}
			List<MMLNoteEvent> tuning = tuningNotes(p, track, part);
			if (!tuning.isEmpty()) {
				List<Integer> expected = by == NOBODY ? List.of() : tuning.stream().map(n -> n.getNote() + 12).map(w -> rings(table, by, w) ? w : nearest(table, by, w)).toList();
				l.add(cue(track, part, false, tuning, player, to, expected.contains(-1) ? List.of() : expected));
			}
		}
		return l;
	}

	private static Cue cue(int track, Part part, boolean signature, List<MMLNoteEvent> notes, int player, Part to, List<Integer> expected) {
		return new Cue(track, part, signature, List.copyOf(notes), notes.stream().map(MMLNoteEvent::getTickOffset).toList(),
				notes.stream().map(n -> n.getNote() + 12).toList(), player, to, expected);
	}

	/** The written pitches score_finalize has for this instrument; empty when it has none. */
	private static List<Integer> signature(InstrumentTable table, int program) {
		int[] written = Finalize.cue(table, program, Finalize.DEFAULT_VELOCITY).written();
		return written == null ? List.of() : Arrays.stream(written).boxed().toList();
	}

	/** The written pitch at which this instrument sounds {@code target} or the octave nearest to it; -1 when it has none. */
	private static int nearest(InstrumentTable table, int program, int target) {
		int best = -1;
		int sounds = 0;
		for (int s = target % 12; s <= 127; s += 12) {
			for (String timbre : SoundingPitch.timbres(program)) {
				Integer w = Finalize.producible(table.get(program), program, s, timbre);
				if (w != null && (best < 0 || Math.abs(s - target) < Math.abs(sounds - target))) {
					best = w;
					sounds = s;
				}
			}
		}
		return best;
	}

	/**
	 * The instrument sounds this written pitch as a pitch. Not in a silent stretch or outside the samples of the game once they
	 * are read, not a noise without a pitch, and not an instrument that has one pitch only and that is another note.
	 */
	private static boolean rings(InstrumentTable table, int program, int written) {
		InstrumentTable.Instrument i = table.get(program);
		InstrumentTable.Range r = i == null || !"dls".equals(i.rangeSource()) ? null : i.range();
		int s = SoundingPitch.soundingOf(program, written);
		return s >= 0 && (SoundingPitch.rule(program).kind() != SoundingPitch.Kind.FIXED || (s - written) % 12 == 0)
				&& (r == null || (r.low() == null || written >= r.low()) && (r.high() == null || written <= r.high()));
	}

	/** What does not fit the instrument that plays it now, or is played by nobody; not a second copy of a signature that the track plays at the same place. */
	static List<Cue> misfits(Project p) {
		List<Cue> l = new ArrayList<>();
		for (int t = 1; t <= p.trackCount(); t++) {
			List<Cue> cues = of(p, t);
			cues.stream().filter(c -> !c.fits() && !(c.player() == NOBODY && c.signature()
					&& cues.stream().anyMatch(o -> o.signature() && o.fits() && o.at().equals(c.at())))).forEach(l::add);
		}
		return l;
	}

	/** One thing that a change has given to another instrument, or that nobody plays or finds in the export any more. */
	record Touched(String why, String warning) {}

	/**
	 * What a change has done to a track without touching a note. was: {@link #uses} before it, or null for a new track,
	 * whose signature and tuning notes are held against the instrument they came in on.
	 */
	static List<Touched> touched(Project p, int track, Map<Part, Use> was) {
		Map<Part, Use> now = uses(p, track);
		List<Touched> l = new ArrayList<>();
		if (was != null) {
			now.keySet().removeIf(part -> !was.containsKey(part) || was.get(part).equals(now.get(part)));
		}
		if (now.isEmpty()) {
			return l;
		}
		if (!of(p, track).isEmpty()) {
			readRanges(p);
		}
		for (Cue c : of(p, track)) {
			if (!now.containsKey(c.part()) || was == null && c.fits()) {
				continue;
			}
			if (was == null) {
				l.add(new Touched("가져온 글이 악기에 맞지 않음 — " + c.text(p, 0), c.warning(p, 0)));
				continue;
			}
			int before = was.get(c.part()).player();
			if (before != c.player() && !(c.fits() && !fitted(p, c, before))) {
				String advice = c.fits() && !c.signature() ? advice(p, c, before) : null;
				l.add(new Touched("악기가 바뀜 — " + (advice == null ? c.text(p, 0) : advice), advice == null ? c.warning(p, 0) : "tuning_note_advice: " + advice));
			}
		}
		now.forEach((part, use) -> {
			if (was != null && (was.get(part).played() && !use.played() || was.get(part).exported() && !use.exported())) {
				String why = "트랙 " + track + " " + part.key() + " 파트의 음 " + notes(p, track, part).size() + "개를 이제 연주하거나 내보내지 않음";
				l.add(new Touched(why, "part_unplayed: " + why + ". 음은 적힌 그대로 둠"));
			}
		});
		return l;
	}

	/** It was right on the instrument it had before: only then does another one take something from it. */
	private static boolean fitted(Project p, Cue c, int was) {
		InstrumentTable table = p.engine().instrumentTable();
		return was != NOBODY && (c.signature() ? c.written().equals(signature(table, was)) : c.written().stream().allMatch(w -> rings(table, was, w)));
	}

	/** For tuning notes that fit both instruments: the written pitches that would come nearer to what they sounded before; null when they are as near as they can be. */
	private static String advice(Project p, Cue c, int was) {
		InstrumentTable table = p.engine().instrumentTable();
		int now = c.player();
		List<Integer> nearer = c.written().stream().map(w -> {
			int target = SoundingPitch.soundingOf(was, w);
			int n = nearest(table, now, target);
			return n >= 0 && Math.abs(SoundingPitch.soundingOf(now, n) - target) < Math.abs(SoundingPitch.soundingOf(now, w) - target) ? n : w;
		}).toList();
		return nearer.equals(c.written()) ? null
				: c.text(p, 0) + ". 참고: 악기 " + was + "에서 나던 높이와는 다름 — 그 높이에 가장 가까운 적은 음높이는 "
						+ String.join(", ", nearer.stream().map(String::valueOf).toList()) + ". 음은 적힌 그대로 둠";
	}

	/** What score_finalize writes depends on the ranges of the game sounds; without them it goes by the table of ranges. */
	private static void readRanges(Project p) {
		try {
			p.engine().ensureDls();
		} catch (EngineException e) {
			BridgeEngine.warn("DLS를 읽지 못해 properties 음역으로 봄: " + e.getMessage());
		}
	}
}
