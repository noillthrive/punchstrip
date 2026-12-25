package mabibridge.mcp;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Comparator;
import java.util.List;
import java.util.Map;
import java.util.function.UnaryOperator;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;

import mabibridge.engine.EngineException;

/**
 * Replies an agent can read: one rule for every tool whose reply grows with the piece (tracks, measures, notes).
 *
 * <ul>
 * <li>Default: a compact reply that keeps what an agent needs to decide the next step (counts, one line per track, the
 * worst measures, the human-readable {@code text}) and stays under about {@value #BUDGET} characters for a 24-track,
 * 160-measure piece.</li>
 * <li>{@code detail: true}: the full structure in the reply (everything the tool knows, as before the compact
 * default).</li>
 * <li>{@code out_json}: the full structure written to a .json file (same path guard as every other output: local drive,
 * never inside a protected folder, FILE_EXISTS unless {@code overwrite}); the reply is the compact one plus
 * {@code out_json} (absolute path) and {@code out_json_bytes}.</li>
 * </ul>
 *
 * Nothing is left out silently: whatever the compact reply drops or shortens is named in {@code omitted} (field → what
 * was left out and how to get it).
 */
final class Reply {

	/** Aim for the default reply, in characters of the text the agent reads. */
	static final int BUDGET = 25_000;
	/** How to get what the compact reply leaves out (said in every {@code omitted} entry). */
	static final String HOW = "detail: true 또는 out_json";

	private Reply() {}

	/** The {@code out_json} parameter of every tool that has one: what goes into the file, what the reply is, the same rules. */
	static JsonObject outJson(String file, String reply) {
		return ToolRegistry.string(file + ". " + reply + ". 쓸 수 없으면 도구를 실행하기 전에 거절: PROTECTED_PATH, FILE_EXISTS(overwrite)");
	}

	/** Said where it matters, for an agent that never saw the instructions: calling again would make the change twice. */
	static final String APPLIED = ". 바꾼 뒤 파일 쓰기만 실패하면 IO_ERROR: 변경은 적용됐으니 다시 부르지 않는다";

	/** Adds {@code detail}, {@code out_json} and (when the tool has none) {@code overwrite} to the schema of a tool that only reads. */
	static ToolRegistry.Props args(ToolRegistry.Props p) {
		return args(p, "");
	}

	/** {@link #args} for a tool that changes the score or the reference. */
	static ToolRegistry.Props changingArgs(ToolRegistry.Props p) {
		return args(p, APPLIED);
	}

	private static ToolRegistry.Props args(ToolRegistry.Props p, String late) {
		p.add("detail", ToolRegistry.bool("true면 전체 구조를 응답에(기본 false = 짧은 응답, 뺀 것은 omitted)"));
		JsonObject out = outJson("전체 구조를 쓸 .json 파일", "응답은 짧은 응답과 쓴 경로");
		out.addProperty("description", out.get("description").getAsString() + late);
		p.add("out_json", out);
		if (!p.has("overwrite")) {
			p.add("overwrite", ToolRegistry.bool("이미 있는 파일을 덮어쓸지(기본 false)"));
		}
		return p;
	}

	/**
	 * Checks {@code out_json} (with {@code overwrite}) before the tool does anything: the server calls this for every tool
	 * whose schema has {@code out_json}, so a refused path (PROTECTED_PATH, NETWORK_PATH, BAD_PATH, FILE_EXISTS) leaves the
	 * score, the reference and the disk exactly as they were. {@link #finish} checks again when it writes.
	 */
	static void precheck(ServerState s, Args a) {
		a.optBool("detail", false); // read again by finish, after the tool's work: a wrong type must stop the call here
		if (a.has("out_json")) {
			String out = a.optString("out_json");
			probeWritable(ScoreTools.jsonOutPath(s, out == null ? "" : out, a.optBool("overwrite", false)));
		}
	}

