import { Navigate, NavLink, Outlet, Route, Routes } from "react-router";

import { useProject } from "./api/client";
import { CleanUp } from "./screens/CleanUp";
import { Run } from "./screens/Run";
import { Runs } from "./screens/Runs";
import { Scenario } from "./screens/Scenario";
import { Scenarios } from "./screens/Scenarios";

export function App() {
  return (
    <Routes>
      <Route element={<Frame />}>
        <Route index element={<Navigate to="/scenarios" replace />} />
        <Route path="scenarios" element={<Scenarios />} />
        <Route path="scenarios/:name" element={<Scenario />} />
        <Route path="runs" element={<Runs />} />
        <Route path="runs/:id" element={<Run />} />
        <Route path="clean-up" element={<CleanUp />} />
        <Route path="*" element={<p className="problem">There is nothing at this address.</p>} />
      </Route>
    </Routes>
  );
}

function Frame() {
  const { data: project, isError } = useProject();
  return (
    <>
      <nav>
        <b title={project?.path}>{project?.name ?? "otter-dev"}</b>
        <NavLink to="/scenarios">Scenarios</NavLink>
        <NavLink to="/runs">Runs</NavLink>
        <NavLink to="/clean-up">Clean up</NavLink>
        {project && <span className="quiet code right">{project.root}</span>}
      </nav>
      <main>
        {isError && <p className="problem">The server isn't answering, so this may be out of date. Is otter-dev ui still running?</p>}
        {project?.recording === false && <p className="note">Recording is off, so new runs won't show up here.</p>}
        <Outlet />
      </main>
    </>
  );
}
