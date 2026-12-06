import "@xyflow/react/dist/style.css";
import { Background, Controls, Handle, Position, ReactFlow, type Edge, type Node, type NodeProps } from "@xyflow/react";
import { useMemo } from "react";
import { StatusPill } from "@/design";
import { statusSpec, TONE_DOT } from "@/design/status";
import { cn } from "@/lib/cn";
import { dagEdges, layoutDag, NODE_H, NODE_W } from "@/lib/jobs";
import type { Task } from "@/lib/types";

type TaskNode = Node<{ task: Task; selected: boolean }, "task">;

function TaskCard({ data }: NodeProps<TaskNode>) {
  const { task, selected } = data;
  const tone = statusSpec(task.status).tone;
  return (
    <div
      className={cn(
        "relative rounded-md border bg-surface px-3 py-2",
        selected ? "border-fg-2" : "border-line-strong",
      )}
      style={{ width: NODE_W, height: NODE_H }}
    >
      <span aria-hidden className={cn("absolute top-0 bottom-0 left-0 w-0.5 rounded-l-md", TONE_DOT[tone])} />
      <Handle type="target" position={Position.Left} isConnectable={false} />
      <p className="num truncate text-xs text-fg-2">{task.skill}</p>
      <p className="truncate text-sm text-fg" title={task.description}>
        {task.description || task.type}
      </p>
      <div className="mt-1">
        <StatusPill status={task.status} className="text-xs" />
      </div>
      <Handle type="source" position={Position.Right} isConnectable={false} />
    </div>
  );
}

const NODE_TYPES = { task: TaskCard };

/** The plan as a graph, left to right. Click a step to read its result. */
export function JobGraph({
  tasks,
  selectedId,
  onSelect,
}: {
  tasks: Task[];
  selectedId: string | null;
  onSelect: (id: string | null) => void;
}) {
  const nodes = useMemo<TaskNode[]>(
    () =>
      layoutDag(tasks).map((p) => ({
        id: p.task.id,
        type: "task",
        position: { x: p.x, y: p.y },
        data: { task: p.task, selected: p.task.id === selectedId },
        draggable: false,
        selectable: true,
      })),
    [tasks, selectedId],
  );
  const edges = useMemo<Edge[]>(
    () => dagEdges(tasks).map((e) => ({ ...e, type: "smoothstep", animated: e.active })),
    [tasks],
  );
  return (
    <div className="h-[26rem] w-full" role="group" aria-label="Plan graph">
      <ReactFlow
        nodes={nodes}
        edges={edges}
        nodeTypes={NODE_TYPES}
        fitView
        fitViewOptions={{ padding: 0.15, maxZoom: 1 }}
        minZoom={0.3}
        nodesConnectable={false}
        elementsSelectable
        proOptions={{ hideAttribution: true }}
        onNodeClick={(_, node) => onSelect(node.id)}
        onPaneClick={() => onSelect(null)}
      >
        <Background gap={16} size={1} />
        <Controls showInteractive={false} />
      </ReactFlow>
    </div>
  );
}
