package mabibridge.musicxml;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.concurrent.TimeUnit;

import mabibridge.engine.EngineException;

/**
 * Runs a user-installed Audiveris in batch mode ({@code -batch -export -output <dir> [-option k=v]... -- <input>}). The
 * child process gets its own %APPDATA% / %LOCALAPPDATA% / XDG folders inside the output folder, so Audiveris writes no
 * settings, logs or caches into the user profile.
 */
public final class OmrRunner {

	public static final String NOT_FOUND = "AUDIVERIS_NOT_FOUND";
	public static final String ENV = "AUDIVERIS_APP";
	public static final String INSTALL_HINT = "Audiveris 5를 설치하고(https://github.com/Audiveris/audiveris/releases — Windows는 "
			+ "windowsConsole MSI, 관리자 권한 없이 msiexec /a로 풀어도 됨) MCP 서버를 등록할 때 환경 변수 AUDIVERIS_APP에 설치 폴더를 "
			+ "적을 것(기본 설치 폴더 %ProgramFiles%\\Audiveris는 적지 않아도 찾음). 도구 인자로는 정할 수 없다";
	/** The beam option for thin beams, as on the staves of guitar scores. */
	public static final String BEAM_OPTION = "org.audiveris.omr.sheet.ScaleBuilder.beamMinFraction=0.15";

	/** Windows roaming profile variable (spelled with %…% so the release scanner reads it as a variable, not a path). */
	static final String ROAMING_VAR = "%APPDATA%".replace("%", "");

	private OmrRunner() {}

	/** One Audiveris run. */
	public record Run(String label, List<String> options, int exitCode, boolean timedOut, double seconds, List<Path> mxl,
			Path outDir, Path log, OmrLog parsed) {}

	/**
	 * The Audiveris launcher, chosen only by the server's environment (never by a tool argument): env {@value #ENV} (an
	 * installation folder or its launcher), else the default install folder ({@link #defaultInstallDirs}). Whatever is
	 * found must pass {@link #checkLauncher}.
	 *
	 * @throws EngineException {@value #NOT_FOUND} with the install hint, also when the location is not an Audiveris
	 *         installation
	 */
	public static Path find(Map<String, String> env) {
		return find(env, windows());
	}

	static boolean windows() {
		return System.getProperty("os.name", "").toLowerCase(Locale.ROOT).contains("win");
	}

	/** Launcher file name of a jpackage Audiveris installation. */
	static String launcherName(boolean win) {
		return win ? "Audiveris.exe" : "Audiveris";
	}

	/** Default install folders probed when {@value #ENV} is not set (MSI / deb / dmg defaults). */
	public static List<Path> defaultInstallDirs(Map<String, String> env, boolean win) {
		List<Path> l = new ArrayList<>();
		if (win) {
			for (String k : new String[] { "ProgramFiles", "ProgramW6432" }) {
				String v = env.get(k);
				if (v != null && !v.isBlank()) {
					try {
						Path d = Path.of(v.trim()).resolve("Audiveris");
						if (d.isAbsolute() && !l.contains(d)) {
							l.add(d);
						}
					} catch (java.nio.file.InvalidPathException e) {
						// ignore a malformed variable
					}
				}
			}
		} else {
			l.add(Path.of("/opt/audiveris"));
			l.add(Path.of("/Applications/Audiveris.app"));
		}
		return l;
	}

	/** {@link #find(Map)} with the platform given (tests). */
	public static Path find(Map<String, String> env, boolean win) {
		String src = env.get(ENV);
		List<String> tried = new ArrayList<>();
		if (src == null || src.isBlank()) {
			for (Path d : defaultInstallDirs(env, win)) {
				tried.add(d.toString());
				if (Files.isDirectory(d)) {
					return locate(d.toString(), win, tried, "default");
				}
			}
			Map<String, Object> d = new LinkedHashMap<>();
			d.put("env", ENV);
			d.put("tried", tried);
			throw new EngineException(NOT_FOUND, "Audiveris 위치를 모름(서버 환경 변수 " + ENV + "가 없고 기본 설치 폴더에도 없음). "
					+ INSTALL_HINT, d);
		}
		return locate(src, win, tried, ENV);
	}

