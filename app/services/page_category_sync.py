"""页面 2 级自动派生（方案 C）：把 target.pages_json 的页面挂为站点下的自动分类。

规则：
- 页面名：title 非空用 title，否则取 URL path 最后一段（去尾斜杠）；
  清洗：去首尾空白、截断到 64 字符
- 同 target 下重名页面只建一个节点（seen 去重）
- upsert：同 user + target_id + parent_id IS NULL 且同名 → 跳过
  （is_auto 不限：用户手动建过同名分类也不重复建）
- 只增不删：页面消失后旧节点保留（用户可手删）
- commit 由调用方负责（本函数只 flush）
"""
import json
from urllib.parse import urlparse

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.automation import TestTarget
from app.models.category import Category

MAX_NAME_LEN = 64


def _page_name(page: dict) -> str:
    """从单页描述取节点名：title 优先，否则 URL path 最后一段（去尾斜杠），截 64 字。"""
    title = str(page.get("title") or "").strip()
    if title:
        return title[:MAX_NAME_LEN]
    path = urlparse(str(page.get("url") or "").strip()).path.rstrip("/")
    last = path.rsplit("/", 1)[-1].strip() if path else ""
    return last[:MAX_NAME_LEN]


def sync_page_categories(db: Session, user_id: int | None, target: TestTarget) -> dict:
    """按 target.pages_json 派生页面自动分类（只增不删，幂等）。

    Args:
        db: 数据库会话（调用方负责 commit）。
        user_id: 归属用户 id；为空直接跳过（不产生无主分类）。
        target: 被测系统（读取其 pages_json，写入 target_id 关联的分类）。

    Returns:
        {"created": 新建节点数}；pages_json 为空/坏 JSON 时返回 {"created": 0}。
    """
    if not user_id:
        return {"created": 0}

    raw = target.pages_json or ""
    pages: list = []
    if raw.strip():
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                pages = parsed
        except (ValueError, TypeError):
            pages = []  # 坏 JSON 容错：当作无页面，不影响调用方

    seen: set[str] = set()
    names: list[str] = []
    for p in pages:
        if not isinstance(p, dict):
            continue
        name = _page_name(p)
        if not name or name in seen:  # 同 target 下重名页面只建一个节点
            continue
        seen.add(name)
        names.append(name)

    created = 0
    for name in names:
        exists = db.execute(
            select(Category.id).where(
                Category.user_id == user_id,
                Category.target_id == target.id,
                Category.parent_id.is_(None),
                Category.name == name,
            ).limit(1)
        ).first()
        if exists:  # 手动建过同名（is_auto 不限）→ 跳过
            continue
        db.add(Category(name=name, parent_id=None, user_id=user_id,
                        target_id=target.id, is_auto=True))
        created += 1
    if created:
        db.flush()
    return {"created": created}
