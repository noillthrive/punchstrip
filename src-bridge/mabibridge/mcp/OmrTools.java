package mabibridge.mcp;

import static mabibridge.mcp.ToolRegistry.array;
import static mabibridge.mcp.ToolRegistry.bool;
import static mabibridge.mcp.ToolRegistry.integer;
import static mabibridge.mcp.ToolRegistry.props;
import static mabibridge.mcp.ToolRegistry.string;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.time.LocalDateTime;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;

import mabibridge.engine.EngineException;
import mabibridge.musicxml.MusicXmlReader;
import mabibridge.musicxml.OmrLog;
import mabibridge.musicxml.OmrResolution;
import mabibridge.musicxml.OmrRunner;

/** omr_pdf: sheet music PDF (or page images) to MusicXML with a user-installed Audiveris. */
final class OmrTools {

	private OmrTools() {}

	/**
	 * Tests only: a command prefix that runs a Java stand-in instead of the Audiveris launcher. Guarded: package-private,
	 * set and cleared only by test code in the same JVM (no production source assigns it — {@code OmrToolsTest} scans the
	 * sources); no tool argument, environment variable or system property reaches it; {@code OmrRunner.run} accepts a
	 * prefix only when it starts this JVM's own {@code java}, and the launcher path must still pass the Audiveris
	 * installation check. null in normal use.
	 */
	static volatile List<String> testLauncherPrefix;

	static final String DESCRIPTION = "악보 PDF나 쪽 그림(.png·.jpg·.tif)을 사용자가 설치한 Audiveris(악보 인식)로 MusicXML(.mxl)로 바꾼다. 쪽마다 10~30초, TAB 쪽은 더 "
			+ "걸린다. 열린 악보와 참조는 그대로고, 파일은 출력 폴더(out_dir, 생략 = <출력 폴더>/omr/<이름>-<시각>) 안에만 쓴다. Audiveris 위치는 서버 환경 변수 "
			+ "AUDIVERIS_APP이나 기본 설치 폴더로만 정한다. 거절: Audiveris가 없으면 AUDIVERIS_NOT_FOUND(설치 안내), 네트워크 경로 "
			+ "NETWORK_PATH, 콘솔 코드 페이지에 없는 글자가 든 out_dir는 BAD_PATH, 보호 폴더 PROTECTED_PATH, 비어 있지 않은 폴더 "
			+ "FILE_EXISTS(overwrite: true), 취소된 호출 CANCELLED. PDF는 300DPI로 그리고, 그림이 너무 크거나 오선이 너무 작아 쪽이 빠지면 맞는 "
			+ "해상도로 최대 2번 다시 돌린다(options에 ImageLoading.pdfResolution을 주면 그 값만). 빔을 못 읽은 흔적이 있거나 길이가 안 맞는 마디가 많으면 한 "
			+ "번 더 돌려 나은 쪽을 고른다(beam_retry). 응답: status(ok·nothing_usable·failed), musicxml(고른 결과의 경로), "
			+ "resolution과 cause(왜 그렇게 됐나; resolution.pages_disagree면 sheets로 나눠 돌린다), warnings(음자리표를 못 읽은 쪽·보표 "
			+ "등), next(이어서 부를 reference_load의 인자), leftover_homes(끊긴 실행이 남긴 폴더, 사용자가 지워도 된다). TAB과 타악기 보표는 읽지 "
			+ "못한다(cause tab_or_percussion): 같은 곡의 MIDI나 MusicXML을 구한다. 잰 정확도(깨끗한 피아노 PDF 한 곡)는 F1 0.925, 바로잡기 목록을 "
			+ "더하면 0.986. 스캔본은 재지 않았다.";

	static void register(ToolRegistry r) {
		r.add("omr_pdf", DESCRIPTION,
				props()
						.add("pdf", string("악보 PDF(또는 .png·.jpg·.tif) 경로. 읽기만 한다"))
						.add("out_dir", string("출력 폴더(절대 경로를 권함). 생략 = <출력 폴더>/omr/<이름>-<시각>"))
						.add("overwrite", bool("out_dir가 비어 있지 않아도 쓸지(기본 false = FILE_EXISTS). true면 같은 이름의 결과"
								+ "(<입력 이름>.mxl·.omr·로그)는 Audiveris가 새로 쓰고, 다른 파일은 지우지 않고 그대로 둔다. 응답은 이번 "
								+ "실행이 쓴 파일만 가리킨다"))
						.add("beam_retry", bool("얇은 빔 의심이면 beamMinFraction=0.15로 다시 돌릴지(기본 true)"))
						.add("options", array("Audiveris -option 값들(\"key=value\", 32개까지, 예 " + OmrRunner.BEAM_OPTION + "). "
								+ OmrRunner.OPTION_RULE + ". 어기면 몇 번째 항목인지 적어 BAD_ARGUMENT",
								ToolRegistry.typed("string", "key=value")))
						.add("sheets", string("돌릴 쪽(예 \"1-3 5\"). 생략 = 모두"))
						.add("timeout_seconds", integer("한 번 돌리는 시간 한도(초, 기본 1800)", 60, 7200))
						.object("pdf"),
				OmrTools::run);
	}

