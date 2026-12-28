"""Build the private DrumSep spectral network from locally supplied, pinned model inputs.

Architecture: ZFTurbo/Music-Source-Separation-Training, commit
756168cd51c2edd305d669d042c99d8a52bd3d62, models/mdx23c_tfc_tdf_v3.py.
The checkpoint, training source and exporter dependencies are build inputs only.
"""
import argparse
import hashlib
import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import types
from unittest.mock import patch


CHECKPOINTS = {
    '1f8e636fb674b88a52c8399fde9a4ebe2b72b065ca07eed4e03ab1c9f0bfb2e0':
        ('drumsep_5stems_mdx23c_jarredou', 512, ['kick', 'snare', 'toms', 'hh', 'cymbals']),
    'd2a4aa53eb584d21eead358a4e66d1882ad182911be018f052b5da73be9096d0':
        ('aufr33-jarredou_DrumSep_model_mdx23c_ep_141_sdr_10.8059', 256,
         ['kick', 'snare', 'toms', 'hh', 'ride', 'crash']),
}
ARCHITECTURE_SHA256 = '5b29c37cbba4b06e49dcd6bef668d372501df2517392b71b93804355cb7d535e'


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def reference_model(checkpoint, config_path, architecture):
    import torch
    import yaml

    checkpoint_hash = sha256(checkpoint)
    if checkpoint_hash not in CHECKPOINTS or sha256(architecture) != ARCHITECTURE_SHA256:
        raise ValueError('Unknown DrumSep checkpoint or reference architecture')
    _, frames, labels = CHECKPOINTS[checkpoint_hash]
    class ConfigLoader(yaml.SafeLoader):
        pass

    # The six-stem training config tags a few augmentation sequences as tuples.
    ConfigLoader.add_constructor('tag:yaml.org,2002:python/tuple', yaml.SafeLoader.construct_sequence)
    settings = yaml.load(Path(config_path).read_text(encoding='utf-8-sig'), Loader=ConfigLoader)
    config = types.SimpleNamespace(**{key: types.SimpleNamespace(**settings[key])
                                      for key in ('audio', 'model', 'inference', 'training')})
    if ((config.audio.sample_rate, config.audio.n_fft, config.audio.hop_length, config.audio.dim_f,
         config.audio.num_channels, config.inference.dim_t, config.inference.num_overlap)
        != (44100, 2048, 512, 1024, 2, frames, 4) or config.training.target_instrument is not None
        or config.training.instruments != labels):
        raise ValueError('Unexpected DrumSep config or target order')
    # This architecture uses one training-suite helper to list stems. The pinned
    # configuration names all five directly, so training/data dependencies are unnecessary.
    helper = types.ModuleType('utils.model_utils')
    helper.prefer_target_instrument = lambda cfg: cfg.training.instruments
    spec = importlib.util.spec_from_file_location('drumsep_reference', architecture)
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {'utils.model_utils': helper}):
        spec.loader.exec_module(module)
    model = module.TFC_TDF_net(config)
    model.checkpoint_hash = checkpoint_hash
    state = torch.load(checkpoint, map_location='cpu', weights_only=True)
    model.load_state_dict(state, strict=True)
    return model.eval()


class SpectrumIO:
    def __call__(self, value):
        return value

    def inverse(self, value):
        return value


def main():
    import onnx
    import torch

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('checkpoint', type=Path)
    parser.add_argument('config', type=Path)
    parser.add_argument('architecture', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    model = reference_model(args.checkpoint, args.config, args.architecture)
    name, frames, labels = CHECKPOINTS[model.checkpoint_hash]
    model.stft = SpectrumIO()
    torch.set_num_threads(min(8, os.cpu_count() or 1))
    with tempfile.NamedTemporaryFile(dir=args.output.parent, suffix='.onnx', delete=False) as file:
        temp = Path(file.name)
    try:
        with torch.no_grad():
            torch.onnx.export(model, torch.zeros(1, 4, 1024, frames), str(temp), opset_version=17,
                              input_names=['spectrum'], output_names=['stems'])
        graph = onnx.load(str(temp))
        onnx.helper.set_model_props(graph, {
            'model': name,
            'source_sha256': model.checkpoint_hash, 'audio_rate': '44100', 'n_fft': '2048',
            'hop_length': '512', 'overlap': '4', 'targets': ','.join(labels),
        })
        onnx.checker.check_model(graph)
        onnx.save(graph, str(temp))
        if os.name == 'nt':
            os.rename(temp, args.output)
        else:
            os.link(temp, args.output)
        print(args.output, sha256(args.output))
    finally:
        temp.unlink(missing_ok=True)


if __name__ == '__main__':
    main()
