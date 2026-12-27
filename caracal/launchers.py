"""Desktop icons and start-menu folder shortcuts (Preferences → Desktop & Start menu).

Linux: launchers that open a place in Caracal, like a fresh Windows install's This PC,
Recycle Bin and user folders:

* on the desktop: ``caracal-<key>.desktop`` in your Desktop folder, executable so Plasma
  and GNOME run them without asking;
* in the start menu: ``com.spazcat.Caracal.Folder-<key>.desktop`` in
  ~/.local/share/applications, optionally gathered in a "Folders" category (a menu merge
  file plus a .directory). KDE keeps Favorites for the user, so pinning one there is a
  right-click → Add to Favorites.

Every file Caracal writes carries ``X-Caracal-Shortcut=<key>``, so only those are ever
changed or removed. Windows has its own settings for both (see ``windows_settings``).
"""

import os
import re
import shutil
import stat

from caracal import compat

MARK = "X-Caracal-Shortcut"
MENU_CATEGORY = "X-Caracal-Folders"
MENU_ID = "com.spazcat.Caracal.Folder-"

# key -> (name, what to open, Explorer icon slot, freedesktop icon names, on by default:
#         desktop, menu)
SHORTCUTS = {
    "thispc": ("This PC", "caracal:thispc", "this-pc", ["computer", "computer-laptop"],
               True, True),
    "home": ("Home folder", "~", "home", ["user-home", "go-home"], True, True),
    "downloads": ("Downloads", "xdg:DOWNLOAD", "downloads", ["folder-download",
                                                             "folder-downloads"], True, True),
    "documents": ("Documents", "xdg:DOCUMENTS", "documents", ["folder-documents"], False, True),
    "pictures": ("Pictures", "xdg:PICTURES", "pictures", ["folder-pictures", "folder-images"],
                 False, False),
    "music": ("Music", "xdg:MUSIC", "music", ["folder-music"], False, False),
    "videos": ("Videos", "xdg:VIDEOS", "videos", ["folder-videos"], False, False),
    "trash": ("Trash", "trash:", "trash", ["user-trash", "trash-empty"], True, True),
    "network": ("Network", "caracal:network", "network",
                ["network-workgroup", "folder-network"], False, False),
}
ORDER = ("thispc", "home", "downloads", "documents", "pictures", "music", "videos", "trash",
         "network")


def _home():
    return os.path.expanduser("~")


def desktop_dir():
    from caracal import cli
    return cli.xdg_dir("DESKTOP")


def apps_dir():
    return os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.join(_home(), ".local",
                                                                        "share"),
                        "applications")


def _data_dir():
    return os.path.dirname(apps_dir())


def menu_merge_file():
    cfg = os.environ.get("XDG_CONFIG_HOME") or os.path.join(_home(), ".config")
    return os.path.join(cfg, "menus", "applications-merged", "caracal-folders.menu")


def directory_file():
    return os.path.join(_data_dir(), "desktop-directories", "caracal-folders.directory")


def desktop_path(key):
    return os.path.join(desktop_dir(), "caracal-%s.desktop" % key)


def menu_path(key):
    return os.path.join(apps_dir(), MENU_ID + key + ".desktop")


# -- settings ----------------------------------------------------------------

def _bool(v, default):
    if v is None:
        return default
    return v if isinstance(v, bool) else str(v).lower() in ("true", "1")


def wanted(settings):
    """{"desktop": {key: bool}, "menu": {key: bool}, "category": bool, "icons": theme}."""
    out = {"desktop": {}, "menu": {}}
    for key in ORDER:
        d_def, m_def = SHORTCUTS[key][4], SHORTCUTS[key][5]
        out["desktop"][key] = _bool(settings.value("shortcuts/desktop_" + key), d_def)
        out["menu"][key] = _bool(settings.value("shortcuts/menu_" + key), m_def)
    out["category"] = _bool(settings.value("shortcuts/menu_category"), True)
    out["icons"] = str(settings.value("shortcuts/icons", "") or "")
    return out


def configured(settings):
    """True once the user has saved this page (Caracal adds nothing before that)."""
    return _bool(settings.value("shortcuts/configured"), False)


