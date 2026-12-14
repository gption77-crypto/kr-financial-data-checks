"""Parse user-supplied Korean Exchange valuation exports in memory."""

import csv
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, localcontext
from fractions import Fraction
from io import StringIO
from pathlib import Path
import re
from typing import Iterable, Literal, Sequence
import unicodedata
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from ._xlsx import Cell, MAX_COLUMNS, MAX_ROWS, WorkbookError, table_rows
from .integrity import MAX_FILE_BYTES, VerifiedFile, read_verified_file, verify_sha256

_KST = timezone(timedelta(hours=9))
_CODE = re.compile(r"[0-9A-Z]{6}")
_DATE = re.compile(r"([0-9]{4})([-./]?)([0-9]{2})\2([0-9]{2})(?:T00:00:00)?")
_TEXT_NUMBER = re.compile(r"[+-]?(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]+)?")
_EXCEL_NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[Ee][+-]?[0-9]{1,2})?")
_ALIASES = {
    "종목코드": "code", "종목명": "name", "일자": "day", "거래일": "day", "기준일": "day",
    "종가": "close", "종가(원)": "close", "EPS": "eps", "EPS(원)": "eps",
    "BPS": "bps", "BPS(원)": "bps", "PER": "per", "PER(배)": "per",
    "PBR": "pbr", "PBR(배)": "pbr", "주당배당금": "dps", "주당배당금(원)": "dps",
    "배당수익률": "dividend_yield", "배당수익률(%)": "dividend_yield",
}
_METRICS = ("close", "eps", "bps", "per", "pbr", "dps", "dividend_yield")
RatioResult = Literal["missing", "nonpositive_basis", "difference", "match"]


class ExportError(ValueError):
    """The export does not match the supported input contract."""


@dataclass(frozen=True, slots=True)
class ExportQuery:
    """Explicit retrieval metadata for either a market day or one security."""

    kind: Literal["market_day", "security_history"]
    start: date
    end: date
    collected_at: datetime
    code: str | None = None

    def __post_init__(self) -> None:
        if (type(self.start) is not date or type(self.end) is not date
                or not isinstance(self.collected_at, datetime)
                or self.collected_at.utcoffset() is None
                or not self.start <= self.end <= self.collected_at.astimezone(_KST).date()):
            raise ExportError("invalid export query dates")
        if self.kind == "market_day" and self.start == self.end and self.code is None:
            return
        if self.kind == "security_history" and isinstance(self.code, str) and _CODE.fullmatch(self.code):
            return
        raise ExportError("invalid export query identity")


@dataclass(frozen=True, slots=True)
class SourceRow:
    """A file digest, caller-declared query and one-based source row number."""

    filename: str
    sha256: str
    query: ExportQuery
    row_number: int


@dataclass(frozen=True, slots=True)
class Observation:
    """Values reported by an export. Dividend yield is in percentage points."""

    code: str
    day: date
    name: str | None
    close: Decimal | None
    eps: Decimal | None
    bps: Decimal | None
    per: Decimal | None
    pbr: Decimal | None
    dps: Decimal | None
    dividend_yield: Decimal | None
    sources: tuple[SourceRow, ...]


def _csv_rows(body: bytes):
    try:
        text = body.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = body.decode("cp949")
    reader = csv.reader(StringIO(text, newline=""), strict=True)
    previous_line = 0
    for count, values in enumerate(reader, 1):
        if count > MAX_ROWS or len(values) > MAX_COLUMNS:
            raise ExportError("CSV exceeds table limits")
        yield previous_line + 1, [Cell(value) for value in values], False
        previous_line = reader.line_num


def _header(cells: Sequence[Cell], kind: str) -> dict[str, int]:
    columns = {}
    for index, cell in enumerate(cells):
        label = "".join(unicodedata.normalize("NFKC", cell.text).split()).upper()
        if label in _ALIASES:
            key = _ALIASES[label]
            if key in columns:
                raise ExportError("duplicate export header")
            columns[key] = index
    required, forbidden = ("code", "day") if kind == "market_day" else ("day", "code")
    if forbidden in columns or not {*_METRICS, required} <= columns.keys():
        raise ExportError("export headers do not match the query")
    return columns


def _security_code(cell: Cell) -> str:
    value = cell.text.strip()
    if cell.numeric and re.fullmatch(r"[0-9]{1,6}(?:\.0+)?", value):
        value = value.partition(".")[0].zfill(6)
    if not _CODE.fullmatch(value):
        raise ExportError("invalid security code")
    return value


def _trade_date(cell: Cell, epoch_1904: bool) -> date:
    text = cell.text.strip()
    match = _DATE.fullmatch(text)
    if match:
        return date(int(match[1]), int(match[3]), int(match[4]))
    if cell.numeric and re.fullmatch(r"[0-9]{1,6}(?:\.0+)?", text):
        serial = int(text.partition(".")[0])
        if epoch_1904:
            return date(1904, 1, 1) + timedelta(days=serial)
        if 0 < serial < 60:
            return date(1899, 12, 31) + timedelta(days=serial)
        if serial > 60:
            return date(1899, 12, 30) + timedelta(days=serial)
    raise ExportError("invalid trading date")


def _bounded(number: Decimal) -> bool:
    return (number.is_finite() and abs(number.as_tuple().exponent) <= 20
            and len(number.as_tuple().digits) <= 36 and number.adjusted() <= 20)


