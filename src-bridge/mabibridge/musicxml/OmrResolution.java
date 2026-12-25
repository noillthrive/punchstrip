package mabibridge.musicxml;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;

/**
 * Chooses the PDF rendering resolution for Audiveris from what its own log said about each page.
 *
 * <p>Audiveris renders a PDF page at {@value #DPI_KEY} (default {@value #DEFAULT_DPI} DPI), then removes the page when
 * the image has more pixels than {@value #PIXEL_KEY} (default 20,000,000; the log says "Too large image: N pixels (vs M
 * max)"), or when the staff line spacing it measures (the interline) is under {@code ScaleBuilder.minInterline} (11 px)
 * or over {@code ScaleBuilder.maxInterline} (100 px). Both depend on the resolution: pixels grow with its square, the
 * interline linearly. So one run at any resolution tells, per page, its area and interline per DPI, and the next
 * resolution can be computed instead of guessed.</p>
 *
 * <p>The aim is an interline of about {@value #TARGET_INTERLINE} px ({@value #GOOD_LOW}–{@value #GOOD_HIGH}) while
 * staying under the pixel limit with a margin ({@value #PIXEL_MARGIN}). Raising the pixel limit is possible
 * ({@value #PIXEL_KEY} is an ordinary Audiveris constant) but costs memory and time roughly in proportion to the pixel
 * count, so the plan never does it; when no single resolution meets both, it takes the largest one under the limit
 * and says so. One resolution is used for the whole run (Audiveris takes one value per book); pages of different sizes
 * are handled by choosing the resolution that suits all known pages, the largest page bounding it from above and the
 * page with the narrowest staves from below.</p>
 */
public final class OmrResolution {

	/** Audiveris constant: PDF rendering resolution in DPI. */
	public static final String DPI_KEY = "org.audiveris.omr.image.ImageLoading.pdfResolution";
	/** Audiveris constant: largest image in pixels (0 = no check). */
	public static final String PIXEL_KEY = "org.audiveris.omr.step.LoadStep.maxPixelCount";
	/** Audiveris 5.11 defaults (used only when neither the log nor the caller's options tell). */
	public static final int DEFAULT_DPI = 300;
	public static final long DEFAULT_PIXEL_LIMIT = 20_000_000L;
	/** Audiveris 5.11 ScaleBuilder.minInterline / maxInterline (pixels): a page outside is removed. */
	public static final int AUDIVERIS_MIN_INTERLINE = 11;
	public static final int AUDIVERIS_MAX_INTERLINE = 100;
	/** Interline aimed at and the band called good. */
	public static final int TARGET_INTERLINE = 20;
	public static final int GOOD_LOW = 18;
	public static final int GOOD_HIGH = 22;
	/** Lowest interline accepted when the pixel limit forces a compromise (one above Audiveris's minimum). */
	public static final int MIN_WORKABLE_INTERLINE = AUDIVERIS_MIN_INTERLINE + 1;
	/** Share of the pixel limit a planned page may fill (rendering rounds the size up). */
	public static final double PIXEL_MARGIN = 0.95;
	public static final int MIN_DPI = 30;
	public static final int MAX_DPI = 1200;
	/** Rounding slack: 12 / (4 / 300.0) is 899.99999… in floating point, not 900. */
	private static final double EPS = 1e-6;

	private OmrResolution() {}

	/**
	 * What is known about one page, independent of resolution: {@code area} = pixels per DPI², {@code interline} =
	 * interline pixels per DPI (NaN when unknown).
	 */
	public record Page(int page, double area, double interline) {}

	/** Per page, the resolutions it accepts and the one it would like (null = unknown / no bound). */
	public record Need(int page, Integer minDpi, Integer targetDpi, Integer maxDpi, String bound) {}

	/**
	 * A plan. dpi: the resolution to run next, or null when nothing can be computed. feasible: every known page gets an
	 * interline of at least {@value #MIN_WORKABLE_INTERLINE} px under the pixel limit. why: one line in words.
	 * unworkable: pages that the chosen resolution cannot make readable.
	 */
	/**
	 * @param pagesDisagree no single resolution suits every page: one page needs more than another page allows (run the
	 *                      pages separately with {@code sheets})
	 * @param capReached    even {@link #MAX_DPI}, the highest resolution this tool uses, is too low for a page (a tiny
	 *                      page image or very dense staves; a higher pixel limit does not help)
	 */
	public record Plan(Integer dpi, boolean feasible, String why, List<Need> needs, List<Integer> unworkable,
			boolean pagesDisagree, boolean capReached) {
		public Plan(Integer dpi, boolean feasible, String why, List<Need> needs, List<Integer> unworkable) {
			this(dpi, feasible, why, needs, unworkable, false, false);
		}
	}

