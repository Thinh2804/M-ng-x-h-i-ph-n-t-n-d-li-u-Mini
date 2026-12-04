# PC2 - Config server (27019) + shard rs1 vung BAC ban chinh (27018) + ban sao rs3 vung NAM (27023).
# Nen dung deploy\setup\setup_node.ps1 -Role PC2 (tu mo firewall, kiem tra cong).
$ErrorActionPreference = "Stop"
$mongod = (Get-ChildItem "C:\Program Files\MongoDB\Server" -Directory | Sort-Object Name | Select-Object -Last 1).FullName + "\bin\mongod.exe"
New-Item -ItemType Directory -Force -Path C:\data\configsvr, C:\data\shard1, C:\data\shard3-secondary, C:\data\log | Out-Null
foreach ($cfg in "configsvr", "shard3-secondary", "shard1") {
    Write-Host "==> Khoi dong $cfg ..."
    Start-Process $mongod -WindowStyle Minimized -ArgumentList "--config", "`"$PSScriptRoot\$cfg.cfg`""
}
Write-Host "==> Xong. Giu nguyen cac cua so mongod dang thu nho."
