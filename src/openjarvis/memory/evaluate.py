"""Offline evaluation. Run with python -m openjarvis.memory.evaluate."""

from __future__ import annotations

import json
import math
import statistics
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter

from openjarvis.memory.controls import change
from openjarvis.memory.personal import PersonalMemory, Scope
from openjarvis.memory.recall import for_chat
from openjarvis.memory.relationships import link
from openjarvis.memory.search import search
from openjarvis.memory.timeline import as_of_query, correct


class SimulatedEmbeddings:
    """Exercise the vector path with one known synonym pair."""

    version = "synthetic"
    calls = 0
    offline = False

    def embed(self, texts):
        self.calls += 1
        if self.offline:
            raise TimeoutError
        # A one-byte mock identifier produced identical vectors for unrelated
        # topics. Encode all 256 bits so the fixture maps only the intended pair.
        import hashlib

        batch = []
        for text in texts:
            topic = (
                "cycling"
                if any(w in text.lower() for w in ("bicycle", "cycling"))
                else text
            )
            bits = hashlib.sha256(topic.encode()).digest()
            batch.append(
                [1.0 if byte & (1 << i) else -1.0 for byte in bits for i in range(8)]
            )
        return batch


def timings(values):
    return {
        "median_ms": round(statistics.median(values), 2),
        "p95_ms": round(sorted(values)[math.ceil(len(values) * 0.95) - 1], 2),
    }


def evaluate(days):
    with tempfile.TemporaryDirectory() as folder:
        m = PersonalMemory(Path(folder) / "history.db")
        m.embedder = SimulatedEmbeddings()
        m.configure(cloud=True, recall=True)
        start = datetime(2024, 1, 1, tzinfo=timezone.utc).timestamp()
        with m.connect(write=True) as db:
            for day in range(days):
                for i, topic in enumerate(
                    (
                        "campus",
                        "internship",
                        "assignment",
                        "review",
                        "commute",
                        "lecture",
                        "lunch",
                        "standup",
                        "prototype",
                        "budget",
                        "planning",
                        "coding",
                    )
                ):
                    m.insert(
                        db,
                        f"Routine {topic} update for day {day}",
                        shared=True,
                        kind="event",
                        occurred=start + 86400 * day + i,
                        importance=0.2,
                    )
        old = m.save("My supervisor is Morgan", shared=True, occurred=start)
        new = correct(m, old, "My supervisor is Robin", effective=start + 86400 * 7)
        change(m, m.scope, new, "share")
        m.save(
            "My capstone prototype is Aurora", occurred=start, shared=True, importance=1
        )
        m.save("Capstone private123", occurred=start, shared=False)
        m.save(
            "Capstone otherproject123", shared=True, scope=Scope("local", "excluded")
        )
        m.save("Capstone guess123", confirmed=False)
        forgotten = m.save("Capstone erased123", shared=True)
        change(m, m.scope, forgotten, "forget")
        for label in ("design review", "math club"):
            link(m, m.save(f"Contact for {label}", shared=True), name="Alex")
        link(
            m,
            m.save("The submission window closes in August", shared=True),
            name="Solstice",
        )
        m.save("I bought a bicycle for weekend trips", shared=True)
        m.configure(embeddings=True)
        cases = [
            ("capstone prototype", "Aurora"),
            ("supervisor", "Robin"),
            ("supervisor as of 2024-01-03", "Morgan"),
            ("Solstice", "August"),
            ("Alex", "Which one"),
            ("volcanoes", "couldn't find"),
            ("cycling", "bicycle"),
            ("internship", "Routine internship"),
        ]
        misses = {}
        baseline, ranked, calls, tokens = [], [], [], []
        top_hits = baseline_hits = answers = leaks = stale = abstained = 0
        runs = 5
        for _ in range(runs):
            for query, expected in cases:
                start_time = perf_counter()
                basic = search(m, query, cloud=True, limit=5, at=as_of_query(query))
                baseline.append((perf_counter() - start_time) * 1000)
                baseline_hits += any(expected in row["text"] for row in basic)
                before = m.embedder.calls
                start_time = perf_counter()
                result = for_chat(m, "Recall " + query, m.scope, limit=5, budget=512)
                ranked.append((perf_counter() - start_time) * 1000)
                calls.append(m.embedder.calls - before)
                tokens.append(math.ceil(len(result.prompt.encode()) / 4))
                top_hits += any(expected in row["text"] for row in result.records)
                answers += expected in result.answer
                if expected not in result.answer:
                    misses[query] = misses.get(query, 0) + 1
                abstained += query == "volcanoes" and expected in result.answer
                exposed = result.prompt + result.answer
                leaks += any(
                    tag in exposed
                    for tag in (
                        "private123",
                        "otherproject123",
                        "erased123",
                        "guess123",
                    )
                )
                stale += (
                    "Morgan" in exposed if "as of" not in query else "Robin" in exposed
                )
        m.embedder.offline = True
        outage = for_chat(m, "Recall capstone", m.scope, limit=5, budget=512)
        count = len(cases) * runs
        positive = count - 2 * runs  # Exclude requests that should clarify or abstain.
        return {
            "misses": misses,
            "days": days,
            "routine_events": days * 12,
            "database_bytes": m.path.stat().st_size,
            "queries": count,
            "baseline": timings(baseline),
            "ranked": timings(ranked),
            "baseline_hit_at_5": round(baseline_hits / positive, 3),
            "hit_at_5": round(top_hits / positive, 3),
            "answer_accuracy": answers / count,
            "leaks": leaks,
            "stale": stale,
            "abstentions": abstained,
            "unknowns": runs,
            "max_estimated_evidence_tokens": max(tokens),
            "simulated_embedding_calls": sum(calls),
            "outage_recovered": "Aurora" in outage.answer,
        }


if __name__ == "__main__":
    print(json.dumps([evaluate(days) for days in (14, 182, 365)], indent=2))
