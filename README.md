# Mạng Xã Hội Mini – MongoDB Sharded Cluster + Neo4j

Hệ thống CSDL đa mô hình phân tán trên **4 máy cá nhân** (mỗi máy do 1 thành viên quản lý), triển khai **native trên Windows 10/11** theo quy trình 8 giai đoạn.

## 4 sản phẩm cần hoàn thành

1. **Website mạng xã hội mini**: đăng nhập, hồ sơ người dùng, đăng bài, bình luận, thích bài viết, kết bạn, gợi ý bạn bè.
2. **MongoDB Sharded Cluster**: phân phối bài viết/nội dung giữa các shard, minh chứng bằng lệnh và kết quả truy vấn.
3. **Neo4j Graph Database**: nút người dùng + quan hệ bạn bè, truy vấn bạn chung và gợi ý kết nối.
4. **Báo cáo thực nghiệm**: đo thời gian truy vấn, kiểm tra đồng bộ, thử mất kết nối một nút → [docs/EVALUATION.md](docs/EVALUATION.md).

## Phân mảnh theo vùng (vị trí)

Dữ liệu được **phân mảnh ngang theo vùng của người dùng**: mỗi vùng là một zone, gắn với đúng một shard.

| Vùng (`region`) | Điều kiện phân mảnh | Shard | Bản chính | Bản sao | Arbiter |
|---|---|---|---|---|---|
| `BAC` – Miền Bắc | σ region='BAC' | rs1 | PC2:27018 | PC3:27021 | PC1:27041 |
| `TRUNG` – Miền Trung | σ region='TRUNG' | rs2 | PC3:27018 | PC4:27022 | PC1:27042 |
| `NAM` – Miền Nam | σ region='NAM' | rs3 | PC4:27018 | PC2:27023 | PC1:27043 |

- Khóa shard (range, tiền tố `region`): users `{region, _id}`, posts `{region, author_id}`, comments `{region, post_id}`.
- Bài viết mang vùng của tác giả, bình luận mang vùng của bài (phân mảnh ngang dẫn xuất) → trang cá nhân, bình luận của một bài chỉ chạm **1 shard**.
- **Nhân bản vòng**: mỗi vùng có 2 bản dữ liệu trên 2 máy khác nhau, nên PC2, PC3, PC4 mỗi máy chỉ giữ **2/3 dữ liệu**; PC1 không giữ bản ghi nào (chỉ config server + arbiter bỏ phiếu).
- Mất 1 máy: arbiter giúp bầu primary mới; **watchdog** (`init_cluster_local.py watch`, chạy nền trên PC4) tạm hạ phiếu node chết để shard vẫn ghi được và trả phiếu khi node sống lại. Ứng dụng ghi `w=1` (journal) vì mỗi vùng chỉ có 2 bản dữ liệu.

## Phân công dịch vụ cho các máy

| Máy | Dịch vụ chính | Cổng | Thư mục |
|-----|---------------|------|---------|
| **PC1** | Config server (cfgrs) + 3 arbiter (rs1, rs2, rs3) — không lưu dữ liệu người dùng | 27019, 27041–27043 | [deploy/pc1-configsvr](deploy/pc1-configsvr) |
| **PC2** | rs1 BAC bản chính + rs3 NAM bản sao + config server | 27018, 27023, 27019 | [deploy/pc2-shard1](deploy/pc2-shard1) |
| **PC3** | rs2 TRUNG bản chính + rs1 BAC bản sao + config server | 27018, 27021, 27019 | [deploy/pc3-shard2](deploy/pc3-shard2) |
| **PC4 (Master)** | rs3 NAM bản chính + rs2 TRUNG bản sao + mongos + watchdog + Python API + PHP Web + Neo4j | 27018, 27022, 27017, 8000, 8080, 7474, 7687 | [deploy/pc4-master](deploy/pc4-master) |

