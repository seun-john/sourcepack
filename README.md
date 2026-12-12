<p align="center">
  <img src="assets/logo.png" alt="SourcePack logo" width="420">
</p>

# SourcePack

Bundle your research sources with hashes and provenance into one archive you can verify later, and keep track of which evidence is due for another look.

Collecting sources is easy; proving later which exact file a claim rested on is not. SourcePack copies files you already have into a ZIP, records each file's SHA-256, size and the metadata you give it (title, URL, retrieval date, licence, key passages), and can later detect anything that was changed, removed or slipped in. It never downloads anything. It uses only the Python standard library and makes no network requests.

## Install

Requires Python 3.10 or newer.

```bash
pip install git+https://github.com/seun-john/sourcepack.git
```

## Build an archive

```bash
sourcepack build sources.json --root ./research --archive evidence-2026-10.zip -o report.json
```

```json
{"sources": [
  {"path": "papers/smith2020.pdf", "title": "Smith 2020", "url": "https://doi.org/10.1/x",
   "retrieved_at": "2026-10-01", "licence": "CC BY 4.0", "archive_permission": true,
   "passages": [{"page": 4, "text": "Overall, rates fell by 12.5%."}]}
]}
```

- `archive_permission: true` is required for every file. It is your confirmation that you may copy it.
- Paths must be inside `--root`. The archive is created exclusively and **never overwrites** an existing file.
- The report gives a `manifest_sha256`. **Store it somewhere else** (an email to yourself, a ticket, a signed commit).
- The archive is written under a temporary name in the same folder and only given its name when it is complete. If `build` fails part-way (a locked or unreadable file), no archive is left behind and you can run it again with the same name. Each file is hashed from the same bytes that are copied into the archive.
- **Passages are checked when SourcePack can read the text.** For a plain-text source (`.txt`, `.md`, `.csv`, `.html`) each passage is looked for in the file; for a PDF or Word file, give `"text_path"` (a `.txt` of the text you extracted from it, inside `--root`) and the passages are looked for there. Matching ignores case, curly quotes and line breaks. Each passage gives `PASSAGE_FOUND` or `PASSAGE_NOT_FOUND` (which fails `--strict`). When there is no text to search, `PASSAGES_UNVERIFIED` says the passages were stored as typed. The page number is not checked.

## Verify

```bash
sourcepack verify evidence-2026-10.zip --manifest-hash <manifest_sha256> --root ./research
```

| Finding | Meaning |
| --- | --- |
| `PASS` | A file's hash and size match the manifest, or the manifest matches the hash you stored. |
| `TAMPERED` | A file, or the manifest, differs from what was recorded. |
| `MISSING` / `UNLISTED_FILE` | A listed file is gone, or the archive holds a file the manifest does not list. |
| `ORIGINAL_CHANGED` / `ORIGINAL_MISSING` | With `--root`: the source on disk is no longer the file that was archived. |
| `UNANCHORED` | No `--manifest-hash` was given, so a rewritten manifest would go unnoticed. This is not a pass, so `--strict` without `--manifest-hash` always exits 1. |

`--manifest-hash` takes the 64 hexadecimal characters of `manifest_sha256`. Spaces or a line break copied with it, and capital letters, are ignored; anything else that is not a SHA-256 hash is an input error rather than a false `TAMPERED`. A manifest that has been edited by hand and lacks a field is reported with the entry number and the field.

## Evidence freshness

```bash
sourcepack fresh freshness.json
```

```json
{"as_of": "2026-10-07", "sources": [
  {"id": "s1", "checked_at": "2026-01-01", "review_after_days": 90, "claim_ids": ["c3", "c7"],
   "previous_fingerprint": "abc", "current_fingerprint": "abd"}
]}
```

`REVIEW_DUE` when the source's age reaches your interval (with the `next_review` date), `WITHIN_REVIEW_WINDOW` otherwise, `SOURCE_CHANGED` when the two fingerprints you supplied differ, `NEEDS_REVIEW` when the check date or interval is missing, and `INVALID_DATE` when the check date is impossible (such as `2026-02-30`) or after `as_of`. One bad date is reported for that source and the rest are still checked. Dates are `YYYY-MM-DD`; a timestamp such as `2026-11-01T09:30:00` is read as its date. `as_of` defaults to today. "Due" means "look again under your policy", not "out of date".

All commands take `-o report.json`, `--html report.html` and `--strict`. Exit codes: 0 completed, 1 `--strict` and something other than a pass was reported, 2 unusable input, 3 `--min-coverage` was not met.

**Coverage.** `verify` and `fresh` add a `coverage` object and print a line on stderr. For `verify` the items are the files listed in the manifest. Without a separately stored `--manifest-hash`, a file that matches the manifest shows only that the archive agrees with itself, since a rewritten manifest would match too, so those files are undecided (`unanchored`); altered or missing files are decided either way. For `fresh` the items are the sources, and one with no check date or review interval, or a check date after the assessment date, is undecided. `--min-coverage PCT` exits 3 when fewer than PCT percent of items were decided and nothing else failed. `build` has no coverage block.

## Limits

- Copies local files only. No retrieval, no OCR, no PDF page extraction and no licence checking: the URL, date and licence are whatever you wrote.
- The manifest is not signed. Without an independently stored `manifest_sha256`, someone who can edit the archive can edit the manifest to match.
- Metadata (URL, date, licence) is stored as given. Passages are checked only against plain-text sources or the `text_path` you supply; SourcePack does not extract text from PDFs itself.
- Freshness uses dates and fingerprints you supply and does not fetch anything.

## Develop

```bash
pip install -e ".[dev]"
ruff check . && ruff format --check . && pytest -q
```

MIT licence.


## Research paper

This tool was evaluated, with and without each tool, in an open preprint: Oluwawalemi, O. J. (2026). Do Verification Tools Improve on an AI Reader? A With-and-Without Evaluation of Fifteen Open-Source Tools for AI-Assisted Research. Zenodo. https://doi.org/10.5281/zenodo.23404947

The test corpora, truth labels, verdicts and scripts are in the same Zenodo record. Independent replication and testing are welcome. Please open an issue to share results.
