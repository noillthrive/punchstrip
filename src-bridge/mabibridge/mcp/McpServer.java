package mabibridge.mcp;

import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonParseException;
import com.google.gson.JsonPrimitive;

import mabibridge.engine.BridgeEngine;
import mabibridge.engine.CallCancel;
import mabibridge.engine.EngineException;
import mabibridge.engine.Snapshots;

/**
 * MCP 서버. stdio 줄 단위 JSON-RPC 2.0, 단일 스레드, 입력이 끝나면 종료한다.
 *
 * <p>지원 메서드: {@code initialize}, {@code notifications/initialized}(무응답), {@code ping}, {@code tools/list},
 * {@code tools/call}, {@code resources/list}·{@code prompts/list}(빈 목록). 그 밖은 −32601.
 * 알림(id 없는 메시지)에는 어떤 경우에도 응답하지 않는다. 배치(배열)는 각각 처리해 배열로 응답한다.</p>
 *
 * <p>도구 처리 중 예외는 {@code isError: true} 결과로 바꾼다(본문 {@code {"error","message","details"}}).
 * 도구 호출 안의 {@link OutOfMemoryError}와 {@link StackOverflowError}도 그 호출만 실패시킨다(OUT_OF_MEMORY·INTERNAL_ERROR):
 * 호출이 끝나면 그 호출이 잡은 메모리는 풀리므로 서버와 열린 프로젝트는 남는다. 그 밖의 {@link VirtualMachineError}만 서버를
 * 멈춘다.</p>
 */
public final class McpServer {

	public static final String SERVER_NAME = "mabiicco-bridge";
	public static final List<String> PROTOCOL_VERSIONS = List.of("2025-06-18", "2025-03-26", "2024-11-05");
	public static final String DEFAULT_PROTOCOL = "2025-06-18";
	public static final String INTERNAL = "INTERNAL_ERROR";
	/** A tool call ran out of memory; the server and the open project survive. */
	public static final String OUT_OF_MEMORY = "OUT_OF_MEMORY";

