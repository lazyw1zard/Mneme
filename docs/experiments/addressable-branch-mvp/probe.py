"""Neutral native core -> recoverable branch/head; kills only owned children."""
import argparse
from dataclasses import asdict
import importlib.util
import json
import os
from pathlib import Path
import select
import signal
import subprocess
import sys

from mnion.branch_recovery import DurableBranchWork
from mnion.branches import BranchStore, service_branches
from mnion.config import load_mneme_config
from mnion.connections import append_connection
from mnion.read_model import get_item

# Reuse the explicit neutral fixture, never a live corpus or user-supplied module.
FIXTURE=Path(__file__).resolve().parents[1]/'native-relation-intake/probe.py'
spec=importlib.util.spec_from_file_location('neutral_native_fixture',FIXTURE)
assert spec is not None and spec.loader is not None
fixture=importlib.util.module_from_spec(spec);spec.loader.exec_module(fixture)
PHASES=('event','projection','ack','description')
TEXT='Neutral retained sequence formed through explicit relations.'


def marker(path):
    value=json.loads((path/'fixture.json').read_bytes())
    assert value['kind']=='neutral-branch-proof' and value['format']==1
    return value


def pair(path,name,create=False):
    scope=marker(path)['scope'];native=path/'native';root=path/name
    config=load_mneme_config(path/'absent-config.toml')
    if create:
        root.mkdir()
        work=DurableBranchWork.create(root/'work',source_path=native/'connections.jsonl',
            review_path=native/'reviews.jsonl',scopes=[scope],identity='1'*32,
            minimum_links=config.memory_branch.minimum_links)
        store=BranchStore.create(root/'branches',config=config,identity='2'*32,
            protected_paths=[native,work.root])
    else:
        work=DurableBranchWork.open(root/'work',source_path=native/'connections.jsonl',
            review_path=native/'reviews.jsonl',scopes=[scope])
        store=BranchStore.open(root/'branches',protected_paths=[native,work.root])
        for obj in (work,store):
            for _ in range(1000):
                if obj.recover(max_events=2)['ready']:break
            else:raise AssertionError('Explicit recovery ceiling')
    return work,store


def drain(work,store):
    for _ in range(1000):
        result=service_branches(work,store,budget=32)
        if result['work']['status']=='idle' and not work.status()['source_bytes_pending']:return
    raise AssertionError('Explicit service ceiling')


def pause(phase):
    print(json.dumps({'phase':phase}),flush=True)
    sys.stdin.buffer.read(1)
    raise RuntimeError('Owned crash fixture resumed unexpectedly')


def worker(path,phase):
    work,store=pair(path,'actual')
    if phase=='recover':
        before=store.status()['event_seq'];drain(work,store)
        retry_delta=store.status()['event_seq']-before
        branch=store.branches_for(marker(path)['scope'])[0]
        store.describe(branch,TEXT,through_revision=1)
        fixture.save(path/'recovered.json',{'retry_event_delta':retry_delta,
            'python':sys.version.split()[0],'branch':branch,'head':store.get_head(branch)})
        return
    records=fixture.native_writes(path/'native',marker(path)['scope'])
    fixture.save(path/'expected.json',records)
    if phase in ('event','projection','description'):
        real=store._project
        def stopped(event):
            if phase=='event' and event['kind']=='apply':pause(phase)
            result=real(event)
            if ((phase=='projection' and event['kind']=='apply') or
                (phase=='description' and event['kind']=='describe')):pause(phase)
            return result
        store._project=stopped
    else:
        real_accept=store.accept
        def accepted(*args,**kwargs):
            result=real_accept(*args,**kwargs);assert result['ok'] is True
            pause(phase)
        store.accept=accepted
    drain(work,store)
    store.describe(store.branches_for(marker(path)['scope'])[0],TEXT,through_revision=1)
    raise AssertionError('Crash boundary not reached')


def source_bytes(path):
    return {n:(path/'native'/n).read_bytes() for n in ('connections.jsonl','reviews.jsonl')}


