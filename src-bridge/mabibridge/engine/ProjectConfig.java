package mabibridge.engine;

import java.io.IOException;
import java.net.URISyntaxException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;

/**
 * Optional project file {@value #FILE} (0.6.2). The same rules are implemented in mabi-ear ({@code mabiear/io.py}).
 *
 * <p>Lookup (first match wins): system property {@value #PROPERTY} or environment variable {@value #ENV} (a file path,
 * or {@code none} to switch the lookup off); otherwise the nearest {@value #FILE} in the folder of the code
 * (the jar's folder, or the classes folder) or one of its parents. Without a file: no project protection and the
 * install-local default output folders.</p>
 *
 * <p>The working directory is never searched (0.8.0). An MCP client starts the server in whatever folder the user
 * opened, which may be a repository downloaded from anywhere; a project file there could move the default output
 * folders. Before 0.8.0 the lookup continued upwards from the working directory.</p>
 *
 * <p>Format: UTF-8 text, {@code key = value} per line, {@code #} or {@code !} comments. No escapes: backslashes are
 * literal, so Windows paths can be written as they are. Paths are absolute or relative to the file's folder.</p>
 * <ul>
 * <li>{@code render.dir} — default {@code render_wav} folder of the bridge</li>
 * <li>{@code analysis.dir} — default output folder of mabi-ear</li>
 * <li>{@code protect} (several paths separated by {@code ;}) and {@code protect.<anything>} (one path each) —
 * folders both servers never write into</li>
 * </ul>
 */
public final class ProjectConfig {

	public static final String FILE = "mabibridge-project.properties";
	public static final String PROPERTY = "mabibridge.project";
	public static final String ENV = "MABIBRIDGE_PROJECT";

	/**
	 * A loaded project file. Paths are absolute and normalized ({@link PathSetting}); null when the key is absent.
	 * {@code errors}: protect entries that name no usable folder. Any error stops the start of both servers
	 * ({@link #startProblem}): a protection that silently protects nothing is what must never happen.
	 */
	public record Loaded(Path file, Path renderDir, Path analysisDir, List<Path> protect, List<String> warnings,
			List<String> errors) {
		public Loaded {
			protect = List.copyOf(protect);
			warnings = List.copyOf(warnings);
			errors = List.copyOf(errors);
		}

		public Loaded(Path file, Path renderDir, Path analysisDir, List<Path> protect, List<String> warnings) {
			this(file, renderDir, analysisDir, protect, warnings, List.of());
		}
	}

	private ProjectConfig() {}

	/** The project file for this process, or null. Not cached: tests change the property. */
	public static Loaded find() {
		Path f = locate(System.getProperty(PROPERTY), System.getenv(ENV), codeDir());
		return f == null ? null : load(f);
	}

	/**
	 * Testable lookup. Returns the file or null. An explicit path that does not exist is returned anyway ({@link
	 * #startProblem} refuses it).
	 *
	 * @throws IllegalArgumentException when the explicit setting is a relative path ({@link #explicitProblem})
	 */
	static Path locate(String prop, String env, Path codeDir) {
		String explicit = prop != null && !prop.isBlank() ? prop : env;
		if (explicit != null && !explicit.isBlank()) {
			if (isNone(explicit)) {
				return null;
			}
			String problem = explicitProblem(prop, env);
			if (problem != null) {
				throw new IllegalArgumentException(problem);
			}
			return PathSetting.full(ENV, explicit, EXAMPLE);
		}
		for (Path p = codeDir; p != null; p = p.getParent()) {
			Path f = p.resolve(FILE);
			if (Files.isRegularFile(f)) {
				return f.toAbsolutePath().normalize();
			}
		}
		return null;
	}

	/**
	 * Why the explicit setting cannot be used, or null. It must be {@code none} or a full path: a relative value used to
	 * mean "relative to the folder the server was started in", which is whatever folder an agent app opened, so a
	 * relative value is refused at start-up instead of being resolved against some folder (0.8.0): resolved
	 * against {@code bridge\runtime} it would find nothing, and the server would run without the protected folders.
	 */
	public static String explicitProblem(String prop, String env) {
		boolean fromProp = prop != null && !prop.isBlank();
		String explicit = fromProp ? prop : env;
		if (explicit == null || explicit.isBlank()) {
			return null;
		}
		if (isNone(explicit)) {
			return null;
		}
		String name = fromProp ? "-D" + PROPERTY : ENV;
		try {
			PathSetting.full(name, explicit, EXAMPLE);
			return null;
		} catch (PathSetting.Bad e) {
			return e.relative()
					? name + " must be a full path such as " + EXAMPLE + " (or none), got: " + unquote(explicit.strip()).strip()
					: e.getMessage();
		}
	}

