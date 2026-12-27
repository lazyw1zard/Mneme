import json
from dataclasses import replace
import sqlite3

import pytest
from mnion.branch_collection import _digest
from test_branches import create,branch,accept,candidate,reopen,api
from test_branch_work import route,edge


def test_description_cannot_claim_future_or_regress_coverage(tmp_path):
    store=create(tmp_path);bid=branch(store)
    before=store.status()['event_seq']
    with pytest.raises(ValueError):store.describe(bid,'Neutral text.',through_revision=2)
    assert store.status()['event_seq']==before
    accept(store,[edge(3)])
    store.describe(bid,'Neutral current.',through_revision=2)
    with pytest.raises(ValueError):store.describe(bid,'Neutral old.',through_revision=1)


def test_no_growth_delivery_does_not_offer_first_description(tmp_path):
    store=create(tmp_path);bid=branch(store)
    key,payload,source=candidate([edge(1),edge(2)])
    payload['scope']=route(2);key=_digest(payload)
    result=store.accept(key,payload,source=source)
    assert result['extended']==[] and not result['first_description_opportunity']
    assert store.get_head(bid)['revision']==1


def test_projection_ahead_of_head_recovers_without_reapplying(tmp_path,monkeypatch):
    store=create(tmp_path);real=store._head_write
    def fail(*args):raise OSError('fixture head unavailable')
    monkeypatch.setattr(store,'_head_write',fail)
    with pytest.raises(OSError):accept(store,[edge(1),edge(2)])
    with pytest.raises(OSError):store.recover()
    monkeypatch.setattr(store,'_head_write',real)
    other=reopen(store)
    assert other.status()['ready'] and other.status()['event_seq']==1


def test_ignored_degree_update_rolls_back_projection(tmp_path):
    store=create(tmp_path);bid=branch(store)
    c=sqlite3.connect(store.root/'projection.sqlite3')
    c.execute('CREATE TRIGGER ignore_degree BEFORE UPDATE OF degree ON members BEGIN SELECT RAISE(IGNORE); END;')
    c.close()
    with pytest.raises(ValueError):accept(store,[edge(3,1,3)])
    assert not store.status()['ready']


def test_full_map_checks_actual_retained_grounds(tmp_path):
    store=create(tmp_path);bid=branch(store)
    p=store.root/'grounds'/(edge(1).id+'.json')
    value=json.loads(p.read_bytes());value['relation_summary']='Changed fixture evidence.'
    p.write_text(json.dumps(value))
    before=p.read_bytes()
    with pytest.raises(ValueError):store.get_map(bid)
    assert p.read_bytes()==before


def test_large_original_is_explicitly_withheld_not_truncated(tmp_path):
    store=create(tmp_path);bid=branch(store)
    original={'review_id':route(2),'summary':'Neutral original. '*1000}
    result=store.disclose(bid,route(2),reader=lambda _:original,max_bytes=512)
    assert result['complete'] is False and result['item'] is None
    assert result['original_route']==route(2)
    full=store.disclose(bid,route(2),reader=lambda _:original,max_bytes=65536)
    assert full['item']==original and full['complete'] is True


def test_candidate_coverage_must_name_actual_retained_packet_grounds(tmp_path):
    store=create(tmp_path);key,packet,source=candidate([edge(1),edge(2)])
    packet['covered_changes']=['connection_'+'f'*32];key=_digest(packet)
    before=store.status()['event_seq']
    with pytest.raises(ValueError):store.accept(key,packet,source=source)
    assert store.status()['event_seq']==before


def test_candidate_counts_are_not_bool_aliases(tmp_path):
    store=create(tmp_path);key,packet,source=candidate([edge(1)])
    packet['candidate']['unique_links']=True;key=_digest(packet)
    with pytest.raises(ValueError):store.accept(key,packet,source=source)


def test_disclosure_never_returns_unrelated_packet_receipt(tmp_path):
    from mnion.read_model import MnionItem
    from mnion.micro_consolidation import Mnion
    store=create(tmp_path);bid=branch(store)
    original=MnionItem(route(2),Mnion('Neutral selected body.',.5),[],None,[],
        {'mnions':[{'summary':'unrelated-private-fixture'}]})
    result=store.disclose(bid,route(2),reader=lambda _:original)
    from dataclasses import asdict,is_dataclass
    item=asdict(result['item']) if is_dataclass(result['item']) else result['item']
    assert item['mnion']['summary']=='Neutral selected body.'
    assert 'receipt' not in item
    assert 'unrelated-private-fixture' not in json.dumps(item)


