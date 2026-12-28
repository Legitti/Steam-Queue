# Steam Queue v1.2.1

A Windows desktop app by [Legitti](https://legitti.com/) for managing a Steam game queue and running timed sessions or tracking Steam Trading Card drops.

**[Download v1.2.1 for Windows x64](https://github.com/Legitti/Steam-Queue/raw/refs/heads/main/downloads/SteamQueue-1.2.1.exe)** · [Releases](https://github.com/Legitti/Steam-Queue/releases) · [Python source](SteamQueue.py)

![Steam Queue with a sample library and three active timers](SteamQueue-preview.png?v=1.2.1)

**Upgrading from an earlier version?** Exit the old copy from its tray menu before opening the new EXE. If startup was enabled, disable it in the old copy first and enable it again in the new copy. Your saved queue and settings carry over.

**Security notice** — A Windows Defender detection was reported for the earlier v1.2 executable. The cause remains unverified. This build is unsigned. If Defender flags it, leave it quarantined and report the detection. [SHA-256 checksums](downloads/SHA256SUMS.txt) identify the files and cannot determine safety.

## Getting started

1. Save the unsigned EXE in a permanent folder. It includes Python and unpacks a temporary runtime when launched. Alternatively, run `python SteamQueue.py` with 64-bit Python 3.9 or later and Tkinter.
2. Open Steam and sign in. In **Settings**, review the detected Steamworks DLL or select one from a trusted local installation. The app loads native code from this file.
3. **Import TXT** accepts one AppID per line, optionally followed by `# Game name`. To fetch your library instead, set your 17-digit Steam ID in **Settings**, click **Fetch games**, and enter your [Steam Web API key](https://steamcommunity.com/dev/apikey). On Windows, **Remember key** is enabled by default and stores the key encrypted for your Windows user with DPAPI. Uncheck it before fetching to prevent saving. **Forget key** deletes the saved copy for this Steam ID.
4. Choose **Unplayed** and **Queue visible**, then press **Start** to run the queue with your configured concurrency. To run just the highlighted games, select rows with Ctrl or Shift, check **Selected only (32 max)**, and press **Start**. Both modes respect the run limit and optional shuffle.
5. The same button switches to **Stop** while running. Stopping leaves interrupted games in the queue.

The gold bar and percentage show progress through the current game or batch. The **Run** counter shows processed games and the overall percentage including partial timers. A failed attempt counts as processed but remains queued for retry.

Steam Queue attempts to report games as running without launching the games themselves. Automated idling may violate Steam rules. **Completed** means a local timer finished. Refresh your library to check credited minutes. Steam may not credit every session.

## Trading cards

![Cards view showing sample data](SteamQueue-cards.png)

1. [Download Card Helper](downloads/SteamQueue-CardHelper.zip?raw=true) and extract it to a permanent folder. In your default browser, open `chrome://extensions` or `edge://extensions`, enable **Developer mode**, choose **Load unpacked**, and select the folder containing `manifest.json`.
2. Sign in to the same account in the Steam desktop client and Steam Community in that browser. Save your 17-digit Steam ID in **Settings**.
3. Choose **Fetch games → Fetch cards**. Leave the Badges tab open and awake. The helper reads badge pages in English and lists games with remaining drops. This scan does not require a Web API key.
4. Review **Cards** and press **Start**. The app checks each game before starting it, then about every two minutes. It removes the game from Cards when Steam reports zero remaining drops. The bar tracks drops across the scan. Timed queue settings and history are separate.
5. **Stop** ends the session. Fetch again after stopping, losing the connection, or seeing a Steam error. An unreadable count never counts as zero.

**Account risk** — Automated idling may violate Steam rules. Steam controls eligibility and timing. An unchanged count can keep a game running indefinitely. The helper needs an existing browser sign-in. It sends game IDs, titles, counts and scan status to a temporary listener on this PC. It does not send cookies or passwords to Steam Queue. [Review the extension source](CardHelper/).

The scan and worker flow was tested with simulated Steam responses. Live card awards have not been verified.

## Settings

![Steam Queue Settings with sample values](SteamQueue-settings.png)

The header, title bar, Settings and tray tooltip show the running version. If an older window opens, choose **Quit** and launch the new EXE again.

**Queue ETA** uses each batch’s longest timer and the gaps between batches. Launch delays can extend the estimate. Steam controls card timing, so card mode has no fixed ETA.

## Controls and storage

- Adjust the duration range, gap between batches, simultaneous games, and run limit in **Settings**. Equal minimum and maximum times give a fixed duration.
- **Quit**, **Ctrl+Q**, and **Exit Steam Queue** in the tray menu close the app and stop its workers. Interrupted games remain queued.
- **Close to tray** hides the app without stopping the queue. **X** hides the window by default. Turn off **Close to system tray** in Settings to have X exit. Launching the same version again brings back the existing window.
- The app reads the system DPI at launch and sizes the controls to fit the available screen. Restart after changing display scaling. The screenshot above uses sample data on a 200% test display.
- Optional Windows startup opens the app at sign-in. It does not start the queue. Disable this option before moving or deleting the EXE.
- Settings and queue history are stored in `%LOCALAPPDATA%\SteamQueue\progress.json`. Failed and interrupted games remain queued.

## Build and credits

The included NSIS script targets a 64-bit Unicode build. Place a clean Windows x64 CPython runtime with Tcl/Tk, standard library, DLLs and licenses in `pywin/` beside the script. The release uses Python 3.12.10 and NSIS 3.11. Run `makensis SteamQueue.nsi` from this directory.

[Comfortaa](https://github.com/google/fonts/tree/main/ofl/comfortaa) and [Quicksand](https://github.com/google/fonts/tree/main/ofl/quicksand) are included under the SIL Open Font License. License texts are embedded in the Python source. [Font Awesome Free 6.7.2](https://fontawesome.com/) icons by Fonticons, Inc. were recolored and rasterized under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

Steam Queue is an independent project and is unaffiliated with Valve.
