"""``/api/v1/agents`` and ``/api/v1/evals``: the agents, deploying one, and the eval runs the CLI posts.

The API reads agents from the home's files on every request, so an edit shows at once as "changed since
deploy". It never imports an agent's ``tools.py``: it shows the file's text and the tool names read with
``ast``. What the running system uses is the latest deployment, kept in PostgreSQL; a draft is only a
draft until ``POST /agents/{name}/deploy``.

Writes need the header ``X-Requested-By: mfactory`` (see ``guards.py``). Deploy does not upload files:
the API has the home mounted, so it loads the draft itself. The CLI and the web page's Deploy button
call the same route.
"""

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel

from mfactory_agents import AgentError, AgentLoader, AgentNotFoundError, AgentSet, AgentSpec, EvalCase
from mfactory_agents.deploy import Deployer, DeployError, spec_json, status_of
from mfactory_agents.records import report_from_dict, results_to_json
from mfactory_agents.store import (
    AgentStore,
    AgentStoreError,
    AgentStoreState,
    Deployment,
    EvalRun,
    EvalRunSummary,
)
from mfactory_api.remote_cards import RemoteCards
from mfactory_api.routes.guards import require_write_header
from mfactory_connections import KEY_ENV, default_key_id


class DeployBody(BaseModel):
    eval_run: int | None = None
    """The eval run that vouches for the draft. It must have run the draft as it is now."""


def deployment_json(deployment: Deployment) -> dict[str, Any]:
    return {
        "id": deployment.id,
        "name": deployment.name,
        "version": deployment.version,
        "content_hash": deployment.content_hash,
        "eval_run_id": deployment.eval_run_id,
        "deployed_at": deployment.deployed_at.isoformat(),
    }


def run_json(run: EvalRunSummary) -> dict[str, Any]:
    return {
        "id": run.id,
        "agent": run.agent,
        "content_hash": run.content_hash,
        "model": run.model,
        "passed": run.passed,
        "total": run.total,
        "pass_rate": run.pass_rate,
        "required_rate": run.required_rate,
        "ok": run.ok,
        "source": run.source,
        "started_at": run.started_at.isoformat(),
        "seconds": run.seconds,
    }


def case_json(case: EvalCase) -> dict[str, Any]:
    expect = case.expect
    return {
        "name": case.name,
        "input": case.input,
        "expect": {
            "outcome": expect.outcome,
            "contains": list(expect.contains),
            "tools": list(expect.tools),
            "judge": expect.judge,
        },
    }


