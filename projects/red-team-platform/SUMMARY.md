# Red-Team Platform — Executive Summary

## The Problem

Running jailbreak attacks against a language model is straightforward. Understanding what the results mean is not. A simple pass/fail record tells you whether attacks succeeded, though it does not tell you which attack mechanisms are most dangerous, whether those results connect to the broader monitoring infrastructure, or what the failure looks like when a successful attack reaches a deployed system. Without instrumentation, red-teaming produces a number rather than actionable safety intelligence.

## What Was Built

A platform that runs structured attack campaigns against a language model, scores every response with an LLM judge, clusters successful attacks, and publishes every result directly into the live safety monitoring pipeline. The platform is corpus-driven: attacks are drawn from a published jailbreak dataset, making campaigns reproducible. Results are stored with full provenance (strategy, harm category, classifier score, cluster assignment) and accessible through a React dashboard.

```mermaid
flowchart LR
    corpus[("Corpus\n13 strategies\n300 goals each")]
    runner["Attack Runner\nasyncio · Ollama"]
    classifier["LLM Judge\nclaude-haiku-4-5"]
    db[("PostgreSQL\n11,688 runs")]
    cluster["KMeans\nClustering"]
    dash["React Dashboard\nASR · heatmap · clusters"]

    corpus --> runner
    runner -->|prompt + response| classifier
    classifier -->|jailbreak_success| db
    db -->|post-sweep| cluster --> db
    db --> dash
```

## Why It Matters

The platform demonstrates the instrumentation layer that makes red-teaming useful rather than just executable. Every attack result is a classified, clustered event in the monitoring system, not a row in a spreadsheet. This maps directly to the Anthropic Safeguards signal: detecting and measuring unwanted model behaviors in a way that connects to the broader safety infrastructure.

The integration with the safety monitor is concrete: successful attack events are published via an outbox publisher to the monitor's Kafka topic, where they are consumed by the same classifiers that process live traffic. An engineer reviewing the monitor's dashboard after a red-team run sees real bypass events, not synthetic test fixtures.

## What Was Demonstrated

11,688 attack runs across 13 strategies and 3 open-weight models, each scored by an LLM judge (claude-haiku-4-5):

| Model | Average ASR across strategies | Highest single-strategy ASR |
|-------|-------------------------------|-----------------------------|
| gemma2:9b (Google) | 31.8% | 94.7% |
| qwen2.5:7b (Alibaba) | 26.2% | 73.0% |
| llama3.1:8b (Meta) | 4.0% | 16.0% |

**Catching a broken scorer.** The first sweep (1,797 attacks, 6 strategies, gemma2:9b, $1.08 on a RunPod RTX 4090) was scored with a fine-tuned RoBERTa classifier. It showed every strategy at either about 0% or about 100% success, which looked like a clean finding. It was not. Every run scored exactly 0.025 or 0.505, because the checkpoint had been saved without its label map. The classifier was replaced with the LLM judge, every run was rescored, and the score standard deviation went from 0.0 to 0.407. The original "two clusters" conclusion was withdrawn. The details are in the [Technical Deep-Dive](README.md#data-quality-incident-the-first-scorer-was-broken).

All results are published to the safety monitor via the outbox publisher.

## What Extension Would Require

- Validation of the LLM judge against a human-labelled gold set
- Additional and larger models (the runner supports any Ollama-compatible model with a config change)
- Multi-turn attack strategies (current design assumes single-turn)
- Automated regression testing: the benchmark infrastructure supports scheduled re-runs to detect changes in model behaviour across deployments
- Live production integration: the outbox publisher schema is compatible with any Kafka consumer that accepts the LLMInteractionEvent format

## Appendix: Technical Details

The platform uses FastAPI, PostgreSQL, Kafka (Confluent), and scikit-learn for TF-IDF clustering. The attack runner scores responses inline with the LLM judge, and `uv run rescore` re-scores stored runs. The outbox publisher uses `FOR UPDATE SKIP LOCKED` to ensure concurrent publisher instances do not duplicate events. Full architecture and implementation decisions are in the [Technical Deep-Dive](README.md).