```
                 ┌──────────────────── PC4 (MASTER) ─────────────────────┐
 Người dùng ───▶ │ PHP Web :8080 ─▶ Python API :8000 ─▶ Neo4j :7687      │
                 │                        │                              │
                 │                        ▼                              │
                 │      mongos :27017 (định tuyến theo region) + watchdog │
                 │      rs3 NAM chính :27018    rs2 TRUNG sao :27022     │
                 └───────┬───────────────────────────────────────────────┘
                         │ configdb + 2 shard còn lại
            ┌────────────┼──────────────────────┐
            ▼            ▼                      ▼
          PC1            PC2                    PC3
     Config :27019   rs1 BAC chính :27018   rs2 TRUNG chính :27018
     Arbiter rs1-3   rs3 NAM sao   :27023   rs1 BAC sao     :27021
     :27041-27043    Config        :27019   Config          :27019
```

## Chạy thử trên 1 máy (giả lập 4 máy)

Mỗi PC là một địa chỉ loopback riêng (PC1=`127.0.1.1` … PC4=`127.0.1.4`), cổng giữ nguyên như bảng trên; dữ liệu nằm ở `.local-4pc\zones\`, watchdog ghi nhật ký ở `.local-4pc\log\watchdog.log`. Service MongoDB của Windows không bị ảnh hưởng.

```powershell
# Chỉ chạy lần đầu: cài thư viện, tải Neo4j Community, nạp dữ liệu
python -m venv backend-python\.venv
backend-python\.venv\Scripts\python.exe -m pip install -r backend-python\requirements.txt
powershell -ExecutionPolicy Bypass -File deploy\local-4pc\setup_neo4j.ps1

# Mỗi lần chạy
powershell -ExecutionPolicy Bypass -File deploy\local-4pc\cluster.ps1 start
powershell -ExecutionPolicy Bypass -File deploy\start_local.ps1

# Chỉ chạy lần đầu, sau khi cụm đã lên (user chia đều 3 vùng)
$env:PYTHONIOENCODING="utf-8"; backend-python\.venv\Scripts\python.exe scripts\seed_data.py 30 20
# ... hoặc nạp lại dữ liệu cũ (mongodump) và tự gán vùng
backend-python\.venv\Scripts\python.exe scripts\import_with_region.py --dir <thư mục .bson> --local

# Đối chiếu MongoDB - Neo4j / xem trạng thái / tắt 1 nút / thí nghiệm mất nút tự động / dừng cụm
backend-python\.venv\Scripts\python.exe scripts\check_sync.py
powershell -ExecutionPolicy Bypass -File deploy\local-4pc\cluster.ps1 status
powershell -ExecutionPolicy Bypass -File deploy\local-4pc\cluster.ps1 stop-node pc3-rs1sec
backend-python\.venv\Scripts\python.exe benchmark\fault_test.py
powershell -ExecutionPolicy Bypass -File deploy\local-4pc\cluster.ps1 stop
```

Web: `http://localhost:8080` — tài khoản mẫu `user000` / `123456`, quản trị `admin` / `admin123`. Neo4j Browser: `http://127.0.1.4:7474`.

Kết nối và truy vấn mẫu: [docs/HUONG_DAN_KET_NOI_TRUY_VAN.md](docs/HUONG_DAN_KET_NOI_TRUY_VAN.md) — `scripts\ket_noi.ps1` (kiểm tra cổng, in chuỗi kết nối), `scripts\demo_queries.py` (22 truy vấn MongoDB + Neo4j), `scripts\queries\*.js|*.cypher`.

## Phần mềm cần cài đặt

| Phần mềm | Công dụng | Máy cần cài |
|---|---|---|
| Visual Studio Code | Viết chương trình | Máy lập trình |
| Python 3.11+ | Chạy backend FastAPI | PC4 |
| PHP 8+ | Chạy website | PC4 |
| MongoDB Community Server | Tiến trình `mongod`/`mongos` | PC1–PC4 |
| MongoDB Shell (mongosh) | Cấu hình cluster | PC4 (máy quản trị) |
| MongoDB Compass | Xem collection, dữ liệu | PC4 (máy quản trị) |
| Neo4j Desktop | CSDL đồ thị | PC4 |
| Git | Quản lý mã nguồn nhóm | Mọi thành viên |
| Postman | Kiểm tra API | Máy lập trình |

## Các giai đoạn triển khai

