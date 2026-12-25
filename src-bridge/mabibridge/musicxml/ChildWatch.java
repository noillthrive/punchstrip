package mabibridge.musicxml;

import java.io.File;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.Optional;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;

/**
 * Child programs never outlive the bridge.
 *
 * <ul>
 * <li>While the server runs: a timeout, a cancelled call or the end of stdin stops the child's whole process tree
 * ({@link #killTree}); a shutdown hook does the same for every child still running when the JVM exits normally.</li>
 * <li>When the server is killed hard (an MCP client that ends it with TerminateProcess runs no shutdown hook), a small
 * watcher process started next to each child ({@code java -cp <bridge jar> mabibridge.musicxml.ChildWatch <server pid>
 * <child pid> <home> <child start>}) sees the server gone, stops the child's tree and removes the child's home folder,
 * which the server made for that call and is therefore provably its own. The child is identified by its PID and its
 * start time: if the child had already ended and Windows gave its PID to another process, the start
 * times differ and the watcher leaves that process alone. The watcher is the server's own java.exe, runs in the
 * server's working folder (bridge\runtime), writes nothing to the server's stdout, and ends with the child.</li>
 * </ul>
 */
public final class ChildWatch {

	/** Running children and the home folder made for each (null when none). */
	private static final Map<ProcessHandle, Optional<Path>> LIVE = new ConcurrentHashMap<>();

	static {
		Runtime.getRuntime().addShutdownHook(new Thread(() -> LIVE.forEach((h, home) -> {
			killTreeAndWait(h, 10_000);
			home.ifPresent(d -> deleteTreeRetrying(d, 3_000));
		}), "child-watch-hook"));
	}

	private ChildWatch() {
	}

	/** Track a running child: killed by the shutdown hook, and by a watcher if the server is killed hard. */
	static Process watch(Process p, Path home) {
		LIVE.put(p.toHandle(), Optional.ofNullable(home));
		startWatcher(p.pid(), startMillis(p.toHandle()), home);
		return p;
	}

	static void done(Process p) {
		LIVE.remove(p.toHandle());
	}

	/** Stop {@code h} and every process it started (descendants first); returns them all. */
	public static List<ProcessHandle> killTree(ProcessHandle h) {
		List<ProcessHandle> d = new ArrayList<>();
		h.descendants().forEach(d::add);
		for (ProcessHandle x : d) {
			x.destroyForcibly();
		}
		h.destroyForcibly();
		d.add(h);
		return d;
	}

	/** {@link #killTree}, then wait up to {@code millis} until every one of them has exited (files are released). */
	public static void killTreeAndWait(ProcessHandle h, long millis) {
		long end = System.currentTimeMillis() + millis;
		for (ProcessHandle x : killTree(h)) {
			long left = end - System.currentTimeMillis();
			if (left <= 0) {
				return;
			}
			try {
				x.onExit().get(left, java.util.concurrent.TimeUnit.MILLISECONDS);
			} catch (Exception e) {
				// gone already, or still going after the wait: nothing more to do here
			}
		}
	}

	/** Started by {@link #watch}; a failure to start only loses the hard-kill guard (logged on stderr). */
	private static void startWatcher(long childPid, String childStart, Path home) {
		if ("false".equals(System.getProperty("mabibridge.childwatch"))) {
			return;
		}
		try {
			Optional<String> java = ProcessHandle.current().info().command();
			String jar = codePath();
			if (java.isEmpty() || jar == null) {
				return;
			}
			List<String> cmd = List.of(java.get(), "-Xmx32m", "-XX:TieredStopAtLevel=1", "-XX:+UseSerialGC", "-cp", jar,
					ChildWatch.class.getName(), Long.toString(ProcessHandle.current().pid()), Long.toString(childPid),
					home == null ? "-" : home.toString(), childStart);
			ProcessBuilder pb = new ProcessBuilder(cmd);
			pb.directory(new File(System.getProperty("user.dir")));
			pb.redirectOutput(ProcessBuilder.Redirect.DISCARD);
			pb.redirectError(ProcessBuilder.Redirect.DISCARD);
			pb.redirectInput(ProcessBuilder.Redirect.PIPE);
			pb.environment().remove("JAVA_TOOL_OPTIONS");
			pb.environment().remove("_JAVA_OPTIONS");
			pb.environment().remove("JDK_JAVA_OPTIONS");
			pb.start().getOutputStream().close();
		} catch (IOException | RuntimeException e) {
			System.err.println("[bridge] child watcher not started (a hard kill of the server would leave the child running): " + e);
		}
	}

