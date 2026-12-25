package mabibridge.musicxml;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.math.BigInteger;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.TreeMap;
import java.util.TreeSet;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import javax.sound.midi.InvalidMidiDataException;
import javax.sound.midi.MetaMessage;
import javax.sound.midi.MidiEvent;
import javax.sound.midi.MidiSystem;
import javax.sound.midi.Sequence;
import javax.sound.midi.ShortMessage;
import javax.sound.midi.Track;

import org.w3c.dom.Document;
import org.w3c.dom.Element;

import mabibridge.engine.EngineException;

/**
 * MusicXML (partwise or timewise, plain or .mxl) to a standard MIDI file for the reference tools, with a load report.
 *
 * <p>Each part/staff becomes one MIDI track (= one reference track) named after the part and staff. Durations come
 * from {@code divisions} (exact: the MIDI resolution is a common multiple of every divisions value), so tuplets keep
 * their actual lengths. Handled: backup/forward, voices, chords, ties (merged), dots, time and tempo changes, pickup
 * measures, transpose, clef octave change, octave-shift, grace and cue notes (skipped, counted), unpitched notes
 * (channel 10 when the part names a MIDI drum key, otherwise skipped), TAB staves (their pitch elements). Staccato is
 * not shortened and arpeggios are not rolled.</p>
 *
 * <p>Sources: notation software writes true pitches and correct measure contents; optical music recognition (OMR,
 * detected from the encoding software, e.g. Audiveris) misses ottava lines and some clefs (a recognised small 8 under a
 * clef is already in Audiveris 5.11's {@code <pitch>}; a missed one is not), invents voltas from pedal lines and gets
 * some measure lengths wrong. The options pick the rules; "auto" follows the detected source. Other recognisers are not
 * measured: a warning says so when their file has a clef with a small 8.</p>
 */
public final class MusicXmlReader {

	public static final String NOTHING_USABLE = "NOTHING_USABLE";

	/** Load options. Every value is "auto" or a fixed rule (see the reference_load description). */
	public record Options(String source, String repeats, String ottava, String clefOctave, String measureLengths, Path omrLog,
			boolean findLog, int defaultVelocity) {
		public static Options defaults() {
			return new Options("auto", "auto", "auto", "auto", "auto", null, true, 80);
		}
	}

	/** Result: SMF bytes and the load report. */
	public record Result(byte[] midi, Map<String, Object> report, int noteCount, int trackCount) {}

	static final String[] OMR_SOFTWARE = { "audiveris", "photoscore", "smartscore", "playscore", "scanscore", "capella-scan",
			"sharpeye", "oemer", "homr", "soundslice", "newzik", "musescore omr", "pdftomusic" };

	private static final int[] STEP_SEMI = { 0, 2, 4, 5, 7, 9, 11 }; // C D E F G A B
	private static final String STEPS = "CDEFGAB";
	private static final int[] SHARP_ORDER = { 3, 0, 4, 1, 5, 2, 6 }; // F C G D A E B
	private static final int[] FLAT_ORDER = { 6, 2, 5, 1, 4, 0, 3 }; // B E A D G C F
	private static final Manifest.Clef TREBLE = new Manifest.Clef('G', 2, 0);
	/** Suspicious-measure list cap in the report. */
	static final int MAX_SUSPICIOUS = 300;

	// ====================================================================== parsed model

	static final class NoteData {
		int staff = 1;
		String voice = "1";
		long onset;
		long dur;
		boolean chord, grace, cue, rest, measureRest, unpitched, tab;
		int step = -1, octave;
		double alter;
		String accidental;
		double clefAlter; // alteration with manifest clef entries, on the pass being read (alterUnderClefEntries)
		boolean tieStart, tieStop;
		Integer dynPct;
		String instrument;
		int index; // order in the measure
	}

	record ClefEv(int measure, long pos, Manifest.Clef clef, int staff) {}

	/** staff: the staff the file states the key for, 0 = all. */
	record KeyEv(int measure, long pos, int staff, int fifths, boolean minor) {}

	record TransposeEv(int measure, long pos, int staff, int semitones) {}

	record ShiftEv(int measure, long pos, int staff, String type, int size, String number) {}

	record TempoEv(int measure, long pos, double bpm) {}

	record DynEv(int measure, long pos, double pct) {}

	static final class MeasureData {
		String number;
		boolean implicit;
		final List<NoteData> notes = new ArrayList<>();
		final Map<String, Long> voiceSum = new LinkedHashMap<>();
		final Set<String> voiceHasNotes = new LinkedHashSet<>();
		long maxPos;
		Long timeTicks; // set when a time element appears here (null = unchanged); -1 = senza misura
		int[] timeSig;
		boolean newPage, newSystem;
		final PlayOrder.Marks repeat = new PlayOrder.Marks();
		final List<String> jumps = new ArrayList<>();
	}

	static final class PartData {
		String id, name;
		int index;
		int staves = 1;
		Integer program;
		final Map<String, Integer> unpitchedKeys = new HashMap<>();
		final List<MeasureData> measures = new ArrayList<>();
		final List<ClefEv> clefs = new ArrayList<>();
		final List<KeyEv> keys = new ArrayList<>();
		final List<TransposeEv> transposes = new ArrayList<>();
		final List<ShiftEv> shifts = new ArrayList<>();
		final List<TempoEv> tempos = new ArrayList<>();
		final List<DynEv> dyns = new ArrayList<>();
		final Set<Integer> tabStaves = new TreeSet<>();
		final Set<Integer> percussionStaves = new TreeSet<>();
		int firstTrack; // 0-based output track of staff 1
		boolean divisionsMissing; // a duration came before any <divisions>: read with the MusicXML default 1
		boolean doubleReported; // <transpose><double/> seen (not added)
	}

	/** One output note. */
	static final class Out {
		long start, end;
		int pitch, vel, channel, fileMeasure;
		/** Voice of the notated note (MusicXML {@code <voice>}). */
		String voice;
		/** Times where a tied continuation was merged into this note (null when the note is a single notated note). */
		List<Long> joins;
		/** The last notated note merged in starts a tie of its own. */
		boolean tieOpen;

		Out(long s, long e, int p, int v, int c, int m) {
			start = s;
			end = e;
			pitch = p;
			vel = v;
			channel = c;
			fileMeasure = m;
		}
	}

	/** Output track (one per part/staff). */
	static final class TrackOut {
		PartData part;
		int staff;
		int number; // 1-based
		int channel;
		final List<Out> notes = new ArrayList<>();
		int grace, cue, unpitchedMapped, unpitchedSkipped, tabNoPitch, overflowDropped, overflowTrimmed, tieGaps,
				overlapsTrimmed, duplicatesMerged, restCleared, replaced;
		final Set<Integer> fileMeasuresWithNotes = new TreeSet<>();
		String type = "pitched";
	}

	// ====================================================================== state of one read

	private final Path file;
	private final Options opt;
	private final Manifest manifest;
	private final List<PartData> parts = new ArrayList<>();
	private final List<String> software = new ArrayList<>();
	private final List<String> warnings = new ArrayList<>();
	private long ppq;
	private boolean rounded;
	private boolean omr;
	private int measureCount;

	private MusicXmlReader(Path file, Options opt, Manifest manifest) {
		this.file = file;
		this.opt = opt;
		this.manifest = manifest;
	}

	/** Reads {@code bytes} (the content of {@code file}) and converts them. */
	public static Result read(Path file, byte[] bytes, Options opt, Manifest manifest) {
		MxlFile.Loaded l = MxlFile.load(file, bytes);
		return new MusicXmlReader(file, opt == null ? Options.defaults() : opt, manifest).run(l);
	}

	// ====================================================================== parsing

	private Result run(MxlFile.Loaded loaded) {
		Document doc = loaded.doc();
		Element root = doc.getDocumentElement();
		String rootName = root.getTagName();
		if (!rootName.equals("score-partwise") && !rootName.equals("score-timewise")) {
			throw MxlFile.fail(file, "MusicXML 악보가 아님(맨 위 요소 " + rootName + ", score-partwise나 score-timewise여야 함)", null);
		}
		for (Element s : MxlFile.descendants(root, "software")) {
			software.add(s.getTextContent().trim());
		}
		String detected = "notation";
		for (String s : software) {
			String l = s.toLowerCase(Locale.ROOT);
			for (String o : OMR_SOFTWARE) {
				if (l.contains(o)) {
					detected = "omr";
				}
			}
		}
		String src = opt.source() == null ? "auto" : opt.source();
		omr = src.equals("auto") ? detected.equals("omr") : src.equals("omr");

		Map<String, List<Element>> partMeasures = measuresByPart(root, rootName.equals("score-timewise"));
		Map<String, Element> scoreParts = new LinkedHashMap<>();
		for (Element sp : MxlFile.descendants(root, "score-part")) {
			scoreParts.put(sp.getAttribute("id"), sp);
		}
		ppq = resolution(root);
		int pi = 0;
		for (Map.Entry<String, List<Element>> e : partMeasures.entrySet()) {
			PartData p = new PartData();
			p.id = e.getKey();
			p.index = pi++;
			Element sp = scoreParts.get(p.id);
			p.name = sp == null ? p.id : nz(MxlFile.text(sp, "part-name"), p.id);
			if (sp != null) {
				for (Element mi : MxlFile.descendants(sp, "midi-instrument")) {
					String prog = MxlFile.text(mi, "midi-program");
					if (prog != null && p.program == null) {
						p.program = clamp(parseInt(prog, 1) - 1, 0, 127);
					}
					String un = MxlFile.text(mi, "midi-unpitched");
					if (un != null) {
						p.unpitchedKeys.put(mi.getAttribute("id"), clamp(parseInt(un, 1) - 1, 0, 127));
					}
				}
			}
			parsePart(p, e.getValue());
			if (p.divisionsMissing) {
				warnings.add("파트 " + p.id + ": <divisions> 전에 길이가 있음 — MusicXML 기본값 1(4분음표 하나 = 1)로 읽음. 마디가 "
						+ "터무니없이 길면 파일의 divisions가 빠진 것");
			}
			parts.add(p);
			measureCount = Math.max(measureCount, p.measures.size());
		}
		if (parts.isEmpty()) {
			throw MxlFile.fail(file, "MusicXML에 파트가 없음", null);
		}
		for (PartData p : parts) {
			if (p.measures.size() != measureCount) {
				warnings.add("파트 " + p.id + "의 마디가 " + p.measures.size() + "개(가장 긴 파트 " + measureCount + "개) — 모자란 마디는 빈 마디로 봄");
			}
			while (p.measures.size() < measureCount) {
				MeasureData md = new MeasureData();
				md.number = String.valueOf(p.measures.size() + 1);
				p.measures.add(md);
			}
		}
		return build(loaded);
	}

	private static String nz(String s, String d) {
		return s == null || s.isEmpty() ? d : s;
	}

	/** part id → measure elements in order (timewise scores are turned around). */
	private Map<String, List<Element>> measuresByPart(Element root, boolean timewise) {
		Map<String, List<Element>> m = new LinkedHashMap<>();
		if (!timewise) {
			for (Element part : MxlFile.children(root, "part")) {
				m.put(part.getAttribute("id"), MxlFile.children(part, "measure"));
			}
			return m;
		}
		for (Element meas : MxlFile.children(root, "measure")) {
			for (Element part : MxlFile.children(meas, "part")) {
				// a timewise <part> inside <measure> holds the measure content; carry the measure's attributes over
				if (!part.hasAttribute("number") && meas.hasAttribute("number")) {
					part.setAttribute("number", meas.getAttribute("number"));
				}
				if (meas.hasAttribute("implicit")) {
					part.setAttribute("implicit", meas.getAttribute("implicit"));
				}
				m.computeIfAbsent(part.getAttribute("id"), k -> new ArrayList<>()).add(part);
			}
		}
		return m;
	}

	/** Common multiple of every divisions value (and 16, so a 64th note is whole), at least 480. */
	private long resolution(Element root) {
		BigInteger l = BigInteger.valueOf(16);
		for (Element d : MxlFile.descendants(root, "divisions")) {
			long v = Math.max(1, Math.round(parseDouble(d.getTextContent().trim(), 1)));
			BigInteger b = BigInteger.valueOf(v);
			l = l.divide(l.gcd(b)).multiply(b);
		}
		long r = l.longValue();
		if (l.bitLength() > 31 || r > 15360) {
			rounded = true;
			warnings.add("divisions 값들의 공배수가 너무 커서(" + l + ") 해상도 960으로 반올림함");
			return 960;
		}
		long k = 1;
		while (r * k < 480) {
			k++;
		}
		return r * k;
	}

