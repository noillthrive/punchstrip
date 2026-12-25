package mabibridge.mcp;

import java.io.IOException;
import java.io.StringReader;

import com.google.gson.FieldNamingPolicy;
import com.google.gson.Gson;
import com.google.gson.GsonBuilder;
import com.google.gson.JsonElement;
import com.google.gson.JsonNull;
import com.google.gson.JsonParseException;
import com.google.gson.JsonParser;
import com.google.gson.JsonSyntaxException;
import com.google.gson.Strictness;
import com.google.gson.stream.JsonReader;
import com.google.gson.stream.JsonToken;

/**
 * MCP 층의 JSON 도우미. 엔진 record의 camelCase 필드는 snake_case로 내보낸다.
 * null도 키를 남긴다({@code "compare_summary": null}처럼 응답 형식이 null을 요구하는 곳이 있다).
 */
public final class Json {

	private Json() {}

	/** 한 줄 직렬화(프로토콜용). */
	public static final Gson COMPACT = base().create();

	/** 2칸 들여쓰기(도구 결과 text용). */
	public static final Gson PRETTY = base().setPrettyPrinting().create();

	private static GsonBuilder base() {
		return new GsonBuilder()
				.setFieldNamingPolicy(FieldNamingPolicy.LOWER_CASE_WITH_UNDERSCORES)
				.serializeNulls()
				.disableHtmlEscaping();
	}

	/** 자바 객체 → JSON 트리(snake_case). null이면 JsonNull. */
	public static JsonElement tree(Object o) {
		if (o == null) {
			return JsonNull.INSTANCE;
		}
		if (o instanceof JsonElement e) {
			return e;
		}
		return COMPACT.toJsonTree(o);
	}

	/** 2칸 들여쓰기 문자열. */
	public static String pretty(Object o) {
		return PRETTY.toJson(tree(o));
	}

	/** A value whose one-line form fits in this many characters (with its indent) stays on one line in {@link #reply}. */
	static final int REPLY_LINE = 120;

	/**
	 * Tool-result text: the same JSON as {@link #pretty}, laid out so that any object or array whose one-line form fits in
	 * {@value #REPLY_LINE} characters stays on one line (a note, a count table, a short list) and only larger values are
	 * broken up, one member per line with a one-space indent. About 40% shorter than {@link #pretty} on list-heavy replies,
	 * same content.
	 */
	public static String reply(Object o) {
		StringBuilder b = new StringBuilder();
		layout(tree(o), 0, b);
		return b.toString();
	}

	/** A flat object or array (members are numbers, strings, booleans or null) stays on one line up to this length. */
	static final int REPLY_FLAT_LINE = 400;

	private static boolean flat(JsonElement e) {
		Iterable<JsonElement> members = e.isJsonObject() ? e.getAsJsonObject().asMap().values() : e.getAsJsonArray();
		for (JsonElement m : members) {
			if (m.isJsonObject() || m.isJsonArray()) {
				return false;
			}
		}
		return true;
	}

	private static void layout(JsonElement e, int indent, StringBuilder b) {
		String one = COMPACT.toJson(e);
		if (!(e.isJsonObject() || e.isJsonArray()) || one.length() + indent <= REPLY_LINE
				|| (one.length() + indent <= REPLY_FLAT_LINE && flat(e))) {
			b.append(one);
			return;
		}
		String pad = " ".repeat(indent + 1);
		if (e.isJsonObject()) {
			b.append('{');
			boolean first = true;
			for (java.util.Map.Entry<String, JsonElement> m : e.getAsJsonObject().entrySet()) {
				b.append(first ? "\n" : ",\n").append(pad).append(COMPACT.toJson(m.getKey())).append(": ");
				layout(m.getValue(), indent + 1, b);
				first = false;
			}
			b.append('\n').append(" ".repeat(indent)).append('}');
		} else {
			b.append('[');
			boolean first = true;
			for (JsonElement x : e.getAsJsonArray()) {
				b.append(first ? "\n" : ",\n").append(pad);
				layout(x, indent + 1, b);
				first = false;
			}
			b.append('\n').append(" ".repeat(indent)).append(']');
		}
	}

	/**
	 * 엄격한 JSON 파싱(RFC 8259). 따옴표 없는 키, 끝에 남은 글자 등은 거부한다.
	 *
	 * @throws JsonParseException 형식이 틀렸을 때
	 */
	public static JsonElement parseStrict(String text) {
		try {
			JsonReader r = new JsonReader(new StringReader(text));
			r.setStrictness(Strictness.STRICT);
			if (r.peek() == JsonToken.END_DOCUMENT) {
				throw new JsonSyntaxException("빈 입력");
			}
			JsonElement e = JsonParser.parseReader(r);
			if (r.peek() != JsonToken.END_DOCUMENT) {
				throw new JsonSyntaxException("JSON 값 뒤에 남은 글자가 있음");
			}
			return e;
		} catch (IOException | IllegalStateException | NumberFormatException e) {
			throw new JsonSyntaxException(e.getMessage(), e);
		}
	}
}