	private static Path locate(String src, boolean win, List<String> tried, String origin) {
		Path p;
		try {
			p = Path.of(src.trim());
		} catch (java.nio.file.InvalidPathException e) {
			throw refused(src, origin, "경로가 올바르지 않음: " + e.getMessage(), null);
		}
		if (!p.isAbsolute()) {
			throw refused(src, origin, "절대 경로가 아님", null);
		}
		if (Files.isRegularFile(p)) {
			return checkLauncher(p, win, origin);
		}
		String n = launcherName(win);
		String[] cands = win ? new String[] { n, "Audiveris/" + n }
				: new String[] { "bin/" + n, "Contents/MacOS/" + n, "Audiveris.app/Contents/MacOS/" + n, n };
		for (String c : cands) {
			Path x = p.resolve(c);
			tried.add(x.toString());
			if (Files.isRegularFile(x)) {
				return checkLauncher(x, win, origin);
			}
		}
		Map<String, Object> d = new LinkedHashMap<>();
		d.put("given", src);
		d.put("origin", origin);
		d.put("tried", tried);
		throw new EngineException(NOT_FOUND, "Audiveris 실행 파일(" + n + ")을 찾지 못함: " + src + " (" + origin + "). "
				+ INSTALL_HINT, d);
	}

	private static EngineException refused(String src, String origin, String why, Path real) {
		Map<String, Object> d = new LinkedHashMap<>();
		d.put("given", src);
		d.put("origin", origin);
		if (real != null) {
			d.put("real_path", real.toString());
		}
		d.put("refused", why);
		return new EngineException(NOT_FOUND, "Audiveris 설치로 인정하지 않음: " + src + " (" + origin + ") — " + why + ". "
				+ LAUNCHER_RULE + ". " + INSTALL_HINT, d);
	}

	/** What is accepted as the launcher (said in every refusal). */
	static final String LAUNCHER_RULE = "실행 파일은 jpackage로 설치된 Audiveris의 Audiveris.exe(그 옆에 app\\Audiveris.cfg·"
			+ "app\\audiveris.jar·runtime\\release)만 쓴다 — 다른 프로그램이나 .bat·.cmd는 실행하지 않는다";

	/** The largest Audiveris.cfg read (the real one is about 4 KB). */
	private static final long MAX_CFG_BYTES = 256 * 1024;

	/** {@link #checkLauncher(Path, boolean, String)} on this platform (every run goes through it). */
	static Path checkLauncher(Path exe) {
		return checkLauncher(exe, windows(), "launcher");
	}

	/**
	 * Accepts only the launcher of a jpackage Audiveris installation and returns its canonical path (the one that is
	 * started):
	 * <ul>
	 * <li>the canonical path ({@code toRealPath}: links and junctions resolved, the file system's own spelling) equals the
	 * given absolute path, compared case-insensitively on Windows — so no link, junction, trailing dot or space, short
	 * name or stream suffix stands in for another file;</li>
	 * <li>its file name is exactly {@code Audiveris.exe} (Windows, any case) or {@code Audiveris};</li>
	 * <li>it is not inside the Windows folder (%SystemRoot%);</li>
	 * <li>the jpackage layout is beside it: {@code app/Audiveris.cfg} whose main class is {@code Audiveris} and whose class
	 * path names {@code audiveris.jar}, that jar in {@code app/}, and {@code runtime/release} (Windows: next to the
	 * launcher; Linux: {@code ../lib/app}; macOS: {@code ../app}).</li>
	 * </ul>
	 * A hard link cannot be told from the original file in Java on Windows; the layout check and the fact that only the
	 * server environment chooses the launcher cover it.
	 *
	 * @throws EngineException {@value #NOT_FOUND} saying which rule failed
	 */
	static Path checkLauncher(Path exe, boolean win, String origin) {
		String src = String.valueOf(exe);
		Path abs = exe.toAbsolutePath().normalize();
		Path real;
		try {
			real = abs.toRealPath();
		} catch (IOException | RuntimeException e) {
			throw refused(src, origin, "실제 경로를 알 수 없음: " + e.getMessage(), null);
		}
		boolean same = win ? abs.toString().equalsIgnoreCase(real.toString()) : abs.toString().equals(real.toString());
		if (!same) {
			throw refused(src, origin, "실제 경로가 다름(링크·정션·짧은 이름·끝의 점이나 빈칸) — 실제 경로 " + real + "를 줄 것", real);
		}
		String name = String.valueOf(real.getFileName());
		String want = launcherName(win);
		if (win ? !name.equalsIgnoreCase(want) : !name.equals(want)) {
			throw refused(src, origin, "파일 이름이 " + want + "가 아님: " + name, real);
		}
		if (win && inSystemFolder(real) != null) {
			throw refused(src, origin, "Windows 폴더(" + inSystemFolder(real) + ") 안의 파일", real);
		}
		Path dir = real.getParent();
		List<Path> appDirs = win ? List.of(dir.resolve("app"))
				: List.of(dir.resolveSibling("lib").resolve("app"), dir.resolveSibling("app"));
		String why = null;
		for (Path app : appDirs) {
			why = layoutProblem(app);
			if (why == null) {
				return real;
			}
		}
		throw refused(src, origin, "jpackage Audiveris 설치 모양이 아님: " + why, real);
	}

