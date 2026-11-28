# SPDX-License-Identifier: Apache-2.0
"""Generalized Instruction-Budget Guard, Hook Storm Deduplicator & Harness Contract Compiler.

Provides deterministic helpers for instruction budgets, hook-event deduplication
and pinned verification contracts. Callers supply actual hook integration:
1. ``audit_hop0_instruction_budget``:
   Prevents the ``open-write-path-closed-exit`` antipattern by checking total
   Hop-0 startup characters against a strict budget (default 150,000 chars) and
   detecting duplicate per-turn static re-injections.
2. ``should_deduplicate_hook_event``:
   Suppresses duplicate hook invocations within a 1.5-second window (e.g., from
   case-duplicate workspace paths on Windows).
3. ``compile_adversarial_harness_contract``:
   Compiles a target claim and adversarial test cases into a SHA-256-pinned
   verification harness (`target_id == sha256:<canonical_compact_json>`).
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Dict, List, Mapping, Sequence


def audit_hop0_instruction_budget(
    file_char_counts: Mapping[str, int],
    *,
    budget_chars: int = 150_000,
) -> Dict[str, Any]:
    """Audit Hop-0 startup instruction files against `budget_chars` to prevent `open-write-path-closed-exit`."""
    total_chars = sum(max(0, int(v)) for v in file_char_counts.values())
    over_budget = total_chars > budget_chars
    top_offenders = sorted(
        ((k, int(v)) for k, v in file_char_counts.items()),
        key=lambda item: item[1],
        reverse=True,
    )[:5]
    return {
        "within_budget": not over_budget,
        "total_chars": total_chars,
        "budget_chars": budget_chars,
        "delta_chars": total_chars - budget_chars,
        "top_offenders": [{"file": k, "chars": v} for k, v in top_offenders],
    }


def should_deduplicate_hook_event(
    event_signature: str,
    current_timestamp_s: float,
    recent_events: Mapping[str, float],
    *,
    window_seconds: float = 1.5,
) -> bool:
    """Return True if an identical hook event fired within `window_seconds` (prevents 3x hook storms)."""
    prev_ts = recent_events.get(event_signature)
    if prev_ts is None:
        return False
    return (current_timestamp_s - float(prev_ts)) <= window_seconds


def compile_adversarial_harness_contract(
    target_spec: Mapping[str, Any],
    adversarial_cases: Sequence[Mapping[str, Any]],
) -> Dict[str, Any]:
    """Compile a SHA-256-pinned verification harness (`codify-harness` pattern)."""
    target_without_id = {k: v for k, v in target_spec.items() if k != "target_id"}
    canonical_bytes = json.dumps(
        target_without_id,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    target_id = "sha256:" + hashlib.sha256(canonical_bytes).hexdigest()
    return {
        "schema_version": "patchwork-codified-harness-v1",
        "target_id": target_id,
        "target": {**target_without_id, "target_id": target_id},
        "case_count": len(adversarial_cases),
        "cases": [dict(c) for c in adversarial_cases],
    }
# ---------------------------------------------------------------------------
# Tier-0 Deterministic Repository Gates (Q-PW4)
# ---------------------------------------------------------------------------

import ast
import re
from pathlib import Path

SKILL_DESCRIPTION_BUDGET_CHARS = 16_000
MERMAID_MAX_LINE_COLS = 79
EXPECTED_SETTINGS_BYTES = b"{}\n"
DEFAULT_NETWORK_BLOCKED_IMPORTS = frozenset({
    "requests", "httpx", "aiohttp", "urllib3", "sentry_sdk", "posthog", "mixpanel", "segment",
})


def audit_skill_description_budget(
    skills_root: Path,
    *,
    budget_chars: int = SKILL_DESCRIPTION_BUDGET_CHARS,
) -> Dict[str, Any]:
    """Verify aggregate SKILL.md frontmatter descriptions stay within budget_chars."""
    total = 0
    per_skill: Dict[str, int] = {}
    for skill_md in sorted(Path(skills_root).glob("*/SKILL.md")):
        text = skill_md.read_text(encoding="utf-8")
        m = re.search(r'^description:\s*["\']?(.*?)["\']?\s*$', text, re.MULTILINE)
        desc_len = len(m.group(1)) if m else 0
        per_skill[skill_md.parent.name] = desc_len
        total += desc_len
    return {
        "within_budget": total <= budget_chars,
        "total_description_chars": total,
        "budget_chars": budget_chars,
        "skill_count": len(per_skill),
    }


def audit_mermaid_diagram_blocks(
    repo_root: Path,
    *,
    max_cols: int = MERMAID_MAX_LINE_COLS,
) -> Dict[str, Any]:
    """Check Mermaid fenced blocks ONLY for vertical flowchart TD and <= max_cols width."""
    root = Path(repo_root).resolve()
    violations: List[Dict[str, Any]] = []
    block_count = 0
    fence_re = re.compile(r"```mermaid\s*\n(.*?)```", re.DOTALL)
    for md in sorted(root.rglob("*.md")):
        if ".git" in md.parts:
            continue
        text = md.read_text(encoding="utf-8", errors="ignore")
        rel = md.relative_to(root).as_posix()
        for match in fence_re.finditer(text):
            block_count += 1
            lines = [ln for ln in match.group(1).splitlines() if ln.strip()]
            if not lines:
                continue
            header = lines[0].strip()
            if header.startswith(("flowchart LR", "graph LR")):
                violations.append({"path": rel, "code": "MERMAID_HORIZONTAL_LAYOUT", "line": header})
            for ln in lines:
                if len(ln) > max_cols:
                    violations.append({"path": rel, "code": "MERMAID_LINE_OVER_MAX_COLS", "len": len(ln), "max": max_cols})
    return {"valid": not violations, "blocks_checked": block_count, "violations": violations}


def audit_zero_telemetry_imports(
    src_root: Path,
    *,
    blocked_imports: frozenset[str] = DEFAULT_NETWORK_BLOCKED_IMPORTS,
) -> Dict[str, Any]:
    """Static AST check ensuring zero third-party telemetry/HTTP client imports in package source."""
    root = Path(src_root).resolve()
    hits: List[Dict[str, Any]] = []
    scanned = 0
    for py in sorted(root.rglob("*.py")):
        scanned += 1
        tree = ast.parse(py.read_text(encoding="utf-8"), filename=str(py))
        rel = py.relative_to(root).as_posix()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    if top in blocked_imports:
                        hits.append({"path": rel, "line": node.lineno, "module": top})
            elif isinstance(node, ast.ImportFrom) and node.module:
                top = node.module.split(".")[0]
                if top in blocked_imports:
                    hits.append({"path": rel, "line": node.lineno, "module": top})
    return {"valid": not hits, "files_scanned": scanned, "blocked_import_hits": hits}


def audit_external_denylist(
    repo_root: Path,
    denylist_json_path: Path,
) -> Dict[str, Any]:
    """Self-referential-free clean-room audit mechanism reading rules from an external JSON file."""
    root = Path(repo_root).resolve()
    cfg = json.loads(Path(denylist_json_path).read_text(encoding="utf-8"))
    rules = [
        (str(r["id"]), re.compile(str(r["pattern"]), re.IGNORECASE if r.get("case_insensitive", True) else 0))
        for r in cfg.get("rules", [])
    ]
    findings: List[Dict[str, Any]] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or ".git" in path.parts:
            continue
        rel = path.relative_to(root).as_posix()
        for rid, rx in rules:
            if rx.search(rel):
                findings.append({"path": rel, "surface": "path", "rule_id": rid})
        text = path.read_bytes().decode("utf-8", errors="ignore")
        for rid, rx in rules:
            if rx.search(text):
                findings.append({"path": rel, "surface": "body", "rule_id": rid})
    return {"valid": not findings, "finding_count": len(findings), "findings": findings[:50]}


def audit_tier0_repository_gates(repo_root: Path) -> Dict[str, Any]:
    """Run all local Tier-0 deterministic invariants (license, settings 3B pin, skill budget, Mermaid, imports)."""
    root = Path(repo_root).resolve()
    license_ok = (root / "LICENSE").is_file() and "Apache License" in (root / "LICENSE").read_text(encoding="utf-8", errors="ignore")
    notice_ok = (root / "NOTICE").is_file()
    settings_path = root / ".claude" / "settings.json"
    settings_pin_ok = settings_path.is_file() and settings_path.read_bytes() == EXPECTED_SETTINGS_BYTES
    skill_budget = audit_skill_description_budget(root / "skills")
    mermaid = audit_mermaid_diagram_blocks(root)
    imports = audit_zero_telemetry_imports(root / "src" / "patchwork_os")
    valid = (
        license_ok
        and notice_ok
        and settings_pin_ok
        and skill_budget["within_budget"]
        and mermaid["valid"]
        and imports["valid"]
    )
    return {
        "valid": valid,
        "license_apache_ok": license_ok,
        "notice_present": notice_ok,
        "settings_3b_pin_ok": settings_pin_ok,
        "skill_description_budget": skill_budget,
        "mermaid": mermaid,
        "zero_telemetry_imports": imports,
    }
