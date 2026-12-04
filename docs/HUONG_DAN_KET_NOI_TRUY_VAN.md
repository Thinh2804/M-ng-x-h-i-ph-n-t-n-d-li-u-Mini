# Hướng dẫn kết nối và truy vấn MiniSocial

Cụm phân mảnh **theo vùng**: vùng `BAC` nằm trên shard `rs1`, `TRUNG` trên `rs2`, `NAM` trên `rs3`. Mọi truy vấn dữ liệu đi qua **mongos trên PC4 (cổng 27017)**; đồ thị bạn bè nằm trên **Neo4j PC4 (7687)**.

Ba công cụ đi kèm (trong thư mục `scripts`):

| File | Dùng để | Cần cài |
|---|---|---|
| `ket_noi.ps1` | Kiểm tra 17 cổng của cụm và in sẵn mọi chuỗi kết nối | Không cần gì thêm |
| `demo_queries.py` | Chạy 22 truy vấn mẫu MongoDB + Neo4j + kết hợp, in câu lệnh kèm kết quả và shard bị chạm | Python venv của dự án (PC4) |
| `queries/mongo_queries.js` | Cùng bộ truy vấn MongoDB, cú pháp mongosh, dán vào Compass/mongosh | mongosh hoặc Compass |
| `queries/neo4j_queries.cypher` | 11 truy vấn Cypher, dán vào Neo4j Browser hoặc chạy bằng cypher-shell | Trình duyệt |

## 1. Kiểm tra kết nối và lấy chuỗi kết nối

```powershell
powershell -ExecutionPolicy Bypass -File C:\MiniSocial\scripts\ket_noi.ps1          # cụm 4 máy (đọc PC1_IP..PC4_IP trong .env)
powershell -ExecutionPolicy Bypass -File C:\MiniSocial\scripts\ket_noi.ps1 -Local   # bản giả lập 127.0.1.x
# Máy không có .env (vd máy thứ 5): truyền IP trực tiếp
powershell -ExecutionPolicy Bypass -File C:\MiniSocial\scripts\ket_noi.ps1 -Pc1 172.20.10.4 -Pc2 172.20.10.2 -Pc3 172.20.10.7 -Pc4 172.20.10.3
```

Cách đọc cột trạng thái:

| Trạng thái | Nghĩa | Làm gì |
|---|---|---|
| `MO` | Kết nối được | — |
| `DONG` | Bị từ chối ngay: firewall cho qua nhưng chưa có tiến trình ở cổng đó | Bật lại node trên máy đó (`setup_node.ps1`) |
| `CHAN` | Hết giờ chờ: firewall chặn hoặc sai IP | Kiểm tra IP, chạy lại script setup của máy đó |

## 2. Chuỗi kết nối

Thay `<PC1>`…`<PC4>` bằng IP thật (script ở mục 1 in sẵn). Bản giả lập: PC1 = 127.0.1.1 … PC4 = 127.0.1.4.

| Mục đích | Chuỗi kết nối |
|---|---|
| **Toàn bộ dữ liệu (dùng cái này)** | `mongodb://<PC4>:27017/social` |
| Vùng BAC (rs1), tự tìm primary | `mongodb://<PC2>:27018,<PC3>:27021/social?replicaSet=rs1` |
| Vùng TRUNG (rs2) | `mongodb://<PC3>:27018,<PC4>:27022/social?replicaSet=rs2` |
| Vùng NAM (rs3) | `mongodb://<PC4>:27018,<PC2>:27023/social?replicaSet=rs3` |
| Xem riêng 1 bản chính (chỉ đọc) | `mongodb://<PC2>:27018/social?directConnection=true` |
| Config server (metadata) | `mongodb://<PC1>:27019,<PC2>:27019,<PC3>:27019/config?replicaSet=cfgrs` |
| Neo4j Browser | `http://<PC4>:7474`, Connect URL `bolt://<PC4>:7687`, user `neo4j`, mật khẩu = `NEO4J_PASSWORD` trong `.env` |
| Web / API | `http://<PC4>:8080` (user000 / 123456, admin / admin123) · `http://<PC4>:8000/docs` |

Không ghi trực tiếp vào từng shard: ghi qua mongos thì dữ liệu mới vào đúng vùng.

**MongoDB Compass:** *Add new connection* → dán chuỗi `mongodb://<PC4>:27017` → *Connect* → database `social`. Muốn chạy file `.js`, mở tab **MONGOSH** ở cuối cửa sổ Compass rồi dán từng khối.

**mongosh** (nếu đã cài):

```powershell
mongosh "mongodb://<PC4>:27017/social" C:\MiniSocial\scripts\queries\mongo_queries.js
```

**Neo4j Browser:** mở `http://<PC4>:7474`, đăng nhập, mở `scripts\queries\neo4j_queries.cypher` và dán **từng câu** (mỗi câu kết thúc bằng `;`). Câu 11 nên xem ở dạng *Graph*.

**cypher-shell** (chạy cả file trên PC4, cần Java 21 trong PATH):

```powershell
C:\data\neo4j\bin\cypher-shell.bat -a bolt://<PC4>:7687 -u neo4j -f C:\MiniSocial\scripts\queries\neo4j_queries.cypher
```

Nếu báo `failed to create a child event loop`, chạy trước dòng sau trong cùng cửa sổ rồi thử lại:

