import { useId } from "react";

import type { Setup, SetupAction } from "../api/client";
import { Diagram } from "./Diagram";
import { Value } from "./Value";

/** What a scenario builds and does: how it is written now, or how a run had it. */
export function SetupView({ setup }: { setup: Setup }) {
  const prefix = useId();
  const select = (id: string) => {
    const card = document.getElementById(`${prefix}${id}`);
    card?.scrollIntoView({ block: "center", behavior: "smooth" });
    card?.focus({ preventScroll: true });
  };
  return (
    <>
      <h2>Components</h2>
      {setup.components.length > 1 && <Diagram setup={setup} onSelect={select} />}
      <div className="cards">
        {setup.components.map(({ id, factory, config, file }) => (
          <section className="card" key={id} id={`${prefix}${id}`} tabIndex={-1}>
            <header>
              <b>{id}</b> <span className="factory">{factory}</span>
              {file !== null && <span className="file">{file}</span>}
            </header>
            {Object.entries(config as object).map(([name, value]) => (
              <div className="v-entry" key={name}>
                <span className="v-key">{name}</span> <Value value={value} tags open={1} />
              </div>
            ))}
          </section>
        ))}
      </div>
      <h2>Actions</h2>
      {setup.actions.length === 0 && <p className="quiet">None: it only builds its components.</p>}
      <ol className="actions">
        {setup.actions.map((action, index) => (
          <li key={index}>
            <ActionLine action={action} />
            {Object.keys(action.args as object).length > 0 && <Value value={action.args} tags open={1} />}
          </li>
        ))}
      </ol>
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

export function ActionLine({ action }: { action: SetupAction }) {
  return (
    <span>
      <span className="code">
        <b>{action.target}</b>.{action.call}
      </span>
      {action.file !== null && <span className="file">{action.file}</span>}
    </span>
  );
}
