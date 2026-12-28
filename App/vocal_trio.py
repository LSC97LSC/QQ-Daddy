"""Two-pass lead, backing and instrumental extraction with one published folder."""
import os
from pathlib import Path
import tempfile

from song_stems import separate_song
from stem_output import check_cancelled, publish


def extract(source, *, device, cancel, progress, output_parent):
    source = Path(source).resolve(strict=True)
    parent = Path(output_parent).resolve(strict=True) if output_parent else source.parent
    with tempfile.TemporaryDirectory(prefix='.qq-trio-', dir=parent) as staging:
        work = Path(staging)
        for leaf in ('first', 'second'):
            (work/leaf).mkdir()
        first = separate_song(source, model='duality', device=device, cancel=cancel,
                              progress=lambda n: progress(n*.5), output_parent=work/'first')
        second = separate_song(first['stems']['Vocals'], model='kara_roformer', device=device, cancel=cancel,
                               progress=lambda n: progress(.5+n*.49), output_parent=work/'second')
        check_cancelled(cancel)
        out = work/'parts'
        out.mkdir()
        stems = {'Lead Vocals':second['stems']['Lead Vocals'], 'Backing Vocals':second['stems']['Karaoke'],
                 'Instrumental':first['stems']['Instrumental']}
        for name, path in stems.items():
            os.rename(path, out/(name+'.wav'))
        final = publish(out, source, parent, cancel)
    progress(1.)
    return dict(first, model='vocal_trio', output_dir=str(final),
                stems={name:str(final/(name+'.wav')) for name in stems})
