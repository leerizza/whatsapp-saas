"""Reading an uploaded contact file (FR-05, TDD section 4).

The file is treated as hostile input:

- Only CSV and XLSX are accepted, by content rather than by the name the browser sent.
- A workbook is opened read-only with cached values, so no formula is ever evaluated and
  no macro can run. A formula cell with no cached value reads as empty.
- A workbook that claims to unpack to more than `MAX_UNPACKED_BYTES` is refused, so a
  small file cannot exhaust memory.
- Rows and columns are capped, and the original row number travels with every row so an
  error can name it.

Cell values are stored exactly as they are read. A leading `=`, `+`, `-` or `@` is not
stripped: a phone number legitimately starts with a plus, and rewriting stored data to
protect a spreadsheet application would corrupt it. Neutralising those prefixes belongs to
the export path (Sprint 4), where the risk actually is.
"""

import csv
import io
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from openpyxl import load_workbook

MAX_ROWS = 10_000
MAX_COLUMNS = 64
MAX_UNPACKED_BYTES = 200 * 1024 * 1024
CSV_DELIMITERS = ",;\t"

# Reasons that reach the caller or import_job_errors. None of them carries file content.
UNREADABLE = "FILE_UNREADABLE"
TOO_MANY_ROWS = "FILE_TOO_MANY_ROWS"
TOO_LARGE_UNPACKED = "FILE_UNPACKS_TOO_LARGE"
NO_HEADER = "FILE_HAS_NO_HEADER"
NO_WORKSHEET = "WORKSHEET_NOT_FOUND"


class UnreadableFile(Exception):
    """The file cannot be read. `code` is safe to show; no cell value is included."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Row:
    """One data row, with the number it has in the file so an error can name it."""

    number: int
    values: dict[str, str]


def is_xlsx(content: bytes) -> bool:
    """XLSX is a zip; the extension is not trusted."""
    return content[:4] == b"PK\x03\x04"


def worksheets(content: bytes) -> list[str]:
    """The worksheet names, so a caller can choose one before a preview."""
    if not is_xlsx(content):
        return []
    with _workbook(content) as book:
        return list(book.sheetnames)


MAX_SHEETS = 50


@dataclass(frozen=True)
class Sheet:
    """A worksheet and its header row. `name` is None for a CSV, which has no worksheets."""

    name: str | None
    columns: list[str]


def inspect(content: bytes) -> list[Sheet]:
    """The header row of each worksheet, read the way `read` reads it, and nothing else.

    A worksheet whose first row is empty has no columns. A file where no worksheet has a
    header cannot be imported and raises FILE_HAS_NO_HEADER.
    """
    if is_xlsx(content):
        sheets: list[Sheet] = []
        with _workbook(content) as book:
            for name in list(book.sheetnames)[:MAX_SHEETS]:
                first = next(iter(book[name].iter_rows(values_only=True, max_row=1)), ())
                sheets.append(Sheet(name, _header([_cell(value) for value in first])))
    else:
        sheets = [Sheet(None, _header(next(_csv_rows(content), [])))]
    if not any(sheet.columns for sheet in sheets):
        raise UnreadableFile(NO_HEADER)
    return sheets


def _header(values: list[str]) -> list[str]:
    """The names `_collect` would key the rows by. An empty name is not a choosable column."""
    return [name for name in (value.strip() for value in values[:MAX_COLUMNS]) if name]


def read(content: bytes, worksheet: str | None = None) -> tuple[list[str], list[Row]]:
    """Returns the header and the data rows. Empty rows are skipped, not numbered away."""
    if is_xlsx(content):
        return _read_xlsx(content, worksheet)
    return _read_csv(content)


class _workbook:
    """Opens a workbook read-only, refusing one that unpacks to an unreasonable size."""

    def __init__(self, content: bytes) -> None:
        self._content = content
        self._book: Any = None

    def __enter__(self) -> Any:
        try:
            with zipfile.ZipFile(io.BytesIO(self._content)) as archive:
                unpacked = sum(entry.file_size for entry in archive.infolist())
        except zipfile.BadZipFile as exc:
            raise UnreadableFile(UNREADABLE) from exc
        if unpacked > MAX_UNPACKED_BYTES:
            raise UnreadableFile(TOO_LARGE_UNPACKED)
        try:
            self._book = load_workbook(
                io.BytesIO(self._content), read_only=True, data_only=True, keep_links=False
            )
        except Exception as exc:  # openpyxl raises several unrelated types
            raise UnreadableFile(UNREADABLE) from exc
        return self._book

    def __exit__(self, *_: object) -> None:
        if self._book is not None:
            self._book.close()


def _cell(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        # A spreadsheet stores 628120000001 as a float; it must not become "6.2812e+11".
        return str(int(value))
    return str(value).strip()


def _read_xlsx(content: bytes, worksheet: str | None) -> tuple[list[str], list[Row]]:
    with _workbook(content) as book:
        if worksheet is not None and worksheet not in book.sheetnames:
            raise UnreadableFile(NO_WORKSHEET)
        sheet = book[worksheet] if worksheet is not None else book[book.sheetnames[0]]
        rows = sheet.iter_rows(values_only=True)
        return _collect([_cell(value) for value in row] for row in rows)


def _read_csv(content: bytes) -> tuple[list[str], list[Row]]:
    return _collect(_csv_rows(content))


def _csv_rows(content: bytes) -> Iterator[list[str]]:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise UnreadableFile(UNREADABLE) from exc
    sample = text[:4096]
    try:
        delimiter = csv.Sniffer().sniff(sample, delimiters=CSV_DELIMITERS).delimiter
    except csv.Error:
        delimiter = ","
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    return ([value.strip() for value in row] for row in reader)


def _collect(rows: Iterator[list[str]]) -> tuple[list[str], list[Row]]:
    header: list[str] = []
    collected: list[Row] = []
    for number, values in enumerate(rows, start=1):
        if not header:
            header = [name.strip() for name in values[:MAX_COLUMNS]]
            if not any(header):
                raise UnreadableFile(NO_HEADER)
            continue
        if not any(values):
            continue
        if len(collected) >= MAX_ROWS:
            raise UnreadableFile(TOO_MANY_ROWS)
        padded = list(values[: len(header)]) + [""] * max(0, len(header) - len(values))
        collected.append(Row(number=number, values=dict(zip(header, padded, strict=True))))
    if not header:
        raise UnreadableFile(NO_HEADER)
    return header, collected
