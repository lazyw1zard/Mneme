import json
from pathlib import Path
import subprocess
import sys

import pytest
from mnion.branch_recovery import DurableBranchWork
from mnion.config import load_mneme_config
from mnion import read_model
from test_branch_native_sources import review,native_writes
from test_branches import api,create,branch
from test_branch_recovery_process import env


def test_native_work_to_addressable_head_and_originals(tmp_path):
    store=tmp_path/'native';store.mkdir()
    for name in ('connections.jsonl','reviews.jsonl'):(store/name).touch()
    first=review(store,0)['id'];expected=native_writes(store,first)
    config=load_mneme_config(tmp_path/'absent-config')
    work=DurableBranchWork.create(tmp_path/'work',source_path=store/'connections.jsonl',
        review_path=store/'reviews.jsonl',scopes=[first],minimum_links=config.memory_branch.minimum_links)
    registry=api().BranchStore.create(tmp_path/'branches',config=config,protected_paths=[store,work.root])
    bodies=lambda r:read_model.get_item(review_id=r,db_path=store/'index.sqlite3')
    effects=[]
    for _ in range(100):
        result=api().service_branches(work,registry,reader=bodies,hint_version='neutral-v1',budget=3)
        effects.extend(result['effects'])
        if result['work']['status']=='idle' and not work.status()['source_bytes_pending']:break
    else:raise AssertionError('Explicit service ceiling')
    ids={b for e in effects for b in e['branches']};assert len(ids)==1
    bid=next(iter(ids));head=registry.get_head(bid)
    assert head['counts']['internal_relations']==10 and head['uncovered']['relations']==10
    selected=head['members'][0]['route']
    original=bodies(selected);opened=registry.disclose(bid,selected,reader=bodies)
    assert opened['item']['mnion']==__import__('dataclasses').asdict(original.mnion)
    assert opened['item']['review_id']==original.review_id and 'receipt' not in opened['item']
    cap=len(json.dumps(opened,ensure_ascii=False,sort_keys=True,allow_nan=False).encode('utf-8'))
    run=subprocess.run([sys.executable,'-B','-m','mnion.branches','--root',str(registry.root),
        'original','--branch',bid,'--route',selected,'--item-db',str(store/'index.sqlite3'),
        '--max-bytes',str(cap)],env=env(tmp_path),cwd=tmp_path,text=True,capture_output=True,timeout=15)
    assert run.returncode==0,run.stderr
    assert len(run.stdout.encode('utf-8'))<=cap
    registry.describe(bid,'Neutral formation held as one history.',through_revision=head['revision'])
    assert registry.get_head(bid)['uncovered']['relations']==0
    assert {x['relation']['id'] for x in registry.changes(bid,after=0)['relations']}=={x['id'] for x in expected}


def test_cli_reads_a_real_head_in_fresh_process(tmp_path):
    store=create(tmp_path);bid=branch(store)
    result=subprocess.run([sys.executable,'-B','-m','mnion.branches','--root',str(store.root),
                           'head','--branch',bid],env=env(tmp_path),cwd=tmp_path,
                           text=True,capture_output=True,timeout=15)
    assert result.returncode==0,result.stderr
    data=json.loads(result.stdout)
    assert data['branch']==bid and data['counts']['internal_relations']==2


def test_fixed_identity_reproduces_branch_addresses(tmp_path):
    config=load_mneme_config(tmp_path/'absent')
    root=tmp_path/'fixed'
    store=api().BranchStore.create(root,config=config,identity='2'*32)
    assert store.cfg['identity']=='2'*32


def test_service_invalid_budget_changes_no_work_receipts(tmp_path):
    from test_branch_recovery import fresh
    _,_,work=fresh(tmp_path,count=2,minimum=2)
    store=create(tmp_path);before=list((work.root/'records').iterdir())
    with pytest.raises(ValueError):api().service_branches(work,store,budget=True)
    assert list((work.root/'records').iterdir())==before


def test_service_refuses_mismatched_creation_minimum(tmp_path):
    from test_branch_recovery import fresh
    _,_,work=fresh(tmp_path,count=2,minimum=2)
    registry=api().BranchStore.create(tmp_path/'registry')
    with pytest.raises(ValueError):api().service_branches(work,registry)
