# The Python model

This folder holds a **pretend version of the chip** that runs on a laptop.
Use it to try protocol programs before the Verilog exists, and later to check the Verilog against.

The model does not go on the chip. Only the Verilog does.

## What you need

Python 3. There is nothing else to install.
**Keep all the files in this folder together**, because they read each other.

## The files

| File | What it does | Do you edit it? |
|---|---|---|
| `chip_defs.py` | every shared number: row layout, actions, conditions, host addresses | yes, but agree on changes together first |
| `table_model.py` | the protocol programs, the assembler and the pretend chip | yes, to change or add programs |
| `send.py` | sends your data by UART and shows the bits on the wire | no |
| `check.py` | sends your data from one engine to another and checks that it arrives | no |
| `make_vh.py` | copies the numbers from `chip_defs.py` into `chip_defs.vh` | no |
| `chip_defs.vh` | the same numbers, for the Verilog | **never by hand** |

## Quick start

Open Terminal, go into this folder, and run:

```
python3 table_model.py
```

It prints the tables, then runs all the tests. **The last line should say `ALL OK`.**
Near the end it also lists pin choices that are refused. Those are meant to be there and are not errors.

### See the bits on the wire

```
$ python3 send.py
Send text or bits? (t/b): t
Your text: OK
byte 01001111 ( 79)   wire: start 0 | data 1 1 1 1 0 0 1 0 | stop 1
byte 01001011 ( 75)   wire: start 0 | data 1 1 0 1 0 0 1 0 | stop 1
```

UART sends the lowest bit first, so the data on the wire looks reversed.

### Check that data arrives

```
$ python3 check.py
Send text or bits? (t/b): t
Your text: Hi
sent 01001000 ( 72)   received 01001000 ( 72)   OK
sent 01101001 (105)   received 01101001 (105)   OK
ALL OK
received text: Hi
```

If you choose bits, type 8 for each byte, highest bit first. Spaces are optional.

## How to read a program

The programs are near the top of `table_model.py`. This is UART send:

```
pins: A=TX
waits: W0=521                    # one bit at 115200 baud
bits: 8
order: lowest bit first
idle: TX high
0: TX high                       | if host_has_byte -> 1 else 0
1: TX low, load, clear, wait W0  | -> 2
2: TX bit, shift, count, wait W0 | if bits_done -> 3 else 2
3: TX high, wait W0              | -> 0
```

**The lines at the top are settings.**

| Line | Meaning |
|---|---|
| `pins:` | the program's own names for the engine's pins. A, B and C send, D and E listen |
| `listen:` | names on A, B or C that only listen in this program |
| `waits:` | the wait numbers W0 to W3, in clock ticks. 60 ticks = 1 microsecond |
| `bits:` | how many bits to count before `bits_done` is true |
| `order:` | which end of a byte goes first |
| `idle:` | pin levels before the first row runs |
| `high: let go` | only for I2C: send a 1 by letting go of the wire |

**The numbered lines are rows.** Left of the `|` is what to do. Right of it is where to go next.

Row 2 says: put the data bit on TX, move to the next bit, count it, and wait W0 ticks. If all the bits are sent, go to row 3. If not, do row 2 again.

## Common changes

**Change the UART speed.** Change W0 in both UART programs. Ticks per bit = 60,000,000 / baud, so 9600 baud is 6250. In UART receive, W1 is half of W0.
`send.py`, `check.py` and the tests in `table_model.py` are written for 115200 baud, so they will not pass at another speed.

**Choose other real pins.** Change them in the `SETUP` block in `table_model.py`, or when you load a program:

```python
from table_model import Chip, UART_SEND

chip = Chip()
uart = chip.load(0, UART_SEND, TX="out0")    # engine 0 sends on real pin out0
```

The real pins are `in0` to `in4`, `out0` to `out6` and `io0` to `io7`. I2C needs `io` pins.

**Change a shared number.** Edit `chip_defs.py`, then run:

```
python3 make_vh.py
python3 table_model.py
```

## If something goes wrong

| What you see | What to do |
|---|---|
| `No module named 'chip_defs'` or `'table_model'` | put all the files in the same folder |
| `can't open file` | you are in another folder. Use `cd` to go into this one first |
| `a row uses W1, but the waits: line does not set it` | add W1 to that program's `waits:` line |
| `TX can't use in0 ...` | choose one of the pins that the message lists |
| the last line does not say `ALL OK` | undo your last change and run it again |

## What the model leaves out

- **The host port.** Bytes go straight into an engine, so the 4 host wires and the host addresses are not tested here.
- **The one-byte buffer.** In the model, any number of bytes can wait to be sent.
- **Speed and size.** Only a chip layout can show whether the design fits and runs at 60 MHz.
