import os
import sys
import ctypes
import platform
import subprocess
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

# Pre-load bundled libmpv-2.dll with winmode=0 on Windows before importing python-mpv
MPV_IMPORT_ERR = ""
if os.name == "nt":
    meipass = getattr(sys, "_MEIPASS", None)
    app_dir = os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__))
    for search_dir in (meipass, app_dir):
        if search_dir and os.path.isdir(search_dir):
            os.environ["PATH"] = search_dir + os.pathsep + os.environ.get("PATH", "")
            if hasattr(os, "add_dll_directory"):
                try:
                    os.add_dll_directory(search_dir)
                except Exception:
                    pass
            dll_candidate = os.path.join(search_dir, "libmpv-2.dll")
            if os.path.exists(dll_candidate):
                try:
                    ctypes.CDLL(dll_candidate, winmode=0)
                except Exception as dll_err:
                    MPV_IMPORT_ERR = f"DLL load error: {dll_err} | "

try:
    import mpv
except Exception as e:
    mpv = None
    MPV_IMPORT_ERR += str(e)


try:
    import mpv
except Exception as e:
    mpv = None
    MPV_IMPORT_ERR = str(e)

try:
    from PIL import Image, ImageTk
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

VIDEO_EXTS = (".mp4", ".265", ".h265", ".mkv", ".avi", ".mov", ".ts", ".m4v", ".webm")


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
        filetypes=[("Video Files", "*.mp4 *.265 *.h265 *.mkv *.avi *.mov *.ts"), ("All Files", "*.*")],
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


class HrishikesVideoPlayer:
    def __init__(self, root, initial_files=None):
        self.root = root
        self.root.title("Hrishikes Video Player")
        self.root.geometry("1120x680")
        self.root.minsize(820, 520)
        self.root.configure(bg="#121417")

        self._set_app_icon()

        if mpv is None:
            messagebox.showerror(
                "MPV Engine Missing",
                f"Could not load libmpv engine.\n\nLinux Mint fix: sudo apt install libmpv2 python3-mpv\n\nDetails: {MPV_IMPORT_ERR}",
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

        self._build_menu()
        self._build_ui()
        self._init_mpv()
        self._bind_shortcuts()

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
            f"/home/pawan/.local/share/hrishikesh-converter/{filename}",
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
        play_menu.add_command(label="Stop", command=self.stop_playback)
        play_menu.add_command(label="Previous                 P", command=self.prev_track)
        play_menu.add_command(label="Next                     N", command=self.next_track)
        play_menu.add_separator()
        play_menu.add_command(label="Step Forward 1 Frame     E", command=self.frame_step)
        play_menu.add_command(label="Step Backward 1 Frame    D", command=self.frame_back_step)
        play_menu.add_separator()
        for spd in (0.5, 1.0, 1.5, 2.0, 4.0, 8.0):
            play_menu.add_command(label=f"Speed {spd}x", command=lambda s=spd: self.set_speed(s))
        menubar.add_cascade(label="Playback", menu=play_menu)

        video_menu = tk.Menu(menubar, tearoff=0, bg="#1e2228", fg="#f3f4f6")
        video_menu.add_command(label="Fullscreen               F", command=self.toggle_fullscreen)
        video_menu.add_command(label="Take Snapshot            S", command=self.take_snapshot)
        video_menu.add_command(label="Reset Zoom & Pan         R", command=self.reset_zoom)
        video_menu.add_command(label="Toggle Playlist          L", command=self.toggle_playlist)
        menubar.add_cascade(label="Video", menu=video_menu)

        self.root.config(menu=menubar)

    def _build_ui(self):
        # Main middle area: Video canvas on left, Playlist sidebar on right
        self.body = tk.Frame(self.root, bg="#000000")
        self.body.pack(fill="both", expand=True)

        self.video_frame = tk.Frame(self.body, bg="#000000")
        self.video_frame.pack(side="left", fill="both", expand=True)

        # Playlist sidebar (VLC style)
        self.sidebar = tk.Frame(self.body, bg="#181b20", width=290)
        self.sidebar.pack(side="right", fill="y")
        self.sidebar.pack_propagate(False)

        sb_hdr = tk.Frame(self.sidebar, bg="#20242b", padx=10, pady=8)
        sb_hdr.pack(fill="x")
        tk.Label(sb_hdr, text="Playlist", font=("Segoe UI", 10, "bold"), bg="#20242b", fg="#f9fafb").pack(side="left")
        tk.Button(
            sb_hdr,
            text="Clear",
            font=("Segoe UI", 8),
            bg="#374151",
            fg="#f9fafb",
            relief="flat",
            padx=8,
            command=self.clear_playlist,
        ).pack(side="right")
        tk.Button(
            sb_hdr,
            text="+ Folder",
            font=("Segoe UI", 8, "bold"),
            bg="#2563eb",
            fg="#ffffff",
            relief="flat",
            padx=8,
            command=self.open_folder,
        ).pack(side="right", padx=(0, 6))

        list_wrap = tk.Frame(self.sidebar, bg="#181b20")
        list_wrap.pack(fill="both", expand=True, padx=6, pady=6)

        self.listbox = tk.Listbox(
            list_wrap,
            bg="#121417",
            fg="#e5e7eb",
            selectbackground="#2563eb",
            selectforeground="#ffffff",
            font=("Segoe UI", 9),
            borderwidth=0,
            highlightthickness=0,
            activestyle="none",
        )
        sb_scroll = ttk.Scrollbar(list_wrap, orient="vertical", command=self.listbox.yview)
        self.listbox.configure(yscrollcommand=sb_scroll.set)
        self.listbox.pack(side="left", fill="both", expand=True)
        sb_scroll.pack(side="right", fill="y")
        self.listbox.bind("<Double-Button-1>", self._on_playlist_double_click)

        # Bottom VLC-style Control Dock
        self.controls = tk.Frame(self.root, bg="#181b20", padx=12, pady=8)
        self.controls.pack(fill="x", side="bottom")

        # Timeline Row
        t_row = tk.Frame(self.controls, bg="#181b20")
        t_row.pack(fill="x", pady=(0, 6))

        self.lbl_cur = tk.Label(t_row, text="00:00", font=("Segoe UI", 9, "bold"), bg="#181b20", fg="#e5e7eb", width=7)
        self.lbl_cur.pack(side="left")

        self.seek_var = tk.DoubleVar(value=0.0)
        self.seek_slider = tk.Scale(
            t_row,
            from_=0.0,
            to=100.0,
            orient="horizontal",
            variable=self.seek_var,
            showvalue=False,
            bg="#181b20",
            fg="#3b82f6",
            troughcolor="#374151",
            activebackground="#60a5fa",
            highlightthickness=0,
            bd=0,
            sliderrelief="flat",
        )
        self.seek_slider.pack(side="left", fill="x", expand=True, padx=8)
    def _poll_status(self):
        try:
            pos = self.player.time_pos
            dur = self.player.duration
            eof = self.player.eof_reached
            if pos is not None and dur is not None and dur > 0:
                self.lbl_cur.config(text=format_time(pos))
                self.lbl_tot.config(text=format_time(dur))
                if not self.is_seeking:
                    self.seek_var.set((pos / dur) * 100.0)
            if eof and not self.player.pause and self.current_index + 1 < len(self.playlist):
                self.next_track()
        except Exception:
            pass
        self.root.after(200, self._poll_status)

    def _on_close(self):
        try:
            self.player.terminate()
        except Exception:
            pass
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    files_arg = [f for f in sys.argv[1:] if os.path.isfile(f)]
    HrishikesVideoPlayer(root, initial_files=files_arg)
    root.mainloop()


