import os
import sys
import json
import time
import shutil
import socket
import datetime
import platform
import subprocess
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog

try:
    from PIL import Image, ImageTk
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

try:
    from tkinterdnd2 import TkinterDnD, DND_FILES
    HAS_DND = True
except ImportError:
    HAS_DND = False

VIDEO_EXTS = (".mp4", ".265", ".h265", ".asf", ".mkv", ".avi", ".mov", ".ts", ".m4v", ".webm")
SUB_EXTS = (".srt", ".ass", ".ssa", ".vtt", ".sub")
SPEED_STEPS = [0.25, 0.5, 0.75, 1.0, 2.0, 3.0, 4.0, 4.25, 4.5, 5.0, 6.0, 8.0, 16.0]

def _find_mpv_exe():
    exe_name = "mpv.exe" if os.name == "nt" else "mpv"
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        p = os.path.join(meipass, exe_name)
        if os.path.exists(p):
            return p
    if getattr(sys, "frozen", False):
        p = os.path.join(os.path.dirname(os.path.abspath(sys.executable)), exe_name)
        if os.path.exists(p):
            return p
    return shutil.which("mpv") or exe_name

MPV_EXE = _find_mpv_exe()

def get_pictures_dir():
    base = os.path.join(os.path.expanduser("~"), "Pictures", "Hrishikesh Snapshots")
    os.makedirs(base, exist_ok=True)
    return base

def get_videos_dir():
    base = os.path.join(os.path.expanduser("~"), "Videos", "Hrishikesh_Recordings")
    os.makedirs(base, exist_ok=True)
    return base

def format_time(seconds, show_ms=True):
    if seconds is None or seconds < 0:
        return "00:00.000" if show_ms else "00:00"
    total_ms = int(round(seconds * 1000))
    total_sec, ms = divmod(total_ms, 1000)
    h = total_sec // 3600
    m = (total_sec % 3600) // 60
    s = total_sec % 60
    if show_ms:
        if h > 0:
            return f"{h:02d}:{m:02d}:{s:02d}.{ms:03d}"
        return f"{m:02d}:{s:02d}.{ms:03d}"
    if h > 0:
        return f"{h:02d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"

def parse_timecode(tc_str):
    parts = tc_str.strip().split(":")
    try:
        if len(parts) == 1:
            return float(parts[0])
        if len(parts) == 2:
            return int(parts[0]) * 60 + float(parts[1])
        if len(parts) == 3:
            return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
    except ValueError:
        return None
    return None

def pick_files_native(single=False):
    if platform.system() == "Linux":
        try:
            cmd = ["zenity", "--file-selection", "--title=Select Video File"]
            if not single:
                cmd.extend(["--multiple", "--separator=|"])
            res = subprocess.run(cmd, capture_output=True, text=True)
            if res.returncode == 0 and res.stdout.strip():
                return [p for p in res.stdout.strip().split("|") if p]
            if res.returncode == 1:
                return []
        except FileNotFoundError:
            pass
    if single:
        f = filedialog.askopenfilename(
            title="Select Video File",
            filetypes=[("Video Files", "*.mp4 *.265 *.h265 *.asf *.mkv *.avi *.mov *.ts *.m4v *.webm"), ("All Files", "*.*")],
        )
        return [f] if f else []
    files = filedialog.askopenfilenames(
        title="Select Video Files",
        filetypes=[("Video Files", "*.mp4 *.265 *.h265 *.asf *.mkv *.avi *.mov *.ts *.m4v *.webm"), ("All Files", "*.*")],
    )
    return list(files)

def pick_subtitle_native():
    if platform.system() == "Linux":
        try:
            res = subprocess.run(
                ["zenity", "--file-selection", "--title=Select Subtitle File", "--file-filter=Subtitle Files | *.srt *.ass *.ssa *.vtt *.sub", "--file-filter=All Files | *"],
                capture_output=True, text=True,
            )
            if res.returncode == 0 and res.stdout.strip():
                return res.stdout.strip()
            if res.returncode == 1:
                return None
        except FileNotFoundError:
            pass
    return filedialog.askopenfilename(title="Select Subtitle File", filetypes=[("Subtitle Files", "*.srt *.ass *.ssa *.vtt *.sub"), ("All Files", "*.*")]) or None

def pick_folder_native():
    if platform.system() == "Linux":
        try:
            res = subprocess.run(["zenity", "--file-selection", "--directory", "--title=Select Video Folder"], capture_output=True, text=True)
            if res.returncode == 0 and res.stdout.strip():
                return res.stdout.strip()
            if res.returncode == 1:
                return None
        except FileNotFoundError:
            pass
    return filedialog.askdirectory(title="Select Video Folder") or None

class MpvIpcController:
    def __init__(self, wid, slot_id=0):
        self.wid = wid
        self.slot_id = slot_id
        self.proc = None
        self.req_id = 1
        self.lock = threading.Lock()
        self.ipc_path = rf"\\.\pipe\hrishikesh_mpv_{os.getpid()}_{slot_id}" if os.name == "nt" else f"/tmp/hrishikesh_mpv_{os.getpid()}_{slot_id}.sock"
        self._start_mpv()

    def _start_mpv(self):
        if os.name != "nt" and os.path.exists(self.ipc_path):
            try:
                os.remove(self.ipc_path)
            except Exception:
                pass

        cmd = [
            MPV_EXE, f"--wid={self.wid}", f"--input-ipc-server={self.ipc_path}",
            "--idle=yes", "--stop-screensaver=yes", "--keep-open=yes", "--osc=no", "--cache=yes", "--demuxer-max-bytes=300M", "--demuxer-max-back-bytes=300M",
            "--vo=gpu,direct3d,x11,sdl", "--keepaspect=yes", "--sid=no", "--panscan=0.0",
            "--input-vo-keyboard=no", "--input-cursor=yes", "--hr-seek=yes", "--hr-seek-framedrop=no",
            "--demuxer-lavf-o=analyzeduration=10000000,probesize=10000000", "--hwdec=no",
            "--vd-lavc-show-all=yes", "--sub-auto=fuzzy", "--sub-font-size=42",
            "--screenshot-format=jpg", "--screenshot-jpeg-quality=95",
            "--osd-align-x=right", "--osd-align-y=top", "--osd-font-size=50",
        ]
        cflags = 0x08000000 if os.name == "nt" else 0
        self.proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=cflags)
        for _ in range(80):
            if os.path.exists(self.ipc_path):
                break
            time.sleep(0.05)

    def _send_win_pipe(self, raw_bytes):
        import ctypes
        from ctypes import wintypes
        kernel32 = ctypes.windll.kernel32
        INVALID_HANDLE = wintypes.HANDLE(-1).value
        kernel32.CreateFileW.restype = wintypes.HANDLE
        handle = kernel32.CreateFileW(self.ipc_path, 0x80000000 | 0x40000000, 0, None, 3, 0, None)
        if handle == INVALID_HANDLE:
            return {}
        try:
            written = wintypes.DWORD(0)
            kernel32.WriteFile(handle, raw_bytes, len(raw_bytes), ctypes.byref(written), None)
            buf = bytearray()
            ch = ctypes.create_string_buffer(1)
            read_cnt = wintypes.DWORD(0)
            while True:
                ok = kernel32.ReadFile(handle, ch, 1, ctypes.byref(read_cnt), None)
                if not ok or read_cnt.value == 0:
                    break
                buf.extend(ch.raw)
                if ch.raw == b"\n":
                    break
            return json.loads(buf.decode("utf-8"))
        finally:
            kernel32.CloseHandle(handle)

    def _send(self, payload):
        with self.lock:
            self.req_id += 1
            payload["request_id"] = self.req_id
            raw = (json.dumps(payload) + "\n").encode("utf-8")
            try:
                if os.name == "nt":
                    return self._send_win_pipe(raw)
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                    s.settimeout(0.25)
                    s.connect(self.ipc_path)
                    s.sendall(raw)
                    data = s.recv(4096).splitlines()[0]
                    return json.loads(data.decode("utf-8"))
            except Exception:
                return {}

    def command(self, *args):
        return self._send({"command": list(args)})

    def get_prop(self, name):
        return self._send({"command": ["get_property", name]}).get("data")

    def set_prop(self, name, val):
        return self._send({"command": ["set_property", name, val]})

    def terminate(self):
        try:
            self.command("quit")
        except Exception:
            pass
        if self.proc:
            try:
                self.proc.kill()
                self.proc.wait(timeout=1)
            except Exception:
                pass
        if os.name != "nt" and os.path.exists(self.ipc_path):
            try:
                os.remove(self.ipc_path)
            except Exception:
                pass

