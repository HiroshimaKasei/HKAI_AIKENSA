"""Create an I/O driver from the station config."""

from __future__ import annotations

from aikensa.domain.station import IoConfig, ModbusIoConfig, SimIoConfig, SioIoConfig, SlmpIoConfig
from aikensa.hardware.errors import DriverUnavailableError
from aikensa.hardware.io.base import IoDriver


def create_io(cfg: IoConfig) -> IoDriver:
    if isinstance(cfg, SimIoConfig):
        from aikensa.hardware.io.sim import SimIo

        return SimIo(cfg.input_count, cfg.output_count)
    if isinstance(cfg, SioIoConfig):
        from aikensa.hardware.io.sio import SioIo

        return SioIo(cfg.host, cfg.port, cfg.timeout_s)
    if isinstance(cfg, ModbusIoConfig):
        from aikensa.hardware.io.modbus import ModbusIo

        return ModbusIo(cfg)
    if isinstance(cfg, SlmpIoConfig):
        from aikensa.hardware.io.slmp import SlmpIo

        return SlmpIo(cfg)
    raise DriverUnavailableError(f"unknown I/O driver for {cfg!r}")
