import { memo, useMemo, useState } from "react";

import type { Failure, Following, Logged, Setup } from "../api/client";
import { isShown, LEVELS, stages, type Entry, type Level, type Stage } from "../timeline";
import { clock, count, duration } from "../words";
import { ActionLine } from "./SetupView";
import { Value } from "./Value";

/** With more entries than twice this, a stage shows this many of the first and of the last. */
const ENDS = 300;

export function Timeline({ following, setup }: { following: Following; setup: Setup | null }) {
  const [least, setLeast] = useState<Level>("DEBUG");
  const found = useMemo(() => stages(following.lines), [following.lines]);
  const hasLogs = useMemo(() => following.lines.some((line) => line.kind === "log"), [following.lines]);
  return (
    <>
      <div className="heading">
        <h2>What happened</h2>
        {hasLogs && (
          <label>
            Logs from{" "}
            <select value={least} onChange={(event) => setLeast(event.target.value as Level)}>
              {LEVELS.map((level) => (
                <option key={level}>{level}</option>
              ))}
            </select>
          </label>
        )}
      </div>
      {found.map((stage, index) => (
        <StageView key={`${stage.kind} ${stage.number}`} stage={stage} setup={setup} least={least} going={!following.over && index === found.length - 1} />
      ))}
      {found.length === 0 && following.over && <p className="quiet">Nothing was recorded but the setup.</p>}
    </>
  );
}

function StageView({ stage, setup, least, going }: { stage: Stage; setup: Setup | null; least: Level; going: boolean }) {
  const action = stage.number !== null ? setup?.actions[stage.number - 1] : undefined;
  const entries = useMemo(() => stage.entries.filter((entry) => entry.kind !== "log" || isShown(entry, least)), [stage, least]);
  const { result } = stage;
  return (
    <section className={stage.failed ? "stage stage-failed" : "stage"}>
      <header>
        {stage.kind === "action" ? (
          <>
            <span className="quiet">{stage.number}</span> {action ? <ActionLine action={action} /> : "action"}
          </>
        ) : (
          <span className="quiet">{stage.kind === "build" ? "Building the components" : "Closing the components"}</span>
        )}
        <span className="quiet right">
          {result && result.items > 0 && `${count(result.items, "item")} · `}
          {result ? duration(Number(result.duration_seconds)) : stage.kind === "action" && going && "going on…"}
        </span>
      </header>
      <Entries entries={entries} />
      {result && (
        <div className="entry entry-result">
          <span className="label">returned</span>
          <Shown value={result.value} repr={result.repr} />
        </div>
      )}
    </section>
  );
}

function Entries({ entries }: { entries: Entry[] }) {
  const [first, setFirst] = useState(ENDS);
  const hidden = entries.length - first - ENDS;
  if (hidden <= 0) return entries.map((entry, index) => <EntryView key={index} entry={entry} />);
  const last = entries.length - ENDS;
  return (
    <>
      {entries.slice(0, first).map((entry, index) => (
        <EntryView key={index} entry={entry} />
      ))}
      <button type="button" className="link gap" onClick={() => setFirst(first + 5 * ENDS)}>
        {count(hidden, "entry", "entries")} not shown; show more
      </button>
      {entries.slice(last).map((entry, index) => (
        <EntryView key={last + index} entry={entry} />
      ))}
    </>
  );
}

const EntryView = memo(function EntryView({ entry }: { entry: Entry }) {
  if (entry.kind === "log") return <LogView log={entry} />;
  if (entry.kind === "error") return <FailureView failure={entry} />;
  return (
    <div className="entry">
      <time title={entry.at}>{clock(entry.at)}</time>
      <Shown value={entry.value} repr={entry.repr} />
    </div>
  );
});

function Shown({ value, repr }: { value: unknown; repr: string | null | undefined }) {
  return repr != null ? (
    <span className="v-repr" title="It has no JSON form; this is its repr.">
      {repr}
    </span>
  ) : (
    <Value value={value} />
  );
}

function LogView({ log }: { log: Logged }) {
  return (
    <div className={`entry entry-log level-${log.level.toLowerCase()}`}>
      <time title={log.at}>{clock(log.at)}</time>
      <span className="label">{log.level}</span>
      <div>
        <span className="quiet code">{log.logger}</span> <span className="message">{log.message}</span>
        {log.traceback != null && <Traceback text={log.traceback} />}
      </div>
    </div>
  );
}

function FailureView({ failure }: { failure: Failure }) {
  return (
    <div className="entry entry-error">
      <span className="label">error</span>
      <div>
        {failure.id != null && <span className="quiet">{failure.during === "build" ? "building" : "closing"} {failure.id}: </span>}
        <b className="code">{failure.type}</b>: <span className="message">{failure.message}</span>
        {failure.traceback != null && <Traceback text={failure.traceback} />}
      </div>
    </div>
  );
}

function Traceback({ text }: { text: string }) {
  return (
    <details>
      <summary>traceback</summary>
      <pre>{text}</pre>
    </details>
  );
}
