package mabibridge.mcp;

import static mabibridge.mcp.ToolRegistry.bool;
import static mabibridge.mcp.ToolRegistry.props;
import static mabibridge.mcp.ToolRegistry.string;
import static mabibridge.mcp.ToolRegistry.stringEnum;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;

import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonParseException;

import mabibridge.engine.EngineException;
import mabibridge.midi.ReferenceMidi;
import mabibridge.midi.ReferenceMidiException;
import mabibridge.musicxml.Manifest;
import mabibridge.musicxml.MusicXmlReader;

/** The MusicXML branch of reference_load (and its schema). */
final class MusicXmlTools {

	private MusicXmlTools() {}

	static final Set<String> MUSICXML_ARGS = Set.of("source", "repeats", "ottava", "clef_octave", "measure_lengths", "omr_log",
			"manifest", "manifest_path", "out_midi", "overwrite");

	static final String DESCRIPTION = "비교·참고용 MIDI(.mid) 또는 MusicXML(.musicxml·.xml·.mxl)을 연다(파일은 읽기만). 응답은 트랙 표·템포·박자·마디 수·경고. 실패하면 앞서 연 "
			+ "참조가 그대로 남는다: 깨진 MIDI는 REFERENCE_LOAD_FAILED(깨진 트랙·오프셋), 틀린 바로잡기 목록은 MANIFEST_REJECTED(problems), 쓸 "
			+ "음이 하나도 없는 악보(TAB·드럼 키 없는 타악기·쉼표뿐)는 NOTHING_USABLE. 형식 0 MIDI는 채널마다 트랙으로 나눈다. MusicXML은 파트·보표마다 참조 "
			+ "트랙 하나가 되어 MIDI와 똑같이 쓴다. 꾸밈음과 작은 음표는 빼고 센다. 악보 프로그램 파일은 도돌이표·괄호를 모두 펼치고 적힌 음높이를 쓴다. 악보 인식(OMR) 파일은 "
			+ "1·2번 괄호를 무시하고 짝이 맞는 도돌이표만 펼치며, 성부 길이가 엇갈리는 마디를 박자표 길이로 맞추고, 8va·8vb를 적용한다. 응답 musicxml.suspicious가 "
			+ "악보 그림에서 확인할 마디다(reasons: "
			+ "duration_mismatch·voice_disagreement·clef_not_recognised·ottava_present·empty_between_full·register_"
			+ "jump·partial_tie = 화음의 붙임줄을 일부 음만 읽음, 붙여 넣을 tie 항목을 함께 줌).\n바로잡기 목록은 manifest(객체)나 "
			+ "manifest_path(JSON 파일), 둘 다 주면 합친다. 마디는 파일 순서 1부터(from·to 또는 measure), track은 응답 tracks의 번호(또는 part "
			+ "+ staff).\nclef[{track, from, to, clef}]: 그 마디의 실제 음자리표 treble·bass·alto·tenor, 작은 8·15는 뒤에 "
			+ "8vb·8va·15mb·15ma(파일이 작은 8을 읽었든 아니든 같음).\nottava[{track, from, to, shift: 8va|8vb|15ma|15mb}]: 이 목록이 "
			+ "있으면 파일의 8va 표시는 모두 무시하니 모든 선을 적는다.\noctave[{track, from, to, semitones: ±12|±24}].\ntime[{measure, "
			+ "time: \"2/4\"}]: 그 마디의 실제 박자.\ndrop[{from, to}]: 모든 트랙에서 마디를 뺀다.\nrest[{track?, from, to}]: 음을 "
			+ "비운다.\nnotes[{track, measure, pitch, beat?, to}]: 다른 바로잡기를 한 뒤의 음 pitch를 to로(beat는 4분음표 1부터, 생략 = 그 "
			+ "마디의 그 음 모두).\ntie[{track, measure, pitch, beat?}]: 그 음을 바로 뒤의 같은 음과 하나로 잇는다(세 조각이면 항목 "
			+ "둘).\nrepeat[{track, from, to, source_from, source_track?, semitones?}]: 마디 되풀이 표시(빈 마디로 읽힘)를 바로잡은 원본 "
			+ "마디의 음으로 채운다. 원본과 길이가 다르면 거절(time으로 맞춤).\ncomment: 메모.\n순서는 clef → ottava → octave. 같은 종류가 같은 자리에서 "
			+ "겹치거나 없는 트랙·마디·음을 적으면 목록 전체를 거절한다.";

