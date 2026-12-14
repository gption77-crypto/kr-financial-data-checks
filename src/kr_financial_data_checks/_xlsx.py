"""Read the visible cell table from the supported subset of Office Open XML."""

from dataclasses import dataclass
from io import BytesIO
import re
from xml.etree import ElementTree
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

MAX_ROWS = 25_000
MAX_COLUMNS = 64
_MAX_PARTS = 128
_MAX_EXPANDED_BYTES = 32 * 1024 * 1024
_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_REL_ID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
_COORDINATE = re.compile(r"([A-Z]{1,2})([1-9][0-9]{0,4})")


class WorkbookError(ValueError):
    """A structural workbook error with a static diagnostic."""


@dataclass(frozen=True, slots=True)
class Cell:
    text: str = ""
    numeric: bool = False
    percent: bool = False


def _xml(archive: ZipFile, path: str) -> ElementTree.Element:
    text = archive.read(path).decode("utf-8-sig")
    if re.search(r"<!\s*(?:DOCTYPE|ENTITY)\b", text, re.IGNORECASE):
        raise WorkbookError("XML declarations and entities are not supported")
    return ElementTree.fromstring(text)


def _rich_text(node: ElementTree.Element) -> str:
    return "".join(child.text or "" if child.tag == _NS + "t" else child.findtext(_NS + "t", "")
                   for child in node if child.tag in (_NS + "t", _NS + "r"))


def _check_archive(archive: ZipFile) -> None:
    parts = archive.infolist()
    if (len(parts) > _MAX_PARTS
            or sum(info.file_size for info in parts) > _MAX_EXPANDED_BYTES
            or len({info.filename.casefold() for info in parts}) != len(parts)):
        raise WorkbookError("workbook exceeds archive limits or repeats a part")
    for info in parts:
        name = info.filename
        segments = name.removesuffix("/").split("/")
        if (any(segment in ("", ".", "..") for segment in segments) or "\\" in name
                or info.flag_bits & 1 or info.compress_type not in (ZIP_STORED, ZIP_DEFLATED)
                or name.casefold().startswith("xl/externallinks/")
                or name.casefold().endswith("vbaproject.bin")):
            raise WorkbookError("unsupported archive member")
        if name.endswith(".rels"):
            links = _xml(archive, name)
            if any(link.get("TargetMode", "Internal") != "Internal" for link in links):
                raise WorkbookError("external workbook relationship")


def _sheet_path(archive: ZipFile, workbook: ElementTree.Element) -> str:
    sheets = workbook.findall(f"{_NS}sheets/{_NS}sheet")
    if len(sheets) != 1 or sheets[0].get("state", "visible") != "visible":
        raise WorkbookError("expected one visible worksheet")
    sheet_id = sheets[0].get(_REL_ID)
    if not sheet_id:
        raise WorkbookError("worksheet relationship is missing")
    links = _xml(archive, "xl/_rels/workbook.xml.rels")
    candidates = [link for link in links if link.get("Id") == sheet_id]
    if len(candidates) != 1 or not candidates[0].get("Type", "").endswith("/worksheet"):
        raise WorkbookError("worksheet relationship is invalid")
    target = candidates[0].get("Target", "")
    path = target[1:] if target.startswith("/") else "xl/" + target
    if not re.fullmatch(r"xl/worksheets/[A-Za-z0-9_.-]+\.xml", path):
        raise WorkbookError("worksheet path is invalid")
    return path


def _style_is_percent(archive: ZipFile) -> dict[str, bool]:
    if "xl/styles.xml" not in archive.namelist():
        return {"0": False}
    styles = _xml(archive, "xl/styles.xml")
    percent_formats = {"9", "10"}
    for format_node in styles.findall(f"{_NS}numFmts/{_NS}numFmt"):
        # Ignore quoted, escaped, and bracketed tokens before testing the format.
        fmt = re.sub(r'"[^"]*"|\\.|_.|\*.|\[[^]]*\]', "", format_node.get("formatCode", ""))
        if "%" in fmt.partition(";")[0] and (number := format_node.get("numFmtId")):
            percent_formats.add(number)
    return {str(i): style.get("numFmtId") in percent_formats
            for i, style in enumerate(styles.findall(f"{_NS}cellXfs/{_NS}xf"))} or {"0": False}


def _cell(node: ElementTree.Element, shared: tuple[str, ...], styles: dict[str, bool]) -> Cell:
    if node.find(_NS + "f") is not None:
        raise WorkbookError("worksheet formulas are not supported")
    kind = node.get("t", "n")
    text = node.findtext(_NS + "v", "")
    if kind == "s":
        if not re.fullmatch(r"[0-9]{1,8}", text) or int(text) >= len(shared):
            raise WorkbookError("shared string index is out of range")
        return Cell(shared[int(text)])
    if kind == "inlineStr":
        inline = node.find(_NS + "is")
        return Cell(_rich_text(inline) if inline is not None else "")
    if kind in ("str", "d"):
        return Cell(text)
    if kind != "n":
        raise WorkbookError("unsupported worksheet cell type")
    style = node.get("s", "0")
    if style not in styles:
        raise WorkbookError("worksheet references an unknown cell style")
    return Cell(text, numeric=True, percent=styles[style])


def table_rows(body: bytes):
    """Yield worksheet row number, dense cells and the workbook epoch flag."""
    with ZipFile(BytesIO(body)) as archive:
        _check_archive(archive)
        book = _xml(archive, "xl/workbook.xml")
        sheet = _xml(archive, _sheet_path(archive, book))
        settings = book.find(_NS + "workbookPr")
        epoch_1904 = settings is not None and settings.get("date1904") in ("1", "true")
        shared = ()
        if "xl/sharedStrings.xml" in archive.namelist():
            shared = tuple(_rich_text(item) for item in
                           _xml(archive, "xl/sharedStrings.xml").findall(_NS + "si"))
        styles = _style_is_percent(archive)
        previous = 0
        for row in sheet.findall(f"{_NS}sheetData/{_NS}row"):
            value = row.get("r", "")
            if not re.fullmatch(r"[1-9][0-9]{0,4}", value):
                raise WorkbookError("worksheet row number is invalid")
            number = int(value)
            if not previous < number <= MAX_ROWS:
                raise WorkbookError("worksheet rows are unordered or exceed the row limit")
            previous = number
            indexed: dict[int, Cell] = {}
            for node in row.findall(_NS + "c"):
                address = _COORDINATE.fullmatch(node.get("r", ""))
                if not address or int(address[2]) != number:
                    raise WorkbookError("worksheet cell coordinate is invalid")
                column = 0
                for letter in address[1]:
                    column = 26 * column + ord(letter) - 64
                if column > MAX_COLUMNS or column in indexed:
                    raise WorkbookError("worksheet column is repeated or out of range")
                indexed[column] = _cell(node, shared, styles)
            yield number, [indexed.get(i, Cell()) for i in range(1, max(indexed, default=0) + 1)], epoch_1904
