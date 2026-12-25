package mabibridge.musicxml;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.LocalDateTime;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeMap;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * What an Audiveris log says about a run: staves whose header clef was not recognised (Audiveris then reads the notes
 * as if under a treble clef), pages where no reliable beam height was found, the staff numbers of each system, export
 * errors and the time spent per page. Reads the timestamped book log ({@code <name>-<time>.log}) or the console output.
 */
public final class OmrLog {

	/** A staff of a page whose header clef was not recognised. staff: 1-based staff number on the page. */
	public record ClefMiss(int page, int staff) {}

	/** Size in pixels of a page image as Audiveris loaded it ("Loaded image #n WxH"). */
	public record PageImage(int width, int height) {
		public long pixels() {
			return (long) width * height;
		}
	}

	/**
	 * A page Audiveris removed for a resolution reason. cause: {@link #TOO_LARGE} (value = pixel count, limit = the pixel
	 * limit it reported), {@link #INTERLINE_TOO_LOW} or {@link #INTERLINE_TOO_HIGH} (value = the staff line spacing in
	 * pixels it measured; limit null).
	 */
	public record Drop(int page, String cause, long value, Long limit) {}

	public static final String TOO_LARGE = "too_large";
	public static final String INTERLINE_TOO_LOW = "interline_too_low";
	public static final String INTERLINE_TOO_HIGH = "interline_too_high";

	public final List<ClefMiss> clefMisses = new ArrayList<>();
	public final Set<Integer> beamGuessPages = new LinkedHashSet<>();
	/** page → systems → staff numbers on the page. */
	public final Map<Integer, List<List<Integer>>> systems = new TreeMap<>();
	/** page → seconds between the first and the last log line of that page (timestamped log only). */
	public final Map<Integer, Double> pageSeconds = new TreeMap<>();
	public final List<String> errors = new ArrayList<>();
	/** page → loaded image size. */
	public final Map<Integer, PageImage> images = new TreeMap<>();
	/** page → main staff interline (pixels) from the "Scale{… interline(min,main,max) …}" line. */
	public final Map<Integer, Integer> interlines = new TreeMap<>();
	/** page → why Audiveris removed it for resolution (image too large, interline too low or too high). */
	public final Map<Integer, Drop> drops = new TreeMap<>();
	/** Pages Audiveris flagged as invalid (removed), for any reason. */
	public final Set<Integer> invalidPages = new java.util.TreeSet<>();
	public boolean exportError;
	public Integer pages;
	public Path file;

	/**
	 * False when the log could not be attributed to pages (then clef misses, beam warnings, systems and page times are
	 * unknown, not zero); {@link #note} says why.
	 */
	public boolean parsed = true;
	public String note;
	/** Book name taken from the log (the input file name without extension), or null. */
	public String book;

