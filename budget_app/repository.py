"""JSONL 기반 영구 저장소 계층 (제너레이터 스트리밍 + 원자적 파일 교체 + 백업).

- 포맷 선택: 리스트(tags)·정수(amount)·특수문자 안전성과 O(1) append에 강한 JSONL 채택(외부 교환은 CSV).
- 대용량(10만 건+) 고려: stream_all()은 O(1)/O(K) 메모리로 조회·집계하며, 단일 파일 update/delete의
  O(N) 재작성 및 next_id/find_by_id 선형 스캔 한계는 월별 샤딩·인덱스·SQLite 전환으로 완화 가능.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Iterable, Iterator

from budget_app.models import AppError, Budget, RecurringRule, Transaction

DEFAULT_CATEGORIES: tuple[str, ...] = ("food", "transport", "rent", "salary", "etc")


def _atomic_write_jsonl(target: Path, records: Iterable[dict]) -> None:
    """임시 파일에 모두 기록한 뒤 os.replace로 원자적 교체를 수행한다."""
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fp:
            for rec in records:
                fp.write(json.dumps(rec, ensure_ascii=False) + "\n")
            fp.flush()
            os.fsync(fp.fileno())
        os.replace(tmp_path, target)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


def _stream_jsonl(path: Path) -> Iterator[dict]:
    """JSONL 파일을 한 줄씩 yield로 스트리밍한다 (대용량 파일 대응)."""
    if not path.exists():
        return
    with path.open("r", encoding="utf-8") as fp:
        for line_no, raw_line in enumerate(fp, start=1):
            line = raw_line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError as exc:
                raise AppError(
                    f"저장 파일({path.name}) {line_no}번째 줄이 손상되었습니다.",
                    "백업 파일로 복구하거나 손상된 줄을 확인하세요.",
                ) from exc


class TransactionRepository:
    """transactions.jsonl 저장소."""

    def __init__(self, data_dir: Path) -> None:
        self.path = data_dir / "transactions.jsonl"
        self._ensure_file()

    def _ensure_file(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self.path.touch()

    def stream_all(self) -> Iterator[Transaction]:
        """모든 거래 내역을 제너레이터로 한 건씩 스트리밍 반환한다."""
        for obj in _stream_jsonl(self.path):
            yield Transaction.from_dict(obj)

    def next_id(self) -> str:
        """현재 저장된 최대 번호를 기준으로 유일한 거래 ID(TX-000001)를 생성한다."""
        max_num = 0
        for tx in self.stream_all():
            if tx.id.startswith("TX-"):
                suffix = tx.id[3:]
                if suffix.isdigit():
                    max_num = max(max_num, int(suffix))
        return f"TX-{max_num + 1:06d}"

    def append(self, tx: Transaction) -> None:
        """단일 거래 내역을 파일 끝에 추가한다."""
        self._ensure_file()
        with self.path.open("a", encoding="utf-8", newline="\n") as fp:
            fp.write(json.dumps(tx.to_dict(), ensure_ascii=False) + "\n")

    def find_by_id(self, tx_id: str) -> Transaction | None:
        """스트리밍으로 특정 ID의 거래를 찾는다."""
        for tx in self.stream_all():
            if tx.id == tx_id:
                return tx
        return None

    def update(self, updated: Transaction) -> bool:
        """임시 파일에 스트리밍 재작성 후 원자적으로 교체하여 거래를 수정한다."""
        found = False
        records: list[dict] = []
        for tx in self.stream_all():
            if tx.id == updated.id:
                records.append(updated.to_dict())
                found = True
            else:
                records.append(tx.to_dict())
        if not found:
            return False
        _atomic_write_jsonl(self.path, records)
        return True

    def delete(self, tx_id: str) -> bool:
        """임시 파일에 스트리밍 재작성 후 원자적으로 교체하여 거래를 삭제한다."""
        found = False
        records: list[dict] = []
        for tx in self.stream_all():
            if tx.id == tx_id:
                found = True
            else:
                records.append(tx.to_dict())
        if not found:
            return False
        _atomic_write_jsonl(self.path, records)
        return True


class CategoryStore:
    """categories.jsonl 저장소 (최초 실행 시 기본 카테고리 자동 생성)."""

    def __init__(self, data_dir: Path) -> None:
        self.path = data_dir / "categories.jsonl"
        self._ensure_initialized()

    def _ensure_initialized(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists() or self.path.stat().st_size == 0:
            _atomic_write_jsonl(self.path, [{"name": c} for c in DEFAULT_CATEGORIES])

    def list_all(self) -> list[str]:
        return [str(obj["name"]) for obj in _stream_jsonl(self.path) if "name" in obj]

    def add(self, name: str) -> bool:
        existing = self.list_all()
        if name in existing:
            return False
        existing.append(name)
        _atomic_write_jsonl(self.path, [{"name": c} for c in existing])
        return True

    def remove(self, name: str) -> bool:
        existing = self.list_all()
        if name not in existing:
            return False
        remaining = [c for c in existing if c != name]
        _atomic_write_jsonl(self.path, [{"name": c} for c in remaining])
        return True


class BudgetStore:
    """budgets.jsonl 저장소."""

    def __init__(self, data_dir: Path) -> None:
        self.path = data_dir / "budgets.jsonl"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self.path.touch()

    def get(self, month: str) -> Budget | None:
        for obj in _stream_jsonl(self.path):
            b = Budget.from_dict(obj)
            if b.month == month:
                return b
        return None

    def list_all(self) -> list[Budget]:
        budgets = [Budget.from_dict(obj) for obj in _stream_jsonl(self.path)]
        return sorted(budgets, key=lambda b: b.month, reverse=True)

    def set(self, budget: Budget) -> None:
        items = [b for b in self.list_all() if b.month != budget.month]
        items.append(budget)
        items.sort(key=lambda b: b.month)
        _atomic_write_jsonl(self.path, [b.to_dict() for b in items])


class RecurringStore:
    """recurring.jsonl 저장소 (보너스: 반복 내역 규칙)."""

    def __init__(self, data_dir: Path) -> None:
        self.path = data_dir / "recurring.jsonl"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self.path.touch()

    def list_all(self) -> list[RecurringRule]:
        return [RecurringRule.from_dict(obj) for obj in _stream_jsonl(self.path)]

    def next_id(self) -> str:
        max_num = 0
        for rule in self.list_all():
            if rule.id.startswith("RC-") and rule.id[3:].isdigit():
                max_num = max(max_num, int(rule.id[3:]))
        return f"RC-{max_num + 1:04d}"

    def add(self, rule: RecurringRule) -> None:
        rules = self.list_all()
        rules.append(rule)
        _atomic_write_jsonl(self.path, [r.to_dict() for r in rules])


def create_backup(data_dir: Path) -> Path:
    """타임스탬프가 포함된 백업 폴더를 생성하고 모든 JSONL 데이터 파일을 복사한다."""
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_dir = data_dir / "backups" / f"backup_{ts}"
    backup_dir.mkdir(parents=True, exist_ok=True)
    for filename in ("transactions.jsonl", "categories.jsonl", "budgets.jsonl", "recurring.jsonl"):
        src = data_dir / filename
        if src.exists():
            shutil.copy2(src, backup_dir / filename)
    return backup_dir
