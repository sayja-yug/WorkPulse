# Render the WorkPulse mark at each platform's native pixel sizes on Windows.
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing
$root = Split-Path -Parent $PSScriptRoot
$res = Join-Path $root 'android/app/src/main/res'
$ios = Join-Path $root 'ios/Runner/Assets.xcassets'
function Write-WorkPulseMark([string]$path, [int]$size, [float]$scale, [switch]$transparent) {
    $format = if ($transparent) { 'Format32bppArgb' } else { 'Format24bppRgb' }
    $bitmap = [Drawing.Bitmap]::new($size, $size, [Drawing.Imaging.PixelFormat]$format)
    $canvas = [Drawing.Graphics]::FromImage($bitmap)
    $cream = [Drawing.SolidBrush]::new([Drawing.ColorTranslator]::FromHtml('#FFF9E9'))
    $gold = [Drawing.SolidBrush]::new([Drawing.ColorTranslator]::FromHtml('#EBC276'))
    $leaf = [Drawing.Drawing2D.GraphicsPath]::new()
    try {
        if (!$transparent) { $canvas.Clear([Drawing.ColorTranslator]::FromHtml('#163B2C')) }
        $canvas.SmoothingMode = 'AntiAlias'
        $canvas.TranslateTransform($size/2, $size/2)
        $canvas.ScaleTransform($size*$scale/100, $size*$scale/100)
        $canvas.TranslateTransform(-50, -50)
        [Drawing.PointF[]]$pulse = @(
            '10,30','23,30','33,61','45,26','55,26','67,61',
            '73,43','86,43','73,78','61,78','50,46','39,78','27,78'
        ) | ForEach-Object {
            $x, $y = $_.Split(',')
            [Drawing.PointF]::new($x, $y)
        }
        $canvas.FillPolygon($cream, $pulse)
        $leaf.AddBezier(73,37,73,23,83,22,92,19)
        $leaf.AddBezier(92,19,90,31,85,37,73,37)
        $canvas.FillPath($gold, $leaf)
        [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($path)) | Out-Null
        $bitmap.Save($path, [Drawing.Imaging.ImageFormat]::Png)
    } finally {
        $leaf.Dispose()
        $cream.Dispose()
        $gold.Dispose()
        $canvas.Dispose()
        $bitmap.Dispose()
    }
}
Write-WorkPulseMark "$root/assets/workpulse.png" 384 0.88
Write-WorkPulseMark "$res/drawable-xxxhdpi/workpulse_foreground.png" 432 0.66 -transparent
Write-WorkPulseMark "$res/drawable-xxxhdpi/workpulse_splash.png" 1152 0.5 -transparent
$sizes = @{mdpi=48; hdpi=72; xhdpi=96; xxhdpi=144; xxxhdpi=192}
foreach ($density in $sizes.Keys) {
    Write-WorkPulseMark "$res/mipmap-$density/ic_launcher.png" $sizes[$density] 0.88
}
$icons = "$ios/AppIcon.appiconset"
foreach ($icon in (Get-Content "$icons/Contents.json" -Raw | ConvertFrom-Json).images) {
    $pixels = [double]$icon.size.Split('x')[0] * [int]$icon.scale.TrimEnd('x')
    Write-WorkPulseMark "$icons/$($icon.filename)" $pixels 0.88
}
foreach ($ratio in 1,2,3) {
    $suffix = if ($ratio -gt 1) { "@${ratio}x" } else { '' }
    Write-WorkPulseMark "$ios/LaunchImage.imageset/LaunchImage$suffix.png" (144*$ratio) 1 -transparent
}
