"""Shared desktop controls and the score editor's warm dark and light palettes."""
import sys
import tkinter as tk
from tkinter import font, ttk


def interface_font(root):
    installed = {name.casefold(): name for name in font.families(root)}
    if sys.platform == 'darwin':
        choices = ('PingFang SC', 'Hiragino Sans GB', 'Heiti SC', 'Noto Sans CJK SC')
    else:
        choices = ('Microsoft YaHei UI', 'Microsoft YaHei', 'Noto Sans CJK SC', 'WenQuanYi Micro Hei')
    return next((installed[name.casefold()] for name in choices if name.casefold() in installed),
                font.nametofont('TkDefaultFont', root).actual('family'))


def set_style(root, family, appearance):
    dark = appearance == 'dark'
    if dark:
        bg, panel, input_bg, fg = '#1b1c1e', '#292a2c', '#17191b', '#e0dfd9'
        muted, border, hover, accent, active = '#b8bbb7', '#555653', '#393b3e', '#e19a4d', '#f6b674'
    else:
        bg, panel, input_bg, fg = '#ece8e2', '#f2efea', '#faf8f4', '#302e2b'
        muted, border, hover, accent, active = '#59544f', '#ada599', '#e2dbd2', '#f28949', '#ff9e63'
    ink = '#201b16'
    style = ttk.Style(root)
    if style.theme_use() != 'clam':
        style.theme_use('clam')
    style.configure('.', font=(family, 10), background=bg, foreground=fg, bordercolor=border,
                    troughcolor=input_bg, selectbackground=accent, selectforeground=ink)
    style.configure('TLabel', background=bg, foreground=fg)
    style.configure('Muted.TLabel', foreground=muted)
    style.configure('Heading.TLabel', font=(family, 20, 'bold'))
    style.configure('TFrame', background=bg)
    style.configure('TEntry', fieldbackground=input_bg, foreground=fg, insertcolor=fg,
                    lightcolor=input_bg, darkcolor=input_bg, padding=6)
    style.map('TEntry', fieldbackground=[('readonly', input_bg), ('disabled', panel)],
              foreground=[('disabled', muted), ('!disabled', fg)], bordercolor=[('focus', accent)])
    style.configure('TCombobox', padding=(9, 6), arrowsize=14, background=panel,
                    arrowcolor=fg, bordercolor=border, lightcolor=panel, darkcolor=panel)
    style.map('TCombobox', fieldbackground=[('disabled', bg), ('readonly', panel)],
              foreground=[('disabled', muted), ('readonly', fg)], arrowcolor=[('disabled', muted)],
              selectbackground=[('readonly', panel)], selectforeground=[('readonly', fg)],
              bordercolor=[('focus', accent), ('active', muted)])
    root.option_add('*TCombobox.font', (family, 10))
    style.configure('TButton', background=panel, foreground=fg, padding=(12, 7), borderwidth=1,
                    bordercolor=border, lightcolor=panel, darkcolor=panel, focuscolor=accent)
    style.map('TButton', background=[('disabled', bg), ('pressed', hover), ('active', hover)],
              foreground=[('disabled', muted)], bordercolor=[('focus', accent), ('active', muted)],
              lightcolor=[('active', hover)], darkcolor=[('active', hover)])
    style.configure('Accent.TButton', background=accent, foreground=ink,
                    lightcolor=accent, darkcolor=accent, font=(family, 10, 'bold'), focuscolor=ink)
    style.map('Accent.TButton', background=[('disabled', panel), ('active', active)],
              foreground=[('disabled', muted), ('!disabled', ink)],
              lightcolor=[('disabled', panel), ('active', active)], darkcolor=[('disabled', panel), ('active', active)])
    style.configure('Module.TButton', font=(family, 16, 'bold'), padding=(14, 15), anchor='center')
    style.configure('Compact.Module.TButton', font=(family, 13, 'bold'), padding=(10, 6))
    style.configure('Toolbar.TButton', padding=(8, 4))
    style.layout('Lit.TCheckbutton', style.layout('TButton'))
    style.configure('Lit.TCheckbutton', anchor='w', padding=(10,5), background=panel, foreground=fg,
                    borderwidth=1, bordercolor=border, focuscolor=accent)
    style.map('Lit.TCheckbutton', background=[('disabled',bg),('selected',accent),('active',hover)],
              foreground=[('disabled',muted),('selected',ink)],bordercolor=[('focus',accent),('selected',accent)])
    style.configure('Horizontal.TProgressbar', background=accent, lightcolor=accent, darkcolor=accent,
                    bordercolor=border, troughcolor=input_bg)
    style.configure('Vertical.TScrollbar', background=panel, arrowcolor=fg, troughcolor=bg)
    style.map('Vertical.TScrollbar', background=[('active', hover)])
    for opt, val in dict(background=input_bg, foreground=fg, selectBackground=accent, selectForeground=ink,
                         font=(family, 10)).items():
        root.option_add('*TCombobox*Listbox.' + opt, val)
    root.configure(background=bg)
    return dict(background=bg, surface=input_bg, foreground=fg, muted=muted,
                border=border, hover=hover, accent=accent, ink=ink)


