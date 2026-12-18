# otter-dev

Build parts of your code from a file, call methods on them, and record exactly what happened.
otter-dev is a development tool for agreeing on interfaces and checking behaviour. A **scenario** file
says which components to build, how they are wired together, and what to call on them, in order.
`otter-dev run` does that and writes everything to one run file.

```yaml
# local/scenarios/stop-a-loop.yaml
components:
  abort: !component {factory: asyncio:Event}
  stop_tool: !component
    factory: scratch.tools:stop_tool
    config: {event: !id abort}
  agent: !component
    factory: mypackage.agent:agent
    config:
      model: !ref scripted:calls-stop        # a large component, kept in its own file
      tools: [!id stop_tool]

actions:
  - {target: agent, call: run, args: {abort: !id abort}}
  - {target: abort, call: is_set}
```

```bash
otter-dev run stop-a-loop
```

The files are temporary: they are for one piece of development, not configuration to maintain. When
it has settled, `otter-dev clean` removes them all.

Your project imports nothing from otter-dev. Any importable callable is a factory, and its ordinary
type hints are the schema.

## Set up

Install it into your project's environment (`uv add --dev otter-dev`, or a path dependency), then
tell it where your working files live, in `pyproject.toml`:

```toml
[tool.otter-dev]
root = "local"      # relative to this file; keep it out of git
```

Every run is recorded there, with whatever your code returns, raises and logs. `record = false` turns
that off; a run is then only what it prints, and can't be listed or rerun. `OTTER_DEV_ROOT` and `OTTER_DEV_RECORD` (1/true/yes/on or 0/false/no/off) override these for one
command. otter-dev uses the nearest `pyproject.toml` above the working directory that has a
`[tool.otter-dev]` table; without a root it refuses to run. The folder holding that file is put at
the front of Python's import path, so top-level modules of your project import without packaging.

```
local/
├── scenarios/    scenario files, any folders you like
├── components/   component files, for scenarios to use
├── actions/      action files, for scenarios to use
├── scratch/      throwaway code your components need
└── runs/         run files
```

## Scenarios

A scenario file has `components` and `actions`. Files may be YAML, JSON or TOML; in JSON and TOML a
tag is a one-key mapping, e.g. `{"!ref": "clients:default"}`.

### Components

`components` gives each component an id (letters, digits, `-` and `_`) and says how to create it:

```yaml
components:
  model: !component
    factory: mypackage.models:Model          # module:attribute; dotted attributes work (Cls.create)
    config:                                  # the factory's arguments, by name
      name: fast
      client: !id client                     # another of this scenario's components
      cache: !component {factory: mypackage.cache:MemoryCache, config: {size: 100}}
      region: !env REGION
      api_key: !secret API_KEY
  client: !ref clients:default               # from a component file
```

| Tag | Meaning |
|---|---|
| `!component {factory: ..., config: ...}` | Create an instance from imported code. |
| `!ref a:b` | Create an instance from a component file. |
| `!id NAME` | Use the scenario's component with this id. Creates nothing. |
| `!env NAME` | An environment variable, recorded as its value. |
| `!secret NAME` | An environment variable, recorded as its name only. |

- An entry in `components` is a `!component` or a `!ref`. Inside a `config`, at any depth, all the tags
  work.
- A component with an id is created once, and every `!id` that names it gets that same instance. It can
  be used before the place it is written.
- One created inside a `config` has no id: it belongs to the component around it, and nothing else can
  use it. To use it twice, or act on it, list it under `components`.
- Any importable callable is a factory, and it may be async. `config` is checked against its
  parameters and type hints with pydantic: unknown and missing names, and every value. Parameters whose
  type can't be checked at runtime (a Protocol that isn't `@runtime_checkable`, an unresolvable
  annotation) accept anything.
- `!env` and `!secret` both pass the variable's value as a plain string, whatever the parameter's
  type; they differ only in what is recorded. otter-dev never inspects your types to decide what is
  secret; a value written directly in a file is recorded as written. Environment variables come from
  the process as it is; otter-dev loads no `.env` file.
