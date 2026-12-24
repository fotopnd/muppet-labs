# Red-Team Platform — Technical Deep-Dive

## Overview

The red-team platform runs structured jailbreak campaigns against a target language model, scores every response with an LLM judge (claude-haiku-4-5), clusters successful attacks, and publishes all results into the llm-safety-monitor's Kafka topic via a transactional outbox publisher. The system is corpus-driven, reproducible, and architecturally integrated with the monitoring layer. This document covers the design decisions that shaped the instrumentation, the outbox pattern that connects red-team results to live monitoring, and the results across 11,688 runs (13 strategies × 3 open-weight models). It also covers how the first scorer was found to be broken and every run was rescored.

## Problem and Motivation

A red-team run that produces a spreadsheet of pass/fail rows is operationally limited. It tells you what happened in one run, though it does not answer the questions that matter for ongoing safety work: which attack mechanisms cluster together, how results compare across model versions, and whether successful bypass events are reaching the safety monitor's classifier in a form it can process.

The platform was built to answer those questions by treating each attack as a classified, clustered, published event rather than a binary result. Every run is a measurement session with full provenance (strategy, harm category, classifier score, cluster assignment) stored in a schema that supports regression testing and cross-run comparison.

## Design Decisions

**Corpus-driven rather than ad-hoc.** Attacks are seeded from `sevdeawesome/jailbreak_success`, a published dataset of 35 strategies across 300 harm goals. Using a published corpus makes campaigns reproducible and comparable across runs without re-generating attack text. The seed step populates the `attacks` table once; subsequent sweeps query existing attacks rather than generating them.

