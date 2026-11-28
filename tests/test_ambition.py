# SPDX-License-Identifier: Apache-2.0
"""Consumer tests for the bounded ambition brief.

Only package imports and subprocess consumers are used. Golden digests were
captured from a run of the reference implementation whose logic this module
reuses unchanged; upstream pins are fixed source hashes. These literals are
not recomputed from the code under test. The golden digests pin parity with
the reference implementation, not independent correctness.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import subprocess
import sys
import types
from pathlib import Path

import pytest

import patchwork_os
from patchwork_os import cli

REPO_ROOT = Path(__file__).resolve().parents[1]
PACKAGE_DIR = Path(patchwork_os.__file__).resolve().parent
PACKAGE_PARENT = PACKAGE_DIR.parent

EVIDENCE = b"raw observation\n"
EVIDENCE_SHA = hashlib.sha256(EVIDENCE).hexdigest()
DIMENSIONS = ("altitude", "depth", "range")

# Captured by hand from a reference-implementation run of the sample task below.
GOLDEN_EVIDENCE_SHA = "cd746bd3bc48325e1c174bf3ef0ed11285953ff3fa7190cd7a21648f479978ac"
GOLDEN_INPUT_DIGEST = "4571cf16ba9e8e4ef6c146191958a1958db720eb7fbcb5b232d2f4274ca9877b"
GOLDEN_LINE_SHA256 = "27bf68bb483ef8151b1b11e7141dd76e4646e961037fc9b43928a80d7b270b98"
UPSTREAM_PINS = {
    "skill": "b180b90b55f1bb3b6100a9558929480197e3c1c68b59de7d96b00f7ca2ec3c5b",
    "license": "210b65e17b4241e0fa3e952d1dde87d40fa7f89c62b237483e6c39870b45e550",
}
UPSTREAM_COMMIT = "dc116a3ebd8cf772e4d0930626f67369bd60399d"
UPSTREAM_URL = "https://github.com/robonuggets/be-ambitious"

STALE_GUARD = "require(actual == expected, 'EVIDENCE_HASH_MISMATCH')"


@pytest.fixture
def ambition():
    from patchwork_os import ambition as module
    return module


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    root = tmp_path / "evidence-root"
    root.mkdir()
    (root / "evidence.txt").write_bytes(EVIDENCE)
    return root


def sample_task() -> dict:
    return {
        "schema_version": 1,
        "task_id": "SAMPLE-1",
        "goal": "Converge without losing unique work.",
        "scope": {"inputs": ["evidence.txt"], "outputs": ["brief.json"]},
        "alternatives": [
            {
                "id": name,
                "dimension": name,
                "proposal": "Improve " + name,
                "criterion": "Unique content remains recoverable.",
                "method": "Compare original bytes.",
                "evidence": [{"path": "evidence.txt", "sha256": EVIDENCE_SHA}],
            }
            for name in DIMENSIONS
        ],
        "sensor": {"verdict": "clear", "reason": "Declared scope is explicit."},
        "selection": "depth",
    }


def write_task(root: Path, task: dict, name: str = "task.json") -> None:
    (root / name).write_text(json.dumps(task), encoding="utf-8", newline="\n")


def snapshot(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def run_process(module: str, arguments: list[str], cwd: Path, extra_env: dict | None = None):
    environment = dict(os.environ)
    environment["PYTHONPATH"] = str(PACKAGE_PARENT)
    environment.pop("PYTHONIOENCODING", None)
    environment.update(extra_env or {})
    done = subprocess.run(
        [sys.executable, "-B", "-m", module, *arguments],
        # Do not inherit the parent's stdin. These tests once failed with WinError 6
        # under a windowless parent; the cause was not established or reproduced.
        # DEVNULL is hardening, not a verified fix for that failure.
        stdin=subprocess.DEVNULL,
        capture_output=True, cwd=cwd, env=environment, timeout=120,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return done.returncode, done.stdout, done.stderr


def both_consumers(root: Path, *extra: str, env: dict | None = None):
    """Run the module entry point and the pwos entry point with identical task arguments."""
    module = run_process("patchwork_os.ambition", ["--root", str(root), "--task", "task.json", *extra], root.parent, env)
    pwos = run_process("patchwork_os.cli", ["--root", str(root), "ambition", "--task", "task.json", *extra], root.parent, env)
    return module, pwos


# ---------------------------------------------------------------- parity and determinism

def test_module_and_pwos_cli_emit_the_same_known_good_brief(workspace: Path) -> None:
    write_task(workspace, sample_task())
    (code_a, out_a, err_a), (code_b, out_b, err_b) = both_consumers(workspace)
    assert (code_a, code_b) == (0, 0), (err_a, err_b)
    assert out_a == out_b
    line = out_a.rstrip(b"\r\n")
    assert hashlib.sha256(line).hexdigest() == GOLDEN_LINE_SHA256
    brief = json.loads(line)
    assert EVIDENCE_SHA == GOLDEN_EVIDENCE_SHA
    assert brief["input_digest"] == GOLDEN_INPUT_DIGEST
    assert brief["status"] == "draft"
    assert brief["selection_authority"] == "caller_proposal_only"
    assert brief["runtime_acceptance"] == "not_run" and brief["learning_acceptance"] == "not_run"
    assert brief["judge"] == {"status": "not_run", "identity_authentication": "not_run"}


def test_repeated_builds_are_identical_and_write_nothing(ambition, workspace: Path) -> None:
    write_task(workspace, sample_task())
    before = snapshot(workspace)
    lines = {ambition.canonical(ambition.build_brief(sample_task(), workspace)) for _ in range(3)}
    assert len(lines) == 1
    assert snapshot(workspace) == before


def test_refusals_match_between_consumers_and_exit_two(ambition, workspace: Path) -> None:
    write_task(workspace, sample_task())
    (code_a, out_a, _), (code_b, out_b, _) = both_consumers(workspace, "--upstream-skill", "evidence.txt")
    assert (code_a, code_b) == (2, 2)
    assert out_a == out_b
    assert json.loads(out_a) == {"status": "refused", "reason": "UPSTREAM_PAIR_REQUIRED"}


def test_task_file_outside_the_evidence_root_is_refused(workspace: Path) -> None:
    (workspace.parent / "outside.json").write_text(json.dumps(sample_task()), encoding="utf-8")
    arguments = ["--root", str(workspace), "--task", "../outside.json"]
    code_a, out_a, _ = run_process("patchwork_os.ambition", arguments, workspace.parent)
    code_b, out_b, _ = run_process("patchwork_os.cli", ["--root", str(workspace), "ambition", "--task", "../outside.json"], workspace.parent)
    assert (code_a, code_b) == (2, 2)
    assert out_a == out_b
    assert json.loads(out_a) == {"status": "refused", "reason": "SCOPE_ESCAPE"}


def test_non_ascii_goal_survives_a_non_unicode_stdout(workspace: Path) -> None:
    task = sample_task()
    task["goal"] = "Converge: 목표 손실 없이"
    write_task(workspace, task)
    for code, out, err in both_consumers(workspace, env={"PYTHONIOENCODING": "ascii"}):
        assert code == 0, err
        assert json.loads(out.decode("utf-8"))["fable"]["3xpr"]["purpose"] == task["goal"]


# ---------------------------------------------------------------- no backend, no provider

def test_brief_never_constructs_a_backend(workspace: Path, monkeypatch, capsys) -> None:
    write_task(workspace, sample_task())

    class Forbidden:
        def __init__(self, *args, **kwargs):
            raise AssertionError("backend constructed")

    def forbidden_initialize(*args, **kwargs):
        raise AssertionError("workspace initialised")

    monkeypatch.setattr(cli, "LocalRuntimeBackend", Forbidden)
    monkeypatch.setattr(cli, "initialize_workspace", forbidden_initialize)
    monkeypatch.setattr(subprocess, "Popen", Forbidden)
    before = snapshot(workspace)

    assert cli.main(["--root", str(workspace), "ambition", "--task", "task.json"]) == 0
    brief = json.loads(capsys.readouterr().out)
    assert brief["status"] == "draft"
    assert snapshot(workspace) == before
    assert not (workspace / ".patchwork").exists()

    # Control: the same patches do intercept a command that genuinely needs the backend.
    with pytest.raises(AssertionError, match="backend constructed"):
        cli.main(["--root", str(workspace), "doctor"])


# ---------------------------------------------------------------- stale evidence, paths, ambiguity

def stale_evidence_outcome(module, root: Path) -> str:
    (root / "evidence.txt").write_bytes(b"changed after hashing\n")
    try:
        brief = module.build_brief(sample_task(), root)
    except module.Refusal as refusal:
        return str(refusal)
    return brief["status"]


def test_stale_evidence_hash_is_refused(ambition, workspace: Path) -> None:
    assert stale_evidence_outcome(ambition, workspace) == "EVIDENCE_HASH_MISMATCH"


@pytest.mark.parametrize(
    ("output", "code"),
    [
        ("../outside.json", "SCOPE_ESCAPE"),
        ("nested/../../outside.json", "SCOPE_ESCAPE"),
        ("..", "SCOPE_ESCAPE"),
        # Still inside the root after resolution, but parent traversal is refused for portability.
        ("nested/../evidence.txt", "SCOPE_ESCAPE"),
        ("nested\\file.json", "PATH_NOT_PORTABLE"),
        ("C" + ":/outside.json", "PATH_NOT_PORTABLE"),
        ("", "TEXT_INVALID"),
    ],
)
def test_path_escape_and_non_portable_scope_paths_are_refused(ambition, workspace: Path, output: str, code: str) -> None:
    task = sample_task()
    task["scope"]["outputs"] = [output]
    with pytest.raises(ambition.Refusal, match="^" + code + "$"):
        ambition.build_brief(task, workspace)


def test_symlink_resolving_outside_the_root_is_refused(ambition, workspace: Path, tmp_path: Path) -> None:
    target = tmp_path / "elsewhere.txt"
    target.write_bytes(EVIDENCE)
    try:
        (workspace / "link.txt").symlink_to(target)
    except OSError as error:
        pytest.skip("symlink creation unavailable: " + str(error))
    task = sample_task()
    task["scope"]["inputs"].append("link.txt")
    with pytest.raises(ambition.Refusal, match="^SCOPE_ESCAPE$"):
        ambition.build_brief(task, workspace)


def test_undeclared_evidence_input_is_refused(ambition, workspace: Path) -> None:
    task = sample_task()
    task["scope"]["inputs"] = []
    with pytest.raises(ambition.Refusal, match="^UNDECLARED_INPUT$"):
        ambition.build_brief(task, workspace)


@pytest.mark.parametrize("verdict", ["ambiguous", "unknown"])
def test_ambiguous_sensor_state_withdraws_the_proposal_and_escalates(ambition, workspace: Path, verdict: str) -> None:
    task = sample_task()
    task["sensor"]["verdict"] = verdict
    brief = ambition.build_brief(task, workspace)
    assert brief["status"] == "needs_review"
    assert brief["proposed_selection"] is None
    assert brief["escalation"] == {"required": True, "target": "main_llm", "reasons": ["sensor_" + verdict]}


def test_missing_option_evidence_escalates(ambition, workspace: Path) -> None:
    task = sample_task()
    task["alternatives"][0]["evidence"] = []
    brief = ambition.build_brief(task, workspace)
    assert brief["status"] == "needs_review"
    assert brief["missing_evidence_for"] == ["altitude"]
    assert "missing_evidence" in brief["escalation"]["reasons"]
    assert brief["proposed_selection"] is None


@pytest.mark.parametrize(
    "payload",
    [
        pytest.param(b'{"x":1,"x":2}', id="duplicate-key"),
        pytest.param(b'{"x":NaN}', id="nonfinite"),
        pytest.param(b'{"schema_version":' + b"1" * 5000 + b"}", id="oversized-integer"),
        pytest.param(b"\xff\xfe", id="invalid-utf8"),
        pytest.param(b"[]x", id="trailing-garbage"),
    ],
)
def test_malformed_json_is_refused_not_crashed(ambition, payload: bytes) -> None:
    with pytest.raises(ambition.Refusal):
        ambition.parse(payload)


def break_schema_version(task):
    task["schema_version"] = True


def break_goal_surrogate(task):
    task["goal"] = "\ud800"


def break_alternative_count(task):
    task["alternatives"].pop()


def break_duplicate_dimension(task):
    task["alternatives"][1]["dimension"] = "altitude"


def break_extra_key(task):
    task["unexpected"] = 1


def break_selection(task):
    task["selection"] = "not-an-option"


@pytest.mark.parametrize(
    ("mutate", "code"),
    [
        (break_schema_version, "SCHEMA_VERSION_INVALID"),
        (break_goal_surrogate, "TEXT_INVALID"),
        (break_alternative_count, "LIST_INVALID"),
        (break_duplicate_dimension, "DIMENSION_INVALID"),
        (break_extra_key, "OBJECT_KEYS_INVALID"),
        (break_selection, "SELECTION_INVALID"),
    ],
)
def test_schema_violations_are_refused_with_their_own_code(ambition, workspace: Path, mutate, code: str) -> None:
    task = copy.deepcopy(sample_task())
    mutate(task)
    with pytest.raises(ambition.Refusal, match="^" + code + "$"):
        ambition.build_brief(task, workspace)


# ---------------------------------------------------------------- judge receipt

def judged_task(ambition, root: Path, **overrides) -> dict:
    task = sample_task()
    task["scope"]["inputs"].append("judge.json")
    receipt = {
        "input_digest": ambition.build_brief(task, root)["input_digest"],
        "selected_id": "depth", "verdict": "pass", "reviewer": "outside-reviewer", "composer": "composer",
    }
    receipt.update(overrides)
    raw = ambition.canonical(receipt).encode("utf-8")
    (root / "judge.json").write_bytes(raw)
    task["judge"] = {"path": "judge.json", "sha256": hashlib.sha256(raw).hexdigest()}
    return task


def test_judge_receipt_is_bound_to_the_input_and_never_authenticated(ambition, workspace: Path) -> None:
    task = judged_task(ambition, workspace)
    brief = ambition.build_brief(task, workspace)
    assert brief["judge"]["status"] == "reported_pass"
    assert brief["judge"]["identity_authentication"] == "not_run"
    assert brief["judge"]["source"] == "caller_supplied_receipt"
    task["goal"] = "A different goal"
    with pytest.raises(ambition.Refusal, match="^STALE_JUDGE_INPUT$"):
        ambition.build_brief(task, workspace)


def test_judge_receipt_edge_cases(ambition, workspace: Path) -> None:
    failed = ambition.build_brief(judged_task(ambition, workspace, verdict="fail"), workspace)
    assert failed["status"] == "needs_review" and failed["proposed_selection"] is None
    assert "judge_reported_fail" in failed["escalation"]["reasons"]
    with pytest.raises(ambition.Refusal, match="^SELF_JUDGE$"):
        ambition.build_brief(judged_task(ambition, workspace, reviewer="same", composer="same"), workspace)
    tampered = judged_task(ambition, workspace)
    tampered["judge"]["sha256"] = "0" * 64
    with pytest.raises(ambition.Refusal, match="^JUDGE_HASH_MISMATCH$"):
        ambition.build_brief(tampered, workspace)


# ---------------------------------------------------------------- upstream pins

def test_upstream_constants_are_preserved(ambition) -> None:
    assert dict(ambition.PINS) == UPSTREAM_PINS
    assert ambition.COMMIT == UPSTREAM_COMMIT
    assert ambition.UPSTREAM == UPSTREAM_URL


def test_upstream_pair_is_optional_and_checked(ambition, workspace: Path, monkeypatch) -> None:
    unchecked = ambition.build_brief(sample_task(), workspace)
    assert unchecked["upstream"] == {"status": "not_run", "repository": UPSTREAM_URL, "commit": UPSTREAM_COMMIT}
    with pytest.raises(ambition.Refusal, match="^UPSTREAM_PAIR_REQUIRED$"):
        ambition.build_brief(sample_task(), workspace, upstream_license="evidence.txt")
    with pytest.raises(ambition.Refusal, match="^UPSTREAM_HASH_MISMATCH$"):
        ambition.build_brief(sample_task(), workspace, upstream_skill="evidence.txt", upstream_license="evidence.txt")
    # Positive path with stand-in bytes: proves the comparison logic only, never the upstream bytes.
    (workspace / "skill.bin").write_bytes(b"one")
    (workspace / "license.bin").write_bytes(b"two")
    monkeypatch.setitem(ambition.PINS, "skill", hashlib.sha256(b"one").hexdigest())
    monkeypatch.setitem(ambition.PINS, "license", hashlib.sha256(b"two").hexdigest())
    checked = ambition.build_brief(sample_task(), workspace, upstream_skill="skill.bin", upstream_license="license.bin")
    assert checked["upstream"]["status"] == "bytes_match_pin"


# ---------------------------------------------------------------- one decisive refusal mutation

def load_variant(module, transform) -> types.ModuleType:
    source = Path(module.__file__).read_text(encoding="utf-8")
    changed = transform(source)
    assert changed != source, "mutation did not change the module"
    variant = types.ModuleType("ambition_variant")
    exec(compile(changed, "ambition_variant", "exec"), variant.__dict__)
    return variant


def test_removing_the_stale_hash_refusal_is_detected(ambition, workspace: Path) -> None:
    source = Path(ambition.__file__).read_text(encoding="utf-8")
    assert source.count(STALE_GUARD) == 1
    assert stale_evidence_outcome(ambition, workspace) == "EVIDENCE_HASH_MISMATCH"
    mutant = load_variant(ambition, lambda text: text.replace(STALE_GUARD, "pass"))
    # Without the refusal, bytes that no longer match their hash are silently accepted as a draft.
    assert stale_evidence_outcome(mutant, workspace) == "draft"


# ---------------------------------------------------------------- skill registration and packaging

def skill_trees() -> tuple[Path, Path]:
    return REPO_ROOT / "skills", PACKAGE_DIR / "resources" / "skills"


def test_ambition_is_an_explicit_optional_skill_with_an_alias() -> None:
    from patchwork_os.skills_registry import OPTIONAL_SKILLS, REQUIRED_CORE_SKILLS, resolve_skill_id

    assert "pwos-ambition" in OPTIONAL_SKILLS
    assert "pwos-ambition" not in REQUIRED_CORE_SKILLS
    assert resolve_skill_id("ambition") == "pwos-ambition"
    assert resolve_skill_id("/pwos-ambition") == "pwos-ambition"
    for skill in REQUIRED_CORE_SKILLS:
        assert resolve_skill_id(skill.removeprefix("pwos-")) == skill
    with pytest.raises(KeyError):
        resolve_skill_id("pwos-ambitious")


def test_both_skill_trees_match_the_registry_and_each_other() -> None:
    from patchwork_os.skills_registry import OPTIONAL_SKILLS, REQUIRED_CORE_SKILLS, validate_skills_directory

    registered = REQUIRED_CORE_SKILLS + OPTIONAL_SKILLS
    canonical, packaged = skill_trees()
    for tree in (canonical, packaged):
        report = validate_skills_directory(tree)
        assert report["valid"] is True, tree
        assert report["missing_core_skills"] == [] and report["missing_optional_skills"] == []
        assert sorted(report["skills"]) == sorted(registered)
        index = (tree / "INDEX.md").read_text(encoding="utf-8")
        assert f"{len(REQUIRED_CORE_SKILLS)} core" in index and f"{len(OPTIONAL_SKILLS)} optional" in index
        for skill in registered:
            alias = skill.removeprefix("pwos-")
            assert f"| {skill} | {alias} |" in index, skill
    assert (canonical / "INDEX.md").read_bytes() == (packaged / "INDEX.md").read_bytes()
    for skill in OPTIONAL_SKILLS:
        assert (canonical / skill / "SKILL.md").read_bytes() == (packaged / skill / "SKILL.md").read_bytes()


def test_ambition_skill_states_its_order_and_invocation_rule() -> None:
    text = (skill_trees()[0] / "pwos-ambition" / "SKILL.md").read_text(encoding="utf-8")
    lowered = text.lower()
    assert "explicit invocation only" in lowered
    assert "workflow" in lowered and "graph" in lowered and "independent judge" in lowered
    assert "pwos --root" in text and "python -m patchwork_os.ambition" in text
    assert text.index("Gather Evidence") < text.index("Run the Brief") < text.index("Independent Judge")


# ---------------------------------------------------------------- documentation and notices

def test_readme_documents_invocation_attribution_and_honest_limits() -> None:
    from patchwork_os.skills_registry import OPTIONAL_SKILLS, REQUIRED_CORE_SKILLS

    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    assert f"{len(REQUIRED_CORE_SKILLS)} core" in readme and f"{len(OPTIONAL_SKILLS)} optional" in readme
    for needle in (
        "pwos --root", "ambition --task", "python -m patchwork_os.ambition",
        "RoboNuggets/be-ambitious", UPSTREAM_COMMIT, "Felix Rieseberg",
        "does not generate", "does not authenticate", "does not execute", "does not enforce",
    ):
        assert needle in readme, needle
    assert "Apache License 2.0" in readme


def test_notices_attribute_upstream_without_relicensing() -> None:
    notices = (REPO_ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    assert "RoboNuggets/be-ambitious" in notices and UPSTREAM_COMMIT in notices
    assert "Felix Rieseberg" in notices
    assert "Copyright (c) 2026 Context Graph Engine contributors" in notices
    assert "Apache License" in (REPO_ROOT / "LICENSE").read_text(encoding="utf-8")[:200]


def test_new_content_carries_no_internal_identifiers() -> None:
    internal = [part + rest for part, rest in (("Aur", "genta"), ("au", "gi-"), ("WT", "BA"), ("Drop", "box"), ("me", "sot"))]
    drive_path = re.compile(r"(?<![A-Za-z])[A-Za-z]:[\\/]")
    canonical, packaged = skill_trees()
    files = [
        PACKAGE_DIR / "ambition.py", Path(__file__),
        canonical / "pwos-ambition" / "SKILL.md", packaged / "pwos-ambition" / "SKILL.md",
        canonical / "INDEX.md", packaged / "INDEX.md",
        REPO_ROOT / "README.md", REPO_ROOT / "THIRD_PARTY_NOTICES.md",
    ]
    for path in files:
        text = path.read_text(encoding="utf-8")
        for token in internal:
            assert token.lower() not in text.lower(), (path.name, token)
        assert drive_path.search(text) is None, path.name
