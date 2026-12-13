import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import type { Line, Setup } from "./api/client";
import { Exact, parse } from "./api/exact";
import { arrange } from "./components/Diagram";
import { Timeline } from "./components/Timeline";
import { Value } from "./components/Value";
import { stages } from "./timeline";
import { duration } from "./words";

afterEach(cleanup);

const at = "2026-12-13T18:05:12Z";
const item = (action: number, value: unknown): Line => ({ kind: "item", action, at, value });
const log = (action: number | null, level: string, message: string): Line => ({ kind: "log", action, at, level, logger: "app", message });
const result = (action: number, value: unknown, items = 0): Line => ({ kind: "result", action, value, items, duration_seconds: 0.5 });
const start = (action: number): Line => ({ kind: "start", action, at });

describe("numbers are shown as the run file has them", () => {
  it("keeps what JavaScript would change", () => {
    const text = '{"id": 12345678901234567890, "one": 1.0, "small": 1e-7, "plain": [1, 2.5, "1.0"]}';
    const found = parse(text) as Record<string, unknown>;
    expect(String(found.id)).toBe("12345678901234567890");
    expect(String(found.one)).toBe("1.0");
    expect(found.plain).toEqual([1, 2.5, "1.0"]);
    expect(Number(found.one)).toBe(1);
    expect(found.id).toBeInstanceOf(Exact);
  });
  it("draws them", () => {
    render(<Value value={parse('{"id": 12345678901234567890, "deep": [[1.0]]}')} />);
    expect(screen.getByText("12345678901234567890")).toBeTruthy();
    expect(screen.getByText("1.0")).toBeTruthy();
  });
});

describe("a run's stages", () => {
  it("puts each line where it happened", () => {
    const found = stages([
      log(null, "INFO", "building"),
      start(1),
      item(1, "a"),
      log(1, "INFO", "during"),
      result(1, null, 1),
      start(2),
      { kind: "error", during: "action", action: 2, type: "ValueError", message: "boom", duration_seconds: 0 },
      log(null, "INFO", "closing"),
    ]);
    expect(found.map(({ kind, number, entries, failed }) => [kind, number, entries.length, failed])).toEqual([
      ["build", null, 1, false],
      ["action", 1, 2, false],
      ["action", 2, 1, true],
      ["close", null, 1, false],
    ]);
  });
  it("shows an action that never started because it didn't fit", () => {
    const [only] = stages([{ kind: "error", during: "action", action: 2, type: "InvalidInput", message: "no", duration_seconds: 0 }]);
    expect(only).toMatchObject({ kind: "action", number: 2, failed: true });
  });
  it("tells failing to build from failing to close", () => {
    const failure = (during: "build" | "close"): Line => ({ kind: "error", during, action: null, id: "it", type: "E", message: "m", duration_seconds: 0 });
    expect(stages([failure("build")])[0]?.kind).toBe("build");
    expect(stages([start(1), result(1, null), failure("close")])[1]?.kind).toBe("close");
    expect(stages([failure("close")])[0]?.kind).toBe("close");
  });
});

describe("the timeline", () => {
  it("filters logs by level, keeping levels it doesn't know", () => {
    const lines = [start(1), log(1, "DEBUG", "fine detail"), log(1, "NOTICE", "their own"), log(1, "ERROR", "bad"), result(1, 3)];
    render(<Timeline following={{ lines, over: true }} setup={null} />);
    expect(screen.getByText("fine detail")).toBeTruthy();
    fireEvent.change(screen.getByRole("combobox"), { target: { value: "WARNING" } });
    expect(screen.queryByText("fine detail")).toBeNull();
    expect(screen.getByText("their own")).toBeTruthy();
    expect(screen.getByText("bad")).toBeTruthy();
  });
  it("shows both ends of a long action, and the rest when asked", () => {
    const lines = [start(1), ...Array.from({ length: 1000 }, (_, index) => item(1, `item ${index}`))];
    render(<Timeline following={{ lines, over: false }} setup={null} />);
    expect(screen.getByText("item 0")).toBeTruthy();
    expect(screen.getByText("item 999")).toBeTruthy();
    expect(screen.queryByText("item 500")).toBeNull();
    fireEvent.click(screen.getByText(/400 entries not shown/));
    expect(screen.getAllByText(/^item \d+$/)).toHaveLength(1000);
  });
  it("shows what has no JSON form by its repr, and null when that is what was returned", () => {
    const lines: Line[] = [start(1), { kind: "item", action: 1, at, value: null, repr: "<Thing>" }, result(1, null, 1)];
    render(<Timeline following={{ lines, over: true }} setup={null} />);
    expect(screen.getByText("<Thing>")).toBeTruthy();
    expect(screen.getByText("null")).toBeTruthy();
  });
});

describe("values", () => {
  it("are text, whatever they hold", () => {
    const { container } = render(<Value value={{ html: "<img src=x onerror=alert(1)>" }} />);
    expect(container.querySelector("img")).toBeNull();
    expect(container.textContent).toContain("<img src=x onerror=alert(1)>");
  });
  it("are quoted where they could be taken for something else", () => {
    const { container } = render(<Value value={["1.0", "null", "", "plain", "a longer one so that this is not on one line, at all"]} />);
    expect([...container.querySelectorAll(".v-string")].map((each) => each.textContent).slice(0, 4)).toEqual(['"1.0"', '"null"', '""', "plain"]);
  });
  it("keep their lines", () => {
    const { container } = render(<Value value={"one\ntwo\n"} />);
    expect(container.textContent).toBe("one\ntwo\n");
  });
  it("are tags only in a setup", () => {
    const { container, rerender } = render(<Value value={{ "!id": "abort" }} tags />);
    expect(container.querySelector(".v-tag")?.textContent).toBe("!id abort");
    rerender(<Value value={{ "!id": "abort" }} />);
    expect(container.querySelector(".v-tag")).toBeNull();
  });
  it("can be folded, and are cut short until asked for", () => {
    render(<Value value={{ list: Array.from({ length: 150 }, (_, index) => `entry number ${index}`) }} />);
    expect(screen.queryByText("entry number 149")).toBeNull();
    fireEvent.click(screen.getByText(/show more/));
    expect(screen.getByText("entry number 149")).toBeTruthy();
    fireEvent.click(screen.getByText("[150]"));
    expect(screen.queryByText("entry number 0")).toBeNull();
  });
});

it("draws an arrow from a component to each one it uses", () => {
  const component = (id: string, uses: string[]) => ({ id, uses, factory: "a:b", config: {}, file: null });
  const setup: Setup = {
    components: [component("abort", []), component("loop", ["abort"])],
    actions: [{ target: "loop", call: "run", args: {}, file: null, uses: [] }],
    variables: [],
  };
  const { nodes, edges } = arrange(setup);
  expect(edges.map(({ source, target }) => [source, target])).toEqual([["loop", "abort"]]);
  const x = Object.fromEntries(nodes.map(({ id, position }) => [id, position.x]));
  expect(x.loop).toBeLessThan(x.abort!);
  expect(nodes.find(({ id }) => id === "loop")?.data.actions).toEqual([1]);
});

it("says how long in words", () => {
  const told = { 0.0004: "<1 ms", 0.25: "250 ms", 1: "1.0 s", 59.94: "59.9 s", 60: "1 min 0 s", 3599.9: "1 h 0 min", 7260: "2 h 1 min" };
  for (const [seconds, words] of Object.entries(told)) expect(duration(Number(seconds))).toBe(words);
});