	private void parsePart(PartData p, List<Element> measures) {
		double divisions = 1;
		boolean divisionsSeen = false;
		int mi = 0;
		for (Element meas : measures) {
			mi++;
			MeasureData md = new MeasureData();
			md.number = meas.getAttribute("number");
			md.implicit = "yes".equals(meas.getAttribute("implicit"));
			long cursor = 0;
			long lastOnset = 0;
			int index = 0;
			for (Element el : MxlFile.children(meas, null)) {
				if (!divisionsSeen && !p.divisionsMissing && MxlFile.child(el, "duration") != null
						&& List.of("note", "backup", "forward").contains(el.getTagName())) {
					p.divisionsMissing = true;
				}
				switch (el.getTagName()) {
					case "attributes" -> {
						String d = MxlFile.text(el, "divisions");
						if (d != null) {
							divisions = Math.max(1e-9, parseDouble(d, divisions));
							divisionsSeen = true;
						}
						String st = MxlFile.text(el, "staves");
						if (st != null) {
							p.staves = Math.max(p.staves, parseInt(st, 1));
						}
						for (Element k : MxlFile.children(el, "key")) {
							String f = MxlFile.text(k, "fifths");
							if (f != null) {
								p.keys.add(new KeyEv(mi, cursor, k.hasAttribute("number") ? parseInt(k.getAttribute("number"), 0) : 0, parseInt(f, 0), "minor".equals(MxlFile.text(k, "mode"))));
							}
						}
						for (Element t : MxlFile.children(el, "time")) {
							if (MxlFile.child(t, "senza-misura") != null) {
								md.timeTicks = -1L;
								md.timeSig = null;
								continue;
							}
							double q = 0;
							int firstBeats = 0;
							int firstType = 4;
							List<Element> bs = MxlFile.children(t, "beats");
							List<Element> ts = MxlFile.children(t, "beat-type");
							for (int i = 0; i < Math.min(bs.size(), ts.size()); i++) {
								int bsum = 0;
								for (String part : bs.get(i).getTextContent().trim().split("\\+")) {
									bsum += parseInt(part.trim(), 0);
								}
								int bt = Math.max(1, parseInt(ts.get(i).getTextContent().trim(), 4));
								q += bsum * 4.0 / bt;
								if (i == 0) {
									firstBeats = bsum;
									firstType = bt;
								}
							}
							if (q > 0) {
								md.timeTicks = Math.round(q * ppq);
								md.timeSig = bs.size() == 1 ? new int[] { firstBeats, firstType } : null;
							}
						}
						for (Element c : MxlFile.children(el, "clef")) {
							int staff = c.hasAttribute("number") ? parseInt(c.getAttribute("number"), 1) : 1;
							String sign = nz(MxlFile.text(c, "sign"), "G").toUpperCase(Locale.ROOT);
							int line = parseInt(nz(MxlFile.text(c, "line"), sign.equals("F") ? "4" : sign.equals("C") ? "3" : "2"), 2);
							int oc = parseInt(nz(MxlFile.text(c, "clef-octave-change"), "0"), 0);
							if (oc != 0 && omr && !clefOctaveWarned && !"apply".equals(opt.clefOctave()) && !audiverisFile()) {
								// only Audiveris 5.11 is measured to write the sounding pitch under a clef's small 8
								clefOctaveWarned = true;
								warnings.add("이 인식 프로그램(" + String.join(", ", software) + ")의 파일에 작은 8이 붙은 음자리표가 있음: "
										+ "Audiveris는 그 8을 이미 음높이에 넣어 적지만(확인함) 이 프로그램은 확인되지 않음 — 그 보표의 음이 악기 음역보다 "
										+ "한 옥타브 어긋나 보이면 clef_octave: \"apply\"로 다시 읽을 것");
							}
							char s = sign.equals("G") ? 'G' : sign.equals("F") ? 'F' : sign.equals("C") ? 'C'
									: sign.equals("TAB") ? 'T' : sign.equals("PERCUSSION") ? 'P' : 'N';
							if (s == 'T') {
								p.tabStaves.add(staff);
							} else if (s == 'P') {
								p.percussionStaves.add(staff);
							}
							p.clefs.add(new ClefEv(mi, cursor, new Manifest.Clef(s, line, oc), staff));
						}
						for (Element sd : MxlFile.children(el, "staff-details")) {
							String type = MxlFile.text(sd, "staff-type");
							int staff = sd.hasAttribute("number") ? parseInt(sd.getAttribute("number"), 1) : 1;
							if (MxlFile.descendants(sd, "staff-tuning").size() > 0) {
								p.tabStaves.add(staff);
							}
							if ("alternate".equals(type)) {
								p.tabStaves.add(staff);
							}
						}
						for (Element tr : MxlFile.children(el, "transpose")) {
							// <double/> means the part is also played an octave lower (above="yes": higher) — an added
							// doubling, not a shift of the written line; the doubling is not added (reported once per part)
							int semi = parseInt(nz(MxlFile.text(tr, "chromatic"), "0"), 0)
									+ 12 * parseInt(nz(MxlFile.text(tr, "octave-change"), "0"), 0);
							if (MxlFile.child(tr, "double") != null && !p.doubleReported) {
								p.doubleReported = true;
								warnings.add("파트 " + p.id + ": <transpose><double/>(옥타브 겹침)는 넣지 않음 — 적힌 성부만 읽음");
							}
							int staff = tr.hasAttribute("number") ? parseInt(tr.getAttribute("number"), 0) : 0;
							p.transposes.add(new TransposeEv(mi, cursor, staff, semi));
						}
					}
					case "backup" -> cursor = Math.max(0, cursor - ticks(MxlFile.text(el, "duration"), divisions));
					case "forward" -> {
						long d = ticks(MxlFile.text(el, "duration"), divisions);
						String v = voiceKey(MxlFile.text(el, "voice"), parseInt(nz(MxlFile.text(el, "staff"), "1"), 1));
						md.voiceSum.merge(v, d, Long::sum);
						cursor += d;
						md.maxPos = Math.max(md.maxPos, cursor);
					}
					case "note" -> {
						NoteData n = note(el, divisions);
						n.index = index++;
						n.onset = n.chord ? lastOnset : cursor;
						if (!n.chord && !n.grace) {
							lastOnset = cursor;
							cursor += n.dur;
							md.voiceSum.merge(n.voice, n.dur, Long::sum);
							md.maxPos = Math.max(md.maxPos, cursor);
						}
						if (!n.rest && !n.grace && !n.cue && (n.step >= 0 || n.unpitched)) {
							md.voiceHasNotes.add(n.voice);
						}
						md.notes.add(n);
					}
					case "direction" -> direction(p, md, el, mi, cursor);
					case "sound" -> sound(p, md, el, mi, cursor);
					case "barline" -> {
						// without a location: where the element stands, before the first note or after it
						boolean left = el.hasAttribute("location") ? "left".equals(el.getAttribute("location")) : md.notes.isEmpty();
						Element r = MxlFile.child(el, "repeat");
						if (r != null) {
							if ("forward".equals(r.getAttribute("direction"))) {
								md.repeat.forward = true;
							} else if ("backward".equals(r.getAttribute("direction"))) {
								md.repeat.backward = true;
								md.repeat.times = r.hasAttribute("times") ? Math.max(1, parseInt(r.getAttribute("times"), 2)) : 0;
							}
						}
						for (Element en : MxlFile.children(el, "ending")) {
							md.repeat.endings.add(new PlayOrder.Ending("start".equals(en.getAttribute("type")), en.getAttribute("number"),
									en.getTextContent(), left));
						}
						if (MxlFile.child(el, "segno") != null || MxlFile.child(el, "coda") != null) {
							md.jumps.add(MxlFile.child(el, "segno") != null ? "segno" : "coda");
						}
					}
					case "print" -> {
						if ("yes".equals(el.getAttribute("new-page"))) {
							md.newPage = true;
						}
						if ("yes".equals(el.getAttribute("new-system"))) {
							md.newSystem = true;
						}
					}
					default -> {
						// harmony, figured-bass, bookmark, link, grouping: not needed
					}
				}
			}
			p.measures.add(md);
		}
	}

	/**
	 * Key of the timeline a note or forward belongs to for measure lengths: its voice; without a {@code <voice>} element
	 * (some OMR writers) one timeline per staff ("1" for staff 1, "staff2"… otherwise), so notes on different staves are
	 * not added up as one voice.
	 */
	static String voiceKey(String voice, int staff) {
		if (voice != null && !voice.isBlank()) {
			return voice.trim();
		}
		return staff <= 1 ? "1" : "staff" + staff;
	}

	private NoteData note(Element el, double divisions) {
		NoteData n = new NoteData();
		n.grace = MxlFile.child(el, "grace") != null;
		n.cue = MxlFile.child(el, "cue") != null;
		n.chord = MxlFile.child(el, "chord") != null;
		Element rest = MxlFile.child(el, "rest");
		n.rest = rest != null;
		n.measureRest = rest != null && "yes".equals(rest.getAttribute("measure"));
		n.dur = n.grace ? 0 : ticks(MxlFile.text(el, "duration"), divisions);
		n.staff = parseInt(nz(MxlFile.text(el, "staff"), "1"), 1);
		n.voice = voiceKey(MxlFile.text(el, "voice"), n.staff);
		Element pitch = MxlFile.child(el, "pitch");
		if (pitch != null) {
			String st = nz(MxlFile.text(pitch, "step"), "C").toUpperCase(Locale.ROOT);
			n.step = Math.max(0, STEPS.indexOf(st.charAt(0)));
			n.octave = parseInt(nz(MxlFile.text(pitch, "octave"), "4"), 4);
			n.alter = parseDouble(nz(MxlFile.text(pitch, "alter"), "0"), 0);
		}
		Element un = MxlFile.child(el, "unpitched");
		if (un != null) {
			n.unpitched = true;
		}
		Element inst = MxlFile.child(el, "instrument");
		if (inst != null) {
			n.instrument = inst.getAttribute("id");
		}
		n.accidental = MxlFile.text(el, "accidental");
		boolean anyTie = false;
		for (Element t : MxlFile.children(el, "tie")) {
			anyTie = true;
			if ("start".equals(t.getAttribute("type"))) {
				n.tieStart = true;
			} else if ("stop".equals(t.getAttribute("type"))) {
				n.tieStop = true;
			}
		}
		Element notations = MxlFile.child(el, "notations");
		if (notations != null) {
			if (!anyTie) {
				for (Element t : MxlFile.children(notations, "tied")) {
					if ("start".equals(t.getAttribute("type"))) {
						n.tieStart = true;
					} else if ("stop".equals(t.getAttribute("type"))) {
						n.tieStop = true;
					}
				}
			}
			for (Element tech : MxlFile.children(notations, "technical")) {
				if (MxlFile.child(tech, "fret") != null) {
					n.tab = true;
				}
			}
		}
		if (el.hasAttribute("dynamics")) {
			n.dynPct = (int) Math.round(parseDouble(el.getAttribute("dynamics"), 80));
		}
		return n;
	}

	private void direction(PartData p, MeasureData md, Element el, int mi, long cursor) {
		int staff = parseInt(nz(MxlFile.text(el, "staff"), "1"), 1);
		Double metronome = null;
		for (Element dt : MxlFile.children(el, "direction-type")) {
			for (Element os : MxlFile.children(dt, "octave-shift")) {
				p.shifts.add(new ShiftEv(mi, cursor, staff, os.getAttribute("type"),
						parseInt(nz(os.getAttribute("size"), "8"), 8), nz(os.getAttribute("number"), "1")));
			}
			for (Element w : MxlFile.children(dt, "words")) {
				String t = w.getTextContent().trim().toLowerCase(Locale.ROOT);
				if (t.matches(".*\\b(d\\.?\\s?c\\.?|d\\.?\\s?s\\.?|da capo|dal segno|fine|to coda|al coda)\\b.*")) {
					md.jumps.add(w.getTextContent().trim());
				}
			}
			if (MxlFile.child(dt, "segno") != null) {
				md.jumps.add("segno");
			}
			if (MxlFile.child(dt, "coda") != null) {
				md.jumps.add("coda");
			}
			Element met = MxlFile.child(dt, "metronome");
			if (met != null) {
				String unit = MxlFile.text(met, "beat-unit");
				String per = MxlFile.text(met, "per-minute");
				if (unit != null && per != null) {
					double q = switch (unit) {
						case "breve" -> 8;
						case "whole" -> 4;
						case "half" -> 2;
						case "eighth" -> 0.5;
						case "16th" -> 0.25;
						case "32nd" -> 0.125;
						default -> 1;
					};
					q *= 2 - Math.pow(0.5, MxlFile.children(met, "beat-unit-dot").size());
					double bpm = firstNumber(per) * q;
					if (bpm > 0) {
						metronome = bpm;
					}
				}
			}
		}
		Element snd = MxlFile.child(el, "sound");
		boolean soundTempo = snd != null && snd.hasAttribute("tempo");
		if (snd != null) {
			sound(p, md, snd, mi, cursor);
		}
		if (!soundTempo && metronome != null) {
			p.tempos.add(new TempoEv(mi, cursor, metronome));
		}
	}

	private static final Pattern NUMBER = Pattern.compile("\\d+(?:\\.\\d+|,\\d{1,2}(?!\\d))?");

	/** First number of a metronome text, 0 when there is none: "c. 120" and "ca.120" are 120, "120-126" is 120, "92,5" is 92.5. */
	static double firstNumber(String s) {
		Matcher m = NUMBER.matcher(s);
		return m.find() ? parseDouble(m.group().replace(',', '.'), 0) : 0;
	}

	private void sound(PartData p, MeasureData md, Element snd, int mi, long cursor) {
		if (snd.hasAttribute("tempo")) {
			double t = parseDouble(snd.getAttribute("tempo"), 0);
			if (t > 0) {
				p.tempos.add(new TempoEv(mi, cursor, t));
			}
		}
		if (snd.hasAttribute("dynamics")) {
			p.dyns.add(new DynEv(mi, cursor, parseDouble(snd.getAttribute("dynamics"), 80)));
		}
		for (String a : new String[] { "dacapo", "dalsegno", "fine", "tocoda" }) {
			if (snd.hasAttribute(a)) {
				md.jumps.add(a);
			}
		}
	}

	private long ticks(String value, double divisions) {
		if (value == null) {
			return 0;
		}
		double v = parseDouble(value, 0) * ppq / divisions;
		long r = Math.round(v);
		if (Math.abs(v - r) > 1e-6 && !rounded) {
			rounded = true;
			warnings.add("길이 일부를 해상도 " + ppq + "에 맞춰 반올림함");
		}
		return Math.max(0, r);
	}

	// ====================================================================== building

	private record Suspicious(int measure, String number, Set<Integer> tracks, Set<String> reasons, List<String> details) {}

	private final Map<Integer, Suspicious> suspicious = new TreeMap<>();

	private void flag(int measure, Integer track, String reason, String detail) {
		Suspicious s = suspicious.computeIfAbsent(measure, k -> new Suspicious(k, parts.get(0).measures.get(k - 1).number,
				new TreeSet<>(), new LinkedHashSet<>(), new ArrayList<>()));
		if (track != null) {
			s.tracks().add(track);
		}
		s.reasons().add(reason);
		// a few sentences per reason, so that one reason with many staves (clef_not_recognised) does not push out
		// another; every partial_tie sentence is kept, since each carries the tie entry to paste
		Map<String, Integer> per = detailsPerReason.computeIfAbsent(measure, k -> new HashMap<>());
		int have = per.getOrDefault(reason, 0);
		int cap = reason.equals("partial_tie") ? MAX_TIE_DETAILS : MAX_DETAILS_PER_REASON;
		if (detail != null && have < cap && !s.details().contains(detail)) {
			s.details().add(detail);
			per.put(reason, have + 1);
		}
	}

	/** Sentences kept per measure and reason in suspicious[].details (partial_tie: per measure). */
	static final int MAX_DETAILS_PER_REASON = 6;
	static final int MAX_TIE_DETAILS = 24;
	private final Map<Integer, Map<String, Integer>> detailsPerReason = new HashMap<>();

