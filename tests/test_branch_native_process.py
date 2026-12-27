import json
from pathlib import Path
import subprocess
import sys

import pytest
from test_branch_recovery_process import env

PROBE=Path(__file__).resolve().parents[1]/'docs/experiments/native-relation-intake/probe.py'


@pytest.mark.parametrize('phase',['source','pending','output'])
def test_real_native_process_recovery(tmp_path,phase):
    out=tmp_path/'proof'
    result=subprocess.run([sys.executable,'-B',str(PROBE),'--output-dir',str(out),'--case',phase],
        env=env(tmp_path),cwd=tmp_path,text=True,capture_output=True,timeout=45)
    assert result.returncode==0,result.stderr
    case=json.loads((out/'results.json').read_bytes())['cases'][phase]
    assert case['killed_returncode']==-9
    assert case['original_connections']==10 and case['standalone_connections']==5
    assert case['inline_connections']==5 and case['candidate_files']==1
    assert case['candidate_bytes_match_baseline'] and case['exact_original_fields_preserved']
    assert case['source_bytes_preserved'] and case['default_state_untouched']
    assert case['pending_links']==0
    if phase=='output':
        assert case['recovery_graph_work']==0 and case['accepted_inode_mtime_preserved']


def test_native_probe_does_not_replace_existing_output(tmp_path):
    out=tmp_path/'foreign';out.mkdir();(out/'keep').write_bytes(b'preserve')
    result=subprocess.run([sys.executable,'-B',str(PROBE),'--output-dir',str(out)],
        env=env(tmp_path),cwd=tmp_path,capture_output=True,timeout=15)
    assert result.returncode!=0
    assert [p.name for p in out.iterdir()]==['keep'] and (out/'keep').read_bytes()==b'preserve'
