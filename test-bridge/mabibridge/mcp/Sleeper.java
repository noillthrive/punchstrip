package mabibridge.mcp;

/** A child process for tests: sleeps the given number of seconds, then exits 0. */
public final class Sleeper {
	private Sleeper() {
	}

	public static void main(String[] a) throws InterruptedException {
		Thread.sleep(1000L * Long.parseLong(a[0]));
	}
}
