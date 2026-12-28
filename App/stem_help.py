"""Model-specific listening notes used by the desktop tooltip and agent API."""
NOTES = {
    'mdx5': ('输入独立鼓轨。将镲片合在一轨，适合快速混音。', 'Start with isolated drums. Cymbals share one track for a quick mix.'),
    'mdx6': ('输入独立鼓轨。Ride 和 Crash 可分开调；检查镲片尾音有没有串到踩镲。', 'Start with isolated drums. Ride and crash are separate. Listen for tails bleeding into hi-hat.'),
    'htdemucs_6s': ('输入整首歌。另出吉他和钢琴，适合扒谱。密集编曲里钢琴可能混入其他乐器。', 'Use a complete song. Separate guitar and piano help transcription. Piano can contain other instruments.'),
    'sw6': ('输入整首歌。独立导出吉他、钢琴和节奏组，可和 Demucs 比较同一段。', 'Separate guitar, piano and the rhythm section from a full song. Compare with Demucs on the same passage.'),
    'song4': ('输入整首歌。保留人声、鼓和贝斯，吉他与钢琴等归入其他乐器。', 'Full mix to vocals, drums, bass and other. Guitar and piano stay in the other stem.'),
    'vocals_big': ('优先保全人声。主唱与和声留在一起，适合修音或转 MIDI。试听辅音和尾字。', 'Prioritizes the vocal stem, including backing vocals. Useful for tuning or MIDI. Check consonants and phrase endings.'),
    'pure_inst': ('需要没有歌声的演出伴奏时选它。目标是一起去掉主唱和和声；试听副歌是否还有残留。', 'Use for a clean instrumental. Targets both lead and backing vocals. Check choruses for vocal bleed.'),
    'duality': ('同时需要可用的人声与伴奏时选它。模型独立估计两条轨，适合交付两份文件。', 'Choose when both outputs matter. The model independently estimates vocals and instrumental.'),
    'kara_roformer': ('做卡拉 OK 伴奏。去主唱并尽量保留和声；要连和声也去掉，请选纯伴奏优先。', 'Removes lead vocals while keeping backing vocals with the instrumental. For no vocals, use Instrumental priority.'),
    'vocal_trio': ('整曲先拆人声与伴奏，再把人声拆成主唱与和声。得到三条可独立调电平的轨道，耗时为两次推理。', 'Two passes split all vocals from the mix, then lead from backing. You can mix all three stems independently.'),
    'cinema': ('输入带对白、配乐和音效的影视混音。换配乐时保留对白与音效；检查画内演唱的归属。', 'Use a film mix to separate dialogue, score and effects. Useful for replacing music. Check how on-screen singing is assigned.'),
    'denoise': ('从含底噪的音频中提取较干净的声音。先用这一档，留意弱音和高频。', 'Separate background noise from the recording. Start here and listen for loss of quiet or high-frequency detail.'),
    'denoise_strong': ('底噪明显时使用。比常规降噪更积极，注意齿音、镲片和尾音是否受损。', 'More aggressive noise reduction. Check sibilants, cymbals and tails for lost detail.'),
    'dry': ('减弱人声或素材里的空间混响，得到较干的声音及混响侧。检查拖长的尾字。', 'Reduce room reverb and recover a drier source. Listen for damage to sustained syllables.'),
    'dry_soft': ('保守减弱混响，适合希望保留一些空间感和细微表演的录音。', 'Gentler reverb reduction for recordings where some space and performance detail should remain.'),
    'echo': ('混响同时带重复回声时使用。比较处理前后，检查清晰度和尾字。', 'For reverb mixed with repeating echoes. Listen for clarity and intact phrase endings.'),
    'large_room': ('针对大厅等长混响。适合先压低明显的长尾，再重新加空间。', 'Targets long reverb tails such as a hall, useful before adding a new space.'),
    'crowd': ('从现场混音中拆出人群和欢呼。观众跟唱时，注意台上歌声是否被一并提取。', 'Isolate crowd noise and cheering. With sing-alongs, check whether the on-stage singer leaks through.'),
    'breath': ('输入人声后拆出换气与其余演唱，便于在 DAW 单独调低呼吸。', 'Feed a vocal stem to extract breaths and adjust them separately in the DAW.'),
    'breath_soft': ('较保守地拆呼吸，适合轻唱和气声唱法；试听被划入呼吸轨的细节。', 'Gentler breath separation for quiet or airy singing. Check what moved into the breath stem.'),
    'voices': ('输入合唱人声，尝试按男女音色分组。声部相近时会串音，不能按歌手身份分轨。', 'Group a vocal recording by estimated male and female timbre. Similar voices can bleed across stems.'),
    'similarity': ('输入立体声，估计左右声道相似与差异成分。适合研究居中与侧向内容。', 'Use a stereo signal to estimate similar and different content across channels. Useful for center and side material.'),
}


