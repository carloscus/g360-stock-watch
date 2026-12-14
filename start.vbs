' g360-stock-watch - Inicio silencioso (sin ventana de consola)
' Ejecuta la app en segundo plano via system tray

Set WshShell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")

' Obtener directorio del script
scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)

' Cambiar al directorio del proyecto
WshShell.CurrentDirectory = scriptDir

' Verificar que uv esta disponible
uvPath = WshShell.ExpandEnvironmentStrings("%USERPROFILE%") & "\.cargo\bin\uv.exe"
If Not fso.FileExists(uvPath) Then
    ' Intentar uv en PATH
    uvPath = "uv"
End If

' Sincronizar dependencias si falta .venv
If Not fso.FolderExists(scriptDir & "\.venv") Then
    WshShell.Run "cmd /c cd /d """ & scriptDir & """ && uv sync --extra dev", 0, True
End If

' Ejecutar la app sin ventana de consola
WshShell.Run "cmd /c cd /d """ & scriptDir & """ && uv run python main.py", 0, False

' Notificacion (opcional, comentar si no se desea)
' WshShell.Popup "Stock Watch iniciado en la bandeja del sistema.", 3, "Stock Watch", 64