	private Result build(MxlFile.Loaded loaded) {
		// ---- tracks
		List<TrackOut> tracks = new ArrayList<>();
		int ch = 0;
		for (PartData p : parts) {
			p.firstTrack = tracks.size();
			for (int s = 1; s <= p.staves; s++) {
				TrackOut t = new TrackOut();
				t.part = p;
				t.staff = s;
				t.number = tracks.size() + 1;
				t.channel = ch;
				ch = (ch + 1) % 16;
				if (ch == 9) {
					ch = 10;
				}
				if (p.tabStaves.contains(s)) {
					t.type = "tab";
				} else if (p.percussionStaves.contains(s)) {
					t.type = "percussion";
				}
				tracks.add(t);
			}
		}
		if (tracks.size() > 64) {
			throw MxlFile.fail(file, "파트·보표가 너무 많음(" + tracks.size() + "개, 64개까지)", null);
		}
		ResolvedManifest rm = resolveManifest(tracks);

		// ---- measure lengths
		int n = measureCount;
		long[] nominal = new long[n + 1];
		int[][] sig = new int[n + 1][];
		long cur = -1;
		int[] curSig = null;
		for (int m = 1; m <= n; m++) {
			MeasureData first = null;
			for (PartData p : parts) {
				MeasureData md = p.measures.get(m - 1);
				if (md.timeTicks != null) {
					if (first == null) {
						first = md;
					} else if (!md.timeTicks.equals(first.timeTicks)) {
						warnings.add("마디 " + m + ": 파트마다 박자가 다름 — 첫 파트의 박자를 씀");
					}
				}
			}
			if (first != null) {
				cur = first.timeTicks;
				curSig = first.timeSig;
			}
			nominal[m] = cur;
			sig[m] = curSig;
			Manifest.TimeFix tf = rm.time.get(m);
			if (tf != null) {
				nominal[m] = Math.round(tf.beats() * 4.0 / tf.beatType() * ppq);
				sig[m] = new int[] { tf.beats(), tf.beatType() };
			}
		}
		String lenMode = opt.measureLengths() == null || opt.measureLengths().equals("auto") ? (omr ? "agreement" : "content")
				: opt.measureLengths();
		long[] len = new long[n + 1];
		List<Map<String, Object>> lengthNotes = new ArrayList<>();
		for (int m = 1; m <= n; m++) {
			long nom = nominal[m];
			long content = 0;
			TreeSet<Long> sums = new TreeSet<>();
			Map<String, Long> voiceSums = new LinkedHashMap<>();
			boolean implicit = false;
			for (PartData p : parts) {
				MeasureData md = p.measures.get(m - 1);
				content = Math.max(content, md.maxPos);
				implicit |= md.implicit;
				for (String v : md.voiceHasNotes) {
					long s = md.voiceSum.getOrDefault(v, 0L);
					sums.add(s);
					voiceSums.put(p.id + "/v" + v, s);
				}
			}
			long l;
			boolean override = rm.time.containsKey(m);
			if (override) {
				l = nom;
				if (!sums.isEmpty() && (sums.size() > 1 || sums.first() != nom)) {
					lengthNote(lengthNotes, m, "time_override", nom, voiceSums);
				}
			} else if (lenMode.equals("time_signature")) {
				l = nom > 0 ? nom : content;
				if (content != l && content > 0) {
					lengthNote(lengthNotes, m, "set_to_time_signature", l, voiceSums);
					flag(m, null, "duration_mismatch", "내용 " + q(content) + "박, 박자 " + q(l) + "박");
				}
			} else if (lenMode.equals("content")) {
				l = content > 0 ? content : (nom > 0 ? nom : 4 * ppq);
				if (nom > 0 && l != nom && !implicit) {
					lengthNote(lengthNotes, m, l < nom ? "short_measure" : "long_measure", l, voiceSums);
					if (omr) {
						flag(m, null, "duration_mismatch", "내용 " + q(l) + "박, 박자 " + q(nom) + "박");
					}
				}
			} else { // agreement
				if (sums.isEmpty()) {
					l = nom > 0 ? nom : (content > 0 ? content : 4 * ppq);
				} else if (sums.size() == 1) {
					l = sums.first();
					if (nom > 0 && l != nom) {
						lengthNote(lengthNotes, m, implicit || m == 1 ? "pickup_kept" : (l < nom ? "short_measure_kept"
								: "long_measure_kept"), l, voiceSums);
						if (!implicit) {
							flag(m, null, "duration_mismatch", "모든 성부가 " + q(l) + "박(박자 " + q(nom) + "박) — 그 길이로 둠");
						}
					}
				} else {
					l = nom > 0 ? nom : sums.last();
					lengthNote(lengthNotes, m, "voice_disagreement", l, voiceSums);
					flag(m, null, "voice_disagreement", "성부 길이(박) " + quarters(voiceSums) + " → " + q(l) + "박으로 맞춤");
				}
			}
			len[m] = representable(l, m);
		}

		// ---- play order (repeats) and drops
		List<Integer> order = playOrder(n, rm);

		// ---- log-based clef frames, systems
		Map<String, Object> logInfo = new LinkedHashMap<>();
		Map<Integer, Set<Integer>> trebleFrame = clefFramesFromLog(tracks, logInfo);
		// ties left open at the end of each measure, as it was read last: once in file order, then as the measures are played
		Map<PartData, Map<Integer, Map<String, Held>>> heldAfter = new HashMap<>();
		if (!rm.clef.isEmpty()) {
			for (PartData p : parts) {
				Map<Integer, Map<String, Held>> after = new HashMap<>(Map.of(0, Map.of()));
				for (int m = 1; m <= measureCount; m++) {
					after.put(m, alterUnderClefEntries(p, m, after.get(m - 1), after.get(m - 1), tracks, rm, trebleFrame));
				}
				heldAfter.put(p, after);
			}
		}

		// ---- per-note pitch and placement
		Map<String, Object> applied = new LinkedHashMap<>();
		int[] counters = new int[8]; // 0 clefOctaveApplied 1 ottavaApplied 2 manifestClef 3 manifestOttava 4 manifestOctave
		Map<Integer, Map<Integer, Integer>> trackFileMeasureNotes = new HashMap<>();
		Set<String> missingClefFlagged = new HashSet<>();
		List<long[]> measureStarts = new ArrayList<>();
		long t0 = 0;
		Map<Integer, Map<Integer, List<Out>>> openTies = new HashMap<>();
		Map<String, Integer> pitchCache = new HashMap<>();
		for (int k = 0; k < order.size(); k++) {
			int m = order.get(k);
			measureStarts.add(new long[] { m, t0 });
			for (PartData p : parts) {
				MeasureData md = p.measures.get(m - 1);
				if (!rm.clef.isEmpty()) {
					Map<Integer, Map<String, Held>> after = heldAfter.get(p);
					after.put(m, alterUnderClefEntries(p, m, after.get(k == 0 ? 0 : order.get(k - 1)), after.get(m - 1), tracks, rm,
							trebleFrame));
				}
				for (NoteData nd : inOrder(md)) {
					TrackOut t = trackOf(p, tracks, nd);
					if (nd.rest) {
						continue;
					}
					if (nd.grace) {
						if (k == order.indexOf(m)) {
							t.grace++;
						}
						continue;
					}
					if (nd.cue) {
						if (k == order.indexOf(m)) {
							t.cue++;
						}
						continue;
					}
					boolean firstPass = k == order.indexOf(m);
					int channel = t.channel;
					int pitch;
					if (nd.unpitched || nd.step < 0) {
						Integer key = nd.instrument == null ? null : p.unpitchedKeys.get(nd.instrument);
						if (key == null && p.unpitchedKeys.size() == 1) {
							key = p.unpitchedKeys.values().iterator().next();
						}
						if (!nd.unpitched || key == null) {
							if (firstPass) {
								if (nd.tab && nd.step < 0) {
									t.tabNoPitch++;
								} else {
									t.unpitchedSkipped++;
								}
							}
							continue;
						}
						pitch = key;
						channel = 9;
						if (firstPass) {
							t.unpitchedMapped++;
						}
					} else {
						String ck = m + ":" + p.index + ":" + nd.index;
						Integer cached = pitchCache.get(ck);
						if (cached == null) {
							cached = pitchOf(p, t, m, nd, rm, trebleFrame, counters, missingClefFlagged);
							pitchCache.put(ck, cached);
						}
						pitch = cached + (int) Math.round(rm.clef.isEmpty() ? nd.alter : nd.clefAlter);
					}
					if (rm.restAt(t.number, m)) {
						if (firstPass) {
							t.restCleared++;
						}
						continue;
					}
					long onset = nd.onset;
					long l = len[m];
					if (onset >= l) {
						if (firstPass) {
							t.overflowDropped++;
						}
						continue;
					}
					long end = onset + nd.dur;
					if (end > l) {
						end = l;
						if (firstPass) {
							t.overflowTrimmed++;
						}
					}
					if (end <= onset) {
						continue;
					}
					long s = t0 + onset;
					long e = t0 + end;
					int vel = velocity(p, nd, m, onset);
					List<Out> open = openTies.computeIfAbsent(t.number, x -> new HashMap<>()).computeIfAbsent(pitch, x -> new ArrayList<>());
					Out prev = nd.tieStop ? tiedInto(open, nd.voice, s) : null;
					if (prev != null) {
						if (prev.joins == null) {
							prev.joins = new ArrayList<>();
						}
						boolean carried = near(prev.end, s); // false: another voice's note was already joined here
						if (carried) {
							prev.joins.add(prev.end);
						}
						prev.end = Math.max(prev.end, e);
						prev.tieOpen = nd.tieStart || !carried && prev.tieOpen;
					} else {
						if (nd.tieStop && open.stream().noneMatch(x -> x.tieOpen) && firstPass) {
							t.tieGaps++;
						}
						Out o = new Out(s, e, clamp(pitch, 0, 127), vel, channel, m);
						o.voice = nd.voice;
						o.tieOpen = nd.tieStart;
						t.notes.add(o);
						// a note struck here ends its own voice's tie, not one that another voice holds on this pitch
						open.removeIf(x -> x.end < s || java.util.Objects.equals(x.voice, nd.voice));
						if (nd.tieStart) {
							open.add(o);
						}
					}
					t.fileMeasuresWithNotes.add(m);
					trackFileMeasureNotes.computeIfAbsent(t.number, x -> new HashMap<>()).merge(m, 1, Integer::sum);
				}
			}
			t0 += len[m];
		}
		applied.put("clef_octave_applied_notes", counters[0]);
		applied.put("ottava_applied_notes", counters[1]);

		// ---- manifest note replacements (on final pitches) and validation of their targets
		if (!rm.notes.isEmpty()) {
			// every entry is matched against the pitches before this step (no chaining: D5→E5 and E5→G5 move each note
			// once); two entries that hit the same note are rejected (said once per pair, also when they hit a unison);
			// an entry on a dropped measure has no effect, like every other kind
			java.util.Set<String> problems = new java.util.LinkedHashSet<>();
			Map<Out, Integer> target = new java.util.IdentityHashMap<>();
			Map<Out, Integer> by = new java.util.IdentityHashMap<>();
			for (int i = 0; i < rm.notes.size(); i++) {
				ResolvedNote rn = rm.notes.get(i);
				if (rm.drop.contains(rn.fix.measure())) {
					continue;
				}
				TrackOut t = tracks.get(rn.track - 1);
				int hits = 0;
				for (Out o : t.notes) {
					if (o.fileMeasure != rn.fix.measure() || o.pitch != rn.fix.pitch()) {
						continue;
					}
					long ms = measureStartOf(measureStarts, o);
					if (rn.fix.beat() != null && Math.abs((o.start - ms) - Math.round((rn.fix.beat() - 1) * ppq)) > ppq / 48) {
						continue;
					}
					Integer other = by.put(o, i);
					if (other != null) {
						problems.add("notes[" + other + "]와 notes[" + i + "]가 같은 음(" + rn.fix.ref() + " 마디 " + rn.fix.measure()
								+ " " + name(rn.fix.pitch()) + ")을 바꿈");
					}
					target.put(o, rn.fix.to());
					hits++;
				}
				if (hits == 0) {
					problems.add("notes: " + rn.fix.ref() + " 마디 " + rn.fix.measure() + "에 " + name(rn.fix.pitch())
							+ (rn.fix.beat() == null ? "" : "(beat " + rn.fix.beat() + ")") + " 음이 없음");
				}
				t.replaced += hits;
			}
			if (!problems.isEmpty()) {
				throw Manifest.rejected(new ArrayList<>(problems));
			}
			target.forEach((o, to) -> o.pitch = to);
		}

		// ---- manifest ties: merge a note with the next note of the same pitch that starts where it ends
		if (!rm.ties.isEmpty()) {
			applyTies(rm, tracks, measureStarts, applied);
		}

		// ---- manifest repeats: measure-repeat signs filled from their source measures (final pitches, ties included)
		if (!rm.repeats.isEmpty()) {
			applyRepeats(rm, tracks, measureStarts, len, trackFileMeasureNotes, applied);
		}

		// ---- overlaps of the same pitch in a track
		for (TrackOut t : tracks) {
			t.notes.sort(Comparator.comparingLong((Out o) -> o.start).thenComparingInt(o -> o.pitch).thenComparingLong(o -> -o.end));
			Map<String, Out> last = new HashMap<>();
			Map<String, long[]> held = new HashMap<>(); // the tied note sounding on a pitch: its end, its last tie point
			List<Out> keep = new ArrayList<>();
			for (Out o : t.notes) {
				String key = o.channel + ":" + o.pitch;
				Out p = last.get(key);
				long[] tie = o.joins == null ? null : new long[] { o.end, java.util.Collections.max(o.joins) };
				if (p != null && p.start == o.start) {
					p.end = Math.max(p.end, o.end);
					t.duplicatesMerged++;
				} else {
					if (p != null && p.end > o.start) {
						p.end = o.start;
						t.overlapsTrimmed++;
						// another voice strikes the pitch while a tie holds it: the tied part still to come sounds on
						long[] h = held.get(key);
						if (h != null && h[1] >= o.start) {
							o.end = Math.max(o.end, h[0]);
						}
					}
					last.put(key, o);
					keep.add(o);
				}
				if (tie != null) {
					held.merge(key, tie, (a, b) -> b[0] > a[0] ? b : a);
				}
			}
			t.notes.clear();
			t.notes.addAll(keep);
		}

		// ---- suspicious: per-track checks
		suspiciousPerTrack(tracks, trackFileMeasureNotes);
		if (omr) {
			partialTies(tracks, measureStarts, rm);
		}

		// ---- MIDI
		long total = t0;
		byte[] midi = toMidi(tracks, order, len, sig, nominal, measureStarts, total);
		int noteCount = 0;
		for (TrackOut t : tracks) {
			noteCount += t.notes.size();
		}
		int drumNotes = 0;
		for (TrackOut t : tracks) {
			for (Out o : t.notes) {
				drumNotes += o.channel == 9 ? 1 : 0;
			}
		}
		if (noteCount > 0 && drumNotes == noteCount) {
			warnings.add("음높이 있는 음이 없고 MIDI 드럼 키가 적힌 타악기 음 " + drumNotes + "개만 있음 — 드럼(10번 채널) 참조로 엶");
		}
		Map<String, Object> report = report(loaded, tracks, order, len, nominal, lengthNotes, rm, applied, logInfo, noteCount,
				lenMode);
		if (noteCount == 0) {
			Map<String, Object> d = new LinkedHashMap<>();
			d.put("path", String.valueOf(file));
			d.put("report", report);
			throw new EngineException(NOTHING_USABLE, "음높이가 있는 음이 하나도 없음(MIDI 드럼 키가 적힌 타악기 음도 없음) — "
					+ nothingUsableReason(tracks), d);
		}
		return new Result(midi, report, noteCount, tracks.size());
	}

