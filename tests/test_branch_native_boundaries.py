import hashlib
import json
from pathlib import Path

import pytest

from mnion.branch_collection import _seal, write_checkpoint
from mnion.branch_recovery import DurableBranchWork
from mnion.micro_consolidation import (Mnion, MnionGroup, MicroConsolidationRequest,
    MicroConsolidationResult, MicroConsolidationSelection, apply_micro_consolidation_review)
from test_branch_native_sources import fresh, intake, reopen


def files(root):
    return {str(p.relative_to(root)):p.read_bytes() for p in root.rglob('*') if p.is_file()}


def test_null_receipt_origin_is_not_an_automatic_source_choice(tmp_path):
    store,root,first,expected,work=fresh(tmp_path,2)
    raw=(store/'connections.jsonl').read_bytes()
    payload={'origin':None,'start':0,'end':len(raw),'digest':hashlib.sha256(raw).hexdigest()}
    event=_seal({'format':1,'identity':'1'*32,'seq':1,'previous':'0'*64,
                 'kind':'ingest','payload':payload})
    write_checkpoint(root/'records'/'00000000000000000001.json',event)
    before=files(root)
    with pytest.raises(ValueError):reopen(store,root,first)
    assert files(root)==before


def test_sources_cannot_alias_before_directory_creation(tmp_path):
    source=tmp_path/'source';source.write_bytes(b'')
    root=tmp_path/'new'
    with pytest.raises(ValueError):
        DurableBranchWork.create(root,source_path=source,review_path=source,
            scopes=['review_'+'1'*32],identity='1'*32)
    assert not root.exists() and source.read_bytes()==b''


def test_review_hardlink_cannot_be_a_second_source(tmp_path):
    source=tmp_path/'source';source.write_bytes(b'')
    alias=tmp_path/'alias';alias.hardlink_to(source)
    with pytest.raises(ValueError):
        DurableBranchWork.create(tmp_path/'new',source_path=source,review_path=alias,
            scopes=['review_'+'1'*32])
    assert not (tmp_path/'new').exists()


def test_protected_review_namespace_rejected_before_effects(tmp_path):
    store,_,first,_,_=fresh(tmp_path,0)
    before=files(store)
    with pytest.raises(ValueError):
        DurableBranchWork.create(store/'new',source_path=store/'connections.jsonl',
            review_path=store/'reviews.jsonl',scopes=[first],protected_paths=[store])
    assert files(store)==before


@pytest.mark.parametrize('bad',[{'connections':True},{'connections':[{}]},
                               {'kind':'other'}, {'status':'pending'}])
def test_unknown_review_shape_does_not_advance_cursor(tmp_path,bad):
    store,root,first,expected,work=fresh(tmp_path,0)
    intake(work)
    record={'id':'review_'+'2'*32,'kind':'micro_consolidation_review','status':'reviewed',**bad}
    with (store/'reviews.jsonl').open('ab') as stream:stream.write(json.dumps(record).encode()+b'\n')
    before=files(root)
    with pytest.raises(ValueError):work.reconcile(origin='reviews')
    assert files(root)==before


def test_inline_source_must_be_an_actual_item_of_that_review(tmp_path):
    store,root,first,expected,work=fresh(tmp_path,1)
    source=store/'reviews.jsonl'
    lines=source.read_bytes().split(b'\n')
    receipt=json.loads(lines[1]);receipt['connections'][0]['source_review_id']=first
    lines[1]=json.dumps(receipt).encode();source.write_bytes(b'\n'.join(lines))
    before=files(root)
    with pytest.raises(ValueError):work.reconcile(origin='reviews')
    assert files(root)==before


def test_small_byte_budget_does_not_consume_partial_valid_review(tmp_path):
    store,root,first,expected,work=fresh(tmp_path,1)
    before=files(root)
    assert work.reconcile(origin='reviews',max_bytes=1)['ingested_rows']==0
    assert files(root)==before
    intake(work)
    assert work.status()['pending_links']==1


def test_native_intake_never_calls_whole_corpus_loaders(tmp_path,monkeypatch):
    import mnion.connections as connections
    import mnion.micro_consolidation as reviews
    *_,work=fresh(tmp_path)
    def forbidden(*args,**kwargs):raise AssertionError('whole-corpus loader called')
    monkeypatch.setattr(connections,'load_connections',forbidden)
    monkeypatch.setattr(reviews,'load_micro_consolidation_review_receipts',forbidden)
    intake(work)
    assert work.status()['pending_links']==10


def test_committed_connection_is_intakeable_after_projection_failure(tmp_path,monkeypatch):
    import mnion.connections as connections
    from test_branch_native_sources import review
    store,root,first,_,work=fresh(tmp_path,0)
    target=review(store,1)['id']
    def fail_projection(*args,**kwargs):raise OSError('fixture projection unavailable')
    monkeypatch.setattr(connections,'_prepare',fail_projection)
    response=connections.append_connection(source_review_id=target,target_review_id=first,
        relation_kind='continues',relation_summary='Neutral committed relation.',state_dir=store,
        receipts_path=store/'reviews.jsonl',connections_path=store/'connections.jsonl',
        db_path=store/'index.sqlite3',annotations_path=store/'annotations.jsonl',
        pending_review_path=store/'pending.json')
    assert response['ok'] is False and response['action']=='connection_recorded_projection_failed'
    intake(work)
    record=work.snapshot().connection(response['connection']['id'])
    assert record is not None and record.relation_summary=='Neutral committed relation.'


def test_multi_mnion_native_review_preserves_suffixed_sources(tmp_path):
    store,root,first,_,work=fresh(tmp_path,0)
    selection=MicroConsolidationSelection('fixture','neutral',['a','b'],2)
    request=MicroConsolidationRequest([],'no model',{},'fixture',2,selection)
    result=MicroConsolidationResult(True,request,mnion_groups=[
        MnionGroup(Mnion('Neutral A',.5),['a']),MnionGroup(Mnion('Neutral B',.5),['b'])])
    relations=[{'mnion_index':i,'target_review_id':first,'relation_kind':'continues',
                'relation_summary':f'Neutral group {i}.'} for i in (1,2)]
    receipt=apply_micro_consolidation_review(result,receipt_path=store/'reviews.jsonl',
        state_path=store/'seq.json',relations=relations,candidate_routes=[first])
    intake(work)
    snapshot=work.snapshot()
    for link in receipt['connections']:
        record=snapshot.connection(link['id'])
        assert record is not None and record.source_review_id==link['source_review_id']
    assert work.status()['pending_links']==2


def test_no_item_packet_advances_only_technical_intake(tmp_path):
    store,root,first,_,work=fresh(tmp_path,0)
    request=MicroConsolidationRequest([],'no model',{},'fixture',1,
        MicroConsolidationSelection('fixture','neutral',['a'],1))
    result=MicroConsolidationResult(True,request,mnion_groups=[],reviewed_noise_ids=['a'])
    apply_micro_consolidation_review(result,receipt_path=store/'reviews.jsonl',state_path=store/'seq.json')
    intake(work)
    assert work.status()['source_bytes_pending'] is False
    assert work.status()['pending_links']==0


@pytest.mark.parametrize('which',['connections','reviews'])
def test_oversize_row_preserved_without_work_publication(tmp_path,which):
    store,root,first,_,work=fresh(tmp_path,0)
    intake(work)
    path=store/(which+'.jsonl')
    limit=1024*1024 if which=='reviews' else 65536
    with path.open('ab') as stream:stream.write(b' '*limit+b'\n')
    before=files(root)
    with pytest.raises(ValueError):work.reconcile(origin=which)
    assert files(root)==before
