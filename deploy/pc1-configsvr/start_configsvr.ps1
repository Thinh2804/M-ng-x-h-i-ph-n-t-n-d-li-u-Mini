# PC1 - Config server (cfgrs, 27019) + 3 arbiter (rs1 27041, rs2 27042, rs3 27043). Khong luu du lieu nguoi dung.
# Nen dung deploy\setup\setup_node.ps1 -Role PC1 (tu mo firewall, kiem tra cong).
$ErrorActionPreference = "Stop"
$mongod = (Get-ChildItem "C:\Program Files\MongoDB\Server" -Directory | Sort-Object Name | Select-Object -Last 1).FullName + "\bin\mongod.exe"
New-Item -ItemType Directory -Force -Path C:\data\configsvr, C:\data\arbiter-rs1, C:\data\arbiter-rs2, C:\data\arbiter-rs3, C:\data\log | Out-Null
foreach ($cfg in "configsvr", "arbiter-rs1", "arbiter-rs2", "arbiter-rs3") {
    Write-Host "==> Khoi dong $cfg ..."
    Start-Process $mongod -WindowStyle Minimized -ArgumentList "--config", "`"$PSScriptRoot\$cfg.cfg`""
}
Write-Host "==> Xong. Giu nguyen cac cua so mongod dang thu nho."
