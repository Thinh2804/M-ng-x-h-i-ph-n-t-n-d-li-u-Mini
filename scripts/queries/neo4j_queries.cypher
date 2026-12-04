// Bộ truy vấn mẫu Neo4j - MiniSocial
// Mở http://<IP_PC4>:7474 -> Connect URL bolt://<IP_PC4>:7687, user neo4j -> dán TỪNG câu (kết thúc bằng ;) vào ô lệnh.
// Hoặc chạy cả file trên PC4:
//   C:\data\neo4j\bin\cypher-shell.bat -a bolt://<IP_PC4>:7687 -u neo4j -f scripts\queries\neo4j_queries.cypher
//   (cypher-shell hỏi mật khẩu = NEO4J_PASSWORD trong .env; cần Java 21 trong PATH. Báo lỗi
//    "failed to create a child event loop" thì đặt trước:
//    $env:JAVA_TOOL_OPTIONS = "-Djdk.net.unixdomain.tmpdir=$($env:USERPROFILE -replace '\\','/')/.minisocial-sock")

// 1. Đếm node và quan hệ theo loại
MATCH (n) RETURN labels(n)[0] AS loai, count(*) AS so_luong
UNION ALL
MATCH ()-[r]->() RETURN type(r) AS loai, count(*) AS so_luong;

// 2. Số user theo vùng
MATCH (u:User) RETURN u.region AS vung, count(*) AS so_user ORDER BY vung;

// 3. Bạn bè của user000
MATCH (:User {username: "user000"})-[:FRIEND]->(f:User)
RETURN f.username AS ban, f.region AS vung ORDER BY ban LIMIT 10;

// 4. Bạn chung giữa user000 và user001
MATCH (a:User {username: "user000"})-[:FRIEND]->(m:User)<-[:FRIEND]-(b:User {username: "user001"})
RETURN m.username AS ban_chung;

// 5. Gợi ý kết bạn cho user000: bạn của bạn, xếp theo số bạn chung
MATCH (me:User {username: "user000"})-[:FRIEND]->()-[:FRIEND]->(g:User)
WHERE g <> me AND NOT (me)-[:FRIEND]->(g)
RETURN g.username AS goi_y, g.region AS vung, count(*) AS ban_chung ORDER BY ban_chung DESC LIMIT 5;

// 6. Đường kết nối ngắn nhất giữa 2 người
MATCH p = shortestPath((a:User {username: "user000"})-[:FRIEND*..6]-(b:User {username: "bulk0968"}))
RETURN [n IN nodes(p) | n.username] AS duong_di, length(p) AS so_buoc;

// 7. Top 5 người nhiều bạn nhất
MATCH (u:User)-[:FRIEND]->(f)
RETURN u.username AS user, u.region AS vung, count(f) AS so_ban ORDER BY so_ban DESC LIMIT 5;

// 8. Kết bạn trong vùng và liên vùng
MATCH (a:User)-[:FRIEND]->(b:User) WHERE a.region <= b.region
RETURN a.region AS tu, b.region AS den, count(*) AS so_cap ORDER BY tu, den;

// 9. Chủ đề được quan tâm nhiều nhất
MATCH (:User)-[r:INTERESTED_IN]->(k:Keyword)
RETURN k.name AS chu_de, count(*) AS so_nguoi, round(sum(r.weight), 1) AS tong_trong_so
ORDER BY tong_trong_so DESC LIMIT 8;

// 10. Người cùng chủ đề với user000 (cơ sở gợi ý theo nội dung)
MATCH (me:User {username: "user000"})-[:INTERESTED_IN]->(k:Keyword)<-[:INTERESTED_IN]-(o:User)
WHERE o <> me AND NOT (me)-[:FRIEND]->(o)
RETURN o.username AS nguoi, o.region AS vung, count(k) AS chu_de_chung, collect(k.name)[..3] AS vi_du
ORDER BY chu_de_chung DESC LIMIT 5;

// 11. Vẽ đồ thị bạn bè quanh user000 (xem dạng Graph trong Neo4j Browser)
MATCH p = (me:User {username: "user000"})-[:FRIEND]->(f:User)-[:FRIEND]->(g:User)
WHERE g <> me
RETURN p LIMIT 60;
