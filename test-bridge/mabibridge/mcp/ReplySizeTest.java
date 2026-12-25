package mabibridge.mcp;

import static mabibridge.mcp.McpTestCalls.arr;
import static mabibridge.mcp.McpTestCalls.obj;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import javax.sound.midi.MetaMessage;
import javax.sound.midi.MidiEvent;
import javax.sound.midi.MidiSystem;
import javax.sound.midi.Sequence;
import javax.sound.midi.ShortMessage;
import javax.sound.midi.Track;

import org.junit.BeforeClass;
import org.junit.Test;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;

import mabibridge.engine.BridgeEngine;

/**
 * Replies an agent can read: with default arguments every tool whose reply grows with the piece stays under
 * {@value Reply#BUDGET} characters on a synthetic 24-track, 160-measure piece (24-track reference MIDI with shared
 * channels, program changes and a tempo change every two measures; a 24-track project with three parts per track).
 * {@code detail: true} gives the full structure, {@code out_json} writes it to a file through the usual path guard, and
 * nothing is left out without an {@code omitted} entry.
 */
public class ReplySizeTest {

	static final int TRACKS = 24;
	static final int MEASURES = 160;
	static McpTestCalls m;
	static Path midi;
	static Path guarded;

	@BeforeClass
	public static void setUp() throws Exception {
		Path tmp = java.nio.file.Files.createTempDirectory(Path.of(System.getProperty("java.io.tmpdir")), "reply-size-");
		guarded = Files.createDirectories(tmp.resolve("guarded"));
		BridgeEngine engine = new BridgeEngine(BridgeEngine.Config.defaults().withSnapshots(tmp.resolve("snapshots"))
				.withDls(List.of(tmp.resolve("none.dls"))).withProtected(List.of(guarded)));
		ServerState st = new ServerState(engine, new mabibridge.compare.CompareHookImpl(engine));
		m = new McpTestCalls(st, tmp);
		midi = writeMidi(tmp.resolve("band24.mid"));
		m.ok("project_new", obj("title", "reply size", "tempo", 120));
		for (int t = 1; t <= TRACKS; t++) {
			m.ok("track_add", obj("name", "T" + t, "program", 0));
			for (String part : new String[] { "melody", "chord1", "chord2" }) {
				JsonArray notes = new JsonArray();
				int step = part.equals("melody") ? 48 : 96;
				int base = part.equals("melody") ? 67 : part.equals("chord1") ? 60 : 52;
				for (int tick = 0; tick < MEASURES * 384; tick += step) {
					notes.add(obj("tick", tick, "len", step, "pitch", base + (tick / step + t) % 5, "vel", 10));
				}
				m.ok("score_put_notes", obj("track", t, "part", part, "notes", notes));
			}
		}
		m.ok("reference_load", obj("path", midi.toString()));
	}

