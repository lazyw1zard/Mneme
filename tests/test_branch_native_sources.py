"""Neutral native core writes; all runtime paths supplied by the isolated runner."""
from dataclasses import asdict
import json
from pathlib import Path

import pytest

from mnion.branch_recovery import DurableBranchWork
from mnion.branch_work import DirectoryCandidateSink
from mnion.connections import append_connection
from mnion.micro_consolidation import (Mnion, MicroConsolidationRequest,
    MicroConsolidationResult, MicroConsolidationSelection, apply_micro_consolidation_review)


def review(store, n, target=None):
    tag = f'neutral-tag-{n}'
    request = MicroConsolidationRequest([], 'neutral fixture, no model', {}, 'fixture', 1,
        MicroConsolidationSelection('fixture', 'neutral', [tag], 1))
    result = MicroConsolidationResult(True, request,
        mnion=Mnion(f'Neutral retained item {n}.', .5, 'Neutral fixture only.'), grouped_ids=[tag])
    kwargs = {} if target is None else {'relations':[{'mnion_index':1,
        'target_review_id':target, 'relation_kind':'continues',
        'relation_summary':f'Neutral inline ground {n}. \u2028 \u2029'}], 'candidate_routes':[target]}
    return apply_micro_consolidation_review(result, receipt_path=store/'reviews.jsonl',
                                           state_path=store/'seq.json', **kwargs)


def native_writes(store, first, count=10):
    previous, expected = first, []
    for n in range(1, count+1):
        receipt = review(store, n, previous if n%2 else None)
        current = receipt['id']
        if n%2:
            record = receipt['connections'][0]
        else:
            result = append_connection(source_review_id=current, target_review_id=previous,
                relation_kind='continues', relation_summary=f'Neutral standalone ground {n}. \u2028 \u2029',
                state_dir=store, receipts_path=store/'reviews.jsonl',
                connections_path=store/'connections.jsonl', db_path=store/'index.sqlite3',
                annotations_path=store/'annotations.jsonl', pending_review_path=store/'pending.json')
            assert result['ok'], result
            record = result['connection']
        expected.append(record)
        previous = current
    return expected


def fresh(tmp_path, count=10):
    store=tmp_path/'store';store.mkdir()
    ledger=store/'connections.jsonl';ledger.touch()
    receipts=store/'reviews.jsonl';receipts.touch()
    first=review(store, 0)['id']
    expected=native_writes(store, first, count)
    root=tmp_path/'work'
    try:
        work=DurableBranchWork.create(root, source_path=ledger, review_path=receipts,
                                      scopes=[first], identity='1'*32)
    except TypeError as exc:
        raise AssertionError('Missing bounded two-native-source intake: '+str(exc)) from exc
    return store,root,first,expected,work


def reopen(store,root,first):
    work=DurableBranchWork.open(root, source_path=store/'connections.jsonl',
                               review_path=store/'reviews.jsonl', scopes=[first])
    for _ in range(1000):
        if work.recover(max_events=2)['ready']:return work
    raise AssertionError('Explicit replay ceiling')


def intake(work):
    for _ in range(1000):
        if not work.status()['source_bytes_pending']:return
        result=work.reconcile(max_rows=2)
        assert result['ingested_rows']<=2
    raise AssertionError('Explicit intake ceiling')


def delivered(work,output):
    output.mkdir()
    sink=DirectoryCandidateSink(output)
    for _ in range(1000):
        if not work.status()['pending_links']:break
        assert work.step(sink,budget=3)['status'] in ('pending','delivered')
    else:raise AssertionError('Local work ceiling')
    return [json.loads(p.read_bytes()) for p in output.iterdir()]


def test_real_native_writers_join_one_graph(tmp_path):
    store,root,first,expected,work=fresh(tmp_path)
    before={n:(store/n).read_bytes() for n in ('connections.jsonl','reviews.jsonl')}
    intake(work)
    assert work.status()['pending_links']==10
    packets=delivered(work,tmp_path/'out')
    assert len(packets)==1 and packets[0]['candidate']['status']=='ready'
    assert {x['id']:x for x in packets[0]['candidate']['links']}=={x['id']:x for x in expected}
    assert before=={n:(store/n).read_bytes() for n in before}


