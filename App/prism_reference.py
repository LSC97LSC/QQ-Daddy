"""Read a source-bound Prism comparison, or explicitly capture one with the installed plug-in."""
import base64
import hashlib
import json
import math
import os
from pathlib import Path, PureWindowsPath
import platform
import re
import struct
import subprocess
import sys
import tempfile
import zlib


FORMAT = 'qq-prism-reference-1'
ARCHIVE_ID = 'com.AurallySound.Prism.aradocumentarchive.1.0.0'
CLASS_ID = 'ABCDEF019182FAEB41736E645072736D'
EVIDENCE = 'qq-prism-capture-1'


def _hash(path):
    result = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            result.update(block)
    return result.hexdigest()


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _capture_path(path):
    """Pass absolute paths to the native capture host without the Win32 MAX_PATH limit."""
    name = str(path)
    if os.name != 'nt' or name.startswith('\\\\?\\'):
        return name
    if name.startswith('\\\\'):
        return '\\\\?\\UNC\\' + name[2:]
    return '\\\\?\\' + name


def _platform_module(file):
    if file.stat().st_size < 64:
        return False
    with file.open('rb') as stream:
        header = stream.read(64)
        if sys.platform == 'win32':
            if header[:2] != b'MZ':
                return False
            offset = int.from_bytes(header[60:64], 'little')
            if offset < 64 or offset > file.stat().st_size - 6:
                return False
            stream.seek(offset)
            return stream.read(6) == b'PE\x00\x00\x64\x86'
        if sys.platform == 'darwin':
            architecture = 0x0100000C if platform.machine().lower() in ('arm64', 'aarch64') else 0x01000007
            if header[:4] == b'\xcf\xfa\xed\xfe':
                return int.from_bytes(header[4:8], 'little') == architecture
            magic, count = struct.unpack('>II', header[:8])
            if magic in (0xCAFEBABE, 0xCAFEBABF) and 1 <= count <= 64:
                stride = 20 if magic == 0xCAFEBABE else 32
                stream.seek(8)
                records = stream.read(count * stride)
                return len(records) == count * stride and any(
                    struct.unpack_from('>I', records, i * stride)[0] == architecture for i in range(count))
    return False


def installed_prism():
    """Return the verified VST3 bundle. A configured missing override means unavailable."""
    override = os.environ.get('QQ_DADDY_PRISM_PATH')
    if override is not None:
        if not override or not Path(override).is_absolute():
            return None
        candidates = [Path(override)]
    elif sys.platform == 'win32':
        candidates = []
        for name, suffix in [('CommonProgramFiles', 'VST3/Prism.vst3'),
                             ('LOCALAPPDATA', 'Programs/Common/VST3/Prism.vst3')]:
            root = os.environ.get(name)
            if root and Path(root).is_absolute():
                candidates.append(Path(root) / suffix)
    elif sys.platform == 'darwin':
        candidates = [Path('/Library/Audio/Plug-Ins/VST3/Prism.vst3'),
                      Path.home() / 'Library/Audio/Plug-Ins/VST3/Prism.vst3']
    else:
        return None
    relative = 'Contents/x86_64-win/Prism.vst3' if sys.platform == 'win32' else 'Contents/MacOS/Prism'
    for candidate in candidates:
        try:
            bundle = candidate.parents[2] if candidate.is_file() and len(candidate.parents) >= 3 else candidate
            module = bundle / relative
            if candidate.is_file() and candidate.resolve() != module.resolve():
                continue
            manifest = bundle / 'Contents/Resources/moduleinfo.json'
            if bundle.name.casefold() != 'prism.vst3' or not _platform_module(module):
                continue
            if manifest.exists():
                if manifest.stat().st_size > 1024 * 1024:
                    continue
                # Steinberg moduleinfo accepts trailing commas.
                raw = manifest.read_text('utf-8-sig')
                meta = json.loads(re.sub(r',\s*([}\]])', r'\1', raw))
                if meta.get('Name') != 'Prism':
                    continue
                if 'Vendor' in meta.get('Factory Info', {}) and meta['Factory Info']['Vendor'] != 'Aurally Sound':
                    continue
                if 'Classes' in meta and not any(
                        c.get('Name') == 'Prism' and c.get('CID', '').upper() == CLASS_ID and
                        c.get('Category') == 'Audio Module Class' for c in meta['Classes']):
                    continue
            return bundle.resolve()
        except (OSError, ValueError, TypeError, AttributeError, IndexError):
            continue
    return None


