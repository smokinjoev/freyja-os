# Freyja 7 Interface Contract

Freyja 7 keeps the conversational interface responsive by separating quick
capabilities from slow reasoning.

## Iris is not an agent

Iris keeps one quantized approximately 7B model resident. The model receives no
tool catalog, does not run a planning loop, does not retrieve memory, and cannot
authorize or execute capabilities. It produces only a small routing
classification. Its prompt is capped at 2,000 characters and its output at 64
tokens.

Requests are handled in this order:

1. Exact deterministic capabilities, including weather, common Home Assistant
   operations, calendar reads, and memory reads.
2. A bounded Iris reflex classification when deterministic code is uncertain.
3. Heavy local inference on Vulcan for work that requires reasoning.

## Non-blocking heavy work

Connectors may submit a `RouteRequest` to `POST /jobs`. The Director returns
HTTP 202 immediately with a job ID and acknowledgement. `GET /jobs/{job_id}`
returns `queued`, `running`, `completed`, or `failed`. A completed job contains
the normal provider response.

The initial queue is process-local and intentionally stores no prompt text.
Jobs do not survive a Director restart. Durable storage and connector-driven
completion notifications are the next deployment step; polling is the supported
Freyja 7.0 boundary.

## Memory budget

The Iris warmup floor is 6 GiB available memory. This accommodates the measured
Qwen 2.5 7B Q4 allocation on the 24 GiB Mac while retaining an operating-system
safety margin. Memory pressure and swap must still be monitored operationally.
