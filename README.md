# otter-dev

Build an instance of your code from a config file, call methods on it, and record exactly what
happened. otter-dev is a development tool for agreeing on interfaces and checking behaviour: a
**component** file says how to build something, an **action** file says what to call on it, a
**scenario** file puts actions in a sequence, and `otter-dev run` builds the component once, applies
the actions in order, and writes everything to one run file.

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
record = true       # record every run (off by default)
```

`OTTER_DEV_ROOT` and `OTTER_DEV_RECORD` (1/true/yes/on or 0/false/no/off) override these for one
command. otter-dev uses the nearest `pyproject.toml` above the working directory that has a
`[tool.otter-dev]` table; without a root it refuses to run. The folder holding that file is put at
the front of Python's import path, so top-level modules of your project import without packaging.

```
local/
├── components/   component files, any folders you like
├── actions/      action files
├── scenarios/    scenario files
├── scratch/      throwaway code your components need
└── runs/         run files, <uuid>.jsonl
```

## Components

```yaml
# local/components/models/fast.yaml
component: mypackage.models:Model          # module:attribute; dotted attributes work (Cls.create)
config:                                    # the callable's arguments, by name
  name: fast
  temperature: 0.2
  client: !ref clients:default             # another component file
  cache: !component                        # or a component written here
    component: mypackage.cache:MemoryCache
    config: {size: 100}
  region: !env REGION                      # an environment variable (recorded as its value)
  api_key: !secret API_KEY                 # a secret one (recorded as its name only)
```

- A component file has `component`, `config` and, to share it, an `id` ([below](#sharing-an-instance)). Files may be YAML, JSON or TOML; in JSON
  and TOML a tag is a one-key mapping, e.g. `{"!ref": "clients:default"}`.
- A reference `a:b:c` is the file `<root>/components/a/b/c.<yaml|yml|json|toml>`. Anything with a
  `/` or a file suffix is a path instead, relative to the file it's written in (or, on the command
  line, to the working directory).
- `config` is checked against the callable's parameters and type hints with pydantic: unknown and
  missing names, and every value. Parameters whose type can't be checked at runtime (a Protocol
  that isn't `@runtime_checkable`, an unresolvable annotation) accept anything.
- Each `!ref` and `!component` builds a fresh instance, unless it has an `id`. A factory may be async.
- `!env` and `!secret` both pass the variable's value as a plain string, whatever the parameter's
  type. The only difference is what the run file keeps: the value for `!env`, the name for
  `!secret`. otter-dev never inspects your types to decide what is secret; a value written
  directly in a file is recorded as written.
- Environment variables come from the process as it is; otter-dev loads no `.env` file.

## Sharing an instance

Give a component an `id`, and a run has one instance of it, which everything that uses it shares.
Here a tool is built with an event, and the action gives the same event to the agent the tool is
part of:

```yaml
# local/components/agent.yaml
component: mypackage.agent:agent
config:
  tools:
    - !component
      component: scratch.tools:stop_tool
      config:
        event: !component {id: abort, component: asyncio:Event}
```

```yaml
# local/actions/run.yaml
method: run
args: {abort: !shared abort}
```

- `!shared ID` is the component with that id, wherever in the run it is written: the component, a
  file it refers to, or an action. It can come before the place that has the id.
- A component file can have an `id` too, next to `component` and `config`. Every `!ref` to it in a run
  is then the same instance, so whether `!ref` shares is decided in the file it names.
- An id is letters, digits, `-` and `_`, and belongs to one place. The same id written in two places
  is an error; using one place twice (a file, or an action given twice) isn't.
- The main component can have an id, for an action to be given the main component itself.
- Components with an id are built before the main component, unless they need it, and closed after it,
  in reverse. otter-dev closes each once, but can't stop your code from closing what it is given.
- A plain list, dict, set or deque is copied when it is checked against a type hint such as
  `list[str]`. A shared one is passed as itself where it is the whole argument; inside another value,
  where it would be copied, it is an error.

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
# local/components/executor.yaml
component: mypackage.executor:ToolExecutor
config:
  tools:
    - !component {component: scratch.tools:add_tool}
```

- It is ordinary Python, and can import your project, its environment and other scratch files. A
  component is always called to build something, so to pass a function or a ready-made object, write a
  function that returns it.
- `scratch` can be imported only under otter-dev. If your project comes to depend on it, the project's
  own tests will say so.
- If your project or environment has Python code named `scratch` already, otter-dev stops with an
  error rather than choose between them.

## Actions

```yaml
# local/actions/ask.yaml
method: __call__              # a public method; __call__ calls the instance itself
args:                         # by name (a mapping) or in order (a list)
  prompt: Hello
```