	/**
	 * The open tie of a pitch that a note with a tie stop at {@code s} continues: its own voice's, else another voice's
	 * (voice numbers can change at a barline), else a note already carried over this very point (two voices meet in one).
	 */
	private Out tiedInto(List<Out> open, String voice, long s) {
		Out best = null;
		int rank = 0;
		for (Out o : open) {
			int r = o.tieOpen && near(o.end, s) ? (java.util.Objects.equals(o.voice, voice) ? 3 : 2)
					: o.joins != null && o.joins.stream().anyMatch(j -> near(j, s)) ? 1 : 0;
			if (r > rank) {
				best = o;
				rank = r;
			}
		}
		return best;
	}

	private boolean near(long a, long b) {
		return Math.abs(a - b) <= ppq / 32;
	}

	/** Beat of {@code tick} in its measure, 1-based, in quarter notes ("4.5"). */
	private String beatOf(List<long[]> starts, Out o, long tick) {
		double b = (tick - measureStartOf(starts, o)) / (double) ppq + 1;
		return b == Math.rint(b) ? String.valueOf((long) b) : String.valueOf(Math.round(b * 100) / 100.0);
	}

	/**
	 * Fills each repeat entry's target measures (every time they are played) with copies of the notes that start in its
	 * source measures (their first time played), shifted by the entry's semitones. A note held past the last source
	 * measure is cut at the end of the last target measure. Source and target measures must have the same length.
	 */
	private void applyRepeats(ResolvedManifest rm, List<TrackOut> tracks, List<long[]> measureStarts, long[] len,
			Map<Integer, Map<Integer, Integer>> trackFileMeasureNotes, Map<String, Object> applied) {
		List<String> problems = new ArrayList<>();
		for (ResolvedRepeat rr : rm.repeats) {
			for (int i = 0; i <= rr.to() - rr.from(); i++) {
				int ms = rr.srcFrom() + i;
				int mt = rr.from() + i;
				if (len[ms] != len[mt]) {
					problems.add("repeat[" + rr.index() + "]: 원본 마디 " + ms + "(" + q(len[ms]) + "박)와 대상 마디 " + mt + "(" + q(len[mt])
							+ "박)의 길이가 다름 — 인식이 길이를 잘못 읽었으면 악보의 박자를 time 항목으로 적을 것");
				}
			}
		}
		if (!problems.isEmpty()) {
			throw Manifest.rejected(problems);
		}
		int copied = 0;
		List<Map<String, Object>> perEntry = new ArrayList<>();
		for (ResolvedRepeat rr : rm.repeats) {
			int before = copied;
			TrackOut src = tracks.get(rr.srcTrack() - 1);
			TrackOut dst = tracks.get(rr.track() - 1);
			for (int i = 0; i <= rr.to() - rr.from(); i++) {
				int ms = rr.srcFrom() + i;
				int mt = rr.from() + i;
				boolean last = i == rr.to() - rr.from();
				Long s0 = null;
				for (long[] st : measureStarts) {
					if (st[0] == ms) {
						s0 = st[1];
						break;
					}
				}
				if (s0 == null) {
					continue; // a source measure that is never played (outside the play order)
				}
				final long sStart = s0;
				List<Out> from = new ArrayList<>();
				for (Out o : src.notes) {
					if (o.fileMeasure == ms && o.start >= sStart && o.start < sStart + len[ms]) {
						from.add(o);
					}
				}
				for (long[] st : measureStarts) {
					if (st[0] != mt) {
						continue;
					}
					long t0 = st[1];
					long tEnd = t0 + len[mt];
					dst.notes.removeIf(o -> o.fileMeasure == mt && o.start >= t0 && o.start < tEnd);
					for (Out o : from) {
						long shift = t0 - sStart;
						long end = o.end + shift;
						if (last && end > tEnd) {
							end = tEnd;
						}
						Out c = new Out(o.start + shift, end, clamp(o.pitch + rr.semitones(), 0, 127), o.vel,
								o.channel == 9 ? 9 : dst.channel, mt);
						c.voice = o.voice;
						if (o.joins != null) {
							for (long j : o.joins) {
								if (j + shift > c.start && j + shift < c.end) {
									if (c.joins == null) {
										c.joins = new ArrayList<>();
									}
									c.joins.add(j + shift);
								}
							}
						}
						dst.notes.add(c);
						copied++;
					}
				}
				int n = 0;
				for (Out o : dst.notes) {
					n += o.fileMeasure == mt ? 1 : 0;
				}
				if (n > 0) {
					dst.fileMeasuresWithNotes.add(mt);
					trackFileMeasureNotes.computeIfAbsent(dst.number, x -> new HashMap<>()).put(mt, n);
				}
			}
			// one line per entry, so an agent sees which one copied what
			int got = copied - before;
			Map<String, Object> e = new LinkedHashMap<>();
			e.put("entry", rr.index());
			e.put("track", rr.track());
			e.put("measures", rr.from() + "-" + rr.to());
			e.put("source_track", rr.srcTrack());
			e.put("source_measures", rr.srcFrom() + "-" + rr.srcTo());
			e.put("notes", got);
			perEntry.add(e);
			if (got == 0) {
				warnings.add("manifest repeat[" + rr.index() + "]: 원본(트랙 " + rr.srcTrack() + " 마디 " + rr.srcFrom() + "-" + rr.srcTo()
						+ ")에 음이 없어 대상(트랙 " + rr.track() + " 마디 " + rr.from() + "-" + rr.to() + ")을 비웠음 — 원본이 TAB 보표(Audiveris가 "
						+ "읽지 않음)나 rest로 지운 마디가 아닌지, source_track·source_from이 맞는지 확인할 것");
			}
		}
		applied.put("manifest_repeat_notes", copied);
		if (!perEntry.isEmpty()) {
			applied.put("manifest_repeat_entries", perEntry);
		}
	}

	/**
	 * Manifest {@code tie}: the note of {@code pitch} (the pitch after every other correction) that starts in
	 * {@code measure} (at {@code beat} when given) is merged with the next note of the same pitch on the same track that
	 * starts where it ends. A measure that is played more than once is looked at pass by pass: a pass that jumps back before
	 * that note, or goes on to a measure without it, is left as it is, so the note after a jump back is always struck. An
	 * entry that finds no note, or a note with no such neighbour in any pass, rejects the manifest; two entries on the same
	 * note too. Entries on consecutive notes chain (a 3-piece tie takes two entries).
	 */
	private void applyTies(ResolvedManifest rm, List<TrackOut> tracks, List<long[]> measureStarts, Map<String, Object> applied) {
		Set<String> problems = new LinkedHashSet<>();
		Map<Out, Integer> hit = new java.util.IdentityHashMap<>();
		List<Out[]> merges = new ArrayList<>();
		List<TrackOut> owner = new ArrayList<>();
		for (int i = 0; i < rm.ties.size(); i++) {
			ResolvedTie rt = rm.ties.get(i);
			Manifest.TieFix f = rt.fix();
			if (rm.drop.contains(f.measure())) {
				continue;
			}
			TrackOut t = tracks.get(rt.track() - 1);
			Map<Long, List<Out[]>> byPlace = new TreeMap<>(); // place in the measure -> {note, neighbour or null} of every pass
			for (Out a : t.notes) {
				if (a.fileMeasure != f.measure() || a.pitch != f.pitch()) {
					continue;
				}
				long place = a.start - measureStartOf(measureStarts, a);
				if (f.beat() != null && Math.abs(place - Math.round((f.beat() - 1) * ppq)) > ppq / 48) {
					continue;
				}
				byPlace.computeIfAbsent(place, k -> new ArrayList<>()).add(new Out[] { a, tieNeighbour(t.notes, a, jumpBackAfter(measureStarts, a.start)) });
			}
			for (List<Out[]> passes : byPlace.values()) {
				List<Out[]> with = passes.stream().filter(x -> x[1] != null).toList();
				if (with.isEmpty()) {
					Out a = passes.get(0)[0];
					problems.add("tie: " + f.ref() + " 마디 " + f.measure() + " " + name(f.pitch()) + "(박 " + beatOf(measureStarts, a, a.start)
							+ ")의 끝(박 " + beatOf(measureStarts, a, a.end) + ")에서 시작하는 같은 음이 없음"
							+ (passes.stream().anyMatch(x -> tieNeighbour(t.notes, x[0], Long.MAX_VALUE) != null)
									? " — 도돌이로 되돌아간 마디에만 있고, 되돌아가는 곳은 잇지 않음(다시 치는 음)" : ""));
					continue;
				}
				for (Out[] x : with) {
					Integer other = hit.put(x[0], i);
					if (other != null) {
						problems.add("tie[" + other + "]와 tie[" + i + "]가 같은 음(" + f.ref() + " 마디 " + f.measure() + " "
								+ name(f.pitch()) + ")을 이음");
						continue;
					}
					merges.add(x);
					owner.add(t);
				}
			}
			if (byPlace.isEmpty()) {
				problems.add("tie: " + f.ref() + " 마디 " + f.measure() + "에 " + name(f.pitch())
						+ (f.beat() == null ? "" : "(beat " + f.beat() + ")") + " 음이 없음");
			}
		}
		if (!problems.isEmpty()) {
			throw Manifest.rejected(new ArrayList<>(problems));
		}
		// chains: a note merged away forwards to the note it was merged into
		Map<Out, Out> into = new java.util.IdentityHashMap<>();
		int merged = 0;
		for (int i = 0; i < merges.size(); i++) {
			Out a = merges.get(i)[0];
			Out b = merges.get(i)[1];
			while (into.containsKey(a)) {
				a = into.get(a);
			}
			if (a.joins == null) {
				a.joins = new ArrayList<>();
			}
			a.joins.add(b.start);
			if (b.joins != null) {
				a.joins.addAll(b.joins);
			}
			a.end = Math.max(a.end, b.end);
			into.put(b, a);
			final Out gone = b;
			owner.get(i).notes.removeIf(x -> x == gone);
			merged++;
		}
		applied.put("manifest_ties_merged", merged);
	}

	/**
	 * The longest note of a's pitch that starts where a ends; else the first one of its own voice that a overlaps. Only
	 * notes that start before the tick {@code before} count.
	 */
	private static Out tieNeighbour(List<Out> notes, Out a, long before) {
		Out exact = null;
		Out inside = null;
		for (Out x : notes) {
			if (x == a || x.pitch != a.pitch || x.start <= a.start || x.start > a.end || x.start >= before) {
				continue;
			}
			if (x.start == a.end) {
				exact = exact == null || x.end > exact.end ? x : exact;
			} else if (java.util.Objects.equals(x.voice, a.voice) && (inside == null || x.start < inside.start)) {
				inside = x;
			}
		}
		return exact != null ? exact : inside;
	}

	/** Where the first jump back after {@code tick} lands: a measure that is not written after the one played before it. */
	private static long jumpBackAfter(List<long[]> starts, long tick) {
		for (int k = 1; k < starts.size(); k++) {
			if (starts.get(k)[1] > tick && starts.get(k)[0] <= starts.get(k - 1)[0]) {
				return starts.get(k)[1];
			}
		}
		return Long.MAX_VALUE;
	}

