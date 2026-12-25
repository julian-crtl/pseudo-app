; Installationsprogramm (Inno Setup). Installiert nur für den aktuellen Benutzer, ohne Adminrechte.
[Setup]
AppId={{6B0B6E0B-7C0B-4E57-9D53-5B0F6F0C2A11}
AppName=Pseudonymisierer
AppVersion=0.11.0
DefaultDirName={localappdata}\Programs\Pseudonymisierer
DisableDirPage=yes
DisableProgramGroupPage=yes
DefaultGroupName=Pseudonymisierer
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=dist
OutputBaseFilename=Pseudonymisierer-Setup
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern

[Languages]
Name: "de"; MessagesFile: "compiler:Languages\German.isl"

[Files]
Source: "dist\Pseudonymisierer\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\Pseudonymisierer"; Filename: "{app}\Pseudonymisierer.exe"
Name: "{autodesktop}\Pseudonymisierer"; Filename: "{app}\Pseudonymisierer.exe"

[Run]
Filename: "{app}\Pseudonymisierer.exe"; Description: "Pseudonymisierer starten"; Flags: nowait postinstall skipifsilent
