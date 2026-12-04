"""Sinh thêm người dùng cho đủ N (mặc định 1000) để xem phân mảnh theo vùng, ghi qua mongos + Neo4j.

    python scripts/seed_users_bulk.py                     # đủ 1000 user, theo MONGO_URI trong .env
    python scripts/seed_users_bulk.py --target 1000 --local   # bản giả lập 127.0.1.4
    python scripts/seed_users_bulk.py --remove --local        # xóa các user do script này sinh

Mỗi user mới chọn ngẫu nhiên 1 vùng BAC/TRUNG/NAM (random.seed cố định nên chạy lại ra cùng kết quả),
mật khẩu 123456, username bulk0001... Mỗi user mới kết bạn ngẫu nhiên 3 người trên Neo4j;
friend_count trong MongoDB được cập nhật lại cho mọi user bị ảnh hưởng. Trường seed_batch để xóa lại được.
"""
import argparse
import os
import random
import sys
import time
import uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
parser.add_argument("--target", type=int, default=1000, help="tổng số user mong muốn (mặc định 1000)")
parser.add_argument("--friends", type=int, default=3, help="số bạn ngẫu nhiên cho mỗi user mới")
parser.add_argument("--local", action="store_true", help="dùng cụm giả lập 127.0.1.4 thay vì .env")
parser.add_argument("--remove", action="store_true", help="xóa các user do script sinh ra")
args = parser.parse_args()

if args.local:  # đặt trước khi import config: load_dotenv không ghi đè biến đã có
    os.environ["MONGO_URI"] = "mongodb://127.0.1.4:27017/?retryWrites=true&w=1&journal=true&wtimeoutMS=5000"
    os.environ["NEO4J_URI"] = "bolt://127.0.1.4:7687"
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend-python"))

from pymongo import UpdateOne  # noqa: E402

from app import database as dbx  # noqa: E402
from app.regions import REGION_SHARD, REGIONS  # noqa: E402
from app.routers.users import hash_password  # noqa: E402

TAG = "seed_batch"
FIRST = ["An", "Bình", "Chi", "Dũng", "Hà", "Khánh", "Linh", "Minh", "Nam", "Phương", "Quân", "Sơn",
         "Thảo", "Trang", "Tuấn", "Vy", "Hải", "Lan", "Long", "Mai", "Ngọc", "Phúc", "Tâm", "Yến"]
LAST = ["Nguyễn", "Trần", "Lê", "Phạm", "Hoàng", "Vũ", "Đặng", "Bùi", "Đỗ", "Hồ", "Ngô", "Dương"]


def distribution():
    print("Phân bố users (zone -> shard):")
    by_region = {r["_id"]: r["n"] for r in dbx.db.users.aggregate([{"$group": {"_id": "$region", "n": {"$sum": 1}}}])}
    shards = {k: v.get("count", 0) for k, v in dbx.db.command("collStats", "users")["shards"].items()}
    total = sum(by_region.values())
    for code in REGIONS:
        rs = REGION_SHARD[code]
        print(f"  {code:<6} {by_region.get(code, 0):>5} user ({by_region.get(code, 0) / total:.1%})  -> {rs}: {shards.get(rs, 0)}")
    print(f"  tổng   {total:>5}")


def remove():
    ids = [u["_id"] for u in dbx.db.users.find({TAG: {"$exists": True}}, {"_id": 1})]
    with dbx.neo4j_driver.session() as s:
        s.run("UNWIND $ids AS id MATCH (u:User {id: id}) DETACH DELETE u", ids=ids)
    n = dbx.db.users.delete_many({TAG: {"$exists": True}}).deleted_count
    print(f"Đã xóa {n} user do script sinh (MongoDB + Neo4j); friend_count của user cũ cần chạy lại seed hoặc giữ nguyên.")


def main():
    print(f"mongos: {dbx.config.MONGO_URI.split('@')[-1].split('/?')[0]}")
    if args.remove:
        remove()
        distribution()
        return
    have = dbx.db.users.count_documents({})
    need = args.target - have
    if need <= 0:
        print(f"Đã có {have} user >= {args.target}, không sinh thêm.")
        distribution()
        return
    random.seed(2026)
    start = dbx.db.users.count_documents({TAG: {"$exists": True}})
    pw = hash_password("123456")
    now = datetime.now(timezone.utc)
    batch = datetime.now().strftime("users-%Y%m%d-%H%M%S")
    codes = list(REGIONS)
    docs = []
    for i in range(start + 1, start + need + 1):
        docs.append({"_id": str(uuid.uuid4()), "username": f"bulk{i:04d}",
                     "full_name": f"{random.choice(LAST)} {random.choice(FIRST)}", "avatar_url": "",
                     "password_hash": pw, "role": "user", "region": random.choice(codes),
                     "friend_count": 0, "created_at": now, TAG: batch})

    t0 = time.perf_counter()
    for i in range(0, len(docs), 200):
        dbx.db.users.insert_many(docs[i:i + 200], ordered=False)
    t_mongo = time.perf_counter() - t0
    print(f"MongoDB: ghi {len(docs)} user qua mongos trong {t_mongo:.2f} s ({len(docs) / t_mongo:,.0f} user/s), "
          f"theo vùng {dict(Counter(d['region'] for d in docs))}")

    t0 = time.perf_counter()
    all_ids = [u["_id"] for u in dbx.db.users.find({"role": {"$ne": "admin"}}, {"_id": 1})]
    edges = [{"a": d["_id"], "b": b} for d in docs for b in random.sample(all_ids, args.friends) if b != d["_id"]]
    with dbx.neo4j_driver.session() as s:
        s.run("UNWIND $rows AS r MERGE (u:User {id: r.id}) SET u.username = r.username, u.full_name = r.fn, u.region = r.region",
              rows=[{"id": d["_id"], "username": d["username"], "fn": d["full_name"], "region": d["region"]} for d in docs])
        s.run("UNWIND $rows AS r MATCH (a:User {id: r.a}), (b:User {id: r.b}) MERGE (a)-[:FRIEND]->(b) MERGE (b)-[:FRIEND]->(a)",
              rows=edges)
        touched = list({e["a"] for e in edges} | {e["b"] for e in edges})
        counts = {r["id"]: r["c"] for r in s.run(
            "UNWIND $ids AS id MATCH (u:User {id: id}) OPTIONAL MATCH (u)-[:FRIEND]->(f) RETURN id, count(f) AS c",
            ids=touched)}
    region = {u["_id"]: u.get("region") for u in dbx.db.users.find({"_id": {"$in": touched}}, {"region": 1})}
    dbx.db.users.bulk_write([UpdateOne({"_id": i, "region": region[i]}, {"$set": {"friend_count": c}})
                             for i, c in counts.items() if i in region], ordered=False)
    print(f"Neo4j: {len(docs)} node User + {len(edges)} cặp FRIEND, cập nhật friend_count {len(counts)} user "
          f"trong {time.perf_counter() - t0:.2f} s")
    distribution()


if __name__ == "__main__":
    main()
