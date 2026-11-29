"""write_results is one transaction: one commit on success, rollback and no commit on error."""

from __future__ import annotations

import pytest

from src.eval_run.dto.eval_dto import LocationResult, QuestionOutcome, Resolution
from src.persistance import eval_repo
from src.vo.catalog_vo import STATUS_COMPLETED, STATUS_FAILURE, STATUS_SKIPPED, STATUS_SUCCESS


class FakeCursor:
    def __init__(self, conn: FakeConn) -> None:
        self.conn = conn
        self._rows: list = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=None):
        self.conn.statements.append(sql)
        if self.conn.fail_on and self.conn.fail_on in sql and self.conn.fail_after_n():
            raise RuntimeError("insert failed")
        sql_l = " ".join(sql.split()).lower()
        if "from eval_record" in sql_l:
            self._rows = [("recall@5", 5), ("mrr", 4)]
        elif "from status" in sql_l:
            self._rows = [(7,)]
        else:
            self.conn.next_id += 1
            self._rows = [(self.conn.next_id,)]

    def fetchall(self):
        return self._rows

    def fetchone(self):
        return self._rows[0] if self._rows else None


class FakeConn:
    def __init__(self, fail_on: str | None = None, fail_at: int = 1) -> None:
        self.statements: list[str] = []
        self.commits = 0
        self.rollbacks = 0
        self.next_id = 100
        self.fail_on = fail_on
        self._fail_at = fail_at
        self._seen = 0

    def fail_after_n(self) -> bool:
        self._seen += 1
        return self._seen >= self._fail_at

    def cursor(self):
        return FakeCursor(self)

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1


def _outcomes() -> list[QuestionOutcome]:
    res = Resolution(True, [LocationResult("d", 1, True, "quote", True, 1)], matched_rank=1)
    return [
        QuestionOutcome("q1", "single_fact", STATUS_SUCCESS, res, {"recall@5": 1.0, "mrr": 1.0}),
        QuestionOutcome("q2", "unanswerable", STATUS_SKIPPED),
    ]


def test_success_commits_exactly_once():
    conn = FakeConn()
    status = eval_repo.write_results(
        conn, 1, _outcomes(), {"q1": 1, "q2": 2}, doc_count=2, chunk_count=9, created_by="t"
    )
    assert status == STATUS_COMPLETED
    assert conn.commits == 1 and conn.rollbacks == 0
    inserts = [s for s in conn.statements if "INSERT INTO eval_run_question_metric" in s]
    assert len(inserts) == 2  # two metrics for q1, none for the skipped question


def test_failed_question_makes_run_failure():
    outcomes = _outcomes() + [QuestionOutcome("q3", "single_fact", STATUS_FAILURE, error="boom")]
    conn = FakeConn()
    status = eval_repo.write_results(
        conn, 1, outcomes, {"q1": 1, "q2": 2, "q3": 3}, doc_count=1, chunk_count=1, created_by="t"
    )
    assert status == STATUS_FAILURE and conn.commits == 1


def test_error_midway_rolls_back_and_never_commits():
    conn = FakeConn(fail_on="INSERT INTO eval_run_question_metric", fail_at=2)
    with pytest.raises(RuntimeError):
        eval_repo.write_results(
            conn, 1, _outcomes(), {"q1": 1, "q2": 2}, doc_count=1, chunk_count=1, created_by="t"
        )
    assert conn.commits == 0 and conn.rollbacks == 1


def test_unknown_metric_name_is_rejected():
    bad = [QuestionOutcome("q1", "single_fact", STATUS_SUCCESS, Resolution(True), {"nope": 1.0})]
    conn = FakeConn()
    with pytest.raises(ValueError):
        eval_repo.write_results(conn, 1, bad, {"q1": 1}, doc_count=1, chunk_count=1, created_by="t")
    assert conn.commits == 0 and conn.rollbacks == 1


def test_match_path_labels():
    one = Resolution(True, [LocationResult("d", 1, True, "quote")])
    mixed = Resolution(True, [LocationResult("d", 1, True, "quote"), LocationResult("d", 2, True, "page_fallback")])
    none = Resolution(False, [LocationResult("d", 1, False)])
    assert eval_repo.match_path(one) == "quote"
    assert eval_repo.match_path(mixed) == "mixed"
    assert eval_repo.match_path(none) is None


def test_preflight_reads_only_active_documents_and_chunks():
    """Deactivated documents must not count toward pre-flight (decisions.md 2026-11-29)."""

    class Cursor:
        def __init__(self, log):
            self.log = log

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def execute(self, sql, params=None):
            self.log.append(" ".join(sql.split()))

        def fetchone(self):
            return (1,)

        def fetchall(self):
            return []

    class Conn:
        def __init__(self):
            self.log: list[str] = []

        def cursor(self):
            return Cursor(self.log)

    conn = Conn()
    eval_repo.preflight_snapshot(conn, 1)
    reads = [s for s in conn.log if "FROM document" in s]
    assert len(reads) == 5
    assert all("active" in s for s in reads)
