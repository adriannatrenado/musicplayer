How to run the music player

1. Open Terminal 
press `Cmd+Space`, type "Terminal", hit Enter.

2. **Install Homebrew** (if you don't have it) – paste this and press Enter:

/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
   
It will ask for your Mac password (your login password); type it in (you won't see dots, that's normal).

3. **Install the tools** – copy and paste this whole block at once and press Enter:

brew install ffmpeg python3

pip3 install yt-dlp PyQt5

4. Get the music player files
cd ~/Desktop
git clone [the GitHub URL I sent you]
This will create a folder called musicplayer
Inside are music.py and a buttons/ folder with the icons.

5. Go into the folder
cd musicplayer
python3 music.py

A small window will open.

Paste any public or unlisted YouTube playlist URL into the pop‑up, and the songs will load.

7. Play music
Click a song in the list to play it.
Use the control bar at the bottom (play/pause, next, back, shuffle).
Click the house icon to switch between the playlist and the “now playing” view.

PLEASE BE SURE TO PAUSE MUSIC BEFORE CLOSING

8. Stop the music
If you close the window, the app usually stops everything.

If music keeps playing after you close the window:

Press Ctrl + C inside the Terminal where you ran the script.
If that doesn’t work, open a new Terminal window and type:
  pkill -9 ffplay
That instantly kills the audio, guaranteed.

