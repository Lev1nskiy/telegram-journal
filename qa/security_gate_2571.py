"""Free Security Gate 2.0 for Telegram Journal 2.5.7.1 search hotfix.

Levels:
  fast    - legacy Phase I/II/2.5.7 workflows/static/secrets/pins/profile
            plus 2.5.7.1 gate purity, access invariants and 150+ scenario map.
  release - fast + SBOM 2562/257/2571, Bandit triage, exact manifest/archive,
            36 required 2.5.7.1 reports and legacy Phase II reports.
  deep    - release + legacy Phase II inventory and 2.5.7 findings/matrix,
            with 2.5.7.1 scenario inventory uniqueness checks.
"""
from __future__ import annotations

import argparse
import ast
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from qa import security_gate_2561 as gate1
from qa import security_gate_2562 as gate2
from qa import security_gate_257 as gate257

REPORTS_2571 = (
    "RELEASE_2571_EXECUTIVE_SUMMARY.md",
    "RELEASE_2571_TECHNICAL_REPORT.md",
    "SEARCH_ROOT_CAUSE_REPORT.md",
    "SEARCH_ARCHITECTURE_REPORT.md",
    "SEARCH_CORPUS_REPORT.md",
    "SEARCH_QUALITY_REPORT.md",
    "SEARCH_NO_ANSWER_REPORT.md",
    "SEARCH_AB_TEST_REPORT.md",
    "SEARCH_ABLATION_REPORT.md",
    "SEARCH_PERFORMANCE_REPORT.md",
    "SEARCH_PRIVACY_REPORT.md",
    "MEMORY_FALSE_NEGATIVE_REPORT.md",
    "MEMORY_REGRESSION_REPORT.md",
    "VOICE_REFERENCE_QA_REPORT.md",
    "VOICE_REAL_ASR_REPORT.md",
    "ARCHIVE_REGRESSION_REPORT.md",
    "SECURITY_REGRESSION_REPORT.md",
    "SECURITY_GATE_REPORT.md",
    "PERFORMANCE_REPORT.md",
    "SOAK_REPORT.md",
    "ZERO_COST_REPORT.md",
    "MIGRATION_REPORT.md",
    "BACKUP_RESTORE_REPORT.md",
    "ROLLBACK_REPORT.md",
    "FULL_QA_REPORT.md",
    "FLAKY_REPORT.md",
    "CI_EVIDENCE_REPORT.md",
    "STAGING_REPORT.md",
    "DEPLOYMENT_REPORT.md",
    "LIVE_QA_PLAN.md",
    "OBSERVATION_PLAN.md",
    "VPS_HARDENING_READINESS_REPORT.md",
    "RESIDUAL_RISKS_REPORT.md",
    "OWNER_ACTIONS.md",
    "USER_ANNOUNCEMENT.md",
    "SBOM_2571.cdx.json",
)

NEW_CODE = (
    "search_relevance_gate.py",
    "search_relevance_v3.py",
    "search_providers.py",
    "qa/build_search_2571_dataset.py",
    "qa/search_benchmark_2571.py",
    "qa/test_search_2571.py",
    "qa/security_2571_cases.py",
    "qa/test_security_2571.py",
    "qa/security_gate_2571.py",
    "qa/test_security_gate_2571.py",
    "qa/benchmark_performance_2571.py",
    "qa/soak_2571.py",
    "qa/flaky_2571.py",
    "qa/linux_release_2571.py",
    "qa/run_hosted_release_2571.sh",
    "ops/install_2571.sh",
    "ops/migrate_2571.py",
    "ops/observe_2571.sh",
    "tools/build_kit_2571.py",
    "tools/verify_kit_2571.py",
    ".github/workflows/rc2571.yml",
    ".github/workflows/security-gate-2571.yml",
    "qa/search_2571/dev.json",
    "qa/search_2571/calibration.json",
    "qa/search_2571/holdout.json",
    "qa/search_2571/manifest.json",
)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _ast_imports(path):
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    imports, calls = set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.add(node.module.split(".")[0])
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name):
                calls.add(node.func.id)
            elif isinstance(node.func, ast.Attribute):
                calls.add(node.func.attr)
    return imports, calls


def _scenario_inventory(root):
    """Stdlib-only inventory so fast gate works before pip dependencies."""
    path = root / "qa" / "security_2571_cases.py"
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    categories = {}
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name.endswith("_cases") and node.name != "all_cases":
            names = []
            for item in ast.walk(node):
                if (isinstance(item, ast.Call) and isinstance(item.func, ast.Name)
                        and item.func.id == "add" and item.args
                        and isinstance(item.args[0], ast.Constant)
                        and isinstance(item.args[0].value, str)):
                    names.append(item.args[0].value)
            if names:
                categories[node.name] = names
    return categories


