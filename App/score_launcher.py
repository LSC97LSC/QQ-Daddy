import subprocess
import sys
from pathlib import Path


def program_folder():
    return Path(sys.executable).parent if getattr(sys, 'frozen', False) else Path(__file__).resolve().parent


def mac_bundle(folder):
    return next((p for p in (folder, *folder.parents) if p.suffix.lower() == '.app'), None)


def default_score_folder():
    folder = program_folder()
    bundle = mac_bundle(folder) if sys.platform == 'darwin' else None
    return (bundle.parent if bundle else folder) / 'Scores'


AB_EXAMPLES = (('01-Chords', '变速和弦', 'Chords with tempo changes'),
               ('02-Rock-Guitar', '实录摇滚吉他', 'Recorded rock guitar solo'))


def ab_library():
    folder = program_folder()
    bundle = mac_bundle(folder) if sys.platform == 'darwin' else None
    roots = [folder]
    if bundle:
        roots.extend((bundle / 'Contents' / 'Resources', bundle.parent))
    for root in roots:
        directory = root / 'Examples' / 'Prism AB'
        if (directory / AB_EXAMPLES[0][0] / 'Review.qqscore').is_file():
            return directory
    raise FileNotFoundError(roots[0] / 'Examples' / 'Prism AB')


def editable_example(library, name, scores):
    import json
    import os
    import tempfile
    from score_document import encode
    if name not in {entry[0] for entry in AB_EXAMPLES}:
        raise ValueError('Unknown A/B example')
    original = library / name / 'Review.qqscore'
    folder = scores / 'Prism AB' / name
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / original.name
    if target.exists():
        return target
    score = json.loads(original.read_bytes())
    # Only the editable notes need their own copy. Both takes play the installed WAV.
    score['audio'] = str((original.parent / 'Source.wav').resolve(strict=True))
    score.pop('audio_relative', None)
    score['file'] = str(target)
    with tempfile.TemporaryDirectory(dir=folder) as work:
        temporary = Path(work) / original.name
        temporary.write_bytes(encode(score))
        try:
            if os.name == 'nt':
                os.rename(temporary, target)
            else:
                os.link(temporary, target)
        except FileExistsError:
            pass
    return target


def open_ab_example(parent=None, english=False):
    import tkinter as tk
    from tkinter import ttk
    library = ab_library()
    dialog = tk.Toplevel(parent)
    if parent:
        dialog.transient(parent.winfo_toplevel())
    dialog.title('Open A/B example' if english else '打开 A/B 范例')
    frame = ttk.Frame(dialog, padding=16)
    frame.pack(fill='both', expand=True)
    chosen = []
    def choose(name):
        chosen.append(name)
        dialog.destroy()
    for name, zh, en in AB_EXAMPLES:
        ttk.Button(frame, text=en if english else zh, command=lambda key=name: choose(key)).pack(fill='x', pady=3)
    dialog.resizable(False, False)
    dialog.bind('<Escape>', lambda _: dialog.destroy())
    dialog.grab_set()
    dialog.wait_window()
    if chosen:
        scores = default_score_folder()
        try:
            example = editable_example(library, chosen[0], scores)
        except PermissionError:
            from platform_support import user_data
            example = editable_example(library, chosen[0], user_data() / 'Scores')
        launch(example)


def launch(source=None, *, language=None, theme=None, home_waiting=False):
    import os
    folder = program_folder()
    if sys.platform == 'darwin':
        bundle = mac_bundle(folder)
        roots = (bundle.parent, bundle / 'Contents' / 'Helpers', bundle / 'Contents' / 'Resources', folder) if bundle else (folder,)
        relative = Path('QQ Score Editor.app/Contents/MacOS/QQ Score Editor')
        exe = next((root / relative for root in roots if (root / relative).is_file()), roots[0] / relative)
    else:
        exe = folder / 'QQ Score Editor.exe'
    if not exe.is_file():
        raise FileNotFoundError(str(exe))
    args=[str(exe)]
    if source:
        path=Path(source).resolve(strict=True)
        if path.suffix.lower() not in ('.qqscore','.wav','.wave','.aif','.aiff','.flac','.mp3'):
            raise ValueError('请选择音频文件或 QQ 谱面。')
        args.append(str(path))
    env = os.environ.copy()
    env['QQ_DADDY_HOME_WAITING'] = '1' if home_waiting else '0'
    from product_edition import current
    if not current.has_stems:
        env.setdefault('QQ_DADDY_SETTINGS_DIR',str(default_score_folder().parent/'Settings'))
    env['QQ_DADDY_EDITOR_SCORES'] = str(default_score_folder())
    env['QQ_DADDY_EDITOR_CLI'] = str(folder / ('QQ Daddy CLI.exe' if sys.platform == 'win32' else 'QQ Daddy CLI'))
    if language:
        env['QQ_DADDY_EDITOR_LANGUAGE'] = language
    if theme:
        env['QQ_DADDY_EDITOR_THEME'] = theme
    return subprocess.Popen(args, env=env)