- A plain list, dict, set or deque is copied when it is checked against a type hint such as
  `list[str]`. One given with `!id` is passed as itself where it is the whole argument; inside another
  value, where it would be copied, it is an error.

### Actions

`actions` lists what to call, in order. It can be left out, to see only whether everything builds.

```yaml
actions:
  - target: agent                            # the id of the component to act on
    call: run                                # a public method; __call__ calls the component itself
    args: {prompt: Hello}                    # by name (a mapping) or in order (a list); optional
  - {target: agent, action: long-chat}       # the call and args in an action file
```

- `call` may be a dotted path (`tools.call`); every part must be public. Dunders are allowed, names
  with a leading underscore are not.
- All the tags work in `args`. A component created there is built just before the action and closed
  after it.
- To repeat an action, list it again: that is how behaviour over time is observed.

## Keeping scenarios small

Large pieces go in files of their own, and the scenario names them and wires them together.

```yaml
# local/components/scripted/tour.yaml, used with `!ref scripted:tour`
factory: scratch.scripted_models:scripted_streamer
config:
  streams:
    - !ref scripted:hello                    # files can use other files
    - !component {factory: scratch.scripted_models:fixed_streamer, config: {events: []}}
```

```yaml
# local/actions/long-chat.yaml, used with `action: long-chat`
call: run
args: {messages: []}
```

- A component file has `factory` and `config`. Each `!ref` to it creates a new instance, so one file can
  be used under several ids.
- An action file has `call` and `args`. It doesn't say what to act on: the scenario does, so one file
  can be used on any component that has the method.
- Both can use `!id`, and then work in any scenario that has a component with that id. Neither can give
  something an id, so whatever is shared can be seen in the scenario.
- A reference `a:b:c` is the file `<root>/components/a/b/c.<yaml|yml|json|toml>` (or in `actions/`, or
  `scenarios/`). Anything with a `/` or a file suffix is a path instead, relative to the file it's
  written in (or, on the command line, to the working directory).

## Scratch code

Sometimes a run needs something your project shouldn't ship, such as a tool to give the tool executor
you are working on. Write it in the root's `scratch/` folder, and name it as `scratch.<module>`:

```python
# local/scratch/tools.py
from mypackage.tools import Tool       # your project's code
from scratch.maths import add          # other scratch code

def add_tool() -> Tool:
    return Tool("add", add)
```

```yaml
components:
  executor: !component
    factory: mypackage.executor:ToolExecutor
    config:
      tools:
        - !component {factory: scratch.tools:add_tool}
```

- It is ordinary Python, and can import your project, its environment and other scratch files. A
  component is always called to build something, so to pass a function or a ready-made object, write a
  function that returns it.
- `scratch` can be imported only under otter-dev. If your project comes to depend on it, the project's
  own tests will say so.
- If your project or environment has Python code named `scratch` already, otter-dev stops with an
  error rather than choose between them.

## Running

```bash
otter-dev run SCENARIO [--set ID=FILE ...] [--log-level LEVEL] [--json] [--traceback]
```

The components are built, each after those it uses, and then the actions are taken in order. What a
call returns decides how it is observed:

- an awaitable is awaited;
- an async or sync iterator is run to the end and closed, each item observed (a generator's return
  value is its result);
- anything else is the result.

stdout gets each item and each result that isn't null as one JSON line (`--json`: every run-file
line instead). stderr gets `[action n: target.call]` markers, `[run: path]` when recording starts and
`[run ok|error|interrupted: path]` when it ends.

If what reads stdout goes away, as `head` does once it has its lines, the run is still finished and
recorded in full. With recording off nothing would be left of it, so it stops there, with exit code 130.

At the end, whatever happened, the scenario's components are closed in reverse: `aclose()` or `close()`,
if they have one. A component created inside another's `config` is left for the other to close.

### Comparing implementations

`--set ID=FILE` builds one of the components from a different component file, for this run:

