package mabibridge.engine;

/**
 * Cancellation of the tool call in progress. The MCP server runs one tool call at a time; a reader
 * thread marks it cancelled when the client sends {@code notifications/cancelled} for its request id, or when the
 * client closes stdin (the server is going away). Long waits on a child program ({@code omr_pdf}'s Audiveris) poll
 * {@link #reason()} and stop the child's whole process tree.
 */
public final class CallCancel {

	private static volatile String reason;

	private CallCancel() {
	}

	/** A new call starts: nothing is cancelled. */
	public static void begin() {
		reason = null;
	}

	/** Mark the current call cancelled (the first reason wins). */
	public static void cancel(String why) {
		if (reason == null) {
			reason = why;
		}
	}

	/** Why the current call was cancelled, or null. */
	public static String reason() {
		return reason;
	}
}
