"""A pipe file written in Python. It is skipped while its name starts with _: rename it to use it.

A Python pipe file only builds pipes, as an Airflow file builds DAGs; the factory runs them. It is
loaded in its own process with no environment variables and a time limit, so keep it to building
pipes: no network calls, no secrets. It can import helpers from this folder (files starting with _)
and from factory/steps/.

This file makes one pipe per area of the code, each without a spec and with the build kept to that
area. Change AREAS to your project's folders.
"""

from mfactory_core.pipes import Pipe, override

AREAS: dict[str, str] = {
    "docs": "docs/ and Markdown files",
    "web": "the web/ folder",
}

for area, scope in AREAS.items():
    with Pipe(f"{area}-change", extends="default", description=f"A change to {scope}. No spec."):
        override("spec", enabled=False, skip="DONE")
        override("build", context=f"Only change {scope}. Leave everything else alone.")
