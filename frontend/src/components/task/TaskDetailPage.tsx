/**
 * 任务详情独立整页：顶栏固定（返回/标题/版本/状态/meta）+ Tab 固定 + 正文占满剩余高度各自滚动
 * + 底部固定操作栏；复用公共主体 TaskDetailContent，最大化用例表格显示区域。
 */
import { useTaskStore } from "../../store/taskStore";
import TaskDetailContent from "./TaskDetailContent";

interface Props {
  /** 返回来源视图（同时关闭详情状态） */
  onBack: () => void;
  /** V5.14 专注布局：左上角 ☰ 打开全局导航浮层 */
  onOpenNav?: () => void;
}

export default function TaskDetailPage({ onBack, onOpenNav }: Props) {
  const drawerTaskId = useTaskStore((s) => s.drawerTaskId);
  if (!drawerTaskId) {
    return (
      <div className="task-page">
        <div className="drawer-empty" style={{ margin: "auto" }}>加载任务详情…</div>
      </div>
    );
  }
  return (
    <div className="task-page">
      <TaskDetailContent variant="page" onBack={onBack} onOpenNav={onOpenNav} />
    </div>
  );
}
