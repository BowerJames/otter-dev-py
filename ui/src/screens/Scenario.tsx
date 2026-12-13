import { Link, useParams, useSearchParams } from "react-router";

import { runAddress, useLines, useScenario, useStart, type Run, type ScenarioDetail, type Setup } from "../api/client";
import { Files } from "../components/Files";
import { Loaded } from "../components/Loaded";
import { Parts } from "../components/Parts";
import { RunTable } from "../components/RunTable";
import { NotStarted, Start } from "../components/Start";
import { Status } from "../components/Status";
import { Steps } from "../components/Steps";
import { short } from "../words";

export function Scenario() {
  const { name = "" } = useParams();
  return (
    <>
      <title>{`${name} · otter-dev`}</title>
      <Loaded query={useScenario(name)}>{(detail) => <Detail key={name} detail={detail} />}</Loaded>
    </>
  );
}

function Detail({ detail }: { detail: ScenarioDetail }) {
  const { name, path, error, setup, files, runs, as_it_is } = detail;
  const [search, setSearch] = useSearchParams();
  const asFile = !setup || search.get("show") === "file";
  const run = runs.find(({ id }) => id === as_it_is);
  const start = useStart(runAddress(name));
  return (
    <>
      <div className="heading">
        <h1>{name}</h1>
        <Start
          label="Run"
          title={`As otter-dev run ${name} does`}
          start={start}
          onStarted={() => setSearch({}, { replace: true })}
          disabled={error !== null ? "It can't be run as it is" : undefined}
          going={runs.find(({ can_stop }) => can_stop)}
        />
      </div>
      <NotStarted start={start} />
      {setup?.about != null && <p className="about note">{setup.about}</p>}
      <p className="facts">
        <span className="code">{path}</span>
        <span className="code quiet">otter-dev run {name}</span>
      </p>
      {error !== null && <p className="problem">{error}</p>}
      {setup && (
        <div className="tabs">
          <button type="button" aria-pressed={!asFile} onClick={() => setSearch({}, { replace: true })}>
            Steps and parts
          </button>
          <button type="button" aria-pressed={asFile} onClick={() => setSearch({ show: "file" }, { replace: true })}>
            The file
          </button>
        </div>
      )}
      {asFile ? (
        <Files files={files} />
      ) : (
        <div className="columns">
          <section>{run ? <StepsOf key={run.id} run={run} setup={setup} isNewest={run === runs[0]} /> : <StepsAlone setup={setup} newest={runs[0]} />}</section>
          <section>
            <Parts setup={setup} home={path} />
          </section>
        </div>
      )}
      <h2>Runs</h2>
      {runs.length === 0 ? <p className="quiet">None yet.</p> : <RunTable runs={runs} />}
    </>
  );
}

const RunLink = ({ run }: { run: Run }) => (
  <Link className="code" to={`/runs/${short(run.id)}`}>
    {short(run.id)}
  </Link>
);

function StepsOf({ run, setup, isNewest }: { run: Run; setup: Setup; isNewest: boolean }) {
  return (
    <Steps actions={setup.actions} following={useLines(run.id)}>
      <span className="quiet">
        and what happened in run <RunLink run={run} /> <Status run={run} />
        {!isNewest && ", the newest of it as it is now"}
      </span>
    </Steps>
  );
}

/** What happened isn't shown where it would be beside something that it isn't about. */
function StepsAlone({ setup, newest }: { setup: Setup; newest: Run | undefined }) {
  return (
    <Steps actions={setup.actions} following={null}>
      <span className="quiet">
        {newest ? (
          <>
            not run as it is now; the last run, <RunLink run={newest} />, was of a different version
          </>
        ) : (
          "not run yet"
        )}
      </span>
    </Steps>
  );
}
