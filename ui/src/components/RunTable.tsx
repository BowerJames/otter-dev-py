import { useState } from "react";
import { Link } from "react-router";

import type { Run } from "../api/client";
import { count, duration, short, when } from "../words";
import { Status } from "./Status";

const ROWS = 200;

export function RunTable({ runs, scenario = true }: { runs: Run[]; scenario?: boolean }) {
  const [shown, setShown] = useState(ROWS);
  return (
    <>
      <table>
        <thead>
          <tr>
            <th>Run</th>
            {scenario && <th>Scenario</th>}
            <th>Status</th>
            <th>Started</th>
            <th className="number">Took</th>
            <th className="number">Actions</th>
            <th className="number">Lines</th>
          </tr>
        </thead>
        <tbody>
          {runs.slice(0, shown).map((run) => (
            <tr key={run.id}>
              <td>
                <Link className="code" to={`/runs/${short(run.id)}`}>
                  {short(run.id)}
                </Link>
                {run.rerun_of !== null && <span className="quiet"> rerun of {short(run.rerun_of)}</span>}
              </td>
              {scenario && (
                <td>
                  {run.scenario ?? <span className="quiet">–</span>}
                  {Object.entries(run.set).map(([id, file]) => (
                    <span className="quiet code" key={id}>
                      {" "}
                      {id}={file}
                    </span>
                  ))}
                </td>
              )}
              <td>
                <Status run={run} />
              </td>
              <td className="together" title={run.started_at}>{when(run.started_at)}</td>
              <td className="number">{run.ended_at !== null && duration(seconds(run.started_at, run.ended_at))}</td>
              <td className="number">{run.actions ?? "–"}</td>
              <td className="number">{run.lines.toLocaleString()}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {runs.length > shown && (
        <button type="button" className="link" onClick={() => setShown(shown + 5 * ROWS)}>
          show more ({count(runs.length - shown, "other run")})
        </button>
      )}
    </>
  );
}

export const seconds = (from: string, to: string): number => (Date.parse(to) - Date.parse(from)) / 1000;