```bash
otter-dev run greet --set agent=agents:glm
otter-dev run greet --set agent=agents:scripted
```

### Logs

What is logged through Python's `logging` while your components are built, called and closed is
recorded in the run file, in order with the items and results, with the traceback of any exception
logged. How your code logs isn't changed, and otter-dev doesn't print logs itself, except as lines of
`--json`.

- Python logs only warnings and errors unless told otherwise, and what sets your app's logging up may
  not run here. `--log-level info` (or `debug`, `warning`, `error`) sets the root logger's level for
  the run; a level your code sets on a logger still wins for it.
- Logs are recorded as your code writes them, as are values and exceptions: keep secrets out of them.
- A log from a background task or thread belongs to the action going on at the time. Not recorded:
  logs from importing your modules, and from libraries that don't use `logging`.

### Rerunning

```bash
otter-dev rerun ID [--log-level LEVEL] [--json] [--traceback]
```

Runs a recorded run again with your code as it is now, and records it as a new run; the old run file
is left as it was. `ID` is the run's id, or enough of its start to tell it apart, such as the last part
of the run file's name. Output and exit codes are those of `run`.

The new run records the id of the one you named, as `rerun_of`, and `runs list` shows it. A rerun of a
rerun names that rerun, so a chain can be followed back. Nothing depends on the earlier run still
being there.

The scenario comes from the run file alone, so it works after the files it was written in have changed
or gone, and for runs that failed or were interrupted. What can differ from the first
time, besides your code:

- `!secret` is read from the environment again, as only its name was recorded. `!env` is not: the
  recorded value is used.
- Values come back as the JSON the run file holds: a YAML date as a string (made a date again where a
  type hint asks for one), a mapping's number keys as strings, `.nan` as null.
- Scratch code, like your own, is used as it is now: the run file names it but doesn't hold it.
- Whatever your code reads for itself: files, databases, the clock.

### Exit codes

| Code | Meaning |
|---|---|
| 0 | the run completed |
| 1 | your code raised: building, in an action, or closing (`error in action 2: ValueError: ...`) |
| 2 | invalid input: a file, reference, value, setting or argument (`error: ...`); values are never echoed |
| 3 | otter-dev itself crashed (a bug in otter-dev; the traceback is printed) |
| 130 | interrupted, or stopped because nothing was reading or recording it |

An exception from your code is an observation, not a crash: it is recorded with its type, message
and traceback, and the run stops. `--traceback` prints the traceback too.

## Run files

```
local/runs/stop-a-loop_20261213180512123_3f2a9c1e.jsonl
```

A run file is named after the scenario, when the run started (UTC, to the millisecond, so names sort by
time) and the first 8 characters of its id. It has one JSON object per line, flushed as written. The
scenario comes first, written out in full, so a run file describes its run on its own:

