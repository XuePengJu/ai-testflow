"""categories 表补列迁移：target_id（站点节点关联）+ is_auto（页面自动派生标记）。

背景：分类树并入站点节点（方案 A+C）。分类可关联被测系统，TestTarget.id 为
12 位 hex 字符串 → target_id 用 VARCHAR(64)（与 test_targets.id 同型，INT 落不了库）。

做的事（幂等，可重复跑）：
1. 备份 categories 全表 → backup_20260929_categories
   （CREATE TABLE IF NOT EXISTS ... AS SELECT，仅 --apply 时执行）；
2. 补列：
   - MySQL 8：一条 ALTER 合并
     ALTER TABLE categories ADD COLUMN target_id VARCHAR(64) NULL, ADD INDEX idx_categories_target (target_id)
     ALTER TABLE categories ADD COLUMN is_auto TINYINT(1) NOT NULL DEFAULT 0
   - SQLite：逐条 ALTER + CREATE INDEX IF NOT EXISTS（方言自动选择）。

用法：
  cd ai-testflow && .venv/bin/python scripts/migrate_category_target.py            # DRY-RUN：只检查列、打印将执行的 ALTER
  cd ai-testflow && .venv/bin/python scripts/migrate_category_target.py --apply    # 真正执行（先备份）

连接按 .env（DB_TYPE=mysql → pymysql 127.0.0.1:3306 ai-testflow；默认 sqlite），
与 app/core/db.py 同一逻辑，无需重复配置。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import inspect as sa_inspect, text  # noqa: E402

from app.core.db import engine  # noqa: E402

BACKUP_TABLE = "backup_20260929_categories"

# MySQL 8：一条 ALTER 合并多列 + 索引
ALTERS_MYSQL = [
    ("ALTER TABLE categories ADD COLUMN target_id VARCHAR(64) NULL, "
     "ADD INDEX idx_categories_target (target_id)"),
    "ALTER TABLE categories ADD COLUMN is_auto TINYINT(1) NOT NULL DEFAULT 0",
]
# SQLite：ALTER 不支持一条多列；索引用 IF NOT EXISTS 幂等
ALTERS_SQLITE = [
    "ALTER TABLE categories ADD COLUMN target_id VARCHAR(64)",
    "ALTER TABLE categories ADD COLUMN is_auto BOOLEAN NOT NULL DEFAULT 0",
    "CREATE INDEX IF NOT EXISTS idx_categories_target ON categories (target_id)",
]


def main() -> None:
    apply = "--apply" in sys.argv
    insp = sa_inspect(engine)
    if not insp.has_table("categories"):
        print("categories 表不存在，无需迁移（首次 init_db 建表自带新列）")
        return

    cols = {c["name"] for c in insp.get_columns("categories")}
    missing_target = "target_id" not in cols
    missing_auto = "is_auto" not in cols
    print(f"方言={engine.dialect.name}  target_id 缺失={missing_target}  is_auto 缺失={missing_auto}")

    stmts: list[str] = []
    if engine.dialect.name == "mysql":
        if missing_target:
            stmts.append(ALTERS_MYSQL[0])
        if missing_auto:
            stmts.append(ALTERS_MYSQL[1])
    else:
        if missing_target:
            stmts.append(ALTERS_SQLITE[0])
            stmts.append(ALTERS_SQLITE[2])
        if missing_auto:
            stmts.append(ALTERS_SQLITE[1])

    if not stmts:
        print("列已齐备，无需迁移")
        return
    for s in stmts:
        print(f"[将执行] {s}")

    if not apply:
        print("DRY-RUN 结束（加 --apply 执行；执行前会先备份 categories 全表到 "
              f"{BACKUP_TABLE}）")
        return

    with engine.connect() as conn:
        conn.execute(text(
            f"CREATE TABLE IF NOT EXISTS {BACKUP_TABLE} AS SELECT * FROM categories"))
        conn.commit()
        print(f"[1/2] 备份完成：{BACKUP_TABLE}")
        for s in stmts:
            conn.execute(text(s))
        conn.commit()
    print("[2/2] 补列完成")


if __name__ == "__main__":
    main()
