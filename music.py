import sys
import subprocess
import random
import time
import threading
import os
from PyQt5 import QtWidgets, QtCore, QtGui

# ── globals ──────────────────────────────────────────────────
current_process = None
playlist = []
playlist_index = 0
play_start_time = None
stored_position = {}            # url -> seconds to resume from
song_duration = 0               # current song length (seconds)
duration_cache = {}             # url -> duration
stream_cache = {}               # url -> stream_url (pre‑fetched)
slider_dragging = False
COOKIES_FILE = os.path.join(os.path.dirname(__file__), "cookies.txt")

# ── one‑time cookie extraction ───────────────────────────────
def extract_cookies_once():
    """try to dump cookies; if it hangs (Chrome lock) just skip"""
    if os.path.exists(COOKIES_FILE):
        return
    try:
        subprocess.run(
            ["yt-dlp", "--cookies-from-browser", "chrome",
            "--cookies", COOKIES_FILE,
            "https://www.youtube.com"],
            capture_output=True, text=True,
            timeout=10   # give up after 10 seconds
        )
    except (subprocess.TimeoutExpired, Exception):
        # if it fails, we'll just use --cookies-from-browser every time
        pass

def ytdlp_cmd():
    """base yt‑dlp args – use cookie file if it exists, else browser"""
    if os.path.exists(COOKIES_FILE):
        return ["yt-dlp", "--cookies", COOKIES_FILE]
    else:
        return ["yt-dlp", "--cookies-from-browser", "chrome"]

# ── backend helpers ──────────────────────────────────────────
def get_playlist_titles(playlist_url):
    result = subprocess.run(
        ytdlp_cmd() + [
        "--flat-playlist", "--print", "%(title)s %(id)s",
        "--ignore-errors", playlist_url],
        capture_output=True, text=True
    )
    lines = result.stdout.strip().splitlines()
    entries = []
    for line in lines:
        parts = line.rsplit(" ", 1)
        if len(parts) == 2:
            title, vid = parts[0], parts[1]
            url = f"https://music.youtube.com/watch?v={vid}"
            entries.append((title, url))
    return entries

def fetch_stream_and_duration(url):
    """one yt‑dlp call for both stream URL and duration (seconds)"""
    result = subprocess.run(
        ytdlp_cmd() + ["-f", "bestaudio", "-g",
        "--print", "DUR:%(duration).1f", url],
        capture_output=True, text=True
    )
    stream_url = None
    duration = 0.0
    for line in result.stdout.strip().splitlines():
        if line.startswith("DUR:"):
            try:
                duration = float(line[4:])
            except ValueError:
                duration = 0.0
        elif line.startswith("http"):
            stream_url = line
    return stream_url, duration

def pre_fetch_next():
    """fetch stream URL + duration for the next song in background"""
    if playlist_index + 1 >= len(playlist):
        return
    next_url = playlist[playlist_index + 1][1]
    if next_url in stream_cache:
        return
    def work():
        s, d = fetch_stream_and_duration(next_url)
        if s:
            stream_cache[next_url] = s
        if d:
            duration_cache[next_url] = d
    threading.Thread(target=work, daemon=True).start()

def play_url(url, seek=None):
    global current_process, play_start_time, song_duration

    # kill old process (handles tuple or single)
    if current_process:
        if isinstance(current_process, tuple):
            ffmpeg_proc, ffplay_proc = current_process
            for proc in (ffplay_proc, ffmpeg_proc):
                if proc and proc.poll() is None:
                    proc.terminate()
                    proc.wait()
        else:
            if current_process.poll() is None:
                current_process.terminate()
                current_process.wait()
        current_process = None

    # get stream URL and duration (use cache)
    stream_url = stream_cache.pop(url, None)
    duration = duration_cache.get(url)
    if stream_url is None or duration is None:
        s, d = fetch_stream_and_duration(url)
        if s:
            stream_url = s
        if d:
            duration = d
            duration_cache[url] = d

    if not stream_url:
        print("Error getting stream URL")
        return False

    # pre‑fetch the next song while this one plays
    pre_fetch_next()

    # build playback command
    if seek is None:
        # no seek → play directly with ffplay (fastest)
        cmd = ["ffplay", "-nodisp", "-autoexit", stream_url]
        current_process = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL
        )
    else:
        # seek needed → fast input seek with ffmpeg
        ffmpeg_cmd = [
            "ffmpeg", "-ss", str(seek), "-i", stream_url,
            "-f", "matroska", "pipe:1"
        ]
        play_cmd = ["ffplay", "-nodisp", "-autoexit", "-flags", "low_delay", "-"]
        ffmpeg_proc = subprocess.Popen(
            ffmpeg_cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL
        )
        ffplay_proc = subprocess.Popen(
            play_cmd,
            stdin=ffmpeg_proc.stdout,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL
        )
        ffmpeg_proc.stdout.close()
        current_process = (ffmpeg_proc, ffplay_proc)

    # timing
    play_start_time = time.time() - (seek if seek else 0)

    # set up song duration / slider range
    song_duration = duration if duration else 0
    seek_slider.setRange(0, int(song_duration * 10))
    seek_slider.setValue(0)
    update_time_display()

    return True

