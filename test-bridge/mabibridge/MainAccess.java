package mabibridge;

import java.nio.file.Path;
import java.util.List;

/** Test access to the package-private start-up helpers of {@link Main} for tests in other packages. */
public final class MainAccess {

	private MainAccess() {}

	/** The {@code --protect} list after parsing {@code option value}, exactly as the server uses it. */
	public static List<Path> protect(String option, String value) {
		return Main.Options.parse(new String[] { "serve", option, value }).protect;
	}

	public static String envProblem() {
		return Main.envProblem();
	}

	public static String checkOutEnv(String v) {
		return Main.checkOutEnv(v);
	}
}
