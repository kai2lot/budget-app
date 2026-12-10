"""공통 관심사(예외 처리, 실행 로그, 실행 시간 측정) 데코레이터."""

from __future__ import annotations

import functools
import logging
import sys
import time
from typing import Any, Callable, TypeVar

from budget_app.models import AppError

F = TypeVar("F", bound=Callable[..., Any])

logger = logging.getLogger("budget_app")


def configure_logging(verbose: bool = False) -> None:
    """애플리케이션 로거를 초기화한다."""
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stderr)
        formatter = logging.Formatter("[LOG %(asctime)s] %(message)s", datefmt="%H:%M:%S")
        handler.setFormatter(formatter)
        logger.addHandler(handler)
    logger.setLevel(logging.INFO if verbose else logging.WARNING)


def log_execution(func: F) -> F:
    """함수 호출 및 종료를 기록하는 데코레이터."""

    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        logger.info("실행 시작: %s", func.__name__)
        result = func(*args, **kwargs)
        logger.info("실행 완료: %s", func.__name__)
        return result

    return wrapper  # type: ignore[return-value]


def measure_time(func: F) -> F:
    """실행 소요 시간을 측정해 로거에 기록하는 데코레이터."""

    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        start = time.perf_counter()
        try:
            return func(*args, **kwargs)
        finally:
            elapsed_ms = (time.perf_counter() - start) * 1000
            logger.info("소요 시간(%s): %.2f ms", func.__name__, elapsed_ms)

    return wrapper  # type: ignore[return-value]


def handle_cli_errors(func: Callable[..., int]) -> Callable[..., int]:
    """CLI 실행 중 발생하는 예외를 스택트레이스 없이 [오류]/[힌트] 형식으로 출력한다."""

    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> int:
        try:
            return func(*args, **kwargs)
        except AppError as err:
            print(f"[오류] {err.message}", file=sys.stderr)
            if err.hint:
                print(f"[힌트] {err.hint}", file=sys.stderr)
            return 1
        except KeyboardInterrupt:
            print("\n[안내] 사용자에 의해 작업이 취소되었습니다.", file=sys.stderr)
            return 130
        except OSError as err:
            print(f"[오류] 파일 입출력 중 문제가 발생했습니다: {err.strerror or err}", file=sys.stderr)
            print("[힌트] 파일 경로, 쓰기 권한, 디스크 공간을 확인하세요.", file=sys.stderr)
            return 1
        except Exception as err:  # noqa: BLE001
            print(f"[오류] 예기치 않은 문제가 발생했습니다: {err}", file=sys.stderr)
            print("[힌트] 입력값과 데이터 파일 형식을 확인하거나 --help 옵션을 참고하세요.", file=sys.stderr)
            return 1

    return wrapper