# ── GUI helper functions ─────────────────────────────────────
def update_time_display():
    """refresh elapsed/remaining labels and slider (unless user is dragging)"""
    global play_start_time, song_duration
    if play_start_time is None:
        return

    # check if still playing
    if current_process:
        if isinstance(current_process, tuple):
            playing = current_process[1].poll() is None
        else:
            playing = current_process.poll() is None
    else:
        playing = False

    if playing:
        elapsed = time.time() - play_start_time
    else:
        # paused → use stored position
        current_url = playlist[playlist_index][1]
        elapsed = stored_position.get(current_url, 0)

    if song_duration > 0:
        elapsed = min(elapsed, song_duration)
    remaining = max(0, song_duration - elapsed) if song_duration > 0 else 0

    time_elapsed.setText(f"{int(elapsed)//60}:{int(elapsed)%60:02d}")
    time_remaining.setText(f"{int(remaining)//60}:{int(remaining)%60:02d}")

    if not slider_dragging:
        seek_slider.setValue(int(elapsed * 10))

def update_list_selection():
    playlist_list.blockSignals(True)
    playlist_list.setCurrentRow(playlist_index)
    playlist_list.blockSignals(False)

def play_song_at(index, seek_override=None):
    global playlist_index, stored_position
    if index < 0 or index >= len(playlist):
        return
    playlist_index = index
    title, url = playlist[playlist_index]

    if seek_override is not None:
        seek = seek_override
    else:
        seek = stored_position.pop(url, None)

    if play_url(url, seek=seek):
        play_pause_btn.setIcon(QtGui.QIcon("buttons/video-pause-button.png"))
        update_list_selection()
        now_playing_label.setText(f"𑣲⋆ now playing⊹⋆\n{title}")
        update_time_display()
    else:
        play_pause_btn.setIcon(QtGui.QIcon("buttons/play-button.png"))

def toggle_play():
    global current_process, play_start_time, stored_position
    if current_process:
        # stop and record elapsed
        if isinstance(current_process, tuple):
            ffmpeg_proc, ffplay_proc = current_process
            if ffplay_proc and ffplay_proc.poll() is None:
                ffplay_proc.terminate()
                ffplay_proc.wait()
            if ffmpeg_proc and ffmpeg_proc.poll() is None:
                ffmpeg_proc.terminate()
                ffmpeg_proc.wait()
        else:
            if current_process.poll() is None:
                current_process.terminate()
                current_process.wait()
        current_process = None
        if play_start_time is not None:
            elapsed = time.time() - play_start_time
            current_url = playlist[playlist_index][1]
            stored_position[current_url] = elapsed
        play_pause_btn.setIcon(QtGui.QIcon("buttons/play-button.png"))
        update_time_display()
    else:
        play_song_at(playlist_index)

def next_song():
    if playlist_index < len(playlist) - 1:
        play_song_at(playlist_index + 1)

def prev_song():
    if playlist_index > 0:
        play_song_at(playlist_index - 1)

def shuffle_songs():
    global playlist, playlist_index
    if playlist_index >= len(playlist):
        return
    remaining = playlist[playlist_index:]
    random.shuffle(remaining)
    playlist = playlist[:playlist_index] + remaining
    rebuild_playlist_widget()
    update_list_selection()
    play_song_at(playlist_index)

def toggle_view():
    if stack.currentIndex() == 0:
        stack.setCurrentIndex(1)
        view_btn.setIcon(QtGui.QIcon("buttons/playlist.png"))
    else:
        stack.setCurrentIndex(0)
        view_btn.setIcon(QtGui.QIcon("buttons/home.png"))

def rebuild_playlist_widget():
    playlist_list.clear()
    for i, (title, _) in enumerate(playlist):
        playlist_list.addItem(f"{i+1:>2}. {title}")

def seek_to_position():
    """slider released – seek to new position"""
    global slider_dragging
    slider_dragging = False
    seconds = seek_slider.value() / 10.0
    play_song_at(playlist_index, seek_override=seconds)

# ── main app ─────────────────────────────────────────────────
extract_cookies_once()   # done once at startup

app = QtWidgets.QApplication(sys.argv)
app.setFont(QtGui.QFont("Inter", 14))

