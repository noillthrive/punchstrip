package mabibridge.engine;

import java.util.Collections;
import java.util.HashMap;
import java.util.IdentityHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;

import jp.fourthline.mmlTools.MMLNoteEvent;

/**
 * What the bridge recognises a note as when it is no part of the music: the note of an opening signature, a tuning note
 * that MabiIcco marks, or silent end padding. A reader that compares a score with a recording leaves these out.
 *
 * <p>The recognition is the one of {@link OpeningCues} and {@link FinishedGuard#padding}, with one difference: those ask
 * about every signature, for whatever instrument it is, while a role takes a note out of a comparison. So the keys of the
 * drum signature, which are a plain figure (A2 A2 A2 C4) on any other instrument, have a role only where the drum set plays
 * them. The pitches of the signature of another pitched instrument keep it.</p>
 *
 * <p>Nothing in a score says who wrote a note, so a role is what a note reads as: music of the same shape in the first 16
 * bars, or from the first note of a part, has it too. It is found anew each time and never stored in a score.</p>
 */
public enum NoteRole {
	OPENING_CUE("opening_cue"),
	/** Wherever in the part the marked note is, not only at its start. */
	TUNING_MARK("tuning_mark"),
	END_PADDING("end_padding");

	private final String key;

	NoteRole(String key) {
		this.key = key;
	}

	/** The value in a reply. */
	public String key() {
		return key;
	}

	/** Start tick → role of the notes of one part that have one; a part has one note at a time. A marked note inside a signature belongs to the signature. */
	static Map<Integer, NoteRole> of(Project p, int track, Part part) {
		Map<Integer, NoteRole> m = new HashMap<>();
		List<MMLNoteEvent> notes = p.trackRef(track).getMMLEventAtIndex(part.index()).getMMLNoteEventList();
		Set<MMLNoteEvent> pads = Collections.newSetFromMap(new IdentityHashMap<>());
		pads.addAll(FinishedGuard.padding(p.trackRef(track)));
		notes.stream().filter(pads::contains).forEach(n -> m.put(n.getTickOffset(), END_PADDING));
		OpeningCues.tuningNotes(p, track, part).forEach(n -> m.put(n.getTickOffset(), TUNING_MARK));
		boolean drums = p.soundingProgram(track, part) == ScoreAudit.DRUM;
		OpeningCues.signatures(p, track, part).stream().filter(s -> drums || !Finalize.drumContour(s))
				.forEach(s -> s.forEach(n -> m.put(n.getTickOffset(), OPENING_CUE)));
		return m;
	}
}
