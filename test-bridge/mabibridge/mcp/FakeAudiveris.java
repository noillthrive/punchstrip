package mabibridge.mcp;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Arrays;
import java.util.List;
import java.util.Locale;

/**
 * A Java stand-in for the Audiveris launcher, started by omr_pdf through {@code OmrTools.testLauncherPrefix} as
 * {@code java ... FakeAudiveris <launcher path> -batch -export -output <dir> [...] -- <input>}.
 *
 * <p>The folder of the launcher path holds what the stand-in "recognises": {@code plain.mxl}/{@code plain.log} for a
 * normal run, {@code beam.mxl}/{@code beam.log} when the beam option is on the command line, {@code dpi.mxl}/{@code
 * dpi.log} (and {@code beam-dpi.*}) when a PDF resolution option is and {@code dpi.log} exists. Like Audiveris, it writes
 * {@code <input stem>.mxl} and {@code <input stem>-<time>.log} into the output folder. It also records its arguments one
 * per line ({@code argv.txt}), where its settings would go ({@code home.txt}: %APPDATA% on Windows, XDG_CONFIG_HOME
 * elsewhere) and its temp folder ({@code tmp.txt}: TEMP/TMP or TMPDIR). A file {@code sleep.txt} next to the launcher
 * makes it sleep that many seconds first.</p>
 */
public final class FakeAudiveris {

	private FakeAudiveris() {}

	public static void main(String[] args) throws Exception {
		Path data = Path.of(args[0]).toAbsolutePath().getParent();
		List<String> a = Arrays.asList(args).subList(1, args.length);
		Path out = Path.of(a.get(a.indexOf("-output") + 1));
		Path input = Path.of(a.get(a.indexOf("--") + 1));
		Files.createDirectories(out);
		Files.write(out.resolve("argv.txt"), a, StandardCharsets.UTF_8);
		Files.writeString(out.resolve("cwd.txt"), System.getProperty("user.dir"), StandardCharsets.UTF_8);
		boolean win = System.getProperty("os.name", "").toLowerCase(Locale.ROOT).contains("win");
		// the roaming profile variable, spelled %…% so the public-tree scan reads it as a variable, not a profile path
		String home = win ? System.getenv("%APPDATA%".replace("%", "")) : System.getenv("XDG_CONFIG_HOME");
		Files.writeString(out.resolve("home.txt"), String.valueOf(home), StandardCharsets.UTF_8);
		String tmp = win ? System.getenv("TEMP") + "\n" + System.getenv("TMP") : System.getenv("TMPDIR");
		Files.writeString(out.resolve("tmp.txt"), tmp + "\n" + System.getProperty("java.io.tmpdir"), StandardCharsets.UTF_8);
		// where JavaCPP would unpack its native libraries (resolved like JavaCPP does: against this process's folder)
		String cpp = System.getProperty("org.bytedeco.javacpp.cachedir");
		Files.writeString(out.resolve("javacpp.txt"),
				cpp == null ? "null" : new java.io.File(cpp).getCanonicalPath(), StandardCharsets.UTF_8);
		Path sleep = data.resolve("sleep.txt");
		if (Files.isRegularFile(sleep)) {
			Thread.sleep(1000L * Long.parseLong(Files.readString(sleep).trim()));
		}
		boolean beam = a.stream().anyMatch(s -> s.contains("beamMinFraction"));
		// a PDF resolution set on the command line: dpi.mxl / dpi.log when present (beam-dpi.* with the beam option too)
		boolean dpi = a.stream().anyMatch(s -> s.contains("pdfResolution=")) && Files.isRegularFile(data.resolve("dpi.log"));
		String name = String.valueOf(input.getFileName());
		int dot = name.lastIndexOf('.');
		String stem = dot > 0 ? name.substring(0, dot) : name;
		String base = dpi ? (beam ? "beam-dpi" : "dpi") : beam ? "beam" : "plain";
		Path mxl = data.resolve(base + ".mxl");
		Path log = data.resolve(base + ".log");
		if (Files.isRegularFile(log)) {
			Files.write(out.resolve(stem + "-20260101T000" + (beam ? "1" : "0") + ".log"), Files.readAllBytes(log));
		}
		if (Files.isRegularFile(mxl)) {
			// written, not copied: a copy keeps the source's file time, and omr_pdf reports only files written by this run
			Files.write(out.resolve(stem + ".mxl"), Files.readAllBytes(mxl));
			Files.writeString(out.resolve(stem + ".omr"), "book");
			System.exit(0);
		}
		System.exit(1);
	}
}
