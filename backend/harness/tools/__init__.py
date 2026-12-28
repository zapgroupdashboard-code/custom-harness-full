# Re-export the registry for convenient `from backend.harness.tools import registry`.
from backend.harness.tools.registry import registry

# Import each tool module for its side effects (the @tool decorators run on import).
# Add a new tool category? Add its import here.
from backend.harness.tools import filesystem  # noqa: F401 — imported for side effects

from backend.harness.tools import git  # noqa: F401

from backend.harness.tools import bash # noqa: F401

from backend.harness.tools import browser  # noqa: F401

from backend.harness.tools import web_search    # noqa: F401 — imported for side effects

from backend.harness.tools import image  # noqa: F401 — imported for side effects

from backend.harness.tools import auto_suggest  # noqa: F401 — imported for side effects

from backend.harness.tools import questions  # noqa: F401 — imported for side effects

from backend.harness.rag import recall    # noqa: F401 — imported for side effects

from backend.harness.planing import update_plan

from backend.harness.skills import add_skill, delete_skill, list_skills, update_skill  # noqa: F401

from backend.harness.tools import improve  # noqa: F401 — imported for side effects

from backend.harness.tools import test_tool  # noqa: F401 — imported for side effects

from backend.harness import subagents  # noqa: F401 — imported for side effects
