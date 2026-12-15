"""任务分类（多级树，用户隔离）数据模型。"""
from datetime import datetime

from app.core.utils import utcnow

from sqlalchemy import String, Integer, DateTime, ForeignKey, Boolean
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class Category(Base):
    """自定义任务分类节点，parent_id 构成树；user_id 隔离，各用户独立分类树。

    站点节点（方案 A+C）：
    - target_id 关联被测系统 TestTarget.id（12 位 hex 字符串 → VARCHAR(64) 同型）；
      站点本身不落库（前端虚拟渲染），站点下的一级子分类 = target_id=X 且 parent_id IS NULL
    - is_auto=True 表示由 pages_json 爬取结果自动派生的页面节点（见 page_category_sync）
    """
    __tablename__ = "categories"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    parent_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    user_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    target_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    is_auto: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    sort: Mapped[int | None] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=utcnow)
