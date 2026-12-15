"""存量被测系统（test_targets）同址重复合并脚本。

背景：历史版本对同一 URL 反复提交 explore/e2e 任务会重复创建 target（无去重归并）；
新代码（app/api/tasks.py create_task）已按「规范化 base_url」自动归并，
本脚本负责一次性合并存量重复行。

合并规则（按 (user_id, 规范化 base_url) 分组，组内 >1 即重复）：
- canonical 优先选「有凭据的」，否则 created_at 最早的（不改任何 target 的 name）；
- 把重复 target 的 tasks.target_id 重指向 canonical，删除重复 target 行。

安全机制：
- **默认 DRY-RUN**：只打印合并报告表格，不写库；
- 传 --apply 才真正执行，执行前先把 test_targets / tasks 全表备份到
  backup_20260929_targets / backup_20260929_tasks_target（幂等，IF NOT EXISTS）。

幂等：合并完再跑一次报告为空，可重复执行。

用法：
  cd ai-testflow && .venv/bin/python scripts/merge_targets.py            # DRY-RUN 看报告
  cd ai-testflow && .venv/bin/python scripts/merge_targets.py --apply    # 真正执行
  （注意：本地开发库已有重复数据仅供核对报告，确认前不要轻率 --apply）
"""
import argparse
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select, text, update  # noqa: E402

from app.api.tasks import normalize_base_url  # noqa: E402
from app.core.db import SessionLocal, engine  # noqa: E402
from app.models.automation import TestTarget  # noqa: E402
from app.models.task import Task  # noqa: E402

BACKUP_TARGETS_TABLE = "backup_20260929_targets"
BACKUP_TASKS_TABLE = "backup_20260929_tasks_target"


def collect_dup_groups(db) -> dict[tuple, list[TestTarget]]:
    """按 (user_id, 规范化 base_url) 分组，返回组内成员 >1 的重复组。

    规范化在 Python 内完成（app.api.tasks.normalize_base_url），不进 SQL。
    base_url 为空的脏行不参与分组（无从判断同址）。
    """
    targets = db.execute(
        select(TestTarget).order_by(TestTarget.created_at.asc(), TestTarget.id.asc())
    ).scalars().all()
    groups: dict[tuple, list[TestTarget]] = {}
    for t in targets:
        if not (t.base_url or "").strip():
            continue
        groups.setdefault((t.user_id, normalize_base_url(t.base_url)), []).append(t)
    return {k: v for k, v in groups.items() if len(v) > 1}


def pick_canonical(group: list[TestTarget]) -> TestTarget:
    """canonical 选择：优先「有凭据的」，否则 created_at 最早（id 兜底保证排序稳定）。"""
    return sorted(
        group,
        key=lambda t: (
            not (t.username_enc or t.password_enc),  # False（有凭据）排前
            t.created_at or datetime.max,
            t.id,
        ),
    )[0]


def count_affected_tasks(db, dups: list[TestTarget]) -> int:
    """统计挂在重复 target 上、将被重指向 canonical 的任务数。"""
    if not dups:
        return 0
    return db.execute(
        select(Task.id).where(Task.target_id.in_([d.id for d in dups]))
    ).scalars().all().__len__()


def print_report(db, groups: dict[tuple, list[TestTarget]]) -> int:
    """打印合并报告表格，返回受影响（重指向）任务总数。"""
    if not groups:
        print("未发现重复合并组，无需操作。")
        return 0
    header = f"{'#':<4}{'user_id':<10}{'base_url':<48}{'canonical':<14}{'merge(重复行)':<30}{'tasks':>6}"
    print(header)
    print("-" * len(header))
    total_tasks = 0
    for i, (key, group) in enumerate(sorted(groups.items()), start=1):
        canonical = pick_canonical(group)
        dups = [t for t in group if t.id != canonical.id]
        moved = count_affected_tasks(db, dups)
        total_tasks += moved
        print(
            f"{i:<4}{str(key[0] if key[0] is not None else '-'):<10}"
            f"{(key[1] or '')[:46]:<48}{canonical.id:<14}"
            f"{','.join(d.id for d in dups)[:28]:<30}{moved:>6}"
        )
    print(f"\n共 {len(groups)} 组重复，{total_tasks} 个任务的 target_id 将被重指向 canonical。")
    return total_tasks


def apply_merge(db, groups: dict[tuple, list[TestTarget]]) -> None:
    """执行合并：tasks.target_id 重指向 canonical，删除重复 target 行。逐组 commit。"""
    for _key, group in groups.items():
        canonical = pick_canonical(group)
        dups = [t for t in group if t.id != canonical.id]
        for d in dups:
            db.execute(
                update(Task).where(Task.target_id == d.id).values(target_id=canonical.id)
            )
            db.delete(d)
        db.commit()


def main() -> None:
    ap = argparse.ArgumentParser(description="合并同址重复的被测系统（默认 DRY-RUN）")
    ap.add_argument("--apply", action="store_true", help="真正执行合并（默认只打印报告）")
    args = ap.parse_args()

    db = SessionLocal()
    try:
        groups = collect_dup_groups(db)
        print_report(db, groups)
        if not args.apply:
            print("\nDRY-RUN：未修改任何数据。核对报告后加 --apply 执行。")
            return
        if not groups:
            return
        # 执行前备份（幂等：IF NOT EXISTS，重复执行不会覆盖已有备份）
        with engine.connect() as conn:
            conn.execute(text(
                f"CREATE TABLE IF NOT EXISTS {BACKUP_TARGETS_TABLE} AS SELECT * FROM test_targets"))
            conn.execute(text(
                f"CREATE TABLE IF NOT EXISTS {BACKUP_TASKS_TABLE} AS SELECT * FROM tasks"))
            conn.commit()
        print(f"备份完成：{BACKUP_TARGETS_TABLE} / {BACKUP_TASKS_TABLE}")
        apply_merge(db, groups)
        print("合并完成。")
    finally:
        db.close()


if __name__ == "__main__":
    main()
