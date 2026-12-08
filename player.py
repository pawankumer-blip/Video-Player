import os
import sys
import json
import time
import shutil
import socket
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

VIDEO_EXTS = (".mp4", ".265", ".h265", ".mkv", ".avi", ".mov", ".ts", ".m4v", ".webm")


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


class MpvIpcController:
    """Controls an embedded mpv subprocess via JSON IPC (zero DLL loading issues)."""
    def __init__(self, wid):
        self.wid = wid
        self.proc = None
        self.req_id = 1
        self.lock = threading.Lock()
        self.ipc_path = (
            rf"\\.\pipe\hrishikes_mpv_{os.getpid()}"
            if os.name == "nt"
            else f"/tmp/hrishikes_mpv_{os.getpid()}.sock"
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
            "--hwdec=auto-safe",
            "--vd-lavc-show-all=yes",
        ]
        cflags = 0x08000000 if os.name == "nt" else 0
        self.proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=cflags,
        )
        # Wait briefly for IPC pipe/socket creation
        for _ in range(30):
            if os.path.exists(self.ipc_path):
                break
            time.sleep(0.05)

    def _send(self, payload):
        with self.lock:
            self.req_id += 1
            payload["request_id"] = self.req_id
            raw = (json.dumps(payload) + "\n").encode("utf-8")
            try:
                if os.name == "nt":
                    with open(self.ipc_path, "r+b", buffering=0) as f:
                        f.write(raw)
                        line = f.readline()
                        return json.loads(line.decode("utf-8"))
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
                self.proc.terminate()
            except Exception:
                pass
        if os.name != "nt" and os.path.exists(self.ipc_path):
            try:
                os.remove(self.ipc_path)
            except Exception:
                pass


class HrishikesVideoPlayer:
    def __init__(self, root, initial_files=None):
        self.root = root
        self.root.title("Hrishikes Video Player")
        self.root.geometry("1120x680")
        self.root.minsize(820, 520)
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
        self.body = tk.Frame(self.root, bg="#000000")
        self.body.pack(fill="both", expand=True)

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
        self.player.terminate()
        self.root.destroy()

if __name__ == "__main__":
    root = tk.Tk()
    files_arg = [f for f in sys.argv[1:] if os.path.isfile(f)]
    HrishikesVideoPlayer(root, initial_files=files_arg)
    root.mainloop()
