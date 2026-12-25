package mabibridge.midi;

import java.nio.charset.StandardCharsets;
import java.util.List;
import java.util.TreeMap;
import java.util.TreeSet;

import javax.sound.midi.InvalidMidiDataException;
import javax.sound.midi.MetaMessage;
import javax.sound.midi.MidiEvent;
import javax.sound.midi.MidiMessage;
import javax.sound.midi.Sequence;
import javax.sound.midi.ShortMessage;
import javax.sound.midi.Track;

/**
 * 형식 0 MIDI(모든 채널이 한 트랙)에 여러 채널의 음이 섞여 있으면 채널마다 한 트랙으로 나눈다.
 *
 * <p>MabiIcco의 형식 0 가져오기와 같은 규칙이다: 음이 있는 채널마다 트랙 하나, 채널 번호 순(형식 1은
 * MabiIcco도 트랙을 그대로 두므로 나누지 않는다). 나누지 않으면 드럼이 섞인
 * 파일은 통째로 드럼 트랙으로 보이고, 트랙 번호로만 고르는 도구(compare·reference_voice_draft·reference_cleanup)가
 * 멜로디만 고를 수 없다.</p>
 *
 * <p>템포·박자·조표·마커·SysEx는 첫 트랙에, 포트 메타(0x21)는 뒤의 채널 메시지에 걸리므로 모든 트랙에 둔다. 채널
 * 메시지는 자기 채널의 트랙에 원래 틱·순서로 간다. 음이 없는 채널의 메시지는 소리에 영향이 없어 뺀다({@link #leftOut}).
 * 트랙 끝은 모두 원본의 트랙 끝이다. 트랙 이름은 "Channel N"이고 원본 트랙 이름은 {@link #name}에 남는다.</p>
 *
 * @param sequence 나눈 시퀀스(트랙 i = channels의 i번째 채널)
 * @param channels 음이 있는 채널(1~16, 오름차순)
 * @param name 원본 트랙 이름(없으면 null)
 * @param leftOut 음이 없는 채널이라 뺀 메시지 수
 */
record ChannelSplit(Sequence sequence, List<Integer> channels, String name, int leftOut) {

	private static final int TRACK_NAME = 0x03;
	private static final int PORT = 0x21;
	private static final int END_OF_TRACK = 0x2F;

	/** 나눈 결과. 형식 0이 아니거나, 트랙이 둘 이상이거나, 음이 있는 채널이 하나 이하면 null. */
	static ChannelSplit of(int format, Sequence seq) {
		if (format != 0 || seq.getTracks().length != 1 || seq.getDivisionType() != Sequence.PPQ) {
			return null;
		}
		Track src = seq.getTracks()[0];
		TreeSet<Integer> channels = new TreeSet<>();
		for (int i = 0; i < src.size(); i++) {
			if (src.get(i).getMessage() instanceof ShortMessage sm && sm.getStatus() < 0xF0
					&& sm.getCommand() == ShortMessage.NOTE_ON && sm.getData2() > 0 && sm.getData1() <= 127 && sm.getData2() <= 127) {
				channels.add(sm.getChannel() + 1);
			}
		}
		if (channels.size() < 2) {
			return null;
		}
		try {
			Sequence out = new Sequence(Sequence.PPQ, seq.getResolution());
			TreeMap<Integer, Track> byChannel = new TreeMap<>();
			for (int c : channels) {
				Track t = out.createTrack();
				byte[] n = ("Channel " + c).getBytes(StandardCharsets.UTF_8);
				t.add(new MidiEvent(new MetaMessage(TRACK_NAME, n, n.length), 0));
				byChannel.put(c, t);
			}
			Track first = byChannel.firstEntry().getValue();
			String name = null;
			int leftOut = 0;
			for (int i = 0; i < src.size(); i++) {
				MidiMessage m = src.get(i).getMessage();
				long tick = src.get(i).getTick();
				if (m instanceof ShortMessage sm && sm.getStatus() < 0xF0) {
					Track t = byChannel.get(sm.getChannel() + 1);
					if (t == null) {
						leftOut++;
					} else {
						t.add(new MidiEvent(m, tick));
					}
				} else if (m instanceof MetaMessage mm && (mm.getType() == PORT || mm.getType() == END_OF_TRACK)) {
					for (Track t : byChannel.values()) {
						t.add(new MidiEvent(m, tick));
					}
				} else if (m instanceof MetaMessage mm && mm.getType() == TRACK_NAME) {
					String s = ReferenceMidi.decodeText(mm.getData()).strip();
					name = name == null && !s.isEmpty() ? s : name;
				} else {
					first.add(new MidiEvent(m, tick));
				}
			}
			return new ChannelSplit(out, List.copyOf(channels), name, leftOut);
		} catch (InvalidMidiDataException e) {
			throw new IllegalStateException(e);
		}
	}
}
