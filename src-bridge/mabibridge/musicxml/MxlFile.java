package mabibridge.musicxml;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.zip.ZipEntry;
import java.util.zip.ZipInputStream;

import javax.xml.XMLConstants;
import javax.xml.parsers.DocumentBuilder;
import javax.xml.parsers.DocumentBuilderFactory;
import javax.xml.parsers.ParserConfigurationException;

import org.w3c.dom.Document;
import org.w3c.dom.Element;
import org.w3c.dom.Node;
import org.xml.sax.SAXException;

import mabibridge.engine.EngineException;

/**
 * Reads a MusicXML document from {@code .musicxml}/{@code .xml} bytes or a compressed {@code .mxl} (zip with
 * META-INF/container.xml). JDK XML only; external DTDs and entities are never fetched.
 */
public final class MxlFile {

	/** Error code of an unreadable MusicXML file (same as an unreadable MIDI in reference_load). */
	public static final String LOAD_FAILED = "REFERENCE_LOAD_FAILED";

	/** Largest score document read: a .musicxml/.xml file, an .mxl file, or the score inside an .mxl (bytes). */
	public static final long MAX_SCORE_BYTES = 32L * 1024 * 1024;
	/** Largest META-INF/container.xml inside an .mxl (bytes). */
	static final long MAX_CONTAINER_BYTES = 1024L * 1024;
	/** Most bytes inflated from one .mxl in all, counting entries that are skipped (bytes). */
	static final long MAX_INFLATED_TOTAL = 64L * 1024 * 1024;
	/** Most entries looked at in one .mxl. */
	static final int MAX_ENTRIES = 1000;
	/** Deepest element nesting accepted by the XML parser (MusicXML needs about 10). */
	static final int MAX_ELEMENT_DEPTH = 256;

	private MxlFile() {}

	/** True if the file name ends with .mxl, .musicxml or .xml. */
	public static boolean isMusicXml(Path p) {
		String n = String.valueOf(p.getFileName()).toLowerCase(Locale.ROOT);
		return n.endsWith(".mxl") || n.endsWith(".musicxml") || n.endsWith(".xml");
	}

	/**
	 * Reads a MusicXML file from disk, refusing one larger than {@link #MAX_SCORE_BYTES} before reading it.
	 *
	 * @throws IOException when the file cannot be read
	 */
	public static byte[] readFile(Path file) throws IOException {
		long size = java.nio.file.Files.size(file);
		if (size > MAX_SCORE_BYTES) {
			throw fail(file, "MusicXML 파일이 너무 큼(" + mb(size) + " MB, 한도 " + mb(MAX_SCORE_BYTES) + " MB)", null);
		}
		return java.nio.file.Files.readAllBytes(file);
	}

	/** Parsed document plus the name of the entry it came from (for .mxl). */
	public record Loaded(Document doc, String entry, boolean compressed) {}

	/**
	 * Parses the bytes of {@code file} (compressed if the bytes are a zip, whatever the extension). From an .mxl only
	 * META-INF/container.xml and the score it names (or, without one, the first .musicxml/.xml outside META-INF) are kept;
	 * reading stops as soon as both are in hand. Limits: score {@value #MAX_SCORE_BYTES} bytes, container
	 * {@value #MAX_CONTAINER_BYTES} bytes, {@value #MAX_INFLATED_TOTAL} bytes inflated in all (skipped entries count),
	 * {@value #MAX_ENTRIES} entries; over a limit = REFERENCE_LOAD_FAILED naming it.
	 */
	public static Loaded load(Path file, byte[] bytes) {
		if (bytes.length > MAX_SCORE_BYTES) {
			throw fail(file, "MusicXML 파일이 너무 큼(" + mb(bytes.length) + " MB, 한도 " + mb(MAX_SCORE_BYTES) + " MB)", null);
		}
		boolean zip = bytes.length >= 4 && bytes[0] == 'P' && bytes[1] == 'K' && bytes[2] == 3 && bytes[3] == 4;
		if (!zip) {
			return new Loaded(parse(file, bytes, null), null, false);
		}
		Unzipped u = unzip(file, bytes);
		if (u.root == null) {
			throw fail(file, "압축 MusicXML(.mxl) 안에 악보 파일이 없음(META-INF/container.xml의 rootfile 또는 .xml)", null);
		}
		return new Loaded(parse(file, u.rootBytes, u.root), u.root, true);
	}

	/** The score entry picked from an .mxl. */
	private static final class Unzipped {
		String root;
		byte[] rootBytes;
	}

