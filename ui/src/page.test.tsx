import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import { App } from "./App";
import type { CleanUp, File, Line, Run, Setup } from "./api/client";
import { Exact, parse } from "./api/exact";
import { Files } from "./components/Files";
import { Parts } from "./components/Parts";
import { Steps } from "./components/Steps";
import { peek, Value } from "./components/Value";
import { parts } from "./parts";
import { stages } from "./timeline";
import { duration } from "./words";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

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
    render(<Value value={parse('{"id": 12345678901234567890, "deep": [[1.0]]}')} open={3} />);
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

describe("what happened in each step", () => {
  it("filters logs by level, keeping levels it doesn't know", () => {
    const lines = [start(1), log(1, "DEBUG", "fine detail"), log(1, "NOTICE", "their own"), log(1, "ERROR", "bad"), result(1, 3)];
    render(<Steps following={{ lines, over: true }} actions={null} />);
    expect(screen.getByText("fine detail")).toBeTruthy();
    fireEvent.change(screen.getByRole("combobox"), { target: { value: "WARNING" } });
    expect(screen.queryByText("fine detail")).toBeNull();
    expect(screen.getByText("their own")).toBeTruthy();
    expect(screen.getByText("bad")).toBeTruthy();
  });
  it("shows both ends of a long action, and the rest when asked", () => {
    const lines = [start(1), ...Array.from({ length: 1000 }, (_, index) => item(1, `item ${index}`))];
    render(<Steps following={{ lines, over: false }} actions={null} />);
    expect(screen.getByText("item 0")).toBeTruthy();
    expect(screen.getByText("item 999")).toBeTruthy();
    expect(screen.queryByText("item 500")).toBeNull();
    fireEvent.click(screen.getByText(/400 entries not shown/));
    expect(screen.getAllByText(/^item \d+$/)).toHaveLength(1000);
  });
  it("shows what has no JSON form by its repr, and says when nothing was returned", () => {
    const lines: Line[] = [start(1), { kind: "item", action: 1, at, value: null, repr: "<Thing>" }, result(1, null, 1)];
    render(<Steps following={{ lines, over: true }} actions={null} />);
    expect(screen.getByText("<Thing>")).toBeTruthy();
    expect(screen.getByText("nothing")).toBeTruthy();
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
    expect(container.querySelector(".part-link")?.textContent).toBe("→ abort");
    rerender(<Value value={{ "!id": "abort" }} />);
    expect(container.querySelector(".part-link")).toBeNull();
  });
  it("can be folded, and are cut short until asked for", () => {
    render(<Value value={Array.from({ length: 150 }, (_, index) => `entry number ${index}`)} />);
    expect(screen.queryByText("entry number 149")).toBeNull();
    fireEvent.click(screen.getByText(/show more/));
    expect(screen.getByText("entry number 149")).toBeTruthy();
    fireEvent.click(screen.getByText("150 items"));
    expect(screen.queryByText("entry number 0")).toBeNull();
  });
});