	/** Merges what a run's log says (rendered at {@code dpi}) into {@code known} (page → facts per DPI). */
	public static void learn(Map<Integer, Page> known, OmrLog log, int dpi) {
		if (log == null || dpi <= 0) {
			return;
		}
		java.util.Set<Integer> pages = new java.util.TreeSet<>();
		pages.addAll(log.images.keySet());
		pages.addAll(log.interlines.keySet());
		pages.addAll(log.drops.keySet());
		for (int p : pages) {
			Page old = known.get(p);
			double area = old == null ? Double.NaN : old.area();
			double inter = old == null ? Double.NaN : old.interline();
			OmrLog.PageImage im = log.images.get(p);
			OmrLog.Drop d = log.drops.get(p);
			if (im != null) {
				area = im.pixels() / ((double) dpi * dpi);
			} else if (d != null && OmrLog.TOO_LARGE.equals(d.cause())) {
				area = d.value() / ((double) dpi * dpi);
			}
			Integer il = log.interlines.get(p);
			if (il != null && il > 0) {
				inter = il / (double) dpi;
			} else if (d != null && !OmrLog.TOO_LARGE.equals(d.cause()) && d.value() > 0) {
				inter = d.value() / (double) dpi;
			}
			known.put(p, new Page(p, area, inter));
		}
	}

	/** The pixel limit: the one the log reported, else the caller's option, else the Audiveris default. */
	public static long pixelLimit(OmrLog log, List<String> options) {
		if (log != null) {
			for (OmrLog.Drop d : log.drops.values()) {
				if (d.limit() != null && d.limit() > 0) {
					return d.limit();
				}
			}
		}
		Long o = optionValue(options, PIXEL_KEY);
		return o != null && o > 0 ? o : DEFAULT_PIXEL_LIMIT;
	}

	/** The numeric value of {@code key=…} in the options (last one wins), or null. */
	public static Long optionValue(List<String> options, String key) {
		Long v = null;
		for (String o : options == null ? List.<String>of() : options) {
			int eq = o.indexOf('=');
			if (eq > 0 && o.substring(0, eq).equals(key)) {
				try {
					v = Long.valueOf(o.substring(eq + 1).trim());
				} catch (NumberFormatException e) {
					v = null;
				}
			}
		}
		return v;
	}

	/** True when the caller's options set the PDF resolution. */
	public static boolean callerSetsDpi(List<String> options) {
		for (String o : options == null ? List.<String>of() : options) {
			if (o.startsWith(DPI_KEY + "=")) {
				return true;
			}
		}
		return false;
	}