	private static Object run(ServerState s, Args a) {
		Path pdf = ProjectTools.path(s, a.reqString("pdf"), "pdf");
		if (!Files.isRegularFile(pdf)) {
			throw new EngineException(EngineException.FILE_NOT_FOUND, "악보 파일이 없음: " + pdf, Map.of("path", pdf.toString()));
		}
		String ext = ext(pdf);
		if (!List.of("pdf", "png", "jpg", "jpeg", "tif", "tiff").contains(ext)) {
			throw Args.bad("pdf는 .pdf·.png·.jpg·.tif 파일", "path", pdf.toString());
		}
		List<String> options = new ArrayList<>();
		if (a.has("options")) {
			for (JsonElement e : a.reqArray("options")) {
				options.add(e.isJsonPrimitive() ? e.getAsString() : String.valueOf(e));
			}
			OmrRunner.checkOptions(options);
		}
		List<String> sheets = new ArrayList<>();
		if (a.has("sheets")) {
			String sh = a.optString("sheets").trim();
			if (!sh.matches("\\d+(-\\d+)?(\\s+\\d+(-\\d+)?)*")) {
				throw Args.bad("sheets는 \"1-3 5\"처럼 쪽 번호와 범위", "sheets", sh);
			}
			sheets.addAll(List.of(sh.split("\\s+")));
			for (String r : sheets) {
				String[] ab = r.split("-");
				int from = Integer.parseInt(ab[0]);
				int to = ab.length > 1 ? Integer.parseInt(ab[1]) : from;
				if (from < 1 || to < from) {
					throw Args.bad("sheets의 쪽 번호는 1부터, 범위는 작은 수-큰 수: " + r, "sheets", sh);
				}
			}
		}
		int timeout = a.optInt("timeout_seconds", 1800);
		if (timeout < 60 || timeout > 7200) {
			throw Args.bad("timeout_seconds는 60~7200", "timeout_seconds", timeout);
		}
		Path exe = OmrRunner.find(s.environment());
		Path outDir = outDir(s, a, pdf);
		Character bad = OmrRunner.outsideCodePage(outDir.toString());
		if (bad != null) {
			throw new EngineException(EngineException.BAD_PATH, "out_dir에 이 PC의 콘솔 코드 페이지로 전할 수 없는 글자 '" + bad + "'(U+"
					+ String.format(Locale.ROOT, "%04X", (int) bad) + ")가 있음 — Audiveris는 그 글자를 '?'로 받아 실패한다. 영문·숫자로 된 "
					+ "out_dir를 줄 것", Map.of("path", outDir.toString()));
		}
		// Audiveris reads its settings (logging configuration included) and JavaCPP's native libraries from this folder
		// and runs in it: it must be new, never one that was already there (out_dir with overwrite: true can name a
		// folder somebody else filled). It gets a new random name for each call (created atomically, so it cannot be a
		// folder or link that was there before), and is removed at the end (0.8.0). A home left by a call that was cut
		// off (server killed) therefore never blocks the next call into the same out_dir; it is reported, not read.
		Path home = newHome(outDir);
		List<String> leftovers = otherHomes(outDir, home);
		Object r;
		try {
			// Audiveris reads a private copy under a fixed ASCII name: nothing of the user's file name reaches its
			// command line or its log; the results are renamed back to an ASCII form of the user's file name
			Path input = OmrRunner.inputCopy(pdf, home, ext);
			String resultStem = safeStem(pdf);
			r = runAll(s, a, pdf, ext, options, sheets, timeout, exe, outDir, home, input, resultStem);
		} finally {
			OmrRunner.deleteHome(home);
		}
		if (!leftovers.isEmpty() && r instanceof JsonObject o) {
			JsonArray l = new JsonArray();
			leftovers.forEach(l::add);
			o.add("leftover_homes", l);
			o.addProperty("leftover_homes_note", "out_dir에 이전 실행의 " + HOME_DIR + "* 폴더가 남아 있다(끊긴 실행이 남긴 것). 이 호출은 "
					+ "읽지도 지우지도 않았다 — 사용자가 지워도 된다");
		}
		return r;
	}

	/** Prefix of Audiveris's settings, temporary files and native libraries for one call, inside the output folder. */
	static final String HOME_DIR = "_audiveris_home";

	/** A new, empty home folder with a random name, created atomically (never one that was already there). */
	static Path newHome(Path outDir) {
		java.security.SecureRandom rnd = new java.security.SecureRandom();
		IOException last = null;
		for (int i = 0; i < 8; i++) {
			byte[] b = new byte[6];
			rnd.nextBytes(b);
			StringBuilder n = new StringBuilder(HOME_DIR).append('-');
			for (byte x : b) {
				n.append(String.format(Locale.ROOT, "%02x", x));
			}
			Path home = outDir.resolve(n.toString());
			try {
				Files.createDirectories(outDir);
				return Files.createDirectory(home);
			} catch (java.nio.file.FileAlreadyExistsException e) {
				last = e;
			} catch (IOException e) {
				throw new EngineException(EngineException.IO_ERROR, "출력 폴더에 작업 폴더를 만들지 못함: " + e.getMessage(),
						Map.of("path", outDir.toString()));
			}
		}
		throw new EngineException(EngineException.IO_ERROR, "출력 폴더에 새 작업 폴더를 만들지 못함: " + last, Map.of("path", outDir.toString()));
	}

	/** Names of other home folders in {@code outDir} (left by an earlier call that was cut off, or put there by someone). */
	static List<String> otherHomes(Path outDir, Path mine) {
		List<String> l = new ArrayList<>();
		try (var st = Files.list(outDir)) {
			for (Path p : (Iterable<Path>) st::iterator) {
				String n = String.valueOf(p.getFileName());
				if (n.startsWith(HOME_DIR) && !p.equals(mine)) {
					l.add(n);
				}
			}
		} catch (IOException e) {
			// nothing to report
		}
		java.util.Collections.sort(l);
		return l;
	}