	/** 24 tracks: 23 pitched (channels shared by several tracks, program changes) and a drum track; tempo every 2 bars. */
	static Path writeMidi(Path out) throws Exception {
		Sequence seq = new Sequence(Sequence.PPQ, 480);
		Track t0 = seq.createTrack();
		for (int bar = 0; bar < MEASURES; bar += 2) {
			int bpm = 100 + bar % 40;
			int mpq = 60_000_000 / bpm;
			t0.add(new MidiEvent(meta(0x51, new byte[] { (byte) (mpq >> 16), (byte) (mpq >> 8), (byte) mpq }), bar * 1920L));
		}
		t0.add(new MidiEvent(meta(0x58, new byte[] { 4, 2, 24, 8 }), 0));
		for (int t = 1; t <= TRACKS; t++) {
			Track tr = t == 1 ? t0 : seq.createTrack();
			tr.add(new MidiEvent(meta(0x03, ("Part " + t).getBytes(java.nio.charset.StandardCharsets.US_ASCII)), 0));
			boolean drum = t == TRACKS;
			int ch = drum ? 9 : (t - 1) % 8; // eight channels for 23 tracks: shared, programs overridden
			if (!drum) {
				for (int bar = 0; bar < MEASURES; bar += 40) {
					tr.add(new MidiEvent(new ShortMessage(ShortMessage.PROGRAM_CHANGE, ch, (t + bar) % 100, 0), bar * 1920L));
				}
			}
			int step = t % 3 == 0 ? 480 : 240;
			for (long tick = 0; tick < MEASURES * 1920L; tick += step) {
				int pitch = drum ? (tick % 960 == 0 ? 36 : 42) : 40 + (t * 3 + (int) (tick / step)) % 36;
				tr.add(new MidiEvent(new ShortMessage(ShortMessage.NOTE_ON, ch, pitch, 90), tick));
				tr.add(new MidiEvent(new ShortMessage(ShortMessage.NOTE_OFF, ch, pitch, 0), tick + step - 10));
				if (!drum && t % 3 == 0) { // chords on every third track
					tr.add(new MidiEvent(new ShortMessage(ShortMessage.NOTE_ON, ch, pitch + 4, 80), tick));
					tr.add(new MidiEvent(new ShortMessage(ShortMessage.NOTE_OFF, ch, pitch + 4, 0), tick + step - 10));
				}
			}
		}
		MidiSystem.write(seq, 1, out.toFile());
		return out;
	}

	static MetaMessage meta(int type, byte[] data) throws Exception {
		return new MetaMessage(type, data, data.length);
	}

	/** Default call: text under the budget, valid JSON, no error. */
	static JsonObject small(String tool, JsonObject args) {
		String text = m.text(tool, args);
		JsonObject r = Json.parseStrict(text).getAsJsonObject();
		assertFalse(tool + ": " + text.substring(0, Math.min(400, text.length())), r.has("error"));
		assertTrue(tool + " reply " + text.length() + " chars", text.length() < Reply.BUDGET);
		return r;
	}

	@Test
	public void defaultRepliesStayUnderTheBudget() {
		Map<String, JsonObject> calls = new LinkedHashMap<>();
		calls.put("reference_load", obj("path", midi.toString()));
		calls.put("reference_info", obj());
		calls.put("reference_notes", obj("from_measure", 1, "to_measure", MEASURES));
		calls.put("reference_chords", obj("from_measure", 1, "to_measure", MEASURES));
		calls.put("reference_voice_draft", obj("tracks", arr(1, 2, 3), "from_measure", 1, "to_measure", MEASURES));
		calls.put("project_info", obj());
		calls.put("track_list", obj());
		calls.put("instruments", obj("dls", false));
		calls.put("score_stats", obj());
		calls.put("score_mml", obj());
		calls.put("score_notes", obj("track", 1, "part", "all", "from_measure", 1, "to_measure", MEASURES));
		calls.put("score_audit", obj("dls", false));
		calls.put("score_profile", obj());
		calls.put("compare_suggest_mapping", obj("from_measure", 1, "to_measure", MEASURES));
		calls.put("score_finalize", obj("dry_run", true));
		calls.put("score_copy_range", obj("from_measure", 1, "to_measure", 8, "dest_measure", 9, "dry_run", true));
		for (Map.Entry<String, JsonObject> c : calls.entrySet()) {
			small(c.getKey(), c.getValue());
		}
		JsonObject map = new JsonObject();
		for (int t = 1; t <= TRACKS - 1; t++) {
			map.add(String.valueOf(t), obj("melody_from", arr(t), "chords_from", arr(t)));
		}
		m.ok("compare_set_mapping", obj("mapping", map));
		JsonObject c = small("compare", obj("from_measure", 1, "to_measure", MEASURES));
		// the per-measure detail is summarised: problem measures first, capped, with the count of the rest
		assertFalse(c.has("measures"));
		assertTrue(c.getAsJsonArray("problem_measures").size() <= CompareTools.PROBLEM_MEASURES);
		assertEquals(MEASURES, c.getAsJsonObject("measures_summary").get("measures").getAsInt());
		assertTrue(c.getAsJsonObject("omitted").get("measures").getAsString().contains("detail: true"));
		JsonArray pm = c.getAsJsonArray("problem_measures");
		for (int i = 1; i < pm.size(); i++) {
			assertTrue(pm.get(i - 1).getAsJsonObject().get("problems").getAsInt() >= pm.get(i).getAsJsonObject().get("problems").getAsInt());
		}
		// a narrow range (here one measure of one track) gives the measures in full by default
		JsonObject narrow = small("compare", obj("from_measure", 3, "to_measure", 4, "tracks", arr(1)));
		assertEquals(2, narrow.getAsJsonArray("measures").size());
		assertTrue(c.get("text").getAsString().length() > 0);
	}

