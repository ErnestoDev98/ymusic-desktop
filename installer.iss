; Instalador de YMusic Desktop (Inno Setup 7)
#define MyAppName "YMusic Desktop"
#define MyAppVersion "0.9.1"
#define MyAppPublisher "Raul"
#define MyAppExeName "YMusicDesktop.exe"
#define MyAppId "{{8C6E1D5A-4B2F-4F0E-9B6A-2D7C9E4A1F31}"

[Setup]
AppId={#MyAppId}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={localappdata}\Programs\YMusicDesktop
DefaultGroupName=YMusic Desktop
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=installer_output
OutputBaseFilename=YMusicDesktop-Setup-{#MyAppVersion}
SetupIconFile=assets\ymusic.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"

[Tasks]
Name: "desktopicon"; Description: "Crear acceso directo en el Escritorio"; GroupDescription: "Accesos directos:"; Flags: checkedonce

[Files]
Source: "dist\YMusicDesktop\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\YMusic Desktop"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\YMusic Desktop"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Iniciar {#MyAppName}"; Flags: nowait postinstall skipifsilent
