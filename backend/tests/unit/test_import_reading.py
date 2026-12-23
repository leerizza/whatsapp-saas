"""Reading an uploaded file and mapping it onto contacts (FR-05, UAT-005).

Nothing here touches a database or a network: a file is bytes, and the worker's mapping is
a pure function of those bytes plus the mapping it was given.
"""

import io
import zipfile

import pytest
from openpyxl import Workbook

from app.core.errors import ApiError
from app.core.phone import AMBIGUOUS, INVALID, MISSING, UnreadablePhone, to_e164
from app.core.spreadsheet import (
    MAX_ROWS,
    NO_HEADER,
    NO_WORKSHEET,
    TOO_LARGE_UNPACKED,
    TOO_MANY_ROWS,
    UNREADABLE,
    Sheet,
    UnreadableFile,
    inspect,
    is_xlsx,
    read,
    worksheets,
)
from app.schemas.imports import ImportMapping
from app.services.imports import check_columns, preview_version, stored_mapping
from app.workers.imports import DUPLICATE, NAME_MISSING, prepare

MAPPING = {"full_name": "Nama", "phone_number": "Telepon"}


def csv_bytes(*lines: str) -> bytes:
    return "\n".join(lines).encode()


def xlsx_bytes(rows: list[list[object]], title: str = "Kontak") -> bytes:
    book = Workbook()
    sheet = book.active
    assert sheet is not None
    sheet.title = title
    for row in rows:
        sheet.append(row)
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


# Phone numbers --------------------------------------------------------------------


def test_a_number_with_a_country_code_is_kept_as_it_stands() -> None:
    assert to_e164("+62 812 3456 789", "ID") == "+628123456789"
    # The region never overrides a number that already carries its own country code.
    assert to_e164("+1 202 555 0143", "ID") == "+12025550143"
    assert to_e164("006281234567890", "ID") == "+6281234567890"


def test_a_bare_number_is_read_with_the_declared_region() -> None:
    assert to_e164("0812-3456-789", "ID") == "+628123456789"


def test_a_number_is_never_guessed() -> None:
    for raw, region, code in (
        ("", "ID", MISSING),
        ("   ", "ID", MISSING),
        ("0812-3456-789", "", AMBIGUOUS),
        ("12345", "ID", INVALID),
        ("tidak ada nomor", "ID", INVALID),
        ("+999 123 456 789", "ID", AMBIGUOUS),
    ):
        with pytest.raises(UnreadablePhone) as error:
            to_e164(raw, region)
        assert error.value.code == code, raw


# Files ----------------------------------------------------------------------------


def test_the_format_is_decided_by_content_not_by_name() -> None:
    assert is_xlsx(xlsx_bytes([["Nama"]]))
    assert not is_xlsx(csv_bytes("Nama,Telepon"))


def test_a_csv_is_read_with_the_delimiter_it_uses() -> None:
    for text in ("Nama,Telepon\nSiti,0812", "Nama;Telepon\nSiti;0812", "Nama\tTelepon\nSiti\t0812"):
        header, rows = read(csv_bytes(*text.split("\n")))
        assert header == ["Nama", "Telepon"]
        assert [row.values for row in rows] == [{"Nama": "Siti", "Telepon": "0812"}]


def test_a_csv_row_keeps_the_number_it_has_in_the_file() -> None:
    _, rows = read(csv_bytes("Nama,Telepon", "Siti,0812", "", "Budi,0813"))
    # The empty line is skipped but not renumbered away, so an error can name row 4.
    assert [(row.number, row.values["Nama"]) for row in rows] == [(2, "Siti"), (4, "Budi")]


def test_a_workbook_is_read_without_evaluating_anything() -> None:
    content = xlsx_bytes([["Nama", "Telepon"], ["Siti", 628123456789], ["Budi", "=1+1"]])
    header, rows = read(content)
    assert header == ["Nama", "Telepon"]
    # A large number must not come back in scientific notation.
    assert rows[0].values["Telepon"] == "628123456789"
    # A formula with no cached value contributes nothing: it is neither evaluated nor
    # carried through as text, so a crafted cell cannot become a contact field.
    assert rows[1].values["Telepon"] == ""


def test_a_worksheet_is_chosen_by_name() -> None:
    content = xlsx_bytes([["Nama", "Telepon"], ["Siti", "0812"]], title="Pelanggan")
    assert worksheets(content) == ["Pelanggan"]
    assert read(content, "Pelanggan")[1][0].values["Nama"] == "Siti"
    with pytest.raises(UnreadableFile) as error:
        read(content, "Tidak Ada")
    assert error.value.code == NO_WORKSHEET


def test_a_file_that_cannot_be_read_says_so_without_quoting_it() -> None:
    for content, code in (
        (b"", NO_HEADER),
        (b"\xff\xfe\x00broken", UNREADABLE),
        (b"PK\x03\x04 not really a workbook", UNREADABLE),
        (csv_bytes(",,", "Siti,0812"), NO_HEADER),
    ):
        with pytest.raises(UnreadableFile) as error:
            read(content)
        assert error.value.code == code
        assert "Siti" not in str(error.value)


def test_too_many_rows_is_refused_rather_than_truncated() -> None:
    lines = ["Nama,Telepon", *(f"Orang {n},+62812000{n:04d}" for n in range(MAX_ROWS + 1))]
    with pytest.raises(UnreadableFile) as error:
        read(csv_bytes(*lines))
    assert error.value.code == TOO_MANY_ROWS


