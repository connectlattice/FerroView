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
; The left side of the last page, for a screen at 100, 125, 150, 200 and 250 %. Setup takes the one with the best size, so the small letters stay sharp
WizardImageFile=assets\installer_side_100.bmp,assets\installer_side_125.bmp,assets\installer_side_150.bmp,assets\installer_side_200.bmp,assets\installer_side_250.bmp
UninstallDisplayIcon={app}\FerroView.exe
UninstallDisplayName=FerroView
Compression=lzma2/max
SolidCompression=yes
OutputDir=dist\release
OutputBaseFilename=FerroView_{#AppVersion}_Setup

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"

[CustomMessages]
en.StillInstalled=FerroView %1 is still installed in %2 and could not be removed.%n%nClose FerroView, uninstall it in the Windows settings under Apps, then run this setup again.

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[InstallDelete]
; Files of an older version that the new one no longer has
Type: filesandordirs; Name: "{app}\_internal"
; Shortcuts of an older version. Their names hold the version, so they are not simply overwritten
Type: files; Name: "{autodesktop}\FerroView.lnk"
Type: files; Name: "{autodesktop}\FerroView ?.*.lnk"
Type: files; Name: "{autoprograms}\FerroView.lnk"
Type: files; Name: "{autoprograms}\FerroView ?.*.lnk"

[Files]
Source: "dist\FerroView_app\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "LICENSE"; DestDir: "{app}"; Flags: ignoreversion
Source: "THIRD_PARTY_NOTICES.txt"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\FerroView {#AppVersion}"; Filename: "{app}\FerroView.exe"
Name: "{autodesktop}\FerroView {#AppVersion}"; Filename: "{app}\FerroView.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\FerroView.exe"; Description: "{cm:LaunchProgram,FerroView}"; Flags: nowait postinstall skipifsilent

[Code]
{ Only one FerroView on a PC. Setup itself replaces an older version in the same folder. The code below removes an older one
  that is somewhere else: in another folder, or installed for all users while this one is for the current user (or the
  other way round). The settings of FerroView are not touched. }
const
  UninstallKey = 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{7B0B6A0E-5B0C-4D0C-9A53-3C1F6E2D8F41}_is1';

function RemoveOther(Root: Integer): String;
var
  Folder, Exe, Version: String;
  Code, I: Integer;
begin
  Result := '';
  if not RegQueryStringValue(Root, UninstallKey, 'Inno Setup: App Path', Folder) then
    Exit;
  if CompareText(RemoveBackslash(Folder), RemoveBackslash(ExpandConstant('{app}'))) = 0 then
    Exit;
  if not RegQueryStringValue(Root, UninstallKey, 'UninstallString', Exe) then
    Exit;
  Exe := RemoveQuotes(Exe);
  if not FileExists(Exe) then
    Exit;
  RegQueryStringValue(Root, UninstallKey, 'DisplayVersion', Version);
  Log('Removing FerroView ' + Version + ' in ' + Folder);
  if ShellExec('', Exe, '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART', '', SW_SHOWNORMAL, ewWaitUntilTerminated, Code) then
    for I := 1 to 60 do
    begin
      if not FileExists(Exe) then
        Exit;
      Sleep(500);
    end;
  Result := FmtMessage(CustomMessage('StillInstalled'), [Version, Folder]);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := RemoveOther(HKCU);
  if Result = '' then
    Result := RemoveOther(HKLM64);
end;