# -- icons -------------------------------------------------------------------

def _theme_dirs(theme):
    from PySide6.QtGui import QIcon
    from caracal.explorer import theme as xtheme
    bases = list(QIcon.themeSearchPaths()) + [xtheme.imported_icon_dir(),
                                               os.path.join(_home(), ".local", "share", "icons"),
                                               os.path.join(_home(), ".icons")]
    return [os.path.join(b, theme) for b in bases if os.path.isdir(os.path.join(b, theme))]


def find_theme_icon(theme, names):
    """The file of the first of `names` in icon theme `theme`: a scalable SVG if it has
    one, else its largest PNG. None if the theme has none of them."""
    for name in names:
        best, best_size = None, -1
        for root in _theme_dirs(theme):
            for dirpath, _dirs, files in os.walk(root):
                for ext, bonus in ((".svg", 10000), (".png", 0)):
                    if name + ext not in files:
                        continue
                    m = re.search(r"(\d+)(?:x\d+)?(?:@\d+x)?(?:/|$)",
                                  os.path.relpath(dirpath, root) + "/")
                    size = bonus + (int(m.group(1)) if m else 0)
                    if "symbolic" in dirpath:
                        size -= 20000
                    if size > best_size:
                        best, best_size = os.path.join(dirpath, name + ext), size
        if best:
            return best
    return None


def icon_for(key, icons=""):
    """What goes in a launcher's Icon=: Caracal's own picture for the slot (Settings →
    Explorer → Icons), else the file from the chosen icon theme (`icons`, "" = Caracal's
    Explorer icon theme), else the plain icon name for the desktop's theme."""
    _name, _target, slot, names, _d, _m = SHORTCUTS[key]
    try:
        from caracal.explorer import theme as xtheme
        custom = xtheme.custom_icon_file(slot)
        if custom:
            return custom
        if not icons:
            icons = str(xtheme.get().data.get("icon_theme") or "")
        if icons:
            found = find_theme_icon(icons, names)
            if found:
                return found
    except Exception:
        pass
    return names[0]


# -- launchers ---------------------------------------------------------------

def _command():
    """How launchers start Caracal: the installed command, else this Python."""
    exe = shutil.which("caracal")
    if exe:
        return "caracal"
    import sys
    return "%s -m caracal" % sys.executable


def _arg(target):
    # Exec= quoting (desktop entry spec): reserved characters inside double quotes
    if re.search(r'[\s"\'\\><~|&;$*?#()`]', target) and target != "~":
        target = '"%s"' % target.replace("\\", "\\\\").replace('"', '\\"') \
            .replace("`", "\\`").replace("$", "\\$")
    return target


def launcher_text(key, where, icons="", category=True):
    name, target, _slot, _names, _d, _m = SHORTCUTS[key]
    lines = ["[Desktop Entry]", "Type=Application", "Name=" + name,
             "Comment=Open %s in Caracal" % name,
             "Exec=%s --explorer %s" % (_command(), _arg(target)),
             "Icon=" + icon_for(key, icons), "Terminal=false",
             "StartupWMClass=caracal", "%s=%s" % (MARK, key)]
    if where == "menu":
        lines.append("Categories=%s;" % (MENU_CATEGORY if category
                                          else MENU_CATEGORY + ";System"))
        lines.append("Keywords=folder;%s;" % name.lower())
    return "\n".join(lines) + "\n"


