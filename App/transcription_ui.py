"""Audio-to-MIDI transcription and saved QQ scores in the desktop application."""
from datetime import datetime
from pathlib import Path
from queue import Empty, Queue
from threading import Thread
import tkinter as tk
from tkinter import filedialog, ttk

from desktop_style import CycleButton, ScrollPage
from score_launcher import default_score_folder


class PrismPage(ScrollPage):
    formats = (('Cubase + Nuendo', ['cpr', 'npr']), ('Cubase (.cpr)', ['cpr']), ('Nuendo (.npr)', ['npr']),
               ('仅 MIDI 和核对文件', []))

    def __init__(self, parent, tr, preferences, remember):
        super().__init__(parent, 'prism')
        self.tr = tr
        from prism_reference import installed_prism
        self.has_prism = installed_prism() is not None
        self.generate_reference = tk.BooleanVar(self, value=False)
        self.device = preferences.get('inference_device','auto')
        self.device_keys = ('auto','cpu','gpu')
        self.running = False
        self.phase = ''
        self.detail = ''
        self.last_score = None
        self.result = Queue()
        self.audio, self.archive, self.reference, self.output = [tk.StringVar(self) for _ in range(4)]
        self.archive.trace_add('write', self.reference_path_changed)
        self.generate_reference.trace_add('write', self.generation_changed)
        self.conductor, self.placement, self.trim, self.snap = [tk.StringVar(self) for _ in range(4)]
        self.placement.set('0')
        self.trim.set('0')
        self.snap.set('0')
        self.output.set(str(default_score_folder()))
        self.status = tk.StringVar(self)
        body = self.body
        body.columnconfigure(0, weight=1)
        fields = [('歌曲或分轨 WAV', self.audio, 'wav'), ('Prism 原版参照（选填）', self.archive, 'prism_reference'),
                  ('工程速度图（CPR／NPR／MIDI，选填）', self.conductor, 'conductor'),
                  ('同起点节拍参考（选填）', self.reference, 'wav'), ('输出文件夹', self.output, None)]
        field_labels = []
        for i, (name, var, extension) in enumerate(fields):
            row = 2 * i
            label = ttk.Label(body, text=name)
            label.grid(row=row, column=0, columnspan=2, sticky='w', pady=(3, 2))
            field_labels.append(label)
            entry = ttk.Entry(body, textvariable=var,**({"name":"reference_file"} if extension=="prism_reference" else {}))
            entry.grid(row=row+1,column=0,sticky="ew",pady=(0,5),padx=(0,8))
            browse = ttk.Button(body, text='选择…', command=lambda v=var, ext=extension: self.choose(v, ext),
                                **({'name':'choose_reference'} if extension=='prism_reference' else {}))
            browse.grid(row=row+1,column=1,sticky='e',pady=(0,5))
            if extension == 'prism_reference' and not self.has_prism:
                entry.state(['disabled']);browse.state(['disabled'])
        offsets = ttk.Frame(body)
        offsets.grid(row=10, column=0, columnspan=2, sticky='ew', pady=3)
        for i, (title, var) in enumerate((('工程片段起点（秒）',self.placement),
                                         ('源音频偏移（秒）',self.trim),('对齐容差（毫秒）',self.snap))):
            ttk.Label(offsets,text=title).grid(row=i,column=0,sticky='w',padx=(0,8))
            ttk.Entry(offsets,textvariable=var,width=10).grid(row=i,column=1,sticky='w',pady=2)
        ttk.Label(offsets,text='运算设备').grid(row=3,column=0,sticky='w',padx=(0,8))
        self.device_box=CycleButton(offsets,state='readonly',width=10)
        self.device_box.grid(row=3,column=1,sticky='w',pady=2)
        def device_changed(_event):
            self.device=self.device_keys[self.device_box.current()]
            remember('inference_device',self.device)
        self.device_box.bind('<<ChoiceChanged>>',device_changed)
        ttk.Label(body, text='原生核对工程').grid(row=11, column=0, columnspan=2, sticky='w', pady=(4, 2))
        self.format_box = CycleButton(body, state='readonly', values=[name for name, _ in self.formats])
        self.format_box.current(0)
        self.format_box.grid(row=12, column=0, sticky='ew', padx=(0, 8))
        self.reference_box=ttk.Checkbutton(body,style='Lit.TCheckbutton', name='generate_reference',text='同时生成 Prism 原版参照',variable=self.generate_reference)
        self.reference_box.grid(row=13,column=0,columnspan=2,sticky='w',pady=3)
        if not self.has_prism:
            self.reference_box.state(['disabled'])
            hint = ttk.Label(body, text='未检测到 Prism 原版插件', style='Muted.TLabel')
            hint.grid(row=14,column=0,columnspan=2,sticky='w')
            field_labels.append(hint)
        actions = ttk.Frame(body)
        actions.grid(row=15, column=0, columnspan=2, sticky='w', pady=(14, 4))
        self.run_button = ttk.Button(actions, name='transcribe', text='开始扒谱', style='Accent.TButton', command=self.start)
        score_button=ttk.Button(actions,name='open_score',text='打开谱面…',command=self.open_score)
        example_button=ttk.Button(actions,name='ab_example',text='打开 A/B 范例',command=self.open_example)
        buttons=(self.run_button,score_button,example_button)
        for i,button in enumerate(buttons):button.grid(row=0,column=i,sticky='w',padx=(0,6),pady=2)
        status = ttk.Label(body, textvariable=self.status, style='Muted.TLabel')
        status.grid(row=16, column=0, columnspan=2, sticky='w', pady=(6, 4))
        def wrap(width):
            available=max(120,width-54)
            for label in (*field_labels, status):
                label.configure(wraplength=available)
            used=row=col=0
            for button in buttons:
                required=button.winfo_reqwidth()+6
                if col and used+required>available:row+=1;col=used=0
                button.grid_configure(row=row,column=col)
                col+=1;used+=required
        self.on_width = wrap
        self.refresh()

    def reference_path_changed(self, *_args):
        if self.archive.get().strip() and self.generate_reference.get():
            self.generate_reference.set(False)

    def generation_changed(self, *_args):
        if self.generate_reference.get() and self.archive.get().strip():
            self.archive.set('')

    def choose(self, var, extension):
        if extension == 'prism_reference':
            if not self.has_prism:return
            selected=filedialog.askopenfilename(parent=self,filetypes=[('Prism / QQ reference','*.ara *.ARA *.qqref *.QQREF')])
        elif extension == 'conductor':
            selected = filedialog.askopenfilename(parent=self, filetypes=[('CPR / NPR / MIDI','*.cpr *.npr *.mid *.midi')])
        elif extension:
            selected = filedialog.askopenfilename(parent=self, filetypes=[(extension.upper(), f'*.{extension} *.{extension.upper()}')])
        else:
            selected = filedialog.askdirectory(parent=self, title=self.tr('选择输出目录'), initialdir=var.get())
        if selected:
            var.set(selected)

    def accept(self, paths):
        if self.running or len(paths) != 1:
            return False
        path = Path(paths[0]).expanduser().absolute()
        if path.is_file():
            ext = path.suffix.casefold()
            if ext == '.qqscore':
                return self.launch_score(path)
            if ext in ('.cpr','.npr','.mid','.midi'):
                self.conductor.set(str(path))
                return True
            if ext in ('.ara','.qqref') and not self.has_prism:
                self.set_status('未检测到 Prism 原版插件')
                return False
            if ext in ('.wav', '.wave', '.ara', '.qqref'):
                (self.archive if ext in ('.ara','.qqref') else self.audio).set(str(path))
                return True
        self.set_status('请选择 WAV、Prism 归档或 QQ 谱面')
        return False

    def launch_score(self, score):
        try:
            from score_launcher import launch
            launch(score)
        except (OSError, ValueError) as exc:
            self.set_status('无法打开谱面', str(exc))
            return False
        return True

    def open_example(self):
        try:
            from score_launcher import open_ab_example
            open_ab_example(self, english=self.tr('打开谱面…') != '打开谱面…')
        except (OSError,ValueError) as exc:
            self.set_status('无法打开谱面',str(exc))

    def open_score(self):
        initial = self.last_score.parent if self.last_score else Path(self.output.get())
        selection = filedialog.askopenfilename(parent=self, title=self.tr('打开谱面…'),
                                               initialdir=str(initial) if initial.is_dir() else None,
                                               filetypes=[(self.tr('QQ 谱面'), '*.qqscore *.QQSCORE')])
        if selection:
            self.launch_score(Path(selection))

    def start(self):
        if self.running:
            return
        audio, output = self.audio.get().strip(), self.output.get().strip()
        if not audio or not output:
            self.set_status('请选择 WAV 和输出文件夹。')
            return
        source = Path(audio).expanduser()
        parent = Path(output).expanduser()
        if not source.is_file() or source.suffix.casefold() not in ('.wav', '.wave'):
            self.set_status('请选择可读取的 WAV 文件')
            return
        dest = parent / (source.stem + ' - ' + datetime.now().strftime('%Y%m%d-%H%M%S-%f'))
        request = dict(op='transcribe', audio=str(source), destination=str(dest), device=self.device,
                       native_formats=self.formats[self.format_box.current()][1])
        try:
            request['max_shift_ms'] = float(self.snap.get() or 0)
            start, offset = float(self.placement.get() or 0), float(self.trim.get() or 0)
            if self.conductor.get().strip():
                request.update(tempo_source=self.conductor.get().strip(), project_start_seconds=start,
                               source_offset_seconds=offset)
            elif start or offset:
                self.set_status('请先选择工程速度图')
                return
        except ValueError:
            self.set_status('请输入有效的时间数值')
            return
        if self.has_prism and self.archive.get().strip():
            request['prism_reference'] = self.archive.get().strip()
        if self.has_prism and self.generate_reference.get():
            request['generate_prism_reference'] = True
        if self.reference.get().strip():
            request['beat_reference'] = self.reference.get().strip()
        self.running = True
        self.run_button.state(['disabled'])
        self.set_status('正在读取音频和谱面…')

        def work():
            try:
                from transcription import transcribe
                if parent == default_score_folder():
                    parent.mkdir(parents=True, exist_ok=True)
                report = transcribe(request)
                self.result.put((True, str(Path(report['directory']) / 'Review.qqscore'),
                                 report.get('prism_reference_warning', '')))
            except Exception as exc:
                self.result.put((False, str(exc), ''))

        Thread(target=work, daemon=True).start()
        self.after(150, self.poll)

    def poll(self):
        try:
            ok, value, warning = self.result.get_nowait()
        except Empty:
            self.after(150, self.poll)
            return
        self.running = False
        self.run_button.state(['!disabled'])
        if ok:
            self.last_score = Path(value)
            self.set_status('谱面已保存', value + ('\n' + str(warning) if warning else ''))
            if self.winfo_ismapped():
                self.launch_score(self.last_score)
        else:
            self.set_status('扒谱未完成', value)

    def set_status(self, phase, detail=''):
        self.phase, self.detail = phase, detail
        self.refresh()
        self.schedule()

    def refresh(self):
        self.device_box.configure(values=(self.tr('自动'),'CPU','GPU'),state='disabled' if self.running else 'readonly')
        self.device_box.current(self.device_keys.index(self.device))
        current = self.format_box.current()
        self.format_box.configure(values=[self.tr(name) for name, _ in self.formats])
        self.format_box.current(max(0, current))
        self.status.set(self.tr(self.phase) + ('\n' + self.tr(self.detail) if self.detail else ''))