class ModelTip:
    def __init__(self, widgets, text):
        self.text = text
        self.anchor = None
        self.pending = self.window = None
        for widget in widgets:
            for event in ('<Enter>', '<FocusIn>', '<<ComboboxSelected>>'):
                widget.bind(event, self.arm, add='+')
            for event in ('<Leave>', '<FocusOut>', '<ButtonPress>', '<Unmap>', '<Escape>', '<Destroy>'):
                widget.bind(event, self.hide, add='+')

    def arm(self, event):
        self.hide()
        self.anchor = event.widget
        self.pending = self.anchor.after(470, self.show)

    def hide(self, event=None):
        if self.pending:
            self.anchor.after_cancel(self.pending)
            self.pending = None
        if self.window:
            self.window.destroy()
            self.window = None

    def show(self):
        import tkinter as tk
        from tkinter import ttk
        a = self.anchor
        self.pending = None
        if not a.winfo_ismapped() or a.instate(['pressed']):
            return
        win = self.window = tk.Toplevel(a)
        win.withdraw()
        win.overrideredirect(True)
        style = ttk.Style(a)
        border = tk.Frame(win, bg=style.lookup('TButton','bordercolor'), padx=1, pady=1)
        border.pack()
        label = ttk.Label(border, text=self.text(), padding=(12,9), justify='left',
                          wraplength=min(470, max(160, a.winfo_width()-12)))
        label.pack()
        win.update_idletasks()
        x = max(a.winfo_vrootx(), min(a.winfo_rootx(), a.winfo_vrootx()+a.winfo_vrootwidth()-win.winfo_reqwidth()))
        y = a.winfo_rooty()+a.winfo_height()+4
        if y+win.winfo_reqheight()>a.winfo_vrooty()+a.winfo_vrootheight():
            y = max(a.winfo_vrooty(), a.winfo_rooty()-win.winfo_reqheight()-4)
        win.geometry(f'{x:+d}{y:+d}')
        win.deiconify()
        win.lift()

STEM_LABELS = {
    "Kick": "底鼓",
    "Snare": "军鼓",
    "Toms": "通鼓",
    "Hi-hat": "踩镲",
    "Ride": "叮叮镲（Ride）",
    "Crash": "碎音镲（Crash）",
    "Cymbals": "镲片",
    "Drums": "鼓",
    "Bass": "贝斯",
    "Other": "其他乐器",
    "Vocals": "全部人声",
    "Instrumental": "纯伴奏",
    "Karaoke": "保留和声的伴奏",
    "Lead Vocals": "主唱",
    "Backing Vocals": "和声",
    "Piano": "钢琴",
    "Guitar": "吉他",
    "Dialogue": "对白",
    "Music": "音乐",
    "Effects": "音效",
    "Dry": "较干的原声",
    "Reverb": "混响",
    "Reverb and Echo": "混响与回声",
    "Clean": "净化后的音频",
    "Noise": "底噪",
    "Crowd": "人群声",
    "Without Crowd": "去除人群后的音频",
    "Breath": "呼吸声",
    "Without Breath": "去除呼吸后的音频",
    "Male Vocals": "男声",
    "Female Vocals": "女声",
    "Similarity": "相似成分",
    "Difference": "差异成分"
}
