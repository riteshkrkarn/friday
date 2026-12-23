"""Use one item database throughout a Friday app, including custom test profiles."""

from fastapi import Request


def open_store(request: Request, factory):
    path = getattr(request.app.state, "friday_items_path", "")
    return factory(path) if path else factory()
