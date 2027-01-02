# DEVLOG

Working notes for the next session. Newest first.

















## 2027-01-02 — v12.8: duplicates in every folder menu

Sam didn't see the entry on Windows: 12.7 only had it for one folder in the file list and for the
background. `_space_tools_menu` now takes several paths and is also called from `_tile_menu`,
`_nav_menu` (through `_net_space_tools` for net: items) and `_results_menu`. `_item_menu` asks the
listing (`_is_folder`) instead of the drive, which could time out after 1.5 s. Test:
`DuplicatesMenuTest`.

## 2027-01-02 — v12.7: duplicate finder rebuilt, background task list

Sam asked for it (no GitHub issue): levels from name to hash plus lookalikes, mainly for pictures and
videos on an SMB share; background, several at once, resumable, no long-term records.

- `dupcheck.py` (engine, no widgets): Options, Check.run() → Groups, Journal, remove(). Listing and
  reading run on `_crew` threads, limited per drive by `_gate` (SPEEDS: net/ssd/hdd × effort).
  Content stages per same-size batch: head 64 KB (or all of it up to 256 KB) → four spots → 64 MB
  segments (1, 2, 4, 8 at a time, files that differ drop out early).
- `mediaprint.py`: 128-bit picture fingerprint + 4×4 colours; EXIF previews as a first pass (then
  likely matches are decoded fully); six video frames via ffmpeg, only for videos about equally
  long; songs by ffprobe tags; sound by ffmpeg's chromaprint muxer or fpcalc. Never use
  thumbs.video_frame here: it writes to the shared thumbnail cache (a record).
- Resume: the journal (data_dir/dupchecks/*.jsonl, 0600) holds per-file facts keyed by path, size
  and date. The folder listing is done again. Deleted on finish and cancel; kept on exit, crash or
  an unexpected error. Leftovers are offered 4 s after the first Explorer window opens.
- Dropped share: `Check._net` waits and retries; an unmounted share is noticed by its mount point.
- Same file through two mounts: mount_sources() (same source listed once), same inode + date on two
  connections, and same_file() right before removal (changes the date for a moment and looks at the
  other path; for doubt, a rename test). Covers an Unraid user share vs. disk share.
- `tasks.py` Hub + `explorer/taskui.py`: TaskButton in the status bar, rows in TransferWindow (now
  "Background tasks"). MainWindow.set_task feeds it. JobBar is no widget any more.
- Results aren't saved. An open result or a running check holds back a restart for an update
  (dupjobs.busy); a paused or waiting check doesn't, since it can be resumed.
- Address bar: ExplorerWindow._address_go / _go_out_to (shared with up()).
- Not tested on a real SMB or NFS mount: the dev container's kernel has no cifs. Tested with bind
  mounts and added delay (15,000 files at 5 ms: 40 s gentle, 10 s normal, 6 s fast).
- Ideas: rotated/cropped pictures, hard-linking instead of deleting, removing folders left empty.

## 2026-12-31 — v12.6: drop onto network drives in the nav pane

Sam: dragging a file from a share folder onto another mapped share (ultratemp) in the left
bar did nothing. Network drive rows have LOC "net:sys:<id>" / "net:user:<id>", which
dragMoveEvent/dropEvent rejected (not is_fs). NavPane._drop_loc maps them to their mount
point (LAZY, set only while connected). Test: test_gui_nav.NavDropOnDriveTest.

## 2026-12-31 — v12.5: address bar edit closed on Backspace / slash

Sam (Windows, This PC): couldn't type a path; Backspace and "/" left the field.
AddressBar.eventFilter ended editing on every FocusOut, and the QCompleter popup (folder
suggestions, shown after Backspace or a separator) takes focus with Qt.PopupFocusReason.
Now FocusOut with PopupFocusReason or a visible popup is ignored. QFileSystemModel root ""
on Windows (drives) instead of "/". Test: test_gui_nav.AddressEditTest.

## 2026-12-31 — v12.4: OPEN_ON_START

- Share server 1.4: with OPEN_ON_START, /api/claim also gives a key while claimed, for 15 minutes
  after a start (so older Caracals can use it too). Sam has it on; the default stays off.

## 2026-12-31 — v12.3: more computers on the share server

- Sam wanted a code in the docker log at each restart, plus an Allow button, plus the old code.
  Share server 1.3: POST /api/pair ({code} | {} asks | {id} polls), GET/POST /api/allow. The log
  code is per start and lasts 15 minutes, because logs are kept and copied; it's never the key.
  Each added computer gets its own key (table `keys`, hashes); with SHARE_KEY they get that one.
- There's no list of connected computers to remove one from yet (idea).

## 2026-12-31 — v12.2: download limits, storage limit, certificates

- Share server 1.2: column `once` now holds the number of downloads allowed (0 = no limit), API
  field `limit`. Old clients still send/read `once`; a new client refuses limits above 1 on an
  older server instead of making an unlimited link. POST /api/settings {max_gb}; MAX_GB locks it.
- caracal/tls.py: Python 3.13's VERIFY_X509_STRICT off for all our HTTPS. Sam's PC got "Missing
  Authority Key Identifier" for caracal.spazcat.com; a Let's Encrypt certificate has that field,
  so most likely something on that network or PC re-signs HTTPS (not confirmed).

## 2026-12-31 — v12.1: reading a refusal can fail too

- Sam (screenshots): thought Key was needed for encryption, didn't know if the cloud drive's
  sign-in counted, and settings search showed orphan notes without their buttons. Search:
  groups with property "whole", or whose "subtle" note matches, are shown whole.
- caracal.spazcat.com gave 502 from openresty: nothing answers behind the proxy. Sam's proxy
  forwards to http://caracal-share:8080 on `customnetex`, which is right. The published image was
  run in that layout behind nginx (root- and 99:100-owned data folder) and answered, so look at
  the container's status/log on the server (port 8090 taken?).
- 12.0's Windows job failed (test_proxy_that_hangs_up, timing): HTTPError 413 arrived, then
  exc.read() raised ConnectionAborted. shareserver._call and cloudapi.request now keep the
  status code. 12.0 has no Windows installer because of it.

## 2026-12-30 — v12.0: encryption switch on a live direct share

- Sam: encryption as a checkbox, on by default, quick to turn off. directshare.set_encrypted()
  flips a running share; the token stays, only the matching scheme answers.
- The container's encryption on disk has no switch: it costs the recipient nothing.
- Caracal Share runs on Sam's Unraid (see Project Notes). The image was public right away.

## 2026-12-30 — v11.9: Caracal Share container (links that work from anywhere)

- Sam: likes the direct share; wants a simple companion container for WAN links, turned on by
  entering its domain in Caracal's settings.
- server/share/server.py (stdlib, SQLite + files in /data; own VERSION, now 1.0): POST
  /api/claim gives the key to the first Caracal, only within 15 min of a start while
  unclaimed; only its SHA-256 is stored. SHARE_KEY env sets it instead. Uploads in parts
  (PUT ?offset=), /s/<20 characters> is the link. Browsers get a page that POSTs a form by
  itself, curl/wget/PowerShell get the file directly: previews must not use up the link.
- caracal/shareserver.py: client; address + key in ~/.config/caracal/secrets/share-server
  (DPAPI on Windows), not in the synced settings. 32 MB parts (Cloudflare's limit is 100),
  halved on 413 (nginx). Redirects are refused: they'd leak the key, and mean a login page.
- Passwords (scrypt; 5 wrong ones pause that link for a minute; the file's name is hidden until
  it's given) and expiry: POST /api/shares/<id>/options changes them on a live link.
- Encrypted at rest: AES-256-CTR (py3-cryptography), key = 26 characters in the link that the
  server sees only during a transfer; it stores a check hash. Not end-to-end on purpose: the
  server (and a TLS-terminating proxy such as Cloudflare) handles the plain bytes in passing,
  so curl and any browser work with any size. Caracal keeps the link secrets per computer.
- directshare: optional TLS on the same port (first byte 22), key pinned in the curl commands.
- webaccount.py: FileRun/Nextcloud sign-in for web links without a cloud drive (Windows);
  uploads by plain WebDAV PUT, mapped drive letters matched by address. The Windows CI job runs
  the share tests too. By hand on Windows: not tried.
- Compose is kept to image, port and one bind mount; no VOLUME in the Dockerfile. The server
  runs as the data folder's owner (1000 if root).
- UI: sharelink.LinkOptions, ServerPage + ServerLinksDialog, prefs_ui.SharingPage.
- release.yml job share-image builds, tries and pushes ghcr.io/samschultzponsys/caracal-share
  (latest + server VERSION, amd64). A new GHCR package can start out private: Sam has to make
  it public once.
- Known limit: behind a buffering proxy "downloaded" means the proxy has all of it.
- Tests: tests/test_shareserver.py. Not yet run behind Sam's proxy.
- 11.8's first release run failed on public.ecr.aws "Data limit exceeded"; the Debian image
  now falls back to mirror.gcr.io and docker.io.

## 2026-12-30 — v11.8: share links that work with FileRun, and from anywhere

- Sam: Share link… on SpazcatDrive with "Expires on" ticked → "Failed to create web link …
  This file already has a web link!". FileRun allows one web link per item; the old
  share_link() only looked for an existing link when no option was set.
- cloudapi: find_link / create_link / update_link (OCS PUT, address stays; re-read and
  compared, so an ignored password is an error, not a false "protected") / delete_link.
  FileRun's release notes say the Nextcloud apps manage links through this API. NOT checked
  against Sam's live FileRun: what GET returns there (fields url, password, expiration, path).
  If it returns no link, create_link says so. FileRun's own API
  (/api.php/Drive/files/weblink: updates in place, download_limit) needs an OAuth client
  made by the superuser, so it isn't used.
- cloudapi.upload_copy: rclone copyto/copy with the drive's own config, not through the
  mount (it has arrived when it returns). Goes to "Shared from Caracal" (inside @Home if the
  root shows that). An identical file is reused, a different one with that name gets " (2)".
- directshare.py: stdlib HTTP server, port 8765+, one 12-character token per share; only
  listens while something is shared. One-time = one complete download; an interrupted one
  keeps the link, HEAD doesn't count. Folders: chunked ZIP, no links leading outside.
- explorer/sharelink.py is the dialog (moved out of cloudui). share/how is per machine.
- No third-party upload hosts on purpose. Ideas: HTTPS, download_limit through FileRun's API.
- Tests: tests/test_sharelink.py (stand-in FileRun + real rclone serve webdav, curl). Direct
  share not tried by hand on Windows (its firewall asks the first time).

## 2026-12-30 — v11.7: whole icon rows, results in the folder's view, places remembered

- Sam (seen on Windows, wanted on both): rows cut in half in Extra large; results should
  match the folder's view; Space didn't work in results; Back/Forward should reselect.
- explorer/iconfit.py: IconFit per QListView. fit() picks the row count nearest the wanted
  size (>= explorer/icon_fit_rows, default 2, 0 = off), then derives icon and grid size from
  height // rows. Uses maximumViewportSize() minus the scroll bar, so it can't oscillate.
  Scrolls ScrollPerPixel with an animation; everything else settles after 180 ms. When the
  height doesn't divide evenly, up to rows-1 px of the next row's empty padding remain.
- Zoom size: folder pref "icon_size" next to "view" (explorer/icon_size without per-folder
  views). View mode name follows the size (mode_for).
- DirModel.icon_for() split out of data(); set_thumb_size() steps (THUMB_STEPS) keep the old
  thumbnails on screen until bigger ones load.
- explorer/resultview.py: results icon view shares results_model and selection model with
  the tree; ResultDelegate gets thumbnails from ThumbLoader (a DirModel without a folder).
  Used by the Explorer window and filechooser. Files-on-demand drives: no thumbnails there.
- A view picked during a search applies to those results only; the folder's comes back.
- window._places / _return_to: selection + scroll per folder (300 max, this window only).
- Tests: tests/test_icon_rows.py. Checked offscreen on Linux only; not by hand on Windows.

## 2026-12-28 — v11.6: video playback crash (Sam's Fedora 45 laptop, Intel iHD, Qt 6.12.1)

- Sam: repeatable SEGV in quick look videos on 11.3. Stack: _frame → QVideoFrame.toImage →
  convertCPU → qt_convert_NV12_to_ARGB32. Diagnosis from the Qt 6.12.1 source + the trace
  (no GPU here, so not reproduced): QFFmpegVideoBuffer::map() stores an EMPTY m_swFrame when
  av_hwframe_transfer_data fails and returns {}; toImage's texture path maps first (fails),
  then falls back to convertCPU, whose second map() finds m_swFrame set and "succeeds" with
  null planes → crash. Worth reporting to Qt.
- New explorer/videoframes.py: image(frame) maps once itself and drops the frame if that
  fails (never toImage() after a failed map); used by quicklook and hoverplay. prepare()
  sets QT_FFMPEG_DECODING_HW_DEVICE_TYPES="," before the first QMediaPlayer on Linux
  (software decoding; toImage copied every frame to memory anyway) and drops it from the
  environment at the first frame so opened apps don't inherit it. A value set by the user
  wins. Pref explorer/video_hw_decode (default: off on Linux, on on Windows; restart needed).
- Why the VA-API copy fails on that laptop is unknown. If software decoding is too slow on
  4K there, look into that.

## 2026-12-28 — v11.5: convert removes originals by default

- Sam: "have a setting to default converts to remove the original and make that the
  default". convertui.default_after() reads convert/default_after (trash|delete|keep,
  default trash) from the MAIN settings (QSettings("caracal","caracal"); note convertui's
  other convert/* keys still live in QSettings() = org-less store, pre-existing quirk).
  fill(): main list acts with remove when != keep (section "Originals go to the Trash"),
  submenu "Convert and keep originals"; keep → old "Convert and remove originals".
  start(): confirm only when deleting for good; audio-from-video turns removal off
  instead of skipping the videos. Preferences → Explorer → "After converting:"
  (dialogs.x_convert_after). OptionsDialog starts from default_after().
- nfsrule.UNRAID_FIX gained a `#description=` line for the User Scripts plugin.

## 2026-12-28 — v11.4: Unraid strips spaces from NFS rules

- Sam's ultratemp share: "access denied" from 10.0.1.131. /etc/exports had
  `…all_squash)192.168.1.3(…`; exportfs -ra → "bad option list", share not exported.
  Unraid 7.1.x–7.3.4 web UI strips the spaces between rule entries on save (known
  forum bug reports r3831, r4077, r3967, r4114). nfsrule.UNRAID_FIX / unraid_fix(hosts):
  `sed -i -E 's/\)([^ ,"])/) \1/g' /etc/exports; exportfs -ra` (won't touch quoted
  paths with brackets). The dialog shows it as a 4th output and a warning when there
  are 2+ hosts. Test: test_nfsrule.test_unraid_fix_puts_spaces_back.

## 2026-12-27 — v11.3: volume boost really fixed

- Tested with a PulseAudio null sink in the container (`pulseaudio -D -n --load="module-null-sink
  sink_name=null" --load=module-native-protocol-unix`, record with `parec -d null.monitor`): 200 %
  gives exactly 2× the RMS of 100 %, for a WAV and an MP4.
- Bug 1 (11.1/11.2 stuck at 100 %): `sink.error() != QAudio.NoError` is always True on PySide6 6.8+
  (QtAudio.Error vs the old QAudio enum), so Booster always raised. It now compares by `.name` and
  accepts UnderrunError (an idle sink reports that).
- Bug 2 (the original Windows mute): switching the player from QAudioOutput to QAudioBufferOutput
  mid-play stops buffers arriving. Booster is now attached in _play before playing, next to the normal
  output. It plays only when `active` (volume > 100, with the QAudioOutput muted to keep the clock);
  otherwise _buffer just returns.
- The sink opens lazily in the first buffer's own format (no conversion). problem() gives the reason;
  the wheel note shows "Volume 100% (can't go higher: …)" for 6 s (before, "Volume 100%" overwrote it).

## 2026-12-27 — v11.2: Windows volume boost, part 2

- After 11.1, Sam's Windows stayed at 100 %: the fallback fired. The CI smoke step "volume boost" shows
  the Windows build has ffmpegmediaplugin + windowsmediaplugin and the player DOES deliver buffers
  (31 in 3 s; the runner has no sound card, so the sink itself can't be tested there).
- Suspect: audioBufferReceived came from the player's thread, and Booster (a plain object, so a direct
  connection) wrote to the QAudioSink's QIODevice from that thread, which plays nothing. Booster is now a
  QObject with a QueuedConnection. It counts bytes written; problem() says "no buffers" or "the sink took
  none"; _boost_fail logs it and shows it on screen for 6 s. The smoke test prints which thread the
  buffers arrive on.
- If Sam still sees the note, its text names the next thing to fix.

## 2026-12-27 — v11.1: Space in videos, resume, Windows volume boost

- quicklook.space(): `quicklook/space_media` = "pause" (default: Space toggles play and a double Space
  within the double-click interval closes), "close" (old behaviour) or "pause_double" (single Space
  closes after the interval, double Space toggles play). ExplorerWindow.quick_look calls ql.space()
  when Space lands in the window behind. Tests: tests/test_quicklook_space.py.
- Resume bug: after Space closed a video, the hover preview restarted it at 10 %, and the next Space took
  the hover's handoff spot. quick_look now prefers ql._resume when it's for the same file. The resume
  seek also waits for seekableChanged/mediaStatusChanged and retries once after 400 ms (some backends drop
  early seeks).
- Booster (> 100 %) muted on Windows. It now uses the device's preferredFormat (Float if supported, else
  Int16), keeps the bytes a partial write left over, and raises if the sink won't start. `_check_boost`:
  if no buffer has arrived after 1.5 s of playing (a backend without QAudioBufferOutput support), it sets
  `_boost_failed` for the session, returns to QAudioOutput at 100 % and shows a note. Not verified on
  real Windows audio yet.

## 2026-12-27 — v11.0: desktop icons and start-menu folders

- Sam wanted This PC / Downloads / Trash on the desktop like Windows, and folder links
  on Kickoff's first page. Mockup approved: https://claude.ai/artifact/CzPM4c7BGhPbae5ZfVF716
- caracal/launchers.py (NOT shortcuts.py, which is the keyboard-shortcut catalog):
  SHORTCUTS/ORDER; apply(settings) writes ~/Desktop/caracal-<key>.desktop (chmod +x,
  gio metadata::trusted for GNOME) and ~/.local/share/applications/
  com.spazcat.Caracal.Folder-<key>.desktop (Categories=X-Caracal-Folders; plus ;System
  when the category is off), menu merge ~/.config/menus/applications-merged/
  caracal-folders.menu + desktop-directories/caracal-folders.directory, then kbuildsycoca.
  Only files carrying X-Caracal-Shortcut= (or "Written by Caracal" in the .menu) are
  touched. Icon=: custom slot picture → file from the chosen icon theme
  (shortcuts/icons, "" = Explorer theme) → icon name. Microsoft's own icons can't be
  shipped, so the Windows look comes from a user-installed pack (Win11 etc.).
- Settings: shortcuts/desktop_<key>, menu_<key>, menu_category, icons, configured.
  prefs_ui.ShortcutsPage writes nothing until the user changes something there;
  app._sync_shortcuts re-applies 8 s after start once configured.
- Exec targets: cli.explorer_args now passes caracal:* and trash: through and resolves
  xdg:<KEY> via cli.xdg_dir. The jump list is static [Desktop Action]s in
  data/com.spazcat.Caracal.desktop (no toggle). Favorites can't be pinned by apps.
- Windows: the page only has buttons (desk.cpl,,0 and ms-settings:personalization-start-places).
- Tests: tests/test_launchers.py, test_prefs_ui.test_desktop_page_saves_only_when_touched.

## 2026-12-27 — v10.9: can't delete from Trash

- Sam: "Spazcat Drive.2" in ~/.local/share/Trash/files → "Permission denied". Plain
  shutil.rmtree fails on r-x folders of your own (reproduced as `nobody`).
  fileops.remove(): mounts_inside() guard (EBUSY), _make_mine_writable on every own dir
  (topdown walk) before rmtree; file unlink retries after fixing the parent. Delete op
  collects EACCES/EPERM in result["denied"]; _done → ExplorerWindow.
  offer_admin_trash_delete for is_trash_item paths → helper "trash-delete"
  (cmd_trash_delete: PKEXEC_UID's home Trash/files or <disk>/.Trash-<uid>/files,
  <disk>/.Trash/<uid>/files; parent owned by the user; no mounts inside; rmtree via
  dir_fd + O_NOFOLLOW; removes the .trashinfo). Not on Windows. Test:
  tests/test_trash_delete.py. If Sam's item still fails, it's root-owned: the admin
  offer handles it.

## 2026-12-24 — v10.8: video rotation progress bar

caracal/explorer/jobbar.py: JobBar (status bar permanent widget, ExplorerWindow.job_bar):
label, 0–1000 bar, percent, ✕ (cancelled flag); report(fraction, text) is thread-safe
(signal). videorotate.reencode now runs ffmpeg with `-progress pipe:1 -nostats` and reports
out_time_us / duration (ffprobe); cancelled() kills ffmpeg (Cancelled), the finally removes
the temp file. run_many(paths, clockwise, report, cancelled). rotate_videos uses
run_async(busy=False) and refuses a second job while one runs. Tests: ProgressCancelTest
(real ffmpeg), JobBarTest. JobBar can be reused for other long jobs.

## 2026-12-24 — v10.7: rotate AVI/WMV via re-encoded MP4 copy

videorotate.REENCODE (avi, wmv, asf, flv, mpg, mpeg, ts, mts, m2ts, vob, ogv, divx): no
display matrix in those containers → reencode(): ffmpeg transpose (1 right, 2 left,
hflip,vflip 180), libx264 CRF 18 (mpeg4 -q:v 2 if no x264), AAC 192k, faststart, into
"name (turned).mp4" (numbered), original kept, copy put on the undo stack and selected.
window.rotate_videos asks first for these. run_many now returns (done, errors, copies).
Tested with real AVI and WMV (with audio) files.

## 2026-12-24 — v10.6: Windows shortcut icon, video rotation

- caracal/win/shortcuts.py: App icon choice → IconLocation of Caracal's own .lnk files
  (Start menu, User Pinned\TaskBar and \StartMenu, desktop, public desktop; TargetPath
  *\Caracal.exe and not --edit) via PowerShell WScript.Shell, then SHChangeNotify +
  `ie4uinit -show`. "explorer" → %WINDIR%\explorer.exe,0; caracal → Caracal.exe,0; other
  choices saved as %LOCALAPPDATA%\Caracal\app-icon.ico. sync() runs only when choice /
  custom file / exe / version changed (win/shortcut_icon), so after updates (the installer
  recreates the Start menu shortcut) and never for people on the default icon. Called from
  icons.apply_app_icon (startup in win/app.py and Preferences OK). New APP_ICON_CHOICES
  entry "explorer" on Windows only. Verified on the runner (diagnose: "shortcut icons:
  Caracal icon: C:\Windows\explorer.exe,0 | Notepad icon: ,0").
- caracal/explorer/videorotate.py (features/video_rotate): ffmpeg -display_rotation:v:0
  <ccw> -c copy (ffmpeg ≥ 6.1; older: rotate tag), rotation read with ffprobe
  (side_data rotation, old rotate tag) and added up; temp file then os.replace. Qt's
  preview honours the display matrix (checked: 320×180 → 180×320 frames). Missing ffmpeg
  → convertui.install_then(["ffmpeg"]). Tests: tests/test_video_rotate.py (real ffmpeg).

## 2026-12-24 — v10.5: no more ranged dataChanged over whole folders

Sam's 10.4 hang (8 s, Downloads on Windows): main thread in _own_icons_redraw →
DetailsDelegate.sizeHint. Same mechanism as #1: a dataChanged over rows 0..n makes
QTreeView re-measure every row (sizeHint → ~265 data() calls each). Replaced with the
DirModel.repaint signal (views do viewport().update(): only visible rows) in
_own_icons_redraw, set_sync and _emit_all_changed_now. Thumbnails batched like folder
sizes (_thumbs_changed, 80 ms; > 40 → repaint) — the hidden Details view also re-measured
a row per thumbnail. Rule from now on: never emit dataChanged over a whole folder; emit
repaint (row sizes don't depend on these). tests/test_big_folder updated to the signal.

## 2026-12-24 — v10.4: right-click → Print

caracal/explorer/printing.py (feature features/print). ask_printer(): QPrintDialog (native
on Windows, CUPS-backed on Linux; page-range options hidden) → (printer, copies).
- Windows: can_print = the type has a print verb (UserChoice ProgId / HKCR progid /
  SystemFileAssociations[.ext|image]\shell\print, cached). run_windows: ShellExecute
  "printto" with the chosen printer when the progid has it, else os.startfile(p, "print");
  copies by repeating. Seen in the runner's context-menu screenshot (Print on a .txt).
- Linux: lp needed; DIRECT types (pdf, ps, text, pictures) → `lp -n N [-d P] -- files`;
  OFFICE types → soffice --headless --pt P (or -p) once per copy, only offered when
  LibreOffice is installed.
- Icon "print" (document-print; Fluent E749 on Windows). Tests: tests/test_printing.py.
- Not tried against a real printer (none on the runner).

## 2026-12-24 — v10.3: folder-size flood froze the window (issue #1)

Issue #1 (Windows 10.2 hang report, 7 s): main thread in _dirsize_ready → dataChanged →
DetailsDelegate.sizeHint → data. Bench (4,000 subfolders, Size column): 78 s on the window's
thread. Two causes:
- DirModel.index_for_path was a linear scan per call → now a path → (group, row) table
  (_row_map), verified on each hit and rebuilt when stale (any listing change).
- one dataChanged per folder; QTreeView re-measures the row (~265 data() calls), and a
  ranged dataChanged re-measures every row in the range (50 s for 4,000). Now
  _dirsize_ready batches into _sizes_changed (150 ms timer, _flush_sizes): ≤ 40 changes →
  dataChanged per span; more → DirModel.repaint signal, which Explorer and the file chooser
  wire to viewport().update() (row heights don't depend on the size text).
Result: 0.01 s. Test: test_explorer_model.FolderSizeFloodTest.

## 2026-12-23 — v10.2: flaky segfault fixed, Windows tree arrows, 1 % volume, Space = selection

- Flaky segfault (test_explorer_model.test_load_group_rename, ~2/3 of full runs) FIXED:
  gdb showed DeferredDelete → ~QDialog on freed memory. Traced (break on
  QObject::deleteLater + DeferredDelete) to test_convert.UiTests.test_progress_window:
  ProgressWindow (WA_DeleteOnClose) closed, delete queued, then its Python-owned parent
  `win` was garbage-collected in a reference cycle at a random later time. The test now
  flushes DeferredDelete before the parent goes. 6/6 full runs clean afterwards.
- Windows nav tree "pluses" invisible: theme.glyphs() handed QSS url() a Windows path with
  backslashes (read as escapes) → no image. Forward slashes now; cache under LOCALAPPDATA
  on Windows; chevrons in text colour at 75 % (was "subtle"). Seen fixed in the runner's
  explorer-dark screenshot. Test: ThemeGlyphPathTest.
- Space with a hover preview over another file opened the hovered one (Sam: must open the
  clicked one). quick_look no longer changes the selection; the hover spot is used only
  when the hovered video is the selected one.
- Volume: quicklook/volume_step (default 1, 1–20) per wheel notch, fractional touchpad
  steps accumulate (_vol_acc).

## 2026-12-23 — v10.1: preview open state per kind, mpv arrows

- Sam: "fullscreen" meant maximized; wants window/maximized/full/last, per pictures,
  videos, etc. quicklook/open_picture|open_video|open_other = window|max|full|last;
  last_state saved in closeEvent. QuickLook.open_mode()/show_as_wanted() (on open, and
  when Space raises it from behind — then only max/full applied). Old start_full* keys
  read as "full" for pictures/videos and removed on Preferences OK.
- quicklook/media_arrows tap|mpv (arrow_mode()): mpv = ←/→ _skip at once, ↑/↓ 60 s,
  PgUp/PgDn change files (also in tap mode with a player); hold = _hold in both.
- Tests: QuickLookStartFullTest.test_open_mode_per_kind, QuickLookMpvArrowsTest.

## 2026-12-23 — CI: actions on Node 24

GitHub warned "Node.js 20 is deprecated … actions/cache@v4". release.yml now uses
actions/checkout@v7, actions/cache@v6, actions/setup-python@v7 (all `using: node24`,
checked in their action.yml). Keep actions on their newest major.

## 2026-12-23 — v10.0: preview opens full screen (option)

quicklook/start_full (default off, Preferences "Open full screen"): show_path uses
showFullScreen() when the window opens. Test: test_gui_nav.QuickLookStartFullTest.

## 2026-12-23 — v9.9: preview volume 200 %, Delete, resume, hover hand-off, own window

- Volume > 100 %: QAudioOutput clamps at 1.0. quicklook.Booster: QAudioBufferOutput
  (float 48 kHz stereo; Qt delivers ~93 ms chunks in real time — probed) → gain + clip
  (array, pure Python) → QAudioSink (250 ms buffer). _apply_volume() switches outputs on
  the fly only while > 100 % (Sam: "only for when I want it over 100 % on the fly");
  verified playback continues across switches (offscreen, no audio device). MAX_VOLUME
  200 (100 if the classes are missing). Not heard on real hardware yet.
- Delete: QuickLook._delete — setting quicklook/delete trash|delete|off; Shift+Delete
  permanent; quicklook/confirm_permanent (default on) asks. Steps to next (or previous)
  first, then owner.on_delete → ExplorerWindow._quick_delete → run_op.
- Resume: _stop_media keeps (path, pos) of the last played file (_resume); _play seeks there
  on first durationChanged if same path; any other play clears it.
- Hover: HoverPlayer.take_handoff() (the hover filter watches the viewport, keys go to the
  view, so quick_look asks the hover player directly) → select that file → start_at().
- Own window: QuickLook(independent=True) from Explorer (parent None, .owner kept; closed
  in ExplorerWindow.closeEvent). Space in Explorer with the preview open on another file
  shows that file. _owner_shortcut triggers owner QActions for Ctrl/Alt keys. The file
  chooser keeps a parented preview (modal dialog would block an unparented window).
- Tests: test_gui_nav QuickLookBoostTest, QuickLookDeleteResumeTest.
- Still open: test_explorer_model.test_load_group_rename segfaults in most full runs
  (also on clean main); passes alone.

## 2026-12-23 — v9.8: hold to scrub, no auto-repeat file racing, seek dot contrast

Sam: hold ←/→ should skip longer with the time bar dot showing where; dot must contrast
on dark/light; holding an arrow raced through files — must not happen.
- QuickLook._hold (auto-repeat ←/→ with a player): rate 10/30/60 s per second held
  (<1.5 s, <3 s, after); moves seek's value (dot) and throttled seeks via SeekBar._moved;
  _position() ignores player updates while _holding; keyReleaseEvent (non-auto-repeat)
  seeks exactly. eventFilter forwards KeyRelease while holding.
- File stepping ignores auto-repeat (all four arrows).
- SeekBar._style(): stylesheet from palette — accent handle with white/#1a1a1a ring by
  WindowText lightness, translucent track; re-applied on PaletteChange.
- Tests: test_gui_nav.QuickLookHoldTest.

## 2026-12-23 — v9.7: preview seek bar, double-tap skip

Sam: Space preview starts videos much faster than Windows opening mpv (why?); clicking
the time bar is glitchy; wants double-tap ←/→ to skip 10 s (configurable).
- Why faster (answered, no change): the preview plays in-process with QMediaPlayer (FFmpeg
  backend), already loaded, no new process, window or GPU/config/script start-up, and it
  starts decoding at once instead of filling mpv's read-ahead cache.
- Seek bar: plain QSlider moved one pageStep (10 ms) per click and seeked on every
  sliderMoved. quicklook.SeekBar: click = jump to that spot (sliderValueFromPosition),
  drag seeks at most every 150 ms (+ trailing), release seeks exactly. time_lbl shows
  pos / length.
- Double tap: QuickLook._arrow with a player and skip_seconds() > 0 (quicklook/skip_seconds,
  default 10, 0 = off, Preferences spinbox): single tap waits _tap_wait() (200–400 ms,
  doubleClickInterval) then go(); second same-direction tap = _skip(); further taps within
  the wait keep skipping. Up/Down unchanged. Tests: test_gui_nav.QuickLookSeekTest.
- Full screen / maximize (Sam, same day): QuickLook gets Maximize/Minimize hints and a
  size grip; toggle_full_screen() (F11, F, Full screen button, ZoomView.on_double when not
  zoomed); Esc leaves full screen before closing; closeEvent restores. Test:
  QuickLookWindowTest. Flaky segfault seen in tests.test_explorer_model
  test_load_group_rename (~1 in 3 full runs, before any quick look test runs); not
  investigated yet.
- Seek accuracy itself is Qt's FFmpeg backend (it decodes from the key frame before the
  target); not changed.

## 2026-12-23 — v9.6: leftover sync-app files

- Sam still uses the Nextcloud desktop app on Windows (must coexist for a long time):
  that's fine — it never writes into /mnt/SpazcatDrive on Linux. cloudfiles.who_uses
  (/proc/*/fd scan, own processes) tells whether something here has the files open;
  upload_advice(path, why, users) says "leftovers, safe to delete" vs names the program.
  UploadsDialog.gather sets self._users.

