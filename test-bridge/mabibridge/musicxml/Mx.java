package mabibridge.musicxml;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.zip.ZipEntry;
import java.util.zip.ZipOutputStream;

/**
 * Tiny hand-written MusicXML fixtures for the tests (scales and patterns made up for the tests, no real scores).
 * {@code Mx.score("Finale", Mx.part("P1", "Flute", measures...))}.
 */
public final class Mx {

	private Mx() {}

	/** A partwise score. software: the encoding software (e.g. "Audiveris 5.11.0" makes it an OMR file). */
	public static String score(String software, String... parts) {
		StringBuilder pl = new StringBuilder();
		for (String p : parts) {
			String id = p.substring(p.indexOf("id=\"") + 4, p.indexOf('"', p.indexOf("id=\"") + 4));
			String name = p.contains("<!--name:") ? p.substring(p.indexOf("<!--name:") + 9, p.indexOf("-->")) : id;
			String extra = p.contains("<!--list:") ? p.substring(p.indexOf("<!--list:") + 9, p.indexOf(":list-->")) : "";
			pl.append("<score-part id=\"").append(id).append("\"><part-name>").append(name).append("</part-name>").append(extra)
					.append("</score-part>");
		}
		return "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n"
				+ "<!DOCTYPE score-partwise PUBLIC \"-//Recordare//DTD MusicXML 4.0 Partwise//EN\" "
				+ "\"http://www.musicxml.org/dtds/partwise.dtd\">\n"
				+ "<score-partwise version=\"4.0\"><identification><encoding><software>" + software
				+ "</software></encoding></identification><part-list>" + pl + "</part-list>" + String.join("", parts)
				+ "</score-partwise>";
	}

	/** A part; name goes into the part list. {@code listExtra} (optional) is added inside the score-part. */
	public static String part(String id, String name, String... measures) {
		return "<part id=\"" + id + "\"><!--name:" + name + "-->" + String.join("", measures) + "</part>";
	}

	public static String partWithList(String id, String name, String listExtra, String... measures) {
		return "<part id=\"" + id + "\"><!--name:" + name + "--><!--list:" + listExtra + ":list-->" + String.join("", measures)
				+ "</part>";
	}

	public static String measure(int number, String... content) {
		return "<measure number=\"" + number + "\">" + String.join("", content) + "</measure>";
	}

	public static String pickup(int number, String... content) {
		return "<measure number=\"" + number + "\" implicit=\"yes\">" + String.join("", content) + "</measure>";
	}

	/** attributes: divisions, optional key fifths, time, clefs ("G2", "F4", "G2-1" = octave change −1, "TAB5"). */
	public static String attrs(Integer divisions, Integer fifths, String time, Integer staves, String... clefs) {
		StringBuilder b = new StringBuilder("<attributes>");
		if (divisions != null) {
			b.append("<divisions>").append(divisions).append("</divisions>");
		}
		if (fifths != null) {
			b.append("<key><fifths>").append(fifths).append("</fifths></key>");
		}
		if (time != null) {
			String[] t = time.split("/");
			b.append("<time><beats>").append(t[0]).append("</beats><beat-type>").append(t[1]).append("</beat-type></time>");
		}
		if (staves != null) {
			b.append("<staves>").append(staves).append("</staves>");
		}
		int i = 0;
		for (String c : clefs) {
			i++;
			if (c == null) {
				continue;
			}
			String sign = c.startsWith("TAB") ? "TAB" : c.substring(0, 1);
			String rest = c.startsWith("TAB") ? c.substring(3) : c.substring(1);
			String line = rest.contains("-") || rest.contains("+") ? rest.substring(0, 1) : rest;
			String oc = rest.length() > 1 ? rest.substring(1) : null;
			b.append("<clef number=\"").append(i).append("\"><sign>").append(sign).append("</sign><line>").append(line)
					.append("</line>");
			if (oc != null) {
				b.append("<clef-octave-change>").append(oc.replace("+", "")).append("</clef-octave-change>");
			}
			b.append("</clef>");
		}
		return b.append("</attributes>").toString();
	}