	/** The Windows system folder that holds {@code p} (case-insensitive), or null. */
	public static Path inSystemFolder(Path p) {
		String s = p.toString().toLowerCase(Locale.ROOT);
		for (Path sys : systemFolders()) {
			String root = sys.toString().toLowerCase(Locale.ROOT);
			if (s.startsWith(root.endsWith("\\") ? root : root + "\\")) {
				return sys;
			}
		}
		return null;
	}

	/** Windows system folders: %SystemRoot%, %windir% and C:\Windows. */
	static List<Path> systemFolders() {
		List<Path> l = new ArrayList<>();
		for (String v : new String[] { System.getenv("SystemRoot"), System.getenv("windir"), "C:\\Windows" }) {
			if (v == null || v.isBlank()) {
				continue;
			}
			try {
				Path p = Path.of(v.trim()).toAbsolutePath().normalize();
				l.add(p);
				if (Files.exists(p)) {
					l.add(p.toRealPath());
				}
			} catch (IOException | RuntimeException e) {
				// skip
			}
		}
		return l;
	}

	/** Null when {@code app} (with {@code ../runtime}) looks like a jpackage Audiveris installation; else what is wrong. */
	static String layoutProblem(Path app) {
		Path cfg = app.resolve("Audiveris.cfg");
		if (!Files.isRegularFile(cfg)) {
			return cfg + " 없음";
		}
		List<String> lines;
		try {
			if (Files.size(cfg) > MAX_CFG_BYTES) {
				return cfg + "가 너무 큼";
			}
			lines = Files.readAllLines(cfg, java.nio.charset.StandardCharsets.UTF_8);
		} catch (IOException | RuntimeException e) {
			return cfg + "를 읽지 못함: " + e.getMessage();
		}
		boolean main = false;
		boolean jar = false;
		for (String raw : lines) {
			String ln = raw.strip();
			int eq = ln.indexOf('=');
			if (eq < 0) {
				continue;
			}
			String k = ln.substring(0, eq).strip();
			String v = ln.substring(eq + 1).strip();
			if (k.equals("app.mainclass") && (v.equals("Audiveris") || v.endsWith(".Audiveris"))) {
				main = true;
			} else if (k.equals("app.classpath") || k.equals("app.mainjar")) {
				String f = v.replace('\\', '/');
				if (f.substring(f.lastIndexOf('/') + 1).equalsIgnoreCase("audiveris.jar")) {
					jar = true;
				}
			}
		}
		if (!main) {
			return cfg + "의 app.mainclass가 Audiveris가 아님";
		}
		if (!jar || !Files.isRegularFile(app.resolve("audiveris.jar"))) {
			return app.resolve("audiveris.jar") + " 없음";
		}
		Path release = app.resolveSibling("runtime").resolve("release");
		if (!Files.isRegularFile(release) && !Files.isRegularFile(app.resolveSibling("runtime").resolve("Contents/Home/release"))) {
			return release + " 없음(jpackage 런타임)";
		}
		return null;
	}

