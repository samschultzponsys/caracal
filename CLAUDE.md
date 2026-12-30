# Working rules

These are my defaults. Apply each one only where it fits the project type (e.g. UI/auth rules don't apply to a CLI script). Project Notes at the bottom override anything here.

## How I work
- I use the GitHub web UI only. No local git or CLI. Commit and push your changes yourself to `main` as soon as they're ready. If pushing to `main` is blocked, open a PR instead. Never tell me to run git commands.
- Keep answers direct and concise. Ask before big structural changes.
- At the start of a new project, ask me: which host it runs on and what bind storage path to use. Record both in Project Notes.

## Platforms
- Targets, where relevant to the project: Windows, Android, Fedora, Debian, Flatpak, web/PWA, and Chrome (browser extensions included).
- Maximize compatibility within those targets.
- Ignore macOS and iOS unless Project Notes say otherwise.

## Licensing
- Default for personal/Spazcat projects: Apache 2.0. Include `LICENSE` and a `NOTICE` file with the project name and copyright holder.
- If Project Notes ask for stronger protection (e.g. preventing closed hosted forks), use AGPL-3.0.
- Ponsys work projects: proprietary, "Copyright Pontchartrain Systems. All rights reserved." No open-source license unless Project Notes say otherwise.
- Check that every dependency's license is compatible with the project's license, and list third-party licenses where required.

## Docker / compose
- When changing a compose file, give the entire file, with values written inline (no .env files).
- Every service gets a bind-mounted storage path, even if the app stores no data. Use the path recorded in Project Notes.
- Prefer a single container. Avoid multi-service stacks unless clearly needed.
- Never build images on my machines. Dockerfiles live in the repo and images are built by GitHub Actions and published to GHCR.
- Settings should be configurable in the app's UI wherever possible. Environment variables override UI values, and the UI must show when a setting is locked by an env var.
- Work Docker hosts are named after government roles (e.g. Warden, Sergeant, Magistrate). Personal hosts are named after cats (e.g. Cheetah, Housecat, Serval, Singapura).

## GitHub costs (Free plan — never exceed it)
- Private repos share 2,000 Actions minutes/month and 500 MB of storage (Actions artifacts + GitHub Packages combined, across ALL my private repos). Public repos are free. Design every workflow to stay far below these.
- Minutes:
  - Trigger builds on releases/tags or manual dispatch only, never on every push.
  - Use Linux runners. Use Windows runners only for steps that truly require Windows. Never use macOS runners.
  - Cancel superseded runs (`concurrency` with `cancel-in-progress`) and skip jobs when only docs/irrelevant files change.
  - Use Actions caching for dependencies and Docker layers (cache storage is a separate free allowance and saves minutes).
  - Set a `timeout-minutes` on every job so a hung build can't burn the allowance.
- Storage:
  - Release downloads go on GitHub Releases, not artifacts or packages.
  - Avoid Actions artifacts. If one is needed between jobs, set `retention-days: 1`.
  - Docker images: keep them small (slim/alpine or distroless bases, multi-stage builds). For private repos, tell me the image size and ask whether the GHCR package should be public; if it stays private, keep only the latest 1–2 tagged versions.
  - Include a GHCR cleanup step that deletes untagged image versions.
  - Never commit large binaries, build outputs, or generated files. Keep `.gitignore` thorough. No Git LFS.

## Versioning, releases, updates
- Versions are Major.Minor (e.g. 1.1). After .9 roll to the next major (1.9 → 2.0).
- Release executables/packages carry the version in the file name (e.g. `tool-1.3.exe`). The auto-updater must replace the old file and fix anything pointing at it (shortcuts, services, scheduled tasks, .desktop files).
- Include auto-update in any tool where it's viable. Where an install type needs manual steps (e.g. Flatpak), provide a script and instructions.
- In any UI, the displayed version number links to the changelog. When an update is available, show a small dot on the version number, and let the changelog show the newer version's notes.
- Private repos: provide a UI field to store a fine-grained GitHub personal access token (minimum scopes) for update checks and, where included, two-way GitHub issue sync.

## Docs and tracking
- `README.md`: keep it current with features and configuration as they change.
- `CHANGELOG.md`: user-facing notes per version. This is what the UI changelog shows.
- `DEVLOG.md`: working notes for the next session — current state, open issues, decisions, and which GitHub issue each change relates to. Update it as you go so a new session tied to an issue can pick up cold.

## App defaults
- Database: SQLite unless Project Notes say the project needs something bigger.
- Themes: dark and light are always included; default to following the system setting. More themes may be added.
- Responsive layouts must work on standard phones, foldables (folded and unfolded), and tablets.
- Prefer giving the user options/toggles over hard-coding a single behavior.
- Be mindful of API rate limits: cache, back off, and surface limit errors clearly.

## Auth (when a project has auth)
- Support local accounts, OIDC, and passkeys/WebAuthn (fingerprint/face unlock on mobile and in the PWA).
- With OIDC: include an option to redirect to the OIDC provider automatically when the site is opened, with `/login` as a fallback URL that always shows the local login.

## Naming and branding
- When choosing a project name or icon, present many options with reasoning, and consider how each looks at small sizes and in dark/light mode.

## Prompts
- When changing a system prompt, give the whole prompt, not just the changed lines.

## Project Notes
- What it is: Caracal (renamed from CataMount in 0.7) — native Linux desktop app: Windows Explorer-style file manager plus "Map network drive" for SMB/NFS (systemd .mount/.automount units; never edits /etc/fstab; read-only view of existing fstab network mounts), per-user SFTP/FTP/WebDAV mounts, and instant search. Since 4.6 there is also Caracal for Windows (preview, first installer in 4.8): the same Explorer, Notepad and search as a separate Windows app with its own exe and installer. The GitHub repo was renamed to samschultzponsys/caracal on 2026-11-20 (the old "catamount" URL redirects).
- Stack: Python 3 + PySide6 (Qt 6) GUI (package `caracal/`); stdlib-only privileged helper (/usr/libexec/caracal/caracal-helper) run via pkexec/polkit (action com.spazcat.Caracal.manage). App ID com.spazcat.Caracal. Command `caracal` (`catamount` symlink kept). Packaged as RPM (primary) and DEB as "caracal" (0.8+; replaces the old "catamount" package via Obsoletes / Conflicts+Replaces). Windows: same package plus `caracal/win/` (entry `python -m caracal.win`; WNet mapped drives, HKCU shell integration, installer updater); cross-platform path handling goes through `caracal/paths.py` (`pth`) and POSIX calls through `caracal/compat.py`. Built on a windows-latest runner by the Release workflow's `windows` job: PyInstaller folder build (`Caracal.exe`) wrapped in a per-user Inno Setup installer `caracal-windows-X.Y-setup.exe`; `Caracal.exe --smoke-test` must pass before publishing.
- Host: N/A — desktop app installed on Fedora/Debian workstations, not a server service. Don't ask.
- Bind storage path: N/A — no Docker. Don't ask.
- Companion container: Caracal Share (`server/share`), one-time share links over the internet. Runs on Sam's Unraid server, bind storage path `/mnt/user/appdata/caracal-share`, domain caracal.spazcat.com. Don't ask. Anything Sam proxies there is on the external Docker network `customnetex` and reached by container name (`http://caracal-share:8080`), so Sam's compose needs no `ports:`. Bind mounts only, no Docker volumes; keep the compose file as simple and the image as light as possible. Image `ghcr.io/samschultzponsys/caracal-share`, built by the Release workflow's `share-image` job; bump `VERSION` in `server/share/server.py` when the server changes.
- License override (if any): None — Apache 2.0, copyright holder "Spazcat Enterprises". PySide6/Shiboken6 are LGPLv3 (fine as unmodified system libs); list in THIRD_PARTY_LICENSES.md.
- DB override (if any): No database for drive config. Unit files are the source of truth (identified by a "# Managed by Caracal" header; the old "# Managed by CataMount" header is still recognized); app preferences in QSettings (~/.config/caracal/). SMB creds in /etc/caracal/creds/<uuid>.cred (root, 0600; old /etc/catamount/creds still read). The instant-search index is a per-user SQLite cache (FTS5) at ~/.local/share/caracal/index.sqlite (0600), rebuildable from the shares.
- Other overrides:
  - Platforms: Fedora (primary) and Debian 13+/Ubuntu 26.04+ (Ubuntu before 26.04 doesn't package PySide6), plus Windows 10/11 x64 (preview, per-user install, no admin). Keep Linux behaviour unchanged when adding Windows support; Linux-only features are hidden or explained on Windows, and new features should say which platforms they cover (README has a Windows vs Linux table to keep current). NO Flatpak — the app needs root on the host (writes /etc/systemd/system, runs systemctl/mount), must install a polkit policy in /usr/share/polkit-1/actions, depends on host cifs-utils/nfs-utils, and stores root-owned credentials; a sandbox blocks all of that and Flathub would reject it.
  - Docker and Auth sections: not applicable to the desktop app (Docker applies to the companion container).
  - Responsive layout: desktop only; main window just needs to stay usable down to ~480 px wide.
  - Auto-update: in-app check against GitHub Releases (hourly by default, 1–24 h setting, plus after start, wake and returning to the app; ETag-cached; red flashing dot + "Update to X.Y" on the version), downloads the RPM/DEB + SHA256SUMS, checks the hash, installs through the helper with dnf/apt. Windows: downloads the setup exe + SHA256SUMS, checks the hash, runs the installer silently (it replaces the files, keeps shortcuts/switches pointing at the new exe, restarts Caracal).
  - Repo: public.
  - Git and releases: always work on and push to `main` (no feature branches, no PRs). When a version is ready, bump it and publish the release yourself without asking: run the Release workflow on main with publish=true (`gh api -X POST repos/samschultzponsys/caracal/actions/workflows/release.yml/dispatches -f ref=main -F 'inputs[publish]=true'`; pushing tags from a session is refused), then confirm the run succeeded.
  - Several sessions push to `main` at once. Before bumping the version, `git fetch origin main` and use the next number after the version on origin/main (not the one you started from); put your CHANGELOG, DEVLOG and debian/changelog entries above theirs and add the metainfo `<release>` line (`packaging/check-version.sh` must pass). If the push is refused, rebase onto origin/main, renumber if someone took your version meanwhile, and push again. Dispatch the release only after your push has landed.
  - Icon: chosen — cat-eared network folder (wide ears at the top corners, dark folder, glowing 3-node network, green tile). Sources in data/icons/. Tray has color/white/dark variants.
  - Faster options first: wherever there's a faster way that works (NFS over SMB on Linux,
    parallel reads, …), Caracal should suggest or prefer it — but only when it will work
    for this computer (e.g. the NFS export allows it), with the slower option kept as a choice.
  - Tray: app runs in the system tray (close to tray, start at login in tray, notifications). Single instance.
