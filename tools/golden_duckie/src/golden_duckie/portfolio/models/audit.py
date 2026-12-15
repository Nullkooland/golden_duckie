"""Generated model submodule."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class AuditFinding:
    finding_code: str
    line: int
    message: str


@dataclass(frozen=True)
class DocumentAudit:
    ok: bool
    checks_passed: bool
    warnings: list[AuditFinding]
    num_tables_checked: int
    not_covered: list[str]
