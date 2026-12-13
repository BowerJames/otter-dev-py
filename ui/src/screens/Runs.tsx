import { useSearchParams } from "react-router";

import { useRuns } from "../api/client";
import { Loaded } from "../components/Loaded";
import { RunTable } from "../components/RunTable";
import { count } from "../words";

const STATUSES = ["ok", "error", "interrupted", "running"];

/** The filters are in the page's address, so a filtered list can be linked to. */
export function Runs() {
  const [filters, setFilters] = useSearchParams();
  const change = (name: string, value: string) => {
    const changed = new URLSearchParams(filters);
    if (value) changed.set(name, value);
    else changed.delete(name);
    setFilters(changed, { replace: true });
  };
  return (
    <>
      <title>Runs · otter-dev</title>
      <div className="heading">
        <h1>Runs</h1>
        <input
          type="search"
          placeholder="Scenario"
          aria-label="Part of the scenario's name"
          value={filters.get("scenario") ?? ""}
          onChange={(event) => change("scenario", event.target.value)}
        />
        <input
          type="search"
          placeholder="Component"
          aria-label="Part of a component's import path"
          value={filters.get("component") ?? ""}
          onChange={(event) => change("component", event.target.value)}
        />
        <select aria-label="Status" value={filters.get("status") ?? ""} onChange={(event) => change("status", event.target.value)}>
          <option value="">Any status</option>
          {STATUSES.map((status) => (
            <option key={status}>{status}</option>
          ))}
        </select>
      </div>
      <Loaded query={useRuns(filters.toString())}>
        {(runs) =>
          runs.length === 0 ? (
            <p className="quiet">{filters.size > 0 ? "No run matches." : "None yet. Start one with otter-dev run SCENARIO."}</p>
          ) : (
            <>
              <RunTable runs={runs} />
              <p className="quiet">{count(runs.length, "run")}</p>
            </>
          )
        }
      </Loaded>
    </>
  );
}