	@Test
	public void detailAndOutJsonKeepEverything() throws Exception {
		// reference_load: compact by default, everything with detail
		JsonObject compact = small("reference_info", obj());
		JsonObject t1 = compact.getAsJsonArray("tracks").get(0).getAsJsonObject();
		assertFalse(t1.has("channel_programs"));
		assertTrue(compact.getAsJsonObject("omitted").has("tracks[]"));
		assertTrue(compact.has("tempo_summary"));
		assertEquals(80, compact.getAsJsonObject("tempo_summary").get("count").getAsInt());
		assertTrue(compact.getAsJsonArray("tracks").get(1).getAsJsonObject().get("program_ambiguous").getAsBoolean());
		JsonObject full = m.ok("reference_info", obj("detail", true));
		assertTrue(full.getAsJsonArray("tracks").get(0).getAsJsonObject().has("channel_programs"));
		assertEquals(80, full.getAsJsonArray("tempos").size());
		assertFalse(full.has("omitted"));
		// out_json: the full structure in the file, the compact reply plus the path
		Path out = m.tmp.resolve("j").resolve("info.json");
		JsonObject r = m.ok("reference_info", obj("out_json", out.toString(), "detail", false));
		assertEquals(out.toString(), r.get("out_json").getAsString());
		assertTrue(r.get("out_json_bytes").getAsLong() > 0);
		JsonObject file = Json.parseStrict(Files.readString(out)).getAsJsonObject();
		assertEquals(full.getAsJsonArray("tracks").size(), file.getAsJsonArray("tracks").size());
		assertTrue(file.getAsJsonArray("tracks").get(0).getAsJsonObject().has("channel_programs"));
		assertEquals(80, file.getAsJsonArray("tempos").size());
		// path guard: existing file, protected folder, not .json
		m.err("reference_info", obj("out_json", out.toString(), "detail", false), "FILE_EXISTS");
		m.ok("reference_info", obj("out_json", out.toString(), "overwrite", true, "detail", false));
		m.err("reference_info", obj("out_json", guarded.resolve("x.json").toString()), "PROTECTED_PATH");
		m.err("reference_info", obj("out_json", m.tmp.resolve("x.txt").toString()), "BAD_PATH");
		// reference_notes: a count limit says how to raise it; out_json takes all notes
		JsonObject notes = small("reference_notes", obj("from_measure", 1, "to_measure", MEASURES));
		assertTrue(notes.get("truncated").getAsBoolean());
		assertTrue(notes.getAsJsonObject("omitted").get("notes").getAsString().contains("max"));
		Path nj = m.tmp.resolve("notes.json");
		JsonObject nr = m.ok("reference_notes", obj("from_measure", 1, "to_measure", MEASURES, "out_json", nj.toString()));
		JsonObject nf = Json.parseStrict(Files.readString(nj)).getAsJsonObject();
		assertEquals(nf.get("total").getAsInt(), nf.getAsJsonArray("notes").size());
		assertTrue(nf.getAsJsonArray("notes").get(0).getAsJsonObject().has("src_tick"));
		assertTrue(nr.toString().length() < Reply.BUDGET);
		// compare with detail: every measure
		JsonObject map = new JsonObject();
		map.add("1", obj("melody_from", arr(1)));
		m.ok("compare_set_mapping", obj("mapping", map));
		JsonObject cf = m.ok("compare", obj("from_measure", 1, "to_measure", MEASURES, "detail", true));
		assertEquals(MEASURES, cf.getAsJsonArray("measures").size());
		// score_notes keeps its own out_json and gains max
		JsonObject sn = small("score_notes", obj("track", 1, "part", "all", "from_measure", 1, "to_measure", MEASURES));
		assertTrue(sn.get("truncated").getAsBoolean());
		assertEquals(ScoreTools.DEFAULT_SCORE_NOTES, sn.get("returned").getAsInt());
		JsonObject sn2 = m.ok("score_notes", obj("track", 1, "part", "melody", "from_measure", 1, "to_measure", MEASURES, "max", 5000));
		assertEquals(sn2.get("count").getAsInt(), sn2.getAsJsonArray("notes").size());
		// score_mml: all tracks compact, one track in full
		JsonObject mml = small("score_mml", obj());
		assertFalse(mml.getAsJsonArray("tracks").get(0).getAsJsonObject().has("parts"));
		assertTrue(m.ok("score_mml", obj("track", 1)).has("parts"));
		// instruments: one program in full
		JsonObject one = m.ok("instruments", obj("dls", false, "program", 27, "detail", true));
		assertEquals(1, one.get("count").getAsInt());
		assertTrue(one.getAsJsonArray("instruments").get(0).getAsJsonObject().has("drum_keys"));
	}

