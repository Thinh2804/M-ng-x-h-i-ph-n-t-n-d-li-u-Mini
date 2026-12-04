# MiniSocial - Cai dat PC4 (may chu): shard rs3 NAM (27018) + ban sao rs2 TRUNG (27022), mongos, Neo4j,
# khoi tao cum phan manh theo vung (3 shard, nhan ban vong, arbiter tren PC1), nap du lieu, API + web.
#
#   powershell -ExecutionPolicy Bypass -File C:\MiniSocial\deploy\setup\setup_pc4.ps1 -Reset -BulkPosts 800
#
#   -Reset          tat mongos/ban sao cu, chuyen du lieu MongoDB cu vao C:\data\old-<thoi gian> (giu Neo4j)
#   -ImportDir      thu muc .bson de nap khi database trong, tu gan region (mac dinh C:\data\export-172; khong co thi seed_data.py)
#   -BulkPosts N    sinh them N bai (500-1000, ~1 MB) de test phan tan; 0 = bo qua (mac dinh)
#   -WaitMinutes N  so phut cho PC1-PC3 bat du node (mac dinh 15)
#   -Subnet         dai mang cho phep vao (mac dinh tu tinh tu IP + mat na cua may nay)
#
# Truoc khi chay: sua PC1_IP..PC4_IP trong C:\MiniSocial\.env. Chay trong PowerShell "Run as administrator".
param(
    [switch]$Reset,
    [string]$ImportDir = "C:\data\export-172",
    [int]$BulkPosts = 0,
    [int]$WaitMinutes = 15,
    [string]$Subnet,
    [string]$Neo4jHome = "C:\data\neo4j"
)
$ErrorActionPreference = "Stop"
$root = (Resolve-Path "$PSScriptRoot\..\..").Path
$envFile = Join-Path $root ".env"
$python = Join-Path $root "backend-python\.venv\Scripts\python.exe"
$initPy = Join-Path $root "scripts\init_cluster_local.py"
$env:PYTHONIOENCODING = "utf-8"

function Step($msg) { Write-Host ""; Write-Host "==> $msg" -ForegroundColor Cyan }
function Ok($msg) { Write-Host "    [OK] $msg" -ForegroundColor Green }
function Warn($msg) { Write-Host "    [!] $msg" -ForegroundColor Yellow }

function Test-Port($ip, $port) {
    $c = New-Object Net.Sockets.TcpClient
    try { $a = $c.BeginConnect($ip, $port, $null, $null); return ($a.AsyncWaitHandle.WaitOne(1500) -and $c.Connected) }
    catch { return $false } finally { $c.Close() }
}
function Wait-Port($ip, $port, $seconds) {
    $deadline = (Get-Date).AddSeconds($seconds)
    while ((Get-Date) -lt $deadline) { if (Test-Port $ip $port) { return $true }; Start-Sleep 1 }
    return $false
}
function Get-LanSubnet($ipText) {
    $a = Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.IPAddress -eq $ipText } | Select-Object -First 1
    $b = [Net.IPAddress]::Parse($a.IPAddress).GetAddressBytes(); [Array]::Reverse($b)
    $ip = [BitConverter]::ToUInt32($b, 0)
    $mask = [uint32]([math]::Pow(2, 32) - [math]::Pow(2, 32 - $a.PrefixLength))
    $nb = [BitConverter]::GetBytes([uint32]($ip -band $mask)); [Array]::Reverse($nb)
    return "$([Net.IPAddress]::new($nb))/$($a.PrefixLength)"
}
function Invoke-Py([string[]]$pyArgs) {
    & $python @pyArgs
    if ($LASTEXITCODE) { throw "Lenh python $($pyArgs -join ' ') that bai (ma $LASTEXITCODE)" }
}

# ---------------------------------------------------------------- 0. Kiem tra
Step "Kiem tra quyen, phan mem va .env"
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) { throw "Hay mo PowerShell bang 'Run as administrator' roi chay lai" }
$server = Get-ChildItem "C:\Program Files\MongoDB\Server" -Directory -ErrorAction SilentlyContinue | Sort-Object Name | Select-Object -Last 1
if (-not $server) { throw "Chua cai MongoDB Server" }
$mongoBin = Join-Path $server.FullName "bin"
$tools = Get-ChildItem "C:\Program Files\MongoDB\Tools" -Directory -ErrorAction SilentlyContinue | Sort-Object Name | Select-Object -Last 1
if (-not (Test-Path $python)) { throw "Chua co $python - tao venv: cd backend-python; python -m venv .venv; .\.venv\Scripts\pip install -r requirements.txt" }
if (-not (Test-Path $envFile)) { throw "Chua co $envFile" }

