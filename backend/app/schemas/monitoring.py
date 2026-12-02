from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class MonitoringStart(BaseModel):
    model_config = ConfigDict(extra="forbid")

    interface: str = Field(default="en0", min_length=1, max_length=64)


class MonitoringStats(BaseModel):
    status: Literal["stopped", "starting", "running", "stopping", "failed"]
    interface: str | None
    captured_packets: int
    queued_packets: int
    processed_packets: int
    dropped_packets: int
    ignored_packets: int
    processing_errors: int
    queue_size: int

    # Detailed session metrics
    callback_packets_received: int = 0
    parsed_packets: int = 0
    queue_dropped_packets: int = 0
    ignored_non_ip_packets: int = 0
    ignored_out_of_scope_packets: int = 0
    malformed_packets: int = 0
    current_queue_size: int = 0
    maximum_queue_capacity: int = 16384
    packet_history_size: int = 0
    packet_history_capacity: int = 2000
    capture_started_at: str | None = None
    capture_duration: float = 0.0
    capture_interface: str | None = None
    active_capture_filter: str | None = None

    # Kernel / BPF / platform capture metrics (None when unavailable)
    kernel_capture_received: int | None = None
    kernel_capture_drops: int | None = None
    kernel_capture_status: Literal["available", "unavailable", "unsupported"] = "unavailable"
    interface_drop_metrics: dict[str, int | str] | None = None
    capture_buffer_bytes: int | None = None

    # Lifetime metrics
    lifetime_callback_packets_received: int = 0
    lifetime_parsed_packets: int = 0
    lifetime_queued_packets: int = 0
    lifetime_processed_packets: int = 0
    lifetime_queue_dropped_packets: int = 0
    lifetime_ignored_non_ip_packets: int = 0
    lifetime_ignored_out_of_scope_packets: int = 0
    lifetime_malformed_packets: int = 0
    lifetime_processing_errors: int = 0
