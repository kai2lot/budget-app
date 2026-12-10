"""명령줄 인터페이스 (CLI) 계층."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Callable, Sequence

from budget_app.decorators import configure_logging, handle_cli_errors
from budget_app.formatter import format_table, format_transactions
from budget_app.models import AppError
from budget_app.service import BudgetService
from budget_app.validators import (
    validate_amount,
    validate_category_name,
    validate_date,
    validate_day,
    validate_registered_category,
    validate_tx_type,
)


class FriendlyArgumentParser(argparse.ArgumentParser):
    """argparse 오류를 스택트레이스 대신 [오류]/[힌트] 예외로 변환하는 파서."""

    def error(self, message: str) -> None:  # type: ignore[override]
        raise AppError(
            f"명령어 인자가 올바르지 않습니다: {message}",
            f"'{self.prog} --help'로 올바른 사용법을 확인하세요.",
        )


def _prompt_until_valid(
    prompt: str,
    validator: Callable[[str], object],
    input_fn: Callable[[str], str] = input,
):
    """대화형 입력 시 검증 실패하면 원인/힌트를 출력하고 재입력을 받는다."""
    while True:
        raw = input_fn(prompt)
        try:
            return validator(raw)
        except AppError as err:
            print(f"[오류] {err.message}")
            if err.hint:
                print(f"[힌트] {err.hint}")


def build_parser() -> FriendlyArgumentParser:
    parser = FriendlyArgumentParser(
        prog="python -m budget_app",
        description="나만의 용돈 기입장 콘솔 프로그램 (JSONL 스트리밍 기반)",
    )
    parser.add_argument(
        "--data-dir",
        default="./data",
        help="데이터 저장 폴더 경로 (기본값: ./data)",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="실행 로그 및 소요 시간(데코레이터) 출력 활성화",
    )

    subparsers = parser.add_subparsers(dest="command", required=False)

    # 0. menu (대화형 콘솔 메뉴)
    subparsers.add_parser("menu", help="번호 선택형 대화형 콘솔 메뉴 실행 (명령어 생략 시 기본 실행)")

    # 1. add (대화형 기본)
    subparsers.add_parser("add", help="대화형으로 새 거래 내역 추가")

    # 2. list
    p_list = subparsers.add_parser("list", help="최신순 거래 내역 조회 (스트리밍)")
    p_list.add_argument("--limit", type=int, default=20, help="최대 조회 건수 (기본값: 20)")

    # 3. search
    p_search = subparsers.add_parser("search", help="조건별 거래 내역 검색 (최신순 스트리밍)")
    p_search.add_argument("--from", dest="date_from", help="시작 날짜 (YYYY-MM-DD)")
    p_search.add_argument("--to", dest="date_to", help="종료 날짜 (YYYY-MM-DD)")
    p_search.add_argument("--category", help="카테고리 필터")
    p_search.add_argument("--type", dest="tx_type", help="거래 타입 (income/expense)")
    p_search.add_argument("--q", dest="keyword", help="메모 키워드 검색")
    p_search.add_argument("--tag", help="태그 검색")

    # 4. summary
    p_summary = subparsers.add_parser("summary", help="월별 수입/지출/잔액 및 카테고리 TOP N 요약")
    p_summary.add_argument("--month", required=True, help="대상 월 (YYYY-MM)")
    p_summary.add_argument("--top", type=int, default=5, help="카테고리 지출 TOP N (기본값: 5)")

    # 5. budget
    p_budget = subparsers.add_parser("budget", help="월별 예산 설정 및 조회")
    budget_sub = p_budget.add_subparsers(dest="budget_action", required=True)
    p_bset = budget_sub.add_parser("set", help="월별 예산 설정")
    p_bset.add_argument("--month", required=True, help="대상 월 (YYYY-MM)")
    p_bset.add_argument("--amount", required=True, help="예산 금액 (양수 정수)")
    p_bget = budget_sub.add_parser("get", help="특정 월 예산 조회")
    p_bget.add_argument("--month", required=True, help="대상 월 (YYYY-MM)")
    budget_sub.add_parser("list", help="전체 월별 예산 목록 조회")

    # 6. category
    p_cat = subparsers.add_parser("category", help="카테고리 추가/조회/삭제")
    cat_sub = p_cat.add_subparsers(dest="category_action", required=True)
    p_cadd = cat_sub.add_parser("add", help="카테고리 추가")
    p_cadd.add_argument("name", nargs="?", help="카테고리명 (생략 시 대화형 입력)")
    cat_sub.add_parser("list", help="카테고리 목록 조회")
    p_crem = cat_sub.add_parser("remove", help="카테고리 삭제 (사용 중이면 차단)")
    p_crem.add_argument("name", nargs="?", help="삭제할 카테고리명 (생략 시 대화형 입력)")

    # 7. update (옵션 방식 고정)
    p_upd = subparsers.add_parser("update", help="ID 기반 거래 내역 수정 (옵션 방식)")
    p_upd.add_argument("--id", dest="tx_id", required=True, help="수정할 거래 ID (예: TX-000001)")
    p_upd.add_argument("--date", help="새 날짜 (YYYY-MM-DD)")
    p_upd.add_argument("--type", dest="tx_type", help="새 타입 (income/expense)")
    p_upd.add_argument("--category", help="새 카테고리")
    p_upd.add_argument("--amount", help="새 금액 (양수 정수)")
    p_upd.add_argument("--memo", help="새 메모")
    p_upd.add_argument("--tags", dest="tags_raw", help="새 태그 (쉼표 구분)")

    # 8. delete
    p_del = subparsers.add_parser("delete", help="ID 기반 거래 내역 삭제")
    p_del.add_argument("--id", dest="tx_id", required=True, help="삭제할 거래 ID (예: TX-000001)")

    # 9. export / import
    p_exp = subparsers.add_parser("export", help="조건별 거래 내역 CSV 내보내기")
    p_exp.add_argument("--out", required=True, help="저장할 CSV 파일 경로")
    p_exp.add_argument("--month", help="대상 월 (YYYY-MM)")
    p_exp.add_argument("--from", dest="date_from", help="시작 날짜 (YYYY-MM-DD)")
    p_exp.add_argument("--to", dest="date_to", help="종료 날짜 (YYYY-MM-DD)")

    p_imp = subparsers.add_parser("import", help="CSV 파일에서 거래 내역 일괄 가져오기")
    p_imp.add_argument("--from", dest="src_csv", required=True, help="가져올 CSV 파일 경로")

    # 10. 보너스: backup / recurring
    subparsers.add_parser("backup", help="[보너스] 타임스탬프 데이터 백업 생성")

    p_rec = subparsers.add_parser("recurring", help="[보너스] 월 반복 내역 규칙 관리 및 자동 생성")
    rec_sub = p_rec.add_subparsers(dest="recurring_action", required=True)
    rec_sub.add_parser("add", help="대화형으로 반복 내역 규칙 등록")
    rec_sub.add_parser("list", help="등록된 반복 내역 규칙 목록")
    p_rgen = rec_sub.add_parser("generate", help="특정 월에 반복 내역 자동 생성")
    p_rgen.add_argument("--month", required=True, help="생성 대상 월 (YYYY-MM)")

    return parser


def _run_add_interactive(service: BudgetService, input_fn: Callable[[str], str] = input) -> int:
    categories = service.list_categories()
    print(f"[안내] 등록된 카테고리: {', '.join(categories)}")
    date_val = _prompt_until_valid("날짜(YYYY-MM-DD): ", validate_date, input_fn)
    type_val = _prompt_until_valid("타입(income/expense): ", validate_tx_type, input_fn)
    cat_val = _prompt_until_valid(
        "카테고리: ",
        lambda v: validate_registered_category(v, service.list_categories()),
        input_fn,
    )
    amount_val = _prompt_until_valid("금액(양수): ", validate_amount, input_fn)
    memo_val = input_fn("메모(선택): ")
    tags_val = input_fn("태그(쉼표로 구분, 없으면 엔터): ")

    tx = service.add_transaction(
        date=date_val,
        tx_type=type_val,
        category=cat_val,
        amount=amount_val,
        memo=memo_val,
        tags_raw=tags_val,
    )
    print(f"[저장 완료] id={tx.id}")
    return 0


def _run_recurring_add_interactive(service: BudgetService, input_fn: Callable[[str], str] = input) -> int:
    categories = service.list_categories()
    print(f"[안내] 등록된 카테고리: {', '.join(categories)}")
    day_val = _prompt_until_valid("매월 생성 일자(1~28): ", validate_day, input_fn)
    type_val = _prompt_until_valid("타입(income/expense): ", validate_tx_type, input_fn)
    cat_val = _prompt_until_valid(
        "카테고리: ",
        lambda v: validate_registered_category(v, service.list_categories()),
        input_fn,
    )
    amount_val = _prompt_until_valid("금액(양수): ", validate_amount, input_fn)
    memo_val = input_fn("메모(선택): ")
    tags_val = input_fn("태그(쉼표로 구분, 없으면 엔터): ")

    rule = service.add_recurring(
        day=day_val,
        tx_type=type_val,
        category=cat_val,
        amount=amount_val,
        memo=memo_val,
        tags_raw=tags_val,
    )
    print(f"[저장 완료] 반복 규칙 id={rule.id} (매월 {rule.day}일 {rule.type} {rule.category} {rule.amount:,}원)")
    return 0


def _print_summary(service: BudgetService, month: str, top: int = 5) -> None:
    s = service.get_monthly_summary(month=month, top=top)
    if s.count == 0:
        print(f"[{s.month}] 데이터 없음")
        if s.budget_amount is not None:
            print(f"설정 예산: {s.budget_amount:,}원 (사용률 0.0%)")
        return
    print(f"=== {s.month} 월별 요약 (총 {s.count}건) ===")
    print(f"총 수입: {s.total_income:,}원")
    print(f"총 지출: {s.total_expense:,}원")
    print(f"잔액: {s.balance:,}원")
    if s.budget_amount is not None and s.budget_usage_pct is not None:
        print(f"예산: {s.budget_amount:,}원 (사용률 {s.budget_usage_pct:.1f}%)")
        if s.budget_exceeded:
            over = s.total_expense - s.budget_amount
            print(f"[경고] 예산을 {over:,}원 초과했습니다!")
    else:
        print("예산: 미설정 ('budget set'으로 월 예산을 설정할 수 있습니다)")

    print(f"\n지출 TOP {top}")
    if not s.top_expenses:
        print("- 지출 내역 없음")
    else:
        for rank, (cat, amt) in enumerate(s.top_expenses, start=1):
            print(f"{rank}) {cat} {amt:,}원")


def _run_menu_loop(service: BudgetService, input_fn: Callable[[str], str] = input) -> int:
    """번호 선택으로 모든 기능을 사용할 수 있는 대화형 콘솔 메뉴."""
    menu_text = (
        "\n========================================\n"
        "   나만의 용돈 기입장 (Budget App)\n"
        "========================================\n"
        " 1. 거래 추가 (add)\n"
        " 2. 거래 목록 보기 (list)\n"
        " 3. 거래 검색 (search)\n"
        " 4. 월별 요약 & 예산 현황 (summary)\n"
        " 5. 월 예산 설정 (budget set)\n"
        " 6. 카테고리 관리 (list / add / remove)\n"
        " 7. 거래 수정 (update)\n"
        " 8. 거래 삭제 (delete)\n"
        " 9. CSV 가져오기 / 내보내기\n"
        "10. 데이터 백업 (backup)\n"
        " 0. 종료\n"
        "----------------------------------------"
    )
    while True:
        print(menu_text)
        choice = input_fn("메뉴 번호 선택: ").strip()
        try:
            if choice == "0":
                print("용돈 기입장을 종료합니다.")
                return 0
            if choice == "1":
                _run_add_interactive(service, input_fn=input_fn)
            elif choice == "2":
                raw_lim = input_fn("조회 개수 (엔터 시 20): ").strip()
                limit = int(raw_lim) if raw_lim else 20
                print(format_transactions(service.list_transactions(limit=limit)))
            elif choice == "3":
                d_from = input_fn("시작일 YYYY-MM-DD (없으면 엔터): ").strip() or None
                d_to = input_fn("종료일 YYYY-MM-DD (없으면 엔터): ").strip() or None
                cat = input_fn("카테고리 (없으면 엔터): ").strip() or None
                tx_type = input_fn("타입 income/expense (없으면 엔터): ").strip() or None
                kw = input_fn("메모 키워드 (없으면 엔터): ").strip() or None
                tag = input_fn("태그 (없으면 엔터): ").strip() or None
                print(
                    format_transactions(
                        service.search_transactions(
                            date_from=d_from,
                            date_to=d_to,
                            category=cat,
                            tx_type=tx_type,
                            keyword=kw,
                            tag=tag,
                        )
                    )
                )
            elif choice == "4":
                month = input_fn("대상 월 (YYYY-MM): ").strip()
                raw_top = input_fn("지출 TOP N (엔터 시 5): ").strip()
                top = int(raw_top) if raw_top else 5
                _print_summary(service, month=month, top=top)
            elif choice == "5":
                month = input_fn("대상 월 (YYYY-MM): ").strip()
                amount = input_fn("예산 금액(양수): ").strip()
                b = service.set_budget(month=month, amount=amount)
                print(f"[저장 완료] {b.month} 예산 {b.amount:,}원")
            elif choice == "6":
                sub = input_fn("작업 선택 (1:목록 / 2:추가 / 3:삭제): ").strip()
                if sub == "1":
                    for c in service.list_categories():
                        print(f"- {c}")
                elif sub == "2":
                    name = input_fn("추가할 카테고리명: ").strip()
                    print(f"[저장 완료] category={service.add_category(name)}")
                elif sub == "3":
                    name = input_fn("삭제할 카테고리명: ").strip()
                    print(f"[삭제 완료] category={service.remove_category(name)}")
                else:
                    print("[오류] 1, 2, 3 중 하나를 입력하세요.")
            elif choice == "7":
                tx_id = input_fn("수정할 거래 ID (예: TX-000001): ").strip()
                d_val = input_fn("새 날짜 YYYY-MM-DD (변경 안 함은 엔터): ").strip() or None
                t_val = input_fn("새 타입 income/expense (변경 안 함은 엔터): ").strip() or None
                c_val = input_fn("새 카테고리 (변경 안 함은 엔터): ").strip() or None
                a_val = input_fn("새 금액 (변경 안 함은 엔터): ").strip() or None
                m_val = input_fn("새 메모 (변경 안 함은 엔터): ").strip() or None
                tags_val = input_fn("새 태그 쉼표구분 (변경 안 함은 엔터): ").strip() or None
                tx = service.update_transaction(
                    tx_id,
                    date=d_val,
                    tx_type=t_val,
                    category=c_val,
                    amount=a_val,
                    memo=m_val,
                    tags_raw=tags_val,
                )
                print(f"[수정 완료] id={tx.id}")
                print(format_transactions([tx]))
            elif choice == "8":
                tx_id = input_fn("삭제할 거래 ID (예: TX-000001): ").strip()
                print(f"[삭제 완료] id={service.delete_transaction(tx_id)}")
            elif choice == "9":
                sub = input_fn("작업 선택 (1:가져오기 import / 2:내보내기 export): ").strip()
                if sub == "1":
                    src = input_fn("가져올 CSV 경로 (예: sample_import.csv): ").strip()
                    imp, skp, warns = service.import_csv(Path(src))
                    for w in warns:
                        print(f"[주의] {w}")
                    print(f"[완료] imported={imp}, skipped={skp}")
                elif sub == "2":
                    out = input_fn("저장할 CSV 경로 (예: export.csv): ").strip()
                    month = input_fn("대상 월 YYYY-MM (기간 지정 시 엔터): ").strip() or None
                    d_from = None
                    d_to = None
                    if not month:
                        d_from = input_fn("시작일 YYYY-MM-DD: ").strip() or None
                        d_to = input_fn("종료일 YYYY-MM-DD: ").strip() or None
                    cnt = service.export_csv(Path(out), month=month, date_from=d_from, date_to=d_to)
                    print(f"[완료] {out} ({cnt} records)")
                else:
                    print("[오류] 1 또는 2를 입력하세요.")
            elif choice == "10":
                print(f"[백업 완료] {service.backup()}")
            else:
                print("[오류] 0~10 사이의 메뉴 번호를 입력하세요.")
        except AppError as err:
            print(f"[오류] {err.message}")
            if err.hint:
                print(f"[힌트] {err.hint}")
        except ValueError:
            print("[오류] 숫자를 올바르게 입력하세요.")


@handle_cli_errors
def main(argv: Sequence[str] | None = None, input_fn: Callable[[str], str] = input) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        # --help 출력 시 정상 종료(0) 유지
        return int(exc.code) if isinstance(exc.code, int) else 0

    configure_logging(verbose=args.verbose)
    service = BudgetService(Path(args.data_dir))

    if args.command is None or args.command == "menu":
        return _run_menu_loop(service, input_fn=input_fn)

    if args.command == "add":
        return _run_add_interactive(service, input_fn=input_fn)

    if args.command == "list":
        txs = service.list_transactions(limit=args.limit)
        print(format_transactions(txs))
        return 0

    if args.command == "search":
        txs = service.search_transactions(
            date_from=args.date_from,
            date_to=args.date_to,
            category=args.category,
            tx_type=args.tx_type,
            keyword=args.keyword,
            tag=args.tag,
        )
        print(format_transactions(txs))
        return 0

    if args.command == "summary":
        _print_summary(service, month=args.month, top=args.top)
        return 0

    if args.command == "budget":
        if args.budget_action == "set":
            b = service.set_budget(month=args.month, amount=args.amount)
            print(f"[저장 완료] {b.month} 예산 {b.amount:,}원")
            return 0
        if args.budget_action == "get":
            b = service.get_budget(month=args.month)
            if b is None:
                print(f"[{args.month}] 설정된 예산이 없습니다.")
            else:
                print(f"{b.month} 예산: {b.amount:,}원")
            return 0
        if args.budget_action == "list":
            budgets = service.list_budgets()
            if not budgets:
                print("설정된 월별 예산이 없습니다.")
            else:
                print(format_table(["월", "예산"], [[b.month, f"{b.amount:,}원"] for b in budgets], right_align_cols={1}))
            return 0

    if args.command == "category":
        if args.category_action == "list":
            cats = service.list_categories()
            for c in cats:
                print(f"- {c}")
            return 0
        if args.category_action == "add":
            name = args.name if args.name is not None else _prompt_until_valid("카테고리명: ", validate_category_name, input_fn)
            added = service.add_category(name)
            print(f"[저장 완료] category={added}")
            return 0
        if args.category_action == "remove":
            name = args.name if args.name is not None else _prompt_until_valid("삭제할 카테고리명: ", validate_category_name, input_fn)
            removed = service.remove_category(name)
            print(f"[삭제 완료] category={removed}")
            return 0

    if args.command == "update":
        tx = service.update_transaction(
            tx_id=args.tx_id,
            date=args.date,
            tx_type=args.tx_type,
            category=args.category,
            amount=args.amount,
            memo=args.memo,
            tags_raw=args.tags_raw,
        )
        print(f"[수정 완료] id={tx.id}")
        print(format_transactions([tx]))
        return 0

    if args.command == "delete":
        deleted_id = service.delete_transaction(args.tx_id)
        print(f"[삭제 완료] id={deleted_id}")
        return 0

    if args.command == "export":
        out_path = Path(args.out)
        count = service.export_csv(
            out_path=out_path,
            month=args.month,
            date_from=args.date_from,
            date_to=args.date_to,
        )
        print(f"[완료] {out_path} ({count} records)")
        return 0

    if args.command == "import":
        imported, skipped, warnings = service.import_csv(Path(args.src_csv))
        for w in warnings:
            print(f"[주의] {w}", file=sys.stderr)
        print(f"[완료] imported={imported}, skipped={skipped}")
        return 0

    if args.command == "backup":
        dest = service.backup()
        print(f"[백업 완료] {dest}")
        return 0

    if args.command == "recurring":
        if args.recurring_action == "add":
            return _run_recurring_add_interactive(service, input_fn=input_fn)
        if args.recurring_action == "list":
            rules = service.list_recurring()
            if not rules:
                print("등록된 반복 내역 규칙이 없습니다.")
            else:
                rows = [
                    [r.id, f"매월 {r.day}일", r.type, r.category, f"{r.amount:,}원", r.memo]
                    for r in rules
                ]
                print(format_table(["ID", "주기", "타입", "카테고리", "금액", "메모"], rows, right_align_cols={4}))
            return 0
        if args.recurring_action == "generate":
            created, skipped = service.generate_recurring_for_month(args.month)
            print(f"[완료] {args.month} 반복 내역 생성: created={created}, skipped={skipped}")
            return 0

    return 0
