; Windows 설치 파일 (Inno Setup 6). 관리자 권한 없이 사용자 폴더(%LOCALAPPDATA%\Programs\Kotonoha)에 설치한다.
; 사용(저장소 루트, PyInstaller 빌드 뒤): iscc /DAppVersion=<버전> packaging\windows\kotonoha.iss
; 결과: dist\Kotonoha-<버전>-windows-x64-setup.exe
;
; - 업데이트(updates.py)는 같은 AppId의 설치 파일을 열어 덮어 설치한다. 돌고 있는 앱은 설치 프로그램이 닫는다.
; - 제거 프로그램(unins000.exe)이 exe 옆에 있으면 앱은 자신을 "설치판"으로 본다 (포터블 zip과 구분).
; - zip·CBZ의 "연결 프로그램"에 Kotonoha를 넣는다 (기본 앱은 바꾸지 않는다).
; - 제거: 앱이 켜져 있으면 닫고 지운다 (파일이 잠겨 "일부 요소를 제거할 수 없음"이 뜨지 않게).
;   첫 화면에서 서재·모델(%LOCALAPPDATA%\Kotonoha)도 지울지 묻는다. 조용한 제거는 지우지 않는다.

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

#define HasKorean FileExists(AddBackslash(CompilerPath) + "Languages\Korean.isl")

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
#if HasKorean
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

[CustomMessages]
english.RemoveTitle=Uninstall Kotonoha
english.RemoveData=Also delete the library and downloaded models
english.RemoveDataNote=This deletes every translation record and series bible, and can't be undone. If you keep them, you can pick up where you left off after reinstalling.
english.RemoveContinue=Continue
english.AppRunning=Kotonoha is running. Close it and continue uninstalling?
english.AppStillRunning=Couldn't close Kotonoha. Close it yourself, then try again.
#if HasKorean
korean.RemoveTitle=Kotonoha 제거
korean.RemoveData=서재와 내려받은 모델도 지우기
korean.RemoveDataNote=번역 기록과 설정집이 모두 지워지며 되돌릴 수 없습니다. 남겨 두면 다시 설치했을 때 이어서 쓸 수 있습니다.
korean.RemoveContinue=계속
korean.AppRunning=Kotonoha가 켜져 있습니다. 앱을 닫고 제거를 계속할까요?
korean.AppStillRunning=Kotonoha를 닫지 못했습니다. 직접 닫은 뒤 다시 시도해 주세요.
#endif
japanese.RemoveTitle=Kotonoha のアンインストール
japanese.RemoveData=ライブラリとダウンロードしたモデルも削除する
japanese.RemoveDataNote=翻訳の記録と設定集がすべて削除され、元に戻せません。残しておけば、もう一度インストールしたときに続きから使えます。
japanese.RemoveContinue=続行
japanese.AppRunning=Kotonoha が起動しています。アプリを終了してアンインストールを続けますか?
japanese.AppStillRunning=Kotonoha を終了できませんでした。ご自身で終了してから、もう一度お試しください。

[Code]
const
  AppMutex = 'Kotonoha.App';  { desktop.py의 APP_MUTEX와 같은 이름 }

var
  DeleteData: Boolean;

{ 앱이 켜져 있으면 (창 없이 남은 프로세스 포함) 묻고 닫는다. 켜진 채로 지우면 잠긴 파일이 남는다. }
function CloseRunningApp(): Boolean;
var
  Code, I: Integer;
begin
  Result := True;
  if not CheckForMutexes(AppMutex) then
    Exit;
  if SuppressibleMsgBox(CustomMessage('AppRunning'), mbConfirmation, MB_OKCANCEL, IDOK) <> IDOK then begin
    Result := False;
    Exit;
  end;
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /T /IM Kotonoha.exe', '', SW_HIDE, ewWaitUntilTerminated, Code);
  for I := 1 to 50 do begin
    if not CheckForMutexes(AppMutex) then
      Exit;
    Sleep(100);
  end;
  SuppressibleMsgBox(CustomMessage('AppStillRunning'), mbError, MB_OK, IDOK);
  Result := False;
end;

{ 첫 화면: 서재·모델도 지울지 체크박스로 묻는다. 취소하면 False. }
function AskDeleteData(): Boolean;
var
  Form: TSetupForm;
  Box: TNewCheckBox;
  Note: TNewStaticText;
  OK, Cancel: TNewButton;
begin
#if Ver >= EncodeVer(6, 6, 0)
  Form := CreateCustomForm(440, 150, False, True);  { 6.6부터 크기를 DPI에 맞춰 스스로 늘린다 }
#else
  Form := CreateCustomForm();
  Form.ClientWidth := ScaleX(440);
  Form.ClientHeight := ScaleY(150);
#endif
  try
    Form.Caption := CustomMessage('RemoveTitle');

    Box := TNewCheckBox.Create(Form);
    Box.Parent := Form;
    Box.Left := ScaleX(16);
    Box.Top := ScaleY(16);
    Box.Width := Form.ClientWidth - ScaleX(32);
    Box.Height := ScaleY(20);
    Box.Caption := CustomMessage('RemoveData');
    Box.Checked := False;

    Note := TNewStaticText.Create(Form);
    Note.Parent := Form;
    Note.Left := ScaleX(34);
    Note.Top := ScaleY(42);
    Note.Width := Form.ClientWidth - ScaleX(50);
    Note.AutoSize := False;
    Note.WordWrap := True;
    Note.Height := ScaleY(48);
    Note.Caption := CustomMessage('RemoveDataNote');

    OK := TNewButton.Create(Form);
    OK.Parent := Form;
    OK.Caption := CustomMessage('RemoveContinue');
    OK.Width := ScaleX(88);
    OK.Height := ScaleY(26);
    OK.Left := Form.ClientWidth - ScaleX(88 + 8 + 88 + 16);
    OK.Top := Form.ClientHeight - ScaleY(26 + 14);
    OK.ModalResult := mrOk;
    OK.Default := True;

    Cancel := TNewButton.Create(Form);
    Cancel.Parent := Form;
    Cancel.Caption := SetupMessage(msgButtonCancel);
    Cancel.Width := ScaleX(88);
    Cancel.Height := ScaleY(26);
    Cancel.Left := Form.ClientWidth - ScaleX(88 + 16);
    Cancel.Top := OK.Top;
    Cancel.ModalResult := mrCancel;
    Cancel.Cancel := True;

    Form.ActiveControl := OK;
    Result := Form.ShowModal() = mrOk;
    DeleteData := Result and Box.Checked;
  finally
    Form.Free();
  end;
end;

function InitializeUninstall(): Boolean;
begin
  DeleteData := False;
  if not UninstallSilent then begin
    Result := AskDeleteData();
    if not Result then
      Exit;
  end;
  Result := CloseRunningApp();
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if (CurUninstallStep = usPostUninstall) and DeleteData then
    DelTree(ExpandConstant('{localappdata}\Kotonoha'), True, True, True);  { 설치 폴더({localappdata}\Programs\Kotonoha)와 다르다 }
end;
