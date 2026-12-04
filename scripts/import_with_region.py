"""Nạp dữ liệu cũ (file .bson của mongodump) vào cụm phân mảnh theo vùng, tự gán `region`.

    python scripts/import_with_region.py --dir C:\\data\\export-172            # cụm 4 máy (MONGO_URI trong .env)
    python scripts/import_with_region.py --dir .local-4pc\\export\\social --local   # bản giả lập 127.0.1.4

Dữ liệu cũ chưa có vùng nên được gán như sau (chạy lại vẫn ra cùng kết quả):
  - user: xếp theo username rồi chia vòng BAC, TRUNG, NAM (admin luôn ở BAC)
  - bài viết: region = region của tác giả      (phân mảnh ngang dẫn xuất)
  - bình luận: region = region của bài viết
Document đã có trong cụm (trùng _id) được bỏ qua, nên chạy lại không tạo trùng.
"""
import argparse
import os
import sys
from collections import Counter
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
parser.add_argument("--dir", required=True, help="thư mục chứa users.bson, posts.bson, comments.bson, outbox.bson")
parser.add_argument("--local", action="store_true", help="dùng cụm giả lập 127.0.1.4 thay vì .env")
args = parser.parse_args()

if args.local:  # đặt trước khi import config: load_dotenv không ghi đè biến đã có
    os.environ["MONGO_URI"] = "mongodb://127.0.1.4:27017/?retryWrites=true&w=1&journal=true&wtimeoutMS=5000"
    os.environ["NEO4J_URI"] = "bolt://127.0.1.4:7687"
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend-python"))

import bson  # noqa: E402
from neo4j.exceptions import Neo4jError, ServiceUnavailable  # noqa: E402
from pymongo.errors import BulkWriteError  # noqa: E402

from app import database as dbx  # noqa: E402
from app.regions import DEFAULT_REGION, REGION_SHARD, REGIONS  # noqa: E402


def load(name):
    path = Path(args.dir) / f"{name}.bson"
    if not path.exists():
        return []
    with open(path, "rb") as f:
        return list(bson.decode_file_iter(f))


def insert(coll, docs):
    if not docs:
        return 0
    try:
        return len(dbx.db[coll].insert_many(docs, ordered=False).inserted_ids)
    except BulkWriteError as e:
        others = [w for w in e.details["writeErrors"] if w["code"] != 11000]
        if others:
            raise
        return e.details["nInserted"]


def main():
    users, posts, comments, outbox = (load(n) for n in ("users", "posts", "comments", "outbox"))
    if not users:
        sys.exit(f"Không thấy users.bson trong {args.dir}")
    codes = list(REGIONS)

    normal = sorted((u for u in users if u.get("role") != "admin"), key=lambda u: u.get("username", ""))
    for i, u in enumerate(normal):
        u.setdefault("region", codes[i % len(codes)])
    for u in users:
        u.setdefault("region", DEFAULT_REGION)
    user_region = {u["_id"]: u["region"] for u in users}
    for p in posts:
        p["region"] = p.get("region") or user_region.get(p["author_id"], DEFAULT_REGION)
    post_region = {p["_id"]: p["region"] for p in posts}
    for c in comments:
        c["region"] = c.get("region") or post_region.get(c["post_id"], DEFAULT_REGION)

    print(f"mongos: {dbx.config.MONGO_URI.split('@')[-1].split('/?')[0]}  nguồn: {args.dir}")
    for name, docs in (("users", users), ("posts", posts), ("comments", comments), ("outbox", outbox)):
        n = insert(name, docs)
        print(f"  ✔ {name}: nạp {n}/{len(docs)} (bỏ qua {len(docs) - n} đã có)")

    dbx.db.users.create_index("username")
    dbx.db.posts.create_index([("region", 1), ("author_id", 1), ("created_at", -1)])
    dbx.db.comments.create_index([("region", 1), ("post_id", 1), ("created_at", 1)])
    dbx.db.outbox.create_index("status")
    print("  ✔ index users.username, posts(region, author_id, created_at), comments(region, post_id, created_at)")

    try:
        with dbx.neo4j_driver.session() as s:
            s.run("UNWIND $rows AS r MATCH (u:User {id: r.id}) SET u.region = r.region",
                  rows=[{"id": k, "region": v} for k, v in user_region.items()])
        print("  ✔ Neo4j: gắn thuộc tính region cho User")
    except (Neo4jError, ServiceUnavailable, OSError) as e:
        print(f"  ! Neo4j không khả dụng, bỏ qua gắn region: {e}")

    print("Phân bố theo vùng (zone -> shard):")
    for coll in ("users", "posts", "comments"):
        by_region = Counter({r["_id"]: r["n"] for r in dbx.db[coll].aggregate(
            [{"$group": {"_id": "$region", "n": {"$sum": 1}}}])})
        shards = {k: v.get("count", 0) for k, v in dbx.db.command("collStats", coll).get("shards", {}).items()}
        line = ", ".join(f"{code} {by_region.get(code, 0)} -> {REGION_SHARD[code]} {shards.get(REGION_SHARD[code], 0)}"
                         for code in codes)
        print(f"  {coll:<9} {line}")


if __name__ == "__main__":
    main()
