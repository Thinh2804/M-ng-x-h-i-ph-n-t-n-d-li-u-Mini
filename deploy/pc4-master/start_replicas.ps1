# PC4 - Shard rs3 vung NAM ban chinh (27018) + ban sao rs2 vung TRUNG (27022). Chay truoc khi khoi tao cum.
# Nen dung deploy\setup\setup_pc4.ps1 (tu lam ca chuoi: firewall, node, mongos, Neo4j, API, web).
$ErrorActionPreference = "Stop"
$mongod = (Get-ChildItem "C:\Program Files\MongoDB\Server" -Directory | Sort-Object Name | Select-Object -Last 1).FullName + "\bin\mongod.exe"
New-Item -ItemType Directory -Force -Path C:\data\shard3, C:\data\shard2-secondary, C:\data\log | Out-Null
foreach ($cfg in "shard2-secondary", "shard3") {
    Write-Host "==> Khoi dong $cfg ..."
    Start-Process $mongod -WindowStyle Minimized -ArgumentList "--config", "`"$PSScriptRoot\$cfg.cfg`""
}
Write-Host "==> Xong. Giu nguyen cac cua so mongod dang thu nho."
