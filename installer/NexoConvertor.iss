; Inno Setup 6 Script for NexoConvertor (Fast --onedir Windows Installation)
; Relative paths only — zero hardcoded user-specific paths.

#define MyAppName "NexoConvertor"
#define MyAppVersion "1.1.0"
#define MyAppPublisher "NexoConvertor"
#define MyAppExeName "NexoConvertor.exe"

[Setup]
AppId={{7E4A9D2C-5B1F-4C8E-9A3D-6F2E8B4C1D7A}}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
WizardStyle=modern
SetupIconFile=..\app\assets\logo.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppName}
Compression=lzma2/ultra64
SolidCompression=yes
OutputDir=..\release
OutputBaseFilename=NexoConvertor Setup
CloseApplications=yes
RestartApplications=no
ChangesAssociations=yes
UsePreviousTasks=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "contextmenu"; Description: "Add ""Convert with {#MyAppName}"" to Windows Right-Click Menu"; GroupDescription: "Windows Integration:"; Flags: checkedonce

[Files]
Source: "..\dist\NexoConvertor\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Registry]
; Optional Explorer right-click menu under HKA (HKCU for per-user, HKLM for all-users)
Root: HKA; Subkey: "Software\Classes\*\shell\NexoConvertor"; ValueType: string; ValueName: ""; ValueData: "Convert with {#MyAppName}"; Flags: uninsdeletekey; Tasks: contextmenu
Root: HKA; Subkey: "Software\Classes\*\shell\NexoConvertor"; ValueType: string; ValueName: "Icon"; ValueData: """{app}\{#MyAppExeName}"",0"; Tasks: contextmenu
Root: HKA; Subkey: "Software\Classes\*\shell\NexoConvertor"; ValueType: string; ValueName: "MultiSelectModel"; ValueData: "Player"; Tasks: contextmenu
Root: HKA; Subkey: "Software\Classes\*\shell\NexoConvertor\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" ""%1"""; Tasks: contextmenu
; Folder right-click menu under HKA
Root: HKA; Subkey: "Software\Classes\Directory\shell\NexoConvertor"; ValueType: string; ValueName: ""; ValueData: "Convert with {#MyAppName}"; Flags: uninsdeletekey; Tasks: contextmenu
Root: HKA; Subkey: "Software\Classes\Directory\shell\NexoConvertor"; ValueType: string; ValueName: "Icon"; ValueData: """{app}\{#MyAppExeName}"",0"; Tasks: contextmenu
Root: HKA; Subkey: "Software\Classes\Directory\shell\NexoConvertor"; ValueType: string; ValueName: "MultiSelectModel"; ValueData: "Player"; Tasks: contextmenu
Root: HKA; Subkey: "Software\Classes\Directory\shell\NexoConvertor\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" ""%1"""; Tasks: contextmenu
; Clean up HKCU context menu on uninstall if enabled later from inside app Settings
Root: HKCU; Subkey: "Software\Classes\*\shell\NexoConvertor"; Flags: dontcreatekey uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\Directory\shell\NexoConvertor"; Flags: dontcreatekey uninsdeletekey

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent
