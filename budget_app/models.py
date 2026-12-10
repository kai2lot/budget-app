"""데이터 모델 및 커스텀 예외 정의."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


class AppError(Exception):
    """사용자에게 원인 + 해결 힌트로 안내할 애플리케이션 예외."""

    def __init__(self, message: str, hint: str = "") -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint


@dataclass(slots=True)
class Transaction:
    """단일 거래 내역 모델."""

    id: str
    type: str  # "income" | "expense"
    date: str  # "YYYY-MM-DD"
    amount: int  # 양수 정수
    category: str
    memo: str = ""
    tags: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "type": self.type,
            "date": self.date,
            "amount": self.amount,
            "category": self.category,
            "memo": self.memo,
            "tags": self.tags,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Transaction:
        raw_tags = data.get("tags", [])
        tags = [str(t).strip() for t in raw_tags if str(t).strip()] if isinstance(raw_tags, list) else []
        return cls(
            id=str(data["id"]),
            type=str(data["type"]),
            date=str(data["date"]),
            amount=int(data["amount"]),
            category=str(data["category"]),
            memo=str(data.get("memo", "")),
            tags=tags,
        )


@dataclass(slots=True)
class Budget:
    """월별 예산 모델."""

    month: str  # "YYYY-MM"
    amount: int  # 양수 정수

    def to_dict(self) -> dict[str, Any]:
        return {"month": self.month, "amount": self.amount}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Budget:
        return cls(month=str(data["month"]), amount=int(data["amount"]))


@dataclass(slots=True)
class RecurringRule:
    """반복 내역 규칙 모델 (보너스 기능)."""

    id: str
    day: int  # 매월 생성 일자 (1~28)
    type: str  # "income" | "expense"
    category: str
    amount: int
    memo: str = ""
    tags: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "day": self.day,
            "type": self.type,
            "category": self.category,
            "amount": self.amount,
            "memo": self.memo,
            "tags": self.tags,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RecurringRule:
        raw_tags = data.get("tags", [])
        tags = [str(t).strip() for t in raw_tags if str(t).strip()] if isinstance(raw_tags, list) else []
        return cls(
            id=str(data["id"]),
            day=int(data["day"]),
            type=str(data["type"]),
            category=str(data["category"]),
            amount=int(data["amount"]),
            memo=str(data.get("memo", "")),
            tags=tags,
        )