	/** A note: pitch like "C4", "F#5", "Bb3" (alter written into the pitch element); extra XML inside the note. */
	public static String note(String pitch, int duration, int voice, int staff, String... extra) {
		char step = pitch.charAt(0);
		int alter = 0;
		int i = 1;
		while (i < pitch.length() && (pitch.charAt(i) == '#' || pitch.charAt(i) == 'b')) {
			alter += pitch.charAt(i) == '#' ? 1 : -1;
			i++;
		}
		String oct = pitch.substring(i);
		return "<note>" + String.join("", pre(extra)) + "<pitch><step>" + step + "</step>"
				+ (alter != 0 ? "<alter>" + alter + "</alter>" : "") + "<octave>" + oct + "</octave></pitch><duration>"
				+ duration + "</duration>" + String.join("", tie(extra)) + "<voice>" + voice + "</voice><type>quarter</type>"
				+ String.join("", post(extra)) + "<staff>" + staff + "</staff>" + String.join("", notations(extra))
				+ "</note>";
	}

	/** Shorthand: voice 1, staff 1. */
	public static String n(String pitch, int duration, String... extra) {
		return note(pitch, duration, 1, 1, extra);
	}

	public static String rest(int duration, int voice, int staff) {
		return "<note><rest/><duration>" + duration + "</duration><voice>" + voice + "</voice><staff>" + staff + "</staff></note>";
	}

	public static String measureRest(int duration, int voice, int staff) {
		return "<note><rest measure=\"yes\"/><duration>" + duration + "</duration><voice>" + voice + "</voice><staff>" + staff
				+ "</staff></note>";
	}

	public static String backup(int d) {
		return "<backup><duration>" + d + "</duration></backup>";
	}

	public static String forward(int d, int voice) {
		return "<forward><duration>" + d + "</duration><voice>" + voice + "</voice></forward>";
	}

	public static String octaveShift(String type, int staff) {
		return "<direction><direction-type><octave-shift type=\"" + type + "\" size=\"8\" number=\"1\"/></direction-type><staff>"
				+ staff + "</staff></direction>";
	}

	public static String tempo(double bpm) {
		return "<direction><direction-type><words>T</words></direction-type><sound tempo=\"" + bpm + "\"/></direction>";
	}

	public static String barline(String location, String... content) {
		return "<barline location=\"" + location + "\">" + String.join("", content) + "</barline>";
	}

	public static final String CHORD = "PRE:<chord/>";
	public static final String GRACE = "PRE:<grace slash=\"yes\"/>";
	public static final String TIE_START = "TIE:start";
	public static final String TIE_STOP = "TIE:stop";

	public static String accidental(String a) {
		return "POST:<accidental>" + a + "</accidental>";
	}

	public static String triplet() {
		return "POST:<time-modification><actual-notes>3</actual-notes><normal-notes>2</normal-notes></time-modification>";
	}

	public static String notation(String xml) {
		return "NOT:" + xml;
	}

	private static List<String> pre(String[] extra) {
		List<String> l = new ArrayList<>();
		for (String e : extra) {
			if (e.startsWith("PRE:")) {
				l.add(e.substring(4));
			}
		}
		return l;
	}

	private static List<String> post(String[] extra) {
		List<String> l = new ArrayList<>();
		for (String e : extra) {
			if (e.startsWith("POST:")) {
				l.add(e.substring(5));
			}
		}
		return l;
	}

	private static List<String> tie(String[] extra) {
		List<String> l = new ArrayList<>();
		for (String e : extra) {
			if (e.startsWith("TIE:")) {
				l.add("<tie type=\"" + e.substring(4) + "\"/>");
			}
		}
		return l;
	}

	private static List<String> notations(String[] extra) {
		List<String> l = new ArrayList<>();
		for (String e : extra) {
			if (e.startsWith("NOT:")) {
				l.add("<notations>" + e.substring(4) + "</notations>");
			}
		}
		return l;
	}

	/** A compressed .mxl with META-INF/container.xml (or without, when {@code container} is false). */
	public static byte[] mxl(String xml, boolean container) throws IOException {
		ByteArrayOutputStream out = new ByteArrayOutputStream();
		try (ZipOutputStream z = new ZipOutputStream(out)) {
			z.putNextEntry(new ZipEntry("mimetype"));
			z.write("application/vnd.recordare.musicxml".getBytes(StandardCharsets.UTF_8));
			if (container) {
				z.putNextEntry(new ZipEntry("META-INF/container.xml"));
				z.write(("<?xml version=\"1.0\" encoding=\"UTF-8\"?><container><rootfiles><rootfile full-path=\"music/score.xml\" "
						+ "media-type=\"application/vnd.recordare.musicxml+xml\"/></rootfiles></container>")
						.getBytes(StandardCharsets.UTF_8));
			}
			z.putNextEntry(new ZipEntry("music/score.xml"));
			z.write(xml.getBytes(StandardCharsets.UTF_8));
		}
		return out.toByteArray();
	}
}