| `kind` | Fields |
|---|---|
| `run` | `id`, `started_at`, `scenario` (its name), `set` (what `--set` gave: ids and file names), `rerun_of` (the id of the run it is a rerun of, or null) |
| `scenario` | `components` (by id, in the order they are built), `actions` (each with `target`, `call`, `args`). As in a scenario file, with each `!ref` written as the `!component` it named |
| `start` | `action`, `at` |
| `log` | `action` (null while building or closing the scenario's components), `at`, `level`, `logger`, `message`, `traceback` |
| `item` | `action`, `at`, `value`, `repr` (zero or more) |
| `result` | `action`, `value`, `repr`, `items`, `duration_seconds` |
| `error` | `during` (build, action or close), `action`, `id` (of the component being built or closed), `type`, `message`, `traceback`, `duration_seconds` |
| `end` | `status` (ok, error or interrupted), `error`, `ended_at` |

Values are written as JSON through pydantic (models, dataclasses, enums, dates, paths, ...); a
value with no JSON form has `value: null` and its `repr`. Explore with jq, e.g.
`jq -c 'select(.kind == "item").value' local/runs/stop-a-loop_*.jsonl`.

## Managing runs

```bash
otter-dev runs list [--scenario TEXT] [--component TEXT] [--status ok|error|interrupted|running] [--last N]
otter-dev runs clean (--older-than 7d | --keep N | --status S | --all) [--scenario TEXT] [--component TEXT] [--dry-run] [-y]
otter-dev root      # the root folder (stdout) and the setting that chose it (stderr)
```

`--scenario` matches part of a scenario's name, and `--component` part of any component's import path.
`clean` needs a selection, touches only verifiable run files, and keeps a run without an end that
started under an hour ago, in case it is still going. At a terminal it asks before removing; without
one it refuses unless `-y` is given.

## Looking through them in a browser

```bash
otter-dev ui [--port N] [--no-open]
```

Shows the root's scenarios and runs. A scenario's page has its steps, with what came of each in the
newest run of it, beside the parts it is made of: point at a part's name to see where else it is, and
follow it to its description. Its other tab is the file as written, where a `!ref` opens in place. A
run's page is laid out the same way.

**Write comments: they are shown.** The one at the top of a scenario says what it is for. One above a
component or action, or beside it, is shown with it, as is the one at the top of a component or action
file. In an action's, say what you expect:

```yaml
# Stopping a loop: it ends after the turn it is in.
components:
  abort: !component {factory: asyncio:Event}   # set by the loop itself
  # ...
actions:
  - {target: loop, call: run}                  # two turns, then aborted
```

They are notes: nothing checks them. Comments inside a config are only in the file, and from TOML only
the one at the top is read.

What happened, and the notes beside it, are only put together if they are about the same thing. If the
scenario, or a file it names, has changed since it was run, its page says so and shows no outcome until
it is run again, and the older run's page has no notes.

**Run** on a scenario's page and **Rerun** on a run's start `otter-dev run` and `otter-dev rerun`, each
as a process of its own, so your code is always read anew. What happens appears as it does. While it is
going the button is **Stop**, which does what Ctrl-C does: once, and what was built is closed; again, and
that is stopped too. If a run can't start, the page says why, as the command would. Runs started here:

- have the environment, and the working folder, that `otter-dev ui` was started with: restart it after
  changing a variable;
- aren't given `--set` or `--log-level`, for which there is the command;
- don't show what your code prints, only what it logs;
- are stopped when `otter-dev ui` is, but not when the page is closed.

The **Clean up** page deletes runs (older than some days, all but the newest, those that failed, or
every one) or everything, as `runs clean` and `clean` do and by the same rules. It lists what would go
and what would be kept, and asks once. A single run can be deleted from its own page.

A run still going is followed as it is written, and one started in a terminal appears by itself.
Addresses stay the same, so one can be passed on: `http://localhost:4747/runs/3f2a9c1e`.

It needs `otter-dev[ui]` in place of `otter-dev`; every other command works without. It uses port 4747,
or the first free one after it, prints the address, opens a browser (`--no-open`: doesn't), and goes on
until Ctrl-C, with exit code 0.

- The files are all there is, and showing them never imports or runs your code. So a scenario is
  shown even if its code is broken or its environment variables aren't set. What can't be read is
  listed with the reason.
- It changes nothing except by deleting what you confirm, and by what your code does when you run it.
- Only this machine can open it, and no other website can read it, delete or run anything. Values are
  shown as recorded; secrets by name only. To use it from another machine, forward the port over SSH.

## Cleaning up

```bash
otter-dev clean [--dry-run] [-y]
```

Removes every scenario, component, action, run and scratch file in the root. This can't be undone. It
lists them and asks first, as `runs clean` does, and needs `-y` when there is no terminal. Subfolders
left empty go too; `scenarios/`, `components/`, `actions/`, `runs/` and `scratch/` stay.

Everything in `scratch/` goes, so don't keep other files there. In the other folders, only files that
are verifiably otter-dev's are removed. Anything else is kept and listed with the reason: a file that
doesn't read as what its folder holds (including one with a syntax error or an unknown key), or a run
that may still be going. Symlinks are kept everywhere.

## Licence

MIT: see [LICENSE](LICENSE).
