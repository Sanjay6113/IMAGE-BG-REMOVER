#define AppName "BG Remover"
#define AppVersion "1.1.0"
#define AppExe "BG Remover.exe"

[Setup]
AppId={{CFDBB8A0-C7A6-4AE2-986D-52CBEB8D06A4}
AppName={#AppName}
AppVersion={#AppVersion}
DefaultDirName={localappdata}\Programs\BG Remover
DefaultGroupName=BG Remover
OutputDir=installer-output
OutputBaseFilename=BG-Remover-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
UninstallDisplayIcon={app}\{#AppExe}

[Files]
Source: "dist\BG Remover\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "README.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "third_party\*"; DestDir: "{app}\third_party"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\BG Remover"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\BG Remover"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional shortcuts:"; Flags: unchecked

[Run]
Filename: "{app}\{#AppExe}"; Description: "Launch BG Remover"; Flags: nowait postinstall skipifsilent
