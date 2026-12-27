"""Neutral native writes -> two-source intake -> actual owned-process crash proof."""
import argparse
from dataclasses import asdict
import json
import os
from pathlib import Path
import select
import signal
import subprocess
import sys

from mnion.branch_recovery import DurableBranchWork
from mnion.branch_work import DirectoryCandidateSink
from mnion.connections import append_connection
from mnion.micro_consolidation import (Mnion, MicroConsolidationRequest,
    MicroConsolidationResult, MicroConsolidationSelection, apply_micro_consolidation_review)

PHASES=('source','pending','output')


def save(path,value):
    with path.open('x',encoding='utf-8') as stream:
        json.dump(value,stream,ensure_ascii=False,sort_keys=True,indent=2)
        stream.write('\n');stream.flush();os.fsync(stream.fileno())


def review(store,n,target=None):
    tag=f'neutral-tag-{n}'
    request=MicroConsolidationRequest([],'neutral fixture, no model',{},'fixture',1,
        MicroConsolidationSelection('fixture','neutral',[tag],1))
    result=MicroConsolidationResult(True,request,mnion=Mnion(f'Neutral item {n}.',.5,
        'Neutral fixture only.'),grouped_ids=[tag])
    kwargs={} if target is None else {'relations':[{'mnion_index':1,'target_review_id':target,
        'relation_kind':'continues','relation_summary':f'Neutral inline {n}. \u2028 \u2029'}],
        'candidate_routes':[target]}
    return apply_micro_consolidation_review(result,receipt_path=store/'reviews.jsonl',
        state_path=store/'seq.json',**kwargs)


def native_writes(store,first):
    previous=first;records=[]
    for n in range(1,11):
        receipt=review(store,n,previous if n%2 else None);current=receipt['id']
        if n%2:record=receipt['connections'][0]
        else:
            response=append_connection(source_review_id=current,target_review_id=previous,
                relation_kind='continues',relation_summary=f'Neutral standalone {n}. \u2028 \u2029',
                state_dir=store,receipts_path=store/'reviews.jsonl',connections_path=store/'connections.jsonl',
                annotations_path=store/'annotations.jsonl',db_path=store/'index.sqlite3',
                pending_review_path=store/'pending.json')
            assert response['ok'],response
            record=response['connection']
        records.append(record);previous=current
    # Review writer closes its append but does not itself fsync. This extra sync
    # belongs only to the fixture's claimed process-crash boundary.
    for name in ('connections.jsonl','reviews.jsonl'):
        with (store/name).open('rb') as stream:os.fsync(stream.fileno())
    return records


def open_work(path,name='work'):
    marker=json.loads((path/'fixture.json').read_bytes())
    assert marker['format']==1 and marker['kind']=='neutral-native-work-proof'
    store=path/'store'
    return DurableBranchWork.open(path/name,source_path=store/'connections.jsonl',
        review_path=store/'reviews.jsonl',scopes=[marker['scope']])


def recover(work):
    for _ in range(1000):
        if work.recover(max_events=2)['ready']:return
    raise AssertionError('Explicit replay ceiling')


def intake(work):
    for _ in range(1000):
        if not work.status()['source_bytes_pending']:return
        assert work.reconcile()['ingested_rows']>0
    raise AssertionError('Explicit intake ceiling')


def drain(work,sink,budget=3):
    outcomes=[]
    for _ in range(1000):
        if not work.status()['pending_links']:return outcomes
        value=work.step(sink,budget=budget)
        assert value['status'] in ('pending','delivered'),value
        outcomes.append(value)
    raise AssertionError('Local graph ceiling')


def pause(phase,used):
    print(json.dumps({'phase':phase,'work_used':used}),flush=True)
    sys.stdin.buffer.read(1)
    raise RuntimeError('Owned crash fixture continued beyond boundary')


def worker(path,phase):
    work=open_work(path);recover(work)
    if phase=='recover':
        intake(work)
        outcomes=drain(work,DirectoryCandidateSink(path/'output'))
        save(path/'recovered.json',{'graph_work':sum(v['work_used'] for v in outcomes),
                                  'pending_links':work.status()['pending_links'],
                                  'python':sys.version.split()[0]})
        return
    marker=json.loads((path/'fixture.json').read_bytes())
    records=native_writes(path/'store',marker['scope'])
    save(path/'expected.json',records)
    if phase=='source':pause(phase,0)
    intake(work)
    sink=DirectoryCandidateSink(path/'output')
    if phase=='pending':
        value=work.step(sink,budget=3);assert value['status']=='pending'
        pause(phase,value['work_used'])
    else:
        def accepted(key,packet):
            assert sink(key,packet) is True
            pause(phase,packet['candidate']['work_used'])
        work.step(accepted,budget=32)


def child_env(path):
    return {'PATH':os.environ.get('PATH',''),'LANG':'C.UTF-8',
        'PYTHONPATH':str(Path(__file__).resolve().parents[3]/'src'),
        'PYTHONDONTWRITEBYTECODE':'1','PYTHONUNBUFFERED':'1',
        'HOME':str(path/'home'),'XDG_STATE_HOME':str(path/'xdg-state'),
        'XDG_CONFIG_HOME':str(path/'xdg-config'),'MNEME_STATE_DIR':str(path/'default-state'),
        'MNEME_CONFIG':str(path/'config.toml'),'TMPDIR':str(path)}


def tree(path):
    return {str(p.relative_to(path)):p.read_bytes() for p in path.rglob('*') if p.is_file()}


