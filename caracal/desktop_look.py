# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
"""Desktop look: save how this computer's desktop looks (theme, colours, icons, mouse
pointer, fonts, title bar theme and buttons, start button image, wallpaper, panel layout)
to a file, and compare or apply that file on another computer.

KDE Plasma (config files under ~/.config) and GNOME (gsettings / dconf) are read. The file
is a ZIP holding look.json (the values), LOOK.md (a readable reference sheet) and, when
asked, copies of the themes installed in the home folder (icon packs, colour schemes,
Plasma styles, title bar themes, GTK themes, Kvantum themes, GNOME extensions) and of the
pictures it points at (wallpaper, start button image), so the next computer has them too.

The file holds values only: which settings exist, where they are written and which
commands apply them is decided here, never by the file. Paths in the home folder are
stored as {HOME}/… and put back under the importing user's home. Qt-free."""

import json
import os
import re
import shutil
import socket
import subprocess
import time
import zipfile
from dataclasses import dataclass

FORMAT = "caracal-look"
VERSION = 1
HOME_MARK = "{HOME}"
MAX_FILE_BYTES = 64 * 1024 * 1024      # pictures referenced by a setting
SECTIONS = ("Theme", "Icons and mouse pointer", "Window title bars", "Fonts",
            "Start menu, panel and wallpaper", "Behaviour")


# -- running things (tests replace these) ------------------------------------------------

