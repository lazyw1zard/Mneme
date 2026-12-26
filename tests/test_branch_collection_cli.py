"""Exercise the explicit offline boundary, not the live MCP or memory store."""
import copy
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest
from test_branch_collection import api, chain, link, route, CountingSource


def test_checkpoint_publishes_valid_new_json_and_never_replaces_existing_file(tmp_path):
    source, _ = chain(12)
    result = api().collect_slice(source, route(1), budget=2)
    output = tmp_path / 'first.json'
    api().write_checkpoint(output, result)
    before = output.read_bytes()
    assert json.loads(before) == result
    with pytest.raises(FileExistsError):
        api().write_checkpoint(output, dict(result, status='not a real result'))
    assert output.read_bytes() == before
    assert list(tmp_path.iterdir()) == [output]


def test_failed_checkpoint_publication_leaves_no_partial_result_or_temp(tmp_path, monkeypatch):
    module = api()
    source, _ = chain(12)
    result = module.collect_slice(source, route(1), budget=2)
    def failure(*args, **kwargs):
        raise OSError('deliberate neutral publish failure')
    monkeypatch.setattr(os, 'link', failure)
    with pytest.raises(OSError):
        module.write_checkpoint(tmp_path / 'new.json', result)
    assert not list(tmp_path.iterdir())


def run_cli(args, canary):
    project = Path(__file__).resolve().parents[1]
    env = dict(os.environ, PYTHONPATH=str(project / 'src'), MNEME_STATE_DIR=str(canary))
    return subprocess.run([sys.executable, '-m', 'mnion.branch_collection', *args],
                          cwd=project, env=env, text=True, capture_output=True, timeout=15)


def test_cli_neutral_export_resumes_across_processes_without_live_store_writes(tmp_path):
    records = [link(i, i, i+1) for i in range(1, 21)]
    routes = [route(i) for i in range(1, 22)]
    export = tmp_path / 'neutral.json'
    export.write_text(json.dumps({'format': 1, 'item_routes': routes, 'connections': records}))
    canary = tmp_path / 'not-a-live-store'
    canary.mkdir()
    marker = canary / 'unchanged'
    marker.write_text('The explicit collector must not discover this directory.')
    state = None
    result = None
    for n in range(40):
        output = tmp_path / f'slice-{n}.json'
        args = ['--input', str(export), '--seed', route(1), '--budget', '2', '--output', str(output)]
        if state is not None:
            args += ['--cursor', str(state)]
        process = run_cli(args, canary)
        assert process.returncode == 0, process.stderr
        assert output.exists(), 'CLI must publish a real checkpoint'
        result = json.loads(output.read_text())
        assert json.loads(process.stdout)['status'] == result['status']
        state = output
        if result['status'] == 'ready':
            break
        assert result['status'] == 'pending'
    assert result is not None and result['status'] == 'ready'
    single = api().collect_slice(CountingSource(routes, records), route(1), budget=256)
    assert result['links'] == single['links']
    assert result['cursor'] == single['cursor']
    assert list(canary.iterdir()) == [marker]
    assert marker.read_text() == 'The explicit collector must not discover this directory.'


def test_cli_requires_explicit_input_and_refuses_overwriting_it(tmp_path):
    process = run_cli([], tmp_path / 'never-opened')
    assert process.returncode != 0
    export = tmp_path / 'neutral.json'
    export.write_text(json.dumps({'format': 1, 'item_routes': [route(1)], 'connections': []}))
    original = export.read_bytes()
    process = run_cli(['--input', str(export), '--seed', route(1), '--output', str(export)], tmp_path / 'never-opened')
    assert process.returncode != 0
    assert export.read_bytes() == original


def test_page_requires_typed_retained_records_not_unvalidated_dicts():
    module = api()
    source, _ = chain(12)
    class Raw:
        revision = source.revision
        has_item = source.has_item
        def incident_page(self, item_route, offset, limit):
            return module.LinkPage((link(1, 1, 2),), None)
    with pytest.raises(ValueError, match='page'):
        module.collect_slice(Raw(), route(1), budget=1)


def test_oversized_checkpoint_record_is_rejected_before_hashing_it(monkeypatch):
    module = api()
    source, _ = chain(12)
    result = module.collect_slice(source, route(1), budget=1)
    damaged = copy.deepcopy(result['cursor'])
    damaged['links'][0]['relation_summary'] = 'x' * 1201
    def no_hash(value):
        raise AssertionError('Oversized payload must be rejected before hashing')
    monkeypatch.setattr(module, '_digest', no_hash)
    with pytest.raises(ValueError):
        module.collect_slice(source, route(1), budget=1, cursor=damaged)
