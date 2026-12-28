Option Explicit
Dim shell, fileSystem, loopPath, session, processes, row
loopPath = WScript.Arguments.Item(0)
Set fileSystem = CreateObject("Scripting.FileSystemObject")
If Not fileSystem.FileExists(loopPath) Then WScript.Quit 2
Set shell = CreateObject("WScript.Shell")
' Starting a second copy can reopen the tray application's settings window.
On Error Resume Next
Set session = GetObject("winmgmts:\\.\root\cimv2")

Set processes = session.ExecQuery("SELECT * FROM Win32_Process WHERE Name='loopMIDI.exe'")
For Each row In processes
    If Not IsNull(row.ExecutablePath) Then
        If LCase(row.ExecutablePath) = LCase(loopPath) Then
            Dim domain, user
            If row.GetOwner(user, domain) = 0 Then
                If LCase(domain & "\" & user) = LCase(shell.ExpandEnvironmentStrings("%USERDOMAIN%\%USERNAME%")) Then WScript.Quit 0
            End If
        End If
    End If
Next
On Error GoTo 0
WScript.Quit shell.Run(Chr(34) & loopPath & Chr(34), 0, False)