	/**
	 * One log line: book log {@code 2026-01-01 00:00:00,000 WARN [tag] ClefBuilder.java:658 | msg} or console {@code WARN
	 * [tag] ClefBuilder 658 | msg}. The tag is the book name ({@code [name]}: book level, or the only sheet of a one-sheet
	 * book) or {@code [name#n]} (sheet n); the name may hold spaces, '#', brackets and any letters.
	 */
	private static final Pattern LINE = Pattern.compile("^(?:(\\d{4}-\\d\\d-\\d\\d \\d\\d:\\d\\d:\\d\\d,\\d{3})\\s+)?"
			+ "(TRACE|DEBUG|INFO|WARN|ERROR)\\s+\\[(.*?)\\]\\s+[\\w$.]+(?:\\.java:\\d+|\\s+\\d+)\\s*\\|\\s?(.*)$");
	private static final Pattern TAG_SHEET = Pattern.compile("^(.*)#(\\d+)$");
	/*
	 * Every fact below is matched at the start of the message of a tagged Audiveris line (lookingAt), never anywhere in a
	 * line: INFO lines carry file and folder names ("Loaded image #1 … from <path>", "N sheets in <path>"), and a name
	 * must not be read as a fact. The two interline messages come on an untagged continuation line after a WARN line.
	 */
	private static final Pattern CLEF = Pattern.compile("Staff#(\\d+) no recognized header clef");
	private static final Pattern SYSTEMS = Pattern.compile("Systems:((?:\\s*#\\d+\\[[\\d,\\s]*\\])+)\\s*$");
	private static final Pattern ONE_SYSTEM = Pattern.compile("#\\d+\\[([\\d,\\s]*)\\]");
	private static final Pattern PAGES = Pattern.compile("^(\\d+) sheets? in ");
	private static final Pattern LOG_NAME = Pattern.compile("^(.*)-\\d{8}T\\d{4,6}\\.log$");
	private static final Pattern LOADED = Pattern.compile("Loaded image #(\\d+) (\\d+)x(\\d+)(?: |$)");
	/** "interline(26,27,27)" but not "small_interline(17,18,18)". */
	private static final Pattern SCALE_INTERLINE = Pattern
			.compile("(?<![A-Za-z_])interline\\((\\d+),\\s*(\\d+),\\s*(\\d+)\\)");
	/**
	 * Numbers are printed with the JVM locale's grouping ("22,913,000", "22.913.000", "22 913 000", with a no-break or
	 * narrow no-break space, or an apostrophe).
	 */
	private static final Pattern TOO_LARGE_MSG = Pattern.compile(
			"Too large image: ([0-9.,'\\s\\u00a0\\u202f]+) pixels \\(vs ([0-9.,'\\s\\u00a0\\u202f]+) max\\)\\s*$");
	/** The continuation line of SheetStub's interline warning: " With a too low interline value of 10 pixels,". */
	private static final Pattern LOW_MSG = Pattern.compile("\\s*With a too low interline value of (\\d+) pixels,?\\s*$");
	private static final Pattern HIGH_MSG = Pattern.compile("\\s*With a too high interline value of (\\d+) pixels,?\\s*$");
	private static final Pattern INVALID = Pattern.compile("Sheet \\S.* flagged as invalid\\.?\\s*$");
	private static final Pattern EXPORT_ERROR_LINE = Pattern.compile("(?:java\\.lang\\.)?Exception: Error in export\\s*$");
	private static final DateTimeFormatter TS = DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss,SSS");

	public static OmrLog read(Path file) throws IOException {
		return read(file, null);
	}

	/** Reads a log; {@code bookHint} (the input file name without extension) is used when the file name does not tell. */
	public static OmrLog read(Path file, String bookHint) throws IOException {
		String name = String.valueOf(file.getFileName());
		Matcher m = LOG_NAME.matcher(name);
		OmrLog l = parse(new String(Files.readAllBytes(file), StandardCharsets.UTF_8), m.matches() ? m.group(1) : bookHint);
		l.file = file;
		return l;
	}

	public static OmrLog parse(String text) {
		return parse(text, null);
	}

	private record Line(String time, String level, String tag, String msg) {}

