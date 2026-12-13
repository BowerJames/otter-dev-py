import type { Run } from "../api/client";

/** A run without an end is either going on or died; after a while it can only have died. */
export function Status({ run }: { run: Run }) {
  if (run.status === "running" && !run.may_be_running) {
    return (
      <span className="status status-none" title="It has no end, and started too long ago to be taken as still going.">
        no end
      </span>
    );
  }
  return <span className={`status status-${run.status}`}>{run.status}</span>;
}
