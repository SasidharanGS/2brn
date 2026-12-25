; "Launch 2brn at login" is an entry that Windows keeps, so uninstalling has to remove it.
; An update runs the old uninstaller too, and must keep it. The names are Electron's.
!macro customUnInstall
  ${ifNot} ${isUpdated}
    DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "electron.app.2brn"
    DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run" "electron.app.2brn"
  ${endIf}
!macroend
