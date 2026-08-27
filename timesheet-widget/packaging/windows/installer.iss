; Inno Setup script for the Timesheet Widget.
; Compiled by packaging\build-windows.bat, which passes MyAppVersion.
; Get Inno Setup (free) from https://jrsoftware.org/isinfo.php

#ifndef MyAppVersion
  #define MyAppVersion "0.0.0"
#endif
#define MyAppName "Timesheet Widget"
#define MyAppExeName MyAppName + ".exe"

[Setup]
AppId={{9C2E7A64-24B1-4B85-A9AF-6D8B2E5C1F03}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher=Danny
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
; Installs per-user (no admin prompt); files land under LocalAppData\Programs.
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
DisableProgramGroupPage=yes
OutputDir=..\..\dist
OutputBaseFilename=TimesheetWidget-Setup-{#MyAppVersion}
SetupIconFile=..\..\assets\icon.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Shortcuts:"
Name: "startup"; Description: "Start the widget when I sign in to Windows"; GroupDescription: "Startup:"; Flags: unchecked

[Files]
Source: "..\..\dist\{#MyAppName}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon
Name: "{userstartup}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: startup

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Launch {#MyAppName}"; Flags: nowait postinstall skipifsilent

; The user's data (timesheet.json, sign-in token) lives in %APPDATA%\TimesheetWidget
; and is deliberately NOT removed on uninstall.