def _is_ours(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return (MARK + "=") in fh.read()
    except (OSError, UnicodeDecodeError):
        return False


def _write(path, text, executable=False):
    """Write `path` unless a file that isn't Caracal's is there. True if it changed."""
    try:
        with open(path, encoding="utf-8") as fh:
            current = fh.read()
    except (OSError, UnicodeDecodeError):
        current = None
        if os.path.lexists(path):
            return False
    if current is not None and (MARK + "=") not in current:
        return False                 # the user's own file with this name: leave it
    changed = current != text
    if changed:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".caracal-tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp, path)
    if executable:
        mode = os.stat(path).st_mode
        if mode & 0o111 != 0o111:
            os.chmod(path, mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
            changed = True
    return changed


def _remove(path):
    if os.path.isfile(path) and _is_ours(path):
        os.remove(path)
        return True
    return False


def _trust(path):
    """GNOME's desktop asks before running a launcher unless it's marked trusted."""
    gio = shutil.which("gio")
    if gio:
        import subprocess
        try:
            subprocess.run([gio, "set", path, "metadata::trusted", "true"], timeout=5,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError):
            pass


MENU_XML = """<!DOCTYPE Menu PUBLIC "-//freedesktop//DTD Menu 1.0//EN"
 "http://www.freedesktop.org/standards/menu-spec/menu-1.0.dtd">
<!-- Written by Caracal (Preferences → Desktop & Start menu). -->
<Menu>
  <Name>Applications</Name>
  <Menu>
    <Name>Caracal Folders</Name>
    <Directory>caracal-folders.directory</Directory>
    <Include><Category>%s</Category></Include>
  </Menu>
</Menu>
""" % MENU_CATEGORY

DIRECTORY_TEXT = """[Desktop Entry]
Type=Directory
Name=Folders
Comment=This PC, Downloads, Trash and your other folders, opened in Caracal
Icon=folder
%s=category
""" % MARK


def apply(settings, refresh=True):
    """Make the desktop and start menu match Preferences. Returns (changed, errors)."""
    if compat.WINDOWS:
        return False, []
    want = wanted(settings)
    changed, errors = False, []
    any_menu = any(want["menu"].values())
    for key in ORDER:
        for where, path in (("desktop", desktop_path(key)), ("menu", menu_path(key))):
            try:
                if want[where][key]:
                    text = launcher_text(key, where, want["icons"], want["category"])
                    if _write(path, text, executable=(where == "desktop")):
                        changed = True
                        if where == "desktop":
                            _trust(path)
                elif _remove(path):
                    changed = True
            except OSError as exc:
                errors.append("%s: %s" % (path, exc.strerror or exc))
    try:
        if any_menu and want["category"]:
            changed |= _write(directory_file(), DIRECTORY_TEXT)
            mf = menu_merge_file()
            try:
                with open(mf, encoding="utf-8") as fh:
                    cur = fh.read()
            except OSError:
                cur = None
            if cur != MENU_XML and (cur is None or "Written by Caracal" in cur):
                os.makedirs(os.path.dirname(mf), exist_ok=True)
                with open(mf, "w", encoding="utf-8") as fh:
                    fh.write(MENU_XML)
                changed = True
        else:
            changed |= _remove(directory_file())
            mf = menu_merge_file()
            try:
                with open(mf, encoding="utf-8") as fh:
                    if "Written by Caracal" in fh.read():
                        fh.close()
                        os.remove(mf)
                        changed = True
            except OSError:
                pass
    except OSError as exc:
        errors.append(str(exc))
    if changed and refresh:
        _refresh_menu()
    return changed, errors


def remove_all():
    """Take away every launcher Caracal made (uninstall / reset)."""
    for key in ORDER:
        _remove(desktop_path(key))
        _remove(menu_path(key))
    _remove(directory_file())
    try:
        with open(menu_merge_file(), encoding="utf-8") as fh:
            ours = "Written by Caracal" in fh.read()
        if ours:
            os.remove(menu_merge_file())
    except OSError:
        pass


def _refresh_menu():
    """Plasma rebuilds its menu from ksycoca; GNOME notices on its own."""
    from PySide6.QtCore import QProcess
    for tool, args in (("update-desktop-database", [apps_dir()]), ("kbuildsycoca6", []),
                       ("kbuildsycoca5", [])):
        exe = shutil.which(tool)
        if exe:
            QProcess.startDetached(exe, args)
            if tool.startswith("kbuildsycoca"):
                break


# -- Windows -----------------------------------------------------------------

def windows_settings(which):
    """Open Windows' own settings: "desktop" = Desktop icon settings (This PC, Recycle Bin,
    user folder, Network), "start" = Start → Folders next to the power button."""
    import subprocess
    if which == "desktop":
        subprocess.Popen(["rundll32.exe", "shell32.dll,Control_RunDLL", "desk.cpl,,0"])
    else:
        os.startfile("ms-settings:personalization-start-places")   # noqa: E501 (Windows only)
