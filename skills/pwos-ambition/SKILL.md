---
name: pwos-ambition
alias: ambition
description: "Use only on explicit request, after workflow and graph evidence has been gathered, to turn a caller-supplied task, three alternatives (altitude, depth, range) and hash-bound evidence into one reviewable ambition brief that an independent judge then checks."
category: bounded-ambition-briefing
tier: tier-1-epistemic-gate
paradigms:
  - meta-prompting
  - graph-prompting
  - prompt-flow
license: Apache-2.0
---

# Ambition Skeleton Procedure

## Overview

Bounded ambition briefing for a task whose scope is already known. Altitude improves the desired outcome, depth improves the evidence and the methods, and range adds one useful outside discipline. The caller supplies the three alternatives. The brief does not impersonate an expert, does not call a model and does not run the task. It validates the supplied task, binds every evidence reference to a SHA-256 digest and prints one reviewable JSON brief, which is a `draft`, or `needs_review` when anything is ambiguous or unproven.

This is explicit invocation only. Setup, hooks, other procedures and any pipeline never run it on their own, and it adds no background process or permission. It is not one of the core procedures and is never a setup prerequisite.

The altitude, depth and range framing follows RoboNuggets/be-ambitious at commit dc116a3ebd8cf772e4d0930626f67369bd60399d. The upstream framework credits Felix Rieseberg. The upstream skill and its license stay separate and unchanged, and this procedure reproduces neither.

## Invariants

1. Explicit invocation only: a person or an explicitly named step asks for the brief; it is never a side effect of another command.
2. Caller proposals only: the three alternatives, the sensor verdict and any selection come from the caller, and the brief marks the selection authority as `caller_proposal_only`.
3. Evidence is hash-bound: every evidence path is declared in `scope.inputs`, and bytes that no longer match their recorded SHA-256 are refused, never silently accepted.
4. Ambiguity escalates: an `ambiguous` or `unknown` sensor verdict, an option without evidence or a reported judge failure withdraws the proposed selection and escalates to the main model.
5. A zero exit is a draft, never a pass. Roundtrip, runtime acceptance and learning acceptance stay `not_run` until separately observed.
6. Determinism: identical inputs produce byte-identical output, and the only side effect is one line on stdout.

## Skeleton Procedure (Ordered Stages)

### Stage 1: Gather Evidence

Collect workflow and graph evidence before any briefing: the plan, run or ticket records for the task, and a code or document graph lookup of the files involved. Record each source path with its SHA-256. Evidence that is not found stays absent; it is never inferred.

### Stage 2: Declare Scope

Choose one evidence root. List every input and output as a path relative to it. Each evidence file, and the judge receipt if there is one, must appear in `scope.inputs`. Absolute paths, backslashes, drive syntax and parent traversal are refused.

### Stage 3: Supply Three Alternatives

Write the task file with `schema_version` 1, `task_id`, `goal`, `scope`, exactly three `alternatives` and a `sensor`. Each alternative has one dimension (`altitude`, `depth` or `range`, each used once) plus `id`, `proposal`, `criterion`, `method` and `evidence` entries of path and lowercase SHA-256. The sensor has a `verdict` (`clear`, `ambiguous` or `unknown`) and a `reason`. An optional `selection` names one alternative as a proposal only.

### Stage 4: Run the Brief

Run exactly one of these forms; they print identical output.

```text
pwos --root EVIDENCE_ROOT ambition --task task.json
python -m patchwork_os.ambition --root EVIDENCE_ROOT --task task.json
```

Optionally add both `--upstream-skill` and `--upstream-license` (paths inside the root) to compare local copies with the recorded upstream byte pins; an absent pair reports `not_run`. The run creates no workspace and starts no provider or backend. Exit 0 prints a brief. Exit 2 prints a one-line refusal with a reason code such as `EVIDENCE_HASH_MISMATCH` or `SCOPE_ESCAPE`.

### Stage 5: Read the Result

Read the brief instead of trusting the exit code. `status` is `draft` or `needs_review`. `escalation` names the reasons and the target `main_llm`. `rewritten_prompt` restates the task and each pass criterion. The `fable` block carries 3xPR, FRR, KK/KU/UK/UU and no-tradeoff constraints, and `limits` lists what was not checked.

### Stage 6: Independent Judge

Obtain a verdict from a judge who did not compose the alternatives. The judge writes a receipt with `input_digest`, `selected_id`, `verdict` (`pass` or `fail`), `reviewer` and `composer`. List the receipt path in `scope.inputs` before computing the brief, then supply its path and SHA-256 under `judge` and run again. Changing the task or scope invalidates the receipt. A hash-matched receipt is reported as `reported_pass` or `reported_fail`, never as authenticated approval, and different reviewer and composer strings do not prove different people or processes.

## Artifacts and Verification Gates

- Inputs: the task JSON, the evidence files it names and, optionally, a judge receipt, all inside one evidence root.
- Output: one JSON line on stdout. Redirect it explicitly to keep it; nothing else is written.
- Gate: repeated runs on the same inputs are byte-identical, and changing any evidence byte yields a refusal (exit 2), not a quiet draft.
- Gate: a `draft` or `needs_review` brief accepts nothing. The judge receipt, the task outcome, runtime acceptance and learning acceptance are each `not_run` until observed.

## Hard Boundaries

- Does not generate proposals; the caller supplies all three alternatives.
- Does not authenticate the identity of the judge or of any reviewer.
- Does not execute a local model; the sensor verdict is caller supplied.
- Does not enforce runtime permissions. Containment checks declared file references only; it is not a sandbox, an access log or a filesystem snapshot, and a hash match attests bytes at read time only.
- Does not run the task or write files. Escalate to [evidence-gates](../pwos-evidence-gates/SKILL.md) before any artifact mutation.
- Never widen scope, invent a measurement or claim an outcome the evidence does not show.