	/** ASCII form of the input's file name without extension (letters, digits, . _ -; at most 40), else "score". */
	static String safeStem(Path pdf) {
		String stem = pdf.getFileName().toString();
		int dot = stem.lastIndexOf('.');
		stem = (dot > 0 ? stem.substring(0, dot) : stem).replaceAll("[^A-Za-z0-9._-]+", "_").replaceAll("^[_.]+|[_.]+$", "");
		if (stem.length() > 40) {
			stem = stem.substring(0, 40);
		}
		return stem.isEmpty() ? OmrRunner.INPUT_STEM : stem;
	}

	private static Object runAll(ServerState s, Args a, Path pdf, String ext, List<String> options, List<String> sheets,
			int timeout, Path exe, Path outDir, Path home, Path input, String resultStem) {
		long t0 = System.nanoTime();
		List<OmrRunner.Run> runs = new ArrayList<>();
		List<JsonObject> summaries = new ArrayList<>();
		boolean isPdf = "pdf".equals(ext);
		boolean callerDpi = OmrResolution.callerSetsDpi(options);
		Long callerDpiValue = OmrResolution.optionValue(options, OmrResolution.DPI_KEY);
		int dpi0 = callerDpiValue != null && callerDpiValue > 0 ? (int) Math.min(callerDpiValue, 100_000) : OmrResolution.DEFAULT_DPI;
		String src0 = !isPdf ? "image" : callerDpi ? "caller" : "default";
		OmrRunner.Run first = OmrRunner.run(testLauncherPrefix, exe, input, outDir, home, options, sheets, Duration.ofSeconds(timeout),
				"default", resultStem);
		runs.add(first);
		List<Integer> dpis = new ArrayList<>();
		dpis.add(isPdf ? dpi0 : null);
		List<String> missing = missingSheets(sheets, first.parsed().pages);
		if (!missing.isEmpty() && missing.size() == sheets.size() && first.mxl().isEmpty()) {
			Map<String, Object> d = new LinkedHashMap<>();
			d.put("sheets", String.join(" ", sheets));
			d.put("pages", first.parsed().pages);
			d.put("out_dir", outDir.toString());
			throw new EngineException(EngineException.BAD_ARGUMENT, "그런 쪽이 없음: " + String.join(" ", missing) + " (이 파일은 "
					+ first.parsed().pages + "쪽)", d);
		}
		summaries.add(summarize(first, isPdf ? dpi0 : null, src0, !isPdf ? "그림 파일은 제 해상도 그대로"
				: callerDpi ? "options의 pdfResolution" : "Audiveris 기본값"));

		// resolution: pages Audiveris removed because the rendered image was too large or its staff spacing too small or
		// too large are run again at a resolution computed from the log (one resolution for the whole run)
		Map<Integer, OmrResolution.Page> known = new java.util.TreeMap<>();
		OmrResolution.learn(known, first.parsed(), isPdf ? dpi0 : 0);
		long limit = OmrResolution.pixelLimit(first.parsed(), options);
		OmrResolution.Plan plan = null;
		String stopped = null;
		long budget = 2L * timeout * 1_000_000_000L;
		if (isPdf && !first.parsed().drops.isEmpty()) {
			plan = OmrResolution.plan(known, limit);
			if (callerDpi) {
				stopped = "options에 pdfResolution이 있어 자동으로 바꾸지 않음";
			} else {
				OmrRunner.Run cur = first;
				for (int k = 0; k < MAX_RESOLUTION_RETRIES && !cur.parsed().drops.isEmpty(); k++) {
					limit = Math.max(1, OmrResolution.pixelLimit(cur.parsed(), options));
					plan = OmrResolution.plan(known, limit);
					if (plan.dpi() == null) {
						stopped = plan.why();
						break;
					}
					if (dpis.contains(plan.dpi())) {
						stopped = plan.dpi() + "DPI는 이미 돌림 — 더 나은 해상도가 없음";
						break;
					}
					if (System.nanoTime() - t0 > budget) {
						stopped = "시간 예산(timeout_seconds의 2배)을 넘어 다시 돌리지 않음";
						break;
					}
					List<String> o = new ArrayList<>(options);
					o.add(OmrResolution.DPI_KEY + "=" + plan.dpi());
					String label = "dpi" + plan.dpi();
					OmrRunner.Run r = OmrRunner.run(testLauncherPrefix, exe, input, outDir.resolve(label), home, o, sheets,
							Duration.ofSeconds(timeout), label, resultStem);
					runs.add(r);
					dpis.add(plan.dpi());
					summaries.add(summarize(r, plan.dpi(), "auto", plan.why()));
					OmrResolution.learn(known, r.parsed(), plan.dpi());
					cur = r;
				}
				if (stopped == null && !cur.parsed().drops.isEmpty()) {
					stopped = "해상도를 바꿔 " + MAX_RESOLUTION_RETRIES + "번까지 다시 돌림(한도)";
				}
			}
		}
		int bestRes = 0;
		for (int i = 1; i < summaries.size(); i++) {
			if (better(summaries.get(i), summaries.get(bestRes))) {
				bestRes = i;
			}
		}
		OmrRunner.Run base = runs.get(bestRes);
		JsonObject s1 = summaries.get(bestRes);
		boolean beamWarn = !base.parsed().beamGuessPages.isEmpty();
		int withNotes = s1.has("measures_with_notes") ? s1.get("measures_with_notes").getAsInt() : 0;
		int flags = s1.has("duration_flags") ? s1.get("duration_flags").getAsInt() : 0;
		boolean manyFlags = withNotes > 0 && flags > 0.10 * withNotes;
		boolean retry = a.optBool("beam_retry", true) && (beamWarn || manyFlags)
				&& options.stream().noneMatch(o -> o.contains("beamMinFraction"));
		if (retry && System.nanoTime() - t0 > budget + 1_000_000_000L * timeout) {
			retry = false;
			s1.addProperty("beam_retry_skipped", "시간 예산을 넘어 빔 재실행을 하지 않음");
		}
		if (retry) {
			List<String> o2 = new ArrayList<>(base.options());
			o2.add(OmrRunner.BEAM_OPTION);
			String label = bestRes == 0 ? "beam015" : base.label() + "-beam015";
			OmrRunner.Run second = OmrRunner.run(testLauncherPrefix, exe, input, outDir.resolve(label), home, o2, sheets,
					Duration.ofSeconds(timeout), label, resultStem);
			runs.add(second);
			dpis.add(dpis.get(bestRes));
			summaries.add(summarize(second, dpis.get(bestRes), s1.has("dpi_source") ? s1.get("dpi_source").getAsString() : null,
					"빔 경고(" + (beamWarn ? "No reliable beam height" : "길이가 맞지 않는 마디 10% 넘음") + ") — "
							+ OmrRunner.BEAM_OPTION.substring("org.audiveris.omr.sheet.ScaleBuilder.".length())));
		}
		int best = 0;
		for (int i = 1; i < summaries.size(); i++) {
			if (better(summaries.get(i), summaries.get(best))) {
				best = i;
			}
		}
		OmrRunner.Run chosen = runs.get(best);
		JsonObject chosenSum = summaries.get(best);
		boolean usable = chosenSum.get("usable").getAsBoolean();
		boolean exported = !chosen.mxl().isEmpty();
		JsonObject out = new JsonObject();
		out.addProperty("status", usable ? "ok" : exported ? "nothing_usable" : "failed");
		out.addProperty("pdf", pdf.toString());
		out.addProperty("audiveris", exe.toString());
		out.addProperty("out_dir", outDir.toString());
		JsonArray mx = new JsonArray();
		chosen.mxl().forEach(p -> mx.add(p.toString()));
		out.add("musicxml", mx);
		out.addProperty("chosen", chosen.label());
		out.addProperty("omr_log", String.valueOf(chosen.log()));
		JsonArray rs = new JsonArray();
		summaries.forEach(rs::add);
		out.add("runs", rs);
		out.add("warnings", warnings(chosen.parsed()));
		JsonObject res = resolutionReport(isPdf, callerDpi, dpis.get(best), chosen, chosenSum, runs, dpis, known, limit, plan,
				stopped);
		out.add("resolution", res);
		String cause = cause(chosen, chosenSum, runs, summaries);
		if (cause != null) {
			out.addProperty("cause", cause);
		}
		if (!missing.isEmpty()) {
			JsonArray sm = new JsonArray();
			missing.forEach(sm::add);
			out.add("sheets_missing", sm);
		}
		out.addProperty("log_parsed", chosen.parsed().parsed);
		if (!chosen.parsed().parsed) {
			out.addProperty("log_note", "Audiveris 로그를 쪽마다 나누지 못함: " + chosen.parsed().note
					+ " — warnings와 page_seconds가 비어 있어도 '없음'이 아니라 '모름'");
		}
		JsonObject ps = new JsonObject();
		chosen.parsed().pageSeconds.forEach((k, v) -> ps.addProperty(String.valueOf(k), v));
		out.add("page_seconds", ps);
		out.addProperty("total_seconds", Math.round((System.nanoTime() - t0) / 1e7) / 100.0);
		if (usable) {
			JsonObject next = new JsonObject();
			next.addProperty("path", chosen.mxl().get(0).toString());
			if (chosen.log() != null && chosen.log().getFileName().toString().endsWith(".log")
					&& !chosen.log().getFileName().toString().equals("stdout.log")) {
				next.addProperty("omr_log", chosen.log().toString());
			}
			out.add("next", next);
			out.addProperty("note", "reference_load에 next를 주면 Audiveris 로그(옆의 .log)도 함께 읽는다. 응답의 suspicious 마디와 "
					+ "음자리표·8va 선은 악보 그림에서 확인해 manifest로 바로잡는다");
		} else {
			out.addProperty("reason", chosenSum.has("reason") ? chosenSum.get("reason").getAsString() : "Audiveris가 MusicXML을 내지 못함");
			out.addProperty("note", causeNote(cause, res));
		}
		return out;
	}