def run(args, input=None, timeout=20):
    """(returncode, stdout). Never raises for a missing or failing program."""
    try:
        p = subprocess.run(args, input=input, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout
    except (OSError, subprocess.SubprocessError):
        return 127, ""


def which(name):
    return shutil.which(name)


def desktop(env=None):
    """'kde', 'gnome' or 'other' from XDG_CURRENT_DESKTOP."""
    env = os.environ if env is None else env
    cur = (env.get("XDG_CURRENT_DESKTOP") or env.get("DESKTOP_SESSION") or "").lower()
    if "kde" in cur or "plasma" in cur:
        return "kde"
    if "gnome" in cur or "unity" in cur or "ubuntu" in cur:
        return "gnome"
    return "other"


DESKTOP_NAMES = {"kde": "KDE Plasma", "gnome": "GNOME", "other": "another desktop"}


def os_name(path="/etc/os-release"):
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("PRETTY_NAME="):
                    return line.split("=", 1)[1].strip().strip('"')
    except OSError:
        pass
    return ""


# -- KDE config files --------------------------------------------------------------------

_GROUP_RE = re.compile(r"\[([^\]]*)\]")


def _base_key(k):
    """'Image[$e]' → 'Image' (KDE's flags and locale suffixes)."""
    return k.split("[", 1)[0].strip()


def kread(path):
    """{(group, …): {key: raw value}} of a KDE-style config file ({} when missing)."""
    out = {}
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
    except OSError:
        return out
    cur = ()
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("#") or s.startswith(";"):
            continue
        if s.startswith("["):
            cur = tuple(_GROUP_RE.findall(s))
            out.setdefault(cur, {})
            continue
        if "=" in s:
            k, v = s.split("=", 1)
            out.setdefault(cur, {})[_base_key(k)] = v.strip()
    return out


def kwrite(path, changes):
    """Write {(group, …): {key: value or None}} into a KDE-style config file, keeping every
    other line as it is. None removes the key."""
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            lines = fh.read().splitlines()
    except OSError:
        lines = []
    for grp, keys in changes.items():
        grp = tuple(grp)
        header = "".join("[%s]" % g for g in grp)
        start = None
        for i, line in enumerate(lines):
            s = line.strip()
            if s.startswith("[") and tuple(_GROUP_RE.findall(s)) == grp:
                start = i
                break
        if start is None:
            if any(v is not None for v in keys.values()):
                if lines and lines[-1].strip():
                    lines.append("")
                lines.append(header)
                lines += ["%s=%s" % (k, v) for k, v in keys.items() if v is not None]
            continue
        end = start + 1
        while end < len(lines) and not lines[end].strip().startswith("["):
            end += 1
        todo = dict(keys)
        for i in range(start + 1, end):
            s = lines[i].strip()
            if "=" not in s or s.startswith("#"):
                continue
            k = _base_key(s.split("=", 1)[0])
            if k in todo:
                v = todo.pop(k)
                lines[i] = None if v is None else "%s=%s" % (s.split("=", 1)[0].strip(), v)
        insert = end
        while insert > start + 1 and lines[insert - 1] is not None and not lines[insert - 1].strip():
            insert -= 1
        lines[insert:insert] = ["%s=%s" % (k, v) for k, v in todo.items() if v is not None]
        lines = [x for x in lines if x is not None]
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".caracal-tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    os.replace(tmp, path)


# -- what is saved -----------------------------------------------------------------------

@dataclass(frozen=True)
class Spec:
    id: str
    desktop: str
    section: str
    label: str
    keys: tuple = ()        # kde: (file, (group, …), key) — key "*" = the whole group
                            # gnome: (schema, key)
    asset: str = ""         # kind of theme the first value names
    tool: str = ""          # how it's applied besides writing keys
    files: tuple = ()       # whole files under ~/.config
    default: bool = True    # ticked when applying
    note: str = ""


_KG = "kdeglobals"
_DECO = ("org.kde.kdecoration2",)
SPECS = (
    # --- KDE Plasma
    Spec("kde.lookandfeel", "kde", "Theme", "Global theme", ((_KG, ("KDE",), "LookAndFeelPackage"),),
         asset="lookandfeel", tool="lookandfeel", default=False,
         note="Applying a global theme resets colours, icons and the rest; Caracal applies "
              "it first and then the other ticked settings on top."),
    Spec("kde.colors", "kde", "Theme", "Colours", ((_KG, ("General",), "ColorScheme"),),
         asset="colorscheme", tool="colorscheme"),
    Spec("kde.accent", "kde", "Theme", "Accent colour",
         ((_KG, ("General",), "AccentColor"), (_KG, ("General",), "accentColorFromWallpaper"),
          (_KG, ("General",), "LastUsedCustomAccentColor"))),
    Spec("kde.plasmastyle", "kde", "Theme", "Plasma style (panel and pop-ups)",
         (("plasmarc", ("Theme",), "name"),), asset="desktoptheme", tool="desktoptheme"),
    Spec("kde.appstyle", "kde", "Theme", "Application style", ((_KG, ("KDE",), "widgetStyle"),)),
    Spec("kde.kvantum", "kde", "Theme", "Kvantum theme",
         (("Kvantum/kvantum.kvconfig", ("General",), "theme"),), asset="kvantum"),
    Spec("kde.gtk", "kde", "Theme", "GTK apps theme",
         (("gtk-3.0/settings.ini", ("Settings",), "gtk-theme-name"),
          ("gtk-3.0/settings.ini", ("Settings",), "gtk-application-prefer-dark-theme"),
          ("gtk-4.0/settings.ini", ("Settings",), "gtk-theme-name"),
          ("gtk-4.0/settings.ini", ("Settings",), "gtk-application-prefer-dark-theme")),
         asset="gtktheme"),
    Spec("kde.splash", "kde", "Theme", "Splash screen",
         (("ksplashrc", ("KSplash",), "Theme"), ("ksplashrc", ("KSplash",), "Engine")),
         asset="lookandfeel"),
    Spec("kde.icons", "kde", "Icons and mouse pointer", "Icons", ((_KG, ("Icons",), "Theme"),),
         asset="icons", tool="icons"),
    Spec("kde.cursor", "kde", "Icons and mouse pointer", "Mouse pointer",
         (("kcminputrc", ("Mouse",), "cursorTheme"), ("kcminputrc", ("Mouse",), "cursorSize")),
         asset="icons", tool="cursor"),
    Spec("kde.deco", "kde", "Window title bars", "Title bar theme",
         (("kwinrc", _DECO, "library"), ("kwinrc", _DECO, "theme")), asset="aurorae", tool="kwin"),
    Spec("kde.buttons", "kde", "Window title bars", "Title bar buttons",
         (("kwinrc", _DECO, "ButtonsOnLeft"), ("kwinrc", _DECO, "ButtonsOnRight"),
          ("kwinrc", _DECO, "CloseOnDoubleClickOnMenu"), ("kwinrc", _DECO, "ShowToolTips")),
         tool="kwin"),
    Spec("kde.border", "kde", "Window title bars", "Window border size",
         (("kwinrc", _DECO, "BorderSize"), ("kwinrc", _DECO, "BorderSizeAuto")), tool="kwin"),
    Spec("kde.decoopts", "kde", "Window title bars", "Title bar theme options",
         files=("breezerc", "auroraerc", "klassyrc"), tool="kwin"),
    Spec("kde.titleactions", "kde", "Window title bars", "Title bar clicks",
         (("kwinrc", ("Windows",), "TitlebarDoubleClickCommand"),
          ("kwinrc", ("MouseBindings",), "CommandActiveTitlebar2"),
          ("kwinrc", ("MouseBindings",), "CommandActiveTitlebar3"),
          ("kwinrc", ("MouseBindings",), "CommandInactiveTitlebar2"),
          ("kwinrc", ("MouseBindings",), "CommandInactiveTitlebar3"),
          ("kwinrc", ("MouseBindings",), "CommandTitlebarWheel")), tool="kwin"),
    Spec("kde.fonts", "kde", "Fonts", "Fonts",
         ((_KG, ("General",), "font"), (_KG, ("General",), "fixed"),
          (_KG, ("General",), "smallestReadableFont"), (_KG, ("General",), "toolBarFont"),
          (_KG, ("General",), "menuFont"), (_KG, ("WM",), "activeFont")), tool="fonts"),
    Spec("kde.fontrender", "kde", "Fonts", "Font smoothing and size (DPI)",
         ((_KG, ("General",), "XftAntialias"), (_KG, ("General",), "XftHintStyle"),
          (_KG, ("General",), "XftSubPixel"), ("kcmfonts", ("General",), "forceFontDPI")),
         tool="fonts"),
    Spec("kde.starticon", "kde", "Start menu, panel and wallpaper", "Start button image",
         tool="starticon"),
    Spec("kde.startlabel", "kde", "Start menu, panel and wallpaper", "Start button text",
         tool="starticon"),
    Spec("kde.wallpaper", "kde", "Start menu, panel and wallpaper", "Desktop wallpaper",
         tool="wallpaper"),
    Spec("kde.panels", "kde", "Start menu, panel and wallpaper",
         "Whole panel layout (replaces this one's)",
         files=("plasma-org.kde.plasma.desktop-appletsrc", "plasmashellrc"), tool="panels",
         default=False,
         note="Copies the panels, their widgets and desktop widgets exactly. Plasma restarts; "
              "this computer's layout is kept in the backup taken before applying."),
    Spec("kde.singleclick", "kde", "Behaviour", "Single or double click to open",
         ((_KG, ("KDE",), "SingleClick"),), tool="notify"),
    Spec("kde.animation", "kde", "Behaviour", "Animation speed",
         ((_KG, ("KDE",), "AnimationDurationFactor"),), tool="notify"),
    Spec("kde.windows", "kde", "Behaviour",
         "Window behaviour (focus, snapping, Alt+Tab, screen edges, effects)",
         (("kwinrc", ("Windows",), "*"), ("kwinrc", ("Plugins",), "*"),
          ("kwinrc", ("TabBox",), "*"), ("kwinrc", ("ElectricBorders",), "*")), tool="kwin"),
    # --- GNOME
    Spec("gnome.gtk", "gnome", "Theme", "Applications theme (GTK)",
         (("org.gnome.desktop.interface", "gtk-theme"),), asset="gtktheme"),
    Spec("gnome.style", "gnome", "Theme", "Light or dark",
         (("org.gnome.desktop.interface", "color-scheme"),)),
    Spec("gnome.accent", "gnome", "Theme", "Accent colour",
         (("org.gnome.desktop.interface", "accent-color"),)),
    Spec("gnome.shelltheme", "gnome", "Theme", "Shell theme (User Themes extension)",
         (("org.gnome.shell.extensions.user-theme", "name"),), asset="gtktheme"),
    Spec("gnome.wmtheme", "gnome", "Window title bars", "Title bar theme",
         (("org.gnome.desktop.wm.preferences", "theme"),), asset="gtktheme"),
    Spec("gnome.icons", "gnome", "Icons and mouse pointer", "Icons",
         (("org.gnome.desktop.interface", "icon-theme"),), asset="icons"),
    Spec("gnome.cursor", "gnome", "Icons and mouse pointer", "Mouse pointer",
         (("org.gnome.desktop.interface", "cursor-theme"),
          ("org.gnome.desktop.interface", "cursor-size")), asset="icons"),
    Spec("gnome.buttons", "gnome", "Window title bars", "Title bar buttons",
         (("org.gnome.desktop.wm.preferences", "button-layout"),)),
    Spec("gnome.titleactions", "gnome", "Window title bars", "Title bar clicks",
         (("org.gnome.desktop.wm.preferences", "action-double-click-titlebar"),
          ("org.gnome.desktop.wm.preferences", "action-middle-click-titlebar"),
          ("org.gnome.desktop.wm.preferences", "action-right-click-titlebar"))),
    Spec("gnome.fonts", "gnome", "Fonts", "Fonts",
         (("org.gnome.desktop.interface", "font-name"),
          ("org.gnome.desktop.interface", "document-font-name"),
          ("org.gnome.desktop.interface", "monospace-font-name"),
          ("org.gnome.desktop.wm.preferences", "titlebar-font"))),
    Spec("gnome.fontrender", "gnome", "Fonts", "Font smoothing and text size",
         (("org.gnome.desktop.interface", "text-scaling-factor"),
          ("org.gnome.desktop.interface", "font-antialiasing"),
          ("org.gnome.desktop.interface", "font-hinting"))),
    Spec("gnome.wallpaper", "gnome", "Start menu, panel and wallpaper", "Desktop wallpaper",
         (("org.gnome.desktop.background", "picture-uri"),
          ("org.gnome.desktop.background", "picture-uri-dark"),
          ("org.gnome.desktop.background", "picture-options"),
          ("org.gnome.desktop.background", "primary-color"))),
    Spec("gnome.extensions", "gnome", "Start menu, panel and wallpaper", "Shell extensions",
         (("org.gnome.shell", "enabled-extensions"), ("org.gnome.shell", "disabled-extensions")),
         asset="gnomeext"),
    Spec("gnome.extsettings", "gnome", "Start menu, panel and wallpaper",
         "Extension settings (ArcMenu / Dash to Panel start button, panel…)", tool="dconf"),
    Spec("gnome.animation", "gnome", "Behaviour", "Animations",
         (("org.gnome.desktop.interface", "enable-animations"),)),
)
SPEC = {s.id: s for s in SPECS}

KICKOFF = ("org.kde.plasma.kickoff", "org.kde.plasma.kicker", "org.kde.plasma.kickerdash",
           "org.kde.plasma.simplemenu", "org.kde.plasma.kickoff.mobile")
APPLETSRC = "plasma-org.kde.plasma.desktop-appletsrc"
DCONF_EXT = "/org/gnome/shell/extensions/"

# where themes live: kind → ([user dirs], [system dirs], file suffix or "" for a folder)
_ASSET_DIRS = {
    "colorscheme": (["~/.local/share/color-schemes"], ["/usr/share/color-schemes"], ".colors"),
    "desktoptheme": (["~/.local/share/plasma/desktoptheme"], ["/usr/share/plasma/desktoptheme"], ""),
    "lookandfeel": (["~/.local/share/plasma/look-and-feel"], ["/usr/share/plasma/look-and-feel"], ""),
    "icons": (["~/.local/share/icons", "~/.icons"], ["/usr/share/icons"], ""),
    "gtktheme": (["~/.local/share/themes", "~/.themes"], ["/usr/share/themes"], ""),
    "aurorae": (["~/.local/share/aurorae/themes"], ["/usr/share/aurorae/themes"], ""),
    "kvantum": (["~/.config/Kvantum"], ["/usr/share/Kvantum"], ""),
    "gnomeext": (["~/.local/share/gnome-shell/extensions"], ["/usr/share/gnome-shell/extensions"], ""),
}
ASSET_NAMES = {"colorscheme": "colour scheme", "desktoptheme": "Plasma style",
               "lookandfeel": "global theme", "icons": "icon / pointer theme",
               "gtktheme": "GTK theme", "aurorae": "title bar theme", "kvantum": "Kvantum theme",
               "gnomeext": "extension"}
_SAFE_NAME = re.compile(r"^[^/\\\x00]{1,200}$")


def _safe_name(name):
    return bool(name) and bool(_SAFE_NAME.match(name)) and name not in (".", "..")


def _exp(p, home):
    return home + p[1:] if p.startswith("~") else p


def find_asset(kind, name, home):
    """(path, 'user' | 'system') of an installed theme, or (None, None)."""
    if kind not in _ASSET_DIRS or not _safe_name(name):
        return None, None
    users, systems, suffix = _ASSET_DIRS[kind]
    for scope, dirs in (("user", users), ("system", systems)):
        for d in dirs:
            p = os.path.join(_exp(d, home), name + suffix)
            if os.path.exists(p):
                return p, scope
    return None, None


def user_asset_dir(kind, home):
    return _exp(_ASSET_DIRS[kind][0][0], home)


def _asset_name(spec, value):
    """The theme name a setting's first value refers to, or '' when it's built in."""
    if not value:
        return ""
    if spec.asset == "aurorae":
        m = re.match(r"__aurorae__svg__(.+)$", value)
        return m.group(1) if m else ""
    if spec.id == "gnome.extensions":
        return ""          # handled per extension
    return _gv_str(value) if spec.desktop == "gnome" else value


def package_of(path):
    """The distro package that installed a system file, or ''."""
    if which("rpm"):
        rc, out = run(["rpm", "-qf", "--qf", "%{NAME}\n", path], timeout=10)
        if rc == 0 and out.strip() and "not owned" not in out:
            return out.split()[0]
    if which("dpkg"):
        rc, out = run(["dpkg", "-S", path], timeout=10)
        if rc == 0 and ":" in out:
            return out.split(":", 1)[0].split(",")[0].strip()
    return ""


# -- home folder paths -------------------------------------------------------------------

def rehome(v, home):
    """Stored form: this user's home → {HOME}."""
    if isinstance(v, str) and home:
        return v.replace("file://" + home + "/", "file://" + HOME_MARK + "/") \
                .replace(home + "/", HOME_MARK + "/")
    return v


def unhome(v, home):
    if isinstance(v, str):
        return v.replace(HOME_MARK, home)
    return v


def _file_of(v):
    """A local file path inside a value (path or file:// URI), or ''."""
    if not isinstance(v, str):
        return ""
    s = v.strip().strip("'\"")
    if s.startswith("file://"):
        s = s[7:]
    if s.startswith("/") or s.startswith(HOME_MARK + "/"):
        return s
    return ""


# -- GNOME -------------------------------------------------------------------------------

def _gv_str(v):
    """GVariant text 'Adwaita' → Adwaita (strings only; other values as they are)."""
    v = (v or "").strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
        return v[1:-1].replace("\\'", "'")
    return v


def gget(schema, key):
    rc, out = run(["gsettings", "get", schema, key], timeout=10)
    return out.strip() if rc == 0 else None


def dconf_dump(path=DCONF_EXT):
    rc, out = run(["dconf", "dump", path], timeout=15)
    return out if rc == 0 else None


# -- KDE special values ------------------------------------------------------------------

def _kde_start(cfg):
    """(icon, label) of the first start menu button in the panel layout."""
    for grp, keys in cfg.items():
        if len(grp) == 4 and grp[0] == "Containments" and grp[2] == "Applets" \
                and keys.get("plugin") in KICKOFF:
            gen = cfg.get(grp + ("Configuration", "General"), {})
            return gen.get("icon", ""), gen.get("menuLabel", "")
    return "", ""


def _kde_wallpaper(cfg):
    """(plugin, image) of the first desktop's wallpaper."""
    for grp, keys in sorted(cfg.items(), key=lambda kv: len(kv[0])):
        if len(grp) == 2 and grp[0] == "Containments" and "wallpaperplugin" in keys \
                and keys.get("formfactor", "0") in ("0", ""):
            plug = keys["wallpaperplugin"]
            img = cfg.get(grp + ("Wallpaper", plug, "General"), {}).get("Image", "")
            return plug, img
    return "", ""


# -- capture -----------------------------------------------------------------------------

def capture(home=None, env=None, packages=False):
    """This computer's desktop look as a profile dict (no files bundled yet)."""
    home = home or os.path.expanduser("~")
    env = os.environ if env is None else env
    dk = desktop(env)
    cfgdir = env.get("XDG_CONFIG_HOME") or os.path.join(home, ".config")
    prof = {"format": FORMAT, "version": VERSION, "saved": time.time(),
            "computer": socket.gethostname(), "desktop": dk,
            "desktop_name": DESKTOP_NAMES.get(dk, dk) + (
                " " + env.get("KDE_SESSION_VERSION", "") if dk == "kde" else ""),
            "os": os_name(), "home": home, "items": {}}
    if dk == "kde":
        _capture_kde(prof, home, cfgdir)
    elif dk == "gnome":
        _capture_gnome(prof, home)
    for item_id, it in prof["items"].items():
        spec = SPEC[item_id]
        for a in it.get("assets", []):
            path, scope = find_asset(a["kind"], a["name"], home)
            a["scope"] = scope or "missing"
            if packages and scope == "system":
                a["package"] = package_of(path)
        it["summary"] = summarize(spec, it)
    return prof


def _capture_kde(prof, home, cfgdir):
    cache = {}

    def cfg(name):
        if name not in cache:
            cache[name] = kread(os.path.join(cfgdir, name))
        return cache[name]

    for spec in SPECS:
        if spec.desktop != "kde":
            continue
        item = {}
        if spec.keys:
            vals = []
            for f, grp, key in spec.keys:
                g = cfg(f).get(grp, {})
                if key == "*":
                    for k, v in g.items():
                        vals.append([f, list(grp), k, rehome(v, home)])
                elif key in g:
                    vals.append([f, list(grp), key, rehome(g[key], home)])
            if not vals:
                continue
            item["values"] = vals
            # the theme is named by the first key (the title bar theme by "theme")
            want = ("theme",) if spec.asset == "aurorae" else (spec.keys[0][2],)
            hit = [v for v in vals if v[2] in want and v[0] == spec.keys[0][0]]
            name = _asset_name(spec, unhome(hit[0][3], home)) if hit else ""
            if spec.asset and name and name != "None":
                item["assets"] = [{"kind": spec.asset, "name": name}]
            if spec.id == "kde.kvantum" and cfg(_KG).get(("KDE",), {}).get("widgetStyle", "").lower() != "kvantum":
                item["inactive"] = True
        elif spec.files:
            got = {}
            for f in spec.files:
                p = os.path.join(cfgdir, f)
                if os.path.isfile(p):
                    got[f] = p
            if not got:
                continue
            item["files"] = got
        elif spec.tool == "starticon":
            icon, label = _kde_start(cfg(APPLETSRC))
            v = icon if spec.id == "kde.starticon" else label
            if not v:
                continue
            item["value"] = rehome(v, home)
        elif spec.tool == "wallpaper":
            plug, img = _kde_wallpaper(cfg(APPLETSRC))
            if not plug:
                continue
            item["value"] = rehome(img, home)
            item["plugin"] = plug
        else:
            continue
        _note_refs(item, home)
        prof["items"][spec.id] = item


def _capture_gnome(prof, home):
    for spec in SPECS:
        if spec.desktop != "gnome":
            continue
        item = {}
        if spec.keys:
            vals = []
            for schema, key in spec.keys:
                v = gget(schema, key)
                if v is not None:
                    vals.append([schema, key, rehome(v, home)])
            if not vals:
                continue
            item["values"] = vals
            if spec.id == "gnome.extensions":
                enabled = _gv_list(unhome(vals[0][2], home))
                item["assets"] = [{"kind": "gnomeext", "name": u} for u in enabled if _safe_name(u)]
            elif spec.asset:
                name = _asset_name(spec, unhome(vals[0][2], home))
                if name:
                    item["assets"] = [{"kind": spec.asset, "name": name}]
        elif spec.tool == "dconf":
            dump = dconf_dump()
            if not dump or not dump.strip():
                continue
            item["value"] = rehome(dump, home)
        else:
            continue
        _note_refs(item, home)
        prof["items"][spec.id] = item


def _gv_list(v):
    """GVariant string array text → list."""
    v = (v or "").strip()
    if v.startswith("@as"):
        v = v[3:].strip()
    return re.findall(r"'((?:[^'\\]|\\.)*)'", v)


_PIC = re.compile(r"\.(png|jpe?g|svgz?|webp|gif|bmp|ico|xpm|avif|jxl)$", re.I)


def _note_refs(item, home):
    """Pictures a setting points at (wallpaper, start button image…) that can be bundled."""
    vals = []
    if "value" in item:
        vals.append(item["value"])
        if item.get("value", "").count("\n"):
            vals += re.findall(r"'([^'\n]+)'", item["value"])
    for v in item.get("values", []):
        vals.append(v[-1])
    refs = []
    for v in vals:
        p = _file_of(unhome(v, home) if isinstance(v, str) else v)
        p = rehome(p, home) if p else p
        real = unhome(p, home) if p else ""
        if real and _PIC.search(real) and os.path.isfile(real) and real not in refs:
            refs.append(p)
    if refs:
        item["refs"] = refs


# -- readable values ---------------------------------------------------------------------

_KDE_BUTTONS = {"M": "Menu", "S": "On all desktops", "H": "Help", "I": "Minimize",
                "A": "Maximize", "X": "Close", "F": "Keep above", "B": "Keep below",
                "L": "Shade", "N": "App menu", "_": "Space"}
_BORDER = {"None": "No borders", "NoSides": "No side borders", "Tiny": "Tiny", "Normal": "Normal",
           "Large": "Large", "VeryLarge": "Very large", "Huge": "Huge", "VeryHuge": "Very huge",
           "Oversized": "Oversized"}


def _font(v):
    parts = (v or "").split(",")
    if len(parts) >= 2 and parts[1]:
        style = parts[-1] if len(parts) > 10 and not parts[-1].isdigit() else ""
        return "%s %s%s" % (parts[0], parts[1].split(".")[0] if parts[1].endswith(".0") else parts[1],
                            (" " + style) if style else "")
    return v or ""


def _vals(item):
    return {tuple(v[:-1])[-1]: v[-1] for v in item.get("values", [])}


def summarize(spec, item):
    """One line a person can read: what this setting is set to."""
    vals = _vals(item)
    first = item["values"][0][-1] if item.get("values") else item.get("value", "")
    if spec.desktop == "gnome":
        vals = {k: _gv_str(v) for k, v in vals.items()}
        first = _gv_str(first) if spec.tool != "dconf" else first
    if spec.id == "kde.buttons":
        def dec(s):
            return ", ".join(_KDE_BUTTONS.get(c, c) for c in (s or "")) or "none"
        return "Left: %s · Right: %s" % (dec(vals.get("ButtonsOnLeft", "MS")),
                                         dec(vals.get("ButtonsOnRight", "HIAX")))
    if spec.id == "gnome.buttons":
        left, _s, right = first.partition(":")
        return "Left: %s · Right: %s" % (left.replace(",", ", ") or "none",
                                         right.replace(",", ", ") or "none")
    if spec.id == "kde.border":
        if vals.get("BorderSizeAuto", "true") == "true":
            return "Set by the theme"
        return _BORDER.get(vals.get("BorderSize", "Normal"), vals.get("BorderSize", ""))
    if spec.id == "kde.deco":
        theme = vals.get("theme", "")
        m = re.match(r"__aurorae__svg__(.+)$", theme)
        if m:
            return m.group(1) + " (Aurorae)"
        return theme or vals.get("library", "").replace("org.kde.", "").title()
    if spec.id in ("kde.fonts", "gnome.fonts"):
        f = vals.get("font") or vals.get("font-name") or first
        extra = vals.get("fixed") or vals.get("monospace-font-name")
        out = _font(f) if spec.desktop == "kde" else f
        if extra:
            out += " · fixed: " + (_font(extra) if spec.desktop == "kde" else extra)
        return out
    if spec.id == "kde.cursor":
        return "%s%s" % (vals.get("cursorTheme", "breeze_cursors"),
                         (", size %s" % vals["cursorSize"]) if vals.get("cursorSize") else "")
    if spec.id == "gnome.cursor":
        return "%s%s" % (vals.get("cursor-theme", ""),
                         (", size %s" % vals["cursor-size"]) if vals.get("cursor-size") else "")
    if spec.id == "kde.accent":
        if vals.get("accentColorFromWallpaper") == "true":
            return "From the wallpaper"
        c = vals.get("AccentColor", "")
        return ("RGB " + c) if c else "From the colour scheme"
    if spec.id == "gnome.extensions":
        on = _gv_list(first)
        return "%d on: %s" % (len(on), ", ".join(u.split("@")[0] for u in on)) if on else "none on"
    if spec.id == "gnome.extsettings":
        return "%d extension(s) configured" % len(re.findall(r"^\[", first or "", re.M))
    if spec.id == "kde.wallpaper":
        if item.get("plugin") and item["plugin"] != "org.kde.image":
            return item["plugin"].replace("org.kde.", "")
        return _short_path(first)
    if spec.id == "gnome.wallpaper":
        return _short_path(_file_of(vals.get("picture-uri", "")) or vals.get("picture-uri", ""))
    if spec.id == "kde.starticon":
        return _short_path(first) if _file_of(first) else first
    if spec.files:
        return ", ".join(sorted(item.get("files", {})))
    if spec.id == "kde.windows":
        return "%d settings" % len(item.get("values", []))
    if spec.id == "kde.singleclick":
        return "Single click" if first == "true" else "Double click"
    if spec.id == "kde.fontrender":
        bits = []
        if vals.get("XftAntialias"):
            bits.append("smoothing " + ("on" if vals["XftAntialias"] == "true" else "off"))
        if vals.get("XftHintStyle"):
            bits.append(vals["XftHintStyle"].replace("hint", "hinting "))
        if vals.get("forceFontDPI") and vals["forceFontDPI"] != "0":
            bits.append("%s DPI" % vals["forceFontDPI"])
        return ", ".join(bits) or "default"
    if len(vals) > 1:
        return ", ".join("%s: %s" % (k, v) for k, v in vals.items())
    return first if first not in (None, "") else "(empty)"


def _short_path(p):
    p = _file_of(p) or p or ""
    return p.replace(HOME_MARK, "~")


# -- saving ------------------------------------------------------------------------------

def _walk_size(path):
    total = 0
    if os.path.isfile(path):
        return os.path.getsize(path)
    for root, _dirs, files in os.walk(path):
        for f in files:
            fp = os.path.join(root, f)
            if not os.path.islink(fp):
                try:
                    total += os.path.getsize(fp)
                except OSError:
                    pass
    return total


def bundle_size(prof, home=None):
    """Bytes the themes in the home folder add to a saved look."""
    home = home or prof.get("home") or os.path.expanduser("~")
    total = 0
    for it in prof["items"].values():
        for a in it.get("assets", []):
            if a.get("scope") == "user":
                p, _s = find_asset(a["kind"], a["name"], home)
                if p:
                    total += _walk_size(p)
    return total


def save(prof, path, bundle=True, progress=None):
    """Write a profile to a look file. With bundle, themes from the home folder and the
    pictures the settings point at go in too. Returns the file's size."""
    home = prof.get("home") or os.path.expanduser("~")
    out = json.loads(json.dumps({k: v for k, v in prof.items() if k != "items"}))
    out.pop("home", None)
    out["items"] = {}
    tmp = path + ".tmp"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        for item_id, it in prof["items"].items():
            o = {k: v for k, v in it.items() if k not in ("files", "refs", "assets")}
            if it.get("files"):
                o["files"] = {}
                for name, src in it["files"].items():
                    arc = "files/%s/%s" % (item_id, name)
                    try:
                        with open(src, encoding="utf-8", errors="replace") as fh:
                            z.writestr(arc, rehome(fh.read(), home))
                        o["files"][name] = arc
                    except OSError:
                        pass
            if it.get("refs"):
                o["refs"] = []
                for ref in it["refs"]:
                    r = {"path": ref}
                    real = unhome(ref, home)
                    if bundle and os.path.isfile(real) and os.path.getsize(real) <= MAX_FILE_BYTES:
                        arc = "pictures/%s/%s" % (item_id, os.path.basename(real))
                        z.write(real, arc)
                        r["bundled"] = arc
                    o["refs"].append(r)
            if it.get("assets"):
                o["assets"] = []
                for a in it["assets"]:
                    a = dict(a)
                    if bundle and a.get("scope") == "user":
                        src, _s = find_asset(a["kind"], a["name"], home)
                        if src:
                            if progress:
                                progress("Adding %s %s…" % (ASSET_NAMES.get(a["kind"], ""), a["name"]))
                            a["bundled"] = _zip_asset(z, src, "assets/%s/%s" % (a["kind"], a["name"]))
                    o["assets"].append(a)
            out["items"][item_id] = o
        z.writestr("look.json", json.dumps(out, indent=1, sort_keys=True))
        z.writestr("LOOK.md", reference(out))
    os.replace(tmp, path)
    return os.path.getsize(path)


def _zip_asset(z, src, arc):
    """Put a theme file or folder in the ZIP; symlinks inside it are listed in
    .caracal-links.json (relative targets only). Returns the archive path."""
    if os.path.isfile(src):
        arc = arc + os.path.splitext(src)[1]
        z.write(src, arc)
        return arc
    links = {}
    for root, dirs, files in os.walk(src):
        for name in dirs + files:
            fp = os.path.join(root, name)
            rel = os.path.relpath(fp, src)
            if os.path.islink(fp):
                t = os.readlink(fp)
                if not os.path.isabs(t):
                    links[rel] = t
                if name in dirs:
                    dirs.remove(name)
            elif name in files:
                try:
                    z.write(fp, arc + "/" + rel)
                except OSError:
                    pass
    if links:
        z.writestr(arc + "/.caracal-links.json", json.dumps(links))
    return arc


def load(path):
    """Read a look file: (profile, ZipFile or None). A bare look.json works too."""
    if zipfile.is_zipfile(path):
        z = zipfile.ZipFile(path)
        try:
            prof = json.loads(z.read("look.json").decode("utf-8"))
        except KeyError:
            z.close()
            raise ValueError("not a Caracal desktop look file")
    else:
        with open(path, encoding="utf-8") as fh:
            prof = json.load(fh)
        z = None
    if not isinstance(prof, dict) or prof.get("format") != FORMAT or \
            not isinstance(prof.get("items"), dict):
        if z:
            z.close()
        raise ValueError("not a Caracal desktop look file")
    prof["items"] = {k: v for k, v in prof["items"].items() if k in SPEC and isinstance(v, dict)}
    return prof, z


# -- comparing ---------------------------------------------------------------------------

SAME, DIFFERENT, ONLY_THERE, ONLY_HERE, OTHER_DESKTOP = (
    "same", "different", "only there", "only here", "other desktop")


def _comparable(it):
    if "values" in it:
        return sorted(json.dumps(v) for v in it["values"])
    if "value" in it:
        return it["value"]
    if "files" in it:
        return sorted(it["files"])
    return None


def compare(saved, here, home=None, zf=None):
    """Rows for every setting in either profile, in SPECS order: dicts with id, section,
    label, there, here, status, needs (themes this computer lacks and the file doesn't
    bring: [(kind, name, package)]), applicable, default."""
    home = home or os.path.expanduser("~")
    same_desktop = saved.get("desktop") == here.get("desktop")
    rows = []
    for spec in SPECS:
        a = saved["items"].get(spec.id)
        b = here["items"].get(spec.id) if spec.desktop == here.get("desktop") else None
        if a is None and b is None:
            continue
        row = {"id": spec.id, "section": spec.section, "label": spec.label,
               "there": summarize(spec, a) if a else "", "here": summarize(spec, b) if b else "",
               "needs": [], "note": spec.note}
        if a is None:
            row["status"] = ONLY_HERE
        elif not same_desktop or spec.desktop != here.get("desktop"):
            row["status"] = OTHER_DESKTOP
        elif b is None:
            row["status"] = ONLY_THERE
        elif spec.files:
            row["status"] = DIFFERENT if not _files_equal(a, b, zf, home) else SAME
        else:
            row["status"] = SAME if _comparable(a) == _comparable(b) else DIFFERENT
        if a:
            for asset in a.get("assets", []):
                if find_asset(asset["kind"], asset["name"], home)[0] is None and not asset.get("bundled"):
                    row["needs"].append((asset["kind"], asset["name"], asset.get("package", "")))
        row["applicable"] = row["status"] in (DIFFERENT, ONLY_THERE)
        row["default"] = row["applicable"] and spec.default and not (a or {}).get("inactive")
        rows.append(row)
    return rows


def _files_equal(a, b, zf, home):
    if not zf:
        return False
    for name, arc in a.get("files", {}).items():
        try:
            theirs = unhome(zf.read(arc).decode("utf-8", "replace"), home)
            with open(b["files"].get(name, ""), encoding="utf-8", errors="replace") as fh:
                if fh.read() != theirs:
                    return False
        except (KeyError, OSError):
            return False
    return set(a.get("files", {})) == set(b.get("files", {}))


def reference(prof, rows=None):
    """A Markdown reference sheet of a profile (and, with rows, how this computer differs)."""
    when = time.strftime("%Y-%m-%d %H:%M", time.localtime(prof.get("saved", 0) or 0))
    out = ["# Desktop look of %s" % (prof.get("computer") or "a computer"), "",
           "%s · %s · saved %s by Caracal" % (prof.get("desktop_name", ""), prof.get("os", ""), when),
           ""]
    by_id = {r["id"]: r for r in rows or []}
    for section in SECTIONS:
        lines = []
        for spec in SPECS:
            it = prof["items"].get(spec.id)
            if spec.section != section or not it:
                continue
            line = "- **%s:** %s" % (spec.label, summarize(spec, it))
            for a in it.get("assets", []):
                if a.get("scope") == "system" and a.get("package"):
                    line += " — package `%s`" % a["package"]
                elif a.get("scope") == "user":
                    line += " — installed in the home folder%s" % (
                        " (included)" if a.get("bundled") else "")
            r = by_id.get(spec.id)
            if r and r["status"] == DIFFERENT:
                line += " — *this computer: %s*" % r["here"]
            elif r and r["status"] == SAME:
                line += " — same here"
            lines.append(line)
        if lines:
            out += ["## " + section, ""] + lines + [""]
    if prof.get("desktop") == "kde":
        out += ["Set these in System Settings → Colours & Themes, Window Management → "
                "Window Decorations, Text & Fonts; right-click the start button → Configure "
                "Application Launcher for its image.", ""]
    elif prof.get("desktop") == "gnome":
        out += ["Set these in GNOME Tweaks / Settings → Appearance, and the Extensions app.", ""]
    return "\n".join(out)


# -- applying ----------------------------------------------------------------------------

def backup_dir(home=None):
    return os.path.join(home or os.path.expanduser("~"), ".local/share/caracal/look-backups")


def backups(home=None):
    d = backup_dir(home)
    try:
        names = sorted(n for n in os.listdir(d) if n.endswith(".zip"))
    except OSError:
        return []
    return [os.path.join(d, n) for n in reversed(names)]


def make_backup(home=None, env=None, keep=5):
    """Save this computer's look (without theme copies) before changing it."""
    home = home or os.path.expanduser("~")
    d = backup_dir(home)
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, "before-%s.zip" % time.strftime("%Y%m%d-%H%M%S"))
    n = 1
    while os.path.exists(path):
        n += 1
        path = os.path.join(d, "before-%s-%d.zip" % (time.strftime("%Y%m%d-%H%M%S"), n))
    save(capture(home, env), path, bundle=False)
    for old in backups(home)[keep:]:
        try:
            os.remove(old)
        except OSError:
            pass
    return path


