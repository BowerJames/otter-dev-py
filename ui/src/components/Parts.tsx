import { useMemo } from "react";

import type { Setup } from "../api/client";
import { parts, shortName, type Part } from "../parts";
import { PartLink, placeOf, pointing } from "./PartLink";
import { Fields } from "./Value";

/** With more parts than this, only the main ones are open to begin with. */
const FEW = 5;

/** What a scenario is made of. `home` is its own file, which isn't named again for each part in it. */
export function Parts({ setup, home }: { setup: Setup; home: string | null }) {
  const found = useMemo(() => parts(setup), [setup]);
  return (
    <>
      <h2>Parts</h2>
      <div className="list">
        {found.map((part) => (
          <PartView key={part.id} part={part} home={home} open={found.length <= FEW || part.isMain} />
        ))}
      </div>
      {setup.variables.length > 0 && (
        <>
          <h2>Environment variables</h2>
          <ul className="plain">
            {setup.variables.map(({ name, secret, is_set, value }) => (
              <li key={`${name} ${secret}`}>
                <span className="code">{name}</span>{" "}
                {!is_set ? (
                  <span className="warning">not set where this page was started</span>
                ) : secret ? (
                  <span className="quiet">set; a secret</span>
                ) : (
                  <span className="v-string">{value}</span>
                )}
              </li>
            ))}
          </ul>
        </>
      )}
    </>
  );
}

function PartView({ part, home, open }: { part: Part; home: string | null; open: boolean }) {
  const { id, factory, config, file, note, usedBy, steps } = part;
  return (
    <details className="part" id={placeOf(id)} open={open} {...pointing(id)}>
      <summary>
        <b>{id}</b>
        <span className="code quiet" title={factory}>
          {shortName(factory)}
        </span>
        {steps.length > 0 && (
          <span className="quiet right">{steps.length > 5 ? `${steps.length} steps` : `${steps.length > 1 ? "steps" : "step"} ${steps.join(", ")}`}</span>
        )}
      </summary>
      <div className="part-inside">
        {note !== null && <div className="note">{note}</div>}
        {file !== null && file !== home && <div className="code quiet">{file}</div>}
        {usedBy.length > 0 && (
          <div className="quiet">
            used by{" "}
            {usedBy.map((user, index) => (
              <span key={user}>
                {index > 0 && ", "}
                <PartLink id={user} />
              </span>
            ))}
          </div>
        )}
        <Fields of={config as object} tags />
      </div>
    </details>
  );
}
