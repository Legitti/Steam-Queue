# Steam Queue

A Windows desktop app by [Legitti](https://legitti.com/) for managing a Steam game queue and running timed sessions or tracking Steam Trading Card drops.

**Latest stable release · [v1.3.2 release notes](https://github.com/Legitti/Steam-Queue/releases/tag/v1.3.2)**

[**Download for Windows x64**](https://github.com/Legitti/Steam-Queue/raw/refs/tags/v1.3.2/downloads/SteamQueue-1.3.2.exe) · [Windows ZIP](https://github.com/Legitti/Steam-Queue/raw/refs/tags/v1.3.2/downloads/SteamQueue-1.3.2-Windows.zip) · [Source ZIP](https://github.com/Legitti/Steam-Queue/raw/refs/tags/v1.3.2/downloads/SteamQueue-1.3.2-source.zip) · [SHA-256 checksums](https://github.com/Legitti/Steam-Queue/blob/v1.3.2/downloads/SHA256SUMS.txt)

**[Try v1.3.3-BETA.7](https://github.com/Legitti/Steam-Queue/releases/tag/v1.3.3-BETA.7)** · [Beta EXE](https://github.com/Legitti/Steam-Queue/raw/refs/tags/v1.3.3-BETA.7/downloads/SteamQueue-1.3.3-BETA.7.exe) · [Beta preview](SteamQueue-1.3.3-BETA.7-preview.png)

The beta fixes the `GetWindowSubclass` startup error, reduces redraws during resizing and checks your saved Steam Community login at launch. **Stop After Batch** stays checked across timed runs. The footer no longer has tray or quit buttons. Use **X** to follow your tray setting and **Ctrl+Q** to exit.

The source on `main` tracks this beta. The guide and screenshots below describe [stable v1.3.2](https://github.com/Legitti/Steam-Queue/tree/v1.3.2).

![Steam Queue with a sample library and eleven queued games](SteamQueue-preview.png?v=1.3.2)

## New in v1.3.2

- **Window movement** — Drag the title, stats, status bar or empty space. Windows moves the frame and contents together. Launching Steam Queue again restores the existing window.
- **Display scaling** — Text, controls and icons render more sharply at 125% Windows scaling.
- **Queue controls** — The Queue count follows your search and beta filters. The scrollbar sits inside the game list.
- **Timers and limits** — Set either duration to zero to run one batch until you press **Stop**. Separately, a run limit of zero (∞) removes the cap on how many games a run can include.
- **Updates** — Steam Queue checks GitHub for stable releases at startup. Open **Updates & Patch Notes** to review changes and download an EXE. The app verifies the download against the release’s SHA-256 checksums before you choose when to restart.

![Steam Queue update window](SteamQueue-updates.png)

## Getting started

1. Save the unsigned EXE in a permanent folder. It includes Python and unpacks a temporary runtime when launched. Alternatively, run `python SteamQueue.py` with 64-bit Python 3.9 or later and Tkinter.
2. Open Steam and sign in. In **Settings**, review the detected Steamworks DLL or select one from a trusted local installation. The app loads native code from this file.
3. **Import TXT** accepts one AppID per line, optionally followed by `# Game name`. To fetch your library instead, set your 17-digit Steam ID in **Settings**, click **Fetch games**, and enter your [Steam Web API key](https://steamcommunity.com/dev/apikey). On Windows, **Remember key** is enabled by default and stores the key encrypted for your Windows user with DPAPI. Uncheck it before fetching to prevent saving. **Forget key** deletes the saved copy for this Steam ID.
4. Choose **Unplayed** and **Queue visible**, then press **Start** to run the queue with your configured concurrency. To run just the highlighted games, select rows with Ctrl or Shift, check **Selected only (32 max)**, and press **Start**. Both modes respect the run limit and optional shuffle.
5. The same button switches to **Stop** while running. Stopping leaves interrupted games in the queue.

The gold bar and percentage show progress through the current game or batch. The **Run** counter shows processed games and the overall percentage including partial timers. A failed attempt counts as processed but remains queued for retry.

Steam Queue attempts to report games as running without launching the games themselves. Automated idling may violate Steam rules. **Completed** means a local timer finished. Refresh your library to check credited minutes. Steam may not credit every session.

## Library and queue

- **Refresh Games** updates the library and playtime using your saved Web API key. If needed, enter the key and choose **Fetch Library**. Card scanning is separate.
- Click a column heading to sort, then click again to reverse. Sorting affects the view. **Queue Visible** adds new games in the displayed order.
- Search for a name, AppID, or playtime. Try `0m`, `<30m`, `>=2h`, or `minutes=90`. In Cards, time searches use library playtime when available.
- **Exclude Betas** hides titles containing Beta, Playtest, or Public Test Server and skips them in timed and card runs. The filter uses the title and can miss unmarked test builds or match unrelated names. Excluded games stay saved.
- **Stop After Batch** finishes the current timers and keeps the remaining games queued. **Stop** interrupts immediately. The elapsed clock includes gaps. The batch bar follows the longest remaining timer, while the overall percentage includes progress across all games.

## Trading cards

![Cards with sample remaining drops](SteamQueue-cards.png)

1. Install the [WebView2 Evergreen Runtime](https://developer.microsoft.com/microsoft-edge/webview2/) if needed. Use Windows x64 with .NET Framework 4.8. Remove the old Card Helper extension.
2. Save your 17-digit Steam ID in **Settings**. Choose **Steam Login** to check the embedded session. If prompted, use Steam Mobile to scan the QR code. Check the Steam domain, device and location before approving. The status shows the last check for the embedded account, independently of the Steam desktop client.
3. Choose **Cards → Re-scan**. For a full scan, choose **Fetch Games**, enable **Scan all badge pages**, then choose **Fetch Cards**. The first scan defaults to page one. Re-scan remembers the most recent successful scope and time for each account.
4. **Start** or **Resume** checks the saved games and rechecks about every two minutes. A verified zero removes the game. Steam controls eligibility and timing. A game can run indefinitely if the count stays unchanged.

WebView2 keeps a local profile per Steam ID. Steam can require fresh approval. To clear a profile, use **Fetch Games → Steam QR Sign-in → Clear Login**. See [card setup](Card-Setup.txt). Card scans use Steam Community without an API key. Native Windows QR sign-in, session persistence and live card awards have not been verified. Tests used simulated Steam responses and Wine.

## Settings

![Steam Queue Settings with sample values](SteamQueue-settings.png)

The header, title bar, Settings and tray tooltip show the running version. If an older window opens, choose **Quit** and launch the new EXE again.

**Queue ETA** uses each batch’s longest timer and the gaps between batches. Launch delays can extend the estimate. Steam controls card timing, so card mode has no fixed ETA.

## Controls and storage

- Adjust the duration range, gap between batches, simultaneous games, and run limit in **Settings**. Equal minimum and maximum times give a fixed duration. Setting either time to zero runs the batch until you stop it. A run limit of zero (∞) removes the cap on game count.
- **Quit**, **Ctrl+Q**, and **Exit Steam Queue** in the tray menu close the app and stop its workers. Interrupted games remain queued.
- **Close to tray** hides the app without stopping the queue. **X** hides the window by default. Turn off **Close to system tray** in Settings to have X exit. Launching the same version again brings back the existing window.
- The app reads the system DPI at launch and sizes the controls to fit the available screen. Restart after changing display scaling. The screenshot above uses sample data on a 200% test display.
- Optional Windows startup opens the app at sign-in. It does not start the queue. Disable this option before moving or deleting the EXE.
- Settings and queue history are stored in `%LOCALAPPDATA%\SteamQueue\progress.json`. Failed and interrupted games remain queued.

## Build and credits

See the [Windows host](WindowsHost/README.txt) and [SteamView build notes](SteamView/BUILD.txt) for the bundled helpers. The included NSIS script targets a 64-bit Unicode build. Place a clean Windows x64 CPython runtime with Tcl/Tk, standard library, DLLs and licenses in `pywin/` beside the script. The release uses Python 3.12.10 and NSIS 3.11. Run `makensis SteamQueue.nsi` from this directory.

[Comfortaa](https://github.com/google/fonts/tree/main/ofl/comfortaa) and [Quicksand](https://github.com/google/fonts/tree/main/ofl/quicksand) are included under the SIL Open Font License. License texts are embedded in the Python source. [Font Awesome Free 6.7.2](https://fontawesome.com/) icons by Fonticons, Inc. were recolored and rasterized under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

Steam Queue is an independent project and is unaffiliated with Valve.