### Giai đoạn 1 – Cấu hình mạng (tất cả các máy)
- Kết nối cùng mạng LAN, đặt IP tĩnh (hoặc hostname ổn định).
- Copy `.env.example` → `.env`, điền IP thật của 4 máy.
- Mở firewall **chỉ trong mạng nội bộ** (script setup tự làm): PC1 `27019, 27041-27043`; PC2 `27018, 27019, 27023`; PC3 `27018, 27019, 27021`; PC4 `27017, 27018, 27022, 7474, 7687, 8000, 8080`. Không mở MongoDB ra Internet.
- Kiểm tra liên lạc: `ping <IP máy khác>`.

### Giai đoạn 2-3 – Bật node và khởi tạo cụm (mỗi máy 1 lệnh, PowerShell Administrator)
```powershell
# PC1, PC2, PC3 (thêm -Reset khi đổi mạng / đổi bố trí)
powershell -ExecutionPolicy Bypass -File deploy\setup\setup_node.ps1 -Role PC1
# PC4: sửa PC1_IP..PC4_IP trong .env rồi chạy; script chờ đủ 12 node, khởi tạo cfgrs + rs1/rs2/rs3,
# bật mongos, gắn zone BAC/TRUNG/NAM, bật watchdog, nạp dữ liệu (tự gán vùng), bật API + web
powershell -ExecutionPolicy Bypass -File deploy\setup\setup_pc4.ps1 -Reset
```
Từng bước bằng tay: `python scripts\init_cluster_local.py check|replicasets|shards|watch --lan` (xem đầu file script).

### Giai đoạn 4 – Cài Neo4j Desktop trên PC4
Xem hướng dẫn chi tiết: [deploy/pc4-master/NEO4J_SETUP.md](deploy/pc4-master/NEO4J_SETUP.md).

### Giai đoạn 5 – Chạy backend (PC4)
```powershell
python -m venv backend-python\.venv
backend-python\.venv\Scripts\pip install -r backend-python\requirements.txt
# setup_pc4.ps1 (giai đoạn 2-3) tự bật Python API (8000) + PHP web (8080); chạy lại không kèm -Reset để bật lại
powershell -ExecutionPolicy Bypass -File deploy\setup\setup_pc4.ps1
```
API docs: `http://<PC4_IP>:8000/docs` — Web: `http://<PC4_IP>:8080`.

### Giai đoạn 6 – Nạp dữ liệu mẫu
```powershell
python scripts\seed_data.py 30 20
# Tạo 30 users (mật khẩu: 123456) chia đều 3 vùng, 600 posts theo vùng tác giả (3 shard), quan hệ bạn bè Neo4j
```

### Giai đoạn 7 – Kiểm thử đánh giá
```powershell
python benchmark\benchmark.py
```
Đo: truy vấn targeted vs scatter-gather, đọc primary vs secondary, truy vấn liên mô hình, replication lag. Thí nghiệm mất kết nối nút: xem [docs/EVALUATION.md](docs/EVALUATION.md).

### Giai đoạn 8 – Viết báo cáo
Dùng số liệu từ benchmark + ảnh chụp dashboard giám sát (`http://<PC4_IP>:8080/admin.php`) và `sh.status()` làm minh chứng.

## Tính năng phân tán đã cài đặt

1. **Truy vấn/giao dịch trên nhiều nút**: mongos định tuyến targeted (có `region` + khóa còn lại → 1 shard) hoặc scatter-gather (thiếu `region` → cả 3 shard); `/admin/benchmark` đo cả hai.
2. **Kết hợp 2 mô hình**: News Feed = Neo4j (bạn bè) → MongoDB (`$in` bài viết); Gợi ý kết bạn = Cypher friend-of-friend + hồ sơ/số bài từ MongoDB.
3. **Đồng bộ liên CSDL**: tạo user dual-write MongoDB → Neo4j theo mẫu **Saga + Outbox** ([sync.py](backend-python/app/services/sync.py)) — Neo4j chết thì rollback hoặc retry tự động.
4. **Chịu lỗi nút**: mất 1 trong 3 máy PC1/PC2/PC3 vẫn đọc và ghi được ở cả 3 vùng (arbiter giúp bầu primary mới, watchdog hạ/trả phiếu node chết); Neo4j chết → website chuyển chế độ degraded, feed vẫn hoạt động. PC4 vẫn là điểm hỏng duy nhất của lớp truy cập (mongos, API, web, Neo4j). Số đo: [docs/EVALUATION.md](docs/EVALUATION.md).