it("shows the start of what is folded, without going through all of it", () => {
  expect(peek({ a: [1, "x"], b: null, c: {} })).toBe('{a: [1, "x"], b: null, c: {}}');
  const tagged = { "!component": { factory: "a:make", config: { to: { "!id": "log" }, key: { "!secret": "KEY" } } } };
  expect(peek([tagged], true)).toBe("[make {to: → log, key: !secret KEY}]");
  const long = peek(Array.from({ length: 1_000_000 }, (_, index) => index));
  expect(long).toMatch(/^\[0, 1, 2, .* …$/);
  expect(long.length).toBeLessThan(170);
});

const component = (id: string, uses: string[], note: string | null = null) => ({ id, uses, factory: "a.b:make", config: {}, file: null, note });
const action = (target: string, call: string, note: string | null = null) => ({ target, call, args: {}, file: null, uses: [], note });
const setup: Setup = {
  about: null,
  components: [component("abort", [], "set by the loop"), component("model", []), component("loop", ["abort", "model"]), component("other", ["loop", "abort"])],
  actions: [action("loop", "run", "stops early"), action("abort", "is_set"), action("loop", "close")],
  variables: [],
};

describe("the parts", () => {
  it("come after everything that uses them", () => {
    expect(parts(setup).map(({ id, usedBy, steps, isMain }) => [id, usedBy, steps, isMain])).toEqual([
      ["other", [], [], true],
      ["loop", ["other"], [1, 3], false],
      ["abort", ["loop", "other"], [2], false],
      ["model", ["loop"], [], false],
    ]);
  });
  it("light up with every mention of them, and open when one is followed", () => {
    Element.prototype.scrollIntoView = () => {};
    const { container } = render(
      <>
        <Steps actions={setup.actions} following={null} />
        <Parts setup={setup} home={null} />
      </>,
    );
    const part = container.querySelector<HTMLDetailsElement>("#part-abort")!;
    const name = container.querySelector(".step .part-link[data-part=abort]")!;
    fireEvent.mouseEnter(name);
    expect(part.classList.contains("lit")).toBe(true);
    fireEvent.mouseLeave(name);
    expect(container.querySelectorAll(".lit")).toHaveLength(0);
    part.open = false;
    fireEvent.click(name);
    expect(part.open).toBe(true);
    expect(part.textContent).toContain("set by the loop");
  });
});

describe("the steps", () => {
  const texts = (container: HTMLElement) => [...container.querySelectorAll(".step")].map((each) => each.textContent);
  it("are shown without a run", () => {
    const { container } = render(<Steps actions={setup.actions} following={null} />);
    expect(texts(container)).toEqual(["1loop.run notestops early", "2abort.is_set ", "3loop.close "]);
  });
  it("say which weren't reached, once the run is over", () => {
    const lines: Line[] = [start(1), result(1, 3), start(2), { kind: "error", during: "action", action: 2, type: "E", message: "boom", duration_seconds: 0 }];
    const { container, rerender } = render(<Steps actions={setup.actions} following={{ lines, over: true }} />);
    expect(texts(container)[0]).toContain("returned3");
    expect(texts(container)[1]).toContain("boom");
    expect(texts(container)[1]).not.toContain("didn't finish");
    expect(texts(container)[2]).toContain("not reached");
    rerender(<Steps actions={setup.actions} following={{ lines: [start(1)], over: false }} />);
    expect(texts(container)[0]).toContain("going on");
    expect(texts(container)[2]).not.toContain("not reached");
    rerender(<Steps actions={setup.actions} following={{ lines: [start(1)], over: true }} />);
    expect(texts(container)[0]).toContain("didn't finish");
  });
  it("show a log message that is JSON as what it says", () => {
    const lines = [start(1), log(1, "INFO", '{"type": "blocked", "id": 1.0}'), log(1, "INFO", "{not json}"), result(1, null)];
    const { container } = render(<Steps actions={setup.actions} following={{ lines, over: true }} />);
    expect(container.querySelector(".row .v-key")?.textContent).toBe("type: ");
    expect(container.textContent).toContain("1.0");
    expect(screen.getByText("{not json}").className).toBe("message");
  });
});

describe("the file", () => {
  const files: File[] = [
    {
      path: "s.yaml",
      text: '# what it is for\na: !ref x:y  # this one\nb: "no # comment"\nc: {action: do}\nd: !ref gone\n',
      links: [{ kind: "component", name: "x:y", path: "x/y.yaml" }, { kind: "action", name: "do", path: "do.yaml" }],
    },
    { path: "x/y.yaml", text: "factory: a:b\nself: !ref ./y.yaml\n", links: [{ kind: "component", name: "./y.yaml", path: "x/y.yaml" }] },
    { path: "do.yaml", text: "call: go\n", links: [] },
  ];
  it("is as written, and opens the files it names in place", () => {
    const { container } = render(<Files files={files} />);
    expect([...container.querySelectorAll(".source-line")].map((each) => each.textContent)).toEqual(files[0]!.text.trimEnd().split("\n"));
    expect([...container.querySelectorAll(".note")].map((each) => each.textContent?.trim())).toEqual(["# what it is for", "# this one"]);
    expect(screen.getAllByRole("button")).toHaveLength(2);
    fireEvent.click(screen.getAllByRole("button")[0]!);
    expect(container.textContent).toContain("factory: a:b");
    expect(screen.getAllByRole("button")).toHaveLength(2); // one that names itself doesn't open forever
  });
});

const run = (number: number): Run => ({
  id: `${number}`.repeat(8), path: `local/runs/${number}.jsonl`, started_at: at, ended_at: at, status: "ok", may_be_running: false, can_stop: false,
  error: null, scenario: `s${number}`, set: {}, rerun_of: null, actions: 1, lines: 4,
});

function openApp(address: string) {
  vi.stubGlobal("EventSource", class { addEventListener() {} close() {} });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[address]}>
        <App />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return client;
}

