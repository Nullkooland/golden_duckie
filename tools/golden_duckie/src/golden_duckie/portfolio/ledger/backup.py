"""Ledger backup operations."""

import shutil
from pathlib import Path

from golden_duckie.core.views import build_view
from golden_duckie.portfolio.models import LedgerBackup
from golden_duckie.portfolio.presenters import ledger as presenter
from golden_duckie.portfolio.presenters.responses import LedgerBackupView

from .codec import _now
from .store import (
    _get_root,
    _ledger_lock,
    _manifest_path,
    _reconciliations_path,
    _snapshots_path,
    _transactions_path,
)


def backup_files(
    out_dir: Path,
    ledger_dir: Path | None = None,
) -> LedgerBackupView:
    """Copy ledger parquet + manifest files into a timestamped backup folder."""
    root = _get_root(ledger_dir)
    timestamp = _now().strftime("%Y%m%dT%H%M%SZ")
    dest = out_dir.expanduser() / timestamp
    with _ledger_lock(root):
        dest.mkdir(parents=True, exist_ok=False)
        copied: list[Path] = []
        for path in (
            _manifest_path(root),
            _transactions_path(root),
            _snapshots_path(root),
            _reconciliations_path(root),
        ):
            if path.exists():
                shutil.copy2(path, dest / path.name)
                copied.append(Path(path.name))
    result = LedgerBackup(
        ok=True,
        path=dest,
        files=copied,
    )
    return build_view(
        LedgerBackupView,
        result,
        markdown=presenter.render_ledger_backup(result),
    )
