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
from tkinter import ttk, filedialog, messagebox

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
SPEED_STEPS = [0.25, 0.5, 0.75, 1.0, 1.25, 1.5, 2.0, 3.0, 4.0, 4.25, 4.5, 5.0, 5.25, 5.5, 6.0, 8.0]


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
    base = os.path.join(os.path.expanduser("~"), "Videos", "Hrishikesh Recordings")
    os.makedirs(base, exist_ok=True)
    return base


def format_time(seconds):
    if seconds is None or seconds < 0:
        return "00:00"
    total = int(seconds)
    h = total // 3600
    m = (total % 3600) // 60
    s = total % 60
    if h > 0:
        return f"{h:02d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def pick_files_native():
    if platform.system() == "Linux":
        try:
            res = subprocess.run(
                ["zenity", "--file-selection", "--multiple", "--separator=|", "--title=Select Video Files"],
                capture_output=True,
                text=True,
            )
            if res.returncode == 0 and res.stdout.strip():
                return [p for p in res.stdout.strip().split("|") if p]
            if res.returncode == 1:
                return []
        except FileNotFoundError:
            pass
    files = filedialog.askopenfilenames(
        title="Select Video Files",
        filetypes=[("Video Files", "*.mp4 *.265 *.h265 *.asf *.mkv *.avi *.mov *.ts"), ("All Files", "*.*")],
    )
    return list(files)


def pick_folder_native():
    if platform.system() == "Linux":
        try:
            res = subprocess.run(
                ["zenity", "--file-selection", "--directory", "--title=Select Video Folder"],
                capture_output=True,
                text=True,
            )
            if res.returncode == 0 and res.stdout.strip():
                return res.stdout.strip()
            if res.returncode == 1:
                return None
        except FileNotFoundError:
            pass
    return filedialog.askdirectory(title="Select Video Folder") or None


class MpvIpcController:
    def __init__(self, wid):
        self.wid = wid
        self.proc = None
        self.req_id = 1
        self.lock = threading.Lock()
        self.ipc_path = (
            rf"\\.\pipe\hrishikesh_mpv_{os.getpid()}"
            if os.name == "nt"
            else f"/tmp/hrishikesh_mpv_{os.getpid()}.sock"
        )
        self._start_mpv()

    def _start_mpv(self):
        if os.name != "nt" and os.path.exists(self.ipc_path):
            try:
                os.remove(self.ipc_path)
            except Exception:
                pass

        cmd = [
            MPV_EXE,
            f"--wid={self.wid}",
            f"--input-ipc-server={self.ipc_path}",
            "--idle=yes",
            "--keep-open=yes",
            "--osc=no",
            "--input-default-bindings=no",
            "--input-vo-keyboard=no",
            "--hr-seek=yes",
            "--hr-seek-framedrop=no",
            "--vo=gpu,direct3d,x11,sdl",
            "--hwdec=no",
            "--vd-lavc-show-all=yes",
            "--screenshot-format=jpg",
            "--screenshot-jpeg-quality=95",
        ]
        cflags = 0x08000000 if os.name == "nt" else 0
        self.proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=cflags,
        )
        for _ in range(80):
            if os.path.exists(self.ipc_path):
                break
            time.sleep(0.05)

    def _send_win_pipe(self, raw_bytes):
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.windll.kernel32
        GENERIC_READ = 0x80000000
        GENERIC_WRITE = 0x40000000
        OPEN_EXISTING = 3
        INVALID_HANDLE = wintypes.HANDLE(-1).value

        kernel32.CreateFileW.restype = wintypes.HANDLE
        handle = kernel32.CreateFileW(
            self.ipc_path,
            GENERIC_READ | GENERIC_WRITE,
            0,
            None,
            OPEN_EXISTING,
            0,
            None,
        )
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
                else:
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
        res = self._send({"command": ["get_property", name]})
        return res.get("data")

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
        if os.name == "nt":
            try:
                subprocess.run(
                    ["taskkill", "/F", "/IM", "mpv.exe"],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=0x08000000,
                )
            except Exception:
                pass
        elif os.path.exists(self.ipc_path):
            try:
                os.remove(self.ipc_path)
            except Exception:
                pass
