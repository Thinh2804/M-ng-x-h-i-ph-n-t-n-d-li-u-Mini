"""Bộ truy vấn mẫu MiniSocial: MongoDB (qua mongos, phân mảnh theo vùng) + Neo4j + kết hợp 2 mô hình.

    backend-python\\.venv\\Scripts\\python.exe scripts\\demo_queries.py            # cụm 4 máy (.env)
    backend-python\\.venv\\Scripts\\python.exe scripts\\demo_queries.py --local    # bản giả lập 127.0.1.x
    ... demo_queries.py --only mongo|neo4j|ket-hop

Mỗi truy vấn in: câu lệnh tương đương (cú pháp mongosh hoặc Cypher, dán được vào Compass/mongosh/Neo4j Browser),
shard bị chạm (với MongoDB), thời gian và kết quả. Chỉ đọc, trừ mục CRUD tự tạo rồi tự xóa 1 bài thử.
Cùng bộ câu lệnh có ở scripts/queries/mongo_queries.js và scripts/queries/neo4j_queries.cypher.
"""
import argparse
import os
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
parser.add_argument("--local", action="store_true", help="dùng cụm giả lập 127.0.1.4")
parser.add_argument("--only", choices=["mongo", "neo4j", "ket-hop"], help="chỉ chạy một nhóm")
args = parser.parse_args()
if args.local:
    os.environ["MONGO_URI"] = "mongodb://127.0.1.4:27017/?retryWrites=true&w=1&journal=true&wtimeoutMS=5000"
    os.environ["NEO4J_URI"] = "bolt://127.0.1.4:7687"
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend-python"))

from app import database as dbx  # noqa: E402

db = dbx.db
N = 0


def head(title):
    print("\n" + "=" * 100 + f"\n{title}\n" + "=" * 100)


def show(title, query, fn, explain=None):
    """Chạy fn(), in câu lệnh, shard bị chạm (nếu có explain), thời gian và bảng kết quả."""
    global N
    N += 1
    t0 = time.perf_counter()
    rows = fn()
    ms = (time.perf_counter() - t0) * 1000
    print(f"\n[{N}] {title}")
    print("    " + query.strip().replace("\n", "\n    "))
    meta = f"    -> {ms:.1f} ms, {len(rows)} dòng"
    if explain is not None:
        wp = explain()["queryPlanner"]["winningPlan"]
        meta += f", chạm shard {[s['shardName'] for s in wp.get('shards', [])] or '[1 shard]'} ({wp.get('stage')})"
    print(meta)
    if rows:
        cols = list(rows[0].keys())
        width = {c: min(max(len(str(c)), *(len(str(r.get(c, ''))) for r in rows)), 80) for c in cols}
        print("    " + " | ".join(str(c).ljust(width[c]) for c in cols))
        print("    " + "-+-".join("-" * width[c] for c in cols))
        for r in rows[:12]:
            print("    " + " | ".join(str(r.get(c, ""))[:80].ljust(width[c]) for c in cols))
        if len(rows) > 12:
            print(f"    ... ({len(rows) - 12} dòng nữa)")
    return rows


def cypher(q, **p):
    with dbx.neo4j_driver.session() as s:
        return [dict(r) for r in s.run(q, **p)]


# Mẫu dữ liệu dùng trong các truy vấn
me = db.users.find_one({"username": "user000"}) or db.users.find_one({"role": {"$ne": "admin"}})
other = db.users.find_one({"username": "user001"}) or db.users.find_one({"_id": {"$ne": me["_id"]}, "role": {"$ne": "admin"}})
ME, MY_REGION = me["_id"], me["region"]
print(f"mongos: {dbx.config.MONGO_URI.split('@')[-1].split('/?')[0]}   Neo4j: {dbx.config.NEO4J_URI}")
print(f"Người dùng mẫu: {me['username']} (_id {ME}, vùng {MY_REGION}); {other['username']} (vùng {other['region']})")

