; Keep AppId stable across releases so upgrades use one per-user uninstall entry.
[Setup]
AppId=TokenFlow.Desktop
AppName=TokenFlow
AppVersion={#TFVersion}
AppPublisher=TokenFlow contributors
AppPublisherURL=https://github.com/yifanchen12/TokenFlow
AppSupportURL=https://github.com/yifanchen12/TokenFlow/issues
VersionInfoVersion={#TFVersion}.0
VersionInfoDescription=TokenFlow installer
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
DefaultDirName={localappdata}\Programs\TokenFlow
DefaultGroupName=TokenFlow
AllowNoIcons=yes
DisableProgramGroupPage=auto
DisableDirPage=auto
UninstallDisplayIcon={app}\TokenFlow.exe
WizardStyle=modern
CloseApplications=no
RestartApplications=no
OutputBaseFilename=TokenFlow-Setup
Compression=zip
ShowLanguageDialog=yes

[Languages]
Name: "zh"; MessagesFile: "compiler:Default.isl,tokenflow-zh.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "{#TFExecutable}"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\LICENSE"; DestDir: "{app}"; DestName: "TokenFlow-LICENSE.txt"; Flags: ignoreversion

[Icons]
Name: "{group}\TokenFlow"; Filename: "{app}\TokenFlow.exe"; WorkingDir: "{app}"
Name: "{autodesktop}\TokenFlow"; Filename: "{app}\TokenFlow.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\TokenFlow.exe"; Description: "{cm:LaunchProgram,TokenFlow}"; Flags: nowait postinstall skipifsilent