	/**
	 * OMR only: a chord whose ties were read for some notes but not others. In one staff and voice, a note A is followed
	 * by a note B of the same pitch starting exactly where A ends, while another note C of the same voice sounds through
	 * that point as one tied note (C was joined by a tie exactly at A's end) and its tie pieces line up with A and B (A
	 * starts and B ends on C's start, a tie point or C's end — the same chords). Repeated notes that are really struck
	 * again do not match: they have no tied partner in their own voice that spans exactly the two notes.
	 *
	 * <p>Each sentence carries the tie entry to paste, once per note of the page. A pair with a jump back between its notes
	 * is no such chord: the second one stands earlier on the page, and no entry joins them. A measure that a repeat entry fills takes
	 * no tie entry; its sentence points to the source measure instead.</p>
	 */
	private void partialTies(List<TrackOut> tracks, List<long[]> measureStarts, ResolvedManifest rm) {
		Set<String> said = new HashSet<>();
		for (TrackOut t : tracks) {
			if (!"pitched".equals(t.type)) {
				continue;
			}
			Map<Long, List<Out>> joinsAt = new HashMap<>();
			Map<Integer, List<Out>> byPitch = new HashMap<>();
			for (Out o : t.notes) {
				byPitch.computeIfAbsent(o.pitch, k -> new ArrayList<>()).add(o);
				if (o.joins != null) {
					for (long j : o.joins) {
						joinsAt.computeIfAbsent(j, k -> new ArrayList<>()).add(o);
					}
				}
			}
			if (joinsAt.isEmpty()) {
				continue;
			}
			for (List<Out> l : byPitch.values()) {
				l.sort(Comparator.comparingLong(o -> o.start));
				for (int i = 0; i + 1 < l.size(); i++) {
					Out a = l.get(i);
					Out b = l.get(i + 1);
					if (b.start != a.end || !java.util.Objects.equals(a.voice, b.voice)
							|| b.start >= jumpBackAfter(measureStarts, a.start)) {
						continue;
					}
					List<Out> cs = joinsAt.get(a.end);
					if (cs == null) {
						continue;
					}
					List<String> held = new ArrayList<>();
					for (Out c : cs) {
						if (c.pitch != a.pitch && java.util.Objects.equals(c.voice, a.voice) && boundary(c, a.start) && boundary(c, b.end)) {
							held.add(name(c.pitch));
						}
					}
					String beat = beatOf(measureStarts, a, a.start);
					if (!held.isEmpty() && said.add(t.number + ":" + a.fileMeasure + ":" + a.pitch + ":" + beat)) {
						ResolvedRepeat filled = rm.repeatInto(t.number, a.fileMeasure);
						flag(a.fileMeasure, t.number, "partial_tie", "박 " + beat + " " + name(a.pitch) + "가 "
								+ fmtBeats(a.end - a.start) + "+" + fmtBeats(b.end - b.start) + "박으로 나뉨 — 같은 화음의 " + String.join("·", held)
								+ "는 붙임줄로 이어짐" + (filled == null ? "(이어 붙이려면 manifest tie {track: " + t.number + ", measure: "
										+ a.fileMeasure + ", pitch: \"" + name(a.pitch) + "\", beat: " + beat + "})"
										: "(manifest repeat가 채운 마디라 tie를 적을 수 없음 — 원본 트랙 " + filled.srcTrack() + " 마디 "
												+ (filled.srcFrom() + a.fileMeasure - filled.from()) + "를 고칠 것)"));
					}
				}
			}
		}
	}

	private static boolean boundary(Out c, long x) {
		return x == c.start || x == c.end || (c.joins != null && c.joins.contains(x));
	}

	private String fmtBeats(long ticks) {
		double b = ticks / (double) ppq;
		return b == Math.rint(b) ? String.valueOf((long) b) : String.valueOf(Math.round(b * 1000) / 1000.0);
	}

	private static long measureStartOf(List<long[]> starts, Out o) {
		long best = 0;
		for (long[] s : starts) {
			if (s[1] <= o.start && s[0] == o.fileMeasure) {
				best = Math.max(best, s[1]);
			}
		}
		return best;
	}

	private String nothingUsableReason(List<TrackOut> tracks) {
		int tab = 0;
		int perc = 0;
		int unpitched = 0;
		for (TrackOut t : tracks) {
			tab += t.type.equals("tab") ? 1 : 0;
			perc += t.type.equals("percussion") ? 1 : 0;
			unpitched += t.unpitchedSkipped + t.tabNoPitch;
		}
		List<String> r = new ArrayList<>();
		if (tab > 0) {
			r.add("TAB 보표 " + tab + "개");
		}
		if (perc > 0) {
			r.add("타악기 보표 " + perc + "개");
		}
		if (unpitched > 0) {
			r.add("음높이 없는 음 " + unpitched + "개");
		}
		if (r.isEmpty()) {
			r.add("쉼표뿐");
		}
		return String.join(", ", r);
	}

	private void lengthNote(List<Map<String, Object>> l, int m, String kind, long len, Map<String, Long> voices) {
		Map<String, Object> e = new LinkedHashMap<>();
		e.put("measure", m);
		e.put("kind", kind);
		e.put("quarters", q(len));
		Map<String, Double> vq = new LinkedHashMap<>();
		voices.forEach((k, v) -> vq.put(k, q(v)));
		e.put("voices", vq);
		l.add(e);
	}

	private Map<String, Double> quarters(Map<String, Long> ticks) {
		Map<String, Double> m = new LinkedHashMap<>();
		ticks.forEach((k, v) -> m.put(k, q(v)));
		return m;
	}

	private double q(long ticks) {
		return Math.round(ticks * 1000.0 / ppq) / 1000.0;
	}

	/** A length a time signature can state (n / 2^k with k ≤ 6); otherwise rounded to a 64th note. */
	private long representable(long l, int m) {
		long unit = ppq / 16;
		if (l % unit == 0) {
			return l;
		}
		long r = Math.max(unit, Math.round((double) l / unit) * unit);
		warnings.add("마디 " + m + ": 길이 " + q(l) + "박을 박자표로 적을 수 없어 " + q(r) + "박으로 반올림");
		return r;
	}

	// ---------------------------------------------------------------------- repeats

	private final List<Integer> endingsIgnored = new ArrayList<>();
	private final List<Integer> repeatsIgnored = new ArrayList<>();
	private final List<Integer> notPlayed = new ArrayList<>(); // inside repeats or endings, in no pass
	private final List<String> jumpsNotFollowed = new ArrayList<>();
	private String repeatMode;
	private int repeatsUnrolled;
	private Integer repeatCap; // set when unrolling stopped at the guard

	private List<Integer> playOrder(int n, ResolvedManifest rm) {
		String mode = opt.repeats() == null ? "auto" : opt.repeats();
		boolean endings = mode.equals("unroll") || (mode.equals("auto") && !omr);
		boolean unroll = !mode.equals("ignore");
		repeatMode = mode.equals("auto") ? (omr ? "auto (OMR: 짝이 맞는 도돌이표만, 1·2번 괄호는 무시)" : "auto (모두 펼침)") : mode;
		PlayOrder.Marks[] ms = new PlayOrder.Marks[n + 1];
		for (int m = 1; m <= n; m++) {
			PlayOrder.Marks merged = new PlayOrder.Marks();
			List<String> jumps = new ArrayList<>();
			for (PartData p : parts) {
				MeasureData md = p.measures.get(m - 1);
				merged.forward |= md.repeat.forward;
				merged.backward |= md.repeat.backward;
				merged.times = Math.max(merged.times, md.repeat.times);
				if (merged.endings.isEmpty()) {
					merged.endings.addAll(md.repeat.endings);
				}
				for (String j : md.jumps) {
					if (!jumps.contains(j)) {
						jumps.add(j);
					}
				}
			}
			ms[m] = merged;
			if (!merged.endings.isEmpty() && !endings) {
				endingsIgnored.add(m);
			}
			for (String j : jumps) {
				jumpsNotFollowed.add(m + ":" + j);
			}
		}
		// OMR auto: only backward repeats with an open forward repeat before them
		PlayOrder o = new PlayOrder(ms, unroll, endings, !endings);
		repeatsUnrolled = o.jumps;
		repeatsIgnored.addAll(o.repeatsIgnored);
		notPlayed.addAll(o.notPlayed);
		warnings.addAll(o.problems);
		if (o.cap > 0) {
			repeatCap = o.cap;
			warnings.add("도돌이표를 펼치다 한도(" + repeatCap + "마디)에서 멈춤 — 반복 횟수(times)가 지나치게 큼. 펼친 순서는 "
					+ o.capPass + "번째 반복의 마디 " + o.capMeasure + " 앞에서 끊겼고, 남은 반복과 그 뒤 마디(" + n + "마디까지)는 연주 순서에 없음");
		}
		List<Integer> order = new ArrayList<>(o.order);
		if (!rm.drop.isEmpty()) {
			order.removeIf(rm.drop::contains);
		}
		return order;
	}

	// ---------------------------------------------------------------------- clefs from the OMR log

	/** track number → file measures where the OMR read the staff as treble because its header clef was missed. */
	private Map<Integer, Set<Integer>> clefFramesFromLog(List<TrackOut> tracks, Map<String, Object> info) {
		Map<Integer, Set<Integer>> out = new HashMap<>();
		if (!omr) {
			return out;
		}
		Path logPath = opt.omrLog();
		if (logPath == null && opt.findLog()) {
			logPath = OmrLog.findNextTo(file);
		}
		if (logPath == null) {
			info.put("omr_log", null);
			info.put("omr_log_note", "Audiveris 로그 없음: 머리 음자리표를 못 읽은 보표를 알 수 없음(omr_log로 줄 수 있음)");
			return out;
		}
		OmrLog log;
		try {
			log = OmrLog.read(logPath);
		} catch (IOException e) {
			warnings.add("Audiveris 로그를 읽지 못함: " + logPath + " (" + e.getMessage() + ")");
			info.put("omr_log", String.valueOf(logPath));
			return out;
		}
		info.put("omr_log", String.valueOf(logPath));
		info.put("log_parsed", log.parsed);
		if (!log.parsed) {
			info.put("omr_log_note", "Audiveris 로그를 쪽마다 나누지 못함: " + log.note);
			warnings.add("Audiveris 로그를 쪽마다 나누지 못함(" + log.note + ") — 머리 음자리표를 못 읽은 보표를 알 수 없음");
		}
		// systems from the print marks of the first part: page → system → [first, last] measure
		Map<Integer, List<int[]>> pages = new TreeMap<>();
		PartData p0 = parts.get(0);
		int page = 1;
		for (int m = 1; m <= measureCount; m++) {
			MeasureData md = p0.measures.get(m - 1);
			if (m == 1) {
				pages.computeIfAbsent(1, k -> new ArrayList<>()).add(new int[] { 1, 1 });
				continue;
			}
			if (md.newPage) {
				page++;
				pages.computeIfAbsent(page, k -> new ArrayList<>()).add(new int[] { m, m });
			} else if (md.newSystem) {
				pages.computeIfAbsent(page, k -> new ArrayList<>()).add(new int[] { m, m });
			} else {
				List<int[]> sys = pages.get(page);
				sys.get(sys.size() - 1)[1] = m;
			}
		}
		int stavesPerSystem = 0;
		for (PartData p : parts) {
			stavesPerSystem += p.staves;
		}
		List<Map<String, Object>> misses = new ArrayList<>();
		for (OmrLog.ClefMiss cm : log.clefMisses) {
			List<int[]> sys = pages.get(cm.page());
			int sysIdx;
			int pos;
			List<List<Integer>> logged = log.systems.get(cm.page());
			if (logged != null) {
				sysIdx = -1;
				pos = -1;
				for (int i = 0; i < logged.size(); i++) {
					int at = logged.get(i).indexOf(cm.staff());
					if (at >= 0) {
						sysIdx = i;
						pos = at;
					}
				}
			} else {
				sysIdx = (cm.staff() - 1) / Math.max(1, stavesPerSystem);
				pos = (cm.staff() - 1) % Math.max(1, stavesPerSystem);
			}
			Map<String, Object> e = new LinkedHashMap<>();
			e.put("page", cm.page());
			e.put("page_staff", cm.staff());
			if (sys == null || sysIdx < 0 || sysIdx >= sys.size() || pos < 0 || pos >= tracks.size()) {
				e.put("mapped", false);
				misses.add(e);
				continue;
			}
			int[] range = sys.get(sysIdx);
			TrackOut t = tracks.get(pos);
			e.put("track", t.number);
			e.put("measures", range[0] + "-" + range[1]);
			misses.add(e);
			for (int m = range[0]; m <= range[1]; m++) {
				// only until a clef of the file for that staff appears inside the system
				out.computeIfAbsent(t.number, k -> new TreeSet<>()).add(m);
			}
			systemStartOfFrame.put(t.number + ":" + range[0], range[0]);
			for (int m = range[0]; m <= range[1]; m++) {
				frameSystemStart.put(t.number + ":" + m, range[0]);
				flag(m, t.number, "clef_not_recognised", "Audiveris 로그: " + cm.page() + "쪽 보표 " + cm.staff()
						+ " 머리 음자리표를 못 읽음 — 높은음자리표로 읽힘");
			}
		}
		info.put("clef_not_recognised", misses);
		info.put("beam_guess_pages", new ArrayList<>(log.beamGuessPages));
		if (log.exportError) {
			info.put("export_error", true);
		}
		return out;
	}

	private final Map<String, Integer> systemStartOfFrame = new HashMap<>();
	private final Map<String, Integer> frameSystemStart = new HashMap<>();

	// ---------------------------------------------------------------------- pitch

	private static List<NoteData> inOrder(MeasureData md) {
		List<NoteData> l = new ArrayList<>(md.notes);
		l.sort(Comparator.comparingLong((NoteData x) -> x.onset).thenComparingInt(x -> x.index));
		return l;
	}

	private static TrackOut trackOf(PartData p, List<TrackOut> tracks, NoteData nd) {
		return tracks.get(p.firstTrack + Math.min(Math.max(nd.staff, 1), p.staves) - 1);
	}

	/** The clef a note's {@code <pitch>} was computed under. ev: the file's clef element (null = none before the note). */
	private record Frame(ClefEv ev, Manifest.Clef clef, boolean fromLog) {}

	private Frame frameOf(PartData p, TrackOut t, int m, NoteData nd, Map<Integer, Set<Integer>> trebleFrame) {
		ClefEv ev = clefAt(p, nd.staff, m, nd.onset);
		Set<Integer> tf = trebleFrame.get(t.number);
		if (tf != null && tf.contains(m)) {
			Integer sysStart = frameSystemStart.get(t.number + ":" + m);
			if (ev == null || sysStart == null || ev.measure() < sysStart) {
				return new Frame(ev, TREBLE, true);
			}
		}
		return new Frame(ev, ev == null ? TREBLE : ev.clef(), false);
	}

	/**
	 * Staff line of a note under the true clef of a manifest entry, as a diatonic number (octave * 7 + step). The octave
	 * of the file clef's small 8 is taken out of {@code <pitch>} first, unless clef_octave says it is not in there.
	 */
	private int lineUnder(Manifest.Clef trueClef, Frame f, NoteData nd) {
		int frameOctave = "apply".equals(opt.clefOctave()) || !f.clef().pitched() ? 0 : f.clef().octave();
		return nd.octave * 7 + nd.step - 7 * frameOctave - f.clef().bottom() + trueClef.bottom();
	}

	private int ottavaOf(PartData p, TrackOut t, int m, NoteData nd, ResolvedManifest rm) {
		return rm.hasOttava ? rm.ottavaAt(t.number, m) : fileOttava(p, nd.staff, m, nd.onset);
	}

	/** End and alteration of a note that starts a tie. */
	private record Held(long end, double alter) {}

