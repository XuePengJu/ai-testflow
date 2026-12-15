/**
 * 移动端任务详情弹窗：薄壳包住公共主体 TaskDetailContent。
 * 桌面端「查看用例」已改为独立整页 TaskDetailPage（见 TaskDetailPage.tsx / App.tsx）。
 */
import { useTaskStore } from "../../store/taskStore";
import TaskDetailContent from "./TaskDetailContent";

export default function TaskDetailDrawer() {
  const drawerTaskId = useTaskStore((s) => s.drawerTaskId);
  const closeDetail = useTaskStore((s) => s.closeDetail);
  if (!drawerTaskId) return null;
  return (
    <div className="drawer-mask show" onClick={closeDetail}>
      <div className="task-drawer show" onClick={(e) => e.stopPropagation()}>
        <TaskDetailContent variant="drawer" onBack={closeDetail} />
      </div>
    </div>
  );
}
