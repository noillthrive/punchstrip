package mabibridge.midi;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.math.BigInteger;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.function.LongToDoubleFunction;

import javax.sound.midi.InvalidMidiDataException;
import javax.sound.midi.MetaMessage;
import javax.sound.midi.MidiEvent;
import javax.sound.midi.MidiMessage;
import javax.sound.midi.MidiSystem;
import javax.sound.midi.Sequence;
import javax.sound.midi.ShortMessage;
import javax.sound.midi.Track;

/**
 * 참조 MIDI를 SMF(형식 1)로 다시 쓴다: 모든 트랙을 새 틱으로({@link #write}, reference_regrid), 또는 한 트랙의
 * 음표만 바꿔서({@link #replaceNotes}, reference_cleanup).
 *
 * <p>{@link #write}는 4분음표 = 96틱으로 쓴다. 원본 바이트의 트랙 구조와 음표 아닌 이벤트(트랙 이름, 프로그램 변경, 컨트롤 변경, 포트, 조표, 마커 …)는
 * 그대로 두고 틱만 {@code tickMap}(원본 틱 → 새 96틱, 반올림 전 실수)으로 옮긴다(음수는 0). 음표는 원본 대신
 * {@code notesByTrack}(트랙 번호 1부터 → 새 틱의 음표)으로 쓴다. {@code fixedTempo}가 있으면 원본 템포(meta 0x51)와
 * 박자(meta 0x58)를 모두 버리고 첫 트랙 0틱에 그 템포·박자 하나만 쓴다(템포 지도 버리기).</p>
 *
 * <p>같은 틱에서는 note-off, 다른 이벤트, note-on 순서. 같은 트랙·채널·음높이의 음이 겹치면 앞 음의 끝을 뒤 음의
 * 시작으로 자른다({@link Result#overlapsTrimmed()}) — 다시 읽을 때 재타격으로 길이가 바뀌지 않게.</p>
 */
public final class ReferenceRewrite {

	/** 쓸 틱(쓰는 파일의 해상도, {@link #write}는 96)의 음표 하나. channel은 1~16. */
	public record NoteOut(int channel, int pitch, int velocity, long tick, long length) {}

	/** 고정 템포·박자. */
	public record FixedTiming(double bpm, int numerator, int denominator) {}

	/** 쓴 결과. */
	public record Result(byte[] bytes, int notesWritten, int overlapsTrimmed, int eventsCopied) {}

	private ReferenceRewrite() {}

	/** 원본 바이트를 {@link ReferenceMidi#load}와 같은 트랙으로 다시 읽는다({@link ChannelSplit} 포함; 실패는 ReferenceMidiException). */
	public static Sequence parse(byte[] bytes) throws ReferenceMidiException {
		try {
			Sequence seq = MidiSystem.getSequence(new ByteArrayInputStream(bytes));
			ChannelSplit split = ChannelSplit.of(MidiSystem.getMidiFileFormat(new ByteArrayInputStream(bytes)).getType(), seq);
			return split == null ? seq : split.sequence();
		} catch (InvalidMidiDataException | IOException e) {
			throw new ReferenceMidiException("참조 MIDI 바이트를 다시 읽을 수 없음: " + e, null, null, e);
		}
	}