	/** One streaming pass: container.xml first decides the root; candidates are kept only until then. */
	private static Unzipped unzip(Path file, byte[] bytes) {
		long[] total = { 0 };
		String named = null; // rootfile named by container.xml
		boolean containerSeen = false;
		Map<String, byte[]> candidates = new LinkedHashMap<>(); // root-level .xml/.musicxml read before the container
		int count = 0;
		try (ZipInputStream z = new ZipInputStream(new ByteArrayInputStream(bytes))) {
			ZipEntry e;
			while ((e = z.getNextEntry()) != null) {
				if (++count > MAX_ENTRIES) {
					throw fail(file, ".mxl 안의 항목이 너무 많음(" + MAX_ENTRIES + "개 넘음)", null);
				}
				String name = e.getName().replace('\\', '/');
				String l = name.toLowerCase(Locale.ROOT);
				if (e.isDirectory()) {
					drain(z, file, name, total);
				} else if (l.equals("meta-inf/container.xml") && !containerSeen) {
					containerSeen = true;
					byte[] c = readLimited(z, file, name, MAX_CONTAINER_BYTES, total);
					named = rootfile(parse(file, c, "META-INF/container.xml"));
					if (named != null && candidates.containsKey(named)) {
						return done(named, candidates.get(named));
					}
					if (named == null && !candidates.isEmpty()) {
						return first(candidates);
					}
					// keep at most the first candidate as a fallback for a rootfile that is missing
					while (candidates.size() > 1) {
						String last = null;
						for (String k : candidates.keySet()) {
							last = k;
						}
						candidates.remove(last);
					}
				} else if (named != null && name.equals(named)) {
					return done(name, readLimited(z, file, name, MAX_SCORE_BYTES, total));
				} else if (isScoreCandidate(l) && (!containerSeen || candidates.isEmpty())) {
					// before the container (or without a usable one): keep it; the total limit bounds what is kept
					candidates.put(name, readLimited(z, file, name, MAX_SCORE_BYTES, total));
					if (containerSeen && named == null) {
						return first(candidates);
					}
				} else {
					drain(z, file, name, total);
				}
			}
		} catch (IOException ex) {
			throw fail(file, "압축 MusicXML(.mxl)을 풀 수 없음: " + ex.getMessage(), ex);
		}
		// no container, or its rootfile is missing: the first .musicxml/.xml outside META-INF
		return candidates.isEmpty() ? new Unzipped() : first(candidates);
	}

	private static Unzipped first(Map<String, byte[]> candidates) {
		Map.Entry<String, byte[]> f = candidates.entrySet().iterator().next();
		return done(f.getKey(), f.getValue());
	}

	private static Unzipped done(String name, byte[] b) {
		Unzipped u = new Unzipped();
		u.root = name;
		u.rootBytes = b;
		return u;
	}

	private static boolean isScoreCandidate(String lowerName) {
		return !lowerName.startsWith("meta-inf/") && (lowerName.endsWith(".xml") || lowerName.endsWith(".musicxml"));
	}

	/** The first MusicXML rootfile of a container document (null if none). */
	private static String rootfile(Document c) {
		for (Element rf : descendants(c.getDocumentElement(), "rootfile")) {
			String fp = rf.getAttribute("full-path");
			String mt = rf.getAttribute("media-type");
			if (!fp.isEmpty() && (mt.isEmpty() || mt.contains("musicxml"))) {
				return fp.replace('\\', '/');
			}
		}
		return null;
	}

	/** Reads the rest of an entry without keeping it, still counting it against the total. */
	private static void drain(InputStream in, Path file, String name, long[] total) throws IOException {
		byte[] buf = new byte[65536];
		int n;
		while ((n = in.read(buf)) > 0) {
			total[0] += n;
			if (total[0] > MAX_INFLATED_TOTAL) {
				throw fail(file, ".mxl을 푼 크기가 한도(" + mb(MAX_INFLATED_TOTAL) + " MB)를 넘음 — " + name + "에서 멈춤", null);
			}
		}
	}

	private static byte[] readLimited(InputStream in, Path file, String name, long max, long[] total) throws IOException {
		ByteArrayOutputStream out = new ByteArrayOutputStream();
		byte[] buf = new byte[65536];
		long size = 0;
		int n;
		while ((n = in.read(buf)) > 0) {
			size += n;
			total[0] += n;
			if (size > max) {
				throw fail(file, ".mxl 안의 " + name + "이 너무 큼(한도 " + mb(max) + " MB)", null);
			}
			if (total[0] > MAX_INFLATED_TOTAL) {
				throw fail(file, ".mxl을 푼 크기가 한도(" + mb(MAX_INFLATED_TOTAL) + " MB)를 넘음 — " + name + "에서 멈춤", null);
			}
			out.write(buf, 0, n);
		}
		return out.toByteArray();
	}