def check_2571_static(root):
    findings = []
    for name in NEW_CODE:
        if not (root / name).is_file():
            findings.append("missing 2.5.7.1 required file: " + name)
    for workflow in ("rc2571.yml", "security-gate-2571.yml"):
        path = root / ".github" / "workflows" / workflow
        if path.is_file():
            text = path.read_text(encoding="utf-8")
            if "opencode/2.5.7.1" not in text:
                findings.append(workflow + " does not watch opencode/2.5.7.1")
            if "pull_request_target" in text:
                findings.append(workflow + " uses forbidden pull_request_target")
    if (root / "qa" / "security_2571_cases.py").is_file():
        try:
            categories = _scenario_inventory(root)
            total = sum(len(value) for value in categories.values())
            if total < 150 or len(categories) < 6:
                findings.append(f"2.5.7.1 security scenario inventory regressed: {total}/{len(categories)}")
            names = [(category, slug) for category, values in categories.items()
                     for slug in values]
            if len(names) != len(set(names)):
                findings.append("2.5.7.1 security scenario names are not unique")
        except Exception as error:
            findings.append(f"2.5.7.1 security inventory failed: {error}")
    for name in ("search_relevance_gate.py", "search_relevance_v3.py"):
        path = root / name
        if not path.is_file():
            continue
        imports, calls = _ast_imports(path)
        bad = sorted(imports & {"logging", "socket", "requests", "httpx", "urllib",
                                "subprocess", "sqlite3", "pickle", "yaml", "os"})
        if bad:
            findings.append(f"{name}: forbidden imports {bad}")
        if "print" in calls or "open" in calls:
            findings.append(f"{name}: file/log side effects are forbidden")
        if "nosec" in path.read_text(encoding="utf-8").lower():
            findings.append(f"{name}: nosec suppression is forbidden")
    providers = (root / "search_providers.py").read_text(encoding="utf-8")
    for token in ("allowed_scope(scope)", "matches(source,query)",
                  "allowed(query.owner,query.filters.chat)", "query.owner!=self.index.owner()"):
        if token not in providers:
            findings.append("search_providers.py access invariant missing: " + token)
    models = read_json(root / "search_models.json") if (root / "search_models.json").is_file() else {}
    spec = models.get("models", {}).get(models.get("selected"), {})
    if spec.get("relevance_gate") is not True or not 0.5 <= spec.get("gate_candidate_floor", 0) <= 0.9:
        findings.append("search_models.json relevance gate configuration is unsafe")
    manifest = root / "qa" / "search_2571" / "manifest.json"
    if manifest.is_file():
        data = read_json(manifest)
        splits = data.get("splits", {})
        if set(splits) != {"dev", "calibration", "holdout"}:
            findings.append("search 2.5.7.1 corpus manifest must have three splits")
        for name in ("dev", "calibration", "holdout"):
            path = root / "qa" / "search_2571" / f"{name}.json"
            if path.is_file() and splits.get(name, {}).get("sha256"):
                import hashlib
                if hashlib.sha256(path.read_bytes()).hexdigest() != splits[name]["sha256"]:
                    findings.append(f"search 2.5.7.1 corpus hash mismatch: {name}")
    return findings


def check_sbom_2571(root):
    findings = []
    path = root / "docs" / "SBOM_2571.cdx.json"
    if not path.is_file():
        return ["missing docs/SBOM_2571.cdx.json"]
    try:
        data = read_json(path)
    except Exception as error:
        return [f"invalid SBOM_2571 JSON: {error}"]
    if data.get("bomFormat") != "CycloneDX" or not str(data.get("specVersion", "")).startswith("1."):
        findings.append("SBOM_2571 is not CycloneDX 1.x")
    components = data.get("components")
    if not isinstance(components, list) or len(components) < 40:
        findings.append("SBOM_2571 components missing or too few")
    names = []
    for index, component in enumerate(components or []):
        if not isinstance(component, dict) or not component.get("name") or not component.get("version") or not component.get("type"):
            findings.append(f"SBOM_2571 component {index} incomplete")
        else:
            names.append(component.get("name"))
    if not any("multilingual-e5-small" in str(name).lower() for name in names):
        findings.append("SBOM_2571 must record local E5 model provenance")
    if data.get("metadata", {}).get("component", {}).get("version") != "2.5.7.1 RC":
        findings.append("SBOM_2571 metadata root version is not 2.5.7.1 RC")
    return findings