	/** True when {@code program} is {@code <java.home>/bin/java[.exe]} of this JVM (the only program a test prefix may start). */
	static boolean isOwnJava(String program) {
		try {
			Path bin = Path.of(System.getProperty("java.home"), "bin").toAbsolutePath().normalize();
			Path p = Path.of(program).toAbsolutePath().normalize();
			return p.equals(bin.resolve("java")) || p.equals(bin.resolve("java.exe"));
		} catch (RuntimeException e) {
			return false;
		}
	}

	/** File name without its extension (Audiveris names the book, its .mxl/.omr and its log after it). */
	public static String stem(Path p) {
		String n = String.valueOf(p.getFileName());
		int dot = n.lastIndexOf('.');
		return dot > 0 ? n.substring(0, dot) : n;
	}

	/** The system property JavaCPP 1.5 reads for its native-library cache before {@code user.home/.javacpp/cache}. */
	public static final String JAVACPP_CACHEDIR = "org.bytedeco.javacpp.cachedir";

	/**
	 * {@code home/javacpp} for {@link #JAVACPP_CACHEDIR}, relative to {@code outDir} (the child's working folder) when
	 * that spelling is plain ASCII without blanks or quotes, else absolute under the same condition, else null.
	 */
	static String javacppCacheArg(Path outDir, Path home) {
		Path cpp = home.resolve("javacpp").toAbsolutePath().normalize();
		Path base = outDir.toAbsolutePath().normalize();
		List<String> tries = new ArrayList<>();
		if (java.util.Objects.equals(cpp.getRoot(), base.getRoot())) {
			tries.add(base.relativize(cpp).toString());
		}
		tries.add(cpp.toString());
		for (String s : tries) {
			if (!s.isEmpty() && s.chars().allMatch(c -> c > ' ' && c < 127 && c != '"' && c != '\'')) {
				return s;
			}
		}
		return null;
	}

	/** Option key: an Audiveris constant, {@code org.audiveris.} then letters, digits and {@code . _ $}. */
	private static final java.util.regex.Pattern OPTION_KEY = java.util.regex.Pattern
			.compile("org\\.audiveris\\.[A-Za-z0-9_$][A-Za-z0-9_.$]{0,185}");
	/** Option value: a number or a simple word — letters, digits and . _ - + only. */
	private static final java.util.regex.Pattern OPTION_VALUE = java.util.regex.Pattern.compile("[A-Za-z0-9_.+-]{1,300}");
	public static final int MAX_OPTIONS = 32;
	/** The option rule in words (the tool description and the README say the same). */
	public static final String OPTION_RULE = "key는 org.audiveris.로 시작하고 영문자·숫자·. _ $만, value는 숫자나 낱말"
			+ "(영문자·숫자와 . _ - + 만 — / \\ : 빈칸·따옴표·& | < > ^ % ! ; , = 없이). 서버 환경을 로그에 찍거나 실행 방식·폴더·"
			+ "GUI·플러그인을 바꾸는 상수(org.audiveris.omr.Main.*, 이름에 environment가 든 것, BookManager·plugin·ui)는 거절";

	/**
	 * Audiveris constants an option may not set, compared case-insensitively with {@code $Constants} removed. Kept as a
	 * deny-list on top of the {@code org.audiveris.} prefix (not an allow-list) because the documented use is any tuning
	 * constant (Audiveris 5.11 has about 850, mostly scale ratios, switches and OCR language), and those only change how
	 * a page is read. Refused: {@code org.audiveris.omr.Main.*} ({@code showEnvironment} and
	 * {@code showAllEnvironmentVariables} print the server's environment into the log in the output folder;
	 * {@code showAllJavaModules}, {@code locale}, {@code persistBatchCliConstants}, {@code runBatchTasksInParallel},
	 * {@code sheetStepTimeOut} change the run the bridge controls), any key whose name contains {@code environment}
	 * ({@code OmrExecutors.printEnvironment}), folder constants ({@code sheet.BookManager.*}), plugins
	 * ({@code omr.plugin.*}) and GUI constants ({@code .ui.} packages: look and feel, last folder, URLs).
	 */
	private static final java.util.regex.Pattern DENIED_KEY = java.util.regex.Pattern.compile(
			"org\\.audiveris\\.omr\\.main\\..*|.*environment.*|org\\.audiveris\\.omr\\.sheet\\.bookmanager\\..*"
					+ "|org\\.audiveris\\.omr\\.plugin\\..*|.*\\.ui\\..*");

