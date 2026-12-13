import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { parse } from "./exact";
import type { components, paths } from "./schema";

type Schemas = components["schemas"];
export type Project = Schemas["Project"];
export type Run = Schemas["Run"];
export type RunDetail = Schemas["RunDetail"];
export type ScenarioSummary = Schemas["ScenarioSummary"];
export type ScenarioDetail = Schemas["ScenarioDetail"];
export type File = Schemas["File"];
export type CleanUp = Schemas["CleanUp"];
export type Kept = Schemas["Kept"];
export type Started = Schemas["Started"];
export type Deleted = Schemas["Deleted"];
export type Setup = Schemas["Setup"];
export type SetupComponent = Schemas["SetupComponent"];
export type SetupAction = Schemas["SetupAction"];
export type Line = Exclude<
  paths["/api/runs/{run_id}/lines"]["get"]["responses"][200]["content"][keyof paths["/api/runs/{run_id}/lines"]["get"]["responses"][200]["content"]],
  undefined
>;
export type Logged = Schemas["Logged"];
export type Failure = Schemas["Failure"];

type Json<P extends keyof paths> = paths[P]["get"] extends { responses: { 200: { content: { "application/json": infer T } } } } ? T : never;

/** The server answered, and the answer was no: what was asked for isn't there. */
export class Refused extends Error {}

async function get<P extends keyof paths>(_route: P, address: string, signal: AbortSignal): Promise<Json<P>> {
  return (await answer(await fetch(address, { signal }))) as Json<P>;
}

async function answer(response: Response): Promise<unknown> {
  const body = parse(await response.text());
  if (response.ok) return body;
  const detail = (body as { detail?: unknown } | null)?.detail;
  throw new Refused(typeof detail === "string" ? detail : `the server answered ${response.status}`);
}

/** How often lists are read again, so that a run started in a terminal shows up. */
const EVERY = 2000;

export function useProject() {
  return useQuery({
    queryKey: ["project"],
    queryFn: ({ signal }) => get("/api/project", "/api/project", signal),
    refetchInterval: 5 * EVERY,
  });
}

export function useScenarios() {
  return useQuery({
    queryKey: ["scenarios"],
    queryFn: ({ signal }) => get("/api/scenarios", "/api/scenarios", signal),
    refetchInterval: EVERY,
  });
}

export function useScenario(name: string) {
  return useQuery({
    queryKey: ["scenarios", name],
    queryFn: ({ signal }) => get("/api/scenarios/{name}", `/api/scenarios/${encodeURIComponent(name)}`, signal),
    refetchInterval: EVERY,
  });
}

/** `filters` is the query of `/api/runs`, and of the page's own address. */
export function useRuns(filters: string) {
  return useQuery({
    queryKey: ["runs", filters],
    queryFn: ({ signal }) => get("/api/runs", `/api/runs?${filters}`, signal),
    refetchInterval: EVERY,
    placeholderData: keepPreviousData,
  });
}

export function useRun(id: string) {
  return useQuery({
    queryKey: ["run", id],
    queryFn: ({ signal }) => get("/api/runs/{run_id}", `/api/runs/${encodeURIComponent(id)}`, signal),
    refetchInterval: EVERY,
  });
}

export function useCleanUp(days: number, keep: number) {
  return useQuery({
    queryKey: ["clean-up", days, keep],
    queryFn: ({ signal }) => get("/api/clean-up", `/api/clean-up?older_than_days=${days}&keep=${keep}`, signal),
    refetchInterval: EVERY,
    placeholderData: keepPreviousData,
  });
}

/** Deletes files by their paths. However it goes, everything shown is read again. */
export function useDelete() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (paths: string[]) => {
      const request = { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ paths }) };
      return (await answer(await fetch("/api/delete", request))) as Deleted;
    },
    onSettled: () => void client.invalidateQueries(), // not waited for: a deleted run's page is to be left first
  });
}

/** Starts a run: of a scenario, or again of a run. It is there once this succeeds. */
export function useStart(address: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async () => (await answer(await fetch(address, { method: "POST" }))) as Started,
    onSettled: () => void client.invalidateQueries(),
  });
}

export const runAddress = (scenario: string): string => `/api/scenarios/${encodeURIComponent(scenario)}/run`;
export const rerunAddress = (run: Run): string => `/api/runs/${run.id}/rerun`;

/** Asks a run to stop, as Ctrl-C does. It may take a while to, and can be asked again. */
export function useStop(run: Run) {
  return useMutation({
    mutationFn: async () => {
      const response = await fetch(`/api/runs/${run.id}/stop`, { method: "POST" });
      if (!response.ok) await answer(response);
    },
  });
}

export interface Following {
  lines: Line[];
  /** There will be no more: the run ended, or its file was removed. */
  over: boolean;
}

/** The lines of a run, as they come. A dropped connection is picked up where it was by the browser. */
export function useLines(id: string): Following {
  const [following, setFollowing] = useState<Following>({ lines: [], over: false });
  const client = useQueryClient();
  useEffect(() => {
    setFollowing({ lines: [], over: false });
    const source = new EventSource(`/api/runs/${encodeURIComponent(id)}/lines`);
    let waiting: Line[] = [];
    let timer: ReturnType<typeof setTimeout> | undefined;
    const show = (over: boolean) => {
      clearTimeout(timer);
      timer = undefined;
      const added = waiting;
      waiting = [];
      setFollowing((before) => ({ lines: added.length ? [...before.lines, ...added] : before.lines, over }));
    };
    source.onmessage = (event: MessageEvent<string>) => {
      waiting.push(parse(event.data) as Line);
      timer ??= setTimeout(() => show(false), 100); // many at once, drawn once
    };
    source.addEventListener("over", () => {
      source.close();
      show(true);
      void client.invalidateQueries(); // its status is elsewhere on the page
    });
    return () => {
      clearTimeout(timer);
      source.close();
    };
  }, [id, client]);
  return following;
}