def test_independent_origin_offsets_survive_reopen(tmp_path):
    store,root,first,expected,work=fresh(tmp_path,2)
    work.reconcile(origin='reviews',max_rows=1)
    a=work.status()['source_offsets']
    assert a['reviews']>0 and a['connections']==0
    work=reopen(store,root,first)
    assert work.status()['source_offsets']==a
    intake(work)
    assert work.status()['pending_links']==2


def test_fair_default_intake_visits_both_sources(tmp_path):
    *_,work=fresh(tmp_path)
    work.reconcile(max_rows=1)
    work.reconcile(max_rows=1)
    assert all(v>0 for v in work.status()['source_offsets'].values())


def test_empty_and_legacy_review_do_not_create_work(tmp_path):
    *_,work=fresh(tmp_path,0)
    intake(work)
    assert work.status()['pending_links']==0
    assert work.step(lambda *_:True)['status']=='idle'


def test_partial_review_tail_waits_for_lf(tmp_path):
    store,root,first,expected,work=fresh(tmp_path,0)
    intake(work)
    receipt=review(store,1,first)
    source=store/'reviews.jsonl'
    # Change only a newly appended, not-yet-consumed fixture tail.
    raw=source.read_bytes();source.write_bytes(raw[:-1])
    assert work.reconcile(origin='reviews')['ingested_rows']==0
    assert work.status()['pending_links']==0
    with source.open('ab') as stream:stream.write(b'\n')
    intake(work)
    assert work.snapshot().connection(receipt['connections'][0]['id']) is not None


def test_repeated_reconcile_does_not_repeat_acknowledged_links(tmp_path):
    store,root,first,expected,work=fresh(tmp_path)
    intake(work);delivered(work,tmp_path/'out')
    work=reopen(store,root,first)
    before={p.name:p.read_bytes() for p in (root/'records').iterdir()}
    assert work.reconcile()['ingested_rows']==0
    assert work.reconcile()['ingested_rows']==0
    assert work.step(lambda *_:True)['status']=='idle'
    assert before=={p.name:p.read_bytes() for p in (root/'records').iterdir()}


def test_reads_and_intake_do_not_build(tmp_path,monkeypatch):
    from mnion.branch_work import CoalescingCollector
    *_,work=fresh(tmp_path)
    def forbidden(*args,**kwargs):raise AssertionError('unexpected graph traversal')
    monkeypatch.setattr(CoalescingCollector,'step',forbidden)
    work.status();intake(work);work.snapshot()


def test_review_added_while_cursor_pending_does_not_reset_snapshot(tmp_path):
    store,root,first,expected,work=fresh(tmp_path)
    intake(work)
    assert work.step(lambda *_:True,budget=3)['status']=='pending'
    extra=review(store,100,first)['connections'][0]
    work=reopen(store,root,first);intake(work)
    packets=delivered(work,tmp_path/'out')
    covered={c for p in packets for c in p['covered_changes']}
    assert covered=={x['id'] for x in [*expected,extra]}


def test_blank_native_lines_do_not_manufacture_relations(tmp_path):
    store,root,first,expected,work=fresh(tmp_path,0)
    with (store/'connections.jsonl').open('ab') as stream:stream.write(b' \n\n')
    intake(work)
    assert work.status()['pending_links']==0


@pytest.mark.parametrize('which',['connections','reviews'])
def test_origin_corruption_is_preserved_and_refused(tmp_path,which):
    store,root,first,expected,work=fresh(tmp_path)
    intake(work)
    source=store/(which+'.jsonl')
    source.write_bytes(source.read_bytes().replace(b'Neutral',b'Changed'))
    before={p.name:p.read_bytes() for p in (root/'records').iterdir()}
    with pytest.raises(ValueError):reopen(store,root,first)
    assert before=={p.name:p.read_bytes() for p in (root/'records').iterdir()}


@pytest.mark.parametrize('origin',[True,1,'reviews ','unknown'])
def test_invalid_origin_does_not_advance_receipts(tmp_path,origin):
    store,root,first,expected,work=fresh(tmp_path,0)
    before={p.name:p.read_bytes() for p in (root/'records').iterdir()}
    with pytest.raises(ValueError):work.reconcile(origin=origin)
    assert before=={p.name:p.read_bytes() for p in (root/'records').iterdir()}
