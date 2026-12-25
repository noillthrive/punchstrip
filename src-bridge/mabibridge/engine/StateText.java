package mabibridge.engine;

import static mabibridge.engine.EngineException.BAD_ARGUMENT;
import static mabibridge.engine.EngineException.PARSE_FAILED;
import static mabibridge.engine.EngineException.details;

import java.io.ByteArrayInputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.Map;

import jp.fourthline.mmlTools.MMLScore;
import jp.fourthline.mmlTools.MMLScoreSerializer;
import jp.fourthline.mmlTools.MMLTrack;
import jp.fourthline.mmlTools.parser.MMLParseException;

/**
 * The text a score is kept as: the .mmi file, every snapshot and every undo are the same lines
 * ({@code MMLScore.getObjectState()}). Two things in MabiIcco's reader lose notes without a word:
 * <ul>
 * <li>{@code MMLScoreSerializer.fixMMLspace} takes everything from any {@value #CUT} to the next {@code ;} as one piece
 * of MML, also when the {@value #CUT} stands in a title, an author or a track name: the following line breaks go, and
 * with them the track that ends at that {@code ;}.</li>
 * <li>{@code MMLScore.putObjectState} swallows the exception when the text cannot be read, with the score already
 * emptied.</li>
 * </ul>
 * So a text that would break the lines is refused where it comes in ({@link #check}), a file that already holds one is
 * read with that text defused and says so ({@link #load}), and a state is only used when it reads back whole
 * ({@link #whole}, {@link #read}).
 */
public final class StateText {

	/** What the reader cuts at. Exactly this spelling: {@code mml@} and {@code MML @} are ordinary text. */
	static final String CUT = "MML@";
	/** What {@link #load} writes instead (full-width @: looks the same, same length, not cut). */
	static final String DEFUSED = "MML\uFF20";

	private static final String SCORE_SECTION = "[mml-score]";
	private static final String TRACK = "mml-track=";
	private static final String NAME = "name=";
	private static final List<String> TEXTS = List.of("title=", "author=", NAME);
	/** The track name length MabiIcco keeps ({@code MMLTrack.setTrackName}). */
	static final int MAX_NAME = 32;

	private StateText() {}

	/**
	 * A text argument that will stand in the score text (title, author, track name). BAD_ARGUMENT when it holds
	 * {@value #CUT}, a line break or another control character, or half of a surrogate pair (it would come back as "?").
	 */
	static void check(String key, String v) {
		if (v == null) {
			return;
		}
		for (int i = 0; i < v.length(); i++) {
			char c = v.charAt(i);
			if (Character.isISOControl(c)) {
				throw new EngineException(BAD_ARGUMENT, key + "에 줄바꿈·제어 문자는 쓸 수 없음(.mmi는 한 줄에 하나)", details(key, v));
			}
			if (Character.isHighSurrogate(c) && i + 1 < v.length() && Character.isLowSurrogate(v.charAt(i + 1))) {
				i++;
			} else if (Character.isSurrogate(c)) {
				throw new EngineException(BAD_ARGUMENT, key + "에 깨진 글자(반쪽짜리 유니코드 문자)가 있음", details(key, v, "index", i));
			}
		}
		if (v.contains(CUT)) {
			throw new EngineException(BAD_ARGUMENT, key + "에 \"" + CUT + "\"는 쓸 수 없음: 악보를 다시 읽을 때 거기서부터 MML로 읽혀 "
					+ "트랙이 사라진다. \"MML\"이나 \"MML @\"처럼 적으면 됨", details(key, v, "not_allowed", CUT));
		}
	}

	/** State bytes of the score, or PARSE_FAILED (nothing changed) when a text in it would not come back. Cheap. */
	static byte[] of(MMLScore s) {
		requireLine("title", s.getTitle());
		requireLine("author", s.getAuthor());
		for (int i = 0; i < s.getTrackCount(); i++) {
			requireLine("track " + (i + 1) + " name", s.getTrack(i).getTrackName());
		}
		return s.getObjectState();
	}

	private static void requireLine(String what, String v) {
		if (v != null && (v.contains(CUT) || v.indexOf('\n') >= 0 || v.indexOf('\r') >= 0)) {
			throw new EngineException(PARSE_FAILED, "악보를 저장·스냅샷 글로 적으면 온전히 되읽히지 않아 멈춤(악보는 그대로): " + what + " \"" + v
					+ "\"에 \"" + CUT + "\" 또는 줄바꿈이 있음", details("where", what, "text", v));
		}
	}

	/** {@link #of}, and the bytes were read back whole. For a state that must hold: a save, a snapshot, a dry run. */
	static byte[] whole(MMLScore s) {
		byte[] b = of(s);
		read(b);
		return b;
	}

