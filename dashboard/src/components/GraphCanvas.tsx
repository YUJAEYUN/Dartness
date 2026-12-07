import {
  Background, Controls, Handle, MarkerType, Position, ReactFlow,
  type Edge, type Node, type NodeProps, type XYPosition,
} from "@xyflow/react";
import { CircleDot } from "lucide-react";
import "@xyflow/react/dist/style.css";
import "./graph.css";

export type GraphPoint = {
  id: string;
  title: string;
  caption: string;
  tone: "ready" | "partial" | "failed" | "missing";
  position: XYPosition;
};
export type GraphLink = { from: string; to: string };
type DisplayNode = Node<{
  point: GraphPoint;
  active: boolean;
  select: (id: string) => void;
}, "card">;

const positions = [Position.Top, Position.Right, Position.Bottom, Position.Left];

function GraphCard({ data }: NodeProps<DisplayNode>) {
  const { point, active, select } = data;
  return (
    <>
      {positions.map(side => (
        <Handle key={side} type="target" position={side} id={side} isConnectable={false} />
      ))}
      {positions.map(side => (
        <Handle key={side} type="source" position={side} id={side} isConnectable={false} />
      ))}
      <button
        type="button" className={`graph-card tone-${point.tone} nodrag nopan`}
        aria-pressed={active} onClick={event => { event.stopPropagation(); select(point.id); }}
      >
        <span><CircleDot size={12} />{point.caption}</span>
        <strong>{point.title}</strong>
      </button>
    </>
  );
}

const nodeTypes = { card: GraphCard };

function direction(from: XYPosition, to: XYPosition) {
  const x = to.x - from.x, y = to.y - from.y;
  return Math.abs(x) >= Math.abs(y)
    ? x >= 0 ? [Position.Right, Position.Left] : [Position.Left, Position.Right]
    : y >= 0 ? [Position.Bottom, Position.Top] : [Position.Top, Position.Bottom];
}

export function GraphCanvas({ label, points, links, selected, select, observed = false }: {
  label: string;
  points: GraphPoint[];
  links: GraphLink[];
  selected: string;
  select: (id: string) => void;
  observed?: boolean;
}) {
  const nodes: DisplayNode[] = points.map(point => ({
    id: point.id, position: point.position, type: "card", width: 176, height: 68,
    data: { point, active: selected === point.id, select },
  }));
  const byId = new Map(points.map(point => [point.id, point]));
  const edges: Edge[] = links.map(({ from, to }) => {
    const one = byId.get(from)!, two = byId.get(to)!;
    const [sourceHandle, targetHandle] = direction(one.position, two.position);
    return {
      id: `${from}-${to}`, source: from, target: to, sourceHandle, targetHandle,
      type: "smoothstep", className: `${observed ? "observed" : "structure"}${from === selected || to === selected ? " active-edge" : ""}`,
      markerEnd: observed ? undefined : { type: MarkerType.ArrowClosed, color: "#9ca6cc" },
    };
  });
  return (
    <div className="graph-canvas" role="group" aria-label={label}>
      <ReactFlow<DisplayNode>
        nodes={nodes} edges={edges} nodeTypes={nodeTypes}
        onNodeClick={(_event, node) => select(node.id)}
        nodesDraggable={false} nodesConnectable={false} nodesFocusable={false}
        edgesFocusable={false} elementsSelectable={false} forceColorMode="dark"
        zoomOnScroll={false} panOnScroll={false} minZoom={0.22} maxZoom={1.8}
        fitView fitViewOptions={{ padding: "24px", maxZoom: 1 }}
        proOptions={{ hideAttribution: true }}
        ariaLabelConfig={{ "controls.ariaLabel": "그래프 조작", "controls.zoomIn.ariaLabel": "확대", "controls.zoomOut.ariaLabel": "축소", "controls.fitView.ariaLabel": "전체 보기" }}
      >
        <Background color="#30344f" gap={22} size={1.1} />
        <Controls showInteractive={false} fitViewOptions={{ padding: "24px", maxZoom: 1 }} />
      </ReactFlow>
    </div>
  );
}
