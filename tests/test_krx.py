import csv
from dataclasses import replace
from datetime import date, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from io import BytesIO, StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile

from kr_financial_data_checks.integrity import IntegrityError
from kr_financial_data_checks.krx import ExportError, ExportQuery, check_ratio, merge_exports, parse_export, read_export

DAY = date(2024, 7, 11)
ACQUIRED = datetime.fromisoformat("2024-07-12T10:00:00+09:00")
DAILY = ExportQuery("market_day", DAY, DAY, ACQUIRED)
HISTORY = ExportQuery("security_history", DAY - timedelta(days=1), DAY, ACQUIRED, "000017")
FIELDS = ("종가", "EPS", "PER", "BPS", "PBR", "주당배당금", "배당수익률")
AMOUNTS = ("8,250", "750", "11.00", "3,300", "2.50", "0", "0")
NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def csv_bytes(*rows, encoding="utf-8-sig"):
    data = StringIO(newline="")
    csv.writer(data).writerows(rows)
    return data.getvalue().encode(encoding)


def workbook(rows, *, first="종목코드", epoch_1904=False, link_attributes="", parts=None):
    columns = "".join(
        f'<c r="{letter}1" t="inlineStr"><is><t>{escape(label)}</t></is></c>'
        for letter, label in zip("ABCDEFGH", (first, *FIELDS), strict=True)
    )
    documents = {
        "xl/workbook.xml": f'<workbook xmlns="{NS}" xmlns:r="{REL}">'
                           f'<workbookPr date1904="{int(epoch_1904)}"/><sheets>'
                           '<sheet name="Synthetic" sheetId="1" r:id="rId7"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": '<Relationships>'
                                      f'<Relationship Id="rId7" Type="{REL}/worksheet" '
                                      f'Target="/xl/worksheets/table.xml" {link_attributes}/></Relationships>',
        "xl/worksheets/table.xml": f'<worksheet xmlns="{NS}"><sheetData>'
                                   f'<row r="1">{columns}</row>{rows}</sheetData></worksheet>',
        "xl/styles.xml": f'<styleSheet xmlns="{NS}"><cellXfs><xf numFmtId="0"/>'
                         '<xf numFmtId="10"/></cellXfs></styleSheet>',
        "xl/sharedStrings.xml": f'<sst xmlns="{NS}"><si><r><t>000</t></r><r><t>01Z</t></r></si></sst>',
    }
    documents.update(parts or {})
    data = BytesIO()
    with ZipFile(data, "w", compression=ZIP_DEFLATED) as bundle:
        for name, document in documents.items():
            bundle.writestr(name, document)
    return data.getvalue()


