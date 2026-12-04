# MiniSocial - Cai dat va bat node MongoDB cho PC1, PC2, PC3 (khong can .env, khong can Python).
#
#   powershell -ExecutionPolicy Bypass -File C:\MiniSocial\deploy\setup\setup_node.ps1 -Role PC2 -Reset
#
#   -Role    PC1 | PC2 | PC3   (bat buoc)
#   -Reset   tat mongod cu va doi ten C:\data -> C:\data-old-<thoi gian> (lam khi doi mang / doi vai tro)
#   -Subnet  dai mang cho phep vao, vd 172.20.10.0/28 (mac dinh: tu tinh tu IP + mat na cua may nay)
#
# Chay trong PowerShell "Run as administrator". Giu nguyen cac cua so mongod sau khi chay xong.
param(
    [Parameter(Mandatory = $true)][ValidateSet("PC1", "PC2", "PC3")][string]$Role,
    [switch]$Reset,
    [string]$Subnet
)
$ErrorActionPreference = "Stop"
$deploy = Resolve-Path "$PSScriptRoot\.."

# Moi vai tro: cac file .cfg (thu tu bat). Phan manh theo vung: rs1 = BAC, rs2 = TRUNG, rs3 = NAM
#   PC1: config server + 3 arbiter (khong luu du lieu nguoi dung)
#   PC2: config server + rs1 BAC ban chinh (27018) + rs3 NAM ban sao (27023)
#   PC3: config server + rs2 TRUNG ban chinh (27018) + rs1 BAC ban sao (27021)
$roles = @{
    PC1 = @{ dir = "pc1-configsvr"; cfgs = @("configsvr.cfg", "arbiter-rs1.cfg", "arbiter-rs2.cfg", "arbiter-rs3.cfg") }
    PC2 = @{ dir = "pc2-shard1"; cfgs = @("configsvr.cfg", "shard3-secondary.cfg", "shard1.cfg") }
    PC3 = @{ dir = "pc3-shard2"; cfgs = @("configsvr.cfg", "shard1-secondary.cfg", "shard2.cfg") }
}
$allPorts = 27018, 27019, 27021, 27022, 27023, 27041, 27042, 27043, 27028, 27029

function Step($msg) { Write-Host ""; Write-Host "==> $msg" -ForegroundColor Cyan }
function Ok($msg) { Write-Host "    [OK] $msg" -ForegroundColor Green }
function Warn($msg) { Write-Host "    [!] $msg" -ForegroundColor Yellow }

function Read-Cfg($path) {
    $t = Get-Content $path
    @{
        port   = [int](($t | Select-String '^\s*port:\s*(\d+)').Matches[0].Groups[1].Value)
        dbPath = ($t | Select-String '^\s*dbPath:\s*(.+)$').Matches[0].Groups[1].Value.Trim()
        log    = ($t | Select-String '^\s*path:\s*(.+)$').Matches[0].Groups[1].Value.Trim()
    }
}

function Get-LanSubnet {
    $a = Get-NetIPAddress -AddressFamily IPv4 |
        Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' } |
        Sort-Object InterfaceMetric | Select-Object -First 1
    if (-not $a) { throw "Khong tim thay IP mang LAN/Wi-Fi" }
    $b = [Net.IPAddress]::Parse($a.IPAddress).GetAddressBytes(); [Array]::Reverse($b)
    $ip = [BitConverter]::ToUInt32($b, 0)
    $mask = [uint32]([math]::Pow(2, 32) - [math]::Pow(2, 32 - $a.PrefixLength))
    $nb = [BitConverter]::GetBytes([uint32]($ip -band $mask)); [Array]::Reverse($nb)
    return @{ ip = $a.IPAddress; prefix = $a.PrefixLength; subnet = "$([Net.IPAddress]::new($nb))/$($a.PrefixLength)" }
}

function Test-Listening($port) {
    [bool](Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue)
}

function Stop-Mongod {
    $procs = Get-Process mongod -ErrorAction SilentlyContinue
    if (-not $procs) { Ok "Khong co mongod nao dang chay"; return }
    $mongosh = (Get-Command mongosh -ErrorAction SilentlyContinue).Source
    if ($mongosh) {
        foreach ($p in $allPorts) {
            if (Test-Listening $p) {
                & $mongosh --port $p --quiet --eval "db.getSiblingDB('admin').shutdownServer({force:true})" | Out-Null
            }
        }
    } else {
        Warn "Khong co mongosh: hay bam Ctrl+C trong tung cua so mongod cu de tat dung cach."
    }
    $deadline = (Get-Date).AddSeconds(120)
    while ((Get-Process mongod -ErrorAction SilentlyContinue) -and (Get-Date) -lt $deadline) { Start-Sleep 2 }
    if (Get-Process mongod -ErrorAction SilentlyContinue) { throw "mongod van chay sau 2 phut - tat het cua so mongod roi chay lai" }
    Ok "Da tat het mongod"
}