def test_a_workbook_that_unpacks_too_large_is_refused_before_it_is_read() -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        # Highly compressible: small on disk, enormous once unpacked.
        archive.writestr("xl/worksheets/sheet1.xml", b"0" * (300 * 1024 * 1024))
    with pytest.raises(UnreadableFile) as error:
        read(buffer.getvalue())
    assert error.value.code == TOO_LARGE_UNPACKED


# Mapping ----------------------------------------------------------------------------


def test_mapping_turns_rows_into_contacts_and_names_every_refusal() -> None:
    _, rows = read(
        csv_bytes(
            "Nama,Telepon,Label",
            "Siti,0812-3456-789,langganan, ",
            ",0813-0000-001,",
            "Budi,bukan nomor,",
            "Budi Lagi,+628123456789,vip",
        )
    )
    prepared = prepare(rows, {**MAPPING, "tags": "Label"}, "ID")
    assert prepared.rows == 4
    # The last row wins the repeated number, and the repeat is counted.
    assert prepared.duplicates == 1
    assert list(prepared.contacts) == ["+628123456789"]
    assert prepared.contacts["+628123456789"]["full_name"] == "Budi Lagi"
    assert prepared.contacts["+628123456789"]["tags"] == ["vip"]
    assert [(row, field, code) for row, field, code in prepared.errors] == [
        (3, "full_name", NAME_MISSING),
        (4, "phone_number", INVALID),
    ]


def test_mapping_keeps_the_row_number_for_a_later_conflict() -> None:
    _, rows = read(csv_bytes("Nama,Telepon", "Siti,0812-3456-789"))
    prepared = prepare(rows, MAPPING, "ID")
    assert prepared.contacts["+628123456789"]["row"] == 2


def test_a_preview_version_names_the_file_the_mapping_and_the_worksheet() -> None:
    data = ImportMapping(mapping=MAPPING, default_region="ID")
    digest = "a" * 64
    first = preview_version(digest, stored_mapping(data), None)
    assert first == preview_version(digest, stored_mapping(data), None)
    # Any change to what the preview was read with makes a different version.
    other_region = ImportMapping(mapping=MAPPING, default_region="SG")
    assert first != preview_version(digest, stored_mapping(other_region), None)
    assert first != preview_version(digest, stored_mapping(data), "Sheet2")
    assert first != preview_version("b" * 64, stored_mapping(data), None)


def test_a_mapping_must_name_the_fields_a_contact_needs() -> None:
    with pytest.raises(ValueError, match="phone_number"):
        ImportMapping(mapping={"full_name": "Nama"}, default_region="ID")
    with pytest.raises(ValueError, match="unknown contact fields"):
        ImportMapping(mapping={**MAPPING, "saldo": "Saldo"}, default_region="ID")


def test_duplicate_is_the_code_the_worker_reports_for_a_repeat() -> None:
    # The constant exists so a report can name the reason; it is not a row error.
    assert DUPLICATE == "DUPLICATE_IN_FILE"


# Inspection: header names only (migration 0006) ---------------------------------------


def test_inspection_reads_only_the_header_of_a_csv() -> None:
    content = csv_bytes("Nama;Telepon;;Label", "Siti Sintetis;+628120000001;;vip")
    assert inspect(content) == [Sheet(None, ["Nama", "Telepon", "Label"])]


def test_inspection_reads_the_header_of_every_worksheet() -> None:
    book = Workbook()
    first = book.active
    assert first is not None
    first.title = "Pelanggan"
    first.append(["Nama", "No HP"])
    first.append(["Siti Sintetis", 628120000001])
    book.create_sheet("Kosong")
    other = book.create_sheet("Cabang")
    other.append(["Nama Lengkap", "Telepon", "Email"])
    buffer = io.BytesIO()
    book.save(buffer)
    assert inspect(buffer.getvalue()) == [
        Sheet("Pelanggan", ["Nama", "No HP"]),
        Sheet("Kosong", []),
        Sheet("Cabang", ["Nama Lengkap", "Telepon", "Email"]),
    ]


def test_inspection_never_returns_a_cell_value() -> None:
    content = xlsx_bytes([["Nama", "Telepon"], ["Siti Sintetis", 628120000001]])
    assert "Siti" not in repr(inspect(content))


@pytest.mark.parametrize("content", [b"", b",,\nSiti,0812", xlsx_bytes([])])
def test_a_file_without_any_header_fails_inspection(content: bytes) -> None:
    with pytest.raises(UnreadableFile) as error:
        inspect(content)
    assert error.value.code == NO_HEADER


SHEETS = [
    {"name": "Pelanggan", "columns": ["Nama", "Telepon"]},
    {"name": "Cabang", "columns": ["Nama Lengkap", "HP"]},
]


def mapping(worksheet: str | None = None, **columns: str) -> ImportMapping:
    return ImportMapping.model_validate(
        {"worksheet": worksheet, "mapping": columns or MAPPING, "default_region": "ID"}
    )


def test_a_mapping_must_name_columns_the_worksheet_has() -> None:
    check_columns(SHEETS, mapping())  # the first worksheet, like the reader
    check_columns(SHEETS, mapping("Cabang", full_name="Nama Lengkap", phone_number="HP"))
    check_columns(None, mapping(full_name="Apa saja", phone_number="Apa saja"))
    with pytest.raises(ApiError) as error:
        check_columns(SHEETS, mapping("Cabang"))
    assert (error.value.status, error.value.code) == (422, "UNKNOWN_COLUMN")
    assert "full_name" in error.value.message and "phone_number" in error.value.message
    with pytest.raises(ApiError) as error:
        check_columns(SHEETS, mapping("Tidak Ada"))
    assert error.value.code == "WORKSHEET_NOT_FOUND"
