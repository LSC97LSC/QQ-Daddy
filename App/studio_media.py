"""Transfer simple SONG events to CPR/NPR using only verified project-local WAV files."""
from pathlib import Path
from urllib.parse import unquote, urlsplit
import os

from studio_write import require


def local_wave(folder, url):
    parts = urlsplit(url)
    require(not (parts.netloc or parts.query or parts.fragment) and parts.scheme in ('file',''),
            '仅接受项目内的本地 WAV。')
    value = unquote(parts.path, errors='strict').replace('\\','/')
    require(value and not value.startswith('//') and '\0' not in value, '不支持远程媒体。')
    if os.name=='nt' and len(value)>=4 and value[0]=='/' and value[2:4]==':/':
        value = value[1:]
    p = Path(value)
    require(not (p.anchor and not p.is_absolute()) and '..' not in p.parts and
            p.suffix.lower() in ('.wav','.wave') and ':' not in value[len(p.anchor):],
            '请收集本地 WAV 到测试工程目录。')
    p = folder/p
    require(p.is_relative_to(folder) and not p.is_symlink(), '外部媒体请先在宿主中收集进工程。')
    p = p.resolve(strict=True)
    require(p.is_relative_to(folder) and p.is_file(), '媒体路径越界或缺失。')
    return p


def transfer_audio(session,idx):
    layout = idx.song_layout
    session.song_audio = dict(total=len(layout.audio),migrated=0,skipped=0,examples=[])
    stats = session.song_audio
    target = getattr(session,'target',None)
    if target not in ('cpr','npr','dawproject','rpp') and not getattr(session,'inspect_only',False):
        stats.update(skipped=stats['total'])
        session.warn('本次跳过 SONG 音频事件。原生音频片段试转支持 CPR、NPR、RPP 和 DAWproject。')
        return
    session.warn('SONG 保留简单 WAV 的位置、时长、淡化时长和已确认的音频轨静音。请保留原始素材。')
    from native_create import _audio
    folder = session.path.parent.resolve()
    for rid in layout.audio:
        v = idx.rows[rid].values
        tid = rid.rsplit('/',1)[0]
        track = idx.rows[tid]
        try:
            require(idx.rows[rid].setters,v.get('edit_reason','不支持的事件。'))
            require(v.get('mute','0')=='0','静音事件请在宿主确认。')
            require(tid in layout.mutes,'无法确认音频轨静音状态。')
            key = v['clipID']
            urls = layout.urls[key]
            require(len(urls)==1,'找不到唯一的 WAV 引用。')
            wav = local_wave(folder,urls[0])
            import soundfile as sf
            if wav not in session.media:
                session.media[wav] = sf.info(str(wav))
            info = session.media[wav]
            fmt = layout.formats[key][0]
            require((info.frames,info.samplerate,info.channels)==
                    (int(fmt['frameCount']),float(fmt['sampleRate']),int(fmt['numChannels'])),
                    '素材与媒体池帧数、采样率或声道数不一致。')
            ev = dict(path=str(wav),name=v.get('name') or wav.stem,start=v['start_seconds'],offset=0,
                      duration=v['duration_seconds'],fade_in=v['fade_in_seconds'],fade_out=v['fade_out_seconds'])
            _audio(ev)
        except (OSError,ValueError,KeyError,RuntimeError) as exc:
            stats['skipped'] += 1
            reason = ('本地 WAV 缺失或不可读。' if isinstance(exc,(OSError,RuntimeError)) else str(exc)[:160])
            if len(stats['examples'])<12:
                stats['examples'].append(dict(id=rid,reason=reason))
            session.warn('跳过 '+rid+' · '+reason)
            continue
        t = session.track(tid,track.track,'audio')
        t['muted'] = track.values['muted']
        if target in ('rpp','dawproject'):
            from rpp_transfer import mixer
            mixer(t,muted=t['muted'])
        t['events'].append(ev)
        stats['migrated'] += 1
    if stats['skipped'] and not session.rows:
        raise ValueError(f"没有可转换的音符或 WAV，跳过 {stats['skipped']} 个音频事件。"+stats['examples'][0]['reason'])
