; J.A.R.V.I.S. — installateur Windows (Inno Setup 6). Construit par .github/workflows/release.yml :
;   iscc /DMyVersion=2.2.27 installer\jarvis.iss   ->   Jarvis-Setup.exe
; Installation pour l'utilisateur (pas besoin d'être administrateur) dans AppData\Local\Programs\Jarvis :
; les mises à jour automatiques de Jarvis peuvent remplacer les fichiers sans demander de droits.
#ifndef MyVersion
  #define MyVersion "0.0.0"
#endif

[Setup]
AppId=JarvisAssistant
AppName=J.A.R.V.I.S.
AppVersion={#MyVersion}
AppVerName=J.A.R.V.I.S. {#MyVersion}
AppPublisher=Jarvis
AppPublisherURL=https://github.com/tomascdj0903/jarvis
AppSupportURL=https://github.com/tomascdj0903/jarvis
VersionInfoVersion={#MyVersion}
VersionInfoDescription=Installation de J.A.R.V.I.S.
DefaultDirName={localappdata}\Programs\Jarvis
DefaultGroupName=Jarvis
DisableProgramGroupPage=yes
DisableDirPage=yes
DisableReadyPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..
OutputBaseFilename=Jarvis-Setup
SetupIconFile=..\assets\jarvis.ico
UninstallDisplayIcon={app}\Jarvis.exe
UninstallDisplayName=J.A.R.V.I.S.
WizardStyle=modern
WizardImageFile=wizard.bmp,wizard_x2.bmp
WizardSmallImageFile=wizard_small.bmp,wizard_small_x2.bmp
Compression=lzma2/max
SolidCompression=yes
CloseApplications=no
RestartApplications=no

[Languages]
Name: "fr"; MessagesFile: "compiler:Languages\French.isl"

[Messages]
fr.WelcomeLabel2=Jarvis, votre assistant vocal, va être installé sur cet ordinateur.%n%nAucun droit administrateur n'est nécessaire. Les mises à jour se feront ensuite toutes seules.

[Tasks]
Name: "desktopicon"; Description: "Créer un raccourci sur le Bureau"; GroupDescription: "Raccourcis :"
Name: "startup"; Description: "Démarrer Jarvis avec Windows (recommandé)"; GroupDescription: "Démarrage :"

[Files]
Source: "..\dist\Jarvis\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
; Jarvis offert, ancienne façon : « cadeau.jarvis » posé à côté de l'installateur (clé USB) -> lu puis effacé au 1er lancement
Source: "{src}\cadeau.jarvis"; DestDir: "{userappdata}\Jarvis"; Flags: external skipifsourcedoesntexist

[Icons]
Name: "{userprograms}\Jarvis"; Filename: "{app}\Jarvis.exe"; WorkingDir: "{app}"; Comment: "Assistant vocal J.A.R.V.I.S."
Name: "{userdesktop}\Jarvis"; Filename: "{app}\Jarvis.exe"; WorkingDir: "{app}"; Tasks: desktopicon
; même nom que le raccourci que Jarvis gère lui-même (Réglages -> démarrer avec Windows)
Name: "{userstartup}\Jarvis"; Filename: "{app}\Jarvis.exe"; WorkingDir: "{app}"; Tasks: startup

[Run]
; Jarvis offert en UN SEUL fichier : le cadeau est collé à la fin de cet installateur, Jarvis l'en sort (cadeau.extract)
Filename: "{app}\Jarvis.exe"; Parameters: "--cadeau-setup ""{srcexe}"""; WorkingDir: "{app}"; StatusMsg: "Préparation de Jarvis…"; Flags: runhidden waituntilterminated
Filename: "{app}\Jarvis.exe"; WorkingDir: "{app}"; Description: "Lancer Jarvis maintenant"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; {app} est toujours AppData\Local\Programs\Jarvis (dossier non modifiable) : on peut l'effacer en entier,
; y compris les fichiers ajoutés plus tard par les mises à jour automatiques
Type: filesandordirs; Name: "{app}.prev"
Type: filesandordirs; Name: "{app}"
Type: files; Name: "{userstartup}\Jarvis.lnk"

[Code]
procedure CloseJarvis();
var
  Code: Integer;
begin
  { Jarvis ouvert (orbe, icône près de l'horloge) : on le ferme avant de remplacer ou d'effacer ses fichiers }
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /IM Jarvis.exe', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Sleep(800);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  CloseJarvis();
  Result := '';
end;

function InitializeUninstall(): Boolean;
begin
  CloseJarvis();
  Result := True;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then
    if SuppressibleMsgBox('Supprimer aussi vos réglages Jarvis (clés API, voix apprise, mémoire, rappels, historique) ?'
       + #13#10#13#10 + 'Répondez « Non » si vous comptez réinstaller Jarvis : vous retrouverez tout.',
       mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) = IDYES then
      DelTree(ExpandConstant('{userappdata}\Jarvis'), True, True, True);
end;