	/** Pages listed per list in the reply (resolution.pages, runs[].pages_dropped); the rest is counted in omitted. */
	static final int MAX_PAGES_LISTED = 30;

	/** Re-runs at a computed resolution after Audiveris removed pages for resolution reasons (count bound). */
	static final int MAX_RESOLUTION_RETRIES = 2;

	/** Failure causes (field {@code cause}; also set when status is ok but pages were removed). */
	static final String CAUSE_RESOLUTION = "resolution_unworkable";
	static final String CAUSE_PAGES_DROPPED = "pages_dropped";
	static final String CAUSE_TAB = "tab_or_percussion";
	static final String CAUSE_NO_STAFF = "no_staff_lines";
	static final String CAUSE_TIMED_OUT = "timed_out";
	static final String CAUSE_EXPORT = "export_failed";
	static final String CAUSE_NO_PAGES = "no_pages";
	static final String CAUSE_UNREADABLE = "input_unreadable";
	static final String CAUSE_NO_NOTES = "no_notes";

	/**
	 * The true cause of the result, from every run (not only the chosen one): null when the chosen run has notes and no
	 * page was removed. When no run has notes: a run that read the staves and found only TAB or percussion staves says
	 * tab_or_percussion, even if another run lost pages to the resolution; a run stopped by the time limit says
	 * timed_out (the resolution was workable, the time was not); else the chosen run's own cause.
	 */
	static String cause(OmrRunner.Run chosen, JsonObject chosenSum, List<OmrRunner.Run> runs, List<JsonObject> sums) {
		if (chosenSum.get("usable").getAsBoolean()) {
			return cause(chosen, chosenSum);
		}
		for (int i = 0; i < runs.size(); i++) {
			OmrRunner.Run r = runs.get(i);
			if (!r.timedOut() && r.parsed().drops.isEmpty() && CAUSE_TAB.equals(cause(r, sums.get(i)))) {
				return CAUSE_TAB;
			}
		}
		for (OmrRunner.Run r : runs) {
			if (r.timedOut()) {
				return CAUSE_TIMED_OUT;
			}
		}
		return cause(chosen, chosenSum);
	}

