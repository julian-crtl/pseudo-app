; Installationsprogramm (Inno Setup). Installiert nur für den aktuellen Benutzer, ohne Adminrechte.
#define ModellUrl "https://github.com/julian-crtl/pseudo-app/releases/download/modell-2/"

[Setup]
AppId={{6B0B6E0B-7C0B-4E57-9D53-5B0F6F0C2A11}
AppName=Pseudonymisierer
AppVersion=0.25.1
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
SetupIconFile=logo.ico
; Windows soll sein gemerktes altes Symbol verwerfen
ChangesAssociations=yes
UninstallDisplayIcon={app}\Pseudonymisierer.exe

[Languages]
Name: "de"; MessagesFile: "compiler:Languages\German.isl"

[Files]
Source: "dist\Pseudonymisierer\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion
Source: "logo.ico"; DestDir: "{app}"; DestName: "Pseudonymisierer-Logo.ico"; Flags: ignoreversion

[UninstallDelete]
Type: filesandordirs; Name: "{app}\sprachmodell"

[Icons]
; Die Kennung (AppUserModelID) muss zu ui.py passen, sonst ordnet die Taskleiste Fenster und Verknüpfung nicht einander zu
Name: "{autoprograms}\Pseudonymisierer"; Filename: "{app}\Pseudonymisierer.exe"; IconFilename: "{app}\Pseudonymisierer-Logo.ico"; AppUserModelID: "Pseudonymisierer.App"
Name: "{autodesktop}\Pseudonymisierer"; Filename: "{app}\Pseudonymisierer.exe"; IconFilename: "{app}\Pseudonymisierer-Logo.ico"; AppUserModelID: "Pseudonymisierer.App"

[Run]
Filename: "{sys}\ie4uinit.exe"; Parameters: "-show"; Flags: runhidden skipifdoesntexist
Filename: "{app}\Pseudonymisierer.exe"; Description: "Pseudonymisierer starten"; Flags: nowait postinstall skipifsilent

[Code]
{ Das große Sprachmodell (5,7 GB) wird nur einmal geladen und bleibt bei Updates liegen. Ohne es fragt die App öfter nach. }
type
  TMemoryStatus = record
    Length, Load: Cardinal;
    Total, Avail, A, B, C, D, E: Int64;
  end;

var
  ModellSeite: TInputOptionWizardPage;
  LadeSeite: TDownloadWizardPage;

function GlobalMemoryStatusEx(var Status: TMemoryStatus): Boolean;
  external 'GlobalMemoryStatusEx@kernel32.dll stdcall';

function GenugSpeicher: Boolean;
var
  Status: TMemoryStatus;
begin
  Status.Length := 64;
  Result := GlobalMemoryStatusEx(Status) and (Status.Total div 1073741824 >= 15);
end;

function Teil(N: Integer): String;
begin
  Result := 'qwen3.5-9b-0000' + IntToStr(N) + '-of-00003.gguf';
end;

function Summe(N: Integer): String;
begin
  case N of
    1: Result := '878a900a2e88813bcedb26d35047fb14754f131265591662e49f0cf9ef1f4ce8';
    2: Result := '051259e8e6739ec8e468befa817d0ea6431989b11e4e6b4ba9028b9836715a54';
  else
    Result := 'f73b19926226a72d79a9e94773a687ef8904dd8b290a7e5095df47d1feaa5572';
  end;
end;

function Vorhanden(N: Integer): Boolean;
begin
  Result := FileExists(ExpandConstant('{localappdata}\Programs\Pseudonymisierer\sprachmodell\') + Teil(N));
end;

procedure InitializeWizard;
var
  Hinweis: String;
begin
  Hinweis := 'Damit entscheidet die App viel mehr selbst und fragt seltener nach. Das Modell läuft nur auf diesem Computer. ' +
    'Es wird jetzt einmalig aus dem Internet geladen, bei Updates nicht noch einmal. Deine Dateien werden dabei nicht übertragen.';
  if not GenugSpeicher then
    Hinweis := 'Dieser Computer hat weniger als 16 GB Arbeitsspeicher. Das Modell würde hier nicht laufen. ' +
      'Die App funktioniert auch ohne es, fragt aber öfter nach.';
  ModellSeite := CreateInputOptionPage(wpWelcome, 'Großes Sprachmodell', 'Soll es mitinstalliert werden?', Hinweis, False, False);
  ModellSeite.Add('Großes Sprachmodell laden (5,7 GB)');
  ModellSeite.Values[0] := GenugSpeicher;
  LadeSeite := CreateDownloadPage('Großes Sprachmodell wird geladen', 'Je nach Internetanschluss dauert das einige Minuten bis über eine Stunde.', nil);
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := (PageID = ModellSeite.ID) and Vorhanden(1) and Vorhanden(2) and Vorhanden(3);
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  N, Offen: Integer;
begin
  Result := True;
  if (CurPageID <> wpReady) or not ModellSeite.Values[0] then
    Exit;
  Offen := 0;
  LadeSeite.Clear;
  for N := 1 to 3 do
    if not Vorhanden(N) then begin
      LadeSeite.Add('{#ModellUrl}' + Teil(N), Teil(N), Summe(N));
      Offen := Offen + 1;
    end;
  if Offen = 0 then
    Exit;
  LadeSeite.Show;
  try
    try
      LadeSeite.Download;
    except
      Log(GetExceptionMessage);
      SuppressibleMsgBox('Das große Sprachmodell wurde nicht vollständig geladen. Die App wird trotzdem installiert und fragt öfter nach. ' +
        'Starte dieses Installationsprogramm später noch einmal, um das Modell nachzuladen.', mbInformation, MB_OK, IDOK);
    end;
  finally
    LadeSeite.Hide;
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  N: Integer;
  Quelle, Ordner: String;
begin
  if CurStep <> ssPostInstall then
    Exit;
  Ordner := ExpandConstant('{app}\sprachmodell\');
  for N := 1 to 3 do begin
    Quelle := ExpandConstant('{tmp}\') + Teil(N);
    if FileExists(Quelle) then begin
      ForceDirectories(Ordner);
      if not RenameFile(Quelle, Ordner + Teil(N)) then
        FileCopy(Quelle, Ordner + Teil(N), False);
    end;
  end;
end;
