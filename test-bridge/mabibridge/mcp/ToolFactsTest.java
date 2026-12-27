package mabibridge.mcp;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeSet;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import java.util.stream.Stream;

import org.junit.Test;

import com.google.gson.JsonObject;

/**
 * An agent knows a tool only by its text. The texts may get shorter, but a tool keeps in its own description what it
 * changes, what it needs, how it refuses and its units; what holds for every tool stands once, in the instructions.
 */
public class ToolFactsTest {

	/** Codes that mean the same for every tool: explained in the instructions, not repeated in each description. */
	private static final Set<String> SHARED = Set.of("BAD_ARGUMENT", "NO_PROJECT", "NO_TRACK", "NO_REFERENCE", "NO_SNAPSHOT", "TOO_MANY_TRACKS",
			"MML_GENERATE_FAILED", "OUT_OF_MEMORY", "INTERNAL_ERROR", "CANCELLED", "BAD_PATH", "FILE_NOT_FOUND", "FILE_EXISTS", "PARSE_FAILED", "IO_ERROR",
			"PROJECT_FILE_NOT_USED", "NETWORK_PATH", "PROTECTED_PATH", "DLS_UNAVAILABLE");
	/** A server started without the compare module, which no installed server is; the message says so. */
	private static final String NOT_INSTALLED = "NOT_WIRED";

	/** Whether an agent that read the instructions and this tool's text knows that the tool can answer {@code code}. */
	static boolean tells(ToolRegistry.Tool tool, String code) {
		return tool == null || code.equals(NOT_INSTALLED) || SHARED.contains(code) || word(tool.description(), code)
				|| word(tool.inputSchema().toString(), code);
	}

	private static boolean word(String text, String code) {
		return Pattern.compile("(?<![A-Z_])" + code + "(?![A-Z_])").matcher(text).find();
	}

	/** Tool, then what its own description has to keep. Every tool that changes the score, a file or the reference. */
	private static final Map<String, List<String>> FACTS = new LinkedHashMap<>();

	private static void facts(String tool, String... keep) {
		FACTS.put(tool, List.of(keep));
	}

