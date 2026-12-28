"""Read individual members of official research archives without downloading whole corpora."""
from io import RawIOBase, SEEK_SET, SEEK_CUR, SEEK_END
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen
import time
import zipfile

DATASETS = {
    'bass': ('https://zenodo.org/records/7544099/files/IDMT-SMT-BASS-SINGLE-TRACKS.zip',
             20499169),
    'guitar-mic': ('https://zenodo.org/records/3371780/files/audio_mono-mic.zip',
                   656927981),
    'guitar-notes': ('https://zenodo.org/records/3371780/files/annotation.zip',
                     39132574),
    'piano': ('https://storage.googleapis.com/magentadata/datasets/maestro/v3.0.0/maestro-v3.0.0.zip',
              108445099632),
}


class RemoteZipFile(RawIOBase):
    """A seekable cache of byte ranges. A server ignoring Range is never read in full."""

    def __init__(self, label, cache):
        self.url, self.length = DATASETS[label]
        self.cache = Path(cache) / label
        self.cache.mkdir(parents=True, exist_ok=True)
        self.position = 0
        self.block_bytes = 1024 * 1024 if label != 'piano' else 2 * 1024 * 1024

    def seekable(self):
        return True

    def tell(self):
        return self.position

    def seek(self, offset, whence=SEEK_SET):
        if whence == SEEK_CUR:
            offset += self.position
        elif whence == SEEK_END:
            offset += self.length
        elif whence != SEEK_SET:
            raise ValueError('Unknown zip seek mode')
        if offset < 0:
            raise ValueError('Negative zip offset')
        self.position = offset
        return offset

    def block(self, start):
        end = min(start + self.block_bytes, self.length) - 1
        size = end - start + 1
        file = self.cache / (str(start) + '.range')
        if file.is_file() and file.stat().st_size == size:
            return file.read_bytes()
        url = self.url + '?' + urlencode({'download': 1, 'range': f'{start}-{end}'})
        headers = {'Range': f'bytes={start}-{end}', 'Accept-Encoding': 'identity',
                   'User-Agent': 'QQ-Daddy-Audio-Evaluation/1.0'}
        for attempt in range(4):
            try:
                with urlopen(Request(url, headers=headers), timeout=30) as res:
                    expect = f'bytes {start}-{end}/{self.length}'
                    if res.status != 206 or res.headers.get('Content-Range') != expect:
                        raise OSError('The public archive did not serve the requested range')
                    raw = res.read(size + 1)
                if len(raw) != size:
                    raise OSError('Truncated public corpus range')
                file.write_bytes(raw)
                return raw
            except OSError:
                if attempt == 3:
                    raise
                time.sleep(1.0 + attempt)

    def read(self, size=-1):
        remaining = self.length - self.position
        size = remaining if size < 0 else min(remaining, size)
        data = bytearray()
        while len(data) < size:
            start = (self.position // self.block_bytes) * self.block_bytes
            block = self.block(start)
            at = self.position - start
            fragment = block[at:at + size - len(data)]
            data.extend(fragment)
            self.position += len(fragment)
        return bytes(data)


def dataset(label, cache):
    return zipfile.ZipFile(RemoteZipFile(label, cache))