def _host():
    override = os.environ.get('QQ_DADDY_PRISM_REFERENCE_HOST')
    if override is not None:
        path = Path(override)
        if override and path.is_absolute() and path.is_file():
            return path
        raise FileNotFoundError('找不到指定的参照宿主 / Configured Prism reference host is missing')
    app = Path(sys.executable).parent if getattr(sys, 'frozen', False) else Path(__file__).parent
    name = 'QQ Prism Reference.exe' if os.name == 'nt' else 'QQ Prism Reference'
    candidates = [app / 'Reference Tools' / name]
    if not getattr(sys, 'frozen', False) and os.name == 'nt':
        candidates.append(app.parent / 'Prior-Deliveries/Prism-Pitch-Access/prism-archive-host.exe')
    for path in candidates:
        if path.is_file():
            return path
    raise FileNotFoundError('缺少本平台的参照宿主 / No Prism reference capture helper for this platform')


def _archive_lib():
    try:
        from edit.archive_notes import _document
    except ModuleNotFoundError:
        from_path = str(Path(__file__).parent / 'prism')
        if from_path not in sys.path:
            sys.path.insert(0, from_path)
        from edit.archive_notes import _document
    from pitch_capture import capture
    from prism_read import regions
    return _document, regions, capture


def _canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode('utf8')


def _same_time(actual, expected):
    return (type(actual) in (int, float) and math.isfinite(actual) and
            math.isclose(actual, expected, rel_tol=1e-12, abs_tol=2e-5))


def _geometry(wav, duration, audio_sha):
    import soundfile as sf
    info = sf.info(str(wav))
    if not _same_time(duration, info.frames / info.samplerate) or not re.fullmatch('[0-9a-f]{64}', audio_sha):
        raise ValueError('参照音频的时长或摘要不匹配 / Invalid source duration or digest')
    if _hash(wav) != audio_sha:
        raise ValueError('参照音频已发生变化 / WAV bytes do not match the supplied digest')
    return {'sample_rate_hz': info.samplerate, 'sample_frames': info.frames, 'channels': info.channels}


def _capture_info(meta, size, geometry, duration):
    if (meta.get('schema') != 'prism-archive-host/v1' or meta.get('plugin') != 'Prism' or
            meta.get('document_archive_id') != ARCHIVE_ID or meta.get('status') != 'complete' or
            not meta.get('plugin_version') or meta.get('archive_size_bytes') != size or
            not meta.get('playback_region_notes_available') or not meta.get('audio_read_calls')):
        raise ValueError('原版捕获未完成或身份不符 / Invalid Prism capture identity or completion')
    source = meta.get('source', {})
    if any(source.get(k) != v for k, v in geometry.items()):
        raise ValueError('原版捕获的采样率、声道或长度不同 / Reference source geometry differs')
    start, length = meta.get('source_start_s'), meta.get('region_duration_s')
    playback = meta.get('playback_start_s')
    if (any(type(x) not in (int, float) or not math.isfinite(x) for x in (start, length, playback)) or
            start < 0 or length <= 0 or start + length > duration + 2e-5):
        raise ValueError('原版捕获区间无效 / Invalid reference source region')
    return dict(version=str(meta['plugin_version']), document_archive_id=ARCHIVE_ID,
                source_name=PureWindowsPath(source['path']).name, source=dict(geometry),
                region_start_s=float(start), region_duration_s=float(length), playback_start_s=float(playback))


def _notes(region, info, duration):
    start = info['region_start_s']
    finish = min(duration, start + info['region_duration_s'])
    fields = region['analysis_fields']
    if (region['name'] != info['source_name'] or not region['model_present'] or
            not _same_time(fields.get('modification_start_s'), start) or
            not _same_time(fields.get('modification_end_s'), start + info['region_duration_s']) or
            not _same_time(fields.get('playback_start_s'), info['playback_start_s'])):
        raise ValueError('原版分析区域与捕获信息不匹配 / Archive and host describe different regions')
    notes = []
    for item in region['note_lists'][0]:
        level = item['volume']
        if not math.isfinite(level):
            continue  # The native v4 hold can include an unplayable sentinel record.
        a, b, key = item['start_s'], item['end_s'], item['pitch_midi']
        if not all(math.isfinite(x) for x in (a, b)) or type(key) is not int or not 0 <= key <= 127 or not 0 <= level <= 1:
            raise ValueError('原版音符记录无效 / Invalid note in Prism capture')
        a, b = max(start, a), min(finish, b)
        if a < b:
            notes.append(dict(start_s=a, end_s=b, pitch_midi=key, volume=level))
    if len(notes) > 120000:
        raise ValueError('原版参照超出谱面音符上限 / Reference exceeds the score note limit')
    return notes