	/** Plans the resolution for the next run from the known pages. */
	public static Plan plan(Map<Integer, Page> known, long pixelLimit) {
		List<Need> needs = new ArrayList<>();
		int lo = MIN_DPI;
		int hi = MAX_DPI;
		Integer target = null;
		int hiPage = -1;
		int loPage = -1;
		boolean hiByPixels = false;
		for (Page p : new TreeMap<>(known).values()) {
			Integer max = null;
			Integer min = null;
			Integer t = null;
			boolean byPixels = false;
			if (!Double.isNaN(p.area()) && p.area() > 0) {
				max = (int) Math.floor(Math.sqrt(pixelLimit * PIXEL_MARGIN / p.area()) + EPS);
				byPixels = true;
			}
			if (!Double.isNaN(p.interline()) && p.interline() > 0) {
				min = (int) Math.ceil(MIN_WORKABLE_INTERLINE / p.interline() - EPS);
				t = (int) Math.round(TARGET_INTERLINE / p.interline());
				int maxByInterline = (int) Math.floor((AUDIVERIS_MAX_INTERLINE - 1) / p.interline() + EPS);
				if (max == null || maxByInterline < max) {
					max = maxByInterline;
					byPixels = false;
				}
			}
			String bound = max == null && min == null ? "unknown" : min == null ? "pixels" : max == null ? "interline" : "both";
			needs.add(new Need(p.page(), min, t, max, bound));
			if (max != null && max < hi) {
				hi = max;
				hiPage = p.page();
				hiByPixels = byPixels;
			}
			if (min != null && min > lo) {
				lo = min;
				loPage = p.page();
			}
			if (t != null && (target == null || t > target)) {
				target = t;
			}
		}
		if (needs.isEmpty()) {
			return new Plan(null, false, "쪽 크기도 오선 간격도 로그에 없어 해상도를 계산할 수 없음", needs, List.of());
		}
		List<Integer> unworkable = new ArrayList<>();
		String ceiling = ceiling(hiPage, hiByPixels, pixelLimit, hi);
		if (lo > hi) {
			// no single resolution: stay under the ceiling, take the largest resolution allowed
			int dpi = Math.max(MIN_DPI, hi);
			for (Need n : needs) {
				if (n.minDpi() != null && n.minDpi() > dpi) {
					unworkable.add(n.page());
				}
			}
			boolean cap = hiPage < 0;
			boolean disagree = !cap && hiPage != loPage;
			return new Plan(dpi, false, String.format(java.util.Locale.ROOT,
					"%d쪽의 오선 간격을 %dpx 이상으로 하려면 %dDPI 이상이 필요한데 %s — 그 안의 가장 높은 %dDPI로 돌림%s", loPage,
					MIN_WORKABLE_INTERLINE, lo, ceiling, dpi,
					disagree ? " (쪽마다 맞는 해상도가 다름: sheets로 쪽을 나눠 돌리면 쪽마다 따로 맞춘다)" : ""),
					needs, unworkable, disagree, cap);
		}
		int dpi;
		String why;
		if (target == null) {
			dpi = hi;
			why = String.format(java.util.Locale.ROOT, "오선 간격을 아직 모름 — %s, 그 가장 높은 %dDPI", ceiling, dpi);
		} else {
			dpi = Math.max(lo, Math.min(hi, target));
			if (dpi == target) {
				why = String.format(java.util.Locale.ROOT, "오선 간격 약 %dpx를 목표로 %dDPI", TARGET_INTERLINE, dpi);
			} else if (dpi == hi) {
				why = String.format(java.util.Locale.ROOT, "오선 간격 %dpx에는 %dDPI가 필요하지만 %s — %dDPI", TARGET_INTERLINE,
						target, ceiling, dpi);
			} else {
				why = String.format(java.util.Locale.ROOT, "%d쪽의 오선 간격이 %dpx 이상이 되도록 %dDPI", loPage, MIN_WORKABLE_INTERLINE, dpi);
			}
		}
		return new Plan(dpi, true, why, needs, unworkable);
	}

	/**
	 * What caps the resolution, in words: the pixel limit of a page, Audiveris's largest interline on a page, or this
	 * tool's own highest resolution {@link #MAX_DPI} when no page sets a lower bound (hiPage &lt; 0).
	 */
	static String ceiling(int hiPage, boolean byPixels, long pixelLimit, int hi) {
		if (hiPage < 0) {
			return String.format(java.util.Locale.ROOT, "이 도구가 쓰는 가장 높은 해상도는 %dDPI(쪽 그림이 아주 작거나 오선이 아주 촘촘함)", hi);
		}
		if (byPixels) {
			return String.format(java.util.Locale.ROOT, "%d쪽은 픽셀 한도(%,d) 안에서 %dDPI까지", hiPage, pixelLimit, hi);
		}
		return String.format(java.util.Locale.ROOT, "%d쪽은 Audiveris가 받는 오선 간격(%dpx 미만) 안에서 %dDPI까지", hiPage,
				AUDIVERIS_MAX_INTERLINE, hi);
	}

	/** Expected interline in px of a known page at {@code dpi}, or null. */
	public static Integer interlineAt(Page p, int dpi) {
		return p == null || Double.isNaN(p.interline()) ? null : (int) Math.round(p.interline() * dpi);
	}

	/** Expected pixel count of a known page at {@code dpi}, or null. */
	public static Long pixelsAt(Page p, int dpi) {
		return p == null || Double.isNaN(p.area()) ? null : Math.round(p.area() * dpi * dpi);
	}
}
