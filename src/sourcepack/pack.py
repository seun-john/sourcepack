"""Build and verify a source archive: files plus a manifest of hashes and provenance.

SourcePack copies files you already have. It never downloads anything, does not read PDFs,
and cannot confirm licences: `retrieved_at`, `url` and `licence` are what you wrote. The
manifest is not signed; to make tampering with it detectable, keep `manifest_sha256`
somewhere else and pass it to `verify --manifest-hash`.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import zipfile
from pathlib import Path
from typing import Any

from .core import InputError, coverage, file_digest, finding, inside, now, report, require
from .core import digest as sha256

MANIFEST = "manifest.json"
MAX_ENTRY_BYTES = 1024 * 1024 * 1024
MAX_MANIFEST_BYTES = 64 * 1024 * 1024


def _manifest_bytes(manifest: dict[str, Any]) -> bytes:
    return (json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode(
        "utf-8"
    )


TEXT_SUFFIXES = {".txt", ".md", ".csv", ".htm", ".html"}
QUOTES = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"'})
HEX64 = re.compile(r"[0-9a-f]{64}")


def _loose(text: str) -> str:
    """Case-folded, straight quotes, every run of whitespace as one space."""
    return " ".join(text.translate(QUOTES).casefold().split())


def _passages(source: dict[str, Any], relative: str) -> list[dict[str, Any]]:
    raw = source.get("passages")
    if raw is None:
        return []
    if not isinstance(raw, list) or not all(
        isinstance(p, dict) and isinstance(p.get("text"), str) and p["text"].strip() for p in raw
    ):
        raise InputError(f"{relative}: 'passages' must be an array of objects with a 'text'")
    return raw


def _passage_findings(
    root: str | Path, source: dict[str, Any], path: Path, relative: str
) -> list[dict[str, Any]]:
    """Look for each quoted passage in the source's text: the file itself when it is plain
    text, or `text_path` (text you extracted from a PDF, say). Otherwise say they were not
    checked."""
    passages = _passages(source, relative)
    if not passages:
        return []
    text_path = source.get("text_path")
    if text_path is not None:
        if not isinstance(text_path, str):
            raise InputError(f"{relative}: 'text_path' must be a path")
        text_file = inside(root, text_path)
        if not text_file.is_file():
            raise InputError(f"{relative}: text_path not found: {text_path}")
    elif path.suffix.lower() in TEXT_SUFFIXES:
        text_file = path
    else:
        return [
            finding(
                "PASSAGES_UNVERIFIED",
                "The passages were stored as typed; SourcePack cannot read this file's text. "
                "Give text_path (the text extracted from it) to have them checked.",
                source=relative,
                passages=len(passages),
            )
        ]
    text = _loose(text_file.read_text(encoding="utf-8", errors="replace"))
    out = []
    for passage in passages:
        found = _loose(passage["text"]) in text
        evidence = {"source": relative, "passage": passage["text"]}
        if "page" in passage:
            evidence["page"] = passage["page"]
        out.append(
            finding(
                "PASSAGE_FOUND" if found else "PASSAGE_NOT_FOUND",
                "The passage is in the source's text."
                if found
                else "The passage was not found in the source's text. Check the quotation.",
                **evidence,
            )
        )
    return out


def _copy(bundle: zipfile.ZipFile, path: Path, name: str) -> tuple[str, int]:
    """Copy `path` into the archive and hash the same bytes, so the manifest describes exactly
    what was archived even if the file changes while it is being read."""
    info = zipfile.ZipInfo.from_file(path, name)
    info.compress_type = zipfile.ZIP_DEFLATED
    h, size = hashlib.sha256(), 0
    with path.open("rb") as src, bundle.open(info, "w", force_zip64=True) as dst:
        for chunk in iter(lambda: src.read(1 << 20), b""):
            h.update(chunk)
            size += len(chunk)
            dst.write(chunk)
    return h.hexdigest(), size


def _publish(temporary: Path, target: Path) -> None:
    """Give the finished archive its name without ever replacing an existing file."""
    try:
        os.link(temporary, target)
    except FileExistsError:
        raise InputError("The archive already exists; choose a new file name") from None
    except OSError:
        # No hard links on this file system: fall back to a checked rename.
        if target.exists():
            raise InputError("The archive already exists; choose a new file name") from None
        os.replace(temporary, target)


def build(data: dict[str, Any], root: str | Path, archive: str | Path) -> dict[str, Any]:
    sources = require(data, "sources", list)
    if not sources:
        raise InputError("SourcePack needs at least one source")
    target = Path(archive).resolve()
    if target.exists():
        raise InputError("The archive already exists; choose a new file name")
    plan: list[tuple[dict[str, Any], Path, str]] = []
    passage_findings: list[dict[str, Any]] = []
    for index, source in enumerate(sources):
        relative = require(source, "path", str)
        path = inside(root, relative)
        if not path.is_file():
            raise InputError(f"Source file not found: {relative}")
        if source.get("archive_permission") is not True:
            raise InputError(
                f'{relative}: set "archive_permission": true to confirm you may copy this file'
            )
        passage_findings.extend(_passage_findings(root, source, path, relative))
        plan.append((source, path, f"sources/{index:03d}/{path.name}"))
    target.parent.mkdir(parents=True, exist_ok=True)
    # Build under a temporary name in the same folder and name it only when complete, so a
    # failure part-way (a locked or unreadable file) never leaves a half-made archive.
    handle, name = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.", suffix=".partial")
    os.close(handle)
    temporary = Path(name)
    try:
        entries: list[dict[str, Any]] = []
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
            for source, path, archive_path in plan:
                digest, size = _copy(bundle, path, archive_path)
                entries.append(
                    {
                        **source,
                        "original_path": source["path"],
                        "archive_path": archive_path,
                        "sha256": digest,
                        "bytes": size,
                    }
                )
            manifest = {"schema_version": 1, "created_at": now(), "sources": entries}
            manifest_bytes = _manifest_bytes(manifest)
            bundle.writestr(MANIFEST, manifest_bytes)
        _publish(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    return report(
        "SourcePack",
        [
            finding(
                "BUNDLED",
                "Local copies and your metadata were archived. Keep manifest_sha256 elsewhere.",
                sources=len(entries),
            ),
            *passage_findings,
        ],
        archive=str(target),
        manifest_sha256=sha256(manifest_bytes),
        scope="local files you supplied; passages are checked only against text files or the "
        "text_path you give; no retrieval, OCR, page extraction or licence checks",
    )


def _hash_member(bundle: zipfile.ZipFile, name: str) -> tuple[str, int]:
    h, size = hashlib.sha256(), 0
    with bundle.open(name) as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            size += len(chunk)
            if size > MAX_ENTRY_BYTES:
                raise InputError(f"{name} is larger than the verification limit")
            h.update(chunk)
    return h.hexdigest(), size


def _check_manifest(listed: Any) -> None:
    """Name the entry and field when a hand-edited or damaged manifest is incomplete."""
    if not isinstance(listed, list):
        raise InputError("manifest.json: 'sources' must be a list")
    for number, entry in enumerate(listed, 1):
        if not isinstance(entry, dict):
            raise InputError(f"manifest.json: source {number}: the entry is not an object")
        where = f"manifest.json: source {number} ({entry.get('original_path', '?')})"
        name = entry.get("archive_path")
        if not isinstance(name, str) or not name:
            raise InputError(f"{where}: 'archive_path' is missing or not a path")
        digest = entry.get("sha256")
        if not isinstance(digest, str) or not HEX64.fullmatch(digest):
            raise InputError(f"{where}: 'sha256' is missing or not a SHA-256 hash")
        size = entry.get("bytes")
        if type(size) is not int or size < 0:
            raise InputError(f"{where}: 'bytes' is missing or not a whole number")
        if entry.get("original_path") is not None and not isinstance(entry["original_path"], str):
            raise InputError(f"{where}: 'original_path' is not a path")


def verify(
    archive: str | Path,
    manifest_hash: str | None = None,
    root: str | Path | None = None,
) -> dict[str, Any]:
    if manifest_hash is not None:
        # Hashes copied from an email or a Word file often bring spaces or a line break along.
        manifest_hash = manifest_hash.strip().lower()
        if not HEX64.fullmatch(manifest_hash):
            raise InputError(
                "--manifest-hash must be the 64 hexadecimal characters of manifest_sha256"
            )
    out: list[dict[str, Any]] = []
    with zipfile.ZipFile(archive) as bundle:
        names = set(bundle.namelist())
        if MANIFEST not in names:
            raise InputError("The archive has no manifest.json")
        if bundle.getinfo(MANIFEST).file_size > MAX_MANIFEST_BYTES:
            raise InputError("manifest.json is too large to be a SourcePack manifest")
        raw = bundle.read(MANIFEST)
        try:
            manifest = json.loads(raw)
            listed = manifest["sources"]
        except (ValueError, KeyError, TypeError, RecursionError) as exc:
            raise InputError("manifest.json is not a valid SourcePack manifest") from exc
        _check_manifest(listed)
        actual_manifest_hash = sha256(raw)
        known = {MANIFEST}
        for source in listed:
            name = source["archive_path"]
            known.add(name)
            if name not in names:
                out.append(finding("MISSING", "Listed file is not in the archive.", path=name))
                continue
            got, size = _hash_member(bundle, name)
            same = got == source["sha256"] and size == source["bytes"]
            out.append(
                finding(
                    "PASS" if same else "TAMPERED",
                    "Archived content matches the manifest."
                    if same
                    else "Archived content differs from the manifest.",
                    path=name,
                )
            )
            if root is not None and source.get("original_path"):
                original = inside(root, source["original_path"])
                if not original.is_file():
                    out.append(
                        finding(
                            "ORIGINAL_MISSING",
                            "The original file is no longer at its recorded path.",
                            path=source["original_path"],
                        )
                    )
                elif file_digest(original) != source["sha256"]:
                    out.append(
                        finding(
                            "ORIGINAL_CHANGED",
                            "The original file has changed since it was archived.",
                            path=source["original_path"],
                        )
                    )
        for name in sorted(names - known):
            if not name.endswith("/"):
                out.append(
                    finding(
                        "UNLISTED_FILE", "File in the archive is not in the manifest.", path=name
                    )
                )
    if manifest_hash:
        match = actual_manifest_hash == manifest_hash
        out.append(
            finding(
                "PASS" if match else "TAMPERED",
                "The manifest matches the hash you supplied."
                if match
                else "The manifest differs from the hash you supplied.",
                manifest_sha256=actual_manifest_hash,
            )
        )
    else:
        out.append(
            finding(
                "UNANCHORED",
                "No separately stored manifest hash was supplied, so a rewritten manifest "
                "would go unnoticed.",
                manifest_sha256=actual_manifest_hash,
            )
        )
    # Without a manifest hash from outside the archive, a file that matches the manifest shows
    # only that the archive is consistent: a rewritten manifest would match too. Those files
    # are undecided. Missing and altered files are decided either way.
    passed = sum(1 for f in out if f["status"] == "PASS" and "path" in f["evidence"])
    unanchored = 0 if manifest_hash else passed
    return report(
        "SourcePack",
        out,
        coverage=coverage(
            "files",
            len(listed),
            len(listed) - unanchored,
            {"unanchored": unanchored},
            notes=[
                "no separately stored manifest hash was supplied, so matching files show only "
                "that the archive is consistent with its own manifest"
            ]
            if unanchored
            else [],
        ),
        manifest_sha256=actual_manifest_hash,
        scope="integrity of archive contents only; the manifest is not independently authenticated",
    )
