"""Run a fiscal calendar and valuation check with generated sample data."""

from datetime import date, datetime, timezone
from decimal import Decimal

from kr_financial_data_checks.calendar import FiscalPeriod
from kr_financial_data_checks.integrity import verify_sha256
from kr_financial_data_checks.krx import ExportQuery, check_ratio, parse_export


def main() -> None:
    fiscal = FiscalPeriod(date(2024, 3, 31), closing_month=6, quarter=3)
    start, end = fiscal.bounds("cumulative")
    print(f"Fiscal Q3 cumulative window {start} to {end}")

    synthetic_csv = (
        "종목코드,종목명,종가,EPS,PER,BPS,PBR,주당배당금,배당수익률\n"
        "000017,가상 예시,8250,750,11.00,3300,2.50,0,0\n"
        "00001Z,가상 별도 증권,-,-,-,-,-,0,0\n"
    ).encode("utf-8")
    market_date = date(2024, 7, 11)
    query = ExportQuery("market_day", market_date, market_date,
                        datetime(2024, 7, 12, tzinfo=timezone.utc))
    rows = parse_export(synthetic_csv, "synthetic.csv", query,
                        expected_sha256=verify_sha256(synthetic_csv))
    first, second = rows

    assert first.close == Decimal("8250")
    assert check_ratio(first, "per") == "match"
    assert second.per is None and second.dps == 0
    print(f"{first.code} {first.day} reported PER {first.per} ({check_ratio(first, 'per')})")
    print(f"{second.code} missing PER {second.per}, reported DPS {second.dps}")


if __name__ == "__main__":
    main()