	@Test
	public void warningsAndSuspiciousAreCutByPriorityNotPosition() {
		List<String> msgs = new ArrayList<>();
		for (int i = 1; i <= 25; i++) {
			msgs.add("포트 0 채널 " + i + ": 틱 0(1:1:0)에 여러 트랙이 동시에 다른 프로그램을 보냄 [트랙 " + i + "=1(x)]");
		}
		msgs.add("트랙 2: 데이터 바이트가 0x80 이상인 채널 메시지 2개 — 파일이 깨진 흔적, 해석하지 않고 버림");
		for (int i = 1; i <= 12; i++) {
			msgs.add("트랙 " + i + "(Guitar): MabiIcco 가져오기 규칙(트랙 안 마지막 프로그램 변경)으로는 24(x)이 되지만, 실제 첫 음 프로그램은 0(y)");
		}
		msgs.add("해석하지 않고 버린 이벤트: CC#10(팬) 56개");
		List<Integer> shown = ReferenceTools.byKind(msgs, ReferenceTools.WARNINGS_SHOWN);
		assertEquals(ReferenceTools.WARNINGS_SHOWN, shown.size());
		assertTrue("the damaged-file line", shown.contains(25));
		assertTrue("the last kind", shown.contains(msgs.size() - 1));
		for (int i = 26; i < 38; i++) {
			assertTrue("every program line: " + i, shown.contains(i));
		}
		// suspicious: a reason on few measures is shown before one on every measure
		JsonArray sus = new JsonArray();
		for (int m = 1; m <= 72; m++) {
			JsonArray reasons = arr("clef_not_recognised");
			if (m % 9 == 0) {
				reasons.add("partial_tie");
			}
			sus.add(obj("measure", m, "reasons", reasons));
		}
		JsonArray kept = ReferenceTools.rarestFirst(sus, 20);
		assertEquals(20, kept.size());
		int ties = 0;
		for (int i = 0; i < kept.size(); i++) {
			ties += kept.get(i).getAsJsonObject().getAsJsonArray("reasons").size() > 1 ? 1 : 0;
			if (i > 0) {
				assertTrue(kept.get(i).getAsJsonObject().get("measure").getAsInt() > kept.get(i - 1).getAsJsonObject().get("measure")
						.getAsInt());
			}
		}
		assertEquals("all 8 partial_tie measures", 8, ties);
		JsonObject where = ReferenceTools.suspiciousWhere(sus);
		assertEquals("1-72", where.get("clef_not_recognised").getAsString());
		assertEquals("9, 18, 27, 36, 45, 54, 63, 72", where.get("partial_tie").getAsString());
		// details: every partial_tie sentence (each carries its tie entry), two other kinds
		JsonArray d = arr("성부 길이 4.0", "Audiveris 로그: 4쪽 보표 3 머리 음자리표를 못 읽음", "Audiveris 로그: 4쪽 보표 5 머리 음자리표를 못 읽음",
				"박 1 E4가 1+3박으로 나뉨 (manifest tie {track: 3, measure: 30, pitch: \"E4\", beat: 1})",
				"박 3 G4가 1+1박으로 나뉨 (manifest tie {track: 3, measure: 30, pitch: \"G4\", beat: 3})");
		JsonArray sd = ReferenceTools.shortDetails(d);
		assertEquals(4, sd.size());
		assertTrue(sd.toString().contains("E4") && sd.toString().contains("G4"));
	}

