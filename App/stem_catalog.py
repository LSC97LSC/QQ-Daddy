"""Models and output names shown identically by the desktop and the project API."""
from dataclasses import dataclass
from msst_assets import ASSETS


@dataclass(frozen=True)
class StemModel:
    category: str
    label: str
    stems: tuple
    filename: str = ''
    parameters: str = ''
    primary: str = ''
    checksum: str = ''


DRUM = '鼓分轨'
SONG = '整曲多轨'
VOCAL = '人声与纯伴奏'
KARAOKE = '卡拉 OK（伴奏保留和声）'
FILM = '影视对白、音乐与音效'
SPACE = '去混响与回声'
CLEAN = '降噪与现场人群'
VOICE = '呼吸与声部'
COMPARE = '相似与差异成分'
CATEGORIES = (DRUM, SONG, VOCAL, KARAOKE, FILM, SPACE, CLEAN, VOICE, COMPARE)
DRUM_FIVE = ('Kick', 'Snare', 'Toms', 'Hi-hat', 'Cymbals')
SONG_SIX = ('Bass', 'Drums', 'Other', 'Vocals', 'Guitar', 'Piano')
VOCAL_PAIR = ('Vocals', 'Instrumental')
KARAOKE_PAIR = ('Lead Vocals', 'Karaoke')


MODELS = {
    'mdx5': StemModel(DRUM, 'MDX23C 五轨', DRUM_FIVE),
    'mdx6': StemModel(DRUM, 'MDX23C 六轨', (*DRUM_FIVE[:4], 'Ride', 'Crash')),
    'htdemucs_6s': StemModel(SONG, 'Demucs v4 · htdemucs_6s', SONG_SIX,
                           'htdemucs_6s.yaml'),
    'sw6': StemModel(SONG, 'BS-RoFormer SW · 6 stems', SONG_SIX, 'BS-Rofo-SW-Fixed.ckpt',
                     'BS-Rofo-SW-Fixed.yaml', '', '24e7d35ee9c64415673d3fd33e06a67cac2c103c5df6267ba1576459c775916e'),
    'kara_roformer': StemModel(KARAOKE, 'MelBand Roformer · aufr33 / viperx', KARAOKE_PAIR,
                     'mel_band_roformer_karaoke_aufr33_viperx_sdr_10.1956.ckpt',
                     'mel_band_roformer_karaoke_aufr33_viperx_sdr_10.1956_config.yaml', 'Vocals',
                     '1de20d459332fe8869aeb01327a31df0032262706e1365114e852dc271779813'),
}

def add_msst(key, category, label, names, primary=''):
    asset = ASSETS[key]
    MODELS[key] = StemModel(category, label, names, asset['file'], key+'.yaml', primary, asset['sha256'])


add_msst('vocals_big', VOCAL, '人声优先 · Big Beta 5e', VOCAL_PAIR, 'Vocals')
add_msst('pure_inst', VOCAL, '纯伴奏优先 · Inst v2', VOCAL_PAIR, 'Instrumental')
add_msst('duality', VOCAL, '人声与伴奏均衡 · Duality v2', VOCAL_PAIR)
add_msst('song4', SONG, 'BS-RoFormer FT · 4 stems', ('Drums', 'Bass', 'Other', 'Vocals'))
add_msst('cinema', FILM, 'BandIt+', ('Dialogue', 'Music', 'Effects'))
add_msst('dry', SPACE, '去混响 · anvuew', ('Dry', 'Reverb'), 'Dry')
add_msst('dry_soft', SPACE, '温和去混响 · anvuew', ('Dry', 'Reverb'), 'Dry')
add_msst('echo', SPACE, '混响与回声 · Fused', ('Dry', 'Reverb and Echo'), 'Dry')
add_msst('large_room', SPACE, '大空间混响 · Big Reverb', ('Dry', 'Reverb'), 'Dry')
add_msst('denoise', CLEAN, '降噪 · aufr33', ('Clean', 'Noise'), 'Clean')
add_msst('denoise_strong', CLEAN, '强降噪 · aufr33', ('Clean', 'Noise'), 'Clean')
add_msst('crowd', CLEAN, '现场人群 · aufr33 / viperx', ('Crowd', 'Without Crowd'), 'Crowd')
add_msst('breath', VOICE, '呼吸分离', ('Breath', 'Without Breath'))
add_msst('breath_soft', VOICE, '温和呼吸分离', ('Breath', 'Without Breath'))
add_msst('voices', VOICE, '男声与女声 · aufr33', ('Male Vocals', 'Female Vocals'))
add_msst('similarity', COMPARE, 'MDX23C Similarity', ('Similarity', 'Difference'), 'Similarity')
MODELS['vocal_trio'] = StemModel(KARAOKE, '主唱、和声、纯伴奏', ('Lead Vocals', 'Backing Vocals', 'Instrumental'))
REPLACEMENTS = {'vr3': 'vocals_big', 'vr4': 'vocals_big', 'vr5': 'kara_roformer', 'vr6': 'kara_roformer'}


def separate(source, *, model='mdx5', layout='native', device='auto', cancel=None, progress=lambda value: None, output_parent=None):
    model = REPLACEMENTS.get(model, model)
    if model not in MODELS:
        raise ValueError('Unknown separation model')
    if MODELS[model].category == DRUM:
        from drum_stems import separate_drums
        return separate_drums(source, model=model, layout=layout, device=device, cancel=cancel,
                              progress=progress, output_parent=output_parent)
    if layout != 'native':
        raise ValueError('Only the six-stem drum model has a cymbal merge option')
    if model == 'vocal_trio':
        from vocal_trio import extract
        return extract(source, device=device, cancel=cancel, progress=progress, output_parent=output_parent)
    from song_stems import separate_song
    return separate_song(source, model=model, device=device, cancel=cancel, progress=progress, output_parent=output_parent)
