"""Optional per-user live connection settings for either desktop edition."""
import os
import json
from pathlib import Path
import sys
import queue
import threading
import tkinter as tk
from tkinter import ttk


def open_connections(parent, language):
    from instrument_live import execute

    if 'midi' in parent.children:
        parent.children['midi'].lift()
        return
    english = language == 'en'
    def tr(en, zh):
        return en if english else zh
    win = tk.Toplevel(parent, name='midi')
    win.title(tr('Live MIDI connection','实时 MIDI 连接'))
    win.transient(parent)
    body = ttk.Frame(win, padding=15)
    body.pack(fill='both',expand=True)
    host = tk.StringVar(win, 'Cubase')
    result = tk.StringVar(win)
    login = tk.StringVar(win)
    ttk.Label(body,text=tr('DAW','宿主')).grid(row=0,column=0,sticky='w')
    choice = ttk.Combobox(body,values=('Cubase','Nuendo'),textvariable=host,state='readonly',width=15)
    choice.grid(row=0,column=1,sticky='ew')
    controls = ttk.Frame(body)
    controls.grid(row=1,columnspan=2,pady=8,sticky='w')
    read = ttk.Button(controls,text=tr('Check connection','检查连接'))
    read.pack(side='left')
    adapter = ttk.Button(controls,text=tr('Configure adapter','配置宿主连接'))
    adapter.pack(side='left',padx=5)
    ttk.Label(body,textvariable=result,wraplength=420,justify='left').grid(row=2,columnspan=2,sticky='w')
    boot = ttk.Button(body,textvariable=login)
    managed = False
    if os.name == 'nt':
        boot.grid(row=3,columnspan=2,pady=(12,0),sticky='w')
    def copy_mcp():
        cli = Path(sys.executable).with_name('QQ Daddy CLI.exe' if os.name=='nt' else 'QQ Daddy CLI')
        if not getattr(sys,'frozen',False):
            cli = Path(sys.executable)
        args = [] if getattr(sys,'frozen',False) else [str(Path(__file__).with_name('qq_ai_daddy.py'))]
        servers = {'qq-daddy-daw':dict(command=str(cli),args=args+['--daw-mcp'])}
        win.clipboard_clear()
        win.clipboard_append(json.dumps(dict(mcpServers=servers),ensure_ascii=False,indent=2))
        copied.set(tr('Copied the local DAW MCP configuration. Merge them into your agent settings.',
                      '已复制统一的本地 DAW MCP 入口。请合并到 Agent 的 MCP 配置中。'))
    copied = tk.StringVar(win)
    ttk.Button(body,text=tr('Copy DAW MCP configuration','复制 DAW MCP 配置'),
               command=copy_mcp).grid(row=4,columnspan=2,sticky='w',pady=(10,0))
    ttk.Label(body,textvariable=copied,wraplength=420).grid(row=5,columnspan=2,sticky='w')
    channel = queue.Queue()
    busy = False
    def run(action):
        nonlocal busy
        if busy: return
        busy = True
        for item in (read,adapter,boot,choice): item.configure(state='disabled')
        result.set(tr('Checking…','正在检查…'))
        selected = host.get()
        def work():
            try:
                if action=='configure': execute(dict(op='instrument.live.configure',host=selected))
                startup = None
                if os.name=='nt':
                    payload = dict(op='instrument.live.login')
                    if action=='login': payload['enabled'] = not managed
                    startup = execute(payload)
                data = execute(dict(op='instrument.live.status',host=selected))
                channel.put((data,startup,None))
            except Exception as exc:
                channel.put((None,None,str(exc)))
        threading.Thread(target=work,daemon=True).start()
        win.after(80,poll)
    def poll():
        nonlocal busy,managed
        try: data,startup,error=channel.get_nowait()
        except queue.Empty:
            win.after(100,poll)
            return
        busy=False
        read.configure(state='normal'); adapter.configure(state='normal'); choice.configure(state='readonly')
        if error:
            result.set(error)
            return
        if startup:
            managed=startup['managed']
            boot.configure(state='normal' if startup['installed'] or managed else 'disabled')
            login.set(tr('Restore previous login settings','恢复原登录设置') if managed else tr('Start loopMIDI silently at login','登录后静默启动 loopMIDI'))
        def status(key):
            return tr('Yes','是') if data.get(key) else tr('No','否')
        rows=[f"{label}  {status(key)}" for key,label in (
            ('configured',tr('Adapter configured','已配置宿主连接')),
            ('tx_visible',tr('Send port visible','发送端口可见')),
            ('rx_visible',tr('Return port visible','返回端口可见')),
            ('host_ack',tr('DAW replied','已收到宿主回执')))]
        if os.name=='nt': rows.insert(0,'loopMIDI  '+(tr('running','运行中') if data.get('loopmidi_running') else tr('not detected','未检测到')))
        if 'tx' in data: rows.extend([data['tx'],data['rx']])
        if data.get('profile')=='cubase_mapped':
            rows.append(tr('Cubase · selected instrument mapping only. No MCP mixer.',
                           'Cubase · 仅支持选中乐器的映射参数，不支持 MCP 调音台。'))
            if not data.get('mapping_active'):
                rows.append(tr('Activate the mapping in MIDI Remote Manager.','请在 MIDI Remote 管理器中启用映射。'))
            elif data.get('automation_write')!=0:
                rows.append(tr('Read only. Check track Automation Write.','当前只读，请检查轨道自动化写入状态。'))
        elif data.get('mcp_available'):
            rows.append('MCP  '+data['app']+' '+data['app_version']+'  '+tr('Active project','工程已激活') if data.get('mapping_active') else tr('MCP connected. Check project mapping.','MCP 已连接，请检查工程映射。'))
        else:
            rows.append(tr('Live MCP unverified. Offline CPR/NPR editing stays available.',
                           '尚未确认 MCP 实时连接。仍可离线读写 CPR 和 NPR。'))
        if data.get('detail'): rows.append(data['detail'])
        if not data.get('host_ack'):
            rows.append(tr('Use two dedicated buses. After configuring, reload the MIDI Remote script in the DAW.',
                           '请使用两个专用虚拟端口。完成配置后，在宿主中重新加载 MIDI Remote 脚本。'))
        result.set('\n'.join(rows))
    read.configure(command=lambda:run('check'))
    adapter.configure(command=lambda:run('configure'))
    boot.configure(command=lambda:run('login'))
    choice.bind('<<ComboboxSelected>>',lambda _:run('check'))
    win.grab_set()
    def close():
        win.destroy()
        if parent.winfo_exists(): parent.grab_set()
    win.protocol('WM_DELETE_WINDOW',close)
    run('check')
