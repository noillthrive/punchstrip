package mabibridge.engine;

import java.util.Map;
import java.util.TreeMap;

import jp.fourthline.mmlTools.MMLNoteEvent;
import jp.fourthline.mmlTools.MMLScore;
import jp.fourthline.mmlTools.core.MMLTicks;
import jp.fourthline.mmlTools.core.TuningBase;

/**
 * 합주 조율음 표시: 글에서는 같은 길이 조각을 붙임줄로 4개 이상 이은 음(l64c&amp;c&amp;c&amp;c)이고, 되읽을 때도 그 모양이어야 표시가 남는다.
 * 편집이 조율음을 잘라 조각이 4개보다 적게 남으면 표시를 지워야 한다. 그대로 두면 만든 글을 되읽은 음이 달라 MML 생성이 실패한다.
 */
final class TuningMarks {

	private static final int MIN_PIECES = 4;

	private TuningMarks() {}

	/** 길이 tick인 음이 base 조각의 조율음으로 적히고 그대로 되읽히는가({@code MMLTicks.toMMLTextByBase}와 같은 셈). */
	static boolean holds(TuningBase base, int tick) {
		int pieces = 0;
		int rest = tick;
		while (rest >= base.getTick() + MMLTicks.minimumTick()) {
			rest -= base.getTick();
			pieces++;
		}
		return pieces + (rest == base.getTick() ? 1 : 0) >= MIN_PIECES;
	}

	/** 잘려서 더는 조율음이 될 수 없는 음의 표시를 지운다. 트랙 번호(1부터) → 지운 수. */
	static Map<Integer, Integer> dropBroken(MMLScore s) {
		Map<Integer, Integer> lost = new TreeMap<>();
		for (int i = 0; i < s.getTrackCount(); i++) {
			for (Part p : Part.values()) {
				for (MMLNoteEvent e : s.getTrack(i).getMMLEventAtIndex(p.index()).getMMLNoteEventList()) {
					if (e.isTuningNote() && !holds(e.getTuningBase(), e.getTick())) {
						e.setTuningNote(null);
						lost.merge(i + 1, 1, Integer::sum);
					}
				}
			}
		}
		return lost;
	}

	/** 편집이 이미 있던 조율음을 잘라 표시를 지웠다는 경고. where는 "트랙 2", "장 3"처럼. */
	static String lost(String where, int count) {
		return "tuning_mark_lost: " + where + " 이미 있던 합주 조율음(같은 음 붙임줄) " + count
				+ "개가 잘려 짧아져 조율 표시를 지우고 보통 음으로 둠";
	}
}