# ============================================================== MONGODB
if args.only in (None, "mongo"):
    head("A. MONGODB qua mongos (cổng 27017) - phân mảnh theo vùng: BAC -> rs1, TRUNG -> rs2, NAM -> rs3")

    show("Số user, bài viết, bình luận theo vùng (mỗi vùng nằm trên 1 shard)",
         """db.users.aggregate([{ $group: { _id: "$region", users: { $sum: 1 } } }, { $sort: { _id: 1 } }])
db.posts.aggregate([{ $group: { _id: "$region", posts: { $sum: 1 }, likes: { $sum: "$likes" } } }])""",
         lambda: [{"region": r["_id"], "users": r["n"],
                   "posts": db.posts.count_documents({"region": r["_id"]}),
                   "comments": db.comments.count_documents({"region": r["_id"]})}
                  for r in db.users.aggregate([{"$group": {"_id": "$region", "n": {"$sum": 1}}}, {"$sort": {"_id": 1}}])])

    show("Phân bố trên từng shard (collStats - số đếm nhanh, có thể lệch sau khi tắt node đột ngột; chạy validate để cập nhật)",
         'db.posts.getShardDistribution()   // hoặc db.runCommand({ collStats: "posts" }).shards',
         lambda: [{"collection": c, **{k: v.get("count", 0) for k, v in sorted(db.command("collStats", c)["shards"].items())}}
                  for c in ("users", "posts", "comments")])

    show("Hồ sơ 1 user - CÓ region trong điều kiện -> truy vấn định hướng (targeted, 1 shard)",
         f'db.users.find({{ region: "{MY_REGION}", _id: "{ME}" }}, {{ password_hash: 0 }})',
         lambda: [{k: v for k, v in db.users.find_one({"region": MY_REGION, "_id": ME}, {"password_hash": 0}).items()
                   if k in ("username", "full_name", "region", "friend_count", "role")}],
         lambda: db.users.find({"region": MY_REGION, "_id": ME}).explain())

    show("Tìm user theo username - KHÔNG có region -> phải hỏi cả 3 shard (scatter-gather)",
         f'db.users.find({{ username: "{other["username"]}" }}, {{ username: 1, region: 1 }})',
         lambda: list(db.users.find({"username": other["username"]}, {"_id": 0, "username": 1, "region": 1})),
         lambda: db.users.find({"username": other["username"]}).explain())

    show("Bài mới nhất của 1 tác giả (khóa shard {region, author_id} -> 1 shard)",
         f'db.posts.find({{ region: "{MY_REGION}", author_id: "{ME}" }}).sort({{ created_at: -1 }}).limit(5)',
         lambda: [{"created_at": p["created_at"].strftime("%d/%m %H:%M"), "likes": p["likes"], "content": p["content"][:40]}
                  for p in db.posts.find({"region": MY_REGION, "author_id": ME}).sort("created_at", -1).limit(5)],
         lambda: db.posts.find({"region": MY_REGION, "author_id": ME}).explain())

    show("Top 5 bài nhiều like nhất toàn mạng (mongos gộp kết quả từ 3 shard rồi sắp xếp)",
         "db.posts.find({}, { content: 1, likes: 1, region: 1 }).sort({ likes: -1 }).limit(5)",
         lambda: [{"region": p["region"], "likes": p["likes"], "content": p["content"][:50]}
                  for p in db.posts.find({}, {"content": 1, "likes": 1, "region": 1}).sort("likes", -1).limit(5)],
         lambda: db.posts.find({}).sort("likes", -1).limit(5).explain())

    show("Top 3 tác giả nhiều bài nhất MỖI vùng ($group lồng nhau)",
         """db.posts.aggregate([
  { $group: { _id: { region: "$region", author: "$author_id" }, posts: { $sum: 1 } } },
  { $sort: { posts: -1 } },
  { $group: { _id: "$_id.region", top: { $push: { author: "$_id.author", posts: "$posts" } } } },
  { $project: { top: { $slice: ["$top", 3] } } }, { $sort: { _id: 1 } } ])""",
         lambda: [{"region": r["_id"], "top": ", ".join(f"{a['author'][:8]}…={a['posts']}" for a in r["top"])}
                  for r in db.posts.aggregate([
                      {"$group": {"_id": {"region": "$region", "author": "$author_id"}, "posts": {"$sum": 1}}},
                      {"$sort": {"posts": -1}},
                      {"$group": {"_id": "$_id.region", "top": {"$push": {"author": "$_id.author", "posts": "$posts"}}}},
                      {"$project": {"top": {"$slice": ["$top", 3]}}}, {"$sort": {"_id": 1}}])])

    show("Ghép tên tác giả vào bài ($lookup giữa 2 collection đều đã shard)",
         """db.posts.aggregate([ { $sort: { likes: -1 } }, { $limit: 5 },
  { $lookup: { from: "users", localField: "author_id", foreignField: "_id", as: "author" } },
  { $project: { likes: 1, region: 1, author: { $first: "$author.username" } } } ])""",
         lambda: [{"likes": r["likes"], "region": r["region"], "author": r.get("author")}
                  for r in db.posts.aggregate([
                      {"$sort": {"likes": -1}}, {"$limit": 5},
                      {"$lookup": {"from": "users", "localField": "author_id", "foreignField": "_id", "as": "author"}},
                      {"$project": {"likes": 1, "region": 1, "author": {"$first": "$author.username"}}}])])

    show("Số bình luận trung bình mỗi bài theo vùng",
         """db.comments.aggregate([ { $group: { _id: { region: "$region", post: "$post_id" }, n: { $sum: 1 } } },
  { $group: { _id: "$_id.region", posts_co_binh_luan: { $sum: 1 }, tb_binh_luan: { $avg: "$n" } } } ])""",
         lambda: [{"region": r["_id"], "posts_co_binh_luan": r["p"], "tb_binh_luan": round(r["avg"], 2)}
                  for r in db.comments.aggregate([
                      {"$group": {"_id": {"region": "$region", "post": "$post_id"}, "n": {"$sum": 1}}},
                      {"$group": {"_id": "$_id.region", "p": {"$sum": 1}, "avg": {"$avg": "$n"}}}, {"$sort": {"_id": 1}}])])

    show("Tìm bài theo nội dung (regex, không có khóa shard -> cả 3 shard)",
         'db.posts.find({ content: { $regex: "MongoDB", $options: "i" } }, { content: 1, region: 1 }).limit(5)',
         lambda: [{"region": p["region"], "content": p["content"][:60]}
                  for p in db.posts.find({"content": {"$regex": "MongoDB", "$options": "i"}}, {"content": 1, "region": 1}).limit(5)],
         lambda: db.posts.find({"content": {"$regex": "MongoDB", "$options": "i"}}).explain())

    # CRUD trên 1 bài thử, tự xóa
    pid = "demo-" + uuid.uuid4().hex[:8]
    show("CRUD: thêm -> sửa -> đọc -> xóa 1 bài ở vùng của user mẫu (mongos định tuyến theo region)",
         f"""db.posts.insertOne({{ _id: "{pid}", author_id: "{ME}", region: "{MY_REGION}", content: "Bài demo", likes: 0, created_at: new Date() }})
db.posts.updateOne({{ _id: "{pid}", region: "{MY_REGION}", author_id: "{ME}" }}, {{ $inc: {{ likes: 1 }} }})
db.posts.findOne({{ _id: "{pid}", region: "{MY_REGION}" }})
db.posts.deleteOne({{ _id: "{pid}", region: "{MY_REGION}", author_id: "{ME}" }})""",
         lambda: [
             {"buoc": "insertOne", "ket_qua": db.posts.insert_one({"_id": pid, "author_id": ME, "region": MY_REGION,
                                                                  "content": "Bài demo", "image_urls": [], "likes": 0,
                                                                  "created_at": datetime.now(timezone.utc)}).acknowledged},
             {"buoc": "updateOne", "ket_qua": db.posts.update_one({"_id": pid, "region": MY_REGION, "author_id": ME},
                                                                  {"$inc": {"likes": 1}}).modified_count},
             {"buoc": "findOne", "ket_qua": db.posts.find_one({"_id": pid, "region": MY_REGION})["likes"]},
             {"buoc": "deleteOne", "ket_qua": db.posts.delete_one({"_id": pid, "region": MY_REGION, "author_id": ME}).deleted_count},
         ])

