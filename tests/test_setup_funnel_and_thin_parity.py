# SPDX-License-Identifier: Apache-2.0
"""Tests for Patchwork-OS 24-cell matrix, generative funnel, and thin satellite parity."""

from __future__ import annotations

import json
from pathlib import Path

from patchwork_os import hub_spoke_gate, rea_gap_analyzer, setup_init

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_24_cell_matrix_and_generative_funnel_parity() -> None:
    mat = setup_init.build_patchwork_24_cell_agnostic_matrix()
    assert mat["total_cells"] == 24
    assert mat["verified_cells"] == 24
    assert mat["all_24_cells_verified"] is True

    prompt = "Deterministic workflow and meta-prompting orchestration across runtimes"
    env_setup = setup_init.compile_generative_to_structured_envelope(
        prompt, runtime="codex", os_kind="wsl", surface="ide"
    )
    env_hub = hub_spoke_gate.compile_generative_to_structured_envelope(
        prompt, runtime="codex", os_kind="wsl", surface="ide"
    )
    assert env_setup["near_deterministic_outlet"]["verdict"] == "PASS"
    assert env_setup["envelope_sha256"] == env_hub["envelope_sha256"]
    assert setup_init.main(["--funnel-prompt", prompt]) == 0
    assert setup_init.main(["--audit-matrix"]) == 0


def test_parity_audit_supports_upstream_repo_and_thin_satellite_lock(tmp_path: Path) -> None:
    upstream = rea_gap_analyzer.audit_upstream_to_patchwork_parity(REPO_ROOT)
    assert upstream["audit_mode"] == "upstream_repo"
    assert upstream["complete_parity"] is True
    assert upstream["agnostic_24_cell_verified"] is True
    assert upstream["missing_items"] == []

    thin = tmp_path / "thin-satellite"
    thin.mkdir()
    required_skills = sorted(
        {Path(p["patchwork_skill"]).parent.name for p in rea_gap_analyzer.UPSTREAM_TO_PATCHWORK_12_PILLARS}
    )
    lock_payload = {
        "schema_version": "patchwork-satellite-lock-v1",
        "skills": [{"id": sid, "sha256": "a" * 64} for sid in required_skills],
    }
    (thin / "satellite.lock.json").write_text(json.dumps(lock_payload), encoding="utf-8")

    ok = rea_gap_analyzer.audit_upstream_to_patchwork_parity(thin)
    assert ok["audit_mode"] == "thin_satellite_lock"
    assert ok["complete_parity"] is True
    assert ok["missing_items"] == []

    # Positive control: dropping one required skill fails parity red
    lock_payload["skills"] = [s for s in lock_payload["skills"] if s["id"] != "pwos-evidence-gates"]
    (thin / "satellite.lock.json").write_text(json.dumps(lock_payload), encoding="utf-8")
    red = rea_gap_analyzer.audit_upstream_to_patchwork_parity(thin)
    assert red["audit_mode"] == "thin_satellite_lock"
    assert red["complete_parity"] is False
    assert "MISSING_SKILL:skills/pwos-evidence-gates/SKILL.md" in red["missing_items"]
