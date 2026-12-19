"""Log de execucao (ops.pipeline_runs) e resultados de testes (ops.dq_results)."""
import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

log = logging.getLogger("medallion")


def now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def new_run_id() -> str:
    return now().strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex[:6]


@dataclass
class CheckResult:
    layer: str
    check: str
    target: str
    severity: str  # "error" para o pipeline | "warn" so registra
    passed: bool
    failed_rows: int = 0
    details: str = ""

    def line(self) -> str:
        return f"[{self.layer}] {self.check} em {self.target}: {self.failed_rows} linha(s) - {self.details}"


class DataQualityError(Exception):
    def __init__(self, failures):
        self.failures = failures
        super().__init__("Falha de qualidade de dados:\n  " + "\n  ".join(f.line() for f in failures))


def raise_on_errors(results):
    failures = [r for r in results if not r.passed and r.severity == "error"]
    if failures:
        raise DataQualityError(failures)


class RunLogger:
    def __init__(self, con, run_id: str, source: str):
        self.con, self.run_id, self.source = con, run_id, source

    def start(self):
        self.con.execute(
            "insert into ops.pipeline_runs values (?, ?, null, 'running', ?, null)",
            [self.run_id, now(), self.source],
        )
        log.info("run %s iniciada (fonte=%s)", self.run_id, self.source)

    def record(self, results):
        for r in results:
            self.con.execute(
                "insert into ops.dq_results values (?,?,?,?,?,?,?,?,?)",
                [self.run_id, now(), r.layer, r.check, r.target, r.severity, r.passed, r.failed_rows, r.details],
            )
            if not r.passed:
                (log.error if r.severity == "error" else log.warning)("DQ FALHOU %s", r.line())
        ok = sum(r.passed for r in results)
        log.info("DQ: %d/%d testes passaram", ok, len(results))

    def finish(self, status: str, message: str = ""):
        self.con.execute(
            "update ops.pipeline_runs set finished_at=?, status=?, message=? where run_id=?",
            [now(), status, message[:2000], self.run_id],
        )
        log.info("run %s finalizada: %s", self.run_id, status)
