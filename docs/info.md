## How it works

This chip stores a serial protocol's state diagram as a table. Each row says what to do in one step, which yes/no question to ask, and which row to go to for each answer. Loading a different table gives the chip a different protocol.

The design is in progress. The current top module is still the Tiny Tapeout example, which adds `ui_in` and `uio_in`.

## How to test

Install Icarus Verilog and the Python packages in `test/requirements.txt`, then run `make -B` in the `test` folder.

## External hardware

None yet.