	static {
		facts("project_new", "닫힌다", "snapshot", "project_save_as");
		facts("project_open", "닫힌다", "원본 파일은 바꾸지 않는다", "PARSE_FAILED");
		facts("project_save_as", "새 .mmi", "FILE_EXISTS", "PROTECTED_PATH");
		facts("project_set", "준 값만", "저장하지 않으니");
		facts("project_set_time_signatures", "통째로", "1마디", "절대 틱 그대로", "분자", "분모", "앞 항목과 같은 박자", "BAD_ARGUMENT");
		facts("project_set_tempos", "통째로", "틱 0", "bpm(32~255)", "글자 수", "rank_over", "OVER_LIMIT");
		facts("track_add", "최대 24개", "1부터");
		facts("track_set", "준 값만", "시그니처", "FINALIZED", "OVER_LIMIT");
		facts("track_delete", "스냅샷", "당겨지고", "restore");
		facts("track_import_mml", "스냅샷", "MML@", "템포", "BAD_ARGUMENT", "TOO_MANY_TRACKS", "FINALIZED", "OVER_LIMIT");
		facts("restore", "변경은 사라진다", "song_rule", "compare 매핑");
		facts("score_put_notes", "OVERLAP", "BAD_NOTE", "rank_over", "OVER_LIMIT", "FINALIZED", "merge", "스냅샷은 남기지 않는다");
		facts("score_delete_notes", "시작 틱", "FINALIZED", "경고로 알리고", "스냅샷은 남기지 않는다");
		facts("score_replace_range", "parts에 준 파트만", "OUT_OF_RANGE", "OVERLAP", "BAD_NOTE", "rank_over", "OVER_LIMIT", "FINALIZED",
				"스냅샷은 남기지 않는다");
		facts("score_copy_range", "스냅샷", "비우고", "merge", "BAD_ARGUMENT", "ringing_into_range", "rank_over", "OVER_LIMIT", "FINALIZED");
		facts("score_edit_notes", "NO_NOTE", "AMBIGUOUS_NOTE", "OVERLAP", "OUT_OF_RANGE", "BAD_NOTE", "PITCH_NOT_PRODUCIBLE", "OVER_LIMIT", "FINALIZED",
				"스냅샷", "전체를 거절");
		facts("score_transform", "스냅샷", "6의 배수", "NO_NOTE", "PITCH_NOT_PRODUCIBLE", "OVER_LIMIT", "FINALIZED", "from_measure", "silent_kept");
		facts("score_merge_tracks", "같은 악기", "지우므로", "keep_sources", "renumbered", "스냅샷", "dropped", "BAD_ARGUMENT", "OVER_LIMIT", "FINALIZED");
		facts("score_swap_parts", "맞바꾼다", "음은 그대로", "BAD_ARGUMENT", "rank_over");
		facts("score_pack_parts", "그대로", "dry_run 기본 true", "스냅샷");
		facts("score_close_gaps", "길이만 바뀐다", "dry_run 기본 true", "스냅샷", "틱", "BAD_ARGUMENT", "skip_parts_that_grow: false", "OVER_LIMIT");
		facts("score_finalize", "한 번", "마디 번호", "measures_inserted", "세기 0", "signature: false", "end_padding: false", "FINALIZED", "OVER_LIMIT",
				"스냅샷");
		facts("score_split_sheets", "열린 악보는 그대로", "BAD_ARGUMENT", "FILE_EXISTS", "PROTECTED_PATH");
		facts("compare_set_mapping", "통째로");
		facts("reference_load", "REFERENCE_LOAD_FAILED", "MANIFEST_REJECTED", "NOTHING_USABLE", "앞서 연 참조가 그대로");
		facts("reference_regrid", "reset: true", "원본", "초");
		facts("reference_cleanup", "reset: true", "ticks", "dry_run");
		facts("omr_pdf", "AUDIVERIS_NOT_FOUND", "NETWORK_PATH", "BAD_PATH", "PROTECTED_PATH", "FILE_EXISTS", "CANCELLED", "out_dir");
		facts("render_wav", "FILE_EXISTS", "PROTECTED_PATH", "NOTHING_TO_RENDER", "DLS_INCOMPLETE", "DLS_UNAVAILABLE", "RENDER_FAILED",
				"SYNTH_UNAVAILABLE", "warnings");
		facts("score_profile", "FILE_EXISTS", "읽기만");
	}

	/** They change nothing but a file that out_json names, or nothing at all. */
	static final Set<String> READ_ONLY = Set.of("project_info", "track_list", "instruments", "snapshot", "snapshot_list", "reference_info",
			"reference_notes", "reference_chords", "reference_voice_draft", "score_notes", "score_mml", "score_stats", "score_diff", "score_fit_suggest",
			"score_audit", "compare", "compare_suggest_mapping");

	private final ToolRegistry tools = ToolRegistry.standard();

	@Test
	public void aToolThatChangesSomethingKeepsItsFacts() {
		List<String> lost = new ArrayList<>();
		Set<String> unknown = new TreeSet<>();
		for (ToolRegistry.Tool t : tools.tools()) {
			if (!READ_ONLY.contains(t.name()) && !FACTS.containsKey(t.name())) {
				unknown.add(t.name());
			}
			for (String fact : FACTS.getOrDefault(t.name(), List.of())) {
				if (!t.description().contains(fact)) {
					lost.add(t.name() + ": " + fact);
				}
			}
		}
		assertEquals("a new tool that changes something needs its facts here", "[]", unknown.toString());
		assertEquals("[]", lost.toString());
	}

