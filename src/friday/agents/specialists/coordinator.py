"""Friday keeps ownership of execution, dependency checks and the final reply."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import timedelta

from friday.agents._stubs import AgentResult

from .routing import Objective


class DelegatedResult(AgentResult):
    """A final response assembled by Friday from validated evidence."""


LABELS = {
    "workload": "Workload review",
    "portfolio": "Portfolio review",
    "research": "Opportunity research",
    "planner": "Suggested plan",
}


@dataclass
class Step:
    role: str
    status: str
    sources: int = 0
    reused: int = 0

    def summary(self):
        return {
            "role": self.role,
            "status": self.status,
            "sources": self.sources,
            "reused": self.reused,
        }


def _emit(callback, step):
    if callback:
        try:
            callback("specialist_progress", step.summary())
        except Exception:
            logging.getLogger(__name__).debug("Specialist progress unavailable")


def coordinate(
    plan: Objective, executor, generate, *, connected_work=()
) -> AgentResult:
    if plan.clarification:
        return DelegatedResult(content=plan.clarification, metadata={"delegation": []})

    previous = executor._source_read_only
    executor._source_read_only = True
    try:
        return _run(plan, executor, generate, connected_work)
    finally:
        executor._source_read_only = previous


def _run(plan, executor, generate, connected_work=()):
    # Chat also imports DelegatedResult for ordinary replies. Load the
    # specialist implementations only when an objective needs execution.
    from .planning import PlanningAgent, PortfolioAgent, WorkloadAgent
    from .research import ResearchAgent
    from .review import review_view
    from .sources import Evidence, SourceError, grant
    from .verification import proposal_lines, research_lines, review_lines, reviewed

    def cancelled():
        return executor._cancel_event is not None and executor._cancel_event.is_set()

    tools = []
    steps = []
    usage = {}
    work = ()
    updates = ()
    proposal = None
    opportunity = connected_work
    eligible = True
    sections = []
    if "planner" in plan.roles:
        end = plan.day + timedelta(days=plan.days - 1)
        if plan.sessions:
            unit = "session" if plan.sessions == 1 else "sessions"
            sections.append(f"**{plan.day} to {end}** · up to {plan.sessions} {unit}")
        else:
            sections.append(f"**{plan.day} to {end}** · No work sessions planned.")
        if plan.window and plan.sessions:
            sections.append(
                f"Suggested window — {plan.window}. "
                "Confirm your availability before committing to dates."
            )
    for role in plan.roles:
        step = Step(role, "running")
        steps.append(step)
        ledger: dict[str, Evidence] = {}
        lines = []
        gaps = []
        if cancelled() or (role == "planner" and not eligible):
            step.status = "skipped"
            gaps = [
                "Request stopped."
                if cancelled()
                else "Plan withheld because required evidence is missing."
            ]
        else:
            _emit(executor._progress_callback, step)
            reader = grant(plan, role, executor, tools)

            def read(key, reader=reader, ledger=ledger):
                evidence = reader(key)
                ledger[key] = evidence
                return evidence

            try:
                if role == "planner":
                    records = tuple(
                        sorted(
                            work + opportunity,
                            key=lambda row: (row.due is None, row.due),
                        )
                    )
                    if plan.selected_ids:
                        by_id = {row.id: row for row in records}
                        if any(key not in by_id for key in plan.selected_ids):
                            raise SourceError(
                                "The selected work changed. Please refresh the plan."
                            )
                        records = tuple(by_id[key] for key in plan.selected_ids)
                    earlier = 0
                    if plan.reference_day and plan.day > plan.reference_day:
                        eligible_records = tuple(
                            row for row in records if not row.due or row.due >= plan.day
                        )
                        earlier = len(records) - len(eligible_records)
                        records = eligible_records
                    proposal = PlanningAgent().run(
                        records, plan.day, plan.days, plan.sessions, plan.daily_limits
                    )
                    lines = proposal_lines(plan, proposal, records)
                    if not records:
                        lines = ["No matching work to plan."]
                    if earlier:
                        lines.append(
                            f"Work due before {plan.day} stays out of this plan "
                            f"({earlier} due earlier). Check those deadlines first."
                        )
                elif role == "research":
                    research = ResearchAgent().run(
                        read, len(plan.urls), generate, cancelled
                    )
                    lines, opportunity = research_lines(plan, research, ledger)
                    if lines:
                        lines.insert(0, "Page excerpts. Check details with the source.")
                    gaps = list(research.gaps)
                    usage = research.usage
                    eligible = eligible and len(ledger) == len(plan.urls)
                else:
                    portfolio = role == "portfolio"
                    report = (
                        PortfolioAgent().run(read)
                        if portfolio
                        else WorkloadAgent().run(read, plan.day, plan.days)
                    )
                    records = reviewed(plan, report, ledger, portfolio)
                    lines = review_lines(records, portfolio)
                    if plan.projects_only and records:
                        lines.insert(
                            0,
                            "Completed projects to consider. Prioritize those where "
                            "you can show your contribution and a measurable result.",
                        )
                    if plan.kind == "weekly" and not portfolio:
                        overdue = sum(
                            1 for item in records if item.due and item.due < plan.day
                        )
                        if overdue:
                            lines.insert(0, f"Overdue items in this review: {overdue}.")
                    gaps = list(report.gaps)
                    if portfolio:
                        updates = records
                    else:
                        work = records
                        eligible = set(ledger) == {"open", "in_progress"}
                    if not records and not gaps:
                        lines = ["No matching items in Today."]
                step.status = (
                    "complete" if not gaps else "partial" if ledger else "failed"
                )
            except SourceError as error:
                gaps = [str(error)]
                step.status = "failed"
            except Exception:
                gaps = ["Friday could not verify this result."]
                step.status = "failed"
            if step.status == "failed" and role in ("workload", "research"):
                eligible = False
            if cancelled():
                step.status = "cancelled"
                gaps = ["Request stopped. Check the completed steps above."]
        step.sources = len(ledger)
        step.reused = sum(e.reused for e in ledger.values())
        _emit(executor._progress_callback, step)
        heading = f"**{LABELS[role]}**"
        if step.status != "complete":
            heading += f" · {step.status}"
        sections.append("\n".join([heading, *lines, *gaps]))

    incomplete = any(step.status != "complete" for step in steps)
    review = None
    if not incomplete and not cancelled() and not connected_work:
        try:
            review = review_view(plan, work, updates, proposal)
        except (ValueError, KeyError):
            # Older item stores can have non-linkable IDs. Preserve the full review.
            pass
    if incomplete and not cancelled():
        sections.append("You can retry this request to check unfinished work.")
    sections.append("Read-only review. No changes were made to Today or reminders.")
    return DelegatedResult(
        content="\n\n".join(sections),
        tool_results=tools,
        turns=1,
        metadata={
            **usage,
            "delegation": [s.summary() for s in steps],
            "review": review,
            "incomplete": incomplete,
        },
    )
