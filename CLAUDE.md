# otter-dev

A general development tool: build an instance of a project's code from a component file, call
methods on it from action and scenario files, and record what happens in one run file. README.md is the
interface (commands, file formats, exit codes, run-file lines); keep it in step with the code.

## Commands

```bash
uv sync                 # install the tool and dev tools
./scripts/check.sh      # mypy --strict, import layers, tests; run before declaring work done
uv run pytest -q        # tests only
uv run otter-dev --help
```

To try the tool by hand, run it in the sample project:
`cd tests/projects/sample && uv run --project ../../.. otter-dev run counter -a add-five`.
Its runs land in `tests/projects/sample/local/runs/` (gitignored); remove yours with
`otter-dev runs clean --all -y` from that folder, never `rm`. Never run `otter-dev clean` there: it
removes the sample's checked-in components, actions, scenarios and scratch code. Try it on a copy.

## Principles

- **What the project says is recorded as it is.** Values, exceptions and logs aren't masked or
  filtered: keeping secrets out of them is the project's job. otter-dev's is its own `!secret` tag.
- **Files are temporary.** Components, actions, scenarios, runs and scratch code last for one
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
- **Run files describe themselves.** Starting conditions hold resolved configs, never file names;
  `!env` is recorded as its value, `!secret` as `{"!secret": NAME}`. Never write a secret value.
  `rerun` depends on this: it builds a run from its file alone, so whatever a run starts from must
  be in there.
- **A scenario is a list of actions, nothing more.** It names no component, so it runs against any
  that fits, and the run file holds its actions, not its name. No assertions, variables, conditions
  or loops: that is what Python is for.
- **Tags are otter-dev's business only.** They are resolved before the project is called and
  impose nothing on its arguments: no type is special (`!secret` is just a string that isn't
  recorded).
- **An id means one instance in a run**, however it is reached: `!shared`, or `!ref` to the file that
  has it. Without one, every use builds afresh. Nothing more: no scopes, lifetimes or overrides.
- **Commands never wait for input**, except the y/N of `clean` and `runs clean` at a terminal
  (`-y` otherwise).

## Layout

```
src/otter_dev/
├── cli.py          the commands and exit codes (Cyclopts)
├── runner.py       a run: plan (load + check), then record, build, apply actions, close; reruns
├── cleaning.py     clean: which files in the root are otter-dev's, and removing them
├── scenarios.py    scenario files: a sequence of actions, expanded when loaded
├── actions.py      action files; matching a method and its arguments to the built instance
├── components.py   component files, tags, ids, importing factories, checking, building bottom-up
├── files.py        reading YAML/JSON/TOML with tags; references to files
├── importing.py    the import path: the project first, the root's scratch/ last
├── logs.py         capturing what the project logs, without changing how it logs
├── sharing.py      keeping a shared instance the same object while arguments are checked
├── observe.py      observing what a call returned (awaitables, iterators, values)
├── signatures.py   a callable's parameters; validating arguments against type hints
├── values.py       values as JSON
├── runs.py         writing a run file; finding, reading, selecting and removing runs
├── records.py      the run-file lines (pydantic models)
├── settings.py     the root, recording and project root from env vars and pyproject.toml
└── errors.py       InvalidInput, ProjectRaised
tests/
├── projects/sample/   a plain project (no otter-dev imports) with components, actions, scenarios, scratch
├── test_cli.py        end to end through the command, on a copy of the sample project
├── test_clean.py      clean
├── test_logs.py       what the project logs
├── test_rerun.py      rerun
├── test_runs.py       runs list and clean
├── test_scratch.py    code in the root's scratch/
├── test_shared.py     components with an id
└── test_units.py      files, signatures, values, observe, settings
```

import-linter enforces the layers (pyproject.toml): cli → runner | cleaning → scenarios → actions →
components → files | importing | logs | observe | values | sharing |
signatures | runs → records | settings → errors.
Modules in one layer must not import each other.

## Conventions

- Python >= 3.12, mypy strict (tests too, except tests/projects). `# type: ignore` needs an
  error code and a reason.
- Tests run otter-dev in-process through the `otter` fixture (tests/conftest.py) on a fresh copy
  of the sample project; add sample components and actions there rather than building configs in
  Python. The sample project must stay free of otter-dev imports.
- Async code is tested with `asyncio.run` (the tool has no pytest-asyncio dependency).
