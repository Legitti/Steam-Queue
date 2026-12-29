# Steam Queue

A Windows desktop app by [Legitti](https://legitti.com/) for managing a Steam game queue and running timed sessions or tracking Steam Trading Card drops.

**Latest stable release · [v1.4.0 release notes](https://github.com/Legitti/Steam-Queue/releases/tag/v1.4.0)**

[**Download for Windows x64**](https://github.com/Legitti/Steam-Queue/raw/refs/tags/v1.4.0/downloads/SteamQueue-1.4.0.exe) · [Windows ZIP](https://github.com/Legitti/Steam-Queue/raw/refs/tags/v1.4.0/downloads/SteamQueue-1.4.0-Windows.zip) · [Source ZIP](https://github.com/Legitti/Steam-Queue/raw/refs/tags/v1.4.0/downloads/SteamQueue-1.4.0-source.zip) · [SHA-256 checksums](https://github.com/Legitti/Steam-Queue/blob/v1.4.0/downloads/SHA256SUMS.txt)

![Steam Queue with a sample library and eleven queued games](SteamQueue-preview.png?v=1.4.0)

## New in v1.4.0

### Steam profile
- Steam Login now lives in the main window. The account button shows your display name and a green check when Steam verifies your session.
- Your avatar appears beside your Steam ID and on the account button. Switching accounts clears the previous profile.
- Card scans reuse your sign-in. Checking your account keeps the current tab and search in place.

### Interface
- The top stats bar has a black border around its straight edges and rounded corners.
- Scan Games now refreshes your library and playtime. On the Cards tab, the same button becomes Rescan.
- Patch notes use grouped bullet lists, with the version and update status on one line.

![Steam Queue update window](SteamQueue-updates.png)

## Getting started

1. Save the unsigned EXE in a permanent folder. It includes Python and unpacks a temporary runtime when launched. For avatar support when running from source, install `python -m pip install -r requirements.txt`. Run `python SteamQueue.py` with 64-bit Python 3.9 or later and Tkinter.
2. Open Steam and sign in. In **Settings**, review the detected Steamworks DLL or select one from a trusted local installation. The app loads native code from this file.
3. **Import Queue** beside **Export Queue** accepts one AppID per line, optionally followed by `# Game name`. To scan your Steam library, choose **Scan Games**. Enter your 17-digit Steam ID and [Steam Web API key](https://steamcommunity.com/dev/apikey) in **Settings → Steam Library**, then choose **Scan Library**. Windows saves the key using DPAPI by default. Uncheck **Remember key** for session-only use. Choose **Forget Key**, then **Save Settings** to delete it.
4. Choose **Unplayed** and **Queue visible**, then press **Start** to run the queue with your configured concurrency. To run just the highlighted games, select rows with Ctrl or Shift, check **Selected only (32 max)**, and press **Start**. Both modes respect the run limit and optional shuffle.
5. The same button switches to **Stop** while running. Stopping leaves interrupted games in the queue.

The gold bar and percentage show progress through the current game or batch. The **Run** counter shows processed games and the overall percentage including partial timers. A failed attempt counts as processed but remains queued for retry.

Steam Queue attempts to report games as running without launching the games themselves. Automated idling may violate Steam rules. **Completed** means a local timer finished. Refresh your library to check credited minutes. Steam may not credit every session.

## Library and queue

- **Scan Games** updates the library and playtime using your saved Web API key. If needed, enter the key and choose **Scan Library**. Card scanning is separate.
- Click a column heading to sort, then click again to reverse. Sorting affects the view. **Queue Visible** adds new games in the displayed order.
- Search for a name, AppID, or playtime. Try `0m`, `<30m`, `>=2h`, or `minutes=90`. In Cards, time searches use library playtime when available.
- **Exclude Betas** hides titles containing Beta, Playtest, or Public Test Server and skips them in timed and card runs. The filter uses the title and can miss unmarked test builds or match unrelated names. Excluded games stay saved.
- **Stop After Batch** finishes the current timers and keeps the remaining games queued. **Stop** interrupts immediately. The elapsed clock includes gaps. The batch bar follows the longest remaining timer, while the overall percentage includes progress across all games.

## Trading cards

![Cards with sample remaining drops](SteamQueue-cards.png)

1. Install the [WebView2 Evergreen Runtime](https://developer.microsoft.com/microsoft-edge/webview2/) if needed. Use Windows x64 with .NET Framework 4.8. Remove the old Card Helper extension.
2. Save your 17-digit Steam ID in **Settings**. Choose **Steam Login** to check the embedded session. If prompted, use Steam Mobile to scan the QR code. Check the Steam domain, device and location before approving. The status shows the last check for the embedded account, independently of the Steam desktop client.
3. Choose **Cards → Rescan**. For a full scan, choose **Settings → Steam Library**, enable **Scan all badge pages**, then choose **Scan Cards**. The first scan defaults to page one. Rescan remembers the most recent successful scope and time for each account.
4. **Start** or **Resume** checks the saved games and rechecks about every two minutes. A verified zero removes the game. Steam controls eligibility and timing. A game can run indefinitely if the count stays unchanged.

WebView2 keeps a local profile per Steam ID. Steam can require fresh approval. To clear a profile, choose **Clear Login** in the Steam sign-in window. See [card setup](Card-Setup.txt). Card scans use Steam Community without an API key. Native Windows QR sign-in, session persistence and live card awards have not been verified. Tests used simulated Steam responses and Wine.

## Profile and settings

Steam Queue loads public profile details and avatar images from Steam after verifying the account. It keeps these details in memory. A clock marks a pending check, a minus marks an unchecked or signed-out session, and an exclamation mark signals a sign-in problem. Screenshots use a sample account and avatar.


![Steam Queue Settings with sample values](SteamQueue-settings.png)

The header, title bar, Settings and tray tooltip show the running version. If an older window opens, press **Ctrl+Q** and launch the new EXE again.

**Queue ETA** uses each batch’s longest timer and the gaps between batches. Launch delays can extend the estimate. Steam controls card timing, so card mode has no fixed ETA.

## Controls and storage

- Adjust the duration range, gap between batches, simultaneous games, and run limit in **Settings**. Equal minimum and maximum times give a fixed duration. Setting either time to zero runs the batch until you stop it. A run limit of zero (∞) removes the cap on game count.
- **Ctrl+Q** and **Exit Steam Queue** in the tray menu close the app and stop its workers. Interrupted games remain queued.
- **X** hides the window in the tray by default and keeps the queue running. Turn off **Close to system tray** in Settings to have X exit. Launching the same version again brings back the existing window.
- The app reads the system DPI at launch and sizes the controls to fit the available screen. Restart after changing display scaling. The screenshot above uses sample data on a test display.
- Optional Windows startup opens the app at sign-in. It does not start the queue. Disable this option before moving or deleting the EXE.
- Settings and queue history are stored in `%LOCALAPPDATA%\SteamQueue\progress.json`. Failed and interrupted games remain queued.

## Build and credits

See the [Windows host](WindowsHost/README.txt) and [SteamView build notes](SteamView/BUILD.txt) for the bundled helpers. The included NSIS script targets a 64-bit Unicode build. Place a clean Windows x64 CPython runtime with Tcl/Tk, standard library, DLLs and licenses in `pywin/` beside the script. The release uses Python 3.12.10 and NSIS 3.11. Install Pillow into the bundled runtime before packaging. Run `makensis SteamQueue.nsi` from this directory.

[Comfortaa](https://github.com/google/fonts/tree/main/ofl/comfortaa) and [Quicksand](https://github.com/google/fonts/tree/main/ofl/quicksand) are included under the SIL Open Font License. License texts are embedded in the Python source. [Font Awesome Free 6.7.2](https://fontawesome.com/) icons by Fonticons, Inc. were recolored and rasterized under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

Steam Queue is an independent project and is unaffiliated with Valve.