$cfg = @{}
Get-Content $envFile | Where-Object { $_ -match '^\s*[A-Z0-9_]+\s*=' } | ForEach-Object {
    $k, $v = $_ -split '=', 2; $cfg[$k.Trim()] = $v.Trim()
}
foreach ($k in 'PC1_IP', 'PC2_IP', 'PC3_IP', 'PC4_IP', 'NEO4J_PASSWORD') {
    if (-not $cfg[$k]) { throw "Thieu $k trong .env" }
}
$pc4 = $cfg.PC4_IP
if (-not (Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.IPAddress -eq $pc4 })) {
    throw "PC4_IP=$pc4 trong .env khong phai IP cua may nay - sua .env cho dung"
}
Ok "MongoDB $($server.Name); PC1=$($cfg.PC1_IP) PC2=$($cfg.PC2_IP) PC3=$($cfg.PC3_IP) PC4=$pc4"

# Tro API vao mongos va Neo4j cua PC4 (giu nguyen cac dong khac, ke ca mat khau)
$text = [IO.File]::ReadAllText($envFile)
$text = [regex]::Replace($text, '(?m)^MONGO_URI=.*$', "MONGO_URI=mongodb://${pc4}:27017/?retryWrites=true&w=1&journal=true&wtimeoutMS=5000")
$text = [regex]::Replace($text, '(?m)^NEO4J_URI=.*$', "NEO4J_URI=bolt://${pc4}:7687")
[IO.File]::WriteAllText($envFile, $text, (New-Object Text.UTF8Encoding $false))
Ok "MONGO_URI, NEO4J_URI -> $pc4"

