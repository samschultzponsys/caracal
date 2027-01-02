# Changelog

All notable user-facing changes to Caracal (called CataMount before 0.7).

## [12.8] - 2027-01-02

- **Find duplicate files… is now in every folder's right-click menu:** drives and network drives in
  This PC, everything in the navigation pane, several selected folders at once, and folders in
  search results. Space map is there too (for one folder at a time).
- **Fixed: some right-click entries could be missing** for a folder on a network drive that was too
  busy to answer quickly.

## [12.7] - 2027-01-02

- **Find duplicate files is new from the ground up** (Linux and Windows). Right-click a folder, or
  use the new button in the toolbar. You choose where to look, for what and how thoroughly:
  - **Exact copies** by name, name and size, a quick check of the contents, or the full contents.
  - **Lookalikes:** similar pictures (resized, compressed again, another file type), similar
    videos, the same song by its tags, and the same recording by its sound. Videos and music need
    FFmpeg.
  - **Results side by side** with previews, size, length and quality. Rules tick the extra copies
    for you (keep the best quality, newest, oldest, or the ones in a folder). Lookalikes and name
    matches are only ticked if you ask for it.
  - **Trash or permanent delete.** One file of each group always stays. Before a permanent delete,
    identical files are compared completely first. Files that changed since the check are left
    alone, and so is a file that turns out to be the same one seen through a second connection.
- **Made for network drives:** folders and files are read several at a time, and the quick check
  reads at most 320 KB of a file. If the drive drops out, the check waits for it. You choose the
  effort and memory, and whether the graphics card helps with videos.
- **Checks run in the background,** several at once if you like. Pause them, or carry on after a
  crash or restart. Nothing is kept once a check ends: no list, no history.
- **Background tasks in one place:** the status bar shows what's running with a small progress bar.
  Click it for the list: copies, moves, duplicate checks, conversions, merges and backups.
- **Clicking a folder in the address bar selects the folder you came from,** like Backspace does.
- **Fixed: moving duplicates to the Recycle Bin never worked on Windows.**

## [12.6] - 2026-12-31

- **Fixed: files couldn't be dragged onto a network drive in the left bar** (e.g. a mapped
  share like ultratemp, Windows and Linux). Dropping on a connected drive now copies (or,
  with Shift, moves) the files into it, like dropping on any folder there.

## [12.5] - 2026-12-31

- **Fixed: typing a path in the address bar stopped after Backspace or a slash** (Windows,
  e.g. on This PC). The folder suggestions that pop up as you type took the keyboard for a
  moment, and the address bar took that as you leaving it. On Windows the suggestions now
  also start from your drives.

## [12.4] - 2026-12-31

- **Share server: connect computers without a code after a restart,** if you want that. Set
  `OPEN_ON_START: "true"` in the container's compose file, and for 15 minutes after every start
  **Connect** is enough. Off by default, because anyone who knows the address could use that time
  too. It needs the updated caracal-share container.
- The container's log lists each computer that connects.
- When a code is needed, the message says where to find it.

## [12.3] - 2026-12-31

- **Connecting a second computer to your share server is easier** (Preferences → Sharing). It
  needs the updated caracal-share container:
  - **A code in the container's log:** every restart shows a new short code that works for 15
    minutes. Enter it with **Use a code…**. Computers that are connected already stay connected.
  - **Allow another computer…** on a connected one: click **Connect** on the new computer and
    **Allow** here. Both show the same number, and there's nothing to type.
  - **Copy code** still gives a code that always works.

## [12.2] - 2026-12-31

- **Share links can allow more than one download:** enter a number, or tick **No limit**. It
  works for links on your share server and for direct downloads. **My links** shows how many have
  been used. Links that exist already can be changed. Numbers above 1 need the updated
  caracal-share container.
- **Storage limit of your share server** in Preferences → Sharing → **Storage limit…**, together
  with how much is free on its disk. It was fixed at 50 GB unless you edited the container
  (and showed as 53.7 GB, because it was counted in different units).
- **Fixed: "certificate verify failed: Missing Authority Key Identifier"** on networks or
  computers where a firewall or antivirus program inspects HTTPS. Caracal now accepts the
  certificates that browsers accept; unknown and wrong ones are still refused.

## [12.1] - 2026-12-31

- **Fixed: uploads for share links could stop** when the server or its proxy refused a large
  part and hung up right away. Caracal now continues in smaller parts. This was mostly seen on
  Windows.
- **Preferences → Sharing is clearer:**
  - The Key box is gone. Encryption never needed it: it was only for connecting a second
    computer, which now has its own button.
  - If you have FileRun or Nextcloud as a cloud drive, it says you're signed in already and
    there's nothing to do.
  - "HTTP 502" now explains that your reverse proxy can't reach the container, and what to check.
- **Share link… says what is encrypted and what a password does:** links are always encrypted
  with nothing to type, a password is an optional extra, and the other person gets a normal file.
- **Searching in Preferences** shows complete groups with their buttons, no longer bold
  explanations on their own.
- Windows: includes the changes of 12.0, which came out for Linux only.

## [12.0] - 2026-12-30

- **Direct downloads: turn encryption off or on with one click,** also after the link has been
  made. The link switches between https and http and is copied again. **Encrypt the transfer**
  is on by default, and Caracal remembers your choice.

## [11.9] - 2026-12-30

- **Share links that work from anywhere, on your own server** (Linux and Windows). Run the
  new **Caracal Share** container, enter its domain in **Preferences → Sharing** and click
  **Connect**. **Share link…** then offers it for any file or folder on this computer:
  - The file is uploaded, and the link opens from anywhere, even when this computer is off.
  - By default it works for one download within a day. Then the server deletes its copy.
  - Links can have a **password** and an **expiry date**. Change either later, there or in My
    links, without changing the link. The Linux and Windows commands ask for the password.
  - Browsers start the download by themselves, or paste the Linux or Windows command.
  - Chat apps and mail scanners that open links for a preview don't use up a one-time link.
  - Transfers go over HTTPS, and the server stores files encrypted. The key is only in the link,
    so nobody can read the stored files without it.
  - **My links…** lists what's on the server, to copy or remove.
- To use the same server on a second computer: **Copy key** on the first, paste it on the
  second. Setup and the compose file: **Set up the container…** in Preferences → Sharing.

- **Direct downloads from this computer are encrypted** (HTTPS). The copied Linux and Windows
  commands check that they're talking to your computer. A browser first warns about an unknown
  certificate. For plain HTTP, untick **Encrypt the transfer**.
- **FileRun and Nextcloud web links on Windows:** sign in under Preferences → Sharing, then use
  **Share link…** on any file. Files on a drive letter mapped to that server are linked where
  they are; others are uploaded to "Shared from Caracal" first.

## [11.8] - 2026-12-30

- **Fixed: "This file already has a web link!"** FileRun keeps one link per file, and
  Caracal tried to make a second one. **Share link…** now shows the link a file already has,
  ready to copy. **Save changes** sets its password, expiry date or edit permission without
  changing the address, and **Remove link** ends it. This works for Nextcloud as well.
- **Share link… on any file or folder on this computer,** also in search results. Choose
  where to share from at the top of the window:
  - **Your FileRun or Nextcloud drive** (Linux): a copy is uploaded to its "Shared from
    Caracal" folder, then you get the web link. It works from anywhere.
  - **This computer (direct download)**, Linux and Windows: a link that downloads the file
    straight from your computer, once, then stops working. The other computer needs only a
    browser, or paste the ready-made Linux or Windows command. Folders and multiple files
    arrive as a ZIP. It works on the same network or over a VPN such as Tailscale, while
    Caracal is running. It isn't encrypted, so use it on networks you trust. You get a
    notification when the file has been downloaded.
  - To turn direct downloads off: Preferences → Features → **Share straight from this
    computer**.

## [11.7] - 2026-12-30

Windows and Linux:

- **No more pictures cut in half:** Medium, Large and Extra large icons now scale so whole
  rows fill the window, at least two rows by default. Scrolling glides row by row and always
  stops on a whole row. **Ctrl+scroll** zooms by showing one row more or fewer, and each
  folder remembers its size. Preferences → Views and previews → **Rows of icons** sets the
  fewest rows (1 to 4), or goes back to fixed sizes.
- **Search results look like the folder you searched from:** large icons with thumbnails if
  the folder shows large icons, a list if it shows a list, and so on. To always get the
  Details list, turn off Preferences → Search → **Show search results in the same view as
  the folder**. Files on online drives show their type icon, so nothing is downloaded.
- **Space works in search results:** it opens quick look and plays videos, and the arrow
  keys step through the results. Enter opens the selected result, and results can be dragged
  out as files.
- **Back and Forward return to the file you had selected,** scrolled to where you were. Up
  selects the folder you came out of. Switching tabs keeps the selection too.
- Search results start sorted by name from A to Z (they were Z to A).
- On Linux, Caracal's Open/Save dialogs do all of this as well.

## [11.6] - 2026-12-28

- **Fixed: Caracal crashed when playing a video** in quick look (Space) or on hover, on
  some Linux computers. It happened when the graphics card decoded the video but its driver
  couldn't hand the picture back. Such a frame is now skipped instead of closing Caracal.
- Linux now decodes these videos with the processor, so they play rather than stay blank.
  To use the graphics card again, tick Preferences → Views and previews → **Decode videos on
  the graphics card** and restart Caracal. Windows keeps using the graphics card.

## [11.5] - 2026-12-28

- **Convert to now removes the originals by default:** each original goes to the Trash
  once its new file has been opened and checked. If anything doesn't match, the original
  is kept. No question first, because the Trash can be undone. To change this, go to
  Preferences → Explorer → Right-click menu and tools → **After converting**: "Move to the
  Trash" (default), "Delete for good" (asks first) or "Keep the originals".
