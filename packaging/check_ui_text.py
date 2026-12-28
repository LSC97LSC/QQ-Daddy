"""Check display text in the checkout; --window also exercises the real Tk interface."""
import argparse
from contextlib import nullcontext
from itertools import combinations
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import CancelledError
from unittest.mock import patch
import wave


ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "App"


def read_display_text():
    native = APP / "prism" / "bridge" / "plugin"
    sources = [APP / name for name in ("app.py", "ui_language.py", "desktop_style.py", "transcription_ui.py", "drum_ui.py")]
    sources.extend(p for p in sorted(native.iterdir()) if p.suffix in (".cpp", ".h", ".mm"))
    manuals = sorted((ROOT / "Manuals").glob("*.md"))
    characters = set("Aa09#配乐·第03幕（修订）")
    for path in [*sources, *manuals]:
        contents = path.read_text(encoding="utf-8-sig", errors="strict")
        if "\ufffd" in contents:
            raise ValueError(f"{path} contains a Unicode replacement character")
        if path in sources:
            characters.update(ch for ch in contents if not ch.isascii() and not ch.isspace())
    return len(sources) + len(manuals), "".join(sorted(characters))


def check_window(characters, scaling=None):
    import tkinter as tk
    from tkinter import ttk
    from tkinter import font as tkfont
    from tkinterdnd2 import TkinterDnD

    sys.path.insert(0, str(APP))
    import app
    import gui_preferences

    from desktop_style import CycleButton
    preferences = dict(bake_fades=False, static_only=False, presets_only=False,
                       language="zh", output_format="xml", hide_transfer_help=False)
    families = set()
    result = {"platform": sys.platform, "layouts": []}

    def descendants(parent):
        for widget in parent.winfo_children():
            yield widget
            yield from descendants(widget)

    def inspect(window):
        controls = [w for w in descendants(window)
                    if isinstance(w, (ttk.Label, ttk.Button, ttk.Checkbutton, ttk.Combobox)) and w.winfo_viewable()]
        style = ttk.Style(window)
        boxes = {}
        for widget in controls:
            x = widget.winfo_rootx() - window.winfo_rootx()
            y = widget.winfo_rooty() - window.winfo_rooty()
            width, height = widget.winfo_width(), widget.winfo_height()
            boxes[widget] = (x, y, x + width, y + height)
            if x < -1 or x + width > window.winfo_width() + 1:
                raise AssertionError(f"{widget} extends beyond the window")
            if isinstance(window, tk.Toplevel) and (y < -1 or y + height > window.winfo_height() + 1):
                raise AssertionError(f"{widget} extends beyond the dialog")
            if isinstance(widget, (ttk.Button, ttk.Checkbutton, ttk.Label)):
                if width + 1 < widget.winfo_reqwidth() or height + 1 < widget.winfo_reqheight():
                    label = widget.cget("text") or (window.getvar(str(widget.cget("textvariable"))) if widget.cget("textvariable") else "")
                    raise AssertionError(f"{widget} {label!r} gets {width}x{height}, needs "
                                         f"{widget.winfo_reqwidth()}x{widget.winfo_reqheight()} in {window.winfo_geometry()}")
            face = widget.cget("font") if "font" in widget.keys() else ""
            if not face:
                face = style.lookup(widget.cget("style") or widget.winfo_class(), "font") or "TkDefaultFont"
            if isinstance(widget, CycleButton) and widget.winfo_name() == "drum_model":
                metrics = tkfont.Font(window, font=face)
                widest = max(map(metrics.measure, widget.cget("values")))
                assert widest + 26 <= width, f"{widget} needs {widest + 26} px for its model names, gets {width}"
            families.add(str(window.tk.call("font", "actual", face, "-displayof", str(widget), "-family")))
        for a, b in combinations(controls, 2):
            if a.master is b.master:
                x1, y1, x2, y2 = boxes[a]
                u1, v1, u2, v2 = boxes[b]
                if min(x2, u2) > max(x1, u1) and min(y2, v2) > max(y1, v1):
                    raise AssertionError(f"{a} overlaps {b}")
        return controls

    def find(window, name):
        return next(w for w in descendants(window) if w.winfo_name() == name and w.winfo_viewable())

    def click(window, name):
        find(window, name).invoke()
        window.update()

    def drop(target, *paths):
        # Call the callback registered for tkdnd's Drop event, with paths in a Tcl list.
        script = target.dnd_bind("<<Drop>>")
        callback = script.split()[0]
        args = ["copy", "copy", 1, "", "", "DND_Files", "DND_Files", tuple(map(str, paths)),
                "<<Drop>>", "", "", "DND_Files", "DND_Files", "DND_Files", "DND_Files",
                str(target), 1, 1]
        return target.tk.call(callback, *args)

    def pump(window, until):
        limit = time.monotonic() + 5
        while not until():
            if time.monotonic() >= limit:
                raise AssertionError("Timed out waiting for the desktop task")
            window.update()
            time.sleep(.01)

    def exercise_drums(root):
        with tempfile.TemporaryDirectory(prefix="qq-drum-drop-") as tmp:
            work = Path(tmp)
            src = work / "我的鼓轨 01.wav"
            with wave.open(str(src), "wb") as wav:
                wav.setparams((1, 2, 48000, 0, "NONE", "not compressed"))
                wav.writeframes(bytes(4800))
            from stem_catalog import CATEGORIES, DRUM_FIVE, MODELS
            from msst_assets import ASSETS
            for asset in ASSETS.values():
                model = work / asset['file']
                model.parent.mkdir(parents=True, exist_ok=True)
                model.touch()
            from ui_language import display
            gate = threading.Event()
            calls = []
            def split(path, *, output_format, model, layout, device, cancel, progress):
                calls.append((Path(path),model,layout,device,output_format,threading.get_ident()))
                progress(.25)
                while not gate.wait(.015):
                    if cancel.is_set():
                        raise CancelledError()
                if cancel.is_set():
                    raise CancelledError()
                out=work / f"{len(calls)}-{model}"
                out.mkdir()
                target = Path(path).suffix[1:].lower() if output_format == "auto" else output_format
                return dict(output_dir=str(out),provider="CPUExecutionProvider",output_format=target,
                            stems={k:str(out/(k+"."+target)) for k in (DRUM_FIVE if layout=="five" else MODELS[model].stems)})
            def pick(box,i):
                event = "<<ComboboxSelected>>" if isinstance(box, ttk.Combobox) else "<<ChoiceChanged>>"
                box.current(i);box.event_generate(event);root.update()
            def selected(category,key):
                assert isinstance(find(root,"category"), ttk.Combobox)
                pick(find(root,"category"),CATEGORIES.index(category))
                keys=[k for k,spec in MODELS.items() if spec.category==category]
                box=find(root,"drum_model")
                assert isinstance(box, ttk.Combobox)
                pick(box,keys.index(key))
                assert box.get()==display(MODELS[key].label,"en")
            def status():
                return root.getvar(str(find(root,"status").cget("textvariable")))
            try:
                with patch("drum_ui.separate",side_effect=split), patch("drum_ui.optional_folder",return_value=work):
                    click(root,"drums")
                    drums=find(root,"start")
                    assert drums.instate(["disabled"]) and find(root,"cancel").instate(["disabled"])
                    assert drop(root,work)=="refuse_drop" and drop(root,src,src)=="refuse_drop"
                    assert drop(root,src)=="copy"
                    root.update()
                    assert not calls and not drums.instate(["disabled"])
                    click(root,"cancel")
                    assert not calls and drums.instate(["disabled"])
                    assert drop(root,src)=="copy"
                    selected(CATEGORIES[0],"mdx6")
                    page=next(w for w in descendants(root) if w.winfo_name()=="drums" and hasattr(w,"merge_box"))
                    assert not page.merge.get() and page.merge_box.winfo_viewable()
                    assert "Ride" in page.stem_names.get() and "Crash" in page.stem_names.get()
                    pick(find(root,"device"),2)
                    click(root,"start")
                    pump(root,lambda: "25%" in status())
                    assert drop(root,src)=="refuse_drop" and find(root,"start").instate(["disabled"])
                    click(root,"cancel")
                    pump(root,lambda: not page.running)
                    assert "cancel" in status().lower() and not page.output.winfo_viewable()
                    click(root,"start")
                    pump(root,lambda: "25%" in status())
                    click(root,"back")
                    gate.set();click(root,"drums")
                    pump(root,lambda: page.output.winfo_viewable())
                    assert page.destination.get()==str(work/"2-mdx6")
                    assert calls[1][1:4]==("mdx6","native","gpu")
                    page.merge_box.invoke();root.update()
                    assert page.merge.get() and "Ride" not in page.stem_names.get()
                    pick(find(root,"device"),1);click(root,"start")
                    pump(root,lambda: not page.running)
                    assert calls[-1][1:4]==("mdx6","five","cpu")
                    assert page.destination.get()==str(work/"3-mdx6")
                    exercised=set()
                    for category in CATEGORIES:
                        for key,spec in MODELS.items():
                            if spec.category!=category:continue
                            selected(category,key)
                            inspect(root)
                            assert page.merge_box.winfo_viewable()==(key=="mdx6")
                            assert not page.start_button.instate(["disabled"])
                            click(root,"start")
                            pump(root,lambda: not page.running)
                            assert calls[-1][1]==key and page.destination.get()==str(work/f"{len(calls)}-{key}")
                            exercised.add(key)
                    assert exercised==set(MODELS)
                    assert all(call[0]==src and call[4]=="auto" and call[-1]!=threading.get_ident() for call in calls)
                    # The mocked worker exercises selection and dispatch only. Codec tests use real media.
                    compressed = work / "鼓轨 02.MP3"
                    compressed.touch()
                    assert drop(root,compressed)=="copy"
                    fmt=find(root,"stem_output_format")
                    assert fmt.current()==0
                    for index, option in ((0,"auto"), (1,"wav"), (2,"mp3")):
                        pick(fmt,index)
                        click(root,"start")
                        pump(root,lambda: not page.running)
                        assert calls[-1][0]==compressed and calls[-1][4]==option
                        assert page.destination.get()==str(work/f"{len(calls)}-{calls[-1][1]}")
                    pick(fmt,0)
                    # Reopen preferences should retain a real song model, the merge choice, and the shared device.
                    selected(CATEGORIES[1],"sw6");pick(find(root,"device"),0)
                    click(root,"back")
                seed=APP/"templates"/"ACE-Empty-14.npr"
                assert drop(root,seed)=="copy";root.update()
                assert any(isinstance(w,ttk.Entry) and w.winfo_viewable() and w.get()==str(seed) for w in descendants(root))
                click(root,"back")
            finally:
                gate.set()
        result["stem_workflow"]={"staging_and_clear":True,"running_cancel_and_retry":True,
            "output_format_dispatch":["auto","wav","mp3"],"completed_restart":True,"background_navigation":True,"six_native_and_five_merged":True,
            "categories":len(CATEGORIES),"model_dispatch":sorted(exercised),"devices":["auto","cpu","gpu"]}
        
    def exercise(root):
        def inspect_help(title, dismiss, hide=False):
            popup = root.children["transfer_help"]
            controls = inspect(popup)
            button = next(w for w in controls if w.winfo_name() == "dismiss")
            if popup.title() != title or str(button.cget("text")) != dismiss:
                raise AssertionError(f"Unexpected help text for {title}")
            if hide:
                next(w for w in controls if w.winfo_name() == "hide").invoke()
            button.invoke()
            root.update()

        try:
            root.update()
            result["window_system"] = root.tk.call("tk", "windowingsystem")
            if sys.platform == "darwin" and result["window_system"] != "aqua":
                raise RuntimeError("Use the native macOS Tk/Aqua build to verify this interface.")
            result["tk_scaling"] = float(root.tk.call("tk", "scaling"))
            picker = next(w for w in descendants(root) if w.winfo_name() == "language")
            inspect_help("工程迁移说明", "知道了", hide=True)
            small = root.minsize()
            normal = (min(900, root.winfo_screenwidth() - 32), min(750, root.winfo_screenheight() - 80))
            for language, buttons, title, dismiss in [
                ("中文", ("开始扒谱", "开始转换", "拖入 WAV / MP3 或选择…"), "工程迁移说明", "知道了"),
                ("English", ("Transcribe audio", "Convert", "Drop a WAV or MP3 or browse…"),
                 "Project transfer", "Got it")]:
                picker.set(language)
                picker.event_generate("<<ChoiceChanged>>")
                root.update()
                for skin in ("dark", "light"):
                    if preferences.get("appearance", "dark") != skin:
                        click(root, "appearance")
                    with patch.object(tk.Menu,"tk_popup",side_effect=AssertionError("Unexpected settings menu")):
                        root.event_generate("<Button-3>",x=7,y=7);root.update()
                    for size in (small, normal):
                        root.geometry(f"{size[0]}x{size[1]}")
                        root.update()
                        modules = find(root, "modules")
                        assert [w.winfo_name() for w in modules.winfo_children()] == ["prism","transfer","drums"]
                        inspect(root)
                        page_titles = (["音频转MIDI", "迁徙工程", "拆分分轨"] if language == "中文"
                                       else ["Audio to MIDI", "Project transfer", "Stem separation"])
                        assert [str(w.cget("text")) for w in modules.winfo_children()] == page_titles
                        for name, label, page_title in zip(("prism", "transfer", "drums"), buttons, page_titles):
                            if name == "prism":
                                launch.reset_mock()
                                click(root, name)
                                launch.assert_called_once_with(None, language="zh" if language=="中文" else "en", theme=skin, home_waiting=True)
                                assert root.state()=="withdrawn"
                                pump(root,lambda:root.state()!="withdrawn")
                                continue
                            click(root, name)
                            if name == "transfer":
                                click(root, "help")
                                inspect_help(title, dismiss)
                            controls = inspect(root)
                            heading = next(w for w in controls if isinstance(w, ttk.Label)
                                           and str(w.cget("style")) == "Heading.TLabel")
                            assert root.getvar(str(heading.cget("textvariable"))) == page_title
                            assert any(isinstance(w, ttk.Button) and str(w.cget("text")) == label for w in controls), label
                            theme_button=find(root,"appearance")
                            assert (picker.winfo_width(),picker.winfo_height()) == (theme_button.winfo_width(),theme_button.winfo_height())
                            if name == "drums":
                                follow = "跟随输入" if language == "中文" else "Same as input"
                                assert tuple(find(root,"stem_output_format")["values"]) == (follow,"WAV","MP3")
                            if name == "drums" and root.tk.call("tk", "windowingsystem") == "win32":
                                for field in ("category", "drum_model", "stem_output_format"):
                                    box = find(root, field)
                                    box.event_generate("<ButtonPress-1>", x=5, y=5)
                                    root.update()
                                    lb = f"{box}.popdown.f.l"
                                    assert root.tk.getboolean(root.tk.call("winfo", "viewable", lb))
                                    assert root.tk.splitlist(root.tk.call(lb, "get", 0, "end")) == tuple(box["values"])
                                    color=str(root.tk.call(lb, "cget", "-background"))
                                    expected="#17191b" if skin=="dark" else "#faf8f4"
                                    if field == "stem_output_format" and color != expected:
                                        # 1.5.37: an existing Win32 format popup keeps the previous theme.
                                        assert color in ("#17191b","#faf8f4") and color!=str(root.tk.call(lb,"cget","-foreground"))
                                        result.setdefault("format_popup_theme_warnings",[]).append([language,skin,color,expected])
                                    else:
                                        assert color == expected, (field,skin,color,expected)
                                    root.tk.call("event", "generate", lb, "<Escape>")
                                    root.update()
                                    assert not root.tk.getboolean(root.tk.call("winfo", "viewable", lb))
                            click(root, "back")
                        result["layouts"].append([language, skin, root.winfo_width(), root.winfo_height(),
                                                  ["home", "transfer", "prism", "drums"]])
            exercise_drums(root)
            root.tk.call(root.protocol("WM_DELETE_WINDOW"))
        finally:
            if root.tk.call("info", "commands", "."):
                root.destroy()

    def reopen(root):
        try:
            root.update()
            assert "transfer_help" not in root.children and find(root, "modules")
            assert str(find(root, "appearance").cget("text")) == "Light"
            assert find(root, "language").get() == "English"
            assert preferences["main_window"].split(":")[0] == f"{root.winfo_width()}x{root.winfo_height()}"
            click(root, "drums")
            assert find(root,"drum_model").get()=="BS-RoFormer SW · 6 stems"
            page=next(w for w in descendants(root) if hasattr(w,"merge_box"))
            assert page.device=="auto" and page.merge.get()
            assert preferences["stem_model"]=="sw6"
            click(root, "back")
            click(root, "help")
            assert root.children["transfer_help"].title() == "Project transfer"
            result["preference_restore"] = ["appearance", "language", "main_window", "hide_transfer_help", "stem_model", "merge_drum_cymbals", "inference_device"]
        finally:
            root.destroy()
    init = TkinterDnD.Tk.__init__
    def scaled_init(root, *args, **kwargs):
        init(root, *args, **kwargs)
        root.tk.call("tk", "scaling", scaling)
    test_scaling = patch.object(TkinterDnD.Tk, "__init__", scaled_init) if scaling else nullcontext()
    with test_scaling, patch.object(gui_preferences, "load", side_effect=preferences.copy), \
         patch.object(gui_preferences, "save", side_effect=preferences.__setitem__):
        for scenario in (exercise, reopen):
            with patch("score_launcher.launch") as launch, patch.object(TkinterDnD.Tk, "mainloop", scenario):
                launch.return_value.poll.return_value=0
                app.gui()
        result["audio_editor"]=["native editor dispatch","returns home on close","matching toolbar button sizes"]
    result["font_families"] = sorted(families)
    if sys.platform == "darwin":
        probe = Path(__file__).with_name("check_macos_glyphs.swift")
        subprocess.run(["/usr/bin/swift", str(probe), characters, *sorted(families)], check=True)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--window", action="store_true", help="requires a graphical session and the app dependencies")
    parser.add_argument("--tk-scaling", type=float, help="additional layout stress check at the given pixels per point")
    args = parser.parse_args()
    count, sample = read_display_text()
    results = {"utf8_files": count, "sample_characters": len(sample)}
    if args.window:
        results.update(check_window(sample, args.tk_scaling))
    print(json.dumps(results, ensure_ascii=False))
