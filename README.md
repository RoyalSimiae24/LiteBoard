# LiteBoard

A free, lightweight soundboard and virtual mic for Windows that you can control from your phone. It's a stripped-down Voicemod without the limits.

- **Any length, full quality.** Sounds stream from disk and are decoded on the fly. A 3-hour mix uses the same memory as a 2-second clip. Audio is never re-encoded and is mixed as 32-bit float at 48 kHz.
- **No keyboard input delay.** Hotkeys use Windows' `RegisterHotKey` instead of a keyboard hook (see "Why no input lag" below).
- **Mic and sounds in one virtual mic.** Your mic goes through noise suppression, gets mixed with your sounds and comes out as one mic your games and Discord can use.
- **Phone remote.** Scan a QR code and your phone gets the full soundboard in its browser. There's nothing to install from an app store.
- **Temporary YouTube sounds.** Paste a link and it's playable in a few seconds. It's deleted when LiteBoard closes unless you tap **Keep**.
- Drag and drop files, set a start/end trim and volume per sound, search, and reorder sounds by dragging.
- Supports mp3, wav, ogg, opus, flac, m4a, aac, webm, wma, and even video files like mp4/mkv (it uses their audio track).

---

## 1. One-time setup

### Install VB-Audio Virtual Cable (free)
Download it from **vb-audio.com/Cable** and run `VBCABLE_Setup_x64.exe` as administrator. Then **reboot**.
This adds two devices:
- **CABLE Input**: LiteBoard sends audio *into* this one.
- **CABLE Output**: games and Discord use this one as their microphone.

### Get LiteBoard.exe and the phone app
Go to **Releases** on this repo page (right side, or `/releases`) and open the newest one. It has two files:
- **LiteBoard-windows.zip** (for the PC). Unzip it, open the `LiteBoard` folder inside and run **LiteBoard.exe**. Keep the exe together with the `_internal` folder next to it. If Windows shows "Windows protected your PC", click **More info → Run anyway**. That warning appears because the app isn't from a paid, signed publisher.
- **LiteBoard-Remote.apk** (for your Android phone). See "Phone remote" below.

> The green **Code → Download ZIP** button gives you the *source code*, not the app. Use Releases instead.

Every push to `main` builds a fresh release automatically.

**Or build it on your PC yourself**
1. Install Python 3.12 (`winget install Python.Python.3.12`, or from python.org with "Add to PATH" ticked).
2. Double-click `build.bat` and wait a few minutes.
3. Your app is `dist\LiteBoard\LiteBoard.exe`. You can move the whole `LiteBoard` folder anywhere you like.


## 2. First launch
1. Run `LiteBoard.exe`. The control panel opens in your browser and a purple icon appears in the system tray.
2. Windows Firewall will ask about network access. Tick **Private networks** and click Allow. This is what lets your phone connect.
3. Open **⚙ Settings**. LiteBoard tries to fill these in automatically:
   - **Your real mic**: your headset mic.
   - **Virtual mic output**: **CABLE Input (VB-Audio Virtual Cable)**.
   - **Headphones**: where *you* hear the sounds.
4. In your game and in Discord, set the **microphone / input device to "CABLE Output (VB-Audio Virtual Cable)"**.

Closing the browser tab doesn't close LiteBoard. To quit, right-click the tray icon and choose **Quit**. Keeping the panel closed while gaming uses the least resources.

## 3. Phone remote (Android app)
1. On your phone, open this repo's newest Release and download **LiteBoard-Remote.apk**.
2. Tap the download to install it. Android will ask you to allow installs from your browser ("Install unknown apps"). Allow it once, then go back and install.
3. Open **LiteBoard** on your phone while LiteBoard is running on your PC and both are on the same Wi-Fi. The app finds your PC by itself.
4. Type the 6-digit **PIN** shown on the PC (**Settings → Phone remote**). The PIN stops other people on your Wi-Fi from controlling your board.

In the app:
- **Tap** a sound to play it. Tap it again to stop it (or restart it, depending on your setting).
- **Long-press** a sound to change its volume, rename it, keep a YouTube sound permanently, or delete it.
- **■ Stop** stops everything, and the **Mic** button mutes or unmutes your mic.
- **YouTube:** in the YouTube app, tap **Share → LiteBoard** and the video's audio is added as a temporary sound. You can also paste a link.
- **+ File** uploads audio from your phone to the PC. You can also share an audio file to LiteBoard from another app.
- ⚙ has the volume sliders and the noise suppression and voice gate switches.