def install_asset(zf, asset, home):
    """Unpack a bundled theme into the home folder unless one by that name exists.
    Returns the path, or None."""
    kind, name, arc = asset.get("kind"), asset.get("name"), asset.get("bundled")
    if kind not in _ASSET_DIRS or not _safe_name(name) or not arc or zf is None:
        return None
    if find_asset(kind, name, home)[0]:
        return None
    base = user_asset_dir(kind, home)
    suffix = _ASSET_DIRS[kind][2]
    if suffix:
        dest = os.path.join(base, name + suffix)
        os.makedirs(base, exist_ok=True)
        with zf.open(arc) as src, open(dest, "wb") as dst:
            shutil.copyfileobj(src, dst)
        return dest
    dest = os.path.join(base, name)
    root = os.path.realpath(dest)
    prefix = arc.rstrip("/") + "/"
    links = {}
    for info in zf.infolist():
        if not info.filename.startswith(prefix) or info.is_dir():
            continue
        rel = info.filename[len(prefix):]
        if rel == ".caracal-links.json":
            try:
                links = json.loads(zf.read(info).decode("utf-8"))
            except ValueError:
                links = {}
            continue
        target = os.path.realpath(os.path.join(dest, rel))
        if not target.startswith(root + os.sep):
            continue
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with zf.open(info) as src, open(target, "wb") as dst:
            shutil.copyfileobj(src, dst)
    for rel, t in (links if isinstance(links, dict) else {}).items():
        lp = os.path.join(dest, rel)
        if os.path.isabs(str(t)) or not os.path.realpath(lp).startswith(root + os.sep):
            continue
        resolved = os.path.realpath(os.path.join(os.path.dirname(lp), str(t)))
        if not resolved.startswith(root + os.sep) or os.path.lexists(lp):
            continue
        os.makedirs(os.path.dirname(lp), exist_ok=True)
        try:
            os.symlink(str(t), lp)
        except OSError:
            pass
    return dest if os.path.isdir(dest) else None


