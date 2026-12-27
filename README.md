# Steam Queue

A Windows desktop app by [Legitti](https://legitti.com/) for managing a Steam game queue and running timed idle sessions.

**[Download the Windows x64 EXE](https://github.com/Legitti/Steam-Queue/raw/refs/heads/main/downloads/SteamQueue-1.0.0.exe)** · [Releases](https://github.com/Legitti/Steam-Queue/releases) · [Python source](SteamQueue.py)

![Steam Queue with a sample library and three active timers](SteamQueue-preview.png)

## Getting started

1. Save the unsigned EXE in a permanent folder. It includes Python and unpacks a temporary runtime when launched. Alternatively, run `python SteamQueue.py` with 64-bit Python 3.9 or later and Tkinter.
2. Open Steam and sign in. In **Settings**, review the detected Steamworks DLL or select one from a trusted local installation. The app loads native code from this file.
3. **Import TXT** accepts one AppID per line, optionally followed by `# Game name`. To fetch your library instead, set your 17-digit Steam ID in **Settings**, click **Fetch games**, and enter your [Steam Web API key](https://steamcommunity.com/dev/apikey). The app sends the key to Steam without saving it.
4. Choose **Unplayed** and **Queue visible**, or select individual games. **Start queue** follows your concurrency setting. **Start selected** runs only highlighted games in batches of up to 32. Both respect the run limit and optional shuffle.

Steam Queue attempts to report games as running without launching the games themselves. Automated idling may violate Steam rules. **Completed** means a local timer finished. Refresh your library to check credited minutes. Steam may not credit every session.

## Controls and storage

- Adjust the duration range, gap between batches, simultaneous games, and run limit in **Settings**. Equal minimum and maximum times give a fixed duration.
- Close the window to keep the queue running in the Windows tray. Hover for progress, click to restore, or right-click to exit. Ctrl+Q also quits.
- Optional Windows startup opens the app at sign-in. It does not start the queue. Disable this option before moving or deleting the EXE.
- Settings and queue history are stored in `%LOCALAPPDATA%\SteamQueue\progress.json`. Failed and interrupted games remain queued.

## Build and credits

The included NSIS script targets a 64-bit Unicode build. Place a clean Windows x64 CPython runtime with Tcl/Tk, standard library, DLLs and licenses in `pywin/` beside the script. The release uses Python 3.12.10 and NSIS 3.11. Run `makensis SteamQueue.nsi` from this directory.

[Comfortaa](https://github.com/google/fonts/tree/main/ofl/comfortaa) and [Quicksand](https://github.com/google/fonts/tree/main/ofl/quicksand) are included under the SIL Open Font License. License texts are embedded in the Python source. [Font Awesome Free 6.7.2](https://fontawesome.com/) icons by Fonticons, Inc. were recolored and rasterized under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

Steam Queue is an independent project and is unaffiliated with Valve.