	@Test
	public void compareWithEveryTrackMappedToEveryReferenceStaysUnderTheBudget() {
		JsonObject map = new JsonObject();
		JsonArray all = new JsonArray();
		for (int r = 1; r <= TRACKS; r++) {
			all.add(r);
		}
		for (int t = 1; t <= TRACKS; t++) {
			map.add(String.valueOf(t), obj("melody_from", all, "chords_from", "all", "match_parts", "any"));
		}
		m.ok("compare_set_mapping", obj("mapping", map));
		// 24 × 24 matchings over the whole piece do not fit the test JVM's 1 GB heap: 24 measures here (the dense score's
		// 72 measures were measured with the server: 28,508 → 22,020 characters)
		String raw = m.text("compare", obj("from_measure", 1, "to_measure", 24));
		JsonObject rawJ = Json.parseStrict(raw).getAsJsonObject();
		StringBuilder sizes = new StringBuilder();
		for (String k : rawJ.keySet()) {
			sizes.append(k).append('=').append(Json.reply(rawJ.get(k)).length()).append(' ');
		}
		assertTrue(raw.length() + " " + sizes, raw.length() < Reply.BUDGET);
		JsonObject c = small("compare", obj("from_measure", 1, "to_measure", 24));
		JsonObject mt = c.getAsJsonArray("melody_tracks").get(0).getAsJsonObject();
		assertEquals("1-" + TRACKS, mt.get("melody_from").getAsString());
		assertTrue(c.get("text").getAsString().contains("1-" + TRACKS));
		assertTrue(c.getAsJsonObject("omitted").has("track_lists"));
		assertEquals("1-5·7·9·10", CompareTools.rangeText("1·2·3·4·5·7·9·10"));
		assertEquals("1·2·4·6", CompareTools.rangeText("1·2·4·6"));
	}

