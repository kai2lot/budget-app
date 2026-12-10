"""외부 라이브러리 없이 한글/영문 폭을 맞추는 콘솔 테이블 포맷터 (보너스 기능)."""

from __future__ import annotations

import unicodedata
from typing import Sequence

from budget_app.models import Transaction


def display_width(text: str) -> int:
    """터미널 기준 문자열 표시 폭을 계산한다 (한글/전각=2, 영문/숫자=1)."""
    width = 0
    for ch in text:
        width += 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
    return width


def pad_cell(text: str, target_width: int, align: str = "left") -> str:
    """표시 폭에 맞춰 공백 패딩을 추가한다."""
    pad = max(0, target_width - display_width(text))
    if align == "right":
        return (" " * pad) + text
    return text + (" " * pad)


def format_table(
    headers: Sequence[str],
    rows: Sequence[Sequence[str]],
    right_align_cols: set[int] | None = None,
) -> str:
    """정렬된 ASCII 테이블 문자열을 생성한다."""
    right_cols = right_align_cols or set()
    col_widths = [display_width(h) for h in headers]
    for row in rows:
        for idx, cell in enumerate(row):
            col_widths[idx] = max(col_widths[idx], display_width(cell))

    header_line = " | ".join(
        pad_cell(h, col_widths[i], "right" if i in right_cols else "left")
        for i, h in enumerate(headers)
    )
    sep_line = "-+-".join("-" * w for w in col_widths)
    body_lines = [
        " | ".join(
            pad_cell(cell, col_widths[i], "right" if i in right_cols else "left")
            for i, cell in enumerate(row)
        )
        for row in rows
    ]
    return "\n".join([header_line, sep_line, *body_lines])


def format_transactions(transactions: Sequence[Transaction]) -> str:
    """거래 내역 리스트를 가독성 높은 테이블로 포맷팅한다."""
    if not transactions:
        return "표시할 거래 내역이 없습니다."

    headers = ["ID", "날짜", "타입", "카테고리", "금액", "메모", "태그"]
    rows = [
        [
            tx.id,
            tx.date,
            tx.type,
            tx.category,
            f"{tx.amount:,}원",
            tx.memo,
            ",".join(tx.tags),
        ]
        for tx in transactions
    ]
    return format_table(headers, rows, right_align_cols={4})
