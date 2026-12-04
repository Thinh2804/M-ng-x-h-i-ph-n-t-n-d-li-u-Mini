"""Phân mảnh ngang theo vị trí: mỗi vùng là một zone, gắn với đúng một shard.

    Users_r    = σ region = r (Users)
    Posts_r    = σ region = r (Posts)       region của bài = region của tác giả (phân mảnh dẫn xuất)
    Comments_r = σ region = r (Comments)    region của bình luận = region của bài

Khóa shard luôn bắt đầu bằng `region`, nên truy vấn có kèm region chỉ chạm 1 shard.
"""
from . import database as dbx

REGIONS = {"BAC": "Miền Bắc", "TRUNG": "Miền Trung", "NAM": "Miền Nam"}
REGION_SHARD = {"BAC": "rs1", "TRUNG": "rs2", "NAM": "rs3"}  # zone -> shard (scripts/init_cluster_local.py)
DEFAULT_REGION = "BAC"
# Khóa shard (users {region,_id}, posts {region,author_id}, comments {region,post_id})
# và zone được tạo trong scripts/init_cluster_local.py

_user_region: dict[str, str] = {}  # region của user không đổi -> cache trong tiến trình


def region_of_user(user_id: str) -> str | None:
    """Tra region của user (truy vấn theo _id không có region -> hỏi mọi shard, nên cache lại)."""
    if user_id in _user_region:
        return _user_region[user_id]
    u = dbx.db.users.find_one({"_id": user_id}, {"region": 1})
    if not u or not u.get("region"):
        return None
    _user_region[user_id] = u["region"]
    return u["region"]


def remember(user_id: str, region: str) -> None:
    _user_region[user_id] = region


def label(region: str | None) -> str:
    return REGIONS.get(region or "", "Chưa rõ")
