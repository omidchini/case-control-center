param(
    [Parameter(Mandatory)][int]$Width,
    [Parameter(Mandatory)][int]$Height,
    [Parameter(Mandatory)][string]$OutFile
)
Add-Type -AssemblyName System.Drawing

$bitmap = New-Object System.Drawing.Bitmap $Width, $Height
$canvas = [System.Drawing.Graphics]::FromImage($bitmap)
$canvas.TextRenderingHint = [System.Drawing.Text.TextRenderingHint]::AntiAlias

$colours = 'Red', 'Orange', 'Yellow', 'Lime', 'Cyan', 'Blue', 'Magenta', 'White'
$barWidth = [math]::Ceiling($Width / $colours.Count)
for ($i = 0; $i -lt $colours.Count; $i++) {
    $brush = New-Object System.Drawing.SolidBrush ([System.Drawing.Color]::FromName($colours[$i]))
    $canvas.FillRectangle($brush, $i * $barWidth, 0, $barWidth, [int]($Height / 3))
    $brush.Dispose()
}
$canvas.FillRectangle([System.Drawing.Brushes]::Black, 0, [int]($Height / 3), $Width, $Height)
$canvas.DrawRectangle((New-Object System.Drawing.Pen ([System.Drawing.Color]::White), 4), 2, 2, $Width - 4, $Height - 4)

$font = New-Object System.Drawing.Font 'Segoe UI', ([math]::Max(14, [int]($Width / 24))), ([System.Drawing.FontStyle]::Bold)
$lines = "Picture mode works", "$Width x $Height", (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), 'top left = red bar'
$y = [int]($Height / 3) + 20
foreach ($line in $lines) {
    $canvas.DrawString($line, $font, [System.Drawing.Brushes]::White, 24, $y)
    $y += [int]($font.GetHeight() * 1.2)
}

$codec = [System.Drawing.Imaging.ImageCodecInfo]::GetImageEncoders() | Where-Object MimeType -eq 'image/jpeg'
$quality = New-Object System.Drawing.Imaging.EncoderParameters 1
$quality.Param[0] = New-Object System.Drawing.Imaging.EncoderParameter ([System.Drawing.Imaging.Encoder]::Quality), 85L
$bitmap.Save($OutFile, $codec, $quality)
$font.Dispose(); $canvas.Dispose(); $bitmap.Dispose()
Get-Item $OutFile | Select-Object FullName, Length
