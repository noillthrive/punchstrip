package mabibridge.engine;

import java.nio.file.Files;
import java.nio.file.InvalidPathException;
import java.nio.file.Path;

/**
 * The folder that relative path arguments are resolved against (0.8.0).
 *
 * <p>{@code run-bridge.cmd} starts the JVM in {@code bridge\runtime} of the install, never in the folder the MCP
 * client chose: that folder may be a repository downloaded from anywhere, and the JVM, MabiIcco and the bridge must
 * not read anything from it (MabiIcco looks up {@code properties\*.properties} relative to the working directory, the
 * JVM warns about {@code .hotspotrc}, Windows searches it for DLLs). A relative path in a tool argument still means
 * "relative to where the server was started", as before. That is a data path chosen by the caller, checked by
 * {@link PathGuard} like any other; nothing is loaded from it.</p>
 *
 * <p>How the starting folder reaches the JVM: the launcher puts it in the environment variable
 * {@value #LAUNCHER_ENV} and passes only the ASCII name of that variable as {@code -D}{@value #FROM_ENV}. Windows hands
 * the environment to a program as UTF-16, so any folder name arrives intact; java.exe receives its command line in the
 * ANSI code page instead, where an en dash, {@code é}, an emoji or (on a non-Korean PC) Hangul turn into {@code ?}.
 * The variable is read only when the launcher names it, so a stale copy inherited by a process started some other way
 * is never used.</p>
 *
 * <p>Order: {@code -D}{@value #PROPERTY} (an explicit folder: tests, direct callers), else the variable named by
 * {@code -D}{@value #FROM_ENV}, else the process's working directory (no launcher: {@code java -cp ...} started in the
 * user's own folder). When the first or second source is given but does not name an existing absolute folder, the
 * starting folder is <b>unknown</b>: {@link #absolute} refuses every relative path with BAD_PATH instead of guessing
 * (falling back to {@code bridge\runtime} would put relative writes into the install without a word).</p>
 */
public final class WorkDir {

	/** An explicit starting folder (tests, direct callers). */
	public static final String PROPERTY = "mabibridge.workdir";
	/** The name of the environment variable that holds the starting folder (set by the launcher). */
	public static final String FROM_ENV = "mabibridge.workdir.env";
	/** The variable the punchstrip launchers set (the shared launcher prelude). */
	public static final String LAUNCHER_ENV = "PUNCHSTRIP_START_DIR";

	/** The starting folder, or why it is unknown. Exactly one of {@code dir} and {@code problem} is null. */
	public record State(Path dir, String source, String problem) {
		public boolean known() {
			return dir != null;
		}
	}

	private WorkDir() {
	}

	/** Where the starting folder comes from and whether it is usable (read again on each call: cheap, and tests change it). */
	public static State state() {
		String prop = System.getProperty(PROPERTY);
		if (prop != null) {
			return check(prop, "-D" + PROPERTY);
		}
		String envName = System.getProperty(FROM_ENV);
		if (envName != null) {
			String name = envName.strip();
			if (name.isEmpty()) {
				return new State(null, "-D" + FROM_ENV, "-D" + FROM_ENV + " is empty");
			}
			String v = System.getenv(name);
			if (v == null) {
				return new State(null, name, "the environment variable " + name + " is not set");
			}
			return check(v, name);
		}
		return new State(Path.of("").toAbsolutePath().normalize(), "the process folder", null);
	}

	private static State check(String raw, String source) {
		String v = raw.strip();
		if (v.length() >= 2 && v.startsWith("\"") && v.endsWith("\"")) {
			v = v.substring(1, v.length() - 1);
		}
		if (v.isEmpty()) {
			return new State(null, source, source + " is empty");
		}
		Path p;
		try {
			p = Path.of(v);
		} catch (InvalidPathException e) {
			return new State(null, source, source + " is not a usable path (" + e.getReason() + "): " + v);
		}
		if (!p.isAbsolute()) {
			return new State(null, source, source + " is not an absolute path: " + v);
		}
		p = p.normalize();
		if (!Files.isDirectory(p)) {
			return new State(null, source, source + " is not an existing folder: " + p);
		}
		return new State(p, source, null);
	}

	/**
	 * The base folder for relative paths, absolute and normalized.
	 *
	 * @throws EngineException BAD_PATH when the starting folder is unknown (see {@link #state()})
	 */
	public static Path get() {
		State s = state();
		if (!s.known()) {
			throw unknown(s, null);
		}
		return s.dir();
	}

	/**
	 * {@code p} as an absolute path: unchanged when absolute, else resolved against {@link #get()}.
	 *
	 * @throws EngineException BAD_PATH for a relative path when the starting folder is unknown
	 */
	public static Path absolute(Path p) {
		if (p.isAbsolute()) {
			return p;
		}
		State s = state();
		if (!s.known()) {
			throw unknown(s, p);
		}
		return s.dir().resolve(p).toAbsolutePath();
	}

	/** One line for the start log. */
	public static String describe() {
		State s = state();
		return s.known() ? s.dir() + " (from " + s.source() + ")"
				: "unknown (" + s.problem() + ") — relative paths in tool arguments are refused, absolute paths work";
	}

	private static EngineException unknown(State s, Path p) {
		return new EngineException(EngineException.BAD_PATH,
				"상대 경로의 기준인 '서버를 띄운 폴더'를 알 수 없어 상대 경로를 쓰지 않음(" + s.problem() + ") — 절대 경로(C:\\…)를 쓸 것"
						+ (p == null ? "" : ": " + p),
				EngineException.details("path", p == null ? "" : p.toString(), "start_folder_problem", s.problem()));
	}
}