	static final String INSTRUCTIONS = "Headless MabiIcco (Mabinogi MML score editor). Flow: project_new or project_open -> "
			+ "track_add -> score_replace_range / score_put_notes -> score_stats -> project_save_as (always a new file). "
			+ "Units: quarter note = 96 ticks (multiples of 6, or of 16 from the bar start for triplets); pos \"measure:beat:tick\" "
			+ "counts from 1 (MabiIcco's ruler counts measures from 0: ruler n = measure n+1); pitch = MIDI number (60 = C4) or \"C4\". "
			+ "Written pitch is not sounding pitch (piano/harp/lyre +1 octave, violin/cello/xylophone/female mic +2, guitar and bass "
			+ "by range): when copying pitches from a recording or MIDI pass pitch_mode \"sounding\" (instruments shows the table). "
			+ "Velocity 0-15: percussion type P and xylophone clip at v11 (xylophone v11 is about a normal v15). In-game floors come "
			+ "before render balance: hi-hat/ride v9 or lower is inaudible (use v15); piano accompaniment v8-10, solo or melody "
			+ "v12-15; female mic lead about v12, harmony at least v9; the kick (41) is weak in game, layer low tom 43 or ghost 50. "
			+ "Microphones play only the song part; a note over 3 s is cut in game (keep 2.75 s or less). Two parts of one track "
			+ "sounding the same pitch at once cut each other in game (unison_clash; the render cannot show it). Over a character limit: "
			+ "score_fit_suggest, whose recommended calls start with note-preserving score_swap_parts / score_pack_parts / "
			+ "score_close_gaps (no note deleted or moved) before deleting or flattening notes; else score_split_sheets. "
			+ "Tools that change many notes take a snapshot first and name its file in the reply (snapshot.path or snapshot_path); before "
			+ "a series of small edits call snapshot. "
			+ "Corrections after listening: score_edit_notes changes single notes by pos (no ticks to work out), score_transform with pitches "
			+ "all notes of a pitch or drum key, score_diff shows note by note what differs from another version. To finish: score_audit, then "
			+ "score_finalize once (lead-in bar with a tuning signature and silent end padding; measure numbers then grow by "
			+ "measures_inserted; signature: false / end_padding: false if the user does not want them). After that a call that changes the signature or the "
			+ "common end is refused as FINALIZED (change_finalized: true does it on purpose; then score_finalize again) and one that takes a "
			+ "part further past the limit of rank as OVER_LIMIT, with or without change_finalized (a tempo change: any track); before that an "
			+ "overflow is a warning, rank_over. "
			+ "rank is the compose rank the limits belong to; song_rule is how they count: song_excluded = a part's limit plus a third of "
			+ "the melody's, the song part cannot be carried; song_included = the rank table as it is, song limit = melody limit; omitted = "
			+ "the track's own (track_set, else song_included for voice, mic and chorus tracks and the project's rule for the rest). "
			+ "Errors: {error, message, details}; a refused or failed call changes nothing. Any tool: BAD_ARGUMENT, NO_PROJECT (nothing is "
			+ "open, or the server was restarted: open the .mmi again), NO_TRACK, NO_REFERENCE, NO_SNAPSHOT, TOO_MANY_TRACKS, MML_GENERATE_FAILED, "
			+ "OUT_OF_MEMORY, INTERNAL_ERROR, CANCELLED. Files: BAD_PATH, FILE_NOT_FOUND, FILE_EXISTS, PARSE_FAILED, IO_ERROR, PROJECT_FILE_NOT_USED "
			+ "(writing waits until the user adopts or dismisses an old project file). Sounds: DLS_UNAVAILABLE. A tool's own codes stand in its description. "
			+ "Paths: local drive paths (C:\\...); a network path (\\\\host\\share) is refused as NETWORK_PATH unless the user "
			+ "started the server with the opt-in; nothing is ever written inside a protected folder (PROTECTED_PATH, any "
			+ "spelling of it). "
			+ "Sheet music: omr_pdf (user-installed Audiveris, located only by the server's AUDIVERIS_APP setting or the default "
			+ "install folder; no tool argument picks the program; it picks the PDF resolution itself from the Audiveris log when "
			+ "pages are too large or the staves too small, and says why in resolution/cause) -> reference_load of the .mxl reports "
			+ "suspicious measures; ask a vision model per system for clefs with a small 8, 8va/8vb spans, time changes and the "
			+ "flagged measures and measure-repeat signs (read as empty measures), then reload with a manifest "
			+ "(clef/ottava/octave/time/drop/rest/notes/tie/repeat — partial_tie flags come with the tie entry to paste; a clef entry "
			+ "is the staff's true clef, small 8 included, whether or not the recogniser saw the 8) and continue as with MIDI. Audiveris does not read TAB or drum staves (a MusicXML file "
			+ "with TAB pitches or MIDI drum keys does load). "
			+ "Replies: tools whose reply grows with the piece (reference_load/info/notes/chords/voice_draft, compare, "
			+ "compare_suggest_mapping, score_stats, score_mml, score_audit, score_profile, score_finalize, score_copy_range, "
			+ "instruments) answer compactly by default and list what they left out in omitted; ask detail: true for the full "
			+ "structure, out_json for it in a file, or narrow the measure range / tracks. score_notes takes max (default 150) "
			+ "and out_json. out_json is checked before the tool does anything (writable folder included): a refused path changes "
			+ "nothing; if the write itself then fails (disk full, a locked file) the IO_ERROR says the change was applied.";

	private final ServerState state;
	private final ToolRegistry tools;
	private final JsonRpc rpc;
	private final String version;

	private int requests;
	private int notifications;
	private int toolCalls;
	private int toolErrors;
	private int protocolErrors;
	private final Map<String, Integer> perTool = new LinkedHashMap<>();

	public McpServer(ServerState state, ToolRegistry tools, InputStream in, OutputStream out, String version) {
		this.state = state;
		this.tools = tools;
		this.rpc = new JsonRpc(in, out);
		this.version = version;
	}

	/** The request id of the tool call in progress (read by the stdin reader thread), or null. */
	private volatile JsonElement inFlight;
	/**
	 * The client closed stdin (or reading it failed): the MCP stdio shutdown. The call in progress is cancelled
	 * ({@link CallCancel}), and so is every call that starts afterwards, so a long wait on a child program (omr_pdf's
	 * Audiveris) stops and kills that program's process tree instead of running on with nobody to answer.
	 * Requests already queued still run; only child-program waits poll the cancellation.
	 */
	private volatile boolean inputClosed;
	static final String INPUT_CLOSED = "클라이언트가 입력(stdin)을 닫음";

