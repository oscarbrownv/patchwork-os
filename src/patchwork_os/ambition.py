# SPDX-License-Identifier: Apache-2.0
"""Deterministic, evidence-bound ambition briefs. No model or action execution."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

MAX_BYTES = 1048576
DIMS = frozenset({'altitude', 'depth', 'range'})
PINS = {
    'skill': 'b180b90b55f1bb3b6100a9558929480197e3c1c68b59de7d96b00f7ca2ec3c5b',
    'license': '210b65e17b4241e0fa3e952d1dde87d40fa7f89c62b237483e6c39870b45e550',
}
UPSTREAM = 'https://github.com/robonuggets/be-ambitious'
COMMIT = 'dc116a3ebd8cf772e4d0930626f67369bd60399d'


class Refusal(ValueError):
    pass


def require(condition, code):
    if not condition:
        raise Refusal(code)


def shape(value, required, optional=()):
    require(type(value) is dict, 'OBJECT_REQUIRED')
    require(set(required) <= set(value) <= set(required) | set(optional), 'OBJECT_KEYS_INVALID')


def text(value):
    require(type(value) is str and 0 < len(value.strip()) <= 4096, 'TEXT_INVALID')
    require('\x00' not in value, 'TEXT_INVALID')
    try:
        value.encode('utf-8')
    except UnicodeEncodeError as error:
        raise Refusal('TEXT_INVALID') from error
    return value


def sequence(value, minimum=0, maximum=64):
    require(type(value) is list and minimum <= len(value) <= maximum, 'LIST_INVALID')
    return value


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def digest_text(value):
    require(type(value) is str and re.fullmatch('[0-9a-f]{64}', value) is not None, 'DIGEST_INVALID')
    return value


def bounded_bytes(path):
    try:
        with Path(path).open('rb') as stream:
            data = stream.read(MAX_BYTES + 1)
    except OSError as error:
        raise Refusal('FILE_UNREADABLE') from error
    require(len(data) <= MAX_BYTES, 'FILE_TOO_LARGE')
    return data


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, 'DUPLICATE_JSON_KEY')
        result[key] = value
    return result


def parse(data):
    def reject_constant(value):
        raise Refusal('NONFINITE_JSON')
    try:
        return json.loads(data.decode('utf-8'), object_pairs_hook=unique_object, parse_constant=reject_constant)
    except Refusal:
        raise
    except (UnicodeError, ValueError, RecursionError) as error:
        raise Refusal('JSON_INVALID') from error


def contained(root, relative):
    text(relative)
    require('\\' not in relative and ':' not in relative, 'PATH_NOT_PORTABLE')
    path = Path(relative)
    require(not path.is_absolute() and '..' not in path.parts, 'SCOPE_ESCAPE')
    try:
        resolved = (root / path).resolve()
        require(resolved.is_relative_to(root), 'SCOPE_ESCAPE')
    except (OSError, RuntimeError) as error:
        raise Refusal('PATH_UNRESOLVABLE') from error
    return resolved


def pin_upstream(root, skill=None, license=None):
    require((skill is None) == (license is None), 'UPSTREAM_PAIR_REQUIRED')
    if skill is None:
        return {'status': 'not_run', 'repository': UPSTREAM, 'commit': COMMIT}
    observed = {}
    for kind, relative in [('skill', skill), ('license', license)]:
        actual = digest(bounded_bytes(contained(root, relative)))
        require(actual == PINS[kind], 'UPSTREAM_HASH_MISMATCH')
        observed[kind] = {'path': relative, 'sha256': actual}
    return {'status': 'bytes_match_pin', 'repository': UPSTREAM, 'commit': COMMIT, 'files': observed}


def build_brief(task, root, *, upstream_skill=None, upstream_license=None):
    root = Path(root).resolve()
    require(root.is_dir(), 'ROOT_NOT_DIRECTORY')
    shape(task, {'schema_version', 'task_id', 'goal', 'scope', 'alternatives', 'sensor'}, {'selection', 'judge'})
    require(type(task['schema_version']) is int and task['schema_version'] == 1, 'SCHEMA_VERSION_INVALID')
    for key in ['task_id', 'goal']:
        text(task[key])
    shape(task['scope'], {'inputs', 'outputs'})
    inputs = sequence(task['scope']['inputs'])
    outputs = sequence(task['scope']['outputs'])
    for relative in inputs + outputs:
        contained(root, relative)
    require(len(inputs) == len(set(inputs)) and len(outputs) == len(set(outputs)), 'DUPLICATE_SCOPE_PATH')
    shape(task['sensor'], {'verdict', 'reason'})
    require(task['sensor']['verdict'] in ('clear', 'ambiguous', 'unknown'), 'SENSOR_VERDICT_INVALID')
    text(task['sensor']['reason'])
    evidence = {}
    options = []
    ids = set()
    dimensions = set()
    missing = []
    for item in sequence(task['alternatives'], 3, 3):
        shape(item, {'id', 'dimension', 'proposal', 'criterion', 'method', 'evidence'})
        for key in ['id', 'dimension', 'proposal', 'criterion', 'method']:
            text(item[key])
        require(item['id'] not in ids, 'DUPLICATE_OPTION')
        require(item['dimension'] in DIMS and item['dimension'] not in dimensions, 'DIMENSION_INVALID')
        ids.add(item['id'])
        dimensions.add(item['dimension'])
        refs = sequence(item['evidence'])
        if not refs:
            missing.append(item['id'])
        for ref in refs:
            shape(ref, {'path', 'sha256'})
            relative = text(ref['path'])
            require(relative in inputs, 'UNDECLARED_INPUT')
            expected = digest_text(ref['sha256'])
            actual = digest(bounded_bytes(contained(root, relative)))
            require(actual == expected, 'EVIDENCE_HASH_MISMATCH')
            require(relative not in evidence or evidence[relative] == actual, 'EVIDENCE_CHANGED_DURING_READ')
            evidence[relative] = actual
        options.append(dict(item))
    selection = task.get('selection')
    require(selection is None or (type(selection) is str and selection in ids), 'SELECTION_INVALID')
    input_digest = digest(canonical({k: v for k, v in task.items() if k != 'judge'}).encode('utf-8'))
    judge = {'status': 'not_run', 'identity_authentication': 'not_run'}
    if 'judge' in task:
        shape(task['judge'], {'path', 'sha256'})
        ref = task['judge']
        relative = text(ref['path'])
        require(relative in inputs, 'UNDECLARED_JUDGE_INPUT')
        data = bounded_bytes(contained(root, relative))
        actual = digest(data)
        require(actual == digest_text(ref['sha256']), 'JUDGE_HASH_MISMATCH')
        receipt = parse(data)
        shape(receipt, {'input_digest', 'selected_id', 'verdict', 'reviewer', 'composer'})
        require(receipt['input_digest'] == input_digest, 'STALE_JUDGE_INPUT')
        require(selection is not None and receipt['selected_id'] == selection, 'JUDGE_SELECTION_MISMATCH')
        require(receipt['verdict'] in ('pass', 'fail'), 'JUDGE_VERDICT_INVALID')
        require(text(receipt['reviewer']) != text(receipt['composer']), 'SELF_JUDGE')
        judge = {'status': 'reported_' + receipt['verdict'], 'receipt': {'path': relative, 'sha256': actual},
                 'identity_authentication': 'not_run', 'source': 'caller_supplied_receipt'}
    upstream = pin_upstream(root, upstream_skill, upstream_license)
    reasons = []
    if task['sensor']['verdict'] != 'clear':
        reasons.append('sensor_' + task['sensor']['verdict'])
    if missing:
        reasons.append('missing_evidence')
    if judge['status'] == 'reported_fail':
        reasons.append('judge_reported_fail')
    proposed = None if reasons else selection
    references = [{'path': key, 'sha256': value} for key, value in sorted(evidence.items())]
    procedure = [{'dimension': item['dimension'], 'proposal': item['proposal'], 'method': item['method'],
                  'pass_criterion': item['criterion'], 'evidence': item['evidence']} for item in options]
    prompt = '\n'.join([
        'Task: ' + task['goal'],
        'Keep the declared inputs and outputs; do not expand permissions or execute this brief automatically.',
        *[item['dimension'] + ': ' + item['proposal'] + ' Method: ' + item['method'] + ' Pass: ' + item['criterion'] for item in options],
        'Use an independent observable judge. Missing evidence or ambiguity requires main-agent review.'
    ])
    return {
        'schema_version': 'bounded-ambition-brief-v1', 'task_id': task['task_id'], 'input_digest': input_digest,
        'status': 'needs_review' if reasons else 'draft', 'scope': task['scope'], 'alternatives': procedure,
        'proposed_selection': proposed, 'selection_authority': 'caller_proposal_only',
        'escalation': {'required': bool(reasons), 'target': 'main_llm' if reasons else None, 'reasons': reasons},
        'missing_evidence_for': missing, 'judge': judge, 'upstream': upstream, 'rewritten_prompt': prompt,
        'fable': {
            '3xpr': {'plan': procedure, 'purpose': task['goal'], 'procedure': 'Validate declared inputs, then emit a reviewable brief.',
                     'reason': 'Improve outcome, evidence quality and methods within the existing scope.',
                     'reference': references, 'result': 'Brief only; task execution and independent acceptance are not_run.'},
            'frr': {'forward': 'task-to-options mapping emitted', 'reverse': references, 'roundtrip': 'not_run'},
            'knowledge': {'kk': references, 'ku': ['Judge identity and actual task outcome are unverified.'],
                          'uk': ['Caller proposals may omit a better method.'], 'uu': ['Unenumerated failure modes require observation.']},
            'no_tradeoff': ['No scope expansion', 'No invented measurement', 'No automatic task execution', 'No judge identity claim']
        },
        'runtime_acceptance': 'not_run', 'learning_acceptance': 'not_run',
        'limits': ['Containment checks declared file references, not process permissions or all filesystem access.',
                   'Hash matches attest bytes at read time, not provenance, truth or a filesystem snapshot.',
                   'Alternatives, sensor verdict and identities are caller supplied; no local model was invoked.']
    }


def add_arguments(parser):
    """Register the task and optional upstream-pair flags shared by every consumer."""
    parser.add_argument('--task', required=True, help='Task JSON path, relative to the evidence root.')
    parser.add_argument('--upstream-skill', help='Optional upstream skill file, relative to the evidence root; needs --upstream-license.')
    parser.add_argument('--upstream-license', help='Optional upstream license file, relative to the evidence root; needs --upstream-skill.')


def execute(root, task, upstream_skill=None, upstream_license=None):
    """Return (exit_code, one JSON line). Never raises for a refusal and never touches a backend."""
    try:
        resolved = Path(root).resolve()
        data = parse(bounded_bytes(contained(resolved, task)))
        result = build_brief(data, resolved, upstream_skill=upstream_skill, upstream_license=upstream_license)
    except (Refusal, OSError, RecursionError) as error:
        reason = str(error) if isinstance(error, Refusal) else type(error).__name__
        return 2, canonical({'status': 'refused', 'reason': reason})
    return 0, canonical(result)


def emit(line):
    """Write one UTF-8 line to stdout whatever the console encoding, so non-ASCII text cannot crash the run."""
    stream = sys.stdout
    if stream is None:
        return
    data = (line + '\n').encode('utf-8')
    buffer = getattr(stream, 'buffer', None)
    if buffer is None:
        stream.write(line + '\n')
        stream.flush()
        return
    stream.flush()
    buffer.write(data)
    buffer.flush()


def main(argv=None):
    parser = argparse.ArgumentParser(prog='python -m patchwork_os.ambition', description=__doc__)
    parser.add_argument('--root', required=True, help='Evidence root; every declared path must stay inside it.')
    add_arguments(parser)
    args = parser.parse_args(argv)
    code, line = execute(args.root, args.task, args.upstream_skill, args.upstream_license)
    emit(line)
    return code


if __name__ == '__main__':
    sys.exit(main())
