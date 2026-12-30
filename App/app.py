import argparse, datetime, json, os, queue, sys, threading, traceback
from contextlib import contextmanager
from pathlib import Path
from ace_reader import read_saved
from convert_project import VERSION, build_xml, check_source, prepare_media, sha
from ace_writer import convert_to_ace
from archive_reader import Archive
from product_edition import current as edition

from migration_in import INPUTS, OUTPUTS, outputs
DEFAULT_OUTPUT=Path.home()

def convert(source, parent, log=print, reuse_file=None, intermediate=False, *, compatible=False):
    source=Path(source).resolve();parent=Path(parent).resolve()
    omissions=[]
    d,snapshot,digest=read_saved(source,log,warnings=omissions if compatible else None)
    origin=source.parent/'transfer-map.json'
    if origin.is_file():
        lineage=json.loads(origin.read_text(encoding='utf8'))
        if lineage.get('schema')==2:
            baseline={t['ace_track_uuid']:t for t in lineage['tracks']}
            markers={e['ace_clip_uuid']:e for e in lineage.get('events',[]) if e['source_event'].get('marker_kind')}
            for t in [*d['tracks'],*d.get('markerTracks',[]),*d.get('videoTracks',[])]:
                row=baseline.get(t.get('uuid'))
                if row and t.get('color')==row.get('ace_color','#438bc9'):
                    t['_keep_native_color']=True
                    if 'color' in row:t['_export_color']=row['color']
            for track in d.get('markerTracks',[]):
                for clip in track.get('patterns',[]):
                    link=markers.get(clip['uuid'])
                    if link and link['ace_track_uuid']==track['uuid']:
                        original=link['source_event']
                        if clip.get('color')==link.get('ace_color','#ffc394'):
                            clip['_keep_native_color']=True
                            if 'ace_color' in link:clip['_export_color']=original.get('color')
                        clip['_marker_id']=original.get('marker_id')
                        if original.get('marker_kind')=='point' and clip['clipDur']==link.get('ace_marker_ticks'):
                            clip['_point']=True
            for t in d['tracks']:
                row=baseline.get(t.get('uuid'),{})
                if 'fader_value' in row and abs(row['gain']-t.get('gain',0))<1e-6:
                    t['_source_fader']=row['fader_value']
                    if 'source_gain_db' in row:t['_source_anchor']=row['source_gain_db']
    if compatible:
        from convert_project import adapt_optional_settings
        omissions.extend(adapt_optional_settings(d))
    check_source(d)
    parent.mkdir(parents=True,exist_ok=True)
    stamp=datetime.datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    out=parent/(source.stem+'_'+stamp);out.mkdir()
    reuse=json.loads(Path(reuse_file).read_text(encoding='utf8')) if reuse_file else None
    media,videos=prepare_media(d,source,out,log,reuse,intermediate=intermediate)
    if sha(source)!=digest:raise RuntimeError('转换期间 ACE 文件被重新保存，已停止。请在保存完成后重试。')
    log('正在生成原生可编辑 XML…')
    xml=out/(source.stem+'_ACE直接转换.xml')
    report=build_xml(d,snapshot,media,videos,xml)
    if intermediate:
        from offline_native_writer import make_layout
        report['native_layout']=make_layout(d)
    report['warnings'][:0]=omissions
    for warning in report.get('warnings',[]):
        if not (intermediate and warning.startswith('轨道存档按')):
            log('提示：'+warning)
    report.update(source_project=str(source),source_sha256=digest,source_bpm=d['tempos'][0]['bpm'])
    if intermediate:
        generated=[xml]
        companion=xml.with_suffix('.plugins.json')
        if companion.exists():generated.append(companion)
        generated.extend(Path(e['output']) for collection in (media,videos) for e in collection.values()
                         if Path(e['output']).is_relative_to(out) and e['output']!=e['source'])
        report['_intermediate_files']={str(p):sha(p) for p in generated}
        return report
    from project_colors import FACTORY
    palette_note = ''
    if tuple(report['palette']) != FACTORY:
        from native_document import assemble
        from native_events import Arrangement
        from project_colors import native_palette
        board=out/'配色导入底板.npr'
        data=assemble(board,[],[],max(1200.,report['duration_seconds']),report['source_bpm'],report['palette'])
        with board.open('xb') as f:
            f.write(data)
        with Arrangement(board) as saved:
            if list(native_palette(saved))!=report['palette']:
                raise ValueError('XML 配色底板回读不一致。')
        report['palette_project']=str(board)
        palette_note='在 Nuendo 中按 ACE 配色显示时，先打开配色导入底板.npr，再导入此 XML。底板包含色盘，时间线在 XML 中。\n'
    (out/'转换结果.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    (out/'导入说明.txt').write_text(
        f'QQ Daddy {VERSION} · Steinberg 轨道存档\n\n'
        f'导入文件 {xml.name}\n\n'
        '在 Cubase 或 Nuendo 中选择「文件 → 导入 → 轨道存档」。选择所需轨道并使用绝对位置。\n'
        f'{palette_note}\n'
        '在 Studio One 中选择「文件 → 打开」，然后选择此 XML。\n'
        '在 Fender Studio Pro 中，将此 XML 拖入「Import Files」模板的文件区。\n'
        '这两款软件均支持导入 Cubase 轨道存档。淡化、标记颜色和 VST3 插件状态的还原效果仍待实机验证。\n\n'
        f'工程设置：48 kHz、24 fps、{d["tempos"][0]["bpm"]:g} BPM、4/4。\n'
        'XML 直接引用 ACE 的原始 WAV 和视频，请保留素材路径。需要转码的媒体位于输出目录。\n'
        '导入时选择引用现有媒体，避免再次复制音频。\n\n'
        f'音频轨 {report["audio_tracks"]}；片段 {report["audio_events"]}；禁用片段 {report["muted_events"]}；'
        f'可编辑淡化 {report["native_fades"]}；视频轨 {report["video_tracks"]}；标记 {(report["range_markers"]+report.get("point_markers",0))}；VST3 插入 {report["vst3_inserts"]}。\n\n'+'\n'.join(report.get('warnings',[])),encoding='utf8')
    log(('轨道数据已生成：' if intermediate else '转换完成：')+str(xml))
    return report

TARGETS = {'Nuendo 工程 (.npr)': 'npr', 'Cubase 工程 (.cpr)': 'cpr', 'Steinberg 轨道存档 (.xml)': 'xml', 'ACE Studio 工程 (.acep)': 'acep'}

TARGETS.update({'Ableton Live (.als) · 实验模板':'als','Studio One / Fender Studio Pro (.song) · MIDI + WAV':'song','DAWproject (.dawproject)':'dawproject','Logic Pro (.logicx)':'logicx',
                'Pro Tools 12.5 / AAF (.aaf)':'aaf','Pro Tools 原生工程 (.ptx) · 试用':'ptx','FL Studio 20.8.4 (.flp)':'flp','REAPER (.rpp)':'rpp','MIDI (.mid)':'mid','LMMS (.mmp)':'mmp','LMMS (.mmpz)':'mmpz'})

