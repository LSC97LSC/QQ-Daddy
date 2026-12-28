# Pitch model credits

## Basic Pitch ICASSP 2022

Spotify's Basic Pitch ONNX model is distributed under Apache License 2.0. The model is unmodified. Its license and notices are supplied in LICENSE and NOTICE.

Source distribution: https://pypi.org/project/basic-pitch/0.4.0/
Author's repository: https://github.com/spotify/basic-pitch
SHA-256 (nmp.onnx): 2c3c1d144bfa61ad236e92e169c13535c880469a12a047d4e73451f2c059a0ec

## High-resolution piano transcription

Qiuqiang Kong (2020), "High-resolution Piano Transcription with Pedals by Regressing Onsets and Offsets Times". Published weights are licensed under Creative Commons Attribution 4.0 International (CC BY 4.0).

Original weights and license: https://doi.org/10.5281/zenodo.4034264
License: https://creativecommons.org/licenses/by/4.0/
Author's inference repository: https://github.com/qiuqiangkong/piano_transcription_inference
Original checkpoint SHA-256: c3fa9730725bf4a762f1c14bc80cd5986eacda01b026f5a4a2525cd607876141

QQ Daddy converted the author's note model to ONNX, folded inference normalization into convolution and linear operators, and moved the Fourier transform into the audio frontend. The pedal prediction network has been omitted. The note model's learned parameters have not been retrained. The exported model is supplied under CC BY 4.0.

SHA-256 (concert-notes.onnx): 9045e62b30c1ef08a9565b46f58eb1c3b7bb8fa34a5b4079b28baa92896c2e85
