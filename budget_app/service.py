"""비즈니스 로직 계층 (BudgetService)."""

from __future__ import annotations

import csv
import heapq
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

from budget_app.decorators import log_execution, measure_time
from budget_app.models import AppError, Budget, RecurringRule, Transaction
from budget_app.repository import (
    BudgetStore,
    CategoryStore,
    RecurringStore,
    TransactionRepository,
    create_backup,
)
from budget_app.validators import (
    parse_tags,
    validate_amount,
    validate_category_name,
    validate_date,
    validate_day,
    validate_month,
    validate_registered_category,
    validate_tx_type,
)

CSV_COLUMNS: tuple[str, ...] = ("date", "type", "category", "amount", "memo", "tags")


@dataclass(slots=True)
class MonthlySummary:
    """월별 요약 리포트 결과 모델."""

    month: str
    count: int
    total_income: int
    total_expense: int
    balance: int
    top_expenses: list[tuple[str, int]]
    budget_amount: int | None
    budget_usage_pct: float | None
    budget_exceeded: bool


def _sort_key(tx: Transaction) -> tuple[str, str]:
    """최신순(날짜 내림차순, 동일 날짜는 ID 내림차순) 정렬 키."""
    return (tx.date, tx.id)


class BudgetService:
    """가계부 핵심 유스케이스를 제공하는 서비스 클래스."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir
        self.tx_repo = TransactionRepository(data_dir)
        self.cat_store = CategoryStore(data_dir)
        self.budget_store = BudgetStore(data_dir)
        self.recurring_store = RecurringStore(data_dir)

    # ------------------------------------------------------------------
    # 1. 거래 추가 (add)
    # ------------------------------------------------------------------
    @log_execution
    @measure_time
    def add_transaction(
        self,
        *,
        date: str,
        tx_type: str,
        category: str,
        amount: str | int,
        memo: str = "",
        tags_raw: str = "",
    ) -> Transaction:
        valid_date = validate_date(date)
        valid_type = validate_tx_type(tx_type)
        valid_cat = validate_registered_category(category, self.cat_store.list_all())
        valid_amount = validate_amount(amount)
        tags = parse_tags(tags_raw)

        tx = Transaction(
            id=self.tx_repo.next_id(),
            type=valid_type,
            date=valid_date,
            amount=valid_amount,
            category=valid_cat,
            memo=memo.strip(),
            tags=tags,
        )
        self.tx_repo.append(tx)
        return tx

    # ------------------------------------------------------------------
    # 2. 거래 목록 (list - 제너레이터 스트리밍 + heapq.nlargest)
    # ------------------------------------------------------------------
    @log_execution
    @measure_time
    def list_transactions(self, limit: int = 20) -> list[Transaction]:
        if limit <= 0:
            raise AppError(
                f"조회 개수(--limit)는 1 이상이어야 합니다: {limit}",
                "예: python -m budget_app list --limit 10",
            )
        return heapq.nlargest(limit, self.tx_repo.stream_all(), key=_sort_key)

    # ------------------------------------------------------------------
    # 3. 거래 검색 (search - 제너레이터 스트리밍 필터 파이프라인)
    # ------------------------------------------------------------------
    def stream_filtered(
        self,
        *,
        date_from: str | None = None,
        date_to: str | None = None,
        month: str | None = None,
        category: str | None = None,
        tx_type: str | None = None,
        keyword: str | None = None,
        tag: str | None = None,
    ) -> Iterator[Transaction]:
        valid_from = validate_date(date_from) if date_from else None
        valid_to = validate_date(date_to) if date_to else None
        if valid_from and valid_to and valid_from > valid_to:
            raise AppError(
                f"시작일({valid_from})이 종료일({valid_to})보다 늦습니다.",
                "--from 날짜는 --to 날짜보다 이전이거나 같아야 합니다.",
            )
        valid_month = validate_month(month) if month else None
        valid_type = validate_tx_type(tx_type) if tx_type else None
        kw = keyword.strip().lower() if keyword else None
        tag_filter = tag.strip().lower() if tag else None

        for tx in self.tx_repo.stream_all():
            if valid_month and not tx.date.startswith(valid_month + "-"):
                continue
            if valid_from and tx.date < valid_from:
                continue
            if valid_to and tx.date > valid_to:
                continue
            if category and tx.category != category.strip():
                continue
            if valid_type and tx.type != valid_type:
                continue
            if kw and kw not in tx.memo.lower():
                continue
            if tag_filter and not any(t.lower() == tag_filter for t in tx.tags):
                continue
            yield tx

    @log_execution
    @measure_time
    def search_transactions(
        self,
        *,
        date_from: str | None = None,
        date_to: str | None = None,
        category: str | None = None,
        tx_type: str | None = None,
        keyword: str | None = None,
        tag: str | None = None,
    ) -> list[Transaction]:
        matched = list(
            self.stream_filtered(
                date_from=date_from,
                date_to=date_to,
                category=category,
                tx_type=tx_type,
                keyword=keyword,
                tag=tag,
            )
        )
        matched.sort(key=_sort_key, reverse=True)
        return matched

    # ------------------------------------------------------------------
    # 4. 월별 요약 (summary)
    # ------------------------------------------------------------------
    @log_execution
    @measure_time
    def get_monthly_summary(self, month: str, top: int = 5) -> MonthlySummary:
        valid_month = validate_month(month)
        if top <= 0:
            raise AppError(
                f"--top 값은 1 이상이어야 합니다: {top}",
                "예: python -m budget_app summary --month 2024-01 --top 3",
            )

        count = 0
        total_income = 0
        total_expense = 0
        expense_by_cat: dict[str, int] = defaultdict(int)

        for tx in self.stream_filtered(month=valid_month):
            count += 1
            if tx.type == "income":
                total_income += tx.amount
            else:
                total_expense += tx.amount
                expense_by_cat[tx.category] += tx.amount

        top_expenses = sorted(expense_by_cat.items(), key=lambda kv: (-kv[1], kv[0]))[:top]
        budget = self.budget_store.get(valid_month)
        budget_amount = budget.amount if budget else None
        usage_pct = (total_expense / budget_amount * 100.0) if budget_amount else None
        exceeded = bool(budget_amount is not None and total_expense > budget_amount)

        return MonthlySummary(
            month=valid_month,
            count=count,
            total_income=total_income,
            total_expense=total_expense,
            balance=total_income - total_expense,
            top_expenses=top_expenses,
            budget_amount=budget_amount,
            budget_usage_pct=usage_pct,
            budget_exceeded=exceeded,
        )

    # ------------------------------------------------------------------
    # 5. 예산 설정/조회 (budget)
    # ------------------------------------------------------------------
    @log_execution
    def set_budget(self, month: str, amount: str | int) -> Budget:
        valid_month = validate_month(month)
        valid_amount = validate_amount(amount)
        budget = Budget(month=valid_month, amount=valid_amount)
        self.budget_store.set(budget)
        return budget

    def get_budget(self, month: str) -> Budget | None:
        return self.budget_store.get(validate_month(month))

    def list_budgets(self) -> list[Budget]:
        return self.budget_store.list_all()

    # ------------------------------------------------------------------
    # 6. 카테고리 관리 (category)
    # ------------------------------------------------------------------
    def list_categories(self) -> list[str]:
        return self.cat_store.list_all()

    @log_execution
    def add_category(self, name: str) -> str:
        valid_name = validate_category_name(name)
        if not self.cat_store.add(valid_name):
            raise AppError(
                f"이미 존재하는 카테고리입니다: '{valid_name}'",
                "'python -m budget_app category list'로 현재 등록된 목록을 확인하세요.",
            )
        return valid_name

    @log_execution
    def remove_category(self, name: str) -> str:
        valid_name = validate_category_name(name)
        if valid_name not in self.cat_store.list_all():
            raise AppError(
                f"존재하지 않는 카테고리입니다: '{valid_name}'",
                "'python -m budget_app category list'로 등록된 카테고리명을 확인하세요.",
            )
        in_use_count = sum(1 for tx in self.tx_repo.stream_all() if tx.category == valid_name)
        if in_use_count > 0:
            raise AppError(
                f"카테고리 '{valid_name}'은(는) {in_use_count}건의 거래에서 사용 중이므로 삭제할 수 없습니다.",
                f"먼저 'python -m budget_app search --category {valid_name}'로 내역을 확인하고 update 또는 delete 후 다시 시도하세요.",
            )
        self.cat_store.remove(valid_name)
        return valid_name

    # ------------------------------------------------------------------
    # 7. 거래 수정 (update - 옵션 기반 고정)
    # ------------------------------------------------------------------
    @log_execution
    @measure_time
    def update_transaction(
        self,
        tx_id: str,
        *,
        date: str | None = None,
        tx_type: str | None = None,
        category: str | None = None,
        amount: str | int | None = None,
        memo: str | None = None,
        tags_raw: str | None = None,
    ) -> Transaction:
        existing = self.tx_repo.find_by_id(tx_id.strip())
        if existing is None:
            raise AppError(
                f"존재하지 않는 거래 ID입니다: '{tx_id}'",
                "'python -m budget_app list'로 정확한 거래 ID를 확인하세요.",
            )

        if all(v is None for v in (date, tx_type, category, amount, memo, tags_raw)):
            raise AppError(
                "수정할 필드가 하나도 지정되지 않았습니다.",
                "예: python -m budget_app update --id TX-000001 --amount 18000 --memo 점심수정",
            )

        updated = Transaction(
            id=existing.id,
            date=validate_date(date) if date is not None else existing.date,
            type=validate_tx_type(tx_type) if tx_type is not None else existing.type,
            category=(
                validate_registered_category(category, self.cat_store.list_all())
                if category is not None
                else existing.category
            ),
            amount=validate_amount(amount) if amount is not None else existing.amount,
            memo=memo.strip() if memo is not None else existing.memo,
            tags=parse_tags(tags_raw) if tags_raw is not None else existing.tags,
        )
        self.tx_repo.update(updated)
        return updated

    # ------------------------------------------------------------------
    # 8. 거래 삭제 (delete)
    # ------------------------------------------------------------------
    @log_execution
    @measure_time
    def delete_transaction(self, tx_id: str) -> str:
        target_id = tx_id.strip()
        if not self.tx_repo.delete(target_id):
            raise AppError(
                f"삭제할 거래 ID를 찾을 수 없습니다: '{target_id}'",
                "'python -m budget_app list'로 존재하는 ID인지 확인하세요.",
            )
        return target_id

    # ------------------------------------------------------------------
    # 9. CSV 내보내기 / 가져오기 (export / import)
    # ------------------------------------------------------------------
    @log_execution
    @measure_time
    def export_csv(
        self,
        out_path: Path,
        *,
        month: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
    ) -> int:
        if not month and not (date_from or date_to):
            raise AppError(
                "export 시 --month 또는 --from/--to 조건 중 하나 이상을 필수로 입력해야 합니다.",
                "예: python -m budget_app export --out export.csv --month 2024-01",
            )

        rows = list(self.stream_filtered(month=month, date_from=date_from, date_to=date_to))
        rows.sort(key=_sort_key, reverse=True)

        out_path.parent.mkdir(parents=True, exist_ok=True)
        with out_path.open("w", encoding="utf-8", newline="") as fp:
            writer = csv.writer(fp)
            writer.writerow(CSV_COLUMNS)
            for tx in rows:
                writer.writerow([
                    tx.date,
                    tx.type,
                    tx.category,
                    tx.amount,
                    tx.memo,
                    ",".join(tx.tags),
                ])
        return len(rows)

    @log_execution
    @measure_time
    def import_csv(self, src_path: Path) -> tuple[int, int, list[str]]:
        """UTF-8 CSV를 읽어 거래를 일괄 등록한다.

        부분성/롤백 정책:
        - 필수 헤더(date, type, category, amount) 누락 시 1건도 반영하지 않고 즉시 중단한다.
        - 헤더 통과 후 개별 행 검증 실패는 해당 행만 건너뛰는 부분 성공(Skip-and-Report) 정책을 적용하며,
          (imported, skipped, warnings) 튜플로 행 번호와 사유를 함께 반환한다.
        """
        if not src_path.exists():
            raise AppError(
                f"가져올 CSV 파일을 찾을 수 없습니다: '{src_path}'",
                "파일 경로와 확장자(.csv)를 확인하세요.",
            )

        imported = 0
        skipped = 0
        warnings: list[str] = []
        registered_cats = self.cat_store.list_all()

        with src_path.open("r", encoding="utf-8-sig", newline="") as fp:
            reader = csv.DictReader(fp)
            if not reader.fieldnames:
                raise AppError(
                    "CSV 파일이 비어 있거나 헤더가 없습니다.",
                    f"필수 헤더: {', '.join(CSV_COLUMNS)}",
                )
            required_headers = {"date", "type", "category", "amount"}
            missing = required_headers - set(reader.fieldnames)
            if missing:
                raise AppError(
                    f"CSV 필수 헤더가 누락되었습니다: {', '.join(sorted(missing))}",
                    f"지원 스키마: {', '.join(CSV_COLUMNS)}",
                )

            for row_idx, row in enumerate(reader, start=2):
                try:
                    valid_date = validate_date(row.get("date") or "")
                    valid_type = validate_tx_type(row.get("type") or "")
                    valid_cat = validate_registered_category(row.get("category") or "", registered_cats)
                    valid_amount = validate_amount(row.get("amount") or "")
                    memo = (row.get("memo") or "").strip()
                    tags = parse_tags(row.get("tags") or "")

                    tx = Transaction(
                        id=self.tx_repo.next_id(),
                        type=valid_type,
                        date=valid_date,
                        amount=valid_amount,
                        category=valid_cat,
                        memo=memo,
                        tags=tags,
                    )
                    self.tx_repo.append(tx)
                    imported += 1
                except AppError as err:
                    skipped += 1
                    warnings.append(f"{row_idx}행 건너뜀: {err.message}")

        return imported, skipped, warnings

    # ------------------------------------------------------------------
    # 10. 보너스: 백업 & 반복 내역
    # ------------------------------------------------------------------
    @log_execution
    def backup(self) -> Path:
        return create_backup(self.data_dir)

    @log_execution
    def add_recurring(
        self,
        *,
        day: str | int,
        tx_type: str,
        category: str,
        amount: str | int,
        memo: str = "",
        tags_raw: str = "",
    ) -> RecurringRule:
        rule = RecurringRule(
            id=self.recurring_store.next_id(),
            day=validate_day(day),
            type=validate_tx_type(tx_type),
            category=validate_registered_category(category, self.cat_store.list_all()),
            amount=validate_amount(amount),
            memo=memo.strip(),
            tags=parse_tags(tags_raw),
        )
        self.recurring_store.add(rule)
        return rule

    def list_recurring(self) -> list[RecurringRule]:
        return self.recurring_store.list_all()

    @log_execution
    def generate_recurring_for_month(self, month: str) -> tuple[int, int]:
        valid_month = validate_month(month)
        rules = self.recurring_store.list_all()
        if not rules:
            raise AppError(
                "등록된 반복 내역 규칙이 없습니다.",
                "'python -m budget_app recurring add'로 월급·월세 같은 반복 규칙을 먼저 등록하세요.",
            )

        existing_keys = {
            (tx.date, tx.type, tx.category, tx.amount, tx.memo)
            for tx in self.stream_filtered(month=valid_month)
        }
        created = 0
        skipped = 0
        for rule in rules:
            tx_date = f"{valid_month}-{rule.day:02d}"
            sig = (tx_date, rule.type, rule.category, rule.amount, rule.memo)
            if sig in existing_keys:
                skipped += 1
                continue
            tx = Transaction(
                id=self.tx_repo.next_id(),
                type=rule.type,
                date=tx_date,
                amount=rule.amount,
                category=rule.category,
                memo=rule.memo,
                tags=list(rule.tags),
            )
            self.tx_repo.append(tx)
            existing_keys.add(sig)
            created += 1
        return created, skipped
