"""Khởi tạo cụm phân mảnh THEO VÙNG (không cần mongosh). Chạy lại nhiều lần không sao.

Bố trí 4 máy - mỗi vùng là 1 zone = 1 shard, nhân bản vòng, arbiter trên PC1:

    shard (vùng)      bản chính     bản sao       arbiter (chỉ bỏ phiếu)
    rs1 (BAC)         PC2:27018     PC3:27021     PC1:27041
    rs2 (TRUNG)       PC3:27018     PC4:27022     PC1:27042
    rs3 (NAM)         PC4:27018     PC2:27023     PC1:27043
    cfgrs (metadata)  PC1:27019, PC2:27019, PC3:27019          mongos: PC4:27017

=> PC2, PC3, PC4 mỗi máy chỉ giữ 2/3 dữ liệu; PC1 không giữ bản ghi nào.

    python scripts/init_cluster_local.py check         # kiểm tra 12 tiến trình mongod
    python scripts/init_cluster_local.py replicasets   # cfgrs, rs1, rs2, rs3
    python scripts/init_cluster_local.py shards        # addShard + zone + shardCollection qua mongos
    python scripts/init_cluster_local.py watch         # watchdog chạy nền: mất 1 node dữ liệu vẫn ghi được
Mặc định dùng bản giả lập 127.0.1.1-4 (deploy/local-4pc/cluster.ps1).
Cụm 4 máy thật: thêm --lan để lấy IP từ PC1_IP..PC4_IP trong .env, chạy trên PC4.
"""
import os
import socket
import sys
import time
from pathlib import Path

from bson import MaxKey, MinKey
from pymongo import MongoClient
from pymongo.errors import OperationFailure, PyMongoError

if "--lan" in sys.argv:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    PC1, PC2, PC3, PC4 = (os.environ[f"PC{i}_IP"] for i in range(1, 5))
else:
    PC1, PC2, PC3, PC4 = "127.0.1.1", "127.0.1.2", "127.0.1.3", "127.0.1.4"

# vùng -> (shard, bản chính, bản sao, arbiter)
SHARDS = {
    "BAC": ("rs1", f"{PC2}:27018", f"{PC3}:27021", f"{PC1}:27041"),
    "TRUNG": ("rs2", f"{PC3}:27018", f"{PC4}:27022", f"{PC1}:27042"),
    "NAM": ("rs3", f"{PC4}:27018", f"{PC2}:27023", f"{PC1}:27043"),
}
# Khóa shard: range, tiền tố region (giống backend-python/app/regions.py)
SHARD_KEYS = {
    "users": {"region": 1, "_id": 1},
    "posts": {"region": 1, "author_id": 1},
    "comments": {"region": 1, "post_id": 1},
}

# Mọi tiến trình mongod của cụm: máy, ip, cổng, vai trò
NODES = [("PC1", PC1, 27019, "cfgrs"), ("PC1", PC1, 27041, "rs1 arbiter"),
         ("PC1", PC1, 27042, "rs2 arbiter"), ("PC1", PC1, 27043, "rs3 arbiter"),
         ("PC2", PC2, 27019, "cfgrs"), ("PC2", PC2, 27018, "rs1 BAC chính"), ("PC2", PC2, 27023, "rs3 NAM sao"),
         ("PC3", PC3, 27019, "cfgrs"), ("PC3", PC3, 27018, "rs2 TRUNG chính"), ("PC3", PC3, 27021, "rs1 BAC sao"),
         ("PC4", PC4, 27018, "rs3 NAM chính"), ("PC4", PC4, 27022, "rs2 TRUNG sao")]

REPLICA_SETS = [(f"{PC1}:27019", {"_id": "cfgrs", "configsvr": True, "members": [
    {"_id": 0, "host": f"{PC1}:27019", "priority": 2},
    {"_id": 1, "host": f"{PC2}:27019", "priority": 1},
    {"_id": 2, "host": f"{PC3}:27019", "priority": 1}]})]