class ScrollPage(ttk.Frame):
    """Keep navigation fixed while a compact window scrolls the page's controls."""
    def __init__(self, parent, name):
        super().__init__(parent, name=name)
        self.canvas = tk.Canvas(self, highlightthickness=0, borderwidth=0)
        self.scroll = ttk.Scrollbar(self, orient='vertical', command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.scroll.set)
        self.canvas.pack(side='left', fill='both', expand=True)
        self.body = ttk.Frame(self.canvas, padding=(18, 8, 18, 16))
        self.item = self.canvas.create_window(0, 0, window=self.body, anchor='nw')
        self.on_width = None
        self._scheduled = None
        self.canvas.bind('<Configure>', self.schedule)
        self.body.bind('<Configure>', self.schedule)

    def schedule(self, _event=None):
        if self._scheduled is None:
            self._scheduled = self.after_idle(self.layout)

    def layout(self):
        self._scheduled = None
        if not self.winfo_ismapped():
            return
        width, height = self.canvas.winfo_width(), self.canvas.winfo_height()
        if width < 8 or height < 8:
            return
        if self.on_width:
            self.on_width(width)
        req = self.body.winfo_reqheight()
        self.canvas.itemconfigure(self.item, width=width, height=max(height, req))
        self.canvas.configure(scrollregion=(0, 0, width, max(height, req)))
        if req > height:
            if not self.scroll.winfo_manager():
                self.scroll.pack(side='right', fill='y')
        elif self.scroll.winfo_manager():
            self.scroll.pack_forget()
            self.canvas.yview_moveto(0)

    def wheel(self, event):
        if not self.scroll.winfo_manager() or isinstance(event.widget, (tk.Text, ttk.Combobox)):
            return
        if getattr(event, 'num', None) in (4, 5):
            units = -1 if event.num == 4 else 1
        elif sys.platform == 'darwin':
            units = -event.delta
        else:
            units = -int(event.delta / 120)
        if units:
            self.canvas.yview_scroll(units, 'units')
            return 'break'


class CycleButton(ttk.Button):
    """Click or use the arrows to cycle a finite list. Exposes the current display value."""
    def __init__(self, master, *, values=(), textvariable=None, state='normal', **kwargs):
        self.values = tuple(values)
        self.value = textvariable if textvariable is not None else tk.StringVar(master)
        super().__init__(master, textvariable=self.value, command=lambda:self.step(1),
                         state='normal' if state=='readonly' else state, **kwargs)
        for sequence, direction in (('<Shift-ButtonRelease-1>',-1),('<Shift-space>',-1),('<Left>',-1),('<Right>',1)):
            self.bind(sequence,lambda e,d=direction:self.keyboard_step(d))

    def keyboard_step(self, direction):
        self.state(['!pressed'])
        self.step(direction)
        return 'break'

    def step(self, direction):
        if self.instate(['disabled']) or not self.values:
            return
        index=self.current()
        index=((index+direction)%len(self.values) if index>=0 else (0 if direction==1 else len(self.values)-1))
        self.current(index)
        self.event_generate('<<ChoiceChanged>>')

    def configure(self, cnf=None, **kwargs):
        if 'values' in kwargs:
            self.values=tuple(kwargs.pop('values'))
        if kwargs.get('state')=='readonly':
            kwargs['state']='normal'
        return super().configure(cnf, **kwargs)

    def get(self):
        return self.value.get()

    def set(self,value):
        self.value.set(value)

    def current(self,index=None):
        if index is None:
            return self.values.index(self.get()) if self.get() in self.values else -1
        if 0<=index<len(self.values):
            self.value.set(self.values[index])

    def cget(self,key):
        return self.values if key=='values' else super().cget(key)
