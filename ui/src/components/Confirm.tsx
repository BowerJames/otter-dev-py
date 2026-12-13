import type { UseMutationResult } from "@tanstack/react-query";

import { Refused, type Deleted } from "../api/client";

interface Props {
  /** What is deleted, in words. */
  what: string;
  asking: boolean;
  onAsk: (asking: boolean) => void;
  onYes: () => void;
  removal: UseMutationResult<Deleted, Error, string[]>;
  /** Why it can't be, if it can't. */
  disabled: string | undefined;
}

/** A button that deletes, after asking once in its own place. The answer at hand is no. */
export function Confirm({ what, asking, onAsk, onYes, removal, disabled }: Props) {
  if (!asking) {
    return (
      <span key="button" className="confirm">
        {removal.isError && <Failed error={removal.error} />}
        <button type="button" className="button button-ask" disabled={disabled !== undefined} title={disabled} onClick={() => onAsk(true)}>
          Delete {what}…
        </button>
      </span>
    );
  }
  return (
    <span key="question" className="confirm" role="group" aria-label={`Delete ${what}?`} onKeyDown={(event) => event.key === "Escape" && onAsk(false)}>
      {removal.isError ? <Failed error={removal.error} /> : <b>Delete {what}? This can't be undone.</b>}
      <button type="button" className="button" autoFocus onClick={() => onAsk(false)}>
        Cancel
      </button>
      <button type="button" className="button button-delete" disabled={removal.isPending} onClick={onYes}>
        {removal.isPending ? "Deleting…" : `Delete ${what}`}
      </button>
    </span>
  );
}

const Failed = ({ error }: { error: Error }) => (
  <span className="problem" role="alert">
    {error instanceof Refused ? error.message : "The server didn't answer, so it may not have been deleted."}
  </span>
);