# ============================================================== NEO4J
if args.only in (None, "neo4j"):
    head("B. NEO4J (bolt 7687) - đồ thị người dùng, bạn bè, chủ đề quan tâm")

    show("Đếm node và quan hệ theo loại",
         "MATCH (n) RETURN labels(n)[0] AS loai, count(*) AS so_luong\nUNION ALL\nMATCH ()-[r]->() RETURN type(r) AS loai, count(*) AS so_luong",
         lambda: cypher("MATCH (n) RETURN labels(n)[0] AS loai, count(*) AS so_luong UNION ALL "
                        "MATCH ()-[r]->() RETURN type(r) AS loai, count(*) AS so_luong"))

    show("Số user theo vùng trên đồ thị",
         "MATCH (u:User) RETURN u.region AS vung, count(*) AS so_user ORDER BY vung",
         lambda: cypher("MATCH (u:User) RETURN u.region AS vung, count(*) AS so_user ORDER BY vung"))

    show(f"Bạn bè của {me['username']}",
         f'MATCH (:User {{username: "{me["username"]}"}})-[:FRIEND]->(f:User)\nRETURN f.username AS ban, f.region AS vung ORDER BY ban LIMIT 10',
         lambda: cypher("MATCH (:User {id: $id})-[:FRIEND]->(f:User) RETURN f.username AS ban, f.region AS vung "
                        "ORDER BY ban LIMIT 10", id=ME))

    show(f"Bạn chung giữa {me['username']} và {other['username']}",
         f'MATCH (a:User {{username: "{me["username"]}"}})-[:FRIEND]->(m:User)<-[:FRIEND]-(b:User {{username: "{other["username"]}"}})\nRETURN m.username AS ban_chung',
         lambda: cypher("MATCH (a:User {id: $a})-[:FRIEND]->(m:User)<-[:FRIEND]-(b:User {id: $b}) "
                        "RETURN m.username AS ban_chung", a=ME, b=other["_id"]))

    show(f"Gợi ý kết bạn cho {me['username']}: bạn của bạn, xếp theo số bạn chung",
         f"""MATCH (me:User {{username: "{me['username']}"}})-[:FRIEND]->()-[:FRIEND]->(g:User)
WHERE g <> me AND NOT (me)-[:FRIEND]->(g)
RETURN g.username AS goi_y, g.region AS vung, count(*) AS ban_chung ORDER BY ban_chung DESC LIMIT 5""",
         lambda: cypher("MATCH (me:User {id: $id})-[:FRIEND]->()-[:FRIEND]->(g:User) "
                        "WHERE g <> me AND NOT (me)-[:FRIEND]->(g) "
                        "RETURN g.username AS goi_y, g.region AS vung, count(*) AS ban_chung "
                        "ORDER BY ban_chung DESC LIMIT 5", id=ME))

    far = cypher("MATCH (u:User) WHERE u.username STARTS WITH 'bulk' RETURN u.username AS n ORDER BY n DESC LIMIT 1")
    target = far[0]["n"] if far else other["username"]
    show(f"Đường kết nối ngắn nhất từ {me['username']} tới {target}",
         f'MATCH p = shortestPath((a:User {{username: "{me["username"]}"}})-[:FRIEND*..6]-(b:User {{username: "{target}"}}))\nRETURN [n IN nodes(p) | n.username] AS duong_di, length(p) AS so_buoc',
         lambda: [{"duong_di": " -> ".join(r["duong"]), "so_buoc": r["buoc"]} for r in cypher(
             "MATCH p = shortestPath((a:User {username: $a})-[:FRIEND*..6]-(b:User {username: $b})) "
             "RETURN [n IN nodes(p) | n.username] AS duong, length(p) AS buoc", a=me["username"], b=target)])

    show("Top 5 người nhiều bạn nhất",
         "MATCH (u:User)-[:FRIEND]->(f) RETURN u.username AS user, u.region AS vung, count(f) AS so_ban ORDER BY so_ban DESC LIMIT 5",
         lambda: cypher("MATCH (u:User)-[:FRIEND]->(f) RETURN u.username AS user, u.region AS vung, count(f) AS so_ban "
                        "ORDER BY so_ban DESC LIMIT 5"))

    show("Kết bạn trong vùng và liên vùng (quan hệ đồ thị không bị giới hạn bởi shard)",
         "MATCH (a:User)-[:FRIEND]->(b:User) WHERE a.region <= b.region\nRETURN a.region AS tu, b.region AS den, count(*) AS so_cap ORDER BY tu, den",
         lambda: cypher("MATCH (a:User)-[:FRIEND]->(b:User) WHERE a.region <= b.region "
                        "RETURN a.region AS tu, b.region AS den, count(*) AS so_cap ORDER BY tu, den"))

    show("Chủ đề được quan tâm nhiều nhất (từ bài viết, lượt xem, thích, bình luận)",
         "MATCH (:User)-[r:INTERESTED_IN]->(k:Keyword)\nRETURN k.name AS chu_de, count(*) AS so_nguoi, round(sum(r.weight), 1) AS tong_trong_so ORDER BY tong_trong_so DESC LIMIT 8",
         lambda: cypher("MATCH (:User)-[r:INTERESTED_IN]->(k:Keyword) RETURN k.name AS chu_de, count(*) AS so_nguoi, "
                        "round(sum(r.weight), 1) AS tong_trong_so ORDER BY tong_trong_so DESC LIMIT 8"))

