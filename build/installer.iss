; ============================================================
; 中文语音工坊 · Doc2Audio —— Inno Setup 安装包脚本（简体中文）
; 编译方式：ISCC.exe build\installer.iss
; 产物：dist\中文语音工坊_v2.2.0_Setup.exe
; 要求：先执行 python scripts\build_desktop.py 生成 dist\Doc2AudioStudio\
; ============================================================

#define MyAppName "中文语音工坊"
#define MyAppNameEn "Doc2Audio Studio"
#define MyAppVersion "2.2.0"
#define MyAppPublisher "ruY9527"
#define MyAppURL "https://github.com/ruY9527/doc2audio-zh-studio"
#define MyAppExeName "中文语音工坊.exe"
#define SourceDir "..\dist\Doc2AudioStudio"

[Setup]
AppId={{8F3C41B7-2D6A-4E19-9C7B-2A5E4D8B1F60}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
AppUpdatesURL={#MyAppURL}
DefaultDirName={autopf}\Doc2AudioStudio
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
; 默认按当前用户安装（装到 %LOCALAPPDATA%\Programs，不需要 UAC），
; 也可以在向导里切换成「为所有用户安装」（管理员权限，装到 Program Files）。
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=..\dist
OutputBaseFilename=中文语音工坊_v{#MyAppVersion}_Setup
SetupIconFile=..\assets\app.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppName} {#MyAppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
; 中文界面
ShowLanguageDialog=no

[Languages]
Name: "chinesesimplified"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式(&D)"; GroupDescription: "附加任务:"
Name: "quicklaunchicon"; Description: "创建开始菜单快捷方式"; GroupDescription: "附加任务:"

[Files]
Source: "{#SourceDir}\{#MyAppExeName}"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#SourceDir}\*"; Excludes: "{#MyAppExeName}"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\卸载 {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon
Name: "{userappdata}\Microsoft\Internet Explorer\Quick Launch\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: quicklaunchicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "立即启动 {#MyAppName}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; 卸载时只清理日志目录，用户数据交由下面的询问决定
Type: filesandordirs; Name: "{app}\_internal"

[Code]
var
  RemoveDataPage: TInputOptionWizardPage;

procedure InitializeWizard;
begin
  RemoveDataPage := CreateInputOptionPage(wpSelectTasks,
    '卸载时是否删除用户数据',
    '语音工坊会在数据目录保存生成的音频、字幕与历史记录。',
    '请选择卸载本程序时的处理方式（安装时不影响，仅作记录）：',
    True, False);
  RemoveDataPage.Add('保留我的音频与历史记录（推荐）');
  RemoveDataPage.Add('一并删除所有生成的文件');
end;

function DataDirCandidates(): TArrayOfString;
var
  LocalAppData: String;
begin
  SetArrayLength(Result, 2);
  Result[0] := ExpandConstant('{app}\data');
  if RegQueryStringValue(HKCU, 'Environment', 'LOCALAPPDATA', LocalAppData) then
    Result[1] := LocalAppData + '\Doc2AudioStudio\data'
  else
    Result[1] := ExpandConstant('{localappdata}\Doc2AudioStudio\data');
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Dirs: TArrayOfString;
  I: Integer;
  Answer: Integer;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    if RemoveDataPage.SelectedValueIndex = 1 then
    begin
      Dirs := DataDirCandidates();
      for I := 0 to GetArrayLength(Dirs) - 1 do
      begin
        if DirExists(Dirs[I]) then
          DelTree(Dirs[I], True, True, True);
      end;
    end
    else if DirExists(ExpandConstant('{app}\data')) then
    begin
      Answer := MsgBox('是否同时删除保存在程序目录下的音频与历史记录？' + #13#10 +
        ExpandConstant('{app}\data'), mbConfirmation, MB_YESNO);
      if Answer = IDYES then
        DelTree(ExpandConstant('{app}\data'), True, True, True);
    end;
  end;
end;