describe("running", () => {
  /** A server with one scenario, whose runs are `runs`. `posted` gets each address that is posted to. */
  function serve(runs: Run[], { recording = true, refuse }: { recording?: boolean; refuse?: string } = {}) {
    const posted: string[] = [];
    vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
      const reply = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
      if (init?.method === "POST") {
        posted.push(url);
        if (refuse) return reply({ detail: refuse }, 409);
        if (url.endsWith("/stop")) return new Response(null, { status: 204 });
        runs = [{ ...run(7), status: "running", ended_at: null, may_be_running: true, can_stop: true }, ...runs];
        return reply({ id: runs[0]!.id });
      }
      if (url === "/api/project") return reply({ name: "p", path: "/p", root: "local", recording });
      if (url.startsWith("/api/scenarios/")) {
        return reply({ name: "a:b", path: "a/b.yaml", error: null, setup, files: [], runs, as_it_is: runs[0]?.id ?? null });
      }
      const found = runs.find(({ id }) => url.includes(id.slice(0, 8)));
      return reply(found ? { run: found, setup, has_notes: false, setup_error: null, original: null, reruns: [] } : runs);
    });
    return posted;
  }

  it("runs a scenario where it is, and then offers to stop it", async () => {
    const posted = serve([]);
    openApp("/scenarios/a:b");
    fireEvent.click(await screen.findByRole("button", { name: "Run" }));
    fireEvent.click(await screen.findByRole("button", { name: "Stop" }));
    expect(screen.queryByRole("button", { name: "Run" })).toBeNull();
    fireEvent.click(await screen.findByRole("button", { name: "Stop now" }));
    await vi.waitFor(() => expect(posted).toEqual(["/api/scenarios/a%3Ab/run", `/api/runs/${run(7).id}/stop`, `/api/runs/${run(7).id}/stop`]));
  });
  it("reruns a run, and goes to the new one", async () => {
    const posted = serve([run(1)]);
    openApp("/runs/11111111");
    fireEvent.click(await screen.findByRole("button", { name: "Rerun" }));
    expect(await screen.findByRole("button", { name: "Stop" })).toBeTruthy();
    expect(screen.getByRole("heading", { level: 1 }).textContent).toContain("77777777");
    expect(posted).toEqual([`/api/runs/${run(1).id}/rerun`]);
  });
  it("says why it didn't start", async () => {
    serve([], { refuse: "cannot import 'x'" });
    openApp("/scenarios/a:b");
    fireEvent.click(await screen.findByRole("button", { name: "Run" }));
    expect((await screen.findByRole("alert")).textContent).toBe("Not started: cannot import 'x'");
    expect((screen.getByRole("button", { name: "Run" }) as HTMLButtonElement).disabled).toBe(false);
  });
  it("isn't offered when nothing would be recorded", async () => {
    serve([run(1)], { recording: false });
    openApp("/runs/11111111");
    await screen.findByText(/Recording is off, so new/);
    expect((screen.getByRole("button", { name: "Rerun" }) as HTMLButtonElement).disabled).toBe(true);
  });
});