def place_ref(zf, ref, home):
    """Make sure a picture a setting points at exists here: (stored path → real path).
    Files from outside the home folder that are missing here go to
    ~/.local/share/caracal/look-files/."""
    want = unhome(ref.get("path", ""), home)
    if not want or os.path.isfile(want) or not ref.get("bundled") or zf is None:
        return ref.get("path", ""), want
    if not want.startswith(home + "/"):
        want = os.path.join(home, ".local/share/caracal/look-files", os.path.basename(want))
    if not _safe_name(os.path.basename(want)):
        return ref.get("path", ""), ""
    os.makedirs(os.path.dirname(want), exist_ok=True)
    try:
        with zf.open(ref["bundled"]) as src, open(want, "wb") as dst:
            shutil.copyfileobj(src, dst)
    except (KeyError, OSError):
        return ref.get("path", ""), ""
    return ref.get("path", ""), want


def _subst(v, moved, home):
    """A stored value with {HOME} filled in and moved pictures pointed at their new place."""
    v = unhome(v, home)
    for old, new in moved.items():
        old = unhome(old, home)
        if old != new and new:
            v = v.replace(old, new)
    return v


def _tool(*names):
    for n in names:
        if os.path.isabs(n):
            if os.access(n, os.X_OK):
                return n
        else:
            p = which(n)
            if p:
                return p
    return None