	/**
	 * Everything a compare reply can hold at once, on a PC without the game's sound files (the instrument table is read
	 * here without them, whatever an earlier test loaded): 24 score tracks mapped to 40 reference tracks, an offset of its
	 * own for each, notes in silent regions, two sound sets mixed, drums, and wrong notes everywhere.
	 */
	@Test
	public void theFullestCompareReplyStaysUnderTheBudget() throws Exception {
		Sequence seq = new Sequence(Sequence.PPQ, 480);
		int refs = 40;
		int bars = 24;
		for (int t = 0; t < refs; t++) {
			Track tr = seq.createTrack();
			for (int i = 0; i < bars * 4; i++) {
				int pitch = 36 + (t * 5 + i * 7) % 48;
				tr.add(new MidiEvent(new ShortMessage(ShortMessage.NOTE_ON, t % 8, pitch, 90), i * 480L));
				tr.add(new MidiEvent(new ShortMessage(ShortMessage.NOTE_OFF, t % 8, pitch, 0), i * 480L + 470));
			}
		}
		Path mid = m.tmp.resolve("refs40.mid");
		MidiSystem.write(seq, 1, mid.toFile());
		mabibridge.midi.ReferenceMidi ref = mabibridge.midi.ReferenceMidi.load(mid);
		mabibridge.engine.InstrumentTable table = mabibridge.engine.InstrumentTable.load(); // no sound files
		int[] programs = { 29, 0, 3, 27 }; // bass (silent region, two sets), no known range, small known range, drums
		for (int program : programs) {
			for (boolean dense : new boolean[] { false, true }) {
				mabibridge.engine.Project p = m.state.engine().newProject("full", "", "4/4", 120);
				Map<Integer, mabibridge.compare.Mapping.Entry> map = new LinkedHashMap<>();
				for (int t = 1; t <= TRACKS; t++) {
					// dense: every track of its own kind, so that no kind of entry stands alone
					int prog = dense ? programs[t % programs.length] : program;
					p.addTrack("track with a long name " + t, prog, null, null, null);
					for (String part : new String[] { "melody", "chord1", "chord2" }) {
						List<mabibridge.engine.NoteSpec> l = new ArrayList<>();
						for (int i = 0; i < bars * 4; i++) {
							l.add(mabibridge.engine.NoteSpec.at(i * 96L + (i % 3 == 0 ? 24 : 0), 60, 40 + (t + i * 11 + part.length()) % 62));
						}
						p.putNotes(t, part, l, "strict", false);
					}
					List<Integer> from = new ArrayList<>();
					for (int r = 1 + t % 2; r <= refs; r += 2) {
						from.add(r); // no run of numbers to shorten
					}
					map.put(t, new mabibridge.compare.Mapping.Entry(from, dense ? from : null, "any", t % 2 == 0 ? "written" : "sounding", t % 7));
				}
				for (boolean auto : new boolean[] { false, true }) {
					JsonObject full = Json.tree(mabibridge.compare.Comparer.compare(p, ref, new mabibridge.compare.Mapping(map), 1, bars,
							null, table, false, new mabibridge.compare.Comparer.Options(null, null, auto, true, 64))).getAsJsonObject();
					JsonObject c = CompareTools.compactCompare(full.deepCopy());
					String label = "program " + program + (dense ? " mixed" : "") + (auto ? " auto" : "");
					int length = Json.reply(c).length();
					assertTrue(label + ": " + length, length < Reply.BUDGET);
					// what decides the next step is still there, and what was shortened is named
					assertEquals(label, full.getAsJsonObject("summary").get("melody"), c.getAsJsonObject("summary").get("melody"));
					assertEquals(label, full.getAsJsonArray("melody_tracks").size(),
							c.getAsJsonArray("melody_tracks").size() + dropped(c, "melody_tracks"));
					assertEquals(label, full.get("notes_skipped"), c.get("notes_skipped"));
					for (String k : new String[] { "range_checks", "chars", "sounding_warnings", "pitch_compare_skipped", "melody_tracks" }) {
						if (c.getAsJsonArray(k).size() < full.getAsJsonArray(k).size()) {
							assertTrue(label + " " + k, c.getAsJsonObject("omitted").has(k));
						}
					}
					assertTrue(label, c.get("text").getAsString().startsWith("참조 1") || c.get("text").getAsString().startsWith("1~"));
					JsonObject s = Json.tree(mabibridge.compare.MappingSuggester.suggest(p, ref, 1, bars, null, table,
							new mabibridge.compare.Comparer.Options(null, auto ? null : 0, auto, false, 64))).getAsJsonObject();
					JsonObject sc = CompareTools.compactSuggest(s.deepCopy());
					assertTrue(label + " suggest: " + Json.reply(sc).length(), Json.reply(sc).length() < Reply.BUDGET);
					assertEquals(label, s.get("suggested_mapping"), sc.get("suggested_mapping"));
				}
			}
		}
	}

