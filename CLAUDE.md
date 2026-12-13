# otter-dev

A general development tool: run a scenario file, which builds parts of a project's code, wires them
together and calls methods on them, and record what happens in one run file. README.md is the
interface (commands, file formats, exit codes, run-file lines); keep it in step with the code.

## Commands

```bash
uv sync                 # install the tool and dev tools
./scripts/check.sh      # mypy --strict, import layers, tests, the page (needs Node); run before declaring work done
./scripts/build-ui.sh   # after changing ui/ or what the ui's server sends: types and page, both committed
uv run pytest -q        # tests only
uv run otter-dev --help
```

To try the tool by hand, run it in the sample project:
`cd tests/projects/sample && uv run --project ../../.. otter-dev run count`.
Its runs land in `tests/projects/sample/local/runs/` (gitignored); remove yours with
`otter-dev runs clean --all -y` from that folder, never `rm`. Never run `otter-dev clean` there: it
removes the sample's checked-in scenarios, components, actions and scratch code. Try it on a copy.

## Principles

- **What the project says is recorded as it is.** Values, exceptions and logs aren't masked or
  filtered: keeping secrets out of them is the project's job. otter-dev's is its own `!secret` tag.
- **Files are temporary.** Scenarios, components, actions, runs and scratch code last for one
  piece of development; `clean` then removes them all. What a project keeps from it (tests, docs) is
  its own business. Don't add anything that only pays off for long-lived configurations.
- **A project imports nothing from otter-dev.** No decorators, base classes, entry points or
  Python API. Factories are import paths (`module:attribute`), checked against ordinary type hints.
  Don't add anything a project would have to import. The same goes for code in the root's scratch/.
- **Two kinds of failure, never confused.** `InvalidInput` (otter_dev.errors) is a mistake in
  what the user wrote: exit 2, message without input values. Any exception from the project's code
  (importing a factory's module, building, an action, observing, closing) is wrapped as
  `ProjectRaised` at the call site and recorded as an observation: exit 1. Anything else escaping
  is a bug in otter-dev: exit 3. Wrap only the project's calls; never wrap otter-dev's own code.
- **Check early, once.** Loading and plain-data checks happen before anything is recorded;
  arguments that contain components are checked against the real instances when they are built.
- **A run is a scenario**: its components, how they are wired, and its actions. There is no other way
  to say what to run, and no component is special. No assertions, variables, conditions or loops:
  that is what Python is for.
- **Run files describe themselves.** They hold the scenario written out in full; `!env` is recorded as
  its value, `!secret` as `{"!secret": NAME}`. Never write a secret value. `rerun` depends on this: it
  runs a run file's scenario alone, so whatever a run starts from must be in there. The names in the
  `run` line (the scenario's, and the files given with `--set`) are labels: never look anything up by
  them. Nor may a run depend on the one its `rerun_of` names, which may be gone.
- **Tags are otter-dev's business only.** They are resolved before the project is called and
  impose nothing on its arguments: no type is special (`!secret` is just a string that isn't
  recorded).
- **A tag means the same everywhere.** `!component` and `!ref` always create an instance; `!id` never
  does.
- **Ids come only from the scenario**, so everything shared can be seen in it. Component and action
  files can use an id but never give one, and an action file never says what it acts on. No scopes
  or lifetimes.
- **A run goes on while something keeps what it finds**: its run file, or a reader of stdout. Print
  through otter_dev.output, never with `print`.
- **The ui shows what is there and keeps nothing.** Every request reads the files again through the same
  code as the commands, so what it shows is what otter-dev would do. It never imports or runs the
  project's code (an import contract and a test hold it to that): Run and Rerun start the command, as
  a process of its own, and find the run by its id. It listens on 127.0.0.1 only and
  answers only to local names; everything recorded is drawn as text, never as HTML. All it changes is
  by deleting: only files it listed and was asked to delete, only those that `cleaning.look` says may
  go at that moment, and only for a request from its own page (the `Origin` check). Any other route that
  changes something needs that check too.
- **Commands never wait for input**, except the y/N of `clean` and `runs clean` at a terminal
  (`-y` otherwise).

## Layout

```
src/otter_dev/
├── cli.py          the commands and exit codes (Cyclopts)
├── runner.py       a run: plan (load + check), then record, build, take actions, close; reruns
├── cleaning.py     clean: which files in the root are otter-dev's, and removing them
├── scenarios.py    scenarios: loading one, its ids and build order, and its record
├── actions.py      actions and their files; matching a call and its arguments to the built instance
├── components.py   components and their files, tags, importing factories, checking, building bottom-up
├── files.py        reading YAML/JSON/TOML with tags; references to files
├── importing.py    the import path: the project first, the root's scratch/ last
├── logs.py         capturing what the project logs, without changing how it logs
├── sharing.py      keeping a component used by its id the same object while arguments are checked
├── output.py       printing, to readers that may go away
├── notes.py        the comments in a file, by what they are about; only shown, never run or recorded
├── observe.py      observing what a call returned (awaitables, iterators, values)
├── signatures.py   a callable's parameters; validating arguments against type hints
├── values.py       values as JSON
├── runs.py         writing a run file; finding, reading, selecting and removing runs
├── records.py      the run-file lines (pydantic models)
├── ui/             `otter-dev ui`; imported by that command only, as its dependencies are optional
│   ├── server.py   routes and who may ask; finding a port
│   ├── views.py    scenarios and runs as the page gets them; no web code
│   ├── models.py   what is sent; the page's types are generated from these
│   ├── launch.py   runs started from the page: as processes, stopped with the server
│   ├── follow.py   a run file's lines, and new ones as they are written
│   ├── browser.py  opening the page
│   └── static/     the built page: never edit, run scripts/build-ui.sh
├── settings.py     the root, recording and project root from env vars and pyproject.toml
└── errors.py       InvalidInput, ProjectRaised
ui/                 the page's source: React and TypeScript, built with Vite; not shipped
├── src/api/        the server's answers: generated types, and reading them
├── src/screens/    one for each address
└── src/components/ steps, parts, files, values
tests/
├── projects/sample/   a plain project (no otter-dev imports) with scenarios, components, actions, scratch
├── test_cli.py        end to end through the command, on a copy of the sample project
├── test_clean.py      clean
├── test_logs.py       what the project logs
├── test_notes.py      which comment is about what
├── test_output.py     readers of stdout that go away
├── test_rerun.py      rerun
├── test_runs.py       runs list and clean; run files' names
├── test_scenarios.py  components and their ids, targets, --set, mistakes
├── test_scratch.py    code in the root's scratch/
├── test_ui.py         the ui's server and command (the page's own tests are ui/src/*.test.tsx)
└── test_units.py      files, signatures, values, observe, settings
```

import-linter enforces the layers (pyproject.toml): cli → ui → runner | cleaning → scenarios → actions →
components → files | importing | logs | notes | observe | output | values | sharing |
signatures | runs → records | settings → errors.
Modules in one layer must not import each other.

## Conventions

- Python >= 3.12, mypy strict (tests too, except tests/projects). `# type: ignore` needs an
  error code and a reason.
- Tests run otter-dev in-process through the `otter` fixture (tests/conftest.py) on a fresh copy
  of the sample project. `scenario(project, COMPONENT, ACTION, ...)` in tests/support.py writes a
  scenario with one component from its files; add components and actions there as needed. The sample project must stay free of otter-dev imports.
- To work on the page: `otter-dev ui --no-open` in a project, and `npm run dev` in ui/, which passes
  requests on to it. Look at changes in a browser, in light and dark.
- Async code is tested with `asyncio.run` (the tool has no pytest-asyncio dependency).