	static JsonObject schema() {
		ToolRegistry.Props p = props()
				.add("path", string(".mid 또는 .musicxml·.xml·.mxl 파일의 절대 경로"))
				.add("source", stringEnum("MusicXML 출처 규칙(기본 auto = 파일의 encoding software로 판단)", "auto", "omr", "notation"))
				.add("repeats", stringEnum("도돌이표·괄호(기본 auto: 악보 프로그램 파일은 모두 펼침, OMR은 짝이 맞는 도돌이표만 펼치고 "
						+ "괄호 무시). unroll = 괄호까지 모두 펼침, ignore = 적힌 순서 그대로", "auto", "unroll", "ignore"))
				.add("ottava", stringEnum("파일의 8va·8vb 표시(기본 auto: OMR이면 적용, 악보 프로그램 파일은 음높이가 이미 맞아 무시)",
						"auto", "apply", "ignore"))
				.add("clef_octave", stringEnum("음자리표의 작은 8(clef-octave-change)(기본 auto = ignore: MusicXML 음높이에 이미 들어 있음 — 악보 프로그램과 "
						+ "Audiveris 5.11 모두. apply는 작은 8 없이 음높이를 적은 파일에만)",
						"auto", "apply", "ignore"))
				.add("measure_lengths", stringEnum("마디 길이(기본 auto: OMR은 agreement, 악보 프로그램 파일은 content). agreement = "
						+ "모든 성부가 같으면 그 길이, 엇갈리면 박자표 길이; content = 가장 긴 성부; time_signature = 언제나 박자표 길이",
						"auto", "agreement", "content", "time_signature"))
				.add("omr_log", string("Audiveris 로그 파일(생략하면 파일 옆 <이름>-*.log 중 가장 새 것)"))
				.add("manifest", ToolRegistry.typed("object", "바로잡기 목록(설명의 형식). 생략 = 없음"))
				.add("manifest_path", string("바로잡기 목록 JSON 파일 경로"))
				.add("out_midi", string("바꾼 MIDI를 쓸 .mid 파일(절대 경로를 권함, 상대 경로는 서버 프로세스의 작업 폴더 기준). 보호 폴더 "
						+ "안이면 PROTECTED_PATH, 이미 있으면 FILE_EXISTS(overwrite: true면 덮어씀)"))
				.add("overwrite", bool("out_midi·out_json 파일이 이미 있으면 덮어쓸지(기본 false, 둘 중 하나와 함께)"));
		return Reply.changingArgs(p).object("path");
	}

	/** MusicXML-only arguments with a MIDI path: refused, so that a typo in the path is not silently ignored. */
	static void refuseMusicXmlArgs(Args a) {
		List<String> bad = new ArrayList<>();
		for (String k : MUSICXML_ARGS) {
			// overwrite also covers out_json, which a MIDI path takes too
			if (a.has(k) && !(k.equals("overwrite") && a.has("out_json") && !a.has("out_midi"))) {
				bad.add(k);
			}
		}
		if (!bad.isEmpty()) {
			throw Args.bad("인자 " + bad + "는 MusicXML(.musicxml·.xml·.mxl)에만 씀", "arguments", bad);
		}
	}

