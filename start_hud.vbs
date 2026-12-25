' DSH Agent HUD: start the HUD and the read-only DSH watcher without console windows.
' Used by the Windows Startup shortcut; can also be run manually.
Option Explicit
Dim sh, fso, root, pyw
Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
root = fso.GetParentFolderName(WScript.ScriptFullName)
sh.CurrentDirectory = root

pyw = sh.ExpandEnvironmentStrings("%USERPROFILE%") & _
    "\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\pythonw.exe"
If Not fso.FileExists(pyw) Then pyw = "pythonw.exe"

' Hidden window, do not wait for either process.
sh.Run """" & pyw & """ -u """ & root & "\agent_hud.py""", 0, False
sh.Run "powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File """ & _
    root & "\watch_dsh.ps1""", 0, False
