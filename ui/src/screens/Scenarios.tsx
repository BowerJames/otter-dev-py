import { Link } from "react-router";

import { useScenarios } from "../api/client";
import { Loaded } from "../components/Loaded";
import { Status } from "../components/Status";
import { when } from "../words";

export const scenarioPath = (name: string): string => `/scenarios/${encodeURIComponent(name)}`;

export function Scenarios() {
  return (
    <>
      <title>Scenarios · otter-dev</title>
      <h1>Scenarios</h1>
      <Loaded query={useScenarios()}>
        {(scenarios) =>
          scenarios.length === 0 ? (
            <p className="quiet">None yet. They are files in the root's scenarios/ folder.</p>
          ) : (
            <table>
              <thead>
                <tr>
                  <th>Scenario</th>
                  <th className="number">Components</th>
                  <th className="number">Actions</th>
                  <th className="number">Runs</th>
                  <th>Last run</th>
                </tr>
              </thead>
              <tbody>
                {scenarios.map(({ name, path, about, error, components, actions, runs, last_run }) => (
                  <tr key={path}>
                    <td>
                      <Link to={scenarioPath(name)}>{name}</Link>
                      {about !== null && <div className="quiet small two-lines">{about}</div>}
                      {error !== null && <div className="problem small">{error}</div>}
                    </td>
                    <td className="number">{error === null && components}</td>
                    <td className="number">{error === null && actions}</td>
                    <td className="number">{runs}</td>
                    <td className="together">
                      {last_run && (
                        <>
                          <Status run={last_run} /> <span className="quiet">{when(last_run.started_at)}</span>
                        </>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )
        }
      </Loaded>
    </>
  );
}
