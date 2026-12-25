package mabibridge.mcp;

import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.Collections;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;

import mabibridge.midi.DrumDraft;

/**
 * 드럼(27) 키 표. jar 안 리소스 {@code /mabibridge/engine/drum27_keys.json}(키·이름·종류·킥 대비 소리 크기·보정 세기·
 * 인게임 메모) 하나만 읽는다. 같은 파일을 mabi-ear(stem_drum_hits)도 저장소 경로로 읽는다.
 *
 * <p>{@link #GM} adds the General MIDI percussion keys each key of the set plays ({@code gm} in {@link #table()}). It is
 * kept here and not in the JSON file because mabi-ear ships a copy of that file that must stay byte-identical.</p>
 */
public final class DrumKeyTable {

	public static final String RESOURCE = "/mabibridge/engine/drum27_keys.json";
	public static final int DRUM_PROGRAM = 27;

	/**
	 * Key of the set → General MIDI percussion keys it plays; every General MIDI key at most once.
	 *
	 * <p>Source: MabiIcco's own table (properties/midDrum_mabiDrum.properties), with two differences. The hats follow the
	 * players' convention this project uses (59 = closed, 57 = pedal; MabiIcco has them the other way round). And where
	 * MabiIcco sends the second key of an instrument to a key without a sound, it goes to the set's key of the same
	 * instrument: 35 bass drum, 57 crash, 59 ride, and the toms 41, 43 (low) and 47 (middle). What the set does not have
	 * (hand clap, tambourine, splash, cowbell and the rest) has no entry. 50, the ghost snare, has no General MIDI key.</p>
	 */
	private static final Map<Integer, List<Integer>> GM = Map.ofEntries(Map.entry(41, List.of(35, 36)), Map.entry(43, List.of(41, 43, 45)),
			Map.entry(45, List.of(38)), Map.entry(47, List.of(40)), Map.entry(48, List.of(37)), Map.entry(50, List.of()),
			Map.entry(52, List.of(47, 48)), Map.entry(53, List.of(50)), Map.entry(55, List.of(46)), Map.entry(57, List.of(44)),
			Map.entry(59, List.of(42)), Map.entry(60, List.of(49, 57)), Map.entry(62, List.of(52)), Map.entry(64, List.of(51, 59)),
			Map.entry(65, List.of(53)));

	private static JsonObject table;

	private DrumKeyTable() {}

	/** 표 전체(사본). 리소스가 없거나 깨졌으면 IllegalStateException. */
	public static synchronized JsonObject table() {
		if (table == null) {
			try (InputStream in = DrumKeyTable.class.getResourceAsStream(RESOURCE)) {
				if (in == null) {
					throw new IllegalStateException("리소스 없음: " + RESOURCE);
				}
				table = Json.parseStrict(new String(in.readAllBytes(), StandardCharsets.UTF_8)).getAsJsonObject();
			} catch (IOException e) {
				throw new IllegalStateException("리소스를 읽을 수 없음: " + RESOURCE, e);
			}
			for (JsonElement e : table.getAsJsonArray("keys")) {
				JsonObject k = e.getAsJsonObject();
				k.add("gm", Json.tree(GM.get(k.get("key").getAsInt())));
			}
		}
		return table.deepCopy();
	}

	/** {@code instruments}의 드럼 항목에 붙일 키 목록(키 순서). */
	public static JsonArray keys() {
		return table().getAsJsonArray("keys");
	}

	/** General MIDI percussion key → key of the drum set, for the keys the set can play. */
	public static Map<Integer, DrumDraft.Key> fromGm() {
		Map<Integer, DrumDraft.Key> m = new TreeMap<>();
		for (JsonElement e : keys()) {
			JsonObject k = e.getAsJsonObject();
			DrumDraft.Key key = new DrumDraft.Key(k.get("key").getAsInt(), k.get("class").getAsString());
			GM.get(key.key()).forEach(gm -> m.put(gm, key));
		}
		return Collections.unmodifiableMap(m);
	}

	/** Short name of a key of the set ("closed_hat"). */
	static String id(int key) {
		for (JsonElement e : keys()) {
			JsonObject k = e.getAsJsonObject();
			if (k.get("key").getAsInt() == key) {
				return k.get("id").getAsString();
			}
		}
		throw new IllegalArgumentException("not a key of the drum set: " + key);
	}
}
