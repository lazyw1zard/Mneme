"""Addressable branches: retained grounds/events, indexed read-only projection.

No body synthesis, model, live discovery or read-time repair. Event replay is
explicit; SQLite is an internal reconstructable projection, not agent context.
"""
from collections import defaultdict, deque
from contextlib import contextmanager
from dataclasses import asdict, is_dataclass
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile
import uuid

from .branch_collection import _digest, _link, _positive, _route, _seal, write_checkpoint
from .branch_recovery import (_json, _read, _regular, _separate, _sync, _unseal,
                              RecoveryRequired, StoreBusy)
from .config import MnemeConfig

MAX_EVENT=2*1024*1024
FANOUT=16
BRANCH=re.compile(r'branch_[0-9a-f]{32}')
SCHEMA='''
CREATE TABLE meta(k TEXT PRIMARY KEY,v TEXT NOT NULL);
CREATE TABLE branches(id TEXT PRIMARY KEY,rev INTEGER NOT NULL,members INTEGER NOT NULL,
 links INTEGER NOT NULL,crosses INTEGER NOT NULL,grounds INTEGER NOT NULL,cost INTEGER NOT NULL,
 description TEXT,covered_rev INTEGER NOT NULL,covered_members INTEGER NOT NULL,
 covered_grounds INTEGER NOT NULL,baseline TEXT NOT NULL);
CREATE TABLE members(branch TEXT,route TEXT,position INTEGER,degree INTEGER,claim TEXT,
 valence REAL,version TEXT,cost INTEGER,PRIMARY KEY(branch,route));
CREATE INDEX member_lookup ON members(route,branch);
CREATE INDEX recent_lookup ON members(branch,position DESC,route);
CREATE INDEX junction_lookup ON members(branch,degree DESC,position,route);
CREATE TABLE links(branch TEXT,id TEXT,position INTEGER,rev INTEGER,internal INTEGER,payload TEXT,
 PRIMARY KEY(branch,id));
CREATE INDEX growth_lookup ON links(branch,position);
CREATE TABLE versions(branch TEXT,rev INTEGER,members INTEGER,grounds INTEGER,recent TEXT,
 PRIMARY KEY(branch,rev));
CREATE TABLE deliveries(id TEXT PRIMARY KEY,intent TEXT,result TEXT);
'''


def encoded(value):return json.dumps(value,ensure_ascii=False,sort_keys=True,allow_nan=False)
def size(value):return len(encoded(value).encode('utf-8'))


def bid(value):
    if type(value) is not str or not BRANCH.fullmatch(value):raise ValueError('Use an exact branch route')
    return value


def count(value,maximum=2**63-1):
    if type(value) is not int or not 0<=value<=maximum:raise ValueError('Invalid literal count')
    return value


