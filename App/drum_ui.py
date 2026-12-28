"""Stage a recording, choose a model and run an explicitly started separation."""
from concurrent.futures import CancelledError
from pathlib import Path
from queue import Empty, Queue
from threading import Event, Thread
import tkinter as tk
from tkinter import filedialog, ttk

from desktop_style import CycleButton, ScrollPage
from inference_device import device_label
from stem_help import ModelTip, NOTES, STEM_LABELS
from msst_assets import ASSETS, prepare
from stem_location import optional_folder
from stem_catalog import CATEGORIES, DRUM_FIVE, MODELS, REPLACEMENTS
from stem_io import separate


class DrumPage(ScrollPage):
    devices = {'auto': '自动', 'cpu': 'CPU', 'gpu': 'GPU'}

    def __init__(self, parent, tr, preferences, remember):
        super().__init__(parent, 'drums')
        self.tr, self.remember = tr, remember
        selected = preferences.get('stem_model', preferences.get('drum_model', 'mdx5'))
        selected = REPLACEMENTS.get(selected, selected)
        self.model = selected if selected in MODELS else 'mdx5'
        self.device = preferences.get('inference_device', 'auto')
        if self.device not in self.devices:
            self.device = 'auto'
        self.running = False
        self.folder = None
        self.cancel_event = None
        self.phase, self.detail, self.percent = '等待选择 WAV / MP3', '', 0
        self.results = Queue()
        self.source = tk.StringVar(self)
        self.status = tk.StringVar(self)
        self.stem_names = tk.StringVar(self)
        self.destination = tk.StringVar(self)
        self.merge = tk.BooleanVar(self, value=preferences.get('merge_drum_cymbals', False))
        body = self.body
        body.columnconfigure(0, weight=1)
        selector = ttk.Frame(body)
        selector.grid(row=0, column=0, sticky='ew', pady=(4, 6))
        selector.columnconfigure(1, weight=1)
        def place_selector(row, label, box):
            ttk.Label(selector, text=label).grid(row=row, column=0, sticky='w', padx=(0, 9), pady=3)
            box.grid(row=row, column=1, sticky='ew', pady=3)
        self.category_box = ttk.Combobox(selector, name='category', state='readonly')
        self.model_box = ttk.Combobox(selector, name='drum_model', state='readonly')
        self.device_box = CycleButton(selector, name='device', state='readonly')
        place_selector(0, '分轨类型', self.category_box)
        place_selector(1, '分轨模型', self.model_box)
        place_selector(2, '运算设备', self.device_box)
        self.format_index = 0
        self.format_box = ttk.Combobox(selector, name='stem_output_format', state='readonly')
        place_selector(3, '输出格式', self.format_box)
        self.format_box.bind('<<ComboboxSelected>>', self.select_format)
        self.category_box.bind('<<ComboboxSelected>>', self.select_category)
        self.model_box.bind('<<ComboboxSelected>>', self.select_model)
        self.device_box.bind('<<ChoiceChanged>>', self.select_device)
        self.merge_box = ttk.Checkbutton(body, style='Lit.TCheckbutton', text='合并 Ride 和 Crash 为一条镲片轨', variable=self.merge,
                                         command=self.select_merge)
        self.merge_box.grid(row=1, column=0, sticky='w', pady=(0, 4))
        self.dropzone = ttk.Button(body, name='choose_wav', text='拖入 WAV / MP3 或选择…',
                                   style='Module.TButton', command=self.choose)
        self.dropzone.grid(row=2, column=0, sticky='ew', pady=(3, 6))
        names = ttk.Label(body, textvariable=self.stem_names, style='Muted.TLabel', justify='left')
        names.grid(row=3, column=0, sticky='w', pady=(0, 5))
        source_label = ttk.Label(body, textvariable=self.source)
        source_label.grid(row=4, column=0, sticky='w')
        controls = ttk.Frame(body)
        controls.grid(row=5, column=0, sticky='w', pady=(6, 4))
        self.start_button = ttk.Button(controls, name='start', text='开始', command=self.start)
        self.start_button.pack(side='left')
        self.cancel_button = ttk.Button(controls, name='cancel', text='取消', command=self.cancel)
        self.cancel_button.pack(side='left', padx=(8, 0))
        self.download_button = ttk.Button(controls, text=self.tr('下载模型'), command=self.download)
        self.download_button.pack(side='left', padx=(8,0))
        self.tip = ModelTip((self.model_box, self.category_box, names), self.tooltip)
        self.bar = ttk.Progressbar(body, maximum=100, mode='determinate')
        self.bar.grid(row=6, column=0, sticky='ew', pady=(4, 4))
        status_label = ttk.Label(body, name='status', textvariable=self.status, style='Muted.TLabel')
        status_label.grid(row=7, column=0, sticky='w', pady=(0, 6))
        self.output = ttk.Entry(body, name='output', textvariable=self.destination, state='readonly')
        self.output.grid(row=8, column=0, sticky='ew', pady=(2, 4))
        self.open_button = ttk.Button(body, name='open_output', text='打开结果目录', command=self.open_output)
        self.open_button.grid(row=9, column=0, sticky='w')
        def wrap(width):
            compact=width / float(self.tk.call('tk','scaling')) < 330
            self.dropzone.configure(style='Compact.Module.TButton' if compact else 'Module.TButton')
            for widget in (names, source_label, status_label):
                widget.configure(wraplength=max(120, width - 48))
        self.on_width = wrap
        self.refresh()

    def asset_key(self):
        return 'duality' if self.model == 'vocal_trio' else self.model

    def tooltip(self):
        spec = MODELS[self.model]
        zh, en = NOTES[self.model]
        lines = [self.tr(spec.label), self.tr(zh), self.tr('输出')+' · '+' / '.join(self.tr(STEM_LABELS.get(n,n)) for n in spec.stems)]
        asset = ASSETS.get(self.asset_key())
        if asset:
            lines.append(self.tr('模型文件')+f" · {asset['bytes']/1e9:.2f} GB")
        return '\n'.join(lines)

    def download(self):
        from tkinter import messagebox
        key = self.asset_key()
        if self.running or key not in ASSETS:
            return
        asset = ASSETS[key]
        folder = optional_folder(asset['file'])
        if not messagebox.askokcancel(self.tr('下载模型'), f"{self.tr('下载模型')} · {asset['bytes']/1e9:.2f} GB\n{folder}", parent=self):
            return
        self.running = True
        self.cancel_event = Event()
        self.phase, self.percent, self.detail = '正在下载模型', 0, ''
        self.refresh()
        def work():
            try:
                prepare(key, folder, self.cancel_event, lambda n: self.results.put(('progress', n)))
                self.results.put(('downloaded', None))
            except CancelledError:
                self.results.put(('cancelled', None))
            except Exception as exc:
                self.results.put(('error', str(exc)))
        Thread(target=work, daemon=True).start()
        self.after(70, self.poll)

    def select_category(self, _event=None):
        category = CATEGORIES[self.category_box.current()]
        if category != MODELS[self.model].category:
            self.model = next(key for key, spec in MODELS.items() if spec.category == category)
            self.remember('stem_model', self.model)
            self.refresh()

    def select_model(self, _event=None):
        self.model = self.model_keys[self.model_box.current()]
        self.remember('stem_model', self.model)
        self.refresh()

    def select_device(self, _event=None):
        self.device = tuple(self.devices)[self.device_box.current()]
        self.remember('inference_device', self.device)
        self.refresh()

    def select_merge(self):
        self.remember('merge_drum_cymbals', self.merge.get())
        self.refresh()

    def select_format(self, event):
        self.format_index = self.format_box.current()
        self.refresh()

    def choose(self):
        path = filedialog.askopenfilename(parent=self, title=self.tr('选择 WAV / MP3'),
                                          filetypes=[('WAV / MP3', '*.wav *.wave *.mp3 *.WAV *.WAVE *.MP3')])
        if path:
            self.accept([path])

    def accept(self, paths):
        if self.running:
            return False
        if len(paths) != 1:
            self.phase, self.detail = '请一次选择一个 WAV 或 MP3 文件', ''
            self.refresh()
            return False
        path = Path(paths[0]).expanduser().absolute()
        if not path.is_file() or path.suffix.lower() not in ('.wav', '.wave', '.mp3'):
            self.phase, self.detail = '请选择可读取的 WAV 或 MP3 文件', ''
            self.refresh()
            return False
        self.source.set(str(path))
        self.phase, self.detail, self.percent = '已选择音频，点击开始拆分', '', 0
        self.folder = None
        self.destination.set('')
        self.refresh()
        return True

    def start(self):
        if self.running or not self.source.get():
            return
        from stem_io import FORMATS
        output_format = FORMATS[self.format_index]
        path, model, device = self.source.get(), self.model, self.device
        layout = 'five' if model == 'mdx6' and self.merge.get() else 'native'
        self.running = True
        self.phase, self.detail, self.percent = '正在拆分', '', 0
        self.cancel_event = Event()
        event = self.cancel_event
        self.refresh()
        def work():
            try:
                result = separate(path, output_format=output_format, model=model, layout=layout, device=device, cancel=event,
                                  progress=lambda fraction: self.results.put(('progress', fraction)))
                self.results.put(('done', result))
            except CancelledError:
                self.results.put(('cancelled', None))
            except Exception as exc:
                self.results.put(('error', str(exc)))
        Thread(target=work, daemon=True).start()
        self.after(70, self.poll)

    def cancel(self):
        if self.running:
            self.cancel_event.set()
            self.phase = '正在取消…'
        else:
            self.source.set('')
            self.phase, self.detail, self.percent = '等待选择 WAV / MP3', '', 0
        self.refresh()

    def poll(self):
        try:
            while True:
                kind, value = self.results.get_nowait()
                if kind == 'progress':
                    self.percent = max(self.percent, min(99, round(100 * value)))
                    continue
                self.running = False
                self.cancel_event = None
                if kind == 'done':
                    self.phase, self.percent = '分轨已保存', 100
                    self.detail = device_label(value['provider']) + ' · ' + value['output_format'].upper()
                    self.folder = Path(value['output_dir'])
                    self.destination.set(str(self.folder))
                elif kind == 'downloaded':
                    self.phase, self.detail, self.percent = '模型已就绪', '', 100
                elif kind == 'cancelled':
                    self.phase, self.detail, self.percent = '已取消，可以再次开始', '', 0
                else:
                    self.phase, self.detail = '拆分失败', value
        except Empty:
            pass
        self.refresh()
        if self.running:
            self.after(70, self.poll)

    def refresh(self):
        spec = MODELS[self.model]
        self.model_keys = tuple(key for key, item in MODELS.items() if item.category == spec.category)
        for box, values, index in (
            (self.format_box, ('跟随输入','WAV','MP3'), self.format_index),
            (self.category_box, CATEGORIES, CATEGORIES.index(spec.category)),
            (self.model_box, [MODELS[k].label for k in self.model_keys], self.model_keys.index(self.model)),
            (self.device_box, tuple(self.devices.values()), tuple(self.devices).index(self.device)),
        ):
            box.configure(values=[self.tr(v) for v in values], state='disabled' if self.running else 'readonly')
            box.current(index)
        if self.model == 'mdx6':
            self.merge_box.grid()
        else:
            self.merge_box.grid_remove()
        stems = DRUM_FIVE if self.model == 'mdx6' and self.merge.get() else spec.stems
        fmt = ('', 'WAV', 'MP3')[self.format_index]
        if not fmt and self.source.get():
            fmt = 'MP3' if Path(self.source.get()).suffix.lower()=='.mp3' else 'WAV'
        self.stem_names.set(' · '.join(self.tr(STEM_LABELS.get(s,s)) for s in stems)
                            + ('  ·  '+fmt if fmt else ''))
        self.dropzone.state(['disabled' if self.running else '!disabled'])
        self.merge_box.state(['disabled' if self.running else '!disabled'])
        asset = ASSETS.get(self.asset_key())
        missing = bool(asset and not (optional_folder(asset['file'])/asset['file']).is_file())
        if missing:
            self.download_button.configure(text=self.tr('下载模型')+f" · {asset['bytes']/1e9:.2f} GB")
            self.download_button.pack(side='left', padx=(8,0))
        else:
            self.download_button.pack_forget()
        self.download_button.state(['disabled' if self.running else '!disabled'])
        self.start_button.state(['!disabled' if self.source.get() and not self.running and not missing else 'disabled'])
        cancelling = self.cancel_event is not None and self.cancel_event.is_set()
        self.cancel_button.state(['!disabled' if (self.source.get() or self.running) and not cancelling else 'disabled'])
        text = self.tr(self.phase)
        if self.running:
            text += f' · {self.percent}%'
        if self.detail:
            text += '\n' + self.detail
        self.status.set(text)
        self.bar.configure(value=self.percent)
        for widget in (self.output, self.open_button):
            widget.grid() if self.folder is not None else widget.grid_remove()
        self.schedule()

    def open_output(self):
        from platform_support import open_directory
        if self.folder and self.folder.is_dir():
            open_directory(self.folder)
