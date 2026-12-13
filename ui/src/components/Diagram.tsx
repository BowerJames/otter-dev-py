import dagre from "@dagrejs/dagre";
import {
  Background,
  BaseEdge,
  Controls,
  Handle,
  MarkerType,
  Position,
  ReactFlow,
  type Edge,
  type EdgeProps,
  type Node,
  type NodeProps,
} from "@xyflow/react";
import { useMemo } from "react";

import type { Setup } from "../api/client";

const WIDTH = 230;
const HEIGHT = 64;

interface Point {
  x: number;
  y: number;
}

type Route = Edge<{ points: Point[] }, "route">;
type Shown = Node<{ id: string; factory: string; actions: number[] }, "component">;

/** The components and which use which: an arrow goes from a component to one that it uses by its id. */
export function Diagram({ setup, onSelect }: { setup: Setup; onSelect: (id: string) => void }) {
  const { nodes, edges, height } = useMemo(() => arrange(setup), [setup]);
  return (
    <div className="diagram" style={{ height }}>
      <ReactFlow
        nodes={nodes}
        edges={edges}
        nodeTypes={KINDS}
        edgeTypes={ROUTES}
        onNodeClick={(_, node) => onSelect(node.id)}
        fitView
        fitViewOptions={{ maxZoom: 1, padding: 0.1 }}
        minZoom={0.2}
        nodesDraggable={false}
        nodesConnectable={false}
        edgesFocusable={false}
        preventScrolling={false}
        zoomOnScroll={false}
      >
        <Background />
        <Controls showInteractive={false} />
      </ReactFlow>
    </div>
  );
}

function ComponentNode({ data }: NodeProps<Shown>) {
  return (
    <div className="node">
      <Handle type="target" position={Position.Left} />
      <div>
        <b>{data.id}</b>
        {data.actions.length > 0 && (
          <span className="quiet" title="The actions that act on it">
            {" "}
            ← {data.actions.length > 4 ? `${data.actions.length} actions` : `${data.actions.length > 1 ? "actions" : "action"} ${data.actions.join(", ")}`}
          </span>
        )}
      </div>
      <div className="factory" title={data.factory}>
        {data.factory}
      </div>
      <Handle type="source" position={Position.Right} />
    </div>
  );
}

/** An edge along the points it was given, which lead around the components in between. */
function RouteEdge({ id, data, markerEnd }: EdgeProps<Route>) {
  return <BaseEdge id={id} path={curve(data?.points ?? [])} {...(markerEnd !== undefined && { markerEnd })} />;
}

/** A line through `points` with its corners rounded off. */
function curve(points: Point[]): string {
  const [first, ...rest] = points;
  if (!first) return "";
  const last = rest.pop() ?? first;
  let path = `M ${first.x} ${first.y}`;
  rest.forEach((point, index) => {
    const next = rest[index + 1];
    const to = next ? { x: (point.x + next.x) / 2, y: (point.y + next.y) / 2 } : last;
    path += ` Q ${point.x} ${point.y} ${to.x} ${to.y}`;
  });
  return rest.length > 0 ? path : `${path} L ${last.x} ${last.y}`;
}

const KINDS = { component: ComponentNode };
const ROUTES = { route: RouteEdge };

export function arrange(setup: Setup): { nodes: Shown[]; edges: Route[]; height: number } {
  const graph = new dagre.graphlib.Graph().setGraph({ rankdir: "LR", nodesep: 24, edgesep: 24, ranksep: 70 }).setDefaultEdgeLabel(() => ({}));
  for (const { id } of setup.components) graph.setNode(id, { width: WIDTH, height: HEIGHT });
  const links = setup.components.flatMap(({ id, uses }) => uses.map((used) => ({ source: id, target: used })));
  for (const { source, target } of links) graph.setEdge(source, target);
  dagre.layout(graph);
  const edges = links.map(
    ({ source, target }): Route => ({
      id: `${source} ${target}`,
      type: "route",
      source,
      target,
      data: { points: graph.edge(source, target).points },
      markerEnd: { type: MarkerType.ArrowClosed },
    }),
  );
  const nodes = setup.components.map(({ id, factory }): Shown => {
    const { x, y } = graph.node(id);
    const actions = setup.actions.flatMap((action, index) => (action.target === id ? [index + 1] : []));
    return {
      id,
      type: "component",
      position: { x: x - WIDTH / 2, y: y - HEIGHT / 2 },
      data: { id, factory, actions },
      width: WIDTH,
      height: HEIGHT,
    };
  });
  const lowest = Math.max(...nodes.map(({ position }) => position.y + HEIGHT));
  return { nodes, edges, height: Math.min(Math.max(lowest + 60, 150), 480) };
}