def agents_router(
    loader: AgentLoader, home: Path | None, state: AgentStoreState, version: str, cards: RemoteCards
) -> APIRouter:
    """Routes under /api/v1 for agents and evals. ``home`` is None when no home repository is set."""
    router = APIRouter(prefix="/api/v1", tags=["agents"])
    write = [Depends(require_write_header)]

    def store() -> AgentStore:
        if state.store is None:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, state.error or "the database is not set up")
        return state.store

    def item(agent: AgentSpec, deployed: Deployment | None, last: EvalRunSummary | None) -> dict[str, Any]:
        """What the table shows of one agent."""
        return spec_json(agent) | {
            # The connection the model's key comes from, and the variable a missing default falls
            # back to (None: the provider needs no key, or a remote agent's model is not ours).
            "key_connection": None if agent.a2a else agent.key or default_key_id(agent.provider),
            "key_env": KEY_ENV.get(agent.provider),
            "content_hash": agent.content_hash,
            "status": status_of(agent, deployed.content_hash if deployed else None),
            "case_count": len(agent.cases),
            "required_rate": agent.pass_rate,
            "deployed": deployment_json(deployed) if deployed else None,
            "last_eval": None if last is None else run_json(last) | {"stale": last.content_hash != agent.content_hash},
        }

    @router.get("/agents")
    def list_agents(response: Response) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        agents: AgentSet = loader.load(home)
        deployed: dict[str, Deployment] = {}
        last: dict[str, EvalRunSummary] = {}
        error: str | None = state.error
        if state.store is not None:
            try:
                deployed, last = state.store.latest_deployments(), state.store.latest_runs()
            except AgentStoreError as e:
                error = str(e)
        return {
            "agents": [item(agent, deployed.get(name), last.get(name)) for name, agent in agents.agents.items()],
            "problems": [{"agent": problem.agent, "message": problem.message} for problem in agents.problems],
            "store_error": error,
            "app_version": version,
        }

    @router.get("/agents/{name}")
    def show_agent(name: str, response: Response) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        try:
            agent: AgentSpec = loader.load(home).get(name)
        except AgentNotFoundError as e:
            raise HTTPException(status.HTTP_404_NOT_FOUND, str(e)) from None
        history: list[Deployment] = []
        runs: list[EvalRunSummary] = []
        error: str | None = state.error
        if state.store is not None:
            try:
                history, runs = state.store.deployments(name), state.store.runs(name)
            except AgentStoreError as e:
                error = str(e)
        by_id: dict[int, EvalRunSummary] = {run.id: run for run in runs}
        return item(agent, history[0] if history else None, runs[0] if runs else None) | {
            "files": loader.files(agent),
            "cases": [case_json(case) for case in agent.cases],
            "deployments": [
                deployment_json(d) | {"eval": run_json(by_id[d.eval_run_id]) if d.eval_run_id in by_id else None}
                for d in history
            ],
            "runs": [run_json(run) for run in runs],
            "store_error": error,
        }

    @router.get("/agents/{name}/card")
    def show_card(name: str, response: Response) -> dict[str, Any]:
        """What a remote agent says it is, and when it was asked."""
        response.headers["Cache-Control"] = "no-store"
        try:
            agent: AgentSpec = loader.load(home).get(name)
        except AgentNotFoundError as e:
            raise HTTPException(status.HTTP_404_NOT_FOUND, str(e)) from None
        if agent.a2a is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f'"{name}" is not a remote agent')
        return cards.read(agent.a2a)

    @router.post("/agents/{name}/deploy", dependencies=write)
    def deploy(name: str, response: Response, body: DeployBody | None = None) -> dict[str, Any]:
        try:
            result = Deployer(loader, store()).deploy(home, name, body.eval_run if body else None)
        except AgentNotFoundError as e:
            raise HTTPException(status.HTTP_404_NOT_FOUND, str(e)) from None
        except DeployError as e:
            raise HTTPException(status.HTTP_409_CONFLICT, {"message": str(e), "problems": list(e.problems)}) from None
        except AgentStoreError as e:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(e)) from None
        response.status_code = status.HTTP_201_CREATED if result.changed else status.HTTP_200_OK
        return {"changed": result.changed, "deployment": deployment_json(result.deployment)}

    @router.get("/evals")
    def list_runs(response: Response, agent: str | None = None, limit: int = 100) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        if state.store is None:
            return {"runs": [], "error": state.error}
        try:
            return {"runs": [run_json(run) for run in state.store.runs(agent, limit)], "error": None}
        except AgentStoreError as e:
            return {"runs": [], "error": str(e)}

    @router.get("/evals/{run_id}")
    def show_run(run_id: int, response: Response) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        try:
            found: EvalRun | None = store().run(run_id)
        except AgentStoreError as e:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(e)) from None
        if found is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"there is no eval run {run_id}")
        return run_json(found.summary) | {"cases": results_to_json(found.results)}

    @router.post("/evals", status_code=status.HTTP_201_CREATED, dependencies=write)
    def post_run(body: dict[str, Any]) -> dict[str, Any]:
        """The CLI posts a finished run. Its pass count is worked out again from the cases."""
        try:
            return run_json(store().save_run(report_from_dict(body), "cli"))
        except AgentStoreError as e:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(e)) from None
        except AgentError as e:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from None

    return router
