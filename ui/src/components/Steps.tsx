import { memo, useMemo, useState, type ReactNode } from "react";

import type { Failure, Following, Logged, SetupAction } from "../api/client";
import { asData, isShown, LEVELS, stages, type Entry, type Level, type Stage } from "../timeline";
import { clock, count, duration } from "../words";
import { PartLink, pointing } from "./PartLink";
import { Value } from "./Value";

/** With more entries than twice this, a step shows this many of the first and of the last. */
const ENDS = 300;

interface Props {
  /** The scenario's actions; null if a run doesn't say what they were. */
  actions: SetupAction[] | null;
  /** What happened, if there is a run to show beside them. */
  following: Following | null;
  /** Said beside the heading: which run it is. */
  children?: ReactNode;
}

/** What a scenario does, step by step, and what came of each in a run. */
export function Steps({ actions, following, children }: Props) {
  const [least, setLeast] = useState<Level>("DEBUG");
  const lines = following?.lines;
  const found = useMemo(() => stages(lines ?? []), [lines]);
  const hasLogs = useMemo(() => lines?.some((line) => line.kind === "log") ?? false, [lines]);
  const taken = new Map(found.flatMap((stage) => (stage.number !== null ? [[stage.number, stage]] : [])));
  const last = found.at(-1);
  const over = following?.over ?? true;
  const numbers = actions ? actions.map((_, index) => index + 1) : [...taken.keys()];
  return (
    <>
      <div className="heading">
        <h2>
          Steps {children}
        </h2>
        {hasLogs && (
          <label className="quiet">
            Logs from{" "}
            <select value={least} onChange={(event) => setLeast(event.target.value as Level)}>
              {LEVELS.map((level) => (
                <option key={level}>{level}</option>
              ))}
            </select>
          </label>
        )}
      </div>
      <div className="list">
        {found.map((stage, index) => stage.kind === "build" && <Around key={index} stage={stage} least={least} />)}
        {numbers.map((number) => (
          <Step
            key={number}
            number={number}
            action={actions?.[number - 1]}
            stage={taken.get(number)}
            least={least}
            state={following === null ? "none" : taken.has(number) ? (over ? "ended" : last?.number === number ? "going" : "taken") : over ? "missed" : "none"}
          />
        ))}
        {found.map((stage, index) => stage.kind === "close" && <Around key={index} stage={stage} least={least} />)}
      </div>
      {numbers.length === 0 && <p className="quiet">None: it only builds its parts.</p>}
    </>
  );
}

interface StepProps {
  number: number;
  action: SetupAction | undefined;
  stage: Stage | undefined;
  least: Level;
  /** `missed`: the run ended before it. `ended`: the run has. `none`: there is nothing to say, or not yet. */
  state: "none" | "going" | "taken" | "ended" | "missed";
}

function Step({ number, action, stage, least, state }: StepProps) {
  const result = stage?.result;
  const items = result ? Number(result.items) : 0;
  return (
    <section className={stage?.failed ? "step step-failed" : "step"} {...(action && pointing(action.target))}>
      <span className="quiet">{number}</span>
      <div>
        <div className="call">
          {action ? <Call action={action} /> : <span className="quiet">an action</span>}
          <span className="quiet right">
            {items > 0 && `${count(items, "item")} · `}
            {result && duration(Number(result.duration_seconds))}
            {state === "going" && !result && "going on…"}
          </span>
        </div>
        {action?.note != null && (
          <Row label="note">
            <span className="note">{action.note}</span>
          </Row>
        )}
        {stage && <Entries stage={stage} least={least} />}
        {result && (
          <Row label="returned">{result.value === null && result.repr == null ? <span className="quiet">nothing</span> : <Shown value={result.value} repr={result.repr} />}</Row>
        )}
        {(state === "missed" || (state === "ended" && !result && !stage?.failed)) && (
          <Row label="">
            <span className="quiet">{state === "missed" ? "not reached" : "didn't finish"}</span>
          </Row>
        )}
      </div>
    </section>
  );
}

function Call({ action }: { action: SetupAction }) {
  const args = action.args as object;
  return (
    <span className="call-what">
      <span className="code">
        <PartLink id={action.target} />.{action.call}
      </span>{" "}
      {Object.keys(args).length > 0 && <Value value={args} tags />}
      {action.file !== null && <span className="file">{action.file}</span>}
    </span>
  );
}

/** What happened before the first step, or after the last. */
function Around({ stage, least }: { stage: Stage; least: Level }) {
  return (
    <section className={stage.failed ? "step step-failed" : "step"}>
      <span />
      <div>
        <span className="quiet">{stage.kind === "build" ? "Building the parts" : "Closing the parts"}</span>
        <Entries stage={stage} least={least} />
      </div>
    </section>
  );
}

function Entries({ stage, least }: { stage: Stage; least: Level }) {
  const [first, setFirst] = useState(ENDS);
  const entries = useMemo(() => stage.entries.filter((entry) => entry.kind !== "log" || isShown(entry, least)), [stage, least]);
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
    <Row label="item" at={entry.at}>
      <Shown value={entry.value} repr={entry.repr} />
    </Row>
  );
});

function Row({ label, at, kind = "", children }: { label: string; at?: string; kind?: string; children: ReactNode }) {
  return (
    <div className={`row ${kind}`}>
      <span className="label">{label}</span>
      <div>{children}</div>
      {at !== undefined && <time title={at}>{clock(at)}</time>}
    </div>
  );
}

function Shown({ value, repr }: { value: unknown; repr: string | null | undefined }) {
  return repr != null ? (
    <span className="v-repr" title="It has no JSON form; this is its repr.">
      {repr}
    </span>
  ) : (
    <Value value={value} open={0} />
  );
}

/** Info and debug logs are called that; the level of any other is worth saying. */
function LogView({ log }: { log: Logged }) {
  const data = useMemo(() => asData(log.message), [log.message]);
  return (
    <Row label={log.level === "INFO" ? "log" : log.level.toLowerCase()} at={log.at} kind={`level-${log.level.toLowerCase()}`}>
      <span className="quiet code">{log.logger}</span> {data ? <Value value={data} open={0} /> : <span className="message">{log.message}</span>}
      {log.traceback != null && <Traceback text={log.traceback} />}
    </Row>
  );
}

function FailureView({ failure }: { failure: Failure }) {
  return (
    <Row label="error" kind="row-error">
      {failure.id != null && (
        <span className="quiet">
          {failure.during === "build" ? "building" : "closing"} <PartLink id={failure.id} />:{" "}
        </span>
      )}
      <b className="code">{failure.type}</b>: <span className="message">{failure.message}</span>
      {failure.traceback != null && <Traceback text={failure.traceback} />}
    </Row>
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
