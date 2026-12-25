# Tải VcXsrv (X server mã nguồn mở, GPL, còn được bảo trì) vào thư mục x11\vcxsrv cạnh script này.
# Chạy:  powershell -ExecutionPolicy Bypass -File get_xserver.ps1
# Hoặc tự tải Xming / VcXsrv rồi đặt vào x11\ (xem README).
$ErrorActionPreference = "Stop"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$dest = Join-Path $root "x11\vcxsrv"
$tmp  = Join-Path $env:TEMP "vcxsrv-installer.exe"

Write-Host "Tra cuu ban VcXsrv moi nhat tren GitHub..."
$rel   = Invoke-RestMethod "https://api.github.com/repos/marchaesen/vcxsrv/releases/latest" -Headers @{ "User-Agent" = "RemoteTabs" }
$asset = $rel.assets | Where-Object { $_.name -match "64.*installer\.exe$" } | Select-Object -First 1
if (-not $asset) { throw "Khong tim thay file installer 64-bit trong release $($rel.tag_name). Hay tai thu cong tu https://github.com/marchaesen/vcxsrv/releases" }

Write-Host "Tai $($asset.name) ($([math]::Round($asset.size/1MB,1)) MB)..."
Invoke-WebRequest $asset.browser_download_url -OutFile $tmp -UseBasicParsing
Write-Host ("SHA256: " + (Get-FileHash $tmp -Algorithm SHA256).Hash + "  (doi chieu voi trang release neu can)")

New-Item -ItemType Directory -Force $dest | Out-Null
$7z = @("7z.exe", "$env:ProgramFiles\7-Zip\7z.exe", "${env:ProgramFiles(x86)}\7-Zip\7z.exe") |
      ForEach-Object { (Get-Command $_ -ErrorAction SilentlyContinue).Source } | Where-Object { $_ } | Select-Object -First 1
if ($7z) {
    Write-Host "Giai nen bang 7-Zip (khong can quyen Admin)..."
    & $7z x $tmp "-o$dest" -y | Out-Null
    Remove-Item -Recurse -Force (Join-Path $dest '$PLUGINSDIR'), (Join-Path $dest '[NSIS].nsi') -ErrorAction SilentlyContinue
} else {
    Write-Host "Khong co 7-Zip -> cai im lang vao thu muc (co the hien UAC)..."
    $p = Start-Process $tmp -ArgumentList "/S", "/D=$dest" -Wait -PassThru
    if ($p.ExitCode -ne 0) { throw "Installer tra ve ma loi $($p.ExitCode)" }
}
Remove-Item $tmp -Force -ErrorAction SilentlyContinue

if (Test-Path (Join-Path $dest "vcxsrv.exe")) { Write-Host "Xong: $dest\vcxsrv.exe" }
else { throw "Khong thay vcxsrv.exe trong $dest. Hay cai VcXsrv thu cong roi chep thu muc cai dat vao x11\vcxsrv." }