	/**
	 * Can the file be written at all? The probe does what {@link #finish} will do and undoes it:
	 * it creates the missing folders above the target, creates a temporary file in the target's folder under the same
	 * kind of name {@link #finish} uses ({@link #tempName}), renames it to a name exactly as long as the target's (so a
	 * name too long for the folder is refused here, not after the tool ran) and removes the folders it
	 * created (deepest first). The file is opened with DELETE_ON_CLOSE and renamed while open, so Windows removes it when
	 * it is closed even in a folder where files can be created but not deleted; the rename needs the
	 * same right as the final rename of {@link #finish}, so such a folder is still refused. So it refuses exactly what the
	 * write would fail on: a parent that is a file, a folder where the needed sub-folder or the file cannot be created
	 * (a folder that allows new folders but not new files is fine when the target is in a new sub-folder), a file that
	 * cannot be renamed there, a name too long, an existing target that is not a writable file. Disk full or a file
	 * locked by another program between now and the write are still possible: {@link #finish} then says that the tool's
	 * work was done and only the file is missing. A folder the probe made and could not remove again (another program
	 * put a file in it meanwhile) is left; the write would have made it anyway. If the probe file itself could not be
	 * removed (not seen on Windows), the refusal or the log names it.
	 */
	static void probeWritable(Path path) {
		Path parent = path.getParent();
		Path dir = parent;
		while (dir != null && !Files.exists(dir)) {
			dir = dir.getParent();
		}
		if (dir == null) {
			throw new EngineException(EngineException.BAD_PATH, "out_json을 둘 드라이브가 없음: " + path, Map.of("path", path.toString()));
		}
		if (!Files.isDirectory(dir)) {
			throw new EngineException(EngineException.BAD_PATH, "out_json 경로의 상위가 폴더가 아니라 파일임: " + dir,
					Map.of("path", path.toString(), "not_a_folder", dir.toString()));
		}
		if (Files.exists(path) && (!Files.isRegularFile(path) || !Files.isWritable(path))) {
			throw new EngineException(EngineException.BAD_PATH, "out_json 파일을 덮어쓸 수 없음(읽기 전용이거나 파일이 아님): " + path,
					Map.of("path", path.toString()));
		}
		java.util.ArrayDeque<Path> missing = new java.util.ArrayDeque<>();
		for (Path p = parent; !p.equals(dir); p = p.getParent()) {
			missing.push(p); // top-down order when popped
		}
		java.util.ArrayDeque<Path> made = new java.util.ArrayDeque<>();
		Path failedAt = dir;
		try {
			for (Path p : missing) {
				failedAt = p.getParent();
				try {
					Files.createDirectory(p);
					made.push(p);
				} catch (java.nio.file.FileAlreadyExistsException e) {
					if (!Files.isDirectory(p)) {
						throw e;
					}
				}
			}
			failedAt = parent;
			String left = probeFile(parent, path.getFileName().toString().length());
			if (left != null) {
				throw new EngineException(EngineException.BAD_PATH, "out_json 폴더에서 시험 파일을 지울 수 없음 — 시험 파일이 남았다: " + left,
						Map.of("path", path.toString(), "folder", parent.toString(), "left_behind", left));
			}
		} catch (EngineException e) {
			throw e;
		} catch (IOException | RuntimeException e) {
			throw new EngineException(EngineException.BAD_PATH, "out_json 폴더에 파일을 만들 수 없음(" + e.getMessage() + "): " + failedAt,
					Map.of("path", path.toString(), "folder", String.valueOf(failedAt)));
		} finally {
			for (Path p : made) { // deepest first
				try {
					Files.deleteIfExists(p);
				} catch (IOException | RuntimeException e) {
					// left: see above
				}
			}
		}
	}