	/**
	 * Alteration of every note of a measure (into {@link NoteData#clefAlter}); under a manifest clef entry it is read off
	 * the page: the sign printed on the note; else the alteration of the note it is tied to (also over the barline, where no
	 * sign is printed again, and also when that note stands before the entry); else the sign printed earlier in the bar on
	 * the same line, a grace or cue note's included; else, when the file's {@code <alter>} is not what its key gives, that
	 * alteration (the file knows a sign that is not in its notes); else the key, on the step of the true clef.
	 *
	 * <p>A tie into the measure comes from the measure played before it: a second ending goes on from the measure before the
	 * first one. When that one holds no such tie (the jump back to a note that is tied from before the repeat), it comes
	 * from the measure written before it.</p>
	 *
	 * @param played  open ties (staff:sounding diatonic) at the end of the measure played before this one
	 * @param written the same for the measure written before this one
	 * @return the ties this measure leaves open
	 */
	private Map<String, Held> alterUnderClefEntries(PartData p, int m, Map<String, Held> played, Map<String, Held> written,
			List<TrackOut> tracks, ResolvedManifest rm, Map<Integer, Set<Integer>> trebleFrame) {
		long tol = ppq / 32;
		Map<String, Held> ties = new HashMap<>();
		Map<String, Double> signs = new HashMap<>();
		for (NoteData nd : inOrder(p.measures.get(m - 1))) {
			if (nd.rest || nd.step < 0) {
				continue;
			}
			TrackOut t = trackOf(p, tracks, nd);
			Frame f = frameOf(p, t, m, nd, trebleFrame);
			Manifest.Clef entry = f.clef().pitched() ? rm.clefAt(t.number, m) : null;
			int line = entry == null ? nd.octave * 7 + nd.step : lineUnder(entry, f, nd);
			Double sign = signOf(nd);
			if (sign != null) {
				signs.put(nd.staff + ":" + line, sign);
			}
			if (nd.grace || nd.cue) {
				continue;
			}
			int clefOctave = entry != null ? entry.octave()
					: "apply".equals(opt.clefOctave()) && !f.fromLog() && f.clef().pitched() ? f.clef().octave() : 0;
			String key = nd.staff + ":" + (line + 7 * clefOctave
					+ 7 * ((ottavaOf(p, t, m, nd, rm) + rm.octaveAt(t.number, m)) / 12));
			Held in = ties.get(key);
			Held tied = !nd.tieStop ? null : in != null && Math.abs(in.end() - nd.onset) <= tol ? in
					: nd.onset <= tol ? played.getOrDefault(key, written.get(key)) : null;
			if (entry == null) {
				nd.clefAlter = nd.alter;
			} else if (sign != null) {
				nd.clefAlter = sign;
			} else if (tied != null) {
				nd.clefAlter = tied.alter();
			} else if (signs.containsKey(nd.staff + ":" + line)) {
				nd.clefAlter = signs.get(nd.staff + ":" + line);
			} else if (Math.round(nd.alter) != keyAlter(keyAt(p, nd.staff, m, nd.onset), nd.step)) {
				nd.clefAlter = nd.alter;
			} else {
				nd.clefAlter = keyAlter(keyAt(p, 0, m, nd.onset), Math.floorMod(line, 7));
			}
			if (nd.tieStart) {
				ties.put(key, new Held(nd.onset + nd.dur, nd.clefAlter));
			} else if (tied != null && tied == in) {
				ties.remove(key);
			}
		}
		return ties;
	}

	/** MIDI pitch of a note without its alteration, which a tie can change from one pass of a repeat to the next. */
	private int pitchOf(PartData p, TrackOut t, int m, NoteData nd, ResolvedManifest rm, Map<Integer, Set<Integer>> trebleFrame,
			int[] counters, Set<String> missingClefFlagged) {
		Frame f = frameOf(p, t, m, nd, trebleFrame);
		if (f.ev() == null && omr && !f.fromLog() && t.type.equals("pitched") && missingClefFlagged.add(t.number + ":" + m)) {
			flag(m, t.number, "clef_not_recognised", "보표에 음자리표가 없음 — 높은음자리표로 봄");
		}
		// MusicXML <pitch> already holds the octave of a clef's small 8 (<clef-octave-change>): notation programs and
		// Audiveris 5.11 alike (measured: guitar staves read as treble-8vb come out at sounding
		// pitch). Only clef_octave "apply" says this file wrote the pitch as if the clef had no small 8.
		Manifest.Clef override = rm.clefAt(t.number, m);
		int pitch;
		if (override != null && f.clef().pitched()) {
			int line = lineUnder(override, f, nd);
			pitch = 12 * (Math.floorDiv(line, 7) + 1) + STEP_SEMI[Math.floorMod(line, 7)] + 12 * override.octave();
			counters[2]++;
		} else {
			pitch = 12 * (nd.octave + 1) + STEP_SEMI[nd.step];
			if ("apply".equals(opt.clefOctave()) && !f.fromLog() && f.clef().pitched() && f.clef().octave() != 0) {
				pitch += 12 * f.clef().octave();
				counters[0]++;
			}
		}
		// ottava
		int sh = ottavaOf(p, t, m, nd, rm);
		if (sh != 0) {
			pitch += sh;
			counters[rm.hasOttava ? 3 : 1]++;
		}
		pitch += transposeAt(p, nd.staff, m, nd.onset);
		int oc = rm.octaveAt(t.number, m);
		if (oc != 0) {
			pitch += oc;
			counters[4]++;
		}
		return pitch;
	}

	/** Alteration of the sign printed on the note (null = none); for a sign this table does not know, the file's alter. */
	private static Double signOf(NoteData nd) {
		if (nd.accidental == null || nd.accidental.isBlank()) {
			return null;
		}
		return switch (nd.accidental.trim()) {
			case "sharp", "natural-sharp" -> 1.0;
			case "flat", "natural-flat" -> -1.0;
			case "natural" -> 0.0;
			case "double-sharp", "sharp-sharp" -> 2.0;
			case "flat-flat" -> -2.0;
			default -> nd.alter;
		};
	}

	private static int keyAlter(int fifths, int step) {
		if (fifths > 0) {
			for (int i = 0; i < Math.min(7, fifths); i++) {
				if (SHARP_ORDER[i] == step) {
					return 1;
				}
			}
		} else if (fifths < 0) {
			for (int i = 0; i < Math.min(7, -fifths); i++) {
				if (FLAT_ORDER[i] == step) {
					return -1;
				}
			}
		}
		return 0;
	}

	private static ClefEv clefAt(PartData p, int staff, int m, long pos) {
		ClefEv best = null;
		for (ClefEv e : p.clefs) {
			if (e.staff() != staff) {
				continue;
			}
			if (e.measure() < m || (e.measure() == m && e.pos() <= pos)) {
				best = e;
			}
		}
		return best;
	}

	/** Key in force: the one the file states for that staff; staff 0 = the last one stated for any staff. */
	private static int keyAt(PartData p, int staff, int m, long pos) {
		int f = 0;
		for (KeyEv e : p.keys) {
			if (staff != 0 && e.staff() != 0 && e.staff() != staff) {
				continue;
			}
			if (e.measure() < m || (e.measure() == m && e.pos() <= pos)) {
				f = e.fifths();
			}
		}
		return f;
	}

	private static int transposeAt(PartData p, int staff, int m, long pos) {
		int t = 0;
		for (TransposeEv e : p.transposes) {
			if ((e.measure() < m || e.measure() == m && e.pos() <= pos) && (e.staff() == 0 || e.staff() == staff)) {
				t = e.semitones();
			}
		}
		return t;
	}

	/** Octave shift of the file's octave-shift marks at (staff, measure, position), per the ottava option. */
	private int fileOttava(PartData p, int staff, int m, long pos) {
		String o = opt.ottava() == null ? "auto" : opt.ottava();
		boolean apply = o.equals("apply") || (o.equals("auto") && omr);
		if (!apply) {
			return 0;
		}
		int shift = 0;
		for (int i = 0; i < p.shifts.size(); i++) {
			ShiftEv s = p.shifts.get(i);
			if (s.staff() != staff || !(s.type().equals("up") || s.type().equals("down"))) {
				continue;
			}
			if (s.measure() > m || (s.measure() == m && s.pos() > pos)) {
				continue;
			}
			// end: a matching stop later in the part, else the end of the start measure
			int endM = s.measure();
			long endPos = Long.MAX_VALUE;
			for (int j = i + 1; j < p.shifts.size(); j++) {
				ShiftEv st = p.shifts.get(j);
				if (st.staff() == staff && st.type().equals("stop") && st.number().equals(s.number())) {
					endM = st.measure();
					endPos = st.pos();
					break;
				}
			}
			boolean inside = m < endM || (m == endM && pos < endPos);
			if (inside) {
				int octaves = s.size() >= 22 ? 3 : s.size() >= 15 ? 2 : 1;
				shift = (s.type().equals("up") ? -12 : 12) * octaves;
			}
		}
		return shift;
	}

	private int velocity(PartData p, NoteData nd, int m, long pos) {
		double pct = -1;
		if (nd.dynPct != null) {
			pct = nd.dynPct;
		} else {
			for (DynEv d : p.dyns) {
				if (d.measure() < m || (d.measure() == m && d.pos() <= pos)) {
					pct = d.pct();
				}
			}
		}
		return pct < 0 ? opt.defaultVelocity() : clamp((int) Math.round(pct * 0.9), 1, 127);
	}

	// ---------------------------------------------------------------------- suspicious per track

	private void suspiciousPerTrack(List<TrackOut> tracks, Map<Integer, Map<Integer, Integer>> counts) {
		for (TrackOut t : tracks) {
			Map<Integer, Integer> c = counts.getOrDefault(t.number, Map.of());
			// file octave-shift marks
			for (ShiftEv s : t.part.shifts) {
				if (s.staff() == t.staff && !s.type().equals("stop") && !s.type().equals("continue")) {
					flag(s.measure(), t.number, "ottava_present", "8va/8vb 표시(" + s.type() + " " + s.size() + ")");
				}
			}
			// empty measure between full ones
			for (int m = 2; m < measureCount; m++) {
				if (c.getOrDefault(m, 0) == 0 && c.getOrDefault(m - 1, 0) >= 2 && c.getOrDefault(m + 1, 0) >= 2) {
					flag(m, t.number, "empty_between_full", "앞뒤 마디에는 음이 있는데 이 마디는 빔");
				}
			}
			// register jump: the median pitch jumps by 15+ semitones against both neighbours with notes
			TreeMap<Integer, Integer> med = new TreeMap<>();
			Map<Integer, List<Integer>> byM = new HashMap<>();
			Set<Integer> seen = new HashSet<>();
			for (Out o : t.notes) {
				byM.computeIfAbsent(o.fileMeasure, k -> new ArrayList<>()).add(o.pitch);
			}
			byM.forEach((m, l) -> {
				l.sort(null);
				med.put(m, l.get(l.size() / 2));
			});
			for (Map.Entry<Integer, Integer> e : med.entrySet()) {
				Map.Entry<Integer, Integer> a = med.lowerEntry(e.getKey());
				Map.Entry<Integer, Integer> b = med.higherEntry(e.getKey());
				if (a == null || b == null || !seen.add(e.getKey())) {
					continue;
				}
				int da = e.getValue() - a.getValue();
				int db = e.getValue() - b.getValue();
				if (Math.abs(da) >= 15 && Math.abs(db) >= 15 && Integer.signum(da) == Integer.signum(db)) {
					flag(e.getKey(), t.number, "register_jump", "음역 중앙값 " + name(e.getValue()) + ", 앞뒤 " + name(a.getValue())
							+ "·" + name(b.getValue()));
				}
			}
		}
	}

	// ====================================================================== manifest resolution

	private record ResolvedNote(int track, Manifest.NoteFix fix) {}

	private record ResolvedTie(int track, Manifest.TieFix fix) {}

	/** A repeat entry: measures from..to of track take measures srcFrom.. of srcTrack, shifted; index = entry number. */
	private record ResolvedRepeat(int index, int track, int from, int to, int srcTrack, int srcFrom, int semitones) {
		int srcTo() {
			return srcFrom + (to - from);
		}
	}

	private static final class ResolvedManifest {
		final Map<Integer, Map<Integer, Manifest.Clef>> clef = new HashMap<>();
		final Map<Integer, Map<Integer, Integer>> ottava = new HashMap<>();
		final Map<Integer, Map<Integer, Integer>> octave = new HashMap<>();
		final Map<Integer, Manifest.TimeFix> time = new HashMap<>();
		final Set<Integer> drop = new HashSet<>();
		final Map<Integer, Set<Integer>> rest = new HashMap<>(); // track 0 = all
		final List<ResolvedNote> notes = new ArrayList<>();
		final List<ResolvedTie> ties = new ArrayList<>();
		/** In the order they are applied (a source that is another entry's target comes after that entry). */
		final List<ResolvedRepeat> repeats = new ArrayList<>();
		boolean hasOttava;

		/** The repeat entry that fills this measure, null = none. */
		ResolvedRepeat repeatInto(int t, int m) {
			for (ResolvedRepeat r : repeats) {
				if (r.track() == t && m >= r.from() && m <= r.to()) {
					return r;
				}
			}
			return null;
		}

		final Map<String, Integer> counts = new LinkedHashMap<>();

		Manifest.Clef clefAt(int t, int m) {
			Map<Integer, Manifest.Clef> c = clef.get(t);
			return c == null ? null : c.get(m);
		}

		int ottavaAt(int t, int m) {
			Map<Integer, Integer> c = ottava.get(t);
			return c == null ? 0 : c.getOrDefault(m, 0);
		}

		int octaveAt(int t, int m) {
			Map<Integer, Integer> c = octave.get(t);
			return c == null ? 0 : c.getOrDefault(m, 0);
		}

		boolean restAt(int t, int m) {
			Set<Integer> a = rest.get(0);
			Set<Integer> b = rest.get(t);
			return (a != null && a.contains(m)) || (b != null && b.contains(m));
		}
	}

