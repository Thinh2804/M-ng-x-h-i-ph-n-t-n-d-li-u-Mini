"""Sinh thêm khoảng 1 MB bài viết để test phân tán (500-1000 bài), ghi qua mongos.

    python scripts/seed_bulk_posts.py                    # 800 bài, tổng ~1 MB, theo MONGO_URI trong .env
    python scripts/seed_bulk_posts.py --count 1000 --size-kb 1024
    python scripts/seed_bulk_posts.py --local            # bản giả lập 4 máy trên 1 máy (127.0.1.4)
    python scripts/seed_bulk_posts.py --remove           # xóa toàn bộ bài do script này sinh ra

Bài được gán cho người dùng có sẵn (role=user), shard theo hashed(author_id) như bài thường,
nên mongos tự chia lên các shard. Từ khóa của bài được cộng vào sở thích của tác giả trên Neo4j
để gợi ý kết bạn vẫn đúng. Mỗi bài có trường seed_batch để xóa lại được.
"""
import argparse
import os
import random
import sys
import time
import uuid
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
parser.add_argument("--count", type=int, default=800, help="số bài, 500-1000 (mặc định 800)")
parser.add_argument("--size-kb", type=int, default=1024, help="tổng dung lượng mục tiêu, KB (mặc định 1024)")
parser.add_argument("--local", action="store_true", help="dùng cụm giả lập 127.0.1.4 thay vì .env")
parser.add_argument("--remove", action="store_true", help="xóa các bài do script sinh ra")
args = parser.parse_args()
if not args.remove and not 500 <= args.count <= 1000:
    sys.exit("--count phải trong khoảng 500-1000")

if args.local:  # đặt trước khi import config: load_dotenv không ghi đè biến đã có
    os.environ["MONGO_URI"] = "mongodb://127.0.1.4:27017/?retryWrites=true&w=majority&wtimeoutMS=5000"
    os.environ["NEO4J_URI"] = "bolt://127.0.1.4:7687"
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend-python"))

import bson  # noqa: E402
from neo4j.exceptions import Neo4jError, ServiceUnavailable  # noqa: E402
from pymongo.errors import PyMongoError  # noqa: E402

from app import config, database as dbx  # noqa: E402
from app.services import interests  # noqa: E402

TAG_FIELD = "seed_batch"

TOPICS = [
    "du lịch Đà Lạt", "cà phê sáng ở Sài Gòn", "học MongoDB sharding", "đồ án Neo4j", "chạy bộ buổi tối",
    "ẩm thực Hà Nội", "bóng đá cuối tuần", "chụp ảnh phong cảnh", "nuôi mèo trong căn hộ", "đọc sách mỗi ngày",
    "ôn thi cuối kỳ", "deadline môn CSDL nâng cao", "leo núi Fansipan", "biển Nha Trang", "làm bánh ở nhà",
    "học tiếng Anh giao tiếp", "đi chợ đêm Hội An", "tập gym buổi sáng", "xem phim cuối tuần", "trồng cây ban công",
]
OPENERS = [
    "Hôm nay mình muốn kể về {t}.", "Cuối tuần vừa rồi mình dành thời gian cho {t}.",
    "Có ai cũng mê {t} giống mình không?", "Chia sẻ một chút trải nghiệm về {t}.",
    "Lâu rồi mới có dịp viết dài về {t}.",
]
SENTENCES = [
    "Lúc đầu mình nghĩ sẽ khá khó, nhưng làm rồi mới thấy thú vị hơn nhiều so với tưởng tượng.",
    "Điều mình thích nhất là được gặp thêm nhiều bạn mới có cùng sở thích và học hỏi lẫn nhau.",
    "Mình đã ghi lại vài ghi chú nhỏ để lần sau làm tốt hơn, nếu ai cần thì mình gửi cho.",
    "Thời tiết hôm đó khá đẹp, trời se lạnh vào buổi sáng và nắng nhẹ vào buổi chiều.",
    "Chi phí không quá cao, khoảng vài trăm nghìn là đủ cho một buổi trọn vẹn.",
    "Nếu bạn mới bắt đầu thì nên đi cùng nhóm, vừa vui vừa có người hướng dẫn.",
    "Mình có chụp lại khá nhiều ảnh, tối nay sẽ chọn vài tấm đẹp nhất để đăng lên.",
    "Có một vài chỗ chưa ổn, ví dụ như phải chờ khá lâu và hơi đông người vào giờ cao điểm.",
    "Sau buổi đó mình thấy tinh thần thoải mái hơn hẳn, làm việc cũng tập trung hơn.",
    "Tuần sau mình định quay lại và rủ thêm vài người bạn cùng lớp đi chung.",
    "Mọi người có kinh nghiệm gì hay thì chia sẻ ở phần bình luận giúp mình nhé.",
    "Nhóm mình cũng đang thử áp dụng những gì học được vào đồ án môn học.",
]


