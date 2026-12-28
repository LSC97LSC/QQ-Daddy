"""Local trial diagnostics. Nothing in the shareable result identifies the song or its contents."""
from collections import Counter, deque
import os
import re
from pathlib import Path
import stat
import zipfile
from xml.parsers.expat import ExpatError

from native_session_read import FORMATS, inspect


def signature(path):
    with path.open('rb') as stream:
        header=stream.read(40)
    if header.startswith(b'BtWg'):
        return '.bwproject','bitwig',header[12:16].decode('ascii','replace')
    if header.startswith(b'PK\x03\x04'):
        try:
            with zipfile.ZipFile(path) as archive:
                if {'Song/song.xml','metainfo.xml'} <= set(archive.namelist()):
                    return '.song','song_zip',None
                return None,'other_zip',None
        except zipfile.BadZipFile:
            return None,'incomplete_zip',None
    if header.startswith(b'SQLite format 3\0'):
        return None,'sqlite',None
    return None,'other',None


def session_candidates(path):
    """Visit only small project documents, without traversing link targets or reading audio files."""
    folders=deque([(path,0)])
    found=[]
    visited=0
    known_suffixes=Counter()
    while folders:
        folder,depth=folders.popleft()
        with os.scandir(folder) as entries:
            for entry in entries:
                visited+=1
                if visited>2000:
                    return found,known_suffixes,True
                attributes=getattr(entry.stat(follow_symlinks=False),'st_file_attributes',0)
                if entry.is_symlink() or attributes & getattr(stat,'FILE_ATTRIBUTE_REPARSE_POINT',0):
                    continue
                if entry.is_dir(follow_symlinks=False):
                    if depth==0:
                        folders.append((Path(entry.path),1))
                    continue
                suffix=Path(entry.name).suffix.lower()
                listed = suffix if suffix in ('.song','.bwproject','.session','.fendersession','.fenderstudio','.zip','.db','.xml','.json','.dawproject') else 'other'
                known_suffixes[listed]+=1
                if listed in ('.song','.bwproject','.session','.fendersession','.fenderstudio','.zip'):
                    found.append(Path(entry.path))
    return found,known_suffixes,False


def probe(path, version):
    path=Path(path)
    report={'version':version,'mode':'native_project_read','status':'unrecognized'}
    if path.is_dir():
        candidates,counts,limited=session_candidates(path)
        report.update(input='folder',file_types=dict(counts),scan_limited=limited)
        if limited or len(candidates)>60:
            report['status']='select_project_file'
            return None,report
        mapped=[]
        for candidate in candidates:
            fmt,_,_=signature(candidate)
            if fmt:
                mapped.append(candidate)
        if len(mapped)!=1:
            if mapped:
                report['status']='multiple_projects'
            return None,report
        path=mapped[0]
    else:
        report['input']='file'
    fmt, shape, revision=signature(path)
    report['container']=shape
    if revision is not None and len(revision)==4 and all(c in '0123456789abcdefABCDEF' for c in revision):
        report['revision']=revision
    if fmt not in FORMATS:
        return None,report
    report['format']=fmt
    try:
        idx,_=inspect(path,format_hint=fmt)
    except (ValueError,RuntimeError,OSError,zipfile.BadZipFile,ExpatError) as exc:
        # The full exception can contain paths, track names or names from private archive members.
        report.update(status='unsupported_layout',error_type=type(exc).__name__)
        return None,report
    report.update(status='read',counts=dict(Counter(row.kind for row in idx.rows.values())),gap_count=len(idx.gaps))
    if fmt=='.song':
        report.update(editable_parts=len(idx.song_parts),blocked_parts=len(idx.song_blocked),
                      replaceable_parts=sum(bool(simple) for _,simple in idx.song_parts.values()))
    project=next((r for r in idx.rows.values() if r.kind=='project'),None)
    if project:
        generator=project.values.get('generator','')
        if re.fullmatch(r'(Studio One|Studio Pro|Fender Studio Pro)/[0-9.]{1,30}',generator):
            report['generator']=generator
    return idx,report