class BranchStore:
    root: Path
    cfg: dict
    manifest: dict
    protected: tuple
    pin: tuple
    busy: bool

    @classmethod
    def create(cls,root,*,config=None,protected_paths=(),identity=None):
        root=Path(root);protected=tuple(Path(p) for p in protected_paths)
        for p in protected:_separate(root,p,protected)
        cfg=config or MnemeConfig();minimum=cfg.memory_branch.minimum_links
        _positive(minimum,256,'minimum_links')
        if root.exists() or root.is_symlink():raise FileExistsError('Use a NEW owned branch namespace')
        identity=uuid.uuid4().hex if identity is None else identity
        if type(identity) is not str or not re.fullmatch('[0-9a-f]{32}',identity):raise ValueError('Invalid store identity')
        root.mkdir(mode=0o700)
        for name in ('events','grounds'):(root/name).mkdir(mode=0o700)
        manifest=_seal({'format':1,'kind':'mneme-branches','identity':identity,'minimum_links':minimum})
        write_checkpoint(root/'manifest.json',manifest)
        write_checkpoint(root/'head.json',_seal({'format':1,'identity':manifest['identity'],'seq':0,'digest':'0'*64}))
        fd=os.open(root/'writer.lock',os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600);os.close(fd)
        self=cls.open(root,protected_paths=protected)
        self._init_projection()
        return self

    @classmethod
    def open(cls,root,*,protected_paths=()):
        self=cls.__new__(cls);self.root=Path(root)
        self.protected=tuple(Path(p) for p in protected_paths);self.busy=False
        if self.root.is_symlink() or not self.root.is_dir():raise ValueError('Owned branch directory unavailable')
        st=self.root.stat();self.pin=(st.st_dev,st.st_ino)
        self.manifest=_json(_read(self.root/'manifest.json',32768))
        self.cfg=_unseal(self.manifest,{'format','kind','identity','minimum_links'})
        if (type(self.cfg['format']) is not int or self.cfg['format']!=1 or self.cfg['kind']!='mneme-branches'
            or type(self.cfg['identity']) is not str or not re.fullmatch('[0-9a-f]{32}',self.cfg['identity'])):
            raise ValueError('Unknown branch namespace')
        _positive(self.cfg['minimum_links'],256,'minimum_links')
        self._guard();return self

    def _guard(self):
        st=self.root.lstat()
        if self.root.is_symlink() or (st.st_dev,st.st_ino)!=self.pin:raise ValueError('Branch namespace changed')
        for p in self.protected:_separate(self.root,p,self.protected)
        if _digest(_json(_read(self.root/'manifest.json',32768)))!=_digest(self.manifest):
            raise ValueError('Owned branch context changed')
        for name in ('events','grounds'):
            p=self.root/name
            if p.is_symlink() or not p.is_dir():raise ValueError('Invalid owned evidence directory')
        _regular(self.root/'writer.lock',32768)
        self._head()

    def _head(self):
        h=_unseal(_json(_read(self.root/'head.json',32768)),{'format','identity','seq','digest'})
        if (type(h['format']) is not int or h['format']!=1 or h['identity']!=self.cfg['identity'] or
            type(h['digest']) is not str or not re.fullmatch('[0-9a-f]{64}',h['digest'])):
            raise ValueError('Invalid branch event head')
        count(h['seq']);return h

    def _event_path(self,n):return self.root/'events'/f'{n:020d}.json'

    def _ground(self,ident):
        if type(ident) is not str or not re.fullmatch('connection_[0-9a-f]{32}',ident):
            raise ValueError('Use an exact retained relation ID')
        path=self.root/'grounds'/(ident+'.json')
        record=_link(_json(_read(path,65536)))
        if record.id!=ident:raise ValueError('Retained relation identity mismatch')
        return record

    @contextmanager
    def _writer(self):
        self._guard()
        if self.busy:raise StoreBusy('One branch writer at a time')
        fd=os.open(self.root/'writer.lock',os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        try:
            try:
                import fcntl
                fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError as exc:raise StoreBusy('Branch writer is busy') from exc
            self.busy=True;self._guard();yield
        finally:self.busy=False;os.close(fd)

    def _init_projection(self):
        path=self.root/'projection.sqlite3'
        if path.exists() or path.is_symlink():raise ValueError('Do not replace an unknown projection')
        fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600);os.close(fd)
        c=sqlite3.connect(path,timeout=.05)
        try:
            c.executescript(SCHEMA)
            with c:
                c.executemany('INSERT INTO meta VALUES(?,?)',[('identity',self.cfg['identity']),('seq','0'),('digest','0'*64)])
        finally:c.close()

    def _conn(self,write=False):
        path=self.root/'projection.sqlite3';_regular(path)
        c=sqlite3.connect(path.resolve().as_uri()+('?mode=rw' if write else '?mode=ro'),uri=True,timeout=.05)
        c.row_factory=sqlite3.Row
        try:
            if not write:
                c.execute('PRAGMA query_only=ON')
                c.execute('BEGIN')
            if dict(c.execute('SELECT k,v FROM meta'))['identity']!=self.cfg['identity']:
                raise ValueError('Unknown branch projection identity')
            return c
        except BaseException:c.close();raise

    def _snapshot(self):
        c=self._conn()
        try:
            h=self._head();m=dict(c.execute('SELECT k,v FROM meta'))
            if int(m['seq'])!=h['seq'] or m['digest']!=h['digest'] or self._event_path(h['seq']+1).exists():
                raise RecoveryRequired('Read snapshot is not the committed semantic head')
            return c
        except BaseException:c.close();raise

    def status(self):
        self._guard();h=self._head()
        try:
            c=self._conn()
            try:m=dict(c.execute('SELECT k,v FROM meta'))
            finally:c.close()
            ready=int(m['seq'])==h['seq'] and m['digest']==h['digest']
        except (OSError,ValueError,sqlite3.Error,KeyError):ready=False
        return {'ready':ready and not self._event_path(h['seq']+1).exists(),'event_seq':h['seq']}

    def _ready(self):
        if not self.status()['ready']:raise RecoveryRequired('Branch projection needs explicit recovery')

    def _row(self,c,branch):
        row=c.execute('SELECT * FROM branches WHERE id=?',(bid(branch),)).fetchone()
        if row is None:raise ValueError('Unknown branch route')
        return dict(row)

    def _memberships(self,c,route):
        rows=c.execute('SELECT branch FROM members WHERE route=? ORDER BY branch LIMIT ?',(_route(route),FANOUT+1)).fetchall()
        if len(rows)>FANOUT:raise ValueError('Membership fanout needs an explicit narrower operation')
        return {r[0] for r in rows}

    def branches_for(self,route):
        self._ready();c=self._snapshot()
        try:return sorted(self._memberships(c,route))
        finally:c.close()

    def _plan(self,c,records,reason):
        members={r:self._memberships(c,r) for x in records for r in (x.source_review_id,x.target_review_id)}
        actions=defaultdict(lambda:{'internal':[],'cross':[]});created=[]
        if reason is not None:
            if type(reason) is not str or not reason.strip() or len(reason)>1200:raise ValueError('Separate history needs an explicit bounded reason')
            members={r:set() for r in members}
        incident=defaultdict(list)
        for i,x in enumerate(records):
            incident[x.source_review_id].append(i);incident[x.target_review_id].append(i)
        queue=deque(range(len(records)));waiting=set(range(len(records)));untouched=set()
        while queue:
            i=queue.popleft()
            if i not in waiting:continue
            x=records[i];a,b=x.source_review_id,x.target_review_id;left,right=members[a],members[b]
            common=left&right
            if common or bool(left)^bool(right):
                targets=common or left or right
                for branch in sorted(targets):
                    actions[branch]['internal'].append(x.id)
                    for route in (a,b):
                        if branch not in members[route]:
                            members[route].add(branch)
                            if len(members[route])>FANOUT:raise ValueError('Membership fanout exceeded')
                            queue.extend(j for j in incident[route] if j in waiting and j!=i)
                waiting.remove(i)
            elif left and right:
                for branch in sorted(left|right):actions[branch]['cross'].append(x.id)
                waiting.remove(i)
            else:untouched.add(i)
        # Only the bounded unassigned candidate is inspected, never the whole graph.
        remaining=set(waiting)
        while remaining:
            start=min(remaining);component={start};remaining.remove(start);q=deque([start])
            while q:
                x=records[q.popleft()]
                for route in (x.source_review_id,x.target_review_id):
                    for j in incident[route]:
                        if j in remaining:remaining.remove(j);component.add(j);q.append(j)
            ids=[records[i].id for i in sorted(component)]
            if len(ids)<self.cfg['minimum_links']:continue
            branch='branch_'+_digest({'store':self.cfg['identity'],'grounds':sorted(ids)})[:32]
            if c.execute('SELECT 1 FROM branches WHERE id=?',(branch,)).fetchone() is None:created.append(branch)
            actions[branch]['internal'].extend(ids)
        return dict(actions),sorted(created)

    def _result(self,c,actions,created,seq):
        changed=[];opportunity=False
        for branch,action in actions.items():
            row=c.execute('SELECT description FROM branches WHERE id=?',(branch,)).fetchone()
            ids=action['internal']+action['cross']
            if row is None or any(c.execute('SELECT 1 FROM links WHERE branch=? AND id=?',(branch,i)).fetchone() is None for i in ids):
                changed.append(branch)
                opportunity=opportunity or row is None or row[0] is None
        return {'ok':True,'branches':sorted(actions),'created':created,
                'extended':sorted(set(changed)-set(created)),
                'first_description_opportunity':opportunity,'event_seq':seq}

    def _head_write(self,event):
        value=_seal({'format':1,'identity':self.cfg['identity'],'seq':event['seq'],'digest':event['checksum']})
        fd,path=tempfile.mkstemp(prefix='.head-',dir=self.root)
        try:
            with os.fdopen(fd,'w',encoding='utf-8') as stream:
                stream.write(encoded(value)+'\n');stream.flush();os.fsync(stream.fileno())
            self._head();os.replace(path,self.root/'head.json');_sync(self.root)
        finally:
            if os.path.exists(path):os.unlink(path)

    def _publish(self,kind,payload):
        self._ready();h=self._head()
        event=_seal({'format':1,'identity':self.cfg['identity'],'seq':h['seq']+1,'previous':h['digest'],
                     'kind':kind,'payload':payload})
        if size(event)>MAX_EVENT:raise ValueError('Semantic event exceeds bounded payload')
        write_checkpoint(self._event_path(event['seq']),event)
        self._head_write(event)
        self._project(event)

    def accept(self,key,packet,*,source,new_history_reason=None):
        if type(key) is not str or not re.fullmatch('[0-9a-f]{64}',key) or type(packet) is not dict or _digest(packet)!=key:
            raise ValueError('Exact candidate key/packet required')
        if size(packet)>4*1024*1024:raise ValueError('Candidate payload exceeds bound')
        candidate=packet.get('candidate')
        if type(candidate) is not dict or candidate.get('status') not in ('ready','insufficient'):
            raise ValueError('Only a completed bounded local candidate may be delivered')
        rows=candidate.get('links')
        if type(rows) is not list or not 1<=len(rows)<=256:raise ValueError('Bounded actual grounds required')
        records=[_link(x) for x in rows]
        if len({x.id for x in records})!=len(records):raise ValueError('Repeated ground in candidate')
        if any(source.connection(x.id)!=x for x in records):raise ValueError('Candidate ground is not retained in supplied source')
        if (set(packet)!={'format','scope','seed','source_revision','candidate','covered_changes'} or
            type(packet['format']) is not int or packet['format']!=1 or
            type(candidate.get('unique_links')) is not int or candidate['unique_links']!=len(records)):
            raise ValueError('Invalid typed candidate metadata')
        scope=_route(packet['scope']);_route(packet['seed'])
        if not source.has_item(scope):raise ValueError('Candidate scope is not retained')
        covered=packet['covered_changes']
        ids={x.id for x in records}
        if (type(covered) is not list or not covered or any(type(x) is not str or x not in ids for x in covered)
            or len(covered)!=len(set(covered))):raise ValueError('Invalid actual changed-ground coverage')
        intent=_digest({'packet':packet,'reason':new_history_reason})
        with self._writer():
            self._ready();c=self._snapshot()
            try:
                old=c.execute('SELECT intent,result FROM deliveries WHERE id=?',(key,)).fetchone()
                if old is not None:
                    if old[0]!=intent:raise ValueError('Delivery ID cannot change its intent')
                    return json.loads(old[1])
                actions,created=self._plan(c,records,new_history_reason)
                result=self._result(c,actions,created,self._head()['seq']+1)
            finally:c.close()
            for record in records:
                path=self.root/'grounds'/(record.id+'.json')
                if path.exists() or path.is_symlink():
                    if self._ground(record.id)!=record:raise ValueError('Conflicting retained ground; preserve original')
                else:write_checkpoint(path,asdict(record))
            self._publish('apply',{'key':key,'intent':intent,'grounds':[x.id for x in records],
                                   'reason':new_history_reason,'result':result})
            return result

    def _add_member(self,c,branch,route):
        if c.execute('SELECT 1 FROM members WHERE branch=? AND route=?',(branch,route)).fetchone():return
        meta=self._row(c,branch);position=meta['members']+1
        hint=c.execute('SELECT claim,valence,version FROM members WHERE route=? LIMIT 1',(route,)).fetchone()
        claim,valence,version=tuple(hint) if hint is not None else (None,None,None)
        cost=size({'route':route,'claim':claim,'valence':valence})+96
        c.execute('INSERT INTO members VALUES(?,?,?,?,?,?,?,?)',(branch,route,position,0,claim,valence,version,cost))
        if c.execute('SELECT 1 FROM members WHERE branch=? AND route=?',(branch,route)).fetchone() is None:
            raise ValueError('Member projection readback failed')
        c.execute('UPDATE branches SET members=members+1,cost=cost+? WHERE id=?',(cost,branch))
        after=self._row(c,branch)
        if (after['members'],after['cost'])!=(meta['members']+1,meta['cost']+cost):
            raise ValueError('Member counters readback failed')

    def _structure(self,c,branch,action):
        if c.execute('SELECT 1 FROM branches WHERE id=?',(branch,)).fetchone() is None:
            c.execute('INSERT INTO branches VALUES(?,0,0,0,0,0,0,NULL,0,0,0,?)',(branch,'[]'))
            self._row(c,branch)
        meta=self._row(c,branch);revision=meta['rev']+1;changed=False
        for internal,ids in ((True,action['internal']),(False,action['cross'])):
            for ident in ids:
                record=self._ground(ident);payload=encoded(asdict(record))
                prior=c.execute('SELECT payload,internal FROM links WHERE branch=? AND id=?',(branch,ident)).fetchone()
                if prior is not None:
                    if prior[0]!=payload:raise ValueError('Ground projection conflicts with canonical evidence')
                    continue
                if internal:
                    for route in (record.source_review_id,record.target_review_id):self._add_member(c,branch,route)
                meta=self._row(c,branch);position=meta['grounds']+1
                c.execute('INSERT INTO links VALUES(?,?,?,?,?,?)',(branch,ident,position,revision,int(internal),payload))
                check=c.execute('SELECT payload,internal FROM links WHERE branch=? AND id=?',(branch,ident)).fetchone()
                if check is None or tuple(check)!=(payload,int(internal)):raise ValueError('Ground projection readback failed')
                if internal:
                    for route in (record.source_review_id,record.target_review_id):
                        degree=c.execute('SELECT degree FROM members WHERE branch=? AND route=?',(branch,route)).fetchone()[0]
                        c.execute('UPDATE members SET degree=degree+1 WHERE branch=? AND route=?',(branch,route))
                        if c.execute('SELECT degree FROM members WHERE branch=? AND route=?',(branch,route)).fetchone()[0]!=degree+1:
                            raise ValueError('Junction projection readback failed')
                c.execute('UPDATE branches SET grounds=grounds+1,links=links+?,crosses=crosses+?,cost=cost+? WHERE id=?',
                          (int(internal),int(not internal),size({'relation':asdict(record),'internal':internal})+96,branch))
                after=self._row(c,branch)
                if (after['grounds'],after['links'],after['crosses'],after['cost'])!=(meta['grounds']+1,meta['links']+int(internal),meta['crosses']+int(not internal),meta['cost']+size({'relation':asdict(record),'internal':internal})+96):
                    raise ValueError('Relation counters readback failed')
                changed=True
        if changed:
            c.execute('UPDATE branches SET rev=? WHERE id=?',(revision,branch))
            meta=self._row(c,branch)
            if meta['rev']!=revision:raise ValueError('Revision readback failed')
            recent=[r[0] for r in c.execute('SELECT route FROM members WHERE branch=? ORDER BY position DESC,route LIMIT 3',(branch,))]
            expected=(branch,revision,meta['members'],meta['grounds'],encoded(recent))
            c.execute('INSERT INTO versions VALUES(?,?,?,?,?)',expected)
            row=c.execute('SELECT * FROM versions WHERE branch=? AND rev=?',(branch,revision)).fetchone()
            if row is None or tuple(row)!=expected:raise ValueError('Description basis readback failed')

    def _project(self,event):
        core=_unseal(event,{'format','identity','seq','previous','kind','payload'})
        if type(core['format']) is not int or core['format']!=1 or core['identity']!=self.cfg['identity']:
            raise ValueError('Invalid semantic event identity')
        c=self._conn(True)
        try:
            c.execute('BEGIN IMMEDIATE')
            m=dict(c.execute('SELECT k,v FROM meta'))
            if type(core['seq']) is not int or core['seq']!=int(m['seq'])+1 or core['previous']!=m['digest']:
                raise ValueError('Semantic history order mismatch')
            p=core['payload']
            if core['kind']=='apply':
                if type(p) is not dict or set(p)!={'key','intent','grounds','reason','result'}:raise ValueError('Invalid apply event')
                if type(p['grounds']) is not list or not 1<=len(p['grounds'])<=256:raise ValueError('Invalid ground batch')
                records=[self._ground(ident) for ident in p['grounds']]
                actions,created=self._plan(c,records,p['reason'])
                expected=self._result(c,actions,created,core['seq'])
                if _digest(expected)!=_digest(p['result']):raise ValueError('Semantic apply result cannot be reconstructed')
                for branch,action in actions.items():self._structure(c,bid(branch),action)
                c.execute('INSERT INTO deliveries VALUES(?,?,?)',(p['key'],p['intent'],encoded(expected)))
                row=c.execute('SELECT intent,result FROM deliveries WHERE id=?',(p['key'],)).fetchone()
                if row is None or tuple(row)!=(p['intent'],encoded(expected)):raise ValueError('Delivery projection readback failed')
            elif core['kind']=='describe':
                if type(p) is not dict or set(p)!={'branch','text','through'}:raise ValueError('Invalid description event')
                self._validate_description(c,p['branch'],p['text'],p['through'])
                basis=c.execute('SELECT * FROM versions WHERE branch=? AND rev=?',(p['branch'],p['through'])).fetchone()
                c.execute('UPDATE branches SET description=?,covered_rev=?,covered_members=?,covered_grounds=?,baseline=? WHERE id=?',
                    (p['text'],p['through'],basis['members'],basis['grounds'],basis['recent'],p['branch']))
                row=self._row(c,p['branch'])
                if (row['description'],row['covered_rev'],row['covered_members'],row['covered_grounds'],row['baseline'])!=(p['text'],p['through'],basis['members'],basis['grounds'],basis['recent']):
                    raise ValueError('Description coverage readback failed')
            elif core['kind']=='hint':
                if type(p) is not dict or set(p)!={'route','claim','valence','version'}:raise ValueError('Invalid hint event')
                self._validate_hint(**p)
                for branch in sorted(self._memberships(c,p['route'])):
                    old=c.execute('SELECT cost FROM members WHERE branch=? AND route=?',(branch,p['route'])).fetchone()[0]
                    cost=size({'route':p['route'],'claim':p['claim'],'valence':p['valence']})+96
                    c.execute('UPDATE members SET claim=?,valence=?,version=?,cost=? WHERE branch=? AND route=?',
                              (p['claim'],p['valence'],p['version'],cost,branch,p['route']))
                    c.execute('UPDATE branches SET cost=cost+? WHERE id=?',(cost-old,branch))
                    row=c.execute('SELECT claim,valence,version FROM members WHERE branch=? AND route=?',(branch,p['route'])).fetchone()
                    if tuple(row)!=(p['claim'],p['valence'],p['version']):raise ValueError('Hint readback failed')
            else:raise ValueError('Unknown semantic event kind')
            c.execute('UPDATE meta SET v=? WHERE k=?',(str(core['seq']),'seq'))
            c.execute('UPDATE meta SET v=? WHERE k=?',(event['checksum'],'digest'))
            if dict(c.execute('SELECT k,v FROM meta'))!={'identity':self.cfg['identity'],'seq':str(core['seq']),'digest':event['checksum']}:
                raise ValueError('Projection head readback failed')
            c.commit()
        except BaseException:c.rollback();raise
        finally:c.close()

    def recover(self,*,max_events=8,max_bytes=8*1024*1024):
        _positive(max_events,4096,'max_events');_positive(max_bytes,32*1024*1024,'max_bytes')
        with self._writer():
            if not (self.root/'projection.sqlite3').exists():self._init_projection()
            c=self._conn()
            try:m=dict(c.execute('SELECT k,v FROM meta'))
            finally:c.close()
            n=int(m['seq']);used=events=0
            h=self._head()
            if n>h['seq']:
                if n!=h['seq']+1:raise ValueError('Projection is ahead of an unknown history')
                event=_json(_read(self._event_path(n),MAX_EVENT))
                core=_unseal(event,{'format','identity','seq','previous','kind','payload'})
                if (core['seq']!=n or core['identity']!=self.cfg['identity'] or
                    core['previous']!=h['digest'] or event['checksum']!=m['digest']):
                    raise ValueError('Projection cannot recover an unverified head')
                self._head_write(event)
            while events<max_events:
                h=self._head();path=self._event_path(n+1)
                if not path.exists():
                    if h['seq']!=n or h['digest']!=m['digest']:raise ValueError('Committed semantic event is missing')
                    break
                length=_regular(path,MAX_EVENT).st_size
                if used+length>max_bytes:break
                event=_json(_read(path,MAX_EVENT))
                self._project(event)
                if h['seq']<event['seq']:self._head_write(event)
                n=event['seq'];m['digest']=event['checksum'];events+=1;used+=length
            return {'events':events,'bytes':used,**self.status()}

    def _validate_description(self,c,branch,text,through):
        meta=self._row(c,branch);count(through)
        if type(text) is not str or not text.strip() or len(text)>4096:raise ValueError('Explicit bounded authorial text required')
        text.encode('utf-8')
        if through<meta['covered_rev'] or c.execute('SELECT 1 FROM versions WHERE branch=? AND rev=?',(branch,through)).fetchone() is None:
            raise ValueError('Description must cover an actual non-regressing structure revision')

    def describe(self,branch,text,*,through_revision):
        with self._writer():
            self._ready();c=self._snapshot()
            try:
                self._validate_description(c,branch,text,through_revision)
                meta=self._row(c,branch)
                if meta['description']==text and meta['covered_rev']==through_revision:return self.get_head(branch)
            finally:c.close()
            self._publish('describe',{'branch':branch,'text':text,'through':through_revision})
            return self.get_head(branch)

    def _validate_hint(self,route,claim,valence,version):
        _route(route)
        if claim is not None and (type(claim) is not str or not claim.strip() or len(claim)>240):raise ValueError('Invalid retained navigation claim')
        if claim is not None:claim.encode('utf-8')
        if type(valence) not in (int,float) or not 0<=valence<=1:raise ValueError('Invalid source valence')
        if type(version) is not str or not version or len(version)>128:raise ValueError('Bounded source version required')

    def update_hint(self,route,*,claim,valence,version):
        self._validate_hint(route,claim,valence,version)
        with self._writer():
            self._ready();c=self._snapshot()
            try:
                targets=self._memberships(c,route)
                unchanged=all(tuple(c.execute('SELECT claim,valence,version FROM members WHERE branch=? AND route=?',(b,route)).fetchone())==(claim,valence,version) for b in targets)
            finally:c.close()
            if targets and not unchanged:self._publish('hint',{'route':route,'claim':claim,'valence':valence,'version':version})

    def get_head(self,branch,*,deliberate=False):
        if type(deliberate) is not bool:raise ValueError('Deliberate access must be boolean')
        self._ready();c=self._snapshot()
        try:return self._head_view(c,branch,deliberate)
        finally:c.close()

    def _head_view(self,c,branch,deliberate=False):
        meta=self._row(c,branch)
        recent=[r[0] for r in c.execute('SELECT route FROM members WHERE branch=? ORDER BY position DESC,route LIMIT 3',(branch,))]
        junctions=[r[0] for r in c.execute('SELECT route FROM members WHERE branch=? AND degree>0 ORDER BY degree DESC,position,route LIMIT 3',(branch,))]
        nodes=[]
        for route in dict.fromkeys(recent+junctions):
            row=c.execute('SELECT claim,valence,version FROM members WHERE branch=? AND route=?',(branch,route)).fetchone()
            nodes.append({'route':route,'claim':row[0],'valence':row[1],'hint_version':row[2],
                          'roles':(['recent'] if route in recent else [])+(['junction'] if route in junctions else [])})
        return {'branch':branch,'revision':meta['rev'],'description':meta['description'],
            'covered_revision':meta['covered_rev'],'counts':{'members':meta['members'],'internal_relations':meta['links'],'cross_relations':meta['crosses']},
            'uncovered':{'members':meta['members']-meta['covered_members'],'relations':meta['grounds']-meta['covered_grounds']},
            'members':nodes,'revision_suggested':bool(deliberate and meta['description'] is not None and len(set(recent)-set(json.loads(meta['baseline'])))>=2),
            'navigation_cost':meta['cost'],'hint_freshness':'retained_projection_snapshot'}

    def changes(self,branch,*,after=None,limit=16,max_bytes=32768):
        _positive(limit,64,'limit');_positive(max_bytes,65536,'max_bytes')
        self._ready();c=self._snapshot()
        try:
            meta=self._row(c,branch);after=meta['covered_grounds'] if after is None else count(after)
            if after>meta['grounds']:raise ValueError('Unknown growth position')
            result={'branch':branch,'relations':[],'has_more':after<meta['grounds'],'next_after':after,'through':meta['grounds']}
            rows=c.execute('SELECT id,position,rev,internal,payload FROM links WHERE branch=? AND position>? ORDER BY position LIMIT ?',
                           (branch,after,limit+1)).fetchall()
            for row in rows[:limit]:
                record=self._ground(row['id'])
                if encoded(asdict(record))!=row['payload']:raise ValueError('Ground projection unavailable')
                entry={'position':row['position'],'revision':row['rev'],'internal':bool(row['internal']),'relation':asdict(record)}
                trial={**result,'relations':[*result['relations'],entry],'next_after':row['position']}
                if size(trial)>max_bytes:break
                result=trial
            result['has_more']=result['next_after']<meta['grounds']
            if size(result)>max_bytes:raise ValueError('Growth framing exceeds output budget')
            return result
        finally:c.close()

    def get_map(self,branch,*,max_bytes=32768):
        _positive(max_bytes,65536,'max_bytes');self._ready();c=self._snapshot()
        try:
            head=self._head_view(c,branch);meta=self._row(c,branch)
            if meta['cost']+size(head)+256>max_bytes:
                result={'branch':branch,'complete':False,'reason':'bounded_disclosure','head':head,'changes_after':meta['covered_grounds']}
                if size(result)>max_bytes:result={'branch':branch,'complete':False,'reason':'head_exceeds_budget','head_route':branch}
                if size(result)>max_bytes:raise ValueError('Map framing exceeds budget')
                return result
            members=[{'route':r[0],'claim':r[1],'valence':r[2]} for r in c.execute('SELECT route,claim,valence FROM members WHERE branch=? ORDER BY position',(branch,))]
            relations=[]
            for row in c.execute('SELECT id,internal,payload FROM links WHERE branch=? ORDER BY position',(branch,)):
                record=self._ground(row[0])
                if encoded(asdict(record))!=row[2]:raise ValueError('Retained map evidence is unavailable')
                relations.append({'internal':bool(row[1]),'relation':asdict(record)})
            result={'branch':branch,'complete':True,'head':head,'members':members,'relations':relations}
            if size(result)>max_bytes:raise ValueError('Navigation estimate inconsistent; disclose bounded pages')
            return result
        finally:c.close()

    def disclose(self,branch,route,*,reader,max_bytes=32768):
        _positive(max_bytes,4*1024*1024,'max_bytes')
        self._ready();c=self._snapshot()
        try:
            meta=self._row(c,branch)
            if c.execute('SELECT 1 FROM members WHERE branch=? AND route=?',(branch,_route(route))).fetchone() is None:
                raise ValueError('Selected route is not a branch member')
        finally:c.close()
        item=reader(route)
        if item is None:return {'item':None,'available':False,'first_description_opportunity':False}
        if hasattr(item,'review_id') and item.review_id!=route:raise ValueError('Original resolver returned a different route')
        if isinstance(item,dict) and item.get('review_id')!=route:raise ValueError('Original resolver returned a different route')
        if is_dataclass(item) and not isinstance(item,type):
            if hasattr(item,'mnion'):
                # Never traverse the packet receipt, even to discard it later.
                value={k:getattr(item,k) for k in ('review_id','mnion','created_at','guards','original_claim','claim_annotation') if hasattr(item,k)}
                item={k:asdict(v) if is_dataclass(v) and not isinstance(v,type) else v for k,v in value.items()}
            else:item=asdict(item)
        elif isinstance(item,dict) and 'receipt' in item:
            item={k:v for k,v in item.items() if k not in ('receipt','grouped_ids')}
        payload=item
        result={'item':item,'available':True,'complete':True,'first_description_opportunity':meta['description'] is None}
        if size({**result,'item':payload})>max_bytes:
            result={'item':None,'available':True,'complete':False,'original_route':route,
                    'next_action':'get_item with a larger explicit response budget','first_description_opportunity':False}
        if size({**result,'item':None if result['item'] is None else payload})>max_bytes:
            raise ValueError('Original disclosure framing exceeds output budget')
        return result


