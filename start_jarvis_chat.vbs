Set WshShell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
baseDir = fso.GetParentFolderName(WScript.ScriptFullName)
pythonw = baseDir & "\.venv\Scripts\pythonw.exe"
script = baseDir & "\run_jarvis.py"
WshShell.CurrentDirectory = baseDir
WshShell.Run """" & pythonw & """ """ & script & """ --chat", 0, False
