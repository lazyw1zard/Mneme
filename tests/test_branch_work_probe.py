import json
import os
from pathlib import Path
import subprocess
import sys


PROBE = Path(__file__).resolve().parents[1] / 'docs/experiments/coalesced-branch-work/probe.py'


def run(*args, cwd):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1',
               HOME=str(cwd / 'isolated-home'), XDG_STATE_HOME=str(cwd / 'xdg-state'),
               XDG_CONFIG_HOME=str(cwd / 'xdg-config'), MNEME_STATE_DIR=str(cwd / 'mneme-state'),
               MNEME_CONFIG=str(cwd / 'mneme-config.toml'))
    env['PYTHONPATH'] = str(PROBE.parents[3] / 'src')
    return subprocess.run([sys.executable, '-B', str(PROBE), *args], cwd=cwd,
                          env=env, text=True, capture_output=True, timeout=30)


def test_real_probe_writes_verified_neutral_results(tmp_path):
    output = tmp_path / 'new-probe'
    result = run('--output-dir', str(output), cwd=tmp_path)
    assert result.returncode == 0, result.stderr
    report = json.loads((output / 'results.json').read_text())
    assert report['burst']['packets'] == 1
    assert report['immediate']['packets'] == 10
    assert report['same_covered_input'] is True
    assert report['late_change_preserved'] is True
    assert report['post_publish_retry']['files'] == 1
    assert report['post_publish_retry']['same_bytes'] is True


def test_existing_output_directory_is_never_replaced(tmp_path):
    output = tmp_path / 'existing'
    output.mkdir()
    sentinel = output / 'foreign.txt'
    sentinel.write_bytes(b'preserve this evidence')
    result = run('--output-dir', str(output), cwd=tmp_path)
    assert result.returncode != 0
    assert sentinel.read_bytes() == b'preserve this evidence'
    assert list(output.iterdir()) == [sentinel]


def test_probe_requires_explicit_output(tmp_path):
    result = run(cwd=tmp_path)
    assert result.returncode != 0
    assert list(tmp_path.iterdir()) == []
