package mabibridge.engine;

import static org.junit.Assert.assertEquals;

import org.junit.Test;

import jp.fourthline.mmlTools.MMLNoteEvent;
import jp.fourthline.mmlTools.MMLTrack;
import jp.fourthline.mmlTools.core.TuningBase;

/** Whether a shortened tuning note is still one is what MabiIcco itself reads back from the text it writes. */
public class TuningMarksTest {

	@Test
	public void holdsIsWhatTheTextReadsBackAs() throws Exception {
		for (TuningBase base : TuningBase.values()) {
			for (int tick = 6; tick <= 800; tick++) {
				MMLNoteEvent e = new MMLNoteEvent(48, tick, 0, 8);
				e.setTuningNote(base);
				MMLNoteEvent back = new MMLTrack().setMML("MML@" + e.toMMLString() + ",,;").getMMLEventAtIndex(0).getMMLNoteEventList().get(0);
				assertEquals(base + " " + tick, tick, back.getTick());
				assertEquals(base + " " + tick, back.getTuningBase() == base, TuningMarks.holds(base, tick));
			}
		}
	}
}
