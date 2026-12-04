# MiniSocial - Kiem tra ket noi toi tung node va in chuoi ket noi (Compass, mongosh, Neo4j, web).
#
#   powershell -ExecutionPolicy Bypass -File C:\MiniSocial\scripts\ket_noi.ps1          # cum 4 may (IP trong .env)
#   powershell -ExecutionPolicy Bypass -File C:\MiniSocial\scripts\ket_noi.ps1 -Local   # ban gia lap 127.0.1.x
#   ... -Pc4 172.20.10.3 -Pc1 172.20.10.4 -Pc2 172.20.10.2 -Pc3 172.20.10.7            # may khong co .env (vd PC5)
#
# Chay tren bat ky may nao trong mang, khong can quyen Administrator. Khong in mat khau.
param(
    [switch]$Local,
    [string]$Pc1, [string]$Pc2, [string]$Pc3, [string]$Pc4
)
$ErrorActionPreference = "Stop"
$root = Resolve-Path "$PSScriptRoot\.."

if ($Local) {
    $Pc1, $Pc2, $Pc3, $Pc4 = "127.0.1.1", "127.0.1.2", "127.0.1.3", "127.0.1.4"
    $webHost = "127.0.0.1"
} else {
    $envFile = Join-Path $root ".env"
    if ((-not $Pc1 -or -not $Pc4) -and (Test-Path $envFile)) {
        Get-Content $envFile | Where-Object { $_ -match '^\s*(PC[1-4]_IP)\s*=\s*(.*)$' } | ForEach-Object {
            if (-not (Get-Variable ($matches[1] -replace '_IP', '') -ValueOnly -ErrorAction SilentlyContinue)) {
                Set-Variable ($matches[1] -replace '_IP', '') $matches[2].Trim()
            }
        }
    }
    if (-not ($Pc1 -and $Pc2 -and $Pc3 -and $Pc4)) {
        throw "Thieu IP: dien PC1_IP..PC4_IP trong .env, hoac truyen -Pc1 -Pc2 -Pc3 -Pc4, hoac dung -Local"
    }
    $webHost = $Pc4
}

# may, ip, cong, vai tro
$nodes = @(
    @("PC1", $Pc1, 27019, "config server (cfgrs)"),
    @("PC1", $Pc1, 27041, "arbiter rs1 (BAC)"),
    @("PC1", $Pc1, 27042, "arbiter rs2 (TRUNG)"),
    @("PC1", $Pc1, 27043, "arbiter rs3 (NAM)"),
    @("PC2", $Pc2, 27019, "config server (cfgrs)"),
    @("PC2", $Pc2, 27018, "rs1 BAC ban chinh"),
    @("PC2", $Pc2, 27023, "rs3 NAM ban sao"),
    @("PC3", $Pc3, 27019, "config server (cfgrs)"),
    @("PC3", $Pc3, 27018, "rs2 TRUNG ban chinh"),
    @("PC3", $Pc3, 27021, "rs1 BAC ban sao"),
    @("PC4", $Pc4, 27018, "rs3 NAM ban chinh"),
    @("PC4", $Pc4, 27022, "rs2 TRUNG ban sao"),
    @("PC4", $Pc4, 27017, "mongos (cua vao MongoDB)"),
    @("PC4", $Pc4, 7687, "Neo4j Bolt"),
    @("PC4", $Pc4, 7474, "Neo4j Browser"),
    @("PC4", $webHost, 8000, "API FastAPI"),
    @("PC4", $webHost, 8080, "Web UniConnect")
)

function Test-Node($ip, $port) {
    $c = New-Object Net.Sockets.TcpClient
    $sw = [Diagnostics.Stopwatch]::StartNew()
    try {
        $a = $c.BeginConnect($ip, $port, $null, $null)
        if (-not $a.AsyncWaitHandle.WaitOne(3000)) { return "CHAN", "het gio cho -> firewall chan hoac sai IP" }
        $c.EndConnect($a); return "MO", "$($sw.ElapsedMilliseconds) ms"
    } catch { return "DONG", "tu choi ngay -> chua bat tien trinh o cong nay" }
    finally { $c.Close() }
}

Write-Host ""
Write-Host "== Kiem tra ket noi toi tung node ==" -ForegroundColor Cyan
$down = 0
foreach ($n in $nodes) {
    $state, $why = Test-Node $n[1] $n[2]
    $color = @{ MO = "Green"; DONG = "Yellow"; CHAN = "Red" }[$state]
    if ($state -ne "MO") { $down++ }
    Write-Host ("  {0}  {1,-22} {2,-26} " -f $n[0], "$($n[1]):$($n[2])", $n[3]) -NoNewline
    Write-Host ("{0,-5}" -f $state) -ForegroundColor $color -NoNewline
    Write-Host " $why"
}
if ($down) { Write-Host "  => $down cong chua ket noi duoc" -ForegroundColor Yellow } else { Write-Host "  => tat ca deu MO" -ForegroundColor Green }

Write-Host ""
Write-Host "== Chuoi ket noi ==" -ForegroundColor Cyan
$lines = @(
    @("Toan bo du lieu (qua mongos)", "mongodb://${Pc4}:27017/social"),
    @("Vung BAC (rs1) - ca bo", "mongodb://${Pc2}:27018,${Pc3}:27021/social?replicaSet=rs1"),
    @("Vung TRUNG (rs2) - ca bo", "mongodb://${Pc3}:27018,${Pc4}:27022/social?replicaSet=rs2"),
    @("Vung NAM (rs3) - ca bo", "mongodb://${Pc4}:27018,${Pc2}:27023/social?replicaSet=rs3"),
    @("Vung BAC - ban chinh (chi doc)", "mongodb://${Pc2}:27018/social?directConnection=true"),
    @("Vung TRUNG - ban chinh (chi doc)", "mongodb://${Pc3}:27018/social?directConnection=true"),
    @("Vung NAM - ban chinh (chi doc)", "mongodb://${Pc4}:27018/social?directConnection=true"),
    @("Config server", "mongodb://${Pc1}:27019,${Pc2}:27019,${Pc3}:27019/config?replicaSet=cfgrs"),
    @("Neo4j Browser", "http://${Pc4}:7474   (Connect URL bolt://${Pc4}:7687, user neo4j)"),
    @("Web", "http://${webHost}:8080   (user000 / 123456, admin / admin123)"),
    @("API", "http://${webHost}:8000/docs")
)
foreach ($l in $lines) { Write-Host ("  {0,-34} {1}" -f $l[0], $l[1]) }

Write-Host ""
Write-Host "== Chay bo truy van mau ==" -ForegroundColor Cyan
$flag = if ($Local) { " --local" } else { "" }
Write-Host "  backend-python\.venv\Scripts\python.exe scripts\demo_queries.py$flag            (MongoDB + Neo4j, in cau lenh kem ket qua)"
Write-Host "  mongosh `"mongodb://${Pc4}:27017/social`" scripts\queries\mongo_queries.js      (neu da cai mongosh)"
Write-Host "  Neo4j Browser: mo scripts\queries\neo4j_queries.cypher, dan tung cau"
Write-Host ""