def _compressed(buffer):
    return base64.b64encode(zlib.compress(buffer, 6)).decode('ascii')


def _unpack(encoded, limit):
    if not isinstance(encoded, str) or len(encoded) > 4 * ((limit + 65536) // 3 + 2):
        raise ValueError('参照数据过大 / Oversized reference block')
    stream = zlib.decompressobj()
    result = stream.decompress(base64.b64decode(encoded, validate=True), limit + 1)
    if len(result) > limit or not stream.eof or stream.unused_data:
        raise ValueError('原版参照压缩数据无效 / Invalid compressed reference block')
    return result


def _render(payload, binding, audio_sha, duration, work, final_dir, *, expected_notes=None):
    document, regions, capture = _archive_lib()
    region_list = list(regions(document(payload)))
    if len(region_list) != 1:
        raise ValueError('参照宿主需要一个已识别的区域 / Expected one captured Prism region')
    region = region_list[0][1]
    notes = _notes(region, binding, duration)
    if expected_notes is not None and expected_notes != notes:
        raise ValueError('A 的音符与原厂归档不同 / Reference notes differ from original archive')
    matrix = region['matrices'].get('note')
    if not matrix or matrix['dtype'] != '<f4' or not matrix['rows'] or not matrix['cols']:
        raise ValueError('原版没有可读取的音高矩阵 / Prism pitch matrix is absent')
    # Save only the non-matrix bytes of the archive. Portable re-import recombines
    # these bytes with the lossless float tiles and checks the original archive SHA.
    at, count = matrix['offset'], 4 * matrix['rows'] * matrix['cols']
    prefix, suffix = memoryview(payload)[:at], memoryview(payload)[at + count:]
    archive_hash = _sha(payload)
    proof = dict(format=EVIDENCE, binding=binding, size=len(payload),
                 prefix=_compressed(prefix), suffix=_compressed(suffix))
    proof['binding_sha256'] = _sha(_canonical([binding, audio_sha, archive_hash]))
    with tempfile.TemporaryDirectory(prefix='.qq-ref-tiles-', dir=work) as scratch:
        temporary = Path(scratch)
        result = capture(payload, 0, duration, directory=temporary, final_directory=final_dir)
        for file in temporary.iterdir():
            destination = work / file.name
            if destination.exists():
                if _hash(destination) != _hash(file):
                    raise ValueError('原版参照分块冲突 / Conflicting reference pitch sidecar')
            else:
                file.rename(destination)
    result.update(format=FORMAT, engine='Prism', version=binding['version'], audio_sha256=audio_sha,
                  archive_sha256=archive_hash, notes=notes, evidence=proof)
    return result


def _matrix_bytes(source, path, maximum):
    import numpy as np
    from pitch_capture import FRAMES_PER_TILE, read_bytes
    rows, cols = source.get('rows'), source.get('columns')
    if (source.get('format') != 'prism-f32le-tiles-1' or source.get('dtype') != '<f4' or
            type(rows) is not int or type(cols) is not int or not 0 < rows <= 512 or
            not 0 < cols or 4 * rows * cols > maximum):
        raise ValueError('参照缺少原厂浮点矩阵 / Invalid original Prism matrix')
    data = np.empty((rows, cols), dtype='<f4')
    cursor = 0
    for tile in source.get('tiles', ()):
        first, width = tile.get('first'), tile.get('columns')
        if type(first) is not int or type(width) is not int or first != cursor or not 0 < width <= min(FRAMES_PER_TILE, cols - cursor):
            raise ValueError('原版参照分块序号无效 / Invalid reference tile layout')
        size = 4 * rows * width
        if 'float_data_raw' in tile:
            raw = read_bytes(tile['float_data_raw'], path, source, size)
        else:
            block = read_bytes(tile['float_data'], path, source, size + 1024)
            decoder = zlib.decompressobj()
            raw = decoder.decompress(block, size + 1)
            if not decoder.eof or decoder.unused_data:
                raise ValueError('原版矩阵块无法验证 / Invalid compressed reference tile')
        if len(raw) != size or _sha(raw) != tile.get('sha256'):
            raise ValueError('原版矩阵块摘要不匹配 / Reference matrix tile digest differs')
        data[:, cursor:cursor + width] = np.frombuffer(raw, dtype='<f4').reshape(rows, width)
        cursor += width
    if cursor != cols or _sha(memoryview(data).cast('B')) != source.get('sha256'):
        raise ValueError('原版矩阵摘要不匹配 / Incomplete or mismatched reference matrix')
    return data


def _portable(path, audio_sha, duration, geometry, work, final_dir):
    obj = json.loads(path.read_bytes())
    if obj.get('format') == 'qq-score-1':
        if obj.get('audio_sha256') != audio_sha:
            raise ValueError('谱面不属于当前音频 / Score belongs to different WAV')
        obj = obj.get('prism_reference') or {}
    proof = obj.get('evidence', {})
    archive_sha = obj.get('archive_sha256', '')
    binding = proof.get('binding', {})
    if (obj.get('format') != FORMAT or obj.get('engine') != 'Prism' or obj.get('audio_sha256') != audio_sha or
            not re.fullmatch('[0-9a-f]{64}', archive_sha) or proof.get('format') != EVIDENCE or
            binding.get('source') != geometry or binding.get('document_archive_id') != ARCHIVE_ID or
            not binding.get('version') or binding.get('version') != obj.get('version') or
            proof.get('binding_sha256') != _sha(_canonical([binding, audio_sha, archive_sha]))):
        raise ValueError('缺少匹配当前音频的原厂参照证据 / Missing verified Prism capture for this WAV')
    size = proof.get('size')
    native = obj.get('pitch_native', {})
    rows, cols = native.get('rows'), native.get('columns')
    if type(rows) is not int or type(cols) is not int or type(size) is not int or size <= 0:
        raise ValueError('原厂参照长度无效 / Invalid reference length')
    # The renderer stores 24 ms cells in general mode. Bound dimensions before
    # allocating, with room for other Prism profiles and ARA control metadata.
    maximum = (math.ceil(duration / .004) + 2048) * 512 * 4 + 64 * 1024 * 1024
    if size > maximum or size < rows * cols * 4:
        raise ValueError('原厂归档长度不匹配 / Invalid archive dimensions')
    other = size - rows * cols * 4
    prefix = _unpack(proof.get('prefix'), other)
    suffix = _unpack(proof.get('suffix'), other - len(prefix))
    if len(prefix) + len(suffix) != other:
        raise ValueError('原厂归档长度不完整 / Incomplete original archive')
    matrix = _matrix_bytes(native, path, size)
    payload = b''.join((prefix, memoryview(matrix).cast('B'), suffix))
    del matrix
    if _sha(payload) != archive_sha:
        raise ValueError('无法还原原厂归档摘要 / Original Prism archive did not verify')
    # Derive the displayed notes and images from the verified original again.
    # Reject a score that claims a modified A note list, rather than trusting it.
    if not isinstance(obj.get('notes'), list):
        raise ValueError('原版音符表缺失 / Missing original note list')
    return _render(payload, binding, audio_sha, duration, work, final_dir, expected_notes=obj['notes'])


def _read_archive(path, spec, wav, geometry, duration, audio_sha, work, final_dir, plug=None):
    meta_path = Path(spec.get('host_json', path.with_name('host.json')))
    meta = json.loads(meta_path.read_bytes())
    size = path.stat().st_size
    binding = _capture_info(meta, size, geometry, duration)
    declared = meta['source'].get('sha256') or meta.get('source_sha256')
    binding['source_binding'] = ('verified-during-capture' if plug is not None else
                                 'source-digest' if declared else 'captured-source-path')
    source_path = Path(meta['source']['path'])
    expected_hash = spec.get('archive_sha256')
    if declared and declared != audio_sha:
        raise ValueError('捕获宿主记录了不同的音频摘要 / Captured audio digest differs')
    if spec.get('audio_sha256', audio_sha) != audio_sha:
        raise ValueError('参照清单的音频摘要不同 / Manifest audio digest differs')
    if plug is not None:
        if Path(meta.get('bundle', '')).resolve() != plug.resolve() or not source_path.samefile(wav):
            raise ValueError('宿主运行了不同的原版或音源 / Captured plug-in or source differs from request')
    if not declared and (not source_path.is_file() or _hash(source_path) != audio_sha):
        # Older host.json files predate the source-SHA field. A verified manifest
        # can bind a relocated original and an archive by their two digests.
        if not (spec.get('audio_sha256') == audio_sha and expected_hash and
                spec.get('host_sha256') and _hash(meta_path) == spec['host_sha256']):
            raise ValueError('无法核对旧捕获的原始 WAV / Original WAV or verified relocation manifest is required')
        binding['source_binding'] = 'relocation-manifest'
    if spec.get('host_sha256') and _hash(meta_path) != spec['host_sha256']:
        raise ValueError('宿主记录摘要不同 / Host capture manifest digest differs')
    payload = path.read_bytes()
    if expected_hash and _sha(payload) != expected_hash:
        raise ValueError('原版归档摘要不同 / Prism archive fingerprint differs')
    return _render(payload, binding, audio_sha, duration, work, final_dir)


def capture_for_score(request, wav, duration, work, final_dir, audio_sha256):
    """Return A only when explicitly requested. Saved references need no installed plug-in."""
    requested = request.get('prism_reference')
    generate = request.get('generate_prism_reference', False)
    if type(generate) is not bool:
        raise ValueError('generate_prism_reference must be a boolean')
    if not requested and not generate:
        return None
    if requested and generate:
        raise ValueError('选择已有参照或生成一份 / Choose an existing reference or request a new one')
    wav, work, final_dir = Path(wav).resolve(), Path(work), Path(final_dir)
    audio_sha256 = audio_sha256.lower() if isinstance(audio_sha256, str) else audio_sha256
    geometry = _geometry(wav, duration, audio_sha256)
    work.mkdir(parents=True, exist_ok=True)
    if requested:
        spec = requested if isinstance(requested, dict) else {'path': requested}
        path = Path(spec['path']).resolve(strict=True)
        if path.suffix.lower() == '.ara':
            return _read_archive(path, spec, wav, geometry, duration, audio_sha256, work, final_dir)
        if path.suffix.lower() in ('.qqref', '.qqscore'):
            return _portable(path, audio_sha256, duration, geometry, work, final_dir)
        raise ValueError('请选择 .ara、.qqref 或 .qqscore / Unsupported reference file')
    plug = installed_prism()
    if not plug:
        raise FileNotFoundError('未找到本机安装的原版 Prism / The original Prism plug-in is not installed')
    helper = _host()
    wait = request.get('prism_wait_seconds', max(120., duration + 60.))
    if type(wait) not in (float, int) or not math.isfinite(wait) or wait <= 0:
        raise ValueError('原版参照等待时间无效 / Invalid Prism capture timeout')
    with tempfile.TemporaryDirectory(prefix='.qq-prism-capture-', dir=work) as scratch:
        capture_dir = Path(scratch) / 'capture'
        log = Path(scratch) / 'run.log'
        flags = []
        sensitivity = request.get('sensitivity')
        profile = request.get('profile', 'general')
        if sensitivity is not None:
            if type(sensitivity) not in (int,float) or not 0 <= sensitivity <= 1 or profile not in ('general','ac piano','guitar dist'):
                raise ValueError('无效的 Prism 识别参数 / Invalid Prism settings')
            flags = ['--profile',profile,'--sensitivity',str(sensitivity)]
        with log.open('wb') as output:
            try:
                # CreateProcessW also limits the working directory even with an extended path.
                # The helper receives absolute paths for every input and output.
                completed = subprocess.run([str(helper), _capture_path(wav), _capture_path(capture_dir), '--plugin', str(plug),
                                            '--wait', str(wait), *flags], cwd=None if os.name == 'nt' else scratch,
                                           stdout=output, stderr=subprocess.STDOUT,
                                           stdin=subprocess.DEVNULL, timeout=wait + 35,
                                           creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            except subprocess.TimeoutExpired as error:
                raise RuntimeError('等待原版 Prism 捕获超时 / Prism reference capture timed out') from error
        if completed.returncode:
            with log.open('rb') as stream:
                stream.seek(max(0, log.stat().st_size - 1200))
                detail = stream.read().decode('utf8', errors='replace').strip()
            raise RuntimeError(f'原版 Prism 捕获失败 / Prism capture failed ({completed.returncode}): {detail}')
        reference = _read_archive(capture_dir / 'document.ara', {}, wav, geometry, duration, audio_sha256,
                             work, final_dir, plug)
        settings = reference['prism_defaults']
        if flags and (settings['profile'] != profile or abs(settings['note_start'] - sensitivity) > 1e-5):
            raise ValueError('Prism 未接受所选识别参数 / Prism did not apply the requested settings')
        return reference
