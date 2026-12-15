# 나만의 용돈 기입장 (`budget_app`)

**Python 3.10+ 표준 라이브러리만**으로 구현한 파일 기반 콘솔 가계부 프로그램입니다.  
제너레이터(`yield`) 스트리밍 처리, 데코레이터(예외 처리·로그·시간 측정) 분리, 타입 힌트 기반 계약 설계, 원자적 파일 교체(`os.replace`), 4계층 모듈화(모델/저장소/서비스/CLI)를 적용해 예외 상황에서도 데이터가 안전한 작은 서비스로 설계했습니다.

---

## 1. 실행 환경 및 실행 방법
- **요구 환경**: Python 3.10 이상 (외부 패키지 설치 불필요 — 표준 라이브러리 전용)
- **기본 실행 형식**:
  ```bash
  # 번호 선택형 대화형 콘솔 메뉴 실행 (명령어 생략 가능)
  python -m budget_app
  python -m budget_app menu

  # 개별 서브커맨드 직접 실행 (옵션은 리눅스 표준 -- 표기 통일)
  python -m budget_app <command> [options]
  ```
- **도움말 확인**:
  ```bash
  python -m budget_app --help
  python -m budget_app search --help
  ```
- **저장 폴더 변경 (`--data-dir`) & 실행 로그/시간 측정 (`--verbose`)**:
  ```bash
  python -m budget_app --data-dir ./my_data --verbose list --limit 10
  ```

---

## 2. 아키텍처, 4계층 모듈화 및 클래스 책임 경계

```text
2-1/
├── budget_app/
│   ├── __main__.py     # python -m budget_app 진입점 (sys.exit(main()))
│   ├── models.py       # dataclass 도메인 모델(Transaction, Budget, RecurringRule, MonthlySummary) & AppError
│   ├── validators.py   # 날짜/월/타입/금액/카테고리/태그 입력 검증 (타입 힌트 계약)
│   ├── decorators.py   # @handle_cli_errors, @log_execution, @measure_time
│   ├── repository.py   # JSONL 영구 저장소(yield 스트리밍, 원자적 교체, 백업)
│   ├── service.py      # BudgetService 핵심 비즈니스 로직 및 CSV import/export
│   ├── formatter.py    # 한글/영문 표시 폭 맞춤 콘솔 테이블 포맷터
│   └── cli.py          # argparse 기반 CLI, 대화형 입력 및 콘솔 메뉴
├── tests/
│   └── test_budget_app.py  # 전체 기능 및 예외 처리 unittest 스위트 (9개 테스트)
├── sample_import.csv   # import 테스트용 UTF-8 샘플 CSV
└── README.md
```

### ① 4계층 책임 분리
| 계층 | 담당 모듈 | 핵심 책임 |
| :--- | :--- | :--- |
| **CLI 계층** | `cli.py`, `__main__.py`, `formatter.py` | 사용자 인자 파싱(`argparse`), 대화형 입력 수집, 콘솔 테이블 출력, 종료 코드 반환 |
| **서비스 계층** | `service.py`, `validators.py`, `decorators.py` | 입력 검증, 비즈니스 규칙(사용 중 카테고리 삭제 차단·예산 사용률 계산·CSV 일괄 처리), 횡단 관심사 데코레이터 적용 |
| **저장소 계층** | `repository.py` | JSONL 파일 입출력, `yield` 스트리밍 읽기, 임시 파일+`os.replace()` 원자적 교체, 타임스탬프 백업 |
| **모델 계층** | `models.py` | 도메인 데이터 구조(`@dataclass`) 직렬화/역직렬화(`to_dict`/`from_dict`) 및 도메인 예외(`AppError`) 정의 |