	private ResolvedManifest resolveManifest(List<TrackOut> tracks) {
		ResolvedManifest r = new ResolvedManifest();
		if (manifest == null) {
			return r;
		}
		List<String> problems = new ArrayList<>();
		r.hasOttava = manifest.hasOttava;
		for (Manifest.ClefFix f : manifest.clefs) {
			Integer t = track(f.ref(), tracks, problems, "clef");
			if (t != null && measures(f.from(), f.to(), "clef " + f.ref(), problems)) {
				TrackOut to = tracks.get(t - 1);
				if (!to.type.equals("pitched")) {
					problems.add("clef: " + f.ref() + "는 " + to.type + " 보표라 음자리표를 바꿀 수 없음");
					continue;
				}
				for (int m = f.from(); m <= f.to(); m++) {
					if (r.clef.computeIfAbsent(t, k -> new HashMap<>()).put(m, f.clef()) != null) {
						problems.add("clef: " + f.ref() + " 마디 " + m + "에 음자리표가 두 번 적힘");
						break;
					}
				}
				r.counts.merge("clef", f.to() - f.from() + 1, Integer::sum);
			}
		}
		for (Manifest.OttavaFix f : manifest.ottavas) {
			Integer t = track(f.ref(), tracks, problems, "ottava");
			if (t != null && measures(f.from(), f.to(), "ottava " + f.ref(), problems)) {
				for (int m = f.from(); m <= f.to(); m++) {
					if (r.ottava.computeIfAbsent(t, k -> new HashMap<>()).put(m, f.semitones()) != null) {
						problems.add("ottava: " + f.ref() + " 마디 " + m + "에 두 항목이 겹침(한 마디에 하나만)");
						break;
					}
				}
				r.counts.merge("ottava", f.to() - f.from() + 1, Integer::sum);
			}
		}
		for (Manifest.OctaveFix f : manifest.octaves) {
			Integer t = track(f.ref(), tracks, problems, "octave");
			if (t != null && measures(f.from(), f.to(), "octave " + f.ref(), problems)) {
				for (int m = f.from(); m <= f.to(); m++) {
					if (r.octave.computeIfAbsent(t, k -> new HashMap<>()).put(m, f.semitones()) != null) {
						problems.add("octave: " + f.ref() + " 마디 " + m + "에 두 항목이 겹침(한 마디에 하나만)");
						break;
					}
				}
				r.counts.merge("octave", f.to() - f.from() + 1, Integer::sum);
			}
		}
		for (Manifest.TimeFix f : manifest.times) {
			if (measures(f.from(), f.to(), "time", problems)) {
				for (int m = f.from(); m <= f.to(); m++) {
					if (r.time.put(m, f) != null) {
						problems.add("time: 마디 " + m + "에 박자가 두 번 적힘");
						break;
					}
				}
				r.counts.merge("time", f.to() - f.from() + 1, Integer::sum);
			}
		}
		for (Manifest.DropFix f : manifest.drops) {
			if (measures(f.from(), f.to(), "drop", problems)) {
				for (int m = f.from(); m <= f.to(); m++) {
					if (!r.drop.add(m)) {
						problems.add("drop: 마디 " + m + "가 두 번 적힘");
						break;
					}
				}
				r.counts.merge("drop", f.to() - f.from() + 1, Integer::sum);
			}
		}
		for (Manifest.RestFix f : manifest.rests) {
			Integer t = f.ref() == null ? Integer.valueOf(0) : track(f.ref(), tracks, problems, "rest");
			if (t != null && measures(f.from(), f.to(), "rest", problems)) {
				for (int m = f.from(); m <= f.to(); m++) {
					if (!r.rest.computeIfAbsent(t, k -> new HashSet<>()).add(m)) {
						problems.add("rest: " + (t == 0 ? "모든 트랙" : "track " + t) + " 마디 " + m + "가 두 번 적힘");
						break;
					}
				}
				r.counts.merge("rest", f.to() - f.from() + 1, Integer::sum);
			}
		}
		Set<Integer> restAll = r.rest.getOrDefault(0, Set.of());
		for (Map.Entry<Integer, Set<Integer>> e : r.rest.entrySet()) {
			if (e.getKey() != 0) {
				for (int m : new TreeSet<>(e.getValue())) {
					if (restAll.contains(m)) {
						problems.add("rest: track " + e.getKey() + " 마디 " + m + "가 모든 트랙 rest와 겹침");
						break;
					}
				}
			}
		}
		for (Manifest.NoteFix f : manifest.notes) {
			Integer t = track(f.ref(), tracks, problems, "notes");
			if (t != null && measures(f.measure(), f.measure(), "notes " + f.ref(), problems)) {
				r.notes.add(new ResolvedNote(t, f));
			}
		}
		if (!manifest.notes.isEmpty()) {
			r.counts.put("notes", manifest.notes.size());
		}
		for (Manifest.TieFix f : manifest.ties) {
			Integer t = track(f.ref(), tracks, problems, "tie");
			if (t != null && measures(f.measure(), f.measure(), "tie " + f.ref(), problems)) {
				if (r.drop.contains(f.measure())) {
					// a tie in a removed measure would do nothing: said, not counted as applied
					problems.add("tie: " + f.ref() + " 마디 " + f.measure() + "는 drop으로 뺀 마디");
					continue;
				}
				r.ties.add(new ResolvedTie(t, f));
			}
		}
		if (!manifest.ties.isEmpty()) {
			r.counts.put("tie", manifest.ties.size());
		}
		resolveRepeats(r, tracks, problems);
		if (r.drop.size() >= measureCount) {
			problems.add("drop: 모든 마디를 지움");
		}
		if (!problems.isEmpty()) {
			throw Manifest.rejected(problems);
		}
		return r;
	}

	/**
	 * Repeat entries: tracks and measures exist, same staff type, source and target do not overlap, one entry per target
	 * measure, no rest·notes·tie entry and no drop on a target measure, no drop on a source measure; then ordered so that
	 * an entry whose source is filled by another entry comes after it (a cycle is rejected).
	 */
	private void resolveRepeats(ResolvedManifest r, List<TrackOut> tracks, List<String> problems) {
		List<ResolvedRepeat> all = new ArrayList<>();
		Map<Integer, Map<Integer, Integer>> target = new HashMap<>();
		for (int i = 0; i < manifest.repeats.size(); i++) {
			Manifest.RepeatFix f = manifest.repeats.get(i);
			String w = "repeat[" + i + "]";
			Integer t = track(f.ref(), tracks, problems, "repeat");
			Integer st = f.sourceTrack() == null ? t
					: track(new Manifest.TrackRef(f.sourceTrack(), null, null), tracks, problems, w + " source_track");
			if (t == null || st == null) {
				continue;
			}
			int srcTo = f.sourceFrom() + (f.to() - f.from());
			if (!measures(f.from(), f.to(), w, problems) | !measures(f.sourceFrom(), srcTo, w + " 원본(source_from부터 "
					+ (f.to() - f.from() + 1) + "마디)", problems)) {
				continue;
			}
			String tt = tracks.get(t - 1).type;
			String ts = tracks.get(st - 1).type;
			if (!tt.equals(ts)) {
				problems.add(w + ": track " + t + "(" + tt + ")와 원본 track " + st + "(" + ts + ")의 보표 종류가 다름");
				continue;
			}
			if (t.equals(st) && f.sourceFrom() <= f.to() && srcTo >= f.from()) {
				problems.add(w + ": 원본 마디 " + f.sourceFrom() + "-" + srcTo + "와 대상 마디 " + f.from() + "-" + f.to() + "가 겹침");
				continue;
			}
			boolean ok = true;
			for (int m = f.from(); m <= f.to() && ok; m++) {
				Integer other = target.computeIfAbsent(t, k -> new HashMap<>()).put(m, i);
				if (other != null) {
					problems.add("repeat[" + other + "]와 " + w + "가 track " + t + " 마디 " + m + "를 함께 채움");
					ok = false;
				}
				if (r.drop.contains(m)) {
					problems.add(w + ": 대상 마디 " + m + "는 drop으로 뺀 마디");
					ok = false;
				}
				if (r.restAt(t, m)) {
					problems.add(w + ": track " + t + " 마디 " + m + "에 rest도 적힘(대상 마디는 원본의 음으로 채워짐)");
					ok = false;
				}
			}
			for (int m = f.sourceFrom(); m <= srcTo && ok; m++) {
				if (r.drop.contains(m)) {
					problems.add(w + ": 원본 마디 " + m + "는 drop으로 뺀 마디");
					ok = false;
				}
			}
			for (ResolvedNote rn : r.notes) {
				if (rn.track() == t && rn.fix().measure() >= f.from() && rn.fix().measure() <= f.to()) {
					problems.add(w + ": track " + t + " 마디 " + rn.fix().measure() + "에 notes도 적힘(대상 마디는 원본의 음으로 채워짐 — "
							+ "원본 마디를 고칠 것)");
					ok = false;
				}
			}
			for (ResolvedTie rt : r.ties) {
				if (rt.track() == t && rt.fix().measure() >= f.from() && rt.fix().measure() <= f.to()) {
					problems.add(w + ": track " + t + " 마디 " + rt.fix().measure() + "에 tie도 적힘(대상 마디는 원본의 음으로 채워짐 — "
							+ "원본 마디를 고칠 것)");
					ok = false;
				}
			}
			if (ok) {
				all.add(new ResolvedRepeat(i, t, f.from(), f.to(), st, f.sourceFrom(), f.semitones()));
				r.counts.merge("repeat", f.to() - f.from() + 1, Integer::sum);
			}
		}
		// order: an entry reads its source only after every entry that fills part of that source
		List<ResolvedRepeat> left = new ArrayList<>(all);
		while (!left.isEmpty()) {
			ResolvedRepeat next = null;
			for (ResolvedRepeat a : left) {
				boolean waits = false;
				for (ResolvedRepeat b : left) {
					if (b != a && b.track() == a.srcTrack() && b.from() <= a.srcTo() && b.to() >= a.srcFrom()) {
						waits = true;
						break;
					}
				}
				if (!waits) {
					next = a;
					break;
				}
			}
			if (next == null) {
				List<String> names = new ArrayList<>();
				left.forEach(a -> names.add("repeat[" + a.index() + "]"));
				problems.add("repeat: 원본과 대상이 서로를 기다리는 순환 — " + String.join(", ", names));
				break;
			}
			r.repeats.add(next);
			left.remove(next);
		}
	}

	private Integer track(Manifest.TrackRef ref, List<TrackOut> tracks, List<String> problems, String where) {
		if (ref.track() != null) {
			if (ref.track() < 1 || ref.track() > tracks.size()) {
				problems.add(where + ": track " + ref.track() + "이 없음(1~" + tracks.size() + ")");
				return null;
			}
			return ref.track();
		}
		PartData p = null;
		for (PartData x : parts) {
			if (x.id.equals(ref.part())) {
				p = x;
			}
		}
		if (p == null) {
			try {
				int i = Integer.parseInt(ref.part());
				if (i >= 1 && i <= parts.size()) {
					p = parts.get(i - 1);
				}
			} catch (NumberFormatException ignored) {
				// not a number either
			}
		}
		if (p == null) {
			List<String> ids = new ArrayList<>();
			parts.forEach(x -> ids.add(x.id));
			problems.add(where + ": part " + ref.part() + "가 없음(" + ids + " 또는 1~" + parts.size() + ")");
			return null;
		}
		int staff = ref.staff() == null ? 1 : ref.staff();
		if (staff < 1 || staff > p.staves) {
			problems.add(where + ": part " + p.id + "에 staff " + staff + "가 없음(1~" + p.staves + ")");
			return null;
		}
		return p.firstTrack + staff;
	}

	private boolean measures(int from, int to, String where, List<String> problems) {
		if (from < 1 || to > measureCount) {
			problems.add(where + ": 마디 " + from + (to != from ? "~" + to : "") + "가 없음(1~" + measureCount + ")");
			return false;
		}
		return true;
	}

	// ====================================================================== report