	/** Units: a parameter that counts in ticks, semitones, seconds or bars says so where the agent fills it in. */
	@Test
	public void theUnitsStandWhereTheyAreFilledIn() {
		JsonObject note = tools.get("score_put_notes").inputSchema().getAsJsonObject("properties").getAsJsonObject("notes").getAsJsonObject("items")
				.getAsJsonObject("properties");
		assertTrue(note.toString(), note.getAsJsonObject("tick").get("description").getAsString().contains("4분음표 = 96"));
		assertTrue(note.toString(), note.getAsJsonObject("vel").get("description").getAsString().contains("0~15"));
		assertTrue(note.toString(), note.getAsJsonObject("pitch").get("description").getAsString().contains("60 = C4"));
		assertTrue(note.toString(), note.getAsJsonObject("len").get("description").getAsString().contains("틱"));
		Map<String, String> units = Map.of("score_copy_range.transpose", "반음", "score_copy_range.dest_measure", "마디", "score_merge_tracks.max_len_ticks",
				"4분음표 = 96", "score_edit_notes.tolerance", "틱", "score_close_gaps.max_gap_ticks", "틱", "render_wav.tail_sec", "초",
				"track_add.volume", "0~127", "track_add.panpot", "0~127");
		units.forEach((k, unit) -> {
			String[] p = k.split("\\.");
			String d = tools.get(p[0]).inputSchema().getAsJsonObject("properties").getAsJsonObject(p[1]).get("description").getAsString();
			assertTrue(k + ": " + d, d.contains(unit));
		});
	}

	@Test
	public void theInstructionsExplainWhatIsShared() {
		List<String> missing = new ArrayList<>();
		for (String c : new TreeSet<>(SHARED)) {
			if (!word(McpServer.INSTRUCTIONS, c)) {
				missing.add(c);
			}
		}
		for (String s : new String[] { "FINALIZED", "OVER_LIMIT", "change_finalized", "rank_over", "song_excluded", "song_included", "detail: true", "out_json",
				"omitted", "snapshot_path", "{error, message, details}" }) {
			if (!McpServer.INSTRUCTIONS.contains(s)) {
				missing.add(s);
			}
		}
		assertEquals("[]", missing.toString());
	}

	/** Every code in the source is told somewhere, so a new one is described before an agent meets it. */
	@Test
	public void everyRefusalCodeIsToldSomewhere() throws IOException {
		StringBuilder all = new StringBuilder(McpServer.INSTRUCTIONS);
		tools.tools().forEach(t -> all.append(' ').append(t.description()).append(t.inputSchema()));
		Pattern declared = Pattern.compile("public static final String [A-Z_]+ = \"([A-Z]+(?:_[A-Z]+)*)\";");
		Set<String> codes = new TreeSet<>();
		try (Stream<Path> files = Files.walk(Path.of("src-bridge"))) {
			for (Path f : files.filter(x -> x.toString().endsWith(".java")).toList()) {
				for (Matcher m = declared.matcher(Files.readString(f)); m.find();) {
					if (!m.group().contains("ENV")) { // names of environment variables
						codes.add(m.group(1));
					}
				}
			}
		}
		assertTrue(codes.toString(), codes.size() > 30 && codes.contains("FINALIZED"));
		codes.remove(NOT_INSTALLED);
		codes.removeIf(c -> word(all.toString(), c));
		assertEquals("[]", codes.toString());
	}

	/** Every client reads the whole list before its first call. Longer needs a reason; first look for a text to share. */
	@Test
	public void theListStaysShort() throws IOException {
		McpServer s = new McpServer(new McpTestCalls("tool-facts", false).state, tools, new ByteArrayInputStream(new byte[0]), new ByteArrayOutputStream(), "t");
		JsonObject ask = new JsonObject();
		ask.addProperty("jsonrpc", "2.0");
		ask.addProperty("id", 1);
		ask.addProperty("method", "tools/list");
		int list = Json.COMPACT.toJson(s.handleMessage(ask)).length();
		assertTrue("tools/list: " + list, list > 40000 && list <= 66000);
		assertTrue("instructions: " + McpServer.INSTRUCTIONS.length(), McpServer.INSTRUCTIONS.length() <= 5400);
		for (ToolRegistry.Tool t : tools.tools()) {
			assertTrue(t.name() + ": " + t.description().length(), t.description().length() <= (t.name().equals("reference_load") ? 1700 : 1050));
		}
	}
}
