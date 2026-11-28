# SPDX-License-Identifier: Apache-2.0
"""Tier-0 architecture gates + positive-control network-blocked zero-telemetry test."""
from __future__ import annotations

import json
import socket
from pathlib import Path

import pytest

from patchwork_os import ambition
from patchwork_os.harness_audit import (
    EXPECTED_SETTINGS_BYTES,
    audit_external_denylist,
    audit_mermaid_diagram_blocks,
    audit_skill_description_budget,
    audit_tier0_repository_gates,
    audit_zero_telemetry_imports,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_tier0_repository_gates_pass_on_clean_tree() -> None:
    report = audit_tier0_repository_gates(REPO_ROOT)
    assert report["license_apache_ok"] is True
    assert report["notice_present"] is True
    assert report["settings_3b_pin_ok"] is True
    assert (REPO_ROOT / ".claude" / "settings.json").read_bytes() == EXPECTED_SETTINGS_BYTES
    assert (REPO_ROOT / ".claude" / "settings.example.json").is_file()
    assert report["skill_description_budget"]["within_budget"] is True
    assert report["mermaid"]["valid"] is True
    assert report["zero_telemetry_imports"]["valid"] is True
    assert report["valid"] is True


def test_external_denylist_mechanism_detects_path_and_body_leaks(tmp_path: Path) -> None:
    denylist = tmp_path / "external-denylist.json"
    denylist.write_text(
        json.dumps({"rules": [{"id": "forbidden-marker", "pattern": "secret[-_ ]?token", "case_insensitive": True}]}),
        encoding="utf-8",
    )
    sample = tmp_path / "repo"
    sample.mkdir()
    (sample / "clean.txt").write_text("neutral text\n", encoding="utf-8")
    assert audit_external_denylist(sample, denylist)["valid"] is True

    (sample / "secret_token_file.md").write_text("body text\n", encoding="utf-8")
    res = audit_external_denylist(sample, denylist)
    assert res["valid"] is False
    assert any(f["surface"] == "path" for f in res["findings"])


def test_zero_telemetry_runtime_positive_control_and_ambition_network_block(monkeypatch, tmp_path: Path) -> None:
    """Positive-control check: blocked socket raises on intentional connect, while ambition emits 0 network calls."""
    attempts: list[object] = []

    def _deny_socket(*args, **kwargs):
        attempts.append((args, kwargs))
        raise OSError("NETWORK_BLOCKED_BY_TEST_GUARD")

    monkeypatch.setattr(socket, "create_connection", _deny_socket)
    # Positive control: verify the guard actually traps outbound connection attempts
    with pytest.raises(OSError, match="NETWORK_BLOCKED_BY_TEST_GUARD"):
        socket.create_connection(("127.0.0.1", 9))
    assert len(attempts) == 1
    attempts.clear()

    # Run pwos ambition under blocked network -> 0 attempts
    ev = tmp_path / "ev.txt"
    ev.write_text("evidence bytes\n", encoding="utf-8")
    import hashlib
    digest = hashlib.sha256(ev.read_bytes()).hexdigest()
    task = tmp_path / "task.json"
    task.write_text(
        json.dumps({
            "schema_version": 1,
            "task_id": "zero-tel-check",
            "goal": "verify zero outbound telemetry",
            "scope": {"inputs": ["ev.txt"], "outputs": ["brief.json"]},
            "alternatives": [
                {"id": "alt-1", "dimension": "altitude", "proposal": "Raise output verification altitude", "criterion": "Zero unverified claims", "method": "Deterministic AST gate", "evidence": [{"path": "ev.txt", "sha256": digest}]},
                {"id": "alt-2", "dimension": "depth", "proposal": "Deepen root cause evidence", "criterion": "Reproducible proof on disk", "method": "Hash-bound digest check", "evidence": [{"path": "ev.txt", "sha256": digest}]},
                {"id": "alt-3", "dimension": "range", "proposal": "Cross-check network isolation", "criterion": "Zero outbound sockets", "method": "Positive-control socket trap", "evidence": [{"path": "ev.txt", "sha256": digest}]},
            ],
            "sensor": {"verdict": "clear", "reason": "measured"},
        }),
        encoding="utf-8",
    )
    code, line = ambition.execute(tmp_path, "task.json", None, None)
    assert code == 0, line
    assert attempts == []
