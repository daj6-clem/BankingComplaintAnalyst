import time
import uuid
from datetime import datetime
from threading import Lock

from opentelemetry import metrics
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.metrics import MeterProvider
from pathlib import Path
from opentelemetry.sdk.metrics.export import (
    PeriodicExportingMetricReader,
    ConsoleMetricExporter,
)

import json
from pathlib import Path

METRICS_FILE = Path(__file__).parent / "metrics.jsonl"

# Configure OpenTelemetry (Makes a metadata)
resource = Resource.create({
    "service.name": "banking-complaint-agent"
})

#  Connects the resource with the reader
provider = MeterProvider(
    resource=resource
)

# set provider as the global meter provider, to be used whenever a meter is requested
metrics.set_meter_provider(provider)

# grabs a meter (used to create metrics), named "banking-agent" for the instrumentation scope
meter = metrics.get_meter("banking-agent")

# Token counters
input_tokens = meter.create_counter(
    "agent.input_tokens",
    unit="tokens"
)

output_tokens = meter.create_counter(
    "agent.output_tokens",
    unit="tokens"
)

# Latency histogram - rather than counting, it records individual measurements
execution_latency = meter.create_histogram(
    "agent.execution_latency",
    unit="s"
)


_metrics_lock = Lock()

def write_metric(record: dict):
    with _metrics_lock:
        with open(METRICS_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(record) + "\n")

# Extracts token usage from agent response
def measure_agent_usage(result, agent_name, operation, run_id):

    messages = result.get("messages", [])

    total_input = 0
    total_output = 0
    total_calls = 0

    for message in messages:

        if message.type != "ai":
            continue

        usage = getattr(message, "usage_metadata", None)

        if not usage:
            continue

        total_input += usage.get("input_tokens", 0)
        total_output += usage.get("output_tokens", 0)
        total_calls += 1

    attributes = {
        "agent": agent_name,
        "operation": operation
    }

    input_tokens.add(total_input, attributes)
    output_tokens.add(total_output, attributes)

    metric_record = {
        "run_id": run_id,
        "timestamp": datetime.utcnow().isoformat(),
        "metric_type": "agent_usage",
        "agent": agent_name,
        "operation": operation,
        "input_tokens": total_input,
        "output_tokens": total_output,
        "total_tokens": total_input + total_output,
        "llm_calls": total_calls
    }

    write_metric(metric_record)

    return {
        "input_tokens": total_input,
        "output_tokens": total_output,
        "total_tokens": total_input + total_output,
        "llm_calls": total_calls
    }

# measures how long an operation took
def measure_latency(agent_name, operation, start_time, run_id):

    duration = time.perf_counter() - start_time

    execution_latency.record(
        duration,
        {
            "agent": agent_name,
            "operation": operation
        }
    )

    write_metric(
        {
            "run_id": run_id,
            "timestamp": datetime.utcnow().isoformat(),
            "metric_type": "latency",
            "agent": agent_name,
            "operation": operation,
            "latency_seconds": duration
        }
    )

    return duration

# immediately exports pending metrics, rather than waiting the 5 seconds for PeriodicExporitnMetricReader
def flush_metrics():
    provider.force_flush()