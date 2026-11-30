"""Bounded profile requests shared by manual timing probes and current-universe collection."""

import threading
import time
from collections.abc import Callable, Sequence
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait


class _ProfileSkipped(Exception):
    """A peer failed before this request started."""


def run_profiles[T](
    codes: Sequence[str],
    load: Callable[[str], T],
    *,
    workers: int,
    before_start: Callable[[], None] | None = None,
) -> tuple[T, ...]:
    """Keep at most workers tasks pending; propagate errors after in-flight work drains."""
    if type(workers) is not int or workers not in (2, 4):
        raise ValueError("invalid_profile_workers")
    stopped = threading.Event()
    gate = threading.Lock()
    next_start = 0.0

    def request(code: str) -> T:
        nonlocal next_start
        completed = False
        try:
            with gate:
                if stopped.wait(max(0.0, next_start - time.monotonic())):
                    raise _ProfileSkipped
                if before_start is not None:
                    before_start()
                if stopped.is_set():
                    raise _ProfileSkipped
                next_start = time.monotonic() + 1 / workers
            result = load(code)
            completed = True
            return result
        finally:
            if not completed:
                stopped.set()

    results: dict[int, T] = {}
    skipped: set[int] = set()
    with ThreadPoolExecutor(max_workers=workers) as executor:
        pending: dict[Future[T], int] = {}
        cursor = 0
        try:
            while cursor < len(codes) or pending:
                while cursor < len(codes) and len(pending) < workers and not stopped.is_set():
                    pending[executor.submit(request, codes[cursor])] = cursor
                    cursor += 1
                if not pending:
                    break
                done, _ = wait(pending, return_when=FIRST_COMPLETED)
                for future in done:
                    index = pending.pop(future)
                    try:
                        results[index] = future.result()
                    except _ProfileSkipped:
                        skipped.add(index)
        finally:
            stopped.set()
            for future in pending:
                future.cancel()
    if skipped or len(results) != len(codes):
        raise RuntimeError("incomplete_profile_work")
    return tuple(results[index] for index in range(len(codes)))