	private void inputClosed() {
		inputClosed = true;
		CallCancel.cancel(INPUT_CLOSED);
	}
	/** Request ids the client cancelled before their turn (0.8.0). */
	private final java.util.Set<String> cancelledIds = java.util.concurrent.ConcurrentHashMap.newKeySet();

	/**
	 * The stdin reader thread looks at each line before it is queued: {@code notifications/cancelled} for the call in
	 * progress marks it cancelled ({@link CallCancel}), so a long wait on a child program (omr_pdf's Audiveris) stops
	 * and kills that program's process tree; one for a request still in the queue makes the server skip it.
	 */
	void peekCancel(String line) {
		try {
			JsonElement e = Json.parseStrict(line);
			if (!e.isJsonObject()) {
				return;
			}
			JsonObject m = e.getAsJsonObject();
			if (!"notifications/cancelled".equals(str(m.get("method"))) || m.has("id")) {
				return;
			}
			JsonElement p = m.get("params");
			JsonElement rid = p != null && p.isJsonObject() ? p.getAsJsonObject().get("requestId") : null;
			if (rid == null || !validId(rid)) {
				return;
			}
			JsonElement cur = inFlight;
			if (cur != null && cur.equals(rid)) {
				CallCancel.cancel("클라이언트가 호출을 취소함");
			} else {
				cancelledIds.add(rid.toString());
			}
		} catch (RuntimeException ex) {
			// not JSON: handled (and reported) by the main loop
		}
	}

	/** 입력이 끝날 때까지 돈다. A reader thread fills a queue so that a cancellation can arrive during a tool call. */
	public void run() {
		long t0 = System.nanoTime();
		log("서버 루프 시작(도구 " + tools.size() + "개)");
		String reason = "stdin EOF";
		java.util.concurrent.BlockingQueue<Object> queue = new java.util.concurrent.LinkedBlockingQueue<>();
		Object eof = new Object();
		Thread reader = new Thread(() -> {
			try {
				String l;
				while ((l = rpc.readLine()) != null) {
					peekCancel(l);
					queue.add(l);
				}
				inputClosed();
				queue.add(eof);
			} catch (IOException e) {
				inputClosed();
				queue.add(e);
			}
		}, "mcp-stdin");
		reader.setDaemon(true);
		reader.start();
		try {
			while (true) {
				Object item;
				try {
					item = queue.take();
				} catch (InterruptedException e) {
					Thread.currentThread().interrupt();
					reason = "interrupted";
					break;
				}
				if (item == eof) {
					break;
				}
				if (item instanceof IOException ioe) {
					throw ioe;
				}
				String line = (String) item;
				if (line.isBlank()) {
					continue;
				}
				JsonElement resp;
				try {
					resp = handleLine(line);
				} catch (Throwable e) {
					rethrowFatal(e);
					log("메시지 처리 중 예상 못 한 예외: " + e);
					e.printStackTrace(System.err);
					resp = JsonRpc.error(null, JsonRpc.INTERNAL_ERROR, "Internal error: " + e, null);
				}
				if (resp != null) {
					rpc.write(resp);
				}
			}
		} catch (IOException e) {
			reason = "입출력 오류: " + e;
		}
		long sec = (System.nanoTime() - t0) / 1_000_000_000L;
		log("종료(" + reason + "): " + sec + "초, 요청 " + requests + ", 알림 " + notifications + ", 도구 호출 " + toolCalls
				+ "(오류 " + toolErrors + "), 프로토콜 오류 " + protocolErrors + ", 도구별 " + perTool);
	}