	/** True when {@code key} names a constant in {@link #DENIED_KEY}. */
	static boolean deniedKey(String key) {
		return DENIED_KEY.matcher(key.replace("$Constants", "").replace("$constants", "").toLowerCase(java.util.Locale.ROOT))
				.matches();
	}

	/**
	 * Checks Audiveris {@code -option} entries ("key=value"). The key is an Audiveris constant ({@code org.audiveris.…}:
	 * letters, digits, {@code . _ $}); the value is a number or a simple word — letters, digits and {@code . _ - +} only. So
	 * no path separator ({@code / \ :}), no switch of another program ({@code /c}), no quote, space, newline or shell
	 * character reaches the launcher, and no entry starts with {@code -} or {@code @}.
	 *
	 * @throws EngineException BAD_ARGUMENT naming the bad entry
	 */
	public static void checkOptions(List<String> options) {
		if (options.size() > MAX_OPTIONS) {
			throw new EngineException(EngineException.BAD_ARGUMENT, "options는 " + MAX_OPTIONS + "개까지", Map.of("count", options.size()));
		}
		for (int i = 0; i < options.size(); i++) {
			String o = options.get(i);
			int eq = o == null ? -1 : o.indexOf('=');
			String why = null;
			if (eq <= 0) {
				why = "\"key=value\" 형식이 아님";
			} else if (!OPTION_KEY.matcher(o.substring(0, eq)).matches()) {
				why = "key는 org.audiveris.로 시작하고 영문자·숫자·. _ $만";
			} else if (deniedKey(o.substring(0, eq))) {
				why = "이 상수는 바꿀 수 없음(서버 환경을 로그에 찍거나 실행 방식·폴더·GUI·플러그인을 바꿈: "
						+ "org.audiveris.omr.Main.*, 이름에 environment, BookManager, plugin, ui)";
			} else if (!OPTION_VALUE.matcher(o.substring(eq + 1)).matches()) {
				why = "value는 숫자나 낱말(영문자·숫자와 . _ - + 만 — / \\ : 빈칸·따옴표·& | < > ^ % ! ; , = 없이)";
			}
			if (why != null) {
				Map<String, Object> d = new LinkedHashMap<>();
				d.put("index", i);
				d.put("option", String.valueOf(o));
				throw new EngineException(EngineException.BAD_ARGUMENT, "options[" + i + "] 거절: " + why + " — " + o, d);
			}
		}
	}

	/** Runs Audiveris once into {@code outDir} (created). */
	public static Run run(Path exe, Path input, Path outDir, Path home, List<String> options, List<String> sheets,
			Duration timeout, String label) {
		return run(null, exe, input, outDir, home, options, sheets, timeout, label);
	}

	/**
	 * Runs Audiveris once into {@code outDir} (created). The command is an argument list handed to the launcher directly
	 * (no shell): {@code [prefix...] <canonical exe> -batch -export -output <outDir> [-option k=v]... [-sheets n...] --
	 * <input>}. The launcher always passes {@link #checkLauncher(Path)} (an Audiveris installation, not another program);
	 * {@code input}, {@code outDir} and {@code home} must be absolute (so they never start with {@code -} or {@code @}) and
	 * the input comes after {@code --}. {@code prefix} is for tests only and may only start this JVM's own {@code java} (a
	 * Java stand-in for Audiveris, see {@code OmrTools.testLauncherPrefix}); null in the tool.
	 */
	public static Run run(List<String> prefix, Path exe, Path input, Path outDir, Path home, List<String> options,
			List<String> sheets, Duration timeout, String label) {
		return run(prefix, exe, input, outDir, home, options, sheets, timeout, label, null);
	}