window = QtWidgets.QWidget()
window.setWindowTitle("my music player :3")
window.setFixedSize(350, 420)
window.setStyleSheet("""
    background-color: #f9d6d4;
    color: #48404d;
    font-size: 14px;
    font-weight: bold;
    font-family: 'Inter';
""")

stack = QtWidgets.QStackedWidget(window)
stack.setGeometry(0, 0, 350, 370)

# page 0: playlist
playlist_page = QtWidgets.QWidget()
stack.addWidget(playlist_page)
playlist_list = QtWidgets.QListWidget(playlist_page)
playlist_list.setGeometry(5, 10, 330, 350)
playlist_list.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOn)
playlist_list.setStyleSheet("""
    QListWidget {
        background-color: #fae5e2;
        color: #48404d;
        padding: 5px 5px 5px 10px;
        border: none;
        font-size: 14px;
        font-family: 'Inter';
    }
    QListWidget::item {
        border-bottom: 2px solid rgba(167, 118, 124, 0.5);
        padding: 4px 0px;
        margin: 0px;
    }
    QListWidget::item:hover {
        background: rgba(230, 181, 184, 0.6);
        border: none;
    }
    QListWidget::item:selected {
        background: rgba(230, 181, 184, 0.3);
        color: #48404d;
        font-weight: bold;
        border-bottom: 2px solid rgba(167, 118, 124, 0.8);
    }
""")

playlist_list.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
# Style the vertical scrollbar directly (macOS ignores parent stylesheet)
scrollbar = playlist_list.verticalScrollBar()
scrollbar.setStyleSheet("""
    QScrollBar:vertical {
        width: 6px;
        background: rgba(167, 118, 124, 0.2);
        border: 1px solid rgba(72,64,77, 0.1);
        margin: 0px;
    }
    QScrollBar::handle:vertical {
        background: #fef6f4;          /* light pink/white handle */
        min-height: 20px;
        border-radius: 7px;
        border: 1px solid rgba(72,64,77, 0.1);
    }
    QScrollBar::handle:vertical:hover {
        background: rgba(250, 229, 226, 0.95);
        border: 1px solid rgba(72,64,77, 0.1);
        border-radius: 7px;
    }
    QScrollBar::add-line:vertical,
    QScrollBar::sub-line:vertical {
        height: 0px;
        background: none;
    }
    QScrollBar::add-page:vertical,
    QScrollBar::sub-page:vertical {
        background: none;
    }
""")
playlist_list.itemClicked.connect(lambda item: play_song_at(playlist_list.row(item)))

margin_line = QtWidgets.QFrame(playlist_page)
margin_line.setGeometry(35, 10, 2, 350)
margin_line.setStyleSheet("background-color: rgba(230, 181, 184, 0.5); border: none;")
margin_line.show()

# load playlist
# Prompt for playlist URL until a valid one is entered
while True:
    playlist_url, ok = QtWidgets.QInputDialog.getText(
        window,
        "youtube playlist!",
        "please paste your (public or unlisted) youtube playlist url:",
        QtWidgets.QLineEdit.Normal,
        ""   # default empty
    )
    if not ok or not playlist_url.strip():
        # User cancelled or left empty -> exit
        sys.exit(0)
    if "youtube.com/playlist" in playlist_url or "music.youtube.com/playlist" in playlist_url:
        break
    QtWidgets.QMessageBox.warning(
        window,
        "Invalid URL",
        "That doesn't look like a YouTube playlist URL. Please try again."
    )

playlist = get_playlist_titles(playlist_url)
rebuild_playlist_widget()

# page 1: now playing
now_page = QtWidgets.QWidget()
stack.addWidget(now_page)

art_label = QtWidgets.QLabel(now_page)
art_label.setGeometry(75, 50, 200, 200)
art_label.setStyleSheet("""
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                                stop:0 #fae5e2, stop:1 #e6b5b8);
    border-radius: 20px;
    color: #48404d;
    font-size: 80px;
    font-weight: bold;
""")
art_label.setText("♥")
art_label.setAlignment(QtCore.Qt.AlignCenter)

now_playing_label = QtWidgets.QLabel("please select a song!", now_page)
now_playing_label.setGeometry(50, 270, 250, 50)
now_playing_label.setAlignment(QtCore.Qt.AlignCenter)
now_playing_label.setStyleSheet("color: #48404d; font-size: 16px; font-weight: bold;")

time_elapsed = QtWidgets.QLabel("0:00", now_page)
time_elapsed.setGeometry(10, 330, 50, 20)
time_elapsed.setAlignment(QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter)
time_elapsed.setStyleSheet("color: #48404d; font-size: 12px; font-weight: bold;")

