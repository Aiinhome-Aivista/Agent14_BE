"""
kafka_ext/consumer.py
Standalone worker process — consumes telemetry events from Kafka and
runs them through the deviation engine + LangGraph workflow.

Run with:
  python -m kafka_ext.consumer
"""
import json
import os
import signal
import sys
import time
from typing import Any

from utils.logger import get_logger
from services.deviation_engine import evaluate_event
from agents.workflow_graph import run as run_workflow

log = get_logger(__name__)
BROKERS = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "")
TELEMETRY_TOPIC = os.getenv("KAFKA_TELEMETRY_TOPIC", "apea.telemetry")
GROUP_ID = os.getenv("KAFKA_CONSUMER_GROUP", "apea-telemetry-workers")

_running = True


def _stop(*_):
    global _running
    _running = False


def main():
    if not BROKERS:
        log.error("KAFKA_BOOTSTRAP_SERVERS not set, exiting")
        sys.exit(1)
    try:
        from kafka import KafkaConsumer
    except Exception as e:
        log.error("kafka-python not available: %s", e)
        sys.exit(1)

    consumer = KafkaConsumer(
        TELEMETRY_TOPIC,
        bootstrap_servers=BROKERS.split(","),
        group_id=GROUP_ID,
        auto_offset_reset="latest",
        enable_auto_commit=True,
        value_deserializer=lambda b: json.loads(b.decode("utf-8")),
    )
    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)
    log.info("kafka_consumer_started", extra={"topic": TELEMETRY_TOPIC})
    for msg in consumer:
        if not _running:
            break
        try:
            event: Any = msg.value
            if not isinstance(event, dict):
                continue
            dev = evaluate_event(event)
            run_workflow(event, dev)
        except Exception:
            log.exception("event_processing_failed")
            time.sleep(0.5)
    consumer.close()
    log.info("kafka_consumer_stopped")


if __name__ == "__main__":
    main()
