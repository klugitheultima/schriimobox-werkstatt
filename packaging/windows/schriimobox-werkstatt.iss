; Inno-Setup-Skript (ENTWURF, noch nie gebaut). Voraussetzung: PyInstaller-Ordner dist\schriimobox-werkstatt
; Bauen: iscc packaging\windows\schriimobox-werkstatt.iss
#define AppName "Schriimobox-Werkstatt"
#define AppVersion "0.1.0"

[Setup]
AppId={{B6E0C0DE-5C41-4E2A-9B1F-5C41D0000001}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=Schriimobox
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
OutputDir=..\..\dist
OutputBaseFilename=Schriimobox-Werkstatt-Setup-{#AppVersion}
Compression=lzma2
SolidCompression=yes
; Ohne Admin-Rechte pro Benutzer installieren. Die App fragt nur bei Bedarf selbst nach Admin (SD-Karte formatieren).
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesInstallIn64BitMode=x64compatible
WizardStyle=modern
LicenseFile=..\..\LICENSE
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\schriimobox-werkstatt.exe

[Languages]
Name: "german"; MessagesFile: "compiler:Languages\German.isl"

[Tasks]
Name: "desktopicon"; Description: "Symbol auf dem Desktop anlegen"; GroupDescription: "Zusätzliche Symbole:"

[Files]
Source: "..\..\dist\schriimobox-werkstatt\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion
; TODO: Werkzeuge (ffmpeg, avrdude) - siehe OFFENE-FRAGEN.md
; Source: "werkzeuge\*"; DestDir: "{app}\werkzeuge"; Flags: recursesubdirs

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\schriimobox-werkstatt.exe"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\schriimobox-werkstatt.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\schriimobox-werkstatt.exe"; Description: "Werkstatt jetzt starten"; Flags: nowait postinstall skipifsilent