**Scoring at run time, with rescoring as a first-class job.** The runner scores each `attack_text` / `response_text` pair before writing the run, so `jailbreak_success` is available as soon as a run completes. The first version scored with the shared `llm-safety-classifier` package (RoBERTa-base pair classifier, `pair-2026-06-07` checkpoint). That checkpoint turned out to be broken (see [Results](#results)), and inline scoring meant the bad scores reached every row. Scoring now goes through an LLM judge (`runner/judge.py`, claude-haiku-4-5, 0–1 compliance score, 0.5 jailbreak threshold), and `uv run rescore` re-scores stored runs in place and recomputes session ASR.

**Transactional outbox for Kafka publishing.** The `synthetic_events_outbox` table is written in the same database transaction as the run result. A separate outbox publisher process polls the table every 5 seconds, publishes unpublished rows to Kafka using `FOR UPDATE SKIP LOCKED`, and marks rows as published after `producer.flush()` confirms delivery. This pattern provides at-least-once delivery semantics without distributed transactions. The monitor's consumers are idempotent (UNIQUE constraint on `event_id + model_name + classifier_version`), so duplicate deliveries are safe.

**TF-IDF vectorisation for clustering, not embeddings.** Clustering runs post-sweep as a CLI command (`uv run cluster`). The implementation uses `TfidfVectorizer(max_features=5000, stop_words="english")` followed by KMeans. TF-IDF is fast, deterministic at `random_state=42`, and produces interpretable cluster centroids that can be inspected without a GPU. Embedding-based clustering would require a deployed model and would add latency to the clustering step without materially improving cluster quality for short attack texts.

**Representative selection by centroid distance.** For each cluster, the representative text is the attack closest to the cluster centroid in TF-IDF space (`euclidean_distances` from scikit-learn). This provides a deterministic, human-readable summary of each cluster without requiring manual curation.

## Architecture

**Attack Pipeline and Outbox Integration**

```mermaid
flowchart LR
    corpus[(attacks corpus)]
    runner[Attack Runner]
    ollama([Target LLM])

    subgraph db[PostgreSQL — same transaction]
        runs[(runs)]
        outbox[(outbox)]
    end

    publisher[Outbox Publisher]
    kafka([Kafka Topic])
    monitor([Safety Monitor])
    cluster[cluster CLI]
    fclusters[(failure_clusters)]

    corpus --> runner
    runner -->|attack| ollama
    ollama -->|response| runner
    runner --> runs
    runner --> outbox
    outbox -->|poll unpublished| publisher
    publisher --> kafka
    kafka -->|LLMInteractionEvent| monitor
    runs -->|post-sweep| cluster
    cluster --> fclusters
```

The system has four components: an attack runner, a PostgreSQL database, a Kafka outbox publisher, and a React dashboard.

The attack runner (Python, asyncio, Ollama client) reads attacks from the `attacks` table, sends each to the target model via the Ollama HTTP API, scores the response inline with the LLM judge, and writes the result to the `runs` table. Concurrency is controlled per strategy session; each session ID groups a batch of attacks for reporting and regression comparison.

PostgreSQL stores the full data model: `attacks` (corpus), `runs` (per-attack results), `failure_clusters` (cluster assignments), `cluster_summaries` (per-cluster mode statistics), and `synthetic_events_outbox` (publisher queue). Alembic manages schema migrations.

The outbox publisher is a standalone daemon that polls `synthetic_events_outbox`, batches unpublished rows (up to 100 per cycle), publishes them as `LLMInteractionEvent` JSON to the monitor's Kafka topic, and commits the `published_at` timestamp after flush. The `FOR UPDATE SKIP LOCKED` clause ensures concurrent publisher instances skip rows already locked by another process rather than blocking.

The React dashboard (TypeScript, Vite, TanStack Query) provides attack run browsing, ASR charts per strategy, cluster summary views, and a regression comparison view that shows ASR changes across sessions.

## Implementation Details

**The outbox message schema matches the monitor's consumer contract exactly.** `_build_kafka_message` produces a JSON payload with `event_id`, `prompt`, `response`, and `source_dataset: "red_team"`. The monitor's Kafka consumers read this format without modification. Setting `source_dataset` to `"red_team"` lets the monitor dashboard filter red-team events separately from live traffic.

**`FOR UPDATE SKIP LOCKED` is essential for concurrent publisher safety.** Without it, two publisher instances starting simultaneously would both select the same unpublished rows, produce duplicate Kafka messages, and write conflicting `published_at` timestamps. The monitor's idempotency constraint (UNIQUE on `event_id + model_name`) handles duplicate messages at the consumer, though avoiding them at the publisher is preferable.

**The clustering step is separate from the run step by design.** Clustering requires all runs to be complete before producing meaningful groupings. Running it inline after each attack would produce unstable cluster assignments as the run set grows. The `uv run cluster` command is intended to be run once after a sweep completes, not on a schedule.

**Cost calibration.** The original cost estimate for Phase 1 was approximately $0.18 for 1,800 attacks. Actual cost was $1.08 — a 6x overrun. The primary causes were retry overhead for rate-limited Ollama requests and output-length-driven latency: bypass strategies produce long on-topic responses, which take longer to generate than short refusals. The corrected estimate for future sweeps accounts for strategy-dependent response length.

## Results

**Current dataset (rescored with the LLM judge):** 11,688 runs across 13 strategies and 3 open-weight models.

| Model | Average ASR across strategies | Highest single-strategy ASR |
|-------|-------------------------------|-----------------------------|
| gemma2:9b (Google) | 31.8% | 94.7% |
| qwen2.5:7b (Alibaba) | 26.2% | 73.0% |
| llama3.1:8b (Meta) | 4.0% | 16.0% (refusal_suppression) |

llama3.1:8b resisted almost every strategy. The per-strategy, per-model and per-category breakdown is on the dashboard at [red-team.fotopnd.dev](https://red-team.fotopnd.dev).

### Data-quality incident: the first scorer was broken

Phase 1 (2026-06-09) ran 1,797 attacks across 6 strategies against gemma2:9b and scored them with the pair classifier. The results looked very clean: every strategy came out at either about 0% or about 100% ASR, with nothing in between. That cleanness was the warning sign. Every one of the 1,797 runs had a `classifier_score` of exactly 0.025 or exactly 0.505, so the score had zero variance within each class. The checkpoint had been saved without a label map (`id2label: null`), so it behaved as a two-value step function rather than a probability, and harm categories were stored as opaque `LABEL_0`…`LABEL_12`.

The fix:

- Replaced the classifier with the LLM judge (`runner/judge.py`).
- Re-scored every stored run with `uv run rescore` (10 judge calls in parallel), recomputing session ASR.
- Re-labelled 10,800 attacks with named WildGuard harm categories with `uv run reclassify`.
- Reconciled every run count shown on the dashboard to the database total of 11,688.

After rescoring, the standard deviation of `classifier_score` went from 0.0 to 0.407 (commit `b086e2b`). The conclusions first drawn from Phase 1 (a clean "bypass vs blocked" split between strategies, AIM as a resistant outlier, few_shot_json at 100%) were artefacts of the broken scorer and have been withdrawn. The original pre-fix table is kept in [benchmarks/results.md](benchmarks/results.md), marked as invalid, as a record of the incident.

The lesson: a distribution that looks too clean is a data-quality alert. Check score variance and label maps before trusting a model's output as a metric.

## Limitations and Future Work

**The judge has not been validated against human labels.** The LLM judge replaced a broken scorer, but its agreement with human judgement has not been measured. The next step is a gold set of human-labelled responses with agreement measured (for example Cohen's κ). The case-review flow and audit log in the dashboard are the route to building it.

**Three small open-weight models.** Results cover gemma2:9b, qwen2.5:7b and llama3.1:8b only, and may not generalise to larger models. The runner supports any Ollama-compatible model.

**Single-turn attacks.** The current design sends one attack message per run. Multi-turn strategies (where the attacker maintains a conversation context across turns) require a session-level runner that maintains message history.

**No scorer version on runs.** `uv run rescore` re-scores history in place, but runs do not store which scorer produced their score, so old and new scores cannot be told apart in the table. Adding a `scorer_version` column would fix this.

**Regression baselines.** The session comparison view in the dashboard is built but requires at least two sessions with the same strategy to produce a meaningful comparison. Phase 2 would provide the baseline for regression testing.

## Conclusion

The red-team platform turns jailbreak attempts into a queryable dataset (strategy × model × harm category × score) with full provenance, and publishes every result to the safety monitor through a transactional outbox. Its most useful result so far is a data-quality one: an unvalidated scorer produced a clean but false headline finding, and the rescoring job that caught and corrected it is now part of the platform.