def _changeicons():
    import glob
    cands = ["/usr/libexec/plasma-changeicons", "/usr/lib/libexec/plasma-changeicons"]
    cands += glob.glob("/usr/lib/*/libexec/plasma-changeicons")
    return _tool(*cands)


def _plasma_script(js):
    return run(["dbus-send", "--session", "--print-reply", "--dest=org.kde.plasmashell",
                "/PlasmaShell", "org.kde.PlasmaShell.evaluateScript", "string:" + js])[0] == 0


def _kde_notify(kinds):
    """Tell running KDE apps to reload (KGlobalSettings change types)."""
    for t in sorted(kinds):
        run(["dbus-send", "--session", "--type=signal", "/KGlobalSettings",
             "org.kde.KGlobalSettings.notifyChange", "int32:%d" % t, "int32:0"])


def apply(saved, zf, ids, home=None, env=None, backup=True, log=None):
    """Apply the chosen settings of a saved look to this computer. Installs bundled themes
    and pictures first. Returns (applied ids, messages)."""
    home = home or os.path.expanduser("~")
    env = os.environ if env is None else env
    cfgdir = env.get("XDG_CONFIG_HOME") or os.path.join(home, ".config")
    here = desktop(env)
    msgs = []

    def say(m):
        msgs.append(m)
        if log:
            log(m)

    ids = [i for i in ids if i in saved["items"] and SPEC[i].desktop == here]
    if not ids:
        return [], ["Nothing to apply on this desktop."]
    if backup:
        try:
            say("Saved this computer's look first: %s" % make_backup(home, env))
        except OSError as exc:
            say("Couldn't save a backup first (%s)." % exc)
    order = sorted(ids, key=lambda i: (i != "kde.lookandfeel", i == "kde.panels",
                                       [s.id for s in SPECS].index(i)))
    moved = {}
    for i in order:
        it = saved["items"][i]
        for a in it.get("assets", []):
            p = install_asset(zf, a, home)
            if p:
                say("Installed %s “%s”." % (ASSET_NAMES.get(a["kind"], "theme"), a["name"]))
        for ref in it.get("refs", []):
            old, new = place_ref(zf, ref, home)
            if new:
                moved[old] = new
    done = []
    notify, kwin = set(), False
    panels = "kde.panels" in order
    for i in order:
        spec, it = SPEC[i], saved["items"][i]
        try:
            if here == "kde":
                ok, n, k = _apply_kde(spec, it, zf, home, cfgdir, moved, panels, say)
                notify |= n
                kwin = kwin or k
            else:
                ok = _apply_gnome(spec, it, home, moved, say)
        except OSError as exc:
            ok = False
            say("%s: %s" % (spec.label, exc))
        if ok:
            done.append(i)
    if notify:
        _kde_notify(notify)
    if kwin:
        run(["dbus-send", "--session", "--type=signal", "/KWin", "org.kde.KWin.reloadConfig"])
    return done, msgs


