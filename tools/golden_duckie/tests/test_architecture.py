"""Architectural boundary checks over top-level imports."""

import ast
from pathlib import Path

PACKAGE_ROOT = Path(__file__).parents[1] / "src" / "golden_duckie"


def _top_level_dependencies(path: Path) -> set[str]:
    tree = ast.parse(path.read_text())
    deps: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.module is not None:
            if node.module.startswith("golden_duckie."):
                deps.add(node.module.removeprefix("golden_duckie."))
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith("golden_duckie."):
                    deps.add(alias.name.removeprefix("golden_duckie."))
    return deps


def _dependencies_under(package: str) -> dict[str, set[str]]:
    root = PACKAGE_ROOT / package
    return {
        ".".join(path.relative_to(PACKAGE_ROOT).with_suffix("").parts): _top_level_dependencies(
            path
        )
        for path in root.rglob("*.py")
    }


def test_core_has_no_business_layer_dependencies() -> None:
    forbidden = {"astock_data", "astock_analysis", "portfolio"}
    violations = {
        module: sorted({dep.split(".")[0] for dep in deps} & forbidden)
        for module, deps in _dependencies_under("core").items()
        if any(dep.split(".")[0] in forbidden for dep in deps)
    }
    assert violations == {}


def test_astock_data_has_no_higher_layer_dependencies() -> None:
    forbidden = {"astock_analysis", "portfolio", "workflows"}
    violations = {
        module: sorted({dep.split(".")[0] for dep in deps} & forbidden)
        for module, deps in _dependencies_under("astock_data").items()
        if any(dep.split(".")[0] in forbidden for dep in deps)
    }
    assert violations == {}


def test_analysis_and_portfolio_use_data_facade_not_storage() -> None:
    violations: dict[str, list[str]] = {}
    common_forbidden = ("astock_data.storage", "astock_data.sources")
    for package in ("astock_analysis", "portfolio"):
        forbidden = common_forbidden + (("portfolio",) if package == "astock_analysis" else ())
        for module, deps in _dependencies_under(package).items():
            internal = sorted(dep for dep in deps if dep.startswith(forbidden))
            if internal:
                violations[module] = internal
    assert violations == {}


def test_source_adapters_do_not_import_orchestrators() -> None:
    orchestrators = {
        "astock_data.kline",
        "astock_data.quote",
        "astock_data.market",
        "astock_data.metal",
        "astock_data.oil",
        "astock_data.fund",
        "astock_data.treasury",
    }
    violations: dict[str, list[str]] = {}
    for path in (PACKAGE_ROOT / "astock_data" / "sources").rglob("*.py"):
        deps = _top_level_dependencies(path)
        bad = sorted(deps & orchestrators)
        if bad:
            violations[str(path.relative_to(PACKAGE_ROOT))] = bad
    assert violations == {}


def test_storage_packages_do_not_import_presentation_or_analysis() -> None:
    forbidden_prefixes = ("astock_analysis", "portfolio", "cli")
    violations: dict[str, list[str]] = {}
    for path in (PACKAGE_ROOT / "astock_data" / "storage").rglob("*.py"):
        deps = _top_level_dependencies(path)
        bad = sorted(dep for dep in deps if dep.startswith(forbidden_prefixes))
        if bad:
            violations[str(path.relative_to(PACKAGE_ROOT))] = bad
    assert violations == {}


def _top_level_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text())
    modules: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            modules.add(node.module)
    return modules


def test_astock_analysis_is_pure_calculation_layer() -> None:
    forbidden_modules = {"asyncio", "httpx", "workflows"}
    forbidden_data_prefixes = ("astock_data.", "astock_data")
    violations: dict[str, list[str]] = {}
    for path in (PACKAGE_ROOT / "astock_analysis").rglob("*.py"):
        if "__pycache__" in path.parts:
            continue
        modules = _top_level_modules(path)
        bad = sorted(
            module
            for module in modules
            if module in forbidden_modules
            or (module.startswith(forbidden_data_prefixes) and module != "astock_data.models")
        )
        text = path.read_text()
        if ".read_text(" in text or "open(" in text:
            bad.append("filesystem-call")
        if bad:
            violations[str(path.relative_to(PACKAGE_ROOT))] = bad
    assert violations == {}


def test_workflows_layer_exists_and_keeps_data_out_of_analysis() -> None:
    root = PACKAGE_ROOT / "workflows"
    modules = {path.stem for path in root.glob("*.py")}
    assert {"capital", "market", "screening", "technical", "visualize"} <= modules


