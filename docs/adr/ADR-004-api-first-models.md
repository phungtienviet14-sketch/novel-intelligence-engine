# ADR-004: API-first model execution, no local inference runtime

**Status:** Accepted, 2026-12-06

## Context
No discrete GPU and 16 GB RAM shared with Docker. Local inference would starve the system.

## Decision
All generation and embedding go through external APIs behind one `LLMGateway` and a `Provider` interface. Shipped adapters: OpenAI-compatible chat (covers DeepSeek, OpenAI and compatible gateways), Anthropic Messages, and a deterministic mock for tests. Task aliases map to models through configuration. Model ids, limits and prices come from configuration, never code. Embeddings are optional. A LiteLLM adapter may be added later behind the same interface.

## Alternatives
Local Ollama or llama.cpp: not viable on this hardware. LiteLLM as the only layer: heavy dependency set, tied to new-Python wheel availability.

## Consequences
Source passages leave the machine when real providers are used, so transmission is explicit and opt-in per project. Costs are tracked and capped.

## Revisit when
Hardware changes or a provider needs features the thin adapters lack.