- For a single conversion, the **Convert and keep originals** submenu does the other way
  (it's **Convert and remove originals** when keeping is your default). More options…
  starts from the same setting.
- Taking only the sound from a video always keeps the video.
- The Unraid NFS fix script now has a description line, so it's labelled in User Scripts.

## [11.4] - 2026-12-28

- **NFS rule generator and Unraid:** Unraid 7.1 and later (still in 7.3.4) remove the
  spaces between entries when you save a rule for two or more computers. The share then
  isn't exported at all, and every computer gets "access denied" ("exportfs: syntax
  error: bad option list" on the server). The generator now warns about this when you
  pick more than one computer. It also gives a ready-to-paste fix for the **User
  Scripts** plugin (run "At Startup of Array") that puts the spaces back. With one
  computer per share, nothing is needed.

## [11.3] - 2026-12-27

- Quick look: volume past 100 % works again (up to 200 %). In 11.1 and 11.2 it stopped at
  100 % because of a faulty check; before that, Windows went silent instead. If a computer
  really can't go past 100 %, the volume note now says why.

## [11.2] - 2026-12-27

- Windows: volume past 100 % in quick look should work again. The louder sound is now handled on
  the main thread, where Windows lets it play. If it still can't go past 100 %, the on-screen
  note now says why.

## [11.1] - 2026-12-27

- Quick look: in a video or song, **Space now pauses and resumes**, and a **double Space
  closes**. Preferences → Views and previews → *Space in a video or song* also offers
  "Space closes" (as before) and "Space closes · double Space pauses".
- Space on a video you just closed carries on where you stopped, even if the hover preview
  started playing it again in the meantime.
- Windows: turning the volume past 100 % no longer mutes the sound. The boost now uses the
  sound card's own format; where it still can't work, Caracal goes back to 100 % and says so.

## [11.0] - 2026-12-27

- **Desktop icons like Windows (Linux):** Preferences → **Desktop & Start menu** puts
  This PC, your home folder, Downloads, Documents, Pictures, Music, Videos, Trash and
  Network on the desktop. Tick the ones you want; they open in Caracal, and unticking takes
  them away again.
- **Folders in the start menu:** the same shortcuts in the start menu, in a new
  **Folders** category. To pin one to Favorites (the first page), right-click it → **Add
  to Favorites**. KDE doesn't let apps pin Favorites themselves.
- **Right-click Caracal** in the taskbar or start menu for This PC, Home, Downloads,
  Documents and Trash.
- **Windows-style icons:** the shortcuts use Caracal's Explorer icon theme, or any icon
  pack you pick on that page. For the Windows look, install a Windows-style pack (System
  Settings → Icons → Get New…, search "Win11") and pick it. Your own pictures from
  Settings → Explorer → Icons win.
- On Windows, the page has buttons to Windows' own Desktop icon settings and Start
  folders.
- The Trash's tab and window title now say "Trash" instead of "files".

## [10.9] - 2026-12-27

- Fixed (Linux): items in the Trash that said "Permission denied" when deleted. Folders
  of yours that are read-only (for example copied from a read-only share) are made
  writable on the way and deleted. If something inside belongs to another user (usually
  the system, "root"), Caracal offers **Delete with administrator rights**; its helper
  only ever deletes items directly in your own Trash.
- Deleting refuses (with a clear message) while a drive is still mounted inside the
  folder, so a delete can never reach into a connected drive or server.

## [10.8] - 2026-12-24

- **Turning videos shows a progress bar at the bottom of the window** ("Turning clip.avi
  ▓▓▓░░ 42 % ✕") while you keep working: browse, open other folders, use other windows.
  ✕ stops it; a half-made copy is removed. With several videos it shows which one it's on
  (2 of 5).

## [10.7] - 2026-12-24

- **Rotate AVI, WMV and other older videos too** (FLV, MPG, TS, VOB, OGV…). These files
  have no rotation setting, so they can't be turned losslessly: after asking, Caracal makes
  a turned copy as MP4 (high quality H.264, audio kept) named "… (turned).mp4" next to the
  original, which stays as it is. MP4, MOV, MKV and WebM still turn in place, losslessly,
  in seconds.

## [10.6] - 2026-12-24

- **Windows: the pinned taskbar icon follows your App icon choice**, also while Caracal is
  closed. Preferences → Appearance → App icon now sets Caracal's Start menu, desktop and
  pinned taskbar shortcuts too, and there's a new choice, **"File Explorer's icon"**, so a
  pinned Caracal looks just like File Explorer. Your own images (Custom image…) work too.
  It's set again after each update. Windows can take a moment (or a sign-out) to redraw
  icons it has cached.
- **Rotate videos** (Windows and Linux): right-click videos → Video → Rotate right / left /
  180°. Lossless and quick: only the video's rotation setting changes, nothing is
  re-encoded, so even big videos turn in seconds. Works for MP4, MOV, M4V, 3GP, MKV and
  WebM. Needs ffmpeg; Caracal offers to install it (winget on Windows, your package manager
  on Linux).

## [10.5] - 2026-12-24

- **Fixed: Downloads (and other big folders) froze for several seconds on Windows** while
  program and shortcut icons came in. Each batch of icons made the file list measure every
  row of the folder again. Now only the rows on screen are redrawn. The same goes for
  OneDrive/sync badges, file details and tags arriving, and thumbnails in big picture
  folders.

## [10.4] - 2026-12-24

- **Right-click → Print** (Windows and Linux). The system's print dialog picks the printer
  and the number of copies.
  - Windows: prints with the file's own app, like File Explorer's Print (Notepad, Word, the
    Photos app, your PDF reader…), to the printer you picked when that app supports it.
    Shown for any file type that has a Print command.
  - Linux: PDFs, text files and pictures go straight to the printer through CUPS; Word,
    Excel, PowerPoint and LibreOffice documents print through LibreOffice when it's
    installed.
  - Several files at once work too. Off switch: Preferences → Features → Files and folders.

## [10.3] - 2026-12-24

- **Fixed: folders with lots of subfolders froze the window while folder sizes came in**
  (issue #1). Each size that arrived searched the whole folder list and made the view
  measure the row again; with 4,000 subfolders that was over a minute of "not responding".
  Sizes are now shown in batches a few times a second and found instantly, so the same
  folder takes a hundredth of a second. Thumbnails and program icons arriving in big
  folders are found instantly too.

## [10.2] - 2026-12-23

- **Windows: the expand arrows in the navigation pane are back** (and the sort arrows in
  column headers). The arrow pictures were never found on Windows because of how the
  folder path was written; they're also a little stronger now on dark themes.
- **Space opens the file you clicked**, even while the pointer hovers over another video
  playing a hover preview. Hovering the selected video still starts the preview from the
  hover's spot.
- **Volume changes 1 % per mouse wheel notch** in the Space-bar preview (was 5 %). Set the
  step in Preferences → Views and previews → "Volume per wheel notch". Touchpad scrolling
  adds up smoothly.

## [10.1] - 2026-12-23

Space-bar preview:
- **Choose how it opens, separately for pictures, videos and other files:** a window,
  maximized, full screen, or as it was when you last closed it (Preferences → Views and
  previews → "Pictures / Videos / Other files open as"). This replaces 10.0's "Open full
  screen" check box (if you turned that on, pictures and videos keep opening full screen).
  It also applies when Space brings the preview back from behind the Explorer.
- **Arrow keys like mpv (option):** "Arrows in a video: Like mpv" makes ← / → skip straight
  away, ↑ / ↓ skip a minute, and Page Up / Page Down go to the previous / next file, so the
  arrows never leave the video. Holding ← / → still scrubs. The default stays "One tap:
  next file · double tap: skip"; Page Up / Page Down change files in that mode too.

Build: the release workflow uses the newest GitHub actions (Node 24), which ends GitHub's
Node 20 warning.

## [10.0] - 2026-12-23

- **Space-bar preview can open full screen.** Preferences → Views and previews → "Open
  full screen". Esc, F11, F or a double-click goes back to a window; Esc again closes it.

## [9.9] - 2026-12-23

Space-bar preview:
- **Volume up to 200 %.** Scroll past 100 % while a video or song plays and it gets louder
  (very loud parts are clipped). Below 100 % it plays exactly as before. The start volume in
  Preferences stays 0–100 %.
- **Delete moves the file to the Trash** (the Recycle Bin on Windows) and shows the next
  one. **Shift+Delete deletes it permanently**, asking first. Preferences → Views and
  previews: "Delete key" (Trash / delete permanently / does nothing) and "Ask before
  Shift+Delete deletes permanently".
- **Closed a video by accident? Press Space again and it carries on where it was.** Only
  the last video's spot is kept, so it costs nothing; playing another video replaces it.
- **Space while a hover preview is playing** opens that video at the same spot.
- **The preview is a window of its own**, so the Explorer it came from and other Explorer
  windows can be brought in front of it and used while it plays. Space in the Explorer on
  another file shows that file in the preview. Ctrl+N and the Explorer's other shortcuts
  work from the preview too. (In the Open/Save dialog it stays on top, as before.)

## [9.8] - 2026-12-23

- **Space-bar preview: hold ← or → to scrub through a video or song.** It goes faster the
  longer you hold (10, then 30, then 60 seconds per second), the dot on the time bar
  follows, and the video picks up exactly where you let go.
- **Holding an arrow no longer races through files.** One press moves one file, however
  long it's held.
- **The time bar's dot stands out** on dark and light themes: it's the accent colour with
  a white ring on dark themes and a near-black ring on light ones, on a thicker track.

## [9.7] - 2026-12-23

- **Space-bar preview: double tap ← or → to skip 10 seconds** back or forward in a video or
  song; keep tapping to skip again. One tap still goes to the previous or next file (a
  moment later, to tell it from a double tap); ↑ and ↓ change files straight away. Set
  how far it skips, or turn it off, in Preferences → Views and previews → Double tap ← / →
  skips.
- **The time bar under videos jumps to where you click.** Before, a click barely moved it,
  and dragging sent a new seek for every pixel, which made the video stutter. Dragging
  now updates a few times a second and lands exactly where you let go.
- The preview shows the time and length (1:23 / 5:00) next to the file name.
- **The preview window can be maximized and goes full screen** (Windows and Linux): use
  the maximize button, or the Full screen button, F11, F, or a double-click on the
  picture or video. Esc leaves full screen first and closes the preview on a second press.

## [9.6] - 2026-12-23

- Uploads: for another sync app's files (like the Nextcloud app's `.sync_….db`), Caracal
  now checks whether a program on this computer has them open. If not, they're leftovers
  and it says they're safe to delete; if so, it names the program. Using the Nextcloud app
  on Windows (or another computer) alongside Caracal is fine and is now said so.

## [9.5] - 2026-12-23

- The **Uploads** window opens large (most of the screen) and remembers the size you
  leave it at. Click a file to see its full error and **what to do** in plain words
  (404 Not Found, 403 Forbidden, out of space, too large, sign-in expired…).
- Files that another desktop sync app keeps in the folder it syncs — the Nextcloud /
  ownCloud app's `.sync_….db` and `.nextcloudsync.log`, Syncthing, Dropbox, Seafile — are
  recognised: they mean that app is syncing the same folder as Caracal, and the window
  says how to stop it.
- New **Delete from the drive (don't upload)** button for files you don't want on the
  server, so they stop retrying.

## [9.4] - 2026-12-23

- New: **notification center**. A small 🔔 bell in Explorer's status bar (and the drive
  manager, and the tray menu) keeps every notification, so one that vanished after a
  second can still be read in full. Each one comes with a button for what it suggests:
  **Show uploads**, **Check network mounts…**, **Import rclone mounts…**, **Keep just
  one…**, **Tidy up…**, **Open backups**, **What's new / update**… No tray icon needed.
  The bell shows how many are new, red when one is a warning.
- Linux pop-ups now have buttons too (the suggested step, **Open**, **All
  notifications**), and warnings stay on screen until you close them (Preferences →
  General → "Keep warning pop-ups on screen until I close them", on by default).
- "Notify me when a drive fails or disconnects" is no longer greyed out when the tray
  icon is off: notifications work without it.

## [9.3] - 2026-12-22

- **Large and Extra large icons are full size for pictures too.** Picture thumbnails that
  aren't square (most photos) were drawn in a box as tall as the picture, so a landscape
  photo filled only two thirds of its tile; file types without a big icon (on Windows)
  were drawn at 48 px. Thumbnails now fill the tile, small icons and small pictures are
  enlarged (up to 2.5×), and thumbnails are made sharper on scaled displays (125 %, 150 %).
- **Space-bar preview: browsing pictures no longer plays the videos and music in between**
  after it passes a document or a folder. With "From a picture, the arrow keys skip videos
  and music" on, the preview remembers you're browsing pictures (or videos) until you
  arrive on the other kind yourself.
- **Space-bar preview: the arrow keys step over folders** instead of showing a big folder
  icon. Space on a folder still shows it.

## [9.2] - 2026-12-22

- New: **NFS access rule generator** (Linux), so an NFS share only lets in your own
  computers instead of everyone on the network. Right-click an NFS drive → **NFS access
  rule (lock to my computers)…** (or right-click the navigation pane → **NFS access rule
  generator…**). Tick this computer's LAN and VPN (Tailscale, WireGuard, ZeroTier…)
  addresses, add other computers, pick read/write or read-only, and copy a ready-to-paste
  Unraid rule, `/etc/exports` line, or address list for Synology/TrueNAS/QNAP. It warns
  when a rule would let in a whole network, everyone, or the internet.
- Map network drive: when a server's NFS export doesn't include this computer, or lets in
  a whole network, the tip links to the generator.

## [9.1] - 2026-12-22

- **Eject (safely remove)** on a USB drive's right-click menu (navigation pane and This PC)
  now powers off the whole stick, so it disappears from the list. Before, it only tried
  to power off the partition and the drive stayed listed. If files on the drive are still
  open, Caracal tells you instead of failing silently. Explorer windows showing the drive
  move to This PC first.
- A USB drive that's plugged in but not mounted (e.g. unmounted from the desktop's tray)
  shows greyed out: click to open it, right-click to **Eject** it, or hide such drives
  (right-click or Preferences → Explorer → "Show USB drives that aren't mounted").
- The navigation pane and This PC update by themselves within ~2 seconds when a drive is
  plugged in, removed, mounted or unmounted; a tab on a pulled-out drive moves to This PC.
- Restoring windows (after an update or at login) no longer shows "Can't find …" errors
  for tabs on USB drives that are no longer plugged in: those tabs are skipped.

## [9.0] - 2026-12-22

- "Faster connection available" (NFS) tips now check that the server lets this computer
  in. If it doesn't, the Map network drive dialog says so and shows the rule to add on the
  server (with this computer's address), instead of offering a switch that would fail.
  When it does, NFS is marked as the recommended choice.

## [8.9] - 2026-12-22

- New: right-click a network drive → **Switch to NFS (faster)…** or **Switch to SMB (user
  name and password)…** (Linux). Same name, local folder and options; the other address is
  filled in and remembered, so you can switch back and forth.

## [8.8] - 2026-12-21

- Network folders open faster the first time: Caracal now reads the details of 8 items at
  once on SMB/NFS/SFTP shares, so subfolders no longer show up long after the first few
  files (Explorer and Open/Save dialogs, Linux and Windows).
- Save dialogs: a read-only NFS share now explains that the server's export is read-only
  for this computer (NFS goes by the computer's address, not your login).

## [8.7] - 2026-12-21

- Save dialogs: when an SMB server says a share is read-only, the message now shows which
  account this computer signed in to it as (or that it's a guest), so you can match the
  account your Windows PCs use.

## [8.6] - 2026-12-21

- Save dialogs: when a folder is "Read-only", the message now says whether the drive is
  mounted read-only on this computer (and how to change that) or the server refused the
  write (check the share's permissions).

## [8.5] - 2026-12-21

- Save dialogs: the write check now tries the very file you're saving (removed again
  straight away), so shares that refuse hidden files no longer make it fail. If it still
  fails, the message shows the system's reason and offers **Save anyway**.

## [8.4] - 2026-12-21

- Opening a big folder (like Downloads) no longer stutters or freezes in Details view: the
  list was re-measuring every row each time file tags or details finished loading. In a
  3,000-file test folder the longest pause went from many seconds to under half a second.
- Save dialogs (used by Discord, browsers, …) no longer say "You don't have permission to
  save" in network-share folders you can actually write to: Caracal now tries, instead
  of trusting the folder's permission bits.
- New: Preferences → Features → **Record short stutters (troubleshooting)**, off by
  default. It logs every pause over 0.4 s with what Caracal was doing; Help → Copy support
  info includes the latest ones.

## [8.3] - 2026-12-21

- Extra large and Large icons are full size again (8.2 made them smaller to fit the name).
- A network share that is only slow to answer (a NAS waking its disks, Windows' SMB) no
  longer shows "Not responding" for 30 seconds: as soon as it answers, it's back. The
  Space-bar preview also tries a slow share again (up to 8 s) instead of giving up at once.

## [8.2] - 2026-12-21

- Windows: folder and file names show again under Large and Extra large icons (Windows 11's
  style left them out). Long names wrap onto two lines and end in "…", on Windows and Linux.

## [8.1] - 2026-12-21

- Windows: opening a folder full of programs and shortcuts (like Downloads) no longer
  freezes Caracal for up to a minute. Their own icons now load in the background; the
  plain type icon shows until then.
- The ribbon's File, Home, Share and View now look like buttons, and the page you're on is
  filled blue (or your accent colour), on Windows and Linux.
- If Caracal ever stops responding for more than 5 seconds, it now saves a freeze report
  showing where it was stuck and offers to send it (Report on GitHub… / Copy details).

## [8.0] - 2026-12-19

- The taskbar now shows just the open folder's name ("Downloads", "This PC",
  "Local Disk (Z:)") instead of adding "— Caracal", on Windows and Linux. Settings →
  Explorer → **Add “Caracal” to Explorer window titles** turns the old titles back on.
- The window and tab icons now match the open folder, like File Explorer: Downloads,
  Documents, Music, Pictures, Videos, Desktop, Home, This PC, drives and the Trash get their
  own icons from Windows or your Linux icon theme.
- New: Settings → Explorer → **Folder icons…** to use your own pictures for those folders.
  Icons your Linux icon theme is missing now show a folder instead of a blank file.
- New: Settings → Explorer → **Open to the last folder I had open** (off by default).

## [7.9] - 2026-12-18

- Opening a very big folder for the first time no longer makes Caracal stop responding: the
  list fills in at a calmer pace while it loads, and re-sorting it is several times faster.

## [7.8] - 2026-12-18

- Indexing now runs in its own lower-priority process, so building a big index no longer
  makes the window stutter or folders slow to open (Linux and Windows).
- The indexer reads several folders at once, which makes big network shares much faster to
  index. Preferences → Search: **Index in a separate process** and **Folders read at once**
  (default 8). Uses a bit more memory.
- Fixed a rare crash when a progress or reset dialog closed.

## [7.7] - 2026-12-18

### Changed
- **Livelier ribbon tabs.** File is a rounded, coloured button. Home, Share and View are bold, light up when you point at them, and the open tab is shown in the accent colour with a bar underneath. The expand/minimize arrow on the right is a proper chevron.
- **Windows: a grey accent colour no longer greys out Caracal.** When Windows' accent colour is grey (common in dark mode), Caracal uses its own blue.

## [7.6] - 2026-12-18

### Fixed
- **Windows: searching an indexed folder found nothing.** Windows paths (with their backslashes) never matched the index, so search in Explorer came back empty in any indexed folder. Results now also show normal Windows paths.
- **Windows: updates.** The version in the status bar now shows a red dot and "Update to X.Y" when there's an update, like on Linux. Caracal checks on the interval set in Preferences, and again when the computer wakes up or you come back to Caracal; before, it checked about once an hour at most. Click it to see what's new and install.

## [7.5] - 2026-12-18

### Added
- **Colour in the ribbon.** Command icons in the ribbon and toolbar get a colour for each kind of command: Copy, Cut and Paste blue, Delete red, Rename amber, New green, Pin purple, Open and Terminal indigo, the views teal. Icons that already have colour are left alone. Switch: Preferences → Features → Views and previews → "Colourful command icons".

### Fixed
- **Windows: no more console window flashing up when you click a video.** ffmpeg (used for thumbnails and previews) and Caracal's other background tools now run without a console window.

## [7.4] - 2026-12-18

### Fixed
- **The navigation pane no longer scrolls by itself.** Before, it jumped to centre the open folder, slid sideways on deep folders, and shifted when it folded the branches you'd left. Now it moves only when you scroll it or use the arrow keys. Right-click empty space in the pane → "Scroll to the open folder" brings back the old jump. In the Details view, clicking a file no longer slides the list sideways either.
- **Folders open faster while the search index is being built.** Indexing now pauses while a folder opens and its icons load, then carries on. Preferences → Search → "Pause indexing while a folder opens" (on by default).

## [7.3] - 2026-12-18

### Changed
- **Cleaner cloud file marks.** Files that are on this computer no longer get a mark. Files that are only on the server (not downloaded yet) show a faded icon, plus a small blue cloud on larger icons. Files waiting to upload get an amber arrow (a small dot in the list views). The tiny marks on every small icon are gone.

## [7.2] - 2026-12-18

### Added
- **Quick look stays on pictures (or videos).** Browsing pictures with the arrow keys in quick look (Space) now skips the videos and music in between, so nothing starts playing. Browsing from a video skips the pictures and music. Other files are still shown. Both are on by default; turn them off in Preferences → Views and previews → Quick look.

## [7.1] - 2026-12-18

### Changed
- **What's new now says what's new.** After an update it shows the release notes of every version since the one you had (up to the last 10, then a link to the full changelog), with the new feature switches below them. Before, it only listed new switches and otherwise just said "Fixes and improvements".

## [7.0] - 2026-12-18

### Added
- **Notepad has its own taskbar button.** Caracal Notepad windows are no longer grouped with Caracal's Explorer windows on the taskbar (Linux on Wayland and X11, and Windows). Pin Caracal Notepad and its windows collect there. Turn it off in Preferences → Features → Notepad → "Notepad gets its own taskbar button".

### Fixed
- **Tidy up: "Couldn't compare the folders: 'lazy_import' object is not callable".** The compare (and Tools → Check network mounts) no longer uses the part of Python that newer Python versions broke this way.

## [6.9] - 2026-12-18

### Fixed
- **Tidy up → Merge did nothing after "Comparing…".** When the compare finished, closing its progress window counted as pressing Cancel, so the result was thrown away and the "compared with" box never appeared. It now shows what would be copied and goes on to the merge.

## [6.8] - 2026-12-18

### Added
- **See what Tidy up is doing.** While it compares or merges, every Explorer window's status bar shows it, for example "⟳ Merging into Spazcat Drive · 12 GB of 150 GB (8%)", or "Waiting for uploads…" while the upload catches up. Hover for the file it's on; click to bring the progress window back.
- A notification when a merge starts and when it's done, and when a long compare finishes while you're elsewhere.

### Changed
- Closing the compare or merge progress window (✕ or Esc) now only hides it; the job keeps going. Cancel still stops it.

## [6.7] - 2026-12-18

### Fixed
- **Tidy up → Merge works on huge cloud drives.** It used to refuse when the leftover folder was bigger than the free space on this computer (Merge greyed out with "Not enough room"). Now the copy is paced: it pauses while the upload cache is short of room, shows "Waiting for uploads…", and carries on as files reach the drive, so a 150 GB merge works with a few GB free.
- The merge shows how much has been copied and which file it's on, also during one big file, and Cancel works mid-file without leaving half a file on the drive.
- Copies onto cloud drives go straight to their real name (no temporary file the server could refuse or upload twice).
- A drive folder that times out while comparing is tried again, and if it still won't list, only its files are left out (before, the whole compare failed).
- Running Merge again no longer makes another "(from old … folder)" copy of files it already kept.
- When some files fail, Caracal offers to remove the files that are already safely on the drive from the leftover folder, so only the problem files are left to look at.

## [6.6] - 2026-12-17

### Added
- **Jump back to the top.** When the navigation pane or the file list is scrolled down, a wide bar with an up arrow appears across its top; click it to go straight back up. Works in the Open/Save dialog too, and can be switched off under Preferences → Features.

## [6.5] - 2026-12-17

### Changed
- **Back up everything in one file.** Preferences → Backup and sync → **Back up to a file…** now saves one ZIP named after the computer (for example `caracal-cheetah-2026-12-17.zip`) with a tick box for each part: preferences, **appearance and theme** (including your custom icons, fonts, colours and the icon pack), feature switches, keyboard shortcuts, backup jobs, pinned folders, folder views, saved searches, tags, network drives and locations (no passwords), and the desktop look on KDE Plasma and GNOME. **Restore from a file…** brings back the parts you tick; drives and locations ask for their passwords, and the desktop look lets you choose what to apply. Settings files from older versions still restore.
- The sync file has separate tick boxes for appearance, feature switches, keyboard shortcuts and backup jobs too (they were part of "Preferences" before and stay on if Preferences was on).

## [6.4] - 2026-12-17

### Added
- **See what's new to you.** Settings you've never looked at are highlighted in Preferences (each category says how many), and commands you've never used get marked: a small dot on ribbon, toolbar and status-bar buttons (and on the Home/Share/View tab that holds them), bold menu items, and a NEW tag in the command search. Each one clears once you've had it on screen (settings) or hovered or used it (commands). The first time, everything counts as new; Preferences → **Mark all as seen** clears it all, after which only things added in later versions light up. Switch it off under Preferences → Features → "Highlight settings and commands I haven't looked at yet".

## [6.3] - 2026-12-17

### Changed
- **Renaming keeps the extension:** F2 (or a slow click) highlights only the name, not ".jpg", so what you type replaces just the name. The extension is still in the box, so you can click or press End and change it, even when extensions are hidden. Preferences → Features → "Renaming selects the name but not the extension" switches back to the old way.

## [6.2] - 2026-12-17

### Added
- **Pictures pop up larger when you hover them**, like videos play on hover: beside the pointer in Details and List, over the thumbnail in the icon views. Preferences → Views and previews → Pictures (everywhere, this computer only, or off).
- **Quick look (Space) fills the window:** pictures fill its height by default (or show whole / fill the width, in Preferences), small pictures are enlarged too.
- **Zoom in quick look:** Ctrl+scroll zooms pictures and videos around the pointer, drag to move around, double-click or Ctrl+0 to go back (Ctrl++ / Ctrl+− work too).
- **Arrow keys go round the folder:** after the last file quick look starts again at the first (and the other way), with a short ding. Both can be switched off.
- **Video speed:** − slows a video down (0.75×, 0.67×, 0.5×), + speeds it back up (up to 2×).
- **Scroll for volume** over a playing video or song, and a start volume in Preferences → Views and previews.

## [6.1] - 2026-12-17

### Fixed
- Windows: the ribbon's File tab lines up with the Home/Share/View tabs again (its Windows colouring ignored the new spacing from 6.0).

## [6.0] - 2026-12-17

### Fixed
- **The ribbon's File button lines up with Home, Share and View** again: same height, same baseline.
- **Status bar text no longer gets cut off at the bottom** (for example "⚑ Tidy up Spazcat Drive"). The bar grows a little to fit the text.
- Windows: the ribbon's File tab was white text on white, and a selected folder in the navigation pane had a row of blue bars in front of it.

### Changed (Caracal for Windows: looks and behaves like Windows)
- **Windows icons everywhere.** Files show the icons File Explorer shows for their type (Word, Excel, PDF, pictures…), folders are Windows' yellow folders, and This PC, Network, the Recycle Bin, drives and your Documents, Downloads, Pictures and other folders have their Windows icons. Programs and shortcuts on local drives show their own icons. Toolbar and menu icons come from Windows' own icon set. An icon pack picked in Preferences → Appearance still replaces them.
- **Windows type names** in the Type column and the details pane ("Text Document", "Compressed (zipped) Folder") instead of "text/plain".
- **Your Windows accent colour** is used unless you picked another one.
- **Double-clicking a file opens it in the app Windows is set to use**, including text files (they used to open in Caracal Notepad). Preferences → Features → Notepad → "Open text files in Caracal Notepad" turns that back on.
- **Open with** lists the apps Windows offers for that file type, with the default marked. **Choose another app…** opens Windows' own chooser, which now has **Always** as well as **Just once**.
- **Dragging files to other programs** works like dragging from File Explorer: mail, chat apps, browsers, Office and the desktop take them as files (not as links or text), with Windows' drag picture.
- **Caracal Notepad as a default app:** Notepad → Tools → Make Caracal Notepad the default now adds it to Windows' Open with lists and opens Settings → Default apps → Caracal, where you pick the types (Windows doesn't let apps make themselves the default). Setup also has an option for this.
- Updates no longer turn "start at sign-in" back on after you switched it off.

## [5.9] - 2026-12-17

### Fixed
- **FileRun drives re-sending the same files every 5 minutes, for real this time.** 4.9's fix didn't work. The cause is that Caracal connected FileRun the way it connects Nextcloud, and in that mode, after every upload, the file sync program (rclone) asks the server to recalculate the file's checksum, a request only Nextcloud understands. FileRun answers "501 Not Implemented", so each upload counted as failed and was sent again every 5 minutes (one "updated the file" email each time), even though the file had arrived.
  - FileRun drives now use the ownCloud way of connecting, which keeps file dates and checksums but never sends that request.
  - Existing FileRun drives are switched when Caracal starts. If a drive is stuck in this loop right now, Caracal reconnects it within a few minutes, with a notice. The waiting files upload one last time and the emails stop.
  - Any other cloud drive whose server turns down that request is switched the same way.

## [5.8] - 2026-12-17

### Fixed
- **Windows: OK in Preferences did nothing** and showed an error ("Internal C++ object (QLineEdit) already deleted"), so changes such as the theme on the Appearance page weren't saved. Settings Windows doesn't show (network drive folders, the drive manager window) were being thrown away while the window opened; they're kept now, and the Windows test build presses OK in Preferences before every release.

## [5.7] - 2026-12-17

### Changed
- **You can't miss an update now.** When a new version is out, the version number in the bottom-left corner shows a **red flashing dot** and **Update to X.Y** in red, in the drives window, every Explorer window and Notepad. Click it to see what's new and update. Preferences → General → "Flash the red dot…" keeps it steady if the flashing bothers you.
- **Caracal checks for updates much more often**: every hour instead of once a day (Preferences → General → **Check every**, 1 to 24 hours), plus a few seconds after starting, right after the computer wakes from sleep, and when you come back to Caracal after 15 minutes away. A check that fails (offline, GitHub hiccup) is retried after 15 minutes. Asking GitHub about an unchanged release doesn't count against its rate limit.

## [5.6] - 2026-12-17

### Added
- **Hover over any setting to see what it does.** Every switch in Preferences → Features, every option on the other Preferences pages, and every field in Map network drive, Add a cloud drive / SFTP / FTP / WebDAV, scheduled backups, Convert to, share links and private folders now explains itself in a tooltip.
- **Buttons that are only an icon say what they do**: the address bar's folder icon and "›" arrows, the search box's magnifier, the ✕ that clears a text box, the permission ticks in Properties, and Notepad's line-ending, encoding and language buttons.
- **Tidy up → Merge** buttons explain what each one does before you click.

### Fixed
- **Tidy up → Merge checks there's room first.** Files copied onto a cloud drive wait in its upload cache on this computer until they're uploaded. Merging a big folder (say tens of GB into a 150 GB FileRun share) could fill your disk. The merge window now shows how much space the copy needs, and won't start when there isn't enough.

## [5.5] - 2026-12-17

### Fixed
- **Tidy up → Merge seemed stuck on "Comparing…"** for big folders on a cloud drive. Caracal asked the server about every file one at a time. It now lists each folder on the drive once, several folders at a time, and the window shows "1,234 of 5,678 files compared". Nothing is changed until you confirm, so Cancel is always safe.

## [5.4] - 2026-12-17

### Added
- **Tidy up → Merge into the drive.** When Caracal finds a folder named like one of your drives that isn't the drive (for example `~/Spazcat Drive` left over from before the drive moved to `/mnt`), the ⚑ window now offers **Merge into Spazcat Drive…**. Caracal compares the folder with the drive without downloading anything and shows what it found:
  - files already on the drive (same size and date): nothing to do;
  - files that aren't on the drive: copied to the same place;
  - files that differ from the drive's copy: **both are kept**. The drive's file is never changed; the folder's version goes next to it as "name (from old Spazcat Drive folder, date)".

  **Show Details…** lists every file. **Copy and move folder to Trash** copies, checks each copy, and only then moves the folder to the Trash (so it can still be restored). If any file couldn't be copied, the folder is left where it is. **Copy only** keeps the folder. The drive has to be connected; if it isn't, the window says so.

## [5.3] - 2026-12-17

### Added
- **Convert to installs what's missing.** When a conversion needs a program you don't have, Convert to says "install … first" instead of greying it out. Click it, enter your password, and Caracal installs it (FFmpeg for music and video, ImageMagick or the JPEG XL / AVIF / HEIC / WebP tools for pictures, Poppler for PDFs, Pandoc for documents, Calibre for e-books, LibreOffice Calc/Impress for spreadsheets and presentations) with dnf or apt, then carries on with the conversion. It always picks the smallest package that can do the job. On Windows it uses winget (FFmpeg, ImageMagick, Pandoc, Calibre, LibreOffice). Switch it off in Preferences → Features → Files and folders.

## [5.2] - 2026-12-17

### Added
- **Windows: the search index is encrypted.** It's encrypted on disk the same way as on Linux. The key is protected by Windows for your account (DPAPI), so no one else can read it, even with the disk in another computer. Caracal saves the encrypted copy and wipes its working copy when it closes. Existing unencrypted indexes are moved in and the old file is wiped. Preferences → Search → Index storage also offers **Don't keep it** (rebuilt each start) and **Not encrypted**.

## [5.1] - 2026-12-17

### Changed
- **Clicking the version number** in the bottom-left corner (Explorer, the drives window or Notepad) now opens **What's new** and checks for an update right away. The top of the window says "You have the latest version", or names the new version with an **Update now** button and a link to what's in it. Before, it only opened the changelog and used the last daily check.

## [5.0] - 2026-12-17

### Added
- **More converters for documents and e-books.** Convert to now uses **WordCraft** (`wordcraft-cli`), **Pandoc**, **LibreOffice** and **Calibre** — whichever are installed — and picks the best one for each pair of formats, falling back to the next if one fails. Details says which one made each file. **More options… → Documents with** puts your favourite first. WordCraft goes first automatically when it's installed.
- **E-books:** EPUB, Kindle (AZW3 and older MOBI), FB2 and more convert to EPUB, Kindle, PDF, Word or text; Word, Markdown and other documents convert to EPUB.
- **Markdown, LaTeX, reStructuredText and Org files** can be converted (to Word, OpenDocument, HTML, EPUB…), with their pictures kept in a folder next to the new file.
- PdfCraft is used to combine and split PDFs when Poppler's tools aren't installed.

### Changed
- **Convert and remove original is stricter for documents:** besides opening the new file, Caracal now reads the words of the original and the new file and only removes the original if at most 2% are missing (spreadsheets compare cell text). WordCraft makes PDFs in strict mode, refusing rather than leaving anything out.

## [4.9] - 2026-12-17

### Fixed
- **Cloud drives re-sending the same files every 5 minutes.** After FileRun's latest update, its server answers "501 Not Implemented" when asked for a file's checksum. Every upload reached the server, then counted as failed, so the same files were sent again every 5 minutes (one "updated the file" email each time). Caracal now spots this in the drive's log, stops asking that drive for checksums, and the waiting files finish uploading right away. A notice tells you when it does this.

### Added
- **A notice when an upload keeps failing** (3 tries or more), naming the file and the reason. Before, this only showed up in the system log.
- **Uploads…** has a **Problem** column with the try count and the error, and a **Retry now** button.
- **Check each upload with a checksum**: a new setting on every cloud, WebDAV and FTP drive (on by default; Caracal turns it off by itself for servers that can't give checksums).
- Preferences → Features → Cloud drives → **Warn about uploads that keep failing** turns the new check off.
## [4.8] - 2026-12-17

### Added
- **More in Convert to** (right-click a file in Explorer):
  - **JPEG for sharing** — a 1920 px copy without location or camera details, named “photo (small).jpg”.
  - **MP4 for sharing** — a small 720p copy of a video.
  - **Same video without sound** (fast, no quality loss) and **Picture from the video** (a JPEG frame from 10% in).
  - **PDFs:** every page as a PNG or JPEG picture, **one PDF per page**, the text as a .txt file, or an editable Word file (with LibreOffice).
  - **Combine into one PDF…** — select pictures and/or PDFs; they're joined in name order, each picture on its own page (same size as the picture, A4 or Letter). The new PDF is checked to have every page. With one picture it's **Make a PDF…**.
  - **Documents, spreadsheets and presentations** (Word, Excel, PowerPoint, OpenDocument, RTF): to PDF, between Microsoft and OpenDocument formats, to plain text, and spreadsheets to CSV — uses LibreOffice if it's installed (greyed out with the package to install if not).
- **More options…** can now **make pictures smaller** (3840 to 800 px), **make videos smaller** (4K to 480p, phone videos too), **leave out location, camera and other hidden details**, and **even out the volume** of music and sound.

### Changed
- **Convert and remove original** never removes a video when you only take its sound, and isn't offered for copies like the sharing ones.

## [4.7] - 2026-12-17

### Added
- **Make two computers look the same (Linux).** Preferences → Backup and sync → **Desktop look** saves this computer's whole desktop look to one file — theme, colours, accent, icons, mouse pointer, fonts, title bar theme and buttons, start button image, wallpaper, and optionally the whole panel layout — on KDE Plasma and GNOME. Open the file on the other computer to see side by side what's different, then apply the settings you tick. Themes and pictures from your home folder travel inside the file and are installed for you; system themes show the package to install. The file also holds a readable reference sheet (LOOK.md), and **Undo last apply** puts the previous look back.

## [4.6] - 2026-12-17

### Added
- **Caracal for Windows (preview).** A separate download, `caracal-windows-X.Y-setup.exe`, on the release page (the first installer shipped with 4.8; the 4.6 Windows build was cancelled). It installs for your account only (no admin prompt) and gives Windows the same Explorer, Notepad and instant search as the Linux version:
  - The **Explorer window** with all its views, tabs, split view and compare, quick look, rename many files, tags, folder sizes, archives, the space map and keyboard shortcuts. Drives show as "Local Disk (C:)" and your Desktop, Documents and Downloads (including OneDrive-redirected ones) are under This PC.
  - **Map network drive** for SMB, WebDAV, NFS (needs Windows' "Client for NFS") and SFTP (needs SSHFS-Win). Drives you mapped in File Explorer appear too. Passwords go into Windows Credential Manager.
  - **Open folders in Caracal instead of File Explorer** (Preferences → General, or during setup; off by default). Double-clicked folders, drives and Win+E then open Caracal. Turning it off puts everything back.
  - **Caracal Notepad** and **instant search**, the system tray, start at sign-in, and updates from inside the app (the installer runs quietly and restarts Caracal).
  - Deleting moves files to the Windows **Recycle Bin**, **Open with** shows Windows' own app chooser, and **Open in Terminal** uses Windows Terminal or PowerShell.

  The README's "Caracal for Windows" section compares the two versions in detail.

### Changed
- Linux: nothing you'll notice. Explorer's path handling was reworked internally so the same code runs on both systems.

## [4.5] - 2026-12-17

### Added
- **Convert to** in Explorer's right-click menu: convert pictures, music and videos to other formats, several at once, with a progress window and Cancel.
  - **Pictures:** JPEG, PNG, WebP, AVIF, **JPEG XL**, **HEIC**, TIFF, GIF, BMP — from those plus camera RAW, PSD and SVG. Photos are turned upright and JPEGs keep their details. JPEG → JPEG XL repacks the photo **without any loss**.
  - **Music:** MP3, AAC (.m4a), Opus, Ogg Vorbis, FLAC, WAV, keeping tags and cover pictures.
  - **Video:** MP4 (H.264), MP4 (H.265), WebM (VP9), MKV (AV1), MKV with the same streams (fast, lossless), animated GIF, or just the sound.
- **Convert and remove original:** the original goes to the Trash only after the new file has been opened and checked against it — same size in pixels for pictures, same length and sound tracks for music and video, and (Thorough check, on by default) every pixel or frame decoded. If anything doesn't match, the original stays and Details says why.
- **More options…** for quality, where to save, what to do with the originals (keep, Trash, or delete for good), and keeping the originals' dates.
- Formats your system can't write are greyed out, with the package to install in the tooltip. Turn the menu off in Preferences → Features → Files and folders.

### Changed
- Picture → "Save a copy as" is replaced by Convert to (it returns if you turn Convert to off).

## [4.4] - 2026-12-17

### Added
- **LAN or VPN next to each network drive.** The navigation pane, This PC and the drive's tooltip show how its server is reached right now — e.g. "UltraTemp (\\10.8.0.5 · VPN)" away from home, "(LAN)" on the same network, "WAN" for a public address — worked out from the network interface the connection uses. An address that's already in the drive's name isn't shown twice. Switch: Preferences → Features → "Show how each drive is reached".

## [4.3] - 2026-12-16

### Added
- **Tidy up drive folders.** When a drive is left in a numbered folder like `~/SpazcatDrive2` (for example after merging a drive that was mounted twice), Caracal now points it out and offers to rename the folder to `SpazcatDrive` or move it to `/mnt`. Empty folders left behind by old mounts can be removed with one click; folders that still have files in them are only opened for you, never deleted. Look for **⚑ Tidy up** in Explorer's status bar (Preferences → Features → Network drives to turn it off).

### Fixed
- **A drive's window and tab show the drive's name** ("Spazcat Drive") instead of the folder it's mounted on ("SpazcatDrive2"), matching the address bar. The search box says "Search Spazcat Drive" too.

## [4.2] - 2026-12-16

### Added
- **Caracal Notepad**, a simple text editor that works like Windows Notepad (Find / Replace, Go to line, word wrap, font, zoom, Time/Date) and keeps each file's line endings and encoding.
- **Opens from Explorer:** press Enter or double-click a text, JSON, YAML, config or log file, or right-click → **Edit in Notepad**. It's also in your app menu, and Tools → **Make Caracal Notepad the default** makes it open text files everywhere.
- **Colours for JSON, YAML, Markdown and code**, picked from the file name or, for `.txt` files and new documents, from what's in them.
- **Mistakes underlined as you type** in JSON, YAML, XML, TOML and Python. A bar explains each one in plain words with a **Fix** button and **Fix all**; every fix can be undone. It catches, for example, a comma after the last item, comments or single quotes in JSON, a lone backslash in a Windows path, tabs or misaligned indentation in YAML, `key:value` without a space, and the same key twice.
- **Format document** re-indents JSON without changing any values; **Put JSON on one line** minifies it.
- **Tabs (optional, off by default):** View → Tabs opens files as tabs in one window instead of one window each.

All Notepad switches are in Preferences → Features → Notepad.

## [4.1] - 2026-12-16

### Added
- **Give access to… picks NFS, SMB or both.** Tick who will open the folder (Windows PCs, Macs, Linux computers, phones), or click **Look at my network** to tick what's around. Caracal recommends NFS for Linux only (fastest), SMB for Windows, Macs and phones, or both for a mix; you can override it. NFS shares are limited to the computers you name, or your local network.
- **Offline copies in the navigation pane.** A new **Offline copies** section lists every copy with when it last synced; right-click for Sync now, Move, or Stop.
- **Move an offline copy** to another folder (right-click → Move offline copy…); it keeps syncing from there.
- **Offline copies sync as soon as their drive connects**, instead of waiting for the next timed sync.
- **Ask where to put each offline copy** (Preferences → Network drives → Offline copies; off by default).
- **A size limit for offline copies** (same place; none by default). Caracal asks before a new copy would go past it.

### Changed
- **Offline copies go next to your drives.** New offline copies default to `/mnt/Offline` (Caracal asks for your password once to create it), or to `~/Offline` if new drives go in your home folder (Preferences → Network drives). A folder you chose in Preferences → Network drives still wins, and existing offline copies stay where they are.

## [4.0] - 2026-12-16

Every new feature has a switch in **Preferences → Features**, and a **What's new** page (shown once after updating, and in Help) lists what's on, what's off, and what needs setting up.

### Safer updates
- **Safe start.** If Caracal doesn't finish starting, the next start offers **safe mode**, with every optional feature off for that run only. Errors are saved to `~/.local/state/caracal/crashes`, and a report window offers **Copy details** and **Report on GitHub**.
- **Go back a version.** Updating keeps the version you had. If a new version fails to start twice, Caracal offers to go back to it; you can also use **Help → Go back to…** at any time.
- **Every release is test-started before it's published.** The build installs the new package and opens Caracal, Explorer and Preferences, so a version that can't start never reaches you.
- **Help → Copy support info** copies versions, drive types and recent errors for a bug report. It leaves out passwords, server names and addresses.

### Cloud drives
- **Sync status on files:** whether a file is on the server only, on this device, partly downloaded, or waiting to upload.
- **Uploads…** (right-click a cloud drive) lists files that haven't uploaded yet.
- **Free up space** on a single folder or file, not just the whole drive.
- **Pause uploads on metered connections** (phone hotspot, mobile data); downloads keep working. A notice tells you, and **Uploads… → Resume uploads now** sends them anyway.
- **Room check before keeping a folder offline:** Caracal checks there's space before copying a folder to this computer.
- **Private (encrypted) folders:** right-click a cloud drive → **Add a private folder…**. Files are encrypted on this computer before they upload, and your password alone gets them back.
- **Nextcloud and FileRun:**
  - **Share link…** with an optional password, expiry date and edit permission.
  - **Previous versions…**: restore a version or save a copy of it.
  - **Recycle bin on the server**: restore or permanently delete files.
  - **Server thumbnails**, so files that aren't on this device no longer download in full just to show a preview.
  - **Search the whole server**, including folders you haven't opened.

### Explorer
- **File history:** a list of every copy, move, delete and rename from all windows, kept after a restart. You can undo any change, not just the last one.
- **Drag tabs** to another window, or out of the window to open them on their own.
- **Scheduled backups** (File → Backups…, or right-click a folder → **Back up this folder…**):
  - Runs hourly, daily or weekly, making dated copies (unchanged files take no extra space) or a mirror.
  - A backup missed while the computer was off runs at the next chance.
  - Waits for a drive that isn't connected.
- **Give access to…:** share a folder over the network, for yourself (read or change) or read-only for anyone. Installs Samba when first used.
- **Picture actions:** right-click pictures → **Picture** to rotate, make a smaller copy, or save as JPEG, PNG or WebP. Photos keep their date taken, camera and location details.
- **High-contrast theme** (Preferences → Appearance, or Explorer's theme menu). Screen readers now announce the main parts of the window and every icon button.

### Network drives
- **Wake-on-LAN:** fill in "Wake this server" on a drive, and Caracal wakes the NAS and waits for it before connecting. Also in the right-click menu.
- **Connect only on chosen networks:** your own drives connect and disconnect as you move between networks; system drives ask before connecting elsewhere.
- **Low-space warnings** for this computer, connected drives and cloud quotas, at most once a day per place. Set the level on the General page.

### Fixes
- **Space closes quick look again.** On some desktops the keyboard focus stayed in Explorer, so Space reopened the same file instead of closing it. Space now works from either window, and buttons or text inside the preview no longer catch the key.
- **Quick look shows more kinds of files:** anything your system has a thumbnailer for (office documents, fonts, ebooks…), as well as pictures, text, code, Markdown, PDFs, video and audio.
- **Moving a cloud drive waits for its uploads.** "Keep one" and "Move to another folder…" gave up after 60 seconds while the drive was still uploading. They now wait until it has really stopped (up to about 3 minutes); if it still hasn't, nothing is changed and Caracal says so.

### What's on and off
- **On by default:** everything above, except what's in the next two items.
- **Off by default:** "Check every copied file arrived intact" (Copying and moving), unchanged since 3.7.
- **Does nothing until you set it up:** scheduled backups, Wake-on-LAN, network-only drives, private folders, Give access to, and the high-contrast theme.

## [3.9] - 2026-12-15

- **Fix: Caracal 3.8 wouldn't open** if you had any network drives (it stopped while recording the new drive health history). If 3.8 left you without Caracal, install 3.9 from the release page (or `sudo dnf upgrade caracal` / `sudo apt install ./caracal_3.9_all.deb`).

## [3.8] - 2026-12-15

- **One location per drive.** When the same share or cloud drive is mounted twice (for example an old rclone service mounting "SpazcatDrive" next to Caracal's "SpazcatDrive2"), the status bar says so and **Keep just one…** stops the extra mount for good and moves the one you keep to a folder you choose. If the other copy is a Nextcloud/ownCloud **sync folder**, Caracal explains how to remove it in that app instead (it never deletes synced files).
- **New network locations go under /mnt** (e.g. /mnt/SpazcatDrive) instead of your home folder (Preferences → Network drives → Put new locations in). Existing ones can move with right-click → **Move to another folder…**; bookmarks, pins and saved searches follow.
- **No more made-up free space.** Cloud drives that report a fake 1 PiB disk no longer show "1.1 PB free"; Caracal asks rclone for the **real quota** instead (Google Drive, OneDrive, Dropbox, Nextcloud…), or leaves free space out.
- **Keep a folder on this computer (offline copy).** Right-click a folder on a network drive → **Keep a copy on this computer**: a local copy you can use without the network, synced both ways whenever the drive is reachable. Edits on both sides are kept as "(conflict from this computer …)" copies, never overwritten.
- **Check copies arrived intact** (Features → Copying and moving): each copied file is read back and compared by checksum; a copy that doesn't match is removed and reported. Off by default because it takes longer.
- **Speed limit for copies** (Preferences → Copying), and **Later…** on a running copy to pause it until in an hour, tonight at 22:00 or 02:00.
- **Drive health.** Right-click a drive → **Drive health…**: drops, reconnects and how fast it answers over the last weeks, plus a **speed test** (write and read 64 MB).
- **Find duplicate files** (right-click a folder): files with the same size are compared by content, across several folders or shares at once; indexed folders are listed from the search index. Tick copies (e.g. all but the newest) and move them to the Trash.
- **Space map** (right-click a folder): a coloured map of what takes up room; click a box to go into it.
- **Command search: Ctrl+Shift+P.** Type a few letters to run any command, jump to a folder, drive, saved search or tag, or open a settings page or feature switch.
- **Tags in the navigation pane** and the Open/Save dialog: a **Tags** section lists every tag in use; click one to see everything carrying it.
- **More thumbnails:** photos from cameras (RAW: the preview inside the file), HEIC/AVIF, STL and OBJ 3D models (drawn by Caracal), plus anything your system has a thumbnailer for.
- **Richer quick look:** Markdown shown formatted, code in colour, and music plays (with a position slider; video gets one too).
- **Open ZIP and other archives like folders.** Double-click shows what's inside as a read-only copy, with a bar to **Extract all…** or **Close archive**. Right-click → Open with the default app still works. Big archives ask first (Preferences → Explorer).
- **Preferences:** search results are highlighted, and **Reset this page** puts the page you're on back to the defaults.
- **Keyboard shortcuts you choose** (Preferences → Keyboard shortcuts): change, add or turn off the keys for every Explorer command; clashes are shown in red.
- **Rename photos by when they were taken:** the Rename window (F2 on several files) has a **Photo date** tab (e.g. "2024-05-31 14.22.10"), and numbered names can use {taken} and {time}. Photos from the same second get (2), (3)…
- Every new feature has its own switch on the Features page.

## [3.7] - 2026-12-15

- **Preferences, redesigned and searchable.** Categories down the left (General, Explorer, Views and previews, Copying, Search, Network drives, System tray, Appearance, Features, Backup and sync), each a scrolling page of clearly titled sections. Type in the search box at the top and every page filters to the matching options; the list shows how many matches each category has.
- **A switch for every feature.** The new **Features** page lists everything Caracal does, old and new, in sections (navigation pane, search, files, views, copying, split view, tags, windows, mouse and keyboard, Open/Save dialog, network drives), each with an on/off switch and a short explanation. Turn anything off to get the plain behaviour back (for example Space just types, F2 on several files renames one).
- **Backup and sync your settings.** Export your preferences, pinned folders, folder views, saved searches and tag colours to a file and import them on another computer. Or point Caracal at a **sync file** on a network drive: every computer using it shares those settings (read when Caracal starts, written when you click OK and when it quits). Window positions, open windows, recent files and the index stay per computer.
- **Copies survive network drops.** If a network drive goes away in the middle of a copy, Caracal keeps what's already copied, shows "waiting for the drive", and carries on from where it stopped once the drive answers (up to 10 minutes by default; Preferences → Copying).
- **Pause and resume** copies and moves, and see them all in one **Transfers** window (with Pause all / Cancel all). Prefer a window per copy? Features → One Transfers window.
- **A better "Replace or Skip" dialog:** both files side by side with a preview, size and date, and which is newer, larger or identical. New choices: **Replace only if newer** and **Skip all conflicts**.
- **Coloured tags.** Right-click → **Tags** to tick tags on any files or folders (seven colours built in, add your own names, choose colours). Tagged items get a tint of their colour, a **Tags** column shows them as coloured dots, and `tag:red` finds them in search. Tags are stored the standard way (the `user.xdg.tags` attribute) so other file managers see them too; drives that can't hold them say so.
- **Recent files** in Quick access (Explorer and the Open/Save dialog), with Open file location, Remove from Recent files and Clear recent files.
- **Search filters:** `size:>10MB`, `date:lastweek` / `thismonth` / `7d`, `type:pictures` / `video` / `pdf`, `tag:work`, `content:` (indexed drives), and more. They work in folders that aren't indexed too. Click the **pin** in the search box to save a search; saved searches appear in Quick access.
- **PDF thumbnails:** the first page of a PDF as its icon and in the preview pane.
- **Reopen your windows:** Caracal brings back the Explorer windows you had open (tabs, split view, size) when you open it again, or after login (Preferences → General → Reopen Explorer windows).
- **Split view, round two:** tabs on the right side, **F6** switches sides, **⇄** swaps them, and **Compare the two sides** colours what differs and offers to copy the missing or newer files across.

## [3.6] - 2026-12-15

- **Split view:** two folders side by side in one window (**Ctrl+Shift+S**, View → Split view, or the ribbon's View tab). Each side has its own address bar; the navigation pane and keyboard act on the side you used last. Drag files across, or right-click → **Copy to other side** / **Move to other side**. It stays on until you turn it off.
- **Quick look:** press **Space** on a file for a large preview: the picture, the text, or the video playing with sound. Arrow keys step to the next or previous file, Enter opens it, Space or Esc closes it. Works in the Open/Save dialog too.
- **Rename many files at once:** select several files and press **F2** (or right-click → Rename). Find and replace (plain text or regular expressions), numbered names like "Trip ###" (Trip 001, Trip 002…, with {name}, {date} and {folder} available), or change case. A preview shows every new name and marks clashes in red before anything changes; **Ctrl+Z** undoes the whole rename.
- **Folder sizes** now fill in the Size column in Details, worked out in the background. A folder too big to finish in a few seconds shows the size so far with a **+**. Preferences → Explorer → **Folder sizes in Details**: on this computer (default), everywhere (slow on network drives), or off. F5 re-measures.
- **The address bar names your drives:** inside a network drive or disk the trail reads "This PC › Spazcat Drive › @Home › …" instead of the folder it's mounted on (in the Open/Save dialog it starts at the drive).
- **Pinned folders expand** in Quick access like any other folder.
- **The navigation pane stays tidy:** following you into a folder now folds the branches you've left and keeps the open folder in the middle of the pane. Right-click the pane → **Collapse folders you've left** turns it off.
- **The Name column fills the width** in Details (Explorer and the Open/Save dialog), so wide windows have no empty strip on the right. Preferences → Explorer turns it off.
- **Drag files out of the Open/Save dialog** into the app, the desktop or Explorer. They're always copied (or linked), never moved.

## [3.5] - 2026-12-15

- **Preview pane in the Open/Save dialog**, the same one Explorer has: a picture, text, or a video frame plus the file's details, on the right. It's on by default; the **Preview pane** button in the dialog's toolbar (or **Alt+P**) hides it, and the dialog remembers.

## [3.4] - 2026-12-15

- **The navigation pane follows you into network folders.** Opening a folder deep inside a network drive (in Explorer or the Open/Save dialog) left only the drive highlighted on the left, because the pane gave up while the drive's subfolders were still loading. It now waits for each level and expands all the way down to the open folder.
- **Reorder Quick access by dragging.** Drag a pinned folder up or down in the navigation pane; a line shows where it will go. You can also drop a folder from the file list (or another app) onto **Quick access** to pin it.
- **Pin folders from the Open/Save dialog.** Right-click a folder in the dialog's navigation pane or file list (or empty space, for the folder you're in) → **Pin to Quick access** / **Unpin from Quick access**. Pins are shared with Explorer.
- **Enter opens folders in the Open/Save dialog**, like Explorer, instead of choosing the highlighted folder. To choose a folder, use the Open/Select button or type in the name box and press Enter.

## [3.3] - 2026-12-10

- **Folders open in Details view** unless you've picked a different view for that folder. Before, changing the view in search results or on This PC quietly changed it for every folder without a view of its own; that no longer happens, and anything it changed is reset to Details once. View → **Use this view for all folders** still sets a different default on purpose.
- **Click and drag works in every view again.** In List and the icon views, dragging a file started a selection box instead of moving the file, and files couldn't be dropped onto a folder there (List broke too once you'd used an icon view). Dragging files out, onto folders and into other windows now works the same as in Details.

## [3.2] - 2026-12-08

- **No more freezing when the network drops** (for example while switching from cable to Wi-Fi with a share open over VPN). The preview pane, the address bar's folder menus and the regular drive-status check no longer wait on the server on the main thread. If a share stops answering, the preview pane says "The server isn't responding right now" and the window keeps working.
- **You can see that a click did something.** Buttons visibly press in (darker, and the label shifts down a pixel), and items in the navigation pane, the file list and the This PC / Home tiles darken when clicked, briefly even after a quick click. While a folder loads or something you clicked works in the background, the pointer shows a small spinner (the window still works) and the green bar runs in the status bar. The preview pane shows the file's name right away and "Loading…" until its details arrive. Preferences → Explorer → **Show a busy cursor while something is loading** turns the cursor off.
- **Stop button (✕) in the status bar** while a folder is being read from the share, a search is running or file details are loading. It stops and keeps what's already shown: for an indexed folder, the search index's copy, so you can keep browsing from the index right away. **Esc** in the file list does the same; **F5** reads the share again.
- **Video thumbnails** instead of the plain file icon in Medium, Large and Extra large icons, and a frame from the video in the preview pane, with its length and frame size. They use the thumbnail cache other file managers share, so videos you've already seen there show up instantly.
- **Hover to play:** rest the pointer on a video and it plays, muted, right over its thumbnail (in Details and List, in a small box next to the pointer; also in the preview pane). Moving away stops it.
- Preferences → Explorer → **Videos on this computer** and **Videos on network drives**, set separately: No thumbnail, Thumbnail (default), or Thumbnail and play when hovered.
- The packages now install everything this needs (ffmpegthumbnailer, ffmpeg/ffprobe and Qt Multimedia); the in-app updater pulls them in.
- **Each folder remembers its view** (icons, list or details), like Windows. The view belongs to the folder, not the window: every window and tab showing that folder uses it, and changing it in one updates the others. View → **Use this view for all folders** applies the current one everywhere. Preferences → Explorer → **Remember the view for each folder** turns it off (one view for every folder, as before).

## [3.1] - 2026-12-02

- **The Open/Save dialog keeps your view.** It now uses the same view settings as Explorer, both ways: layout (details, list, icons), each folder's sort and grouping (Downloads grouped by date, newest first, like Explorer), columns, file name extensions and hidden items. Changes you make in the dialog (click a column, or the new **View** button) are remembered for next time and show up in Explorer too. The dialog's size and pane width are remembered as well.

## [3.0] - 2026-12-01

- **Caracal is now the default file manager out of the box**: folders you open from other apps, and "Show in folder" / "Open containing folder", open in Caracal Explorer. This happens once, the first time 3.0 starts; Preferences → Explorer → **Make it the default file manager** turns it off (the previous file manager comes back) and that choice sticks.
- Open/Save dialog: file types from browsers now read "*.png" instead of "*.png (*.[pP][nN][gG])", and saving with such a type adds the extension when you leave it off.

## [2.9] - 2026-11-30

- **Caracal's Open/Save dialogs are now on by default**, for every app that can use them (including KDE/Qt and GTK 3 apps after you next log in). This happens once, the first time 2.9 starts; if you turn either switch off in Preferences → Explorer, it stays off.

## [2.8] - 2026-11-30

- **Caracal's Open/Save dialogs in other apps.** Preferences → Explorer → **Use Caracal for Open/Save dialogs in other apps** replaces the "Browse…" dialog in Flatpak apps, Firefox, Chrome/Chromium and most Electron apps (VS Code, Discord…) with Caracal's: the same navigation pane with your network drives and locations (a drive that isn't connected connects when you click it), address bar, Quick access, type filters, a search box (instant on indexed drives), New folder and Hidden items. Save dialogs add the file type's extension and ask before replacing a file. Each app reopens in the folder it last used.
- **Also for apps that draw their own dialog** (optional, after logging in again): KDE/Qt apps (Kate, Okular, Krita…) and GTK 3 apps ask for Caracal's dialog too. On KDE Plasma they keep their KDE look.
- Turning it off gives the desktop's own dialogs back. If Caracal is uninstalled, apps automatically fall back to the desktop's dialog.

## [2.7] - 2026-11-25

- Fixed sorting search results: **Size** sorted as text ("1.1 GB" before "10.4 MB"); it now sorts by bytes, **Date modified** by time, and **Name** case-insensitively with folders first. Results that arrive while a search is still running keep the chosen order. Sizes are right-aligned.

## [2.6] - 2026-11-25

- Explorer's search box now searches when you **press Enter** (the box says "(Enter)"), so slow network folders aren't searched for every letter you type. **Preferences → Explorer → Search as I type** brings back live results. Clearing the box always returns to the folder.

## [2.5] - 2026-11-25

- **Files on demand** (like Windows' Files On-Demand) for cloud drives, WebDAV and FTP: the whole folder tree is listed without downloading anything; any program that reads a file — including browser and app upload dialogs — gets the real file, downloaded on first read (no placeholder files); opened files stay cached (20 GB / 30 days by default, least recently used removed first, still listed and re-downloaded when opened); saves upload in the background. On by default for every rclone-based location (existing ones switch over the next time they connect); a per-location switch turns it off.
- **Cloud drive** in Add network location: Nextcloud, FileRun, ownCloud (classic) and OpenCloud / oCIS. **Detect** reads the server's status.php; **Sign in with browser** (Nextcloud, FileRun) creates an app password for Caracal; ownCloud/OpenCloud use an app password / app token. A display name (e.g. "Spazcat Drive") is used in Explorer, the tray and other file managers' sidebars; the folder defaults to `~/SpazcatDrive`.
- Right-click a location: **Free up space** (refused while uploads are pending) and **Always keep on this device**. The tooltip shows how much is on this device and pending uploads; **Disconnect** and **Exit** warn about uploads in progress; at logout/shutdown the mount waits up to 2 minutes for them.
- **Import rclone mounts**: finds your own `rclone mount` systemd user services and takes them over (same remote, folder and cache settings; your service is disabled, not deleted). **Hand back to the original rclone setup** undoes it. Caracal mentions mounts it finds once.
- Locations keep retrying after sleep/resume and network changes (no "start limit" give-up). A non-empty folder is refused with a clear message and never touched.
- The dead-mount watchdog never detaches an rclone drive that's just offline (it may hold pending uploads), only one whose rclone process is gone.
- The tray menu lists SFTP/FTP/WebDAV/cloud locations too.

## [2.4] - 2026-11-22

- Fixed a crash when ticking **Names** or **Contents** in the search index window (and when answering "No" to "Stop indexing this drive?"). The list was rebuilt while Qt was still updating the row that was clicked.

## [2.3] - 2026-11-21

- **See what the index is doing for you.** Network folders show how long they took in the status bar: "⚡ opened from index in 29 ms · share listing 6.5 s" for indexed ones, "Share listing 2.1 s (not indexed)" otherwise (Preferences → Explorer to turn off).
- The **🔍** button in the status bar now also appears in network folders that aren't indexed ("🔍 Not indexed" — click to index the folder), and its tooltip shows averages for the last 20 folders opened ("from the index in 15 ms on average, reading the share took 2.3 s on average").
- **Searches say where their results came from and how long they took:** "159 results in 2 ms (⚡ from the index)" vs "11 results in 41.2 s (searched the share) — index this folder for instant results". The summary no longer disappears when you select a result.

## [2.2] - 2026-11-21

- **The search index is encrypted.** It holds the names (and, if you turned it on, the contents) of every file on your indexed drives. On disk it's now only an AES-256-GCM encrypted file — random data to anyone without your login — and the key lives in your desktop keyring (KWallet / GNOME Keyring), which unlocks when you log in, so there's nothing extra to type. While you're logged in, the working copy is kept in memory (your private runtime folder, wiped at logout); Caracal saves the encrypted copy after indexing and when it quits.
- Your existing index is encrypted automatically on upgrade, and the old unencrypted file is overwritten and deleted.
- Preferences → Search → **Index storage**: *Encrypted* (default), *In memory only* (nothing on disk at all; rebuilt after each login), or *Not encrypted*. If the keyring can't be used, Caracal keeps the index in memory for that session rather than writing it unencrypted, and says so on the index status page.
- If the key is ever lost (e.g. the keyring is reset), Caracal simply rebuilds the index — it's a cache of what's on your drives, so nothing is lost.
- Needs `python3-cryptography` and `secret-tool` (Fedora: `libsecret`; Debian/Ubuntu: `libsecret-tools`), now recommended dependencies.

## [2.1] - 2026-11-21

- **Indexed network folders open instantly.** Until now the index only sped up search; browsing always listed the share live. Now a folder inside an indexed network drive or folder is shown straight from the index (a local database read), with "from the search index — checking the share for changes…" in the status bar while the live listing loads in the background and replaces it. In a test with a slow share, all 3,000 items appeared in 0.25 s instead of trickling in over 9 s. If the share doesn't answer, Explorer keeps showing the index's copy and says so.
- **See whether indexing is done:** the status bar shows **🔍 Indexing… 40,123** while any index is being built, **🔍 Index queued** while waiting, and **🔍 Indexed** in a folder that's covered (hover for file count and when it was last updated). Click it — or **File → Search index status…** — for every indexed drive and folder. The right-click *Fast search index* menu shows the same status line.
- Fixed: the index status could fail on the very first index (the database had no tables yet).

## [2.0] - 2026-11-21

- **Check network mounts** (Explorer → File, or right-click the navigation pane): lists every network mount on the computer, not only Caracal's, with its health. *Disconnected* (transport endpoint is not connected), *Stale* and *Not responding* mounts are shown in red, and **Fix stuck mounts** detaches them. A **Flatpak start test** starts any installed Flatpak app's sandbox and shows the exact error if it won't open.
- **Caracal warns you about stuck mounts:** it checks every 2 minutes; if one is stuck you get a notification and a red "⚠ stuck network mount" button in Explorer's status bar that opens the check.
- **The background watchdog now sweeps all network mounts** for dead ones, not just Caracal's drives. Hard failures (disconnected FUSE connection, stale NFS handle, I/O error) are detached right away; mounts that are only slow must fail two checks in a row first, so a busy NAS isn't cut off. Never touches the Flatpak document portal, gvfs or other non-network mounts. Preferences → General → *Also other network mounts* limits it to Caracal's.
- **SFTP / FTP / WebDAV locations clean up after themselves:** when their connection process dies, the dead mount is removed and the location reconnects, instead of leaving a "Transport endpoint is not connected" folder behind. Existing locations are updated automatically.

## [1.9] - 2026-11-21

- **Flatpak apps no longer fail to install or open because of an offline drive.** Flatpak's sandbox setup touches the folders under `/mnt`; an automount drive whose server is gone made it hang or fail with "No such device" the moment it did. The watchdog now also checks idle automount drives' servers every minute and, while one is unreachable, swaps its automount for the locked empty folder (which Flatpak handles fine). It's restored automatically when the server answers again.

## [1.8] - 2026-11-21

- **Failed drives clean up after themselves.** When an SMB/NFS drive fails to connect, Caracal now stops its automount trap (which made every program touching the path wait), unmounts anything half-mounted, and **locks the empty folder** so no program can write into it and fill your local disk thinking it's the share. Mounting on top of the locked folder works normally. Preferences → General → *If a drive can't connect* can instead remove the folder or leave it as it is.
- **Automatic retry every 5 minutes** (Preferences → General → *Retry failed drives every*; "Never" turns it off). A small background timer (`caracal-watchdog.timer`, runs as root, works even when Caracal isn't open or at boot before the network is up) retries drives that should be connected, but only once the server answers, so a down server never causes hangs. Drives you disconnected yourself are left alone.
- **Dead shares are unmounted.** If a connected share stops responding (server rebooted, network dropped, "stale file handle"), it's unmounted within about a minute and comes back through the retry, instead of freezing every program that touches it (*Unmount shares that stop responding* in Preferences).
- A red dot's tooltip says what happened and when the next retry is ("Not connected — the server doesn't answer, retrying in about 3 min").

## [1.7] - 2026-11-21

- **Choose Caracal's app icon** (Preferences → Appearance → *App icon*): the cat-eared network folder (default), a plain **Folder**, a **Folder with cat ears**, **From my theme** (the File Explorer icon from a theme pack you imported, or your icon theme's file manager icon), or a **Custom image**. It changes the taskbar, app menu and window icons. Caracal does this with per-user copies of its menu entries, so it works on KDE Wayland; choosing the default again removes them.
- Importing a theme pack now picks up its File Explorer icon (`explorer.ico`, `file-explorer.png`, …) as the "app" icon. You can also drop `app.png`/`.svg`/`.ico` into the theme folder's icons/.

## [1.6] - 2026-11-21

- **Switching to the faster connection replaces the old drive.** Right-click an SMB drive → *Faster connection available: switch to NFS…* opens the dialog with the same name, local folder and options; OK removes the SMB drive and maps the NFS export in its place, so paths and bookmarks keep working.
- **No more typing the local folder.** The Map network drive dialog always suggests `/mnt/<share name>` (it was left empty when opened from Browse, the faster-connection tip or a typed address).
- SFTP / FTP / WebDAV locations also default to `/mnt/<name>` instead of `~/Network/<name>`; Caracal creates the folder for you (owned by you) the first time.

## [1.5] - 2026-11-21

- **7-Zip in the right-click menu**, laid out like 7-Zip on Windows: *Open archive*, *Extract files…*, *Extract Here*, *Extract to "name/"*, *Test archive*, *Add to archive…* (7z, zip, tar, wim, xz/gzip/bzip2; compression level; split into volumes; password with encrypted file names; delete files after compression), *Add to "name.7z"* / *"name.zip"*, *Compress and email* (when xdg-email is available), and *CRC SHA* (CRC-32, CRC-64, SHA-1, SHA-256, all). Jobs run in the background with progress and Cancel; encrypted archives ask for the password (passwords are passed to 7-Zip privately, not on its command line). Needs the **7zip** package (Fedora: `7zip` or `p7zip-plugins`; Debian/Ubuntu: `7zip`), which is now a recommended dependency. Preferences → Explorer → *7-Zip commands* chooses a submenu (default), items directly in the menu, or off.
- **Light Explorer on a dark desktop (and the reverse) looks right everywhere:** dialogs, dropdown lists (white-on-white text in Preferences), checkboxes (drawn black), tooltips and menus now use Explorer's colors. Icons switch to the matching light/dark version of your icon theme (e.g. Breeze ↔ Breeze-Dark, Papirus ↔ Papirus-Dark), so ribbon icons no longer vanish.
- **Home / Share / View tabs look clickable:** hover highlight with an accent bar, a pointing-hand cursor, and the open tab is marked.
- Ribbon menu buttons show a single ▾ (no more doubled arrows).

## [1.4] - 2026-11-21

- **No more lock-ups on network shares.** Explorer no longer waits on a slow or unreachable SMB/NFS/SFTP server: folder listings, the left pane, file icons, the status bar, menus and theme changes all stay responsive. A share that stops answering is shown as not responding instead of freezing the window, and is retried after 30 seconds.
- **Loading bar** at the bottom left while a folder loads, with a running count ("Loading… 1,200 items so far"). Big or slow folders fill in as they load. If a server doesn't answer, the status bar says so ("Waiting for the server (nas) to respond… 12 s"). The bar also runs while picture/music/document details are being read.
- **Connection dots** on network drives in the left pane: green when connected, amber while connecting, red when not mounted (including automount drives that haven't been opened yet) or not responding. Hover for details.
- **Faster connection tip:** if an SMB drive's server also shares the same folder over NFS (common on TrueNAS, Synology, Unraid, QNAP), the drive's tooltip says so and its right-click menu offers to map it over NFS, which is usually faster on Linux. The Map network drive dialog shows the same tip while you type an SMB address.
- **Quick Access Toolbar buttons** (New folder, Properties…) now grey out where they can't work, such as on This PC, instead of silently doing nothing, and show hover/pressed feedback.
- The left pane loads subfolders in the background and shows "Loading…" / "Not responding" instead of hanging.

## [1.3] - 2026-11-21

- **Updates take effect right away.** Caracal keeps running in the background (explorer mode, search, "Show in folder"), so after installing a new RPM/DEB the old version could keep answering and nothing seemed to change. Now the package tells running copies to restart, and Caracal reopens the same Explorer windows and tabs. If you're copying or moving files, it waits until they finish. Launching a newer Caracal while an older one is running also hands over to the new one. (Upgrading *to* 1.3 closes the old background copy instead; just open Caracal again.)
- Installing an update from **File → Check for updates…** restarts automatically when it's done (no extra question).
- **File → About Caracal** shows the version; the version is also at the bottom left of every Explorer window.

## [1.2] - 2026-11-21

- **All of Explorer's Details columns.** Name, Date modified, Type and Size stay the defaults; right-click the column header (or **View → Add columns**) to add Date created, Date accessed, File extension, Filename, Folder path, Path, Attributes, Owner, Group, Permissions, Link target, picture details (Dimensions, Width, Height, Date taken, Camera maker, Camera model), music/video details (Length, Bit rate, Title, Contributing artists, Album, Genre, Year, #) and document details (Authors, Pages, Content created). **More…** opens the full list. New columns appear on the right; drag headers to reorder.
- **Sort by and Group by any column**, from the header, **View → Sort by / Group by**, or the right-click menu (columns that aren't showing are under **More**).
- **Header filters like Explorer:** hover a column header and click the ▾ to tick the values to show (dates as Today / Yesterday / Last week…, sizes as Tiny / Small / Medium…, everything else by value). Filtered columns show a ✓, the status bar shows "N of M items (filtered)", and **View → Clear filters** resets them. Filters clear when you leave the folder.
- Picture, music and document details are read in the background only while one of their columns is in use. Music/video details need ffprobe (install ffmpeg); PDF details use pdfinfo.
- **View → Size all columns to fit.**

## [1.1] - 2026-11-21

- **Import KDE / Windows themes:** Preferences → Appearance → **Import theme…** takes a downloaded theme (.zip, .tar.gz, .tar.xz…), a KDE color scheme (.colors) or a folder, and picks out icon themes, color schemes, fonts and slot-named icons. The new **Icon theme** setting picks any installed or imported icon theme for Caracal only, or "Same as the desktop" (handy if you apply a Windows theme to all of KDE).
- **No tray icon in explorer mode** (Preferences → Explorer → "Keep the tray icon in explorer mode" brings it back). Caracal keeps running in the background for indexing, drive notifications and "Show in folder"; **File → Exit Caracal** stops it. Closing the drive-management window no longer quits Caracal in explorer mode.
- **Type to jump** works like Explorer: typing the start of a name selects it (group headers are skipped and collapsed groups open), and pressing the same letter again moves to the next item starting with it. Backspace goes back a folder.

## [1.0] - 2026-11-20

- Updates are reachable from Explorer: the version number sits at the bottom left of the Explorer window (click it for what's new; a green dot means an update is ready), and **File → Check for updates…** / **File → What's new** are in the ribbon (in the ··· menu with the Windows 11 layout). The tray menu always has **Check for updates…**.
- Update progress and results show in the Explorer window instead of the hidden drives window.
- Preferences → Appearance has a **Reload theme** button to pick up icons and fonts you just dropped into the theme folder.

## [0.9] - 2026-11-20

- **New folder at the top left:** a Quick Access Toolbar (Properties and New folder by default) in front of the ribbon. Use its ▾ to add Undo, Delete, Rename, Refresh or Open in terminal.
- **Navigation pane you can tailor:** right-click any item → *Hide from navigation pane*, or right-click anywhere → *Show in navigation pane* to hide or bring back Quick access, each folder, disks, network drives, Network and Trash. Sections are spaced apart like Explorer's.
- **Mount from the left pane:** its right-click menu has *Map network drive (SMB / NFS)…*, *Add network location (SFTP, FTP, WebDAV)…*, *Browse the network…*, and Connect / Disconnect / Edit / Remove on network drives.
- **Index any folder for fast search:** right-click a folder, drive or mount (left pane, file list, or empty space in a folder) → *Index this folder for fast search*. Searches from the top-right box inside indexed folders then come from the index (milliseconds); everywhere else they search the disk as before. Re-index, include file contents, or stop indexing from the same menu.
- **Preview pane on/off** button in the bottom right, next to the view buttons.
- The status bar no longer keeps showing the last search's result count after you clear the search.

## [0.8] - 2026-11-20

Explorer looks much closer to Windows Explorer (Windows 10 layout):

- Explorer-sized text (9 pt) and rows, 16 px icons in the navigation pane, slimmer ribbon tabs and address bar.
- The address bar shows the folder trail the way Explorer does ("Downloads › …" with the folder's own icon), with the history dropdown and refresh inside the box; the search box has its magnifier on the right.
- Thin chevrons in the navigation pane, the sort arrow centered at the top of the column header, items indented under group headers, Windows-sized columns.
- The preview pane just says "Select a file to preview." when nothing is selected.
- Square, Explorer-style scrollbars and a slimmer status bar.
- The navigation pane keeps the current folder highlighted.
- Text size is adjustable in Preferences → Appearance (set it to 0 for your desktop's size).

The package is now called **caracal** and replaces the old **catamount** package automatically when you update.

## [0.7] - 2026-11-19

**CataMount is now Caracal.** Same app, new name, now that it's a full file explorer as well as a network drive tool.

- The app, menu entries, commands (`caracal`; `catamount` still works), icons and settings folders are now called Caracal.
- Your settings, search index, Explorer theme folder, start-at-login entry and default-file-manager choice move over automatically the first time you start it.
- Drives, network locations and saved passwords you set up before keep working unchanged; they switch to the new names the next time you edit them.

## [0.6] - 2026-11-19

Explorer polish toward v1:

- When a folder changes on disk (a download finishing, a file saved), the view keeps your selection, scroll position and collapsed groups instead of resetting.
- Clear messages for empty folders, folders you don't have permission to open, and folders that no longer exist.
- Mouse back/forward buttons work; middle-click a folder to open it in a new background tab; Ctrl + mouse wheel changes the icon size.
- The address bar autocompletes folder paths as you type.
- The navigation pane follows the folder you're in (expands down to it).
- Right-click the column header to show or hide Date modified, Type and Size.
- Quick access now also shows Frequent folders.
- Trash: Restore (and Restore all items); hovering an item shows where it came from and when it was deleted.
- Right-click → Extract all… for ZIP, TAR (gz/bz2/xz) and, with p7zip installed, 7z/RAR; Compress to ZIP file.

## [0.5] - 2026-11-19

**CataMount Explorer (preview)**: a Windows Explorer-style file manager. Turn it on in Preferences → Explorer → "Use CataMount as my file explorer".

- Windows 10 layout (File / Home / Share / View ribbon) or Windows 11 layout (command bar), compact rows, optional tabs.
- Details view grouped like Explorer ("Today", "Yesterday", "Earlier this week"… or by type, name, size), Windows-style sizes (1,234 KB) and dates; each folder remembers its sort and grouping (Downloads defaults to newest first, grouped by date).
- Navigation pane with Quick access (pinned folders), This PC (your folders, disks, USB drives, and network drives shown as "name (\\server)"), Network and Trash. The names are configurable (e.g. call Trash "Recycle Bin").
- Breadcrumb address bar, back/forward/recent/up, instant search box (uses the search index on indexed drives), preview pane, thumbnails, Open with, Properties, New folder/file and templates, copy/cut/paste with other file managers, drag and drop, Trash with undo (Ctrl+Z), and Explorer's keyboard shortcuts.
- Copying and moving show progress and ask Replace / Skip / Keep both on conflicts.
- Light or dark just for Explorer (View → Theme), independent of the desktop.
- Your own skin: drop icons, fonts and colors into the theme folder (Preferences → Appearance → Open theme folder).
- Can be made the default file manager, so folders and "Show in folder" open in it.

**New network location types**: SFTP/SCP (via sshfs) and FTP, FTPS and WebDAV (via rclone), mounted per user without an admin password, from Explorer's "Add network location".

## [0.4] - 2026-11-18

- Tray icon fix: it's now grey until a drive is connected and turns green when one is, in every tray icon style (the simple styles used to stay white/dark and only fade). Drives that connect on first access count as connected while they're ready. A red dot still means a drive failed.

## [0.3] - 2026-11-18

Instant search for network drives, like Everything on Windows.

- New **Search index** tab: choose which drives to index (file names, and optionally the text inside documents, PDFs, e-books and text files). The index lives on this computer; searching never touches the network, and results still show while a drive is offline.
- New **search window** (toolbar, tray menu, Ctrl+F, or the "Search network drives" launcher action you can bind to a hotkey): results as you type, sortable columns, open the file or its folder, copy paths.
- Everything-style filters: `ext:pdf`, `type:pic`, `size:>100mb`, `modified:week`, `folder:projects`, `drive:nas`, `content:"exact phrase"`, wildcards like `*.iso` or `report?.docx`, and paths like `projects/2026`.
- Results in KRunner / the Plasma launcher (KDE) and in GNOME's Activities search.
- "Search here (CataMount, instant)" in the right-click menu of Dolphin, Files (Nautilus), Nemo and Caja.
- The index stays current: only changed folders are re-read every 15 minutes, a full refresh runs daily, and changes you make from this computer show up within seconds. Indexing pauses on battery (optional).
- `catamount --search QUERY` prints matching paths for scripts.
- Preferences are now split into General, System tray and Search tabs.

## [0.2] - 2026-11-17

- The tray icon now shows whether you're connected: it's grey when no drive is connected and lights up green (glowing network) as soon as one is. A red dot still means a drive failed. You can turn this off in Preferences → System tray.

## [0.1] - 2026-11-16

First release.

- Map SMB (Windows/Samba) and NFS shares to a local folder, like Windows' "Map network drive".
- Paste addresses in any common form: `\\server\share`, `smb://server/share`, `server:/export`, `nfs://server/export`.
- Drives are persistent systemd mounts: reconnect at startup, or connect on first access (automount) with optional idle disconnect.
- SMB passwords are stored in root-only credential files, never in the unit files.
- Browse the network for SMB and NFS servers (including Windows PCs) and their shares, and test a connection before saving.
- SMB sign-in with a password, as a guest, or with a Kerberos ticket; optional SMB 3 encryption.
- Optional file manager sidebar entry for each drive (Files, Nemo, Thunar, Caja, Dolphin).
- Export drives to a file and import them on another computer (passwords are never exported).
- Free space column for connected drives, and a connected/failed summary in the status bar.
- Connect all / Disconnect all (one password prompt), from the Drive menu, the tray, or the command line.
- Duplicate a drive, change a saved SMB password (offered when a connect fails on a bad password), and view a drive's log.
- Copy an /etc/fstab network mount into a CataMount drive.
- Optional NFS soft mounts (apps don't freeze if the server goes away) and an SMB option to let every user on the computer write to the drive.
- Notifications when a drive fails, drops or reconnects, also on desktops without a tray.
- Show-password button in password fields; the window remembers its size and column widths.
- Command line control: `--list`, `--connect`, `--disconnect`, `--connect-all`, `--disconnect-all`.
- Connect, disconnect, edit, remove and open drives from the main window; status refreshes automatically.
- Read-only view of existing network mounts in `/etc/fstab` (CataMount never edits it).
- System tray: close to tray, tray menu to connect/disconnect/open drives, notifications when a drive fails or drops, optional start at login in the tray, and a choice of color, white or dark tray icon.
- Only one copy runs at a time; opening it again brings the window forward.
- Warns at startup if a needed system tool (cifs-utils, nfs-utils, pkexec) is missing and shows how to install it.
- New app icon: a cat-eared network folder.
- Automatic updates from GitHub Releases (checked at most once a day). A green dot on the version number means an update is ready; the changelog window shows its notes and installs it after checking its SHA-256 checksum.
- Light, dark and follow-system themes.
- RPM (Fedora) and DEB (Debian 13+, Ubuntu 26.04+) packages. All dependencies are installed automatically.
