#ifndef DistDir
  #define DistDir ".build\dist\Panelink"
#endif
#ifndef ReleaseDir
  #define ReleaseDir ".build\release"
#endif

[Setup]
AppId={{3B5C125A-8E5D-4233-BDFF-02E4C8CD9A02}
AppName=Panelink
AppVersion=1.7.1
DefaultDirName={localappdata}\Programs\Panelink
DefaultGroupName=Panelink
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#ReleaseDir}
OutputBaseFilename=Panelink-Setup-v1.7.1
SetupIconFile=panelink\assets\Panelink.ico
UninstallDisplayIcon={app}\Panelink.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Files]
Source: "{#DistDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Panelink"; Filename: "{app}\Panelink.exe"

[Run]
Filename: "{app}\Panelink.exe"; Description: "Open Panelink"; Flags: nowait postinstall skipifsilent
