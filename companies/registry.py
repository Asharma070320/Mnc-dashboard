"""Discovers company scrapers automatically.

Every module in the `companies` package that defines a concrete `BaseScraper` subclass with a
`key` is registered. Adding a company means adding one module: no other code changes.
"""

from __future__ import annotations

import importlib
import inspect
import pkgutil
from functools import lru_cache

import companies
from companies.base_scraper import BaseScraper, IntegrationStatus

_SKIP_MODULES = {"base_scraper", "registry"}


@lru_cache(maxsize=1)
def _discover() -> dict[str, type[BaseScraper]]:
    found: dict[str, type[BaseScraper]] = {}
    for module_info in pkgutil.iter_modules(companies.__path__):
        if module_info.name in _SKIP_MODULES or module_info.name.startswith("_") or module_info.ispkg:
            continue
        module = importlib.import_module(f"companies.{module_info.name}")
        for _, obj in inspect.getmembers(module, inspect.isclass):
            if (
                issubclass(obj, BaseScraper)
                and obj.__module__ == module.__name__
                and not inspect.isabstract(obj)
                and "key" in obj.__dict__
            ):
                if obj.key in found:
                    raise RuntimeError(f"duplicate scraper key {obj.key!r} in {module.__name__}")
                found[obj.key] = obj
    return dict(sorted(found.items(), key=lambda item: item[1].name.lower()))


def all_scrapers() -> dict[str, type[BaseScraper]]:
    return dict(_discover())


def get_scraper(key: str) -> type[BaseScraper]:
    scrapers = _discover()
    try:
        return scrapers[key]
    except KeyError:
        raise KeyError(f"unknown company {key!r}; known: {', '.join(scrapers)}") from None


def active_scrapers() -> dict[str, type[BaseScraper]]:
    return {k: v for k, v in _discover().items() if v.status is IntegrationStatus.ACTIVE}