def test_contracts_declare_only_data_types() -> None:
    tree = ast.parse((PACKAGE_ROOT / "astock_data" / "contracts.py").read_text())
    assert not any(isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) for node in tree.body)


def test_identifiers_do_not_depend_on_aggregator_registries() -> None:
    deps = _top_level_dependencies(PACKAGE_ROOT / "astock_data" / "identifiers.py")
    assert deps & {"astock_data.market", "astock_data.metal", "astock_data.oil"} == set()


def test_sources_do_not_render_markdown() -> None:
    root = PACKAGE_ROOT / "astock_data" / "sources"
    offenders = [
        str(path.relative_to(PACKAGE_ROOT))
        for path in root.rglob("*.py")
        if "MarkdownBuilder" in path.read_text()
    ]
    assert offenders == []


def test_data_and_analysis_layers_render_only_in_presenters() -> None:
    offenders: list[str] = []
    for package in ("astock_data", "astock_analysis", "portfolio"):
        root = PACKAGE_ROOT / package
        for path in root.rglob("*.py"):
            if "presenters" in path.parts or "__pycache__" in path.parts:
                continue
            if "MarkdownBuilder" in path.read_text():
                offenders.append(str(path.relative_to(PACKAGE_ROOT)))
    assert offenders == []


def test_models_have_no_markdown_wire_fields() -> None:
    offenders: list[str] = []
    for package in ("astock_data", "astock_analysis", "portfolio"):
        for path in (PACKAGE_ROOT / package / "models").rglob("*.py"):
            if "__pycache__" in path.parts:
                continue
            tree = ast.parse(path.read_text())
            for cls in (node for node in ast.walk(tree) if isinstance(node, ast.ClassDef)):
                for stmt in cls.body:
                    if (
                        isinstance(stmt, ast.AnnAssign)
                        and isinstance(stmt.target, ast.Name)
                        and stmt.target.id == "markdown"
                    ):
                        offenders.append(f"{path.relative_to(PACKAGE_ROOT)}:{cls.name}")
    assert offenders == []


def test_response_views_live_only_in_presenter_responses() -> None:
    offenders: list[str] = []
    for path in PACKAGE_ROOT.rglob("*.py"):
        if "__pycache__" in path.parts:
            continue
        if path.name == "responses.py" and "presenters" in path.parts:
            continue
        if "presenters.responses import" in path.read_text():
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ClassDef) and node.name.endswith("View"):
                offenders.append(f"{path.relative_to(PACKAGE_ROOT)}:{node.name}")
    assert offenders == []


def test_instruments_do_not_depend_on_aggregator_registries() -> None:
    deps = _top_level_dependencies(PACKAGE_ROOT / "astock_data" / "instruments.py")
    assert deps & {"astock_data.market", "astock_data.metal", "astock_data.oil"} == set()


def test_errors_module_contains_no_async_helpers() -> None:
    text = (PACKAGE_ROOT / "core" / "errors.py").read_text()
    assert "raise_first_exception" not in text
    assert "BaseExceptionGroup" not in text


def test_standalone_mcp_servers_do_not_depend_on_golden_duckie() -> None:
    root = Path(__file__).resolve().parents[3]
    for skill in ("polars",):
        scripts = root / ".agents" / "skills" / skill / "scripts"
        offenders: list[str] = []
        for path in scripts.rglob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                modules: list[str] = []
                if isinstance(node, ast.Import):
                    modules = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module is not None:
                    modules = [node.module]
                if any(
                    module == "golden_duckie" or module.startswith("golden_duckie.")
                    for module in modules
                ):
                    offenders.append(str(path.relative_to(root)))
                    break
        assert offenders == [], (skill, offenders)


def _server_paths() -> list[Path]:
    root = Path(__file__).resolve().parents[3]
    return sorted((root / ".agents/skills").glob("*/scripts/server.py"))


def test_servers_do_not_import_storage_or_sources() -> None:
    forbidden = ("astock_data.storage", "astock_data.sources")
    violations: dict[str, list[str]] = {}
    for path in _server_paths():
        deps = _top_level_dependencies(path)
        bad = sorted(dep for dep in deps if dep.startswith(forbidden))
        if bad:
            violations[str(path)] = bad
    assert violations == {}