	/** The true cause of one run's result: null when it has notes and no page was removed. */
	static String cause(OmrRunner.Run r, JsonObject sum) {
		boolean usable = sum.get("usable").getAsBoolean();
		boolean dropped = !r.parsed().drops.isEmpty();
		if (usable) {
			return dropped ? CAUSE_PAGES_DROPPED : null;
		}
		if (r.timedOut()) {
			return CAUSE_TIMED_OUT;
		}
		if (dropped) {
			return CAUSE_RESOLUTION;
		}
		if (r.mxl().isEmpty() && r.parsed().pages != null && r.parsed().pages == 0) {
			return CAUSE_NO_PAGES;
		}
		if (r.mxl().isEmpty() && r.parsed().errors.stream().anyMatch(e -> e.contains("Error opening pdf")
				|| e.contains("Cannot find a loader") || e.contains("Error loading image"))) {
			return CAUSE_UNREADABLE;
		}
		if (!r.mxl().isEmpty() && (!r.parsed().clefMisses.isEmpty() || Reply.num(sum, "tab_or_percussion_staves") > 0)) {
			return CAUSE_TAB;
		}
		if (r.parsed().errors.stream().anyMatch(e -> e.contains("No regularly spaced lines"))) {
			return CAUSE_NO_STAFF;
		}
		if (r.mxl().isEmpty()) {
			return CAUSE_EXPORT;
		}
		return CAUSE_NO_NOTES;
	}

	/** What to do next, in words, for each cause. */
	static String causeNote(String cause, JsonObject res) {
		if (cause == null) {
			cause = CAUSE_NO_NOTES;
		}
		switch (cause) {
		case CAUSE_RESOLUTION:
			if (res.has("dpi_cap_reached")) {
				return "쪽 그림의 해상도를 Audiveris가 받아들이는 범위로 맞추지 못해 쪽이 빠짐: 이 도구가 쓰는 가장 높은 해상도("
						+ OmrResolution.MAX_DPI + "DPI)로도 오선 간격이 모자란다(쪽 그림이 아주 작거나 오선이 아주 촘촘함). 픽셀 한도를 올려도 "
						+ "소용없다 — 더 큰 원본(스캔 300DPI 이상)을 구하거나, 쪽을 크게 키운 그림(PNG)으로 줄 것. 악보 내용의 문제는 아니다";
			}
			return "쪽 그림의 해상도를 Audiveris가 받아들이는 범위로 맞추지 못해 쪽이 빠짐(resolution 참고: 쪽마다 픽셀 수와 오선 간격). "
					+ (res.has("pages_disagree") ? "쪽마다 맞는 해상도가 달라 한 번에 모든 쪽을 맞출 수 없다 — sheets로 쪽을 나눠 따로 돌릴 것"
							+ "(예: unworkable_pages의 쪽만 sheets \"2\", 나머지를 다른 out_dir로). 그러면 쪽마다 해상도를 다시 고른다. " : "")
					+ (res.has("suggested_dpi") ? "options에 " + OmrResolution.DPI_KEY + "=" + res.get("suggested_dpi").getAsInt()
							+ "을 주어 다시 돌리거나, " : "")
					+ "픽셀 한도 " + OmrResolution.PIXEL_KEY + "를 options로 올릴 수 있다(메모리와 시간이 픽셀 수에 비례해 는다 — "
					+ "-Xmx가 작은 Audiveris는 멈출 수 있음). 악보 내용의 문제는 아니다";
		case CAUSE_NO_PAGES:
			return "PDF에 쪽이 하나도 없다(Audiveris가 0쪽으로 읽음) — 파일이 비었거나 덜 받아졌다. 원본 PDF를 다시 받을 것";
		case CAUSE_UNREADABLE:
			return "Audiveris가 파일을 열거나 쪽 그림을 불러오지 못함(omr_log의 'Error opening pdf'·'Error loading image') — 파일이 "
					+ "손상됐거나, 암호가 걸렸거나, 쪽이 너무 크다. PDF 보기 프로그램에서 열리는지 확인하고, 열리면 'PDF로 인쇄'로 다시 저장하거나 "
					+ "쪽을 300DPI 안팎의 PNG로 내보내 그 그림을 줄 것";
		case CAUSE_TAB:
			return "쓸 수 있는 음이 없음 — 읽은 보표가 타악기 보표이거나 머리 음자리표를 읽지 못한 보표(TAB 등)뿐이다. TAB(줄 악보)·타악기 보표·손글씨는 지원하지 않는다 — 같은 "
					+ "곡의 MIDI·Guitar Pro·MusicXML을 구할 것";
		case CAUSE_NO_STAFF:
			return "오선을 찾지 못함 — 악보가 아닌 쪽이거나 스캔이 흐리거나 기울었을 수 있다. 쪽 그림을 확인할 것";
		case CAUSE_TIMED_OUT:
			return "시간 한도(timeout_seconds)를 넘어 멈춤" + (res.has("timed_out_dpi") ? "(" + res.get("timed_out_dpi").getAsInt()
					+ "DPI로 돌리던 중 — 해상도는 맞음, 오래 걸릴 뿐)" : "") + " — timeout_seconds를 늘리거나 sheets로 쪽을 나눠 돌릴 것";
		case CAUSE_EXPORT:
			return "Audiveris가 MusicXML을 내보내지 못함 — omr_log(Audiveris 로그)의 ERROR·WARN 줄을 볼 것";
		default:
			return "음표가 하나도 읽히지 않음 — omr_log(Audiveris 로그)를 볼 것. TAB·타악기 보표만 있는 악보라면 같은 곡의 MIDI·Guitar "
					+ "Pro·MusicXML을 구할 것";
		}
	}