New versions install over the old one, so there's no need to uninstall first.
If the app can't find your PC, type the PC's address shown under **Settings → Phone remote** on the PC (the numbers before `:8765`), and make sure Windows Firewall allows LiteBoard on **Private** networks.

(You can also scan the QR code on the PC to use the same board in your phone's browser.)

## 4. Hotkeys
Hover a sound, click **⋯**, click the Hotkey box and press the combo you want.
Good choices: **numpad keys** (keep NumLock on), **F13–F24** (if you have macro keys), or **Ctrl+Alt+something**.
You can also set global hotkeys in Settings for: stop all sounds, mute/unmute mic, and noise suppression on/off.

**Why no input lag:** Voicemod (and most soundboards) install a *low-level keyboard hook*. With a hook, every key you press passes through their app before your game gets it, so whenever their app stutters, your inputs stutter too. LiteBoard asks Windows to watch for only your exact hotkey combos. Every other keystroke goes straight to your game. The one trade-off is that a combo you bind is reserved for LiteBoard, so your game won't see that particular combo.

## 5. Noise suppression
LiteBoard has **RNNoise** built in. It's open source, very light on CPU, and adds about 10 ms of delay. There's also a **voice gate** that silences the mic between words using RNNoise's speech detection. If quiet words get cut off, lower the gate sensitivity. If background noise leaks through, raise it.

To be honest about quality: RNNoise is good, but **Krisp is better** on loud, messy noise like a mechanical keyboard right next to the mic. Krisp's technology is closed and paid, so it can't be put inside a free app, and no free built-in suppressor is guaranteed to beat it. You can still use something stronger, because LiteBoard accepts **any** mic as its input:
- **NVIDIA Broadcast** (free, needs an NVIDIA RTX card): in LiteBoard set *Your real mic* to **"Microphone (NVIDIA Broadcast)"** and turn LiteBoard's noise suppression **off**. This runs on your GPU and is in the same league as Krisp.
- **Krisp's app** (free tier has a daily limit): same idea. Pick the Krisp microphone as LiteBoard's input.
- **Discord only:** Discord already has Krisp built in for free (Voice settings → Noise Suppression → Krisp). Just don't run two suppressors at once, or your voice can sound underwater.

## 6. Tips
- **Push-to-talk games:** your sounds only go through while you hold PTT, the same as your voice. Use voice activation if you want sounds to play hands-free.
- **Volume:** *Volume into mic* is what your friends hear. *Volume in headphones* is what you hear. Each sound also has its own volume.
- **YouTube:** paste a link, including `?t=90` style timestamps (it'll start there). You can trim any sound with Start/End in the ⋯ menu. YouTube audio is saved in its original quality with no re-encoding. The downloader (yt-dlp) updates itself automatically.
- **Start with Windows:** press Win+R, type `shell:startup`, and create a shortcut to `LiteBoard.exe` there. Add ` --hidden` to the end of the shortcut's Target so it starts quietly in the tray.
- Your sounds and settings live in the `data` folder next to the exe. Back that folder up to keep everything.

## 7. Troubleshooting
| Problem | Fix |
|---|---|
| Crackly or robotic audio | Settings → **Restart audio**. In Windows Sound settings set CABLE Input and CABLE Output to **48000 Hz**. |
| Friends can't hear sounds | In the game or Discord, check the mic is set to **CABLE Output**, and check that *Volume into mic* isn't at 0. |
| Phone can't connect | Make sure both are on the same Wi-Fi (not a guest network), and allow LiteBoard in Windows Firewall (Private). |
| Hotkey "could not register" | Another program is already using that combo. Pick another one. |
| YouTube link fails | Wait a minute and try again (yt-dlp may be updating). If it keeps failing, delete `data\bin\yt-dlp.exe` and LiteBoard will download a fresh copy. |

## How it's built (for tinkering)
- `liteboard/engine.py`: audio engine (mic → RNNoise → mix → virtual mic; monitor output)
- `liteboard/denoise.py`: RNNoise + voice gate
- `liteboard/hotkeys.py`: RegisterHotKey listener
- `liteboard/youtube.py`: yt-dlp temp downloads
- `liteboard/server.py` + `liteboard/web/index.html`: the control panel and phone remote
- `liteboard/app.py`: ties it together and runs the tray icon
