; Inno Setup script for InventCraft.  Driven by tools/release.py, which
; passes the version in, so the version here always matches the build.
;
; This installs per user, into %LOCALAPPDATA%\Programs\InventCraft, and that
; is a deliberate choice rather than a lazy one.  A per-machine install into
; Program Files needs an administrator prompt to install and another one
; every time it updates, and the updater cannot write there at all from a
; normal user account.  Per user, InventCraft can replace its own files
; quietly, which is the whole point of the update channel.
;
; The AppId never changes, so a new version installs over an older one,
; into the folder it is already in, and replaces it in the list of
; installed programs rather than appearing next to it.

#ifndef MyAppVersion
  #define MyAppVersion "0.0.0"
#endif

; Paths in an .iss resolve against the folder holding the script, not the
; working directory, so everything outside tools/ goes through Root.
#define Root AddBackslash(SourcePath) + ".."

#define MyAppName "InventCraft"
#define MyAppPublisher "SIA IITEG"
#define MyAppURL "https://iiteg.com"
#define MyAppExeName "InventCraft.exe"

[Setup]
AppId={{8C4E2F6A-9D1B-4E57-B3A2-7F0C5D8E1A94}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
VersionInfoVersion={#MyAppVersion}

; Per user, no elevation.  See the note at the top.
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
DefaultDirName={localappdata}\Programs\{#MyAppName}
DisableProgramGroupPage=yes
DefaultGroupName={#MyAppName}

OutputBaseFilename=InventCraft-{#MyAppVersion}-setup
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
ChangesAssociations=yes

; The uninstaller lives beside the application so a clean uninstall
; really does take the folder with it.
UninstallDisplayName={#MyAppName} {#MyAppVersion}
UninstallDisplayIcon={app}\{#MyAppExeName}
SetupIconFile={#Root}\tools\inventcraft.ico

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; \
    GroupDescription: "Shortcuts:"
Name: "associate"; Description: \
    "Open InventCraft files (.icpart, .icasm, .icdraw, .iccam) with {#MyAppName}"; \
    GroupDescription: "File types:"

[Files]
Source: "{#Root}\dist\InventCraft\*"; DestDir: "{app}"; \
    Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; anything left on the Start menu by the program's earliest versions
Type: filesandordirs; Name: "{autoprograms}\DATUM"
Type: files; Name: "{autoprograms}\InventCraft.lnk"
Type: files; Name: "{autodesktop}\InventCraft.lnk"

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; \
    Tasks: desktopicon

[Registry]
; Per user associations, matching the per user install.  HKA resolves to
; HKCU here because PrivilegesRequired is lowest.
;
; First, what the program's earliest versions registered under their old
; name goes: their file types, endings and settings.  Nothing in them is
; anybody's work; the work is in the documents.
Root: HKA; Subkey: "Software\Classes\IITEG.DATUM.Part"; Flags: deletekey
Root: HKA; Subkey: "Software\Classes\IITEG.DATUM.Assembly"; Flags: deletekey
Root: HKA; Subkey: "Software\Classes\IITEG.DATUM.Cam"; Flags: deletekey
Root: HKA; Subkey: "Software\Classes\IITEG.DATUM.Drawing"; Flags: deletekey
Root: HKA; Subkey: "Software\Classes\.icpart"; Flags: deletekey
Root: HKA; Subkey: "Software\Classes\.icasm"; Flags: deletekey
Root: HKA; Subkey: "Software\Classes\.iccam"; Flags: deletekey
Root: HKA; Subkey: "Software\Classes\.icdraw"; Flags: deletekey
Root: HKA; Subkey: "Software\Classes\.icproj"; Flags: deletekey
Root: HKA; Subkey: "Software\IITEG\DATUM"; Flags: deletekey
Root: HKA; Subkey: "Software\Classes\.icpart"; ValueType: string; \
    ValueName: ""; ValueData: "IITEG.InventCraft.Part"; \
    Flags: uninsdeletevalue; Tasks: associate
Root: HKA; Subkey: "Software\Classes\.icasm"; ValueType: string; \
    ValueName: ""; ValueData: "IITEG.InventCraft.Assembly"; \
    Flags: uninsdeletevalue; Tasks: associate
Root: HKA; Subkey: "Software\Classes\.iccam"; ValueType: string; \
    ValueName: ""; ValueData: "IITEG.InventCraft.Cam"; \
    Flags: uninsdeletevalue; Tasks: associate
Root: HKA; Subkey: "Software\Classes\.icdraw"; ValueType: string; \
    ValueName: ""; ValueData: "IITEG.InventCraft.Drawing"; \
    Flags: uninsdeletevalue; Tasks: associate

; the Explorer extension's classes, which the program registers itself
; when it starts (winassoc.register_shell): gone with it on uninstall
Root: HKA; Subkey: "Software\Classes\CLSID\{{6F2C3B9E-2D1A-4E57-9A43-1C8E5B7A1D01}"; \
    ValueType: none; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\CLSID\{{6F2C3B9E-2D1A-4E57-9A43-1C8E5B7A1D02}"; \
    ValueType: none; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Microsoft\Windows\CurrentVersion\PreviewHandlers"; \
    ValueType: none; ValueName: "{{6F2C3B9E-2D1A-4E57-9A43-1C8E5B7A1D02}"; \
    Flags: uninsdeletevalue

Root: HKA; Subkey: "Software\Classes\IITEG.InventCraft.Part"; ValueType: string; \
    ValueName: ""; ValueData: "InventCraft Part"; Flags: uninsdeletekey; \
    Tasks: associate
Root: HKA; Subkey: "Software\Classes\IITEG.InventCraft.Assembly"; \
    ValueType: string; ValueName: ""; ValueData: "InventCraft Assembly"; \
    Flags: uninsdeletekey; Tasks: associate
Root: HKA; Subkey: "Software\Classes\IITEG.InventCraft.Cam"; ValueType: string; \
    ValueName: ""; ValueData: "InventCraft CAM Sheet"; Flags: uninsdeletekey; \
    Tasks: associate
Root: HKA; Subkey: "Software\Classes\IITEG.InventCraft.Drawing"; \
    ValueType: string; ValueName: ""; ValueData: "InventCraft Drawing"; \
    Flags: uninsdeletekey; Tasks: associate

; each kind of document its own picture (tools/make_doc_icons.py)
Root: HKA; Subkey: "Software\Classes\IITEG.InventCraft.Part\DefaultIcon"; \
    ValueType: string; ValueName: ""; \
    ValueData: """{app}\_internal\inventcraft\ui\assets\filetypes\part.ico"""; \
    Tasks: associate
Root: HKA; Subkey: "Software\Classes\IITEG.InventCraft.Assembly\DefaultIcon"; \
    ValueType: string; ValueName: ""; \
    ValueData: """{app}\_internal\inventcraft\ui\assets\filetypes\assembly.ico"""; \
    Tasks: associate
Root: HKA; Subkey: "Software\Classes\IITEG.InventCraft.Cam\DefaultIcon"; \
    ValueType: string; ValueName: ""; \
    ValueData: """{app}\_internal\inventcraft\ui\assets\filetypes\cam.ico"""; \
    Tasks: associate
Root: HKA; Subkey: "Software\Classes\IITEG.InventCraft.Drawing\DefaultIcon"; \
    ValueType: string; ValueName: ""; \
    ValueData: """{app}\_internal\inventcraft\ui\assets\filetypes\drawing.ico"""; \
    Tasks: associate

Root: HKA; Subkey: "Software\Classes\IITEG.InventCraft.Part\shell\open\command"; \
    ValueType: string; ValueName: ""; \
    ValueData: """{app}\{#MyAppExeName}"" ""%1"""; Tasks: associate
Root: HKA; \
    Subkey: "Software\Classes\IITEG.InventCraft.Assembly\shell\open\command"; \
    ValueType: string; ValueName: ""; \
    ValueData: """{app}\{#MyAppExeName}"" ""%1"""; Tasks: associate
Root: HKA; Subkey: "Software\Classes\IITEG.InventCraft.Cam\shell\open\command"; \
    ValueType: string; ValueName: ""; \
    ValueData: """{app}\{#MyAppExeName}"" ""%1"""; Tasks: associate
Root: HKA; \
    Subkey: "Software\Classes\IITEG.InventCraft.Drawing\shell\open\command"; \
    ValueType: string; ValueName: ""; \
    ValueData: """{app}\{#MyAppExeName}"" ""%1"""; Tasks: associate

[Run]
Filename: "{app}\{#MyAppExeName}"; \
    Description: "Start {#MyAppName}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; The updater's staging folder is created after install, so Inno does not
; know about it and would otherwise leave it behind.
Type: filesandordirs; Name: "{app}\.staging"
