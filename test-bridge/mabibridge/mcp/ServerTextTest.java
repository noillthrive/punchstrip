package mabibridge.mcp;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.Set;
import java.util.TreeSet;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import java.util.stream.Stream;

import org.junit.Test;

/** What the server says about itself (instructions, parameter texts, the README's count) follows the registered tools. */
public class ServerTextTest {

	private final ToolRegistry tools = ToolRegistry.standard();

	private Set<String> names() {
		Set<String> l = new TreeSet<>();
		tools.tools().forEach(t -> l.add(t.name()));
		return l;
	}

	@Test
	public void theInstructionsNameTheToolsThatKeepEveryNote() {
		for (String t : new String[] { "score_swap_parts", "score_pack_parts", "score_close_gaps" }) { // what score_fit_suggest tries first
			assertTrue(t, names().contains(t) && McpServer.INSTRUCTIONS.contains(t));
		}
	}

	@Test
	public void everyToolTheTextsNameExists() {
		List<String> texts = new ArrayList<>(List.of(McpServer.INSTRUCTIONS));
		tools.tools().forEach(t -> texts.add(t.description() + t.inputSchema()));
		Set<String> fields = Set.of("score_warnings", "track_count", "score_differences", "score_tempos_before", "score_tracks", "compare_mapping", "compare_summary",
				"omr_log", "omr_log_note") /* reply fields */;
		Pattern p = Pattern.compile("(?<![a-z_.\\[])(?:score|project|track|reference|compare|omr|render)_[a-z_]+(?![a-z_]*[\\\\\":(\\[])");
		Set<String> unknown = new TreeSet<>();
		for (String s : texts) {
			for (Matcher m = p.matcher(s); m.find();) {
				if (!names().contains(m.group()) && !fields.contains(m.group())) {
					unknown.add(m.group());
				}
			}
		}
		assertEquals("[]", unknown.toString());
	}

	/** Same rules, same words: only what goes into the file and what the reply holds differ from tool to tool. */
	@Test
	public void outJsonHasTheSameRulesEverywhere() {
		Set<String> rules = new TreeSet<>();
		int n = 0;
		for (ToolRegistry.Tool t : tools.tools()) {
			if (t.propertyNames().contains("out_json")) {
				String d = t.inputSchema().getAsJsonObject("properties").getAsJsonObject("out_json").get("description").getAsString();
				boolean changes = !ToolFactsTest.READ_ONLY.contains(t.name());
				assertEquals(t.name() + " says that a late IO_ERROR leaves the change", changes, d.endsWith(Reply.APPLIED));
				rules.add(d.substring(Math.max(0, d.indexOf("PROTECTED_PATH"))).replace(Reply.APPLIED, ""));
				n++;
			}
		}
		assertTrue("tools with out_json: " + n, n >= 15);
		assertEquals(rules.toString(), 1, rules.size());
	}

	@Test
	public void theReadmeCountsTheTools() throws IOException {
		Path readme = Path.of("bridge", "README.md");
		String first = Files.readAllLines(readme).get(0);
		assertTrue(first, first.contains("도구 " + names().size() + "개"));
	}

	/** Comments say why; which review found it belongs to the history. */
	@Test
	public void noCommentNamesAReviewRound() throws IOException {
		List<String> found = new ArrayList<>();
		Pattern p = Pattern.compile("(?i)\\bfix[ -]round\\b|\\bround \\d+, [A-Z]\\d");
		for (String d : new String[] { "src-bridge", "test-bridge", "test-bridge-local" }) {
			if (!Files.isDirectory(Path.of(d))) {
				continue; // the published tree has no local tests
			}
			try (Stream<Path> files = Files.walk(Path.of(d))) {
				for (Path f : files.filter(x -> x.toString().endsWith(".java") && !x.endsWith("ServerTextTest.java")).toList()) {
					if (p.matcher(Files.readString(f)).find()) {
						found.add(f.getFileName().toString());
					}
				}
			}
		}
		assertEquals("[]", found.toString());
	}
}