	private static String codePath() {
		try {
			return Path.of(ChildWatch.class.getProtectionDomain().getCodeSource().getLocation().toURI()).toString();
		} catch (Exception e) {
			return null;
		}
	}

	/** A process's start time in epoch milliseconds, or {@code "-"} when the system does not tell. */
	public static String startMillis(ProcessHandle h) {
		return h.info().startInstant().map(i -> Long.toString(i.toEpochMilli())).orElse("-");
	}

	/**
	 * {@code java -cp <bridge jar> mabibridge.musicxml.ChildWatch <server pid> <child pid> <home or -> <child start or ->}.
	 * The child is acted on only while the process with that PID has that start time ({@link #startMillis}); with
	 * {@code -} (the system gave no start time when the child was started) the PID alone is used.
	 */
	public static void main(String[] a) throws InterruptedException {
		if (a.length != 4) {
			return;
		}
		Optional<ProcessHandle> server = ProcessHandle.of(Long.parseLong(a[0]));
		Optional<ProcessHandle> child = ProcessHandle.of(Long.parseLong(a[1]));
		if (child.isEmpty() || !sameStart(child.get(), a[3])) {
			return; // the child has ended, and the PID may belong to another process now
		}
		ProcessHandle c = child.get();
		while (c.isAlive()) {
			if (server.isEmpty() || !server.get().isAlive()) {
				killTreeAndWait(c, 20_000);
				if (!"-".equals(a[2])) {
					deleteTreeRetrying(Path.of(a[2]), 10_000);
				}
				return;
			}
			Thread.sleep(500);
		}
	}

	/** True when {@code h} started at {@code start} ({@link #startMillis}), or when no start time was given. */
	static boolean sameStart(ProcessHandle h, String start) {
		return "-".equals(start) || start.equals(startMillis(h));
	}

	/** For tests: true when no tracked child is alive. */
	static boolean noneAlive() {
		LIVE.keySet().removeIf(h -> !h.isAlive());
		return LIVE.isEmpty();
	}

	/** {@link #deleteTree}, tried again for up to {@code millis} while Windows still holds a file in it. */
	public static void deleteTreeRetrying(Path home, long millis) {
		long end = System.currentTimeMillis() + millis;
		while (true) {
			deleteTree(home);
			if (!Files.exists(home, java.nio.file.LinkOption.NOFOLLOW_LINKS) || System.currentTimeMillis() >= end) {
				return;
			}
			try {
				Thread.sleep(250);
			} catch (InterruptedException e) {
				Thread.currentThread().interrupt();
				return;
			}
		}
	}

	/**
	 * Remove a folder tree this server made, never following a link: a symbolic link or junction inside it is removed
	 * as a link, what it points to is left alone. Errors leave the rest in place.
	 */
	public static void deleteTree(Path home) {
		try {
			java.nio.file.attribute.BasicFileAttributes at = Files.readAttributes(home,
					java.nio.file.attribute.BasicFileAttributes.class, java.nio.file.LinkOption.NOFOLLOW_LINKS);
			if (at.isSymbolicLink() || at.isOther() || !at.isDirectory()) {
				Files.deleteIfExists(home);
				return;
			}
			try (var l = Files.list(home)) {
				for (Path p : (Iterable<Path>) l::iterator) {
					java.nio.file.attribute.BasicFileAttributes pa = Files.readAttributes(p,
							java.nio.file.attribute.BasicFileAttributes.class, java.nio.file.LinkOption.NOFOLLOW_LINKS);
					if (pa.isDirectory() && !pa.isSymbolicLink() && !pa.isOther()) {
						deleteTree(p);
					} else {
						Files.deleteIfExists(p);       // a file, a symbolic link or a junction (the link itself)
					}
				}
			}
			Files.deleteIfExists(home);
		} catch (IOException | RuntimeException e) {
			// left in place
		}
	}
}