## 2026-12-23 — v9.5: Uploads window

- Sam's Spazcat Drive had .sync_835bf4a133e6.db(-wal) and .nextcloudsync.log stuck at try
  #109 (404 from FileRun's WebDAV): the Nextcloud desktop app is syncing /mnt/SpazcatDrive
  (Caracal's rclone mount of the same server). Told Sam to remove that folder sync in the
  Nextcloud app and delete the files. cloudfiles.sync_app_of / upload_advice
  (SYNC_APP_FILES patterns; 404/403/507/413/401/checksum hints). UploadsDialog: selection,
  details label (full error + advice; first problem row when nothing selected), "Delete
  from the drive (don't upload)" (os.remove through the mount drops it from rclone's
  queue), selection kept across the 3 s refresh, size = saved geometry
  (uploads/geometry) else 85% × 70% of the screen. Tests: test_cloud_more
  UploadAdviceTests, UploadsDialogTests.

## 2026-12-23 — v9.4: notification center

- Sam: notifications say "right-click … → …" but vanish in a second, and the tray is off.
  caracal/notices.py: NoticeCenter (last 50, newest first, unread/warnings, run/dismiss/
  clear; Notice.action = callable) and DesktopNotifier: notify-send with -A buttons and -w
  (the waiting process is the one that showed it — KDE Plasma sends ActionInvoked only to
  the sender, so gdbus call / a separate listener would miss clicks); old notify-send
  without --action → plain pop-ups from then on (retry via QTimer, never inside the
  finished slot: that crashed a later test with a bus error); warnings -u critical and no
  -t when notify/keep_warnings (default True). caracal/notices_ui.py: BellButton,
  NoticesDialog, NoticeHub (post → desktop pop-up, else tray balloon; tray
  messageClicked/pop-up Open/All notifications → center; "act" → the step).
  MainWindow/win controller: notify(..., action=(label, fn)), show_notices,
  in_explorer(fn) for steps in an Explorer window; messages no longer say "right-click…".
  Bell: Explorer status bar (non-embedded), drive manager status bar, tray menu item.
  Prefs: keep_warnings checkbox; notify_failures no longer tied to the tray toggle.
  Recommends libnotify / libnotify-bin. Tests: tests/test_notices.py (stand-in
  notify-send on PATH). test_threads.GiveWayTest now resets threads._busy_until.

## 2026-12-22 — v9.3: big-icon thumbnails full size, Space preview browsing

Sam (Windows): "issue with size on extra large icons/thumbnails still"; Space preview plays
video/audio while arrowing even with the skip settings; it steps into folders (folder icon).
- Size: RenameDelegate.paint (icon mode) used opt.decorationSize, which
  QStyledItemDelegate.initStyleOption shrinks to icon.actualSize() — the icon's biggest
  picture. Wide thumbnails (256×170) got a 170 px box; Windows shell icons without a
  jumbo image a 48 px one. Now view.iconSize(); ribbon.paint_icon_filled() enlarges
  picture icons up to MAX_UPSCALE (2.5) because QIcon.paint never upscales past the
  biggest pixmap (it does handle the dpr scale itself — checked). DirModel._thumb_edge():
  thumb_size × screen dpr for sharper thumbs. Seen on the runner via diagnose.py's new
  explorer-xl / explorer-large screenshots (real 1200×800 and 40×40 PNGs).
  Tests: test_gui_nav.BigIconNamesTest.test_wide_thumbnail_gets_the_full_tile,
  tests/test_icon_fill.py.
- Space preview: skips() only looked at the file being left, so after a PDF/folder the next
  video played. QuickLook._browse keeps "picture"/"video" for the session (reset when it
  opens). Folders: QuickLook.is_dir (ExplorerWindow._shown_is_dir, from the listing) and
  go() steps over them. Test: test_gui_nav test_browsing_kind_survives_documents_and_folders.

## 2026-12-22 — v9.2: NFS rule generator

- Sam doesn't want the NFS share open to the whole LAN. caracal/nfsrule.py (pure):
  local_addresses (ip -j -4 addr; skips lo/docker/bridges; VPN by ifname prefix or
  100.64/10), parse_hosts, options (rw/ro, sec=sys, insecure, squash all/root/none),
  rule / exports_line / warnings, route_address. caracal/nfsrule_dialog.py NfsRuleDialog
  (route address pre-ticked, VPN offered but not ticked). Entry points:
  MainWindow.nfs_rule(d, parent) from the drive list menu, Explorer nav (NFS drive menu +
  general nav menu), DriveDialog fast_hint link 'rule' (also when dialogs.wide_clients()
  says the export lets in a network/*). Windows controller: nfs_rule = _linux_only.
  Test: tests/test_nfsrule.py.

## 2026-12-22 — v9.1: USB drives

- Sam: a safely unmounted USB stayed listed; 9.0's restart showed errors for old USB
  tabs; wants right-click safe eject. places.eject: whole_disk() (lsblk -nrs PATH,TYPE)
  → unmount every mounted node deepest first (raises OSError with BUSY_HINT / last
  udisks error), lock LUKS, power-off the disk (failure = card reader: "Unmounted. It's
  safe…"). Window.eject moves windows off the drive, _ejected warns or notifies.
  device: entries: _device_menu (Open (mount) / Eject / hide); setting
  explorer/show_unmounted (default True, Prefs checkbox, Linux only), greyed in the nav.
  _devices_changed polls places.device_signature() every 2 s (/sys/class/block +
  real-fs mount points; Windows GetLogicalDrives; cached 1 s across windows).
  places.gone(loc) used by restore_session (mainwindow + win/controller) and to move a
  tab off a pulled drive. Tests: tests/test_usb_eject.py, test_gui_nav.UsbDrivesTest.

## 2026-12-22 — v9.0: NFS tips only when this computer is allowed

- Sam: "we want to always push for the faster option where possible" (now in CLAUDE.md
  Project Notes). fastpath.nfs_exports keeps showmount's client column (_clients);
  nfs_alternative adds allowed (allowed_here: *, (everyone), CIDR, IP, own host name;
  None for netgroups / host patterns / empty), clients and my_ip (my_address: UDP
  connect's local end). _probe_faster skips allowed is False; DriveDialog's fast hint
  shows the rule to add, or "Use NFS instead (recommended)". showmount can't tell ro
  from rw. Test: tests/test_nfs_allowed.py.

## 2026-12-22 — v8.9: switch NFS <-> SMB

- Sam wants buttons both ways (NFS is much faster for him; SMB has user/password).
  MainWindow.switch_protocol(d, kind, target=None) generalizes switch_to_faster (now a
  wrapper): DriveDialog with a template (same name/mount point/options), remove old then
  apply new (fallback message names the removed one). other_address(): remembered per
  mount point in settings `drive_switch/<mount point>` (server, smb_share, smb_username,
  smb_domain, nfs_export; saved by _remember_address before switching), else guesses
  (SMB share = export's last part; NFS export = faster/fastpath.match_export).
  Menu: drive list context menu + Explorer nav right-click (Linux only; Windows controller
  has switch_protocol = _linux_only). Test: tests/test_switch_protocol.py.

## 2026-12-21 — v8.8: parallel share listings, NFS read-only

- ultratemp is nfs4 (not SMB): EROFS = the server exports it ro to this client (Sam will
  fix the export). why_read_only() now has an NFS branch.
- Sam: clicking ultratemp in the Save dialog first showed only 2 files; clicking again
  showed everything. DirModel._scan stat()ed entries one by one; on NFS each is a
  GETATTR (and a subfolder that's its own dataset gets submounted on first touch), and
  folders sort first, so they appeared late. On remote roots _scan now reads names, then
  stats via threads.Lister (8 workers), in order, with the same partial updates.
  Test: test_big_folder.ShareListingTest.

## 2026-12-21 — v8.7: which SMB account

- 8.6 said "mounted read-write, server refused" for ultratemp; Sam's Windows PCs can write
  with "the same login". Samba answers NT_STATUS_MEDIA_WRITE_PROTECTED (→ EROFS) when the
  session's account may only read (read only + write list, guest). filechooser.smb_account()
  reads username=/domain=/sec=none from the mount's super options; why_read_only() names it.
  Next: Sam compares that account with the one Windows uses.

## 2026-12-21 — v8.6: read-only explanation in the Save dialog

- 8.5 on Sam's share said "Read-only file system" (EROFS). The portal isn't sandboxed
  (plain D-Bus activation of /usr/bin/caracal --portal), so it's the mount (ro) or the
  server (CIFS maps some refusals to EROFS). fsinfo.mount_options() reads
  /proc/self/mountinfo; filechooser.why_read_only() adds which one to the message.
  Waiting for Sam's next screenshot to know which.

## 2026-12-21 — v8.5: Save check, second try

- Sam: Discord save to /mnt/ultratemp/People I Know/Laura still refused in 8.4. The portal
  restarts after upgrades (request_quit), so the 8.4 check ran and mkstemp(".caracal-write-
  test-…") really failed: likely Samba vetoing/hiding dot files, or real EACCES. Now
  filechooser.write_problem() creates the actual target name (O_EXCL, removed again) or
  opens an existing one O_WRONLY; refusal shows strerror + "Save anyway"
  (FileChooserDialog._write_ok). If it still fails, the shown reason tells us which.

## 2026-12-21 — v8.4: big-folder stutter (Linux), Save permission check, stutter log

- Sam: light stutters/freezes opening Downloads on Linux. Profiled a 3,000-file folder
  (Details view): longest event-loop turn 62 s under cProfile. DirModel._tags_ready called
  _emit_all_changed() for EVERY 200-path batch (even with no tags), and QTreeView with
  setUniformRowHeights(False) then asked GroupDelegate.sizeHint for every row × column
  (1.4M data() calls). Now: _tags_ready only emits when a tag actually changed;
  _emit_all_changed is coalesced (250 ms, _emit_all_changed_now); details uses uniform
  row heights unless grouped (switched on modelReset). Longest turn now ~0.5 s under
  cProfile. Test: test_big_folder.test_untagged_batches_dont_repaint_and_repaints_merge.
- Sam: Discord save → "You don't have permission to save in /mnt/ultratemp/…". The portal
  Save dialog used os.access(W_OK) (mode bits; wrong on SMB/NFS). filechooser.can_write()
  now creates and removes a hidden temp file (EACCES/EPERM/EROFS = no; timeout = allow).
  Test: tests/test_can_write.py.
- Feature features/stutter_log (default off): hangwatch arms faulthandler at 0.4 s with a
  100 ms tick and appends the main thread's stack to crashes/stutters.log (kept < 256 KB);
  support.collect includes hangwatch.recent_stutters(5).

## 2026-12-21 — v8.3: full-size big icons, slow shares recover

- Sam: XL icons smaller after 8.2. QListView gave the delegate the item's own sizeHint
  rect (not the grid cell), and the paint shrank the icon to fit two text lines.
  RenameDelegate.sizeHint returns grid − 2×spacing in icon mode; grid height +14
  (size + text_h + 24). Test in BigIconNamesTest.
- Sam: Space preview said "The server isn't responding right now" and the nav pane showed
  ultratemp (\\10.0.1.7) "Not responding". Any fsinfo.call over 1.5 s marked the share dead
  for DEAD_FOR (30 s). Now the timed-out call's thread clears its own mark when it finishes
  (only slow, not dead). widgets._preview_info: a marked share gets _still_there() (stat,
  8 s) before giving up. Test: test_fsinfo.test_slow_answer_clears_the_mark.
- Still open: the freeze after Settings on Windows; waiting for a freeze report.

## 2026-12-21 — v8.2: names under big icons on Windows

- Sam (screenshot: Extra large icons on \\10.0.1.7, folders without names, Windows dark).
  Linux drew the names, so it's the windows11 style's CE_ItemViewItem in IconMode.
  ribbon.RenameDelegate.paint now draws icon-mode items itself (selection/hover box from
  the theme colours, icon at the top, name via two_lines(): two lines, "…"). List and
  details views still use the style. Tests: tests/test_gui_nav.BigIconNamesTest.
  Not verified on Windows yet.

## 2026-12-21 — v8.1: Windows freeze in Downloads, ribbon tab buttons, freeze reports

- Sam: clicking Downloads on Windows froze ~1 min ("Not Responding", title already
  "Downloads"). Cause (most likely): DirModel.data(DecorationRole) called
  look.own_icon → SHGetFileInfo for every .exe/.lnk/.ico/.url on the GUI thread; that opens
  each file (Defender scans installers; a .lnk to a dead share waits on the network). Now
  look.own_icon_target / own_icon_cached / own_icon_index (worker thread, CoInitializeEx)
  / store_own_icon; DirModel._request_own_icon + _own_icon_ready, one coalesced
  dataChanged per 60 ms. Test: tests/test_big_folder.WindowsOwnIconsTest.
  location_icon uses places.user_dirs_cached (30 s) so navigation doesn't stat every
  known folder.
- Sam: "lock up again after entering and exiting settings" — cause NOT found yet (can't
  reproduce on Linux). Added caracal/hangwatch.py: faulthandler.dump_traceback_later(5)
  re-armed every second from a QTimer; after a stall the dump becomes crashes/…-hang-….log
  and a CrashDialog offers Report on GitHub. main_thread_idle() skips dumps where the main
  thread is just in app.exec() (sleep/resume). Ask Sam for the hang report next time.
- Sam (screenshot of grey File, plain Home/Share/View): tabs must be clearly buttons and the
  current page blue. ribbon.TabButton paints itself (Qt's windows11 style ignores QSS
  backgrounds): outlined rounded buttons; checked tab = accent fill + white bold text + bar;
  File = accent outline/text. strong_accent(): grey accents fall back to #0067C0.
  look.accent_button removed (unused).
- Sam asked whether Windows needs its own repo/releases: no — same code, same releases.

## 2026-12-19 — v8.0: folder titles/icons, reopen last folder

Sam (screenshot of the Windows taskbar: "Local Disk (Z:) - Car…" next to Explorer's
"Downloads"): titles should be just the folder, icons should match it, plus an option to
open to the last directory (default off).
- Titles: Qt's QPlatformWindow::formatWindowTitle appends " — <applicationDisplayName>"
  when a title reaches the window system (setWindowTitle, and creating the native window on
  show). Changing the display name later does NOT retitle (checked on Xvfb/xcb). So
  `icons.plain_titles` clears the display name only around ExplorerWindow.set_title and
  ExplorerWindow.setVisible; the tray/notifications keep "Caracal". Setting
  `explorer/title_app_name` (False). The controllers' apply_explorer_settings re-set titles.
- Icons: `widgets.location_icon(loc, root_map)` — pseudo pages, drive roots (nav root_map),
  home, XDG/known user dirs (Windows: look.known_folder_icon first), else "folder". Used for
  tabs and update_window_icon (only when App icon is "Caracal"; a chosen app icon still wins).
  Theme.icon: a missing folder-type slot falls back to the folder icon (was SP_FileIcon).
- Folder icons dialog (explorer/dialogs.FolderIconsDialog, from Settings → Explorer):
  theme.FOLDER_SLOTS, set_custom_icon/clear_custom_icon copy into the theme folder's icons/.
- Reopen: `explorer/reopen_last` (False), `explorer/last_location` saved on every _show by
  non-embedded windows; checked with fsinfo.call (0.3 s) so a dead share can't hang startup.
- Wayland caveat: most compositors use the desktop file's icon, not per-window icons.
- Tests: tests/test_gui_nav.WindowTitleIconTest.

## 2026-12-18 — v7.9: big folders don't freeze while loading

- DirModel._partial re-sorted and reset the whole model every 0.25 s while a folder loaded
  (about 0.5 s per rebuild at 100k items, so the UI never got a turn: "Not responding"). Only
  folders not yet in the index hit this, because an indexed folder shows the cached listing and skips
  partial updates. Now the rebuilds are spaced out: at least 6× the last rebuild's time, and at least
  1 s past 3,000 items. The name sort key is cached on the entry (columns.sort_key, `_nk`), which
  makes a re-sort about 7× faster. Test: tests/test_big_folder.py.
- Open: Sam reports "view options aren't working" on Windows. Every View-tab command works
  on Linux (checked by script), so the cause is still unknown; waiting for details.

## 2026-12-18 — v7.8: index worker process + parallel folder reads

- `caracal/index_worker.py`: the crawler runs in a child process (`python -m caracal.index_worker ADDR`,
  or `Caracal.exe --index-worker ADDR` when frozen; launch.py / win/__main__.py dispatch it). It talks over
  multiprocessing.connection with an authkey from env `CARACAL_INDEX_KEY`. Messages are ("job",id,job), ("stop",id),
  ("busy",s) and ("quit",); replies are ("progress",info), ("done",id,changes) and ("error",id,kind,text).
  The child runs at nice 10 / ionice idle-ish on Linux, and BELOW_NORMAL + CREATE_NO_WINDOW on Windows.
  `threads.busy_hooks` forward user_busy() to the child, so it still yields while a folder opens.
- IndexManager._run_crawl: if the worker can't start, it sets `worker_error` and runs the job in-process
  (`index_worker.run_job`). Settings: `index/separate_process` (True) and `index/read_workers` (8, 1–64).
- crawler `_Reader`: LIFO prefetch pool (ahead=512) for scandir; the incremental scan stats known dirs in
  chunks via threads.map_threads. No concurrent.futures, because Python 3.15 lazy imports broke it in threads.
- The Windows smoke test asserts the worker process is alive after an indexed search.
- Test-suite segfault: a QDialog was destroyed from DeferredDelete during GC. tests/conftest.py now flushes
  deferred deletes per module, and `background.dispose_later` keeps parentless objects alive until destroyed.

## 2026-12-18 — v7.7: ribbon tabs restyled

Sam (screenshot of a grey File tab and plain Home/Share/View on Windows dark): "these buttons
still need UI improvement". The grey came from the Windows accent colour (Theme init copies
look.accent(); a grey one, saturation < 60, now keeps #0067C0). Tab strip QSS: rounded tabs,
600 weight, subtle text, hover fill, checked = accent text + 3 px accent underline; File =
rounded accent pill (win/look.accent_button paints a rounded rect to match). Pin button
#RibbonPin uses the theme's chevron glyph SVGs. Next (approved by Sam: "make more processes
as needed, RAM use is totally fine"): index worker process with parallel folder reads.

## 2026-12-18 — v7.6: Windows search and updates

- Sam: "search is totally broken in the Windows release". Found: indexdb.search's folder scope
  compared `mount_point || '/' || d.path` with LIKE ESCAPE '\\' — a Windows path's
  backslashes became escapes, so nothing in an indexed folder ever matched. Now per drive:
  pth.under + relative path with "/" (COLLATE NOCASE on Windows). Result.path/folder_path
  use os.sep. Read-only connects use Path.as_uri() (file:///C:/…). cached_listing's rel
  uses "/". Explorer.run_search falls back to walking if the index can't be opened or
  queried. Test: tests/test_index.WindowsPathsTest (ntpath simulation).
- Sam: "no Windows auto updater either". WinController checked only with the default
  interval and showed just a green dot. Now: Linux's version_html (red dot + "Update to
  X.Y"), update_check_hours, 10-min tick with wake detection, check on app activation.
  Installing was already there (Changelog → Install → silent setup).
- Smoke test (runs on the built .exe in the release): "index a folder and search it" and
  "update check over HTTPS" (TLS backend present, kind == win, latest release has the
  installer). If the Windows job fails on these, the log shows what's wrong.

## 2026-12-18 — v7.5: colourful ribbon; no console flash on Windows

- Sam: "bring some color to the ribbon buttons, it's all very drab". Theme.command_icon(slot):
  COMMAND_COLORS (light/dark pairs) tint one-colour icons (Windows icon-font glyphs, Breeze
  actions) with a Tint QIconEngine (SourceIn; disabled mode untouched); coloured icons are
  detected (_one_colour samples saturation) and left alone. Used by ribbon _big/_small/QAT,
  window._tbtn and apply_appearance. Feature features/ribbon_color (default on), off in High
  contrast. Also explorer/nav_scroll is now a Feature (Navigation pane).
- Sam: "every time I click a video in Windows I get an ffmpeg cmd popup for a second".
  win/boot.hide_console_windows() wraps subprocess.Popen.__init__ to add CREATE_NO_WINDOW
  when the caller didn't pass creationflags (terminal launches pass 0 and keep their
  window). QProcess already does this on Windows. Test: tests/test_win_console.py.
- Sam asked "can we not run things massively parallel?" (re: slow browsing during
  indexing). The real fix is running the indexer in its own process (the GIL is shared by
  every thread in the UI process). Proposed to Sam as the next structural step.

## 2026-12-18 — v7.4: nav pane stays put; index gives way to browsing

- Sam: "caracal at least on windows scrolls folders which should not happen at all ever".
  Taken as the nav pane moving by itself (not confirmed with Sam): reveal() centred the
  open folder (also re-run later via _pending_reveal when a slow folder loaded), Qt's
  currentChanged→scrollTo slid it sideways, and _collapse_except moved rows under the
  pointer. NavPane.scrollTo now only works for key presses (or explorer/nav_scroll, off,
  in the pane's right-click menu) and always keeps the horizontal position; reveal()
  anchors the top visible row (_anchor/_restore) across collapse/expand. _TypeAheadTree
  (Details) keeps its horizontal position on scrollTo. Test: NavPaneTest.
  test_pane_never_scrolls_by_itself (fails on 7.3). If Sam meant the file list, look at
  window.py select_paths/_edit_when_ready scrollTo next.
- Sam: local folders very slow on Windows with a big index running. Not profiled (no
  Windows here). The indexer is a thread in the UI process (GIL plus disk). New
  threads.user_busy()/wait_while_busy(): DirModel.setRootPath marks 3 s busy, the scan
  re-marks it every 0.25 s while reading, and _loaded adds 1.5 s for icons and details;
  Crawler.sync_dir and the content loop wait (≤20 s per wait, still stoppable).
  index/yield_browse (default on) in Preferences → Search. If it's still slow, next
  suspects: look.own_icon/path_icon (SHGetFileInfo on the UI thread for exe/lnk), Defender,
  and the folder-size and metadata pools.

## 2026-12-18 — v7.3: cloud file marks redone

Sam (screenshot of 16 px list icons with a badge on every file): "when a file is on my machine
not just a virtual file, let's not show any icon … needs to look better". model.sync_badge:
"local" → no change; "online"/"partial" → icon at 45% opacity (GHOST) and, from 32 px, a blue
cloud on a white disc bottom-right; "uploading" → amber up arrow (≥32 px) or amber dot.
_badged skips statuses not in BADGE_COLORS. Tooltip Status line unchanged.

## 2026-12-18 — v7.2: quick look skips other media kinds

Sam: "don't play videos, music etc when scrolling through pictures in popup mode … and don't
show pictures when scrolling video". quicklook.media_kind / skips(kind); QuickLook.go keeps
stepping past skipped kinds (wrap once, stops when it comes back to the start, and steps the
selection back if nothing fits). Settings quicklook/skip_from_picture and
quicklook/skip_from_video (default on) in Preferences → Views and previews → Quick look.
Documents/other files are never skipped. Test: QuickLookMediaTest.test_arrows_skip_other_media.

## 2026-12-18 — v7.1: What's new shows the changelog

Sam: "the what's new messages don't really say anything". whatsnew.page_html only listed
features from SINCE, which nobody had updated after 5.3, so every release since said "Fixes
and improvements". Now it renders the CHANGELOG.md sections for versions in (seen, current]
(notes_since + a small md_html for the Markdown we use: ### / - bullets / **bold** / `code` /
links), newest first, max 10, then the switches. SINCE gained 6.3–7.0 keys; still add new
feature keys there when adding a Feature. changelog_text() moved to whatsnew (dialogs uses
it). tests/test_whatsnew.test_real_changelog_has_this_version fails if CHANGELOG.md lacks the
current version. Windows has no What's new dialog (only the changelog).

## 2026-12-18 — v7.0: Notepad taskbar button; 'lazy_import' fix

- Sam (screenshot): Tidy up → "Couldn't compare the folders: 'lazy_import' object is not
  callable". Not our code: `from concurrent.futures import ThreadPoolExecutor` inside
  plan_merge, run on a worker thread, gave back an unresolved lazy-import object (newer Python's
  lazy imports; concurrent.futures loads ThreadPoolExecutor lazily). New caracal/threads.py
  (Lister, map_threads: plain threading, ordered results) now backs duplicates.plan_merge and
  mountcheck.check. explorer/model.py and convertui.py still import ThreadPoolExecutor at module
  level on the main thread (works so far); move them to caracal.threads if they ever break.
  Not reproduced here (container has Python ≤3.13). Ask Sam to retry Tidy up on 7.0.
- Sam: Notepad instances should be their own thing on the taskbar. caracal/editor/taskbar.py:
  NotepadWindow.setVisible's first show runs with QGuiApplication.desktopFileName swapped to
  com.spazcat.Caracal.Notepad (Wayland xdg app_id + KDE _KDE_NET_WM_DESKTOP_FILE are taken
  from it when the native window/shell surface is made), sets WM_CLASS caracal-notepad via
  Xlib ctypes on X11, and the window's AppUserModelID Spazcat.Caracal.Notepad on Windows
  (SHGetPropertyStoreForWindow). Notepad .desktop StartupWMClass=caracal-notepad; installer
  shortcuts carry AppUserModelIDs. Feature features/notepad_own_taskbar (default on). Not
  checked on a real desktop: GNOME matches by app_id/.desktop, so it should show the Notepad
  icon there; KDE too.

## 2026-12-18 — v6.9: the real Tidy up → Merge bug

Sam: "it popped up in the bottom bar for a second 'comparing' then went away". Reproduced
offscreen: `_merge_leftover.planned` closed the progress dialog *before* checking
state["stop"], and QProgressDialog.closeEvent emits canceled() → stop=True → the plan was
silently dropped (since 5.5's wait.close()). This was very likely the "still not working on
the huge share" all along. Fix: BackgroundProgress.finish() blocks signals, hides and
deleteLater()s (no close event); planned reads `stopped` before finishing. Regression test
tests/test_mainwindow_start.TidyMergeFlowTest runs compare → confirm → merge → trash (fails on
6.8). Lesson: never close a QProgressDialog whose canceled() you listen to before reading
the result.

## 2026-12-18 — v6.8: Tidy up progress in the status bar

Sam: "is there some kind of notification or status bar on what it's doing".
- MainWindow.tasks {key: {text, tip, dialog}} + `set_task(key, text|None, tip, dialog)` pushes
  to every ExplorerWindow.set_tasks (new windows read ctl.tasks in _build). Explorer status bar
  `task_btn` (#TaskStatus, accent bold): first task's text (+N more), tooltip with tips, click
  → dialog.show/raise. Key "merge" used by `_merge_leftover` (compare: counting / NN%) and
  `_run_merge` (bytes, %, "Waiting for uploads" while room() waits; tip = current file).
- `BackgroundProgress(QProgressDialog)`: closeEvent/reject only hide (the job goes on); Cancel
  still emits canceled; `finish()` really closes. HIDE_NOTE appended to the labels.
- notify() at merge start and end (end existed), and when a compare finishes while the
  parent isn't the active window.
- Test: test_gui_nav TaskStatusTest. Other long jobs could use set_task too (not done).

## 2026-12-18 — v6.7: Tidy up → Merge on huge cloud drives

Sam: "tidy up function still not working on the huge share" (no details; the FileRun share is
~150 GB). Likely cause: 5.6's `_merge_room` disabled both merge buttons whenever
bytes + 2 GB > free space, but rclone only keeps un-uploaded data plus `cache_gb` (20 GB
default) of clean files. Fixes:
- `_merge_room` never blocks now (note only). `_cache_room(loc, state)` → room(size) for
  merge_into: waits (5 s polls, "Waiting for uploads…" in the progress label) until
  size + MERGE_MARGIN (2 GB) is free; if nothing is uploading for 30 s it runs
  user_mounts.free_up_space once (stops/starts the unit between files, waits ≤60 s for the
  mount), then gives up on that file with ENOSPC.
- merge_into: chunked copy (1 MB) with byte progress + cancel mid-file (partial removed);
  `direct=True` for RCLONE_KINDS (no .caracal-part temp + rename); kept_copy_name computed
  per file (was a lexists per differing file up front); utime best effort (copy2's chmod could
  fail on FUSE); returns "done" list; status(text) per file.
- plan_merge: `_list_dir` retries 3× on OSError; folders that still fail → plan["unread"]
  (not copied, folder not trashed). `_kept_already`: a differing file whose
  "name (from …)ext" copy with the same size exists counts as same (re-runs used to add
  another copy every time).
- After a merge with errors/unread: "Remove merged files" (duplicates.remove_merged:
  unlink done + same, prune empty dirs) so the leftover shrinks to the failures.
- Not verified against the real share. If it still fails, ask Sam what the box/progress says.
- Tests: test_duplicates test_big_share_merge, test_cache_room_waits_for_uploads.

## 2026-12-17 — v6.6: jump-to-top bar on scrolled lists

Sam (screenshot of the nav pane scrolled down): "a little button up here that jumps to the top
… maybe both sides … like a wide button with an up arrow icon or caret".
- explorer/scrolltop.py: `install(view)` adds a QToolButton#ScrollTop child of the view, as
  wide as the viewport (below the header, left of the scroll bar), theme "up" icon (⌃ text
  fallback), shown while verticalScrollBar().value() > 0; click → value 0. Feature
  `features/scroll_top` (default on). Installed on nav, details, icons, results (window.py)
  and the Open/Save dialog's view/icons (filechooser.py).
- Test: test_gui_nav ScrollTopTest.

## 2026-12-17 — v6.5: one-file backup named after the host

Sam: "backup and sync functions should cover everything with checkboxes to include or omit
including appearance and theme so it should all be one file/zip named after the host."
- caracal/backup_bundle.py: `caracal-<host>-<date>.zip` with manifest.json, settings.json
  (settings_io format), theme/ (explorer-theme folder), icon-theme/<name>/ (only if the
  theme.json icon pack is in ~/.local/share/icons or ~/.icons, ≤200 MB), drives.json
  (MainWindow export format), locations.json (user_mounts specs minus id), desktop-look.zip
  (desktop_look.save). restore(): settings + theme now (old theme kept as
  explorer-theme.before-restore; icon pack only if not already there; zip-slip guarded);
  drives/locations/look extracted to a temp dir and handed back.
- settings_io v2: new groups appearance (theme, app_icon, tray_icon_style), features/,
  shortcuts/, backup/ (were "prefs"); `seen/` is machine-local. v1 files with "prefs" apply
  those too. Sync choices now in `settings/sync_groups2` ("-" = none); the old key with prefs
  maps to prefs + the split groups.
- prefs_ui.BackupPage: one checkbox per part (drives on all platforms; look only on Linux with
  features/desktop_look), "Back up to a file…" / "Restore from a file…" (also old .json).
  After restore, `_restore_later` runs MainWindow.import_drives(path) (now takes a path),
  ExplorerWindow.import_locations(path) (new: LocationDialog per missing location) and
  look_ui.open_look(path).
- Not verified on real hardware: drive/location re-creation and the look step after restore.
- Tests: tests/test_backup_bundle.py; test_settings_io updated.

## 2026-12-17 — v6.4: highlight settings and commands you haven't looked at

Sam: "highlight settings I have never looked at to indicate they are new? same with functions?"
- caracal/seen.py: seen sets in QSettings `seen/settings`, `seen/commands` (sha1[:10] of
  `clean()`ed names: no &, "(F2)" hints, …, ▾, colon or trailing version). Feature switch
  `features/show_new` (default on). `track_button` (dot QLabel, cleared on ToolTip event or
  click), `track_menu(menu, "all"|"top")` (bold until hovered; "top" for context menus whose
  submenus list apps/files), `set_dot`, `mark_all_commands` (all tracked buttons/menus +
  ExplorerWindow.commands() minus Go to/Tags).
- Wired: ribbon `_big/_small`, QAT, ribbon File/Open/Sort/Group/Theme/Columns menus, tab dots;
  window `_tbtn` after `_track_new` (command bar + status bar, not nav buttons), sort/view/more
  menus, item/background/results context menus; palette NEW pill (marked on run).
  Not tracked: Move/Copy to and New menus (they list folders/templates), Notepad, tray menu.
- prefs_ui.SettingsPages: row key = page|group title|label text (not tooltips, so rewording
  help doesn't re-flag). Tinted with the accent at alpha 60; sidebar "· N new" bold; a row
  counts as seen after 1.2 s in the viewport (0.8 s after scrolling) but stays tinted until
  the dialog is reopened. "Mark all as seen" next to the search clears settings + commands.
- First run = everything new (that's what was asked: "never looked at").

## 2026-12-17 — v6.3: rename selects the name without the extension

Sam: "renaming should default to keeping the extension, leave it out of the highlighted part
… but do allow changing it."
- ribbon.py: `RenameMixin.setEditorData` selects `stem_length(name)` (up to the last dot; all
  of a folder or dotfile), again on a 0 ms timer after Qt's select-all. GroupDelegate uses it;
  `RenameDelegate` added to the icon views (window.py, filechooser.py).
- model.py: with `features/rename_keep_ext` (default on) EditRole is always the full name and
  setData takes it as typed, so the extension can be changed even with extensions hidden.
  Off: old behaviour (hidden extension re-appended).
- Tests: test_gui_nav RenameKeepsExtensionTest; test_explorer_model updated for both modes.

## 2026-12-17 — v6.2: picture hover, quick look fill/zoom/wrap/speed/volume

Sam: "Hover on video is working, hover on pictures does not … photos need to fill the window
fully and allow ctrl+scroll to zoom … fill vertically by default … loop the folder with arrows,
a ding when looped … videos loop and same zoom … slow down 75/67/50 with +/- … scroll changes
volume, default volume in settings."
- hoverplay.py: pictures now count (there was no picture hover before). `_hover_hit` in
  window.py accepts thumbs.is_picture() when `explorer/picture_hover` (all/local/off, default
  all) allows; HoverPlayer reads it with widgets._preview_info(upscale=False) in a worker and
  shows a ≤480 px copy (beside the pointer, or centred on the icon-view thumbnail). Video hover
  is unchanged (still needs Qt Multimedia; pictures don't).
- quicklook.py: QLabel image replaced by `ZoomView` (paints the QImage itself; fit
  height/fit/width × zoom, pan clamped; Ctrl+wheel zooms at the pointer, drag pans, dbl-click
  resets; plain wheel → `on_wheel` = volume while media plays). Video frames keep zoom after the
  first frame. Pictures are read at up to 6000 px without upscaling small ones.
  `step(n, wrap=False)`: `step_view(..., wrap=True)` sends Home/End; `QuickLook.go()` wraps and
  calls `ding()` (a WAV synthesised once to the cache dir, played with QSoundEffect; beep if no
  Qt Multimedia). +/− (also =, _, keypad) step through RATES; OSD label for volume/speed.
- Settings (Preferences → Views and previews → Quick look): `quicklook/fit_picture` (height),
  `quicklook/fit_video` (fit — fill-height would crop 16:9 video in the 3:2-ish window),
  `quicklook/volume` (100), `quicklook/wrap`, `quicklook/ding` (on). Linux and Windows alike.
- Tests: tests/test_gui_nav.py QuickLookMediaTest (fill, zoom, wrap + ding, picture hover).

## 2026-12-17 — v6.0: ribbon File button and status bar clipping

Sam (screenshots): File and Home didn't line up; "Tidy up Spazcat Drive" was cut off at the
bottom of the status bar.
- explorer/theme.py: `#RibbonFile` now uses the same padding/margin/2px top border as
  `#RibbonTab` (border in the accent colour), so both are 29 px tall from y=0. Pressed offset
  adjusted to match.
- `#StatusBar` lost `max-height: 22px` (that clipped the bold text buttons); min-height 26px.
  The stuck/duplicates/tidy text buttons get `padding: 0px 4px` (vertical padding was eating
  the text height). Checked headless: tidy button height == sizeHint.
- Ships the other session's unreleased Windows Explorer-icons/Open-with work (6f2c4bb) too.




## 2026-12-17 — v6.0/6.1: Caracal for Windows looks and behaves like Windows

(The code went out in 6.0, released by another session from main; notes added after. 6.1
matches look.accent_button's fill to the File tab's new QSS margins from 6.0.)

Follow-up to Sam's 5.7 complaints ("icons, drag and drop files to other programs, default
programs, lack of always vs just once, … should use all windows theming, folder icons etc
by default"). Found with packaging/windows/diagnose.py on the windows-latest runner
(screenshots decoded from the job log):
- Icons: Qt 6.12 on Windows has no icon theme; QIcon.fromTheme draws some names as Segoe
  glyphs (so files were all outline pages) and 58 of 86 names were null.
  caracal/win/look.py: shell icons via SHGetFileInfo(USEFILEATTRIBUTES) + system image
  lists (IImageList::GetIcon, vtable 10; HICON→QImage through GetDIBits, mask fallback);
  places by CSIDL, stock icons (SHGetStockIconInfo), known folders and exe/lnk/ico by path
  on local drives only; GLYPHS map for command names Qt lacks. install() wraps
  QIcon.fromTheme (shell icon first, then Qt, then glyph) only while no icon pack is
  chosen (QIcon.themeName() == ""). Theme.name_icon and DirModel use it; type_name() from
  SHGFI_TYPENAME. Accent: QPalette.Accent when theme accent is the default #0067C0.
- Windows 11 style glitches: PE_PanelItemViewRow draws the accent bar per indent level in
  QTreeView → look.fix_tree() proxy style drops State_Selected when rect.left() > 0. The
  File tab's accent background is ignored → look.accent_button() paints it.
- Drag-out: Qt's drag offered CF_HDROP plus UniformResourceLocatorW and text.
  caracal/win/dragdrop.py: SHParseDisplayName → SHCreateShellItemArrayFromIDLists →
  BindToHandler(BHID_DataObject) → SHDoDragDrop (Explorer's own data: Shell IDList Array,
  FileGroupDescriptorW, drag image…). _TypeAhead.startDrag uses it on Windows, Qt's drag
  as fallback. Verified on the runner: a Qt app in another process got the files; a drop
  onto a folder inside Caracal moved the file.
- Open with: caracal/win/assoc.py reads the registry (UserChoice, OpenWithProgids,
  OpenWithList, PerceivedType lists), names via AssocQueryString/ApplicationName, launches
  with ShellExecuteEx + lpClass. The chooser is SHOpenWithDialog with
  OAIF_ALLOW_REGISTRATION|REGISTER_EXT|EXEC (rundll32 OpenAs_RunDLL only had "Just once").
- Default programs: Feature.windows_default; editor/open_text is off on Windows. Notepad
  "Make default" on Windows registers Caracal.Notepad (HKCU ProgID, OpenWithProgids,
  Capabilities + RegisteredApplications) and opens ms-settings:defaultapps?registeredAppUser=Caracal.
  Setup task "filetypes" (--file-types on/off, also on uninstall). Setup's [Run] switches
  only run when not silent (updates used to re-enable start at sign-in).
Open: the Windows 11 style may still disagree with other stylesheet bits; run a test build
(publish unticked) and read the diagnose step's screenshots to check.

## 2026-12-17 — v5.9: the real FileRun 501 fix (4.9's didn't work)

Sam still got the email every 5 min on 5.7 (both laptops updated). Read rclone master
`backend/webdav/webdav.go`: the error comes from `Object.Update` → `recalculateHash` (PATCH
with `X-Recalculate-Hash`, a Nextcloud extension) when `canRecalcHash` (vendor=nextcloud
only) and the server stored no checksum. `--ignore-checksum` does NOT gate it, so 4.9's
`stop_verifying_uploads` was useless (removed; the per-drive "Check each upload with a
checksum" setting stays — it maps to --ignore-checksum for real hash mismatches).
- `cloud.PRESETS["filerun"]["vendor"] = "owncloud"` (X-OC-Mtime, PROPPATCH mtime, OC checksums,
  no recalc PATCH, no Nextcloud chunking).
- `user_mounts`: spec `dav_vendor` override for cloud locations; `conf_vendor`,
  `_set_conf_vendor` (edits only the vendor line, keeps pass), `leave_nextcloud_mode(loc)`
  (cloud or webdav in nextcloud mode → owncloud in conf + unit spec), `migrate_filerun_mode()`
  at startup (conf only, no restart).
- `MainWindow._check_upload_problems`: on `checksum_unsupported` → leave_nextcloud_mode, and
  restart the unit if it changed or the last fix restart was >6 h ago; failures are only
  counted since last fix restart + 180 s (QSettings `uploads/fix_restart/<id>`).
- Manual fix given to Sam for SAMWLAPTOP: sed vendor line to owncloud + restart unit. The
  earlier `RCLONE_IGNORE_CHECKSUM` drop-in there is harmless and can be deleted.
Not verified against a live FileRun: that ownCloud mode uploads cleanly there (it should:
FileRun implements the ownCloud/Nextcloud WebDAV API).

## 2026-12-17 — v5.8: Windows Preferences OK fixed; Windows look pass started

Sam (on 5.7 for Windows): "OK on Appearance does nothing" + traceback
`dialogs.py _save: Internal C++ object (QLineEdit) already deleted`. Cause: on Windows the
"Network drives" page isn't added and General drops three groups; those QGroupBoxes had
no parent, Qt deleted them with their fields (mount_root, theme, refresh, x_dialogs…), and
_save() died on the first one. Fix: PreferencesDialog._keep_hidden() parents them to a
hidden widget. Test: tests/test_prefs_ui.py test_windows_ok_saves; the Windows smoke test
now saves Preferences.
Also complained about (to do next, see the following entry): icons, dragging files to
other programs, default programs, no "Always" in Open with, and "should use all Windows
theming, folder icons etc by default".
packaging/windows/diagnose.py: test builds only (publish unticked), runs on the runner's real
desktop and prints Qt style, missing icon names, file icon source, clipboard CF_HDROP, a
real cross-process drag, and screenshots as base64 PNG in the log (no artifacts).

## 2026-12-17 — v5.7: louder update indicator, more frequent checks

Sam: "the little green dot should be red and flashing when there's an update … check more
often". `version_html` now renders a red dot (#DC2626) + "Update to X.Y"; `dot_timer`
(700 ms) toggles the dot transparent while `update_dot_flash` is on; all status-bar labels
(drives window, Explorer `refresh_version`, Notepad `refresh_version` via `controller`) are
refreshed on each tick. Checks: `updater.CHECK_INTERVAL` 1 h default, `check_due(...,
interval)`, setting `update_check_hours` (1–24), a 10-min tick that treats a >20 min wall-clock
gap as wake-from-sleep (check if older than 15 min), and `applicationStateChanged → Active`
(same 15-min rule). Failed checks: `backoff_until = now + 900`. CLAUDE.md auto-update note
updated to match.

## 2026-12-17 — v5.6: tooltips everywhere + merge space check

Sam: "can we add hover tooltips? mainly on unlabelled buttons etc… across the board… and
then on settings explanation tooltips". Audited by opening the windows offscreen and
listing controls with no tooltip (~140 settings, a handful of icon-only buttons).
- `caracal/tooltips.py`: `install(app)` (called in app.py and win/app.py) adds an event
  filter that, on first Show of a checkbox / combo / spin / line edit / radio / slider with
  no tooltip, sets one from `TIPS` keyed by `norm(label)` (checkbox text or the form label
  next to it), or `PLACEHOLDER_TIPS` for unlabelled text boxes; also sets "Clear" on line
  edits' ✕. A tooltip set in the control's own code always wins.
- All 43 Features without help got help text (Preferences shows it as the tooltip).
- Icon-only buttons fixed at source: address bar icon / › arrows / crumbs (path), search
  magnifier, Properties permission ticks, Notepad eol/encoding/language, duplicates min size,
  share-link date.
- `tests/test_tooltips.py` fails if a Feature lacks help or Preferences, DriveDialog,
  LocationDialog (all kinds), backup JobDialog or Convert OptionsDialog has a control with no
  tooltip. **New controls need a tooltip** (setToolTip where made, or a TIPS entry). If a
  label is reworded, its TIPS key must follow (the test catches it).
- Merge: `MainWindow._merge_room` — on a files-on-demand drive the copy needs that much free
  space for rclone's cache (+2 GB margin); if not, the merge buttons are disabled with an
  explanation. Sam's FileRun share is ~150 GB.

## 2026-12-17 — v5.5: Merge compare was too slow on cloud drives

Sam's ~/Spazcat Drive (an old copy with @Home/@Shares) sat on "Comparing…" for minutes: 5.4
did one os.stat per file on the rclone mount (a PROPFIND each when the dir cache was cold)
with no progress. `plan_merge` now walks src locally first (total count), then lists each
matching drive folder once with os.scandir (`_list_dir`) in an 8-thread pool;
progress(done, total) drives a determinate progress dialog. A file whose name is a
folder/link on the drive counts as "differ" (kept as a second copy).

## 2026-12-17 — v5.4: Tidy up → Merge a leftover folder into its drive

Sam (screenshot of the "~/Spazcat Drive isn't a drive" tidy box): wanted it to do more than a
message. `duplicates.plan_merge(src, dst)` walks only the leftover folder and stats the same
names on the drive (no downloads): copy / differ / same (size equal and mtime within 2 s) /
skipped (links, special files). `merge_into` copies via a `.caracal-part` temp file, checks
the size, never overwrites the drive's file (a differing file goes in as
`kept_copy_name`: "name (from old <folder> folder YYYY-MM-DD)ext", numbered). MainWindow:
`_merge_leftover` → `_confirm_merge` (summary + Show Details list; Copy and move to Trash /
Copy only) → `_run_merge` (progress, cancel; trashes with fileops.trash_item only when there
were no errors). Button only shown when the drive is mounted.

Fixed after 5.4 (tests only): `test_editor_ui ... test_windows_without_tabs_and_tabs_with`
failed in the full suite. `features.on()` caches its QSettings; a module that ran earlier
left it pointing at the old settings path, so the test's "editor/tabs" write went to another
file. test_editor_ui now resets `features._settings` in setUpModule and on cleanup. Also
test_fileops made a QCoreApplication, which aborted any later module that opens windows
(e.g. `unittest tests.test_fileops tests.test_editor_ui`); it now makes a QApplication.

## 2026-12-17 — workflow: parallel sessions on main

Sam asked whether sessions should use branches. Decision: no, keep pushing to `main`; the only
collisions are the version number and the top of the changelogs, fixed by fetch → next
number → rebase (rule added to CLAUDE.md Project Notes). release.yml concurrency: publishing
dispatches now get a group per run (`github.run_id`) so one session's release can't cancel
another's; test builds still cancel older test builds. No app version bump.

## 2026-12-17 — v5.3: install missing converters from Convert to

Sam asked for dependencies to be downloaded as needed for a conversion.
- helper: `install-converters` {"converters": [...]} — names must be in CONVERTER_PACKAGES
  (allowlist name -> (fedora pkgs, debian pkgs)); dnf install -y / apt-get install -y
  (retries after apt-get update on "Unable to locate"). Never installs anything else.
- convert.needs(target, sources) -> converter names (smallest that works: pandoc before
  LibreOffice for documents, calibre only for e-book targets, LO calc/impress per kind,
  first encoder package for pictures plus decoders for unreadable sources). Returns [] when
  nothing installable helps: HEIC write/read on Fedora (needs RPM Fusion libheif-freeworld),
  FFmpeg present but without an encoder (H.265 on Fedora), or on Windows for converters
  without a winget id (CONVERTERS[name][2]).
- convert.forget_tools() clears the lru caches (which, magick_formats, ffmpeg_encoders,
  _heif_codecs, craft, qt_formats) and on Windows re-reads PATH from the registry.
  winget_install() runs `winget install --id X -e --silent --accept-*`.
- convertui: menu items show "install X first…" -> install_then() asks, InstallWindow
  (busy bar; helper via pkexec or winget thread) -> forget_tools -> start(). Options dialog
  lists such formats as "(installs X)". Feature toggle features/convert_install (on, 5.3).
- Tests: test_helper InstallConvertersTests, test_convert NeedsTests.
Open: no progress output from dnf/apt (just a busy bar); not tested against a real
package install in CI.

## 2026-12-17 — v5.2: Windows index encryption (DPAPI)

Sam asked for index encryption on Windows with DPAPI.
- caracal/win/dpapi.py: CryptProtectData/CryptUnprotectData via ctypes (CurrentUser,
  UI forbidden, fixed entropy "Caracal search index key v1").
- indexstore on Windows: runtime_dir() = data_dir()/session (no RAM folder there);
  keyring_available() = DPAPI; load_key() -> _load_key_dpapi(): 32 random bytes,
  DPAPI blob in data_dir()/index.key, written via .tmp + replace and read back before
  use; an unreadable blob (another account) means a new key (old snapshot dropped, as
  after a keyring reset). forget_key() deletes it. Same AES-256-GCM chunk format as Linux.
- end_session() (Windows, encrypted/memory): wipes the working copy; called by
  IndexManager.stop() after the last save() and after closing its read-only
  connection. Also app.aboutToQuit -> index.stop() unless quit() already did it (logoff).
  prepare() drops a leftover working copy without the SQLite header (zeroed by _wipe but
  not deletable because a handle was still open).
- "memory" on Windows = not kept after Caracal closes. Preferences labels/tooltip and
  describe() say so. Default mode stays "encrypted" (existing Windows users' plain
  index is migrated in and wiped by the existing logic).
- cryptography (51.0.1) is now bundled in the Windows build (was excluded).
- Tests: tests/test_indexstore.py WindowsIndexStoreTests (fake DPAPI, compat.WINDOWS
  patched); the Windows smoke test does a real DPAPI round trip and the encrypted lifecycle.
Open: if a second process held the working copy open at quit, it's zeroed but stays as
a file until the next start (then dropped).
## 2026-12-17 — v5.1: version number → What's new + update check

Sam: "clicking the version in the bottom left should trigger a whats new and update if ones
available". `MainWindow.version_clicked()` opens What's new (force) and runs a manual
`updates.check()` (ETag, so a 304 costs no rate limit) unless an update is already known
or a check is in flight. `_update_checked` routes that result into
`WhatsNewDialog.set_update_state` (checking / available / latest / error) instead of the
usual popups. The banner's **Update now** calls `install_update()` (or opens the download
page when the install kind is unknown); "What's in it" opens the changelog dialog.
Explorer, the drives window and Notepad status-bar labels all call `version_clicked`
(getattr fallback to `show_changelog` for other controllers). Help → What's new is unchanged.

## 2026-12-17 — v5.0: WordCraft / Pandoc / Calibre engines + word check for documents

Sam asked to use the "Craft" suite (WordCraft etc.) instead of LibreOffice, then for a broader
native converter, and how deletion-after-conversion is verified.
- Craft apps (storytold/ArtCraft): only WordCraft documents file conversion on its command
  line (`wordcraft-cli convert IN OUT [--strict]`, exit 0/1/3; `wordcraft-cli text IN`).
  PdfCraft: `pdfcraft-cli combine A B --out C`, `split IN --every N --out-dir D` (used only
  when pdfunite/pdfseparate are missing). GridCraft/DeckCraft/PhotoCraft/FilmCraft/SoundCraft
  have CLIs but no documented convert command — not used. Couldn't download WordCraft here
  (proxy 403 on GitHub release assets), so it's tested with a stand-in script
  (tests/test_convert.py FAKE_WORDCRAFT) — try it on a real install. convert.craft(name)
  looks on PATH, /opt, /usr/lib(exec), ~/.cargo/bin, ~/.local/bin, Windows Program Files and
  inside a Flatpak (`flatpak run --filesystem=host --command=<name>-cli <app id ending .name>`,
  accepted only if its --help mentions "convert").
- convert.engines_for(src_ext, target, pref): craft, pandoc, libreoffice, calibre with
  capability tables (WORDCRAFT_IN/OUT, PANDOC_*, LIBREOFFICE_*, CALIBRE_*). Auto order: craft
  first; e-books → calibre, pandoc, LO; markup (md/tex/rst/org/html) → pandoc, LO, calibre;
  else LO, pandoc, calibre. Options.office_tool / convert/office_tool puts one first.
  _office() tries each, runs _check_office (structure) and falls back on failure.
- New kind "ebook" (EBOOK_EXTS, EBOOK_TARGETS); DOCUMENT_EXTS gained md/markdown/tex/rst/org;
  document targets md, html, epub. Pandoc --extract-media puts pictures in "name files".
- check_same_words(src, out, kind): document_text() reads both (own zip readers: docx parts,
  xlsx <t> cell text only — page-header settings were read as words before —, pptx slides,
  ODF body only, EPUB without nav/toc/titlepage/cover; pdftotext; text files; anything else
  converted to txt/xlsx/pptx in a scratch dir by an available engine). Fails if > 2% of the
  original's words are missing and more than 3 words (tiny files lose a title).
- Calibre as root (this container) needs QTWEBENGINE_CHROMIUM_FLAGS=--no-sandbox for PDF;
  Job.run(env=…) added.
- Packaging: Recommends pandoc; Suggests calibre (both).

## 2026-12-17 — v4.9: FileRun 501 checksum → uploads retried every 5 min

Sam got a FileRun "updated the file" email every 5 minutes for the same file. Found on
SAMWLAPTOP (user sschultz) via journalctl: rclone `vfs cache: failed to upload try #87,
will retry in 5m0s: couldn't calculate checksum after upload: Method Not Implemented: 501`
for 5 files. The PUT succeeds (hence the email), then rclone's post-upload hash check
(vendor = nextcloud) gets 501 from the updated FileRun, so the VFS writeback retries
forever at its 5-minute max backoff. Sam reported the 501 on FileRun's forum too.
Sam fixed that laptop by hand with a drop-in `Environment=RCLONE_IGNORE_CHECKSUM=true`
(~/.config/systemd/user/caracal-<id>.service.d/override.conf) — that can be removed
once 4.9 is installed there.

What 4.9 does:
- `user_mounts`: spec key `verify_uploads` (stored only when False, so old units render
  unchanged) → `--ignore-checksum` on the rclone command. `parse_upload_failures` /
  `upload_failures(loc, since)` read the unit's journal; `checksum_unsupported(why)` matches
  "couldn't calculate checksum after upload" (NOT "hashes differ" — that's real
  corruption). `stop_verifying_uploads` rewrites the unit, sets rc `options/set
  {"main":{"IgnoreChecksum":true}}` live and expires the `vfs/queue` items so they retry now.
  `retry_uploads_now` = `vfs/queue-set-expiry expiry=0` (rclone 1.63+).
- `mainwindow._check_upload_problems` every 3 min (first after 60 s), feature
  `features/upload_problems`. If checksum errors still show 60 s after the live change,
  the unit is restarted once (QSettings `uploads/checksum_off/<id>`: time, then -1).
  Other failures with tries ≥ 3 → one notice per (drive, file, reason) per run.
- UploadsDialog: Problem column + Retry now. Edit dialog: "Check each upload with a checksum".

Open: not verified against a live rclone that `options/set` reaches the running VFS
(hence the restart fallback). Untested on real hardware.
## 2026-12-17 — v4.8: more conversions (sizes, sharing copies, PDFs, office documents)

Sam: "add any more functions related to this [Convert to]". (4.6 Windows preview and 4.7
Desktop look came from other sessions in between — merged.)
- Target grew: fmt (preset key → real format, e.g. jpg-share → jpg), suffix (" (small)"),
  removable (offered under "Convert and remove"), srcs (kinds it takes; audio takes video),
  preset ((field, value) pairs forced onto Options), folder (one file per page).
- Options: max_edge (pictures; magick -resize "NxN>" on the original, else the decoded PNG is
  shrunk with Qt; verify compares to fitted() size with tol=1), max_height (videos: the
  short side, so portrait phone video works; chained before the even-size scale), strip
  (magick -strip, decoded PNG for the other encoders, cwebp icc only, no _copy_exif;
  ffmpeg -map_metadata -1 -map_chapters -1, no cover art), normalize (loudnorm I=-16, -ar
  from source or 48k for Opus; only when the source has audio).
- New targets: image jpg-share; video mp4-share, nosound (-map 0 -map -0:a -c copy; verify:
  picture, no sound, same length), frame (-ss 10%, mjpeg; verify: check_image).
- PDF (poppler): pages-png/pages-jpg (pdftoppm, dpi 100/150/300 by quality), split
  (pdfseparate), txt (pdftotext -layout; empty → note "scanned?"), docx (LibreOffice with
  writer_pdf_import). Folder outputs: hidden part folder renamed to "name (pages)"; check:
  file count = pdfinfo pages, each decoded/checked. check_pdf(): %PDF- head, %%EOF tail,
  page count.
- Office (document/spreadsheet/presentation kinds): soffice --headless --convert-to with
  -env:UserInstallation in the job's temp dir (Job.tempdir/close), one at a time. Check:
  PDF → check_pdf; OOXML/ODF → zip testzip + [Content_Types].xml/mimetype.
- combine_pdf(paths, dest, job, page): runs of pictures → one Qt QPdfWriter PDF (page = the
  picture at 150 dpi, or A4/Letter with margins, landscape for wide pictures); PDFs as they
  are; joined with pdfunite; checked for the expected page count. UI: CombineDialog (name,
  page size; natural name order), runs in ProgressWindow via its new `runner` hook.
- Safety: remove mode never offers audio targets for videos (and start() drops videos);
  non-removable targets force remove_original False in convert_one too.
- Windows: convertui._trash uses QFile.moveToTrash; convert.which("magick") ignores
  Windows' convert.exe; install hints use winget ids.
- Packaging: Suggests LibreOffice writer/calc/impress (RPM) / *-nogui (DEB).

## 2026-12-17 — v4.7: Desktop look (save / compare / apply the desktop's look)

Sam: tuned Fedora on the personal laptop and the work laptop separately; wants to save the
look from a known-good machine and apply (or at least reference) it on the next. Not a
GitHub issue.
- caracal/desktop_look.py (no Qt): SPECS = every saved setting (id, desktop kde|gnome,
  section, label, keys, asset kind, tool). KDE: own KConfig reader/writer (kread/kwrite keep
  every other line), keys from kdeglobals, kwinrc, plasmarc, kcminputrc, ksplashrc, kcmfonts,
  gtk-3.0/4.0 settings.ini, Kvantum; start button icon/label and wallpaper from
  plasma-org.kde.plasma.desktop-appletsrc; whole-file items (breezerc/auroraerc/klassyrc,
  panel layout = appletsrc + plasmashellrc). GNOME: gsettings get/set, dconf dump/load of
  /org/gnome/shell/extensions/ (ArcMenu/Dash to Panel start button).
- File = ZIP: look.json (values only; the file never names commands or destination paths —
  those come from SPECS), LOOK.md, assets/<kind>/<name> (user-installed themes; symlinks in
  .caracal-links.json, relative + inside the theme only), pictures/<id>/ (wallpaper, start
  icon, ≤64 MB each), files/<id>/. Home paths stored as {HOME}/… .
- apply(): backup first (look-backups/, keep 5), install bundled assets (only if no theme by
  that name exists), place pictures (outside-home ones → ~/.local/share/caracal/look-files),
  global theme first, then the rest; uses plasma-apply-colorscheme / -desktoptheme /
  -cursortheme / -wallpaperimage / -lookandfeel, plasma-changeicons, Plasma evaluateScript
  over D-Bus for the start button, KGlobalSettings notifyChange + KWin reloadConfig; panels
  stop/start plasma-plasmashell.service (kquitapp6/kstart fallback). Different desktop →
  reference only.
- caracal/look_ui.py: save_look, LookDialog (tree: saved / this computer / status, ticks
  what differs, panels never ticked by default; missing themes → `sudo dnf install`),
  undo_last. BackupPage gets a "Desktop look" group. Feature features/desktop_look (Tools).
- Tests: tests/test_desktop_look.py (fake homes A/B, run() faked).
Open: not tried on a real Plasma/GNOME session (only fake homes). Not covered: XFCE/Cinnamon,
SDDM login screen, per-monitor scaling, keyboard shortcuts (kglobalshortcutsrc) — candidates
if Sam wants them. Windows build: the group is hidden (compat.WINDOWS). Possible next step: put the look in the existing sync file.

## 2026-12-17 — v4.6: Caracal for Windows (preview)

Sam asked whether Caracal could replace Windows Explorer, then: "start this. Have it be
its own thing with its own exe, but preserve all functions as much as possible; README
must compare the two." Also: avoid Actions artifacts (free tier, may go private).
- Shared code made cross-platform without changing Linux behaviour:
  - caracal/paths.py (no Qt): is_fs (path vs pseudo location; replaced every
    `loc.startswith("/")`), native (Qt "C:/x" -> "C:\\x"), strip/trail/under/inside/same
    (case-insensitive on Windows), is_root/parent/name/parts/relative/root_of/root_label.
    use_windows(True) switches to ntpath rules, so tests/test_windows.py checks the
    Windows rules on Linux. Explorer modules import it as `pth` (several have a local
    variable called `paths`).
  - caracal/compat.py: getuid/getgid, statvfs (shutil.disk_usage on Windows),
    user_name/group_name (pwd/grp optional), lock/unlock (fcntl optional).
  - Windows branches: fsinfo.mounts (drive letters; UNC = remote), places (known folders,
    volumes, eject via the shell verb), fileops.trash_item -> QFile.moveToTrash (Recycle
    Bin), go("trash:") opens shell:RecycleBinFolder, open_with -> OpenAs_RunDLL,
    open_terminal -> wt/PowerShell, add_network_location -> ctl.add_drive, the address bar
    root crumb ("Local Disk (C:)"), up() from a root -> This PC, indexstore -> plain in
    AppData (no XDG_RUNTIME_DIR), user_mounts.load_locations -> [], autostart -> HKCU Run,
    fm1 -> shell.set_folders (opt-in, never automatic), PreferencesDialog hides the
    Network drives page, the Open/Save dialogs group and the drive manager window group,
    updater kind "win" -> caracal-windows-X.Y-setup.exe, no rollback on Windows yet.
  - toLocalFile()/QFileDialog results wrapped in pth.native.
- caracal/win/: boot (XDG_* -> %LOCALAPPDATA%\\Caracal\\…, AppUserModelID, stdout for
  windowed exe, 7-Zip on PATH), volumes (ctypes: letters, drive types, labels, known
  folders), netdrives (WNetAddConnection2/WNetCancelConnection2/WNetGetConnection,
  HKCU\\Network for remembered drives, cmdkey for Credential Manager; drive id = letter,
  names in QSettings windrives/<L>), shell (Recycle Bin, Open with, eject, terminal,
  Run key, folder takeover: HKCU Classes Directory/Drive shell default verb "caracal" +
  Win+E CLSID {52205fd8-…}\\shell\\opennewwindow with empty DelegateExecute;
  refresh_registrations() at each start re-points them at the current exe),
  mapdialog (MapDriveDialog, remote_from), controller (WinController: the ctl API
  Explorer/Notepad/search use; Linux-only features show a "needs the Linux version"
  message), update (silent Inno setup), app (single instance via QLocalServer
  "caracal-win-<user>", "%V" folder argument, --autostart/--open-folders on|off for the
  installer), smoke (--smoke-test [log]: offscreen run of every window, copy, Recycle
  Bin, registry switches round trip; settings in a temp INI, never the real registry).
- Packaging: packaging/windows/ (PyInstaller folder build — not one-file, so Win+E is
  fast; Inno Setup per-user installer, [InstallDelete] _internal for a clean replace,
  tasks: desktop icon, startup, open folders). release.yml job "windows" (needs build):
  tests + source smoke + exe build + exe smoke + ISCC; when publishing it uploads the
  setup and rewrites SHA256SUMS on the release (download, append, --clobber). No
  artifacts.
Open / not done: never tried by a person on real Windows (only the CI runner,
offscreen). (Index encryption on Windows: done in 5.2.) No rollback, no
desktop search integration, no FTP/cloud/offline copies/backups/sharing/watchdog on
Windows. Wake-on-LAN and "only on these networks" have no UI for mapped drives.
Network browsing (BrowseDialog) relies on WS-Discovery only; avahi/smbclient aren't
there. Folder takeover doesn't cover "Show in folder" (explorer /select).
## 2026-12-17 — v4.5: Convert to (pictures, music, video) + convert and remove original

Sam asked for right-click conversions (HEIC, JPEG XL, WebP… then audio and video), plus
"convert and delete original" with verification that the conversion worked.
- caracal/convert.py (no Qt at import): targets (IMAGE/AUDIO/VIDEO_TARGETS, keyed
  (kind, key)), tool discovery (all lru_cached: magick/convert -list format, ffmpeg
  -encoders, heif-enc/heif-dec --list-encoders/--list-decoders, Qt reader/writer formats),
  availability(target) → (ok, why, install hint). Pictures: ENCODERS per format, best first
  (cjxl, avifenc, heif-enc, cwebp → ImageMagick → FFmpeg → Qt); input is the original when
  the encoder reads it and the JPEG isn't EXIF-rotated, else a PNG from decode_image()
  (heif-dec/djxl/dwebp/avifdec/magick/Qt/ffmpeg). JPEG → JXL uses cjxl --lossless_jpeg=1
  (bit-exact round trip; tested). GIF sources prefer magick/cjxl to keep animation.
  Music/video: FFmpeg with -progress pipe:1 for the bar; audio keeps tags, cover picture
  for mp3/m4a/flac (retries without the cover if the container refuses it). Video maps
  0:V:0 (not cover pictures) + all audio, scales to even sizes, x264 → openh264 fallback
  (Fedora ffmpeg-free has no x264/x265), svtav1 → aom for AV1.
- Output: hidden ".name.caracal-part-XXXXXX.ext" next to the destination, then renamed
  under _PLACE lock (parallel jobs can't take the same name). Dates/mode copied.
- verify(): pictures — same pixel size (or swapped, for EXIF turns); full check uses
  check_image(): end-marker check for JPEG/PNG/GIF + a STRICT decoder per format (djxl,
  dwebp, heif-dec, avifdec, magick, ffmpeg -xerror; FFmpeg isn't trusted for JXL/GIF, Qt
  only as last resort). Music/video — streams present, same audio-track count, length within
  max(1.5 s, 1%) (3% for GIF), and full decode with ffmpeg -xerror. Keep mode: only an
  unreadable file fails (others become notes). Remove mode: any doubt keeps the original;
  removal goes through fileops.trash_item (or unlink if "delete for good"); if the output got
  "name (2).ext" only because the original existed, it's renamed back.
- caracal/explorer/convertui.py: menu (Convert to ▸ formats by section; "Convert and remove
  original(s)" ▸ same list; More options…), confirm box for removal (Don't ask again →
  convert/dont_ask_remove), ProgressWindow (ThreadPoolExecutor: up to 4 for pictures/music,
  1 for video; Cancel kills the running programs; Details log; auto-closes on clean finish),
  OptionsDialog. Settings: convert/quality, after, remove_how, full_check, keep_dates,
  jxl_lossless, last_target, auto_close.
- Feature switch features/convert_menu (Files and folders). Picture ▸ "Save a copy as" only
  shows when it's off. Explorer warms the tool caches 4 s after opening.
- Packaging: Recommends ImageMagick, libjxl-utils, libheif-tools, libavif-tools,
  libwebp-tools (RPM); imagemagick, libjxl-tools, libheif-examples, libheif-plugin-x265,
  libheif-plugin-libde265, libavif-bin, webp (DEB). Fedora can't write HEIC without RPM
  Fusion's libheif-freeworld (menu greys it out with that hint).
- Tests: tests/test_convert.py (FFmpeg tests skip without ffmpeg).
- Open: animated GIF → WebP in remove mode keeps the original (dwebp can't decode animated
  WebP for the strict check) — safe, could use magick/anim_dump later.
## 2026-12-17 — v4.4: LAN / VPN / WAN label on drives

- Sam: "UltraTemp" showed its IP twice in the nav pane; wanted the second to say VPN or LAN.
  netroute.py (no Qt): resolve host → `ip route get` → dev; classify: NM type
  wireguard/tun/vpn or dev prefix (wg, tun, tap, tailscale, zt, ppp, …) or 100.64/10 → VPN;
  private/link-local → LAN; public → WAN; lo → This PC. 30 s cache, one nmcli call per batch.
  window._drives_changed computes routes in its worker (nav.routes_next → nav.routes, part of
  the rebuild signature); navpane.drive_label drops the address when the name holds it.
  features/route_label (on). Not checked on Sam's VPN: if his VPN interface has an unusual
  name and isn't a NetworkManager VPN it'd show LAN/WAN — add the prefix to VPN_PREFIXES.
- Built in a session that started before 4.2 (Notepad) / 4.3 landed; rebased onto them.

## 2026-12-16 — v4.3: tidy up ~/SpazcatDrive2

Sam: ~/SpazcatDrive2 still in home, nothing in Caracal mentions it. Screenshot showed it IS
the working Spazcat Drive location (the 3.9 merge stopped the old ~/SpazcatDrive service,
then the move timed out; ⧉ only fires while two mounts exist, so nothing was left to flag).
He wants it simply renamed.
- duplicates.tidy(locations, prefer, kept, old_mounts, extra_skip) → items: "move" (numbered
  leaf matching the drive's name, or in ~ while locations/root=mnt; target = same folder
  without the digits when free, "also" = /mnt/<Leaf>) and "leftover" (unmounted folders in
  ~ or /mnt named like a drive ± digits, or recorded old mount points; empty → may rmdir).
  remove_leftover() = rmdir only.
- MainWindow.check_tidy runs after check_duplicates (25 s after start, and after merges/moves);
  notifies once per path (tidy/notified); Explorer tidy_btn "⚑ Tidy up …" → tidy_up():
  Rename / Move to /mnt/… / Choose another folder… / Keep it here (tidy/kept). Old mount
  points recorded in tidy/old_mounts by _after_location_moved. move_location's work is now
  _move_location_to(loc, target). Feature features/tidy_check (on).
- Explorer: _label(loc) uses the drive name (address bar's root_map) at a drive's top
  folder for tab text, window title and the search placeholder.
- Release build images now come from quay.io/fedora/fedora:42 and
  public.ecr.aws/docker/library/debian:trixie (Docker Hub answered 429 to the runner twice).
- Sam reported a hard crash with a VPN remote folder open (4.2); asked for Help → Copy
  support info (fault.log becomes a crash report on the next start). Not investigated yet.

## 2026-12-16 — v4.2: Caracal Notepad

Sam asked for a native Notepad-like editor: tabs optional (default off), colours and
"offer correction" for JSON/YAML; then: errors must show, right-click to open, and Enter on
a text file should open it.
- caracal/editor/formats.py (no Qt): detect(name, text) → language id (from_name, else
  sniff content); check(lang, text) → Problems (line/col/start/length, severity, fix label,
  edits=[(start,end,new)]); fix_all re-checks up to 5 rounds; format_json re-emits tokens
  (values byte-for-byte), indent 0 = minify. JSON has its own forgiving tokenizer/parser
  so it reports each mistake with a fix (trailing comma, comments, ' or curly quotes,
  unquoted names, missing comma/colon, True/None, +1/.5/0x10, bad escapes like C:\Users,
  unclosed bracket, extra closer); json.loads is the final word when it finds nothing.
  "jsonc" (tsconfig, VS Code settings, .jsonc/.json5) allows comments + trailing commas.
  YAML: own line-based checker (tabs — a tab's width is guessed to line up with a level;
  over-indent under a "key: value" line; dedent to no level → snaps to the nearest, ties
  go shallower; key:value; -item; ": " inside a plain value → quote it; duplicate keys),
  skips block scalars, multi-line flow and quoted values; PyYAML (optional, Recommends)
  runs only when nothing fixable is left, with custom tags ignored. XML (expat), TOML
  (tomllib), Python (compile) report only.
- caracal/editor/highlight.py: JSON/YAML/Markdown highlighters; others via codeview.
- caracal/editor/window.py: NotepadWindow (QTabWidget; tab bar hidden unless editor/tabs
  or >1 tab), Doc (TextEdit with gutter: line numbers auto for code + red/amber dots;
  wavy underlines via extra selections; tooltips; ProblemBar with Fix / Fix all / ‹ ›),
  FindBar. decode()/encode() keep encoding (utf-8, -sig, utf-16, cp1252, latin-1) and EOL.
  open_paths(): already-open → focus; tabs on → last active window; off → new window
  (unless the near window is a pristine Untitled). Reload on focus when changed on disk.
  is_text_file() decides Explorer's Enter/double-click (features editor/open_text).
- Wiring: cli.edit_args (--edit/--notepad), app.py message "edit\t<paths…>" to the running
  instance; mainwindow.quit() asks Notepad first (close_all); busy_with_files() includes
  unsaved Notepad docs so update restarts wait; restart passes open Notepad files as the
  restart request. Explorer: open_file → edit_file for text, right-click "Edit in Notepad"
  + "Caracal Notepad" atop Open with. data/com.spazcat.Caracal.Notepad.desktop (visible,
  MimeType text/plain, json, yaml…), icons.DESKTOP_IDS includes it.
- Features (section "Notepad"): editor/open_text, features/notepad_edit, editor/tabs
  (off), editor/color, editor/check, editor/wrap, editor/statusbar. Other keys:
  editor/font, zoom, indent, line_numbers (auto|on|off), geometry, recent, last_dir.
- Tests: tests/test_editor_formats.py, tests/test_editor_ui.py; smoke test opens a broken
  config.json in Notepad, fixes and formats it.
Open: not tried on a real desktop yet (only offscreen). YAML checker is heuristic; flow
mappings spanning lines and multi-line plain scalars are skipped rather than checked.

## 2026-12-16 — v4.1: Give access to NFS/SMB/both + offline extras

- shareplan.py (no Qt): recommend(oses) → nfs (Linux only / nothing ticked) | smb (no Linux)
  | both; smb_shares/nfs_shares/shared() read the helper's files; detect() = avahi-browse
  (_device-info model=Mac…/iPhone, _companion-link/_airplay/_raop, _workstation/_sftp-ssh)
  + discovery.discover_wsd for Windows; sftp_available().
- Helper folder-share {path,name,protocols,access,guest,password?,clients?} does SMB and/or
  NFS in one pkexec call and drops the protocol not chosen; folder-unshare {path} drops both.
  NFS: /etc/exports.d/caracal.exports, a "# caracal-share {json}" line before each export,
  options rw|ro,sync,no_subtree_check,all_squash,insecure,anonuid/anongid=owner; clients
  default to local IPv4 networks from `ip -o -4 addr show scope global` (docker/virbr/br-/
  veth/podman skipped), /0 and wildcards refused. firewall-cmd nfs+mountd+rpc-bind, ufw
  2049+111, SELinux nfs_export_all_rw/ro, exportfs -ra. smb-share/smb-unshare still exist.
  Not tested against a real NFS server or Samba yet.
- ShareDialog: _fit() works around Qt under-sizing dialogs with word-wrapped labels.
- Offline: nav section (features/offline_nav, NavPane.offline, page caracal:offline),
  plan_move/move_files/set_local (files moved off-thread, QSettings only on the GUI thread),
  sync on connect (features/offline_sync_on_connect; mainwindow._offline_reconnect every
  15 s and after refresh, reads the mount table only so automounts aren't woken),
  offline/ask_where, offline/limit_gb. The offline prefs are on the Network drives page
  (old messages said Explorer; fixed). Released as 4.1 with the /mnt/Offline default.

## 2026-12-16 — after 4.0: offline root follows locations/root

- offline.root(settings): offline/root if set, else default_root(locations/root) →
  /mnt/Offline ("mnt", the default) or ~/Offline ("home"). keep_offline makes /mnt/Offline
  via ctl._with_folder (helper user-folder) before offline.add. Existing pairs untouched.
  Prefs placeholder follows the loc_root combo. Released in 4.1.

## 2026-12-16 — v4.0: the big one (23 items)

Defaults agreed with Sam: everything new is ON except things that need setting up first
(backups, Wake-on-LAN, network-aware drives, private folder, SMB sharing, high contrast);
metered pause is on but notifies; verify_copies stays the only default-off feature.
What's new (whatsnew.py SINCE/SETUP) lists On now / Off / Needs setting up with
feature:/action: links; shown once after an update (fresh installs record the version
silently; existing settings count as seen=3.9).

New modules (Qt-free core + separate UI, every one behind a features/* switch):
- crashlog.py / crash_ui.py / rollback.py — starts.json (begin_start/start_ok after 20 s/
  clear_pending on quit); 2 failed starts → offer safe mode (features.on() returns False
  except SAFETY keys) or rollback to last_good. update_client keeps the current package in
  ~/.cache/caracal/rollback before updating. Helper install-update takes downgrade:true
  (dnf downgrade verified in fedora:42, 3.9→3.8).
- packaging/smoke-test.py — offscreen MainWindow + Explorer + Preferences run, any
  exception fails; build-rpm/deb run it against the installed package (SKIP_SMOKE=1 skips).
  This exists because 3.8 shipped a startup crash.
- cloudfiles.py (VFS cache status per file, uploads list, free up, metered via NM D-Bus,
  core/bwlimit pause), cloudapi.py (Nextcloud OCS shares, versions, trashbin, SEARCH,
  previews; password via rclone reveal), explorer/cloudui.py.
- private.py — rclone crypt: [base] = copy of the drive's remote, [loc] crypt over
  base:<folder>, password only. Verified with real rclone 1.60.
- explorer/history.py (+historyui) — history.json, KEEP=300; undo_stack is history.Stack.
- explorer/tabdrag.py — MIME application/x-caracal-tab, adopt_tab.
- backup.py / backup_ui.py — jobs in QSettings backup/jobs; next_run steps by noon (DST);
  snapshots with hard links, .caracal-part working dir; mainwindow checks every 5 min.
- netaware.py / netfields.py — WoL magic packet (UDP 9 and 7), nmcli active networks;
  helper validate_spec + user_mounts.validate accept wol_mac/networks; _check_networks 30 s.
- explorer/sharing.py + helper smb-share/smb-unshare (caracal-shares.conf + include line,
  smbpasswd, firewall-cmd/ufw, SELinux booleans). Not tested against a real Samba yet.
- explorer/pictures.py (QImage, no Pillow; EXIF APP1 copied, Orientation→1),
  lowspace.py, support.py, whatsnew.py, theme "contrast".

Open / not verified on real hardware: SMB sharing end to end, Wake-on-LAN, metered
detection on a real hotspot, Nextcloud APIs against Sam's FileRun (cloudapi.supported() treats FileRun as
Nextcloud-compatible; errors fall back, e.g. search walks the folder).

## 2026-12-15 — after 3.9: move timed out

- Sam's merge: stop_other detached ~/SpazcatDrive fine, then duplicates.move's
  `systemctl --user stop caracal-<id>.service` hit subprocess's 60 s timeout (ExecStop
  --wait-uploads can take 120 s, TimeoutStopSec=150), so the move aborted before saving.
  Now user_mounts.stop_and_wait (stop --no-block + poll is-active, 200 s) and systemctl()
  turns TimeoutExpired into LocationError. Unreleased.

## 2026-12-15 — v3.9: 3.8 crashed at start

- MainWindow.__init__ called refresh() (→ _record_health) before self._health_last was set:
  AttributeError at startup for anyone with drives. Tests never built MainWindow. Fixed by
  initialising all state before the first refresh, wrapping _record_health in try/except,
  and tests/test_mainwindow_start.py (builds MainWindow with a drive and a location).
- Note: `pkill -f caracal` also kills Caracal's rclone mounts (their args contain the path).

## 2026-12-15 — v3.8: third ideas list + one SpazcatDrive + /mnt

Sam's report: two SpazcatDrive entries in home (Caracal's working mount at ~/SpazcatDrive2,
plus one "from nextcloud client or something" he couldn't remove). Most likely the old
`rclone-filerun.service` from 2.5 still mounting ~/SpazcatDrive; could also be a Nextcloud
desktop sync folder. Both are now detected (duplicates.py), and nothing is deleted:
- unit/mount duplicates: status-bar "⧉ mounted twice" → MainWindow.merge_duplicate →
  FolderChoiceDialog (/mnt/<Leaf> recommended) → duplicates.stop_other (systemctl disable
  --now, unit file kept; rmdir only if empty) + duplicates.move + rewrite_paths.
- sync folders (Nextcloud/ownCloud cfg): _explain_sync_folder only.
- New locations default to /mnt (locations/root, Preferences → Network drives); the helper's
  user-folder command makes the user-owned /mnt dir. "Move to another folder…" for old ones.
Not verified on Sam's machine: whether his extra folder is the rclone unit or a sync folder.

New modules (all Qt-free cores, Qt UI separate, every feature has a features/* switch):
- duplicates.py (mounted twice), health.py (~/.local/share/caracal/health.json),
  offline.py (registry + manifests in ~/.local/share/caracal/offline/, two-way sync with
  conflict copies, SyncError when a side is suddenly empty/unreachable),
  dupfiles.py (duplicate finder: size → first/last 64 KB → blake2b; index-backed listing;
  plus tree()/squarify() for the space map), commands.py (Ctrl+Shift+P matching),
  shortcuts.py (CATALOG of Explorer commands; shortcuts/<id> overrides, "" = off),
  explorer/spacetools.py (Duplicates + Space map windows), explorer/palette.py,
  explorer/codeview.py (quick-look highlighter), explorer/archview.py (archive → read-only
  copy in ~/.cache/caracal/archives/<sha1>/, stamp .caracal-archive.json, cleanup after 7
  days from MainWindow at +40 s).
- user_mounts.quota (rclone rc operations/about); model.space() ignores 1 PiB placeholders.
- fileops: THROTTLE token bucket (explorer/speed_limit_mbs), verify (features/verify_copies,
  default off), OperationPanel "Later…" scheduling.
- thumbs.other_thumb: RAW (exiftool/dcraw embedded JPEG), HEIC (Qt → magick → heif-convert),
  STL/OBJ rendered with QPainter (painter's algorithm, ≤300k triangles), and freedesktop
  .thumbnailer files as fallback. Runs on the video pool.
- Tags nav: tags.record() remembers what Caracal tagged in explorer/tagged_items (cap 5000);
  pages are caracal:tag:<name> (widgets.PSEUDO is now a dict subclass that accepts that prefix).
- Preferences: SettingsPages._mark highlights hits; PreferencesDialog.reset_page builds a
  throwaway PreferencesDialog on an empty ini and copies same-named widget values on the
  current page (disabled = env-locked widgets are skipped); Keyboard shortcuts page.
- Rename: PHOTO mode + {taken}/{time}; metadata.taken_time (EXIF, exiftool fallback);
  dialog reads dates in a worker first.

Gotchas found: a test that creates QApplication locally must keep it alive (module global);
QTimer.singleShot(ms, fn) after a window closes can hit a deleted C++ object — use
singleShot(ms, self, fn).

Open: offline sync uses mtimes (2 s slack) not hashes; space map is folders on disk only
(no index); tags page only knows items tagged inside Caracal.

## 2026-12-15 — after 3.7: bogus free space

- Status bar showed "1.1 PB free" on a share: rclone's placeholder (exactly 1 PiB, used when
  the backend has no quota). model.space(st) returns None for placeholders (total == 1 PiB,
  or ≥1 TiB and entirely free, or free > total, or 0); used by the status bar
  (_free_space), places.mounted_volumes and model.disk_usage (returns (0, 0) → no text).

## 2026-12-15 — v3.7: second ideas list + "a setting for everything" + Preferences redesign

Sam: "yep lets do all that" (second ideas list), then "ensure these functions all carry
settings to enable or disable them", "settings toggle for all features really, not just the
new ones", and "make the settings page searchable and laid out really well".
- caracal/features.py: FEATURES (key, section, title, help, default True) + on(key) /
  set_on / use(settings) (tests). NEW switches live under "features/<name>" so they never
  collide with stored data (explorer/split_view and explorer/saved_searches are DATA keys —
  that clash broke tests once). Older options that already had keys keep them
  (explorer/pdf_thumbs, fit_name, nav_follow, nav_collapse, busy_cursor, show_load_times,
  split_tabs, tags, tag_tint, recent_track, resume_copies, transfer_queue, rich_conflicts).
  Every key is read somewhere (checked by a script: grep the key outside features.py).
  Adding a feature = add a Feature row + call features.on() where it happens.
- Preferences: caracal/prefs_ui.py. SettingsPages = search QLineEdit + sidebar QListWidget +
  QStackedWidget of QScrollArea pages. add_page(title, icon, parts) indexes every
  QFormLayout row (label/field/spanning widgets + children: button/label text, combo items,
  placeholders, tooltips); filter() uses QFormLayout.setRowVisible (Qt 6.4+), hides empty
  group boxes and categories, shows counts, jumps to the first page with hits. group() helper
  builds titled QGroupBox forms. PreferencesDialog._build_pages assembles the pages from the
  widgets the old code still creates (x_times/x_busy/x_fit_name/x_pdf are created but unused:
  those are on the Features page now). _save returns bool; save_without_closing for export.
- settings_io.py (Qt-free): groups prefs/pins/views/searches/tags; machine-only keys never
  exported (_LOCAL). export/read/apply(replace=); sync file settings/sync_file +
  settings/sync_groups + settings/sync_mtime: sync_in at startup (app.py, before MainWindow),
  sync_out at quit and on Preferences OK, both through bounded() (thread + 4 s) so a dead
  share can't hang start/quit.
- Resume copies: fileops._copy_file loops; on NETWORK_ERRNOS keeps .caracal-part, rewinds
  done_bytes to the partial file's size, _wait_for polls _reachable (fsinfo.call, 4 s) every
  RETRY_EVERY until explorer/resume_wait minutes; state "waiting" in progress dicts.
  pause()/paused/_hold() via a threading.Event; cancel sets it so a paused op can end.
- Transfers window: dialogs.TransferWindow (singleton, WA_ShowWithoutActivating, close just
  hides) of OperationPanel rows; OperationDialog wraps one panel. Gotcha fixed: calling
  setVisible(True) on a button before it has a parent pops it up as a top-level window and
  steals focus (broke the split-view focus test).
- Conflicts: ConflictDialog(rich=) side by side (_conflict_preview: thumbnail cache, small
  image read, else icon), fileops.NEWER resolved in _ask (replace if src newer by >2 s).
- Tags: Entry.tags read in DirModel._tag_pool (tags_wanted: Tags column shown/sorted/grouped/
  filtered, or tint on a local disk), set_entry_tags after edits, tag_color/tag_icon,
  window._tags_menu / set_tag / new_tag / edit_tag_colors. Tags column appended LAST to
  COLUMNS so saved column indices stay valid.
- Also this round (earlier commits): PDF thumbnails (thumbs.pdf_page via pdftoppm; poppler-
  utils now a hard dependency), session restore (mainwindow.save_session/restore_session),
  search filters + saved searches (indexdb.parse_query/matches, savedsearch.py), recent
  files (recent.py), split view tabs/F6/swap/compare (compare.py).
- Tests: test_resume_copy, test_prefs_ui, test_settings_io, TagsTest in test_gui_nav, plus
  the earlier test_pdf_thumbs/test_search_filters/test_recent/test_compare.
- Not done / ideas: tags in the Open/Save dialog's views; a "Tags" section in the nav pane;
  highlighting the matched words in Preferences search.

## 2026-12-15 — v3.6: the "ideas list" release

Sam asked for a list of improvements, then "add all this stuff" (and keep the README current).
- Address bar drive names: NavPane.roots()/root_map ({mount: (label, icon)}, built in
  rebuild from mounted_volumes, drives, locations; "/" excluded). AddressBar.nav points at the
  pane; _root_for (longest mount) → trail "This PC › label › …" (pc_crumb False in the
  dialog, whose go() can't open caracal:thispc — that "This PC" crumb was already broken there
  for "Local Disk"). refresh_names() after nav rebuilds (not while typing).
- Name fills: headers.NameFitter (viewport Resize + other sections' resize → Name = viewport
  − others, min 200). Setting explorer/fit_name (Preferences → Explorer). Both views.
- Pins expandable (lazy=path). reveal rank: (pin exactly == loc, not pinned, len, lazy) so
  a pin is highlighted only when it IS the open folder; otherwise the This PC tree.
- Nav tidy: reveal → _collapse_except(best) when explorer/nav_collapse (default on, toggle
  in the pane's empty-space menu); scrollTo PositionAtCenter. Full names: tooltips already.
- Tests: tests/test_gui_nav.py (nav reveal on slow share, collapse, address bar, pins,
  dialog Enter/preview/Name/pin/drag-out, split view with a fake ctl), test_batchrename.py,
  FolderSizeTests in test_explorer_model.py.
- Batch rename: explorer/batchrename.py (Qt-free plan/apply; two-phase via temp names so
  1→2, 2→3 shifts work; undo kind "rename_many" in fileops.undo). F2 / Rename with >1
  selected → BatchRenameDialog (Find and replace / Numbered / Change case tabs).
- Quick look: explorer/quicklook.py (QuickLook dialog, _preview_info in a worker, video via
  QMediaPlayer+QAudioOutput+QVideoSink; step_view sends Down/Up (Right/Left in icon mode) to
  the view and skips group headers). Space in _TypeAhead.keyPressEvent unless typing a name;
  dialog eventFilter too.
- Folder sizes: explorer/foldersize.py (walk, no symlinks / other devices, 8 s / 300k entry
  cap → "+", 5 min cache, forget on F5). DirModel._request_dir_sizes after load and when
  columns change, _size_pool (2), relay dirsize → Entry.dir_size; columns.value/display use
  it. Setting explorer/folder_sizes local|all|off.
- Dialog drag-out: model.drag_actions = Copy|Link; view DragOnly; icons are _DragOutList
  (setViewMode re-enables drag, startDrag → QAbstractItemView's).
- Split view: ExplorerWindow(embedded=True) is the right side (Qt.Widget, no ribbon/cbar/
  tabrow/nav/preview/version label), inserted in self.split after content. Shortcuts:
  embedded uses WidgetWithChildrenShortcut; the main window disables its own _key_actions
  while focus is in the right side (_focus_changed) to avoid ambiguous shortcuts. nav →
  _nav_go → side used last (_other_active). to_other_side(copy|move) via run_op. Setting
  explorer/split_view remembers it; Ctrl+Shift+S, View → Show menu, ribbon View tab.
- Not verified on a real desktop: split view focus/shortcut handoff with a real mouse, quick
  look video sound, real drag out of the dialog into another app.
- Released v3.6. First release run failed: CI has no PySide6 and test_batchrename imported
  fileops (Qt). The test now falls back to batchrename.apply for the undo check. GUI test
  modules must skip without PySide6.

## 2026-12-15 — v3.5: preview pane in the Open/Save dialog

Sam (screenshot of the dialog, after 3.4 was released): why no preview pane? It had never been
added. FileChooserDialog now adds widgets.PreviewPane as the splitter's third widget
(video_modes from the DirModel), "Preview pane" checkable button in the command bar + Alt+P,
setting filechooser/preview (default on, own setting, not Explorer's explorer/preview).
filechooser/split saved with 2 sizes gets 280 appended. _selection_changed → _update_preview
(show_paths, first 50). Not wired: hover-to-play over the preview image (Explorer only).
Checked offscreen: PNG selected → picture + details; toggle hides/shows.
Released v3.5 (RPM, DEB, SHA256SUMS on the release).

## 2026-12-15 — v3.4: nav pane expands to the open folder on shares

Sam (screenshot, Open File dialog in SpazcatDrive2/@Home/Work Share/Sites/Demo): left pane
only highlighted "Spazcat Drive (cloud)". Cause: NavPane.reveal expands each level, but
since 3.2 subfolders load in run_async (_expand), so the next name wasn't there yet and
reveal stopped at the drive. Fix: when a level is still loading, reveal stores
_pending_reveal; _expand_done calls reveal again when the loaded path is on the way.
select_location and a new reveal clear it. Placeholder rows (no LOC) no longer match
names. Checked headless with a 0.2 s delayed listdirs: old code selects the drive, new
selects "Demo". Shared by Explorer and the file chooser.
Same release, Sam: pin any folder from right-click (a custom section if needed), drag to
reorder, and Enter in the dialog should open a folder, not pick it.
- Quick access already was the pin section (Explorer had Pin/Unpin in every folder menu), so
  no new section. New caracal/explorer/pins.py (load/save/add/remove/moved, QSettings
  explorer/pinned) used by ExplorerWindow and FileChooserDialog.
- Reorder: NavPane starts its own QDrag on PINNED items (mousePress/Move; only when
  on_pins_reordered is set) with mime application/x-caracal-pin and NO urls, so a pin drag
  can never move files. Drop line drawn in paintEvent (_pin_line); target = upper/lower half
  of a pinned row, or the Quick access header (→ first). Dropping folder URLs on the Quick
  access header pins them (on_pin), answered as Link/Copy, never Move.
- Dialog: nav context menu (Open, Pin/Unpin), file list/icons context menu (folder: Open,
  Pin/Unpin; empty space: pin current folder, New folder). _set_pins saves + rebuilds +
  re-reveals. eventFilter on view/icons/results: Enter with one folder selected → go().
- Tested headless: drop reorder C onto A's top half → C, A, B; URL drop on Quick access pins;
  Enter on folder in directory mode navigates. Not tested: a real mouse drag (QDrag.exec
  blocks offscreen) and the menus' look.

Not changed: the breadcrumb shows the mount folder name ("SpazcatDrive2"), not the drive's
label — offered to Sam as a follow-up.

## 2026-12-10 — v3.3: Details is the default view

Sam: default to Details unless changed per directory. Cause: viewprefs.save_view wrote the
global explorer/view whenever the view was picked outside a real folder (search results,
This PC/Home pages), so the default drifted. Now, with per-folder views on, only real
folders save a view; outside one nothing is saved. explorer/view changes only via
apply_view_to_all, or when per-folder views are off. One-time reset of explorer/view to
"details" (flag explorer/view_default_reset_3_3) in viewprefs.default_view; Explorer and the
Open/Save dialog now read the startup view through default_view. Saved per-folder views kept.

Also (same release): drag and drop was dead in List/icon views. QListView.setViewMode (and
setMovement) call setDragEnabled/viewport().setAcceptDrops(movement != Static), so with
Movement Static every set_view after the first turned both off → click-drag rubber-banded,
drops ignored. Fix in window._TypeAheadList: setViewMode override re-enables them, and
startDrag/dragMoveEvent/dropEvent go straight to QAbstractItemView (QListView's icon-mode
versions move the icons themselves / reorder rows). Checked headless by sending drag/drop
events after switching views; real-mouse drag not tested here. Open/Save dialog has no DnD
on purpose, untouched.

## 2026-12-08 — v3.2: no freeze on network drop, busy feedback, video thumbs, per-folder view

Sam: on VPN, unplugging LAN → Wi-Fi gap locked Caracal up; clicks give no feedback while
work runs; wants video previews; wants the view remembered per folder. Also asked about
one process per window (answered: doable, ~1–2 sessions, ~60–100 MB RAM per window; held
off — fix the main-thread blocking first and see if hangs still happen).

- Main-thread blocking removed: PreviewPane (widgets.py) did stat/QImageReader/open on the
  GUI thread on every selection → now one worker thread at a time (_preview_info), newest
  request queued, a read stuck >3 s marks the share unresponsive (new
  fsinfo.mark_unresponsive) and is abandoned. AddressBar._fill_children → fsinfo.listdirs
  (1 s). MainWindow periodic refresh → _refresh_in_background (systemctl/fstab/locations in
  run_async, inflight guard); explicit refresh() still synchronous; refresh(state) takes the
  gathered tuple (isinstance check: act_refresh passes a bool). MainWindow.locations holds
  user locations + states; tray menu uses them instead of calling systemctl on open.
  ExplorerWindow._drives_changed → async (inflight + rerun flag), _apply_drives does the UI;
  first fill from ctl.locations. Thumbnail failure icon → name_icon (was QFileInfo stat).
  Not changed: QFileSystemWatcher.addPath (stats inside Qt) right after a successful scan.
- Busy feedback: background.run_async(..., busy=True) counts jobs per top-level window
  (_caracal_jobs, stale after 30 s); window hook background_jobs_changed → _update_status →
  _sync_busy (Qt.BusyCursor after 200 ms while jobs / folder loading / walk search) + the
  status-bar busy bar. Polling jobs pass busy=False. Setting explorer/busy_cursor.
- Video thumbs: explorer/thumbs.py (ffmpegthumbnailer → ffmpeg fallback; freedesktop cache
  ~/.cache/thumbnails/{normal,large,x-large,xx-large}, Thumb::MTime checked; play badge).
  DirModel._video_pool (2 workers), model.video_thumbs from explorer/video_thumbs
  (all/local/off; refreshed in clear_thumbs). Preview pane shows a frame + ffprobe length /
  frame size. RPM Recommends / DEB Recommends ffmpegthumbnailer.
- Round 2 (same day, Sam): video support must be native → RPM Requires ffmpegthumbnailer,
  /usr/bin/ffprobe (ffmpeg-free or RPM Fusion ffmpeg), qt6-qtmultimedia (Fedora's
  python3-pyside6 is built with QtMultimedia); DEB Depends ffmpegthumbnailer, ffmpeg,
  python3-pyside6.qtmultimedia (trixie libqt6multimedia6 links libav* directly).
  deps.TOOLS has ffmpegthumbnailer. Settings explorer/video_local + explorer/video_remote
  (off/thumb/play; thumbs.video_modes/mode_for); the beta explorer/video_thumbs is gone.
  Hover to play: explorer/hoverplay.py (QMediaPlayer → QVideoSink → frames into a
  mouse-transparent QLabel; 700 ms delay; over the thumbnail in icon views, 320×180 box in
  Details/List; preview image too). Stop ✕: window.stop_btn / stop_loading (Esc on the
  views), DirModel.stop_loading → model.stopped "index"/"partial" shown in status; reload()
  clears it. Pressed look: explorer/pressfx.py overlay on nav/details/icons/results (and
  the file chooser), Tile.mousePressEvent, theme :pressed rules with 1 px padding shift.
  View per folder, not per window: set_view also updates other ctl.explorers on the folder.
- Per-folder view: viewprefs.view_for/save_view/apply_view_to_all ("view" key in
  explorer/folder_prefs; explorer/view = default for folders without one;
  explorer/view_per_folder default on). Explorer _show and FileChooser go() switch view on
  entering a folder (set_view(..., save=False, regroup=False)); View menus get "Use this
  view for all folders".

## 2026-12-02 — v3.1: dialog keeps the view

Sam (screenshot of the dialog in Downloads): view doesn't persist. The dialog had its own
hard-coded details view sorted by name. Now: caracal/explorer/viewprefs.py holds the
per-folder sort/group prefs (explorer/folder_prefs, Downloads default date-grouped, newest
first) used by both ExplorerWindow (_folder_pref/_save_folder_pref) and FileChooserDialog
(_apply_folder_prefs before setRootPath, _sort_changed, set_group). Dialog also reads/writes
explorer/view (View button: layout, Sort by, Group by, extensions, hidden), explorer/columns2,
explorer/show_hidden, explorer/show_ext; GroupDelegate + spanned/expanded group rows; icons
QListView sharing the selection model (selection read from selectedIndexes col 0, since
selectedRows is empty for list views); filechooser/split. Explorer windows read explorer/view
and columns2 only when opened.

## 2026-12-01 — v3.0: default file manager by default

Sam: default the file manager too, ready for the next release. fm1.apply_default(settings)
runs once per user (key explorer/fm_default_applied) from app._apply_defaults, together with
portal_setup.apply_defaults, in run_async; if it changed anything, fm1.maybe_serve(win) runs
on the UI thread so FileManager1 is answered in this session. Skipped and retried while
xdg-mime is missing. Also: filechooser.simplify_glob turns GTK case-insensitive globs
("*.[pP][nN][gG]", sent by Firefox/Chrome) into "*.png" for the label, matching and the
auto extension (Sam's screenshot of Firefox Save image). Release = run the Release workflow with publish (tag pushes are blocked
from the cloud sessions; `gh api .../dispatches` works).

## 2026-11-30 — v2.9: dialogs on by default

Sam: anyone using Caracal wants it as their explorer, so dialogs should default on.
portal_setup.apply_defaults(settings) runs once per user from app.main (background thread):
enables the portal routing (+ restart) and the "other apps" env, then sets
filechooser/defaults_applied so a later opt-out in Preferences sticks. Skipped (and retried
next start) while the portal backend files or xdg-desktop-portal are missing. Runs in the tray
app only, not in `--portal` / CLI paths.

## 2026-11-30 — v2.8: Caracal as the Open/Save dialog (file chooser portal)

Sam: "Browse" in other apps still opened Dolphin's (KDE's) dialog. Not a GitHub issue.
- caracal/portal.py: `caracal --portal`, D-Bus activated as
  org.freedesktop.impl.portal.desktop.caracal (data/portal/*.service + caracal.portal).
  Implements impl.portal.FileChooser OpenFile/SaveFile/SaveFiles at
  /org/freedesktop/portal/desktop via Gio (same pattern as fm1.py; Qt's xcb dispatcher is
  GLib-based, with a timer pump fallback). Replies when the dialog closes; exports
  impl.portal.Request.Close at the handle. Separate process from the tray app; exits after
  10 min idle, and on SIGUSR1 (package upgrade) once dialogs close. Strips
  PLASMA_INTEGRATION_USE_PORTAL / QT_QPA_PLATFORMTHEME=xdgdesktopportal / GTK_USE_PORTAL from
  its own env. X11 parent via QWindow.fromWinId + setTransientParent; Wayland parent handles
  ignored (no public Qt API for xdg-foreign).
- caracal/filechooser.py: Request (portal options → data, result() → a{sv} values) and
  FileChooserDialog: NavPane (no Trash / Add network location), AddressBar, DirModel with
  the new DirModel.entry_filter hook (type filters; dirs only for directory/SaveFiles), search
  (index if the folder is indexed, else bounded name walk), choices, New folder, Hidden items,
  overwrite confirm, auto extension from the filter, last folder per app_id in QSettings
  filechooser/last/<app_id>. Bottom panel must NOT be named #StatusBar (Explorer's
  stylesheet caps its height → buttons vanished).
- caracal/portal_setup.py: enable/disable edits the user portals.conf actually in effect
  (x-d-p reads only the first file: user dir → /etc → XDG_CONFIG_DIRS → /usr/share, and
  <desktop>-portals.conf before portals.conf); a new file is seeded from the system one and
  marked; value is "caracal;<previous or default>" so removal of Caracal falls back.
  Restarts xdg-desktop-portal.service (try-restart). "Other apps" switch writes
  environment.d + plasma-workspace/env: PLASMA_INTEGRATION_USE_PORTAL=1 on KDE (keeps KDE
  look), QT_QPA_PLATFORMTHEME=xdgdesktopportal elsewhere (only if unset), GTK_USE_PORTAL=1.
- Preferences → Explorer: two checkboxes (_save_dialogs).
- Verified here (Xvfb + dbus-run-session, scratchpad pt/): gdbus calls to the backend for
  open with filters/choices, save (ext added, last folder), cancel, directory pick, SaveFiles
  cancelled through Request.Close. Not verified: real xdg-desktop-portal routing on Plasma,
  Flatpak document-portal paths, PLASMA_INTEGRATION_USE_PORTAL in a real KDE app, Wayland
  focus/stacking. First thing to check if Sam reports problems.

## 2026-11-25 — v2.7: search results sort

Sam (screenshot): sort by size broken in search results. results_model (QStandardItemModel)
sorted by DisplayRole text. Now setSortRole(SORT_ROLE = UserRole+1) with values per column
(name "0"/"1"+lower for folders first, folder lower, mtime float, size int / -1 for dirs);
_search_batch re-sorts when a sort indicator is set. Folder view (DirModel) was already
numeric.

## 2026-11-25 — v2.6: search on Enter

Sam: setting for search-as-you-type vs Enter; default Enter. explorer/search_as_you_type
(default False): _search_text_changed starts the 250 ms timer only when on; empty text ends
the search either way; Enter (_search_enter) stops the timer and runs. Placeholder adds
"(Enter)". The separate instant-search window (index only) stays live.

## 2026-11-25 — v2.5: cloud drives, files on demand, rclone import

Spec (Sam): VFS full like Windows Files On-Demand is the #1 requirement; replaces his
~/.config/systemd/user/rclone-filerun.service (remote "filerun", vendor nextcloud,
~/SpazcatDrive, 20G/720h/write-back 5s/dir-cache 30s).
- user_mounts: kinds + "cloud" (server, product, url built by cloud.webdav_url) and "rclone"
  (imported; config section written verbatim as [loc], kept out of the spec/unit). RCLONE_KINDS
  get vfs_full/cache_gb/cache_days (defaults 20/30) → vfs_args(); cache dir
  ~/.cache/caracal/rclone/<id>/. WebDAV vendor per spec; cloud vendor from preset.
- rc: rclone_supports_unix_rc() (help text of --rc-addr mentions unix) → unix socket in
  $XDG_RUNTIME_DIR/caracal/rc-<id8>.sock + --rc-no-auth; else 127.0.0.1:<port> with
  --rc-htpasswd ({SHA} of a random password; info in <id>.rc.json, 0600). rc_call() over
  http.client; cache_stats() from vfs/stats (rclone 1.60 reports bytesUsed 0 → UI also sums
  the cache dir). free_up_space (refuses on pending uploads or Dirty vfsMeta), keep_on_device
  (reads files), wait_for_uploads (+ `caracal --wait-uploads <id>` as ExecStop, TimeoutStopSec
  150). Unit: StartLimitIntervalSec=0, socket dir/rm stale socket. save() refuses non-empty mp.
- cloud.py (stdlib): normalize_server, detect (status.php productname/product), PRESETS,
  Login Flow v2 start/poll, check_login (PROPFIND). Dialog: Detect / Sign in with browser
  (QDesktopServices + run_async polling, cancelled on close), name from domain
  (drive.spazcat.com → "Spazcat Drive", ~/SpazcatDrive), files-on-demand group.
- Import: find_rclone_mounts() parses ExecStart (%h/$HOME/~), --config, cache flags, reads
  rclone.conf (skips encrypted configs); take_over() disables --now the old unit, saves,
  restores on failure; hand_back(). Startup notice once per unit (settings rclone_seen).
- Explorer: _poll_vfs every 15 s → nav tooltips (refresh_tooltips), location menu items,
  "Always keep on this device" in the item menu inside on-demand locations, disconnect /
  exit warnings. Bookmarks include locations (bookmark default on for cloud/rclone).
- Helper sweep: fuse.rclone only detached on ENOTCONN.
- Verified with real rclone 1.60 + `rclone serve webdav` (scratchpad vfs/): tree with 0
  GETs, first read = real bytes (1 GET), second read 0 GETs/8 ms, save uploaded after
  write-back, eviction with a 1 MB cache keeps the listing and re-downloads, Explorer
  tooltip/menu/keep/disconnect warning. Not verified here: unix-socket rc (needs a newer
  rclone than the sandbox has), systemd user units, real Nextcloud/FileRun/oCIS servers.

## 2026-11-22 — v2.4: index page crash

Sam's coredump (Fedora 45, Qt 6.11.2, Python 3.15): SEGV in QTreeWidgetItem::setData from
QStyledItemDelegate::editorEvent — checkbox click → itemChanged → set_drive →
manager.changed → IndexPage.refresh() → tree.clear() deleted the item inside its own setData
(use-after-free). Also the "No" branch called refresh() synchronously. Fix: _item_changed only
reads, defers _apply_change via QTimer.singleShot(0); manager.changed → coalesced
_refresh_timer (150 ms). Reproduced here only with MALLOC_PERTURB_=165 (old: exit 139 on the
second click; new: fine). Rule: never clear/rebuild an item view from a signal about one of
its items.

## 2026-11-21 — v2.3: visible index speed

Sam: updated but couldn't see anywhere how the index helps loading vs search.
- DirModel.timing {root, index_s (time to show cached listing), share_s (live listing),
  index_root, share_failed}. Window._record_timing() on directoryLoaded (remote folders):
  status text "_timing_text" (explorer/show_load_times, default on) and
  ctl.load_stats[root id | "_unindexed"] (last 20) → _speed_summary() in the 🔍 tooltip.
- 🔍 shows "Not indexed" in uncovered remote folders; click → confirm → _start_index.
- Search: _search_summary kept (index ms vs walk time + "searched the share/disk" + hint);
  _update_status uses it while searching.

## 2026-11-21 — v2.2: encrypted index

Sam: encrypt the index so it's junk data to any observer.
- caracal/indexstore.py: modes encrypted (default) / memory / plain in
  ~/.config/caracal/index-storage. Working DB at $XDG_RUNTIME_DIR/caracal/index.sqlite
  (tmpfs, 0700); snapshot ~/.local/share/caracal/index.sqlite.enc = MAGIC + 8-byte nonce
  prefix + chunk size, then 4 MiB AES-256-GCM chunks (nonce = prefix||counter, AAD = header
  ||counter||final flag → no truncation/reorder/splice). Key: 32 random bytes, base64 in the
  Secret Service via `secret-tool` (attributes application=com.spazcat.Caracal,
  purpose=search-index-key), read back after storing. prepare() (under a flock, so the KRunner
  search service can't race it) decrypts or migrates; old plaintext is snapshotted then
  overwritten+unlinked (_wipe; CoW/SSD caveat). No keyring/crypto → memory for the session,
  never plaintext. Lost key → new key, undecryptable snapshot dropped → rebuild.
- indexdb.default_path() → indexstore.active_path() (all openers go through it).
  IndexManager: "save" job 30 s after jobs settle; save on stop(); "storage:<mode>" job
  switches between jobs and resets the UI-thread read-only connection.
- Preferences → Search → Index storage; status line on the index page.
- Tests: tests/test_indexstore.py with a fake secret-tool on PATH. E2E (scratchpad enc/):
  index → quit → new login → decrypted, cached listing works, no names in the .enc.

## 2026-11-21 — v2.1: index status + browsing from the index

Sam: needs to see if indexing is complete; an indexed remote mount loads fast but not as fast
as he'd like — is the index helping? It wasn't: the index was search-only.
- indexdb.cached_listing(conn, drive, rel) (rel "" = root, crawler's relative paths);
  IndexManager.cached_listing(path) with a UI-thread read-only connection;
  IndexManager.root_status(path). drive_stats() tolerates a schema-less new DB.
- DirModel.cache_lookup (set by the window, remote paths only): reload() on a first load
  calls _show_cached() → entries from the index (default mode/uid; atime unknown),
  from_index=True, _refreshing=True so partial batches don't replace it; _loaded() replaces
  with the live list, or on error keeps the cache and sets stale_error. Status bar texts.
- Explorer: index_btn (permanent status widget) updated ≤1/s from index.changed and on
  navigation; MainWindow.show_index_status() = IndexPage in a dialog; File menu entry;
  status line in the Fast search index submenu. widgets.ago(): "just now".
- Measured (scratchpad xp/idxspeed.py, 3,000 files, 2 ms/stat fake share): first paint
  0.25 s with all items vs 0.31 s for 118 items / 9.1 s total without.

## 2026-11-21 — v2.0: stuck mounts vs Flatpak

Sam: on the laptop no Flatpak app opens. Laptop not attached to the session (no Remote
Control folders), so no direct diagnosis. Tested here with a real dead FUSE mount (rclone
mount :memory:, then kill -9 → ENOTCONN): bwrap --bind/--ro-bind / / as root and as nobody
did NOT fail on it, so "every app fails" may come from an explicitly exposed path (app with
/mnt, home or host access, or an override on a share) or an automount hang. Hence the
in-app Flatpak start test (`flatpak run --command=true <app>`) to capture the real error.
- user_mounts.render_unit: ExecStartPre=-fusermount -uz and ExecStopPost=-fusermount -uz;
  upgrade_units() at startup rewrites older units.
- Helper: health() → ok/dead/slow (hard errors: ENOTCONN, ESTALE, EIO, host down/unreachable);
  Caracal drives need two "slow" runs (slow_since) before cleanup. sweep_dead_mounts():
  NETWORK_FS whitelist (never fuse.portal/gvfs), Caracal locations from
  /home/*/.config/systemd/user/caracal-*.service specs, or all with sweep_all (default on);
  detach_mount() aborts the FUSE connection (/sys/fs/fuse/connections/<minor>/abort) then
  umount -l -f. Record in watchdog.json["_sweep"]. New command force-unmount {paths}
  (only current network mounts; "/" refused).
- App: caracal/mountcheck.py (no Qt) + mountcheck_dialog.py; MainWindow._check_mounts every
  120 s (+15 s after start) → set_stuck_mounts → notify once per new path + Explorer
  stuck_btn. Preferences: watch_sweep_all.
- Verified for real here: mountcheck flags the dead mount; force-unmount and the watchdog
  detach it; dialog + Explorer warning render.

## 2026-11-21 — v1.9: idle automount traps vs Flatpak

Sam: the failed-mount problem shows up as other Flatpaks being unable to install/open; he'll
bring that repo into the session so the two work together. bwrap bind-mounts host paths
(e.g. /mnt for apps with host access) and touches the submounts during setup; an autofs trap
for an unreachable server hangs/ENODEVs it. Watchdog: idle trap (automount active, mount
not failed) → reachable() each run; if not, cleanup_failed() (stop trap, lock folder) and
state unreachable, so the normal retry path re-arms the trap later. Tests: _WatchdogBase
shared setup; IdleAutomountTests.

## 2026-11-21 — v1.8: watchdog for failed / dead mounts

Sam: "when a mount fails to connect the path is left behind and other software gets upset …
when it fails unmount, and then retry every 5 minute? open to ideas".
- Helper: cleanup_failed(names, mp, on_fail) stops automount trap + mount, `umount -l -f`
  if still mounted, reset-failed, then on_fail: lock (FS_IMMUTABLE_FL via FS_IOC_SETFLAGS on
  an empty unmounted folder; set_immutable() validates the path, O_NOFOLLOW), remove (rmdir if
  empty) or keep. Called on failed connect/apply, by the watchdog, and lock on disconnect.
  Remove/apply-with-new-folder unlock the old folder (apply gets old_mount_point).
- Desired state: /var/lib/caracal/desired.json (id -> connected/disconnected), set by
  connect/apply(connect)/disconnect/remove. Without an entry, enabled units count as wanted.
- `caracal-helper watchdog` (root, data/systemd/caracal-watchdog.{service,timer}, every 1 min,
  enabled in RPM %post / deb postinst, disabled on uninstall): per drive — mounted: statfs in a
  child with 10 s timeout, unhealthy → cleanup + retrying; automount trap idle → ready;
  otherwise retry when now-last_try >= retry_minutes, only if TCP 445/2049 answers.
  Writes /var/lib/caracal/watchdog.json (state, error, last_try, next_try) for the app's
  tooltip (navpane.watchdog_state()). Config /etc/caracal/watchdog.json via "set-watchdog"
  (Preferences → General; mirrored in QSettings watch_*; sent only when changed).
- SFTP/FTP/WebDAV user services already Restart=on-failure (15 s); unchanged.
- Tests: WatchdogTests mock systemctl/network; ImmutableTests really sets the flag (root).

## 2026-11-21 — v1.7: app icon choice

Sam: option to reskin the app icon to look more like a file folder, or use the imported
Windows theme pack.
- data/icons/app/folder.svg, folder-cat.svg (original designs; installed to
  /usr/share/caracal/icons/app/ — Makefile updated).
- icons.py: APP_ICON_CHOICES; settings app_icon (caracal|folder|folder-cat|theme|custom) +
  app_icon_file; icon_for_choice(); app_icon() falls back to default_app_icon(); tray keeps the
  default. apply_app_icon(): QApplication window icon + per-user overrides of both desktop
  entries in ~/.local/share/applications with Icon=<rendered 256 px PNG named by hash> and
  X-Caracal-Icon-Override=true (never touches an entry without the mark); regenerated at each
  start from the system entry; removed for "caracal". Then update-desktop-database /
  kbuildsycoca6. Wayland taskbars only use the desktop entry's Icon.
- theme: "app" slot (system-file-manager, file-manager, explorer, …); import maps
  APP_ICON_ALIASES (explorer.ico, file-explorer.*) to icons/app.<ext>.
- Explorer windows: folder icon by default (as before), the app icon when one was chosen.

## 2026-11-21 — v1.6: replace on switch, /mnt/<share> defaults

Sam: "when switching to a faster method remove the old, also default the mount path to
/mnt/%sharename%" + "its making me type a path everytime".
- DriveDialog: _mp_touched/_name_touched now mean "a mount point / name was given in the
  spec", not "server is prefilled" — prefilled templates (Browse, address bar, faster tip)
  left the mount point empty. suggest_mount_point already gives <mount_root>/<share leaf>.
- MainWindow.switch_to_faster(d, "server:/export"): DriveDialog prefilled with d's name,
  mount point and options (not extra_options: SMB-only), then helper "remove"
  (remove_folder False) → _after_helper → "apply" of the NFS spec (same unit names since the
  mount point is the same, so it must be remove-then-apply). On apply failure the error box
  says the SMB version was removed and how to restore it (_switch_fallback).
- Helper "user-folder": creates /mnt/<name> or /media/<name> (one level, safe name, lstat,
  never a mount, never a non-empty folder owned by someone else) owned by PKEXEC_UID.
  LocationDialog suggests /mnt/<name> (next free -2, -3…); window.add_network_location calls
  user-folder when the folder is missing or not writable, then saves.

## 2026-11-21 — v1.5: 7-Zip menu, light-on-dark fixes, ribbon tabs

Sam (screenshots, light Explorer on KDE dark): Preferences combo list white-on-white, ribbon
icons invisible, black checkboxes, doubled ▾; wants Home/Share/View obviously clickable;
keep Caracal's own context menu and embed 7-Zip like Windows.
- Theme.apply_app_palette(): when Explorer mode is Light/Dark, QApplication palette =
  Explorer palette (restored to the saved system palette for "Follow system";
  is_dark() falls back to Theme._system_palette, not the app palette we replaced). Popups and
  QSS-styled widgets resolve from the app palette, which is why setPalette on the window
  wasn't enough. QSS adds QComboBox QAbstractItemView, QToolTip, dialog item views.
- icon_variant(name, dark): picks the installed light/dark sibling icon theme (suffixes
  -dark/_dark/-light/_light) in apply_icon_theme(); app-wide, Caracal only.
- Ribbon tabs: objectName RibbonTab, QSS accent top border on hover/checked, hand cursor.
  #RibbonPanel QToolButton::menu-indicator hidden (text already has ▾).
- explorer/sevenzip.py: find_exe (7zz/7z/7za/p7zip libexec), pure arg builders (tested),
  Job = QProcess with -bsp1 progress parsing, LC_ALL=C.UTF-8, password written to stdin
  (twice for `a -p`), stdin closed otherwise so a needed password fails fast ("Break
  signaled") → needs_password() → QInputDialog → retry. Progress dialog appears after
  600 ms. SevenZip.fill() builds the menu; window._sevenzip_menu() honors
  explorer/sevenzip_menu (submenu|flat|off). Not shown in Trash.
- Open with now sniffs MIME by content only for local files (extension for remote).
- Packaging: Recommends (7zip or p7zip-plugins) / 7zip | p7zip-full.

## 2026-11-21 — v1.4: responsiveness on network shares

Sam: QAT buttons "static"; red/green dots for mounts; detect faster NFS vs SMB; UI slow with
complete lock-ups on network shares; wants a loading bar; switching theme/colors to Adwaita
went "not responding".
- Root cause of the freezes: GUI-thread filesystem calls on network paths — every painted
  file icon (QFileInfo.isDir + QFileIconProvider), status bar (statvfs + getsize of the
  selection on every selection change), realpath() in folder prefs/in_trash, ismount, and the
  nav pane's synchronous expand (scandir of the folder + every subfolder) which
  _restore_expanded re-ran on each nav rebuild — so a theme change with an expanded share
  froze. (Theme switching itself measured ~0.2 s.)
- caracal/fsinfo.py: mount table from /proc/self/mountinfo (2 s cache; autofs counts as
  remote, is_mounted ignores autofs traps); call(fn, path) runs on remote paths in a daemon
  thread with a timeout and marks the mount unresponsive for 30 s (DEAD_FOR) so stuck threads
  don't pile up. Don't call mount_for() while holding _lock (deadlock found in testing).
  window.py now uses fsinfo.isdir/isfile/exists/realpath/is_mounted everywhere on the GUI
  thread; go() probes with timeout 0.3 and mark_dead=False and lets the scan report errors.
- Model: icons via Theme.name_icon(name, is_dir) (mime by extension, cached); _scan emits
  partial batches every 0.25 s (shown on first load; refreshes keep the old list until done),
  stops if navigated away; watcher added only after a successful load; progress signal →
  status. Window: busy QProgressBar (#BusyBar) in the status bar, free space via run_async
  cached 15 s, selection size from listing.
- NavPane: async _expand via run_async + QPersistentModelIndex; remote subfolders aren't
  peeked into; STATUS role + PinDelegate dot (up/busy/down); tooltip states.
- fastpath.py: port 2049 check + `showmount -e`, match_export() by last path component;
  MainWindow._probe_faster() per SMB drive once per session → self.faster → nav tooltip and
  "Faster connection available: map … over NFS…" (ctl.add_drive prefilled). DriveDialog shows
  the tip with a "Use NFS instead" link (900 ms debounce).
- QAT: Ribbon.update_qat_state() from _update_status; disabled on pseudo pages (This PC,
  Quick access home), where they used to do nothing.
- Test harness: scratchpad xp/hang.py fakes a hung NFS mount (os.stat/scandir/statvfs sleep
  20 s under ~/nas) and measures the worst event-loop gap: now <= 0.3 s for every action.

## 2026-11-21 — v1.3: upgrades restart running copies

Sam: upgrading the RPM (even uninstall + reinstall) didn't change anything / no version
visible. Cause: since 1.1 explorer mode keeps a headless process alive; a new launch just
forwards to it over QLocalSocket, so the old code kept running.
- Package scripts (RPM %posttrans, debian/caracal.postinst) run
  `pkill -USR1 -x caracal|catamount` (comm of the shebang script). Pre-1.3 processes die
  (default USR1 action); 1.3+ handles it: app.py sets a flag in the signal handler, a 1 s
  QTimer calls MainWindow.restart_for_update().
- restart_for_update waits while the helper is installing an update (_updating; killing the
  app could take pkexec/dnf with it) and while FileOpRunners are active (window.active_ops()).
- restart(): save_restore_state() → ~/.cache/caracal/restart.json (windows: tabs, current,
  geometry; plus a pending request), then `caracal --restore`. The new process skips the
  single-instance forward, takes the state (ignored if > 120 s old) and _reopen()s.
- Second launches now send "<version>\n<request>"; a running copy with a different version
  restarts and carries the request over (split_message() still accepts the old format).
- File menu: About Caracal <version>. Discover shows local RPMs as "caracal-1" (it uses
  QFileInfo.baseName of the file name) with no icon; that's Discover, not the package.

## 2026-11-21 — v1.2: every Details column, sort/group/filter by any of them

Sam: "need the full suite of filters and sort by like windows has… these [Name, Date
modified, Type, Size] are the defaults I want but we need all of them".
- columns.py: COLUMNS tuple of Column(key, title, kind, width, category, meta). Indices 0-3
  unchanged (stored per-folder sort [col, order] stays valid); group_by is stored as the
  column key ("date", "type", "ext"…; old values map via index_of). value()/display()/
  sort_key()/bucket() per column; missing values sort last, "Unspecified" group last.
- metadata.py: statx birth time (ctypes; struct buffer must be >= 256 bytes — a 240-byte
  buffer corrupted memory and caused random segfaults), JPEG/TIFF EXIF, QImageReader size,
  ffprobe JSON, OOXML/ODF props, pdfinfo. read() is called from DirModel._meta_pool only
  when meta_needed() (a meta column is visible/sorted/grouped/filtered); results cached by
  (path, mtime); sort/group/filter on a meta column re-runs _rebuild 400 ms after results.
- DirModel: filters {col: set(labels)} cleared by setRootPath; filter_values(col) counts
  respect other filters; total_count(). _Relay now holds the model by weakref and checks
  shiboken6.isValid, so late worker results for a closed window are dropped.
- headers.py: FilterHeader (▾ on hover, ✓ when filtered; press in the arrow area opens the
  popup without sorting), FilterPopup (Qt.Popup checkbox list, applies live, search box
  when > 12 values), ChooseColumnsDialog ("More…").
- window.py: header state now saved as explorer/columns2 (old 4-column state only donates
  widths via _restore_old_widths); fill_columns_menu (header right-click and View → Add
  columns), _column_choices for Sort by / Group by (visible columns + More by category).
- Packaging: Suggests ffmpeg-free (Fedora) / ffmpeg (Debian) for ffprobe.

## 2026-11-21 — v1.1: theme import, tray-less explorer mode, type-ahead

- theme.import_theme(): safe extract (zip-slip check, tar filter="data", 400 MB cap) into a
  temp dir; copies freedesktop icon themes (index.theme with Directories) to
  explorer-theme/icon-themes/, KDE .colors → parse_kde_colors() → theme.json mode/colors/accent,
  fonts → fonts/, slot-named images → icons/. Theme.apply_icon_theme() adds icon-themes to
  QIcon.themeSearchPaths and setThemeName (app-wide, Caracal only) with the desktop theme as
  fallback. list_icon_themes() for the Appearance combo ("Same as the desktop" = "").
- Explorer mode hides the tray unless `tray_in_explorer_mode` (MainWindow.tray_wanted()). The
  app keeps running headless; drive window close only hides it in explorer mode; File → Exit
  Caracal = ctl.quit.
- Type-ahead: _TypeAheadTree/_TypeAheadList override keyboardSearch → window._type_ahead():
  names only (no group rows), expands collapsed groups, same-letter cycling. Qt's default
  matched group headers and got "ca" wrong.

## 2026-11-20 — v1.0: updates reachable from Explorer

Sam (in Explorer mode): "I see no update tool". The version label / Help menu lived only in
the drives window, which Explorer mode never shows. Now: MainWindow.version_html() feeds an
Explorer status-bar version label (refresh_version, called from _refresh_version_label);
File/··· menus have Check for updates… and What's new; tray always offers Check for updates…;
update dialogs parent to dialog_parent() (an Explorer window when the drives window is
hidden); download/install progress mirrored to Explorer status. Version rolled 0.9 → 1.0 per
the Major.Minor rule.

## 2026-11-20 — v0.9: QAT, customizable nav pane, index any folder

Sam's spec (screenshot of his Win10 Explorer + notes): new folder button top-left; right-click
the left pane to hide/unhide nearly anything and get mounting options; right-click a path or
mount to index it manually; search stays top-right but uses the index when present; preview
pane toggle bottom-right; left pane vertical spacing.
- Ribbon: Quick Access Toolbar in the tab strip (explorer/qat JSON list; default
  properties + new-folder; ▾ to customize).
- NavPane: SPACER rows between sections; `hidden` set (explorer/nav_hidden JSON; key "trash"
  for Trash); `entries()` lists hideable items; right-click works on empty space (loc "").
  Rows = row_height + 3. Window `_nav_menu` rebuilt: item actions, index submenu, Hide, map /
  add / browse / manage, "Show in navigation pane" checklist, "Expand to open folder".
- IndexManager: FolderRoot (id "folder-<sha1>", state from isdir) stored in index/folders;
  add_folder/remove_folder/covering/indexed_root; update_drives merges folder roots. Window
  `_index_menu(m, path)` on item/background/nav menus; `_indexed_scope` uses covering().
- Status bar: preview toggle button (sb_preview) next to the view toggles.

## 2026-11-20 — v0.8: closer to Windows 10 Explorer; package renamed to caracal

- Repo renamed by Sam to samschultzponsys/caracal; REPO constant, links, metainfo and
  packaging URLs updated (the old URL redirects, so older installs still find updates).
  This cloud session's git remote still uses the old URL (GitHub redirects pushes).

Sam: "spacing and general look are not quite 1 to 1" (reference: his Win10 dark Explorer
screenshot). Changes: theme defaults font_size 9 / row_height 20 / nav_width 180; nav icons
16 px; ribbon strip and address bar slimmer (22-24 px, square); breadcrumb starts at the
home sub-folder with its icon (AddressBar._segments/_icon_for); history ⌄ + refresh inside
the address box (AddressBar.add_trailing); search magnifier trailing; QSS chevrons and
top-center sort arrows from SVGs generated per theme into ~/.cache/caracal/ui
(Theme.glyphs); group "group" color; children indented 10 px (GroupDelegate); columns sized
from font metrics; preview empty state is a centered hint; 17 px square scrollbars; status
bar on content color. `_rebuild_nav()` re-highlights the current folder after rebuilds.
- Package rename done: spec Name caracal + Obsoletes/Provides catamount; debian
  Source/Package caracal + Conflicts/Replaces (<< 0.8) + Provides catamount. 0.7's updater
  looks for caracal-* assets first and its helper accepts the caracal name.

## 2026-11-19 — v0.7: renamed CataMount → Caracal

Sam: "rename everything", except the GitHub repo for now (REPO constant and URLs still
point at samschultzponsys/catamount; GitHub redirects after a rename).
- Python package `catamount/` → `caracal/`, helper → caracal-helper, bin → caracal (+ `catamount`
  symlink), app ID com.spazcat.Caracal (desktop files, icons, metainfo, polkit
  com.spazcat.Caracal.manage, D-Bus com.spazcat.Caracal.SearchProvider, KRunner/GNOME/file
  manager integration files), env vars CARACAL_*, QSettings ("caracal","caracal"), paths
  /etc/caracal, /usr/share/caracal, ~/.local/share/caracal, ~/.cache/caracal, pseudo locations
  `caracal:home` etc.
- **Package name transition:** 0.6's updater/helper only accept a package named "catamount",
  so 0.7 keeps `Name: catamount` (spec) / `Package: catamount` (debian). 0.7's updater and
  helper accept both names (PACKAGE_NAMES). **For 0.8: set spec Name: caracal with
  `Obsoletes: catamount < 0.8` and `Provides: catamount = %{version}`; debian Source/Package
  caracal with `Replaces: catamount (<< 0.8)`, `Breaks: catamount (<< 0.8)`,
  `Provides: catamount`; rename debian/changelog entries' package name for new entries.**
  build-rpm.sh reads Name from the spec; build-deb.sh copies *_all.deb; check-version accepts
  any package name.
- Compatibility: helper/model/user_mounts accept the old "# Managed by CataMount" /
  "# CataMount-Id:" / "# CataMount-Spec:" headers; helper reads creds from
  /etc/catamount/creds when /etc/caracal has none, and moves them on the next save; user
  locations keep their `catamount-<id>.service` unit names and old secret/rclone paths until
  re-saved.
- `caracal/migrate.py` runs at startup: copies ~/.config/catamount/catamount.conf, moves
  ~/.local/share/catamount (index, theme), rewrites autostart, re-points the xdg-mime default
  and the FileManager1 service file. Idempotent.
- Tests: 61.

## 2026-11-19 — v0.6: Explorer polish toward v1

Sam: "just want to get a good v1 of the explorer built" (tray icon parked).
- Reload no longer loses state: modelAboutToBeReset saves selected paths/current/scroll;
  _after_reset restores them when the root is unchanged; collapsed group labels kept per
  folder in `_collapsed` (expanded/collapsed signals, ignored while restoring).
- Model reports `error` (permission/missing/other) from the scan thread; overlay labels in
  both views' viewports show it, or "This folder is empty."
- eventFilter on viewports: Back/Forward mouse buttons, middle-click → background tab,
  Ctrl+wheel steps details→small→medium→large→xl. Window mousePressEvent handles
  back/forward too.
- AddressBar edit has a QCompleter over a dirs-only QFileSystemModel.
- NavPane.reveal(loc) expands to the folder (prefers expandable This PC entries over pins);
  setting explorer/nav_follow (default on).
- Header context menu hides/shows columns (saved with the header state).
- explorer/visits counts → "Frequent folders" on the Home page.
- fileops: trash_original/restore_from_trash (handles relative paths in .Trash-uid),
  extract_archive (zip with zip-slip check, tarfile filter="data", 7z/bsdtar for 7z/rar/zst),
  make_zip. Window: in_trash, restore, extract, compress.
- Not done yet: rubber-band selection in Details view; grouping in icon views; Trash
  "Original location"/"Date deleted" as real columns (tooltip for now).

## 2026-11-19 — v0.5: CataMount Explorer (preview)

Sam: Dolphin can't be made to look enough like Windows Explorer; wants an Explorer-like
file manager, a slot for his own icons and fonts, and SMB/NFS/SFTP/SCP/FTP mounting in
the left bar. Combined into CataMount with a toggle (explorer_mode). Layout target:
his Windows 10 dark Explorer screenshot (ribbon, date groups, compact rows, preview pane).

### Structure (catamount/explorer/)
- `model.py` DirModel: own QAbstractItemModel (not QFileSystemModel) so it can do groups
  (top level = groups, internalId = group+1 for children), Windows KB sizes, M/d/yyyy dates,
  natural sort with folders first, async scandir thread, QFileSystemWatcher reload, async
  thumbnails, rename via setData (hide-extension aware), drops go to FileOperation.
- `fileops.py`: FileOperation thread with progress/conflict signals, rename-fast moves on the
  same device, `.catamount-part` temp files, never deletes sources after a failed copy.
  Own freedesktop trash (`trash_item`) because QFile.moveToTrash failed in testing;
  undo for rename/mkdir/create/move/copy/trash.
- `window.py` ExplorerWindow: tabs (state per tab: history/index/loc), pseudo locations
  catamount:home/thispc/network, net:sys:<id>, net:user:<id>, device:<dev>, connect:<addr>.
  Per-folder prefs in QSettings `explorer/folder_prefs` (sort/group). FileOpRunner shows the
  progress dialog after 500 ms.
- `ribbon.py` (Win10 ribbon + GroupDelegate), `navpane.py` (Win10/Win11 trees, PinDelegate,
  configurable labels), `widgets.py` (AddressBar, TilePage/Tile, PreviewPane),
  `dialogs.py` (OperationDialog, ConflictDialog, PropertiesDialog, LocationDialog,
  OpenWithDialog; `_adopt` gives each dialog Explorer's palette), `theme.py` (ICON_SLOTS,
  theme folder, palette() + stylesheet() per light/dark), `places.py` (user dirs,
  mountinfo volumes, lsblk + udisksctl), `openwith.py` (.desktop parsing, mimeapps.list),
  `fm1.py` (xdg-mime default + org.freedesktop.FileManager1 via Gio).
- `catamount/user_mounts.py`: sftp (sshfs -f, password_stdin from a 0600 secret file) and
  ftp/ftps/webdav (rclone mount, Type=notify, obscured pass in a 0600 rclone conf) as systemd
  user units with the "# Managed by CataMount" header.
- MainWindow: drive_listeners, open_explorer, show_default, browse_and_add, add_drive(address,
  kind), edit/remove_drive_obj, apply_explorer_settings. app.py: `--explorer [path]`,
  `--explorer-service`, single-instance message `explore\t<path>`.
- Tests: 57 (Qt tests skip on the CI runner, which has no PySide6).

### Known gaps / next
- Not tried on a real KDE desktop yet; icons in screenshots are blank only because the
  container has no icon theme.
- Grouping only applies in Details view (icon views are flat).
- Sam asked whether to rename the app now that it does more: name options are pending.

## 2026-11-18 — v0.4: tray icon grey → green in every style

- Sam: "looks worse when connected than disconnected; should be greyed out until connected
  then reflect a color". The mono (white/dark) styles only faded when unlit and stayed
  white/dark when lit. Now `tray_icon` recolors the mono glyph (CompositionMode_SourceIn):
  grey when unlit, green when lit (MONO_TINTS). The color style was already grey/green.
  "ready" (automount armed) now counts as lit. Style names: "Color tile", "Simple (for dark
  panels)", "Simple (for light panels)".

## 2026-11-18 — v0.3: instant search (Everything-style)

Sam: Windows share search was always slow; wants an index for fast search, "the full
deal", with other desktops supported where possible; search is always local.

### Design
- Dolphin/Nautilus search can't be pointed at another index (Baloo and Tracker skip
  network filesystems), so CataMount keeps its own index and plugs into the places users
  search: its own window, KRunner, GNOME Shell, and file-manager right-click entries.
- `indexdb.py` (no Qt): SQLite WAL, tables drives/dirs/files, FTS5 `names` + `dirfts`
  (trigram, substring match), `contents` (unicode61). `files.ext` is indexed. Query parser
  handles words, ext:/type:/size:/modified:/folder:/drive:/content:, wildcards and paths.
  All long words go in ONE trigram MATCH (one FTS join per word took 16 s on 1M rows).
  Words under 3 chars fall back to LIKE. COUNT_CAP 20000.
- Benchmark (1M synthetic entries, this container): 0.2–176 ms per query, 341 MB DB.
- `crawler.py` (no Qt): a full scan lists everything; an incremental scan stats every
  known dir and re-lists those with a changed mtime. Skips recycle/snapshot/NAS system
  folders. Content pass: extract.py (text/code, OOXML, ODF, EPUB via zipfile, PDF via
  pdftotext; 256K chars per file, size cap from prefs); re-extracts when content_mtime !=
  mtime. Watcher = ctypes inotify, budget of half of max_user_watches, shallow dirs first.
- `index_manager.py` (Qt, in the tray app): one worker thread, job queue (scan/full/dirs/
  content/delete/clear_content), 30 s scheduler (rescan_minutes, full_hours, pause on
  battery via /sys/class/power_supply, mount_ready). Watcher events are debounced 2 s into a
  "dirs" job. Per-drive prefs live in QSettings `index/drives` (JSON); index prefs are
  per user, not in the unit spec.
- `search_window.py`: QTableView + model, 60 ms debounce, synchronous queries (fast
  enough), content searches show the snippet column second, ShowItems via FileManager1.
- `search_service.py`: GLib/Gio only (no Qt), D-Bus activated
  (`com.spazcat.CataMount.SearchProvider`), exposes org.kde.krunner1 at /krunner and
  org.gnome.Shell.SearchProvider2, exits after 5 min idle. Tested with gdbus under
  dbus-run-session (python3.12 + gi here).
- Integration files in data/search/ (dbus service, krunner dbusplugin, gnome-shell ini,
  kio servicemenu, nemo actions, nautilus/caja python extension). The .desktop got a
  "search" action for hotkeys. Thunar: no system-wide action location (uca.xml is per
  user), so not integrated.
- Single-instance message `search\t<folder>\t<query>` opens the window in the running app.

### Not verified on real hardware
- KRunner and GNOME Shell actually loading the providers, the file-manager entries, and
  inotify on real CIFS/NFS mounts. Sam to test.

## 2026-11-17 — v0.2: tray icon shows connection state

- Sam: 0.1 "worked well", but the tray icon didn't light up when a connection was made
  (before, only failures changed it).
- `tray_icon(style, state, lit)`: color style uses `data/icons/tray/tray-color-idle.svg`
  (grey tile, unlit nodes) when no drive is connected and the normal glowing icon when any
  is; white/dark styles fade to 40% opacity when unlit. Red badge for failed as before.
  "ready" (automount armed, not mounted) counts as unlit. Pref `tray_show_status`
  (default on). Prefs changes refresh the tray icon right away.
- Released 0.2 through the workflow `publish` input. This is also the first end-to-end
  auto-update test (0.1 → 0.2) for Sam.

## 2026-11-16 — v0.1 release

- Published 2026-11-17: https://github.com/samschultzponsys/catamount/releases/tag/v0.1
  (run 44152213376). The first run failed: Debian's dpkg-buildpackage needs
  `build-essential`; now installed in build-deb.sh. Checked that the release assets
  verify against SHA256SUMS.
- Next: Sam installs and tests on real hardware; then fixes go into 0.2.

- Added NFS soft mount option (`nfs.soft` → soft,timeo=150,retrans=3) and SMB `all_users`
  (file_mode/dir_mode 0777).
- Built the RPM locally with Ubuntu's rpmbuild (`--nodeps`, `_metainfodir` defined) to check
  the spec before CI: file list, Requires and Recommends look right.
- Ran the app from the extracted DEB layout (launcher, --list, GUI, icons, changelog): OK.
- Releasing: this cloud session's git proxy drops tag pushes (branch pushes work). With
  Sam's OK, the Release workflow got a `publish` input for manual runs: it creates
  `v<__version__>` on the run's commit via `gh release create --target`. Claude starts it
  through the GitHub Actions API. Tag pushes still work too.

## 2026-11-16 — Everyday features batch

Sam: as many features as possible in the first build before release.

### Done
- Helper: `connect`/`disconnect` accept `ids` (batch, per-drive `failed` map, error only if
  all fail). New `log` command (journalctl -u for the drive's units, 200 lines) for users
  outside systemd-journal/wheel.
- Space column: `disk_usage` (statvfs) runs in a thread, only for drives in state
  "connected" (statvfs on an automount point would trigger it), with an in-flight guard
  so a hung NFS server can't pile up threads.
- Change password dialog (re-applies the same spec with a new password). The failure
  dialog offers "Update password…" when the error looks like an auth failure (error(13),
  Permission denied, LOGON_FAILURE).
- Duplicate (template with `-2`… mount point), Show log (user journalctl first, then an
  admin button that calls the helper), Connect/Disconnect all (menu + tray),
  `notify()` (tray, else notify-send), "connected again" notification, summary label,
  window geometry and column state saved in QSettings.
- fstab tab: rows are selectable; "Copy as CataMount drive…" uses
  `model.fstab_to_template` (maps vers/ro/username/domain/guest/sec=krb5/seal, keeps
  unknown options as extra options, suggests a new mount point).
- `cli.py`: --list/--connect/--disconnect/--connect-all/--disconnect-all (pkexec helper,
  no Qt). Also `widgets.py` (password reveal action).
- Bugs found by smoke tests and fixed: the tray only appeared ~5 s after a normal start
  (now created right after show); LogDialog used the invalid `textCursor().End`.
- Tests: 40.

## 2026-11-16 — Browse, test, Kerberos/seal, sidebar, export/import (still v0.1, unreleased)

Sam: "push all releases per CLAUDE.md", but keep building features before cutting a build.

### Done
- `discovery.py` (no Qt): avahi-browse -ptr parsing (_smb._tcp, _nfs._tcp), smbclient -g -L
  share listing, `smbclient -c ls` connection test, showmount -e. Credentials go through a
  0600 temp auth file in XDG_RUNTIME_DIR (never argv). NT_STATUS codes become plain messages.
  All of this is optional: features grey out with a hint when the tool is missing.
- `browse.py`: BrowseDialog (servers on the left, shares on the right, sign-in row when an
  anonymous listing is denied). It uses the IP if the .local name doesn't resolve
  (no nss-mdns).
- `background.py`: run_async(fn, callback) runs work in a thread and calls back on the UI thread.
- Map dialog: Browse… (network), Choose… (local folder), "Sign in with" password/guest/Kerberos,
  "Encrypt traffic" (seal), "Show in the file manager sidebar", Test connection.
- Helper: `smb.kerberos` → `sec=krb5,cruid=<uid>[,username=]` (no creds file; strict username
  charset because it goes into the options), `smb.seal` → `seal`, top-level `bookmark` stored
  in the spec.
- `bookmarks.py`: sync() on every refresh, but only diffs against the record in QSettings
  `bookmarks`, so entries the user deletes by hand aren't re-added. GTK bookmarks file
  always; KDE xbel only if it exists (text insert/remove by href, not an XML rewrite).
- Export/import: File → Export (JSON, format "catamount-drives", no id/uid/gid/passwords).
  Import skips server+share pairs that already exist, then opens the Map dialog per drive
  ("Import drive n of N") and chains the helper calls.
- Deps: Recommends avahi-tools + samba-client (Fedora) and avahi-utils + smbclient (Debian).
- WS-Discovery (`discover_wsd`, stdlib UDP multicast probe to 239.255.255.250:3702) finds
  Windows 10/11 PCs and Samba hosts running wsdd, which don't use mDNS. It keeps only
  ProbeMatches whose Types contain "Computer" (drops printers etc.), names them by reverse
  DNS or else shows the IP, and merges them with the avahi results by address.
  Not yet verified against a real Windows PC.
- Tests: 36.

## 2026-11-16 — Auto-update (still v0.1, unreleased)

### Done
- `updater.py` (no Qt): version compare, release parsing, picking assets
  (`catamount-X.Y-1.noarch.rpm` / `catamount_X.Y_all.deb` + `SHA256SUMS`), cache in
  `~/.cache/catamount/update.json` (checked_at, etag, release, error, backoff_until),
  24 h interval, rate-limit backoff from Retry-After / X-RateLimit-Reset.
  `install_kind()` uses `rpm -q` / `dpkg-query`; None means a source checkout, which
  only gets a download link.
- `update_client.py`: async QNetworkAccessManager. Sends ETag/If-None-Match, so a 304
  doesn't use rate limit. A 404 (no releases) counts as up to date. Other failures retry
  after 1 h. Downloads go to `~/.cache/catamount/updates/` and are verified against
  SHA256SUMS; a mismatch is deleted.
- Helper `install-update {path, sha256}`: checks the name pattern, reads the user file once
  (O_NOFOLLOW, 100 MB cap), checks sha256, writes a root-owned copy in
  /var/cache/catamount/update, checks package Name/Version (rpm -qp / dpkg-deb -f) and that
  it's newer than installed, then `dnf install -y` (retries with --nogpgcheck only on a
  GPG/signature error, since release packages are unsigned) or `apt-get install -y`, then
  removes the copy.
- UI: green dot on the version label, changelog dialog puts the new notes on top with
  Install / Open download page, Help → Check for updates, tray menu entry, a one-time tray
  notification per version, and a restart offer (releases the single-instance socket
  before spawning).
- Repo is public, so there's no PAT field (CLAUDE.md asks for one only for private repos).
- Tested: unit tests (27), live API check (404 → up to date), download+verify against a
  local HTTP server (good accepted, tampered rejected), helper install path with the real
  DEB on Ubuntu 24.04 (fails cleanly on missing PySide6 deps, as expected).

### Fixed
- Tray and symbolic icon ears extended to the outer edge of the box stroke (they sat
  ~1 px inside). The app icon was already flush.

### Next
- Cut v0.1 to exercise the RPM build and the first real release; then v0.2 to test an
  end-to-end update on Fedora and Debian.

## 2026-11-16 — Tray, dependencies, icon (still v0.1, unreleased)

### Done
- **Tray** (`mainwindow.py`): QSystemTrayIcon with a menu rebuilt on `aboutToShow`
  (show/hide, per-drive open/connect/disconnect, map drive, quit). Left click toggles the
  window. Close hides to tray when a tray exists and `close_to_tray` is on; otherwise it
  quits. `--tray` starts hidden. It waits up to 15 s for a tray host at login, then
  falls back to a minimized window. The tooltip shows the connected count. The icon gets
  a red badge if any drive failed. Notifications fire on a change to failed, or when
  connected → disconnected happens outside our own action. If a tray appears later,
  refresh() picks it up.
- **Single instance** (`app.py`): QLocalServer `catamount-<uid>`. A second launch sends
  `show`/`tray` and exits.
- **Autostart** (`autostart.py`): writes `~/.config/autostart/com.spazcat.CataMount.desktop`.
- **Deps**: added `python3-pyside6.qtnetwork` and `qt6-svg-plugins` (Debian) and `qt6-qtsvg`
  (Fedora). Recommends nss-mdns. GNOME appindicator: Fedora rich Recommends
  `(… if gnome-shell)`, Debian Suggests (a plain Recommends would pull gnome-shell onto
  KDE). `deps.py` checks mount.cifs, mount.nfs, pkexec and systemctl at startup and shows
  the install command. The helper refuses `apply` with connect if the mount helper is
  missing. Preferences can turn on the GNOME AppIndicator extension (`gnome-extensions enable`).
- **Ubuntu**: only 26.04 LTS (resolute) packages PySide6; 24.04/24.10/25.04/25.10 do not.
  Supported = Debian 13+, Ubuntu 26.04+. CLAUDE.md Project Notes updated.
- **Icon**: chosen by Sam = riff "h" with ear style "4" (wide ears at the top
  corners, dark folder, glowing 3-node network, green tile). Files:
  `data/icons/hicolor/scalable/apps/com.spazcat.CataMount.svg`, `.../symbolic/...-symbolic.svg`,
  `data/icons/tray/tray-{light,dark}.svg` (installed to /usr/share/catamount/icons/tray).
  There are no PNGs (no generated files in git); scalable SVG is enough for GNOME/KDE.

### Not verified on real hardware yet
- The tray was only exercised offscreen with availability faked (menu, hide-on-close,
  badge, notifications). Needs a check on KDE and on GNOME with the extension.
- The RPM still hasn't been built (first CI run will be the test).

## 2026-11-16 — Kickoff scaffold (v0.1)

### State
- **Helper** (`helper/catamount-helper`): stdlib-only, runs via pkexec, uses a JSON
  request on stdin and replies with JSON on stdout. Commands: `apply`, `connect`,
  `disconnect`, `remove`. It validates everything and renders units itself; the GUI
  never sends raw unit text.
- **GUI** (`catamount/`): `model.py` (Qt-free: unit parsing, address parsing,
  systemctl status, fstab), `helper_client.py` (async QProcess → pkexec),
  `dialogs.py` (map/edit drive, preferences, changelog), `mainwindow.py`, `theme.py`.
- **Packaging**: `Makefile install` is shared by `packaging/catamount.spec` and `debian/`.
  Packages: `catamount-X.Y-1.noarch.rpm`, `catamount_X.Y_all.deb`. The DEB build was
  verified locally (Ubuntu container). The RPM build has not run yet (no rpmbuild here);
  the first CI run will check it.
- **CI**: one job, `release.yml`. Runs on `v*` tag or manual dispatch only, builds both
  packages in Fedora 42 / Debian trixie containers via `docker run`, then uploads to the
  GitHub Release. No artifacts are stored.
- **Tests**: `python3 -m unittest` (19 tests: escaping matches `systemd-escape`,
  validation, rendering, GUI round-trip parse, and apply/edit/move/remove against a temp dir).

### Decisions
- Maintainer contact for packaging: support@spazcat.com (confirmed).
- Unit = source of truth. `.mount` header: `# Managed by CataMount`, `# CataMount-Id: <uuid>`,
  `# CataMount-Spec: <json>`. `.automount` has the first two lines.
- When automount is on, the `.automount` is enabled (WantedBy=remote-fs.target) and the
  `.mount` has no [Install]. Otherwise the `.mount` is enabled.
- Connect / Map starts the `.mount` right away (even with automount) so bad passwords
  or an unreachable server show up immediately. On failure the helper adds the last
  journal lines to the error.
- Disconnect stops the units but leaves them enabled; they come back at boot.
  "Reconnect at startup" = enabled.
- Editing stops the drive first (the change needs a remount). If the mount point
  changed, the old units are removed. If the drive is busy, the edit fails with
  "close files".
- Safety: the helper refuses unmanaged units, fstab mount points, non-empty folders,
  system trees (/etc, /usr/*, /proc, /run, /tmp, ...), bare /home/<user>, and extra
  options that set credentials or x-systemd.*.
- The app is installed to `/usr/share/catamount/catamount` (not site-packages) to avoid
  Python build tooling in the packages.
- Theme: Qt ≥ 6.8 uses `styleHints().setColorScheme`. Older Qt falls back to Fusion
  plus a palette.

### Open / next
- **Auto-update** (second pass): check GitHub Releases at most daily (cached), download
  RPM/DEB + SHA256SUMS, verify the hash, add a helper `install-update` command
  (dnf/apt install of a verified file in a root-owned temp dir), and show a dot on the
  version label plus newer notes in the changelog dialog.
- Verify on real hosts: Fedora 42+ and Debian 13 / Ubuntu 26.04.
- Ideas: Kerberos (sec=krb5 + cruid) option; "Browse network" (SMB discovery via
  avahi/wsdd); per-drive "show in file manager sidebar" (GTK bookmarks).