	/**
	 * The {@code resolution} object of the reply: resolution used and where it came from, what each run showed, pages
	 * removed for resolution reasons, and (when the caller fixed the resolution or no workable one exists) a suggestion.
	 */
	static JsonObject resolutionReport(boolean isPdf, boolean callerDpi, Integer used, OmrRunner.Run chosen, JsonObject chosenSum,
			List<OmrRunner.Run> runs, List<Integer> dpis, Map<Integer, OmrResolution.Page> known, long limit, OmrResolution.Plan plan,
			String stopped) {
		JsonObject o = new JsonObject();
		if (!isPdf) {
			o.addProperty("applies", false);
			o.addProperty("note", "그림 파일(.png·.jpg·.tif)은 해상도를 바꿀 수 없다 — 빠진 쪽이 있으면 300DPI 안팎으로 다시 스캔하거나 그림 크기를 줄일 것");
		} else {
			o.addProperty("dpi", used);
			o.addProperty("source", chosenSum.has("dpi_source") ? chosenSum.get("dpi_source").getAsString() : "default");
			o.addProperty("scope", "한 번 돌릴 때 모든 쪽에 같은 해상도(쪽 크기가 달라도 알려진 모든 쪽에 맞는 값을 고른다)");
		}
		o.addProperty("pixel_limit", limit);
		JsonArray tried = new JsonArray();
		for (int i = 0; i < runs.size(); i++) {
			OmrRunner.Run r = runs.get(i);
			JsonObject t = new JsonObject();
			t.addProperty("label", r.label());
			if (dpis.get(i) != null) {
				t.addProperty("dpi", dpis.get(i));
			}
			t.addProperty("pages_dropped", r.parsed().drops.size());
			if (r.timedOut()) {
				t.addProperty("timed_out", true);
				if (dpis.get(i) != null) {
					o.addProperty("timed_out_dpi", dpis.get(i));
				}
			}
			tried.add(t);
		}
		o.add("runs", tried);
		JsonArray pages = new JsonArray();
		java.util.Set<Integer> report = new java.util.TreeSet<>();
		for (OmrRunner.Run r : runs) {
			report.addAll(r.parsed().drops.keySet());
		}
		for (int p : report) {
			OmrResolution.Page k = known.get(p);
			JsonObject e = new JsonObject();
			e.addProperty("page", p);
			for (int i = 0; i < runs.size(); i++) {
				OmrLog.Drop d = runs.get(i).parsed().drops.get(p);
				if (d != null && i == 0) {
					e.addProperty("first_cause", d.cause());
					e.addProperty("first_value", d.value());
				}
			}
			if (used != null && k != null) {
				Integer il = OmrResolution.interlineAt(k, used);
				Long px = OmrResolution.pixelsAt(k, used);
				if (il != null) {
					e.addProperty("interline_px", il);
				}
				if (px != null) {
					e.addProperty("pixels", px);
				}
			}
			OmrLog.Drop d = chosen.parsed().drops.get(p);
			e.addProperty("dropped_in_chosen", d != null);
			if (d != null) {
				e.addProperty("cause", d.cause());
			}
			pages.add(e);
		}
		if (pages.size() > 0) {
			o.add("pages", pages);
			Reply.cap(o, "pages", MAX_PAGES_LISTED, "앞");
		}
		if (plan != null) {
			o.addProperty("plan", plan.why());
			if (!plan.unworkable().isEmpty()) {
				JsonArray u = new JsonArray();
				plan.unworkable().forEach(u::add);
				o.add("unworkable_pages", u);
			}
			if (plan.pagesDisagree()) {
				o.addProperty("pages_disagree", true);
			}
			if (plan.capReached()) {
				o.addProperty("dpi_cap_reached", true);
			}
			if (plan.dpi() != null && !chosen.parsed().drops.isEmpty() && (callerDpi || !dpis.contains(plan.dpi()))) {
				o.addProperty("suggested_dpi", plan.dpi());
			}
		}
		if (stopped != null) {
			o.addProperty("stopped", stopped);
		}
		return o;
	}

	/** Requested sheets (or ranges) beyond the page count of the book; empty when the count is unknown. */
	static List<String> missingSheets(List<String> sheets, Integer pages) {
		List<String> l = new ArrayList<>();
		if (pages == null) {
			return l;
		}
		for (String r : sheets) {
			String[] ab = r.split("-");
			if (Integer.parseInt(ab[0]) > pages) {
				l.add(r);
			}
		}
		return l;
	}

