package mabibridge;

import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

import mabibridge.engine.PathGuard;

/** The network-path opt-in is a start-up flag (or the environment), never a tool argument. */
public class MainNetworkFlagTest {

	@Test
	public void flagParses() {
		assertFalse(Main.Options.parse(new String[] { "serve" }).allowNetworkPaths);
		assertTrue(Main.Options.parse(new String[] { "serve", PathGuard.FLAG }).allowNetworkPaths);
		assertTrue(Main.Options.parse(new String[] { "--protect", "C:\\x", "--allow-network-paths" }).allowNetworkPaths);
	}
}
