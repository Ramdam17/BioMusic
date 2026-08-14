"""Tests for the BLE latest-value cache (no hardware required)."""

from __future__ import annotations

import pytest

from biomusic.ble_reader import LatestValue


class FakeClock:
    """Manually advanced monotonic clock, for deterministic staleness tests."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def test_returns_zero_before_any_update():
    cache = LatestValue(stale_timeout=1.0, clock=FakeClock())
    assert cache.get() == 0
    assert cache.fresh is False


def test_decodes_uint16_little_endian():
    cache = LatestValue(stale_timeout=1.0, clock=FakeClock())
    cache.update(bytes([0x34, 0x12]))  # 0x1234 little-endian
    assert cache.get() == 0x1234


def test_decodes_full_range_value():
    cache = LatestValue(stale_timeout=1.0, clock=FakeClock())
    cache.update(bytes([0xFF, 0xFF]))
    assert cache.get() == 65535


def test_holds_value_while_fresh():
    clock = FakeClock()
    cache = LatestValue(stale_timeout=1.0, clock=clock)
    cache.update((2048).to_bytes(2, "little"))
    clock.advance(0.9)
    assert cache.get() == 2048
    assert cache.fresh is True


def test_returns_zero_once_stale():
    """A dropped BLE link must silence the note, not sustain it forever."""
    clock = FakeClock()
    cache = LatestValue(stale_timeout=1.0, clock=clock)
    cache.update((2048).to_bytes(2, "little"))
    clock.advance(1.5)
    assert cache.get() == 0
    assert cache.fresh is False


def test_recovers_after_new_update():
    clock = FakeClock()
    cache = LatestValue(stale_timeout=1.0, clock=clock)
    cache.update((2048).to_bytes(2, "little"))
    clock.advance(1.5)
    assert cache.get() == 0
    cache.update((100).to_bytes(2, "little"))
    assert cache.get() == 100


def test_ignores_short_payload():
    """A truncated notification must not corrupt the last good value."""
    cache = LatestValue(stale_timeout=1.0, clock=FakeClock())
    cache.update((500).to_bytes(2, "little"))
    cache.update(bytes([0x01]))  # 1 byte — malformed
    assert cache.get() == 500


def test_uses_first_two_bytes_of_longer_payload():
    cache = LatestValue(stale_timeout=1.0, clock=FakeClock())
    cache.update(bytes([0x34, 0x12, 0xAA, 0xBB]))
    assert cache.get() == 0x1234


def test_rejects_non_positive_stale_timeout():
    with pytest.raises(ValueError):
        LatestValue(stale_timeout=0.0)