def song_status(result,lang):
    prefix=('Partial' if lang=='en' else '部分完成') if result.get('partial') else ('Done' if lang=='en' else '完成')
    tail='WAV '+str(result['audio_events']) if result.get('audio_events') else ('notes only' if lang=='en' else '仅音符')
    return f"{prefix} · SONG · MIDI {result['midi_notes']} · {tail}"


@contextmanager
def conversion_slot():
    if os.name != 'nt':
        import fcntl
        from platform_support import user_data
        folder=user_data()
        folder.mkdir(parents=True,exist_ok=True)
        with (folder/'conversion.lock').open('a+b') as lock:
            try:
                fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise RuntimeError('另一个工程正在转换，请等它完成后再开始。') from exc
            yield
        return
    import ctypes
    from ctypes import wintypes as W
    api=ctypes.WinDLL('kernel32', use_last_error=True)
    api.CreateMutexW.argtypes=[W.LPVOID,W.BOOL,W.LPCWSTR]
    api.CreateMutexW.restype=W.HANDLE
    api.WaitForSingleObject.argtypes=[W.HANDLE,W.DWORD]
    api.WaitForSingleObject.restype=W.DWORD
    api.ReleaseMutex.argtypes=[W.HANDLE]
    api.CloseHandle.argtypes=[W.HANDLE]
    handle=api.CreateMutexW(None,False,r'Local\ACE-DAW-Transfer-Conversion')
    if not handle:raise ctypes.WinError(ctypes.get_last_error())
    try:
        state=api.WaitForSingleObject(handle,0)
        if state==258:raise RuntimeError('另一个工程正在转换，请等它完成后再开始。')
        if state not in (0,128):raise ctypes.WinError(ctypes.get_last_error())
        try:yield
        finally:api.ReleaseMutex(handle)
    finally:api.CloseHandle(handle)


@conversion_slot()
def transfer(source, parent, target, log=print, bake_fades=False, static_only=True, reuse_file=None,load_plugins=True,
             song_template=None,song_template_sha256=None,song_source_sha256=None,als_template=None,als_template_sha256=None,als_source_sha256=None,logic_stacks=None,logic_review=None):
    if logic_review is not None and (Path(source).suffix.lower()!='.logicx' or target not in ('cpr','npr')):
        raise ValueError('logic_review requires Logic to CPR/NPR')
    if logic_stacks is not None and (Path(source).suffix.lower()!='.logicx' or target not in ('cpr','npr')):
        raise ValueError('logic_stacks requires Logic to CPR/NPR')
    if target=='als':
        if bake_fades or reuse_file or song_template:raise ValueError('Only ALS template supported')
        from live_export import transfer as save_als
        return save_als(source,parent,als_template,log,als_template_sha256,als_source_sha256)
    if any(x is not None for x in (als_template,als_template_sha256,als_source_sha256)):raise ValueError('ALS template requires format als')
    if target=='song':
        if bake_fades or reuse_file:
            raise ValueError('Remove non-SONG bake and reuse options.')
        from studio_transfer import transfer as save_song
        return save_song(source,parent,song_template,log,song_template_sha256,song_source_sha256)
    if any(x is not None for x in (song_template,song_template_sha256,song_source_sha256)):
        raise ValueError('song_template is only valid for SONG output')
    from native_projects import PROJECT_TYPES, read_native, write_native
    ext = Path(source).suffix.lower()
    import migration
    if migration.needs_general(Path(source),target):
        return migration.transfer(source,parent,target,log,bake_fades=bake_fades,logic_stacks=logic_stacks,logic_review=logic_review)
    if target == 'acep':
        if ext in PROJECT_TYPES:
            return read_native(source, parent, log, bake_fades, static_only,load_plugins=load_plugins)
        if ext == '.xml':
            return convert_to_ace(source, parent, log, bake_fades, static_only,load_plugins=load_plugins)
    elif ext == '.acep' and target in ('xml', 'npr', 'cpr'):
        report = convert(source, parent, log, reuse_file, intermediate=target != 'xml', compatible=static_only)
        return report if target == 'xml' else write_native(report, '.' + target, log)
    raise ValueError(f'不支持的转换方向：{ext} → .{target}')

def inspect_source(source, bake_fades=False, static_only=True):
    if Path(source).suffix.lower() in ('.npr', '.cpr'):
        from native_projects import inspect_native
        return inspect_native(source,bake_fades,static_only)
    if Path(source).suffix.lower() == '.xml':return Archive(source,bake_fades,static_only).report()
    from migration import inspect
    return inspect(source)