class KRXExportTests(unittest.TestCase):
    def test_csv_encodings_provenance_and_missing_zero_distinction(self):
        for encoding in ("utf-8-sig", "cp949"):
            with self.subTest(encoding=encoding):
                raw = csv_bytes(("종목코드", "종목명", *FIELDS),
                                ("000017", "가상 발행사", *AMOUNTS),
                                ("00001Z", "별도 증권 예시", "-", "-", "-", "0", "0", "0", "0"),
                                encoding=encoding)
                common, other = parse_export(raw, "market.csv", DAILY, expected_sha256=sha256(raw).hexdigest())
                self.assertEqual((common.code, common.close, common.day), ("000017", Decimal("8250"), DAY))
                self.assertEqual((other.code, other.eps, other.per, other.bps, other.dps),
                                 ("00001Z", None, None, Decimal(0), Decimal(0)))
                self.assertEqual(common.sources[0].sha256, sha256(raw).hexdigest())
                self.assertEqual(common.sources[0].query, DAILY)
                self.assertEqual(common.sources[0].row_number, 2)

    def test_ratio_diagnostic_is_separate_from_reported_values(self):
        body = csv_bytes(("종목코드", *FIELDS), ("000017", *AMOUNTS))
        row, = parse_export(body, "ratios.csv", DAILY)
        self.assertEqual(check_ratio(row, "per"), "match")
        self.assertEqual(check_ratio(row, "pbr"), "match")
        self.assertEqual(check_ratio(replace(row, per=Decimal("30")), "per"), "difference")
        self.assertEqual(check_ratio(replace(row, eps=Decimal("-2")), "per"), "nonpositive_basis")
        self.assertEqual(check_ratio(replace(row, eps=None), "per"), "missing")
        self.assertEqual(check_ratio(replace(row, eps=Decimal("749.8")), "per"), "match")
        with self.assertRaises(ExportError):
            check_ratio(replace(row, eps=Decimal("1e10000")), "per")

    def test_xlsx_next_to_text_and_numeric_security_codes(self):
        raw = workbook(
            '<row r="2"><c r="A2"><v>17.0</v></c><c r="B2"><v>8.25E3</v></c>'
            '<c r="H2" s="1"><v>.025</v></c></row>'
            '<row r="3"><c r="A3" t="s"><v>0</v></c><c r="E3"><v>0</v></c></row>'
        )
        common, other = parse_export(raw, "market.xlsx", DAILY)
        self.assertEqual((common.code, common.close, common.dividend_yield),
                         ("000017", Decimal(8250), Decimal("2.5")))
        self.assertEqual((other.code, other.bps, other.per), ("00001Z", Decimal(0), None))
        self.assertEqual(other.sources[0].row_number, 3)

    def test_xlsx_both_date_epochs_and_serial_sixty(self):
        for epoch_1904, base in ((True, date(1904, 1, 1)), (False, date(1899, 12, 30))):
            with self.subTest(epoch_1904=epoch_1904):
                serial = (DAY - base).days
                raw = workbook(f'<row r="2"><c r="A2"><v>{serial}</v></c></row>',
                               first="일자", epoch_1904=epoch_1904)
                row, = parse_export(raw, "history.xlsx", HISTORY)
                self.assertEqual((row.day, row.code), (DAY, HISTORY.code))
        raw = workbook('<row r="2"><c r="A2"><v>60</v></c></row>', first="일자")
        with self.assertRaisesRegex(ExportError, "trading date"):
            parse_export(raw, "history.xlsx", HISTORY)

    def test_history_merge_preserves_origins_and_conflicts_fail(self):
        history = csv_bytes(("거래일", *FIELDS), ("2024/07/10", *AMOUNTS), ("20240711", *AMOUNTS))
        snapshot = csv_bytes(("종목명", "종목코드", *FIELDS), ("가상", "000017", *AMOUNTS))
        historic = parse_export(history, "history.csv", HISTORY)
        latest = parse_export(snapshot, "snapshot.csv", DAILY)
        merged = merge_exports(historic, latest, latest)
        self.assertEqual(tuple(item.day for item in merged), (DAY - timedelta(days=1), DAY))
        self.assertEqual(merged[-1].name, "가상")
        self.assertEqual(len(merged[-1].sources), 2)
        self.assertEqual(merge_exports(merged, merged), merged)
        with self.assertRaisesRegex(ExportError, "conflicting"):
            merge_exports(historic, (replace(latest[0], pbr=Decimal(3)),))

    def test_query_identity_and_dates_are_explicit(self):
        for changes in ({"collected_at": datetime(2024, 7, 12)}, {"end": date(2024, 7, 13)},
                        {"start": DAY - timedelta(days=1)}, {"code": "000017"}):
            with self.subTest(changes=changes), self.assertRaises(ExportError):
                replace(DAILY, **changes)
        with self.assertRaisesRegex(ExportError, "identity"):
            replace(HISTORY, code=None)

    def test_csv_rejects_wrong_schema_duplicate_column_and_identity(self):
        cases = (
            (csv_bytes(("일자", *FIELDS), ("2024/07/11", *AMOUNTS)), DAILY, "headers"),
            (csv_bytes(("거래일", *FIELDS), ("2024/07/01", *AMOUNTS)), HISTORY, "outside"),
            (csv_bytes(("종목코드", *FIELDS), ("17", *AMOUNTS)), DAILY, "security code"),
            (csv_bytes(("종목코드", *FIELDS), ("000017", *AMOUNTS), ("000017", *AMOUNTS)), DAILY, "duplicate security"),
            (csv_bytes(("종목코드", *FIELDS, "PBR(배)"), ("000017", *AMOUNTS)), DAILY, "duplicate export header"),
            (csv_bytes(("종목코드", *FIELDS), ("000017", *AMOUNTS, "extra")), DAILY, "width"),
        )
        for body, query, reason in cases:
            with self.subTest(reason=reason), self.assertRaisesRegex(ExportError, reason):
                parse_export(body, "input.csv", query)

    def test_csv_records_the_first_physical_line(self):
        raw = csv_bytes(("종목코드", "종목명", *FIELDS), ("000017", "첫 줄\n둘째 줄", *AMOUNTS),
                        ("00001Z", "별도 예시", *AMOUNTS))
        first, second = parse_export(raw, "input.csv", DAILY)
        self.assertEqual((first.sources[0].row_number, second.sources[0].row_number), (2, 4))

    def test_workbook_formulas_and_external_relationships_are_rejected(self):
        first = '<row r="2"><c r="A2"><v>17</v></c></row>'
        bad = (
            (workbook('<row r="2"><c r="A2"><f>1+1</f><v>2</v></c></row>'), "formulas"),
            (workbook(first, link_attributes='TargetMode="External"'), "external"),
            (workbook(first, parts={"_rels/.rels": '<Relationships><Relationship TargetMode="External"/>'
                                                  '</Relationships>'}), "external"),
            (workbook(first, parts={"xl/sharedStrings.xml": '<!DOCTYPE foo><sst/>'}), "XML declarations"),
        )
        for body, reason in bad:
            with self.subTest(reason=reason), self.assertRaisesRegex(ExportError, reason):
                parse_export(body, "input.xlsx", DAILY)

    def test_workbook_rejects_expansion_paths_cell_errors_and_extreme_numbers(self):
        first = '<row r="2"><c r="A2"><v>17</v></c></row>'
        bad = (
            (workbook(first, parts={"xl/large.xml": "x" * (32 * 1024 * 1024)}), "archive limits"),
            (workbook(first, parts={"xl/../elsewhere.xml": ""}), "archive member"),
            (workbook(first, parts={"xl/vbaProject.bin": ""}), "archive member"),
            (workbook('<row r="2"><c r="A2" t="s"><v>99</v></c></row>'), "shared string"),
            (workbook('<row r="2"><c r="A2" s="99"><v>17</v></c></row>'), "unknown cell style"),
            (workbook('<row r="2"><c r="A2"><v>17</v></c><c r="B2"><v>1E99</v></c></row>'), "numeric limits"),
            (workbook('<row r="2"><c r="A2"><v>17</v></c><c r="B2" s="1"><v>.05</v></c></row>'), "percentage unit"),
        )
        for body, reason in bad:
            with self.subTest(reason=reason), self.assertRaisesRegex(ExportError, reason):
                parse_export(body, "input.xlsx", DAILY)

    def test_file_formats_hash_and_path_policy(self):
        raw = csv_bytes(("종목코드", *FIELDS), ("000017", *AMOUNTS))
        with self.assertRaisesRegex(IntegrityError, "SHA-256 mismatch"):
            parse_export(raw, "input.csv", DAILY, expected_sha256="0" * 64)
        for filename in ("old.xls", "../input.csv", "folder\\input.csv"):
            with self.subTest(filename=filename), self.assertRaises(ExportError):
                parse_export(raw, filename, DAILY)
        with TemporaryDirectory() as directory:
            path = Path(directory).resolve() / "input.csv"
            path.write_bytes(raw)
            self.assertEqual(read_export(path, DAILY), parse_export(raw, path.name, DAILY))
            with self.assertRaises(IntegrityError):
                read_export(path, DAILY, expected_sha256="0" * 64)