	/** 한 줄 처리. 응답할 것이 없으면 null(알림, 응답 메시지, 알림만 든 배치). */
	public JsonElement handleLine(String line) {
		JsonElement msg;
		try {
			msg = Json.parseStrict(line);
		} catch (JsonParseException e) {
			protocolErrors++;
			log("JSON 파싱 실패: " + e.getMessage());
			return JsonRpc.error(null, JsonRpc.PARSE_ERROR, "Parse error: " + e.getMessage(), null);
		}
		if (msg.isJsonArray()) {
			JsonArray batch = msg.getAsJsonArray();
			if (batch.isEmpty()) {
				protocolErrors++;
				return JsonRpc.error(null, JsonRpc.INVALID_REQUEST, "Invalid Request: 빈 배치", null);
			}
			JsonArray out = new JsonArray();
			for (JsonElement e : batch) {
				JsonElement r = handleElement(e);
				if (r != null) {
					out.add(r);
				}
			}
			return out.isEmpty() ? null : out;
		}
		return handleElement(msg);
	}

	private JsonElement handleElement(JsonElement e) {
		if (!e.isJsonObject()) {
			protocolErrors++;
			return JsonRpc.error(null, JsonRpc.INVALID_REQUEST, "Invalid Request: 객체가 아님", null);
		}
		return handleMessage(e.getAsJsonObject());
	}

	/** 메시지 객체 하나. 알림이면 null. */
	JsonObject handleMessage(JsonObject m) {
		boolean isRequest = m.has("id");
		JsonElement id = isRequest ? m.get("id") : null;
		if (isRequest && !validId(id)) {
			protocolErrors++;
			return JsonRpc.error(null, JsonRpc.INVALID_REQUEST, "Invalid Request: id는 문자열 또는 정수", null);
		}
		JsonElement methodEl = m.get("method");
		if (methodEl == null || !methodEl.isJsonPrimitive() || !methodEl.getAsJsonPrimitive().isString()) {
			if (m.has("result") || m.has("error")) {
				return null; // 클라이언트의 응답 메시지(우리는 요청을 보내지 않으므로 무시)
			}
			protocolErrors++;
			return isRequest ? JsonRpc.error(id, JsonRpc.INVALID_REQUEST, "Invalid Request: method가 없음", null) : null;
		}
		String method = methodEl.getAsString();
		if (!JsonRpc.VERSION.equals(str(m.get("jsonrpc")))) {
			protocolErrors++;
			return isRequest ? JsonRpc.error(id, JsonRpc.INVALID_REQUEST, "Invalid Request: jsonrpc는 \"2.0\"", null) : null;
		}
		JsonElement paramsEl = m.get("params");
		JsonObject params = (paramsEl != null && paramsEl.isJsonObject()) ? paramsEl.getAsJsonObject() : new JsonObject();
		if (!isRequest) {
			notifications++;
			// notifications/initialized, notifications/cancelled 등. 응답하지 않는다.
			return null;
		}
		requests++;
		try {
			switch (method) {
			case "initialize":
				return JsonRpc.result(id, initialize(params));
			case "ping":
				return JsonRpc.result(id, new JsonObject());
			case "tools/list": {
				JsonObject r = new JsonObject();
				r.add("tools", tools.listJson());
				return JsonRpc.result(id, r);
			}
			case "tools/call":
				return toolsCall(id, params);
			case "resources/list": {
				JsonObject r = new JsonObject();
				r.add("resources", new JsonArray());
				return JsonRpc.result(id, r);
			}
			case "prompts/list": {
				JsonObject r = new JsonObject();
				r.add("prompts", new JsonArray());
				return JsonRpc.result(id, r);
			}
			default:
				protocolErrors++;
				return JsonRpc.error(id, JsonRpc.METHOD_NOT_FOUND, "Method not found: " + method, null);
			}
		} catch (Throwable e) {
			rethrowFatal(e);
			protocolErrors++;
			log(method + " 처리 중 예외: " + e);
			e.printStackTrace(System.err);
			return JsonRpc.error(id, JsonRpc.INTERNAL_ERROR, "Internal error: " + e, null);
		}
	}

	private static boolean validId(JsonElement id) {
		if (id == null || id.isJsonNull()) {
			return true; // JSON-RPC 2.0은 null id를 허용한다(권장하지 않음). 그대로 돌려준다.
		}
		if (!id.isJsonPrimitive()) {
			return false;
		}
		JsonPrimitive p = id.getAsJsonPrimitive();
		return p.isString() || p.isNumber();
	}

	private static String str(JsonElement e) {
		return (e != null && e.isJsonPrimitive() && e.getAsJsonPrimitive().isString()) ? e.getAsString() : null;
	}

