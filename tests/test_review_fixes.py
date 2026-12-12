"""Tests for the December 2026 review of SourcePack."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path
from typing import Any

import pytest

from sourcepack.cli import main
from sourcepack.core import InputError
from sourcepack.fresh import fresh
from sourcepack.pack import build, verify


@pytest.fixture()
def project(tmp_path: Path) -> Path:
    root = tmp_path / "proj"
    root.mkdir()
    (root / "Fatiregun 2009.txt").write_text(
        "Coverage was 12.5% among\r\nrural  children.", encoding="utf-8"
    )
    (root / "Adewole 2019.pdf").write_bytes(b"%PDF-1.4 binary")
    return root


def source(path: str, **extra: Any) -> dict[str, Any]:
    return {"path": path, "title": path, "archive_permission": True, **extra}


def statuses(result: dict[str, Any]) -> list[str]:
    return [f["status"] for f in result["findings"]]


# Bug 1: a failed build left a half-made archive behind.
def test_failed_build_leaves_no_archive(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_open = zipfile.ZipFile.open
    calls = {"n": 0}

    def flaky(self: zipfile.ZipFile, name: Any, mode: str = "r", **kw: Any) -> Any:
        if mode == "w":
            calls["n"] += 1
            if calls["n"] == 2:
                raise OSError("file locked by OneDrive")
        return real_open(self, name, mode, **kw)

    monkeypatch.setattr(zipfile.ZipFile, "open", flaky)
    archive = tmp_path / "out" / "partial.zip"
    data = {"sources": [source("Fatiregun 2009.txt"), source("Adewole 2019.pdf")]}
    with pytest.raises(OSError):
        build(data, project, archive)
    assert not archive.exists()
    assert list((tmp_path / "out").iterdir()) == []
    monkeypatch.undo()
    assert statuses(build(data, project, archive)) == ["BUNDLED"]  # the name is free again


def test_build_still_refuses_to_overwrite(project: Path, tmp_path: Path) -> None:
    archive = tmp_path / "ev.zip"
    archive.write_bytes(b"keep me")
    with pytest.raises(InputError):
        build({"sources": [source("Adewole 2019.pdf")]}, project, archive)
    assert archive.read_bytes() == b"keep me"


# Real use: build hashed and copied in two separate reads, so a file changing in between
# produced an archive that disagreed with its own manifest.
def test_manifest_hash_comes_from_the_bytes_that_were_archived(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import sourcepack.pack as pack

    # If the manifest's hashes came from a second read, this stand-in would end up in it.
    monkeypatch.setattr(pack, "file_digest", lambda p: "0" * 64)
    archive = tmp_path / "ev.zip"
    result = build({"sources": [source("Adewole 2019.pdf")]}, project, archive)
    assert statuses(verify(archive, result["manifest_sha256"])) == ["PASS", "PASS"]


# Bug 2: a pasted hash with a trailing space or newline was reported as TAMPERED.
@pytest.mark.parametrize("pad", [" ", "\n", "  \r\n", "\t"])
def test_manifest_hash_with_spaces_is_accepted(project: Path, tmp_path: Path, pad: str) -> None:
    archive = tmp_path / "ev.zip"
    digest = build({"sources": [source("Adewole 2019.pdf")]}, project, archive)["manifest_sha256"]
    assert statuses(verify(archive, f"{pad}{digest.upper()}{pad}")) == ["PASS", "PASS"]


@pytest.mark.parametrize("bad", ["abc", "g" * 64, "0" * 63, "0" * 65])
def test_malformed_manifest_hash_is_an_input_error(project: Path, tmp_path: Path, bad: str) -> None:
    archive = tmp_path / "ev.zip"
    build({"sources": [source("Adewole 2019.pdf")]}, project, archive)
    with pytest.raises(InputError, match="64 hexadecimal"):
        verify(archive, bad)


# Bug 3: one impossible date aborted the whole freshness report.
def test_impossible_date_is_reported_per_source() -> None:
    result = fresh(
        {
            "as_of": "2026-12-01",
            "sources": [
                {"id": "bad", "checked_at": "2026-02-30", "review_after_days": 90},
                {"id": "good", "checked_at": "2026-11-01", "review_after_days": 90},
            ],
        }
    )
    assert statuses(result) == ["INVALID_DATE", "WITHIN_REVIEW_WINDOW"]
    assert result["findings"][0]["evidence"]["source"] == "bad"
    assert result["coverage"]["reasons"] == {"invalid_check_date": 1}


def test_timestamp_is_accepted_as_its_date() -> None:
    result = fresh(
        {
            "as_of": "2026-12-01T08:00:00Z",
            "sources": [{"id": "s", "checked_at": "2026-11-01T09:30:00", "review_after_days": 90}],
        }
    )
    assert statuses(result) == ["WITHIN_REVIEW_WINDOW"]
    assert result["findings"][0]["evidence"]["checked_at"] == "2026-11-01"


# Bug 4: a damaged manifest gave cryptic errors such as "Input or file error: 'sha256'".
def damaged(tmp_path: Path, entry: Any) -> Path:
    archive = tmp_path / "damaged.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("manifest.json", json.dumps({"schema_version": 1, "sources": [entry]}))
    return archive


@pytest.mark.parametrize(
    ("entry", "field"),
    [
        ({"archive_path": "sources/000/a.pdf", "bytes": 3}, "sha256"),
        ({"sha256": "0" * 64, "bytes": 3}, "archive_path"),
        ({"archive_path": "sources/000/a.pdf", "sha256": "0" * 64}, "bytes"),
        ({"archive_path": "sources/000/a.pdf", "sha256": "0" * 64, "bytes": "3"}, "bytes"),
        ("not an object", "entry"),
    ],
)
def test_damaged_manifest_entry_is_named(tmp_path: Path, entry: Any, field: str) -> None:
    with pytest.raises(InputError, match=rf"source 1.*{field}"):
        verify(damaged(tmp_path, entry))


def test_cli_damaged_manifest_message(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    archive = damaged(tmp_path, {"archive_path": "x", "bytes": 1})
    assert main(["verify", str(archive)]) == 2
    err = capsys.readouterr().err
    assert "source 1" in err and "sha256" in err


# Ranked fix 5: passages were stored as typed and never checked.
def test_passage_is_found_in_a_text_source(project: Path, tmp_path: Path) -> None:
    data = {
        "sources": [
            source(
                "Fatiregun 2009.txt",
                passages=[{"page": 4, "text": "coverage was 12.5% among rural children"}],
            )
        ]
    }
    result = build(data, project, tmp_path / "ev.zip")
    assert statuses(result) == ["BUNDLED", "PASSAGE_FOUND"]


def test_passage_missing_from_the_source_is_flagged(project: Path, tmp_path: Path) -> None:
    data = {"sources": [source("Fatiregun 2009.txt", passages=[{"page": 4, "text": "13.5%"}])]}
    result = build(data, project, tmp_path / "ev.zip")
    assert statuses(result) == ["BUNDLED", "PASSAGE_NOT_FOUND"]
    assert result["findings"][1]["evidence"]["passage"] == "13.5%"


def test_passage_checked_against_extracted_pdf_text(project: Path, tmp_path: Path) -> None:
    (project / "Adewole 2019.txt").write_text("Uptake rose to 61.2% in 2018.", encoding="utf-8")
    data = {
        "sources": [
            source(
                "Adewole 2019.pdf",
                text_path="Adewole 2019.txt",
                passages=[{"text": "uptake rose to 61.2%"}, {"text": "uptake fell"}],
            )
        ]
    }
    result = build(data, project, tmp_path / "ev.zip")
    assert statuses(result) == ["BUNDLED", "PASSAGE_FOUND", "PASSAGE_NOT_FOUND"]


def test_passages_in_a_pdf_without_text_are_said_to_be_unverified(
    project: Path, tmp_path: Path
) -> None:
    data = {"sources": [source("Adewole 2019.pdf", passages=[{"page": 2, "text": "61.2%"}])]}
    src = tmp_path / "s.json"
    src.write_text(json.dumps(data), encoding="utf-8")
    args = ["build", str(src), "--root", str(project), "--archive", str(tmp_path / "ev.zip")]
    out = tmp_path / "r.json"
    assert main([*args, "--strict", "-o", str(out)]) == 0
    result = json.loads(out.read_text(encoding="utf-8"))
    assert statuses(result) == ["BUNDLED", "PASSAGES_UNVERIFIED"]


def test_text_path_cannot_escape_the_root(project: Path, tmp_path: Path) -> None:
    (tmp_path / "secret.txt").write_text("x", encoding="utf-8")
    data = {"sources": [source("Adewole 2019.pdf", text_path="../secret.txt",
                               passages=[{"text": "x"}])]}
    with pytest.raises(InputError, match="escapes"):
        build(data, project, tmp_path / "ev.zip")


@pytest.mark.parametrize("bad", ["a quote", [{"page": 1}], [{"text": 5}]])
def test_malformed_passages_are_rejected(project: Path, tmp_path: Path, bad: Any) -> None:
    with pytest.raises(InputError, match="passages"):
        build({"sources": [source("Fatiregun 2009.txt", passages=bad)]}, project,
              tmp_path / "ev.zip")


# Security: an oversized manifest is refused before it is read into memory.
def test_oversized_manifest_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import sourcepack.pack as pack

    monkeypatch.setattr(pack, "MAX_MANIFEST_BYTES", 100)
    archive = damaged(tmp_path, {"archive_path": "x" * 200, "sha256": "0" * 64, "bytes": 1})
    with pytest.raises(InputError, match="too large"):
        verify(archive)


def test_no_temporary_file_is_left_after_a_build(project: Path, tmp_path: Path) -> None:
    out = tmp_path / "out"
    build({"sources": [source("Adewole 2019.pdf")]}, project, out / "ev.zip")
    assert [p.name for p in out.iterdir()] == ["ev.zip"]


# Security: a deeply nested input file crashed with a Python RecursionError.
def test_deeply_nested_input_is_an_input_error(tmp_path: Path) -> None:
    src = tmp_path / "deep.json"
    src.write_text("[" * 100000 + "]" * 100000, encoding="utf-8")
    assert main(["fresh", str(src)]) == 2
