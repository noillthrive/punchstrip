package mabibridge.mcp;

import static mabibridge.mcp.McpTestCalls.obj;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;

import org.junit.Test;

import com.google.gson.JsonObject;

import mabibridge.musicxml.Mx;

/** A tool call that runs out of memory or stack fails alone; the server loop and the open project go on. */
public class McpServerSurvivalTest {

	static int depth(int n) {
		return n <= 0 ? 0 : 1 + depth(n - 1) + depth(0);
	}

	@Test
	public void outOfMemoryAndStackOverflowFailOnlyTheirCall() throws Exception {
		McpTestCalls base = new McpTestCalls("survive", false);
		ToolRegistry r = new ToolRegistry();
		JsonObject schema = ToolRegistry.props().object();
		r.add("alloc", "x", schema, (s, a) -> new long[Integer.MAX_VALUE - 8].length); // the VM refuses: OutOfMemoryError
		r.add("heap", "x", schema, (s, a) -> {
			List<long[]> l = new ArrayList<>();
			while (true) {
				l.add(new long[16 << 20]); // 128 MB each until the heap is full
			}
		});
		r.add("deep", "x", schema, (s, a) -> depth(Integer.MAX_VALUE));
		r.add("ok", "x", schema, (s, a) -> java.util.Map.of("alive", true));
		StringBuilder in = new StringBuilder();
		String[] calls = { "alloc", "ok", "heap", "ok", "deep", "ok" };
		for (int i = 0; i < calls.length; i++) {
			in.append("{\"jsonrpc\":\"2.0\",\"id\":").append(i + 1).append(",\"method\":\"tools/call\",\"params\":{\"name\":\"")
					.append(calls[i]).append("\",\"arguments\":{}}}\n");
		}
		ByteArrayOutputStream out = new ByteArrayOutputStream();
		new McpServer(base.state, r, new ByteArrayInputStream(in.toString().getBytes(StandardCharsets.UTF_8)), out, "t").run();
		String[] lines = out.toString(StandardCharsets.UTF_8).trim().split("\\R");
		assertEquals(out.toString(StandardCharsets.UTF_8), calls.length, lines.length);
		for (int i = 0; i < lines.length; i++) {
			JsonObject res = Json.parseStrict(lines[i]).getAsJsonObject().getAsJsonObject("result");
			JsonObject body = Json.parseStrict(res.getAsJsonArray("content").get(0).getAsJsonObject().get("text").getAsString())
					.getAsJsonObject();
			if (calls[i].equals("ok")) {
				assertEquals(lines[i], false, res.get("isError").getAsBoolean());
				assertTrue(body.get("alive").getAsBoolean());
			} else {
				assertEquals(lines[i], true, res.get("isError").getAsBoolean());
				assertEquals(lines[i], calls[i].equals("deep") ? McpServer.INTERNAL : McpServer.OUT_OF_MEMORY,
						body.get("error").getAsString());
			}
		}
	}

	@Test
	public void zipBombReferenceLoadFailsAndTheProjectStays() throws Exception {
		McpTestCalls m = new McpTestCalls("survive-bomb", false);
		m.ok("project_new", obj());
		m.ok("track_add", obj("name", "keep", "program", 0));
		Path bomb = m.tmp.resolve("bomb.mxl");
		String score = Mx.score("Finale v27", Mx.part("P1", "Flute", Mx.measure(1, Mx.attrs(1, 0, "4/4", null, "G2"), Mx.n("C5", 4))));
		Files.write(bomb, mabibridge.musicxml.MxlLimitsTest.zip("pad0.bin", 40 << 20, "pad1.bin", 40 << 20, "META-INF/container.xml",
				mabibridge.musicxml.MxlLimitsTest.CONTAINER, "s.musicxml", score));
		JsonObject e = m.err("reference_load", obj("path", bomb.toString()), "REFERENCE_LOAD_FAILED");
		assertTrue(e.toString(), e.get("message").getAsString().contains("64 MB"));
		assertEquals(1, m.ok("track_list", obj()).getAsJsonArray("tracks").size());
	}
}
