"""
kafka_ext/producer.py
Lightweight Kafka producer with safe fallback if Kafka is not available.
"""
import os
import json
from typing import Any

from utils.logger import get_logger

log = get_logger(__name__)

_BROKERS = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "")
TOPICS = {
    "telemetry": os.getenv("KAFKA_TELEMETRY_TOPIC", "apea.telemetry"),
    "deviation": os.getenv("KAFKA_DEVIATION_TOPIC", "apea.deviations"),
    "ticket":    os.getenv("KAFKA_TICKET_TOPIC", "apea.tickets"),
}

_producer = None


def _get_producer():
    global _producer
    if _producer is not None:
        return _producer
    if not _BROKERS:
        return None
    try:
        from kafka import KafkaProducer  # lazy import
        _producer = KafkaProducer(
            bootstrap_servers=_BROKERS.split(","),
            value_serializer=lambda v: json.dumps(v, default=str).encode("utf-8"),
            acks="all",
            linger_ms=10,
            retries=3,
        )
        log.info("kafka_producer_connected", extra={"brokers": _BROKERS})
        return _producer
    except Exception as e:
        log.warning("kafka_producer_unavailable: %s", e)
        return None


def publish_event(kind: str, payload: dict) -> bool:
    topic = TOPICS.get(kind)
    if not topic:
        return False
    p = _get_producer()
    if not p:
        # Soft fallback: log only
        log.info("kafka_skip_publish", extra={"topic": topic, "payload": payload})
        return False
    p.send(topic, payload)
    return True
