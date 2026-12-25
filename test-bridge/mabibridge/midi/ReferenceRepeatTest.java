package mabibridge.midi;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

import java.io.ByteArrayOutputStream;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.TreeMap;

import javax.sound.midi.MidiEvent;
import javax.sound.midi.MidiSystem;
import javax.sound.midi.Sequence;
import javax.sound.midi.ShortMessage;
import javax.sound.midi.Track;

import org.junit.Test;

/** 같은 음을 이어 치는 곳: note-on과 앞 음의 note-off가 같은 틱에 어떤 순서로 적혀 있어도 음이 제 길이로 읽히는가. */
public class ReferenceRepeatTest {

	/** 이벤트 하나. 같은 틱이면 목록 순서가 파일 순서다. */
	private record Ev(long tick, boolean on) {}

	private static Ev on(long tick) {
		return new Ev(tick, true);
	}

	private static Ev off(long tick) {
		return new Ev(tick, false);
	}

	/** 한 음높이(G4)의 이벤트를 적힌 순서대로 담은 파일. offAsOn이면 note-off를 벨로시티 0 note-on으로 적는다. */
	private static ReferenceMidi read(List<Ev> evs, boolean offAsOn) throws Exception {
		Sequence seq = new Sequence(Sequence.PPQ, 480);
		Track t = seq.createTrack();
		for (Ev e : evs) {
			boolean asOn = e.on() || offAsOn;
			t.add(new MidiEvent(new ShortMessage(asOn ? ShortMessage.NOTE_ON : ShortMessage.NOTE_OFF, 0, 67, e.on() ? 90 : 0), e.tick()));
		}
		ByteArrayOutputStream b = new ByteArrayOutputStream();
		MidiSystem.write(seq, 1, b);
		return ReferenceMidi.load(Path.of("repeat.mid"), b.toByteArray());
	}

	/** 음마다 "시작+길이"(길이 순까지 정렬해 순서와 무관하게 비교). */
	private static List<String> notes(ReferenceMidi m) {
		List<Note> l = new ArrayList<>(m.notesAll());
		l.sort(java.util.Comparator.comparingLong(Note::srcTick).thenComparingLong(Note::srcLength));
		return l.stream().map(n -> n.srcTick() + "+" + n.srcLength()).toList();
	}

	/** 틱마다 이벤트의 서로 다른 순서를 모두 곱한 파일들. */
	private static List<List<Ev>> everyOrder(long[][] startEnd) {
		TreeMap<Long, int[]> count = new TreeMap<>(); // tick -> {ons, offs}
		for (long[] n : startEnd) {
			count.computeIfAbsent(n[0], k -> new int[2])[0]++;
			count.computeIfAbsent(n[1], k -> new int[2])[1]++;
		}
		List<List<Ev>> files = new ArrayList<>();
		files.add(new ArrayList<>());
		for (var e : count.entrySet()) {
			List<List<Ev>> orders = new ArrayList<>();
			orders(e.getKey(), e.getValue()[0], e.getValue()[1], new ArrayList<>(), orders);
			List<List<Ev>> next = new ArrayList<>();
			for (List<Ev> f : files) {
				for (List<Ev> o : orders) {
					List<Ev> x = new ArrayList<>(f);
					x.addAll(o);
					next.add(x);
				}
			}
			files = next;
		}
		return files;
	}

	private static void orders(long tick, int ons, int offs, List<Ev> head, List<List<Ev>> out) {
		if (ons == 0 && offs == 0) {
			out.add(head);
			return;
		}
		if (offs > 0) { // the first file written is the one with every note-off first
			List<Ev> h = new ArrayList<>(head);
			h.add(off(tick));
			orders(tick, ons, offs - 1, h, out);
		}
		if (ons > 0) {
			List<Ev> h = new ArrayList<>(head);
			h.add(on(tick));
			orders(tick, ons - 1, offs, h, out);
		}
	}

	private static void sameInEveryOrder(int files, long[][] startEnd, String... expected) throws Exception {
		List<List<Ev>> all = everyOrder(startEnd);
		assertEquals(files, all.size());
		for (List<Ev> f : all) {
			for (boolean offAsOn : new boolean[] { false, true }) {
				ReferenceMidi m = read(f, offAsOn);
				assertEquals(f.toString(), List.of(expected), notes(m));
				assertEquals(f.toString(), 0, m.warnings().unfinishedNotes());
			}
		}
	}

	@Test
	public void repeatedNotesKeepTheirLengthInEveryOrder() throws Exception {
		sameInEveryOrder(8, new long[][] { { 0, 480 }, { 480, 960 }, { 960, 1440 }, { 1440, 1920 } }, "0+480", "480+480",
				"960+480", "1440+480");
		// 길이가 다르고, 쉼 뒤에 다시 이어짐
		sameInEveryOrder(8, new long[][] { { 0, 240 }, { 240, 875 }, { 960, 1200 }, { 1200, 1290 }, { 1290, 1920 } }, "0+240",
				"240+635", "960+240", "1200+90", "1290+630");
	}

	/** 한 트랙에 같은 음이 두 번씩 적힌 파일: 겹쳐 적힌 하나는 길이 0으로 세고, 나머지는 제 길이다. */
	@Test
	public void doubledRepeatsKeepTheirLengthInEveryOrder() throws Exception {
		sameInEveryOrder(36, new long[][] { { 0, 480 }, { 0, 480 }, { 480, 960 }, { 480, 960 }, { 960, 1440 }, { 960, 1440 } },
				"0+0", "0+480", "480+0", "480+480", "960+0", "960+480");
	}

