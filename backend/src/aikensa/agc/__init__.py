"""AGC machine (branch ``agc``): tape / set inspection of AGC window-seal parts on a 5-part tray.

The PLC talks to AIKENSA over Modbus TCP (AIKENSA is the server): it writes the part number, lot, serial and
an instruction code into holding registers; AIKENSA inspects the 5 positions of the tray in one camera image
and writes per-position bit words back. Legacy reference: ``../AIKENSA_AGC`` (docs/AGC_LEGACY_NOTES.md).

Modules:
  registers  register map (config/agc/registers.yaml), decoding the PLC's words, encoding position bits
  modbus     the register bank and the Modbus TCP server serving it (pymodbus)
  parts      AGC part files (positions, tray, set / tape / re-inspection checks)
  check      the per-position check (part there? left / right keypoint offset, centre tiles): JXX_KENSA port
  tray       one tray: crops, checks, statuses, the bit words for the PLC
  store      results (per part / lot / serial, as the legacy table), counters, parts per hour
  controller the cycle: PLC instruction edges -> inspections -> registers, results, events
"""
