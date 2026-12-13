import type { Line, Logged } from "./api/client";
import { parse } from "./api/exact";

export type Entry = Extract<Line, { kind: "item" | "log" | "error" }>;
export type Result = Extract<Line, { kind: "result" }>;

/** A stretch of a run: building the components, one action, or closing the components. */
export interface Stage {
  kind: "build" | "action" | "close";
  /** The action's number, from 1. */
  number: number | null;
  startedAt: string | null;
  entries: Entry[];
  result: Result | null;
  failed: boolean;
}

/** A run's lines by the stage they belong to, in order. A stage in which nothing was recorded is left out. */
export function stages(lines: readonly Line[]): Stage[] {
  const found: Stage[] = [];
  const stage = (kind: Stage["kind"], number: number | null): Stage => {
    const last = found.at(-1);
    if (last?.kind === kind && last.number === number) return last;
    const made: Stage = { kind, number, startedAt: null, entries: [], result: null, failed: false };
    found.push(made);
    return made;
  };
  let acted = false;
  for (const line of lines) {
    if (line.kind === "start") {
      acted = true;
      stage("action", line.action).startedAt = line.at;
    } else if (line.kind === "item") {
      stage("action", line.action).entries.push(line);
    } else if (line.kind === "result") {
      stage("action", line.action).result = line;
    } else if (line.kind === "log") {
      const at = line.action !== null ? stage("action", line.action) : stage(acted ? "close" : "build", null);
      at.entries.push(line);
    } else if (line.kind === "error") {
      const at = line.action !== null ? stage("action", line.action) : stage(line.during === "close" ? "close" : "build", null);
      at.entries.push(line);
      at.failed = true;
    }
  }
  return found;
}

export const LEVELS = ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] as const;
export type Level = (typeof LEVELS)[number];

/** Whether a log is at `least` or above. A level that isn't one of Python's own is always shown. */
export function isShown(log: Logged, least: Level): boolean {
  const level = LEVELS.indexOf(log.level as Level);
  return level === -1 || level >= LEVELS.indexOf(least);
}

/** What a log message says, if it is a mapping or list written as JSON; null if it is only text. */
export function asData(message: string): object | null {
  if (!/^\s*[[{]/.test(message)) return null;
  try {
    return parse(message) as object;
  } catch {
    return null;
  }
}