```powershell
$env:JAVA_TOOL_OPTIONS = "-Djdk.net.unixdomain.tmpdir=$($env:USERPROFILE -replace '\\','/')/.minisocial-sock"
```

## 3. Chạy bộ truy vấn mẫu (khuyên dùng để demo)

```powershell
cd C:\MiniSocial
backend-python\.venv\Scripts\python.exe scripts\demo_queries.py            # cụm 4 máy, đọc .env
backend-python\.venv\Scripts\python.exe scripts\demo_queries.py --local    # bản giả lập
backend-python\.venv\Scripts\python.exe scripts\demo_queries.py --only mongo   # hoặc neo4j / ket-hop
```

Script chỉ đọc (riêng mục CRUD tự tạo rồi tự xóa 1 bài thử). Với mỗi truy vấn, script in câu lệnh tương đương để dán lại, thời gian chạy, kết quả, và với MongoDB in thêm **shard bị chạm** lấy từ `explain()`.

| # | Truy vấn | Minh họa điều gì |
|---|---|---|
| 1–2 | Số user/bài/bình luận theo vùng; phân bố trên từng shard | Mỗi vùng nằm trọn 1 shard |
| 3 | Hồ sơ user **có** `region` | Truy vấn định hướng: `SINGLE_SHARD`, chạm 1 shard |
| 4 | Tìm theo `username` **không có** `region` | Scatter-gather: `SHARD_MERGE`, chạm cả 3 shard |
| 5 | Bài mới nhất của 1 tác giả | Khóa `{region, author_id}` → 1 shard |
| 6 | Top like toàn mạng | mongos gộp và sắp xếp từ 3 shard (`SHARD_MERGE_SORT`) |
| 7 | Top tác giả mỗi vùng | `$group` lồng nhau trên dữ liệu phân tán |
| 8 | Ghép tên tác giả | `$lookup` giữa 2 collection đều đã shard |
| 9 | Bình luận trung bình theo vùng | Thống kê theo vùng |
| 10 | Tìm theo nội dung (regex) | Không có khóa shard → cả 3 shard |
| 11 | Thêm, sửa, đọc, xóa 1 bài | Ghi luôn kèm khóa shard đầy đủ `{region, author_id}` |
| 12–20 | Neo4j: đếm node, user theo vùng, bạn bè, bạn chung, gợi ý bạn của bạn, đường đi ngắn nhất, người nhiều bạn nhất, kết bạn liên vùng, chủ đề quan tâm | Truy vấn đồ thị, không bị giới hạn bởi shard |
| 21 | Bảng tin | Kết hợp: Neo4j trả danh sách bạn → MongoDB lấy bài của họ trên nhiều shard |
| 22 | Gợi ý kết bạn kèm số bài | Kết hợp: Neo4j (bạn chung) + MongoDB (đếm bài có region → 1 shard) |

Kết quả chạy thử trên bản giả lập 1000 user (02/12/2026): truy vấn 3 và 5 chạm `['rs2']` (`SINGLE_SHARD`); truy vấn 4, 6, 10 chạm cả `rs1`, `rs2`, `rs3`; truy vấn 17 tìm được đường `user000 → user001 → user011 → bulk0012 → bulk0968` (4 bước).

## 4. Quy tắc viết truy vấn trên cụm phân mảnh theo vùng

1. **Có `region` thì nhanh hơn.** Điều kiện có `region` (cộng `_id`, `author_id` hoặc `post_id`) → mongos gửi tới đúng 1 shard. Thiếu `region` → hỏi cả 3 shard rồi gộp.
2. **Ghi luôn kèm `region`.** Tài liệu mới phải có `region`; bài viết lấy `region` của tác giả, bình luận lấy `region` của bài.
3. **Sửa, xóa 1 tài liệu nên kèm khóa shard đầy đủ**, ví dụ `{ _id, region, author_id }` với `posts`. Thiếu khóa shard, MongoDB phải dò trên mọi shard bằng giao dịch nội bộ, chậm hơn.
4. **Không sửa `region` bằng tay** khi chưa hiểu: đổi `region` là chuyển tài liệu sang shard khác.
5. **`collStats` là số đếm nhanh**, có thể lệch sau khi tắt node đột ngột. Cần số chính xác thì dùng `countDocuments` hoặc `$group`; muốn cập nhật lại thì chạy `db.runCommand({ validate: "posts" })` trên bản chính của từng shard.

## 5. Lỗi thường gặp

| Lỗi | Cách xử lý |
|---|---|
| `ServerSelectionTimeoutError` / Compass không kết nối được | Chạy `ket_noi.ps1`; dùng IP, không dùng `localhost`; kiểm tra mongos trên PC4 (cổng 27017) |
| `Unauthorized` khi vào Neo4j | Sai mật khẩu: lấy `NEO4J_PASSWORD` trong `.env` của PC4 (không gửi file này qua mạng) |
| `demo_queries.py` báo thiếu kết nối | `.env` chưa có `MONGO_URI` / `NEO4J_URI` / `NEO4J_PASSWORD`; với bản giả lập thêm `--local` |
| cypher-shell báo `'java' is not recognized` | Thêm Java 21 vào PATH: `$env:Path = "<thư mục Java 21>\bin;$env:Path"` |
| Kết quả có dấu tiếng Việt bị vỡ trong cửa sổ PowerShell | Chỉ là bảng mã console; chạy `$env:PYTHONIOENCODING='utf-8'` hoặc xem trong Neo4j Browser/Compass |
