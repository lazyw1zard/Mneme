import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


PROBE = Path(__file__).resolve().parents[1] / 'docs/experiments/durable-branch-work/probe.py'


def env(root):
    return {'PATH': os.environ.get('PATH', ''), 'LANG': 'C.UTF-8',
            'PYTHONPATH': str(PROBE.parents[3]/'src'), 'PYTHONDONTWRITEBYTECODE': '1',
            'HOME': str(root/'home'), 'XDG_STATE_HOME': str(root/'xdg-state'),
            'XDG_CONFIG_HOME': str(root/'xdg-config'), 'MNEME_STATE_DIR': str(root/'unused-state'),
            'MNEME_CONFIG': str(root/'unused-config.toml'), 'TMPDIR': str(root)}


@pytest.mark.parametrize('phase', ['source', 'pending', 'output'])
def test_owned_process_is_really_killed_and_recovered(tmp_path, phase):
    output = tmp_path/'proof'
    result = subprocess.run([sys.executable, '-B', str(PROBE), '--output-dir', str(output),
                             '--case', phase], env=env(tmp_path), cwd=tmp_path,
                            text=True, capture_output=True, timeout=40)
    assert result.returncode == 0, result.stderr
    data = json.loads((output/'results.json').read_text())
    case = data['cases'][phase]
    assert case['killed_returncode'] == -9
    assert case['candidate_bytes_match_baseline'] is True
    assert case['graph_inspection_units_match_baseline'] is True
    assert case['source_unchanged_after_recovery'] is True
    assert case['final_pending_links'] == 0
    assert case['candidate_files'] == 1
    if phase == 'output':
        assert case['recovery_graph_work'] == 0
        assert case['accepted_file_bytes_preserved'] is True


def test_open_race_to_fifo_does_not_block_or_publish(tmp_path):
    from test_branch_recovery import fresh
    source, root, work = fresh(tmp_path, count=1)
    code = '''
import os, sys
from pathlib import Path
import mnion.branch_recovery as mod
source, root = map(Path, sys.argv[1:])
work = mod.DurableBranchWork.open(root, source_path=source,
    scopes=['review_00000000000000000000000000000001:mnion:1'])
original = os.open
opens = []
def changed(path, flags, *args, **kwargs):
    if str(path) == str(source):
        opens.append(path)
        if len(opens) == 2:
            source.rename(source.with_name('preserved-input'))
            os.mkfifo(source)
    return original(path, flags, *args, **kwargs)
os.open = changed
try:
    work.reconcile()
except (ValueError, OSError):
    assert list((root/'records').iterdir()) == []
else:
    raise AssertionError('Changed descriptor source was accepted')
print('nonblocking rejection before receipt')
'''
    result = subprocess.run([sys.executable, '-B', '-c', code, str(source), str(root)],
                            env=env(tmp_path), cwd=tmp_path, text=True,
                            capture_output=True, timeout=3)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == 'nonblocking rejection before receipt'


def test_probe_rejects_existing_output_before_touching_it(tmp_path):
    output = tmp_path/'existing'
    output.mkdir()
    sentinel = output/'foreign'
    sentinel.write_bytes(b'preserve')
    result = subprocess.run([sys.executable, '-B', str(PROBE), '--output-dir', str(output)],
                            env=env(tmp_path), cwd=tmp_path, capture_output=True, timeout=15)
    assert result.returncode != 0
    assert list(output.iterdir()) == [sentinel]
    assert sentinel.read_bytes() == b'preserve'
