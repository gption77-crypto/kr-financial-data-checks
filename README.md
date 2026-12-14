# KR Financial Data Checks

[한국어](README.ko.md)

A Python library for checking Korean fiscal periods and locally downloaded KRX valuation tables. It helps data engineers keep reporting dates, missing values, security identifiers, and source rows intact when preparing reproducible financial data.

The library uses the Python standard library at runtime. Parsing and validation run locally. Use Python 3.11 or later.

## Install and run the synthetic example

From the project directory:

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install .
python examples/offline_demo.py
```

On Windows, activate with `.venv\Scripts\activate` in Command Prompt. The example generates two fictional observations in memory and needs no data file.

## Work with financial reporting periods

```python
from datetime import date
from kr_financial_data_checks.calendar import FiscalPeriod

quarter = FiscalPeriod(date(2024, 3, 31), closing_month=6, quarter=3)
assert quarter.bounds("standalone") == (date(2024, 1, 1), date(2024, 3, 31))
assert quarter.bounds("cumulative") == (date(2023, 7, 1), date(2024, 3, 31))
assert quarter.bounds("instant", comparative=True) == (date(2023, 6, 30),) * 2
```

Bounds are inclusive. An instant comparative uses the prior fiscal year-end. The calendar covers regular quarter lengths and month-end fiscal years. For a fiscal-year change or a short reporting period, obtain explicit dates from the filing.

## Validate a KRX export

```python
from datetime import date, datetime, timezone
from kr_financial_data_checks.krx import ExportQuery, check_ratio, read_export

day = date(2024, 7, 11)
query = ExportQuery("market_day", day, day, datetime(2024, 7, 12, tzinfo=timezone.utc))
rows = read_export("valuation.csv", query)
for row in rows[:3]:
    print(row.code, row.day, row.per, check_ratio(row, "per"))
```

Supply a local file you are permitted to use. For a market-day export, identify the selected trading date. For a security-history export, use `ExportQuery("security_history", start, end, collected_at, code="000017")` with the requested date range and the selected security code. The example code is fictional.

- The supported headers describe trading date or security code, close, EPS, BPS, PER, PBR, dividend per share, and dividend yield. Name is optional. CSV accepts UTF-8 with or without a BOM, plus CP949. XLSX supports one visible worksheet with text and numeric cells.
- Codes preserve their leading zeroes. XLSX integer code cells are padded to six characters. Decimal values preserve missing entries as `None` and keep numeric zero. Close, EPS, BPS, and dividend per share are in KRW per share. PER and PBR are multiples. Dividend yield is in percentage points.
- Every observation carries the filename, SHA-256, declared query, and one-based source row. `merge_exports` combines identical overlapping observations and raises on conflicting values.
- Give `expected_sha256` to `read_export` or `read_verified_file` to check a digest obtained through a separate trusted channel. A computed digest identifies the file bytes. Establish source authenticity independently.
- `check_ratio` checks arithmetic consistency within rounding intervals and leaves supplied values intact. Calculation inputs and publication timing require separate verification before investment use.

The package rejects ambiguous identity headers, duplicate rows, invalid dates, conflicting merges, formulas, external workbook relationships, unsafe ZIP members, and files outside the configured size limits. Legacy XLS, multi-sheet workbooks, and live data feeds are outside the supported formats.

## Developer checks

With the package installed:

```sh
python -m unittest discover -s tests
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for fixture guidance and [SECURITY.md](SECURITY.md) for vulnerability reports. The first release is prepared locally. Public distribution and the proposed MIT license are pending the rights holder's approval.
