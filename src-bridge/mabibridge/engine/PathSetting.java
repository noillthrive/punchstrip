package mabibridge.engine;

import java.nio.file.InvalidPathException;
import java.nio.file.Path;

/**
 * The one normalisation of every path-valued setting of the bridge: command-line options
 * ({@code --dls}, {@code --protect}, {@code --snapshots}, {@code --log}, {@code --render-dir}), environment variables
 * ({@code MABIBRIDGE_OUT}, {@code MABIBRIDGE_PROJECT}, {@code MABI_DLS}, {@code AUDIVERIS_APP}) and the keys of the
 * project file. The value this returns is the one used both for the start-up checks and for the effect, so a setting
 * can never pass a check in one spelling and act in another. mabi-ear has the same rule in {@code mabiear.io.path_setting}.
 *
 * <ol>
 * <li>Spaces around the value are dropped, then one pair of surrounding double quotes, then spaces again.</li>
 * <li>A double quote left inside, an empty value, or a value Java cannot read as a path is refused.</li>
 * <li>Windows: {@code /} becomes {@code \}, and trailing dots and spaces are dropped from every name, as Windows itself
 * does when it opens the path ({@code C:\Songs.} is the folder {@code C:\Songs}). A name that is nothing but dots and
 * spaces (other than {@code .} and {@code ..}) is refused.</li>
 * <li>Relative values are refused, or resolved against {@code base} where the setting allows it (project file keys
 * are relative to the file's folder). The result is absolute and normalised ({@code ..} and a trailing backslash
 * gone).</li>
 * </ol>
 */
public final class PathSetting {

	/** A setting value that names no usable path. The message is one line naming the setting and the value. */
	public static final class Bad extends IllegalArgumentException {
		private static final long serialVersionUID = 1L;
		private final boolean relative;

		Bad(String message, boolean relative) {
			super(message);
			this.relative = relative;
		}

		/** True when the only problem is that the value is relative. */
		public boolean relative() {
			return relative;
		}
	}

	static final boolean WINDOWS = PathGuard.WINDOWS;

	private PathSetting() {}

	/**
	 * {@code raw} as an absolute, normalised path.
	 *
	 * @param name    the setting's name for the message ({@code --protect}, {@code MABI_DLS}, {@code protect.1})
	 * @param raw     the value as given
	 * @param base    folder a relative value is resolved against, or null to refuse relative values
	 * @param example a full path that fits this setting, shown when a relative value is refused
	 * @throws Bad when the value names no usable path
	 */
	public static Path of(String name, String raw, Path base, String example) {
		String v = clean(name, raw);
		Path p;
		try {
			p = Path.of(v);
		} catch (InvalidPathException e) {
			throw new Bad(name + " is not a usable path (" + e.getReason() + "), got: " + raw, false);
		}
		if (!p.isAbsolute()) {
			if (base == null) {
				throw new Bad(name + " must be a full path such as " + example + " (a relative path would depend on the"
						+ " folder the server was started in), got: " + raw, true);
			}
			p = base.resolve(p);
		}
		return p.toAbsolutePath().normalize();
	}

	/** {@link #of} without a base: the value must be a full path. */
	public static Path full(String name, String raw, String example) {
		return of(name, raw, null, example);
	}

	/** Steps 1 to 3 of the class comment: the cleaned text, not yet a {@link Path}. */
	public static String clean(String name, String raw) {
		if (raw == null) {
			throw new Bad(name + " has no value", false);
		}
		String v = raw.strip();
		if (v.length() >= 2 && v.startsWith("\"") && v.endsWith("\"")) {
			v = v.substring(1, v.length() - 1).strip();
		}
		if (v.isEmpty()) {
			throw new Bad(name + " is empty, got: [" + raw + "]", false);
		}
		if (v.indexOf('"') >= 0) {
			throw new Bad(name + " has a quote character inside the path, got: " + raw, false);
		}
		return WINDOWS ? windowsNames(name, raw, v.replace('/', '\\')) : v;
	}

	/** Trailing dots and spaces dropped from every name; the drive, the UNC prefix and empty names stay as they are. */
	private static String windowsNames(String name, String raw, String v) {
		String[] parts = v.split("\\\\", -1);
		StringBuilder b = new StringBuilder(v.length());
		for (int i = 0; i < parts.length; i++) {
			String s = parts[i];
			if (i > 0) {
				b.append('\\');
			}
			if (s.isEmpty() || s.equals(".") || s.equals("..") || (i == 0 && s.length() == 2 && s.charAt(1) == ':')) {
				b.append(s);
				continue;
			}
			String t = s.replaceAll("[ .]+$", "");
			if (t.isEmpty()) {
				throw new Bad(name + " has a name that is only dots or spaces (" + s + "), got: " + raw, false);
			}
			b.append(t);
		}
		return b.toString();
	}
}