	/** Entries the guard cut from a list, from its note in omitted ("24개 중 앞 12개만"). */
	private static int dropped(JsonObject c, String key) {
		JsonObject om = c.getAsJsonObject("omitted");
		java.util.regex.Matcher x = java.util.regex.Pattern.compile("(\\d+)개 중 앞 (\\d+)개만")
				.matcher(om.has(key) ? om.get(key).getAsString() : "");
		return x.find() ? Integer.parseInt(x.group(1)) - Integer.parseInt(x.group(2)) : 0;
	}

	@Test
	public void referenceSummaryGuardKeepsTheTieEntriesUnderTheBudget() {
		JsonArray sus = new JsonArray();
		String filler = "x".repeat(500);
		for (int m = 1; m <= 60; m++) {
			JsonArray d = arr("성부 길이 " + filler, "Audiveris 로그: 보표 " + filler);
			JsonArray reasons = arr("voice_disagreement", "clef_not_recognised");
			if (m % 7 == 0) {
				reasons.add("partial_tie");
				d.add("박 1 E4 (manifest tie {track: 3, measure: " + m + ", pitch: \"E4\", beat: 1})");
			}
			sus.add(obj("measure", m, "reasons", reasons, "details", d));
		}
		JsonObject o = obj("musicxml", obj("suspicious", sus));
		ReferenceTools.budgetGuard(o);
		String text = Json.reply(o);
		assertTrue(text.length() + " chars", text.length() < Reply.BUDGET);
		JsonArray kept = o.getAsJsonObject("musicxml").getAsJsonArray("suspicious");
		int ties = 0;
		for (int i = 0; i < kept.size(); i++) {
			JsonObject m = kept.get(i).getAsJsonObject();
			if (m.getAsJsonArray("reasons").size() > 2) {
				ties++;
				assertTrue(m.toString(), m.getAsJsonArray("details").get(0).getAsString().contains("manifest tie"));
			}
		}
		assertEquals("all 8 partial_tie measures stay", 8, ties);
		assertTrue(o.getAsJsonObject("omitted").has("musicxml.suspicious"));
	}

	@Test
	public void detailWithoutMaxGivesAtLeastTheOldDefault() {
		JsonObject n = m.ok("reference_notes", obj("from_measure", 1, "to_measure", MEASURES, "detail", true));
		assertEquals(ReferenceTools.DETAIL_MAX, n.getAsJsonArray("notes").size());
		JsonObject c = m.ok("reference_chords", obj("from_measure", 1, "to_measure", 40, "detail", true));
		assertFalse(c.toString().substring(0, 200), c.has("truncated") && c.get("truncated").getAsBoolean());
		assertTrue(c.getAsJsonArray("beats").size() > ReferenceTools.DEFAULT_MAX_BEATS);
		JsonObject v = m.ok("reference_voice_draft", obj("tracks", arr(1, 2, 3), "from_measure", 1, "to_measure", MEASURES, "detail",
				true));
		int count = 0;
		for (int i = 0; i < v.getAsJsonArray("voices").size(); i++) {
			count += v.getAsJsonArray("voices").get(i).getAsJsonObject().getAsJsonArray("notes").size();
		}
		assertTrue(count + " notes", count > ReferenceTools.DEFAULT_MAX_NOTES && count <= ReferenceTools.DETAIL_MAX_NOTES);
	}

	@Test
	public void layoutIsTheSameJson() {
		JsonObject o = obj("a", 1, "b", arr(1, 2, 3), "c", obj("x", "y"));
		JsonArray big = new JsonArray();
		for (int i = 0; i < 40; i++) {
			big.add(obj("tick", i * 96, "pos", "1:1:0", "len", 96, "pitch", 60, "name", "C4", "vel", 8));
		}
		o.add("notes", big);
		String text = Json.reply(o);
		assertEquals(o, Json.parseStrict(text));
		// flat note objects stay one per line, short values inline
		assertEquals(40 + 7, text.split("\n").length);
		assertTrue(text.contains("\"b\": [1,2,3]"));
		List<String> lines = new ArrayList<>(List.of(text.split("\n")));
		assertTrue(lines.stream().allMatch(l -> l.length() <= Json.REPLY_FLAT_LINE + 10));
	}
}
