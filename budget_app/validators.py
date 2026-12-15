"""입력값 검증 유틸리티.

모든 검증 함수에 입출력 타입 힌트(예: `str -> str`, `str | int -> int`)를 명시해
정적 타입 검사(mypy/IDE) 단계에서 잘못된 인자 전달을 조기 차단하고 계층 간 계약을 명확히 한다.
"""

from __future__ import annotations

from datetime import datetime
from typing import Iterable

from budget_app.models import AppError

VALID_TYPES: frozenset[str] = frozenset({"income", "expense"})


def validate_date(value: str) -> str:
    """YYYY-MM-DD 형식과 실제 달력 날짜 유효성을 검증한다."""
    text = value.strip()
    try:
        parsed = datetime.strptime(text, "%Y-%m-%d")
    except ValueError as exc:
        raise AppError(
            "날짜 형식이 올바르지 않습니다 (YYYY-MM-DD).",
            "예: 2024-01-15 형식으로 존재하는 날짜를 입력하세요.",
        ) from exc
    return parsed.strftime("%Y-%m-%d")


def validate_month(value: str) -> str:
    """YYYY-MM 형식의 월 문자열을 검증한다."""
    text = value.strip()
    try:
        parsed = datetime.strptime(text, "%Y-%m")
    except ValueError as exc:
        raise AppError(
            "월 형식이 올바르지 않습니다 (YYYY-MM).",
            "예: 2024-01 형식으로 입력하세요.",
        ) from exc
    return parsed.strftime("%Y-%m")


def validate_tx_type(value: str) -> str:
    """거래 타입(income/expense)을 검증한다."""
    text = value.strip().lower()
    if text not in VALID_TYPES:
        raise AppError(
            f"허용되지 않은 거래 타입입니다: '{value}'",
            "타입은 'income' 또는 'expense'만 입력할 수 있습니다.",
        )
    return text


def validate_amount(value: str | int) -> int:
    """금액이 양수 정수인지 검증한다."""
    try:
        amount = int(str(value).strip().replace(",", ""))
    except ValueError as exc:
        raise AppError(
            f"금액은 숫자로 입력해야 합니다: '{value}'",
            "예: 15000 (0보다 큰 정수를 입력하세요.)",
        ) from exc
    if amount <= 0:
        raise AppError(
            f"금액은 0보다 큰 양수여야 합니다: {amount}",
            "1 이상의 양수 정수를 입력하세요.",
        )
    return amount


def validate_category_name(value: str) -> str:
    """카테고리 이름 형식을 검증한다."""
    text = value.strip()
    if not text:
        raise AppError(
            "카테고리명이 비어 있습니다.",
            "예: food, transport, salary 등 공백이 아닌 이름을 입력하세요.",
        )
    if "," in text:
        raise AppError(
            "카테고리명에는 쉼표(,)를 포함할 수 없습니다.",
            "쉼표를 제외한 이름을 입력하세요.",
        )
    return text


def validate_registered_category(value: str, registered: Iterable[str]) -> str:
    """카테고리가 등록된 목록에 존재하는지 검증한다."""
    name = validate_category_name(value)
    reg_list = list(registered)
    if name not in reg_list:
        available = ", ".join(reg_list) if reg_list else "(없음)"
        raise AppError(
            f"등록되지 않은 카테고리입니다: '{name}'",
            f"사용 가능 목록: [{available}] / 새 카테고리는 'python -m budget_app category add'로 등록하세요.",
        )
    return name


def parse_tags(raw: str) -> list[str]:
    """쉼표로 구분된 태그 문자열을 중복 제거된 리스트로 파싱한다."""
    if not raw or not raw.strip():
        return []
    seen: set[str] = set()
    result: list[str] = []
    for part in raw.split(","):
        tag = part.strip()
        if tag and tag not in seen:
            seen.add(tag)
            result.append(tag)
    return result


def validate_day(value: str | int) -> int:
    """반복 내역 생성 일자(1~28)를 검증한다."""
    try:
        day = int(str(value).strip())
    except ValueError as exc:
        raise AppError("일자는 숫자로 입력해야 합니다.", "1부터 28 사이의 정수를 입력하세요.") from exc
    if not 1 <= day <= 28:
        raise AppError(
            f"반복 내역 일자는 1~28 사이여야 합니다: {day}",
            "모든 달에 안전하게 생성되도록 1~28 사이의 날짜를 입력하세요.",
        )
    return day