	static final String EXAMPLE = "C:\\Songs\\" + FILE;

	private static boolean isNone(String explicit) {
		return "none".equalsIgnoreCase(unquote(explicit.strip()).strip());
	}

	/**
	 * Why the servers must not start with this process's project file, or null: the file named by {@value #ENV} (or
	 * {@value #PROPERTY}) is missing or cannot be read (0.8.0: it used to warn and run without its protected folders),
	 * or a protect entry names no usable folder. Part of the bridge's start-up checks
	 * ({@code Main.envProblem}); mabi-ear has the same rule.
	 */
	public static String startProblem() {
		Loaded l;
		try {
			l = find();
		} catch (IllegalArgumentException e) {
			return e.getMessage();
		}
		if (l == null) {
			return null;
		}
		String prop = System.getProperty(PROPERTY);
		String explicit = prop != null && !prop.isBlank() ? prop : System.getenv(ENV);
		if (explicit != null && !explicit.isBlank()) {
			String p = explicitFileProblem(prop != null && !prop.isBlank() ? "-D" + PROPERTY : ENV, l.file());
			if (p != null) {
				return p;
			}
		}
		return l.errors().isEmpty() ? null : l.errors().get(0);
	}

	/**
	 * Why a project file named explicitly cannot be used, or null: it does not exist, is not a regular file, or cannot
	 * be read as UTF-8 text (the same read as {@link #load}). Its protected folders would silently protect nothing.
	 */
	static String explicitFileProblem(String name, Path f) {
		String fix = ": fix the path, or set " + ENV + "=none to run without a project file";
		if (!Files.exists(f)) {
			return name + " names a project file that does not exist: " + f + fix;
		}
		if (!Files.isRegularFile(f)) {
			return name + " names something that is not a file: " + f + fix;
		}
		try {
			Files.readAllLines(f, StandardCharsets.UTF_8);
		} catch (IOException | RuntimeException e) {
			return name + " names a project file that cannot be read: " + f + " (" + e.getClass().getSimpleName()
					+ ")" + fix;
		}
		return null;
	}

	/** {@link #explicitProblem} for this process. */
	public static String explicitProblem() {
		return explicitProblem(System.getProperty(PROPERTY), System.getenv(ENV));
	}

	/**
	 * The project file that 0.7.x would have used and 0.8.0 does not, or null. 0.7.x looked above the install
	 * folder first and then in the starting folder and its parents; 0.8.0 no longer searches the starting folder. So the
	 * answer is non-null only when nothing is set explicitly, nothing is found above the install folder, and a file
	 * exists in the starting folder or above it. Only local drive paths are looked at (a network starting folder is not
	 * searched), and nothing in the file is read.
	 */
	static Path legacyCandidate(String prop, String env, Path codeDir, WorkDir.State start) {
		String explicit = prop != null && !prop.isBlank() ? prop : env;
		if (explicit != null && !explicit.isBlank()) {
			return null;
		}
		if (locate(null, null, codeDir) != null || start == null || !start.known()) {
			return null;
		}
		Path dir = start.dir().toAbsolutePath().normalize();
		if (!PathGuard.isLocalRoot(dir)) {
			return null;
		}
		for (Path p = dir; p != null; p = p.getParent()) {
			Path f = p.resolve(FILE);
			if (Files.isRegularFile(f)) {
				return f.toAbsolutePath().normalize();
			}
		}
		return null;
	}

	/** {@link #legacyCandidate} for this process. */
	public static Path unusedLegacyFile() {
		return legacyCandidate(System.getProperty(PROPERTY), System.getenv(ENV), codeDir(), WorkDir.state());
	}

	/** The start-log line for {@link #unusedLegacyFile} (English, like the rest of the start log). */
	public static String legacyLogLine(Path file) {
		return "project file NOT used: " + file + " - 0.7.x read a project file in the starting folder or above it; 0.8.0"
				+ " reads one only from " + ENV + " or above the install folder. Its protected folders are not protected"
				+ " now, so the tools that write files refuse until the user chooses: " + ENV + "=" + file
				+ " to use it, or " + ENV + "=none to ignore it (set it where the MCP client starts the server, then restart)";
	}

