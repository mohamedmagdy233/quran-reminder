#define MyAppName "Quran Reminder"
#define MyAppVersion "1.0.0"
#define MyAppPublisher "آية من القرآن"
#define MyAppURL "https://mohamedmagdy233.github.io/quran-reminder/"
#define MyAppExeName "QuranReminder.exe"

[Setup]
AppId={{7E8A5C92-4B21-4C9A-9D1E-515552414E52}}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL=https://github.com/mohamedmagdy233/quran-reminder/issues
AppUpdatesURL=https://github.com/mohamedmagdy233/quran-reminder/releases/latest
DefaultDirName={localappdata}\Programs\QuranReminder
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\..\release
OutputBaseFilename=QuranReminder-Setup
SetupIconFile=..\..\assets\icon.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
CloseApplicationsFilter=QuranReminder.exe

[InstallDelete]
Type: files; Name: "{userstartup}\quran-reminder.vbs"

[Code]
function InitializeSetup(): Boolean;
var
  ResultCode: Integer;
begin
  Exec('taskkill.exe', '/F /IM QuranReminder.exe /T', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Result := True;
end;

[Files]
Source: "..\..\dist\QuranReminder\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional icons:"; Flags: unchecked

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "QuranReminder"; ValueData: """{app}\{#MyAppExeName}"""; Flags: uninsdeletevalue

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Launch {#MyAppName}"; Flags: nowait postinstall skipifsilent
