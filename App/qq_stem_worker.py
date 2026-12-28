"""Headless PyTorch worker. All audio stays local and all model paths are explicit."""
from contextlib import ExitStack
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import random
import sys
import traceback

sys.path.insert(0, str(Path(__file__).resolve().parent))
from stem_catalog import MODELS, KARAOKE
from msst_assets import ASSETS

RATE = 44100
SECTION = 60 * RATE
CONTEXT = 3 * RATE
CROSSFADE = 2048


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for data in iter(lambda:stream.read(2**20),b''):
            h.update(data)
    return h.hexdigest()


def progress(work, value):
    # The desktop may hold the status file open for just one poll on Windows.
    try:
        (work/'progress').write_text(f'{value:.6f}',encoding='ascii')
    except PermissionError:
        pass


def engine(model_id, models, device, directory):
    import torch
    import yaml
    spec = MODELS[model_id]
    path = models/spec.filename
    if spec.checksum and digest(path) != spec.checksum:
        raise ValueError('模型校验失败 / Incorrect model file: '+spec.filename)
    if model_id == 'cinema':
        from msst_inference import configuration, FilmSeparator
        return FilmSeparator(configuration(model_id), path, device)
    if model_id == 'htdemucs_6s':
        from audio_separator.separator.architectures.demucs_separator import DemucsSeparator as Backend
        if digest(models/'5c90dfd2-34c22ccb.th') != '34c22ccb381c6f9fdbf324f04e1e2fe21aaaf293f5ded163a162697ff9a02ddd':
            raise ValueError('Unexpected Demucs checkpoint')
        settings, params = {}, dict(segment_size='Default',shifts=1,overlap=.25)
    elif model_id in ('sw6','kara_roformer') or model_id in ASSETS:
        from audio_separator.separator.architectures.mdxc_separator import MDXCSeparator as Backend
        # The authors serialize FFT band groups as explicit Python tuples.
        # Accept that single sequence tag without enabling arbitrary objects.
        class ModelLoader(yaml.SafeLoader):
            pass

        ModelLoader.add_constructor('tag:yaml.org,2002:python/tuple',
                                    lambda loader, node: tuple(loader.construct_sequence(node, deep=True)))
        if model_id in ASSETS:
            from msst_inference import configuration
            settings = configuration(model_id)
        else:
            settings = yaml.load((models / spec.parameters).read_text(encoding='utf8'), Loader=ModelLoader)
        settings['is_roformer'] = model_id != 'similarity'
        params = dict(batch_size=1, overlap=int(settings.get('inference',{}).get('num_overlap',2)))
    else:
        raise ValueError('Unsupported stem model: '+model_id)
    common = dict(logger=logging.getLogger('QQ Daddy'),log_level=logging.WARNING,torch_device=device,
                  torch_device_cpu=torch.device('cpu'),torch_device_mps=None,onnx_execution_provider=None,
                  model_name=model_id,model_path=str(path),model_data=settings,output_dir=str(directory),
                  output_format='WAV',normalization_threshold=float('inf'),amplification_threshold=0.,
                  enable_denoise=False,output_single_stem=None,invert_using_spec=False,sample_rate=RATE,
                  use_soundfile=True,use_autocast=False,use_native_fp16=False)
    return Backend(common,params)