# ---------------------------------------------------------------- 0. Kiem tra
Step "Kiem tra quyen Administrator va MongoDB"
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) { throw "Hay mo PowerShell bang 'Run as administrator' roi chay lai" }
$server = Get-ChildItem "C:\Program Files\MongoDB\Server" -Directory -ErrorAction SilentlyContinue | Sort-Object Name | Select-Object -Last 1
if (-not $server) { throw "Chua cai MongoDB Server (C:\Program Files\MongoDB\Server)" }
$mongod = Join-Path $server.FullName "bin\mongod.exe"
Ok "MongoDB $($server.Name): $mongod"

$lan = Get-LanSubnet
if (-not $Subnet) { $Subnet = $lan.subnet }
Ok "IP may nay: $($lan.ip)/$($lan.prefix) - dai mang cho phep: $Subnet"

$role = $roles[$Role]
$cfgs = $role.cfgs | ForEach-Object { $f = Join-Path $deploy "$($role.dir)\$_"; $c = Read-Cfg $f; $c.file = $f; $c }
$ports = $cfgs | ForEach-Object { $_.port }

# ---------------------------------------------------------------- 1. Reset
if ($Reset) {
    Step "Reset: tat mongod cu va doi ten C:\data"
    Stop-Mongod
    if (Test-Path C:\data) {
        $ts = Get-Date -Format yyyyMMddHHmmss
        Rename-Item C:\data "C:\data-old-$ts"
        Ok "C:\data -> C:\data-old-$ts"
    } else { Ok "Khong co C:\data cu" }
}

# ---------------------------------------------------------------- 2. Mang + firewall
Step "Dat mang la Private va mo firewall"
Get-NetConnectionProfile | Where-Object { $_.NetworkCategory -ne 'DomainAuthenticated' } |
    Set-NetConnectionProfile -NetworkCategory Private
Ok "Mang: Private"
Get-NetFirewallRule -DisplayName "MiniSocial*" -ErrorAction SilentlyContinue | Remove-NetFirewallRule
Get-NetFirewallRule -Direction Inbound | Where-Object {
    $_.Action -eq 'Block' -and (($_ | Get-NetFirewallApplicationFilter).Program -match 'mongo') } | Remove-NetFirewallRule
New-NetFirewallRule -DisplayName "MiniSocial $Role" -Direction Inbound -Protocol TCP -LocalPort $ports `
    -RemoteAddress $Subnet -Profile Any -Action Allow | Out-Null
Ok "Mo cong $($ports -join ', ') cho $Subnet (da xoa quy tac cu va quy tac chan mongod)"

# ---------------------------------------------------------------- 3. Bat node
Step "Bat $($cfgs.Count) node mongod cua $Role"
foreach ($c in $cfgs) {
    if (Test-Listening $c.port) { Ok "Cong $($c.port) da chay san"; continue }
    New-Item -ItemType Directory -Force -Path $c.dbPath, (Split-Path $c.log) | Out-Null
    Start-Process $mongod -WindowStyle Minimized -ArgumentList "--config `"$($c.file)`""
}
foreach ($c in $cfgs) {
    $deadline = (Get-Date).AddSeconds(60)
    while (-not (Test-Listening $c.port) -and (Get-Date) -lt $deadline) { Start-Sleep 1 }
    if (Test-Listening $c.port) { Ok "Cong $($c.port) LISTENING" }
    else {
        Warn "Cong $($c.port) KHONG len. 15 dong cuoi log $($c.log):"
        Get-Content $c.log -Tail 15 -ErrorAction SilentlyContinue
    }
}

# ---------------------------------------------------------------- 4. Ket qua
$up = @($cfgs | Where-Object { Test-Listening $_.port }).Count
Write-Host ""
if ($up -eq $cfgs.Count) {
    Write-Host "XONG: $Role ($($lan.ip)) da bat du $up node. Nhan PC4 'da len'." -ForegroundColor Green
    Write-Host "Giu nguyen cac cua so mongod (dang thu nho o thanh tac vu) va khong cho may ngu."
} else {
    Write-Host "CHUA XONG: $up/$($cfgs.Count) node. Gui PC4 noi dung log o tren." -ForegroundColor Red
    exit 1
}