	private Map<String, Object> report(MxlFile.Loaded loaded, List<TrackOut> tracks, List<Integer> order, long[] len,
			long[] nominal, List<Map<String, Object>> lengthNotes, ResolvedManifest rm, Map<String, Object> applied,
			Map<String, Object> logInfo, int noteCount, String lenMode) {
		Map<String, Object> r = new LinkedHashMap<>();
		r.put("format", loaded.compressed() ? "mxl" : "musicxml");
		if (loaded.entry() != null) {
			r.put("entry", loaded.entry());
		}
		Map<String, Object> src = new LinkedHashMap<>();
		src.put("software", software);
		src.put("detected", isOmrSoftware() ? "omr" : "notation");
		src.put("used", omr ? "omr" : "notation");
		r.put("source", src);
		Map<String, Object> o = new LinkedHashMap<>();
		o.put("repeats", repeatMode);
		o.put("ottava", (opt.ottava() == null ? "auto" : opt.ottava()) + (rm.hasOttava ? " (manifest의 ottava 목록으로 바꿈)" : ""));
		o.put("clef_octave", opt.clefOctave() == null ? "auto" : opt.clefOctave());
		o.put("measure_lengths", lenMode);
		r.put("options", o);
		r.put("ppq", ppq);
		List<Map<String, Object>> tl = new ArrayList<>();
		for (TrackOut t : tracks) {
			Map<String, Object> e = new LinkedHashMap<>();
			e.put("track", t.number);
			e.put("part", t.part.id);
			e.put("part_name", t.part.name);
			e.put("staff", t.staff);
			e.put("type", t.type);
			e.put("notes", t.notes.size());
			int lo = 128;
			int hi = -1;
			for (Out x : t.notes) {
				lo = Math.min(lo, x.pitch);
				hi = Math.max(hi, x.pitch);
			}
			e.put("lowest", hi < 0 ? null : name(lo));
			e.put("highest", hi < 0 ? null : name(hi));
			e.put("measures_with_notes", t.fileMeasuresWithNotes.size());
			e.put("first_measure", t.fileMeasuresWithNotes.isEmpty() ? null : ((TreeSet<Integer>) t.fileMeasuresWithNotes).first());
			e.put("last_measure", t.fileMeasuresWithNotes.isEmpty() ? null : ((TreeSet<Integer>) t.fileMeasuresWithNotes).last());
			Map<String, Integer> skipped = new LinkedHashMap<>();
			put(skipped, "grace", t.grace);
			put(skipped, "cue", t.cue);
			put(skipped, "unpitched", t.unpitchedSkipped);
			put(skipped, "tab_without_pitch", t.tabNoPitch);
			put(skipped, "past_measure_end", t.overflowDropped);
			put(skipped, "manifest_rest", t.restCleared);
			e.put("skipped", skipped);
			Map<String, Integer> fixed = new LinkedHashMap<>();
			put(fixed, "unpitched_as_drums", t.unpitchedMapped);
			put(fixed, "trimmed_at_measure_end", t.overflowTrimmed);
			put(fixed, "same_pitch_overlaps_cut", t.overlapsTrimmed);
			put(fixed, "same_pitch_duplicates_merged", t.duplicatesMerged);
			put(fixed, "tie_without_start", t.tieGaps);
			put(fixed, "manifest_notes_replaced", t.replaced);
			e.put("fixed", fixed);
			tl.add(e);
		}
		r.put("tracks", tl);
		Map<String, Object> ms = new LinkedHashMap<>();
		ms.put("in_file", measureCount);
		ms.put("played", order.size());
		ms.put("order", ranges(order));
		List<Map<String, Object>> labels = new ArrayList<>();
		for (int m = 1; m <= measureCount && labels.size() < 50; m++) {
			String num = parts.get(0).measures.get(m - 1).number;
			if (num != null && !num.equals(String.valueOf(m))) {
				Map<String, Object> e = new LinkedHashMap<>();
				e.put("measure", m);
				e.put("number", num);
				labels.add(e);
			}
		}
		if (!labels.isEmpty()) {
			ms.put("labels", labels);
		}
		ms.put("length_changes", lengthNotes.size() > 100 ? lengthNotes.subList(0, 100) : lengthNotes);
		r.put("measures", ms);
		Map<String, Object> rep = new LinkedHashMap<>();
		rep.put("unrolled_jumps", repeatsUnrolled);
		if (repeatCap != null) {
			rep.put("stopped_at_cap", repeatCap);
		}
		rep.put("endings_ignored", ranges(endingsIgnored));
		rep.put("repeats_ignored", repeatsIgnored);
		if (!notPlayed.isEmpty()) {
			rep.put("not_played", ranges(notPlayed));
		}
		rep.put("jumps_not_followed", jumpsNotFollowed.size() > 30 ? jumpsNotFollowed.subList(0, 30) : jumpsNotFollowed);
		r.put("repeats", rep);
		r.put("pitch_fixes", applied);
		if (!logInfo.isEmpty()) {
			r.put("omr_log", logInfo);
		}
		if (manifest != null) {
			Map<String, Object> mf = new LinkedHashMap<>();
			mf.put("applied", rm.counts);
			if (rm.hasOttava) {
				List<String> replaced = new ArrayList<>();
				for (PartData p : parts) {
					for (ShiftEv s : p.shifts) {
						if (!s.type().equals("stop") && !s.type().equals("continue")) {
							int t = p.firstTrack + Math.min(s.staff(), p.staves);
							boolean match = rm.ottavaAt(t, s.measure()) != 0;
							replaced.add("track " + t + " m" + s.measure() + " " + s.type() + (match ? " (manifest에도 있음)"
									: " (manifest에 없음)"));
						}
					}
				}
				mf.put("file_ottava_marks_replaced", replaced);
			}
			r.put("manifest", mf);
		}
		List<Map<String, Object>> sus = new ArrayList<>();
		Map<String, Integer> byReason = new TreeMap<>();
		for (Suspicious s : suspicious.values()) {
			for (String reason : s.reasons()) {
				byReason.merge(reason, 1, Integer::sum);
			}
			if (sus.size() < MAX_SUSPICIOUS) {
				Map<String, Object> e = new LinkedHashMap<>();
				e.put("measure", s.measure());
				if (s.number() != null && !s.number().equals(String.valueOf(s.measure()))) {
					e.put("number", s.number());
				}
				e.put("tracks", s.tracks());
				e.put("reasons", s.reasons());
				e.put("details", s.details());
				List<String> covered = coveredBy(rm, s);
				if (!covered.isEmpty()) {
					e.put("manifest", covered);
				}
				sus.add(e);
			}
		}
		r.put("suspicious", sus);
		if (suspicious.size() > MAX_SUSPICIOUS) {
			r.put("suspicious_truncated", suspicious.size());
		}
		Map<String, Object> tot = new LinkedHashMap<>();
		tot.put("tracks", tracks.size());
		tot.put("notes", noteCount);
		tot.put("measures", order.size());
		tot.put("suspicious_measures", suspicious.size());
		tot.put("suspicious_by_reason", byReason);
		r.put("totals", tot);
		r.put("warnings", warnings);
		List<String> noDiv = new ArrayList<>();
		for (PartData p : parts) {
			if (p.divisionsMissing) {
				noDiv.add(p.id);
			}
		}
		if (!noDiv.isEmpty()) {
			r.put("divisions_missing", noDiv);
		}
		return r;
	}

	/** Manifest kinds that touch a suspicious measure (on one of its tracks, or the whole measure). */
	private List<String> coveredBy(ResolvedManifest rm, Suspicious s) {
		List<String> l = new ArrayList<>();
		if (manifest == null) {
			return l;
		}
		int m = s.measure();
		Set<Integer> ts = s.tracks().isEmpty() ? rm.clef.keySet() : s.tracks();
		for (int t : ts) {
			if (rm.clefAt(t, m) != null && !l.contains("clef")) {
				l.add("clef");
			}
			if (rm.ottavaAt(t, m) != 0 && !l.contains("ottava")) {
				l.add("ottava");
			}
			if (rm.octaveAt(t, m) != 0 && !l.contains("octave")) {
				l.add("octave");
			}
			if (rm.restAt(t, m) && !l.contains("rest")) {
				l.add("rest");
			}
		}
		if (rm.time.containsKey(m)) {
			l.add("time");
		}
		for (ResolvedNote rn : rm.notes) {
			if (rn.fix().measure() == m && !l.contains("notes")) {
				l.add("notes");
			}
		}
		for (ResolvedTie rt : rm.ties) {
			if (rt.fix().measure() == m && !l.contains("tie")) {
				l.add("tie");
			}
		}
		for (int t : ts) {
			if (rm.repeatInto(t, m) != null && !l.contains("repeat")) {
				l.add("repeat");
			}
		}
		return l;
	}

	private boolean clefOctaveWarned;

	private boolean audiverisFile() {
		for (String x : software) {
			if (x.toLowerCase(Locale.ROOT).contains("audiveris")) {
				return true;
			}
		}
		return false;
	}

	private boolean isOmrSoftware() {
		for (String s : software) {
			String l = s.toLowerCase(Locale.ROOT);
			for (String o : OMR_SOFTWARE) {
				if (l.contains(o)) {
					return true;
				}
			}
		}
		return false;
	}

	private static void put(Map<String, Integer> m, String k, int v) {
		if (v != 0) {
			m.put(k, v);
		}
	}

	/** [1,2,3,5,6] → ["1-3", "5-6"]. */
	static List<String> ranges(List<Integer> l) {
		List<String> out = new ArrayList<>();
		int i = 0;
		while (i < l.size()) {
			int a = l.get(i);
			int j = i;
			while (j + 1 < l.size() && l.get(j + 1) == l.get(j) + 1) {
				j++;
			}
			out.add(j == i ? String.valueOf(a) : a + "-" + l.get(j));
			i = j + 1;
		}
		return out;
	}

	static String name(int midi) {
		String[] n = { "C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B" };
		return n[Math.floorMod(midi, 12)] + (Math.floorDiv(midi, 12) - 1);
	}

	// ====================================================================== MIDI

	private byte[] toMidi(List<TrackOut> tracks, List<Integer> order, long[] len, int[][] sig, long[] nominal,
			List<long[]> starts, long total) {
		try {
			Sequence seq = new Sequence(Sequence.PPQ, (int) ppq);
			List<Track> mt = new ArrayList<>();
			for (int i = 0; i < tracks.size(); i++) {
				mt.add(seq.createTrack());
			}
			Track conductor = mt.get(0);
			// time signatures at each played measure whose length or signature changes
			String last = null;
			for (int k = 0; k < order.size(); k++) {
				int m = order.get(k);
				long l = len[m];
				int[] ts = sig[m] != null && nominal[m] == l ? sig[m] : sigFor(l, sig[m]);
				String key = ts[0] + "/" + ts[1];
				if (!key.equals(last)) {
					int dd = Integer.numberOfTrailingZeros(ts[1]);
					conductor.add(new MidiEvent(new MetaMessage(0x58, new byte[] { (byte) ts[0], (byte) dd, 24, 8 }, 4),
							starts.get(k)[1]));
					last = key;
				}
			}
			// tempos (first part that states one per position wins) and keys (first part). A jump back to a measure brings
			// back the tempo and key it had the first time; a mark in an ending that is skipped does not count
			Map<Integer, TreeMap<Long, Double>> marks = new HashMap<>();
			for (PartData p : parts) {
				for (TempoEv t : p.tempos) {
					marks.computeIfAbsent(t.measure(), x -> new TreeMap<>()).putIfAbsent(t.pos(), t.bpm());
				}
			}
			boolean tempoAt0 = false;
			double tempo = 120;
			KeyEv lastKey = null;
			Map<Integer, Double> firstTempo = new HashMap<>();
			Map<Integer, KeyEv> firstKey = new HashMap<>();
			for (int k = 0; k < order.size(); k++) {
				int m = order.get(k);
				long at = starts.get(k)[1];
				TreeMap<Long, Double> here = marks.getOrDefault(m, new TreeMap<>());
				List<KeyEv> keys = parts.get(0).keys.stream().filter(e -> e.measure() == m).toList();
				if (k > 0 && m <= order.get(k - 1) && firstTempo.containsKey(m)) {
					if (tempo != firstTempo.get(m) && !here.containsKey(0L)) {
						conductor.add(new MidiEvent(tempo(firstTempo.get(m)), at));
					}
					tempo = firstTempo.get(m);
					KeyEv was = firstKey.get(m);
					if (was != null && was.fifths() != lastKey.fifths() && keys.stream().noneMatch(e -> e.pos() == 0)) {
						conductor.add(new MidiEvent(key(was), at));
						lastKey = was;
					}
				} else {
					firstTempo.put(m, tempo);
					firstKey.put(m, lastKey);
				}
				// what stands at the end of the bar is meant for the bar after it on the page, not for the one jumped back to
				long until = k + 1 < order.size() && order.get(k + 1) <= m ? len[m] : Long.MAX_VALUE;
				for (Map.Entry<Long, Double> e : here.headMap(until).entrySet()) {
					long tick = at + Math.min(e.getKey(), len[m]);
					tempoAt0 |= tick == 0;
					tempo = e.getValue();
					conductor.add(new MidiEvent(tempo(tempo), tick));
				}
				for (KeyEv e : keys) {
					if (e.pos() < until && (lastKey == null || lastKey.fifths() != e.fifths())) {
						conductor.add(new MidiEvent(key(e), at + Math.min(e.pos(), len[m])));
						lastKey = e;
					}
				}
			}
			if (!tempoAt0) {
				conductor.add(new MidiEvent(tempo(120), 0));
			}
			for (TrackOut t : tracks) {
				Track tr = mt.get(t.number - 1);
				String nm = t.part.name + " (" + t.part.id + (t.part.staves > 1 ? " staff " + t.staff : "") + ")";
				byte[] nb = nm.getBytes(java.nio.charset.StandardCharsets.UTF_8);
				tr.add(new MidiEvent(new MetaMessage(0x03, nb, nb.length), 0));
				if (t.part.program != null) {
					tr.add(new MidiEvent(new ShortMessage(ShortMessage.PROGRAM_CHANGE, t.channel, t.part.program, 0), 0));
				}
				List<long[]> ev = new ArrayList<>(); // tick, off(0)/on(1), channel, pitch, vel
				for (Out o : t.notes) {
					ev.add(new long[] { o.start, 1, o.channel, o.pitch, o.vel });
					ev.add(new long[] { o.end, 0, o.channel, o.pitch, 0 });
				}
				ev.sort(Comparator.comparingLong((long[] a) -> a[0]).thenComparingLong(a -> a[1]));
				for (long[] a : ev) {
					tr.add(new MidiEvent(new ShortMessage(a[1] == 1 ? ShortMessage.NOTE_ON : ShortMessage.NOTE_OFF, (int) a[2],
							(int) a[3], (int) a[4]), a[0]));
				}
			}
			// the end of the last measure: an end-of-track at the piece end on the conductor track
			conductor.add(new MidiEvent(new MetaMessage(0x01, new byte[] { 'e', 'n', 'd' }, 3), total));
			ByteArrayOutputStream out = new ByteArrayOutputStream();
			MidiSystem.write(seq, 1, out);
			return out.toByteArray();
		} catch (InvalidMidiDataException | IOException e) {
			throw MxlFile.fail(file, "MIDI로 바꾸지 못함: " + e.getMessage(), e);
		}
	}

	private static MetaMessage key(KeyEv e) throws InvalidMidiDataException {
		return new MetaMessage(0x59, new byte[] { (byte) clamp(e.fifths(), -7, 7), (byte) (e.minor() ? 1 : 0) }, 2);
	}

	private static MetaMessage tempo(double bpm) throws InvalidMidiDataException {
		int us = (int) Math.min(0xFFFFFF, Math.max(1, Math.round(60_000_000.0 / bpm))); // three bytes in the file
		return new MetaMessage(0x51, new byte[] { (byte) (us >> 16), (byte) (us >> 8), (byte) us }, 3);
	}

	/** Time signature stating {@code l} ticks, preferring the file's beat type. */
	private int[] sigFor(long l, int[] file) {
		List<Integer> dens = new ArrayList<>();
		if (file != null) {
			dens.add(file[1]);
		}
		for (int d : new int[] { 4, 8, 16, 32, 64, 2, 1 }) {
			dens.add(d);
		}
		for (int d : dens) {
			long num = l * d;
			if (num % (4 * ppq) == 0 && num / (4 * ppq) >= 1 && num / (4 * ppq) <= 255) {
				return new int[] { (int) (num / (4 * ppq)), d };
			}
		}
		return new int[] { 4, 4 };
	}

	// ====================================================================== small parsing helpers

	static int parseInt(String s, int d) {
		try {
			return (int) Math.round(Double.parseDouble(s.trim()));
		} catch (RuntimeException e) {
			return d;
		}
	}

	static double parseDouble(String s, double d) {
		try {
			return Double.parseDouble(s.trim());
		} catch (RuntimeException e) {
			return d;
		}
	}

	static int clamp(int v, int lo, int hi) {
		return Math.max(lo, Math.min(hi, v));
	}
}
