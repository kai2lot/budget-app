# 나만의 용돈 기입장 (`budget_app`)

**Python 3.10+ 표준 라이브러리만**으로 구현한 파일 기반 콘솔 가계부 프로그램입니다.  
제너레이터(`yield`) 스트리밍 처리, 데코레이터(예외 처리·로그·시간 측정) 분리, 타입 힌트, 원자적 파일 교체(`os.replace`), 4계층 모듈화(모델/저장소/서비스/CLI)를 적용했습니다.

---

## 1. 실행 환경 및 실행 방법
- **요구 환경**: Python 3.10 이상 (외부 패키지 설치 불필요 — 표준 라이브러리 전용)
- **기본 실행 형식**:
  ```bash
  # 번호 선택형 대화형 콘솔 메뉴 실행 (명령어 생략 가능)
  python -m budget_app
  python -m budget_app menu

  # 개별 서브커맨드 직접 실행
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

## 2. 아키텍처 및 모듈 분리
```text
2-1/
├── budget_app/
│   ├── __main__.py     # python -m budget_app 진입점
│   ├── models.py       # dataclass 모델(Transaction, Budget, RecurringRule) & AppError
│   ├── validators.py   # 날짜/월/타입/금액/카테고리/태그 입력 검증
│   ├── decorators.py   # @handle_cli_errors, @log_execution, @measure_time
│   ├── repository.py   # JSONL 영구 저장소(yield 스트리밍, 원자적 교체, 백업)
│   ├── service.py      # BudgetService 핵심 비즈니스 로직
│   ├── formatter.py    # 한글/영문 폭 맞춤 콘솔 테이블 포맷터
│   └── cli.py          # argparse 기반 CLI 및 대화형 입력 처리
├── tests/
│   └── test_budget_app.py  # 전체 기능 및 예외 처리 unittest 스위트
├── sample_import.csv   # import 테스트용 UTF-8 샘플 CSV
└── README.md
```

---

## 3. 데이터 저장 위치 및 정책
- **기본 저장 위치**: `./data` (`--data-dir` 옵션으로 자유 변경 가능)
- **저장 포맷**: **JSONL (JSON Lines, UTF-8)** — 4개 파일로 분리 영구 저장
  1. `transactions.jsonl` — 거래 내역
  2. `categories.jsonl` — 카테고리 목록 *(최초 실행 시 기본 카테고리 `food`, `transport`, `rent`, `salary`, `etc` 자동 생성 — 안 A 채택)*
  3. `budgets.jsonl` — 월별 예산
  4. `recurring.jsonl` — 월 반복 내역 규칙 *(보너스)*
- **저장 원자성 (보너스)**: `update` / `delete` / `budget` / `category` 저장 시 임시 파일에 기록 + `fsync` 후 `os.replace()`로 원자적 교체하여 파일 손상을 방지합니다.
- **스트리밍 처리**: `TransactionRepository.stream_all()` 제너레이터(`yield`)로 파일을 한 줄씩 읽어 `list`(`heapq.nlargest`)와 `search`/`summary`를 메모리 효율적으로 처리합니다.

---

## 4. 주요 명령어 사용 예시

### ① 거래 추가 (`add` — 대화형)
```bash
python -m budget_app add
```
- 날짜(`YYYY-MM-DD`), 타입(`income`/`expense`), 등록된 카테고리, 양수 금액, 메모(선택), 태그(쉼표 구분, 선택)를 순차 입력받아 저장하고 생성된 `id`를 출력합니다.

### ② 거래 목록 (`list` — 최신순 스트리밍)
```bash
python -m budget_app list --limit 10
```

### ③ 거래 검색 (`search` — 최신순 스트리밍)
```bash
python -m budget_app search --from 2026-12-01 --to 2026-12-31 --category food --type expense --q 점심 --tag meal
```

### ④ 예산 설정/조회 (`budget`) & 월별 요약 (`summary`)
```bash
python -m budget_app budget set --month 2026-12 --amount 500000
python -m budget_app budget list
python -m budget_app summary --month 2026-12 --top 3
```
- 예산이 설정된 달은 **사용률(%)**과 **예산 초과 시 `[경고]` 문구**를 함께 출력합니다.

### ⑤ 카테고리 관리 (`category`)
```bash
python -m budget_app category list
python -m budget_app category add cafe
python -m budget_app category remove cafe
```
- 거래 내역에서 사용 중인 카테고리는 삭제가 차단되며 안내 힌트를 출력합니다.

### ⑥ 거래 수정 (`update` — 옵션 방식 고정) & 삭제 (`delete`)
> **설계 정책**: `update`는 자동화·재현성이 뛰어난 **옵션 방식(안 A)**으로 고정 구현했습니다.
```bash
python -m budget_app update --id TX-000001 --amount 18000 --memo 점심수정 --tags meal,office
python -m budget_app delete --id TX-000001
```

### ⑦ CSV 가져오기 / 내보내기 (`import` / `export`)
```bash
python -m budget_app import --from sample_import.csv
python -m budget_app export --out export_2026_12.csv --month 2026-12
python -m budget_app export --out export_range.csv --from 2026-12-01 --to 2026-12-31
```

### ⑧ 보너스 기능 (`backup`, `recurring`)
```bash
python -m budget_app backup
python -m budget_app recurring add
python -m budget_app recurring list
python -m budget_app recurring generate --month 2026-12
```

---

## 5. Import / Export CSV 스키마 (UTF-8, 헤더 포함)
| column | required | 설명 |
| :--- | :---: | :--- |
| `date` | **Y** | `YYYY-MM-DD` |
| `type` | **Y** | `income` 또는 `expense` |
| `category` | **Y** | 등록된 카테고리명 |
| `amount` | **Y** | 양수 정수 |
| `memo` | N | 문자열 |
| `tags` | N | 쉼표(`,`) 구분 문자열 |

---

## 6. 테스트 실행 및 대화형 메뉴 실행
```bash
# 전체 단위 테스트 실행 (9개 테스트)
python -m unittest discover -s tests -v

# 번호 선택형 대화형 콘솔 메뉴 실행
python -m budget_app
```
