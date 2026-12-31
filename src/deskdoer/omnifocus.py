"""OmniFocus through JavaScript for Automation (only when OmniFocus is installed)."""

from __future__ import annotations

from typing import Any

from .common import run_jxa

_LIST = r"""
function main(a) {
  const doc = Application('OmniFocus').defaultDocument;
  const tasks = doc.flattenedTasks.whose({completed: false})();
  const out = [];
  for (const t of tasks) {
    if (a.flagged && !t.flagged()) continue;
    const due = t.dueDate();
    out.push({id: t.id(), name: t.name(), project: t.containingProject() ? t.containingProject().name() : null,
              due: due ? due.toISOString() : null, flagged: t.flagged()});
    if (out.length >= a.limit) break;
  }
  return out;
}
"""

_CREATE = r"""
function main(a) {
  const of = Application('OmniFocus');
  const doc = of.defaultDocument;
  const props = {name: a.name};
  if (a.note) props.note = a.note;
  if (a.due) props.dueDate = new Date(a.due);
  const task = of.InboxTask(props);
  doc.inboxTasks.push(task);
  return {id: task.id(), name: task.name()};
}
"""

_COMPLETE = r"""
function main(a) {
  const doc = Application('OmniFocus').defaultDocument;
  const t = doc.flattenedTasks.byId(a.id);
  Application('OmniFocus').markComplete(t);
  return {completed: a.id};
}
"""


def register(mcp) -> None:
    @mcp.tool()
    def omnifocus_list_tasks(flagged_only: bool = False, limit: int = 100) -> list[dict[str, Any]]:
        """List open OmniFocus tasks (optionally flagged only)."""
        return run_jxa(_LIST, {"flagged": flagged_only, "limit": limit})

    @mcp.tool()
    def omnifocus_create_task(name: str, note: str | None = None, due: str | None = None) -> dict[str, Any]:
        """Add a task to the OmniFocus inbox. due: ISO date-time."""
        return run_jxa(_CREATE, {"name": name, "note": note, "due": due})

    @mcp.tool()
    def omnifocus_complete_task(task_id: str) -> dict[str, Any]:
        """Mark an OmniFocus task complete."""
        return run_jxa(_COMPLETE, {"id": task_id})
