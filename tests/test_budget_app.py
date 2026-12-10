"""budget_app 전체 기능 및 예외 처리 통합 테스트."""

from __future__ import annotations

import csv
import io
import tempfile
import types
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from budget_app.cli import main
from budget_app.service import BudgetService


class BudgetAppTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.tmp.name) / "data"
        self.service = BudgetService(self.data_dir)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _run_cli(self, args: list[str], inputs: list[str] | None = None) -> tuple[int, str, str]:
        it = iter(inputs or [])
        stdout_buf = io.StringIO()
        stderr_buf = io.StringIO()
        with redirect_stdout(stdout_buf), redirect_stderr(stderr_buf):
            code = main(["--data-dir", str(self.data_dir), *args], input_fn=lambda _prompt: next(it))
        return code, stdout_buf.getvalue(), stderr_buf.getvalue()

    def test_01_three_storage_files_and_default_categories(self) -> None:
        self.assertTrue((self.data_dir / "transactions.jsonl").exists())
        self.assertTrue((self.data_dir / "categories.jsonl").exists())
        self.assertTrue((self.data_dir / "budgets.jsonl").exists())
        self.assertIn("food", self.service.list_categories())

    def test_02_add_interactive_and_list_streaming(self) -> None:
        # 잘못된 날짜 입력 후 재입력 유도 검증 포함
        code, out, err = self._run_cli(
            ["add"],
            inputs=["2024-13-40", "2024-01-15", "expense", "food", "15000", "점심", "meal,lunch"],
        )
        self.assertEqual(code, 0, err)
        self.assertIn("[오류] 날짜 형식이 올바르지 않습니다", out)
        self.assertIn("[저장 완료] id=TX-000001", out)

        # 제너레이터 반환 확인
        gen = self.service.tx_repo.stream_all()
        self.assertIsInstance(gen, types.GeneratorType)

        code2, out2, _ = self._run_cli(["list", "--limit", "5"])
        self.assertEqual(code2, 0)
        self.assertIn("TX-000001", out2)
        self.assertIn("15,000원", out2)

    def test_03_search_filters_and_latest_order(self) -> None:
        self.service.add_transaction(date="2024-01-10", tx_type="expense", category="food", amount=10000, memo="김밥", tags_raw="meal")
        self.service.add_transaction(date="2024-01-20", tx_type="expense", category="food", amount=20000, memo="초밥", tags_raw="meal,dinner")
        self.service.add_transaction(date="2024-01-18", tx_type="income", category="salary", amount=3000000, memo="월급", tags_raw="work")

        code, out, _ = self._run_cli(
            ["search", "--from", "2024-01-01", "--to", "2024-01-31", "--category", "food", "--type", "expense", "--tag", "meal", "--q", "초밥"]
        )
        self.assertEqual(code, 0)
        self.assertIn("초밥", out)
        self.assertNotIn("김밥", out)

    def test_04_budget_and_summary_warning(self) -> None:
        self.service.add_transaction(date="2024-01-05", tx_type="income", category="salary", amount=3000000, memo="월급")
        self.service.add_transaction(date="2024-01-10", tx_type="expense", category="rent", amount=400000, memo="월세")
        self.service.add_transaction(date="2024-01-15", tx_type="expense", category="food", amount=200000, memo="식비")

        code_b, out_b, _ = self._run_cli(["budget", "set", "--month", "2024-01", "--amount", "500000"])
        self.assertEqual(code_b, 0)
        self.assertIn("500,000원", out_b)

        code_s, out_s, _ = self._run_cli(["summary", "--month", "2024-01", "--top", "2"])
        self.assertEqual(code_s, 0)
        self.assertIn("총 수입: 3,000,000원", out_s)
        self.assertIn("총 지출: 600,000원", out_s)
        self.assertIn("사용률 120.0%", out_s)
        self.assertIn("[경고] 예산을 100,000원 초과했습니다!", out_s)
        self.assertIn("1) rent 400,000원", out_s)

        # 데이터 없는 달 처리
        code_empty, out_empty, _ = self._run_cli(["summary", "--month", "2024-09"])
        self.assertEqual(code_empty, 0)
        self.assertIn("데이터 없음", out_empty)

    def test_05_category_add_remove_and_block_in_use(self) -> None:
        code_add, out_add, _ = self._run_cli(["category", "add", "cafe"])
        self.assertEqual(code_add, 0)
        self.assertIn("category=cafe", out_add)

        self.service.add_transaction(date="2024-02-01", tx_type="expense", category="cafe", amount=5500, memo="아메리카노")

        # 사용 중인 카테고리 삭제 차단 검증 (exit code != 0, 스택트레이스 없음)
        code_rem, _, err_rem = self._run_cli(["category", "remove", "cafe"])
        self.assertNotEqual(code_rem, 0)
        self.assertIn("사용 중이므로 삭제할 수 없습니다", err_rem)
        self.assertNotIn("Traceback", err_rem)

        # 미사용 카테고리 삭제 성공
        code_add2, _, _ = self._run_cli(["category", "add", "hobby"])
        self.assertEqual(code_add2, 0)
        code_rem2, out_rem2, _ = self._run_cli(["category", "remove", "hobby"])
        self.assertEqual(code_rem2, 0)
        self.assertIn("[삭제 완료] category=hobby", out_rem2)

    def test_06_update_and_delete_including_missing_id(self) -> None:
        tx = self.service.add_transaction(date="2024-03-01", tx_type="expense", category="food", amount=12000, memo="원래메모")

        code_u, out_u, _ = self._run_cli(["update", "--id", tx.id, "--amount", "18000", "--memo", "수정메모"])
        self.assertEqual(code_u, 0)
        self.assertIn("18,000원", out_u)
        self.assertIn("수정메모", out_u)

        # 없는 ID 수정 실패 (exit code != 0)
        code_missing, _, err_missing = self._run_cli(["update", "--id", "TX-999999", "--amount", "5000"])
        self.assertNotEqual(code_missing, 0)
        self.assertIn("존재하지 않는 거래 ID", err_missing)

        code_d, out_d, _ = self._run_cli(["delete", "--id", tx.id])
        self.assertEqual(code_d, 0)
        self.assertIn(f"[삭제 완료] id={tx.id}", out_d)

        code_d2, _, err_d2 = self._run_cli(["delete", "--id", tx.id])
        self.assertNotEqual(code_d2, 0)
        self.assertIn("찾을 수 없습니다", err_d2)

    def test_07_csv_export_and_import(self) -> None:
        self.service.add_transaction(date="2024-04-01", tx_type="expense", category="food", amount=11000, memo="국밥", tags_raw="meal")
        self.service.add_transaction(date="2024-04-02", tx_type="income", category="salary", amount=2500000, memo="월급", tags_raw="work")

        export_path = Path(self.tmp.name) / "out.csv"
        code_e, out_e, _ = self._run_cli(["export", "--out", str(export_path), "--month", "2024-04"])
        self.assertEqual(code_e, 0)
        self.assertIn("(2 records)", out_e)
        self.assertTrue(export_path.exists())

        with export_path.open("r", encoding="utf-8") as fp:
            rows = list(csv.DictReader(fp))
        self.assertEqual(len(rows), 2)
        self.assertEqual(list(rows[0].keys()), ["date", "type", "category", "amount", "memo", "tags"])

        # 새 데이터 폴더로 import 테스트
        data_dir2 = Path(self.tmp.name) / "data2"
        stdout_buf = io.StringIO()
        with redirect_stdout(stdout_buf):
            code_i = main(["--data-dir", str(data_dir2), "import", "--from", str(export_path)])
        self.assertEqual(code_i, 0)
        self.assertIn("imported=2, skipped=0", stdout_buf.getvalue())

        # 조건 없는 export 차단 검증
        code_bad_e, _, err_bad_e = self._run_cli(["export", "--out", str(export_path)])
        self.assertNotEqual(code_bad_e, 0)
        self.assertIn("필수로 입력", err_bad_e)

    def test_08_bonus_backup_and_recurring(self) -> None:
        self.service.add_transaction(date="2024-05-01", tx_type="expense", category="food", amount=9000, memo="라멘")
        code_bk, out_bk, _ = self._run_cli(["backup"])
        self.assertEqual(code_bk, 0)
        self.assertIn("[백업 완료]", out_bk)

        code_ra, out_ra, _ = self._run_cli(
            ["recurring", "add"],
            inputs=["25", "income", "salary", "3000000", "정기월급", "work"],
        )
        self.assertEqual(code_ra, 0)
        self.assertIn("RC-0001", out_ra)

        code_rg, out_rg, _ = self._run_cli(["recurring", "generate", "--month", "2024-06"])
        self.assertEqual(code_rg, 0)
        self.assertIn("created=1, skipped=0", out_rg)

        # 같은 월 재실행 시 중복 생성 방지 확인
        code_rg2, out_rg2, _ = self._run_cli(["recurring", "generate", "--month", "2024-06"])
        self.assertEqual(code_rg2, 0)
        self.assertIn("created=0, skipped=1", out_rg2)

    def test_09_interactive_menu_mode(self) -> None:
        self.service.add_transaction(date="2024-07-01", tx_type="expense", category="food", amount=13000, memo="메뉴테스트")
        # 메뉴 진입 -> 2(목록, 엔터) -> 6(카테고리) -> 1(목록) -> 0(종료)
        code, out, err = self._run_cli([], inputs=["2", "", "6", "1", "0"])
        self.assertEqual(code, 0, err)
        self.assertIn("나만의 용돈 기입장", out)
        self.assertIn("메뉴테스트", out)
        self.assertIn("- food", out)
        self.assertIn("종료합니다", out)


if __name__ == "__main__":
    unittest.main()