	/** 한 트랙의 두 성부가 같은 음에서 겹치면 뒤 음이 앞 음을 끊는다. 그 결과가 같은 틱의 순서에 따라 바뀌지 않는다. */
	@Test
	public void overlappingVoicesReadTheSameInEveryOrder() throws Exception {
		sameInEveryOrder(6, new long[][] { { 0, 480 }, { 240, 480 }, { 480, 960 }, { 600, 720 }, { 720, 1000 } }, "0+240",
				"240+240", "480+120", "600+120", "720+240");
		sameInEveryOrder(2, new long[][] { { 0, 960 }, { 480, 720 }, { 960, 1200 }, { 1100, 1300 } }, "0+480", "480+240",
				"960+140", "1100+100");
	}

	/**
	 * 두 성부가 겹친 뒤, 한 틱에 note-on과 note-off가 하나씩 있다. 옛 성부가 거기서 끝나고 새 음이 시작한 것인지 새 음이 길이 0인지는
	 * 이벤트만으로 갈리지 않는다(같은 이벤트들이다). 순서를 바꾼 파일과 같게, 새 음을 살려 읽는다.
	 */
	@Test
	public void aRepeatWhereTheHeldVoiceEndsKeepsItsLengthInEveryOrder() throws Exception {
		long[][] voices = { { 0, 960 }, { 240, 480 }, { 960, 1200 }, { 1440, 1680 } };
		assertTrue(everyOrder(voices).contains(List.of(on(0), on(240), off(480), on(960), off(960), off(1200), on(1440), off(1680))));
		sameInEveryOrder(2, voices, "0+240", "240+240", "960+240", "1440+240");
		// 그 틱에 note-off가 하나 더 있으면 새 음은 정말 길이 0이다
		for (List<Ev> tick : List.of(List.of(on(960), off(960), off(960)), List.of(off(960), on(960), off(960)))) {
			List<Ev> f = new ArrayList<>(List.of(on(0), on(240), off(480)));
			f.addAll(tick);
			f.addAll(List.of(on(1440), off(1680)));
			assertEquals(f.toString(), List.of("0+240", "240+240", "960+0", "1440+240"), notes(read(f, false)));
		}
	}

	@Test
	public void noteOnFirstIsNotReportedAsRetriggerOrOrphan() throws Exception {
		ReferenceMidi m = read(List.of(on(0), on(480), off(480), on(960), off(960), off(1440)), false);
		assertEquals(List.of("0+480", "480+480", "960+480"), notes(m));
		assertEquals(0, m.warnings().zeroLengthNotes());
		assertEquals(0, m.warnings().retriggers());
		assertEquals(0, m.warnings().orphanNoteOffs());
		assertTrue(m.warnings().messages().toString(),
				m.warnings().messages().stream().anyMatch(x -> x.contains("note-on 뒤에 적힌 앞 음의 note-off 2개")));
	}

	/** 채널을 합친 파일: 앞 음의 note-off가 새 note-on 앞에 한 번, 뒤에 두 번 더 적혀 있다. */
	@Test
	public void repeatedNoteOffsOfTheEarlierNoteDoNotEndTheNewOne() throws Exception {
		ReferenceMidi m = read(List.of(on(0), off(240), on(240), off(240), off(240), off(480), on(480), off(480), off(480), off(1115)),
				false);
		assertEquals(List.of("0+240", "240+240", "480+635"), notes(m));
		assertEquals(0, m.warnings().zeroLengthNotes());
		assertEquals(4, m.warnings().orphanNoteOffs());
		// 앞 음의 note-on이 없는(잘라 낸) 파일
		assertEquals(List.of("0+480", "480+480"), notes(read(List.of(on(0), off(0), on(480), off(480), off(960)), false)));
	}

	/** 정말 길이 0인 음은 그대로 길이 0이고 개수가 남는다. */
	@Test
	public void trulyZeroLengthNotesStayAndAreCounted() throws Exception {
		ReferenceMidi m = read(List.of(on(0), off(0), off(0), on(480), off(480), off(480), on(960), off(1200), on(1440), off(1440)), false);
		assertEquals(List.of("0+0", "480+0", "960+240", "1440+0"), notes(m));
		assertEquals(3, m.warnings().zeroLengthNotes());
		// note-off가 빠진 옛 음 때문에 뒤의 길이 0 음이 길어지지 않는다
		m = read(List.of(on(0), on(240), off(480), on(960), off(960), on(1440), off(1680)), false);
		assertEquals(List.of("0+240", "240+240", "960+0", "1440+240"), notes(m));
		assertEquals(1, m.warnings().zeroLengthNotes());
	}

	/** 마지막 음의 note-off가 빠진 파일: 같은 틱의 note-off는 앞 음의 것이고, 마지막 음은 끝나지 않은 음으로 알린다. */
	@Test
	public void lastNoteWithoutNoteOffIsUnfinishedNotDropped() throws Exception {
		ReferenceMidi m = read(List.of(on(0), on(480), off(480)), false);
		assertEquals(2, m.notesAll().size());
		assertEquals("0+480", notes(m).get(0));
		assertEquals(1, m.warnings().unfinishedNotes());
	}
}