	/**
	 * The score that state bytes hold. PARSE_FAILED when the reader fails or leaves out a title, an author, a track, its
	 * name or its MML: read in full and written again, the text must be the same.
	 */
	static MMLScore read(byte[] state) {
		MMLScore s = new MMLScore();
		try {
			new MMLScoreSerializer(s).parse(new ByteArrayInputStream(state));
		} catch (MMLParseException | RuntimeException e) {
			throw new EngineException(PARSE_FAILED, "저장·스냅샷 상태를 되읽지 못해 멈춤(열린 악보는 그대로): " + e, Map.of(), e);
		}
		byte[] again = s.getObjectState();
		if (!Arrays.equals(state, again)) {
			List<String> had = essentials(state);
			List<String> has = essentials(again);
			if (!had.equals(has)) {
				throw new EngineException(PARSE_FAILED, "저장·스냅샷 상태가 온전히 되읽히지 않아 멈춤(열린 악보는 그대로)",
						details("tracks_in_state", count(had), "tracks_read", s.getTrackCount()));
			}
		}
		return s;
	}

	/** An independent copy of the score (not generated). Unlike {@code MMLScore.clone()} it fails when something is missing. */
	static MMLScore copy(MMLScore s) {
		return read(of(s));
	}

	private static List<String> essentials(byte[] state) {
		return lines(state).stream().filter(l -> l.startsWith(TRACK) || TEXTS.stream().anyMatch(l::startsWith)).toList();
	}

	private static int count(List<String> lines) {
		return (int) lines.stream().filter(l -> l.startsWith(TRACK)).count();
	}

	private static List<String> lines(byte[] b) {
		return new String(b, StandardCharsets.UTF_8).lines().toList();
	}

	/** A .mmi file as read: the score and what had to be said about it (empty = nothing). */
	public record Loaded(MMLScore score, List<String> warnings) {}

	/**
	 * Reads the bytes of a .mmi file. A title, author or track name with {@value #CUT} (MabiIcco lets one type it, and
	 * then cannot read its own file) is read as {@value #DEFUSED}, so that every track is there, with a warning. When the
	 * reader still leaves out a track (an MML line without its {@code ;}, more than {@value MMLScore#MAX_TRACK} tracks, a
	 * file that does not start with its section line) that is PARSE_FAILED, not a score with tracks missing.
	 *
	 * @param file for the error details
	 */
	public static Loaded load(byte[] file, String path) {
		List<String> warnings = new ArrayList<>();
		List<String> names = new ArrayList<>();
		int tracks = 0;
		boolean inScore = true; // also before the first section: a track there is one the reader will not see
		StringBuilder fixed = new StringBuilder();
		for (String line : lines(file)) {
			String l = line;
			if (l.startsWith("[")) {
				inScore = l.equals(SCORE_SECTION);
			} else if (inScore) {
				if (l.startsWith(TRACK)) {
					tracks++;
				}
				for (String key : TEXTS) {
					if (l.startsWith(key)) {
						if (l.contains(CUT)) {
							l = l.replace(CUT, DEFUSED);
							warnings.add("text_changed: " + (key.equals(NAME) ? "트랙 " + tracks + " 이름" : key.equals("title=") ? "제목" : "작곡자")
									+ " \"" + line.substring(key.length()) + "\"의 \"" + CUT + "\"를 \"" + DEFUSED + "\"로 바꿔 열었음. 그대로 두면 "
									+ "MabiIcco가 거기서부터 MML로 읽어 트랙이 사라진다. 원본 파일은 바꾸지 않았으니 project_save_as로 새로 저장할 것");
						}
						if (key.equals(NAME)) {
							names.add(l.substring(key.length()));
						}
					}
				}
			}
			fixed.append(l).append('\n');
		}
		MMLScore s = new MMLScore();
		try {
			new MMLScoreSerializer(s).parse(new ByteArrayInputStream(
					warnings.isEmpty() ? file : fixed.toString().getBytes(StandardCharsets.UTF_8)));
		} catch (MMLParseException | RuntimeException e) {
			throw new EngineException(PARSE_FAILED, ".mmi를 해석할 수 없음: " + e.getMessage(), details("path", path), e);
		}
		if (s.getTrackCount() != tracks) {
			throw new EngineException(PARSE_FAILED, ".mmi에 트랙이 " + tracks + "개 적혀 있는데 " + s.getTrackCount()
					+ "개만 읽혀 열지 않음(트랙을 잃은 채 열지 않으려고). 트랙이 " + MMLScore.MAX_TRACK + "개를 넘거나, ';'로 끝나지 않은 MML이 있거나, "
					+ "파일 머리가 깨졌는지 볼 것", details("path", path, "tracks_in_file", tracks, "tracks_read", s.getTrackCount()));
		}
		for (int i = 0; i < tracks; i++) {
			MMLTrack t = s.getTrack(i);
			String n = t.getTrackName();
			if (names.size() == tracks && !n.equals(cut(names.get(i)))) {
				throw new EngineException(PARSE_FAILED, ".mmi의 트랙 " + (i + 1) + "이 온전히 읽히지 않아 열지 않음(앞 MML이 ';'로 끝나는지 볼 것)",
						details("path", path, "track", i + 1, "name_in_file", names.get(i), "name_read", n));
			}
			if (!n.isEmpty() && Character.isHighSurrogate(n.charAt(n.length() - 1))) {
				t.setTrackName(n.substring(0, n.length() - 1)); // MabiIcco cut a long name in the middle of a character
			}
		}
		return new Loaded(s, List.copyOf(warnings));
	}

	private static String cut(String name) {
		return name.length() > MAX_NAME ? name.substring(0, MAX_NAME) : name;
	}
}
