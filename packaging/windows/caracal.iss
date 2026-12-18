; Copyright 2026 Spazcat Enterprises
; SPDX-License-Identifier: Apache-2.0
; Inno Setup script for Caracal for Windows. Installs per user (no admin prompt) into
; %LOCALAPPDATA%\Programs\Caracal. Built by .github/workflows/release.yml:
;   ISCC /DVersion=4.3 packaging\windows\caracal.iss
; Updates run this same setup silently: it closes Caracal, replaces the whole folder
; (old files removed first), refreshes the shortcuts, and starts Caracal again.

#ifndef Version
  #define Version "0.0"
#endif

[Setup]
AppId={{8C5E2B7A-3F1D-4C6B-9E0A-CA4ACA1C0001}
AppName=Caracal
AppVersion={#Version}
AppVerName=Caracal {#Version}
AppPublisher=Spazcat Enterprises
AppPublisherURL=https://github.com/samschultzponsys/caracal
AppSupportURL=https://github.com/samschultzponsys/caracal/issues
AppUpdatesURL=https://github.com/samschultzponsys/caracal/releases
DefaultDirName={localappdata}\Programs\Caracal
DisableDirPage=auto
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=..\..\dist
OutputBaseFilename=caracal-windows-{#Version}-setup
SetupIconFile=..\..\build\caracal.ico
UninstallDisplayIcon={app}\Caracal.exe
UninstallDisplayName=Caracal
LicenseFile=..\..\LICENSE
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked
Name: "startup"; Description: "Start Caracal in the tray when I sign in"
Name: "openfolders"; Description: "Open folders in Caracal instead of File Explorer (double-click, drives, Win+E; change it any time in Preferences)"; Flags: unchecked
Name: "filetypes"; Description: "Offer Caracal Notepad in Open with for text files (you choose defaults in Windows Settings)"

[InstallDelete]
; a clean replace: nothing from the previous version is left behind
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\..\dist\Caracal\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Caracal"; Filename: "{app}\Caracal.exe"; Comment: "File explorer and network drives"; AppUserModelID: "Spazcat.Caracal"
Name: "{autoprograms}\Caracal Notepad"; Filename: "{app}\Caracal.exe"; Parameters: "--edit"; Comment: "Text editor"; AppUserModelID: "Spazcat.Caracal.Notepad"
Name: "{autodesktop}\Caracal"; Filename: "{app}\Caracal.exe"; Tasks: desktopicon

[Run]
; Only when someone runs setup themselves: a silent update keeps whatever they've since
; switched on or off in Caracal (Caracal points the switches at the new exe on start).
Filename: "{app}\Caracal.exe"; Parameters: "--autostart on"; Tasks: startup; Flags: runhidden waituntilterminated; Check: not WizardSilent
Filename: "{app}\Caracal.exe"; Parameters: "--open-folders on"; Tasks: openfolders; Flags: runhidden waituntilterminated; Check: not WizardSilent
Filename: "{app}\Caracal.exe"; Parameters: "--file-types on"; Tasks: filetypes; Flags: runhidden waituntilterminated; Check: not WizardSilent
Filename: "{app}\Caracal.exe"; Description: "Start Caracal"; Flags: nowait postinstall

[UninstallRun]
Filename: "{app}\Caracal.exe"; Parameters: "--open-folders off --autostart off --file-types off"; Flags: runhidden waituntilterminated; RunOnceId: "CaracalUnregister"