	/**
	 * More notes wins. When neither has notes, the run that went furthest: fewer pages removed for resolution, then one
	 * that exported MusicXML, then one stopped by the time limit (it was still reading) over one that ended early. Then
	 * fewer duration flags.
	 */
	static boolean better(JsonObject a, JsonObject b) {
		int na = a.has("notes") ? a.get("notes").getAsInt() : 0;
		int nb = b.has("notes") ? b.get("notes").getAsInt() : 0;
		if (na != nb) {
			return na > nb;
		}
		if (na == 0) {
			int da = Reply.num(a, "pages_dropped_count");
			int db = Reply.num(b, "pages_dropped_count");
			if (da != db) {
				return da < db;
			}
			boolean ea = a.has("mxl") && a.getAsJsonArray("mxl").size() > 0;
			boolean eb = b.has("mxl") && b.getAsJsonArray("mxl").size() > 0;
			if (ea != eb) {
				return ea;
			}
			boolean ta = a.has("timed_out") && a.get("timed_out").getAsBoolean();
			boolean tb = b.has("timed_out") && b.get("timed_out").getAsBoolean();
			if (ta != tb) {
				return ta;
			}
		}
		int fa = a.has("duration_flags") ? a.get("duration_flags").getAsInt() : Integer.MAX_VALUE;
		int fb = b.has("duration_flags") ? b.get("duration_flags").getAsInt() : Integer.MAX_VALUE;
		return fa < fb;
	}

	/** Loads each MusicXML output with the OMR rules (and the run's log) and counts what came out. */
	static JsonObject summarize(OmrRunner.Run r) {
		return summarize(r, null, null, null);
	}

	/**
	 * {@link #summarize(OmrRunner.Run)} with the PDF resolution of the run ({@code dpi}, null for an image input), where
	 * it came from ({@code source}: default, caller, auto, image) and why it was chosen.
	 */
	static JsonObject summarize(OmrRunner.Run r, Integer dpi, String source, String why) {
		JsonObject o = new JsonObject();
		o.addProperty("label", r.label());
		JsonArray op = new JsonArray();
		r.options().forEach(op::add);
		o.add("options", op);
		if (dpi != null) {
			o.addProperty("dpi", dpi);
		}
		if (source != null) {
			o.addProperty("dpi_source", source);
		}
		if (why != null) {
			o.addProperty("why", why);
		}
		o.addProperty("exit_code", r.exitCode());
		o.addProperty("timed_out", r.timedOut());
		o.addProperty("seconds", r.seconds());
		JsonArray mx = new JsonArray();
		r.mxl().forEach(p -> mx.add(p.toString()));
		o.add("mxl", mx);
		List<String> reasons = new ArrayList<>();
		if (r.timedOut()) {
			reasons.add("시간 한도를 넘어 멈춤");
		}
		if (r.parsed().exportError || r.mxl().isEmpty()) {
			reasons.add("Audiveris가 MusicXML을 내보내지 못함(exit " + r.exitCode() + ")");
		}
		int notes = 0;
		int tracks = 0;
		int measures = 0;
		int withNotes = 0;
		int suspicious = 0;
		int durationFlags = 0;
		int tabPerc = 0;
		for (Path p : r.mxl()) {
			try {
				MusicXmlReader.Result res = MusicXmlReader.read(p, mabibridge.musicxml.MxlFile.readFile(p), new MusicXmlReader.Options("omr", "auto",
						"auto", "auto", "auto", r.log(), false, 80), null);
				notes += res.noteCount();
				tracks += res.trackCount();
				Map<String, Object> rep = res.report();
				Map<?, ?> tot = (Map<?, ?>) rep.get("totals");
				measures += ((Number) tot.get("measures")).intValue();
				suspicious += ((Number) tot.get("suspicious_measures")).intValue();
				Map<?, ?> by = (Map<?, ?>) tot.get("suspicious_by_reason");
				for (String k : new String[] { "duration_mismatch", "voice_disagreement" }) {
					Object v = by.get(k);
					durationFlags += v == null ? 0 : ((Number) v).intValue();
				}
				for (Object t : (List<?>) rep.get("tracks")) {
					withNotes = Math.max(withNotes, ((Number) ((Map<?, ?>) t).get("measures_with_notes")).intValue());
				}
			} catch (EngineException e) {
				reasons.add(p.getFileName() + ": " + e.getMessage());
				tabPerc += tabOrPercussion(e.details().get("report"));
			} catch (IOException e) {
				reasons.add(p.getFileName() + ": " + e.getMessage());
			}
		}
		int clefMisses = r.parsed().clefMisses.size();
		Map<Integer, OmrLog.Drop> drops = r.parsed().drops;
		if (!drops.isEmpty()) {
			JsonArray pd = new JsonArray();
			for (OmrLog.Drop d : drops.values()) {
				JsonObject e = new JsonObject();
				e.addProperty("page", d.page());
				e.addProperty("cause", d.cause());
				e.addProperty("value", d.value());
				if (d.limit() != null) {
					e.addProperty("limit", d.limit());
				}
				pd.add(e);
			}
			o.add("pages_dropped", pd);
			Reply.cap(o, "pages_dropped", MAX_PAGES_LISTED, "앞");
			reasons.add(dropText(drops, dpi));
		}
		if (notes == 0 && clefMisses > 0 && drops.isEmpty() && !r.timedOut()) {
			reasons.add("머리 음자리표를 못 읽은 보표 " + clefMisses + "개 — TAB(줄 악보)나 타악기 보표로 보임");
		}
		for (String e : r.parsed().errors) {
			if (e.contains("No regularly spaced lines") && reasons.stream().noneMatch(x -> x.contains("오선"))) {
				reasons.add("오선을 찾지 못한 쪽이 있음(\"No regularly spaced lines found\")");
			}
		}
		o.addProperty("notes", notes);
		o.addProperty("tracks", tracks);
		o.addProperty("measures", measures);
		o.addProperty("measures_with_notes", withNotes);
		o.addProperty("suspicious_measures", suspicious);
		o.addProperty("duration_flags", durationFlags);
		o.addProperty("clef_not_recognised", clefMisses);
		o.addProperty("pages_dropped_count", drops.size());
		if (tabPerc > 0) {
			o.addProperty("tab_or_percussion_staves", tabPerc);
		}
		o.addProperty("usable", notes > 0);
		if (notes == 0) {
			o.addProperty("reason", reasons.isEmpty() ? "음이 하나도 없음" : String.join("; ", reasons));
		} else if (!reasons.isEmpty()) {
			o.addProperty("warning", String.join("; ", reasons));
		}
		return o;
	}