	/**
	 * Parses a log. {@code bookHint}: the book name when known (from the log file name or the input file); otherwise it is
	 * taken from the "N sheets in" line or the sheet tags.
	 */
	public static OmrLog parse(String text, String bookHint) {
		OmrLog l = new OmrLog();
		List<Line> lines = new ArrayList<>();
		int untagged = 0;
		for (String raw : text.split("\\R")) {
			Matcher lm = LINE.matcher(raw);
			if (lm.find()) {
				lines.add(new Line(lm.group(1), lm.group(2), lm.group(3), lm.group(4)));
			} else if (!raw.isBlank()) {
				untagged++;
				lines.add(new Line(null, null, null, raw));
			}
		}
		// pass 1: book name and number of sheets
		Set<String> sheetBooks = new LinkedHashSet<>();
		for (Line ln : lines) {
			if (ln.tag == null) {
				continue;
			}
			Matcher pm = PAGES.matcher(ln.msg);
			if (pm.find() && l.pages == null) {
				l.pages = Integer.parseInt(pm.group(1));
				if (!ln.tag.isEmpty() && l.book == null) {
					l.book = ln.tag;
				}
			}
			Matcher tm = TAG_SHEET.matcher(ln.tag);
			if (tm.matches() && !tm.group(1).isEmpty()) {
				sheetBooks.add(tm.group(1));
			}
		}
		// the tag of the "N sheets in" line is the book name; else the hint (log or input file name); else the only sheet tag
		if (l.book == null && bookHint != null && !bookHint.isEmpty()) {
			l.book = bookHint;
		}
		if (l.book == null && sheetBooks.size() == 1) {
			l.book = sheetBooks.iterator().next();
		}
		// pass 2: facts per sheet
		Map<Integer, LocalDateTime[]> span = new TreeMap<>();
		Set<String> seenErr = new LinkedHashSet<>();
		int unattributed = 0;
		Integer lastPage = null;
		String lastLevel = null;
		for (Line ln : lines) {
			String msg = ln.msg;
			Integer page = ln.tag == null ? null : sheetOf(ln.tag, l.book, l.pages);
			if (ln.tag != null) {
				lastPage = page;
				lastLevel = ln.level;
			}
			// Audiveris prints the interline warnings over several lines: the tagged WARN line, then the message
			boolean warn = "WARN".equals(ln.level) || "ERROR".equals(ln.level);
			boolean contWarn = ln.tag == null && ("WARN".equals(lastLevel) || "ERROR".equals(lastLevel));
			resolutionFacts(l, msg, ln.tag != null, warn, contWarn, page, lastPage);
			if (page != null && ln.time != null) {
				try {
					LocalDateTime t = LocalDateTime.parse(ln.time, TS);
					LocalDateTime[] s = span.computeIfAbsent(page, k -> new LocalDateTime[] { t, t });
					if (t.isBefore(s[0])) {
						s[0] = t;
					}
					if (t.isAfter(s[1])) {
						s[1] = t;
					}
				} catch (RuntimeException ignored) {
					// not a timestamp after all
				}
			}
			Matcher cm = CLEF.matcher(msg);
			boolean fact = false;
			if (ln.tag != null && cm.lookingAt()) {
				fact = true;
				if (page != null) {
					l.clefMisses.add(new ClefMiss(page, Integer.parseInt(cm.group(1))));
				}
			}
			if (ln.tag != null && msg.startsWith("No reliable beam height found")) {
				fact = true;
				if (page != null) {
					l.beamGuessPages.add(page);
				}
			}
			Matcher sy = SYSTEMS.matcher(msg);
			if (ln.tag != null && sy.lookingAt()) {
				fact = true;
				if (page != null) {
					List<List<Integer>> sys = new ArrayList<>();
					Matcher one = ONE_SYSTEM.matcher(sy.group(1));
					while (one.find()) {
						List<Integer> staves = new ArrayList<>();
						for (String x : one.group(1).split(",")) {
							if (!x.isBlank()) {
								staves.add(Integer.parseInt(x.trim()));
							}
						}
						sys.add(staves);
					}
					l.systems.put(page, sys);
				}
			}
			if (fact && page == null) {
				unattributed++;
			}
			// "Exception occurred java.lang.Exception: Error in export" (WARN) or the stack trace's first line
			if ((warn || ln.tag == null) && EXPORT_ERROR_LINE.matcher(msg).find()
					&& (warn || msg.startsWith("java.lang.Exception") || msg.startsWith("Exception"))) {
				l.exportError = true;
			}
			if (warn && (msg.contains("Exception") || msg.contains("Error "))) {
				String e = msg.trim();
				if (!e.isEmpty() && seenErr.size() < 20) {
					seenErr.add(e);
				}
			}
		}
		l.errors.addAll(seenErr);
		for (Map.Entry<Integer, LocalDateTime[]> e : span.entrySet()) {
			LocalDateTime[] s = e.getValue();
			l.pageSeconds.put(e.getKey(), java.time.Duration.between(s[0], s[1]).toMillis() / 1000.0);
		}
		if (lines.isEmpty()) {
			l.parsed = false;
			l.note = "로그가 비어 있음";
		} else if (lines.size() == untagged) {
			l.parsed = false;
			l.note = "Audiveris 로그 형식의 줄이 없음";
		} else if (unattributed > 0) {
			l.parsed = false;
			l.note = "쪽을 알 수 없는 줄 " + unattributed + "개(음자리표·빔·시스템) — 책 이름 " + (l.book == null ? "모름" : "\"" + l.book + "\"")
					+ (l.pages == null ? ", 쪽 수 모름" : ", " + l.pages + "쪽") + ". 머리 음자리표·빔 경고는 0이 아니라 모름";
		}
		return l;
	}

