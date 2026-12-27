import importlib
from dataclasses import replace
import json
from pathlib import Path

import pytest
from mnion.branch_work import IncrementalLinkIndex, CoalescingCollector
from mnion.config import load_mneme_config
from test_branch_work import route, edge


def api():
    try:return importlib.import_module('mnion.branches')
    except ModuleNotFoundError as exc:
        if exc.name=='mnion.branches':pytest.fail('Missing addressable branch registry/events/projection')
        raise


def create(tmp_path,minimum=2):
    config=tmp_path/'config.toml';config.write_text(f'[memory_branch]\nminimum_links={minimum}\n')
    return api().BranchStore.create(tmp_path/'branches',config=load_mneme_config(config))


def candidate(links,minimum=2):
    index=IncrementalLinkIndex(identity='1'*32)
    pump=CoalescingCollector(index,minimum_links=minimum)
    pump.accept([links[0].source_review_id],item_routes=[x for r in links for x in
        (r.source_review_id,r.target_review_id)],connections=links)
    captured=[]
    pump.step(lambda k,p:(captured.append((k,p)) or True),budget=4096)
    assert len(captured)==1
    return (*captured[0],index.snapshot())


def accept(store,links,minimum=2,**kwargs):
    key,payload,source=candidate(links,minimum)
    return store.accept(key,payload,source=source,**kwargs)


def branch(store,links=None):
    result=accept(store,links or [edge(1),edge(2)])
    assert result['ok'] and len(result['branches'])==1
    return result['branches'][0]


def reopen(store):
    other=api().BranchStore.open(store.root)
    for _ in range(1000):
        if other.recover(max_events=2)['ready']:return other
    raise AssertionError('Explicit replay ceiling')


def test_minimum_comes_from_existing_config(tmp_path):
    store=create(tmp_path,10)
    result=accept(store,[edge(n) for n in range(1,10)],10)
    assert result['branches']==[]
    result=accept(store,[edge(n) for n in range(1,11)],10)
    assert len(result['branches'])==1


def test_nondefault_config_reaches_actual_branch_creation(tmp_path):
    store=create(tmp_path,3)
    assert accept(store,[edge(1),edge(2)],3)['branches']==[]
    assert len(accept(store,[edge(1),edge(2),edge(3)],3)['branches'])==1


def test_stable_route_and_source_ground_survive_reopen(tmp_path):
    store=create(tmp_path);bid=branch(store)
    first=store.get_head(bid)
    other=reopen(store)
    assert other.get_head(bid)==first
    records=other.changes(bid)['relations']
    assert {x['relation']['id'] for x in records}=={edge(1).id,edge(2).id}
    assert records[0]['relation']['relation_summary']==edge(1).relation_summary


def test_exact_packet_retry_does_not_repeat_event(tmp_path):
    store=create(tmp_path);key,packet,source=candidate([edge(1),edge(2)])
    first=store.accept(key,packet,source=source)
    before=store.status()['event_seq']
    assert store.accept(key,packet,source=source)==first
    assert store.status()['event_seq']==before


def test_one_sided_relation_expands_existing_branch(tmp_path):
    store=create(tmp_path);bid=branch(store)
    result=accept(store,[edge(3)],2)
    assert result['branches']==[bid] and result['created']==[]
    assert store.get_head(bid)['counts']['members']==4


def test_internal_link_only_increment_is_uncovered(tmp_path):
    store=create(tmp_path);bid=branch(store)
    basis=store.get_head(bid)['revision']
    store.describe(bid,'Neutral beginning and continuation.',through_revision=basis)
    correction=replace(edge(3,1,3),relation_kind='corrects',relation_summary='Neutral correction.')
    accept(store,[correction])
    head=store.get_head(bid)
    assert head['uncovered']=={'members':0,'relations':1}
    assert head['description']=='Neutral beginning and continuation.'
    assert store.changes(bid)['relations'][0]['relation']['relation_kind']=='corrects'


def test_cross_branch_link_does_not_merge_or_copy_members(tmp_path):
    store=create(tmp_path);a=branch(store)
    b=branch(store,[edge(20),edge(21)])
    accept(store,[edge(99,1,20)])
    assert store.get_head(a)['counts']['members']==3
    assert store.get_head(b)['counts']['members']==3
    assert store.get_head(a)['counts']['cross_relations']==1
    assert store.get_head(b)['counts']['cross_relations']==1
    assert store.changes(a)['relations'][-1]['internal'] is False


def test_deliberate_separate_history_permits_shared_originals(tmp_path):
    store=create(tmp_path);a=branch(store)
    result=accept(store,[edge(30,1,30),edge(31,30,31)],new_history_reason='Separate neutral history.')
    b=result['branches'][0]
    assert b!=a and store.branches_for(route(1))==sorted([a,b])
    assert store.get_head(a)['counts']['members']==3
    assert store.get_head(b)['counts']['members']==3


def test_head_recent_and_junction_roles_are_deduplicated(tmp_path):
    store=create(tmp_path);bid=branch(store)
    head=store.get_head(bid)
    assert len(head['members'])==3
    center=next(x for x in head['members'] if x['route']==route(2))
    assert set(center['roles'])=={'recent','junction'}


