# Steam Queue v1.0

A Windows desktop app by [Legitti](https://legitti.com/) for managing a Steam game queue and running timed idle sessions.

**[Download v1.0 for Windows x64](https://github.com/Legitti/Steam-Queue/raw/refs/heads/main/downloads/SteamQueue-1.0.exe)** · [Releases](https://github.com/Legitti/Steam-Queue/releases) · [Python source](SteamQueue.py)

![Steam Queue with a sample library and three active timers](SteamQueue-preview.png?v=1.0)

**Upgrading from an earlier version?** Exit the old copy from its tray menu before opening the new EXE. If startup was enabled, disable it in the old copy first and enable it again in the new copy. Your saved queue and settings carry over.

## Getting started

1. Save the unsigned EXE in a permanent folder. It includes Python and unpacks a temporary runtime when launched. Alternatively, run `python SteamQueue.py` with 64-bit Python 3.9 or later and Tkinter.
2. Open Steam and sign in. In **Settings**, review the detected Steamworks DLL or select one from a trusted local installation. The app loads native code from this file.
3. **Import TXT** accepts one AppID per line, optionally followed by `# Game name`. To fetch your library instead, set your 17-digit Steam ID in **Settings**, click **Fetch games**, and enter your [Steam Web API key](https://steamcommunity.com/dev/apikey). The app sends the key to Steam without saving it.
4. Choose **Unplayed** and **Queue visible**, then press **Start** to run the queue with your configured concurrency. To run just the highlighted games, select rows with Ctrl or Shift, check **Selected only (32 max)**, and press **Start**. Both modes respect the run limit and optional shuffle.
5. The same button switches to **Stop** while running. Stopping leaves interrupted games in the queue.

The gold bar and percentage show progress through the current game or batch. The **Run** counter shows processed games and the overall percentage including partial timers. A failed attempt counts as processed but remains queued for retry.

Steam Queue attempts to report games as running without launching the games themselves. Automated idling may violate Steam rules. **Completed** means a local timer finished. Refresh your library to check credited minutes. Steam may not credit every session.

## Controls and storage

- Adjust the duration range, gap between batches, simultaneous games, and run limit in **Settings**. Equal minimum and maximum times give a fixed duration.
- **Quit**, **Ctrl+Q**, and **Exit Steam Queue** in the tray menu close the app and stop its workers. Interrupted games remain queued.
- **X** hides the window by default. Turn off **Close to system tray instead of quitting** in Settings to have X exit. Launching the same version again brings back the existing window.
- The app reads the system DPI at launch and sizes the controls to fit the available screen. Restart after changing display scaling. The screenshot above uses sample data on a 200% test display.
- Optional Windows startup opens the app at sign-in. It does not start the queue. Disable this option before moving or deleting the EXE.
- Settings and queue history are stored in `%LOCALAPPDATA%\SteamQueue\progress.json`. Failed and interrupted games remain queued.

## Build and credits

The included NSIS script targets a 64-bit Unicode build. Place a clean Windows x64 CPython runtime with Tcl/Tk, standard library, DLLs and licenses in `pywin/` beside the script. The release uses Python 3.12.10 and NSIS 3.11. Run `makensis SteamQueue.nsi` from this directory.

[Comfortaa](https://github.com/google/fonts/tree/main/ofl/comfortaa) and [Quicksand](https://github.com/google/fonts/tree/main/ofl/quicksand) are included under the SIL Open Font License. License texts are embedded in the Python source. [Font Awesome Free 6.7.2](https://fontawesome.com/) icons by Fonticons, Inc. were recolored and rasterized under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

Steam Queue is an independent project and is unaffiliated with Valve.
