# Sheet music: `omr_pdf` -> `reference_load`

Part of the agent reference; the front page is [`AGENTS.md`](../AGENTS.md). File names such as
`bridge/README.md` are relative to the install folder.


Audiveris is a separate program by other authors (AGPL-3.0), installed only on request (`INSTALL.md` step 9).

1. `omr_pdf {"pdf": "<file.pdf>"}` (`.pdf`, `.png`, `.jpg`, `.tif`; read only). It picks the PDF resolution itself:
   Audiveris drops a page whose image is over its pixel limit (20 million by default) or whose staff spacing is
   under 11 px or over 100 px; `omr_pdf` reads the log and reruns at a resolution giving about 20 px staff spacing
   within 95% of the pixel limit (at most two reruns, in `dpi<n>/`). The reply's `resolution` has the pages, the
   runs, `plan`, `unworkable_pages` and `suggested_dpi`. A `pdfResolution` given in `options` is used as is. Measured:
   a 24-staff band score of 10 pages took about 8 minutes (546 DPI); a large organ page ran at 90 DPI. A thin-beam
   retry (`beamMinFraction=0.15`, `beam015/`) runs when the log asks for it. Audiveris reads a private copy of the
   input named `score.<ext>` inside the output folder, so any file name works (letters outside the console code page
   included) and nothing of the name reaches Audiveris's command line or log, except that without `out_dir` the
   default output folder `omr\<ASCII part of the name>-<time>` is on its command line; results are renamed to the
   ASCII part of the input name (`score` when it has none). An `out_dir` with a letter outside the console code page is refused
   (`BAD_PATH`).
2. Read `status` (`ok`, `nothing_usable`, `failed`) and, when present, `cause` with its `note`:
   `resolution_unworkable` (see `resolution`), `pages_dropped`, `tab_or_percussion` (find a MIDI, Guitar Pro or
   MusicXML instead), `no_staff_lines`, `timed_out` (`resolution.timed_out_dpi`: the resolution was right, raise
   `timeout_seconds` or split with `sheets`), `no_pages` (the PDF has no pages), `input_unreadable` (Audiveris could
   not open the file or load a page image: damaged, encrypted or a huge page; re-save it as PDF or give a PNG),
   `export_failed`, `no_notes`. With `resolution_unworkable`, `resolution.pages_disagree` means the pages need
   different resolutions (run them separately with `sheets`) and `resolution.dpi_cap_reached` that even 1200 DPI is
   too low (a tiny page image). The cause is decided from every run: a run
   that found only TAB or percussion staves, or one stopped by the time limit, is named even when another run lost
   pages to the resolution.
3. `reference_load` with the reply's `next` (path and Audiveris log). Its `musicxml.tracks` maps reference tracks to
   parts and staves; `musicxml.suspicious` lists measures to check with reasons (`duration_mismatch`,
   `voice_disagreement`, `clef_not_recognised`, `ottava_present`, `empty_between_full`, `register_jump`,
   `partial_tie`).
4. Ask a vision model, one system at a time: clefs with a small 8 or 15, 8va/8vb/15ma spans, meter changes,
   measure-repeat signs (the recogniser reads them as empty measures) and their source measures, then the
   suspicious measures and whole-note chords. Octave-only errors are rarely flagged, so always ask.
5. Write a manifest and reload with `manifest` or `manifest_path`: `clef`, `ottava`, `octave`, `time`, `drop`, `rest`,
   `notes`, `tie`, `repeat`. A `clef` entry is the staff's true clef as printed, small 8 included: it gives the same
   pitch whether or not the recogniser saw the 8 (a small 8 it did see is already in the MusicXML pitch and is not
   applied again). `repeat[{track, from, to, source_from, source_track?, semitones?}]` fills measure-repeat targets
   with the source measures' final notes (chains in order; source and target must have the same length — fix a
   misread length with `time`). A `partial_tie` measure (a chord whose ties were read only in part, so one note became two) carries
   the `tie` entry to paste after checking the picture; `tie` joins a note with the next same-pitch note starting
   where it ends (three pieces need two entries). A wrong, overlapping or unknown entry rejects the whole manifest
   (`MANIFEST_REJECTED` with the list to fix); the previous reference stays.
6. Continue as with MIDI (`reference_notes`, `reference_voice_draft`, `compare`). MusicXML exported by notation
   software is opened directly with `reference_load` (written pitches, repeats and numbered endings unrolled; `warnings`
   names repeats it could not follow, `musicxml.repeats.not_played` the measures no pass plays).

Measured accuracy on one clean vector PDF (two pianos, 23 pages; onset+pitch F1 against a human MIDI): 0.915 raw,
0.925 with the bridge's reading rules, 0.986 with a manifest from a vision model. A 24-staff band score (10 pages,
19 pitched staves): 0.730 as read, 0.819 with the clefs from a vision model, 0.853 adding `time` and `repeat`. Scanned paper was not measured.
Audiveris does not read TAB, drum staves or handwriting.