def make_content(topic, target_bytes):
    """Ghép câu cho tới khi đạt khoảng target_bytes (UTF-8)."""
    parts = [random.choice(OPENERS).format(t=topic)]
    while len(" ".join(parts).encode("utf-8")) < target_bytes:
        parts.append(random.choice(SENTENCES))
    parts.append(f"Mọi người thấy {topic} thế nào?")
    return " ".join(parts)


def shard_stats():
    st = dbx.db.command("collStats", "posts")
    return {s: (v.get("count", 0), v.get("size", 0)) for s, v in st.get("shards", {}).items()}


def add_interests(docs):
    """Cộng thêm sở thích (không ghi đè trọng số cũ) theo từ khóa của các bài vừa sinh."""
    per_author = defaultdict(Counter)
    for d in docs:
        for kw in interests.extract_keywords(d["content"]):
            per_author[d["author_id"]][kw] += interests.WEIGHT_POST
    rows = [{"u": u, "k": k, "w": w} for u, c in per_author.items() for k, w in c.items()]
    with dbx.neo4j_driver.session() as s:
        for i in range(0, len(rows), 2000):
            s.run("""UNWIND $rows AS row
                     MATCH (u:User {id: row.u})
                     MERGE (k:Keyword {name: row.k})
                     MERGE (u)-[r:INTERESTED_IN]->(k)
                     ON CREATE SET r.weight = 0.0
                     SET r.weight = r.weight + row.w, r.updated_at = datetime()""", rows=rows[i:i + 2000])
    return len(per_author), len(rows)


def main():
    print(f"mongos: {config.MONGO_URI.split('@')[-1].split('/?')[0]}")
    if args.remove:
        n = dbx.db.posts.delete_many({TAG_FIELD: {"$exists": True}}).deleted_count
        print(f"Đã xóa {n} bài do script sinh ra (sở thích trên Neo4j giữ nguyên).")
        return

    author_region = {u["_id"]: u.get("region") for u in dbx.db.users.find({"role": {"$ne": "admin"}}, {"region": 1})}
    authors = list(author_region)
    if not authors:
        sys.exit("Chưa có người dùng - chạy scripts/seed_data.py trước")
    per_doc = max(200, args.size_kb * 1024 // args.count - 260)  # ~260 byte cho các trường còn lại
    tag = datetime.now().strftime("bulk-%Y%m%d-%H%M%S")
    now = datetime.now(timezone.utc)
    docs = []
    for _ in range(args.count):
        a = random.choice(authors)
        docs.append({
            "_id": str(uuid.uuid4()), "author_id": a, "region": author_region[a],  # bài theo vùng tác giả
            "content": make_content(random.choice(TOPICS), per_doc), "image_urls": [],
            "likes": random.randint(0, 80), "created_at": now - timedelta(minutes=random.randint(0, 60 * 24 * 30)),
            TAG_FIELD: tag,
        })
    total = sum(len(bson.encode(d)) for d in docs)

    before = shard_stats()
    t0 = time.perf_counter()
    for i in range(0, len(docs), 100):
        dbx.db.posts.insert_many(docs[i:i + 100], ordered=False)
    secs = time.perf_counter() - t0
    after = shard_stats()

    print(f"Đã ghi {len(docs)} bài, {total / 1024:,.0f} KB ({total / len(docs):,.0f} byte/bài), "
          f"{len(set(d['author_id'] for d in docs))} tác giả, {secs:.1f} s ({len(docs) / secs:,.0f} bài/s), nhãn {tag}")
    print("Phần mới trên từng shard:")
    for shard in sorted(after):
        c0, s0 = before.get(shard, (0, 0))
        c1, s1 = after[shard]
        print(f"  {shard}: +{c1 - c0} bài ({(c1 - c0) / len(docs):.1%}), +{(s1 - s0) / 1024:,.0f} KB  "
              f"| tổng {c1} bài, {s1 / 1024:,.0f} KB")
    try:
        a, r = add_interests(docs)
        print(f"Neo4j: cộng sở thích cho {a} tác giả ({r} cạnh INTERESTED_IN)")
    except (Neo4jError, ServiceUnavailable, OSError) as e:
        print(f"Neo4j không khả dụng, bỏ qua sở thích: {e}")


if __name__ == "__main__":
    try:
        main()
    except PyMongoError as e:
        sys.exit(f"LỖI MongoDB: {e}")