def _amount(cell: Cell, field: str) -> Decimal | None:
    text = cell.text.strip()
    if text in ("", "-"):
        return None
    if field == "dividend_yield" and not cell.numeric:
        text = text.removesuffix("%").rstrip()
    pattern = _EXCEL_NUMBER if cell.numeric else _TEXT_NUMBER
    if len(text) > 40 or not pattern.fullmatch(text) or cell.percent and field != "dividend_yield":
        raise ExportError("invalid amount or percentage unit")
    value = Decimal(text.replace(",", ""))
    if not _bounded(value):
        raise ExportError("amount exceeds numeric limits")
    if cell.percent:
        with localcontext() as context:
            context.prec = 40
            value *= 100
    if not _bounded(value):
        raise ExportError("amount exceeds numeric limits")
    return value


def _parse_table(rows, filename: str, digest: str, query: ExportQuery) -> tuple[Observation, ...]:
    records: dict[tuple[str, date], Observation] = {}
    columns: dict[str, int] | None = None
    header_width = 0
    for number, cells, epoch_1904 in rows:
        if not any(cell.text.strip() for cell in cells):
            continue
        if columns is None:
            columns = _header(cells, query.kind)
            header_width = len(cells)
            continue
        if any(cell.text.strip() for cell in cells[header_width:]):
            raise ExportError("row exceeds header width")

        def at(key: str) -> Cell:
            index = columns.get(key, len(cells))
            return cells[index] if index < len(cells) else Cell()

        code = query.code if query.code is not None else _security_code(at("code"))
        day = _trade_date(at("day"), epoch_1904) if query.kind == "security_history" else query.start
        if not query.start <= day <= query.end:
            raise ExportError("trading date is outside the declared query")
        if (code, day) in records:
            raise ExportError("duplicate security and trading date in export")
        values = {field: _amount(at(field), field) for field in _METRICS}
        records[code, day] = Observation(code, day, at("name").text.strip() or None,
                                         **values, sources=(SourceRow(filename, digest, query, number),))
    if not records:
        raise ExportError("export contains no observations")
    return tuple(records[key] for key in sorted(records))


def parse_export(
    body: bytes, filename: str, query: ExportQuery, *, expected_sha256: str | None = None
) -> tuple[Observation, ...]:
    """Parse bytes as supplied, using a basename and explicit query metadata."""
    if not isinstance(body, bytes) or not 1 <= len(body) <= MAX_FILE_BYTES:
        raise ExportError("export byte size is outside the input contract")
    return _parse_file(VerifiedFile(filename, body, verify_sha256(body, expected_sha256)), query)


def _parse_file(content: VerifiedFile, query: ExportQuery) -> tuple[Observation, ...]:
    filename = content.name
    if not isinstance(filename, str) or not filename or any(ch in filename for ch in ("/", "\\", "\x00")):
        raise ExportError("filename must be a local basename")
    extension = Path(filename).suffix.lower()
    if extension not in (".csv", ".xlsx"):
        raise ExportError("expected a CSV or XLSX export")
    if not isinstance(query, ExportQuery):
        raise ExportError("an ExportQuery is required")
    try:
        rows = _csv_rows(content.body) if extension == ".csv" else table_rows(content.body)
        return _parse_table(rows, filename, content.sha256, query)
    except ExportError:
        raise
    except WorkbookError as exc:
        raise ExportError(str(exc)) from None
    except (BadZipFile, ParseError, csv.Error, ValueError, KeyError, OSError, EOFError,
            OverflowError, RuntimeError):
        raise ExportError("unreadable export") from None


def read_export(
    path: str | Path, query: ExportQuery, *, expected_sha256: str | None = None,
) -> tuple[Observation, ...]:
    """Read a local export and verify an expected digest before parsing."""
    return _parse_file(read_verified_file(path, expected_sha256=expected_sha256), query)


def merge_exports(*batches: Iterable[Observation]) -> tuple[Observation, ...]:
    """Merge equal observations and keep source rows at every overlap."""
    merged: dict[tuple[str, date], Observation] = {}
    for batch in batches:
        for row in batch:
            key = row.code, row.day
            first = merged.get(key)
            if first is None:
                merged[key] = row
                continue
            if (first.name and row.name and first.name != row.name
                    or any(getattr(first, metric) != getattr(row, metric) for metric in _METRICS)):
                raise ExportError("conflicting observations at an overlap")
            merged[key] = replace(first, name=first.name or row.name,
                                  sources=tuple(dict.fromkeys(first.sources + row.sources)))
    return tuple(merged[key] for key in sorted(merged))


def check_ratio(row: Observation, metric: Literal["per", "pbr"]) -> RatioResult:
    """Check reported price/BPS or price/EPS against plausible rounding intervals."""
    if metric == "per":
        reported, base = row.per, row.eps
    elif metric == "pbr":
        reported, base = row.pbr, row.bps
    else:
        raise ExportError("unknown price ratio")
    if reported is None or base is None or row.close is None:
        return "missing"
    if not all(_bounded(x) for x in (reported, base, row.close)):
        raise ExportError("ratio inputs exceed numeric limits")
    if row.close <= 0 or base <= 0:
        return "nonpositive_basis"

    price, denominator, ratio = map(Fraction, (row.close, base, reported))
    base_half = Fraction(1, 2 * 10 ** max(0, -base.as_tuple().exponent))
    ratio_half = Fraction(1, 2 * 10 ** max(2, -reported.as_tuple().exponent))
    lower = price / (denominator + base_half)
    if ratio + ratio_half < lower:
        return "difference"
    if denominator > base_half and ratio - ratio_half > price / (denominator - base_half):
        return "difference"
    return "match"