### ② 주요 데이터 모델 클래스 책임 경계
- **`Transaction`**: 개별 수입/지출 거래 1건의 불변 계약(`id`, `type`, `date`, `amount`, `category`, `memo`, `tags`)과 JSON 직렬화 담당
- **`Budget`**: 특정 월(`YYYY-MM`)의 지출 예산 한도(`month`, `amount`) 보관 및 월별 예산 비교 기준 제공
- **`RecurringRule`**: 월급·월세 등 매월 반복되는 거래 규칙(`id`, `day`, `type`, `category`, `amount`, `memo`, `tags`) 정의
- **`MonthlySummary`**: 월별 집계 결과(총수입·총지출·잔액·지출 TOP N·예산 사용률/초과 여부)를 CLI 출력용으로 전달하는 DTO
- **`AppError`**: 원인(`message`)과 해결 방법(`hint`)을 함께 담아 스택트레이스 없이 친절한 오류 출력을 보장하는 커스텀 예외

---

## 3. 데이터 저장 정책, JSONL 선택 근거 및 대용량/손상 행 전략

### ① 4개 파일 분리 영구 저장 및 재실행 유지
기본 저장 폴더 `./data` (`--data-dir` 변경 가능)에 역할별로 파일을 분리해 영구 저장합니다.
1. `transactions.jsonl` — 거래 내역 (초기 실행 시 빈 파일 자동 생성)
2. `categories.jsonl` — 등록 카테고리 목록 *(최초 실행 시 기본 카테고리 `food`, `transport`, `rent`, `salary`, `etc` 자동 생성 — 안 A 채택)*
3. `budgets.jsonl` — 월별 예산 설정
4. `recurring.jsonl` — 월 반복 내역 규칙 *(보너스)*

```bash
# 프로세스 종료 후 재실행해도 저장된 거래·카테고리·예산이 그대로 유지됨
$ python -m budget_app budget set --month 2026-12 --amount 500000
[저장 완료] 2026-12 예산 500,000원

# (터미널 재시작 후)
$ python -m budget_app budget list
2026-12 | 500,000원
```

### ② 저장 포맷 선택 근거: JSONL vs CSV 비교
내부 영구 저장소는 **JSONL(JSON Lines, UTF-8)**을 채택하고, 외부 교환용 `import`/`export`만 **CSV**를 지원하는 이원화 전략을 선택했습니다.

| 비교 항목 | JSONL (내부 영구 저장 채택) | CSV (외부 import/export 전용) |
| :--- | :--- | :--- |
| **타입 및 배열 표현** | `amount: int`, `tags: list[str]` 등 원시 타입과 리스트를 손실 없이 그대로 저장 | 모든 값이 문자열로 평탄화되며, `tags`에 쉼표(`,`)가 섞이면 별도 파싱/이스케이프 필요 |
| **특수문자 안전성** | 메모에 쉼표(`,`), 따옴표(`"`), 줄바꿈이 포함되어도 `json.dumps`로 안전하게 직렬화 | 구분자 충돌 및 인코딩(BOM) 처리 오류 위험이 상대적으로 높음 |
| **추가(`add`) 성능** | 파일 끝에 1줄 추가(`append`, $O(1)$)로 기존 파일 재작성 불필요 | 동일하게 1줄 추가 가능하나 스키마(열 순서) 변경 시 하위 호환성 취약 |
| **외부 도구 호환성** | 개발·로그 파이프라인에 최적 | Excel·Google Sheets에서 바로 열람·편집 가능 |

> **결론**: 거래 내역의 `tags` 리스트, 정수 금액 타입, 한글 메모의 특수문자 안전성을 보장하기 위해 내부 저장은 **JSONL**을 선택했고, 사용자가 엑셀로 데이터를 주고받을 수 있도록 `import`/`export` 경계에서만 **CSV(UTF-8, 헤더 포함)**를 지원합니다.