def check_2571_reports(root):
    missing = [name for name in REPORTS_2571 if not (root / "docs" / name).is_file()]
    return ["missing 2.5.7.1 reports: " + ", ".join(missing)] if missing else []


def check_2571_deep(root):
    findings = []
    try:
        from qa import security_phase2_cases
        categories = security_phase2_cases.all_cases()
        total = sum(len(value) for value in categories.values())
        if total < 1339 or len(categories) < 13:
            findings.append("Phase II scenario inventory regressed below 1339/13")
    except Exception as error:
        findings.append(f"Phase II scenario inventory failed: {error}")
    try:
        from qa import security_2571_cases
        categories = security_2571_cases.all_cases()
        total = sum(len(value) for value in categories.values())
        if total < 150:
            findings.append("2.5.7.1 security scenario inventory below 150")
    except Exception as error:
        findings.append(f"2.5.7.1 scenario inventory failed: {error}")
    try:
        report = (root / "docs" / "SECURITY_GATE_REPORT.md").read_text(encoding="utf-8")
        if "2.5.7.1" not in report or "PASS" not in report:
            findings.append("SECURITY_GATE_REPORT 2.5.7.1 incomplete")
    except OSError as error:
        findings.append(f"SECURITY_GATE_REPORT unreadable: {error}")
    return findings


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--level", choices=("fast", "release", "deep"), default="fast")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--bandit-report", type=Path)
    args = parser.parse_args(argv)
    root = args.root.resolve()
    checks = {}
    findings = []

    workflow = gate1.check_workflows(root)
    checks["workflows_pinned_read_only"] = "PASS" if not workflow else "FAIL"
    findings += workflow
    ast_findings = gate1.check_runtime_ast(root)
    checks["runtime_no_dangerous_primitives"] = "PASS" if not ast_findings else "FAIL"
    findings += ast_findings
    secrets = gate2.check_secret_policy(root)
    checks["secrets_scan"] = "PASS" if not secrets else "FAIL"
    findings += secrets
    deps, dep_count = gate1.check_dependency_pins(root)
    checks["dependency_pins"] = "PASS" if not deps else "FAIL"
    findings += deps
    profile = gate1.check_profile(root)
    checks["systemd_hardening_profile"] = "PASS" if not profile else "FAIL"
    findings += profile
    legacy257 = gate257.check_257_static(root)
    checks["phase257_static_policy"] = "PASS" if not legacy257 else "FAIL"
    findings += legacy257
    phase2_static = gate2.check_phase2_static(root)
    checks["phase2_static_policy"] = "PASS" if not phase2_static else "FAIL"
    findings += phase2_static
    static = check_2571_static(root)
    checks["phase2571_static_policy"] = "PASS" if not static else "FAIL"
    findings += static

    if args.level in ("release", "deep"):
        for label, checker in (("sbom_2562_cyclonedx", gate2.check_sbom),
                               ("sbom_257_cyclonedx", gate257.check_sbom_257),
                               ("sbom_2571_cyclonedx", check_sbom_2571)):
            result = checker(root)
            checks[label] = "PASS" if not result else "FAIL"
            findings += result
        triage = gate2.check_triage(root, args.bandit_report)
        checks["bandit_triage_completeness"] = "PASS" if not triage else "FAIL"
        findings += triage
        manifest = gate2.check_release_manifest(root)
        checks["manifest_and_archive"] = "PASS" if not manifest else "FAIL"
        findings += manifest
        reports = check_2571_reports(root)
        checks["release_2571_reports_present"] = "PASS" if not reports else "FAIL"
        findings += reports
        phase2_reports = [name for name in gate2.PHASE2_REPORTS
                          if not (root / "docs" / name).is_file()]
        checks["release_phase2_reports_present"] = "PASS" if not phase2_reports else "FAIL"
        findings += ["missing Phase II report: " + name for name in phase2_reports]

    if args.level == "deep":
        legacy = gate2.check_deep(root) + gate257.check_257_deep(root)
        new = check_2571_deep(root)
        combined = legacy + new
        checks["deep_coverage_and_inventory"] = "PASS" if not combined else "FAIL"
        findings += combined

    report = {
        "format": 3,
        "version": "2.5.7.1 RC",
        "level": args.level,
        "result": "PASS" if not findings else "FAIL",
        "checks": checks,
        "dependency_entries": dep_count,
        "findings": findings,
    }
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                               encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))
    return 0 if report["result"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