	/**
	 * Image size, interline and resolution removals of one line, each matched at the start of Audiveris's own message:
	 * {@code tagged} line ({@code warn}: WARN or ERROR) on {@code page}, or an untagged continuation line after a WARN
	 * ({@code contWarn}) of page {@code prev}.
	 */
	private static void resolutionFacts(OmrLog l, String msg, boolean tagged, boolean warn, boolean contWarn, Integer page,
			Integer prev) {
		if (tagged) {
			Matcher m = LOADED.matcher(msg);
			if (m.lookingAt()) {
				Integer p = page != null ? page : Integer.valueOf(m.group(1));
				l.images.put(p, new PageImage(Integer.parseInt(m.group(2)), Integer.parseInt(m.group(3))));
			}
			if (page != null && msg.startsWith("Scale{")) {
				Matcher sm = SCALE_INTERLINE.matcher(msg);
				if (sm.find()) {
					l.interlines.put(page, Integer.parseInt(sm.group(2)));
				}
			}
			if (page != null && INVALID.matcher(msg).lookingAt()) {
				l.invalidPages.add(page);
			}
			Matcher tl = TOO_LARGE_MSG.matcher(msg);
			if (warn && page != null && tl.lookingAt()) {
				Long v = digits(tl.group(1));
				Long lim = digits(tl.group(2));
				if (v != null) {
					l.drops.put(page, new Drop(page, TOO_LARGE, v, lim));
				}
			}
			return;
		}
		if (!contWarn || prev == null) {
			return;
		}
		Matcher lo = LOW_MSG.matcher(msg);
		if (lo.lookingAt()) {
			l.drops.put(prev, new Drop(prev, INTERLINE_TOO_LOW, Long.parseLong(lo.group(1)), null));
		}
		Matcher hi = HIGH_MSG.matcher(msg);
		if (hi.lookingAt()) {
			l.drops.put(prev, new Drop(prev, INTERLINE_TOO_HIGH, Long.parseLong(hi.group(1)), null));
		}
	}

	/** The digits of a locale-formatted integer, or null. */
	static Long digits(String s) {
		String d = s.replaceAll("[^0-9]", "");
		if (d.isEmpty() || d.length() > 18) {
			return null;
		}
		return Long.valueOf(d);
	}

	/**
	 * Sheet number of a line tag: "book" → 1 for a one-sheet book, else null (book level); "book#n" → n; else null. The
	 * tag is compared with the book name first, so a book whose own name ends in "#&lt;digits&gt;" ("x #3") is not read as
	 * sheet 3.
	 */
	static Integer sheetOf(String tag, String book, Integer pages) {
		if (tag.isEmpty()) {
			return null;
		}
		if (tag.equals(book)) {
			return pages != null && pages == 1 ? 1 : null;
		}
		Matcher tm = TAG_SHEET.matcher(tag);
		if (tm.matches() && !tm.group(1).isEmpty()) {
			return Integer.valueOf(tm.group(2));
		}
		return null;
	}

	/** Newest {@code <stem>-*.log} next to an Audiveris export (null if none). */
	public static Path findNextTo(Path score) {
		Path dir = score.toAbsolutePath().getParent();
		if (dir == null || !Files.isDirectory(dir)) {
			return null;
		}
		String name = String.valueOf(score.getFileName());
		int dot = name.lastIndexOf('.');
		String stem = dot > 0 ? name.substring(0, dot) : name;
		Path best = null;
		long bestTime = Long.MIN_VALUE;
		try (var s = Files.list(dir)) {
			for (Path p : (Iterable<Path>) s::iterator) {
				String n = String.valueOf(p.getFileName());
				if (n.startsWith(stem + "-") && n.endsWith(".log") && Files.isRegularFile(p)) {
					long t = Files.getLastModifiedTime(p).toMillis();
					if (t > bestTime) {
						bestTime = t;
						best = p;
					}
				}
			}
		} catch (IOException e) {
			return null;
		}
		return best;
	}
}