	/**
	 * The probe file of {@link #probeWritable}: created under a {@link #tempName} with DELETE_ON_CLOSE, renamed while open
	 * to a name {@code targetLength} characters long (at least as long as the temp name), closed. Returns null when
	 * nothing is left, else the path of the file that could not be removed.
	 *
	 * @throws IOException when the file cannot be created or renamed (the folder is refused)
	 */
	static String probeFile(Path parent, int targetLength) throws IOException {
		String tmp = tempName();
		Path first = parent.resolve(tmp);
		String base = ".out_json-probe-" + tmp.substring(TEMP_PREFIX.length(), tmp.length() - TEMP_SUFFIX.length());
		Path second = parent.resolve(base + "x".repeat(Math.max(0, Math.max(targetLength, tmp.length())
				- base.length() - TEMP_SUFFIX.length())) + TEMP_SUFFIX);
		IOException failed = null;
		try (java.nio.channels.SeekableByteChannel c = Files.newByteChannel(first, java.util.EnumSet.of(
				java.nio.file.StandardOpenOption.CREATE_NEW, java.nio.file.StandardOpenOption.WRITE,
				java.nio.file.StandardOpenOption.DELETE_ON_CLOSE))) {
			Files.move(first, second);
		} catch (java.nio.file.FileAlreadyExistsException e) {
			throw e; // nothing of ours was created
		} catch (IOException e) {
			failed = e;
		}
		// Windows removed the file on close, wherever it was renamed to; elsewhere DELETE_ON_CLOSE follows the old name
		for (Path p : new Path[] { first, second }) {
			try {
				Files.deleteIfExists(p);
			} catch (IOException | RuntimeException e) {
				return p.toString();
			}
		}
		if (failed != null) {
			throw failed;
		}
		return null;
	}

	static final String TEMP_PREFIX = ".out_json-";
	static final String TEMP_SUFFIX = ".tmp";

	/**
	 * The name of the temporary file {@link #finish} writes before renaming it to the target: short and the same length
	 * for every target (without the target's name: with it a long name would pass the probe and
	 * fail in the write).
	 */
	static String tempName() {
		return TEMP_PREFIX + String.format("%016x", java.util.concurrent.ThreadLocalRandom.current().nextLong()) + TEMP_SUFFIX;
	}

	/**
	 * The reply: {@code full} itself with {@code detail: true}; else {@code compact(copy of full)}, after writing
	 * {@code full} to {@code out_json} when given. A failed write removes the folders it created.
	 */
	static JsonObject finish(ServerState s, Args a, JsonObject full, UnaryOperator<JsonObject> compact) {
		String out = a.optString("out_json");
		boolean detail = a.optBool("detail", false);
		Path path = null;
		byte[] bytes = null;
		IOException failed = null;
		if (out != null) {
			path = ScoreTools.jsonOutPath(s, out, a.optBool("overwrite", false));
			bytes = Json.pretty(full).getBytes(StandardCharsets.UTF_8);
			// written to a new temporary file next to the target and renamed at the end: never a half-written out_json
			Path tmp = null;
			java.util.ArrayDeque<Path> made = new java.util.ArrayDeque<>();
			try {
				Path parent = path.getParent();
				java.util.ArrayDeque<Path> missing = new java.util.ArrayDeque<>();
				for (Path p = parent; p != null && !Files.isDirectory(p); p = p.getParent()) {
					missing.push(p); // top-down order when iterated
				}
				for (Path p : missing) {
					try {
						Files.createDirectory(p);
						made.push(p);
					} catch (java.nio.file.FileAlreadyExistsException e) {
						if (!Files.isDirectory(p)) {
							throw e;
						}
					}
				}
				for (int i = 0; tmp == null; i++) {
					try {
						tmp = Files.createFile(parent.resolve(tempName()));
					} catch (java.nio.file.FileAlreadyExistsException e) {
						if (i >= 5) {
							throw e;
						}
					}
				}
				Files.write(tmp, bytes);
				try {
					Files.move(tmp, path, java.nio.file.StandardCopyOption.REPLACE_EXISTING,
							java.nio.file.StandardCopyOption.ATOMIC_MOVE);
				} catch (java.nio.file.AtomicMoveNotSupportedException e) {
					Files.move(tmp, path, java.nio.file.StandardCopyOption.REPLACE_EXISTING);
				}
				tmp = null;
			} catch (IOException e) {
				failed = e;
			} finally {
				if (tmp != null) {
					try {
						Files.deleteIfExists(tmp);
					} catch (IOException e) {
						// a temporary file is left next to the target
					}
				}
				if (failed != null) {
					for (Path p : made) { // deepest first; a folder something else put a file in stays
						try {
							Files.deleteIfExists(p);
						} catch (IOException | RuntimeException e) {
							// left
						}
					}
				}
			}
		}
		JsonObject r = detail ? full : compact.apply(full.deepCopy());
		if (failed != null) {
			// the tool's work is done (a change to the score or the reference stays applied): say so, with the reply
			throw new EngineException(EngineException.IO_ERROR, "out_json 파일을 쓰지 못함(" + failed.getMessage() + "): " + path
					+ " — 도구는 끝까지 실행됐다. 악보나 참조를 바꾸는 도구였다면 그 변경은 적용된 상태다(되돌리려면 snapshot_list와 restore). "
					+ "응답은 details.reply에 있다", Map.of("path", path.toString(), "applied", true, "out_json_written", false, "reply", r));
		}
		if (path != null) {
			r.addProperty("out_json", path.toString());
			r.addProperty("out_json_bytes", bytes.length);
			if (!detail && r.has("omitted")) {
				r.addProperty("omitted_note", "omitted에 적힌 것은 모두 out_json 파일에 있다");
			}
		}
		return r;
	}