def case(path,phase,recovery_python):
    path.mkdir(mode=0o700);native=path/'native';native.mkdir()
    for name in ('connections.jsonl','reviews.jsonl'):(native/name).touch()
    scope=fixture.review(native,0)['id']
    fixture.save(path/'fixture.json',{'kind':'neutral-branch-proof','format':1,'scope':scope})
    (path/'default-state').mkdir();(path/'default-state'/'canary').write_bytes(b'preserve neutral state')
    canary=fixture.tree(path/'default-state');pair(path,'actual',True)
    common=['-B',str(Path(__file__).resolve()),'--fixture-dir',str(path),'--worker']
    proc=subprocess.Popen([sys.executable,*common,phase],cwd=path,env=fixture.child_env(path),
        stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None
    try:
        assert proc.pid!=os.getpid() and proc.poll() is None
        assert select.select([proc.stdout],[],[],25)[0],'No boundary marker'
        line=proc.stdout.readline()
        if not line:raise AssertionError(proc.stderr.read(8000))
        assert json.loads(line)=={'phase':phase} and proc.poll() is None
        proc.kill();code=proc.wait(timeout=10);assert code==-signal.SIGKILL
    finally:
        if proc.poll() is None:proc.kill();proc.wait(timeout=10)
        for stream in (proc.stdin,proc.stdout,proc.stderr):stream.close()
    before=source_bytes(path)
    bw,bs=pair(path,'baseline',True);drain(bw,bs);branch=bs.branches_for(scope)[0]
    bs.describe(branch,TEXT,through_revision=1);expected=bs.get_head(branch)
    run=subprocess.run([recovery_python,*common,'recover'],cwd=path,env=fixture.child_env(path),
        text=True,capture_output=True,timeout=30)
    assert run.returncode==0,run.stderr
    recovered=json.loads((path/'recovered.json').read_bytes())
    assert recovered['head']==expected and recovered['retry_event_delta']==0
    aw,actual=pair(path,'actual');assert actual.get_head(branch)==expected
    assert source_bytes(path)==before
    native_records=json.loads((path/'expected.json').read_bytes())
    added=append_connection(source_review_id=native_records[4]['source_review_id'],
        target_review_id=scope,relation_kind='corrects',
        relation_summary='Neutral later correction remains outside the earlier description.',
        state_dir=native,receipts_path=native/'reviews.jsonl',connections_path=native/'connections.jsonl',
        annotations_path=native/'annotations.jsonl',db_path=native/'index.sqlite3',pending_review_path=native/'pending.json')
    assert added['ok'];before=source_bytes(path)
    for work,store in ((aw,actual),(bw,bs)):drain(work,store)
    head=actual.get_head(branch);assert head==bs.get_head(branch)
    assert head['description']==TEXT and head['covered_revision']==1
    assert head['uncovered']=={'members':0,'relations':1}
    grounds=actual.get_map(branch)['relations']
    assert {x['relation']['id']:x['relation'] for x in grounds}=={x['id']:x for x in [*native_records,added['connection']]}
    original=get_item(review_id=scope,db_path=native/'index.sqlite3');assert original is not None
    opened=actual.disclose(branch,scope,reader=lambda r:get_item(review_id=r,db_path=native/'index.sqlite3'))
    assert opened['item']['mnion']==asdict(original.mnion) and 'receipt' not in opened['item']
    read=subprocess.run([recovery_python,'-B','-m','mnion.branches','--root',str(actual.root),
        'head','--branch',branch],cwd=path,env=fixture.child_env(path),text=True,capture_output=True,timeout=15)
    assert read.returncode==0,read.stderr
    assert json.loads(read.stdout)==head
    assert source_bytes(path)==before and fixture.tree(path/'default-state')==canary
    assert aw.status()['pending_links']==0
    return {'killed_returncode':code,'same_logical_head':True,'exact_grounds':True,
        'source_bytes_preserved':True,'default_state_untouched':True,'retry_event_delta':recovered['retry_event_delta'],
        'pending_links':aw.status()['pending_links'],'late_relation_uncovered':head['uncovered']['relations'],
        'late_members_uncovered':head['uncovered']['members'],'cli_head_matches':True,'selected_original_intact':True,
        'recovery_python':recovered['python'],'branch':branch,'head':head}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output-dir',type=Path);p.add_argument('--case',choices=(*PHASES,'all'),default='all')
    p.add_argument('--recovery-python',default=sys.executable)
    p.add_argument('--worker',choices=(*PHASES,'recover'));p.add_argument('--fixture-dir',type=Path)
    a=p.parse_args()
    if a.worker:
        if a.fixture_dir is None or a.output_dir is not None:p.error('Explicit owned fixture required')
        worker(a.fixture_dir.resolve(),a.worker);return
    if a.output_dir is None or a.fixture_dir is not None:p.error('Explicit NEW output required')
    if a.output_dir.exists() or a.output_dir.is_symlink():raise FileExistsError('Preserve existing output')
    root=a.output_dir.absolute();root.mkdir(mode=0o700)
    result={'scope':'neutral native-core branch proof, not personal pilot or live host','python':sys.version.split()[0],'cases':{}}
    for phase in PHASES if a.case=='all' else (a.case,):result['cases'][phase]=case(root/phase,phase,a.recovery_python)
    fixture.save(root/'results.json',result)
    print(json.dumps({**result,'cases':{k:{n:v for n,v in value.items() if n!='head'} for k,value in result['cases'].items()}},sort_keys=True))


if __name__=='__main__':main()
