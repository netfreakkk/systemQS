' Quick Settings — Silent Background Launcher (No Console Window)
Set WshShell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")

scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
scriptPath = scriptDir & "\quick_settings.pyw"

' Check standard pythonw locations
userApp = WshShell.ExpandEnvironmentStrings("%LOCALAPPDATA%")
pywDefault = userApp & "\Programs\Python\Python312\pythonw.exe"

If fso.FileExists(pywDefault) Then
    cmd = """" & pywDefault & """ """ & scriptPath & """"
Else
    cmd = "pythonw """ & scriptPath & """"
End If

WshShell.Run cmd, 0, False
