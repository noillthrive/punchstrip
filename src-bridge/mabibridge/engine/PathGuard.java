package mabibridge.engine;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.regex.Pattern;

/**
 * The one guard every path from a tool argument goes through (0.8.0).
 *
 * <ol>
 * <li>{@link #requireLocal}: before any file-system access, the absolute path must start at a local drive letter
 * ({@code C:\}). UNC paths ({@code \\host\share\…}, including loopback spellings such as {@code \\localhost\C$\…}) are
 * refused with {@link #NETWORK_PATH} unless the server was started with {@value #FLAG} or the environment variable
 * {@value #ENV}{@code =1}. This applies to reads too: opening a UNC path makes Windows sign in to that host over SMB,
 * which hands the user's NTLM hash to a host the caller chose. Names Windows treats as devices ({@code NUL},
 * {@code CON}, {@code COM1}, … with or without an extension) are refused as BAD_PATH.</li>
 * <li>{@link #protectedBy}: a write target is inside a protected folder when its nearest existing ancestor, or any
 * ancestor above it, is the same file as a protected folder ({@link Files#isSameFile}: volume serial number and file
 * index on Windows). Spelling does not matter: UNC loopback, {@code subst} drives, junctions, symbolic links, 8.3 short
 * names, trailing dots and case are all the same folder. The older string comparison after {@code toRealPath()} stays
 * as a first layer and as the fallback when a protected folder does not exist yet.</li>
 * </ol>
 *
 * <p>Not covered: a hard link to a single file that the user made by hand (no tool can create links), and changes to
 * the file system by another program between the check and the write.</p>
 */
public final class PathGuard {

	/** Error code for a path whose root is not a local drive letter. */
	public static final String NETWORK_PATH = "NETWORK_PATH";
	/** Environment variable that allows network (UNC) paths: {@code 1}, {@code true}, {@code yes} or {@code on}. */
	public static final String ENV = "MABIBRIDGE_ALLOW_NETWORK_PATHS";
	/** Server command-line flag with the same effect as {@value #ENV}. */
	public static final String FLAG = "--allow-network-paths";

	static final boolean WINDOWS = System.getProperty("os.name", "").toLowerCase(Locale.ROOT).contains("win");

	private static final Pattern DRIVE_ROOT = Pattern.compile("[A-Za-z]:\\\\");
	private static final Pattern DEVICE = Pattern.compile("(CON|PRN|AUX|NUL|COM[0-9\u00b9\u00b2\u00b3]|LPT[0-9\u00b9\u00b2\u00b3]|CONIN\\$|CONOUT\\$|CLOCK\\$)");
	private static final Set<String> YES = Set.of("1", "true", "yes", "on");

	private PathGuard() {
	}

	/** True when {@code env} opts in to network paths ({@value #ENV}). */
	public static boolean envAllows(Map<String, String> env) {
		String v = env == null ? null : env.get(ENV);
		return v != null && YES.contains(v.trim().toLowerCase(Locale.ROOT));
	}

	/**
	 * Absolute, normalised form of {@code p}, refused when its root is not a local drive letter (unless {@code
	 * allowNetwork}) or when a name is a Windows device name. Touches no file.
	 *
	 * @param arg tool argument name for the message, or null
	 */
	public static Path requireLocal(Path p, boolean allowNetwork, String arg) {
		Path abs = WorkDir.absolute(p).normalize();
		if (!allowNetwork && !isLocalRoot(abs)) {
			throw new EngineException(NETWORK_PATH,
					(arg == null ? "" : arg + ": ") + "네트워크 경로(\\\\host\\share)는 쓰지 않음 — 로컬 드라이브 경로(C:\\…)를 쓸 것. "
							+ "공유 폴더에서 일해야 하면 서버를 " + FLAG + " 또는 환경 변수 " + ENV + "=1로 띄운다: " + abs,
					EngineException.details("path", abs.toString(), "root", String.valueOf(abs.getRoot()), "opt_in",
							ENV + "=1 or " + FLAG));
		}
		String dev = deviceName(abs);
		if (dev != null) {
			throw new EngineException(EngineException.BAD_PATH,
					(arg == null ? "" : arg + ": ") + "Windows 장치 이름(" + dev + ")은 파일 이름으로 쓰지 않음: " + abs,
					EngineException.details("path", abs.toString(), "device_name", dev));
		}
		return abs;
	}