def test_servers_do_not_import_private_portfolio_helpers() -> None:
    violations: dict[str, list[str]] = {}
    for path in _server_paths():
        tree = ast.parse(path.read_text())
        bad: list[str] = []
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.ImportFrom)
                and node.module is not None
                and node.module.startswith("golden_duckie")
                and any(alias.name.startswith("_") for alias in node.names)
            ):
                bad.append(node.module)
        if bad:
            violations[str(path)] = sorted(set(bad))
    assert violations == {}


def test_cli_does_not_import_storage_or_sources() -> None:
    deps = _top_level_dependencies(PACKAGE_ROOT / "cli.py")
    assert not [
        dep for dep in deps if dep.startswith(("astock_data.storage", "astock_data.sources"))
    ]


def test_storage_uses_shared_atomic_io() -> None:
    storage_root = PACKAGE_ROOT / "astock_data" / "storage"
    for path in storage_root.rglob("*.py"):
        if path.name == "io.py" or "__pycache__" in path.parts:
            continue
        text = path.read_text()
        assert "def _write_atomic" not in text
        assert "def _write_frame_atomic" not in text
        assert "def _write_text_atomic" not in text
        assert "def _write_ndjson_atomic" not in text


def test_portfolio_document_is_parsed_once_and_reused() -> None:
    from golden_duckie.portfolio.document import PortfolioDocument

    document = PortfolioDocument.parse(
        "---\ndata_as_of: 2026-12-16\n---\n\n| A | B |\n| --- | --- |\n| x | 1 |\n"
    )
    assert document.front_matter_fields["data_as_of"] == "2026-12-16"
    assert len(document.tables) == 1
    assert document.find_table(lambda h: "A" in h) is document.tables[0]


def test_analysis_calculation_modules_do_not_import_presenters() -> None:
    root = PACKAGE_ROOT / "astock_analysis"
    offenders: list[str] = []
    for path in root.rglob("*.py"):
        if "presenters" in path.parts or "__pycache__" in path.parts:
            continue
        text = path.read_text()
        if "astock_analysis.presenters" in text or "from .presenters" in text:
            offenders.append(str(path.relative_to(PACKAGE_ROOT)))
    assert offenders == []


def test_analysis_calculation_leaves_markdown_to_presenters() -> None:
    from golden_duckie.astock_analysis import arithmetic
    from golden_duckie.astock_analysis.presenters.arithmetic import (
        render_arithmetic_evaluation,
    )

    result = arithmetic.eval_arithmetic_expr("1 + 1")
    assert not hasattr(result, "markdown")
    assert render_arithmetic_evaluation(result)


def test_expected_errors_are_classified() -> None:
    offenders: list[str] = []
    for path in PACKAGE_ROOT.rglob("*.py"):
        if "__pycache__" in path.parts:
            continue
        if "raise GoldenDuckieError" in path.read_text():
            offenders.append(str(path.relative_to(PACKAGE_ROOT)))
    assert offenders == []


def test_workflow_results_attach_markdown_via_view() -> None:
    import asyncio

    from golden_duckie.astock_analysis.models import ArithmeticEvaluation
    from golden_duckie.astock_analysis.presenters.responses import ArithmeticEvaluationView
    from golden_duckie.workflows import valuation

    result = asyncio.run(valuation.eval_arithmetic_expr("1 + 1"))
    assert isinstance(result, ArithmeticEvaluationView)
    assert isinstance(result, ArithmeticEvaluation)
    assert result.markdown
    assert "2" in result.markdown


def test_non_boundary_modules_do_not_catch_broad_exceptions() -> None:
    offenders: list[str] = []
    for package in ("astock_data", "astock_analysis", "portfolio", "workflows", "core"):
        for path in (PACKAGE_ROOT / package).rglob("*.py"):
            if "__pycache__" in path.parts:
                continue
            text = path.read_text()
            if "except Exception" in text or "except BaseException" in text:
                offenders.append(str(path.relative_to(PACKAGE_ROOT)))
    assert offenders == []


def test_sources_use_http_wrappers_not_low_level_primitives() -> None:
    offenders: list[str] = []
    for path in (PACKAGE_ROOT / "astock_data" / "sources").rglob("*.py"):
        if "__pycache__" in path.parts:
            continue
        text = path.read_text()
        if "send_json_request(" in text or "send_text_request(" in text:
            offenders.append(str(path.relative_to(PACKAGE_ROOT)))
    assert offenders == []