class HrishikeshVideoPlayer:
    def __init__(self, root, initial_files=None):
        self.root = root
        self.root.title("Hrishikesh Video player")
        self.root.geometry("1140x690")
        try:
            self.root.state("zoomed") if os.name == "nt" else self.root.attributes("-zoomed", True)
        except Exception:
            pass
        self.root.minsize(860, 540)
        self.root.configure(bg="#121417")
        self._set_app_icon()

        if not os.path.exists(MPV_EXE) and shutil.which(MPV_EXE) is None:
            messagebox.showerror("MPV Engine Missing", f"Could not find mpv executable ({MPV_EXE}).\n\nLinux Mint fix: sudo apt install mpv")
            self.root.destroy()
            return

        self.playlist = []
        self.current_folder = None
        self.current_index = -1
        self.is_fullscreen = False
        self._fs_ui_shown = False
        self.is_seeking = False
        self.playlist_visible = False
        self.grid_mode = False
        self._return_to_grid = False
        self.active_tile = 0
        self.tile_files = [None, None, None, None]
        self.players = [None, None, None, None]
        self.seek_tip = None
        self.current_speed = 1.0
        self.is_paused = False
        self.is_muted = False
        self.is_recording = False
        self.rec_output_path = ""
        self.loop_mode = "all"
        self.sub_visible = True
        self._advancing_next = False
        self.status_var = tk.StringVar(value="Ready \u2014 Drop videos or press Ctrl+O (Press G for 2x2 Grid)")
        self.mpc_time_var = tk.StringVar(value="00:00 / 00:00")

        self._build_menu()
        self._build_ui()
        self.root.update_idletasks()
        self._bind_shortcuts()
        self.root.update()
        self._setup_drag_and_drop()

        if initial_files:
            if len(initial_files) == 1:
                self.root.after(120, lambda p=initial_files[0]: self._load_single_file_with_folder(p))
            else:
                self.current_folder = None
                self.root.after(120, lambda fs=initial_files: self.add_to_playlist(fs, auto_play=True))

        self._poll_status()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _apply_mpv_binds(self, ctrl, slot):
        for btn in ("MBTN_LEFT_DBL", "MOUSE_BTN0_DBL"):
            ctrl.command("keybind", btn, f"set user-data/hr_dbl {slot + 1}")
        for btn in ("MBTN_RIGHT", "MBTN_RIGHT_UP", "MOUSE_BTN2"):
            ctrl.command("keybind", btn, f"set user-data/hr_rclick {slot + 1}")
        ctrl.command("keybind", "ESC", "set user-data/hr_esc 1")

    def _ensure_slot_mpv(self, slot):
        if self.players[slot] is None:
            self.video_frames[slot].update_idletasks()
            wid = self.video_frames[slot].winfo_id()
            ctrl = MpvIpcController(wid, slot_id=slot)
            self._apply_mpv_binds(ctrl, slot)
            self.players[slot] = ctrl
        return self.players[slot]

    @property
    def player(self):
        return self.players[self.active_tile]

    def _active_players(self):
        if self.grid_mode:
            return [p for p in self.players if p is not None]
        p = self.players[self.active_tile]
        return [p] if p is not None else []

    def _find_asset(self, filename):
        meipass = getattr(sys, "_MEIPASS", None)
        here = os.path.dirname(os.path.abspath(__file__))
        for p in (os.path.join(meipass, filename) if meipass else "", os.path.join(here, filename), os.path.expanduser(f"~/Desktop/{filename}")):
            if p and os.path.exists(p):
                return p
        return None

    def _set_app_icon(self):
        try:
            ico_path = self._find_asset("app.ico")
            if ico_path and os.name == "nt":
                self.root.iconbitmap(ico_path)
                return
            logo_path = self._find_asset("logo.png")
            if logo_path and HAS_PIL:
                self._icon_img = ImageTk.PhotoImage(Image.open(logo_path))
                self.root.iconphoto(True, self._icon_img)
        except Exception:
            pass

    def _build_menu(self):
        self.menubar = tk.Menu(self.root, bg="#f0f0f0", fg="#1f2937", activebackground="#0078d7", activeforeground="#ffffff")
        media_menu = tk.Menu(self.menubar, tearoff=0, bg="#ffffff", fg="#1f2937", activebackground="#0078d7", activeforeground="#ffffff")
        media_menu.add_command(label="Open File(s)...          Ctrl+O", command=self.open_files)
        media_menu.add_command(label="Open Folder...           Ctrl+F", command=self.open_folder)
        media_menu.add_separator()
        media_menu.add_command(label="Quit                     Ctrl+Q", command=self._on_close)
        self.menubar.add_cascade(label="Media", menu=media_menu)

        play_menu = tk.Menu(self.menubar, tearoff=0, bg="#ffffff", fg="#1f2937", activebackground="#0078d7", activeforeground="#ffffff")
        play_menu.add_command(label="Play / Pause             Space", command=self.toggle_play)
        play_menu.add_command(label="Stop                     X", command=self.stop_playback)
        play_menu.add_command(label="Previous                 P", command=self.prev_track)
        play_menu.add_command(label="Next                     N", command=self.next_track)
        play_menu.add_separator()
        play_menu.add_command(label="Go To Time (ms)...       Ctrl+G", command=self.goto_time_dialog)
        play_menu.add_separator()
        play_menu.add_command(label="Step Forward 1 Frame     E", command=self.frame_step)
        play_menu.add_command(label="Step Backward 1 Frame    D", command=self.frame_back_step)
        play_menu.add_separator()
        play_menu.add_command(label="Speed Faster             +", command=lambda: self.step_speed(1))
        play_menu.add_command(label="Speed Slower             -", command=lambda: self.step_speed(-1))
        play_menu.add_command(label="Normal Speed (1.0x)      1", command=lambda: self.set_speed(1.0))
        self.menubar.add_cascade(label="Playback", menu=play_menu)

        video_menu = tk.Menu(self.menubar, tearoff=0, bg="#ffffff", fg="#1f2937", activebackground="#0078d7", activeforeground="#ffffff")
        video_menu.add_command(label="2x2 Grid View            G", command=self.toggle_grid_mode)
        video_menu.add_command(label="Fullscreen               F", command=self.toggle_fullscreen)
        video_menu.add_command(label="Take Snapshot (.jpeg)    S", command=self.take_snapshot)
        video_menu.add_command(label="Record Video (.mp4)      C", command=self.toggle_record)
        video_menu.add_separator()
        video_menu.add_command(label="Load Subtitle File...    Ctrl+T", command=self.load_subtitle)
        video_menu.add_command(label="Cycle Subtitle Track     J", command=self.cycle_subtitle)
        video_menu.add_command(label="Toggle Subtitles         V", command=self.toggle_subtitle_visibility)
        video_menu.add_separator()
        video_menu.add_command(label="Toggle Loop              O", command=self.toggle_loop)
        video_menu.add_command(label="Toggle Milliseconds      T", command=self.toggle_milliseconds)
        self.menubar.add_cascade(label="Video", menu=video_menu)

        help_menu = tk.Menu(self.menubar, tearoff=0, bg="#ffffff", fg="#1f2937", activebackground="#0078d7", activeforeground="#ffffff")
        help_menu.add_command(label="Keyboard & Mouse Shortcuts   F1", command=self.show_shortcuts_help)
        help_menu.add_separator()
        help_menu.add_command(label="About Hrishikesh Video Player", command=self.show_about_dialog)
        self.menubar.add_cascade(label="Help", menu=help_menu)
        self.root.config(menu=self.menubar)

    def _build_ui(self):
        self.body = tk.Frame(self.root, bg="#000000")
        self.body.pack(fill="both", expand=True)

        self.grid_container = tk.Frame(self.body, bg="#000000")
        self.grid_container.pack(side="left", fill="both", expand=True)

        self.tile_wrappers, self.tile_headers, self.tile_labels, self.video_frames = [], [], [], []
        for i in range(4):
            wrap = tk.Frame(self.grid_container, bg="#000000", highlightthickness=2, highlightbackground="#0078d7" if i == 0 else "#1e293b")
            hdr = tk.Frame(wrap, bg="#1e293b", height=22)
            lbl = tk.Label(hdr, text=f"CAM {i + 1}: Empty", font=("Segoe UI", 8, "bold"), bg="#1e293b", fg="#e2e8f0", anchor="w", padx=6)
            lbl.pack(side="left", fill="x", expand=True)
            tk.Button(hdr, text="X", font=("Segoe UI", 8, "bold"), bg="#dc2626", fg="#ffffff", relief="flat", padx=6, pady=0, command=lambda idx=i: self._close_tile(idx)).pack(side="right", padx=2, pady=1)

            vframe = tk.Frame(wrap, bg="#000000")
            vframe.pack(fill="both", expand=True)

            for widget in (wrap, hdr, lbl, vframe):
                widget.bind("<Button-1>", lambda e, idx=i: self._select_tile(idx))
                widget.bind("<Double-Button-1>", lambda e, idx=i: self._expand_tile_fs(idx))
                widget.bind("<Button-3>", lambda e, idx=i: self._close_tile(idx))

            self.tile_wrappers.append(wrap)
            self.tile_headers.append(hdr)
            self.tile_labels.append(lbl)
            self.video_frames.append(vframe)

        self._apply_layout()

        self.sidebar = tk.Frame(self.body, bg="#f0f0f0", width=290)
        self.sidebar.pack_propagate(False)
        sb_hdr = tk.Frame(self.sidebar, bg="#e2e8f0", padx=10, pady=8)
        sb_hdr.pack(fill="x")
        tk.Label(sb_hdr, text="Playlist", font=("Segoe UI", 10, "bold"), bg="#e2e8f0", fg="#111827").pack(side="left")
        tk.Button(sb_hdr, text="Clear", font=("Segoe UI", 8), bg="#cbd5e1", fg="#111827", relief="flat", padx=8, command=self.clear_playlist).pack(side="right")
        tk.Button(sb_hdr, text="+ Folder", font=("Segoe UI", 8, "bold"), bg="#0078d7", fg="#ffffff", relief="flat", padx=8, command=self.open_folder).pack(side="right", padx=(0, 6))

        list_wrap = tk.Frame(self.sidebar, bg="#f0f0f0")
        list_wrap.pack(fill="both", expand=True, padx=6, pady=6)
        self.listbox = tk.Listbox(list_wrap, bg="#ffffff", fg="#111827", selectbackground="#0078d7", selectforeground="#ffffff", font=("Segoe UI", 9), borderwidth=1, relief="solid", highlightthickness=0, activestyle="none")
        sb_scroll = ttk.Scrollbar(list_wrap, orient="vertical", command=self.listbox.yview)
        self.listbox.configure(yscrollcommand=sb_scroll.set)
        self.listbox.pack(side="left", fill="both", expand=True)
        sb_scroll.pack(side="right", fill="y")
        self.listbox.bind("<Double-Button-1>", self._on_playlist_double_click)

        self.status_bar = tk.Frame(self.root, bg="#e5e7eb", padx=10, pady=3)
        self.status_bar.pack(fill="x", side="bottom")
        tk.Label(self.status_bar, textvariable=self.status_var, font=("Segoe UI", 9), bg="#e5e7eb", fg="#374151", anchor="w").pack(side="left", fill="x", expand=True)

        self.controls = tk.Frame(self.root, bg="#f0f0f0", padx=12, pady=6)
        self.controls.pack(fill="x", side="bottom")

        t_row = tk.Frame(self.controls, bg="#f0f0f0")
        t_row.pack(fill="x", pady=(0, 6))
        self.lbl_cur = tk.Label(t_row, text="00:00", font=("Consolas", 9, "bold"), bg="#f0f0f0", fg="#111827", width=11, cursor="hand2")
        self.lbl_cur.pack(side="left")
        self.lbl_cur.bind("<Button-1>", lambda e: self.goto_time_dialog())

        self.seek_var = tk.DoubleVar(value=0.0)
        self.seek_slider = tk.Canvas(t_row, height=16, bg="#f0f0f0", highlightthickness=0, cursor="hand2")
        self.seek_slider.pack(side="left", fill="x", expand=True, padx=8)
        self.seek_slider.bind("<Configure>", lambda e: self._draw_seek_bar())
        self.seek_slider.bind("<ButtonPress-1>", self._on_seek_press)
        self.seek_slider.bind("<B1-Motion>", self._on_seek_drag)
        self.seek_slider.bind("<ButtonRelease-1>", self._on_seek_release)
        self.seek_slider.bind("<Motion>", self._on_seek_hover)
        self.seek_slider.bind("<Leave>", self._hide_seek_tooltip)

        self.lbl_tot = tk.Label(t_row, text="00:00.000", font=("Consolas", 9, "bold"), bg="#f0f0f0", fg="#374151", width=11)
        self.lbl_tot.pack(side="right")

        b_row = tk.Frame(self.controls, bg="#f0f0f0")
        b_row.pack(fill="x")
        btn_style = dict(font=("Segoe UI", 9, "bold"), bg="#e2e8f0", fg="#111827", activebackground="#cbd5e1", activeforeground="#000000", relief="flat", padx=8, pady=4, bd=0)

        self.btn_play = tk.Button(b_row, text="\u25b6 Play", width=8, bg="#0078d7", fg="#ffffff", activebackground="#005a9e", activeforeground="#ffffff", font=("Segoe UI", 9, "bold"), relief="flat", pady=4, command=self.toggle_play)
        self.btn_play.pack(side="left", padx=(0, 5))
        tk.Button(b_row, text="|<", **btn_style, command=self.prev_track).pack(side="left", padx=2)
        tk.Button(b_row, text="<< -5s", **btn_style, command=lambda: self.seek_relative(-5)).pack(side="left", padx=2)
        tk.Button(b_row, text="\u23f9 Stop", **btn_style, command=self.stop_playback).pack(side="left", padx=2)
        tk.Button(b_row, text="+5s >>", **btn_style, command=lambda: self.seek_relative(5)).pack(side="left", padx=2)
        tk.Button(b_row, text=">|", **btn_style, command=self.next_track).pack(side="left", padx=2)
        tk.Button(b_row, text="Step >||", **btn_style, command=self.frame_step).pack(side="left", padx=(6, 2))
        tk.Button(b_row, text="\U0001f4f7 Snap", **btn_style, command=self.take_snapshot).pack(side="left", padx=2)

        self.btn_rec = tk.Button(b_row, text="\u23fa Rec", font=("Segoe UI", 9, "bold"), bg="#fee2e2", fg="#dc2626", relief="flat", padx=8, pady=4, bd=0, command=self.toggle_record)
        self.btn_rec.pack(side="left", padx=2)
        self.btn_loop = tk.Button(b_row, text="\U0001f501 All", font=("Segoe UI", 9, "bold"), bg="#16a34a", fg="#ffffff", relief="flat", padx=8, pady=4, bd=0, command=self.toggle_loop)
        self.btn_loop.pack(side="left", padx=2)
        self.btn_sub = tk.Button(b_row, text="\U0001f4ac Sub", **btn_style, command=self.cycle_subtitle)
        self.btn_sub.pack(side="left", padx=2)

        spd_frame = tk.Frame(b_row, bg="#f0f0f0")
        spd_frame.pack(side="left", padx=(8, 0))
        tk.Button(spd_frame, text="\u2796", **btn_style, command=lambda: self.step_speed(-1)).pack(side="left", padx=1)
        self.btn_speed_lbl = tk.Button(spd_frame, text="1.0x", font=("Segoe UI", 9, "bold"), bg="#0078d7", fg="#ffffff", relief="flat", padx=8, pady=4, command=lambda: self.set_speed(1.0))
        self.btn_speed_lbl.pack(side="left", padx=2)
        tk.Button(spd_frame, text="\u2795", **btn_style, command=lambda: self.step_speed(1)).pack(side="left", padx=1)

        tk.Button(b_row, text="\u26f6 Full", **btn_style, command=self.toggle_fullscreen).pack(side="right", padx=(4, 0))
        tk.Button(b_row, text="\u2630 List", **btn_style, command=self.toggle_playlist).pack(side="right", padx=2)
        self.btn_grid = tk.Button(b_row, text="\u229e Grid", **btn_style, command=self.toggle_grid_mode)
        self.btn_grid.pack(side="right", padx=2)
        self.vol_var = tk.IntVar(value=100)
    def _repaint_video_surface(self):
        try:
            if self.playlist_visible:
                return
            if not hasattr(self, "_repaint_shim"):
                self._repaint_shim = tk.Frame(self.body, bg="#000000", width=2)
            self._repaint_shim.pack(side="right", fill="y")
            self.root.after(60, self._repaint_shim.pack_forget)
        except Exception:
            pass

    def _tile_under_cursor(self):
        px, py = self.root.winfo_pointerxy()
        for i, wrap in enumerate(self.tile_wrappers):
            if wrap.winfo_ismapped():
                x1, y1 = wrap.winfo_rootx(), wrap.winfo_rooty()
                if x1 <= px <= x1 + wrap.winfo_width() and y1 <= py <= y1 + wrap.winfo_height():
                    return i
        return -1

    def _select_tile(self, idx):
        self.active_tile = idx
        self._refresh_tile_highlights()

    def _close_tile(self, idx):
        self.tile_files[idx] = None
        self.tile_labels[idx].config(text=f"CAM {idx + 1}: Empty")
        if self.players[idx] is not None:
            self.players[idx].command("stop")
        self.status_var.set(f"Closed CAM {idx + 1}")
        self.root.after(80, self._repaint_video_surface)

    def _expand_tile_fs(self, idx):
        self.active_tile = idx
        self._refresh_tile_highlights()
        if self.grid_mode:
            self._return_to_grid = True
            self.grid_mode = False
            self.btn_grid.config(bg="#e2e8f0", fg="#111827")
            self._apply_layout()
        if not self.is_fullscreen:
            self.toggle_fullscreen()
        self.root.after(120, self._repaint_video_surface)

    def _apply_layout(self):
        for w in self.tile_wrappers:
            w.grid_forget()
        for r in range(2):
            self.grid_container.grid_rowconfigure(r, weight=0)
            self.grid_container.grid_columnconfigure(r, weight=0)

        if self.grid_mode:
            for i in range(4):
                r, c = divmod(i, 2)
                self.tile_headers[i].pack(side="top", fill="x", before=self.video_frames[i])
                self.tile_wrappers[i].config(highlightthickness=2)
                self.tile_wrappers[i].grid(row=r, column=c, sticky="nsew", padx=1, pady=1)
            self.grid_container.grid_rowconfigure(0, weight=1)
            self.grid_container.grid_rowconfigure(1, weight=1)
            self.grid_container.grid_columnconfigure(0, weight=1)
            self.grid_container.grid_columnconfigure(1, weight=1)
        else:
            for i in range(4):
                self.tile_headers[i].pack_forget()
                self.tile_wrappers[i].config(highlightthickness=0)
            if self.current_index >= 0 or self.tile_files[self.active_tile]:
                self.tile_wrappers[self.active_tile].grid(row=0, column=0, sticky="nsew")
            self.grid_container.grid_rowconfigure(0, weight=1)
            self.grid_container.grid_columnconfigure(0, weight=1)

        self._refresh_tile_highlights()

    def _refresh_tile_highlights(self):
        for i in range(4):
            is_sel = (i == self.active_tile)
            if self.grid_mode:
                self.tile_wrappers[i].config(highlightbackground="#0078d7" if is_sel else "#334155")
                self.tile_headers[i].config(bg="#0078d7" if is_sel else "#1e293b")
                self.tile_labels[i].config(bg="#0078d7" if is_sel else "#1e293b", fg="#ffffff")
            if self.players[i] is not None:
                self.players[i].set_prop("mute", self.is_muted or (self.grid_mode and not is_sel))

    def toggle_grid_mode(self):
        self.grid_mode = not self.grid_mode
        self._return_to_grid = False
        if self.grid_mode:
            self.btn_grid.config(bg="#0078d7", fg="#ffffff")
            self._apply_layout()
            self.root.update_idletasks()
            for slot in range(4):
                self._ensure_slot_mpv(slot)
            # Keep only current video in CAM 1; leave CAM 2, 3, 4 empty for user selection
            cur_fp = self.tile_files[self.active_tile]
            if not cur_fp and 0 <= self.current_index < len(self.playlist):
                cur_fp = self.playlist[self.current_index]
            self.active_tile = 0
            for slot in range(4):
                if slot == 0 and cur_fp:
                    if self.tile_files[0] != cur_fp:
                        self._load_file_into_slot(0, cur_fp)
                else:
                    self._close_tile(slot)
            self._refresh_tile_highlights()
            self.status_var.set("2x2 Grid Active (CAM 1 loaded; select CAM 2-4 and press Ctrl+O or pick from List)")
        else:
            self.btn_grid.config(bg="#e2e8f0", fg="#111827")
            for s_idx, p_inst in enumerate(self.players):
                if p_inst is not None and s_idx != self.active_tile:
                    p_inst.set_prop("pause", True)
            self._apply_layout()
            self.root.after(100, self._repaint_video_surface)
            if self.tile_files[self.active_tile] and self.tile_files[self.active_tile] in self.playlist:
                self.current_index = self.playlist.index(self.tile_files[self.active_tile])
                self.listbox.selection_clear(0, "end")
                self.listbox.selection_set(self.current_index)
                self.listbox.see(self.current_index)
            self._update_status_tag()

    def _populate_grid_from_playlist(self):
        if not self.playlist:
            return
        cur_fp = self.tile_files[self.active_tile]
        if not cur_fp and 0 <= self.current_index < len(self.playlist):
            cur_fp = self.playlist[self.current_index]
            self._load_file_into_slot(self.active_tile, cur_fp)

        base_idx = self.playlist.index(cur_fp) if (cur_fp in self.playlist) else max(0, self.current_index)
        next_offset = 1
        for slot in range(4):
            if slot == self.active_tile:
                continue
            target_idx = (base_idx + next_offset) % len(self.playlist)
            next_offset += 1
            fp = self.playlist[target_idx]
            if self.tile_files[slot] != fp:
                self._load_file_into_slot(slot, fp)

    def _load_file_into_slot(self, slot, filepath):
        if not self.grid_mode:
            self.tile_wrappers[slot].grid(row=0, column=0, sticky="nsew")
        p = self._ensure_slot_mpv(slot)
        self.tile_files[slot] = filepath
        self.tile_labels[slot].config(text=f"CAM {slot + 1}: {os.path.basename(filepath)}")
        p.command("loadfile", filepath, "replace")
        self._apply_mpv_binds(p, slot)
        p.set_prop("pause", self.is_paused)
        p.set_prop("speed", self.current_speed)
        p.set_prop("mute", self.is_muted or (self.grid_mode and slot != self.active_tile))
        self.root.after(150, self._repaint_video_surface)

    def _bind_shortcuts(self):
        self.root.bind("<space>", lambda e: self.toggle_play())
        self.root.bind("<x>", lambda e: self.stop_playback())
        self.root.bind("<X>", lambda e: self.stop_playback())
        self.root.bind("<Left>", lambda e: self.seek_relative(-5))
        self.root.bind("<Right>", lambda e: self.seek_relative(5))
        self.root.bind("<Shift-Left>", lambda e: self.seek_relative(-1))
        self.root.bind("<Shift-Right>", lambda e: self.seek_relative(1))
        self.root.bind("<e>", lambda e: self.frame_step())
        self.root.bind("<E>", lambda e: self.frame_step())
        self.root.bind("<d>", lambda e: self.frame_back_step())
        self.root.bind("<D>", lambda e: self.frame_back_step())
        self.root.bind("<g>", lambda e: self.toggle_grid_mode())
        self.root.bind("<G>", lambda e: self.toggle_grid_mode())
        self.root.bind("<f>", lambda e: self.toggle_fullscreen())
        self.root.bind("<F>", lambda e: self.toggle_fullscreen())
        self.root.bind_all("<Escape>", lambda e: self.exit_fullscreen())
        self.root.bind("<s>", lambda e: self.take_snapshot())
        self.root.bind("<S>", lambda e: self.take_snapshot())
        self.root.bind("<c>", lambda e: self.toggle_record())
        self.root.bind("<C>", lambda e: self.toggle_record())
        self.root.bind("<j>", lambda e: self.cycle_subtitle())
        self.root.bind("<J>", lambda e: self.cycle_subtitle())
        self.root.bind("<v>", lambda e: self.toggle_subtitle_visibility())
        self.root.bind("<V>", lambda e: self.toggle_subtitle_visibility())
        self.root.bind("<m>", lambda e: self.toggle_mute())
        self.root.bind("<M>", lambda e: self.toggle_mute())
        self.root.bind("<l>", lambda e: self.toggle_playlist())
        self.root.bind("<L>", lambda e: self.toggle_playlist())
        self.root.bind("<Control-p>", lambda e: self.toggle_playlist())
        self.root.bind("<o>", lambda e: self.toggle_loop())
        self.root.bind("<O>", lambda e: self.toggle_loop())
        self.root.bind_all("<t>", lambda e: self.toggle_milliseconds())
        self.root.bind_all("<T>", lambda e: self.toggle_milliseconds())
        self.root.bind("<n>", lambda e: self.next_track())
        self.root.bind("<N>", lambda e: self.next_track())
        self.root.bind("<p>", lambda e: self.prev_track())
        self.root.bind("<P>", lambda e: self.prev_track())
        self.root.bind("<plus>", lambda e: self.step_speed(1))
        self.root.bind("<equal>", lambda e: self.step_speed(1))
        self.root.bind("<KP_Add>", lambda e: self.step_speed(1))
        self.root.bind("<minus>", lambda e: self.step_speed(-1))
        self.root.bind("<KP_Subtract>", lambda e: self.step_speed(-1))
        self.root.bind("<1>", lambda e: self.set_speed(1.0))
        self.root.bind("<Control-o>", lambda e: self.open_files())
        self.root.bind("<Control-f>", lambda e: self.open_folder())
        self.root.bind("<Control-g>", lambda e: self.goto_time_dialog())
        self.root.bind("<Control-t>", lambda e: self.load_subtitle())
        self.root.bind("<F1>", lambda e: self.show_shortcuts_help())
        self.root.bind("<Control-q>", lambda e: self._on_close())

    def _setup_drag_and_drop(self):
        if HAS_DND:
            for widget in [self.root, self.body, self.grid_container, self.sidebar, self.listbox, self.controls, self.status_bar] + self.video_frames + self.tile_wrappers + self.tile_headers + self.tile_labels:
                try:
                    pass
                except Exception:
                    pass
                try:
                    widget.drop_target_register(DND_FILES)
                    widget.dnd_bind("<<Drop>>", self._on_drop_files)
                except Exception:
                    pass

    def _on_drop_files(self, event):
        raw = event.data or ""
        paths = []
        buf = ""
        in_brace = False
        for ch in raw:
            if ch == "{":
                in_brace = True
            elif ch == "}":
                in_brace = False
                if buf:
                    paths.append(buf)
                    buf = ""
            elif ch == " " and not in_brace:
                if buf:
                    paths.append(buf)
                    buf = ""
            else:
                buf += ch
        if buf:
            paths.append(buf)
        self._ingest_dropped_paths(paths)

    def _ingest_dropped_paths(self, paths):
        videos, subs = [], []
        for p in paths:
            p = p.strip()
            if os.path.isdir(p):
                videos.extend(self._scan_folder_videos(p))
            elif os.path.isfile(p):
                if p.lower().endswith(VIDEO_EXTS):
                    videos.append(p)
                elif p.lower().endswith(SUB_EXTS):
                    subs.append(p)
        if videos:
            if self.grid_mode and len(videos) == 1 and not any(os.path.isdir(p.strip()) for p in paths):
                target_slot = self._tile_under_cursor()
                if target_slot < 0:
                    target_slot = self.active_tile
                self.active_tile = target_slot
                abs_fp = os.path.abspath(videos[0])
                self._load_file_into_slot(target_slot, abs_fp)
                self.add_to_playlist([abs_fp], auto_play=False)
                self._refresh_tile_highlights()
            elif len(videos) == 1 and not any(os.path.isdir(p.strip()) for p in paths):
                self.current_folder = None; self.root.after(50, lambda fp=videos[0]: self._load_single_file_with_folder(fp))
            else:
                self.current_folder = None
                self.add_to_playlist(videos, auto_play=True)
                if self.grid_mode:
                    self._populate_grid_from_playlist()
        for sub_path in subs:
            self._apply_subtitle_file(sub_path)

    def _rebind_dnd_after_dialog(self):
        if HAS_DND:
            for w in (self.root, self.controls, self.status_bar, self.sidebar, self.listbox):
                try:
                    w.drop_target_unregister()
                except Exception:
                    pass
                try:
                    w.drop_target_register(DND_FILES)
                    w.dnd_bind("<<Drop>>", self._on_drop_files)
                except Exception:
                    pass

    def open_files(self):
        paths = pick_files_native()
        self.root.after(150, self._rebind_dnd_after_dialog)
        if not paths:
            return
        if self.grid_mode and len(paths) == 1:
            fp = os.path.abspath(paths[0])
            self._load_file_into_slot(self.active_tile, fp)
            self.add_to_playlist([fp], auto_play=False)
            return
        self.root.focus_force()
        self.root.after(150, self._rebind_dnd_after_dialog)
        if len(paths) == 1:
            self.current_folder = None
            self.root.after(50, lambda p=paths[0]: self._load_single_file_with_folder(p))
        else:
            self.current_folder = None
            self.add_to_playlist(paths, auto_play=(self.current_index == -1))
            if self.grid_mode:
                self._populate_grid_from_playlist()

    def open_folder(self):
        folder = pick_folder_native()
        self.root.after(150, self._rebind_dnd_after_dialog)
        if not folder:
            return
        found = self._scan_folder_videos(folder)
        if not found:
            messagebox.showinfo("No Videos Found", "No video files found in that folder.")
            return
        self.current_folder = None
        self.add_to_playlist(found, auto_play=(self.current_index == -1))


    def goto_time_dialog(self):
        if self.current_index < 0 or not self.player:
            return
        cur = self.player.get_prop("time-pos") or 0.0
        val = simpledialog.askstring("Go To Time", "Enter timestamp (MM:SS.mmm or HH:MM:SS.mmm):", initialvalue=format_time(cur, show_ms=True), parent=self.root)
        if val:
            sec = parse_timecode(val)
            if sec is not None and sec >= 0:
                for p in self._active_players():
                    p.command("seek", sec, "absolute+exact")

    def load_subtitle(self):
        if self.current_index < 0:
            messagebox.showinfo("No Video Loaded", "Play a video first before loading a subtitle file.")
            return
        sub_path = pick_subtitle_native()
        if sub_path:
            self._apply_subtitle_file(sub_path)

    def _apply_subtitle_file(self, sub_path):
        if self.current_index >= 0 and os.path.isfile(sub_path) and self.player:
            if self.player.command("sub-add", sub_path, "select").get("error") == "success":
                self.sub_visible = True
                self.player.set_prop("sub-visibility", True)
                self._refresh_sub_button()
                self.status_var.set(f"Loaded subtitle: {os.path.basename(sub_path)}")

    def cycle_subtitle(self):
        if self.current_index < 0 or not self.player:
            return
        tracks = self.player.get_prop("track-list") or []
        sub_ids = [t.get("id") for t in tracks if t.get("type") == "sub"]
        if not sub_ids:
            self.load_subtitle()
            return
        cur = self.player.get_prop("sid")
        if not cur or cur == "no" or cur not in sub_ids:
            next_sid = sub_ids[0]
        else:
            idx = sub_ids.index(cur)
            next_sid = sub_ids[idx + 1] if idx + 1 < len(sub_ids) else "no"
        self.player.set_prop("sid", next_sid)
        self.sub_visible = next_sid != "no"
        self.player.set_prop("sub-visibility", self.sub_visible)
        self._refresh_sub_button()

    def toggle_subtitle_visibility(self):
        if self.current_index < 0 or not self.player:
            return
        self.sub_visible = not self.sub_visible
        self.player.set_prop("sub-visibility", self.sub_visible)
        self._refresh_sub_button()

    def _refresh_sub_button(self):
        if not self.player:
            return
        sid = self.player.get_prop("sid")
        if sid and sid != "no" and self.sub_visible:
            self.btn_sub.config(text=f"\U0001f4ac #{sid}", bg="#0078d7", fg="#ffffff")
        else:
            self.btn_sub.config(text="\U0001f4ac Off", bg="#e2e8f0", fg="#111827")

    def _scan_folder_videos(self, folder):
        all_files = []
        for dp, _, fns in os.walk(folder):
            for fn in sorted(fns):
                if fn.lower().endswith(VIDEO_EXTS):
                    all_files.append(os.path.join(dp, fn))
        if not all_files:
            return []
        exts = [os.path.splitext(p)[1].lower() for p in all_files]
        chosen_ext = ".mp4" if ".mp4" in exts else max(set(exts), key=exts.count)
        return [p for p in all_files if p.lower().endswith(chosen_ext)]

    def _load_single_file_with_folder(self, filepath):
        filepath = os.path.abspath(filepath)
        folder = os.path.dirname(filepath)
        target_ext = os.path.splitext(filepath)[1].lower()
        if self.current_folder == folder and filepath in self.playlist:
            self.play_index(self.playlist.index(filepath))
            return
        siblings = []
        try:
            for fn in sorted(os.listdir(folder)):
                full_p = os.path.join(folder, fn)
                if os.path.isfile(full_p) and fn.lower().endswith(target_ext):
                    siblings.append(full_p)
        except Exception:
            siblings = [filepath]
        if filepath not in siblings:
            siblings.insert(0, filepath)
        self.playlist.clear()
        self.listbox.delete(0, "end")
        self.current_folder = folder
        self.add_to_playlist(siblings, auto_play=False)
        self.play_index(self.playlist.index(filepath))

    def add_to_playlist(self, paths, auto_play=False):
        start_idx = len(self.playlist)
        for p in paths:
            if os.path.isfile(p) and p.lower().endswith(VIDEO_EXTS) and p not in self.playlist:
                self.playlist.append(p)
                self.listbox.insert("end", f"  {len(self.playlist)}. {os.path.basename(p)}")
        if auto_play and len(self.playlist) > start_idx:
            self.play_index(start_idx)

    def clear_playlist(self):
        self.stop_playback()
        self.playlist.clear()
        self.current_folder = None
        self.listbox.delete(0, "end")
        self.current_index = -1
        for i in range(4):
            self.tile_files[i] = None
            self.tile_labels[i].config(text=f"CAM {i + 1}: Empty")

    def play_index(self, idx):
        if idx < 0 or idx >= len(self.playlist):
            return
        if self.is_recording:
            self._stop_recording()
        self.current_index = idx
        filepath = self.playlist[idx]
        self.listbox.selection_clear(0, "end")
        self.listbox.selection_set(idx)
        self.listbox.see(idx)

        self.is_paused = False
        self.sub_visible = True
        self._advancing_next = False
        self._load_file_into_slot(self.active_tile, filepath)


        self.btn_play.config(text="\u23f8 Pause", bg="#d97706")
        self.root.title(f"{os.path.basename(filepath)} \u2014 Hrishikesh Video player")
        self.status_var.set(f"Playing [{idx + 1}/{len(self.playlist)}] ({self.current_speed:g}x): {filepath}")
        self.root.after(400, self._refresh_sub_button)

    def _on_playlist_double_click(self, event):
        sel = self.listbox.curselection()
        if sel:
            self.play_index(sel[0])

    def toggle_play(self):
        if self.current_index == -1 and self.playlist:
            self.play_index(0)
            return
        self.is_paused = not self.is_paused
        for p in self._active_players():
            p.set_prop("pause", self.is_paused)
        self.btn_play.config(text="\u25b6 Play" if self.is_paused else "\u23f8 Pause", bg="#0078d7" if self.is_paused else "#d97706")

    def stop_playback(self):
        if self.is_recording:
            self._stop_recording()
        for p in self.players:
            if p is not None:
                p.command("stop")
        self.is_paused = False
        self.btn_play.config(text="\u25b6 Play", bg="#0078d7")
        self.btn_sub.config(text="\U0001f4ac Sub", bg="#e2e8f0", fg="#111827")
        self.seek_var.set(0.0)
        self._draw_seek_bar()
        self.lbl_cur.config(text="00:00.000")
        self.mpc_time_var.set("00:00.000 / 00:00.000")
        self.status_var.set("Playback Stopped (Press Space to Play)")

    def prev_track(self):
        step = 4 if self.grid_mode else 1
        if self.current_index > 0:
            self.play_index(max(0, self.current_index - step))

    def next_track(self):
        step = 4 if self.grid_mode else 1
        if self.current_index + step < len(self.playlist):
            self.play_index(self.current_index + step)
        elif not self.grid_mode and self.current_index + 1 < len(self.playlist):
            self.play_index(self.current_index + 1)

    def seek_relative(self, delta):
        for p in self._active_players():
            p.command("seek", delta, "relative+exact")

    def frame_step(self):
        for p in self._active_players():
            p.command("frame-step")
        self.is_paused = True
        self.btn_play.config(text="\u25b6 Play", bg="#0078d7")

    def frame_back_step(self):
        for p in self._active_players():
            p.command("frame-back-step")
        self.is_paused = True
        self.btn_play.config(text="\u25b6 Play", bg="#0078d7")

    def step_speed(self, direction):
        cur = min(SPEED_STEPS, key=lambda x: abs(x - self.current_speed))
        idx = max(0, min(len(SPEED_STEPS) - 1, SPEED_STEPS.index(cur) + direction))
        self.set_speed(SPEED_STEPS[idx])

    def set_speed(self, spd):
        self.current_speed = spd
        for p in self.players:
            if p is not None:
                p.set_prop("speed", spd)
        if self.player:
            self.player.command("show-text", f"Speed: {spd:.2f}x", 1500)
        self.btn_speed_lbl.config(text=f"{spd:g}x", bg="#0078d7" if spd == 1.0 else "#d97706")
        self._update_status_tag()

    def _update_status_tag(self):
        if 0 <= self.current_index < len(self.playlist):
            fp = self.playlist[self.current_index]
            self.status_var.set(f"Playing [{self.current_index + 1}/{len(self.playlist)}] ({self.current_speed:g}x): {fp}")

    def _draw_seek_bar(self):
        c = self.seek_slider
        c.delete("all")
        w = max(1, c.winfo_width())
        h = max(1, c.winfo_height())
        cy = h // 2
        pct = max(0.0, min(100.0, self.seek_var.get())) / 100.0
        fill_x = int(w * pct)
        c.create_rectangle(0, cy - 3, w, cy + 3, fill="#cbd5e1", outline="#94a3b8", width=1)
        if fill_x > 0:
            c.create_rectangle(0, cy - 3, fill_x, cy + 3, fill="#0078d7", outline="")
        tx = max(5, min(w - 5, fill_x))
        c.create_oval(tx - 5, cy - 5, tx + 5, cy + 5, fill="#0078d7", outline="#ffffff", width=1)

    def _on_seek_press(self, event):
        if not self.player:
            return "break"
        self.is_seeking = True
        w = max(1, self.seek_slider.winfo_width())
        ratio = max(0.0, min(1.0, event.x / w))
        self.seek_var.set(ratio * 100.0)
        self._draw_seek_bar()
        dur = self.player.get_prop("duration")
        for p in self._active_players():
            if dur and dur > 0:
                p.command("seek", ratio * dur, "absolute+exact")
            else:
                p.command("seek", ratio * 100.0, "absolute-percent")
        return "break"

    def _on_seek_drag(self, event):
        w = max(1, self.seek_slider.winfo_width())
        ratio = max(0.0, min(1.0, event.x / w))
        self.seek_var.set(ratio * 100.0)
        self._draw_seek_bar()
        self._on_seek_hover(event)
        return "break"

    def _on_seek_release(self, event):
        if not self.player:
            return "break"
        w = max(1, self.seek_slider.winfo_width())
        ratio = max(0.0, min(1.0, event.x / w))
        self.seek_var.set(ratio * 100.0)
        self._draw_seek_bar()
        dur = self.player.get_prop("duration")
        for p in self._active_players():
            if dur and dur > 0:
                p.command("seek", ratio * dur, "absolute+exact")
            else:
                p.command("seek", ratio * 100.0, "absolute-percent")
        self.is_seeking = False
        return "break"

    def _on_seek_hover(self, event):
        if not self.player:
            return
        dur = self.player.get_prop("duration")
        if not dur or dur <= 0:
            return
        w = max(1, self.seek_slider.winfo_width())
        ratio = max(0.0, min(1.0, event.x / w))
        txt = format_time(ratio * dur, show_ms=getattr(self, "show_ms", False))
        if self.seek_tip is None or not self.seek_tip.winfo_exists():
            self.seek_tip = tk.Toplevel(self.root)
            self.seek_tip.wm_overrideredirect(True)
            self.seek_tip.attributes("-topmost", True)
            self._seek_tip_lbl = tk.Label(self.seek_tip, text=txt, font=("Consolas", 9, "bold"), bg="#f8fafc", fg="#0f172a", padx=6, pady=2, relief="solid", bd=1)
            self._seek_tip_lbl.pack()
        else:
            self._seek_tip_lbl.config(text=txt)
        self.seek_tip.wm_geometry(f"+{event.x_root - 28}+{self.seek_slider.winfo_rooty() - 28}")

    def _hide_seek_tooltip(self, event=None):
        if self.seek_tip is not None and self.seek_tip.winfo_exists():
            self.seek_tip.destroy()
            self.seek_tip = None

    def _on_volume_change(self, val):
        if self.player:
            self.player.set_prop("volume", int(float(val)))

    def toggle_mute(self):
        self.is_muted = not self.is_muted
        self._refresh_tile_highlights()

    def toggle_fullscreen(self):
        self.is_fullscreen = not self.is_fullscreen
        self.root.attributes("-fullscreen", self.is_fullscreen)
        if self.player:
            self.player.set_prop("fullscreen", self.is_fullscreen)
        if self.is_fullscreen:
            self.root.config(menu="")
            if self.playlist_visible:
                self.sidebar.pack_forget()
            self.controls.pack_forget()
            self.status_bar.pack_forget()
            self._fs_ui_shown = False
        else:
            self._restore_normal_ui()

    def exit_fullscreen(self):
        if self.is_fullscreen:
            self.is_fullscreen = False
            self.root.attributes("-fullscreen", False)
            if self.player:
                self.player.set_prop("fullscreen", False)
            self._restore_normal_ui()

    def _restore_normal_ui(self):
        self.root.config(menu=self.menubar)
        self.status_bar.pack(fill="x", side="bottom")
        self.controls.pack(fill="x", side="bottom")
        if getattr(self, "_return_to_grid", False):
            self._return_to_grid = False
            self.grid_mode = True
            self.btn_grid.config(bg="#0078d7", fg="#ffffff")
            self._apply_layout()
            self.root.after(120, self._repaint_video_surface)
        if self.playlist_visible:
            self.sidebar.pack(side="right", fill="y")
        self._fs_ui_shown = False

    def toggle_playlist(self):
        if self.playlist_visible:
            self.sidebar.pack_forget()
            self.playlist_visible = False
        else:
            self.sidebar.pack(side="right", fill="y")
            self.playlist_visible = True

    def take_snapshot(self):
        if self.current_index < 0 or not self.player:
            return
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        cam_tag = f"_cam{self.active_tile + 1}" if self.grid_mode else ""
        out_path = os.path.join(get_pictures_dir(), f"snapshot_{ts}{cam_tag}.jpg")
        self.player.command("screenshot-to-file", out_path, "video")
        self.status_var.set(f"Snapshot saved: {out_path}")

    def toggle_record(self):
        if self.current_index < 0 or not self.player:
            return
        if self.is_recording:
            self._stop_recording()
        else:
            pos = self.player.get_prop("time-pos")
            if pos is None:
                return
            self.rec_start_pos = float(pos)
            ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            self.rec_output_path = os.path.join(get_videos_dir(), f"recording_{ts}.mp4").replace("\\", "/")
            self.is_recording = True
            self.btn_rec.config(text="\u23f9 Stop Rec", bg="#dc2626", fg="#ffffff")
            self.status_var.set(f"Recording started at {format_time(self.rec_start_pos)}...")

    def _stop_recording(self):
        end_pos = self.player.get_prop("time-pos") if self.player else None
        self.is_recording = False
        self.btn_rec.config(text="\u23fa Rec", bg="#fee2e2", fg="#dc2626")
        if self.rec_output_path and end_pos is not None and float(end_pos) > getattr(self, "rec_start_pos", 0.0):
            res = self.player.command("dump-cache", self.rec_start_pos, float(end_pos), self.rec_output_path)
            if res.get("error") == "success":
                self.status_var.set(f"Recording saved: {self.rec_output_path}")
            else:
                self.status_var.set(f"Record failed: {res.get('error', 'unknown error')}")

    def toggle_loop(self):
        modes = ["all", "off", "one"]
        self.loop_mode = modes[(modes.index(self.loop_mode) + 1) % len(modes)]
        if self.loop_mode == "off":
            for p in self.players:
                if p is not None:
                    p.set_prop("loop-file", "no")
            self.btn_loop.config(text=" Off", bg="#e2e8f0", fg="#111827")
        elif self.loop_mode == "one":
            for p in self.players:
                if p is not None:
                    p.set_prop("loop-file", "inf")
            self.btn_loop.config(text="\U0001f502 One", bg="#0078d7", fg="#ffffff")
        else:
            for p in self.players:
                if p is not None:
                    p.set_prop("loop-file", "no")
            self.btn_loop.config(text="\U0001f501 All", bg="#16a34a", fg="#ffffff")

    def toggle_milliseconds(self):
        self.show_ms = not getattr(self, "show_ms", False)
        if not self.player:
            return
        pos = self.player.get_prop("time-pos")
        dur = self.player.get_prop("duration")
        cur_str = format_time(pos, show_ms=self.show_ms)
        tot_str = format_time(dur, show_ms=self.show_ms)
        self.lbl_cur.config(text=cur_str)
        self.lbl_tot.config(text=tot_str)
        self.mpc_time_var.set(f"{cur_str} / {tot_str}")

    def _keep_system_awake(self, active=True):
        try:
            if os.name == "nt":
                import ctypes
                # ES_CONTINUOUS=0x80000000, ES_SYSTEM_REQUIRED=0x00000001, ES_DISPLAY_REQUIRED=0x00000002
                flags = 0x80000003 if active else 0x80000000
                ctypes.windll.kernel32.SetThreadExecutionState(flags)
            elif active:
                now = time.time()
                if now - getattr(self, "_last_linux_wake", 0) > 45:
                    self._last_linux_wake = now
                    subprocess.Popen(["xdg-screensaver", "reset"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:
            pass

    def _poll_status(self):
        try:
            if os.name == "nt" and self.grid_mode:
                import ctypes
                r_down = bool(ctypes.windll.user32.GetAsyncKeyState(0x02) & 0x8000)
                if r_down and not getattr(self, "_r_was_down", False):
                    hit = self._tile_under_cursor()
                    if hit >= 0:
                        self._close_tile(hit)
                self._r_was_down = r_down

            for slot_idx, p_tile in enumerate(self.players):
                if p_tile is None:
                    continue
                if str(p_tile.get_prop("user-data/hr_rclick") or "") != "":
                    p_tile.set_prop("user-data/hr_rclick", "")
                    self._close_tile(slot_idx)
                    break
                if str(p_tile.get_prop("user-data/hr_dbl") or "") != "":
                    p_tile.set_prop("user-data/hr_dbl", "")
                    self._expand_tile_fs(slot_idx)
                    break
                if str(p_tile.get_prop("user-data/hr_esc") or "") != "":
                    p_tile.set_prop("user-data/hr_esc", "")
                    self.exit_fullscreen()
                    break

            if self.player:
                mpv_fs = self.player.get_prop("fullscreen")
                if mpv_fs is not None and bool(mpv_fs) != self.is_fullscreen:
                    self.toggle_fullscreen()

                if self.is_fullscreen:
                    _, py = self.root.winfo_pointerxy()
                    sh = self.root.winfo_screenheight()
                    near_bottom = py >= (sh - 85)
                    if near_bottom and not getattr(self, "_fs_ui_shown", False):
                        self.status_bar.pack(fill="x", side="bottom")
                        self.controls.pack(fill="x", side="bottom")
                        self._fs_ui_shown = True
                    elif not near_bottom and getattr(self, "_fs_ui_shown", False):
                        self._hide_seek_tooltip()
                        self.controls.pack_forget()
                        self.status_bar.pack_forget()
                        self._fs_ui_shown = False

                pos = self.player.get_prop("time-pos")
                dur = self.player.get_prop("duration")
                eof = self.player.get_prop("eof-reached")
                use_ms = getattr(self, "show_ms", False)
                if pos is not None and dur is not None and dur > 0:
                    cur_str = format_time(pos, show_ms=use_ms)
                    tot_str = format_time(dur, show_ms=use_ms)
                    self.lbl_cur.config(text=cur_str)
                    self.lbl_tot.config(text=tot_str)
                    self.mpc_time_var.set(f"{cur_str} / {tot_str}")
                    if not self.is_seeking:
                        self.seek_var.set((pos / dur) * 100.0)
                        self._draw_seek_bar()
                if not self.is_paused and self.current_index >= 0:
                    self._keep_system_awake(True)
                    if pos is not None:
                        last_p = getattr(self, "_last_pos_val", None)
                        last_t = getattr(self, "_last_pos_ts", time.time())
                        if last_p is not None and abs(float(pos) - last_p) < 0.001 and not eof:
                            if time.time() - last_t > 3.5:
                                self._last_pos_ts = time.time()
                                for p_act in self._active_players():
                                    p_act.set_prop("pause", False)
                                    p_act.command("seek", 0, "relative+exact")
                        else:
                            self._last_pos_val = float(pos)
                            self._last_pos_ts = time.time()
                else:
                    self._keep_system_awake(False)
                if eof and not self.is_paused and self.loop_mode != "one" and not self._advancing_next:
                    step = 4 if self.grid_mode else 1
                    if self.current_index + step < len(self.playlist):
                        self._advancing_next = True
                        self.next_track()
                    elif self.loop_mode == "all" and self.playlist:
                        self._advancing_next = True
                        self.play_index(0)
        except Exception:
            pass
        self.root.after(50, self._poll_status)

    def show_shortcuts_help(self):
        win = tk.Toplevel(self.root)
        win.title("Hrishikesh Video Player ÃƒÆ’Ã†â€™Ãƒâ€ Ã¢â‚¬â„¢ÃƒÆ’Ã¢â‚¬Â ÃƒÂ¢Ã¢â€šÂ¬Ã¢â€žÂ¢ÃƒÆ’Ã†â€™ÃƒÂ¢Ã¢â€šÂ¬Ã‚Â ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÂ¢Ã¢â‚¬Å¾Ã‚Â¢ÃƒÆ’Ã†â€™Ãƒâ€ Ã¢â‚¬â„¢ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬Ãƒâ€¦Ã‚Â¡ÃƒÆ’Ã†â€™ÃƒÂ¢Ã¢â€šÂ¬Ã…Â¡ÃƒÆ’Ã¢â‚¬Å¡Ãƒâ€šÃ‚Â¢ÃƒÆ’Ã†â€™Ãƒâ€ Ã¢â‚¬â„¢ÃƒÆ’Ã¢â‚¬Â ÃƒÂ¢Ã¢â€šÂ¬Ã¢â€žÂ¢ÃƒÆ’Ã†â€™ÃƒÂ¢Ã¢â€šÂ¬Ã…Â¡ÃƒÆ’Ã¢â‚¬Å¡Ãƒâ€šÃ‚Â¢ÃƒÆ’Ã†â€™Ãƒâ€ Ã¢â‚¬â„¢ÃƒÆ’Ã¢â‚¬Å¡Ãƒâ€šÃ‚Â¢ÃƒÆ’Ã†â€™Ãƒâ€šÃ‚Â¢ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬Ãƒâ€¦Ã‚Â¡ÃƒÆ’Ã¢â‚¬Å¡Ãƒâ€šÃ‚Â¬ÃƒÆ’Ã†â€™ÃƒÂ¢Ã¢â€šÂ¬Ã‚Â¦ÃƒÆ’Ã¢â‚¬Å¡Ãƒâ€šÃ‚Â¡ÃƒÆ’Ã†â€™Ãƒâ€ Ã¢â‚¬â„¢ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬Ãƒâ€¦Ã‚Â¡ÃƒÆ’Ã†â€™ÃƒÂ¢Ã¢â€šÂ¬Ã…Â¡ÃƒÆ’Ã¢â‚¬Å¡Ãƒâ€šÃ‚Â¬ÃƒÆ’Ã†â€™Ãƒâ€ Ã¢â‚¬â„¢ÃƒÆ’Ã¢â‚¬Â ÃƒÂ¢Ã¢â€šÂ¬Ã¢â€žÂ¢ÃƒÆ’Ã†â€™ÃƒÂ¢Ã¢â€šÂ¬Ã…Â¡ÃƒÆ’Ã¢â‚¬Å¡Ãƒâ€šÃ‚Â¢ÃƒÆ’Ã†â€™Ãƒâ€ Ã¢â‚¬â„¢ÃƒÆ’Ã¢â‚¬Å¡Ãƒâ€šÃ‚Â¢ÃƒÆ’Ã†â€™Ãƒâ€šÃ‚Â¢ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã…Â¡Ãƒâ€šÃ‚Â¬ÃƒÆ’Ã¢â‚¬Â¦Ãƒâ€šÃ‚Â¡ÃƒÆ’Ã†â€™ÃƒÂ¢Ã¢â€šÂ¬Ã…Â¡ÃƒÆ’Ã¢â‚¬Å¡Ãƒâ€šÃ‚Â¬ÃƒÆ’Ã†â€™Ãƒâ€ Ã¢â‚¬â„¢ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬Ãƒâ€¦Ã‚Â¡ÃƒÆ’Ã†â€™ÃƒÂ¢Ã¢â€šÂ¬Ã…Â¡ÃƒÆ’Ã¢â‚¬Å¡Ãƒâ€šÃ‚Â Quick Shortcut Guide")
        win.configure(bg="#f8fafc")
        win.resizable(False, False)
        win.transient(self.root)

        hdr = tk.Frame(win, bg="#0078d7", padx=18, pady=12)
        hdr.pack(fill="x")
        tk.Label(hdr, text="Hrishikesh Video Player", font=("Segoe UI", 14, "bold"), bg="#0078d7", fg="#ffffff").pack(anchor="w")
        tk.Label(hdr, text="Quick Keyboard & Mouse Shortcut Guide (Windows & Linux Mint)", font=("Segoe UI", 9), bg="#0078d7", fg="#e0f2fe").pack(anchor="w")

        body = tk.Frame(win, bg="#f8fafc", padx=16, pady=12)
        body.pack(fill="both", expand=True)
        left_col = tk.Frame(body, bg="#f8fafc")
        left_col.pack(side="left", fill="both", expand=True, padx=(0, 12))
        right_col = tk.Frame(body, bg="#f8fafc")
        right_col.pack(side="left", fill="both", expand=True, padx=(12, 0))

        sections_left = [
            ("PLAYBACK & NAVIGATION", [
                ("Play / Pause", "Space"), ("Stop Playback", "X"),
                ("Skip -5s / +5s", "Left / Right"), ("Fine Step -1s / +1s", "Shift+Left / Right"),
                ("Step Forward 1 Frame", "E"), ("Step Backward 1 Frame", "D"),
                ("Go To Exact Time (ms)", "Ctrl+G / Click Time"), ("Previous / Next Video", "P / N"),
            ]),
            ("SPEED & AUDIO", [
                ("Increase Speed (to 16x)", "+ / ="), ("Decrease Speed (to 0.25x)", "-"),
                ("Normal Speed (1.0x)", "1"), ("Toggle Milliseconds", "T"), ("Mute / Unmute", "M"),
            ]),
        ]
        sections_right = [
            ("VIEW, GRID & FULLSCREEN", [
                ("Toggle 2x2 Grid View", "G"), ("Expand Cam Fullscreen", "Double-Click Cam"),
                ("Close / Clear Cam", "Right-Click / X"), ("Exit Fullscreen", "Esc / F"),
                ("Show / Hide Playlist", "L / Ctrl+P"),
            ]),
            ("FILES, SNAPSHOTS & CLIPS", [
                ("Take Snapshot (.jpg)", "S"), ("Start / Stop Recording", "C"),
                ("Open File(s)", "Ctrl+O / Drop"), ("Open Folder", "Ctrl+F"),
                ("Load / Cycle / Toggle Sub", "Ctrl+T / J / V"), ("Loop (All / Off / One)", "O"),
                ("Help / Shortcut Guide", "F1"), ("Quit Player", "Ctrl+Q"),
            ]),
        ]

        def render_col(parent, sections):
            for title, rows in sections:
                tk.Label(parent, text=title, font=("Segoe UI", 9, "bold"), bg="#f8fafc", fg="#0078d7").pack(anchor="w", pady=(6, 3))
                tk.Frame(parent, bg="#cbd5e1", height=1).pack(fill="x", pady=(0, 4))
                for label, key in rows:
                    row = tk.Frame(parent, bg="#f8fafc")
                    row.pack(fill="x", pady=2)
                    tk.Label(row, text=label, font=("Segoe UI", 9), bg="#f8fafc", fg="#1f2937").pack(side="left")
                    tk.Label(row, text=key, font=("Consolas", 8, "bold"), bg="#e2e8f0", fg="#0f172a", padx=6, pady=1).pack(side="right")

        render_col(left_col, sections_left)
        render_col(right_col, sections_right)

        footer = tk.Frame(win, bg="#e2e8f0", padx=16, pady=8)
        footer.pack(fill="x")
        tk.Label(footer, text="Snapshots: Pictures -> Hrishikesh Snapshots   |   Recordings: Videos -> Hrishikesh_Recordings", font=("Segoe UI", 8), bg="#e2e8f0", fg="#475569").pack(side="left")
        tk.Button(footer, text="Close", font=("Segoe UI", 9, "bold"), bg="#0078d7", fg="#ffffff", relief="flat", padx=14, pady=3, command=win.destroy).pack(side="right")
        win.bind("<Escape>", lambda e: win.destroy())

    def show_about_dialog(self):
        messagebox.showinfo("About Hrishikesh Video Player", "Version 26.17v (2x2 Grid Edition)", parent=self.root)

    def _on_close(self):
        self._keep_system_awake(False)
        if self.is_recording:
            self._stop_recording()
        for p in self.players:
            if p is not None:
                p.terminate()
        self.root.destroy()

if __name__ == "__main__":
    try:
        root = TkinterDnD.Tk() if HAS_DND else tk.Tk()
        files_arg = [f for f in sys.argv[1:] if os.path.isfile(f) and f.lower().endswith(VIDEO_EXTS)]
        HrishikeshVideoPlayer(root, initial_files=files_arg)
        root.mainloop()
    except Exception:
        import traceback
        with open(os.path.join(__import__("tempfile").gettempdir(), "hrishikesh_player_error.txt"), "w", encoding="utf-8") as f:
            f.write(traceback.format_exc())
