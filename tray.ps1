# Job Hunt in the notification area (system tray): left-click opens the app, right-click for the menu.
# Starts the local server if it is not already running. Launch with start.bat.
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
$root = $PSScriptRoot
$url = 'http://127.0.0.1:8765'
$mutex = New-Object Threading.Mutex($false, 'Local\JobHuntTray')
if (-not $mutex.WaitOne(0)) { Start-Process $url; exit }   # already running: just open the app

$script:server = $null
function Test-Up { try { $c = New-Object Net.Sockets.TcpClient; $c.Connect('127.0.0.1', 8765); $c.Close(); $true } catch { $false } }
function Start-Server {
    if (Test-Up) { return }
    $py = Join-Path $root 'python\pythonw.exe'   # bundled in the ready-to-run download
    if (-not (Test-Path $py)) { $py = (Get-Command pythonw.exe -ErrorAction SilentlyContinue).Source }
    if (-not $py) { $py = (Get-Command pyw.exe -ErrorAction SilentlyContinue).Source }
    if (-not $py) {
        [Windows.Forms.MessageBox]::Show('Python was not found. Install it from https://www.python.org/downloads/ (tick "Add python.exe to PATH"), then start Job Hunt again.', 'Job Hunt') | Out-Null
        exit
    }
    $script:server = Start-Process $py -ArgumentList 'app.py', '--no-browser' -WorkingDirectory $root -WindowStyle Hidden -PassThru
    for ($i = 0; $i -lt 30 -and -not (Test-Up); $i++) { Start-Sleep -Milliseconds 200 }
}
function Open-App { Start-Server; Start-Process $url }

$startup = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs\Startup\Job Hunt.lnk'
function Set-Startup($on) {
    if ($on) {
        $s = (New-Object -ComObject WScript.Shell).CreateShortcut($startup)
        $s.TargetPath = (Get-Command powershell.exe).Source
        $s.Arguments = "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$root\tray.ps1`" -Quiet"
        $s.WorkingDirectory = $root; $s.IconLocation = "$root\icon.ico"; $s.Save()
    } elseif (Test-Path $startup) { Remove-Item $startup }
}

$ni = New-Object Windows.Forms.NotifyIcon
$ni.Icon = New-Object Drawing.Icon (Join-Path $root 'icon.ico')
$ni.Text = 'Job Hunt'
$menu = New-Object Windows.Forms.ContextMenuStrip
$open = $menu.Items.Add('Open Job Hunt');       $open.Font = New-Object Drawing.Font($open.Font, 'Bold')
$exam = $menu.Items.Add('Open Exam tab')
$auto = $menu.Items.Add('Start with Windows');  $auto.CheckOnClick = $true; $auto.Checked = Test-Path $startup
$null = $menu.Items.Add('-')
$quit = $menu.Items.Add('Quit')
$open.add_Click({ Open-App })
$exam.add_Click({ Start-Server; Start-Process "$url/#doc=exam%2Fplan.md" })
$auto.add_Click({ Set-Startup $auto.Checked })
$quit.add_Click({
    $ni.Visible = $false
    if ($script:server -and -not $script:server.HasExited) { Stop-Process -Id $script:server.Id }
    [Windows.Forms.Application]::Exit()
})
$ni.ContextMenuStrip = $menu
$ni.add_MouseClick({ if ($_.Button -eq 'Left') { Open-App } })
$ni.Visible = $true

Start-Server
if ($args -notcontains '-Quiet') { Start-Process $url }
[Windows.Forms.Application]::Run()
$mutex.ReleaseMutex()
