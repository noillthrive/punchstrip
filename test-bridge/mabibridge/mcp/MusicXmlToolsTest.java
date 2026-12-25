package mabibridge.mcp;

import static mabibridge.mcp.McpTestCalls.obj;
import static mabibridge.musicxml.Mx.attrs;
import static mabibridge.musicxml.Mx.measure;
import static mabibridge.musicxml.Mx.n;
import static mabibridge.musicxml.Mx.part;
import static mabibridge.musicxml.Mx.rest;
import static mabibridge.musicxml.Mx.score;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import java.nio.file.Files;
import java.nio.file.Path;

import org.junit.Test;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import mabibridge.musicxml.Mx;

/** reference_load with MusicXML through the MCP tools: downstream tools, .mxl, out_midi, manifest, errors. */
public class MusicXmlToolsTest {

	static String twoParts(String software) {
		return score(software,
				part("P1", "Flute", measure(1, attrs(1, 0, "4/4", null, "G2"), n("C5", 1), n("D5", 1), n("E5", 2)),
						measure(2, n("F5", 4)), measure(3, n("G5", 2), n("A5", 2))),
				part("P2", "Cello", measure(1, attrs(1, 0, "4/4", null, "F4"), n("C3", 4)), measure(2, n("F2", 4)),
						measure(3, n("G2", 4))));
	}

	@Test
	public void musicXmlFeedsTheReferenceTools() throws Exception {
		McpTestCalls m = new McpTestCalls("mxl-tools", false);
		Path f = m.tmp.resolve("duet.musicxml");
		Files.writeString(f, twoParts("Hand-written test"));
		JsonObject r = m.ok("reference_load", obj("path", f.toString()));
		assertEquals(2, r.get("track_count").getAsInt());
		assertEquals(3, r.get("measure_count").getAsInt());
		JsonObject mx = r.getAsJsonObject("musicxml");
		assertEquals("notation", mx.getAsJsonObject("source").get("used").getAsString());
		assertEquals("Flute", mx.getAsJsonArray("tracks").get(0).getAsJsonObject().get("part_name").getAsString());
		assertEquals(9, mx.getAsJsonObject("totals").get("notes").getAsInt());
		// downstream tools work as for MIDI
		JsonObject notes = m.ok("reference_notes", obj("from_measure", 1, "to_measure", 3, "tracks", McpTestCalls.arr(1)));
		assertEquals(6, notes.getAsJsonArray("notes").size());
		m.ok("reference_chords", obj("from_measure", 1, "to_measure", 2));
		m.ok("reference_voice_draft", obj("tracks", McpTestCalls.arr(1, 2), "from_measure", 1, "to_measure", 3));
		JsonObject rg = m.ok("reference_regrid", obj("bpm", 100, "first_downbeat_sec", 0.5));
		assertTrue(rg.toString(), rg.toString().contains("100"));
		m.ok("reference_cleanup", obj("track", 1, "quantize", 16));
		JsonObject info = m.ok("reference_info", null);
		assertTrue(info.has("musicxml"));
		assertTrue(info.getAsJsonObject("derived").get("regridded").getAsBoolean());
		// a MIDI load afterwards drops the MusicXML report
		Path mid = m.tmp.resolve("duet.mid");
		JsonObject w = m.ok("reference_load", obj("path", f.toString(), "out_midi", mid.toString()));
		assertEquals(mid.toAbsolutePath().normalize().toString(), w.get("out_midi").getAsString());
		m.err("reference_load", obj("path", f.toString(), "out_midi", mid.toString()), "FILE_EXISTS");
		m.ok("reference_load", obj("path", f.toString(), "out_midi", mid.toString(), "overwrite", true));
		JsonObject midi = m.ok("reference_load", obj("path", mid.toString()));
		assertEquals(2, midi.get("track_count").getAsInt());
		assertFalse(m.ok("reference_info", null).has("musicxml"));
		// MusicXML-only arguments with a MIDI file are refused
		m.err("reference_load", obj("path", mid.toString(), "manifest", obj("drop", JsonParser.parseString("[{\"measure\": 1}]"))),
				"BAD_ARGUMENT");
		m.err("reference_load", obj("path", f.toString(), "repeats", "sometimes"), "BAD_ARGUMENT");
	}