	public static Result write(byte[] srcBytes, LongToDoubleFunction tickMap, FixedTiming fixedTiming,
			Map<Integer, List<NoteOut>> notesByTrack) throws ReferenceMidiException {
		Sequence in = parse(srcBytes);
		Sequence out = newSequence(MeasureMap.TPQN96);
		int copied = 0;
		int written = 0;
		int trimmed = 0;
		Track[] trs = in.getTracks();
		for (int ti = 0; ti < trs.length; ti++) {
			Track src = trs[ti];
			Track dst = out.createTrack();
			List<Ev> evs = new ArrayList<>();
			int seq = 0;
			if (ti == 0 && fixedTiming != null) {
				evs.add(new Ev(0, 1, seq++, tempoMeta(fixedTiming.bpm())));
				evs.add(new Ev(0, 1, seq++, timeSigMeta(fixedTiming.numerator(), fixedTiming.denominator())));
			}
			for (int i = 0; i < src.size(); i++) {
				MidiEvent e = src.get(i);
				MidiMessage m = e.getMessage();
				if (m instanceof MetaMessage mm) {
					int t = mm.getType();
					if (t == 0x2F) {
						continue; // end of track: Track keeps its own
					}
					if (fixedTiming != null && (t == 0x51 || t == 0x58)) {
						continue;
					}
				} else if (m instanceof ShortMessage sm) {
					if (isNote(sm) || !readable(sm)) {
						continue;
					}
				}
				long nt = Math.max(0, Math.round(tickMap.applyAsDouble(e.getTick())));
				evs.add(new Ev(nt, 1, seq++, m));
				copied++;
			}
			int[] c = addNotes(evs, notesByTrack.getOrDefault(ti + 1, List.of()));
			written += c[0];
			trimmed += c[1];
			fill(dst, evs);
		}
		return new Result(bytes(out), written, trimmed, copied);
	}

	/** {@link #replaceNotes}가 쓰는 해상도: 원본 틱과 96틱 격자가 모두 정수인 가장 작은 원본의 배수(SMF 한도를 넘으면 원본 그대로). */
	public static int replaceResolution(int resolution) {
		long lcm = (long) resolution / BigInteger.valueOf(resolution).gcd(BigInteger.valueOf(MeasureMap.TPQN96)).intValue()
				* MeasureMap.TPQN96;
		return lcm <= 0x7FFF ? (int) lcm : resolution;
	}

	/**
	 * 한 트랙의 음표만 바꾼 파일. 다른 트랙은 음표까지 모든 이벤트가 원본의 자리·순서 그대로이고, 바꾸는 트랙도 음표 아닌
	 * 이벤트와 트랙 끝은 그대로다. 틱은 모두 {@link #replaceResolution} 배수로만 커진다(반올림 없음).
	 *
	 * @param track 바꿀 트랙(1부터)
	 * @param notes 그 트랙의 새 음표, 틱은 {@link #replaceResolution} 기준
	 */
	public static Result replaceNotes(byte[] srcBytes, int track, List<NoteOut> notes) throws ReferenceMidiException {
		Sequence in = parse(srcBytes);
		int res = replaceResolution(in.getResolution());
		int scale = res / in.getResolution();
		Sequence out = newSequence(res);
		int copied = 0;
		int[] c = new int[2];
		Track[] trs = in.getTracks();
		for (int ti = 0; ti < trs.length; ti++) {
			Track src = trs[ti];
			Track dst = out.createTrack();
			List<Ev> evs = new ArrayList<>();
			boolean here = ti + 1 == track;
			for (int i = 0; i < src.size(); i++) {
				MidiMessage m = src.get(i).getMessage();
				if (m instanceof ShortMessage sm && (!readable(sm) || (here && isNote(sm)))) {
					continue;
				}
				evs.add(new Ev(src.get(i).getTick() * scale, 1, evs.size(), m)); // the end of track too: Track keeps the latest
				copied++;
			}
			if (here) {
				c = addNotes(evs, notes);
			}
			fill(dst, evs);
		}
		return new Result(bytes(out), c[0], c[1], copied);
	}

	/** 쓸 이벤트. 같은 틱에서는 order(0 note-off, 1 다른 이벤트, 2 note-on), 그다음 넣은 순서. */
	private record Ev(long tick, int order, int seq, MidiMessage msg) {}

	private static boolean isNote(ShortMessage sm) {
		return sm.getStatus() < 0xF0 && (sm.getCommand() == ShortMessage.NOTE_ON || sm.getCommand() == ShortMessage.NOTE_OFF);
	}

	/** 데이터 바이트가 0x80 이상인 채널 메시지는 읽을 때 버린 것이고, 다시 쓰면 뒤 이벤트까지 깨진다. */
	private static boolean readable(ShortMessage sm) {
		return sm.getStatus() >= 0xF0 || (sm.getData1() <= 127 && sm.getData2() <= 127);
	}

