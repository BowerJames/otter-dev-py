import type { UseMutationResult } from "@tanstack/react-query";

import { Refused, useProject, useStop, type Run, type Started } from "../api/client";

interface Props {
  label: "Run" | "Rerun";
  title: string;
  start: UseMutationResult<Started, Error, void>;
  onStarted: (id: string) => void;
  /** Why it can't be started, if it can't. */
  disabled: string | undefined;
  /** The run to stop, while there is one: then the button does that. */
  going: Run | undefined;
}

/** The button that starts a run, or stops the one that was started here. */
export function Start({ label, title, start, onStarted, disabled, going }: Props) {
  const { data: project } = useProject();
  if (going) return <Stop key={going.id} run={going} />;
  const why = project?.recording === false ? "Recording is off, so there would be nothing to show" : disabled;
  return (
    <button
      type="button"
      className="button button-go"
      title={why ?? title}
      disabled={why !== undefined || start.isPending}
      onClick={() => start.mutate(undefined, { onSuccess: ({ id }) => onStarted(id) })}
    >
      {start.isPending ? "Starting…" : label}
    </button>
  );
}

function Stop({ run }: { run: Run }) {
  const stop = useStop(run);
  const isAsked = stop.isSuccess || stop.isPending;
  return (
    <span className="confirm">
      {isAsked && <span className="quiet">Stopping…</span>}
      <button
        type="button"
        className="button button-ask"
        title={isAsked ? "It is closing what it built. This stops that too." : "As Ctrl-C does: it closes what it built, then ends"}
        onClick={() => stop.mutate()}
      >
        {isAsked ? "Stop now" : "Stop"}
      </button>
    </span>
  );
}

/** Why a run didn't start, in the command's own words. */
export function NotStarted({ start }: { start: UseMutationResult<Started, Error, void> }) {
  if (!start.isError) return null;
  return (
    <p className="problem" role="alert">
      {start.error instanceof Refused ? `Not started: ${start.error.message}` : "The server didn't answer. Is otter-dev ui still running?"}
    </p>
  );
}
