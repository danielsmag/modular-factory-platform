"""This agent's tools: typed functions with a docstring. The model reads both to decide when to call one.

The platform never imports this file to list or show the agent; only `mfactory-cli eval` and the worker run it.

A tool reads a connection from Settings → Connections by id, as Airflow's `Connection.get`:

    from mfactory.sdk import Connection

    token = Connection.get("jira_default").value("token")

With `mfactory-cli eval` it reads MFACTORY_CONN_JIRA_DEFAULT='{"conn_type": "jira", "token": "..."}' instead.
"""


def lookup_ticket(ticket_id: str) -> str:
    """The title and body of a ticket, given its id."""
    return f"Ticket {ticket_id}: replace this with a call to your tracker."
