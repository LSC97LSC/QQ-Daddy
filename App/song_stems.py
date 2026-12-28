"""Run a cancellable, isolated offline separation, then publish verified WAVs."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

import soundfile as sf
from stem_catalog import MODELS, DRUM
from stem_output import check_cancelled, publish


def locations():
    import stem_location
    root = stem_location.root()
    engine = Path(os.environ.get('QQ_DADDY_STEM_ENGINE', root/'Stem Engine'))
    python = engine/'python.exe' if os.name=='nt' else stem_location.app_root()/'Stem Engine/bin/python3'
    worker = engine/'qq_stem_worker.py' if getattr(sys,'frozen',False) else Path(__file__).with_name('qq_stem_worker.py')
    models = Path(os.environ.get('QQ_DADDY_SONG_MODELS', root/'Models'/'Song'))
    return python, worker, models


def separate_song(source, *, model, device='auto', cancel=None, progress=lambda value:None, output_parent=None):
    spec = MODELS[model]
    if spec.category == DRUM or device not in ('auto','cpu','gpu'):
        raise ValueError('Invalid song model or device')
    source = Path(source).expanduser().resolve(strict=True)
    parent = Path(output_parent).expanduser().resolve(strict=True) if output_parent else source.parent
    if not parent.is_dir():
        raise NotADirectoryError(parent)
    info = sf.info(str(source))
    if info.channels not in (1,2) or info.frames <= 0:
        raise ValueError('请选择非空单声道或立体声 WAV / Select a non-empty mono or stereo WAV')
    python, worker, models = locations()
    from msst_assets import ASSETS
    if model in ASSETS:
        from stem_location import optional_folder
        models = optional_folder(spec.filename)
    if model in ASSETS and not (models/spec.filename).is_file():
        raise FileNotFoundError('请先下载所选模型 / Download the selected model first: '+spec.filename)
    for path in (python,worker,models/spec.filename):
        if not path.is_file():
            raise FileNotFoundError(f'分轨组件缺失 / Missing separation component: {path}')
    check_cancelled(cancel)
    progress(0.)
    with tempfile.TemporaryDirectory(prefix='.qq-stems-', dir=parent) as scratch:
        work = Path(scratch)
        from platform_support import user_data
        cache = Path(os.environ.get('QQ_DADDY_STEM_CACHE',user_data()/'cache'/'stems-1'))
        try:
            cache.mkdir(parents=True,exist_ok=True)
        except OSError:
            cache = work
        env = os.environ.copy()
        env.update(PYTHONUTF8='1', PYTHONNOUSERSITE='1', NUMBA_CACHE_DIR=str(cache/'jit'),
                   MPLCONFIGDIR=str(work/'matplotlib'), TORCH_HOME=str(work/'torch'), XDG_CACHE_HOME=str(work/'cache'))
        env.pop('PYTHONPATH',None)
        env.pop('PYTHONHOME',None)
        command = [str(python), '-X','utf8', str(worker), str(source), str(work), str(models), model, device]
        if sys.platform == 'darwin' and getattr(sys, 'frozen', False):
            import stem_location
            if (stem_location.app_root().parent/'Resources/external-stems.list').is_file():
                # The shared interpreter stays in the signed app. Only the worker loads PyTorch.
                site = worker.parent/'lib'/('python%d.%d' % sys.version_info[:2])/'site-packages'
                bootstrap = ('import sys,runpy; sys.path[:0]=sys.argv[1:3]; '
                             'sys._MEIPASS=sys.argv[3]; del sys.argv[:4]; '
                             'runpy.run_path(sys.argv[0],run_name="__main__")')
                command = [str(python), '-I', '-B', '-X', 'utf8', '-c', bootstrap,
                           str(worker.parent), str(site), str(worker.parent.parent), *command[3:]]
        log = work/'run.log'
        with log.open('wb') as output:
            child = subprocess.Popen(command,stdout=output,stderr=subprocess.STDOUT,stdin=subprocess.DEVNULL,
                    cwd=work,env=env,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            try:
                while child.poll() is None:
                    check_cancelled(cancel)
                    try:
                        progress(float((work/'progress').read_text(encoding='ascii')))
                    except (FileNotFoundError,ValueError,PermissionError):
                        pass
                    if cancel is None:
                        time.sleep(.12)
                    else:
                        cancel.wait(.12)
            finally:
                if child.poll() is None:
                    child.terminate()
                    try:
                        child.wait(5)
                    except subprocess.TimeoutExpired:
                        child.kill()
                        child.wait()
        check_cancelled(cancel)
        if child.returncode:
            with log.open('rb') as stream:
                stream.seek(max(0, log.stat().st_size-4200))
                detail = stream.read().decode('utf8',errors='replace').strip()
            if (work/'error.txt').exists():
                detail = (work/'error.txt').read_text(encoding='utf8')
            raise RuntimeError(detail or f'Separation exited with code {child.returncode}')
        result = json.loads((work/'result.json').read_text(encoding='utf8'))
        staged = work/result['attempt']/'stems'
        if set(p.name for p in staged.iterdir()) != {name+'.wav' for name in spec.stems}:
            raise ValueError('分轨数量或名称错误 / Unexpected stem list')
        for name in spec.stems:
            item = sf.info(str(staged/(name+'.wav')))
            if (item.frames,item.channels,item.samplerate) != (info.frames,info.channels,info.samplerate):
                raise ValueError('分轨时间线校验失败 / Incorrect stem duration or format: '+name)
        target = publish(staged,source,parent,cancel)
    progress(1.)
    return dict(output_dir=str(target),stems={s:str(target/(s+'.wav')) for s in spec.stems},model=model,
                provider=result['provider'],frames=info.frames,sample_rate=info.samplerate,channels=info.channels)