### ③ 제너레이터(`yield`) 스트리밍 이점과 대용량(10만 건) 병목·완화책
- **메모리 절감 비교**: `transactions.jsonl`에 **10만 건**(파일 크기 약 20~30MB)이 쌓였을 때 `readlines()`로 전체를 `list[Transaction]`에 적재하면 파이썬 객체 오버헤드 포함 **약 100~150MB 이상**의 RAM을 점유합니다. 반면 `TransactionRepository.stream_all()`은 `yield`로 한 줄씩 흘려보내므로, `list --limit 10`은 `heapq.nlargest`로 상위 10건만 유지해 **수십 KB 수준의 $O(K)$ 메모리**로 동작하며, `summary` 역시 단일 패스 누적 집계로 **$O(1)$ 상수 메모리**를 유지합니다.
- **10만 건 이상 대용량 시 구조적 병목 지점**:
  1. `update()` / `delete()`가 단일 JSONL 파일 전체를 임시 파일에 다시 쓰는 **$O(N)$ 디스크 재작성 병목**
  2. `next_id()`와 `find_by_id()`가 최대 ID 또는 대상 ID를 찾기 위해 파일을 처음부터 순회하는 **$O(N)$ 선형 스캔 병목**
  3. `search()`가 조건 일치 결과를 최신순 정렬할 때 매칭 건수($M$)만큼 메모리에 적재하는 정렬 비용($O(M \log M)$)
- **완화책 및 확장 방향**:
  1. **월별 파티셔닝(Sharding)**: `transactions_YYYY-MM.jsonl` 단위로 파일을 분할해 월별 조회·수정 범위를 1/12 이하로 축소
  2. **메타데이터/인덱스 분리**: 마지막 발급 ID(`meta.json`)와 `id -> byte_offset` 간이 인덱스를 유지해 `next_id()`·`find_by_id()`를 $O(1)$화
  3. **Append-only + 컴팩션(Compaction) 또는 SQLite 전환**: 수정/삭제 빈도가 높아지면 삭제 마커(tombstone)만 추가하고 주기적으로 압축하거나, 표준 라이브러리 `sqlite3`로 저장소 계층(`repository.py`)만 교체

### ④ 원자적 교체, 백업·복구 및 손상 행 처리 정책
- **원자적 파일 교체 & 롤백**: `update`/`delete`/`budget`/`category` 저장 시 `_atomic_write_jsonl()`이 같은 디렉터리의 임시 파일(`.tmp`)에 전체 기록 → `flush()` + `os.fsync()` → `os.replace()`로 교체합니다. 기록 중 예외가 발생하면 `except` 블록에서 임시 파일을 삭제해 **원본 파일을 100% 그대로 보존(원자적 롤백)**합니다.
- **백업 및 복구 흐름**: `python -m budget_app backup` 실행 시 `./data/backups/YYYYMMDD_HHMMSS/`에 4개 JSONL 스냅샷을 생성합니다. 대량 수정/삭제 전 백업을 권장하며, 파일 손상 시 해당 백업 폴더의 JSONL 파일을 `./data/`로 복사해 즉시 복구할 수 있습니다.
- **손상 행 처리 정책 (내부 저장소 vs 외부 CSV 분리)**:
  - **내부 JSONL 손상 행 (Fail-Fast 정책)**: `_stream_jsonl()`에서 `json.JSONDecodeError`가 발생하면 데이터 왜곡을 막기 위해 조용히 무시하지 않고 즉시 `AppError("저장 파일(transactions.jsonl) N번째 줄이 손상되었습니다.", "백업 파일로 복구하거나 손상된 줄을 확인하세요.")`를 출력하고 종료 코드 `1`로 종료합니다.
  - **외부 CSV `import` 손상/검증 실패 행 (부분 허용 · Skip-and-Report 정책)**:
    - **전체 거부(원자적 중단)**: 파일이 비어 있거나 필수 헤더(`date,type,category,amount`)가 하나라도 누락된 경우 1건도 반영하지 않고 즉시 오류 종료합니다.
    - **행 단위 부분 성공(Partial Import)**: 헤더 검증 통과 후 개별 행에서 날짜 형식 오류·음수 금액·미등록 카테고리 등 검증 실패가 발생하면 해당 행만 건너뛰고(`skipped += 1`) 정상 행은 계속 등록(`imported += 1`)합니다.
    - **리포트 형식**: 완료 시 `[완료] imported=N, skipped=M` 요약과 함께 건너뛴 행 번호·원인(`"{row_idx}행 건너뜀: {사유}"`)을 최대 10건까지 콘솔에 명확히 보고합니다.

---

## 4. 핵심 코드 설계 (타입 힌트 · 데코레이터 · 종료 코드)