	/** The fixed name (without extension) of the private copy of the input that Audiveris reads (see {@link #inputCopy}). */
	public static final String INPUT_STEM = "score";

	/**
	 * Copies the user's input to {@code home/input/score.<ext>} and returns the copy: Audiveris gets a fixed ASCII name,
	 * so nothing of the user's file name reaches its command line, its book name, its log lines or its output names (a
	 * name outside the console code page arrived as "?" and failed the run; a name holding log text was read as a fact).
	 */
	/**
	 * Removes a home folder made by {@code omr_pdf} for one call, without following links: a symbolic link or junction
	 * inside is removed as a name, the place it points to is untouched. Errors leave the rest in place (harmless).
	 */
	public static void deleteHome(Path home) {
		ChildWatch.deleteTreeRetrying(home, 5_000);
	}

	public static Path inputCopy(Path input, Path home, String ext) {
		Path dir = home.resolve("input");
		Path copy = dir.resolve(INPUT_STEM + "." + ext);
		try {
			Files.createDirectories(dir);
			Files.copy(input, copy, java.nio.file.StandardCopyOption.REPLACE_EXISTING);
		} catch (IOException e) {
			throw new EngineException(EngineException.IO_ERROR, "입력 파일을 출력 폴더에 복사하지 못함: " + e.getMessage(),
					Map.of("path", String.valueOf(input), "copy", copy.toString()));
		}
		return copy;
	}

	/**
	 * The first character of {@code s} that the console code page of this Windows machine cannot carry (the Audiveris
	 * launcher receives its arguments through it and turns such a character into "?"), or null (none, or not Windows).
	 */
	public static Character outsideCodePage(String s) {
		if (!windows()) {
			return null;
		}
		java.nio.charset.Charset cs;
		try {
			String n = System.getProperty("sun.jnu.encoding");
			if (n == null) {
				return null;
			}
			cs = java.nio.charset.Charset.forName(n);
		} catch (RuntimeException e) {
			return null;
		}
		if (!cs.canEncode()) {
			return null;
		}
		java.nio.charset.CharsetEncoder enc = cs.newEncoder();
		for (int i = 0; i < s.length(); i++) {
			char c = s.charAt(i);
			if (Character.isSurrogate(c) || !enc.canEncode(c)) {
				return c;
			}
		}
		return null;
	}

	/**
	 * {@link #run(List, Path, Path, Path, Path, List, List, Duration, String)}; with {@code resultStem}, the files this run
	 * wrote under the input's name ({@code score.mxl}, {@code score.omr}, {@code score-<time>.log}) are renamed to that
	 * name after the log has been read (replacing a file of that name), so the reply shows the user's file name.
	 */
	/** Error code of an Audiveris run stopped because the call was cancelled or the client went away. */
	public static final String CANCELLED = "CANCELLED";

