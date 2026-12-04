// Bộ truy vấn mẫu MongoDB - MiniSocial (phân mảnh theo vùng: BAC -> rs1, TRUNG -> rs2, NAM -> rs3)
//
// Chạy cả file:   mongosh "mongodb://<IP_PC4>:27017/social" scripts\queries\mongo_queries.js
// Hoặc mở Compass -> kết nối mongodb://<IP_PC4>:27017 -> tab MONGOSH (dưới cùng) -> dán từng khối.
// Chỉ đọc, trừ mục 11 (CRUD) tự tạo rồi tự xóa 1 bài thử.

db = db.getSiblingDB("social");
const me = db.users.findOne({ username: "user000" });
const other = db.users.findOne({ username: "user001" });
print(`Người dùng mẫu: ${me.username} (vùng ${me.region}), ${other.username} (vùng ${other.region})`);

function shardsHit(cursorOrAgg) {
  const wp = cursorOrAgg.explain().queryPlanner.winningPlan;
  return `${wp.stage} -> ${JSON.stringify((wp.shards || []).map(s => s.shardName))}`;
}

// 1. Số user, bài viết, bình luận theo vùng (mỗi vùng nằm trên 1 shard)
print("\n[1] Theo vùng");
printjson(db.users.aggregate([{ $group: { _id: "$region", users: { $sum: 1 } } }, { $sort: { _id: 1 } }]).toArray());
printjson(db.posts.aggregate([{ $group: { _id: "$region", posts: { $sum: 1 }, likes: { $sum: "$likes" } } }, { $sort: { _id: 1 } }]).toArray());

// 2. Phân bố trên từng shard
print("\n[2] Phân bố trên từng shard");
db.posts.getShardDistribution();

// 3. Hồ sơ 1 user CÓ region -> truy vấn định hướng (1 shard)
print("\n[3] Hồ sơ có region (targeted)");
printjson(db.users.findOne({ region: me.region, _id: me._id }, { password_hash: 0 }));
print(shardsHit(db.users.find({ region: me.region, _id: me._id })));

// 4. Tìm theo username, KHÔNG có region -> hỏi cả 3 shard
print("\n[4] Tìm theo username (scatter-gather)");
printjson(db.users.find({ username: other.username }, { username: 1, region: 1 }).toArray());
print(shardsHit(db.users.find({ username: other.username })));

// 5. Bài mới nhất của 1 tác giả (khóa shard {region, author_id} -> 1 shard)
print("\n[5] Bài mới nhất của tác giả");
printjson(db.posts.find({ region: me.region, author_id: me._id }, { content: 1, likes: 1, created_at: 1 }).sort({ created_at: -1 }).limit(5).toArray());
print(shardsHit(db.posts.find({ region: me.region, author_id: me._id })));

// 6. Top 5 bài nhiều like nhất toàn mạng (mongos gộp từ 3 shard rồi sắp xếp)
print("\n[6] Top like toàn mạng");
printjson(db.posts.find({}, { content: 1, likes: 1, region: 1 }).sort({ likes: -1 }).limit(5).toArray());
print(shardsHit(db.posts.find({}).sort({ likes: -1 }).limit(5)));

// 7. Top 3 tác giả nhiều bài nhất MỖI vùng
print("\n[7] Top tác giả mỗi vùng");
printjson(db.posts.aggregate([
  { $group: { _id: { region: "$region", author: "$author_id" }, posts: { $sum: 1 } } },
  { $sort: { posts: -1 } },
  { $group: { _id: "$_id.region", top: { $push: { author: "$_id.author", posts: "$posts" } } } },
  { $project: { top: { $slice: ["$top", 3] } } }, { $sort: { _id: 1 } }
]).toArray());

// 8. Ghép tên tác giả vào bài ($lookup giữa 2 collection đã shard)
print("\n[8] $lookup tên tác giả");
printjson(db.posts.aggregate([
  { $sort: { likes: -1 } }, { $limit: 5 },
  { $lookup: { from: "users", localField: "author_id", foreignField: "_id", as: "author" } },
  { $project: { likes: 1, region: 1, author: { $first: "$author.username" } } }
]).toArray());

// 9. Số bình luận trung bình mỗi bài theo vùng
print("\n[9] Bình luận trung bình theo vùng");
printjson(db.comments.aggregate([
  { $group: { _id: { region: "$region", post: "$post_id" }, n: { $sum: 1 } } },
  { $group: { _id: "$_id.region", posts_co_binh_luan: { $sum: 1 }, tb_binh_luan: { $avg: "$n" } } },
  { $sort: { _id: 1 } }
]).toArray());

// 10. Tìm bài theo nội dung (regex, không có khóa shard -> cả 3 shard)
print("\n[10] Tìm theo nội dung");
printjson(db.posts.find({ content: { $regex: "MongoDB", $options: "i" } }, { content: 1, region: 1 }).limit(5).toArray());
print(shardsHit(db.posts.find({ content: { $regex: "MongoDB", $options: "i" } })));

// 11. CRUD 1 bài thử (luôn kèm region + author_id = khóa shard đầy đủ)
print("\n[11] CRUD");
const pid = "demo-" + new ObjectId().toString();
printjson(db.posts.insertOne({ _id: pid, author_id: me._id, region: me.region, content: "Bài demo", image_urls: [], likes: 0, created_at: new Date() }));
printjson(db.posts.updateOne({ _id: pid, region: me.region, author_id: me._id }, { $inc: { likes: 1 } }));
printjson(db.posts.findOne({ _id: pid, region: me.region }, { likes: 1, region: 1 }));
printjson(db.posts.deleteOne({ _id: pid, region: me.region, author_id: me._id }));

// 12. Xem cấu hình phân mảnh: shard, zone, khóa shard
print("\n[12] Cấu hình phân mảnh");
printjson(db.adminCommand({ listShards: 1 }).shards.map(s => ({ shard: s._id, zone: s.tags, host: s.host })));
printjson(db.getSiblingDB("config").collections.find({ _id: /^social\./ }, { key: 1 }).toArray());
printjson(db.getSiblingDB("config").tags.find({ ns: "social.posts" }, { tag: 1, min: 1, max: 1 }).toArray());
