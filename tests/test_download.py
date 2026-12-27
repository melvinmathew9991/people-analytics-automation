"""Large downloads: resuming, incomplete files and spreadsheets. Offline."""

from __future__ import annotations

import io
import urllib.error

import pytest

from pa import download

CONTENT = bytes(range(256)) * 10


class Reply(io.BytesIO):
    def __init__(self, body: bytes, status: int, length: int) -> None:
        super().__init__(body)
        self.status, self.headers = status, {"Content-Length": str(length)}


def serve(monkeypatch, cut: int, ranges: bool = True) -> list[str | None]:
    """A server that closes the connection after ``cut`` bytes and may ignore the wish to resume."""
    asked: list[str | None] = []

    def urlopen(request, timeout):
        wish = request.headers.get("Range")
        asked.append(wish)
        start = int(wish.removeprefix("bytes=").rstrip("-")) if wish and ranges else 0
        if start >= len(CONTENT):
            raise urllib.error.HTTPError(request.full_url, 416, "range", {}, None)
        rest = CONTENT[start:]
        return Reply(rest[:cut], 206 if start else 200, len(rest))

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    monkeypatch.setattr("time.sleep", lambda _: None)
    return asked


def test_a_broken_download_goes_on_where_it_stopped(monkeypatch, tmp_path) -> None:
    asked = serve(monkeypatch, cut=1000)
    dest = download.fetch("https://example.org/f", tmp_path / "new" / "f")
    assert dest.read_bytes() == CONTENT
    assert asked == [None, "bytes=1000-", "bytes=2000-"]
    assert [p.name for p in dest.parent.iterdir()] == ["f"]


def test_a_finished_part_is_kept_and_a_server_without_resume_starts_over(monkeypatch, tmp_path) -> None:
    (tmp_path / "f.part").write_bytes(CONTENT)
    serve(monkeypatch, cut=5000)
    assert download.fetch("https://example.org/f", tmp_path / "f").read_bytes() == CONTENT
    (tmp_path / "g.part").write_bytes(b"old")
    serve(monkeypatch, cut=5000, ranges=False)
    assert download.fetch("https://example.org/g", tmp_path / "g").read_bytes() == CONTENT


def test_an_incomplete_file_is_never_presented_as_the_real_one(monkeypatch, tmp_path) -> None:
    def refuse(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 503, "busy", {}, None)

    monkeypatch.setattr("urllib.request.urlopen", refuse)
    monkeypatch.setattr("time.sleep", lambda _: None)
    with pytest.raises(download.DownloadError, match="not complete"):
        download.fetch("https://example.org/f", tmp_path / "f")
    assert not (tmp_path / "f").exists()
    with pytest.raises(download.DownloadError, match="only https"):
        download.fetch("http://example.org/f", tmp_path / "f")


def test_the_spreadsheet_reader_passes_the_sheet_and_reports_errors(monkeypatch, tmp_path) -> None:
    import duckdb
    import pandas as pd

    seen = []

    class Fake:
        def execute(self, sql, values=None):
            seen.append((sql, values))
            if values and "bad" in values[0]:
                raise duckdb.Error("not a spreadsheet")
            return self

        def df(self):
            return pd.DataFrame({"a": ["1"]})

        def close(self):
            seen.append("closed")

    monkeypatch.setattr(download.duckdb, "connect", Fake)
    assert download.read_xlsx(tmp_path / "x.xlsx", "Codes")["a"].tolist() == ["1"]
    assert "sheet = ?" in seen[1][0] and seen[1][1][1] == "Codes" and seen[-1] == "closed"
    with pytest.raises(download.DownloadError, match="bad.xlsx"):
        download.read_xlsx(tmp_path / "bad.xlsx")
    assert seen[-1] == "closed"
