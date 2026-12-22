$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$launcher = Join-Path $root 'Start Nora Local.cmd'
if (-not (Test-Path -LiteralPath $launcher -PathType Leaf)) { throw 'Nora launcher missing.' }
Add-Type -AssemblyName System.Drawing
$iconPath = Join-Path $root 'NET.Navi.ico'
# Original geometric PET-inspired emblem, generated locally.
$bitmap = [System.Drawing.Bitmap]::new(256,256)
$graphics = [System.Drawing.Graphics]::FromImage($bitmap)
$graphics.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
$dark = [System.Drawing.SolidBrush]::new([System.Drawing.Color]::FromArgb(17,27,49))
$cyan = [System.Drawing.SolidBrush]::new([System.Drawing.Color]::FromArgb(52,220,240))
$white = [System.Drawing.SolidBrush]::new([System.Drawing.Color]::White)
$pen = [System.Drawing.Pen]::new([System.Drawing.Color]::FromArgb(52,220,240),9)
$png = [System.IO.MemoryStream]::new()
try {
    $graphics.Clear([System.Drawing.Color]::Transparent)
    $graphics.FillEllipse($dark,8,8,240,240)
    $graphics.DrawEllipse($pen,13,13,230,230)
    $graphics.FillPolygon($cyan,[System.Drawing.Point[]]@(
        [System.Drawing.Point]::new(60,181),[System.Drawing.Point]::new(60,75),
        [System.Drawing.Point]::new(83,75),[System.Drawing.Point]::new(173,145),
        [System.Drawing.Point]::new(173,75),[System.Drawing.Point]::new(196,75),
        [System.Drawing.Point]::new(196,181),[System.Drawing.Point]::new(173,181),
        [System.Drawing.Point]::new(83,111),[System.Drawing.Point]::new(83,181)))
    $graphics.FillEllipse($white,119,38,18,18)
    $graphics.FillEllipse($white,119,200,18,18)
    $bitmap.Save($png,[System.Drawing.Imaging.ImageFormat]::Png)
    $bytes = $png.ToArray()
    # ICO container with a single 256x256 PNG image.
    $stream = [System.IO.File]::Create($iconPath)
    $writer = [System.IO.BinaryWriter]::new($stream)
    try {
        $writer.Write([uint16]0); $writer.Write([uint16]1); $writer.Write([uint16]1)
        $writer.Write([byte]0); $writer.Write([byte]0); $writer.Write([byte]0); $writer.Write([byte]0)
        $writer.Write([uint16]1); $writer.Write([uint16]32)
        $writer.Write([uint32]$bytes.Length); $writer.Write([uint32]22)
        $writer.Write([byte[]]$bytes)
    } finally { $writer.Dispose() }
} finally {
    $png.Dispose(); $pen.Dispose(); $white.Dispose(); $cyan.Dispose(); $dark.Dispose()
    $graphics.Dispose(); $bitmap.Dispose()
}
$shell = New-Object -ComObject WScript.Shell
$linkPath = Join-Path $root 'NET.Navi.lnk'
$link = $shell.CreateShortcut($linkPath)
$python = (Get-Command python.exe -ErrorAction Stop).Source
$pythonw = Join-Path (Split-Path -Parent $python) 'pythonw.exe'
if (-not (Test-Path -LiteralPath $pythonw -PathType Leaf)) { throw 'pythonw.exe missing. Install standard Windows Python with Tkinter.' }
$link.TargetPath = $pythonw
$link.Arguments = '"' + (Join-Path $root 'personality_ui.py') + '"'
$link.WorkingDirectory = $root
$link.IconLocation = "$iconPath,0"
$link.Description = 'Launch Nora Local - NET.Navi'
$link.Save()
Write-Host "Created $linkPath"
$desktop = [Environment]::GetFolderPath('DesktopDirectory')
Copy-Item -LiteralPath $linkPath -Destination (Join-Path $desktop 'NET.Navi.lnk') -Force
Write-Host 'Updated NET.Navi shortcut on your desktop. Keep NET.Navi.ico in this project folder.'
