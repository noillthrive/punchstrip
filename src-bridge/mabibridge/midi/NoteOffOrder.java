package mabibridge.midi;

import java.util.ArrayList;
import java.util.BitSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import javax.sound.midi.ShortMessage;
import javax.sound.midi.Track;

/**
 * 같은 틱에서 note-on보다 뒤에 적힌 note-off 가운데, 그 틱에 시작한 음의 끝이 아닌 것을 찾는다.
 *
 * <p>SMF는 같은 틱의 이벤트 순서를 정하지 않는다. 같은 음을 이어 치는 곳에서 새 음의 note-on을 앞 음의 note-off보다
 * 먼저 적는 파일이 있고, 채널을 합친 파일은 앞 음의 note-off를 새 note-on 뒤에 한 번 더 적기도 한다. 적힌 순서대로만
 * 읽으면 그 note-off가 방금 시작한 음을 0틱 만에 끝낸다.</p>
 *
 * <p>틱 T에 시작한 음 뒤, 같은 T에 있는 같은 채널·같은 음의 note-off는 다음 중 하나면 앞 음의 것이다.</p>
 * <ol>
 * <li>T 전에 시작해 아직 note-off가 오지 않은 음이 남아 있다. T까지 울리던 음이 있거나, 이 음높이의 note-on과
 * note-off 수가 트랙 전체에서 맞을 때만 센다(note-off가 빠진 파일에서 옛 음을 끝없이 기다리지 않게).</li>
 * <li>T에 시작한 마지막 음에게 자기 note-off가 뒤에 따로 있다: 이 음높이의 다음 이벤트가 note-off이거나, 다음 틱도 note-on
 * 뒤에 앞 음의 note-off를 적었다.</li>
 * </ol>
 * <p>어느 쪽도 아니면 정말 길이 0인 음이다. 다른 성부가 끝나지 않은 채 note-on과 note-off가 하나씩 있는 틱은 두 가지로 읽을 수 있다(옛
 * 성부가 끝나고 새 음이 시작함, 또는 옛 성부가 이어지고 새 음은 길이 0). 이벤트가 똑같아 가를 수 없으므로 치는 음이 사라지지 않는 앞쪽으로
 * 읽고, 그래서 결과가 적힌 순서에 따라 바뀌지 않는다.</p>
 */
final class NoteOffOrder {

	private record Ev(int index, long tick, boolean on) {}

	private NoteOffOrder() {}

	/** 트랙 안 이벤트 번호의 집합: 그 틱에 시작한 음을 끝내지 않는 note-off. */
	static BitSet offsOfEarlierNotes(Track track) {
		Map<Integer, List<Ev>> byKey = new LinkedHashMap<>();
		for (int i = 0; i < track.size(); i++) {
			if (!(track.get(i).getMessage() instanceof ShortMessage sm) || sm.getStatus() >= 0xF0) {
				continue;
			}
			int cmd = sm.getCommand();
			if ((cmd != ShortMessage.NOTE_ON && cmd != ShortMessage.NOTE_OFF) || sm.getData1() > 127 || sm.getData2() > 127) {
				continue;
			}
			byKey.computeIfAbsent(sm.getChannel() << 7 | sm.getData1(), k -> new ArrayList<>())
					.add(new Ev(i, track.get(i).getTick(), cmd == ShortMessage.NOTE_ON && sm.getData2() > 0));
		}
		BitSet out = new BitSet();
		byKey.values().forEach(l -> scan(l, out));
		return out;
	}

	/** 한 (채널, 음높이)의 이벤트(파일 순서). */
	private static void scan(List<Ev> evs, BitSet out) {
		List<List<Ev>> ticks = new ArrayList<>();
		int open = 0;
		boolean balanced = true;
		for (Ev e : evs) {
			if (ticks.isEmpty() || ticks.get(ticks.size() - 1).get(0).tick() != e.tick()) {
				balanced &= open >= 0;
				ticks.add(new ArrayList<>());
			}
			ticks.get(ticks.size() - 1).add(e);
			open += e.on() ? 1 : -1;
		}
		balanced &= open == 0;

		// 이 틱에 마지막으로 시작한 음의 note-off가 뒤 틱에 따로 있는가(뒤에서부터)
		boolean[] ownOffLater = new boolean[ticks.size()];
		for (int g = ticks.size() - 2; g >= 0; g--) {
			List<Ev> next = ticks.get(g + 1);
			ownOffLater[g] = !next.get(0).on() || (next.stream().anyMatch(e -> !e.on()) && ownOffLater[g + 1]);
		}

		open = 0;
		boolean ringing = false;
		for (int g = 0; g < ticks.size(); g++) {
			List<Ev> tick = ticks.get(g);
			int lastOn = -1;
			for (int j = 0; j < tick.size(); j++) {
				lastOn = tick.get(j).on() ? j : lastOn;
			}
			int openBefore = ringing || balanced ? open : 0;
			boolean startedHere = false; // 지금 울리는 음이 이 틱에 시작했는가
			int offs = 0;
			for (int j = 0; j < tick.size(); j++) {
				if (tick.get(j).on()) {
					open++;
					ringing = true;
					startedHere = true;
					continue;
				}
				offs++;
				open = Math.max(0, open - 1);
				if (startedHere && (offs <= openBefore || (j > lastOn && ownOffLater[g]))) {
					out.set(tick.get(j).index());
				} else {
					ringing = false;
					startedHere = false;
				}
			}
		}
	}
}