def service_branches(work,store,*,reader=None,hint_version=None,budget=32):
    """One explicit offline service step; no worker, discovery or model call."""
    _positive(budget,4096,'budget')
    if work.config['minimum_links']!=store.cfg['minimum_links']:
        raise ValueError('Work and branch creation must share the same configured minimum')
    store._ready()
    for _ in range(len(work._sources.paths)):
        work.reconcile(max_rows=64)
    if work.status()['source_bytes_pending']:
        return {'work':{'status':'source_pending','work_used':0},'effects':[],'hint_status':'not_requested'}
    snapshot=work.snapshot();effects=[]
    def sink(key,packet):
        result=store.accept(key,packet,source=snapshot)
        effects.append(result)
        return result['ok'] is True
    outcome=work.step(sink,budget=budget)
    hint_status='not_requested'
    if reader is not None and effects:
        hint_status='snapshot'
        try:
            if hint_version is None:raise ValueError('Explicit source hint version required')
            selected=set()
            for effect in effects:
                for branch in effect['branches']:
                    selected.update(n['route'] for n in store.get_head(branch)['members'])
            for route in sorted(selected):
                item=reader(route)
                if item is None:continue
                if hasattr(item,'review_id') and item.review_id!=route:raise ValueError('Hint source route mismatch')
                if hasattr(item,'mnion'):
                    claim,valence=item.mnion.claim,item.mnion.valence
                else:
                    if item.get('review_id')!=route:raise ValueError('Hint source route mismatch')
                    body=item.get('mnion',item);claim,valence=body.get('claim'),body['valence']
                store.update_hint(route,claim=claim,valence=valence,version=hint_version)
        except (ValueError,OSError,TypeError,KeyError,sqlite3.Error):
            hint_status='unavailable'
    return {'work':outcome,'effects':effects,'hint_status':hint_status}


