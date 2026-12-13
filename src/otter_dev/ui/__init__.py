"""`otter-dev ui`: a page for looking through a project's scenarios and runs.

The page (built from the repository's ui/ folder into static/) draws what the server sends as JSON
(models.py). Nothing is kept here: every request reads the files again, through the same code as the
other commands. The project's own code is never imported or run.

Only the `ui` command imports this package: what it needs is installed by `otter-dev[ui]`.
"""