### ① 타입 힌트(Type Hints) 활용 및 정적 검사 이점
모든 모듈에 `from __future__ import annotations`와 입출력 타입 힌트를 적용해 계층 간 계약을 코드로 명시했습니다.
- **대표 함수 시그니처**:
  - `validators.py`: `def validate_date(value: str) -> str`, `def validate_amount(value: str | int) -> int`
  - `repository.py`: `def stream_all(self) -> Iterator[Transaction]`, `def find_by_id(self, tx_id: str) -> Transaction | None`
  - `service.py`: `def import_csv(self, src_path: Path) -> tuple[int, int, list[str]]`
- **이점**: `mypy`·`pyright` 같은 정적 분석기와 IDE에서 실행 전 `None` 역참조·타입 불일치 버그를 사전에 검출할 수 있고, 함수 시그니처만으로 반환 구조(`Iterator`, `Transaction | None`, `tuple`)를 즉시 파악할 수 있어 유지보수성이 크게 높아집니다.

### ② 데코레이터(Decorator)로 횡단 관심사 분리
`budget_app/decorators.py`에 `@handle_cli_errors`, `@log_execution`, `@measure_time` 3종을 분리했습니다.
- **분리 장점**: 예외 포맷팅(`[오류]`/`[힌트]` 출력), 실행 로깅(`--verbose`), 수행 시간 측정(`ms`) 같은 공통 관심사를 비즈니스 로직(`service.py`)에서 떼어냄으로써 핵심 함수가 가계부 규칙에만 집중할 수 있고, 출력 형식이나 로깅 정책 변경 시 데코레이터 한 곳만 수정하면 전체 명령어에 일괄 반영됩니다.

### ③ 프로세스 종료 코드 체계 (`__main__.py` → `sys.exit(main())`)
| 종료 코드 | 상황 | 설명 |
| :---: | :--- | :--- |
| **`0`** | 정상 종료 | 모든 명령어(`add`, `list`, `summary`, `export` 등) 성공 완료 |
| **`1`** | 애플리케이션 오류 | `AppError`(입력값 검증 실패, 존재하지 않는 ID, 사용 중 카테고리 삭제, 파일 없음/손상) 및 예기치 않은 런타임 오류 |
| **`2`** | CLI 인자 오류 | `argparse` 알 수 없는 옵션 또는 필수 옵션 누락 |
| **`130`** | 사용자 취소 | `Ctrl+C` (`KeyboardInterrupt`)로 대화형 입력/실행 중단 |

---

## 5. 주요 명령어 사용 예시 및 실제 출력 샘플

### ① 거래 추가 (`add` — 대화형)
```text
$ python -m budget_app add
날짜(YYYY-MM-DD): 2026-12-05
타입(income/expense): expense
카테고리(food, transport, rent, salary, etc): food
금액(양수): 15000
메모(선택): 점심
태그(쉼표로 구분, 없으면 엔터): meal,office
[저장 완료] id=TX-000001
```

### ② 거래 목록 (`list`) & 조건 검색 (`search` — 최신순 스트리밍)
```text
$ python -m budget_app list --limit 3
ID        | 날짜       | 타입    | 카테고리  | 금액        | 메모     | 태그
----------+------------+---------+-----------+-------------+----------+-----------
TX-000003 | 2026-12-10 | expense | food      |      12,000 | 저녁     | meal
TX-000002 | 2026-12-08 | income  | salary    |   3,000,000 | 12월급여 |
TX-000001 | 2026-12-05 | expense | food      |      15,000 | 점심     | meal,office

$ python -m budget_app search --from 2026-12-01 --to 2026-12-31 --category food --type expense --q 점심 --tag meal
TX-000001 | 2026-12-05 | expense | food      |      15,000 | 점심     | meal,office
```

