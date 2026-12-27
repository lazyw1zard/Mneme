import json
from pathlib import Path
import subprocess
import sys

import pytest
from test_branch_recovery_process import env

PROBE=Path(__file__).resolve().parents[1]/'docs/experiments/addressable-branch-mvp/probe.py'


@pytest.mark.parametrize('phase',['event','projection','ack','description'])
def test_owned_crash_recovers_same_head_and_late_correction(tmp_path,phase):
    out=tmp_path/'proof'
    run=subprocess.run([sys.executable,'-B',str(PROBE),'--output-dir',str(out),'--case',phase],
        env=env(tmp_path),cwd=tmp_path,text=True,capture_output=True,timeout=40)
    assert run.returncode==0,run.stderr
    result=json.loads((out/'results.json').read_bytes())['cases'][phase]
    assert result['killed_returncode']==-9
    assert result['same_logical_head'] and result['exact_grounds']
    assert result['source_bytes_preserved'] and result['default_state_untouched']
    assert result['retry_event_delta']==0 and result['pending_links']==0
    assert result['late_relation_uncovered']==1 and result['late_members_uncovered']==0
    assert result['cli_head_matches'] and result['selected_original_intact']


def test_proof_refuses_existing_destination(tmp_path):
    out=tmp_path/'existing';out.mkdir();(out/'keep').write_bytes(b'preserve')
    run=subprocess.run([sys.executable,'-B',str(PROBE),'--output-dir',str(out)],
        env=env(tmp_path),cwd=tmp_path,capture_output=True,timeout=15)
    assert run.returncode!=0
    assert {p.name:p.read_bytes() for p in out.iterdir()}=={'keep':b'preserve'}