	/** The one-line reply of a refused write (Korean, like the other tool messages). */
	public static String legacyReply(Path file) {
		return "프로젝트 파일을 읽지 않음: " + file + " — 0.8.0부터 서버를 띄운 폴더와 그 위의 " + FILE + "은 읽지 않는다(0.7은 읽었다). "
				+ "그 파일의 보호 폴더가 지금은 보호되지 않으므로 파일을 쓰는 도구를 멈춘다. 사용자에게 알리고, 그 파일을 쓰려면 "
				+ ENV + "=" + file + ", 무시하려면 " + ENV + "=none으로 서버 등록을 고친 뒤 다시 시작하게 할 것";
	}

	/** How a loaded file was found: the explicit setting, or above the install (code) folder. */
	public static String foundVia(Loaded l) {
		if (l == null) {
			return "none";
		}
		String prop = System.getProperty(PROPERTY);
		String env = System.getenv(ENV);
		if ((prop != null && !prop.isBlank()) || (env != null && !env.isBlank())) {
			return PROPERTY + " / " + ENV;
		}
		return "above the install folder";
	}

	/** Folder of the bridge classes (the jar's folder, or the classes folder itself). */
	static Path codeDir() {
		try {
			Path code = Path.of(ProjectConfig.class.getProtectionDomain().getCodeSource().getLocation().toURI())
					.toAbsolutePath();
			return Files.isDirectory(code) ? code : code.getParent();
		} catch (URISyntaxException | RuntimeException e) {
			return null;
		}
	}

	/** Parse a project file. A missing or unreadable file gives an empty configuration with a warning. */
	public static Loaded load(Path file) {
		List<String> warn = new ArrayList<>();
		List<String> errors = new ArrayList<>();
		List<Path> protect = new ArrayList<>();
		Path render = null;
		Path analysis = null;
		Path base = file.toAbsolutePath().normalize().getParent();
		List<String> lines;
		try {
			lines = Files.readAllLines(file, StandardCharsets.UTF_8);
		} catch (IOException | RuntimeException e) {
			warn.add("project file not readable: " + file + " : " + e);
			return new Loaded(file, null, null, protect, warn);
		}
		int n = 0;
		for (String raw : lines) {
			n++;
			String line = raw.startsWith("﻿") ? raw.substring(1) : raw;
			String t = line.strip();
			if (t.isEmpty() || t.startsWith("#") || t.startsWith("!")) {
				continue;
			}
			int eq = t.indexOf('=');
			if (eq <= 0) {
				warn.add(FILE + ":" + n + ": no key = value, ignored");
				continue;
			}
			String key = t.substring(0, eq).strip().toLowerCase(Locale.ROOT);
			String value = t.substring(eq + 1).strip();
			String where = FILE + ":" + n + ": " + key;
			if (key.equals("render.dir") || key.equals("analysis.dir")) {
				try {
					Path p = resolve(base, where, value);
					if (key.equals("render.dir")) {
						render = p;
					} else {
						analysis = p;
					}
				} catch (PathSetting.Bad e) {
					warn.add(e.getMessage() + " - ignored");
				}
			} else if (key.equals("protect") || key.startsWith("protect.")) {
				// a blank entry names nothing and is skipped; an entry that names no usable folder stops the start
				for (String part : key.equals("protect") ? value.split(";") : new String[] { value }) {
					try {
						add(protect, resolve(base, where, part));
					} catch (PathSetting.Bad e) {
						errors.add(e.getMessage() + " - that folder would not be protected: fix or remove the entry");
					}
				}
			} else {
				warn.add(FILE + ":" + n + ": unknown key " + key + ", ignored");
			}
		}
		return new Loaded(file, render, analysis, protect, warn, errors);
	}

	private static void add(List<Path> l, Path p) {
		if (p != null && !l.contains(p)) {
			l.add(p);
		}
	}

	/** A path value of the file through {@link PathSetting} (relative to the file's folder), or null when blank. */
	private static Path resolve(Path base, String where, String value) {
		if (unquote(value.strip()).isBlank()) {
			return null;
		}
		return PathSetting.of(where, value, base, "");
	}

	private static String unquote(String s) {
		return s.length() >= 2 && s.startsWith("\"") && s.endsWith("\"") ? s.substring(1, s.length() - 1) : s;
	}
}