	private static Sequence newSequence(int resolution) {
		try {
			return new Sequence(Sequence.PPQ, resolution);
		} catch (InvalidMidiDataException e) {
			throw new IllegalStateException(e);
		}
	}

	private static void fill(Track dst, List<Ev> evs) {
		evs.sort(Comparator.comparingLong(Ev::tick).thenComparingInt(Ev::order).thenComparingInt(Ev::seq));
		for (Ev e : evs) {
			dst.add(new MidiEvent(e.msg(), e.tick()));
		}
	}

	private static byte[] bytes(Sequence out) throws ReferenceMidiException {
		ByteArrayOutputStream bo = new ByteArrayOutputStream();
		try {
			MidiSystem.write(out, 1, bo);
		} catch (IOException e) {
			throw new ReferenceMidiException("다시 쓴 참조 MIDI를 만들 수 없음: " + e, null, null, e);
		}
		return bo.toByteArray();
	}

	/** 음표를 note-on·note-off로 더한다. 결과 {쓴 음 수, 겹쳐서 자르거나 합친 수}. */
	private static int[] addNotes(List<Ev> evs, List<NoteOut> list) {
		int written = 0;
		int trimmed = 0;
		List<NoteOut> notes = new ArrayList<>(list);
		notes.sort(Comparator.comparingLong(NoteOut::tick).thenComparingInt(NoteOut::pitch));
		List<long[]> ends = new ArrayList<>(); // parallel: [end] for each note in order
		List<NoteOut> kept = new ArrayList<>();
		Map<Long, Integer> idxByKey = new HashMap<>();
		for (NoteOut n : notes) {
			if (n.length() <= 0 || n.tick() < 0) {
				continue;
			}
			long key = (long) n.channel() * 128 + n.pitch();
			Integer pi = idxByKey.get(key);
			if (pi != null) {
				long[] pe = ends.get(pi);
				NoteOut prev = kept.get(pi);
				if (pe[0] > n.tick()) {
					if (n.tick() <= prev.tick()) {
						// same start: keep the longer one already stored, skip this duplicate
						pe[0] = Math.max(pe[0], n.tick() + n.length());
						trimmed++;
						continue;
					}
					pe[0] = n.tick();
					trimmed++;
				}
			}
			idxByKey.put(key, kept.size());
			kept.add(n);
			ends.add(new long[] { n.tick() + n.length() });
		}
		for (int k = 0; k < kept.size(); k++) {
			NoteOut n = kept.get(k);
			long end = ends.get(k)[0];
			if (end <= n.tick()) {
				continue;
			}
			evs.add(new Ev(n.tick(), 2, evs.size(), shortMsg(ShortMessage.NOTE_ON, n.channel() - 1, n.pitch(),
					Math.max(1, Math.min(127, n.velocity())))));
			evs.add(new Ev(end, 0, evs.size(), shortMsg(ShortMessage.NOTE_OFF, n.channel() - 1, n.pitch(), 0)));
			written++;
		}
		return new int[] { written, trimmed };
	}

	private static ShortMessage shortMsg(int cmd, int ch, int d1, int d2) {
		try {
			return new ShortMessage(cmd, ch, d1, d2);
		} catch (InvalidMidiDataException e) {
			throw new IllegalArgumentException(e);
		}
	}

	static MetaMessage tempoMeta(double bpm) {
		int us = (int) Math.round(60_000_000.0 / bpm);
		byte[] d = { (byte) (us >> 16), (byte) (us >> 8), (byte) us };
		try {
			return new MetaMessage(0x51, d, 3);
		} catch (InvalidMidiDataException e) {
			throw new IllegalArgumentException(e);
		}
	}

	static MetaMessage timeSigMeta(int num, int den) {
		int pow = Integer.numberOfTrailingZeros(den);
		byte[] d = { (byte) num, (byte) pow, 24, 8 };
		try {
			return new MetaMessage(0x58, d, 4);
		} catch (InvalidMidiDataException e) {
			throw new IllegalArgumentException(e);
		}
	}
}