# ---------------------------------------------------------------- 1. Reset
if ($Reset) {
    Step "Reset: tat API/web/mongos/ban sao cu, cat du lieu MongoDB cu"
    Get-CimInstance Win32_Process | Where-Object {
        ($_.Name -eq 'python.exe' -and $_.CommandLine -like '*uvicorn app.main:app*') -or
        ($_.Name -eq 'php.exe' -and $_.CommandLine -like '*-S *:8080*') } | ForEach-Object { Stop-Process -Id $_.ProcessId }
    $mongosh = (Get-Command mongosh -ErrorAction SilentlyContinue).Source
    foreach ($p in 27017, 27022, 27018, 27038, 27039) {
        if ((Test-Port "127.0.0.1" $p) -and $mongosh) {
            & $mongosh --port $p --quiet --eval "db.getSiblingDB('admin').shutdownServer({force:true})" | Out-Null
        }
    }
    $deadline = (Get-Date).AddSeconds(60)
    while ((Get-Process mongod, mongos -ErrorAction SilentlyContinue) -and (Get-Date) -lt $deadline) { Start-Sleep 2 }
    if (Get-Process mongod, mongos -ErrorAction SilentlyContinue) { throw "mongod/mongos van chay - bam Ctrl+C trong cac cua so do roi chay lai" }
    $ts = Get-Date -Format yyyyMMddHHmmss
    $old = "C:\data\old-$ts"
    foreach ($d in 'shard3', 'shard2-secondary', 'rs1-secondary', 'rs2-secondary', 'configsvr') {
        if (Test-Path "C:\data\$d") { New-Item -ItemType Directory -Force $old | Out-Null; Move-Item "C:\data\$d" "$old\" }
    }
    Ok "Du lieu MongoDB cu -> $old (Neo4j va $ImportDir giu nguyen)"
}

# ---------------------------------------------------------------- 2. Mang + firewall
Step "Dat mang Private va mo firewall PC4"
if (-not $Subnet) { $Subnet = Get-LanSubnet $pc4 }
Get-NetConnectionProfile | Where-Object { $_.NetworkCategory -ne 'DomainAuthenticated' } |
    Set-NetConnectionProfile -NetworkCategory Private
Get-NetFirewallRule -DisplayName "MiniSocial*" -ErrorAction SilentlyContinue | Remove-NetFirewallRule
Get-NetFirewallRule -Direction Inbound | Where-Object {
    $_.Action -eq 'Block' -and (($_ | Get-NetFirewallApplicationFilter).Program -match 'mongo|java') } | Remove-NetFirewallRule
New-NetFirewallRule -DisplayName "MiniSocial PC4" -Direction Inbound -Protocol TCP `
    -LocalPort 27017, 27018, 27022, 7474, 7687, 8000, 8080 -RemoteAddress $Subnet -Profile Any -Action Allow | Out-Null
Ok "Mo 27017, 27018, 27022, 7474, 7687, 8000, 8080 cho $Subnet"

# ---------------------------------------------------------------- 3. Ban sao + Neo4j
Step "Bat shard rs3 NAM (27018), ban sao rs2 TRUNG (27022) va Neo4j"
foreach ($n in 'shard2-secondary', 'shard3') {
    $file = Join-Path $root "deploy\pc4-master\$n.cfg"
    $port = [int]((Select-String -Path $file -Pattern '^\s*port:\s*(\d+)').Matches[0].Groups[1].Value)
    if (Test-Port $pc4 $port) { Ok "$n ($port) da chay san"; continue }
    New-Item -ItemType Directory -Force "C:\data\$n", C:\data\log | Out-Null
    Start-Process "$mongoBin\mongod.exe" -WindowStyle Minimized -ArgumentList "--config `"$file`""
    if (Wait-Port $pc4 $port 60) { Ok "$n ($port) LISTENING" } else { throw "$n khong len - xem C:\data\log\$n.log" }
}
if (Test-Port $pc4 7687) { Ok "Neo4j da chay san" }
else {
    if (-not (Test-Path "$Neo4jHome\bin\neo4j.bat")) { throw "Khong thay Neo4j o $Neo4jHome (xem deploy\pc4-master\NEO4J_SETUP.md)" }
    $conf = "$Neo4jHome\conf\neo4j.conf"
    if (-not (Select-String -Path $conf -Pattern '^server\.default_listen_address=0\.0\.0\.0' -Quiet)) {
        Add-Content $conf -Encoding ascii "`r`nserver.default_listen_address=0.0.0.0"
        Ok "Them server.default_listen_address=0.0.0.0 vao neo4j.conf"
    }
    if (-not $env:JAVA_HOME) {
        $jre = Get-ChildItem "$env:USERPROFILE\.Neo4jDesktop2\Cache\runtime" -Directory -Filter "zulu21*" -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($jre) { $env:JAVA_HOME = $jre.FullName }
    }
    New-Item -ItemType Directory -Force C:\data\log | Out-Null
    Start-Process cmd.exe -WindowStyle Minimized -ArgumentList "/c `"`"$Neo4jHome\bin\neo4j.bat`" console > `"C:\data\log\neo4j.log`" 2>&1`""
    if (Wait-Port $pc4 7687 120) { Ok "Neo4j LISTENING (7474, 7687)" } else { throw "Neo4j khong len - xem C:\data\log\neo4j.log" }
}

# ---------------------------------------------------------------- 4. Cho PC1-PC3
Step "Cho PC1-PC3 bat du 10 node (toi da $WaitMinutes phut)"
$deadline = (Get-Date).AddMinutes($WaitMinutes)
while ($true) {
    & $python $initPy check --lan
    if (-not $LASTEXITCODE) { break }
    if ((Get-Date) -gt $deadline) { throw "Het $WaitMinutes phut ma chua du 12 node - kiem tra lai PC1-PC3 roi chay lai script (khong can -Reset)" }
    Warn "Chua du, thu lai sau 20 giay..."
    Start-Sleep 20
}

# ---------------------------------------------------------------- 5. Khoi tao cum
Step "Khoi tao replica set cfgrs, rs1 (BAC), rs2 (TRUNG), rs3 (NAM)"
Invoke-Py @($initPy, "replicasets", "--lan")

Step "Bat mongos ($pc4`:27017)"
if (-not (Test-Port $pc4 27017)) {
    New-Item -ItemType Directory -Force C:\data\log | Out-Null
    Start-Process "$mongoBin\mongos.exe" -WindowStyle Minimized -ArgumentList (
        "--configdb cfgrs/$($cfg.PC1_IP):27019,$($cfg.PC2_IP):27019,$($cfg.PC3_IP):27019 --port 27017 --bind_ip_all " +
        "--logpath C:\data\log\mongos.log --logappend")
    if (-not (Wait-Port $pc4 27017 90)) { throw "mongos khong len - xem C:\data\log\mongos.log" }
}
Ok "mongos LISTENING"

Step "Them 3 shard, gan zone BAC/TRUNG/NAM va bat chia du lieu theo vung"
Invoke-Py @($initPy, "shards", "--lan")

