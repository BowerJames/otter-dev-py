import { useParams } from "react-router";

import { useScenario } from "../api/client";
import { Loaded } from "../components/Loaded";
import { RunTable } from "../components/RunTable";
import { SetupView } from "../components/SetupView";

export function Scenario() {
  const { name = "" } = useParams();
  return (
    <>
      <title>{`${name} · otter-dev`}</title>
      <h1>{name}</h1>
      <Loaded query={useScenario(name)}>
        {({ path, error, setup, runs }) => (
          <>
            <p className="facts">
              <span className="code">{path}</span>
              <span className="code quiet">otter-dev run {name}</span>
            </p>
            {error !== null && <p className="problem">{error}</p>}
            {setup && <SetupView setup={setup} />}
            <h2>Runs</h2>
            {runs.length === 0 ? <p className="quiet">None yet.</p> : <RunTable runs={runs} />}
          </>
        )}
      </Loaded>
    </>
  );
}
