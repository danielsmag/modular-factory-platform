"""The agent, eval-case and policy schemas."""

import json
from functools import cache
from importlib.resources import files
from typing import Any


@cache
def agent_schema() -> dict[str, Any]:
    """``agent.schema.json``, read once."""
    return json.loads(files("mfactory_agents").joinpath("schema/agent.schema.json").read_text(encoding="utf-8"))


@cache
def cases_schema() -> dict[str, Any]:
    """``cases.schema.json``, read once."""
    return json.loads(files("mfactory_agents").joinpath("schema/cases.schema.json").read_text(encoding="utf-8"))


@cache
def policy_schema() -> dict[str, Any]:
    """``policy.schema.json``, read once."""
    return json.loads(files("mfactory_agents").joinpath("schema/policy.schema.json").read_text(encoding="utf-8"))