	private JsonObject initialize(JsonObject params) {
		String requested = str(params.get("protocolVersion"));
		String v = (requested != null && PROTOCOL_VERSIONS.contains(requested)) ? requested : DEFAULT_PROTOCOL;
		JsonObject r = new JsonObject();
		r.addProperty("protocolVersion", v);
		JsonObject caps = new JsonObject();
		caps.add("tools", new JsonObject());
		r.add("capabilities", caps);
		JsonObject info = new JsonObject();
		info.addProperty("name", SERVER_NAME);
		info.addProperty("version", version);
		r.add("serverInfo", info);
		r.addProperty("instructions", INSTRUCTIONS);
		JsonObject client = params.getAsJsonObject("clientInfo");
		log("initialize: 요청 버전 " + requested + " → " + v + (client != null ? ", 클라이언트 " + client : ""));
		return r;
	}

	private JsonObject toolsCall(JsonElement id, JsonObject params) {
		String name = str(params.get("name"));
		if (name == null) {
			protocolErrors++;
			return JsonRpc.error(id, JsonRpc.INVALID_PARAMS, "Invalid params: name이 없음", null);
		}
		ToolRegistry.Tool tool = tools.get(name);
		if (tool == null) {
			protocolErrors++;
			return JsonRpc.error(id, JsonRpc.INVALID_PARAMS, "Unknown tool: " + name, null);
		}
		JsonElement argsEl = params.get("arguments");
		if (argsEl != null && !argsEl.isJsonNull() && !argsEl.isJsonObject()) {
			protocolErrors++;
			return JsonRpc.error(id, JsonRpc.INVALID_PARAMS, "Invalid params: arguments는 객체", null);
		}
		if (cancelledIds.remove(id.toString())) {
			log("tools/call " + name + " skipped: cancelled by the client before it started");
			return null;
		}
		toolCalls++;
		perTool.merge(name, 1, Integer::sum);
		long t0 = System.nanoTime();
		JsonObject result;
		CallCancel.begin();
		inFlight = id;
		if (inputClosed) {
			CallCancel.cancel(INPUT_CLOSED); // after begin(): see inputClosed
		}
		String cancelled;
		try {
			result = callTool(tool, argsEl == null || argsEl.isJsonNull() ? new JsonObject() : argsEl.getAsJsonObject());
		} finally {
			inFlight = null;
			cancelled = CallCancel.reason();
			CallCancel.begin();
		}
		long ms = (System.nanoTime() - t0) / 1_000_000;
		if (cancelled != null && !INPUT_CLOSED.equals(cancelled)) {
			// MCP: a request the client cancelled (notifications/cancelled) gets no response. After the end of stdin
			// every call still gets its reply (a client may send its requests and close stdin at once); a child-program
			// call stopped by it answers CANCELLED.
			log("tools/call " + name + " " + ms + "ms cancelled by the client (no response sent)");
			return null;
		}
		boolean err = result.get("isError").getAsBoolean();
		if (err) {
			toolErrors++;
		}
		log("tools/call " + name + " " + ms + "ms " + (err ? "isError" : "ok"));
		return JsonRpc.result(id, result);
	}

