import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router";

import { rerunAddress, useDelete, useLines, useRun, useStart, type RunDetail } from "../api/client";
import { Confirm } from "../components/Confirm";
import { Loaded } from "../components/Loaded";
import { Parts } from "../components/Parts";
import { RunTable, seconds } from "../components/RunTable";
import { NotStarted, Start } from "../components/Start";
import { Status } from "../components/Status";
import { Steps } from "../components/Steps";
import { duration, short, when } from "../words";
import { scenarioPath } from "./Scenarios";

export function Run() {
  const { id = "" } = useParams();
  return (
    <>
      <title>{`Run ${short(id)} · otter-dev`}</title>
      <Loaded query={useRun(id)}>{(detail) => <Detail key={detail.run.id} detail={detail} />}</Loaded>
    </>
  );
}

function Detail({ detail }: { detail: RunDetail }) {
  const { run, setup, has_notes, setup_error, original, reruns } = detail;
  const following = useLines(run.id);
  const navigate = useNavigate();
  const removal = useDelete();
  const start = useStart(rerunAddress(run));
  const [asking, setAsking] = useState(false);
  const remove = () =>
    removal.mutate([run.path], {
      onSuccess: ({ kept: [kept] }) => {
        setAsking(false);
        if (!kept) void navigate("/runs", { replace: true });
      },
    });
  const kept = removal.data?.kept[0];
  return (
    <>
      <div className="heading">
        <h1>
          {run.scenario !== null ? <Link to={scenarioPath(run.scenario)}>{run.scenario}</Link> : "Run"}{" "}
          <span className="code quiet">{short(run.id)}</span> <Status run={run} />
        </h1>
        <Start
          label="Rerun"
          title={`Run again what this ran, with the code as it is now, as otter-dev rerun ${short(run.id)} does`}
          start={start}
          onStarted={(id) => void navigate(`/runs/${short(id)}`)}
          disabled={setup === null ? "What it ran isn't known" : undefined}
          going={run.can_stop ? run : undefined}
        />
        <Confirm
          what="this run"
          asking={asking}
          onAsk={setAsking}
          onYes={remove}
          removal={removal}
          disabled={run.may_be_running ? "It may still be running" : undefined}
        />
      </div>
      <NotStarted start={start} />
      {kept && <p className="problem">Not deleted: {kept.reason}</p>}
      {setup?.about != null && <p className="about note">{setup.about}</p>}
      <p className="facts">
        <span title={run.started_at}>{when(run.started_at)}</span>
        {run.ended_at !== null && <span>took {duration(seconds(run.started_at, run.ended_at))}</span>}
        {run.rerun_of !== null && (
          <span>
            rerun of{" "}
            {original ? (
              <Link className="code" to={`/runs/${short(original.id)}`}>
                {short(original.id)}
              </Link>
            ) : (
              <span className="code">{short(run.rerun_of)}</span>
            )}
            {!original && <span className="quiet"> (removed)</span>}
          </span>
        )}
        {Object.entries(run.set).map(([component, file]) => (
          <span className="code" key={component}>
            --set {component}={file}
          </span>
        ))}
        <span className="code quiet">{run.path}</span>
        {setup && <span className="code quiet">otter-dev rerun {short(run.id)}</span>}
      </p>
      {run.error !== null && <p className="problem">{run.error}</p>}
      {setup_error !== null && <p className="problem">What it ran can't be shown: {setup_error}</p>}
      <div className={setup ? "columns" : ""}>
        <section>
          <Steps actions={setup?.actions ?? null} following={following}>
            {setup && !has_notes && run.scenario !== null && <span className="quiet">without notes, as the scenario isn't what it was then</span>}
          </Steps>
        </section>
        {setup && (
          <section>
            <Parts setup={setup} home={null} />
          </section>
        )}
      </div>
      {reruns.length > 0 && (
        <>
          <h2>Reruns</h2>
          <RunTable runs={reruns} scenario={false} />
        </>
      )}
    </>
  );
}