class HrishikeshVideoPlayer:
    def __init__(self, root, initial_files=None):
        self.root = root
        self.root.title("Hrishikesh Video player")
        self.root.geometry("1140x690")
        self.root.minsize(860, 540)
        self.root.configure(bg="#121417")

        self._set_app_icon()

        if not os.path.exists(MPV_EXE) and shutil.which(MPV_EXE) is None:
            messagebox.showerror(
                "MPV Engine Missing",
                f"Could not find mpv executable ({MPV_EXE}).\n\nLinux Mint fix: sudo apt install mpv",
            )
            self.root.destroy()
            return

        self.playlist = []
        self.current_index = -1
        self.is_fullscreen = False
        self.is_seeking = False
        self.playlist_visible = True
        self.zoom_level = 0.0
        self.pan_x = 0.0
        self.pan_y = 0.0
        self._drag_start = None
        self.current_speed = 1.0
        self.is_paused = False
        self.is_muted = False
        self.is_recording = False
        self.rec_output_path = ""

        self._build_menu()
        self._build_ui()
        self._init_mpv()
        self._bind_shortcuts()
        self._setup_drag_and_drop()

        if initial_files:
            self.add_to_playlist(initial_files, auto_play=True)

        self._poll_status()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _find_asset(self, filename):
        meipass = getattr(sys, "_MEIPASS", None)
        here = os.path.dirname(os.path.abspath(__file__))
        for p in (
            os.path.join(meipass, filename) if meipass else "",
            os.path.join(here, filename),
            os.path.expanduser(f"~/Desktop/{filename}"),
        ):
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
        menubar = tk.Menu(self.root, bg="#1e2228", fg="#f3f4f6", activebackground="#2563eb", activeforeground="#ffffff")

        media_menu = tk.Menu(menubar, tearoff=0, bg="#1e2228", fg="#f3f4f6")
        media_menu.add_command(label="Open File(s)...          Ctrl+O", command=self.open_files)
        media_menu.add_command(label="Open Folder...           Ctrl+F", command=self.open_folder)
        media_menu.add_separator()
        media_menu.add_command(label="Quit                     Ctrl+Q", command=self._on_close)
        menubar.add_cascade(label="Media", menu=media_menu)

        play_menu = tk.Menu(menubar, tearoff=0, bg="#1e2228", fg="#f3f4f6")
        play_menu.add_command(label="Play / Pause             Space", command=self.toggle_play)
        play_menu.add_command(label="Stop                     X", command=self.stop_playback)
        play_menu.add_command(label="Previous                 P", command=self.prev_track)
        play_menu.add_command(label="Next                     N", command=self.next_track)
        play_menu.add_separator()
        play_menu.add_command(label="Step Forward 1 Frame     E", command=self.frame_step)
        play_menu.add_command(label="Step Backward 1 Frame    D", command=self.frame_back_step)
        play_menu.add_separator()
        play_menu.add_command(label="Speed Faster             +", command=lambda: self.step_speed(1))
        play_menu.add_command(label="Speed Slower             -", command=lambda: self.step_speed(-1))
        play_menu.add_command(label="Normal Speed (1.0x)      1", command=lambda: self.set_speed(1.0))
        menubar.add_cascade(label="Playback", menu=play_menu)

        video_menu = tk.Menu(menubar, tearoff=0, bg="#1e2228", fg="#f3f4f6")
        video_menu.add_command(label="Fullscreen               F", command=self.toggle_fullscreen)
        video_menu.add_command(label="Take Snapshot (.jpeg)    S", command=self.take_snapshot)
        video_menu.add_command(label="Record Video (.mp4)      C", command=self.toggle_record)
        video_menu.add_command(label="Reset Zoom & Pan         R", command=self.reset_zoom)
        video_menu.add_command(label="Toggle Playlist          L", command=self.toggle_playlist)
        menubar.add_cascade(label="Video", menu=video_menu)

        self.root.config(menu=menubar)

    def _build_ui(self):
        self.body = tk.Frame(self.root, bg="#000000")
        self.body.pack(fill="both", expand=True)

        self.video_frame = tk.Frame(self.body, bg="#000000")
        self.video_frame.pack(side="left", fill="both", expand=True)

        self.sidebar = tk.Frame(self.body, bg="#181b20", width=290)
        self.sidebar.pack(side="right", fill="y")
        self.sidebar.pack_propagate(False)

        sb_hdr = tk.Frame(self.sidebar, bg="#20242b", padx=10, pady=8)
        sb_hdr.pack(fill="x")
        tk.Label(sb_hdr, text="Playlist", font=("Segoe UI", 10, "bold"), bg="#20242b", fg="#f9fafb").pack(side="left")
        tk.Button(sb_hdr, text="Clear", font=("Segoe UI", 8), bg="#374151", fg="#f9fafb", relief="flat", padx=8, command=self.clear_playlist).pack(side="right")
        tk.Button(sb_hdr, text="+ Folder", font=("Segoe UI", 8, "bold"), bg="#2563eb", fg="#ffffff", relief="flat", padx=8, command=self.open_folder).pack(side="right", padx=(0, 6))

        list_wrap = tk.Frame(self.sidebar, bg="#181b20")
        list_wrap.pack(fill="both", expand=True, padx=6, pady=6)

        self.listbox = tk.Listbox(list_wrap, bg="#121417", fg="#e5e7eb", selectbackground="#2563eb", selectforeground="#ffffff", font=("Segoe UI", 9), borderwidth=0, highlightthickness=0, activestyle="none")
        sb_scroll = ttk.Scrollbar(list_wrap, orient="vertical", command=self.listbox.yview)
        self.listbox.configure(yscrollcommand=sb_scroll.set)
        self.listbox.pack(side="left", fill="both", expand=True)
        sb_scroll.pack(side="right", fill="y")
        self.listbox.bind("<Double-Button-1>", self._on_playlist_double_click)

        self.controls = tk.Frame(self.root, bg="#181b20", padx=12, pady=8)
        self.controls.pack(fill="x", side="bottom")

        t_row = tk.Frame(self.controls, bg="#181b20")
        t_row.pack(fill="x", pady=(0, 6))

        self.lbl_cur = tk.Label(t_row, text="00:00", font=("Segoe UI", 9, "bold"), bg="#181b20", fg="#e5e7eb", width=7)
        self.lbl_cur.pack(side="left")

        self.seek_var = tk.DoubleVar(value=0.0)
        self.seek_slider = tk.Scale(t_row, from_=0.0, to=100.0, orient="horizontal", variable=self.seek_var, showvalue=False, bg="#181b20", fg="#3b82f6", troughcolor="#374151", activebackground="#60a5fa", highlightthickness=0, bd=0, sliderrelief="flat")
        self.seek_slider.pack(side="left", fill="x", expand=True, padx=8)
        self.seek_slider.bind("<ButtonPress-1>", self._on_seek_press)
        self.seek_slider.bind("<ButtonRelease-1>", self._on_seek_release)

        self.lbl_tot = tk.Label(t_row, text="00:00", font=("Segoe UI", 9, "bold"), bg="#181b20", fg="#9ca3af", width=7)
        self.lbl_tot.pack(side="right")

        b_row = tk.Frame(self.controls, bg="#181b20")
        b_row.pack(fill="x")

        btn_style = dict(font=("Segoe UI", 9, "bold"), bg="#272b33", fg="#f3f4f6", relief="flat", padx=9, pady=4, bd=0)

        self.btn_play = tk.Button(b_row, text="▶ Play", width=8, bg="#16a34a", fg="#ffffff", font=("Segoe UI", 9, "bold"), relief="flat", pady=4, command=self.toggle_play)
        self.btn_play.pack(side="left", padx=(0, 5))

        tk.Button(b_row, text="⏮", **btn_style, command=self.prev_track).pack(side="left", padx=2)
        tk.Button(b_row, text="⏪ -5s", **btn_style, command=lambda: self.seek_relative(-5)).pack(side="left", padx=2)
        tk.Button(b_row, text="⏹ Stop", **btn_style, command=self.stop_playback).pack(side="left", padx=2)
        tk.Button(b_row, text="+5s ⏩", **btn_style, command=lambda: self.seek_relative(5)).pack(side="left", padx=2)
        tk.Button(b_row, text="⏭", **btn_style, command=self.next_track).pack(side="left", padx=2)

        tk.Button(b_row, text="Step ⏭|", **btn_style, command=self.frame_step).pack(side="left", padx=(8, 2))
        tk.Button(b_row, text="📷 Snap", **btn_style, command=self.take_snapshot).pack(side="left", padx=2)

        self.btn_rec = tk.Button(b_row, text="⏺ Rec", font=("Segoe UI", 9, "bold"), bg="#374151", fg="#f87171", relief="flat", padx=9, pady=4, bd=0, command=self.toggle_record)
        self.btn_rec.pack(side="left", padx=2)

        spd_frame = tk.Frame(b_row, bg="#181b20")
        spd_frame.pack(side="left", padx=(10, 0))
        tk.Button(spd_frame, text="➖", **btn_style, command=lambda: self.step_speed(-1)).pack(side="left", padx=1)
        self.btn_speed_lbl = tk.Button(spd_frame, text="1.0x", font=("Segoe UI", 9, "bold"), bg="#2563eb", fg="#ffffff", relief="flat", padx=9, pady=4, command=lambda: self.set_speed(1.0))
        self.btn_speed_lbl.pack(side="left", padx=2)
        tk.Button(spd_frame, text="➕", **btn_style, command=lambda: self.step_speed(1)).pack(side="left", padx=1)

        tk.Button(b_row, text="⛶ Full", **btn_style, command=self.toggle_fullscreen).pack(side="right", padx=(4, 0))
        tk.Button(b_row, text="☰ List", **btn_style, command=self.toggle_playlist).pack(side="right", padx=2)

        self.vol_var = tk.IntVar(value=100)
        self.vol_slider = tk.Scale(b_row, from_=0, to=100, orient="horizontal", variable=self.vol_var, showvalue=False, length=75, bg="#181b20", troughcolor="#374151", highlightthickness=0, bd=0, command=self._on_volume_change)
        self.vol_slider.pack(side="right", padx=(2, 6))
        self.status_var = tk.StringVar(value="Hrishikesh Video player Ready — Drop videos/folders | Shortcuts: Space=Play, X=Stop, +/-=Speed, S=Snap(.jpeg), C=Record(.mp4)")
        tk.Label(self.controls, textvariable=self.status_var, font=("Segoe UI", 8), bg="#181b20", fg="#9ca3af", anchor="w").pack(fill="x", pady=(5, 0))

    def _init_mpv(self):
        self.video_frame.update_idletasks()
        wid = self.video_frame.winfo_id()
        self.player = MpvIpcController(wid)

        self.video_frame.bind("<Double-Button-1>", lambda e: self.toggle_fullscreen())
        self.video_frame.bind("<MouseWheel>", self._on_mouse_wheel)
        self.video_frame.bind("<Button-4>", lambda e: self._adjust_zoom(0.15))
        self.video_frame.bind("<Button-5>", lambda e: self._adjust_zoom(-0.15))
        self.video_frame.bind("<ButtonPress-1>", self._on_pan_start)
        self.video_frame.bind("<B1-Motion>", self._on_pan_move)
        self.video_frame.bind("<Button-3>", lambda e: self.reset_zoom())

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
        self.root.bind("<f>", lambda e: self.toggle_fullscreen())
        self.root.bind("<F>", lambda e: self.toggle_fullscreen())
        self.root.bind("<Escape>", lambda e: self.exit_fullscreen())
        self.root.bind("<s>", lambda e: self.take_snapshot())
        self.root.bind("<S>", lambda e: self.take_snapshot())
        self.root.bind("<c>", lambda e: self.toggle_record())
        self.root.bind("<C>", lambda e: self.toggle_record())
        self.root.bind("<r>", lambda e: self.reset_zoom())
        self.root.bind("<R>", lambda e: self.reset_zoom())
        self.root.bind("<m>", lambda e: self.toggle_mute())
        self.root.bind("<M>", lambda e: self.toggle_mute())
        self.root.bind("<l>", lambda e: self.toggle_playlist())
        self.root.bind("<L>", lambda e: self.toggle_playlist())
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
        self.root.bind("<Control-q>", lambda e: self._on_close())

    def _setup_drag_and_drop(self):
        if HAS_DND:
            for widget in (self.root, self.sidebar, self.listbox, self.controls):
                try:
                    widget.drop_target_register(DND_FILES)
                    widget.dnd_bind("<<Drop>>", self._on_drop_files)
                except Exception:
                    pass
        if os.name == "nt":
            self._enable_win_drop()

    def _enable_win_drop(self):
        try:
            import ctypes
            from ctypes import wintypes

            self.root.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(self.root.winfo_id()) or self.root.winfo_id()
            ctypes.windll.shell32.DragAcceptFiles(hwnd, True)

            GWL_WNDPROC = -4
            WM_DROPFILES = 0x0233
            WNDPROCTYPE = ctypes.WINFUNCTYPE(ctypes.c_long, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

            user32 = ctypes.windll.user32
            shell32 = ctypes.windll.shell32
            set_ptr = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
            call_prev = user32.CallWindowProcW

            def _wnd_proc(h, msg, wp, lp):
                if msg == WM_DROPFILES:
                    count = shell32.DragQueryFileW(wp, 0xFFFFFFFF, None, 0)
                    dropped = []
                    for i in range(count):
                        length = shell32.DragQueryFileW(wp, i, None, 0) + 1
                        buf = ctypes.create_unicode_buffer(length)
                        shell32.DragQueryFileW(wp, i, buf, length)
                        if buf.value:
                            dropped.append(buf.value)
                    shell32.DragFinish(wp)
                    if dropped:
                        self.root.after(10, lambda p=dropped: self._ingest_dropped_paths(p))
                    return 0
                return call_prev(self._old_wndproc, h, msg, wp, lp)

            self._wnd_proc_cb = WNDPROCTYPE(_wnd_proc)
            self._old_wndproc = set_ptr(hwnd, GWL_WNDPROC, self._wnd_proc_cb)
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
        videos = []
        for p in paths:
            p = p.strip()
            if os.path.isdir(p):
                for dp, _, fns in os.walk(p):
                    for fn in sorted(fns):
                        if fn.lower().endswith(VIDEO_EXTS):
                            videos.append(os.path.join(dp, fn))
            elif os.path.isfile(p) and p.lower().endswith(VIDEO_EXTS):
                videos.append(p)
        if videos:
            self.add_to_playlist(videos, auto_play=(self.current_index == -1))

    def open_files(self):
        files = pick_files_native()
        video_files = [f for f in files if os.path.isfile(f) and f.lower().endswith(VIDEO_EXTS)]
        if not video_files:
            if files:
                messagebox.showinfo("Video Files Only", "Documents and non-video files are ignored.")
            return
        self.add_to_playlist(video_files, auto_play=(self.current_index == -1))

    def open_folder(self):
        folder = pick_folder_native()
        if not folder:
            return
        found = []
        for dp, _, fns in os.walk(folder):
            for fn in sorted(fns):
                if fn.lower().endswith(VIDEO_EXTS):
                    found.append(os.path.join(dp, fn))
        if not found:
            messagebox.showinfo("No Videos Found", "No video files found in that folder.")
            return
        self.add_to_playlist(found, auto_play=(self.current_index == -1))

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
        self.listbox.delete(0, "end")
        self.current_index = -1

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

        self.player.command("loadfile", filepath, "replace")
        self.player.set_prop("pause", False)
        self.player.set_prop("speed", self.current_speed)
        self.is_paused = False
        self.btn_play.config(text="⏸ Pause", bg="#d97706")
        self.root.title(f"{os.path.basename(filepath)} — Hrishikesh Video player")
        self.status_var.set(f"Playing [{idx + 1}/{len(self.playlist)}]: {filepath}")

    def _on_playlist_double_click(self, event):
        sel = self.listbox.curselection()
        if sel:
            self.play_index(sel[0])
       def _on_seek_press(self, event):
        self.is_seeking = True

    def _on_seek_release(self, event):
        self.is_seeking = False
        dur = self.player.get_prop("duration")
        if dur and dur > 0:
            target_sec = (self.seek_var.get() / 100.0) * dur
            self.player.command("seek", target_sec, "absolute+exact")

    def _on_volume_change(self, val):
        self.player.set_prop("volume", int(float(val)))

    def toggle_mute(self):
        self.is_muted = not self.is_muted
        self.player.set_prop("mute", self.is_muted)
        self.btn_mute.config(text="🔇" if self.is_muted else "🔊")

    def _on_mouse_wheel(self, event):
        self._adjust_zoom(0.15 if event.delta > 0 else -0.15)

    def _adjust_zoom(self, delta):
        self.zoom_level = max(0.0, min(2.5, self.zoom_level + delta))
        self.player.set_prop("video-zoom", self.zoom_level)
        self._update_status_tag()

    def _on_pan_start(self, event):
        self._drag_start = (event.x, event.y)

    def _on_pan_move(self, event):
        if self.zoom_level <= 0.0 or not self._drag_start:
            return
        dx = (event.x - self._drag_start[0]) / max(1, self.video_frame.winfo_width())
        dy = (event.y - self._drag_start[1]) / max(1, self.video_frame.winfo_height())
        self._drag_start = (event.x, event.y)
        self.pan_x = max(-0.8, min(0.8, self.pan_x + dx))
        self.pan_y = max(-0.8, min(0.8, self.pan_y + dy))
        self.player.set_prop("video-pan-x", self.pan_x)
        self.player.set_prop("video-pan-y", self.pan_y)

    def reset_zoom(self):
        self.zoom_level = 0.0
        self.pan_x = 0.0
        self.pan_y = 0.0
        self.player.set_prop("video-zoom", 0.0)
        self.player.set_prop("video-pan-x", 0.0)
        self.player.set_prop("video-pan-y", 0.0)
        self._update_status_tag()

   def toggle_play(self):
        if self.current_index == -1 and self.playlist:
            self.play_index(0)
            return
        self.is_paused = not self.is_paused
        self.player.set_prop("pause", self.is_paused)
        self.btn_play.config(text="▶ Play" if self.is_paused else "⏸ Pause", bg="#16a34a" if self.is_paused else "#d97706")

    def stop_playback(self):
        if self.is_recording:
            self._stop_recording()
        self.player.command("stop")
        self.is_paused = False
        self.btn_play.config(text="▶ Play", bg="#16a34a")
        self.seek_var.set(0.0)
        self.lbl_cur.config(text="00:00")
        self.status_var.set("Playback Stopped (Press Space to Play)")

    def prev_track(self):
        if self.current_index > 0:
            self.play_index(self.current_index - 1)

    def next_track(self):
        if self.current_index + 1 < len(self.playlist):
            self.play_index(self.current_index + 1)

    def seek_relative(self, delta):
        self.player.command("seek", delta, "relative+exact")

    def frame_step(self):
        self.player.command("frame-step")
        self.is_paused = True
        self.btn_play.config(text="▶ Play", bg="#16a34a")

    def frame_back_step(self):
        self.player.command("frame-back-step")
        self.is_paused = True
        self.btn_play.config(text="▶ Play", bg="#16a34a")

    def exit_fullscreen(self):
        if self.is_fullscreen:
            self.toggle_fullscreen()

    def _update_status_tag(self):
        if 0 <= self.current_index < len(self.playlist):
            z_pct = int((2 ** self.zoom_level) * 100)
            rec_tag = " | [REC]" if self.is_recording else ""
            self.status_var.set(f"Speed: {self.current_speed:g}x | Zoom: {z_pct}%{rec_tag} | [{self.current_index + 1}/{len(self.playlist)}] {os.path.basename(self.playlist[self.current_index])}")
    def take_snapshot(self):
        if self.current_index < 0 or self.current_index >= len(self.playlist):
            return
        cur_file = self.playlist[self.current_index]
        pic_dir = get_pictures_dir()
        pos = self.player.get_prop("time-pos") or 0
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        stem = os.path.splitext(os.path.basename(cur_file))[0]
        out_jpg = os.path.join(pic_dir, f"{stem}_{int(pos)}s_{stamp}.jpeg")
        self.player.command("screenshot-to-file", out_jpg, "video")
        self.status_var.set(f"Snapshot saved (.jpeg): {out_jpg}")

    def toggle_record(self):
        if self.is_recording:
            self._stop_recording()
        else:
            self._start_recording()

    def _start_recording(self):
        if self.current_index < 0 or self.current_index >= len(self.playlist):
            return
        cur_file = self.playlist[self.current_index]
        vid_dir = get_videos_dir()
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        stem = os.path.splitext(os.path.basename(cur_file))[0]
        self.rec_output_path = os.path.join(vid_dir, f"{stem}_clip_{stamp}.mp4")
        self.player.set_prop("stream-record", self.rec_output_path)
        self.is_recording = True
        self.btn_rec.config(text="⏹ Stop Rec", bg="#dc2626", fg="#ffffff")
        self.status_var.set(f"RECORDING MP4 -> {self.rec_output_path}")

    def _stop_recording(self):
        self.player.set_prop("stream-record", "")
        self.is_recording = False
        self.btn_rec.config(text="⏺ Rec", bg="#374151", fg="#f87171")
        if self.rec_output_path:
            self.status_var.set(f"Recording Saved (.mp4): {self.rec_output_path}")

    def toggle_playlist(self):
        if self.playlist_visible:
            self.sidebar.pack_forget()
            self.playlist_visible = False
        else:
            self.sidebar.pack(side="right", fill="y")
            self.playlist_visible = True

    def toggle_fullscreen(self):
        self.is_fullscreen = not self.is_fullscreen
        self.root.attributes("-fullscreen", self.is_fullscreen)
        if self.is_fullscreen:
            if self.playlist_visible:
                self.sidebar.pack_forget()
        else:
            if self.playlist_visible:
                self.sidebar.pack(side="right", fill="y")

    def exit_fullscreen(self):
        if self.is_fullscreen:
            self.toggle_fullscreen()

    def _update_status_tag(self):
        if 0 <= self.current_index < len(self.playlist):
            z_pct = int((2 ** self.zoom_level) * 100)
            rec_tag = " | [REC]" if self.is_recording else ""
            self.status_var.set(f"Speed: {self.current_speed:g}x | Zoom: {z_pct}%{rec_tag} | [{self.current_index + 1}/{len(self.playlist)}] {os.path.basename(self.playlist[self.current_index])}")
    
    def _poll_status(self):
        try:
            pos = self.player.get_prop("time-pos")
            dur = self.player.get_prop("duration")
            eof = self.player.get_prop("eof-reached")
            if pos is not None and dur is not None and dur > 0:
                self.lbl_cur.config(text=format_time(pos))
                self.lbl_tot.config(text=format_time(dur))
                if not self.is_seeking:
                    self.seek_var.set((pos / dur) * 100.0)
            if eof and not self.is_paused and self.current_index + 1 < len(self.playlist):
                self.next_track()
        except Exception:
            pass
        self.root.after(250, self._poll_status)

    def _on_close(self):
        if self.is_recording:
            self._stop_recording()
        self.player.terminate()
        self.root.destroy()

if __name__ == "__main__":
    root = TkinterDnD.Tk() if HAS_DND else tk.Tk()
    files_arg = [f for f in sys.argv[1:] if os.path.isfile(f) and f.lower().endswith(VIDEO_EXTS)]
    HrishikeshVideoPlayer(root, initial_files=files_arg)
    root.mainloop()

