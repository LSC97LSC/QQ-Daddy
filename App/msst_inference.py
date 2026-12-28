"""Native-array MSST predictions, preserving independent model outputs."""
import hashlib
from pathlib import Path

import numpy as np
import torch
import yaml

from msst_assets import ASSETS, CONFIGS


class ModelYaml(yaml.SafeLoader):
    pass


ModelYaml.add_constructor('tag:yaml.org,2002:python/tuple',
                          lambda loader, node: tuple(loader.construct_sequence(node, deep=True)))


def configuration(key):
    config = (CONFIGS / (key+'.yaml')).read_bytes()
    if hashlib.sha256(config).hexdigest() != ASSETS[key]['config_sha256']:
        raise ValueError('Model configuration checksum mismatch: ' + key)
    return yaml.load(config, Loader=ModelYaml)


class FilmSeparator:
    def __init__(self, config, path, device):
        from qq_bandit import MultiMaskMultiSourceBandSplitRNNSimple
        self.torch_device = device
        self.names = config['training']['instruments']
        self.model = MultiMaskMultiSourceBandSplitRNNSimple(**config['model'])
        self.model.load_state_dict(torch.load(path, map_location='cpu', weights_only=True))
        self.model.to(device).eval()
        self.size = config['audio']['chunk_size']
        self.step = self.size // config['inference']['num_overlap']

    def predict(self, mix):
        # Overlapping six-second windows with real neighbouring context.
        width, step = self.size, self.step
        border = width - step
        padded = np.pad(mix, ((0, 0), (border, border)), mode='reflect')
        sums = np.zeros((len(self.names), *padded.shape), dtype=np.float32)
        divisor = np.zeros(padded.shape[1], dtype=np.float32)
        window = np.hanning(width+2)[1:-1].astype('float32')
        for i in range(0, padded.shape[1]-border, step):
            part = padded[:, i:i+width]
            n = part.shape[1]
            if n < width:
                part = np.pad(part, ((0, 0), (0, width-n)))
            inputs = torch.from_numpy(np.ascontiguousarray(part)).unsqueeze(0).to(self.torch_device)
            est = self.model(inputs)[0].detach().cpu().numpy()
            sums[:, :, i:i+n] += est[:, :, :n] * window[:n]
            divisor[i:i+n] += window[:n]
        region = slice(border, border+mix.shape[1])
        return dict(zip(self.names, sums[:, :, region] / divisor[region]))


def predictions(model, settings, spec, block):
    mix = np.ascontiguousarray(block.T)
    if isinstance(model, FilmSeparator):
        results = model.predict(mix)
    else:
        # Directly retain both heads of a joint model (including Duality and breath).
        results = model.demix(mix, override_model_segment_size=False)
    target = settings['training'].get('target_instrument')
    if target:
        predicted = results[model.primary_stem_name] if isinstance(results, dict) else results
        remaining = next(name for name in spec.stems if name != spec.primary)
        return {spec.primary: predicted.T, remaining: (mix-predicted).T}
    return {out: results[name].T for out, name in zip(spec.stems, settings['training']['instruments'])}
