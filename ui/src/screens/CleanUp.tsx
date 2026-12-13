import { useState, type ReactNode } from "react";
import { Link } from "react-router";

import { useCleanUp, useDelete, type CleanUp as Found, type Kept, type Run } from "../api/client";
import { Confirm } from "../components/Confirm";
import { Loaded } from "../components/Loaded";
import { Status } from "../components/Status";
import { count, short, when } from "../words";

type Pick = "older" | "beyond" | "failed" | "every" | "everything";

/** What is to be deleted: exactly what is listed, also while it is asked about and more comes in. */
interface Chosen {
  paths: string[];
  kept: Kept[];
  what: string;
  list: ReactNode;
}

const MOST = 100_000;
const ROWS = 200;

/** A number typed in a field, or null if it isn't one the server takes. */
const whole = (text: string): number | null => (/^\d+$/.test(text) && Number(text) <= MOST ? Number(text) : null);

export function CleanUp() {
  const [days, setDays] = useState("7");
  const [keep, setKeep] = useState("20");
  const query = useCleanUp(whole(days) ?? 7, whole(keep) ?? 20);
  return (
    <>
      <title>Clean up · otter-dev</title>
      <h1>Clean up</h1>
      <Loaded query={query}>{(found) => <Choices found={found} isOld={query.isPlaceholderData} {...{ days, setDays, keep, setKeep }} />}</Loaded>
    </>
  );
}

interface Props {
  found: Found;
  /** Whether it is the answer for the numbers as they were before. */
  isOld: boolean;
  days: string;
  setDays: (days: string) => void;
  keep: string;
  setKeep: (keep: string) => void;
}

function Choices({ found, isOld, days, setDays, keep, setKeep }: Props) {
  const [pick, setPick] = useState<Pick>("older");
  const [asked, setAsked] = useState<Chosen | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const removal = useDelete();

  const choose = (picked: Pick) => {
    setPick(picked);
    setAsked(null);
    setDone(null);
    removal.reset();
  };
  const isWrong = (pick === "older" && whole(days) === null) || (pick === "beyond" && whole(keep) === null);
  const chosen = asked ?? choice(found, pick);
  const option = (value: Pick, label: ReactNode, files: string | number | null) => (
    <div className="choice">
      <label>
        <input type="radio" name="pick" checked={pick === value} onChange={() => choose(value)} /> {label}
      </label>
      <span className="quiet">{files}</span>
    </div>
  );
  const number = (value: string, set: (value: string) => void, picked: Pick, label: string) => (
    <input
      type="number"
      min={0}
      max={MOST}
      aria-label={label}
      value={value}
      onFocus={() => pick !== picked && choose(picked)}
      onChange={(event) => {
        set(event.target.value);
        choose(picked);
      }}
    />
  );
  const remove = () =>
    removal.mutate(chosen.paths, {
      onSuccess: ({ count: deleted, kept }) => {
        setAsked(null);
        const gone = pick === "everything" ? count(deleted, "file") : count(deleted, "run");
        setDone(`Deleted ${gone}.${kept.length > 0 ? ` Not deleted: ${kept.map(({ path, reason }) => `${path} (${reason})`).join(", ")}.` : ""}`);
      },
    });

  return (
    <>
      {done !== null && (
        <p className="done" role="status">
          {done}
        </p>
      )}
      <div className="choices" role="radiogroup" aria-label="What to delete">
        {option("older", <>Runs older than {number(days, setDays, "older", "Days")} days</>, whole(days) === null ? null : found.older.paths.length)}
        {option("beyond", <>All but the newest {number(keep, setKeep, "beyond", "Runs to keep")} runs</>, whole(keep) === null ? null : found.beyond.paths.length)}
        {option("failed", "Runs that failed", found.failed.paths.length)}
        {option("every", "Every run", found.every.paths.length)}
        {option(
          "everything",
          "Everything: scenarios, components, actions, runs and scratch",
          count(found.everything.folders.reduce((sum, { paths }) => sum + paths.length, 0), "file"),
        )}
      </div>
      {isWrong ? (
        <p className="quiet">Give a whole number, from 0 to {MOST.toLocaleString()}.</p>
      ) : (
        <>
          <h2>{chosen.paths.length > 0 ? "What would be deleted" : "Nothing to delete"}</h2>
          {chosen.list}
          {chosen.kept.length > 0 && (
            <details className="kept" open>
              <summary>{count(chosen.kept.length, "file")} would be kept</summary>
              <ul className="plain">
                {chosen.kept.map(({ path, reason }) => (
                  <li key={path}>
                    <span className="code">{path}</span> <span className="quiet">{reason}</span>
                  </li>
                ))}
              </ul>
            </details>
          )}
          {chosen.paths.length > 0 && (
            <div className="foot">
              <Confirm
                what={chosen.what}
                asking={asked !== null}
                onAsk={(asking) => {
                  setAsked(asking ? chosen : null);
                  setDone(null);
                  removal.reset();
                }}
                onYes={remove}
                removal={removal}
                disabled={isOld && asked === null ? "Still looking" : undefined}
              />
            </div>
          )}
        </>
      )}
    </>
  );
}

function choice(found: Found, pick: Pick): Chosen {
  if (pick === "everything") {
    const { folders, kept } = found.everything;
    const paths = folders.flatMap((folder) => folder.paths);
    return { paths, kept, what: count(paths.length, "file"), list: folders.length > 0 && <Folders folders={folders} /> };
  }
  const { paths, kept } = found[pick];
  const chosen = new Set(paths);
  const runs = found.runs.filter((run) => chosen.has(run.path));
  return { paths, kept, what: count(paths.length, "run"), list: runs.length > 0 && <RunList runs={runs} /> };
}

function RunList({ runs }: { runs: Run[] }) {
  const [shown, setShown] = useState(ROWS);
  return (
    <div className="deleting">
      {runs.slice(0, shown).map((run) => (
        <div className="deleting-run" key={run.id}>
          <Link className="code" to={`/runs/${short(run.id)}`}>
            {short(run.id)}
          </Link>
          <span>{run.scenario ?? "–"}</span>
          <Status run={run} />
          <span className="quiet right">{when(run.started_at)}</span>
        </div>
      ))}
      {runs.length > shown && (
        <button type="button" className="link" onClick={() => setShown(shown + 5 * ROWS)}>
          show more ({count(runs.length - shown, "other run")})
        </button>
      )}
    </div>
  );
}

function Folders({ folders }: { folders: Found["everything"]["folders"] }) {
  return (
    <div className="deleting">
      {folders.map(({ path, paths }) => (
        <details key={path}>
          <summary>
            <b>{paths.length.toLocaleString()}</b> in <span className="code">{path}/</span>
          </summary>
          <ul className="plain code">
            {paths.map((each) => (
              <li key={each}>{each.slice(path.length + 1)}</li>
            ))}
          </ul>
        </details>
      ))}
    </div>
  );
}