def case(path,phase,recovery_python):
    path.mkdir(mode=0o700);store=path/'store';store.mkdir()
    for name in ('connections.jsonl','reviews.jsonl'):(store/name).touch()
    first=review(store,0)['id']
    save(path/'fixture.json',{'format':1,'kind':'neutral-native-work-proof','scope':first})
    for name in ('output','baseline-output','default-state'):(path/name).mkdir()
    (path/'default-state'/'canary').write_bytes(b'preserve neutral default state')
    default_before=tree(path/'default-state')
    DurableBranchWork.create(path/'work',source_path=store/'connections.jsonl',
        review_path=store/'reviews.jsonl',scopes=[first],identity='1'*32)
    common=['-B',str(Path(__file__).resolve()),'--fixture-dir',str(path),'--worker']
    proc=subprocess.Popen([sys.executable,*common,phase],cwd=path,env=child_env(path),
        stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None
    try:
        assert proc.pid!=os.getpid() and proc.poll() is None
        assert select.select([proc.stdout],[],[],25)[0],'No owned boundary marker'
        line=proc.stdout.readline()
        if not line:raise AssertionError(proc.stderr.read(8000))
        marker=json.loads(line);assert marker['phase']==phase and proc.poll() is None
        proc.kill();code=proc.wait(timeout=10);assert code==-signal.SIGKILL
    finally:
        if proc.poll() is None:proc.kill();proc.wait(timeout=10)
        for stream in (proc.stdin,proc.stdout,proc.stderr):stream.close()
    before={n:(store/n).read_bytes() for n in ('connections.jsonl','reviews.jsonl')}
    accepted=tree(path/'output')
    accepted_meta={p.name:(p.stat().st_ino,p.stat().st_mtime_ns) for p in (path/'output').iterdir()}
    run=subprocess.run([recovery_python,*common,'recover'],cwd=path,env=child_env(path),
        text=True,capture_output=True,timeout=30)
    assert run.returncode==0,run.stderr
    result=json.loads((path/'recovered.json').read_bytes())
    expected=json.loads((path/'expected.json').read_bytes())
    baseline=DurableBranchWork.create(path/'baseline',source_path=store/'connections.jsonl',
        review_path=store/'reviews.jsonl',scopes=[first],identity='1'*32)
    intake(baseline)
    outcomes=drain(baseline,DirectoryCandidateSink(path/'baseline-output'),32 if phase=='output' else 3)
    actual=tree(path/'output');assert actual==tree(path/'baseline-output') and len(actual)==1
    packet=json.loads(next(iter(actual.values())))
    assert {x['id']:x for x in packet['candidate']['links']}=={x['id']:x for x in expected}
    assert marker['work_used']+result['graph_work']==sum(x['work_used'] for x in outcomes)
    if phase=='output':
        assert accepted==actual and result['graph_work']==0
        assert accepted_meta=={p.name:(p.stat().st_ino,p.stat().st_mtime_ns) for p in (path/'output').iterdir()}
    again=open_work(path);recover(again)
    assert again.status()['pending_links']==0
    for record in expected:
        value=again.snapshot().connection(record['id']);assert value is not None
        assert asdict(value)==record
    logs=tree(path/'work'/'records')
    assert again.reconcile()['ingested_rows']==0 and again.reconcile()['ingested_rows']==0
    assert again.step(DirectoryCandidateSink(path/'output'))['status']=='idle'
    assert logs==tree(path/'work'/'records')
    assert before=={n:(store/n).read_bytes() for n in before}
    assert default_before==tree(path/'default-state')
    return {'killed_returncode':code,'original_connections':len(expected),
        'standalone_connections':sum(1 for line in before['connections.jsonl'].split(b'\n') if line),
        'inline_connections':sum(len(json.loads(line).get('connections',[])) for line in before['reviews.jsonl'].split(b'\n') if line),
        'candidate_files':len(actual),'candidate_bytes_match_baseline':True,
        'exact_original_fields_preserved':True,'source_bytes_preserved':True,
        'default_state_untouched':True,'pending_links':result['pending_links'],
        'child_graph_work':marker['work_used'],'recovery_graph_work':result['graph_work'],
        'accepted_inode_mtime_preserved':True if phase=='output' else None}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir',type=Path)
    parser.add_argument('--case',choices=(*PHASES,'all'),default='all')
    parser.add_argument('--recovery-python',default=sys.executable)
    parser.add_argument('--worker',choices=(*PHASES,'recover'))
    parser.add_argument('--fixture-dir',type=Path)
    args=parser.parse_args()
    if args.worker:
        if args.fixture_dir is None or args.output_dir is not None:parser.error('Explicit owned fixture required')
        worker(args.fixture_dir.resolve(),args.worker);return
    if args.output_dir is None or args.fixture_dir is not None:parser.error('Explicit NEW output required')
    if args.output_dir.exists() or args.output_dir.is_symlink():raise FileExistsError('Preserve existing namespace')
    root=args.output_dir.absolute();root.mkdir(mode=0o700)
    result={'scope':'neutral native-core writes + isolated intake; no live activation',
            'writer_python':sys.version.split()[0],'recovery_python':args.recovery_python,'cases':{}}
    for phase in PHASES if args.case=='all' else (args.case,):
        result['cases'][phase]=case(root/phase,phase,args.recovery_python)
    save(root/'results.json',result);print(json.dumps(result,sort_keys=True))


if __name__=='__main__':main()