for _region, (_rs, _primary, _secondary, _arbiter) in SHARDS.items():
    REPLICA_SETS.append((_primary, {"_id": _rs, "members": [
        {"_id": 0, "host": _primary, "priority": 2},
        {"_id": 1, "host": _secondary, "priority": 1},
        {"_id": 2, "host": _arbiter, "arbiterOnly": True}]}))


def direct(host, timeout=5000):
    return MongoClient(f"mongodb://{host}/?directConnection=true", serverSelectionTimeoutMS=timeout)


def init_replica_sets():
    for host, conf in REPLICA_SETS:
        client = direct(host)
        try:
            client.admin.command("replSetInitiate", conf)
            print(f"  ✔ {conf['_id']} khởi tạo tại {host}")
        except OperationFailure as e:
            if e.code != 23:  # AlreadyInitialized
                raise
            print(f"  - {conf['_id']} đã có sẵn")
        for _ in range(90):
            if client.admin.command("hello").get("isWritablePrimary"):
                break
            time.sleep(1)
        else:
            raise RuntimeError(f"{conf['_id']}: không bầu được primary")


def init_shards():
    client = MongoClient(f"mongodb://{PC4}:27017", serverSelectionTimeoutMS=30000)
    # Shard có arbiter: đặt write concern mặc định tường minh (w:1) trước addShard, như MongoDB yêu cầu
    client.admin.command("setDefaultRWConcern", defaultWriteConcern={"w": 1})
    existing = {s["_id"] for s in client.admin.command("listShards")["shards"]}
    for region, (rs, primary, secondary, _arb) in SHARDS.items():
        if rs not in existing:
            client.admin.command("addShard", f"{rs}/{primary},{secondary}", name=rs)
        client.admin.command("addShardToZone", rs, zone=region)
        print(f"  ✔ shard {rs} = zone {region} (chính {primary}, sao {secondary})")

    client.admin.command("enableSharding", "social", primaryShard="rs1")
    for coll, key in SHARD_KEYS.items():
        ns = f"social.{coll}"
        rest = [k for k in key if k != "region"]
        for region in SHARDS:  # zone trước shardCollection -> chunk được tạo sẵn đúng shard
            client.admin.command("updateZoneKeyRange", ns,
                                 min={"region": region, **{k: MinKey() for k in rest}},
                                 max={"region": region, **{k: MaxKey() for k in rest}},
                                 zone=region)
        try:
            client.admin.command("shardCollection", ns, key=key)
        except OperationFailure as e:
            if e.code != 20 and "already sharded" not in str(e):  # AlreadyInitialized / đã shard
                raise
        print(f"  ✔ {ns} shard theo {key}, zone BAC/TRUNG/NAM")


def check_nodes():
    """In trạng thái từng cổng; thoát lỗi nếu còn cổng đóng (rs.initiate cần mọi thành viên)."""
    down = 0
    for pc, ip, port, role in NODES:
        try:
            socket.create_connection((ip, port), timeout=2).close()
            ok = "MỞ"
        except OSError:
            ok, down = "ĐÓNG", down + 1
        print(f"  {pc} {ip}:{port:<6} {role:<16} {ok}")
    if down:
        raise RuntimeError(f"{down}/{len(NODES)} cổng chưa mở - bật mongod / mở firewall trên máy đó trước")
    print(f"  ✔ đủ {len(NODES)} tiến trình mongod")


DOWN_GRACE_S = 10           # node dữ liệu chết quá lâu chừng này mới hạ phiếu (tránh dao động)
_down_since: dict[str, float] = {}
PRIORITY = {m["host"]: m.get("priority", 1) for _, conf in REPLICA_SETS for m in conf["members"]}