	/** 도구를 부르고 MCP CallToolResult를 만든다. 예외는 isError 결과로 바꾼다. */
	JsonObject callTool(ToolRegistry.Tool tool, JsonObject arguments) {
		BridgeEngine.Checkpoint before = null;
		try {
			before = state.engine().checkpoint();
			Args a = new Args(arguments);
			a.checkKnown(tool.propertyNames());
			if (tool.propertyNames().contains("out_json")) {
				// a refused out_json must leave the score, the reference and the disk as they were: checked before the tool
				Reply.precheck(state, a);
			}
			int snapshots = state.engine().snapshots().size();
			Object r = tool.handler().call(state, a);
			return toolResult(Json.reply(withSnapshotPath(r, snapshots)), false);
		} catch (EngineException e) {
			log("  " + tool.name() + " 오류 " + e.code() + ": " + e.getMessage());
			// "applied" (Reply.finish): the tool's work is done and stays, only its out_json is missing
			String note = Boolean.TRUE.equals(e.details().get("applied")) ? "" : putBack(tool, before);
			return toolResult(Json.reply(errorBody(e.code(), e.getMessage() + note, Json.tree(e.details()))), true);
		} catch (IllegalArgumentException e) {
			log("  " + tool.name() + " 인자 오류: " + e);
			String note = putBack(tool, before);
			return toolResult(Json.reply(errorBody(EngineException.BAD_ARGUMENT, e.getMessage() + note,
					new JsonObject())), true);
		} catch (OutOfMemoryError e) {
			// what the call allocated is unreachable now that it has unwound, so the heap is usable again
			log("  " + tool.name() + " 메모리 부족: " + e.getMessage());
			String note = putBack(tool, before);
			JsonObject d = new JsonObject();
			d.addProperty("exception", e.getClass().getName());
			d.addProperty("max_heap_mb", Runtime.getRuntime().maxMemory() >> 20);
			return toolResult(Json.reply(errorBody(OUT_OF_MEMORY, "메모리가 모자라 이 호출을 멈춤(" + e.getMessage() + "). "
					+ (note.isEmpty() ? "서버와 열린 프로젝트는 호출 전 그대로다" : "서버는 계속 쓸 수 있다" + note), d)), true);
		} catch (Throwable e) {
			rethrowFatal(e);
			log("  " + tool.name() + " 예상 못 한 예외: " + e);
			String note = putBack(tool, before);
			e.printStackTrace(System.err);
			JsonObject d = new JsonObject();
			d.addProperty("exception", e.getClass().getName());
			return toolResult(Json.reply(errorBody(INTERNAL, "도구 처리 중 예상 못 한 오류: " + e + note, d)), true);
		}
	}

	/** A reply of a call that took a snapshot names its file: {@code snapshot_path}, unless the reply has the path already. */
	private Object withSnapshotPath(Object reply, int before) {
		List<Snapshots.SnapshotInfo> l = state.engine().snapshots().list();
		String path = l.size() > before ? l.get(l.size() - 1).path() : null;
		if (path == null) {
			return reply;
		}
		JsonElement t = Json.tree(reply);
		if (t.isJsonObject() && !t.toString().contains(Json.tree(path).toString())) {
			t.getAsJsonObject().addProperty("snapshot_path", path);
		}
		return t;
	}

	/** Calls that failed after they had changed something, which was then put back. */
	int undone;

	/**
	 * An error reply means that nothing happened: whatever the failed tool had already done to the open project, the
	 * compare mapping or the snapshot list is undone. The tools check their arguments first, so this is for the failures
	 * no check can foresee (MML that cannot be generated, a bug). Returns what to add to the message: nothing, or that
	 * the undo failed too.
	 */
	private String putBack(ToolRegistry.Tool tool, BridgeEngine.Checkpoint before) {
		if (before == null) {
			return "";
		}
		try {
			if (state.engine().undo(before)) {
				undone++;
				log("  " + tool.name() + " 실패한 호출이 남긴 변경을 되돌림");
			}
			return "";
		} catch (RuntimeException | OutOfMemoryError e) {
			log("  " + tool.name() + " 실패한 호출의 변경을 되돌리지 못함: " + e);
			return " — 이 호출이 바꾼 것을 되돌리지 못했으니 project_info로 확인하고 snapshot_list의 스냅샷으로 restore할 것(" + e + ")";
		}
	}

	static JsonObject errorBody(String code, String message, JsonElement details) {
		JsonObject o = new JsonObject();
		o.addProperty("error", code);
		o.addProperty("message", message);
		o.add("details", details == null || details.isJsonNull() ? new JsonObject() : details);
		return o;
	}

	static JsonObject toolResult(String text, boolean isError) {
		JsonObject c = new JsonObject();
		c.addProperty("type", "text");
		c.addProperty("text", text);
		JsonArray content = new JsonArray();
		content.add(c);
		JsonObject r = new JsonObject();
		r.add("content", content);
		r.addProperty("isError", isError);
		return r;
	}

	private static void rethrowFatal(Throwable e) {
		if (e instanceof VirtualMachineError && !(e instanceof StackOverflowError)) {
			throw (VirtualMachineError) e;
		}
	}

	private static void log(String msg) {
		System.err.println("[mcp] " + msg);
	}
}