	private static String mb(long bytes) {
		double m = bytes / (1024.0 * 1024.0);
		return m >= 10 || m == Math.rint(m) ? String.valueOf(Math.round(m)) : String.format(Locale.ROOT, "%.1f", m);
	}

	static Document parse(Path file, byte[] bytes, String entry) {
		try {
			DocumentBuilderFactory f = DocumentBuilderFactory.newInstance();
			f.setNamespaceAware(false);
			f.setValidating(false);
			f.setXIncludeAware(false);
			f.setExpandEntityReferences(false);
			trySet(f, XMLConstants.FEATURE_SECURE_PROCESSING, true);
			trySet(f, "http://apache.org/xml/features/nonvalidating/load-external-dtd", false);
			trySet(f, "http://xml.org/sax/features/external-general-entities", false);
			trySet(f, "http://xml.org/sax/features/external-parameter-entities", false);
			try {
				f.setAttribute(XMLConstants.ACCESS_EXTERNAL_DTD, "");
				f.setAttribute(XMLConstants.ACCESS_EXTERNAL_SCHEMA, "");
			} catch (IllegalArgumentException ignored) {
				// parser without these attributes: the features above already stop external loading
			}
			// JDK parser limits (names from the JAXP documentation); a parser without them keeps its own defaults
			trySetAttribute(f, "http://www.oracle.com/xml/jaxp/properties/maxElementDepth", String.valueOf(MAX_ELEMENT_DEPTH));
			trySetAttribute(f, "http://www.oracle.com/xml/jaxp/properties/entityExpansionLimit", "1000");
			trySetAttribute(f, "http://www.oracle.com/xml/jaxp/properties/maxGeneralEntitySizeLimit", "65536");
			trySetAttribute(f, "http://www.oracle.com/xml/jaxp/properties/totalEntitySizeLimit", "1048576");
			trySetAttribute(f, "http://www.oracle.com/xml/jaxp/properties/elementAttributeLimit", "1000");
			DocumentBuilder b = f.newDocumentBuilder();
			b.setErrorHandler(null);
			b.setEntityResolver((publicId, systemId) -> new org.xml.sax.InputSource(new java.io.StringReader("")));
			return b.parse(new ByteArrayInputStream(bytes));
		} catch (ParserConfigurationException | SAXException | IOException e) {
			throw fail(file, "MusicXML을 해석할 수 없음" + (entry == null ? "" : "(" + entry + ")") + ": " + e.getMessage(), e);
		}
	}

	private static void trySetAttribute(DocumentBuilderFactory f, String name, String value) {
		try {
			f.setAttribute(name, value);
		} catch (IllegalArgumentException ignored) {
			// not supported by this parser
		}
	}

	private static void trySet(DocumentBuilderFactory f, String feature, boolean v) {
		try {
			f.setFeature(feature, v);
		} catch (ParserConfigurationException ignored) {
			// not supported by this parser
		}
	}

	static EngineException fail(Path file, String message, Throwable cause) {
		Map<String, Object> d = new LinkedHashMap<>();
		d.put("path", String.valueOf(file));
		return new EngineException(LOAD_FAILED, message + " — " + file.getFileName(), d, cause);
	}

	// ------------------------------------------------------------------ DOM helpers

	/** Child elements of {@code e} (all names when {@code name} is null). */
	static List<Element> children(Element e, String name) {
		List<Element> l = new ArrayList<>();
		for (Node n = e.getFirstChild(); n != null; n = n.getNextSibling()) {
			if (n instanceof Element c && (name == null || name.equals(c.getTagName()))) {
				l.add(c);
			}
		}
		return l;
	}

	static Element child(Element e, String name) {
		for (Node n = e.getFirstChild(); n != null; n = n.getNextSibling()) {
			if (n instanceof Element c && name.equals(c.getTagName())) {
				return c;
			}
		}
		return null;
	}

	/** Trimmed text of the first child {@code name}, or null. */
	static String text(Element e, String name) {
		Element c = child(e, name);
		return c == null ? null : c.getTextContent().trim();
	}

	static List<Element> descendants(Element e, String name) {
		List<Element> l = new ArrayList<>();
		org.w3c.dom.NodeList nl = e.getElementsByTagName(name);
		for (int i = 0; i < nl.getLength(); i++) {
			l.add((Element) nl.item(i));
		}
		return l;
	}
}