def test_ignored_branch_counters_cannot_acknowledge_delivery(tmp_path):
    import sqlite3
    store=create(tmp_path);key,packet,source=candidate([edge(1),edge(2)])
    c=sqlite3.connect(store.root/'projection.sqlite3')
    c.execute('CREATE TRIGGER ignore_counts BEFORE UPDATE ON branches BEGIN SELECT RAISE(IGNORE); END');c.close()
    with pytest.raises(ValueError):store.accept(key,packet,source=source)
    assert store.status()['ready'] is False
    c=sqlite3.connect(store.root/'projection.sqlite3')
    assert c.execute('SELECT COUNT(*) FROM members').fetchone()[0]==0
    c.close()


def test_ignored_description_coverage_cannot_claim_success(tmp_path):
    import sqlite3
    store=create(tmp_path);bid=branch(store)
    c=sqlite3.connect(store.root/'projection.sqlite3')
    c.execute('CREATE TRIGGER ignore_coverage AFTER UPDATE OF description ON branches BEGIN UPDATE branches SET covered_grounds=0 WHERE id=NEW.id; END');c.close()
    with pytest.raises(ValueError):store.describe(bid,'Neutral accepted basis.',through_revision=1)
    assert store.status()['ready'] is False


def test_ignored_projection_head_rolls_back_before_success(tmp_path):
    import sqlite3
    store=create(tmp_path);key,packet,source=candidate([edge(1),edge(2)])
    c=sqlite3.connect(store.root/'projection.sqlite3')
    c.execute("CREATE TRIGGER ignore_head BEFORE UPDATE ON meta WHEN NEW.k='seq' BEGIN SELECT RAISE(IGNORE); END");c.close()
    with pytest.raises(ValueError):store.accept(key,packet,source=source)
    c=sqlite3.connect(store.root/'projection.sqlite3')
    assert dict(c.execute('SELECT k,v FROM meta'))['digest']=='0'*64
    c.close()


def test_disclosure_does_not_visit_unselected_packet(tmp_path):
    from mnion.read_model import MnionItem
    from mnion.micro_consolidation import Mnion
    store=create(tmp_path);bid=branch(store)
    unused={};unused['cycle']=unused
    original=MnionItem(route(2),Mnion('Neutral selected.',.5),[],None,[],unused)
    result=store.disclose(bid,route(2),reader=lambda _:original)
    assert result['item']['mnion']['summary']=='Neutral selected.'


def test_head_uses_one_read_snapshot_during_concurrent_growth(tmp_path,monkeypatch):
    store=create(tmp_path);bid=branch(store)
    c=sqlite3.connect(store.root/'projection.sqlite3');c.execute('PRAGMA journal_mode=WAL');c.close()
    real=store._row;fired=[]
    def during(c,route):
        value=real(c,route)
        if not fired:
            fired.append(True);accept(store,[edge(3)])
        return value
    monkeypatch.setattr(store,'_row',during)
    head=store.get_head(bid)
    assert head['counts']['members']==3
    assert route(4) not in {x['route'] for x in head['members']}


def test_map_does_not_mix_closed_head_with_newer_map(tmp_path,monkeypatch):
    store=create(tmp_path);bid=branch(store);real=store.get_head;fired=[]
    def changed(*args,**kwargs):
        value=real(*args,**kwargs)
        if not fired:
            fired.append(True);accept(store,[edge(3)])
        return value
    monkeypatch.setattr(store,'get_head',changed)
    view=store.get_map(bid)
    assert view['head']['counts']['members']==len(view['members'])
    assert view['head']['counts']['internal_relations']==len(view['relations'])


def test_protected_destination_rejected_without_effects(tmp_path):
    protected=tmp_path/'protected';protected.mkdir();(protected/'keep').write_bytes(b'preserve')
    with pytest.raises(ValueError):api().BranchStore.create(protected/'branches',protected_paths=[protected])
    assert [p.name for p in protected.iterdir()]==['keep']


def test_projection_alias_is_not_opened_as_owned_storage(tmp_path):
    store=create(tmp_path);branch(store)
    projection=store.root/'projection.sqlite3'
    foreign=tmp_path/'foreign';foreign.write_bytes(b'preserve')
    projection.rename(store.root/'saved-projection')
    projection.symlink_to(foreign)
    with pytest.raises(ValueError):store.recover()
    assert foreign.read_bytes()==b'preserve'