	@Test
	public void compressedMxlLoadsTheSame() throws Exception {
		McpTestCalls m = new McpTestCalls("mxl-zip", false);
		Path plain = m.tmp.resolve("a.musicxml");
		Files.writeString(plain, twoParts("Hand-written test"));
		Path zip = m.tmp.resolve("a.mxl");
		Files.write(zip, Mx.mxl(twoParts("Hand-written test"), true));
		JsonObject a = m.ok("reference_load", obj("path", plain.toString()));
		JsonObject b = m.ok("reference_load", obj("path", zip.toString()));
		assertEquals(a.get("tracks"), b.get("tracks"));
		assertEquals("mxl", b.getAsJsonObject("musicxml").get("format").getAsString());
	}

	@Test
	public void manifestThroughTheToolAndRejectionKeepsThePreviousReference() throws Exception {
		McpTestCalls m = new McpTestCalls("mxl-manifest", false);
		Path f = m.tmp.resolve("omr.musicxml");
		Files.writeString(f, twoParts("Audiveris 5.11.0"));
		m.ok("reference_load", obj("path", f.toString()));
		// inline + file manifests are merged
		Path mf = m.tmp.resolve("fix.json");
		Files.writeString(mf, "﻿{\"octave\": [{\"track\": 2, \"from\": 1, \"to\": 3, \"semitones\": -12}]}");
		JsonObject r = m.ok("reference_load", obj("path", f.toString(), "manifest_path", mf.toString(), "manifest",
				JsonParser.parseString("{\"drop\": [{\"measure\": 3}]}")));
		assertEquals(2, r.get("measure_count").getAsInt());
		JsonArray t2 = m.ok("reference_notes", obj("from_measure", 1, "to_measure", 2, "tracks", McpTestCalls.arr(2)))
				.getAsJsonArray("notes");
		assertEquals(36, t2.get(0).getAsJsonObject().get("pitch").getAsInt());
		JsonObject applied = r.getAsJsonObject("musicxml").getAsJsonObject("manifest").getAsJsonObject("applied");
		assertEquals(3, applied.get("octave").getAsInt());
		// rejected: names a measure that does not exist; the loaded reference stays
		JsonObject e = m.err("reference_load", obj("path", f.toString(), "manifest",
				JsonParser.parseString("{\"rest\": [{\"track\": 1, \"measure\": 9}]}")), "MANIFEST_REJECTED");
		assertTrue(e.toString(), e.getAsJsonObject("details").get("previous_reference_kept").getAsBoolean());
		assertEquals(2, m.ok("reference_info", null).get("measure_count").getAsInt());
		Files.writeString(mf, "{not json");
		JsonObject bad = m.err("reference_load", obj("path", f.toString(), "manifest_path", mf.toString()), "MANIFEST_REJECTED");
		String msg = bad.get("message").getAsString();
		assertTrue(msg, !msg.contains("setStrictness") && !msg.contains("https://") && !msg.contains("gson"));
		assertTrue(msg, msg.contains("line 1"));
	}

	@Test
	public void nothingUsableIsReportedAndKeepsThePreviousReference() throws Exception {
		McpTestCalls m = new McpTestCalls("mxl-empty", false);
		Path ok = m.tmp.resolve("ok.musicxml");
		Files.writeString(ok, twoParts("Hand-written test"));
		m.ok("reference_load", obj("path", ok.toString()));
		Path empty = m.tmp.resolve("empty.musicxml");
		Files.writeString(empty, score("Audiveris 5.11.0", part("P1", "Voice", measure(1, attrs(1, 0, "4/4", null, "G2"),
				rest(4, 1, 1)))));
		JsonObject e = m.err("reference_load", obj("path", empty.toString()), "NOTHING_USABLE");
		assertTrue(e.getAsJsonObject("details").get("previous_reference_kept").getAsBoolean());
		assertTrue(e.getAsJsonObject("details").has("report"));
		assertEquals(3, m.ok("reference_info", null).get("measure_count").getAsInt());
		m.err("reference_load", obj("path", m.tmp.resolve("missing.mxl").toString()), "REFERENCE_LOAD_FAILED");
	}
}
