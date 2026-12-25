package mabibridge.engine;

/**
 * 응답용 음표. tick·len은 MML 틱(4분음표 = 96), pos는 "마디:박:틱",
 * pitch는 MIDI 번호(60 = C4), name은 음 이름("C4", "F#4"), vel은 0~15.
 *
 * <p>{@code soundingPitch}·{@code soundingName}은 그 트랙 악기(노래 파트는 노래 악기)로 실제 울리는 음
 * ({@link SoundingPitch}). 소리가 나지 않는 음이면 둘 다 null이고 {@code silent} true — 무음 구간에 적힌 음과 세기 0 음
 * (score_finalize의 끝 맞춤 음 등). 음높이가 없는 악기(타악기·효과음)는 둘 다 null이고 {@code silent} false. 악기를 모르는
 * 자리에서 만든 음표는 세 필드가 모두 null이다.</p>
 */
public record NoteView(int tick, String pos, int len, int pitch, String name, int vel, Integer soundingPitch,
		String soundingName, Boolean silent) {

	/** 들리는 음 없이(형태). */
	public NoteView(int tick, String pos, int len, int pitch, String name, int vel) {
		this(tick, pos, len, pitch, name, vel, null, null, null);
	}

	/** One line for lists and messages: position, name, length in ticks, velocity ("5:1:0 C4 96 v12"). */
	public String text() {
		return pos + " " + name + " " + len + " v" + vel;
	}

	/** 악기 번호로 들리는 음을 채운 사본. 세기 0이면 어느 악기든 들리지 않는다. */
	public NoteView withSounding(int program) {
		if (vel == 0) {
			return new NoteView(tick, pos, len, pitch, name, vel, null, null, true);
		}
		SoundingPitch.Sound s = SoundingPitch.Sound.of(program, pitch);
		return new NoteView(tick, pos, len, pitch, name, vel, s.pitch(), s.name(), s.silent());
	}
}