def test_description_uses_reviewed_old_basis_and_keeps_late_arrival(tmp_path):
    store=create(tmp_path);bid=branch(store)
    basis=store.get_head(bid)['revision']
    accept(store,[edge(3)])
    store.describe(bid,'Neutral earlier slice.',through_revision=basis)
    head=store.get_head(bid)
    assert head['uncovered']=={'members':1,'relations':1}
    assert reopen(store).get_head(bid)==head


def test_revision_cue_is_deliberate_and_relative_to_description(tmp_path):
    store=create(tmp_path);bid=branch(store)
    store.describe(bid,'Neutral first slice.',through_revision=store.get_head(bid)['revision'])
    accept(store,[edge(3)]);accept(store,[edge(4)])
    assert store.get_head(bid,deliberate=True)['revision_suggested'] is True
    assert store.get_head(bid)['revision_suggested'] is False


def test_selected_original_is_returned_intact_without_coverage_write(tmp_path):
    store=create(tmp_path);bid=branch(store)
    original={'review_id':route(2),'summary':'Neutral full original.\nSecond line.','rationale':'Exact reason.','valence':.7}
    before=store.get_head(bid)
    got=store.disclose(bid,route(2),reader=lambda r:original)
    assert got['item']==original and got['first_description_opportunity']
    assert store.get_head(bid)==before


def test_disclosure_rejects_nonmember_before_reader(tmp_path):
    store=create(tmp_path);bid=branch(store)
    def forbidden(*args):raise AssertionError('Unknown original must not be opened')
    with pytest.raises(ValueError):store.disclose(bid,route(90),reader=forbidden)


def test_reads_never_replay_or_write(tmp_path,monkeypatch):
    store=create(tmp_path);bid=branch(store)
    before={str(p.relative_to(store.root)):p.read_bytes() for p in store.root.rglob('*') if p.is_file()}
    def forbidden(*args,**kwargs):raise AssertionError('Read triggered repair')
    monkeypatch.setattr(store,'recover',forbidden)
    store.get_head(bid);store.get_map(bid);store.changes(bid)
    after={str(p.relative_to(store.root)):p.read_bytes() for p in store.root.rglob('*') if p.is_file()}
    assert before==after


def test_shared_hint_update_changes_all_affected_navigation(tmp_path):
    store=create(tmp_path);a=branch(store)
    b=accept(store,[edge(30,1,30),edge(31,30,31)],new_history_reason='Separate neutral history.')['branches'][0]
    store.update_hint(route(1),claim='Neutral landmark.',valence=.8,version='v2')
    for bid in (a,b):
        head=store.get_head(bid)
        assert next(x for x in head['members'] if x['route']==route(1))['claim']=='Neutral landmark.'


def test_navigation_budget_and_paged_growth_do_not_cover_it(tmp_path):
    store=create(tmp_path);bid=branch(store)
    small=store.get_map(bid,max_bytes=512)
    assert len(json.dumps(small,ensure_ascii=False).encode())<=512
    assert small['complete'] is False
    page=store.changes(bid,limit=1)
    assert len(page['relations'])==1 and page['has_more']
    last=store.changes(bid,after=page['next_after'],limit=1)
    assert len(last['relations'])==1 and not last['has_more']
    assert store.get_head(bid)['uncovered']['relations']==2


def test_event_published_before_projection_requires_explicit_recovery(tmp_path,monkeypatch):
    store=create(tmp_path)
    real=store._project
    def fail(*args,**kwargs):raise OSError('fixture projection unavailable')
    monkeypatch.setattr(store,'_project',fail)
    key,packet,source=candidate([edge(1),edge(2)])
    with pytest.raises(OSError):store.accept(key,packet,source=source)
    assert store.status()['ready'] is False
    other=reopen(store)
    first=other.accept(key,packet,source=source)
    assert len(first['branches'])==1 and other.status()['event_seq']==1


def test_missing_projection_rebuilds_only_on_explicit_recovery(tmp_path):
    store=create(tmp_path);bid=branch(store)
    store.describe(bid,'Neutral remembered path.',through_revision=1)
    expected=store.get_head(bid)
    (store.root/'projection.sqlite3').rename(store.root/'preserved-projection.sqlite3')
    other=api().BranchStore.open(store.root)
    with pytest.raises(ValueError):other.get_head(bid)
    other=reopen(other)
    assert other.get_head(bid)==expected


@pytest.mark.parametrize('bad',[True,'2',0,257])
def test_branch_config_rejects_untyped_or_out_of_range_minimum(tmp_path,bad):
    path=tmp_path/'bad.toml'
    value=json.dumps(bad).lower() if not isinstance(bad,str) else '"2"'
    path.write_text('[memory_branch]\nminimum_links='+value+'\n')
    with pytest.raises((ValueError,TypeError)):load_mneme_config(path)


def test_unretained_ground_is_rejected_before_publication(tmp_path):
    store=create(tmp_path);key,packet,source=candidate([edge(1),edge(2)])
    empty=IncrementalLinkIndex().snapshot()
    before=store.status()['event_seq']
    with pytest.raises(ValueError):store.accept(key,packet,source=empty)
    assert store.status()['event_seq']==before