def main():
    import argparse
    parser=argparse.ArgumentParser(description='Explicit local branch reader; no default corpus or read-time repair.')
    parser.add_argument('--root',type=Path,required=True)
    sub=parser.add_subparsers(dest='command',required=True)
    for name in ('head','map','changes','describe','original'):
        cmd=sub.add_parser(name);cmd.add_argument('--branch',required=True)
        if name=='head':cmd.add_argument('--deliberate',action='store_true')
        if name in ('map','changes','original'):cmd.add_argument('--max-bytes',type=int,default=32768)
        if name=='changes':cmd.add_argument('--after',type=int);cmd.add_argument('--limit',type=int,default=16)
        if name=='describe':cmd.add_argument('--text',required=True);cmd.add_argument('--through',type=int,required=True)
        if name=='original':cmd.add_argument('--route',required=True);cmd.add_argument('--item-db',type=Path,required=True)
    args=parser.parse_args()
    if args.command in ('map','changes','original'):
        _positive(args.max_bytes,4*1024*1024 if args.command=='original' else 65536,'max_bytes')
        args.max_bytes-=1  # Reserve the actual CLI line terminator.
    store=BranchStore.open(args.root)
    if args.command=='head':result=store.get_head(args.branch,deliberate=args.deliberate)
    elif args.command=='map':result=store.get_map(args.branch,max_bytes=args.max_bytes)
    elif args.command=='changes':result=store.changes(args.branch,after=args.after,limit=args.limit,max_bytes=args.max_bytes)
    elif args.command=='describe':result=store.describe(args.branch,args.text,through_revision=args.through)
    else:
        from .read_model import get_item
        result=store.disclose(args.branch,args.route,reader=lambda r:get_item(review_id=r,db_path=args.item_db),max_bytes=args.max_bytes)
    print(encoded(result))


if __name__=='__main__':main()
