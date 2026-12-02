; Inno Setup installer script for ScreenLens (Windows x64)
#ifndef MyAppVersion
  #define MyAppVersion "0.2.2"
#endif

[Setup]
AppId={{8F2E4C9A-7B1D-4E53-9A02-6C5F8D2B4E10}
AppName=ScreenLens
AppVersion={#MyAppVersion}
AppPublisher=Adam
DefaultDirName={autopf}\ScreenLens
DefaultGroupName=ScreenLens
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=..\..\release-out
OutputBaseFilename=ScreenLens-Setup-x64
SetupIconFile=screenlens.ico
UninstallDisplayIcon={app}\ScreenLens.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "polish"; MessagesFile: "compiler:Languages\Polish.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "..\..\dist\ScreenLens\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\ScreenLens"; Filename: "{app}\ScreenLens.exe"
Name: "{autodesktop}\ScreenLens"; Filename: "{app}\ScreenLens.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\ScreenLens.exe"; Description: "{cm:LaunchProgram,ScreenLens}"; Flags: nowait postinstall skipifsilent