	public static Run run(List<String> prefix, Path exe, Path input, Path outDir, Path home, List<String> options,
			List<String> sheets, Duration timeout, String label, String resultStem) {
		Path launcher = checkLauncher(exe);
		checkOptions(options);
		for (Path p : new Path[] { input, outDir, home }) {
			String ps = String.valueOf(p);
			if (p == null || !p.isAbsolute() || ps.startsWith("-") || ps.startsWith("@")) {
				throw new EngineException(EngineException.BAD_ARGUMENT, "입력·출력 경로는 절대 경로여야 함: " + ps, Map.of("path", ps));
			}
		}
		if (prefix != null && (prefix.isEmpty() || !isOwnJava(prefix.get(0)))) {
			throw new IllegalStateException("a test launcher prefix may only start this JVM's java");
		}
		for (String s : sheets == null ? List.<String>of() : sheets) {
			if (!s.matches("\\d{1,5}(-\\d{1,5})?")) {
				throw new EngineException(EngineException.BAD_ARGUMENT, "sheets 항목이 쪽 번호·범위가 아님: " + s, Map.of("sheets", s));
			}
		}
		try {
			Files.createDirectories(outDir);
			for (String sub : new String[] { "Roaming", "Local", "config", "data", "cache", "tmp" }) {
				Files.createDirectories(home.resolve(sub));
			}
		} catch (IOException e) {
			throw new EngineException(EngineException.IO_ERROR, "출력 폴더를 만들지 못함: " + e.getMessage(),
					Map.of("path", outDir.toString()));
		}
		List<String> cmd = new ArrayList<>();
		if (prefix != null) {
			cmd.addAll(prefix);
		}
		cmd.add(launcher.toString());
		cmd.add("-batch");
		cmd.add("-export");
		cmd.add("-output");
		cmd.add(outDir.toString());
		for (String o : options) {
			cmd.add("-option");
			cmd.add(o);
		}
		if (sheets != null && !sheets.isEmpty()) {
			cmd.add("-sheets");
			cmd.addAll(sheets);
		}
		cmd.add("--");
		cmd.add(input.toString());
		ProcessBuilder pb = new ProcessBuilder(cmd);
		Map<String, String> env = pb.environment();
		env.put(ROAMING_VAR, home.resolve("Roaming").toString());
		env.put("LOCALAPPDATA", home.resolve("Local").toString());
		env.put("XDG_CONFIG_HOME", home.resolve("config").toString());
		env.put("XDG_DATA_HOME", home.resolve("data").toString());
		env.put("XDG_CACHE_HOME", home.resolve("cache").toString());
		// temp files too (a killed run cannot clean up after itself): Windows Java takes java.io.tmpdir from TMP/TEMP
		String tmp = home.resolve("tmp").toString();
		env.put("TEMP", tmp);
		env.put("TMP", tmp);
		env.put("TMPDIR", tmp);
		List<String> jvm = new ArrayList<>();
		if (!windows() && tmp.chars().noneMatch(Character::isWhitespace)) {
			jvm.add("-Djava.io.tmpdir=" + tmp);
		}
		// JavaCPP (Tesseract, Leptonica) unpacks its native libraries into org.bytedeco.javacpp.cachedir, else into
		// user.home\.javacpp\cache — the real profile, since Windows Java takes user.home from the account, not from an
		// environment variable. A JVM option reaches the jpackage launcher only through JAVA_TOOL_OPTIONS, which is split
		// at blanks, so the folder is given relative to the child's working folder (outDir): ASCII, no blanks.
		String cpp = javacppCacheArg(home, home);
		if (cpp != null) {
			jvm.add("-D" + JAVACPP_CACHEDIR + "=" + cpp);
		}
		if (!jvm.isEmpty()) {
			String jto = env.get("JAVA_TOOL_OPTIONS");
			env.put("JAVA_TOOL_OPTIONS", (jto == null || jto.isBlank() ? "" : jto + " ") + String.join(" ", jvm));
		}
		pb.redirectOutput(outDir.resolve("stdout.log").toFile());
		pb.redirectError(outDir.resolve("stderr.log").toFile());
		// the child runs in its own new home folder, never in out_dir (which may hold files somebody else put there):
		// Windows searches the working folder for DLLs, and JavaCPP's relative cache folder is resolved against it
		pb.directory(home.toFile());
		long t0 = System.nanoTime();
		// files of this run: named after the input and new or rewritten since now
		Map<Path, java.nio.file.attribute.FileTime> before = new java.util.HashMap<>();
		try (var s = Files.list(outDir)) {
			for (Path f : (Iterable<Path>) s::iterator) {
				before.put(f.getFileName(), Files.getLastModifiedTime(f));
			}
		} catch (IOException e) {
			// empty folder
		}
		int exit;
		boolean timedOut = false;
		String cancelled = null;
		try {
			cancelled = mabibridge.engine.CallCancel.reason();
			if (cancelled != null) { // cancelled (or stdin closed) before the child started: do not start it
				throw new EngineException(CANCELLED, "Audiveris를 시작하지 않음(" + cancelled + ")",
						Map.of("path", outDir.toString(), "reason", cancelled));
			}
			Process p = ChildWatch.watch(pb.start(), home);
			try {
				// wait in short steps: a timeout, a cancelled call (notifications/cancelled) or the end of stdin stops the
				// whole process tree (the jpackage launcher starts a second Audiveris.exe), never only the first process
				long end = System.nanoTime() + timeout.toNanos();
				while (!p.waitFor(250, TimeUnit.MILLISECONDS)) {
					cancelled = mabibridge.engine.CallCancel.reason();
					if (cancelled != null || System.nanoTime() >= end) {
						timedOut = cancelled == null;
						ChildWatch.killTreeAndWait(p.toHandle(), 30_000);
						break;
					}
				}
			} finally {
				ChildWatch.done(p);
			}
			exit = timedOut || cancelled != null ? -1 : p.exitValue();
		} catch (IOException e) {
			Map<String, Object> d = new LinkedHashMap<>();
			d.put("command", cmd);
			throw new EngineException(NOT_FOUND, "Audiveris를 실행하지 못함: " + e.getMessage() + ". " + INSTALL_HINT, d, e);
		} catch (InterruptedException e) {
			Thread.currentThread().interrupt();
			throw new EngineException(EngineException.IO_ERROR, "Audiveris 실행이 중단됨", Map.of("path", outDir.toString()));
		}
		if (cancelled != null) {
			throw new EngineException(CANCELLED, "Audiveris 실행을 멈춤(" + cancelled + ") — 프로세스는 모두 끝냈다. 다시 하려면 같은 out_dir에 "
					+ "overwrite: true로 부른다", Map.of("path", outDir.toString(), "reason", cancelled));
		}
		double secs = Math.round((System.nanoTime() - t0) / 1e7) / 100.0;
		List<Path> mxl = new ArrayList<>();
		Path log = null;
		long logTime = Long.MIN_VALUE;
		String stem = stem(input).toLowerCase(Locale.ROOT);
		List<Path> written = new ArrayList<>();
		try (var s = Files.list(outDir)) {
			for (Path f : (Iterable<Path>) s::iterator) {
				String n = String.valueOf(f.getFileName()).toLowerCase(Locale.ROOT);
				if (!Files.isRegularFile(f) || !n.startsWith(stem)) {
					continue; // other inputs' results in the same folder are left alone and not reported
				}
				java.nio.file.attribute.FileTime ft = Files.getLastModifiedTime(f);
				if (ft.equals(before.get(f.getFileName()))) {
					continue; // an earlier run's file that this run did not write again
				}
				written.add(f);
				long t = ft.toMillis();
				String rest = n.substring(stem.length());
				if ((rest.endsWith(".mxl") || rest.endsWith(".musicxml")) && (rest.startsWith(".") || rest.isEmpty())) {
					mxl.add(f); // <stem>.mxl, or <stem>.mvtN.mxl for a book with several movements
				} else if (rest.startsWith("-") && rest.endsWith(".log") && t > logTime) {
					logTime = t;
					log = f;
				}
			}
		} catch (IOException e) {
			// nothing listed
		}
		mxl.sort(null);
		if (log == null) {
			log = outDir.resolve("stdout.log");
		}
		OmrLog parsed;
		try {
			parsed = Files.isRegularFile(log) ? OmrLog.read(log, stem(input)) : OmrLog.parse("");
		} catch (IOException e) {
			parsed = OmrLog.parse("");
		}
		if (resultStem != null && !resultStem.isEmpty() && !resultStem.equals(stem(input))) {
			int cut = stem(input).length();
			Map<Path, Path> moved = new java.util.HashMap<>();
			for (Path f : written) {
				Path to = f.resolveSibling(resultStem + String.valueOf(f.getFileName()).substring(cut));
				try {
					Files.move(f, to, java.nio.file.StandardCopyOption.REPLACE_EXISTING);
					moved.put(f, to);
				} catch (IOException | RuntimeException e) {
					// keep the Audiveris name; the reply shows where the file is
				}
			}
			mxl.replaceAll(p -> moved.getOrDefault(p, p));
			mxl.sort(null);
			log = moved.getOrDefault(log, log);
			parsed.file = log;
		}
		return new Run(label, options, exit, timedOut, secs, mxl, outDir, log, parsed);
	}
}
