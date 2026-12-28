"""Immutable takes for switching recognition profiles without opening the audio again."""
import hashlib
import json
import re
import tempfile
from pathlib import Path


def store(work, data):
    raw=json.dumps(data,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode('utf8')
    name='Profile-'+hashlib.sha256(raw).hexdigest()+'.qqtake'
    target=work/name
    if not target.exists():
        target.write_bytes(raw)
    return name


def load_entry(score, folder, take, profile):
    bank=score.get('recognition_banks',{}).get(take,{})
    name=bank.get('profiles',{}).get(profile,'')
    if not re.fullmatch(r'Profile-[0-9a-f]{64}\.qqtake',name) or bank.get('audio_sha256')!=score.get('audio_sha256'):
        return None
    path=folder/name
    if not path.is_file():
        original=Path(bank.get('directory',''))
        if not original.is_absolute() or not (original/name).is_file():return None
        path=original/name
    raw=path.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=name[8:-7]:
        raise ValueError('识别结果校验失败 / Profile checksum mismatch')
    return json.loads(raw)


def build_independent(wav, work, folder, digest, device, sensitivity, progress=None):
    from independent_pitch import transcribe_profiles
    from pitch_capture import capture_matrix
    from score_document import publish_pitch_parts
    outputs=transcribe_profiles(wav,device=device,sensitivity=sensitivity,progress=progress)
    entries={}
    files={}
    for key,result in outputs.items():
        tag=id(result)
        if tag not in entries:
            with tempfile.TemporaryDirectory(dir=work) as temp:
                display=capture_matrix(result['activations'],frame_seconds=result['frame_seconds'],
                                       first_seconds=result['first_seconds'],directory=Path(temp),final_directory=folder)
                publish_pitch_parts(Path(temp),work)
            info={k:result[k] for k in ('engine','model_sha256','piano_model_sha256','provider','profile')}
            item=dict(original=result['notes'],analysis=dict(info,source='qq_independent',sensitivity=sensitivity),**display)
            entries[tag]=(item,store(work,item))
        files[key]=entries[tag][1]
    return dict(audio_sha256=digest,sensitivity=sensitivity,profiles=files,directory=str(folder.resolve())), {k:entries[id(v)][0] for k,v in outputs.items()}


def build_prism(req,wav,duration,work,folder,digest):
    from prism_reference import capture_for_score
    from score_document import publish_pitch_parts
    level=req.get('sensitivity',.6)
    files={};entries={}
    for key in ('general','guitar dist','ac piano'):
        with tempfile.TemporaryDirectory(dir=work) as temp:
            entry=capture_for_score(dict(req,generate_prism_reference=True,profile=key,sensitivity=level),
                                    wav,duration,Path(temp),folder,digest)
            publish_pitch_parts(Path(temp),work)
        files[key]=store(work,entry)
        entries[key]=entry
    return dict(audio_sha256=digest,sensitivity=level,profiles=files,directory=str(folder.resolve())),entries


def remember_edits(score):
    key=score['analysis'].get('algorithm','auto')
    edits=score.setdefault('profile_notes',{})
    if score['notes']!=score['original']:
        edits[key]=score['notes']
    else:
        edits.pop(key,None)


def apply_independent(score, entry, profile):
    for key in ('pitch_native','pitch_map','pitch_preview'):
        score.pop(key,None)
    score.update(entry)
    score['analysis']=dict(entry['analysis'],algorithm=profile)
    score['notes']=score.get('profile_notes',{}).get(profile,entry['original'])