	static Object load(ServerState s, Args a, Path path) {
		Path outMidi = a.has("out_midi") ? outFile(s, a.optString("out_midi"), a.optBool("overwrite", false), ".mid", "out_midi")
				: null;
		if (outMidi == null && a.has("overwrite") && !a.has("out_json")) {
			throw Args.bad("overwrite는 out_midi나 out_json과 함께 쓴다", "argument", "overwrite");
		}
		boolean kept = s.reference() != null;
		byte[] bytes;
		try {
			bytes = mabibridge.musicxml.MxlFile.readFile(path);
		} catch (EngineException e) {
			Map<String, Object> d = new LinkedHashMap<>(e.details());
			d.put("previous_reference_kept", kept);
			throw new EngineException(e.code(), e.getMessage() + (kept ? " (이전 참조는 그대로)" : ""), d, e);
		} catch (IOException e) {
			Map<String, Object> d = new LinkedHashMap<>();
			d.put("path", String.valueOf(path));
			d.put("previous_reference_kept", kept);
			throw new EngineException(ReferenceTools.REFERENCE_LOAD_FAILED, "MusicXML을 읽을 수 없음: " + path.getFileName()
					+ " — " + e.getClass().getSimpleName() + ": " + e.getMessage(), d, e);
		}
		Path log = a.has("omr_log") ? ProjectTools.path(s, a.optString("omr_log"), "omr_log") : null;
		if (log != null && !Files.isRegularFile(log)) {
			throw new EngineException(EngineException.FILE_NOT_FOUND, "omr_log 파일이 없음: " + log, Map.of("path", log.toString()));
		}
		MusicXmlReader.Options o = new MusicXmlReader.Options(enumArg(a, "source", "auto", "omr", "notation"),
				enumArg(a, "repeats", "auto", "unroll", "ignore"), enumArg(a, "ottava", "auto", "apply", "ignore"),
				enumArg(a, "clef_octave", "auto", "apply", "ignore"),
				enumArg(a, "measure_lengths", "auto", "agreement", "content", "time_signature"), log, true, 80);
		MusicXmlReader.Result r;
		try {
			r = MusicXmlReader.read(path, bytes, o, manifest(s, a));
		} catch (EngineException e) {
			Map<String, Object> d = new LinkedHashMap<>(e.details());
			d.put("previous_reference_kept", kept);
			throw new EngineException(e.code(), e.getMessage() + (kept ? " (이전 참조는 그대로)" : ""), d, e);
		}
		ReferenceMidi ref;
		try {
			ref = ReferenceMidi.load(path, r.midi());
		} catch (ReferenceMidiException e) {
			Map<String, Object> d = new LinkedHashMap<>();
			d.put("path", String.valueOf(path));
			d.put("previous_reference_kept", kept);
			throw new EngineException(ReferenceTools.REFERENCE_LOAD_FAILED, "MusicXML에서 만든 MIDI를 열지 못함: " + e.getMessage(), d, e);
		}
		if (outMidi != null) {
			try {
				Path parent = outMidi.getParent();
				if (parent != null) {
					Files.createDirectories(parent);
				}
				Files.write(outMidi, r.midi());
			} catch (IOException e) {
				throw new EngineException(EngineException.IO_ERROR, "out_midi를 쓰지 못함: " + e.getMessage(),
						Map.of("path", outMidi.toString()));
			}
		}
		s.setReferenceOrigin(ref, r.midi());
		JsonObject rep = Json.tree(r.report()).getAsJsonObject();
		s.setReferenceMusicXml(rep);
		JsonObject out = ReferenceTools.summary(ref);
		out.add("derived", ReferenceRegridTools.derived(s));
		out.add("musicxml", rep);
		if (outMidi != null) {
			out.addProperty("out_midi", outMidi.toString());
		}
		return Reply.finish(s, a, out, ReferenceTools::compactSummary);
	}

	private static String enumArg(Args a, String k, String... allowed) {
		String v = a.optString(k);
		if (v == null) {
			return allowed[0];
		}
		String l = v.toLowerCase(Locale.ROOT);
		for (String x : allowed) {
			if (x.equals(l)) {
				return x;
			}
		}
		throw Args.bad(k + "는 " + String.join(", ", allowed) + " 중 하나", "argument", k, "value", v);
	}