# ============================================================== KẾT HỢP
if args.only in (None, "ket-hop"):
    head("C. KẾT HỢP 2 MÔ HÌNH - Neo4j trả về ai, MongoDB trả về nội dung")

    def feed():
        ids = [r["id"] for r in cypher("MATCH (:User {id: $id})-[:FRIEND]->(f:User) RETURN f.id AS id", id=ME)] + [ME]
        names = {u["_id"]: u["username"] for u in db.users.find({"_id": {"$in": ids}}, {"username": 1})}
        return [{"tac_gia": names.get(p["author_id"]), "vung": p["region"], "luc": p["created_at"].strftime("%d/%m %H:%M"),
                 "noi_dung": p["content"][:45]}
                for p in db.posts.find({"author_id": {"$in": ids}}).sort("created_at", -1).limit(8)]

    show(f"Bảng tin của {me['username']}: bạn bè (Neo4j) -> bài viết của họ (MongoDB, nhiều shard)",
         f"""// 1. Neo4j
MATCH (:User {{username: "{me['username']}"}})-[:FRIEND]->(f:User) RETURN f.id
// 2. MongoDB (author_id rải ở nhiều vùng -> mongos hỏi các shard liên quan)
db.posts.find({{ author_id: {{ $in: [<id bạn bè>, "{ME}"] }} }}).sort({{ created_at: -1 }}).limit(8)""",
         feed)

    def suggest():
        out = []
        for r in cypher("MATCH (me:User {id: $id})-[:FRIEND]->()-[:FRIEND]->(g:User) WHERE g <> me AND NOT (me)-[:FRIEND]->(g) "
                        "RETURN g.id AS id, g.username AS user, g.region AS vung, count(*) AS ban_chung "
                        "ORDER BY ban_chung DESC LIMIT 5", id=ME):
            out.append({"goi_y": r["user"], "vung": r["vung"], "ban_chung": r["ban_chung"],
                        "so_bai": db.posts.count_documents({"region": r["vung"], "author_id": r["id"]})})
        return out

    show(f"Gợi ý kết bạn cho {me['username']} kèm số bài viết: Neo4j (bạn chung) + MongoDB (đếm bài, có region -> 1 shard)",
         f"""MATCH (me:User {{username: "{me['username']}"}})-[:FRIEND]->()-[:FRIEND]->(g) WHERE g <> me AND NOT (me)-[:FRIEND]->(g)
RETURN g.id, g.region, count(*) AS ban_chung ORDER BY ban_chung DESC LIMIT 5
db.posts.countDocuments({{ region: <g.region>, author_id: <g.id> }})""",
         suggest)

print(f"\nXong {N} truy vấn.")
