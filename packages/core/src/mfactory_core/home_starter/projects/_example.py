"""Projects declared in Python, as Airflow DAGs are. Rename this file without the _ to use it.

A Python file can declare nothing a YAML file cannot, but loops and helpers keep many similar
repositories short. It runs in its own process with no environment, so it never sees a token.
"""

from mfactory_core.projects import Project

WEB_TEAM = ["acme/web"]

for name in ("web", "admin", "docs-site"):
    Project(f"acme/{name}", tags=["frontend"], teams=WEB_TEAM, owners=["noa"])

Project("acme/payments-api", tags=["backend", "pci"], teams=["acme/payments"], owners=["dana", "yossi"])