- `method` may be a dotted path (`tools.call`); every part must be public. Dunders are allowed,
  names with a leading underscore are not.
- Tags work in `args` too. A component there is built just before its action and closed
  after it, unless it has an `id`.

## Scenarios

```yaml
# local/scenarios/greet-twice.yaml
actions:
  - ask                         # an action file, named as after -a
  - method: __call__            # or an action written here
    args: {prompt: Hello again}
```

- A scenario file has exactly `actions`, a list of at least one. Running it is the same as giving
  those actions with `-a`, in order: they are all loaded and checked before the run starts, and the
  run file holds the actions, not the scenario's name.
- It doesn't name a component, so one scenario can run against several:
  `otter-dev run models:fast -s greet-twice`, then `otter-dev run models:slow -s greet-twice`.
- An action's name is a plain string, without a tag. A path is relative to the scenario file.
- Tags work in the `args` of an action written here, as in an action file.

## Running

```bash
otter-dev run COMPONENT [-s SCENARIO] [-a ACTION ...] [--log-level LEVEL] [--json] [--traceback]
```

The component is built once and each action is called on it in order: the scenario's first, then
those given with `-a`, wherever `-s` is on the command line. What a call returns decides how it is
observed:

- an awaitable is awaited;
- an async or sync iterator is run to the end and closed, each item observed (a generator's return
  value is its result);
- anything else is the result.

stdout gets each item and each result that isn't null as one JSON line (`--json`: every run-file
line instead). stderr gets `[action n: ...]` markers, `[run: path]` when recording starts and
`[run ok|error|interrupted: path]` when it ends. Behaviour over time is observed by repeating
actions on the same instance (`-a step -a step -a step`).

At the end the instance is closed: `aclose()` or `close()`, if it has one. So are those with an `id`.
A component nested in another, without one, is left for the other to close.

### Logs

What is logged through Python's `logging` while your component is built, called and closed is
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
is left as it was. `ID` is the run file's name without `.jsonl`, or enough of its start to tell it
apart. Output and exit codes are those of `run`.

The component and actions come from the run file alone, so it works after the files they were written
in have changed or gone, and for runs that failed or were interrupted. What can differ from the first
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
| 130 | interrupted |

An exception from your code is an observation, not a crash: it is recorded with its type, message
and traceback, and the run stops. `--traceback` prints the traceback too.

## Run files

`<root>/runs/<uuid>.jsonl`, one JSON object per line, flushed as written. The starting conditions
come first and hold configs, never file names, so a run file describes its run on its own:

| `kind` | Fields |
|---|---|
| `run` | `id`, `started_at`, `actions` (how many) |
| `component` | `component`, `config` (nested components inline as `{"!component": ...}`, and one with an id as `{"!shared": ID}` after its first appearance), `id` |
| `action` | `action`, `method`, `args` (one per action) |
| `start` | `action`, `at` |
| `log` | `action` (null while building or closing the component), `at`, `level`, `logger`, `message`, `traceback` |
| `item` | `action`, `at`, `value`, `repr` (zero or more) |
| `result` | `action`, `value`, `repr`, `items`, `duration_seconds` |
| `error` | `during` (build, action or close), `action`, `id` (of the component being built or closed, if not the main one), `type`, `message`, `traceback`, `duration_seconds` |
| `end` | `status` (ok, error or interrupted), `error`, `ended_at` |

Values are written as JSON through pydantic (models, dataclasses, enums, dates, paths, ...); a
value with no JSON form has `value: null` and its `repr`. Explore with jq, e.g.
`jq -c 'select(.kind == "item").value' local/runs/<uuid>.jsonl`.

## Managing runs

```bash
otter-dev runs list [--component TEXT] [--status ok|error|interrupted|running] [--last N]
otter-dev runs clean (--older-than 7d | --keep N | --status S | --all) [--component TEXT] [--dry-run] [-y]
otter-dev root      # the root folder (stdout) and the setting that chose it (stderr)
```

`clean` needs a selection, touches only verifiable run files, and keeps a run without an end that
started under an hour ago, in case it is still going. At a terminal it asks before removing; without
one it refuses unless `-y` is given.

## Cleaning up

```bash
otter-dev clean [--dry-run] [-y]
```

Removes every component, action, scenario, run and scratch file in the root. This can't be undone. It
lists them and asks first, as `runs clean` does, and needs `-y` when there is no terminal. Subfolders
left empty go too; `components/`, `actions/`, `scenarios/`, `runs/` and `scratch/` stay.

Everything in `scratch/` goes, so don't keep other files there. In the other folders, only files that
are verifiably otter-dev's are removed. Anything else is kept and listed with the reason: a file that
doesn't read as what its folder holds (including one with a syntax error or an unknown key), or a run
that may still be going. Symlinks are kept everywhere.