	/** Records in {@code o.omitted} that {@code field} was left out or shortened: {@code what} + how to get it. */
	static void omitted(JsonObject o, String field, String what) {
		omittedHow(o, field, what, HOW);
	}

	/** {@link #omitted} with its own way to get the rest (for a count limit, the limit argument). */
	static void omittedHow(JsonObject o, String field, String what, String how) {
		JsonObject om = o.has("omitted") ? o.getAsJsonObject("omitted") : new JsonObject();
		om.addProperty(field, what + " — " + how);
		o.remove("omitted");
		o.add("omitted", om);
	}

	/**
	 * Keeps the first {@code max} elements of {@code o[key]} (an array) and records the rest in {@code omitted}. Returns
	 * the number left out.
	 */
	static int cap(JsonObject o, String key, int max, String order) {
		if (!o.has(key) || !o.get(key).isJsonArray()) {
			return 0;
		}
		JsonArray a = o.getAsJsonArray(key);
		if (a.size() <= max) {
			return 0;
		}
		JsonArray kept = new JsonArray();
		for (int i = 0; i < max; i++) {
			kept.add(a.get(i));
		}
		int left = a.size() - max;
		o.add(key, kept);
		omitted(o, key, a.size() + "개 중 " + (order == null ? "앞 " : order + " ") + max + "개만 보임(" + left + "개 뺌)");
		return left;
	}

	/** Sorted copy of an array of objects. */
	static JsonArray sorted(JsonArray a, Comparator<JsonObject> c) {
		List<JsonObject> l = new java.util.ArrayList<>();
		a.forEach(e -> l.add(e.getAsJsonObject()));
		l.sort(c);
		JsonArray r = new JsonArray();
		l.forEach(r::add);
		return r;
	}

	/** Keeps only {@code keys} (in that order) of every object in {@code o[key]}; says so in omitted. */
	static void keepKeys(JsonObject o, String key, List<String> keys, String what) {
		if (!o.has(key) || !o.get(key).isJsonArray()) {
			return;
		}
		JsonArray out = new JsonArray();
		for (JsonElement e : o.getAsJsonArray(key)) {
			out.add(e.isJsonObject() ? pick(e.getAsJsonObject(), keys) : e);
		}
		o.add(key, out);
		omitted(o, key + "[]", what);
	}

	/** A new object with only {@code keys} of {@code src} (missing keys skipped). */
	static JsonObject pick(JsonObject src, List<String> keys) {
		JsonObject r = new JsonObject();
		for (String k : keys) {
			if (src.has(k)) {
				r.add(k, src.get(k));
			}
		}
		return r;
	}

	/** Moves {@code key} to the end of {@code o} (so the omitted note and the text come last). */
	static void toEnd(JsonObject o, String key) {
		if (o.has(key)) {
			JsonElement v = o.remove(key);
			o.add(key, v);
		}
	}

	/** At most {@code max} characters of {@code t}, with … when it was longer. */
	static String clip(String t, int max) {
		return t.length() <= max ? t : t.substring(0, max) + "…";
	}

	/** Number of an int-valued member, 0 when missing or not a number. */
	static int num(JsonObject o, String k) {
		JsonElement e = o == null ? null : o.get(k);
		return e != null && e.isJsonPrimitive() && e.getAsJsonPrimitive().isNumber() ? e.getAsInt() : 0;
	}
}