seek_slider = QtWidgets.QSlider(now_page)
seek_slider.setGeometry(60, 330, 200, 20)
seek_slider.setOrientation(QtCore.Qt.Horizontal)
seek_slider.setStyleSheet("""
    QSlider::groove:horizontal {
        height: 4px;
        background: rgba(230, 181, 184, 0.4);
        border-radius: 2px;
        border: 1px solid rgba(72,64,77, 0.3);
    }
    QSlider::handle:horizontal {
        background: #fae5e2;
        width: 14px;
        height: 14px;
        margin: -5px 0;
        border-radius: 7px;
        border: 1px solid rgba(72,64,77, 0.4);
    }
    QSlider::sub-page:horizontal {
        background: rgba(167, 118, 124, 0.6);
        border-radius: 2px;
        border: 1px solid rgba(72,64,77,0.3);
    }
""")
seek_slider.setCursor(QtCore.Qt.PointingHandCursor)

time_remaining = QtWidgets.QLabel("0:00", now_page)
time_remaining.setGeometry(270, 330, 50, 20)
time_remaining.setAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
time_remaining.setStyleSheet("color: #48404d; font-size: 12px; font-weight: bold;")

# slider dragging control + seek
seek_slider.sliderPressed.connect(lambda: globals().update({'slider_dragging': True}))
seek_slider.sliderReleased.connect(lambda: globals().update({'slider_dragging': False}))
seek_slider.sliderReleased.connect(seek_to_position)

stack.setCurrentIndex(0)

# bottom control bar
control_bar = QtWidgets.QWidget(window)
control_bar.setGeometry(0, 370, 350, 52)
control_bar.setStyleSheet("background-color: #e6b5b8; border: 2px solid rgba(72, 64, 77, 0.3);")
layout = QtWidgets.QHBoxLayout(control_bar)
layout.setContentsMargins(5, 2, 5, 2)
layout.setSpacing(5)

button_style = """
    QPushButton {
        background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                                    stop:0 #fae5e2, stop:1 #e6b5b8);
        color: #48404d;
        font-size: 16px;
        font-weight: bold;
        border: 1px solid rgba(72,64,77, 0.3);
        border-radius: 5px;
        outline: none;
        padding: 4px 6px;
    }
    QPushButton:hover {
        background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                                    stop:0 rgba(255, 240, 240, 0.85),
                                    stop:1 rgba(250, 229, 226, 0.85));
        border: 2px solid rgba(167, 118, 124, 0.8);
        padding: 3px 5px;
    }
    QPushButton:pressed {
        background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                                    stop:0 rgba(230, 181, 184, 0.65),
                                    stop:1 rgba(167, 118, 124, 0.65));
        border: 2px solid rgba(167, 118, 124, 0.8);
        padding-left: 8px;
        padding-top: 8px;
    }
"""

view_btn = QtWidgets.QPushButton()
view_btn.setIcon(QtGui.QIcon("buttons/home.png"))
view_btn.setIconSize(QtCore.QSize(20, 20))
view_btn.setFixedSize(50, 40)
view_btn.setStyleSheet(button_style)
view_btn.clicked.connect(toggle_view)

play_pause_btn = QtWidgets.QPushButton()
play_pause_btn.setIcon(QtGui.QIcon("buttons/play-button.png"))
play_pause_btn.setIconSize(QtCore.QSize(24, 24))
play_pause_btn.setFixedSize(50, 40)
play_pause_btn.setStyleSheet(button_style)
play_pause_btn.clicked.connect(toggle_play)

prev_btn = QtWidgets.QPushButton()
prev_btn.setIcon(QtGui.QIcon("buttons/back-button.png"))
prev_btn.setIconSize(QtCore.QSize(24, 24))
prev_btn.setFixedSize(50, 40)
prev_btn.setStyleSheet(button_style)
prev_btn.clicked.connect(prev_song)

next_btn = QtWidgets.QPushButton()
next_btn.setIcon(QtGui.QIcon("buttons/next.png"))
next_btn.setIconSize(QtCore.QSize(24, 24))
next_btn.setFixedSize(50, 40)
next_btn.setStyleSheet(button_style)
next_btn.clicked.connect(next_song)

shuffle_btn = QtWidgets.QPushButton()
shuffle_btn.setIcon(QtGui.QIcon("buttons/arrow.png"))
shuffle_btn.setIconSize(QtCore.QSize(24, 24))
shuffle_btn.setFixedSize(50, 40)
shuffle_btn.setStyleSheet(button_style)
shuffle_btn.clicked.connect(shuffle_songs)

layout.addWidget(view_btn)
layout.addWidget(prev_btn)
layout.addWidget(play_pause_btn)
layout.addWidget(next_btn)
layout.addWidget(shuffle_btn)

# timer to update time display
timer = QtCore.QTimer()
timer.timeout.connect(update_time_display)
timer.start(500)

window.show()
sys.exit(app.exec_())