def _write_values(it, cfgdir, home, moved, skip=()):
    per_file = {}
    for f, grp, key, v in it.get("values", []):
        if key in skip:
            continue
        if ".." in f.split("/") or f.startswith("/"):
            continue
        per_file.setdefault(f, {}).setdefault(tuple(grp), {})[key] = _subst(v, moved, home)
    for f, changes in per_file.items():
        kwrite(os.path.join(cfgdir, f), changes)
    return bool(per_file)


def _apply_kde(spec, it, zf, home, cfgdir, moved, panels, say):
    """(applied?, KGlobalSettings change types to send, reconfigure KWin?)"""
    vals = {v[2]: _subst(v[3], moved, home) for v in it.get("values", [])}
    first = _subst(it["values"][0][3], moved, home) if it.get("values") else ""
    t = spec.tool
    if t == "lookandfeel":
        exe = _tool("plasma-apply-lookandfeel", "lookandfeeltool")
        if exe and run([exe, "-a", first], timeout=60)[0] == 0:
            return True, set(), True
        _write_values(it, cfgdir, home, moved)
        say("Global theme set; it shows fully after logging out and back in.")
        return True, {0, 2}, True
    if t == "colorscheme":
        exe = _tool("plasma-apply-colorscheme")
        if exe and run([exe, first])[0] == 0:
            return True, set(), False
        _write_values(it, cfgdir, home, moved)
        say("Colours: set; log out and back in to see them everywhere.")
        return True, {0}, False
    if t == "desktoptheme":
        exe = _tool("plasma-apply-desktoptheme")
        if exe and run([exe, first])[0] == 0:
            return True, set(), False
        _write_values(it, cfgdir, home, moved)
        return True, set(), False
    if t == "cursor":
        exe = _tool("plasma-apply-cursortheme")
        args = [first] + (["--size", vals["cursorSize"]] if vals.get("cursorSize") else [])
        if exe and run([exe] + args)[0] == 0:
            return True, set(), False
        _write_values(it, cfgdir, home, moved)
        return True, {5}, False
    if t == "icons":
        exe = _changeicons()
        if exe and run([exe, first])[0] == 0:
            return True, set(), False
        _write_values(it, cfgdir, home, moved)
        run(["dbus-send", "--session", "--type=signal", "/KIconLoader",
             "org.kde.KIconLoader.iconChanged", "int32:0"])
        return True, set(), False
    if t == "starticon":
        if panels:
            return True, set(), False      # the panel files carry it
        key = "icon" if spec.id == "kde.starticon" else "menuLabel"
        val = _subst(it.get("value", ""), moved, home)
        js = ("var t=%s;panels().forEach(function(p){p.widgets().forEach(function(w){"
              "if(t.indexOf(w.type)>=0){w.currentConfigGroup=['General'];w.writeConfig(%s,%s);"
              "w.reloadConfig();}});});") % (json.dumps(list(KICKOFF)), json.dumps(key), json.dumps(val))
        if _plasma_script(js):
            return True, set(), False
        say("Start button: Plasma didn't answer; right-click the start button → Configure "
            "Application Launcher and choose the image by hand.")
        return False, set(), False
    if t == "wallpaper":
        if panels:
            return True, set(), False
        img = _file_of(_subst(it.get("value", ""), moved, home))
        if it.get("plugin", "org.kde.image") != "org.kde.image" or not img:
            say("Wallpaper: it's a %s there; set it by hand." % it.get("plugin", "slideshow"))
            return False, set(), False
        if not os.path.isfile(img):
            say("Wallpaper: %s isn't on this computer." % img)
            return False, set(), False
        exe = _tool("plasma-apply-wallpaperimage")
        if exe and run([exe, img])[0] == 0:
            return True, set(), False
        js = ("desktops().forEach(function(d){d.wallpaperPlugin='org.kde.image';"
              "d.currentConfigGroup=['Wallpaper','org.kde.image','General'];"
              "d.writeConfig('Image',%s);});") % json.dumps("file://" + img)
        return _plasma_script(js), set(), False
    if t == "panels":
        return _apply_panels(it, zf, home, cfgdir, moved, say), set(), False
    if spec.files:
        for name, arc in it.get("files", {}).items():
            if name not in spec.files or zf is None:
                continue
            text = _subst(zf.read(arc).decode("utf-8", "replace"), moved, home)
            _write_text(os.path.join(cfgdir, name), text)
        return True, set(), spec.tool == "kwin"
    _write_values(it, cfgdir, home, moved)
    notify = {"fonts": {1}, "notify": {3}}.get(t, set())
    if spec.id == "kde.appstyle":
        notify = {2}
    if spec.id == "kde.accent":
        notify = {0}
    if spec.id == "kde.gtk":
        _sync_gtk_gsettings(vals)
    return True, notify, t == "kwin"


