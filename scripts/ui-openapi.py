"""Print the OpenAPI description of the ui's server, which the page's types are generated from."""

import json
from pathlib import Path

from otter_dev.settings import Root
from otter_dev.ui.server import create_app
from otter_dev.ui.views import Views

nowhere = Path("nowhere")
app = create_app(Views(root=Root(path=nowhere, source=""), folder=nowhere, recording=True))
print(json.dumps(app.openapi(), indent=2))
