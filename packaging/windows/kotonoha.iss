; Windows 설치 파일 (Inno Setup 6). 관리자 권한 없이 사용자 폴더(%LOCALAPPDATA%\Programs\Kotonoha)에 설치한다.
; 사용(저장소 루트, PyInstaller 빌드 뒤): iscc /DAppVersion=<버전> packaging\windows\kotonoha.iss
; 결과: dist\Kotonoha-<버전>-windows-x64-setup.exe
;
; - 업데이트(updates.py)는 같은 AppId의 설치 파일을 열어 덮어 설치한다. 돌고 있는 앱은 설치 프로그램이 닫는다.
; - 제거 프로그램(unins000.exe)이 exe 옆에 있으면 앱은 자신을 "설치판"으로 본다 (포터블 zip과 구분).
; - zip·CBZ의 "연결 프로그램"에 Kotonoha를 넣는다 (기본 앱은 바꾸지 않는다).

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{8027EB70-4355-52CE-B0BC-69A808160C0C}
AppName=Kotonoha
AppVersion={#AppVersion}
AppVerName=Kotonoha {#AppVersion}
AppPublisher=Kotonoha contributors
AppPublisherURL=https://github.com/HwangSooHyeon/kotonoha
AppSupportURL=https://github.com/HwangSooHyeon/kotonoha/issues
AppUpdatesURL=https://github.com/HwangSooHyeon/kotonoha/releases
DefaultDirName={localappdata}\Programs\Kotonoha
DisableDirPage=auto
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\..\dist
OutputBaseFilename=Kotonoha-{#AppVersion}-windows-x64-setup
Compression=lzma2
SolidCompression=yes
CloseApplications=yes
RestartApplications=no
SetupIconFile=..\icons\icon.ico
UninstallDisplayIcon={app}\Kotonoha.exe
UninstallDisplayName=Kotonoha
WizardStyle=modern
LicenseFile=..\..\LICENSE

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
#if FileExists(AddBackslash(CompilerPath) + "Languages\Korean.isl")
Name: "korean"; MessagesFile: "compiler:Languages\Korean.isl"
#endif
Name: "japanese"; MessagesFile: "compiler:Languages\Japanese.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "..\..\dist\Kotonoha\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Kotonoha"; Filename: "{app}\Kotonoha.exe"
Name: "{autodesktop}\Kotonoha"; Filename: "{app}\Kotonoha.exe"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Classes\Kotonoha.Comic"; ValueType: string; ValueData: "Comic archive"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\Kotonoha.Comic\DefaultIcon"; ValueType: string; ValueData: "{app}\Kotonoha.exe,0"
Root: HKCU; Subkey: "Software\Classes\Kotonoha.Comic\shell\open\command"; ValueType: string; ValueData: """{app}\Kotonoha.exe"" ""%1"""
Root: HKCU; Subkey: "Software\Classes\.cbz\OpenWithProgids"; ValueType: string; ValueName: "Kotonoha.Comic"; ValueData: ""; Flags: uninsdeletevalue
Root: HKCU; Subkey: "Software\Classes\.zip\OpenWithProgids"; ValueType: string; ValueName: "Kotonoha.Comic"; ValueData: ""; Flags: uninsdeletevalue

[Run]
Filename: "{app}\Kotonoha.exe"; Description: "{cm:LaunchProgram,Kotonoha}"; Flags: nowait postinstall skipifsilent
