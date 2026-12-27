"""Bounded retained canonical inputs; no graph traversal, corpus copy or discovery."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat

from .branch_collection import MAX_SLICE_WORK, _link, _route
from .branch_work import _unique_object

SOURCE_BYTES = 1024 * 1024
LINE_BYTES = 65536


class SourceChanged(ValueError):
    pass


def _regular(path):
    info=path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1:
        raise ValueError('Retained input must be a standalone regular file')
    return info


def source_metadata(source_path, review_path=None):
    paths={'connections':Path(source_path)}
    if review_path is not None:paths['reviews']=Path(review_path)
    if len(paths)==2 and paths['connections'].resolve()==paths['reviews'].resolve():
        raise ValueError('Canonical input origins must be distinct files')
    result={}
    for key,path in paths.items():
        info=_regular(path)
        result[key]={'path':str(path.resolve()),'device':info.st_dev,
                     'inode':info.st_ino,'initial_size':info.st_size}
    return result


def _json(raw):
    try:return json.loads(raw,object_pairs_hook=_unique_object)
    except (UnicodeError,json.JSONDecodeError,RecursionError) as exc:
        raise ValueError('Unrecognized bounded canonical record; preserve source') from exc


class RetainedSources:
    def __init__(self, source_path, source, *, review_path=None, review_source=None):
        self.paths={'connections':Path(source_path)}
        self.metadata: dict[str, dict] = {'connections':source}
        self.native=review_path is not None
        if review_path is not None:
            if type(review_source) is not dict:
                raise ValueError('Missing explicit canonical review metadata')
            self.paths['reviews']=Path(review_path)
            self.metadata['reviews']=review_source
        if len(set(p.resolve() for p in self.paths.values()))!=len(self.paths):
            raise ValueError('Retained origins alias one another')
        for origin,meta in self.metadata.items():
            if (type(meta) is not dict or set(meta)!={'path','device','inode','initial_size'} or
                meta['path']!=str(self.paths[origin].resolve())):
                raise ValueError('Explicit input does not match owned context')
            if any(type(meta[k]) is not int or not 0<=meta[k]<=2**63-1
                   for k in ('device','inode','initial_size')):
                raise ValueError('Invalid source identity/count')
        self.observed: dict[str, tuple[int, int] | None] = {k:None for k in self.paths}
        self.reset()
        self.guard()

    def reset(self):
        self.offsets={k:0 for k in self.paths}
        self.last: dict[str, dict | None] = {k:None for k in self.paths}
        self.verified: dict[str, tuple[int, int] | None] = {k:None for k in self.paths}
        self.next_origin=0

    def stat(self,origin):
        path=self.paths[origin]
        info=_regular(path);meta=self.metadata[origin]
        if ((info.st_dev,info.st_ino)!=(meta['device'],meta['inode']) or
            info.st_size<max(meta['initial_size'],self.offsets[origin])):
            raise SourceChanged('Canonical input was replaced or truncated')
        previous=self.observed[origin]
        stamp=(info.st_size,info.st_mtime_ns)
        if previous is not None and (stamp[0]<previous[0] or
                (stamp[0]==previous[0] and stamp[1]!=previous[1])):
            raise SourceChanged('Unsupported in-place canonical change')
        self.observed[origin]=stamp
        return info

    def guard(self):
        for origin in self.paths:self.stat(origin)

    def open(self,origin):
        fd=os.open(self.paths[origin],os.O_RDONLY|os.O_NOFOLLOW|getattr(os,'O_NONBLOCK',0))
        try:
            info=os.fstat(fd);meta=self.metadata[origin]
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or
                (info.st_dev,info.st_ino)!=(meta['device'],meta['inode'])):
                raise SourceChanged('Opened descriptor is not the pinned canonical input')
            return fd
        except BaseException:
            os.close(fd);raise

    def origin(self,value=None):
        if value is None:
            keys=tuple(self.paths)
            value=keys[self.next_origin]
            self.next_origin=(self.next_origin+1)%len(keys)
        if type(value) is not str or value not in self.paths:
            raise ValueError('Use an exact configured canonical origin')
        return value

    def reference(self,payload):
        fields={'start','end','digest'}|({'origin'} if self.native else set())
        if type(payload) is not dict or set(payload)!=fields:
            raise ValueError('Invalid origin-bound retained range')
        if self.native and type(payload['origin']) is not str:
            raise ValueError('A retained reference must name its exact canonical origin')
        origin=self.origin(payload['origin']) if self.native else 'connections'
        start,end=payload['start'],payload['end']
        if (type(start) is not int or type(end) is not int or start!=self.offsets[origin] or
            not 0<=start<end<=2**63-1 or end-start>SOURCE_BYTES or
            type(payload['digest']) is not str or not re.fullmatch('[0-9a-f]{64}',payload['digest'])):
            raise ValueError('Invalid contiguous canonical byte range')
        return origin,start,end

    def bytes(self,origin,start,end,digest):
        if self.stat(origin).st_size<end:raise SourceChanged('Canonical range is unavailable')
        fd=self.open(origin)
        try:
            with os.fdopen(fd,'rb',closefd=False) as stream:
                stream.seek(start);raw=stream.read(end-start)
        finally:os.close(fd)
        if not raw.endswith(b'\n') or hashlib.sha256(raw).hexdigest()!=digest:
            raise SourceChanged('Retained canonical range changed')
        return raw

    def witnesses(self):
        for origin,span in self.last.items():
            if span is not None and self.verified[origin]!=self.observed[origin]:
                self.bytes(origin,span['start'],span['end'],span['digest'])
                self.verified[origin]=self.observed[origin]

    def decode(self,origin,line):
        if self.native and not line.strip():return []
        value=_json(line)
        if origin=='connections':return [_link(value)]
        if (type(value) is not dict or value.get('kind')!='micro_consolidation_review' or
            value.get('status')!='reviewed' or type(value.get('id')) is not str or
            not re.fullmatch('review_[0-9a-f]{32}',value['id'])):
            raise ValueError('Unknown canonical review record')
        links=value.get('connections',[])
        if type(links) is not list or len(links)>8:
            raise ValueError('Invalid bounded inline relations')
        if not links:return []
        entries=value.get('mnions')
        if type(entries) is not list or not 1<=len(entries)<=MAX_SLICE_WORK:
            raise ValueError('Inline relations require actual retained source items')
        routes=[]
        for entry in entries:
            if type(entry) is not dict or 'review_id' not in entry:
                raise ValueError('Invalid retained review item')
            route=_route(entry['review_id'])
            if route!=value['id'] and not route.startswith(value['id']+':mnion:'):
                raise ValueError('Review source item does not belong to this receipt')
            routes.append(route)
        if len(routes)!=len(set(routes)):raise ValueError('Repeated retained review item')
        records=[_link(x) for x in links]
        if any(x.source_review_id not in routes for x in records):
            raise ValueError('Inline relation source is not retained in this review')
        return records

    def records(self,payload):
        origin,start,end=self.reference(payload)
        raw=self.bytes(origin,start,end,payload['digest'])
        lines=raw.split(b'\n')[:-1]
        limit=SOURCE_BYTES if origin=='reviews' else LINE_BYTES
        if not 1<=len(lines)<=MAX_SLICE_WORK or any(len(x)+1>limit for x in lines):
            raise ValueError('Canonical range exceeds bounded framing')
        records=[]
        for line in lines:
            records.extend(self.decode(origin,line))
            if len(records)>MAX_SLICE_WORK:raise ValueError('Canonical range has too many relations')
        return records

    def tail(self,origin,max_rows,max_bytes):
        origin=self.origin(origin);self.stat(origin)
        fd=self.open(origin);lines=[];links=0;used=0
        limit=SOURCE_BYTES if origin=='reviews' else LINE_BYTES
        try:
            with os.fdopen(fd,'rb',closefd=False) as stream:
                stream.seek(self.offsets[origin])
                for _ in range(max_rows):
                    remaining=max_bytes-used
                    if remaining<=0:break
                    line=stream.readline(min(limit,remaining)+1)
                    if not line:break
                    if len(line)>limit:raise ValueError('Canonical physical row exceeds byte bound')
                    if len(line)>remaining or not line.endswith(b'\n'):break
                    decoded=self.decode(origin,line)
                    if links+len(decoded)>MAX_SLICE_WORK:break
                    lines.append(line);used+=len(line);links+=len(decoded)
        finally:os.close(fd)
        if not lines:return None,0,0
        raw=b''.join(lines)
        ref={'start':self.offsets[origin],'end':self.offsets[origin]+len(raw),
             'digest':hashlib.sha256(raw).hexdigest()}
        if self.native:ref['origin']=origin
        return ref,len(lines),links

    def apply(self,payload):
        origin,_,end=self.reference(payload)
        self.offsets[origin]=end;self.last[origin]=payload
        self.verified[origin]=self.observed[origin]
        self.next_origin=(tuple(self.paths).index(origin)+1)%len(self.paths)

    def pending(self):
        return any(self.stat(k).st_size>v for k,v in self.offsets.items())