def run_audio(source, model, device, directory, work, models):
    import numpy as np
    import soundfile as sf
    import soxr
    import torch
    spec = MODELS[model]
    directory.mkdir()
    out = directory/'stems'
    out.mkdir()
    model_instance = engine(model,models,device,directory)
    settings = None
    if model in ASSETS:
        from msst_inference import configuration, predictions
        settings = configuration(model)
    actual = model_instance.torch_device.type
    if actual != device.type:
        raise RuntimeError(f'{device.type} cannot run this model on this machine')
    progress(work,.04)
    random.seed(1729)
    torch.manual_seed(1729)
    analysis = directory/'mix-44100.wav'
    info = sf.info(str(source))
    if info.frames==0 or info.channels not in (1,2):
        raise ValueError('Expected a non-empty mono or stereo source')
    to_model = soxr.ResampleStream(info.samplerate,RATE,2) if info.samplerate != RATE else None
    with sf.SoundFile(str(source)) as src, sf.SoundFile(str(analysis),'w',RATE,2,subtype='FLOAT',format='RF64') as mix:
        while src.tell() < len(src):
            data = src.read(65536,dtype='float32',always_2d=True)
            if not np.isfinite(data).all():
                raise ValueError('Non-finite input sample')
            if info.channels==1:
                data = np.repeat(data,2,axis=1)
            mix.write(to_model.resample_chunk(data,last=src.tell()==len(src)) if to_model else data)
    names = {label:label for label in spec.stems}
    if spec.category == KARAOKE:
        names = {'Vocals':'Lead Vocals','Instrumental':'Karaoke'}
    # Use model waveforms directly. Gain and FLOAT files remain comparable across stems.
    captured = {}
    def capture(stem_path, samples):
        label = Path(stem_path).stem
        if label not in spec.stems or label in captured:
            raise RuntimeError('Unexpected or duplicate model output: '+label)
        captured[label] = np.asarray(samples,dtype=np.float32)
    model_instance.write_audio = capture
    source_count = len(spec.stems)*info.channels
    to_source = soxr.ResampleStream(RATE,info.samplerate,source_count) if info.samplerate!=RATE else None
    fmt = 'RF64' if info.frames*info.channels*4 >= 2**32-4096 else 'WAV'
    written = 0
    with ExitStack() as stack:
        files = [stack.enter_context(sf.SoundFile(str(out/(s+'.wav')),'w',info.samplerate,info.channels,
                                                  subtype='FLOAT',format=fmt)) for s in spec.stems]
        original = None
        if len(spec.stems) == 2 and spec.primary:
            primary_name = names.get(spec.primary, spec.primary)
            primary = spec.stems.index(primary_name)
            secondary = 1 - primary
            original = stack.enter_context(sf.SoundFile(str(source)))

        def emit(block):
            nonlocal written
            length = min(len(block),info.frames-written)
            if not length:
                return
            data = block[:length].reshape(length,len(files),info.channels)
            if not np.isfinite(data).all():
                raise ValueError('Non-finite model output')
            if original is not None:
                # A single-target model predicts one waveform and its complement.
                # Subtract after resampling so their sum reconstructs the input,
                # including frequencies above the separator's sample bandwidth.
                dry = original.read(length, dtype='float32', always_2d=True)
                data[:, secondary, :] = dry - data[:, primary, :]
            for i,f in enumerate(files):
                f.write(data[:,i])
            written += length
        with sf.SoundFile(str(analysis)) as src:
            next_overlap = None
            if len(src)==0:
                raise ValueError('Audio is shorter than one model sample')
            for start in range(0,len(src),SECTION):
                end = min(len(src),start+SECTION)
                left,right = max(0,start-CONTEXT), min(len(src),end+CONTEXT)
                output_end = min(right, end + CROSSFADE)
                src.seek(left)
                block = src.read(right-left,dtype='float32',always_2d=True)
                if np.any(block):
                    # Preserve real context across chunk boundaries and provide a short
                    # tail for the analysis windows used by VR on the last chunk.
                    tail = max(RATE//2 if right==len(src) else 0, 2*RATE-len(block))
                    if tail>0:
                        block = np.pad(block,((0,tail),(0,0)))
                    excerpt = directory/'window.wav'
                    input_scale = max(1., float(np.max(np.abs(block))))
                    captured.clear()
                    with torch.inference_mode():
                        if settings is None:
                            sf.write(str(excerpt), block / input_scale, RATE, subtype='FLOAT')
                            model_instance.separate(str(excerpt), custom_output_names=names)
                        else:
                            captured.update(predictions(model_instance, settings, spec, block / input_scale))
                    if set(captured) != set(spec.stems):
                        raise ValueError('The model did not produce all selected stems')
                    spans = []
                    for name in spec.stems:
                        span = captured[name][start-left:output_end-left]
                        if span.shape != (output_end-start,2):
                            raise ValueError(f'{name}: wrong model output shape {span.shape}')
                        if input_scale > 1.:
                            span = span * input_scale
                        spans.append(span if info.channels==2 else span.mean(axis=1,keepdims=True))
                    assembled = np.ascontiguousarray(np.concatenate(spans,axis=1))
                    if hasattr(model_instance,'cached_sources_clear'):
                        model_instance.cached_sources_clear()
                    if hasattr(model_instance,'clear_file_specific_paths'):
                        model_instance.clear_file_specific_paths()
                else:
                    assembled = np.zeros((output_end-start,source_count),dtype='float32')
                core = assembled[:end-start]
                if next_overlap is not None:
                    # Both predictions see full context. A short complementary
                    # fade avoids a phase jump when their window grids differ.
                    n = min(len(core), len(next_overlap))
                    ramp = np.linspace(0., np.pi, n, dtype='float32')
                    gain = (.5 - .5 * np.cos(ramp))[:, None]
                    core[:n] = next_overlap[:n] * (1. - gain) + core[:n] * gain
                next_overlap = assembled[end-start:].copy() if output_end > end else None
                emit(to_source.resample_chunk(core) if to_source else core)
                progress(work,.05+.93*end/len(src))
        if to_source:
            emit(to_source.resample_chunk(np.zeros((2,source_count),np.float32),last=True))
        if written!=info.frames:
            raise ValueError(f'Timeline length differs: {written}/{info.frames}')
    return {'attempt':directory.name,'provider':{'cpu':'CPU','mps':'MPS','cuda':'CUDA'}[actual]+'ExecutionProvider'}


def main(args):
    import torch
    source, work, models = map(Path,args[:3])
    model, choice = args[3:]
    if choice not in ('auto','cpu','gpu'):
        raise ValueError('Choose auto, cpu or gpu')
    torch.set_num_threads(min(8,os.cpu_count() or 1))
    accelerator = None
    if choice != 'cpu':
        if torch.cuda.is_available():
            accelerator = 'cuda'
        elif getattr(torch.backends,'mps',None) and torch.backends.mps.is_available():
            accelerator = 'mps'
    if choice=='gpu' and not accelerator:
        raise RuntimeError('此模型没有可用的 GPU，请选择 CPU / No compatible GPU for this model. Select CPU.')
    devices = [accelerator] if accelerator else []
    if choice != 'gpu':
        devices.append('cpu')
    for i,device in enumerate(devices):
        try:
            result = run_audio(source,model,torch.device(device),work/('attempt-'+device),work,models)
        except Exception as exc:
            if i+1==len(devices):
                raise
            traceback.print_exc()
        else:
            (work/'result.json').write_text(json.dumps(result),encoding='utf8')
            return
        import gc
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()


if __name__=='__main__':
    try:
        main(sys.argv[1:])
    except Exception as exc:
        traceback.print_exc()
        (Path(sys.argv[2])/'error.txt').write_text(str(exc) or type(exc).__name__,encoding='utf8')
        raise SystemExit(1)
