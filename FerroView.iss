; Inno Setup script for the FerroView installer.
; tools\build_windows.ps1 calls it like this:  ISCC.exe /DAppVersion=1.9 FerroView.iss
#ifndef AppVersion
  #error Give the version: ISCC.exe /DAppVersion=1.9 FerroView.iss
#endif

[Setup]
; Never change AppId: Windows uses it to recognize older versions and replace them.
AppId={{7B0B6A0E-5B0C-4D0C-9A53-3C1F6E2D8F41}
AppName=FerroView
AppVersion={#AppVersion}
AppVerName=FerroView {#AppVersion}
AppPublisher=Team connectlattice.net
AppPublisherURL=https://connectlattice.net
AppSupportURL=https://github.com/connectlattice/FerroView/issues
AppUpdatesURL=https://github.com/connectlattice/FerroView/releases
AppCopyright=Copyright (C) 2026 Shahbaz Afzal and the FerroView contributors
; Installs for the current user, so no administrator password is needed. The user can choose "all users".
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
DefaultDirName={autopf}\FerroView
DisableProgramGroupPage=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
WizardStyle=modern
SetupIconFile=ferroview.ico
WizardSmallImageFile=assets\installer.bmp
UninstallDisplayIcon={app}\FerroView.exe
UninstallDisplayName=FerroView
Compression=lzma2/max
SolidCompression=yes
OutputDir=dist\release
OutputBaseFilename=FerroView_{#AppVersion}_Setup

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[InstallDelete]
; Files of an older version that the new one no longer has
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "dist\FerroView_app\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "LICENSE"; DestDir: "{app}"; Flags: ignoreversion
Source: "THIRD_PARTY_NOTICES.txt"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\FerroView"; Filename: "{app}\FerroView.exe"
Name: "{autodesktop}\FerroView"; Filename: "{app}\FerroView.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\FerroView.exe"; Description: "{cm:LaunchProgram,FerroView}"; Flags: nowait postinstall skipifsilent
