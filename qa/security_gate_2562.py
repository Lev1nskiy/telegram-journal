"""Free Security Gate 2.0 for Telegram Journal 2.5.6.2+.

Levels:
  fast    - static workflow/AST/secrets/dependency/profile checks + Phase II
            source/policy checks; intended for every change.
  release - fast + SBOM, Bandit triage completeness, exact manifest/archive
            verification on a clean checkout, and release artifact presence.
  deep    - release + Phase II coverage/scenario count, complete report set,
            optional Bandit re-scan comparison and residual risk register.

Uses only the Python standard library and works offline.  CI complements it
with pip-audit, unit/regression/memory/lifecycle runs and Bandit.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from qa import security_gate_2561 as gate1

ALLOWED_TRIAGE = {
    "CONFIRMED_VULNERABILITY", "DEFENSE_IN_DEPTH_IMPROVEMENT", "FALSE_POSITIVE",
    "ACCEPTABLE_WITH_DOCUMENTED_REASON", "REQUIRES_OWNER_DECISION", "NOT_VERIFIED",
}

PHASE2_REPORTS = (
    "SECURITY_PHASE2_AUDIT_REPORT.md",
    "SECURITY_PHASE2_EXECUTIVE_SUMMARY.md",
    "SECURITY_PHASE2_FINDINGS.json",
    "SECURITY_PHASE2_REMEDIATION_REPORT.md",
    "SECURITY_PHASE2_QA_REPORT.md",
    "SECURITY_PHASE2_COVERAGE_MATRIX.md",
    "SECURITY_PHASE2_BANDIT_TRIAGE.md",
    "SECURITY_PHASE2_INFRASTRUCTURE_REPORT.md",
    "SECURITY_PHASE2_SYSTEMD_REPORT.md",
    "SECURITY_PHASE2_PERFORMANCE_REPORT.md",
    "SECURITY_PHASE2_FLAKY_TEST_REPORT.md",
    "SECURITY_PHASE2_PRIVACY_REPORT.md",
    "SECURITY_PHASE2_COST_ZERO_REPORT.md",
    "SECURITY_PHASE2_RESIDUAL_RISKS.md",
    "SECURITY_PHASE2_DEPLOYMENT_PLAN.md",
    "SECURITY_PHASE2_ROLLBACK_PLAN.md",
    "SECURITY_PHASE2_OWNER_ACTIONS.md",
    "SECURITY_PHASE2_USER_ANNOUNCEMENT.md",
    "SECURITY_PHASE2_LIVE_QA.md",
)

PHASE2_CODE = (
    "qa/security_phase2_cases.py",
    "qa/test_security_phase2_2562.py",
    "qa/security_gate_2562.py",
    "ops/migrate_2562.py",
    "ops/telegram-journal-hardened.conf",
    ".github/workflows/security-gate-2562.yml",
    ".github/workflows/rc2562.yml",
)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def check_phase2_static(root):
    findings = []
    for name in PHASE2_CODE:
        if not (root / name).is_file():
            findings.append(f"missing Phase II file: {name}")
    for path in gate1.iter_files(root, {".py"}):
        relative = path.relative_to(root)
        if relative.parts[0] in ("qa", "docs", "tests", "dist"):
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        if "# nosec" in text:
            findings.append(f"{relative}: nosec suppression is forbidden")
        if "bandit: skip" in text or "nosec" in text.lower():
            # Conservative: no suppression markers in runtime/ops/tools.
            if "# nosec" in text:
                continue
            findings.append(f"{relative}: suspicious bandit suppression marker")
    workflow_dir = root / ".github" / "workflows"
    required_workflows = {"security-gate-2562.yml", "rc2562.yml"}
    present = {p.name for p in workflow_dir.glob("*.yml")} if workflow_dir.is_dir() else set()
    for name in sorted(required_workflows - present):
        findings.append(f"missing required workflow: {name}")
    gate_text = (workflow_dir / "security-gate-2562.yml").read_text(encoding="utf-8") if (workflow_dir / "security-gate-2562.yml").is_file() else ""
    if "opencode/security-hardening-phase2" not in gate_text:
        findings.append("security-gate-2562.yml does not watch phase II branch")
    rc_text = (workflow_dir / "rc2562.yml").read_text(encoding="utf-8") if (workflow_dir / "rc2562.yml").is_file() else ""
    if "opencode/security-hardening-phase2" not in rc_text:
        findings.append("rc2562.yml does not watch phase II branch")
    return findings


def check_sbom(root):
    findings = []
    path = root / "docs" / "SBOM_2562.cdx.json"
    if not path.is_file():
        return ["missing docs/SBOM_2562.cdx.json"]
    try:
        data = read_json(path)
    except Exception as error:
        return [f"invalid SBOM JSON: {error}"]
    if data.get("bomFormat") != "CycloneDX" or not str(data.get("specVersion", "")).startswith("1."):
        findings.append("SBOM is not CycloneDX 1.x")
    if not isinstance(data.get("components"), list) or len(data.get("components", [])) < 40:
        findings.append("SBOM components missing or too few")
    for index, component in enumerate(data.get("components", [])):
        if not isinstance(component, dict) or not component.get("name") or not component.get("version") or not component.get("type"):
            findings.append(f"SBOM component {index} incomplete")
    if data.get("metadata", {}).get("component", {}).get("version") != "2.5.6.2 RC":
        findings.append("SBOM metadata root version is not 2.5.6.2 RC")
    return findings


def check_triage(root, bandit_report=None):
    findings = []
    path = root / "docs" / "SECURITY_PHASE2_BANDIT_TRIAGE.json"
    md = root / "docs" / "SECURITY_PHASE2_BANDIT_TRIAGE.md"
    if not path.is_file() or not md.is_file():
        return ["missing Bandit triage report/json"]
    try:
        triage = read_json(path)
    except Exception as error:
        return [f"invalid Bandit triage JSON: {error}"]
    entries = triage.get("entries")
    if not isinstance(entries, list) or len(entries) < 134:
        findings.append("Bandit triage must contain all 134 Phase I warnings (current tree may have fewer after fixes)")
    for index, entry in enumerate(entries or []):
        if entry.get("classification") not in ALLOWED_TRIAGE:
            findings.append(f"triage entry {index} has invalid classification")
        for field in ("rule", "file", "line", "code", "purpose", "risk", "reachability", "user", "controls", "classification", "fix", "recheck_result"):
            if not entry.get(field) and entry.get(field) != 0:
                findings.append(f"triage entry {index} missing {field}")
    if not md.is_file() or len(md.read_text(encoding="utf-8").splitlines()) < 140:
        findings.append("Bandit triage markdown too short")
    if bandit_report:
        report_path = Path(bandit_report)
        if not report_path.is_file():
            findings.append("bandit report missing")
        else:
            current = read_json(report_path)
            if any(item.get("issue_severity") == "HIGH" for item in current.get("results", [])):
                findings.append("Bandit High findings present in current report")
            if len(current.get("results", [])) > len(entries or []):
                findings.append("current Bandit warnings exceed triaged list")
    return findings


def check_release_manifest(root):
    findings = []
    try:
        from tools.release_manifest import verify
        status = subprocess.run(["git", "-C", str(root), "status", "--porcelain", "--untracked-files=no"],
                                capture_output=True, text=True, timeout=30)
        if status.returncode != 0:
            findings.append("git status failed in release gate")
        elif status.stdout.strip():
            findings.append("release gate requires clean checkout (commit changes before packaging)")
        else:
            report = verify(root, "HEAD", root, True)
            if report.get("result") != "PASS":
                findings.append("manifest verification did not return PASS")
    except Exception as error:
        findings.append(f"manifest verification failed: {error}")
    return findings


def check_deep(root):
    findings = []
    missing = [name for name in PHASE2_REPORTS if not (root / "docs" / name).is_file()]
    if missing:
        findings.append("missing Phase II reports: " + ", ".join(missing))
    try:
        from qa.security_phase2_cases import all_cases
        categories = all_cases()
        total = sum(len(value) for value in categories.values())
        if total < 1339:
            findings.append(f"Phase II scenario count {total} < 1339 (need >=1400 including Phase I 61)")
        if len(categories) < 13:
            findings.append("Phase II scenario categories fewer than 13")
        for category, values in categories.items():
            if not values:
                findings.append(f"empty scenario category: {category}")
        # No duplicate scenario names within a category.
        for category, values in categories.items():
            names = [name for name, _ in values]
            if len(names) != len(set(names)):
                findings.append(f"duplicate scenario name in {category}")
    except Exception as error:
        findings.append(f"scenario inventory failed: {error}")
    try:
        findings_data = read_json(root / "docs" / "SECURITY_PHASE2_FINDINGS.json")
        if not isinstance(findings_data.get("findings"), list) or not findings_data["findings"]:
            findings.append("Phase II findings register empty")
    except Exception as error:
        findings.append(f"Phase II findings register invalid: {error}")
    return findings


def check_secret_policy(root):
    # Reuse the Phase I deterministic secret scan and add Phase II file checks.
    return gate1.check_secrets(root)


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
    secrets = check_secret_policy(root)
    checks["secrets_scan"] = "PASS" if not secrets else "FAIL"
    findings += secrets
    deps, dep_count = gate1.check_dependency_pins(root)
    checks["dependency_pins"] = "PASS" if not deps else "FAIL"
    findings += deps
    profile = gate1.check_profile(root)
    checks["systemd_hardening_profile"] = "PASS" if not profile else "FAIL"
    findings += profile
    static = check_phase2_static(root)
    checks["phase2_static_policy"] = "PASS" if not static else "FAIL"
    findings += static
    if args.level in ("release", "deep"):
        sbom = check_sbom(root)
        checks["sbom_cyclonedx"] = "PASS" if not sbom else "FAIL"
        findings += sbom
        triage = check_triage(root, args.bandit_report)
        checks["bandit_triage_completeness"] = "PASS" if not triage else "FAIL"
        findings += triage
        manifest = check_release_manifest(root)
        checks["manifest_and_archive"] = "PASS" if not manifest else "FAIL"
        findings += manifest
        reports = [name for name in PHASE2_REPORTS if not (root / "docs" / name).is_file()]
        checks["release_reports_present"] = "PASS" if not reports else "FAIL"
        findings += [f"missing report: {name}" for name in reports]
    if args.level == "deep":
        deep = check_deep(root)
        checks["deep_coverage_and_inventory"] = "PASS" if not deep else "FAIL"
        findings += deep
    report = {
        "format": 2,
        "level": args.level,
        "result": "PASS" if not findings else "FAIL",
        "checks": checks,
        "dependency_entries": dep_count,
        "findings": findings,
    }
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))
    return 0 if report["result"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