### ③ 예산 설정 (`budget`) & 월별 요약 (`summary` — 사용률 및 초과 경고)
```text
$ python -m budget_app budget set --month 2026-12 --amount 20000
[저장 완료] 2026-12 예산 20,000원

$ python -m budget_app summary --month 2026-12 --top 3
=== 2026-12 월별 요약 ===
총 수입: 3,000,000원
총 지출: 27,000원
잔액: 2,973,000원
예산: 20,000원 (사용률 135.0%)
[경고] 월 예산을 7,000원 초과했습니다!

지출 TOP 3
1) food      27,000원
```

### ④ 카테고리 관리 (`category` — CRUD 및 사용 중 삭제 차단)
```text
$ python -m budget_app category add cafe
[저장 완료] category=cafe

$ python -m budget_app category list
- food
- transport
- rent
- salary
- etc
- cafe

$ python -m budget_app category remove food
[오류] 카테고리 'food'는 현재 2건의 거래에서 사용 중이라 삭제할 수 없습니다.
[힌트] 먼저 해당 거래의 카테고리를 변경하거나 삭제한 뒤 다시 시도하세요.
```

### ⑤ 거래 수정 (`update` — 옵션 방식 고정) & 삭제 (`delete`)
> **설계 정책**: `update`는 스크립트 자동화·재현성이 뛰어난 **옵션 방식(안 A)**으로 고정 구현했습니다.
```text
$ python -m budget_app update --id TX-000001 --amount 18000 --memo 점심수정 --tags meal,office
[수정 완료] id=TX-000001

$ python -m budget_app delete --id TX-000001
[삭제 완료] id=TX-000001
```

### ⑥ CSV 가져오기 / 내보내기 (`import` / `export`) 및 오류 출력 예시
```text
$ python -m budget_app import --from sample_import.csv
[완료] imported=5, skipped=1
  - 4행 건너뜀: 등록되지 않은 카테고리입니다: 'unknown'

$ python -m budget_app export --out export_2026_12.csv --month 2026-12
[완료] export_2026_12.csv (5 records)

# [입력 오류 예시 - stderr 출력, exit code 1]
$ python -m budget_app add
날짜(YYYY-MM-DD): 2024-13-40
[오류] 날짜 형식이 올바르지 않습니다 (YYYY-MM-DD).
[힌트] 예: 2024-01-15 형식으로 존재하는 날짜를 입력하세요.

# [파일 오류 예시 - stderr 출력, exit code 1]
$ python -m budget_app import --from missing.csv
[오류] 가져올 CSV 파일을 찾을 수 없습니다: 'missing.csv'
[힌트] 파일 경로와 확장자(.csv)를 확인하세요.
```

### ⑦ 보너스 기능 (`backup`, `recurring`)
```bash
python -m budget_app backup
python -m budget_app recurring add
python -m budget_app recurring list
python -m budget_app recurring generate --month 2026-12
```

---

## 6. Import / Export CSV 스키마 및 검증 규칙 (UTF-8, 헤더 포함)
- **인코딩/헤더**: `export`는 UTF-8 헤더 포함 출력, `import`는 UTF-8 및 Excel UTF-8 BOM(`utf-8-sig`) 모두 지원하며 필수 헤더(`date,type,category,amount`) 누락 시 즉시 거부합니다.

| column | required | 허용 값 및 `import` 검증 규칙 |
| :--- | :---: | :--- |
| `date` | **Y** | `YYYY-MM-DD` 실존 날짜 (`strptime` 검증 실패 시 행 건너뜀) |
| `type` | **Y** | `income` 또는 `expense` (대소문자 정규화, 외 값 건너뜀) |
| `category` | **Y** | `categories.jsonl`에 등록된 카테고리만 허용 (미등록 시 행 건너뜀) |
| `amount` | **Y** | `1` 이상의 양수 정수 (`0`·음수·소수·문자열 시 행 건너뜀) |
| `memo` | N | 자유 문자열 (앞뒤 공백 제거) |
| `tags` | N | 쉼표(`,`) 구분 문자열 → 중복 제거 후 `list[str]`로 저장 |

---

## 7. 테스트 실행 및 대화형 메뉴 실행
```bash
# 전체 단위 테스트 실행 (9개 테스트)
python -m unittest discover -s tests -v

# 번호 선택형 대화형 콘솔 메뉴 실행
python -m budget_app
```