describe("cleaning up", () => {
  const none = { paths: [], kept: [] };

  /** The page on a server that has `runs`, and keeps what it is asked to delete in `asked`. */
  function open(address: string, runs: Run[], refuse?: string) {
    const asked: string[][] = [];
    const addresses: string[] = [];
    const paths = () => runs.map(({ path }) => path);
    vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
      addresses.push(url);
      const found: CleanUp = {
        runs, older: { paths: paths().slice(1), kept: [] }, beyond: none, failed: none, every: { paths: paths(), kept: [{ path: "local/runs/9.jsonl", reason: "may still be running" }] },
        everything: { folders: [{ path: "local/scenarios", paths: ["local/scenarios/a/b.yaml"] }, { path: "local/runs", paths: paths() }], kept: [] },
      };
      let body: unknown = url.startsWith("/api/clean-up") ? found : url === "/api/project" ? { name: "p", path: "/p", root: "local", recording: true } : runs;
      if (url.startsWith("/api/runs/")) body = { run: runs[0], setup: null, has_notes: false, setup_error: null, original: null, reruns: [] };
      if (init?.method === "POST") {
        if (refuse) return new Response(JSON.stringify({ detail: refuse }), { status: 500 });
        const wanted = (JSON.parse(String(init.body)) as { paths: string[] }).paths;
        asked.push(wanted);
        runs = runs.filter(({ path }) => !wanted.includes(path));
        body = { count: wanted.length, kept: [] };
      }
      return new Response(JSON.stringify(body));
    });
    const client = openApp(address);
    return { asked, addresses, client, add: (more: Run) => (runs = [more, ...runs]) };
  }

  it("deletes what is listed, after asking once", async () => {
    const { asked } = open("/clean-up", [run(1), run(2), run(3)]);
    fireEvent.click(await screen.findByText("Delete 2 runs…"));
    expect(asked).toEqual([]);
    expect(document.activeElement?.textContent).toBe("Cancel");
    fireEvent.click(screen.getByText("Cancel"));
    fireEvent.click(screen.getByText("Delete 2 runs…"));
    fireEvent.click(screen.getByText("Delete 2 runs"));
    expect(await screen.findByText("Deleted 2 runs.")).toBeTruthy();
    expect(asked).toEqual([["local/runs/2.jsonl", "local/runs/3.jsonl"]]);
    expect(await screen.findByText("Nothing to delete")).toBeTruthy();
  });
  it("deletes no more than was listed when it asked", async () => {
    const { asked, client, add } = open("/clean-up", [run(1), run(2)]);
    fireEvent.click(await screen.findByLabelText("Every run"));
    expect(screen.getByText("1 file would be kept")).toBeTruthy();
    fireEvent.click(screen.getByText("Delete 2 runs…"));
    add(run(3));
    await client.invalidateQueries();
    fireEvent.click(await screen.findByText("Delete 2 runs"));
    await screen.findByText("Deleted 2 runs.");
    expect(asked).toEqual([["local/runs/1.jsonl", "local/runs/2.jsonl"]]);
  });
  it("stops asking when something else is chosen", async () => {
    const { asked } = open("/clean-up", [run(1), run(2)]);
    fireEvent.click(await screen.findByText("Delete 1 run…"));
    fireEvent.click(screen.getByLabelText(/^Everything/));
    expect(screen.queryByText("Cancel")).toBeNull();
    fireEvent.click(screen.getByText("Delete 3 files…"));
    fireEvent.click(screen.getByText("Delete 3 files"));
    await screen.findByText("Deleted 3 files.");
    expect(asked[0]).toEqual(["local/scenarios/a/b.yaml", "local/runs/1.jsonl", "local/runs/2.jsonl"]);
  });
  it("offers nothing for a number that isn't one", async () => {
    const { addresses } = open("/clean-up", [run(1), run(2)]);
    const days = await screen.findByLabelText("Days");
    fireEvent.change(days, { target: { value: "" } });
    expect(screen.queryByText(/^Delete/)).toBeNull();
    fireEvent.change(days, { target: { value: "30" } });
    expect((screen.getByText(/^Delete/) as HTMLButtonElement).disabled).toBe(true); // what is listed is still for 7
    await vi.waitFor(() => expect((screen.getByText(/^Delete/) as HTMLButtonElement).disabled).toBe(false));
    expect(addresses).toContain("/api/clean-up?older_than_days=30&keep=20");
  });
  it("says why when it fails", async () => {
    open("/clean-up", [run(1), run(2)], "not everything could be deleted: no permission");
    fireEvent.click(await screen.findByText("Delete 1 run…"));
    fireEvent.click(screen.getByText("Delete 1 run"));
    expect((await screen.findByRole("alert")).textContent).toContain("no permission");
  });
  it("deletes a run from its own page, and leaves it", async () => {
    const { asked } = open("/runs/11111111", [run(1), run(2)]);
    fireEvent.click(await screen.findByText("Delete this run…"));
    fireEvent.click(screen.getByText("Delete this run"));
    expect(await screen.findByRole("heading", { name: "Runs" })).toBeTruthy();
    expect(asked).toEqual([["local/runs/1.jsonl"]]);
  });
});

it("says how long in words", () => {
  const told = { 0.0004: "<1 ms", 0.25: "250 ms", 1: "1.0 s", 59.94: "59.9 s", 60: "1 min 0 s", 3599.9: "1 h 0 min", 7260: "2 h 1 min" };
  for (const [seconds, words] of Object.entries(told)) expect(duration(Number(seconds))).toBe(words);
});
