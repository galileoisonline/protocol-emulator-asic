# Host addresses

The host (the RP2350 on the demo board) uses these addresses to talk to the chip.
Other devices on UART, SPI or I2C never see them.

Every message starts with an 8-bit address that says **where** the data goes.
Think of numbered mailboxes: first the box number, then what to put in the box.

These numbers come from `chip_defs.py`. If the two ever differ, `chip_defs.py` is right.

## 1. All the addresses

| Address | What is there | Who shares it |
|---|---|---|
| 0 to 63 | the 64 rows (address 5 is row 5) | all engines |
| 64 to 79 | the 16 action patterns (address 66 is pattern 2) | all engines |
| 80 to 127 | not used | |
| 128 to 143 | engine 0 | engine 0 only |
| 144 to 159 | engine 1 | engine 1 only |
| 160 to 175 | engine 2 | engine 2 only |
| 176 to 191 | engine 3 | engine 3 only |
| 192 to 255 | not used | |

## 2. Inside each engine

| Item | What it is | Engine 0 | Engine 1 | Engine 2 | Engine 3 |
|---|---|---|---|---|---|
| 0 | W0 | 128 | 144 | 160 | 176 |
| 1 | W1 | 129 | 145 | 161 | 177 |
| 2 | W2 | 130 | 146 | 162 | 178 |
| 3 | W3 | 131 | 147 | 163 | 179 |
| 4 | Pin map | 132 | 148 | 164 | 180 |
| 5 | Settings | 133 | 149 | 165 | 181 |
| 6 | Control: run or stop, host flags | 134 | 150 | 166 | 182 |
| 8 | Next byte to send | 136 | 152 | 168 | 184 |
| 9 | Status and received byte (read only) | 137 | 153 | 169 | 185 |

Items 7 and 10 to 15 are spare.

**The formula:** address = 128 + 16 x engine + item.
For example, the next byte for engine 1 is 128 + 16 x 1 + 8 = 152.

## 3. How to read an address

An address is one 8-bit number, but its bits are cut into pieces. The spaces below only show the cuts.

**First 2 bits: what kind of thing is it?**

| First 2 bits | What it is for | Addresses | The other 6 bits |
|---|---|---|---|
| `00` | a row in the table | 0 to 63 | the row number |
| `01` | an action pattern | 64 to 79 | `00`, then the pattern number (4 bits) |
| `10` | something in an engine | 128 to 191 | the engine (2 bits), then the item (4 bits) |
| `11` | not used yet | 192 to 255 | |

**One example of each**

| Address | In bits | Meaning |
|---|---|---|
| 5 | `00 000101` | row 5 |
| 66 | `01 00 0010` | action pattern 2 |
| 136 | `10 00 1000` | engine 0, item 8: the next byte to send |

**For engines, change one piece at a time**

| Address | In bits | Meaning |
|---|---|---|
| 136 | `10 00 1000` | engine 0, item 8: the next byte to send |
| 152 | `10 01 1000` | engine **1**, item 8: the next byte to send |
| 137 | `10 00 1001` | engine 0, item **9**: status and received byte |
| 128 | `10 00 0000` | engine 0, item **0**: W0 |

The engine piece is worth 16, so each engine's addresses are 16 apart.

Rows and action patterns have no engine number, because all four engines share them.

**Why it is done this way:** the chip only looks at the first bits to know where to go, so it needs very little logic.

## 4. Examples

| The host wants to | Address | Data, in bytes |
|---|---|---|
| load UART send row 0 into row 0 | 0 = `00000000` | `00000001 00000000 10000000 01000000` |
| set W0 of engine 0 to 521 | 128 = `10000000` | `00000010 00001001` |
| send the letter "A" on engine 0 | 136 = `10001000` | `01000001` |
| read the status of engine 1 | 153 = `10011001` | the chip answers with 2 bytes |

A row has 25 bits, so 7 zeros go in front to make 4 whole bytes.

---

## 5. How a message travels, and what each bit means

**Agreed by Lily on Dec 25, 2026. The teammate's review is still to come, so nothing is frozen.**

### How a message travels

1. Enable goes low.
2. 8 address bits, highest bit first.
3. The data in whole bytes, highest bit first, with zeros in front if needed.
4. Enable goes high. A write takes effect now.

### Pins the host uses

| Job | Chip pin |
|---|---|
| enable | `ui_in[0]` |
| clock | `ui_in[1]` |
| host_to_chip | `ui_in[2]` |
| chip_to_host | `uo_out[3]` |

Check these against the drawing of the real demo board.

### Status (item 9), 16 bits, read only

The chip never speaks first, so the host reads the status again and again.

| Bit | Name | Bits |
|---|---|---|
| 13 | at_start | 1 |
| 12 | rx_overflow | 1 |
| 11 | tx_overflow | 1 |
| 10 | flag | 1 |
| 9 | rx_full | 1 |
| 8 | tx_full | 1 |
| 7 to 0 | rx_byte | 8 |

- `tx_full` = 1: a byte is still waiting, so do not send another one yet.
- `rx_full` = 1: `rx_byte` is new. Reading the status also empties that buffer, so keep the byte.
- `flag` = 1: the program raised its flag.
- `tx_overflow` or `rx_overflow` = 1: a byte was lost because the buffer was full.
- `at_start` = 1 and `tx_full` = 0: the engine has finished with everything you gave it.
  The SPI listener is the exception. It waits on two rows in turn, so `at_start` blinks.
  There, `rx_full` or `flag` tells you that a byte is finished.

### Control (item 6), 8 bits

| Bit | Name | Bits |
|---|---|---|
| 6 | clear_send_byte | 1 |
| 5 | clear_rx_overflow | 1 |
| 4 | clear_tx_overflow | 1 |
| 3 | clear_flag | 1 |
| 2 | host_flag2 | 1 |
| 1 | host_flag1 | 1 |
| 0 | run | 1 |

- `run`: 1 = run, 0 = stop and go back to the first row.
- The `clear_...` bits act once when you write a 1.
- All 8 bits are written together, so include `run` = 1 if the engine should keep running.

### Pin map (item 4), 32 bits

| Bit | Name | Bits |
|---|---|---|
| 27 to 25 | listen | 3 |
| 24 to 20 | pin_A | 5 |
| 19 to 15 | pin_B | 5 |
| 14 to 10 | pin_C | 5 |
| 9 to 5 | pin_D | 5 |
| 4 to 0 | pin_E | 5 |

Each pin is 5 bits: 2 for the group (`00` not connected, `01` in, `10` out, `11` io) and 3 for the number.
For example, io3 is `11 011`. `listen` has one bit each for A, B and C, where 1 means "only listen".

### Settings (item 5), 32 bits

| Bit | Name | Bits |
|---|---|---|
| 30 to 29 | watch_engine | 2 |
| 28 to 26 | idle | 3 |
| 25 | let_go | 1 |
| 24 | high_first | 1 |
| 23 to 16 | match_byte | 8 |
| 13 to 8 | bit_target | 6 |
| 5 to 0 | start_row | 6 |

### Full buffer rule

If a byte arrives while the buffer is full, keep the old byte, ignore the new one, and set the overflow bit.