def gui(initial_files=()):
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox
    from tkinterdnd2 import COPY, DND_FILES, REFUSE_DROP, TkinterDnD
    import gui_preferences
    from desktop_style import CycleButton, ScrollPage, interface_font, set_style
    from offline_native_writer import available_native_format
    from native_projects import NativeWriteError
    from score_launcher import launch as launch_editor
    if sys.platform=='win32':
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('QingAudio.QQAIDaddy' if edition.has_stems else 'QingAudio.QQDaddyLite')
    from ui_language import EN,display
    preferences=gui_preferences.load()
    lang=preferences.get('language','zh')
    def tr(text):return display(str(text),lang)
    def dialog(method,title,message):getattr(messagebox,method)(tr(title),tr(message))
    root=TkinterDnD.Tk();root.title(edition.name+' '+VERSION);screen_w,screen_h=root.winfo_screenwidth(),root.winfo_screenheight()
    if sys.platform=='win32':
        from ctypes import wintypes
        area=wintypes.RECT()
        if ctypes.windll.user32.SystemParametersInfoW(48,0,ctypes.byref(area),0):
            screen_w,screen_h=area.right-area.left,area.bottom-area.top
    maxw,maxh=max(320,screen_w-16),max(220,screen_h-42)
    stored,maximized=preferences.get('main_window','900x750:0').split(':')
    w,h=map(int,stored.split('x'))
    root.minsize(min(maxw,580),min(maxh,360))
    normal_size=[min(maxw,max(580,w)),min(maxh,max(360,h))]
    root.geometry(f'{normal_size[0]}x{normal_size[1]}')
    if maximized=='1' and sys.platform=='win32':root.state('zoomed')
    def track_size(event):
        if event.widget is root and root.state()=='normal' and event.width>=min(580,maxw):
            normal_size[:]=[event.width,event.height]
    root.bind('<Configure>',track_size,add='+')
    if sys.platform=='win32':
        root.iconbitmap(str(Path(__file__).parent/'assets'/'qq-ai-daddy.ico'))
    else:
        root.iconphoto(True,tk.PhotoImage(file=str(Path(__file__).parent/'assets'/'qq-ai-daddy.png')))
    ui_font=interface_font(root)
    appearance=tk.StringVar(root,value=preferences.get('appearance','dark'))
    palette=set_style(root,ui_font,appearance.get())
    header=ttk.Frame(root,padding=(18,12,18,5))
    header.pack(fill='x')
    header.columnconfigure(1,weight=1)
    back=ttk.Button(header,name='back',text='返回主页',style='Toolbar.TButton',width=-4,
                    command=lambda:show_page('home'))
    back.grid(row=0,column=0,sticky='w',padx=(0,10))
    title=tk.StringVar(root)
    heading=ttk.Label(header,textvariable=title,style='Heading.TLabel')
    heading.grid(row=0,column=1,sticky='w')
    deck=ttk.Frame(root)
    deck.pack(fill='both',expand=True)
    home=ttk.Frame(deck,name='home')
    home.columnconfigure(0,weight=1)
    home.rowconfigure(0,weight=1)
    home.rowconfigure(2,weight=1)
    home_actions=ttk.Frame(home,name='modules')
    home_actions.grid(row=1,column=0,sticky='ew',padx=22)
    labels={'home':edition.name,'transfer':'迁徙工程','prism':'音频转MIDI','drums':'拆分分轨'}
    module_buttons={}
    for key in (('prism','transfer','drums') if edition.has_stems else ('prism','transfer')):
        button=ttk.Button(home_actions,name=key,text=labels[key],style='Module.TButton',
                          command=lambda k=key:show_page(k))
        button.pack(fill='x',pady=4)
        module_buttons[key]=button
    def fit_home(event):
        home_actions.grid_configure(padx=max(22,(event.width-560)//2))
        style='Compact.Module.TButton' if event.height<340 else 'Module.TButton'
        for button in module_buttons.values():
            if button.cget('style')!=style:button.configure(style=style)
    home.bind('<Configure>',fit_home)
    transfer_page=ScrollPage(deck,'transfer')
    pages=dict(home=home,transfer=transfer_page)
    drums_page=None
    if edition.has_stems:
        from drum_ui import DrumPage
        drums_page=DrumPage(deck,tr,preferences,lambda key,value:remember(key,value))
        pages['drums']=drums_page
    page='home'
    frame=transfer_page.body
    frame.columnconfigure(0,weight=1)
    source=tk.StringVar();output=tk.StringVar(value=str(DEFAULT_OUTPUT));status=tk.StringVar(value='就绪 · 读取已保存的工程')
    status_message='就绪 · 读取已保存的工程'
    def set_status(message):
        nonlocal status_message
        status_message=message
        status.set(tr(message))
    target_labels={code:label for label,code in TARGETS.items()}
    target_labels['inspect']='读取原生工程（只读）'
    formats=tuple(TARGETS.values())
    labels_to_codes=dict(TARGETS)
    labels_to_codes.update({EN.get(label,label):code for label,code in TARGETS.items()})
    labels_to_codes.update({target_labels['inspect']:'inspect',EN[target_labels['inspect']]:'inspect'})
    def format_code():return labels_to_codes[target.get()]
    target=tk.StringVar(value=tr(target_labels[preferences.get('output_format','xml')]))
    def remember(name,value):
        preferences[name]=value
        try:gui_preferences.save(name,value)
        except OSError as exc:set_status('本次选择已生效，偏好保存失败：'+str(exc))
    targetbar=ttk.Frame(frame);targetbar.grid(row=2,column=0,columnspan=2,sticky='ew',pady=(0,16));targetbar.columnconfigure(1,weight=1)
    input_types={'auto':'自动识别', '.acep':'ACE Studio 工程 (.acep)', '.cpr':'Cubase 工程 (.cpr)',
                 '.npr':'Nuendo 工程 (.npr)', '.xml':'Steinberg 轨道存档 (.xml)',
                 '.song':'Studio One / Fender Studio Pro (.song)', '.bwproject':'Bitwig Studio (.bwproject)',
                 'session':'Fender Studio 会话文件', 'folder':'工程文件夹（只读检查）'}
    input_types.update({ext:f'{name} ({ext})' for ext,name in INPUTS.items() if ext not in input_types})
    selected_input='auto'
    ttk.Label(targetbar,text='输入格式').grid(row=0,column=0,padx=(0,12),pady=(0,6))
    input_choice=ttk.Combobox(targetbar,name='input_format',state='readonly')
    input_choice.grid(row=0,column=1,sticky='ew',pady=(0,6))
    ttk.Label(targetbar,text='输出格式').grid(row=1,column=0,padx=(0,12))
    choice=ttk.Combobox(targetbar,name='output_format',textvariable=target,
                        values=[tr(label) for label in TARGETS],state='readonly')
    choice.grid(row=1,column=1,sticky='ew')
    choice.bind('<<ComboboxSelected>>',lambda _:remember('output_format',format_code()) if format_code() in TARGETS.values() else None)
    ttk.Label(frame,text='源工程或轨道存档（可直接拖入窗口）').grid(row=3,column=0,columnspan=2,sticky='w',pady=(0,6))
    e1=ttk.Entry(frame,textvariable=source);e1.grid(row=4,column=0,sticky='ew',padx=(0,10))
    state={'running':False,'folder':None,'source':None}

    def select_source(paths):
        if state['running']:
            return False
        if len(paths) != 1:
            set_status('请一次选择一个工程文件')
            return False
        project = Path(paths[0]).absolute()
        if not (project.is_file() or project.is_dir()):
            set_status('请选择支持的工程文件或轨道存档。')
            return False
        source.set(str(project))
        state['source']=project
        output.set(str(project.parent))
        state.pop('read_report',None)
        report_button.grid_remove()
        kind='folder' if project.is_dir() and project.suffix.lower()!='.logicx' else project.suffix.lower()
        update_input(kind if kind in input_types else 'session' if kind in session_extensions else 'auto')
        update_outputs(kind, project)
        set_status('点击「检查源工程」查看轨道和音符。' if formats==('inspect',) else '已选择工程 · 可开始转换')
        return True

    def apply_typed_source(event=None):
        text=source.get().strip().strip('"')
        if text and Path(text).absolute()!=state['source']:
            return select_source([text])
        return bool(text)
    e1.bind('<FocusOut>',apply_typed_source)
    e1.bind('<Return>',apply_typed_source)

    session_extensions=('.session','.fendersession','.fenderstudio')
    def update_input(code):
        nonlocal selected_input
        selected_input=code
        input_choice.set(tr(input_types[code]))
        b1.configure(text=tr('选择工程文件夹…' if code in ('folder','.logicx') else '选择工程文件…'))

    def update_outputs(code,project=None):
        nonlocal formats
        if code=='auto':
            formats=tuple(TARGETS.values()) if project is None else ('inspect',)
        elif code in INPUTS:
            preferred_code='acep' if code in ('.cpr','.npr','.xml') else 'cpr'
            if code=='.acep':preferred_code=(available_native_format(project) if project else None) or 'xml'
            formats=tuple(dict.fromkeys([preferred_code,*outputs(code)]))
            if code in ('.song','.bwproject'):formats+=('inspect',)
        else:formats=('inspect',)
        choice.configure(values=[tr(target_labels[c]) for c in formats])
        preferred=preferences.get('output_format')
        target.set(tr(target_labels[preferred if preferred in formats else formats[0]]))
        go.configure(state='disabled' if format_code()=='inspect' else 'normal')

    def input_selected(event):
        code=tuple(input_types)[input_choice.current()]
        project=state['source']
        if code!=selected_input and code!='auto':
            project=state['source']=None
            source.set('')
            state.pop('read_report',None)
            report_button.grid_remove()
            clear_log()
            set_status('请选择支持的工程文件或轨道存档。')
        update_input(code)
        actual='folder' if project and project.is_dir() and project.suffix.lower()!='.logicx' else project.suffix.lower() if project else code
        update_outputs(actual,project)

    def browse_source():
        if selected_input in ('folder','.logicx'):
            path=filedialog.askdirectory(parent=root,title=tr('选择工程文件夹…'))
        else:
            patterns=' '.join('*'+ext for ext in input_types if ext.startswith('.'))
            sessions=' '.join('*'+ext for ext in session_extensions)
            if selected_input=='auto':
                filters=[(tr('工程与轨道存档'),patterns+' '+sessions)]
            else:
                pattern=sessions if selected_input=='session' else '*'+selected_input
                filters=[(tr(input_types[selected_input]),pattern)]
            filters.append((tr('所有文件'),'*.*'))
            path=filedialog.askopenfilename(parent=root,title=tr('选择工程文件…'),filetypes=filters)
        if path:
            select_source([path])

    b1=ttk.Button(frame,command=browse_source)
    b1.grid(row=4,column=1,sticky='ew')
    input_choice.bind('<<ComboboxSelected>>',input_selected)
    ttk.Label(frame,text='输出位置').grid(row=5,column=0,columnspan=2,sticky='w',pady=(17,6))
    e2=ttk.Entry(frame,textvariable=output);e2.grid(row=6,column=0,sticky='ew',padx=(0,10))
    def browse_output():
        current=Path(output.get())
        p=filedialog.askdirectory(title=tr('选择输出目录'),initialdir=str(current if current.is_dir() else DEFAULT_OUTPUT.parent))
        if p:output.set(p)
    b2=ttk.Button(frame,text='选择目录…',command=browse_output);b2.grid(row=6,column=1,sticky='ew')
    help_text=tk.StringVar()
    render_fades=tk.BooleanVar(value=False)
    fade_option=ttk.Checkbutton(targetbar,name='dawproject_fades',style='Lit.TCheckbutton',
                                text='将淡化写入音频',variable=render_fades)
    fade_option.grid(row=3,column=0,columnspan=2,sticky='w',pady=(5,0))
    def describe_format(*_):
        fmt=format_code()
        ace_exchange=fmt=='dawproject' and selected_input=='.acep'
        if ace_exchange:fade_option.grid()
        else:fade_option.grid_remove()
        note={
            'inspect':'直接读取已保存的原生工程。本版可检查内容，暂不提供跨格式输出。',
            'npr':'NPR 可直接在 Nuendo 打开，含配乐轨道和剪辑。',
            'cpr':'CPR 可直接在 Cubase 打开，含配乐轨道和剪辑。',
            'xml':'Studio One 用「文件 → 打开」读取此 XML。Fender Studio Pro 可在「Import Files」模板中导入。两者对淡化、标记颜色和 VST3 状态的还原仍待验证。',
            'acep':'ACEP 可直接在 ACE Studio 打开。原始 WAV 和视频保留在现有位置。'
        }.get(fmt,'')
        if fmt!='inspect' and (selected_input not in ('.acep','.cpr','.npr','.xml','auto') or
             fmt not in ('xml','cpr','npr','acep') or (selected_input in ('.cpr','.npr','.xml') and fmt!='acep')):
            note={'mid':'仅迁徙 MIDI 音符，音频不会写入。','mmp':'仅迁徙 MIDI 音符，音频不会写入。',
                  'mmpz':'仅迁徙 MIDI 音符，音频不会写入。','xml':'仅导出 WAV 片段。需要保留 MIDI 时，请选 CPR 或 NPR。'}.get(fmt,
                  '试用迁徙 · 尽量保留音符与 WAV 片段。请查看转换报告并在目标软件打开核对。')
        if fmt=='als':note='实验 ALS · 请选 Live 保存的 4/4 固定速度模板。每轨一个未循环占位，音频关闭 Warp。需在 Live 打开复核。'
        if fmt=='song':note='原生 SONG · 选择宿主保存的模板。按顺序匹配。每条乐器轨需独立片段，每条音频轨需一个独立 WAV 占位。'
        elif fmt=='aaf':note='仅迁徙音频。先打开 Project.aaf，奇数轨左、偶数轨右。Editable.aaf 用于测试可编辑参数。'
        elif fmt=='ptx':note='原生 PTX 试用 · 仅音频。请连同 Audio Files 一起交付。Pro Tools 12.5 尚待实机验证，可另存 AAF 备用。'
        elif selected_input=='.ptx':note='PTX 12 → ACE · 保留 Audio Files。可编辑淡化、推子和片段增益，音量变化写入音频。' if fmt=='acep' else 'PTX 12 · 保留 Audio Files。淡化、音量和可识别的声像写入新音频，AAX 插件跳过。'
        elif selected_input=='.aaf':note='请使用从 Pro Tools 导出的音频 AAF。支持内嵌 WAV、PCM 及同目录 WAV，PTX 12 请直接选择工程。'
        if ace_exchange:
            note='适用于 Studio One 等未读出淡化的情况。音频块仍可移动，原淡化手柄不可编辑。' if render_fades.get() else '保留片段淡化时长。若接收软件忽略淡化，请勾选下方选项后重新转换。'
        if selected_input=='.song' and fmt in ('cpr','npr','rpp','dawproject'):
            note='SONG 可转音符和工程目录内的简单 WAV 片段，保留淡化时长。请保留原始媒体并检查跳过项。'
        note=tr(note)
        if fmt in ('cpr','npr') and selected_input=='.acep':
            note+=tr(' 新建工程内含色盘；写回已有来源时按其色盘取色。')
        help_text.set(note)
        if not state['running'] and state.get('go') is not None:
            state['go'].configure(state='disabled' if fmt=='inspect' else 'normal')
    target.trace_add('write',describe_format)
    render_fades.trace_add('write',describe_format)
    describe_format()
    ttk.Label(targetbar,textvariable=help_text,style='Muted.TLabel',wraplength=660,justify='left').grid(row=2,column=0,columnspan=2,sticky='w',pady=(5,0))
    ttk.Label(frame,text='新文件写入独立目录，原工程保持不变。通用迁徙不还原音源、效果器、自动化与路由。',style='Muted.TLabel').grid(row=7,column=0,columnspan=2,sticky='w',pady=(14,10))
    row=ttk.Frame(frame);row.grid(row=11,column=0,columnspan=2,sticky='ew');row.columnconfigure(2,weight=1)
    q=queue.Queue()
    def start():
        if state['running']:return
        if not source.get().strip():
            dialog('showerror','请选择文件','请选择支持的工程文件或轨道存档。')
            return
        if not apply_typed_source():return
        src=source.get();dst=output.get();fmt=format_code()
        if fmt=='inspect':return inspect()
        if fmt not in outputs(Path(src).suffix.lower()):
            dialog('showerror','方向不匹配','请重新选择输入和输出格式。');return
        template=live_template=None
        if fmt=='als':
            live_template=filedialog.askopenfilename(parent=root,title=tr('选择 Live 保存的 ALS 模板'),filetypes=[('Ableton Live','*.als')])
            if not live_template:return
        if fmt=='song':
            template=filedialog.askopenfilename(parent=root,title=tr('选择宿主保存的 SONG 模板'),filetypes=[('Studio One / Fender Studio Pro','*.song')])
            if not template:return
        state['running']=True
        bake=fmt=='dawproject' and Path(src).suffix.lower()=='.acep' and render_fades.get()
        for w in [e1,e2,b1,b2,go,choice,input_choice,check_button,fade_option]:w.configure(state='disabled')
        set_status('正在转换…');clear_log()
        def worker():
            try:
                logger=lambda s:q.put(('log',s))
                q.put(('done',transfer(src,dst,fmt,logger,static_only=True,bake_fades=bake,als_template=live_template,song_template=template)))
            except NativeWriteError as e:q.put(('xml_fallback',(e.xml,str(e))))
            except Exception as e:q.put(('error',str(e)))
        threading.Thread(target=worker,daemon=True).start()
        root.after(100,poll)
    go=ttk.Button(row,text='开始转换',style='Accent.TButton',command=start);go.grid(row=0,column=0,sticky='w')
    state['go']=go
    def inspect():
        if not apply_typed_source() or state['running']:
            return
        if Path(source.get()).suffix.lower() in INPUTS and Path(source.get()).suffix.lower() not in ('.xml','.cpr','.npr') and format_code()!='inspect':
            path=source.get()
            state['running']=True
            for w in [e1,e2,b1,b2,go,choice,input_choice,check_button,fade_option]:w.configure(state='disabled')
            clear_log();set_status('正在读取原生工程…')
            def read_timeline():
                try:q.put(('timeline',inspect_source(path)))
                except Exception as exc:q.put(('error',str(exc)))
            threading.Thread(target=read_timeline,daemon=True).start()
            root.after(100,poll)
            return
        if format_code()=='inspect':
            from native_probe import probe
            path=Path(source.get())
            state['running']=True
            clear_log()
            set_status('正在读取原生工程…')
            for widget in (e1,b1,choice,input_choice,go,check_button):
                widget.configure(state='disabled')
            def read_session():
                try:
                    idx,report=probe(path,VERSION)
                    tracks=[r.values.get('name') or r.id for r in idx.rows.values() if r.kind=='track'] if idx else []
                    q.put(('inspection',(report,tracks,idx.gaps if idx else [])))
                except Exception as exc:
                    q.put(('inspection_error',str(exc)))
            threading.Thread(target=read_session,daemon=True).start()
            root.after(100,poll)
            return
        if Path(source.get()).suffix.lower() not in ('.xml','.cpr','.npr'):dialog('showinfo','检查源工程','请选择 .cpr、.npr 或轨道存档 .xml。');return
        try:
            report=inspect_source(source.get(),static_only=True)
            clear_log();append_log(f'音轨 {report["audio_tracks"]} · 音频块 {report["audio_events"]} · 视频 {report["video_events"]} · 标记 {(report["range_markers"]+report.get("point_markers",0))}\n\n')
            append_log('\n'.join(report['errors']+report['warnings']) or '检查通过，可以开始转换。')
            set_status('检查通过' if report['ready'] else '存在不支持内容')
        except Exception as e:dialog('showerror','检查未完成',str(e))
    check_button=ttk.Button(row,text='检查源工程',command=inspect);check_button.grid(row=0,column=1,padx=(8,0))
    ttk.Label(row,textvariable=status,style='Muted.TLabel',wraplength=480).grid(row=1,column=0,columnspan=3,sticky='w',pady=(5,0))
    def open_output():
        if state['folder']:
            from platform_support import open_directory
            open_directory(state['folder'])
    def save_read_report():
        report=state.get('read_report')
        if not report:
            return
        filename=filedialog.asksaveasfilename(parent=root,title=tr('保存读取报告…'),defaultextension='.json',
            initialfile='QQ Daddy - Native Read.json',filetypes=[('JSON','*.json')])
        if filename:
            try:
                dest=Path(filename)
                if dest.suffix.lower()!='.json' or dest.resolve()==Path(source.get()).resolve():
                    dialog('showerror','检查未完成','请选择新的 JSON 文件保存报告。')
                    return
                with dest.open('x',encoding='utf8') as output_file:
                    json.dump(report,output_file,ensure_ascii=False,indent=2)
            except FileExistsError:
                dialog('showerror','检查未完成','请选择新的 JSON 文件保存报告。')
            except OSError as exc:
                dialog('showerror','检查未完成',str(exc))
    report_button=ttk.Button(row,text='保存读取报告…',command=save_read_report)
    ob=ttk.Button(row,text='打开结果目录',command=open_output,state='disabled');ob.grid(row=0,column=3)
    logbox=tk.Text(frame,height=3,width=20,relief='flat',font=(ui_font,9),padx=12,pady=10,wrap='word')
    logbox.grid(row=12,column=0,columnspan=2,sticky='nsew',pady=(18,0));frame.rowconfigure(12,weight=1)
    log_lines=[]
    def clear_log():
        log_lines.clear()
        logbox.delete('1.0','end')
    def append_log(message):
        log_lines.append(message)
        logbox.insert('end',tr(message))
    localized=[]
    def register(parent):
        for child in parent.winfo_children():
            if isinstance(child,(ttk.Label,ttk.Button,ttk.Checkbutton)):
                original=str(child.cget('text'))
                if original in EN:localized.append((child,original))
            register(child)
    def show_transfer_help():
        if 'transfer_help' in root.children:
            root.children['transfer_help'].lift()
            return
        popup = tk.Toplevel(root, name='transfer_help', background=palette['background'])
        popup.withdraw()
        popup.title(tr('工程迁移说明'))
        popup.transient(root)
        popup.resizable(False, False)
        body = ttk.Frame(popup, padding=(20, 16))
        body.pack(fill='both', expand=True)
        text_width = max(220, min(455, root.winfo_width()-80, screen_w-72))
        for message in ('将已保存的工程拖入窗口，选择输出格式。Logic 请拖入整个 .logicx 文件夹。试用方向请先检查音符、片段与媒体。',
                        '把 ACE 工程转给 Studio One 或 Fender Studio Pro 时，输出格式选「Steinberg 轨道存档 (.xml)」。两款软件都支持导入这种 XML。',
                        '也可以把源工程路径和目标格式交给 Agent。Agent 能在后台迁移工程或读写已保存的工程参数，无需打开此窗口。'):
            ttk.Label(body, text=tr(message), wraplength=text_width, justify='left').pack(anchor='w', pady=(0, 12))
        from midi_connection_ui import open_connections
        ttk.Button(body,text='Live MIDI…' if lang=='en' else '实时 MIDI 连接…',
                   command=lambda:open_connections(popup,lang)).pack(anchor='w',pady=(0,10))
        actions = ttk.Frame(body)
        actions.pack(fill='x', pady=(3, 0))
        hide = tk.BooleanVar(popup, value=preferences.get('hide_transfer_help', False))
        ttk.Checkbutton(actions, style='Lit.TCheckbutton', name='hide', text=tr('下次不再显示'), variable=hide,
                        command=lambda: remember('hide_transfer_help', hide.get())).pack(side='left')
        dismiss = ttk.Button(actions, name='dismiss', text=tr('知道了'), command=popup.destroy)
        dismiss.pack(side='right')
        popup.bind('<Escape>', lambda _: popup.destroy())
        popup.bind('<Return>', lambda _: popup.destroy())
        def activate(event):
            if event.widget is popup:
                popup.grab_set()
                dismiss.focus_set()
        popup.bind('<Map>', activate)
        root.tk.call('tk::PlaceWindow', str(popup), 'widget', str(root))

    register(deck)
    register(header)
    language=tk.StringVar(value='English' if lang=='en' else '中文')
    header_actions=ttk.Frame(header)
    header_actions.grid(row=0,column=2,sticky='e')
    theme_button=ttk.Button(header_actions,name='appearance',style='Toolbar.TButton',width=8,
                            command=lambda:change_appearance('light' if appearance.get()=='dark' else 'dark'))
    theme_button.grid(row=0,column=0,padx=(0,5))
    help_button=ttk.Button(header_actions,name='help',text='?',width=2,style='Toolbar.TButton',command=show_transfer_help)
    help_button.grid(row=0,column=1,padx=(0,5))
    picker=CycleButton(header_actions,name='language',values=('中文','English'),textvariable=language,
                        state='readonly',style='Toolbar.TButton',width=8)
    picker.grid(row=0,column=2)
    def layout_header(event=None):
        if event is not None and event.widget is not root:return
        buttons=back.winfo_reqwidth()+10 if page!='home' else 0
        compact=root.winfo_width()<42+buttons+heading.winfo_reqwidth()+header_actions.winfo_reqwidth()
        heading.grid_configure(row=1 if compact else 0,column=0 if compact else 1,
                               columnspan=3 if compact else 1,pady=(3,0) if compact else 0)
    root.bind('<Configure>',layout_header,add='+')
    def refresh_header():
        title.set(tr(labels[page]))
        theme_button.configure(text=tr('深色' if appearance.get()=='dark' else '浅色'))
        root.after_idle(layout_header)
    def change_appearance(value,save=True):
        nonlocal palette
        appearance.set(value)
        palette=set_style(root,ui_font,value)
        for name,view in pages.items():
            if name!='home':view.canvas.configure(background=palette['background'])
        # Tk caches each popup after its first use; option_add covers newly created lists.
        combos=[input_choice,choice]
        if drums_page:combos.extend((drums_page.category_box,drums_page.model_box))
        for combo in combos:
            popup_list = f'{combo}.popdown.f.l'
            if root.tk.call('winfo', 'exists', popup_list):
                root.tk.call(popup_list, 'configure', '-background', palette['surface'],
                             '-foreground', palette['foreground'], '-selectbackground', palette['accent'],
                             '-selectforeground', palette['ink'])
        logbox.configure(background=palette['surface'],foreground=palette['foreground'],
                         insertbackground=palette['foreground'],selectbackground=palette['accent'],
                         selectforeground=palette['ink'])
        refresh_header()
        if save:remember('appearance',value)
    def open_audio_editor(source=None):
        try:
            child = launch_editor(source,language=lang,theme=appearance.get(),home_waiting=True)
        except (OSError,ValueError) as error:
            dialog('showerror','无法打开谱面',str(error))
            return False
        root.withdraw()
        def return_to_home():
            if child.poll() is None:
                root.after(250,return_to_home)
            else:
                show_page('home')
                root.deiconify()
                root.lift()
        root.after(250,return_to_home)
        return True
    def show_page(name):
        nonlocal page
        if name=='prism':
            return open_audio_editor()
        pages[page].pack_forget()
        page=name
        pages[page].pack(fill='both',expand=True)
        if name=='drums' and not pages[name].running:
            pages[name].device = preferences.get('inference_device','auto')
            pages[name].refresh()
        if name=='home':
            back.grid_remove()
        else:
            back.grid()
            pages[name].schedule()
        if name in ('home','transfer'):help_button.grid()
        else:help_button.grid_remove()
        refresh_header()
    def accept_paths(paths, destination=None):
        selected=destination or page
        if selected=='home' and len(paths)==1:
            suffix=Path(paths[0]).suffix.casefold()
            if Path(paths[0]).is_dir() or (suffix in INPUTS and suffix not in ('.wav','.wave','.mp3')) or suffix in session_extensions:selected='transfer'
            elif suffix=='.qqscore':selected='prism'
            elif suffix in ('.wav','.wave','.mp3') and drums_page:selected='drums'
            elif not edition.has_stems and suffix in ('.wav','.wave','.aif','.aiff','.mp3','.flac'):selected='prism'
        if selected=='prism':
            return len(paths)==1 and open_audio_editor(paths[0])
        handlers=dict(transfer=select_source)
        if drums_page:handlers['drums']=drums_page.accept
        if selected not in handlers:return False
        if selected!=page:show_page(selected)
        return handlers[selected](paths)
    def register_drop(widget, destination=None):
        widget.drop_target_register(DND_FILES)
        def enter(event):
            selected=destination or page
            busy={'transfer':state['running'],'drums':bool(drums_page and drums_page.running)}
            return REFUSE_DROP if busy.get(selected) else COPY
        def drop(event):
            paths=root.tk.splitlist(event.data)
            return COPY if accept_paths(paths,destination) else REFUSE_DROP
        widget.dnd_bind('<<DropEnter>>',enter)
        widget.dnd_bind('<<Drop>>',drop)
    register_drop(root)
    for name,widget in module_buttons.items():
        register_drop(widget,name)
    # Offer text actions inline while a text field is active. Keyboard shortcuts remain native.
    text_actions=ttk.Frame(header_actions)
    editing_field=None
    def edit_text(action):
        if not editing_field or not editing_field.winfo_exists():return
        if action=='all':
            if isinstance(editing_field,tk.Text):editing_field.tag_add('sel','1.0','end-1c')
            else:editing_field.selection_range(0,'end')
        else:editing_field.event_generate(action)
        editing_field.focus_set()
    edit_buttons=[]
    for idx,(label,action) in enumerate((('复制','<<Copy>>'),('粘贴','<<Paste>>'),('全选','all'))):
        button=ttk.Button(text_actions,text=tr(label),takefocus=False,style='Toolbar.TButton',command=lambda a=action:edit_text(a))
        button.grid(row=0,column=idx,padx=1);edit_buttons.append((button,label))
    def text_focus(event):
        nonlocal editing_field
        if event.widget.winfo_toplevel() is not root:return
        if isinstance(event.widget,(ttk.Entry,tk.Text)) and not isinstance(event.widget,ttk.Combobox):
            editing_field=event.widget
            for button,label in edit_buttons:button.configure(text=tr(label))
            edit_buttons[1][0].state(['!disabled'] if isinstance(editing_field,ttk.Entry) and not editing_field.instate(['readonly']) else ['disabled'])
            text_actions.grid(row=1,column=0,columnspan=3,sticky='e')
        elif event.widget not in [b for b,_ in edit_buttons]:
            text_actions.grid_remove()
    root.bind('<FocusIn>',text_focus,add='+')
    def wheel(event):
        if page!='home' and event.widget.winfo_toplevel() is root:
            return pages[page].wheel(event)
    for sequence in ('<MouseWheel>','<Button-4>','<Button-5>'):
        root.bind(sequence,wheel,add='+')
    def apply_language(event=None):
        nonlocal lang
        selected=format_code()
        lang='en' if language.get()=='English' else 'zh'
        if event is not None:remember('language',lang)
        root.title(edition.name+' '+VERSION)
        for widget,original in localized:widget.configure(text=tr(original))
        input_choice.configure(values=[tr(label) for label in input_types.values()])
        update_input(selected_input)
        choice.configure(values=[tr(target_labels[c]) for c in formats])
        target.set(tr(target_labels[selected]))
        set_status(status_message)
        refresh_header()
        if drums_page:drums_page.refresh()
        logbox.delete('1.0','end')
        for line in log_lines:logbox.insert('end',tr(line))
        logbox.see('end')
    last_width_language=None
    def layout(width):
        nonlocal last_width_language
        if last_width_language==(width,lang):return
        last_width_language=(width,lang)
        wide=width>=sum(x.winfo_reqwidth()+12 for x in (go,check_button,ob))+48
        ob.grid_configure(row=0 if wide else 2,column=3 if wide else 0,sticky='e' if wide else 'w')
        for widget in frame.winfo_children():
            if isinstance(widget,ttk.Label) and widget.grid_info().get('row') not in (0,):widget.configure(wraplength=max(180,width-66))
        for widget in targetbar.winfo_children():
            if isinstance(widget,ttk.Label) and int(widget.grid_info()['row'])==2:widget.configure(wraplength=max(180,width-66))
    transfer_page.on_width=layout
    def language_changed(event):
        apply_language(event)
        if page!='home':pages[page].schedule()
    picker.bind('<<ChoiceChanged>>',language_changed)
    change_appearance(appearance.get(),save=False)
    show_page('home')
    apply_language()
    def poll():
        try:
            while True:
                kind,value=q.get_nowait()
                if kind=='log':append_log(value+'\n');logbox.see('end')
                else:
                    state['running']=False
                    for w in [e1,e2,b1,b2,go,check_button,fade_option]:w.configure(state='normal')
                    choice.configure(state='readonly')
                    input_choice.configure(state='readonly')
                    if kind=='timeline':
                        if 'ptx' in value:
                            pt=value['ptx']
                            set_status(f"{pt['host']} {pt['version']}  ·  {pt['sample_rate']} Hz  ·  {pt['readable']} / {pt['clips']}")
                            append_log('\n'.join(value['warnings']+['']+value['tracks']))
                            continue
                        if format_code() in ('aaf','ptx'):
                            if value.get('aaf_error'):
                                set_status('检查未完成')
                                append_log(value['aaf_error'])
                                continue
                            value.update(value.get('aaf_audio',{}))
                            set_status(f"{format_code().upper()} · {value['audio_tracks']} tracks · {value['audio_events']} clips")
                            append_log('\n'.join(value['tracks']+value['warnings']))
                            continue
                        append_log('\n'.join(value['tracks']+value['warnings']))
                        rate=f"{value['bpm']:g} BPM" if value.get('bpm') is not None else ('Initial tempo unknown' if lang=='en' else '起始速度待确认')
                        set_status(f"MIDI · {value['midi_notes']}    CC · {value.get('midi_cc',0)}    WAV · {value['audio_events']}    {rate}")
                    elif kind in ('inspection','inspection_error'):
                        go.configure(state='disabled')
                        if kind=='inspection_error':
                            set_status('检查未完成')
                            append_log(value)
                        else:
                            report,tracks,gaps=value
                            state['read_report']=report
                            report_button.grid(row=1,column=3,sticky='e')
                            if report['status']!='read':
                                set_status('未识别此工程，可保存读取报告。')
                                append_log(tr('报告只含格式特征、状态和计数。原工程保留在本机。'))
                                if report['status'] in ('select_project_file','multiple_projects'):
                                    append_log('\n'+tr('请直接选择要检查的单个工程文件。'))
                                continue
                            counts=report['counts']
                            for kind_name,label in [('track','轨道'),('clip','剪辑'),('note','音符'),('marker','标记'),('device','设备')]:
                                append_log(tr(label)+'  '+str(counts[kind_name])+'   ')
                            append_log('\n\n'+'\n'.join(tracks)+'\n\n')
                            for gap in gaps[:25]:
                                append_log(gap.get('reason','')+'\n')
                            set_status('检查完成')
                    elif kind=='done':
                        state['folder']=value.get('output_directory') or str(Path(value['xml']).parent);ob.configure(state='normal')
                        if value.get('patterns_skipped'):
                            message = ('Partial · skipped Pattern events ' if lang=='en' else '部分完成 · 未展开 Pattern 片段 ')
                            set_status(message+str(value['patterns_skipped']))
                            append_log(('Convert Pattern events to MIDI parts in a project copy, then retry.' if lang=='en'
                                        else '请在工程副本中把 Pattern 事件转为 MIDI 片段，再重新迁徙。')+'\n')
                            continue
                        if value.get('logic_transfer'):
                            from logic_audit import status_text
                            set_status(status_text(value,lang))
                            continue
                        if value.get('format')=='als' or value.get('live') and value.get('partial'):
                            set_status('Partial · check report and open in DAW' if lang=='en' else '部分迁徙 · 请查看报告并在目标宿主核对')
                            continue
                        if value.get('format')=='song':
                            set_status(song_status(value,lang))
                            continue
                        if value.get('partial') and value.get('song_audio'):
                            stats=value['song_audio']
                            set_status(('Partial · SONG audio ' if lang=='en' else '部分完成 · SONG 音频 ')+
                                       f"{stats['migrated']} / {stats['total']}")
                            continue
                        if value.get('partial') and value.get('cc_skipped'):
                            set_status(('Partial · skipped CC ' if lang=='en' else '部分完成 · 未写入 CC ') + str(value['cc_skipped']))
                            continue
                        if value.get('partial'):
                            if value.get('ptx'):
                                set_status(('Partial · ' if lang=='en' else '部分完成 · ') + f"{value['ptx']['readable']} / {value['ptx']['clips']}")
                            else:
                                set_status('Partial · check report' if lang=='en' else '部分迁徙 · 请查看报告')
                            continue
                        cc=f'   CC {value["midi_cc"]}' if 'cc_by_controller' in value else ''
                        set_status(tr('完成')+f' · MIDI {value.get("midi_notes",0)}{cc}   WAV {value["audio_events"]}')
                    elif kind=='xml_fallback':
                        xml,reason=value
                        state['folder']=str(xml.parent);ob.configure(state='normal')
                        set_status('原生工程未生成 · 可导入轨道 XML')
                        append_log('\n'+reason+'\n');logbox.see('end')
                        dialog('showinfo','轨道 XML 已就绪','请用“打开结果目录”找到 '+xml.name+'，在 DAW 中导入轨道存档。\n\n'+reason.splitlines()[0])
                    else:
                        set_status('未完成 · 请查看日志')
                        append_log('\n'+value+'\n')
                        preview=value if len(value)<650 else value[:620]+'…\n完整原因见窗口日志。'
                        dialog('showerror','转换未完成',preview)
        except queue.Empty:pass
        if state['running']:root.after(150,poll)
    def close():
        if state['running']:dialog('showinfo','正在转换','请等待转换结束，避免留下不完整文件。');return
        if drums_page and drums_page.running:
            dialog('showinfo','任务仍在运行','请等待处理结束后关闭窗口。');return
        remember('main_window',f'{normal_size[0]}x{normal_size[1]}:{int(root.state()=="zoomed")}')
        root.destroy()
    if initial_files:
        if drums_page and len(initial_files)==1 and Path(initial_files[0]).suffix.lower() in ('.wav','.wave','.mp3'):
            show_page('drums')
        accept_paths(initial_files)
    if not preferences.get('hide_transfer_help', False):
        def first_map(event):
            if event.widget is root:
                root.unbind('<Map>', binding)
                root.after_idle(show_transfer_help)
        if root.winfo_ismapped():
            root.after_idle(show_transfer_help)
        else:
            binding = root.bind('<Map>', first_map, add='+')
    root.protocol('WM_DELETE_WINDOW',close);root.mainloop()

def main(*, allow_gui=True):
    if getattr(sys,'frozen',False) and Path(sys.executable).stem=='ACE-DAW-CLI':
        from project_api import main
        sys.exit(main(sys.argv[1:]))
    if sys.argv[1:2] == ['--project-api']:
        from project_api import main
        sys.exit(main(sys.argv[2:]))
    parser=argparse.ArgumentParser(
        description='Transfer saved ACE Studio, Cubase and Nuendo projects.',
        epilog='Agents can also send --project-api request.json or --project-api - for UTF-8 JSON on stdin.')
    parser.add_argument('--source',help='saved project, .logicx folder, MIDI or WAV')
    parser.add_argument('--output',help='output folder (default: source folder)')
    parser.add_argument('--reuse-media-map');parser.add_argument('--result-file');parser.add_argument('--check-runtime',action='store_true')
    parser.add_argument('--direction',choices=['auto','to-ace','to-steinberg'],default='auto');parser.add_argument('--bake-fades',action='store_true');parser.add_argument('--check-source',action='store_true')
    compatibility=parser.add_mutually_exclusive_group()
    compatibility.add_argument('--static-only',dest='static_only',action='store_true',help='保留可迁徙的参数（默认）')
    compatibility.add_argument('--strict',dest='static_only',action='store_false',help='严格检查可选参数兼容性')
    parser.set_defaults(static_only=True)
    parser.add_argument('--presets-only',action='store_true')
    parser.add_argument('--als-template',help='Clean Live arrangement template for --format als')
    parser.add_argument('--song-template',help='Host-saved .song template for --format song (independent MusicParts and WAV placeholders)')
    parser.add_argument('--format',choices=OUTPUTS,help='输出格式；未指定时沿用原命令行默认值')
    if allow_gui:
        parser.add_argument('files', nargs='*', metavar='工程文件', help='在图形界面中打开源文件')
    args=parser.parse_args()
    if allow_gui and args.files and (args.source or args.check_runtime):
        parser.error('图形界面的工程文件不能与 --source 或 --check-runtime 同时使用')
    if args.check_runtime:
        import zstandard,cbor2,soundfile,numpy,tkinter
        result={'version':VERSION,'runtime':'ok','ace_access':'direct_file','zstandard':zstandard.__version__}
        if getattr(sys, 'frozen', False):
            import onnxruntime, soxr
            assets = Path(sys.executable).parent / 'Models'
            result['edition'] = edition.name
            for leaf in ('nmp.onnx','concert-notes.onnx'):
                if not (assets/'Pitch'/leaf).is_file():raise FileNotFoundError(assets/'Pitch'/leaf)
            if edition.has_stems:
                import stem_location
                stem_assets = stem_location.root()/'Models'
                result['stem_resources_dir'] = str(stem_assets.parent)
                for folder in ('DrumSep5', 'DrumSep6'):
                    if not (stem_assets / folder / 'drumsep.onnx').is_file() or not (stem_assets / folder / 'config.yaml').is_file():
                        raise FileNotFoundError(stem_assets / folder)
                from song_stems import locations
                from stem_catalog import DRUM, MODELS
                engine,worker,song_models=locations()
                required=[engine,worker,assets/'Pitch'/'nmp.onnx',assets/'Pitch'/'concert-notes.onnx',
                          song_models/'5c90dfd2-34c22ccb.th']
                from msst_assets import ASSETS, CONFIGS
                for key, spec in MODELS.items():
                    if key in ASSETS:
                        required.append(CONFIGS/spec.parameters)
                        continue
                    if not spec.filename:
                        continue
                    if spec.category != DRUM:
                        required.append(song_models/spec.filename)
                    if spec.parameters.endswith('.yaml'):
                        required.append(song_models/spec.parameters)
                for component in required:
                    if not component.is_file():raise FileNotFoundError(component)
                result['drum_models'] = ['mdx5','mdx6']
                result['stem_models'] = list(MODELS)
            from score_launcher import AB_EXAMPLES, ab_library
            examples = ab_library()
            for name, _, _ in AB_EXAMPLES:
                for filename in ('Review.qqscore','Source.wav','A-Prism.mid','B-QQ-Daddy.mid'):
                    if not (examples/name/filename).is_file():
                        raise FileNotFoundError(examples/name/filename)
            if os.name == 'nt' and not (assets.parent/'Reference Tools'/'QQ Prism Reference.exe').is_file():
                raise FileNotFoundError(assets.parent/'Reference Tools'/'QQ Prism Reference.exe')
            result['prism_ab_examples'] = [x[0] for x in AB_EXAMPLES]
            result['transcription'] = 'independent'
            result['inference_providers'] = onnxruntime.get_available_providers()
        if args.result_file:Path(args.result_file).write_text(json.dumps(result),encoding='utf8')
        print(json.dumps(result))
    elif args.source:
        try:
            if args.check_source:report=inspect_source(args.source,args.bake_fades,args.static_only)
            else:
                reverse=args.direction=='to-ace' or (args.direction=='auto' and Path(args.source).suffix.lower() in ('.xml','.npr','.cpr'))
                fmt=args.format or ('acep' if reverse else 'xml')
                if args.direction!='auto' and ((fmt=='acep') != reverse):raise ValueError('命令行 --direction 与 --format 不匹配。')
                report=transfer(args.source,args.output or Path(args.source).resolve().parent,fmt,bake_fades=args.bake_fades,static_only=args.static_only,reuse_file=args.reuse_media_map,load_plugins=not args.presets_only,song_template=args.song_template,als_template=args.als_template)
            if args.result_file:Path(args.result_file).write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
            print(json.dumps(report,ensure_ascii=False))
        except Exception as e:
            if args.result_file:Path(args.result_file).write_text(json.dumps({'error':str(e)},ensure_ascii=False),encoding='utf8')
            if sys.stderr:print(str(e),file=sys.stderr)
            sys.exit(1)
    elif allow_gui:
        gui(args.files)
    elif len(sys.argv) == 1:
        parser.print_help()
    else:
        parser.error('Provide --source for a transfer, or use --project-api with a JSON request.')

if __name__=='__main__':
    main()