def heal(log=print):
    """Giữ shard (chính + sao + arbiter) chạy tiếp khi mất 1 node dữ liệu.

    Bố trí PSA: mất 1 node dữ liệu thì không còn đủ bản để xác nhận "đa số" -> MongoDB treo các thao tác
    cần majority (nạp metadata shard, giao dịch nội bộ). Cách MongoDB khuyến nghị: tạm đặt node chết
    votes=0, priority=0 để đa số chỉ tính trên node còn sống; node sống lại và chép bù xong thì trả phiếu.
    """
    now = time.time()
    for region, (rs, primary, secondary, _arb) in SHARDS.items():
        try:
            client = MongoClient(f"mongodb://{primary},{secondary}/?replicaSet={rs}",
                                 serverSelectionTimeoutMS=3000, socketTimeoutMS=10000)
            status = {m["name"]: m for m in client.admin.command("replSetGetStatus")["members"]}
            cfg = client.admin.command("replSetGetConfig")["config"]
        except PyMongoError:
            continue  # không còn primary (mất cả 2 node dữ liệu) - không tự xử lý được
        for m in cfg["members"]:
            if m.get("arbiterOnly"):
                continue
            st = status.get(m["host"], {})
            alive = st.get("health") == 1
            if not alive:
                _down_since.setdefault(m["host"], now)
            else:
                _down_since.pop(m["host"], None)
            if not alive and m.get("votes", 1) == 1 and now - _down_since[m["host"]] >= DOWN_GRACE_S:
                m["votes"], m["priority"] = 0, 0
                force = True
                action = f"{rs} ({region}): {m['host']} mất kết nối -> tạm hạ phiếu để shard tiếp tục ghi"
            elif alive and st.get("stateStr") == "SECONDARY" and m.get("votes", 1) == 0:
                # PSA phải trả phiếu 2 bước (rs.reconfigForPSASet): votes trước, priority sau
                m["votes"], m["priority"] = 1, 0
                force = False
                action = f"{rs} ({region}): {m['host']} đã sống lại, chép bù xong -> trả phiếu (bước 1/2)"
            elif (alive and st.get("stateStr") == "SECONDARY" and m.get("votes", 1) == 1
                  and m.get("priority", 1) == 0 and PRIORITY.get(m["host"], 0) > 0):
                m["priority"] = PRIORITY[m["host"]]
                force = False
                action = f"{rs} ({region}): {m['host']} -> trả priority {m['priority']} (bước 2/2)"
            else:
                continue
            cfg["version"] += 1
            try:
                client.admin.command("replSetReconfig", cfg, force=force)
                log(f"{time.strftime('%H:%M:%S')} {action}")
            except PyMongoError as e:
                log(f"{time.strftime('%H:%M:%S')} {rs}: reconfig chưa được, thử lại vòng sau ({str(e).split(', full error')[0]})")
            break  # mỗi vòng chỉ đổi 1 thành viên / shard


def watch():
    """Chạy nền trên PC4: mỗi 5 giây gọi heal()."""
    print(f"{time.strftime('%H:%M:%S')} watchdog bắt đầu theo dõi rs1, rs2, rs3", flush=True)
    while True:
        heal(log=lambda s: print(s, flush=True))
        time.sleep(5)


def shutdown_all():
    """Tắt đúng quy trình để MongoDB ghi checkpoint: mongos, bản sao, bản chính, arbiter, config."""
    hosts = ([f"{PC4}:27017"] + [s[2] for s in SHARDS.values()] + [s[1] for s in SHARDS.values()]
             + [s[3] for s in SHARDS.values()] + [f"{PC2}:27019", f"{PC3}:27019", f"{PC1}:27019"])
    for host in hosts:
        try:
            direct(host, 2000).admin.command("shutdown", 1, force=True)
        except PyMongoError:
            pass  # kết nối bị đóng khi nút tắt, hoặc nút đã tắt sẵn


if __name__ == "__main__":
    try:
        {"replicasets": init_replica_sets, "shards": init_shards, "heal": heal, "watch": watch,
         "shutdown": shutdown_all, "check": check_nodes}[sys.argv[1]]()
    except (PyMongoError, RuntimeError) as e:
        sys.exit(f"LỖI: {e}")