	/** Windows: the root is {@code X:\}. Elsewhere: the root is {@code /}. */
	public static boolean isLocalRoot(Path abs) {
		Path root = abs.getRoot();
		if (root == null) {
			return false;
		}
		if (WINDOWS) {
			return DRIVE_ROOT.matcher(root.toString()).matches();
		}
		return "/".equals(root.toString());
	}

	/** The first name in {@code abs} that Windows maps to a device, or null (always null off Windows). */
	static String deviceName(Path abs) {
		if (!WINDOWS) {
			return null;
		}
		for (Path n : abs) {
			String s = n.toString();
			int dot = s.indexOf('.');
			String base = (dot >= 0 ? s.substring(0, dot) : s).replaceAll("[ .]+$", "").toUpperCase(Locale.ROOT);
			if (DEVICE.matcher(base).matches()) {
				return n.toString();
			}
		}
		return null;
	}

	/**
	 * The protected folder that contains {@code target} (or is it), or null. First the string comparison of real paths
	 * (case-insensitive), then file identity: every existing ancestor of the target, and of its real path, is compared
	 * with every existing protected folder by {@link Files#isSameFile}.
	 */
	public static Path protectedBy(Path target, List<Path> dirs) {
		if (dirs.isEmpty()) {
			return null;
		}
		Path abs = target.toAbsolutePath().normalize();
		String t = canonical(abs);
		List<Path> existing = new ArrayList<>();
		for (Path d : dirs) {
			String dd = canonical(d);
			if (t.equals(dd) || t.startsWith(dd.endsWith(java.io.File.separator) ? dd : dd + java.io.File.separator)) {
				return d;
			}
			Path da = d.toAbsolutePath().normalize();
			if (Files.exists(da)) {
				existing.add(d);
			}
		}
		if (existing.isEmpty()) {
			return null;
		}
		Path near = nearestExisting(abs);
		List<Path> starts = new ArrayList<>();
		if (near != null) {
			starts.add(near);
			try {
				Path real = near.toRealPath();
				if (!real.equals(near)) {
					starts.add(real);
				}
			} catch (IOException | SecurityException e) {
				// the identity walk below still runs on the spelled path
			}
		}
		for (Path s : starts) {
			for (Path x = s; x != null; x = x.getParent()) {
				for (Path d : existing) {
					if (sameFile(x, d)) {
						return d;
					}
				}
			}
		}
		return null;
	}

	/** {@code abs} itself or its nearest ancestor that exists; null when none does. */
	static Path nearestExisting(Path abs) {
		Path x = abs;
		while (x != null && !Files.exists(x)) {
			x = x.getParent();
		}
		return x;
	}

	/** File identity; when the file system cannot tell, the canonical strings decide. */
	static boolean sameFile(Path a, Path b) {
		try {
			return Files.isSameFile(a, b);
		} catch (IOException | SecurityException e) {
			return canonical(a).equals(canonical(b));
		}
	}

	/** Lower-case path with its existing part resolved by {@code toRealPath()} and the rest appended. */
	public static String canonical(Path p) {
		Path abs = p.toAbsolutePath().normalize();
		Path existing = abs;
		Path rest = null;
		while (existing != null && !Files.exists(existing)) {
			Path name = existing.getFileName();
			if (name == null) {
				break; // a root that does not exist (for example a drive letter nobody uses)
			}
			rest = (rest == null) ? name : name.resolve(rest);
			existing = existing.getParent();
		}
		Path base = abs;
		if (existing != null) {
			try {
				base = existing.toRealPath();
				if (rest != null) {
					base = base.resolve(rest);
				}
			} catch (IOException e) {
				base = abs;
			}
		}
		return base.normalize().toString().toLowerCase(Locale.ROOT);
	}
}