Step "Bat watchdog: mat 1 node du lieu thi tam ha phieu node do de shard van ghi duoc, song lai thi tra phieu"
Get-CimInstance Win32_Process | Where-Object { $_.Name -eq 'python.exe' -and $_.CommandLine -like '*init_cluster_local.py*watch*' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId }
Start-Process cmd.exe -WindowStyle Minimized -ArgumentList (
    "/c `"`"$python`" -u `"$initPy`" watch --lan >> `"C:\data\log\watchdog.log`" 2>&1`"")
Ok "watchdog dang chay - nhat ky: C:\data\log\watchdog.log"

# ---------------------------------------------------------------- 6. Du lieu
Step "Nap du lieu"
$count = & $python -c "import sys; sys.path.insert(0, r'$root\backend-python'); from app import database as d; print(d.db.users.estimated_document_count())" | Select-Object -Last 1
if ([int]$count -gt 0) { Ok "Database da co $count user - khong nap lai" }
elseif (Test-Path "$ImportDir\users.bson") {
    # Du lieu cu chua co vung: import_with_region.py gan region (user chia vong, bai theo tac gia, binh luan theo bai)
    Invoke-Py @((Join-Path $root "scripts\import_with_region.py"), "--dir", $ImportDir)
} else {
    Warn "Khong co ban sao luu - sinh du lieu mau bang seed_data.py"
    Invoke-Py @((Join-Path $root "scripts\seed_data.py"))
}
& $python -c @"
import sys; sys.path.insert(0, r'$root\backend-python')
from app import database as d
d.db.users.create_index('username'); d.db.posts.create_index([('region', 1), ('author_id', 1), ('created_at', -1)])
d.db.comments.create_index([('region', 1), ('post_id', 1), ('created_at', 1)]); d.db.outbox.create_index('status')
"@
Ok "Index: users.username, posts(region, author_id, created_at), comments(region, post_id, created_at), outbox.status"
if ($BulkPosts -gt 0) { Invoke-Py @((Join-Path $root "scripts\seed_bulk_posts.py"), "--count", "$BulkPosts") }

# ---------------------------------------------------------------- 7. API + web
Step "Bat API (8000) va web (8080)"
if (-not (Test-Port $pc4 8000)) {
    Start-Process powershell -WindowStyle Minimized -ArgumentList "-NoExit", "-Command",
        "cd '$root\backend-python'; .\.venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000"
}
if (-not (Test-Port $pc4 8080)) {
    $php = (Get-Command php -ErrorAction SilentlyContinue).Source
    if (-not $php) { $php = "$env:LOCALAPPDATA\Microsoft\WinGet\Packages\PHP.PHP.8.4_Microsoft.Winget.Source_8wekyb3d8bbwe\php.exe" }
    if (-not (Test-Path $php)) { throw "Chua cai PHP 8.4 (winget install PHP.PHP.8.4)" }
    $real = (Get-Item $php).Target; if ($real) { $php = $real }
    $ext = Join-Path (Split-Path $php) "ext"
    Start-Process powershell -WindowStyle Minimized -ArgumentList "-NoExit", "-Command",
        "cd '$root\mini_social_php'; & '$php' -d extension_dir='$ext' -d extension=curl -d extension=mbstring -S 0.0.0.0:8080 -t public"
}
if (-not (Wait-Port $pc4 8000 60)) { throw "API khong len - xem cua so uvicorn" }
if (-not (Wait-Port $pc4 8080 30)) { throw "Web khong len - xem cua so php" }
Ok "API va web LISTENING"

# ---------------------------------------------------------------- 8. Kiem tra
Step "Kiem tra dong bo MongoDB - Neo4j va phan bo shard"
& $python (Join-Path $root "scripts\check_sync.py")

Write-Host ""
Write-Host "XONG. Cum MiniSocial dang chay tren PC4 ($pc4):" -ForegroundColor Green
Write-Host "  Web      http://${pc4}:8080   (user000 / 123456, admin / admin123)"
Write-Host "  API      http://${pc4}:8000/docs"
Write-Host "  MongoDB  mongodb://${pc4}:27017"
Write-Host "  Neo4j    http://${pc4}:7474   (bolt://${pc4}:7687, user neo4j)"
Write-Host "Giu nguyen cac cua so dang thu nho (mongod, mongos, Neo4j, API, web) va khong cho may ngu."
