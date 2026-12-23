; Inno Setup script for Boitier Video Tool (Windows)
; Invoked from build.ps1 via:
;   iscc /DAppVersion=X.Y.Z /DSourceDir=<abs dist\boitier-video-tool> \
;        /DOutputDir=<abs release> /DIconFile=<abs boitier_icon.ico> installer.iss

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef SourceDir
  #define SourceDir "..\dist\boitier-video-tool"
#endif
#ifndef OutputDir
  #define OutputDir "..\release"
#endif
#ifndef IconFile
  #define IconFile "..\boitier_icon.ico"
#endif

[Setup]
AppId={{A38CD8A1-2C3E-44A1-89C4-2A9485D32E18}
AppName=Boitier Video Tool
AppVersion={#AppVersion}
AppPublisher=Boitier Video Tool contributors
AppPublisherURL=https://github.com/Boitier13/BOITIER-VIDEO-TOOL
AppSupportURL=https://github.com/Boitier13/BOITIER-VIDEO-TOOL/issues
AppUpdatesURL=https://github.com/Boitier13/BOITIER-VIDEO-TOOL/releases
DefaultDirName={autopf}\Boitier Video Tool
DefaultGroupName=Boitier Video Tool
DisableProgramGroupPage=yes
UninstallDisplayIcon={app}\boitier-video-tool.exe
Compression=lzma2/max
SolidCompression=yes
ArchitecturesInstallIn64BitMode=x64compatible
ArchitecturesAllowed=x64compatible
OutputDir={#OutputDir}
OutputBaseFilename=boitier-video-tool-{#AppVersion}-Setup
SetupIconFile={#IconFile}
WizardStyle=modern
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog

[Languages]
Name: "french"; MessagesFile: "compiler:Languages\French.isl"

[Tasks]
Name: "desktopicon"; Description: "Créer un &raccourci sur le Bureau"; GroupDescription: "Raccourcis supplémentaires :"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Boitier Video Tool"; Filename: "{app}\boitier-video-tool.exe"
Name: "{group}\Uninstall Boitier Video Tool"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Boitier Video Tool"; Filename: "{app}\boitier-video-tool.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\boitier-video-tool.exe"; Description: "Lancer Boitier Video Tool"; Flags: nowait postinstall skipifsilent; Check: ShouldLaunchBOITIER

[Code]
function ShouldLaunchBOITIER: Boolean;
begin
  Result := ExpandConstant('{param:BOITIERAUTOUPDATE|0}') <> '1';
end;
