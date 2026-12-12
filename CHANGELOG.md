# Changelog

## Unreleased

- `build` writes the archive under a temporary name and names it only when complete, so a failure part-way leaves nothing behind. Files are hashed from the bytes copied into the archive (one read, not two).
- `build` checks quoted passages against plain-text sources or a `text_path` of extracted text (`PASSAGE_FOUND`, `PASSAGE_NOT_FOUND`), and says `PASSAGES_UNVERIFIED` when there is no text to search.
- `verify --manifest-hash` ignores surrounding spaces and line breaks and rejects anything that is not a SHA-256 hash, instead of a false `TAMPERED`.
- `verify` names the entry and field when a manifest is incomplete, and refuses a manifest over 64 MB.
- `fresh` reports an impossible check date as `INVALID_DATE` for that source and carries on, and accepts ISO timestamps.
- Deeply nested JSON is an input error, not a crash.
- `verify` and `fresh` reports have a `coverage` block, a one-line summary on stderr and in the HTML report. Without a manifest hash, matching files are undecided (`unanchored`); sources without usable dates are undecided.
- `--min-coverage PCT`: exit 3 when fewer than PCT percent of items were decided and nothing else failed.

## 0.1.0

First release.

- `build`: copy local sources into a ZIP with a manifest of SHA-256 hashes, sizes and the metadata you supply.
- `verify`: detect changed, missing or unlisted files in an archive, optionally against a manifest hash you stored separately and against the original files.
- `fresh`: flag evidence that is due for review under your own policy, or whose fingerprint changed.
