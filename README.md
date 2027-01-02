# Caracal

*(formerly CataMount)*

A Windows Explorer-style file manager and network drive tool for Linux: map SMB, NFS,
SFTP, FTP and WebDAV locations like **Map network drive** on Windows, browse them in an
Explorer-style window, search them instantly, and edit config files in a Notepad that
colours JSON and YAML and points out (and fixes) mistakes.

There is also **[Caracal for Windows](#caracal-for-windows-preview)** (preview): the same
Explorer, Notepad and instant search as a Windows app, with its own installer. It maps
drives the Windows way and can open folders in place of File Explorer.

On Linux, Caracal creates persistent kernel mounts as systemd `.mount` / `.automount`
units. It never edits `/etc/fstab`, and it shows existing fstab network mounts
read-only.

- **Browse** the network for SMB/NFS servers (mDNS for Linux/NAS boxes,
  WS-Discovery for Windows PCs) and pick a share, or
  **test the connection** before saving.
- Paste an address in any common form: `\\server\share`, `smb://server/share`,
  `//server/share`, `server:/export`, `nfs://server/export`.
- **Reconnect at startup** (enabled unit) and/or **Connect on first access**
  (automount, so boot never waits on the network), with optional idle disconnect.
- SMB sign-in with a password, as a guest, or with your Kerberos ticket (domain
  sign-in, no stored password); optional SMB 3 encryption; optionally let every
  user on the computer write to the drive.
- NFS soft mounts (optional) so apps don't freeze when a server disappears.
- SMB passwords are kept in root-only credential files, never in unit files.
- Optional file manager sidebar entry per drive (Files/Nautilus, Nemo, Thunar,
  Caja, Dolphin).
- Export your drives to a file and import them on another computer (passwords
  are never exported).
- Free space for connected drives, Connect all / Disconnect all, duplicate a
  drive, change a saved password (offered automatically when a connect fails on a
  bad password), and a per-drive log viewer for troubleshooting.
- Copy an existing `/etc/fstab` network mount into a Caracal drive (the fstab
  line itself is left for you to remove).
- **Wake-on-LAN (4.0, off until you enter a MAC):** a drive or location can wake its server
  before connecting (right-click → Wake the server, too).
- **Only on these networks (4.0, off until set):** list Wi-Fi names or connections; the
  drive connects only there and disconnects when you leave.
- Desktop notifications when a drive fails, drops, or comes back, even without a tray.
- **Notification center (🔔):** every notification is kept under the bell in Explorer's
  status bar and the drive manager (and in the tray menu), newest first, with a button for
  its suggested step ("Show uploads", "Check network mounts…", "Import rclone mounts…",
  "What's new / update"…), so a pop-up that vanished can still be read and acted on — no
  tray icon needed. The bell shows how many are new (red when one is a warning). On Linux
  the pop-ups themselves carry the same button plus **Open** / **All notifications**
  (needs `notify-send` from libnotify 0.7.10+), and warnings stay on screen until you close
  them (Preferences → General → "Keep warning pop-ups on screen until I close them").
- **Desktop & Start menu (11.0):** Preferences → Desktop & Start menu puts This PC, Home,
  Downloads, Documents, Pictures, Music, Videos, Trash and Network on the desktop and/or in
  the start menu (in a **Folders** category), opening in Caracal. They use Caracal's
  Explorer icons or an icon pack you pick (a Windows-style pack gives the Windows look).
  Right-click one in the start menu → Add to Favorites to pin it to the first page.
  Right-click Caracal in the taskbar or start menu for a folder list. On Windows, the page
  opens Windows' own Desktop icon and Start folder settings.
- Command line: `caracal --list`, `--connect`, `--disconnect`, `--connect-all`,
  `--disconnect-all`.
- Connect, disconnect, edit, remove and open drives; status refreshes live.
- Lives in the system tray: the icon is grey until a drive is connected and turns
  green when one is (red dot if one failed), closing the window keeps it running, the tray menu
  connects/disconnects/opens drives, and you get a notification if a drive fails.
  Optional start at login (straight into the tray).
- Light, dark or follow-system theme.
- **Instant search** of indexed drives (like Everything on Windows): a local index of
  file names and, optionally, file contents, searched as you type from Caracal,
  KRunner, GNOME search, or the file manager's right-click menu. See below.
- Updates itself from GitHub Releases: a flashing red dot and "Update to X.Y" next to the
  version number mean an update is ready, and one click downloads, verifies and installs it.

## Install

Download the latest package from
[Releases](https://github.com/samschultzponsys/caracal/releases).

Fedora:

```bash
sudo dnf install ./caracal-*.noarch.rpm
```

Debian 13+ / Ubuntu 26.04+:

```bash
sudo apt install ./caracal_*_all.deb
```

Ubuntu 24.04 and 25.x are not supported because they don't package PySide6.
Only Fedora and Debian/Ubuntu are supported. There is no Flatpak: Caracal
needs root access to the host to write systemd units, run `mount`, and install
a polkit policy, and a sandbox blocks all of that.

## Caracal for Windows (preview)

A separate Windows app built from the same code. Download
`caracal-windows-X.Y-setup.exe` from
[Releases](https://github.com/samschultzponsys/caracal/releases) and run it. It installs
for your account only, into `%LOCALAPPDATA%\Programs\Caracal`, with no admin prompt.
It runs on Windows 10 and 11 (64-bit). Setup offers four options:

- a desktop shortcut;
- start in the tray at sign-in (on by default);
- open folders in Caracal instead of File Explorer (off by default);
- offer Caracal Notepad in Open with for text files (on by default; it doesn't take over
  any file type).

Updates keep whatever you've since switched on or off in Caracal. Uninstall it from
Settings → Apps. Uninstalling removes Caracal's start-at-sign-in entry, its Open with
entries, and gives folders back to File Explorer.

**Looks like Windows.** Caracal uses Windows' own style and colours (light, dark and
your accent colour), and the icons File Explorer shows: file types, folders, drives,
This PC, Network, the Recycle Bin and your Documents, Downloads and other folders, plus
program and shortcut icons on local drives. Command icons come from Windows' icon font.
The Type column uses Windows' names ("Text Document"). An icon pack picked in
Preferences → Appearance, or icons in the theme folder, replace them.

**Opening files.** Double-clicking a file opens it in the app Windows is set to use for
it. Right-click → **Open with** lists the apps Windows offers for that type, default
first. **Choose another app…** opens Windows' own chooser, with **Always** and **Just
once**. Windows only lets you pick default apps yourself: to make Caracal Notepad the
default, use Notepad → Tools → Make Caracal Notepad the default (it opens Settings →
Default apps → Caracal), or choose it with **Always**. To open text files in Caracal
Notepad from Caracal anyway, turn on Preferences → Features → Notepad → Open text files
in Caracal Notepad.

**Dragging files out.** Files dragged from Caracal carry the same data as a drag from
File Explorer, so mail, chat, browsers, Office and the desktop take them as files.

**Replacing File Explorer.** Turn on **Preferences → General → Open folders in Caracal
instead of File Explorer**, or tick it during setup. Double-clicked folders and drives,
Win+E, the File Explorer taskbar button and folders opened by other apps then open in
Caracal. This only changes your account's settings (HKCU), and turning it off puts back
exactly what was there. Windows still draws the desktop, the taskbar, Control Panel, the
Recycle Bin and other apps' Open/Save dialogs itself: no supported way exists to replace
those.

**Network drives.** Explorer's **Map network drive…** (and the tray menu) maps a drive
letter the same way File Explorer does. Drives you mapped elsewhere (File Explorer,
`net use`, Group Policy) show up too. Windows remembers the drives and reconnects them at
sign-in, and passwords go into Windows Credential Manager. Caracal itself stores neither.

| Type | What Windows needs |
|---|---|
| SMB (Windows shares, Samba, NAS) | Built in |
| WebDAV (Nextcloud, SharePoint, …) | Built in (the WebClient service) |
| NFS | "Client for NFS", an optional feature of Windows Pro / Enterprise |
| SFTP | [SSHFS-Win](https://github.com/winfsp/sshfs-win) and WinFsp (free) |

**Where things are kept.** Settings go in the registry under `HKCU\Software\caracal`.
Caches, the search index, themes and crash logs go in `%LOCALAPPDATA%\Caracal`.

**Encrypted search index.** By default the index is encrypted on disk with AES-256-GCM,
the same as on Linux. Its key is protected by Windows (DPAPI), so only your Windows
account can unlock it, and Caracal stores no password. Windows has no RAM-only folder
like Linux's, so while Caracal runs the working copy sits in
`%LOCALAPPDATA%\Caracal\data\caracal\session`. When Caracal closes, it saves the
encrypted copy and overwrites and deletes the working copy. If Caracal crashes, the
working copy is used and wiped the next time. Preferences → Search → Index storage also
offers **Don't keep it** (wiped on close, rebuilt at the next start) and **Not
encrypted**.

**Updates.** These work like on Linux: the version number gets a flashing red dot, and
**Install** downloads the new setup, checks it against `SHA256SUMS`, and runs it quietly.
The installer closes Caracal, replaces the old files, keeps your shortcuts and switches
pointing at the new version, and starts Caracal again.

### Windows and Linux compared

| | Linux | Windows (preview) |
|---|---|---|
| Install | RPM / DEB (system-wide) | `caracal-windows-X.Y-setup.exe` (your account, no admin) |
| Explorer window: views, tabs, split view, compare, quick look, batch rename, tags, folder sizes, archives, space map, themes, shortcuts | ✓ | ✓ |
| Caracal Notepad | ✓ | ✓ |
| Instant search (index, search as you type) | ✓ | ✓ |
| Encrypted search index | ✓ (key in the desktop keyring; working copy in RAM) | ✓ (key protected by Windows DPAPI; the working copy in your profile is wiped when Caracal closes) |
| Search from the desktop (KRunner, GNOME, file manager menus) | ✓ | — |
| Map SMB / NFS drives | systemd mount units, with connect on first access, idle disconnect and Kerberos | Windows drive letters through Windows' own drive mapping (reconnect at sign-in) |
| SFTP / WebDAV | ✓ (sshfs, rclone) | ✓ (SSHFS-Win, WebClient) |
| FTP, cloud drives, files on demand, offline copies | ✓ (rclone) | — |
| Mount watchdog, stuck mount check, drive health, "switch to faster NFS" | ✓ | — (Windows handles dropped drives itself) |
| Give access to (share a folder over SMB/NFS) | ✓ | — (use the folder's Properties → Sharing in File Explorer) |
| Share link… | web link on FileRun / Nextcloud (cloud drives, or signed in under Preferences → Sharing), your own share server, direct download | the same (sign in under Preferences → Sharing for FileRun / Nextcloud) |
| Wake-on-LAN, only on these networks | ✓ | — |
| Backups and sync jobs | ✓ | — |
| Replace the default file manager | ✓ (`xdg-mime` + FileManager1) | ✓ for folders, drives and Win+E (opt-in) |
| Open/Save dialogs in other apps | ✓ (portal) | — (Windows doesn't allow it) |
| Trash | freedesktop Trash, browsable in Explorer | Recycle Bin (Recycle Bin in the nav pane opens Windows' view) |
| Open with | Caracal's app list | Windows' apps for the type, and Windows' chooser with Always / Just once |
| Icons and type names | your desktop's icon theme | File Explorer's icons and type names (Windows 11 style, your accent colour) |
| Drag files to other apps | ✓ | ✓ (the same drag data as File Explorer) |
| System tray, notifications, start at login, single instance | ✓ | ✓ |
| Desktop icons and start-menu folders (This PC, Downloads, Trash…) | ✓ (Caracal's own launchers, Folders category, right-click list) | Windows' own settings (the page opens them) |
| Notification center (🔔) with a button for each suggested step | ✓ (pop-ups have the buttons too) | ✓ (tray balloons; click opens the center) |
| In-app updates | `dnf` / `apt` through the helper | the installer, run quietly |
| Going back to the previous version | ✓ | — (run an older setup from Releases) |
| PDF thumbnails and text search, video/photo details | ✓ (poppler, ffprobe, exiftool) | when those tools are installed and on `PATH` |
| Find duplicate files, background tasks list | ✓ | ✓ (similar videos and music need FFmpeg on `PATH`) |
| Convert to (pictures, music, video, PDFs, documents, e-books) | ✓ | ✓ with the converters installed and on `PATH` (FFmpeg, ImageMagick, Pandoc, LibreOffice, Calibre, WordCraft; offers to install a missing one with `winget`) |

Features marked "—" are hidden on Windows, or they explain that they need the Linux
version. The preview has passed the automated test on a Windows build machine, but it has
had little everyday use yet. Please report problems as GitHub issues.

## Dependencies

The package manager installs everything below automatically when you install
the RPM or DEB. Caracal also checks at startup and tells you exactly what to
install if something was removed.

| Needed for | Fedora | Debian / Ubuntu | Kind |
|---|---|---|---|
| Python runtime | `python3` | `python3` | required |
| GUI toolkit (Qt 6 via PySide6) | `python3-pyside6` | `python3-pyside6.qtcore`, `.qtgui`, `.qtwidgets`, `.qtnetwork` | required |
| SVG icons | `qt6-qtsvg` | `qt6-svg-plugins` | required |
| Admin prompt for changes | `polkit` (pkexec) | `pkexec` | required |
| Mount units | `systemd` | `systemd` | required |
| SMB / Windows shares | `cifs-utils` | `cifs-utils` | required |
| NFS exports | `nfs-utils` | `nfs-common` | required |
| `.local` server names (mDNS) | `nss-mdns` | `libnss-mdns` | recommended |
| Desktop search (KRunner, GNOME) | `python3-gobject` | `python3-gi` | recommended |
| PDF text, details and thumbnails | `poppler-utils` | `poppler-utils` | required (installed with the package) |
| "Search here" in Files / Caja | `nautilus-python` | `python3-nautilus` | suggested |
| SFTP / SCP locations | `fuse-sshfs` | `sshfs` | recommended |
| Cloud drives, FTP / FTPS / WebDAV locations, files on demand | `rclone`, `fuse3` | `rclone`, `fuse3` | recommended |
| USB drives in Explorer | `udisks2` | `udisks2` | recommended |
| Default file manager switch | `xdg-utils` | `xdg-utils` | recommended |
| Open/Save dialogs in other apps | `xdg-desktop-portal`, `python3-gobject` | `xdg-desktop-portal`, `python3-gi` | recommended |
| Find servers on the network | `avahi-tools` | `avahi-utils` | recommended |
| List SMB shares, test SMB connections | `samba-client` | `smbclient` | recommended |
| Full YAML check in Caracal Notepad | `python3-pyyaml` | `python3-yaml` | recommended |
| Convert music and video (and a fallback for pictures) | `ffmpeg-free` (or RPM Fusion `ffmpeg` for H.265) | `ffmpeg` | required (installed with the package) |
| Convert pictures (most formats) | `ImageMagick` | `imagemagick` | recommended |
| Convert to / from JPEG XL | `libjxl-utils` | `libjxl-tools` | recommended |
| Convert to / from HEIC | `libheif-tools` (+ RPM Fusion `libheif-freeworld` to write HEIC) | `libheif-examples`, `libheif-plugin-x265`, `libheif-plugin-libde265` | recommended |
| Convert to / from AVIF and WebP | `libavif-tools`, `libwebp-tools` | `libavif-bin`, `webp` | recommended |
| Convert Word / Excel / PowerPoint / OpenDocument files | `libreoffice-writer`, `-calc`, `-impress` | `libreoffice-writer-nogui`, `-calc-nogui`, `-impress-nogui` | suggested |
| Convert Markdown, HTML, LaTeX, Word, OpenDocument, EPUB | `pandoc` | `pandoc` | recommended |
| Convert e-books (EPUB, Kindle) | `calibre` | `calibre` | suggested |
| Convert documents with WordCraft | WordCraft's packages (`wordcraft-cli`) | same | optional |
| PDF pages, split, combine, text | `poppler-utils` | `poppler-utils` | required (installed with the package) |
| Tray icon on GNOME | `gnome-shell-extension-appindicator` | `gnome-shell-extension-appindicator` | recommended on Fedora GNOME, suggested on Debian |

You also need a polkit authentication agent. Every major desktop includes one.

### System tray on GNOME

KDE, Cinnamon, XFCE, Budgie and Ubuntu's GNOME have a tray built in. Plain
GNOME (Fedora Workstation, Debian GNOME) needs the AppIndicator extension. On
Fedora it's installed with Caracal but has to be turned on once. Use
**Preferences → Turn on the tray extension**, or the Extensions app, then log
out and back in. On Debian:

```bash
sudo apt install gnome-shell-extension-appindicator
```

Without a tray, Caracal works normally and closing the window quits it.

## Caracal Explorer (preview)

A Windows Explorer-style file manager built into Caracal. Turn it on in
**Preferences → Explorer → Use Caracal as my file explorer**; then opening
Caracal (or clicking the tray icon) opens Explorer. Network drive management stays
in the tray menu and under Network in Explorer.

- **Layouts:** Windows 10 (ribbon, the default) or Windows 11 (command bar). Tabs are optional.
  The ribbon's File, Home, Share and View are drawn as buttons; the page you're on is filled
  with the accent colour (Caracal's blue if Windows' accent is grey).
  Command icons are **colour-coded** (Copy and Paste blue, Delete red, Rename amber, New green,
  views teal); Preferences → Features → Views and previews → "Colourful command icons" turns
  that off.
- **Navigation pane:** Quick access (right-click any folder → Pin to Quick access, or drop a
  folder on Quick access; drag pinned folders to reorder them; pinned folders expand like any
  other), This PC (your folders, disks, USB drives, and network drives as "name (\\server)";
  right-click a USB drive → **Eject (safely remove)** powers it off; a plugged-in drive that
  isn't mounted shows greyed out, click to open it; the list updates itself as drives come
  and go),
  Network, Trash. Rename any of these in Preferences → Explorer. It expands to the folder
  you're in (even deep inside a slow share) and folds the branches you've left; right-click
  empty space for "Expand to open folder" and "Collapse folders you've left". The pane
  **never scrolls by itself** (not up and down, not sideways): it only moves when you scroll
  it or use the arrow keys, and folding branches keeps what's under the pointer in place.
  "Scroll to the open folder" in the same menu brings back scrolling to the open folder.
- **LAN or VPN at a glance:** each network drive says how its server is reached right now —
  "UltraTemp (\\10.8.0.5 · VPN)", or "(LAN)" at home on the same network (WAN for a public
  address). Caracal asks the kernel which network interface it would use (`ip route get`):
  WireGuard, OpenVPN, Tailscale, ZeroTier and NetworkManager VPN interfaces count as VPN.
  If the drive's name already holds the address it isn't repeated. Also on This PC and in
  the tooltip ("Reached over VPN (wg0)"); Features → "Show how each drive is reached".
- **Address bar names your drives:** inside a network drive or disk the trail starts with
  its name ("This PC › Spazcat Drive › @Home › …"), not the folder it's mounted on.
- **Split view (Ctrl+Shift+S, or View → Split view):** a second folder side by side, each
  with its own address bar (and its own tabs). The navigation pane and keyboard act on the
  side you used last; **F6** switches sides, **⇄** swaps them. Drag files across, or
  right-click → Copy/Move to other side. **Compare the two sides** (View → Show, or the
  ribbon) colours what's only on one side, newer or different, and offers to copy the
  missing and newer files across. It stays on until you turn it off.
- **Whole rows of icons:** Medium, Large and Extra large icons scale so whole rows fill the
  window (at least two; Preferences → Views and previews → *Rows of icons*: 1 to 4, or fixed
  sizes). Scrolling moves row by row; **Ctrl+scroll** shows one row more or fewer, and each
  folder remembers it.
- **Search results in the folder's view:** icons with thumbnails, a list or Details, like the
  folder the search started in (Preferences → Search turns this off).
- **Back, Forward and Up return to what was selected**, scrolled to where you were.
- **Quick look (Space):** also in search results. A large preview of the selected file (picture, text, or the video
  playing with sound). Pictures fill the window's height (or the whole picture / the width,
  Preferences → Views and previews); **Ctrl+scroll zooms** around the pointer, drag to move
  around, double-click or Ctrl+0 goes back. Arrow keys step through the folder and **go round
  to the start after the last file** with a short ding (both can be switched off). Browsing
  from a picture **skips the videos and music** in between, and from a video it skips the
  pictures and music (two settings in Preferences → Views and previews). Enter opens
  the file, Esc closes it. **Space** closes it too, except in a video or song, where Space
  pauses and resumes and a **double Space** closes (Preferences → Views and previews →
  *Space in a video or song*: also "Space closes" or "Space closes · double Space pauses").
  Space on the same file again carries on where it stopped. On Linux videos are decoded by
  the processor, because some graphics drivers made Qt crash; Preferences → Views and
  previews → *Decode videos on the graphics card* turns the graphics card back on (after a
  restart; it's on by default on Windows). Videos loop; **scroll changes
  the volume**, up to 200 % (if the sound card or media backend can't do more than 100 %,
  it says so and stays at 100 % instead of going silent; start volume in Preferences) and **+ / − change the speed** (0.5×, 0.67×, 0.75×, 1×, 1.25×, 1.5×, 2×).
  In a video or song, **double tap ← / →** skips 10 s (configurable), **holding** them
  scrubs (faster the longer you hold), and the time bar jumps where you click. Holding an
  arrow never races through files. **F11, F or a double-click** goes full screen; pictures,
  videos and other files can each open as a window, maximized, full screen or as last
  closed (Preferences). Optional **mpv-style arrows** in videos: ← / → skip, ↑ / ↓ a
  minute, Page Up / Page Down change files.
  **Delete** sends the file to the Trash / Recycle Bin, **Shift+Delete** deletes it
  permanently (asks first; both configurable). Closed a video by accident? **Space again
  resumes** it. Space over a **hover preview** opens that video at the same spot. The
  preview is its own window: the Explorer behind it stays usable.
  Works in the Open/Save dialog too.
- **Rotate videos:** right-click → Video → Rotate right / left / 180° (MP4, MOV, MKV, WebM:
  lossless, in place; AVI, WMV and other older formats: a re-encoded MP4 copy). Uses ffmpeg.
- **Windows taskbar icon:** Preferences → Appearance → App icon also sets the pinned
  taskbar / Start menu shortcuts; "File Explorer's icon" makes Caracal look like Explorer.
- **Right-click → Print** (Windows and Linux): the system print dialog, then Windows
  prints with the file's own app (like File Explorer) and Linux through CUPS (PDFs, text,
  pictures) or LibreOffice (office documents).
- **Back to the top:** once the navigation pane or the file list is scrolled down, a wide bar
  with an up arrow appears across its top; click it to jump back up (also in the Open/Save
  dialog). Off switch: Preferences → Features → Views and previews.
- **What's new to you is highlighted:** Preferences rows you've never had on screen are
  tinted (each category shows "· N new"); ribbon, command-bar and status-bar buttons you've
  never hovered or clicked have a small dot (Home/Share/View get one while something inside
  is new); menu items you've never hovered are bold; the command search (Ctrl+Shift+P) marks
  unused commands NEW. They clear as you look at them; Preferences → **Mark all as seen**
  clears everything at once, and anything added in later versions shows up highlighted. Off
  switch: Preferences → Features → Views and previews.
- **Rename keeps the extension:** F2 on one file highlights the name but not the extension,
  so typing a new name keeps ".jpg". The full name is in the box, so you can still click or
  press End to change the extension (also when extensions are hidden). Switch off under
  Preferences → Features → Files and folders.
- **Rename many files at once:** select several and press F2 (or right-click → Rename):
  find and replace (plain or regular expression), numbered names ("Trip ###" → Trip 001,
  Trip 002…, plus {name}, {date}, {folder}), or change case. A live preview shows every new
  name and marks clashes in red before anything changes; Ctrl+Z undoes the whole rename.
- **Coloured tags:** right-click → **Tags** to tick tags (red, orange, yellow, green, blue,
  purple, gray, or your own names; *Tag colours…* changes them). Tagged items get a tint of
  their colour, the **Tags** column shows coloured dots, and `tag:red` finds them. Stored in
  the standard `user.xdg.tags` attribute, so KDE Dolphin and GNOME see them too; drives that
  can't hold extended attributes (FAT, many SMB shares) say so.
- **Recent files** in Quick access and on the Home page (Explorer and the Open/Save dialog):
  files you opened here plus those other apps record. Right-click → Open file location,
  Remove from Recent files, Clear recent files.
- **PDF thumbnails:** the first page of a PDF as its icon and in the preview pane
  (pdftoppm, from poppler-utils).
- **Copies that survive network drops:** if a share goes away in the middle of a copy,
  Caracal keeps the part already copied, shows "waiting for the drive", and carries on from
  the same spot once it answers (Preferences → Copying sets how long it waits, 10 minutes by
  default). **Pause/Resume** any copy or move; all of them run in one **Background tasks** window
  (Pause all, Cancel all), or one window each if you prefer.
- **Replace or Skip, side by side:** both files with a preview, size, date, and which is
  newer, larger or identical; Replace, Skip, Keep both, **Replace only if newer**, or **Skip
  all conflicts**.
- **Check copies arrived intact** (Features → Copying and moving, off by default): each
  copied file is read back and compared by checksum; a copy that doesn't match is removed
  and reported. **Speed limit** for copies (Preferences → Copying) and **Later…** on a
  running copy (in an hour, tonight at 22:00, or 02:00).
- **Command search (Ctrl+Shift+P):** type a few letters to run any command, jump to a
  folder, drive, saved search or tag, or open a settings page or feature switch.
- **Keyboard shortcuts you choose:** Preferences → Keyboard shortcuts lists every Explorer
  command; change, add or clear its keys (clashes show in red).
- **Tags section** in the navigation pane (and the Open/Save dialog): every tag in use;
  click one to see what carries it (items tagged in Caracal).
- **Find duplicate files** (right-click a folder, several folders or a drive, the toolbar button, or Ctrl+Shift+P): exact copies
  by name, name and size, quick check (size plus five samples) or full contents; similar pictures
  and videos; the same song by tags or by sound. Filters for file types, size, date and folders to
  skip. Results are compared side by side; extra copies go to the Trash or are deleted permanently,
  and one of each group always stays. Runs in the background, several at once, and can be paused
  and resumed after an interruption. While it runs, its progress is kept in
  `~/.local/share/caracal/dupchecks/` (readable only by you) and deleted when it ends. Videos and
  music need FFmpeg; "same recording" needs FFmpeg with Chromaprint, or `fpcalc`.
- **Background tasks:** the status bar shows what's running (copies, duplicate checks, conversions,
  merges, backups) with a progress bar; click it for the list with Pause, Cancel and Resume.
- **Space map** (right-click a folder): a coloured map of what takes up room; click into
  folders, double-click a file to show it.
- **More thumbnails:** camera RAW (the preview inside the file, via exiftool or dcraw),
  HEIC/AVIF (Qt, ImageMagick or heif-convert), STL/OBJ 3D models (drawn by Caracal), and
  anything with a system thumbnailer (`/usr/share/thumbnailers`).
- **Richer quick look:** Markdown formatted, code in colour, music and audio playing (with
  a position slider, videos too).
- **Archives as folders:** double-click a ZIP, TAR or 7z to look inside (a read-only copy
  in `~/.cache/caracal/archives`, removed after a week unused) with **Extract all…** and
  **Close archive** in a bar at the top. Archives bigger than 2 GB ask first (Preferences →
  Explorer).
- **Rename photos by date taken:** the Rename window's **Photo date** tab names photos from
  their EXIF date ("2024-05-31 14.22.10", "IMG_20240531_142210"…); numbered names can use
  {taken} and {time}.
- **Your windows come back:** reopening Caracal (or logging in, if you choose) brings back
  the Explorer windows you had, with their tabs, split view and size (Preferences → General).
- **Folder sizes** in the Size column, worked out in the background (a folder too big to
  finish in a few seconds shows the size so far with a +). Preferences → Explorer → "Folder
  sizes in Details": on this computer (default), everywhere (slow on network drives), or off.
- **Name fills the width:** in Details the Name column takes the space the other columns
  leave, so wide windows have no empty strip (Preferences → Explorer turns it off).
- **Details view** with Explorer's columns: Name, Date modified, Type and Size by default,
  plus Date created, Date accessed, File extension, Filename, Folder path, Path,
  Attributes, Owner, Group, Permissions and Link target; for pictures Dimensions, Width,
  Height, Date taken, Camera maker and Camera model; for music and video Length, Bit rate,
  Title, Contributing artists, Album, Genre, Year and #; for documents Authors, Pages and
  Content created. Right-click the column header (or View → Add columns) to add them;
  **More…** lists them all.
- **Sort, group and filter by any column.** Group by gives Explorer's buckets (Today,
  Yesterday, Earlier this week…; Tiny/Small/Medium… sizes; A - H…). Hover a column header
  and click its ▾ to filter by value; filtered columns show a ✓ and the status bar says
  "N of M items (filtered)". Filters clear when you leave the folder; each folder
  remembers its sort, grouping and view (icons, list or details). Folders open in Details
  unless you picked another view there (View → "Use this view for all folders" resets them
  and makes that view the default; Preferences → Explorer → "Remember the view for each folder"
  turns it off). Picture/music/document details are read in the
  background only while one of their columns is shown, sorted, grouped or filtered.
  Music and video details need `ffprobe` (ffmpeg); PDF details need `pdfinfo`
  (poppler-utils).
- **Mouse and keyboard like Windows:** back/forward mouse buttons, middle-click opens a
  folder in a new tab, Ctrl+wheel resizes icons, F2, Del, Ctrl+Z, Alt+Up, Ctrl+L, F3…
- **Quick Access Toolbar** (top left: New folder, Properties, customizable with ▾).
- **Navigation pane you control:** hide or show any item (right-click → Hide, or
  right-click → Show in navigation pane); map SMB/NFS drives and add SFTP/FTP/WebDAV
  locations straight from its right-click menu.
- **Encrypted search index:** on disk it's only an AES-256-GCM encrypted file with the key in
  your desktop keyring (on Windows, protected by DPAPI for your account); the working copy
  stays in memory while you're logged in. Or keep it in memory only, or unencrypted
  (Preferences → Search → Index storage).
- **Search box:** press Enter to search (or turn on *Search as I type* in Preferences →
  Explorer).
- **Indexed network folders open instantly** from the index while the live listing refreshes
  in the background (and stay browsable from the index if the share stops answering). The
  status bar shows indexing progress (🔍 Indexing… / 🔍 Indexed); click it for details.
- **Index any folder for fast search:** right-click a folder or mount → *Index this folder
  for fast search*; the top-right search box then answers instantly inside it.
- **Trash with Restore** (Linux: deleting fixes read-only folders of yours on the way —
  e.g. copied from a read-only share — refuses while a drive is still mounted inside, and
  offers **Delete with administrator rights** for items holding files owned by root;
  the helper only touches items directly in your own Trash), Extract all… / Compress to ZIP, Frequent folders, column chooser
  (right-click the header).
- **7-Zip in the right-click menu** (like Windows): Open archive, Extract files… / Here /
  to "name/", Test archive, Add to archive… (formats, level, volumes, password), Add to
  "name.7z"/"name.zip", Compress and email, CRC SHA. Needs the `7zip` package; choose
  submenu / flat / off in Preferences → Explorer.
- **Network shares never freeze the window:** slow or unreachable servers are detected and
  shown as not responding; a loading bar and item count show progress; network drives in the
  left pane get green/amber/red connection dots; SMB drives whose server also exports the
  folder over NFS get a "faster connection available" tip.
- **Switch a drive between NFS and SMB** (Linux): right-click it (navigation pane or the
  drive list) → **Switch to NFS (faster)…** / **Switch to SMB (user name and password)…**.
  It keeps the name, local folder and options, pre-fills the other address (Unraid style:
  `ultratemp` ↔ `/mnt/user/ultratemp`) and remembers what it used before, including the
  SMB user name, so switching back is one click and a password. NFS has no sign-in: the
  server allows computers by address; SMB uses your user name and password.
- **NFS access rule generator** (Linux): right-click an NFS drive → **NFS access rule (lock
  to my computers)…**, or right-click the navigation pane → **NFS access rule generator…**,
  or the link in Map network drive when a server's NFS export doesn't let you in or lets
  in a whole network. Tick this computer's addresses (LAN plus any Tailscale, WireGuard,
  ZeroTier… VPN addresses it finds; the one the server sees is pre-ticked), add other
  computers' exact addresses, choose read/write or read-only and how users map, and copy
  the result: an Unraid **Rule** (`10.0.1.50(rw,sec=sys,insecure,anonuid=99,anongid=100,all_squash) …`),
  an `/etc/exports` line, or a one-per-line list for Synology/TrueNAS/QNAP. It warns about
  whole networks, `*`, public addresses and `no_root_squash`.
- **Failed or dead network drives are handled for you:** the empty folder is locked so
  nothing writes into it by mistake, drives are retried every 5 minutes once the server
  answers (a root timer, `caracal-watchdog.timer`, so it works without Caracal open), and
  shares that stop responding are unmounted instead of freezing other programs. Settings in
  Preferences → General.
- **Stuck mounts don't break other apps:** *Check network mounts* (File menu) lists every
  network mount and its health, fixes stuck ones, and can test-start a Flatpak app to show
  why it won't open; Caracal warns you when a mount gets stuck, and the watchdog detaches
  dead mounts (any network mount, optionally) on its own.
- **Light or dark Explorer independent of the desktop**, including dialogs, menus and the
  matching light/dark icon set.
- **Video thumbnails and hover to play:** a frame from about 10% in instead of the file
  icon (icon views and the preview pane, plus length and frame size); optionally the video
  plays, muted, when the pointer rests on it. Preferences → Explorer → "Videos on this
  computer" / "Videos on network drives": No thumbnail, Thumbnail, or Thumbnail and play when
  hovered. Uses ffmpegthumbnailer, ffprobe and Qt Multimedia (installed with the package) and
  the shared `~/.cache/thumbnails` cache.
- **Pictures enlarge on hover:** rest the pointer on a picture and a larger copy (up to
  480 px) pops up, beside the pointer in Details and List or over the thumbnail in the icon
  views. Preferences → Views and previews → Pictures: everywhere, this computer only, or off.
- **Stop (✕ in the status bar, or Esc in the file list):** stops reading a folder from the
  share, a running search or file details, and keeps what's shown (an indexed folder keeps
  the index's copy). F5 reads the share again.
- **Clicks you can see:** buttons press in, clicked items darken briefly.
- **Never frozen by a dropped share:** anything that reads a file on a share (folder
  listing, preview pane, folder menus, drive status) runs in the background; a share that
  stops answering is skipped for 30 s. While a folder loads or something you clicked works,
  the pointer shows a small spinner and the status bar's green bar runs (Preferences →
  Explorer → "Show a busy cursor while something is loading").
- **Everything else you'd expect:** breadcrumb address bar (type a path, `\\server\share`
  or `sftp://…` to connect), search box (instant on indexed drives), preview pane,
  thumbnails, Open with, Properties, templates, copy/cut/paste and drag-and-drop with
  other apps, Trash and undo (Ctrl+Z), Explorer's keyboard shortcuts.
- **Default file manager:** on by default (set once, the first time Caracal starts).
  Preferences → Explorer → "Make it the default file manager" turns it off and restores the
  previous one; that choice sticks.
- **Open/Save dialogs in other apps:** see [Open/Save dialogs](#opensave-dialogs-in-other-apps).
- **File history (4.0):** File → File history lists every copy, move, rename and delete
  (last 300, kept between runs) and undoes any of them, not just the last.
- **Drag tabs** between windows, or out of a window to open it in a new one.
- **Backups (4.0, off until you add a job):** File → Backups… (or right-click a folder →
  Back up this folder…) copies a folder to another drive hourly, daily or weekly. Snapshots
  keep the last N copies (unchanged files are hard links, so they take no extra space);
  mirror keeps one exact copy. A job waits until its target drive is connected.
- **Picture actions:** right-click pictures → Rotate left/right, Resize…, Convert to
  JPEG/PNG/WebP (JPEG keeps its EXIF data).
- **Give access to… (off until set up):** shares a folder from this computer. Tick who will
  open it — Windows PCs, Macs, Linux computers, phones — or click **Look at my network** to
  tick what's around (Windows via WS-Discovery; Macs, iPhones and Linux via mDNS; Android
  doesn't announce itself). Caracal then picks **NFS** for Linux only (fastest, built in),
  **SMB** for Windows, Macs and phones, or **both** for a mix; you can override it.
  - SMB: the helper installs Samba if needed, writes `/etc/samba/caracal-shares.conf` (one
    `include` line in smb.conf), sets a Samba password, opens the firewall and sets SELinux.
  - NFS: the helper installs the NFS server if needed and writes
    `/etc/exports.d/caracal.exports` (never `/etc/exports`). NFS has no passwords, so the
    folder is only offered to the computers you list, or your local network(s); whatever
    they write is saved as you.
  - If this computer runs an SSH server, Macs and Linux can also use `sftp://`.
- **High contrast theme:** View → Theme → High contrast (also Preferences → Appearance);
  every control has an accessible name for screen readers.
- **Light/dark just for Explorer:** View → Theme.
- **No tray icon in explorer mode** (optional); Caracal keeps working in the background, and
  File → Exit Caracal stops it.

### Open/Save dialogs in other apps

On by default (set up the first time Caracal starts; KDE/Qt and GTK apps follow after
your next login). Preferences → Explorer → **Use Caracal for Open/Save dialogs in other apps**
(and **Also for apps that draw their own dialog**) turn it off; that choice sticks. It makes the
"Browse…", "Open" and "Save as" dialogs of other apps Caracal's: Explorer's navigation pane
(Quick access, your network drives and locations; a drive that isn't connected connects when
you click it; right-click a folder to pin or unpin it, drag pins to reorder), address bar, type
filters, search (instant on indexed drives), New folder, Hidden items (Ctrl+H), the preview
pane (Alt+P) and quick look (Space). Files can be dragged out of the dialog (as a copy) into
the app or anywhere else. Enter on a folder opens it; the Open/Select button (or Enter in the
name box) picks. Each app reopens in the folder it last used. The dialog shares
Explorer's view settings (layout, each folder's sort and grouping, columns, extensions, hidden
items), so a change in either shows up in the other.

It works through the desktop's file chooser portal (xdg-desktop-portal): Caracal installs a
portal backend (`caracal --portal`, started on demand) and the switch sets
`org.freedesktop.impl.portal.FileChooser=caracal;…` in your
`~/.config/xdg-desktop-portal/<desktop>-portals.conf`, then restarts the portal. The
desktop's own dialog stays listed after Caracal, so apps fall back to it if Caracal is removed.

| Apps | Covered |
|---|---|
| Flatpak apps, Firefox, Chrome/Chromium, most Electron apps (VS Code, Discord…) | yes |
| KDE/Qt apps (Kate, Okular, Krita…) and GTK 3 apps | with **Also for apps that draw their own dialog** (next login) |
| Old GTK 2, Java/Swing, apps with a built-in dialog (e.g. LibreOffice's own dialogs) | no |

**Also for apps that draw their own dialog** sets `PLASMA_INTEGRATION_USE_PORTAL=1` (KDE
Plasma: KDE apps keep their look), `QT_QPA_PLATFORMTHEME=xdgdesktopportal` (other desktops,
only if you haven't set it yourself) and `GTK_USE_PORTAL=1` in
`~/.config/environment.d/60-caracal-file-dialogs.conf` (and
`~/.config/plasma-workspace/env/caracal-file-dialogs.sh` on Plasma). Turning the switches off
removes them.

On X11 the dialog stays on top of the app that opened it; on Wayland it opens as its own
window (Qt can't attach it to another app's window there).

### Windows / KDE themes

Preferences → Appearance → **Import theme…** accepts a theme download from the KDE Store
(`.zip`, `.tar.gz`, `.tar.xz`…), a KDE color scheme (`.colors`) or a folder. Caracal uses:

- **icon themes** (folders with `index.theme`, e.g. Windows 10/11 icon packs): choose one under
  **Icon theme** for Caracal only, or keep "Same as the desktop" if you apply it to all of KDE;
- **color schemes** (`.colors`): mapped onto Explorer's colors (light or dark is detected);
- **fonts** and **icons named after slots** (copied into the theme folder).

Window decorations, Plasma themes and Kvantum styles in the same download are for KDE itself
and are skipped.

### Window titles, folder icons and where new windows open (Linux and Windows)

- The taskbar shows the open folder like File Explorer: **Downloads**, **This PC**,
  **Home**, **Local Disk (C:)**, not "… — Caracal". The window and tab icons follow the
  folder too (Downloads, Documents, Music, Pictures, Videos, Desktop, Home, This PC, drives,
  Trash; any other folder is a plain folder). Settings → Explorer → **Add “Caracal” to
  Explorer window titles** brings the app name back.
- On Linux the icons come from your desktop's icon theme (or the icon pack picked in
  Preferences → Appearance); an icon the theme doesn't have falls back to a plain folder.
  On Windows they are Windows' own icons. Settings → Explorer → **Folder icons…** lets you
  pick your own picture (.svg, .png, .ico) for each one, or go back to the system icon.
  On Wayland, most desktops show the app's icon in the taskbar rather than a window's own.
- Settings → Explorer → **Open to the last folder I had open** (off by default): a new
  Explorer window opens where the last one was, if that folder is still there (a share that
  doesn't answer within a moment is skipped).

### Freeze reports (Linux and Windows)

If the window stops responding for 5 seconds, Caracal writes where every thread was to a
report in `~/.local/state/caracal/crashes/` (`…-hang-….log`; on Windows under your user
folder). When the window answers again it offers **Report on GitHub…** / **Copy details**
(Preferences → Features → crash reports turns the window off; the report is still saved).

Short stutters: Preferences → Features → **Record short stutters (troubleshooting)** (off
by default) logs every pause over 0.4 s to `crashes/stutters.log`, with the window
thread's stack; Help → Copy support info adds the newest five.

### Custom look (theme folder)

Preferences → Appearance → **Open theme folder**
(`~/.local/share/caracal/explorer-theme/`):

| Put here | Does |
|---|---|
| `icons/<slot>.png/.svg/.ico` | Replaces an icon: `this-pc`, `network`, `folder`, `drive`, `back`, `copy`… (README.txt in the folder lists every slot) |
| `icons/ext-<extension>.png` | Icon for a file type, e.g. `ext-pdf.png` |
| `fonts/*.ttf / *.otf` | Fonts you can then pick in Preferences → Appearance |
| `theme.json` | Colors, accent, row height, font |
| `style.qss` | Extra Qt stylesheet rules |

Caracal doesn't ship Microsoft's icons or fonts; you can drop in your own copies.

### Cloud drives with files on demand

**Add network location → Cloud drive** connects Nextcloud, FileRun, ownCloud (classic) and
OpenCloud / ownCloud Infinite Scale. Type the server address; **Detect** reads its
`status.php` to pick the right WebDAV address, and **Sign in with browser** (Nextcloud,
FileRun) creates an app password for Caracal through Login Flow v2. ownCloud and OpenCloud
use your user name and an app password / app token. Give the drive a display name (e.g.
"Spazcat Drive"): it's used in Explorer's navigation pane, the tray and other file
managers' sidebars, and the folder defaults to a space-free version under `/mnt`
(`/mnt/SpazcatDrive`; Preferences → Network drives → "Put new locations in" switches back
to your home folder). Right-click a location → **Move to another folder…** moves an
existing one; pins, bookmarks and saved searches follow.

**Real free space:** cloud drives don't have a disk size, so rclone reports a made-up 1 PiB.
Caracal ignores that and asks the service for its quota instead (shown in the status bar
and on This PC), or shows no free space.

**Mounted twice?** If the same drive is mounted at two folders (an old `rclone mount`
service next to Caracal's, say), the status bar shows "⧉ mounted twice" and **Keep just
one…** disables the extra service (its unit file is kept) and moves the mount you keep where
you choose. A Nextcloud or ownCloud **desktop sync folder** for the same server is
explained instead, with how to remove it in that app; Caracal never deletes synced files.

**Tidy up.** If a drive ended up in a numbered folder (`~/SpazcatDrive2`, e.g. after a merge)
or in your home folder while new drives go in `/mnt`, or an old mount folder was left
behind, the status bar shows "⚑ Tidy up …" (and you get one notification). Click it to
rename the drive's folder, move it, or remove an empty leftover folder. A leftover with
files in it can be **merged into the drive** (5.4): Caracal compares it with the drive (no
downloads), copies only what's missing or different (when a file differs, both versions are
kept and the drive's copy is never changed), checks each copy, then moves the folder to the
Trash; **Copy only** keeps the folder, and nothing goes to the Trash if any copy failed.
On a cloud drive the merge first checks there's room on this computer for the upload cache
(the copied files wait there until they're uploaded).
"Keep it" stops asking about that folder.
Switch: Preferences → Features → Network drives.

**Keep a copy on this computer (offline copies):** right-click a folder on any network drive
→ *Keep a copy on this computer*. The local copy (in `/mnt/Offline` by default, or `~/Offline` when new drives go in your home folder) works without
the network and syncs both ways every few minutes when the drive is reachable (Preferences →
Network drives). Files changed on both sides are kept as "(conflict from this computer …)"
copies; files deleted on one side go to the Trash on the other. If a whole side suddenly
looks empty, the sync stops instead of deleting.
Every copy is listed under **Offline copies** in the navigation pane (hover for when it last
synced; right-click → Sync now, Move offline copy…, Stop keeping a copy). A copy syncs as
soon as its drive connects, not just on the timer. Preferences → Network drives → Offline
copies can ask where to put each new copy, and set a size limit: Caracal asks before a new
copy would take offline copies past it.

**Drive health:** right-click a drive → *Drive health…* for its drops, reconnects and
response times over the last weeks, and a speed test.

**Files on demand** (like Windows' *Files On-Demand*) is the default for every rclone-based
location (cloud drives, WebDAV, FTP), with a per-location switch:

- The whole folder tree with names, sizes and dates appears without downloading anything.
- Any program that reads a file — an editor, `cp`, a browser's or app's upload dialog,
  Explorer's preview — gets the **real file**: it downloads on first read. There are no
  placeholder or stub files.
- Opened files stay cached and reopen instantly. When the cache reaches its limit (20 GB by
  default) the least recently used files are removed from this computer; files not opened
  for 30 days (default) too. They stay listed and download again when opened.
- Saving writes locally and uploads in the background (after 5 seconds).
- The mount is a systemd user service: it starts when you sign in and keeps retrying across
  sleep/resume and network changes. At logout/shutdown it waits up to 2 minutes for
  uploads; anything left uploads next time.
- Offline, files already on this computer open and others fail with an error (Explorer
  shows the folder from the index and never freezes).

Right-click the location: **Free up space** drops the downloaded copies (refused while
uploads are pending), **Always keep on this device** downloads a folder now (files can still
be removed later if the cache fills up). The tooltip shows how much is on this device and
pending uploads; Disconnect and Exit warn about uploads in progress. It's
`rclone mount --vfs-cache-mode full --vfs-cache-max-size … --vfs-cache-max-age …
--vfs-write-back 5s --dir-cache-time 30s` with the cache in `~/.cache/caracal/rclone/<id>/`
and rclone's remote control on a private socket (or a password-protected localhost port
on older rclone) for the upload/cache status.

**Share links (11.8)**: right-click any file or folder → **Share link…** and choose where to
share from.

- *A Nextcloud or FileRun drive* makes a web link that works from anywhere. A file that isn't on
  the drive is uploaded to its `Shared from Caracal` folder first; delete the copy there when
  you're done. A file that has a link already keeps its address when you change the options.
- *Your own share server (11.9)*: a link on your domain that works from anywhere, even when this
  computer is off. By default it's for one download within a day; then the copy is deleted.
  **Downloads** allows more, or any number.
  Passwords and expiry dates can be set and changed later. The server
  stores files encrypted, with the key only in the link. Run
  the [Caracal Share container](server/share/README.md) and enter its domain in Preferences →
  Sharing.
- *This computer (direct download)* starts a small web server inside Caracal and gives a link
  such as `https://192.168.1.7:8765/k7x2…`. Opening it in a browser, or pasting the Linux or
  Windows `curl` command, downloads the file; nothing is installed there. By default it stops
  after one complete download or 1 hour. The other computer must be able to reach this one
  (same network, or a VPN such as Tailscale), and Caracal must keep running. The transfer is
  encrypted (HTTPS, a certificate made on the spot): the copied commands check that certificate's
  key, and a browser shows a warning to click through first. Untick **Encrypt the transfer** for
  plain HTTP. The port is 8765, or the next free one: allow it if this computer has a
  firewall that blocks it. Nothing listens while nothing is shared.

**Import rclone mounts** (right-click the navigation pane, or Add network location) finds
your own systemd user services that run `rclone mount` and takes them over: the remote's
settings are copied into Caracal, the mount is recreated at the same folder with the same
cache settings, and your old service is disabled (not deleted). Right-click → **Hand back
to the original rclone setup** undoes it.

**Cloud extras (4.0)** — all on by default, each with its own switch in Preferences → Cloud drives:

- **Sync status on files**: files on this device look normal (no mark). Files that are only
  on the server (or partly downloaded) show a **faded icon**, with a small blue cloud on
  larger icons; files waiting to upload get an amber arrow (a dot on small icons). The
  tooltip has a Status line. Right-click the location → **Uploads…** lists what's still waiting.
- **Free up space** on a file or folder drops the local copy but keeps it online (refused
  while it has changes waiting to upload).
- **Share link…** makes a public link (optional password, expiry date, allow editing), or
  shows the one the file has already, to copy, change or remove (see "Share links").
  **Previous versions…** lists and restores older versions; **Recycle bin on the server…**
  restores or deletes trashed files. These need Nextcloud or FileRun.
- Thumbnails of files that aren't downloaded come from the server, and Explorer's search
  box asks the server's search instead of walking the whole drive.
- **Keep offline** checks there's room first.
- **Pause uploads on metered networks** (phone hotspot): uploads wait, a notification says
  so, and Uploads… has a **Resume uploads now** button.
- **Uploads that keep failing (4.9)**: every 3 minutes Caracal reads each cloud drive's log.
  A file that fails to upload 3 times gets a notice; Uploads… shows the try count and the
  error and has **Retry now**. The window opens large (and remembers its size); click a file
  to see the full error and **what to do** in plain words (404, 403, out of space, too large,
  sign-in…). Files another desktop sync app keeps in the folder it syncs (the Nextcloud /
  ownCloud app's `.sync_*.db`, `.nextcloudsync.log`, Syncthing, Dropbox, Seafile) are
  recognised, and Caracal checks whether a program on this computer has them open: if so,
  that app is syncing the same folder as Caracal and should be pointed elsewhere; if not,
  they're leftovers and safe to delete. (The same app on Windows or another computer is
  fine alongside Caracal: it syncs its own folder there.) **Delete from the drive (don't upload)** removes selected files so they stop
  trying. If the server can't give a checksum after an upload (FileRun
  answers "501 Not Implemented" to rclone's Nextcloud-only checksum request), Caracal switches
  the drive to rclone's ownCloud mode and reconnects it, so the file isn't sent again every
  5 minutes. FileRun drives use ownCloud mode from 5.9 on.
- **Private folder** (off until you make one): right-click a cloud drive → New private
  folder… creates an rclone-encrypted folder on the server (names and contents are
  encrypted, password only you know) mounted as its own location.

### SFTP / SCP, FTP, FTPS and WebDAV

**Add network location** in Explorer also mounts SSH servers (SFTP, which also covers
SCP-style access, via `sshfs`) and FTP / FTPS / WebDAV servers (via `rclone`). These are
per-user mounts, so no admin password is needed. Each is a systemd user
service (`~/.config/systemd/user/caracal-<id>.service`) and can reconnect when you
sign in. Passwords are stored in files only you can read (rclone's obscured, 0600). SSH
keys and the SSH agent are recommended for SFTP.

### Convert pictures, music, videos, PDFs and documents

Right-click files in Explorer → **Convert to** and pick a format. Several files convert at
once, with a progress window and Cancel; the new files appear next to the originals
(`photo.heic` → `photo.jpg`, or `photo (2).jpg` if that name is taken) and are selected
when it's done. Ctrl+Z removes them again.

- **Pictures:** JPEG, PNG, WebP, AVIF, JPEG XL, HEIC, TIFF, GIF and BMP, from any of those
  plus camera RAW, PSD and SVG (with ImageMagick). Photos are turned upright using the
  camera's orientation, and JPEGs keep their details (date taken, camera, location).
  **JPEG → JPEG XL repacks the JPEG without any loss** (about 20% smaller, and it can be
  turned back into the exact original JPEG).
- **Music:** MP3, AAC (.m4a), Opus, Ogg Vorbis, FLAC and WAV, keeping tags and, where the
  format allows, the cover picture.
- **Video:** MP4 (H.264), MP4 (H.265), WebM (VP9), MKV (AV1), MKV with the same streams
  (fast, no quality loss), animated GIF, or **sound only** in any music format.

**The originals go to the Trash by default (11.5)** once each new file has passed every
check below. Preferences → Explorer → Right-click menu and tools → **After converting**
switches this to "Delete for good" (asks first) or "Keep the originals". The menu's
**Convert and keep originals** submenu (or **Convert and remove originals** when keeping is
the default) does the other way for one conversion. An original is only removed once its
new file has passed every check below. If any check fails or can't be done, the original stays, the new
file is thrown away, and Details says why:

| Kind | Checked before the original is removed |
|---|---|
| Every file | Written to a hidden temporary file and only renamed into place when the converter finished without an error; not empty; the original is still there |
| Pictures | The new file opens, and has the same width × height (or the size you chose, ±1 px); **Thorough check**: every pixel decoded with a strict decoder (djxl, dwebp, heif-dec, avifdec, ImageMagick) and JPEG/PNG/GIF end markers present |
| Music and video | The new file opens, has a picture / sound, the same number of sound tracks, the same length (within 1.5 s or 1%); **Thorough check**: every frame decoded by FFmpeg, stopping at the first error |
| Documents, spreadsheets, presentations, e-books | The new file opens (PDF: starts and ends properly and has pages; Word/Excel/PowerPoint/OpenDocument/EPUB: an intact zip with its parts; Kindle: a valid book header), **and it has the original's words**: the words of both are read and compared, and no more than 2% may be missing (spreadsheets compare cell text, not number formatting) |
| PDF pages / split | One file per page — the count must match the PDF's pages — and each one opens |

Thorough check is on by default (More options…). Originals go to the Trash (or the Recycle
Bin on Windows), or are deleted for good if you choose that. Copies such as "JPEG for
sharing", "picture from the video" and "sound only" never remove the original.

- **Sharing copies:** **JPEG for sharing** (1920 px, location and camera details left out,
  saved as `photo (small).jpg`) and **MP4 for sharing** (720p, small).
- **Video extras:** **Same video without sound** (copies the streams, no quality loss) and
  **Picture from the video** (a JPEG of the frame 10% in).
- **PDFs:** every page as PNG or JPEG pictures (in a “name (pages)” folder), **one PDF per
  page**, the text as a `.txt` file, or an editable Word file (needs LibreOffice).
- **Combine into one PDF…** joins the selected pictures and PDFs in name order (1, 2 … 10),
  each picture on its own page — the size of the picture, A4 or Letter. The result is
  checked to have every page. With a single picture it's **Make a PDF…**.
- **Documents, spreadsheets and presentations** (Word, Excel, PowerPoint, OpenDocument,
  RTF): to PDF, between Microsoft and OpenDocument formats, to plain text, and spreadsheets
  to CSV (first sheet).
- **E-books** (EPUB, Kindle AZW3/MOBI, FB2…): to EPUB, Kindle, PDF, Word or text, and
  documents (Word, Markdown…) to EPUB.

Documents and e-books use whichever of these converters are installed, picking the best one
for each pair of formats and falling back to the next if one fails (Details says which made
each file):

| Converter | Best at | Package |
|---|---|---|
| **WordCraft** (`wordcraft-cli`) | Word, OpenDocument, RTF, Markdown, LaTeX, HTML → Word, PDF, OpenDocument, Markdown… PDFs are made with `--strict`, so it refuses rather than leave anything out | WordCraft's own packages; Caracal finds `wordcraft-cli` on `PATH`, in `/opt`, `~/.cargo/bin` or inside its Flatpak |
| **Pandoc** | Markdown, HTML, LaTeX, reStructuredText, Org, EPUB ⇄ Word, OpenDocument, RTF; keeps pictures in a “name files” folder | `pandoc` (recommended) |
| **LibreOffice** | Keeping the layout of Word / Excel / PowerPoint / OpenDocument files, legacy .doc/.xls/.ppt, anything → PDF | `libreoffice-writer`, `-calc`, `-impress` (suggested; large) |
| **Calibre** (`ebook-convert`) | E-books: EPUB ⇄ Kindle AZW3/MOBI, FB2, → PDF/Word/text | `calibre` (suggested; large) |

Automatic picks WordCraft first when it's installed, then Calibre for e-books, Pandoc for
Markdown-type formats and LibreOffice for office layouts. **More options… → Documents with**
puts one of them first instead. Spreadsheets and presentations need LibreOffice (GridCraft
and DeckCraft don't offer file conversion from the command line yet). LibreOffice runs with
Caracal's own profile, so it works while LibreOffice is open. PdfCraft (`pdfcraft-cli`) is
used to combine and split PDFs when Poppler's tools aren't there.

**More options…** chooses the format, quality (smaller files, balanced, best), **making
pictures smaller** (longest side 3840 to 800 px), **making videos smaller** (4K to 480p; the
short side, so phone videos work too), **leaving out location, camera and other hidden
details**, **evening out the volume** (EBU R128, -16 LUFS) of music and sound, a folder to
save into, what happens to the originals, whether new files get the originals' dates, the
thorough check, and lossless JPEG → JPEG XL. The menu's quick actions use the same quality,
dates and check settings; size, hidden details and volume apply only from More options….
Copies such as the sharing ones are never offered with "remove original", and a video is
never removed when you only take its sound.

Nothing is bundled: Caracal uses the best converter installed — the format's own tool
(`cjxl`, `avifenc`, `heif-enc`, `cwebp`), ImageMagick, FFmpeg, or Qt — and greys out a
format (with the package to install in its tooltip) when nothing can write it — or, if it's
something Caracal can install, shows **install … first**: one click (and your password)
installs the smallest package that does the job with dnf/apt through the helper (only
packages from its own list: FFmpeg, ImageMagick, the JPEG XL/AVIF/HEIC/WebP tools, Poppler,
Pandoc, Calibre, LibreOffice Writer/Calc/Impress), then the conversion starts. On Windows
it installs FFmpeg, ImageMagick, Pandoc, Calibre or LibreOffice with winget. Fedora's
own libheif can read but not write HEIC (install `libheif-freeworld` from RPM Fusion), and
Fedora's `ffmpeg-free` has no H.265 encoder (use RPM Fusion's `ffmpeg`). Turn the menu off
in Preferences → Features → Files and folders.

## Caracal Notepad

A simple text editor that works like Windows Notepad: File, Edit, Format and View
menus, Find / Replace (Ctrl+F, Ctrl+H), Go to line (Ctrl+G), word wrap, font, zoom
(Ctrl + wheel), Time/Date (F5), and a status bar with line and column, line endings
(LF / CRLF, kept as the file had them) and encoding (UTF-8, UTF-8 with BOM, UTF-16,
Windows-1252, Latin-1; kept when saving).

**Opening it:** Enter or double-click on a text file in Caracal Explorer (text, JSON,
YAML, XML, TOML, INI/config, Markdown, logs, scripts…), right-click → **Edit in Notepad**,
**Caracal Notepad** in your app menu, or `caracal --edit FILE…`. To open text files with
it everywhere, not just in Caracal: Notepad → Tools → **Make Caracal Notepad the default
for text files**. Turn the Explorer behaviour off in Preferences → Features → Notepad.

**Tabs** are off by default: every file gets its own window, like Notepad. Turn them on
in View → Tabs (or Preferences → Features → Notepad) and files open as tabs in one window.

Notepad windows get **their own taskbar button**, apart from Caracal's Explorer windows
(Linux on Wayland and X11, and Windows; pinning the Caracal Notepad shortcut collects them).
To group them with Caracal again: Preferences → Features → Notepad → **Notepad gets its own
taskbar button**.

**Colours and mistakes.** The kind of file is picked from its name, or from what's in it
for `.txt` files and new documents (Format → Language to choose it yourself). JSON, YAML,
Markdown and common code and config files are coloured. JSON, YAML, XML, TOML and Python
are checked as you type: mistakes get a red (error) or amber (warning) underline and a dot
next to the line, hovering shows what's wrong, and a bar at the bottom explains it with a
**Fix** button and **Fix all**. F8 / Shift+F8 step through them. Every fix can be undone.

| Mistake | Fixed automatically |
|---|---|
| JSON: comma after the last item, comments, single or curly quotes, names without quotes, a missing comma, `True`/`None`, `+1`/`.5`/`0x10`, a lone backslash (`"C:\Users"`), a bracket never closed | yes |
| JSON: the same name twice | warning only |
| YAML: tabs used for indenting, a line indented under one that already has a value, indentation that doesn't line up with anything above, `key:value` without a space, `-item` without a space, a value containing `: ` | yes |
| YAML: the same key twice at one level; anything else PyYAML rejects | reported |
| XML, TOML, Python syntax errors | reported |

`tsconfig.json`, VS Code settings and `.jsonc` files may have comments and trailing
commas. Tools → **Format document** re-indents JSON (values are kept exactly as written),
and **Put JSON on one line** minifies it.

## Instant search

Searching a network share normally means the file manager crawls the whole share
over the network, which is slow. KDE's and GNOME's own indexers skip network drives.
Caracal keeps its own index on this computer instead, so searches answer in
milliseconds and never touch the network.

**Turn it on:** open the **Search index** tab and tick **Names** for a drive. Tick
**Contents** to also index the text inside files: plain text and code, Word/Excel/
PowerPoint, LibreOffice documents, EPUB, and PDFs (with `pdftotext` from
poppler-utils). The first crawl reads the whole share once; after that:

- every 15 minutes it re-reads only folders whose contents changed;
- once a day it does a full refresh, which also catches files edited in place on other
  computers;
- changes you make from this computer are picked up within seconds;
- indexing can pause on battery, and pauses for a moment while a folder opens (so building a
  big index doesn't slow browsing down). All of these are in **Preferences → Search**.
- indexing runs in its own lower-priority process (so it never makes the window stutter) and
  reads several folders at once (**Folders read at once**, default 8; more helps on slow or
  high-latency shares and costs a little more memory). Turn off **Index in a separate process**
  to run it inside Caracal as before. Linux and Windows.

**Search from:**

| Where | How |
|---|---|
| Caracal | **Search…** in the toolbar or tray menu, or Ctrl+F |
| Any desktop | the launcher action **Search network drives** (`caracal --search-window`). Bind it to a key: KDE lists it under System Settings → Shortcuts → Caracal; on GNOME add a custom shortcut running that command. |
| KDE Plasma | KRunner / the application launcher: type part of a file name |
| GNOME | Activities overview search |
| Dolphin, Files, Nemo, Caja | right-click a folder or the background → **Search here (Caracal, instant)**. Files and Caja need nautilus-python / caja-python. |
| Terminal | `caracal --search "budget ext:xlsx"` prints matching paths (`--json` for details) |

**Query syntax:** words must all appear in the name (any order, any case).

| Filter | Example |
|---|---|
| extension | `ext:pdf`, `ext:jpg,png`, `*.iso` |
| kind | `type:folder`, `type:file`, `type:doc`, `type:pic`, `type:audio`, `type:video`, `type:zip`, `type:sheet`, `type:slides`, `type:code`; also `type:pictures`, `type:music`, `type:pdf` or any extension (`type:iso`) |
| size | `size:>100mb`, `size:<1kb`, `size:4gb` (about 4 GB) |
| date | `modified:today`, `yesterday`, `week`, `month`, `year`, `thisweek`, `lastweek`, `thismonth`, `lastmonth`, `thisyear`, `lastyear`, the last N hours/days/weeks/months/years (`date:7d`, `date:2w`, `date:24h`), `modified:>2026-01-01`, `modified:2026-03` |
| folder | `folder:projects`, or any word with a slash like `clients/acme` |
| drive | `drive:nas` |
| inside files | `content:invoice`, `content:"exact phrase"` (or tick **Search inside files**) |
| tags | `tag:red`, `tag:work` (all listed tags must be on the file) |

The same filters work in Explorer's search box, also in folders that aren't indexed
(Explorer then walks the folder; `content:` needs an index). Click the **pin** in the
search box to save a search; saved searches appear in Quick access. Preferences →
Features → Search filters turns the filters off (everything typed is then a name).
| wildcards | `report?.docx`, `IMG_*2026*` |

The index is at `~/.local/share/caracal/index.sqlite` (only readable by you) and
takes roughly 350 MB per million files, more with contents. Each user on a computer
has their own index.

## Command line

```bash
caracal --list
```

```bash
caracal --connect "Media on nas"
```

```bash
caracal --disconnect-all
```

```bash
caracal --search "budget ext:xlsx"
```

```bash
caracal --edit ~/config.yaml
```

A drive can be named by its name, its local folder, or its id. Connect and
disconnect ask for your admin password through polkit, just like the window does.

## Kerberos

Choose **Sign in with: Kerberos ticket** for domain shares. The mount uses
the ticket of the user who created the drive (`sec=krb5,cruid=<uid>`), so get a
ticket first (`kinit`, or sign in to the domain). No password is stored. With
automount, the drive connects whenever you have a valid ticket.

## How it works

| What | Where |
|---|---|
| GUI | `/usr/bin/caracal` (Python 3 + PySide6) |
| Privileged helper | `/usr/libexec/caracal/caracal-helper`, run through `pkexec` |
| polkit action | `com.spazcat.Caracal.manage` (admin password, remembered briefly) |
| Mount units | `/etc/systemd/system/<escaped-path>.mount` and `.automount` |
| SMB credentials | `/etc/caracal/creds/<drive-id>.cred` (root, 0600) |
| Preferences | `~/.config/caracal/caracal.conf` |
| Sidebar bookmarks | `~/.config/gtk-3.0/bookmarks` and, if it exists, `~/.local/share/user-places.xbel` |
| Start at login | `~/.config/autostart/com.spazcat.Caracal.desktop` (runs `caracal --tray`) |

Every unit Caracal writes starts with `# Managed by Caracal`, plus the
drive's id and settings as a JSON comment. The unit files are the only record:
there's no database. Caracal refuses to overwrite a unit it didn't create,
to use a mount folder that's already in `/etc/fstab`, or to mount over a
non-empty folder.

SMB mounts are owned by the user who created them (`uid`/`gid`), so that user
can read and write files normally.

Uninstalling the package leaves your drives mounted and working. Remove them in
the app first if you want them gone.

## Safety: safe start, going back, crash reports

- If Caracal fails to start twice in a row it offers **safe mode** (every optional feature
  off for that run, drives still work) or **going back** to the last version that started.
  `caracal --safe-mode` (or `CARACAL_SAFE_MODE=1`) starts in safe mode on purpose;
  **Help → Restart normally** leaves it.
- Before every update Caracal keeps the current package in `~/.cache/caracal/rollback/`;
  **Help → Go back to…** reinstalls it (the helper runs `dnf downgrade` / `apt-get install
  --allow-downgrades`, checked against `SHA256SUMS`).
- Errors are logged to `~/.local/state/caracal/crashes/` (newest 20 kept) and the first one
  in a run is shown with **Copy** and **Report on GitHub** buttons. **Help → Copy support
  info** copies versions, distro, drives and recent errors with passwords, user names and
  addresses removed.
- **Low disk space** warnings (default under 10 %, Preferences → General) for your home
  folder and offline/cache folders, once a day per place.
- **What's new** opens once after an update with three lists — on now, off, and needs
  setting up — each linking straight to its setting. It's also in the Help menu.

## Updates

Caracal checks [GitHub Releases](https://github.com/samschultzponsys/caracal/releases)
every hour (Preferences → General → **Check every**, 1–24 hours), a few seconds after it
starts, after the computer wakes from sleep, and when you come back to Caracal after 15
minutes or more. An unchanged release costs nothing against GitHub's rate limit (it answers
"not modified"); a failed check is retried after 15 minutes. You can turn checking off in
Preferences, and **Help → Check for updates** (or clicking the version number) checks on
demand. Results are cached in
`~/.cache/caracal/update.json`. When an update exists:

- the version number in every status bar (drives window, Explorer, Notepad) shows a red
  dot that flashes (Preferences → General can keep it steady) and **Update to X.Y** in red,
  you get one notification, and the tray menu offers it;
- clicking the version number (in any Caracal window's status bar) opens **What's new**
  and checks for an update right then; the top of that window says whether you're up to
  date, or shows the new version with an **Update now** button and a link to its notes;
- Caracal downloads the RPM or DEB and `SHA256SUMS`, and checks the hash. The helper
  then copies the package to a root-owned folder, re-checks the hash, confirms it's a newer
  Caracal package, and installs it with `dnf` or `apt`. You enter your admin
  password once. Caracal then offers to restart.

If you run Caracal from source, the button opens the download page instead.
Caracal for Windows updates through its installer (see
[Caracal for Windows](#caracal-for-windows-preview)).
If GitHub's API rate limit is hit, Caracal waits until the limit resets and
says so in the changelog window.

## Preferences

**File → Preferences** has a category list on the left and a **search box** at the top:
type a word (thumbnails, tray, copy, tags…) and every page filters to the matching options,
which are highlighted, with a count next to each category. **Reset this page** puts the page
you're on back to the defaults (saved when you press OK).
Hover over any option (here and in the drive, backup and Convert windows) for a short
explanation of what it does; buttons that are only an icon say what they do too.

- **General:** use Caracal as your file explorer and default file manager, the tray icon in
  explorer mode, reopening Explorer windows, update checks, Open/Save dialogs in other apps,
  the drive manager window's theme and refresh.
- **Explorer:** layout (Windows 10 ribbon or Windows 11 command bar), tabs, where new
  windows open, single or double click, extensions and hidden files, per-folder views, date
  and size formats, 7-Zip menu, terminal, names in the navigation pane.
- **Views and previews:** video thumbnails and hover-to-play (local and network), pictures
  enlarged on hover, quick look (how pictures and videos fill the window, start volume, going
  round at the end of the folder, the ding), folder sizes in Details.
- **Copying:** speed limit, and how long a copy waits for a network drive that dropped.
- **Search:** search as you type; the index's refresh times, content size limit, storage
  (encrypted, memory only, plain) and what to skip.
- **Network drives:** defaults for new drives (folder, connect on first access, reconnect at
  startup, idle disconnect), where new network locations go (/mnt or home), offline copies
  (folder and how often they sync), and what happens when a drive fails (lock the empty
  folder, retry, unmount shares that stop responding).
- **System tray:** tray icon and style, close to tray, notifications, start at login.
- **Appearance:** Explorer's light/dark theme, app icon, icon theme, font, row height,
  accent colour, theme import.
- **Keyboard shortcuts:** the keys for every Explorer command.
- **Features:** an on/off switch for every feature, grouped by area, each with a short
  explanation; *Turn everything on/off* buttons. Everything is on by default.
- **Backup and sync:** **Back up to a file…** saves everything you tick in **one ZIP named
  after the computer** (`caracal-<host>-<date>.zip`): preferences, **appearance and theme**
  (Caracal's theme settings, the theme folder with custom icons, fonts and colours, and the
  icon pack when it's installed in your home folder), feature switches, keyboard shortcuts,
  backup jobs, pinned folders, folder views, saved searches, tags, network drives and
  locations (never passwords) and, on Linux with KDE Plasma or GNOME, the **desktop look**.
  **Restore from a file…** puts back the ticked parts: settings and theme files at once, then
  each network drive/location asks for its password, and the desktop look opens in Compare or
  apply. Older settings `.json` exports still restore. An optional **sync file** on a network
  drive keeps several computers' settings the same (same parts to tick; theme files and
  drives aren't synced). Window positions, open windows, recent files, what you've looked at
  and the search index always stay on each computer. Also **Desktop look** (below).

### Desktop look: make two computers look the same

Preferences → Backup and sync → **Desktop look** saves how the whole desktop looks — not
just Caracal — to one `.zip` file, and applies it on another computer. Works on KDE Plasma
and GNOME.

| | KDE Plasma | GNOME |
|---|---|---|
| Theme | global theme, colours, accent colour, Plasma style, application style, Kvantum theme, GTK apps theme, splash screen | GTK theme, light/dark, accent colour, shell theme |
| Icons and pointer | icon theme, mouse pointer and size | same |
| Window title bars | title bar theme, which buttons sit left/right, border size, theme options (Breeze/Aurorae/Klassy), double/middle-click actions | title bar theme, button layout, click actions |
| Fonts | all fonts, smoothing, forced DPI | fonts, smoothing, text scaling |
| Start menu, panel, wallpaper | start button image and text, wallpaper, optionally the whole panel layout | wallpaper, enabled extensions, extension settings (ArcMenu / Dash to Panel start button…) |
| Behaviour | single/double click, animation speed, window behaviour (focus, snapping, Alt+Tab, screen edges, effects) | animations |

- **Save this computer's look…** writes the file. With *Include themes and pictures from my
  home folder* (on by default) it also carries the icon packs, colour schemes, title bar
  themes, GTK/Kvantum themes and GNOME extensions you installed yourself, plus the wallpaper
  and start button image. Themes that came with the system are recorded by package name.
  `LOOK.md` inside the zip is a readable reference sheet of every setting.
- **Compare or apply a saved look…** lists each setting as *saved look / this computer*,
  ticks the ones that differ, and applies what you leave ticked (themes are installed into
  your home folder first; home-folder paths are adjusted to this user). Missing system themes
  get a ready `sudo dnf install …` line. *Copy as text* / *Save reference sheet…* give you the
  comparison to work from by hand. A look from a different desktop opens as reference only.
- The **whole panel layout** is never ticked by default: it replaces this computer's panels
  and restarts Plasma.
- Before applying, this computer's look is saved to
  `~/.local/share/caracal/look-backups/` (last 5 kept); **Undo last apply…** opens it.
- Some changes (fonts, GTK apps, newly copied GNOME extensions) fully show after logging out
  and back in. Switch: Preferences → Features → Tools → "Save and apply the desktop look".

Only one copy runs at a time. Launching Caracal again brings up the existing
window.

## Troubleshooting

- **Could not connect**: open *Show Details* in the error dialog to see the
  kernel's mount error. `mount error(13)` means the user name or password is
  wrong. `(112)` / `(115)` means the server is unreachable.
- Logs: `journalctl -u 'mnt-*.mount'`
- Check what Caracal wrote: `grep -l "Managed by Caracal" /etc/systemd/system/*.mount`

## Development

```bash
python3 -m unittest -v
```

```bash
PYTHONPATH=. python3 -m caracal
```

Caracal for Windows from source (on Windows, with Python 3.13 and
`pip install -r packaging/windows/requirements.txt`):

```bash
python -m caracal.win
```

`python -m caracal.win --smoke-test` opens every window offscreen and reports problems.
The Windows code lives in `caracal/win/` (drive letters, mapped drives, shell
integration, the installer updater, the entry point). Everything else is shared. Path
handling that must work on both systems goes through `caracal/paths.py`, and POSIX-only
calls go through `caracal/compat.py`.

`CARACAL_UNIT_DIR`, `CARACAL_FSTAB` and `CARACAL_HELPER` override paths
for testing the GUI. Packages are built by GitHub Actions
(`.github/workflows/release.yml`) when a `v*` tag is pushed. A manual run does
a test build only.

### Releasing

1. Bump the version in `caracal/__init__.py`, `packaging/caracal.spec`,
   `debian/changelog`, `data/com.spazcat.Caracal.metainfo.xml`, and add a
   `CHANGELOG.md` section. CI checks that they all match.
2. Push a `vX.Y` tag, or run the **Release** workflow manually with
   **publish** ticked (it creates the tag from the app version). The workflow
   builds the RPM and DEB, creates the GitHub Release with the changelog section
   as notes, and attaches the packages and `SHA256SUMS`. A second job on a Windows
   runner then builds `Caracal.exe` (PyInstaller) and the installer (Inno Setup),
   smoke-tests the built exe, uploads the installer to the same release, and adds it to
   `SHA256SUMS`. No Actions artifacts are used. A manual run without **publish** is a
   test build only.

## License

Apache License 2.0. Copyright 2026 Spazcat Enterprises. See `LICENSE`,
`NOTICE` and `THIRD_PARTY_LICENSES.md`.
