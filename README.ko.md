# KR Financial Data Checks

[English](README.md)

한국 기업의 회계기간과 로컬 KRX 밸류에이션 파일을 검증하는 Python 라이브러리입니다. 재무 데이터 처리 과정에서 기준일, 증권코드, 결측값과 원본 행을 유지할 수 있습니다. 실행 시 Python 3.11 이상의 표준 라이브러리만 사용합니다.

## 설치 및 합성 예제

프로젝트 디렉터리에서 실행합니다.

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install .
python examples/offline_demo.py
```

Windows 명령 프롬프트에서는 `.venv\Scripts\activate`로 가상환경을 활성화합니다. 예제는 가상의 CSV를 메모리에서 생성합니다.

## 회계기간 계산

```python
from datetime import date
from kr_financial_data_checks.calendar import FiscalPeriod

quarter = FiscalPeriod(date(2024, 3, 31), closing_month=6, quarter=3)
assert quarter.bounds("standalone") == (date(2024, 1, 1), date(2024, 3, 31))
assert quarter.bounds("cumulative") == (date(2023, 7, 1), date(2024, 3, 31))
```

시작일과 종료일을 모두 포함합니다. 기말 잔액의 전기 비교 기준은 직전 회계연도 말입니다. 결산월 변경이나 단축 회계연도는 실제 공시의 시작일과 종료일을 사용해야 합니다.

## KRX 파일 검증

```python
from datetime import date, datetime, timezone
from kr_financial_data_checks.krx import ExportQuery, check_ratio, read_export

day = date(2024, 7, 11)
query = ExportQuery("market_day", day, day, datetime(2024, 7, 12, tzinfo=timezone.utc))
rows = read_export("valuation.csv", query)
for row in rows[:3]:
    print(row.code, row.day, row.per, check_ratio(row, "per"))
```

이용 권한이 있는 KRX 내보내기 파일을 사용합니다. 전종목 파일에는 조회 기준일을, 개별 종목 이력에는 조회 범위와 종목코드를 입력합니다. 두 경우 모두 시간대가 포함된 수집 시각을 넘깁니다.

- UTF-8·CP949 CSV와 단일 가시 워크시트 XLSX를 지원합니다.
- 종목코드 선행 0을 유지하며, 결측은 `None`으로 읽습니다. 숫자 0과는 구분합니다. 종가·EPS·BPS·주당배당금은 원/주, PER·PBR은 배수, 배당수익률은 퍼센트 값입니다.
- 행별로 파일명, SHA-256, 사용자 입력 조회 조건, 원본 행 번호를 보존합니다. `merge_exports`는 같은 관측의 출처를 합치고 값이 충돌하면 오류를 반환합니다.
- 신뢰할 수 있는 별도 경로에서 확보한 해시는 `expected_sha256`으로 지정할 수 있습니다. 해시 대조는 바이트 무결성을 확인합니다. 원본의 공식 출처는 별도로 확인해야 합니다.
- `check_ratio`는 제공 배수의 산술 정합성을 검사합니다. 투자에 사용할 값의 적격성은 공시 버전과 시점을 포함한 별도 검토가 필요합니다.

XLSX 수식, 외부 연결, 여러 시트, 레거시 XLS는 지원 범위 밖입니다.

```sh
python -m unittest discover -s tests
```

## 라이선스

[MIT](LICENSE). Copyright (c) 2026 gption77-crypto.