def _sync_gtk_gsettings(vals):
    """KDE's GTK theme setting is mirrored into gsettings for GTK 4 / libadwaita apps."""
    name = vals.get("gtk-theme-name")
    if name and which("gsettings"):
        run(["gsettings", "set", "org.gnome.desktop.interface", "gtk-theme", name])


def _write_text(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".caracal-tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(tmp, path)


def _apply_panels(it, zf, home, cfgdir, moved, say):
    if zf is None or not it.get("files"):
        return False
    stopped = run(["systemctl", "--user", "stop", "plasma-plasmashell.service"], timeout=30)[0] == 0
    if not stopped:
        exe = _tool("kquitapp6", "kquitapp5")
        if exe:
            run([exe, "plasmashell"], timeout=30)
    for name, arc in it["files"].items():
        if name in SPEC["kde.panels"].files:
            _write_text(os.path.join(cfgdir, name),
                        _subst(zf.read(arc).decode("utf-8", "replace"), moved, home))
    if stopped:
        run(["systemctl", "--user", "start", "plasma-plasmashell.service"], timeout=30)
    else:
        exe = _tool("kstart6", "kstart5", "kstart")
        try:
            subprocess.Popen([exe, "plasmashell"] if exe else ["plasmashell"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True)
        except OSError:
            say("Panels: start Plasma again by logging out and back in.")
    say("Panels: Plasma restarted with the saved layout.")
    return True


def _apply_gnome(spec, it, home, moved, say):
    if spec.tool == "dconf":
        val = _subst(it.get("value", ""), moved, home)
        rc, _o = run(["dconf", "load", DCONF_EXT], input=val, timeout=30)
        if rc != 0:
            say("Extension settings: dconf couldn't load them.")
        return rc == 0
    ok = True
    for schema, key, v in it.get("values", []):
        if not re.match(r"^[A-Za-z0-9_.-]+$", schema) or not re.match(r"^[A-Za-z0-9_-]+$", key):
            continue
        rc, _o = run(["gsettings", "set", schema, key, _subst(v, moved, home)])
        if rc != 0:
            ok = False
            say("%s: couldn't set %s (is the extension or schema installed?)." % (spec.label, key))
    if spec.id == "gnome.extensions" and ok:
        say("Extensions: newly copied ones start after logging out and back in.")
    return ok


def text_of(prof, rows=None):
    """Plain text for the clipboard."""
    return reference(prof, rows)


def asset_hint(needs):
    """'Install: sudo dnf install X Y' style advice for missing themes."""
    pkgs = sorted({p for _k, _n, p in needs if p})
    names = ["%s %s" % (ASSET_NAMES.get(k, k), n) for k, n, p in needs if not p]
    out = []
    if pkgs:
        mgr = "dnf" if which("dnf") or not which("apt") else "apt"
        out.append("sudo %s install %s" % (mgr, " ".join(pkgs)))
    if names:
        out.append("Not on this computer and not in the file: " + ", ".join(names) +
                   " (get them from System Settings → Get New…, or save the look again with "
                   "themes included).")
    return out