	/** TAB and percussion staves in the report of a NOTHING_USABLE load (its tracks' type). */
	static int tabOrPercussion(Object report) {
		int n = 0;
		if (report instanceof Map<?, ?> rep && rep.get("tracks") instanceof List<?> tracks) {
			for (Object t : tracks) {
				if (t instanceof Map<?, ?> tm) {
					Object type = tm.get("type");
					n += "tab".equals(type) || "percussion".equals(type) ? 1 : 0;
				}
			}
		}
		return n;
	}

	/** "Audiveris가 쪽 3-6을 뺌: 오선 간격 10px(최소 11), …" in words. */
	static String dropText(Map<Integer, OmrLog.Drop> drops, Integer dpi) {
		Map<String, List<Integer>> byText = new LinkedHashMap<>();
		for (OmrLog.Drop d : drops.values()) {
			String t;
			if (OmrLog.TOO_LARGE.equals(d.cause())) {
				t = String.format(Locale.ROOT, "그림이 너무 큼(%,d픽셀, 한도 %,d)", d.value(),
						d.limit() == null ? OmrResolution.DEFAULT_PIXEL_LIMIT : d.limit());
			} else if (OmrLog.INTERLINE_TOO_LOW.equals(d.cause())) {
				t = "오선 간격이 너무 좁음(" + d.value() + "px, Audiveris 최소 " + OmrResolution.AUDIVERIS_MIN_INTERLINE + "px)";
			} else {
				t = "오선 간격이 너무 넓음(" + d.value() + "px, Audiveris 최대 " + OmrResolution.AUDIVERIS_MAX_INTERLINE + "px)";
			}
			byText.computeIfAbsent(t, k -> new ArrayList<>()).add(d.page());
		}
		List<String> parts = new ArrayList<>();
		byText.forEach((t, ps) -> parts.add(ps.size() + "개 쪽 — " + pageList(ps) + "쪽: " + t));
		return "해상도 때문에 Audiveris가 뺀 쪽" + (dpi == null ? "" : "(" + dpi + "DPI)") + " — " + String.join("; ", parts);
	}

	/** "1-3, 5" from sorted page numbers. */
	static String pageList(List<Integer> pages) {
		List<String> out = new ArrayList<>();
		int i = 0;
		while (i < pages.size()) {
			int j = i;
			while (j + 1 < pages.size() && pages.get(j + 1) == pages.get(j) + 1) {
				j++;
			}
			out.add(i == j ? String.valueOf(pages.get(i)) : pages.get(i) + "-" + pages.get(j));
			i = j + 1;
		}
		return String.join(", ", out);
	}

	private static JsonObject warnings(OmrLog log) {
		JsonObject w = new JsonObject();
		JsonArray c = new JsonArray();
		for (OmrLog.ClefMiss m : log.clefMisses) {
			JsonObject e = new JsonObject();
			e.addProperty("page", m.page());
			e.addProperty("staff", m.staff());
			c.add(e);
		}
		w.add("clef_not_recognised", c);
		JsonArray b = new JsonArray();
		log.beamGuessPages.forEach(b::add);
		w.add("beam_guess_pages", b);
		w.addProperty("export_error", log.exportError);
		JsonArray er = new JsonArray();
		log.errors.forEach(er::add);
		w.add("errors", er);
		return w;
	}

	private static Path outDir(ServerState s, Args a, Path pdf) {
		Path dir;
		if (a.has("out_dir")) {
			dir = ProjectTools.path(s, a.optString("out_dir").trim(), "out_dir");
			if (!dir.isAbsolute()) {
				dir = mabibridge.engine.WorkDir.absolute(dir);
			}
		} else {
			Path base = s.renderDir() != null && s.renderDir().getParent() != null ? s.renderDir().getParent().resolve("omr")
					: mabibridge.engine.WorkDir.get().resolve("output").resolve("omr");
			String stem = safeStem(pdf);
			dir = base.resolve(stem + "-" + LocalDateTime.now().format(DateTimeFormatter.ofPattern("yyyyMMdd-HHmmss")));
		}
		dir = dir.normalize();
		s.engine().checkNotProtected(dir);
		if (Files.isRegularFile(dir)) {
			throw new EngineException(EngineException.BAD_PATH, "out_dir가 파일임: " + dir, Map.of("path", dir.toString()));
		}
		if (Files.isDirectory(dir) && !a.optBool("overwrite", false)) {
			try (var l = Files.list(dir)) {
				if (l.findAny().isPresent()) {
					throw new EngineException(EngineException.FILE_EXISTS, "out_dir가 비어 있지 않음(overwrite: true면 그대로 씀): " + dir,
							Map.of("path", dir.toString()));
				}
			} catch (IOException e) {
				throw new EngineException(EngineException.IO_ERROR, "out_dir를 읽지 못함: " + e.getMessage(),
						Map.of("path", dir.toString()));
			}
		}
		return dir;
	}

	private static String ext(Path p) {
		String n = String.valueOf(p.getFileName()).toLowerCase(Locale.ROOT);
		int d = n.lastIndexOf('.');
		return d < 0 ? "" : n.substring(d + 1);
	}

	static Map<String, Object> detail(Object... kv) {
		Map<String, Object> m = new LinkedHashMap<>();
		for (int i = 0; i + 1 < kv.length; i += 2) {
			m.put(String.valueOf(kv[i]), kv[i + 1]);
		}
		return m;
	}
}
