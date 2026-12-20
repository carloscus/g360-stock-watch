' g360-stock-watch - Inicio silencioso (sin ventana de consola)
' Ejecuta la app en segundo plano via system tray.
'
' Estrategia: prefiere el Python local del venv (.venv\Scripts\python.exe) para
' no depender de uv, de la red ni del PATH. Si no existe el venv, se usa el
' fallback con uv (busca uv.exe en %USERPROFILE%\.cargo\bin, si no en PATH).

Set WshShell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")

' Obtener directorio del script (donde está este archivo .vbs)
scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)

' Cambiar al directorio del proyecto (current dir para main.py)
WshShell.CurrentDirectory = scriptDir

' Ruta preferida: Python del entorno virtual local del repo.
pythonExe = scriptDir & "\.venv\Scripts\python.exe"

' q = comilla doble, para construir comandos sin escapado ambiguo de comillas.
q = Chr(34)

If fso.FileExists(pythonExe) Then
    ' Ejecutar main.py con el Python del venv, sin ventana de consola.
    ' current dir ya esta seteado a scriptDir, así que main.py se encuentra.
    cmd = q & pythonExe & q & " " & q & scriptDir & "\main.py" & q
    WshShell.Run cmd, 0, False
Else
    ' Fallback con uv: buscar uv.exe en .cargo del usuario, si no en PATH.
    uvPath = WshShell.ExpandEnvironmentStrings("%USERPROFILE%") & "\.cargo\bin\uv.exe"
    If Not fso.FileExists(uvPath) Then
        ' Intentar uv en PATH
        uvPath = "uv"
    End If

    ' Sincronizar dependencias si falta .venv
    If Not fso.FolderExists(scriptDir & "\.venv") Then
        syncCmd = "cmd /c cd /d " & q & scriptDir & q & " && " & q & uvPath & q & " sync --extra dev"
        WshShell.Run syncCmd, 0, True
    End If

    ' Ejecutar la app sin ventana de consola
    runCmd = "cmd /c cd /d " & q & scriptDir & q & " && " & q & uvPath & q & " run python main.py"
    WshShell.Run runCmd, 0, False
End If

' Notificacion (opcional, comentar si no se desea)
' WshShell.Popup "Stock Watch iniciado en la bandeja del sistema.", 3, "Stock Watch", 64
