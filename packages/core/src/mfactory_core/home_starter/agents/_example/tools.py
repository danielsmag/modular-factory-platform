"""This agent's tools: typed functions with a docstring. The model reads both to decide when to call one.

The platform never imports this file to list or show the agent; only `mfactory-cli eval` runs it.
"""


def lookup_ticket(ticket_id: str) -> str:
    """The title and body of a ticket, given its id."""
    return f"Ticket {ticket_id}: replace this with a call to your tracker."