	private static Manifest manifest(ServerState s, Args a) {
		List<JsonObject> src = new ArrayList<>();
		if (a.has("manifest_path")) {
			Path p = ProjectTools.path(s, a.optString("manifest_path"), "manifest_path");
			String text;
			try {
				text = Files.readString(p, StandardCharsets.UTF_8);
			} catch (IOException e) {
				throw new EngineException(EngineException.FILE_NOT_FOUND, "manifest_path를 읽을 수 없음: " + p,
						Map.of("path", p.toString()));
			}
			try {
				JsonElement e = Json.parseStrict(text.startsWith("﻿") ? text.substring(1) : text);
				if (!e.isJsonObject()) {
					throw new JsonParseException("맨 위가 객체가 아님");
				}
				src.add(e.getAsJsonObject());
			} catch (JsonParseException e) {
				Map<String, Object> d = new LinkedHashMap<>();
				d.put("path", p.toString());
				String msg = plainJsonError(e);
				d.put("problems", List.of("JSON 형식: " + msg));
				throw new EngineException(Manifest.REJECTED, "manifest_path가 JSON 객체가 아님: " + msg, d);
			}
		}
		if (a.has("manifest")) {
			JsonElement e = a.raw("manifest");
			if (!e.isJsonObject()) {
				throw Args.bad("manifest는 객체", "argument", "manifest");
			}
			src.add(e.getAsJsonObject());
		}
		List<String> labels = a.has("manifest_path") ? List.of("manifest_path", "manifest") : List.of("manifest");
		return src.isEmpty() ? null : Manifest.parse(src, labels);
	}

	/** A gson parse message without the library's hints ("Use JsonReader.setStrictness…", "See https://…"). */
	static String plainJsonError(JsonParseException e) {
		Throwable t = e.getCause() != null && e.getMessage() != null && e.getMessage().startsWith("com.google.gson") ? e.getCause()
				: e;
		String m = String.valueOf(t.getMessage());
		int see = m.indexOf("See https://");
		if (see >= 0) {
			m = m.substring(0, see);
		}
		m = m.replaceAll("^[\\w.]+Exception: ", "")
				.replace("Use JsonReader.setStrictness(Strictness.LENIENT) to accept malformed JSON at ", "위치: ")
				.replaceAll("\\s+", " ").trim();
		return m.isEmpty() ? "JSON을 읽을 수 없음" : m;
	}

	/**
	 * Output file path: absolute, or relative to the folder the server was started in ({@link mabibridge.engine.WorkDir}); must end with {@code ext};
	 * refused inside a protected folder; FILE_EXISTS unless overwrite.
	 */
	static Path outFile(ServerState s, String out, boolean overwrite, String ext, String arg) {
		if (out == null || out.isBlank()) {
			throw Args.bad(arg + "가 비어 있음", "argument", arg);
		}
		Path p = ProjectTools.path(s, out.trim(), arg);
		if (!p.isAbsolute()) {
			p = mabibridge.engine.WorkDir.absolute(p);
		}
		p = p.normalize();
		Path name = p.getFileName();
		if (name == null || !name.toString().toLowerCase(Locale.ROOT).endsWith(ext)) {
			throw new EngineException(EngineException.BAD_PATH, arg + " 파일 이름은 " + ext + "로 끝나야 함", Map.of("path", p.toString()));
		}
		s.engine().checkNotProtected(p);
		if (Files.isDirectory(p)) {
			throw new EngineException(EngineException.BAD_PATH, arg + "가 폴더임", Map.of("path", p.toString()));
		}
		if (Files.exists(p) && !overwrite) {
			throw new EngineException(EngineException.FILE_EXISTS, "이미 있는 파일(overwrite: true면 덮어씀): " + p,
					Map.of("path", p.toString()));
		}
		return p;
	}
}
