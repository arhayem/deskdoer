"""Todoist through its official API v1 (personal API token stored in the keychain)."""

from __future__ import annotations

import json
import urllib.parse
import urllib.request
from typing import Any

from .common import NAME, ToolError, has_password, keychain_password, save_password

API = "https://api.todoist.com/api/v1"
SERVICE = "deskdoer-todoist"


def _token() -> str:
    if not has_password(SERVICE):
        raise ToolError(f"Todoist is not connected. Connect it in the {NAME} panel.")
    return keychain_password(SERVICE)


def _call(method: str, path: str, body: dict | None = None, query: dict | None = None) -> Any:
    url = API + path + ("?" + urllib.parse.urlencode(query) if query else "")
    req = urllib.request.Request(url, method=method, headers={"Authorization": f"Bearer {_token()}",
                                                              "Content-Type": "application/json"})
    data = json.dumps(body).encode() if body is not None else None
    try:
        with urllib.request.urlopen(req, data=data, timeout=20) as r:
            raw = r.read()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        raise ToolError(f"Todoist refused the request (code {e.code}).")


def _results(data: Any) -> list:
    return data.get("results", []) if isinstance(data, dict) else data


def _task(t: dict) -> dict[str, Any]:
    due = t.get("due") or {}
    return {"id": t.get("id"), "content": t.get("content"), "description": t.get("description") or None,
            "project_id": t.get("project_id"), "due": due.get("date"), "due_text": due.get("string"),
            "priority": t.get("priority"), "labels": t.get("labels") or None}


def save_token(token: str) -> None:
    save_password(SERVICE, "todoist", token, f"{NAME} Todoist token")


def register(mcp) -> None:
    @mcp.tool()
    def todoist_list_projects() -> list[dict[str, Any]]:
        """List Todoist projects."""
        return [{"id": p["id"], "name": p["name"]} for p in _results(_call("GET", "/projects"))]

    @mcp.tool()
    def todoist_list_tasks(filter: str | None = None, project_id: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        """List open tasks. filter uses Todoist's filter language, e.g. 'today | overdue'."""
        if filter:
            data = _call("GET", "/tasks/filter", query={"query": filter, "limit": min(limit, 200)})
        else:
            q = {"limit": min(limit, 200)}
            if project_id:
                q["project_id"] = project_id
            data = _call("GET", "/tasks", query=q)
        return [_task(t) for t in _results(data)][:limit]

    @mcp.tool()
    def todoist_create_task(content: str, due_string: str | None = None, project_id: str | None = None,
                            description: str | None = None, priority: int = 1) -> dict[str, Any]:
        """Create a task. due_string is natural language ('tomorrow 9am'). priority: 1 normal ... 4 urgent."""
        body: dict[str, Any] = {"content": content, "priority": priority}
        if due_string:
            body["due_string"] = due_string
        if project_id:
            body["project_id"] = project_id
        if description:
            body["description"] = description
        return _task(_call("POST", "/tasks", body))

    @mcp.tool()
    def todoist_complete_task(task_id: str) -> dict[str, Any]:
        """Mark a task complete."""
        _call("POST", f"/tasks/{task_id}/close", {})
        return {"completed": task_id}
