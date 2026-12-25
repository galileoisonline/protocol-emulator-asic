"""Every number the chip's parts must agree on, in one file.

Who reads it:
  table_model.py  the assembler and the Python model
  make_vh.py      writes chip_defs.vh, the same numbers for the Verilog

To change a number: edit it here, run  python3 make_vh.py , then run  python3 table_model.py .
Never edit chip_defs.vh by hand.

PART 1 is what a program is made of, and the host addresses.
PART 2 is what the host and the chip say to each other: the bits at each engine address, and the host port.

Status: agreed by Lily on Dec 25, 2026. The teammate has not reviewed it yet, so it is not frozen.
"""

# =====================================================================================
# PART 1: what a program is made of, and the host addresses
# =====================================================================================

# ---- Sizes ----
CLOCK_HZ = 60_000_000
ENGINES = 4
ROWS = 64                   # shared by all engines
ACTION_PATTERNS = 16        # shared by all engines
WAITS = 4                   # W0 to W3, separate for each engine
WAIT_BITS = 16              # longest wait is 65,535 ticks
COUNT_BITS = 6              # the bit counter counts up to 63
IN_PINS, OUT_PINS, TWO_WAY_PINS = 5, 7, 8     # in0-in4, out0-out6, io0-io7. The host port has the other 4.

# ---- One row: 25 bits ----
# In every list like this one, the first field is at the top (the highest bits).
ROW = [
    ("pins",      3),       # levels of A, B and C. A is the top bit
    ("action",    4),       # which action pattern
    ("wait",      2),       # which wait number
    ("condition", 4),       # which question to ask
    ("next_yes",  6),       # the row to go to if the answer is yes
    ("next_no",   6),       # the row to go to if the answer is no
]

# ---- One action pattern: 10 on/off bits. The number is the bit's position, and 0 is the lowest bit. ----
ACTIONS = {
    "start_timer": 0,
    "hold":        1,       # stay on this row until the timer is done
    "bit_to_A":    2,       # put the current data bit on pin A
    "keep_A":      3,       # leave pin A as it was
    "shift":       4,       # move to the next data bit, and take in pin D
    "count":       5,       # count one bit
    "clear":       6,       # set the bit count to 0
    "load":        7,       # take the next byte from the host
    "give":        8,       # hand the received byte to the host
    "flag":        9,       # raise this engine's flag
}

# ---- The 16 conditions ----
CONDITIONS = {
    "always":        0,
    "timer_done":    1,
    "A_high":        2,
    "B_high":        3,
    "C_high":        4,
    "D_high":        5,
    "bits_done":     6,     # the bit count has reached its target
    "bit_is_1":      7,     # the current data bit is 1
    "host_has_byte": 8,
    "host_flag1":    9,
    "host_flag2":   10,
    "byte_matches": 11,     # the received byte equals a loaded value  (built after milestone C)
    "crc_ok":       12,     # kept for a checksum or parity            (optional extra)
    "other_engine": 13,     # another engine's flag is up              (built after milestone C)
    "E_high":       14,
    # 15 is spare
}

# ---- Host addresses: 8 bits ----
ADDR_ROWS = 0               # 0 to 63: the rows
ADDR_ACTIONS = 64           # 64 to 79: the action patterns
ADDR_ENGINES = 128          # engine e starts at 128 + 16 x e
ADDR_PER_ENGINE = 16
ENGINE_ADDR = {             # add one of these to the engine's start
    "waits":     0,         # 0 to 3: W0 to W3
    "pin_map":   4,
    "settings":  5,
    "control":   6,         # run or stop, and host flags 1 and 2
    "send_byte": 8,         # the next byte for the engine to send
    "status":    9,         # read back: the status and the last received byte
}                           # 7 and 10 to 15 are spare

# =====================================================================================
# PART 2: what the host and the chip say to each other. The Python model does not use this part.
# =====================================================================================

# ---- How a real pin is written: 5 bits = which group (2 bits), then which one in the group (3 bits) ----
# io3 is 11 011. All zeros means "not connected", so a chip that has not been loaded drives nothing.
PIN_GROUPS = {"none": 0, "in": 1, "out": 2, "io": 3}
PIN_CODE = [("group", 2), ("number", 3)]

# ---- pin_map: which real pin each letter uses. 28 of the 32 bits. ----
PIN_MAP = [
    ("spare",  4),
    ("listen", 3),          # 1 = this pin only listens. One bit each for A, B and C. A is the top bit
    ("pin_A",  5),
    ("pin_B",  5),
    ("pin_C",  5),
    ("pin_D",  5),
    ("pin_E",  5),
]

# ---- settings: 27 of the 32 bits. Each group of 8 bits holds whole fields, so it is easy to read. ----
SETTINGS = [
    ("spare",        1),
    ("watch_engine", 2),    # whose flag condition 13 looks at    (for later, with condition 13)
    ("idle",         3),    # levels of A, B and C while the engine is stopped. A is the top bit
    ("let_go",       1),    # 1 = send "high" by letting go of the wire, as I2C needs
    ("high_first",   1),    # 1 = the highest bit of a byte goes first
    ("match_byte",   8),    # the value condition 11 compares with (for later, with condition 11)
    ("spare",        2),
    ("bit_target",   6),    # how many bits make bits_done true
    ("spare",        2),
    ("start_row",    6),    # the first row to run
]

# ---- control: 8 bits. The host writes all of them together. ----
CONTROL = [
    ("spare",             1),
    ("clear_send_byte",   1),   # throw away the byte that is waiting to be sent
    ("clear_rx_overflow", 1),   # the four "clear" bits act once, when a 1 is written. They are not stored
    ("clear_tx_overflow", 1),
    ("clear_flag",        1),
    ("host_flag2",        1),   # what each flag means is up to the program
    ("host_flag1",        1),
    ("run",               1),   # 1 = run. 0 = stop: go back to the start row and the idle levels
]

# ---- status: 16 bits, read by the host. The status is the first byte and the received byte is the second. ----
STATUS = [
    ("spare",       2),
    ("at_start",    1),     # the engine is on its start row, where it waits for work (see rule 5)
    ("rx_overflow", 1),     # a received byte was lost, because the host had not read the one before it
    ("tx_overflow", 1),     # a byte from the host was ignored, because one was already waiting
    ("flag",        1),     # the engine raised its flag
    ("rx_full",     1),     # the received byte below is new
    ("tx_full",     1),     # a byte is still waiting to be sent, so don't give another one yet
    ("rx_byte",     8),
]

# ---- Rules that go with these bits ----
# The host learns everything by reading the status again and again. The chip never speaks first.
# 1. Full buffer: keep the old byte, ignore the new one, and set the overflow bit. The same rule both ways.
# 2. Reading the status also empties the received byte's buffer, in the same tick as it is copied.
# 3. The flag and overflow bits stay up until the host clears them. If one is set and cleared in the
#    same tick, it stays up.
# 4. "load" with no byte waiting does nothing. No program does this, but random tests will.
# 5. at_start = 1 and tx_full = 0 means that the engine has finished with every byte the host gave, stop included.
#    This needs a program whose start row is the one row where it waits for work. The SPI listener waits on
#    rows 0 and 1 in turn, so there at_start blinks and the host should look at rx_full and the flag instead.

# ---- How a message looks on the host port ----
# Enable goes low, then 8 address bits, then the data, then enable goes high. A write takes effect at that point.
# The highest bit goes first, in the address and in the data.
# The data is a whole number of bytes. The value sits at the low end, with zeros in front:
#   a row is 7 zeros + 25 bits = 4 bytes, and an action pattern is 6 zeros + 10 bits = 2 bytes.
# The chip keeps only the last bits it needs, so it never has to look at the zeros.
# host_to_chip and chip_to_host are read when the clock rises, and they change when it falls (this is SPI mode 0).
# Only "status" can be read. Its 2 bytes follow the address with no gap.
HOST_HIGH_BIT_FIRST = 1
HOST_ENABLE_ACTIVE = 0      # enable is low during a message

# ---- Which Tiny Tapeout pins the host port uses ----
# On the RP2350 demo board these four all reach the same built-in SPI unit (SPI0: GPIO 17, 18, 19 and 36).
# Source: https://docs.fpgas.online/en/latest/boards/pmod/tinytapeout.html. Check it on the real board's drawing.
HOST_PINS = {"enable": "ui_in[0]", "clock": "ui_in[1]", "host_to_chip": "ui_in[2]", "chip_to_host": "uo_out[3]"}
# The pins that are left, in order:
#   in0-in4 = ui_in[3] to [7]    out0-out2 = uo_out[0] to [2]    out3-out6 = uo_out[4] to [7]    io0-io7 = uio[0] to [7]


# =====================================================================================
# Helpers, and checks that the numbers above fit together
# =====================================================================================
def width(fields):
    """How many bits a list of fields takes."""
    return sum(bits for _, bits in fields)

def places(fields):
    """[(name, lowest bit, number of bits)] for every field that is not spare."""
    out, low = [], width(fields)
    for name, bits in fields:
        low -= bits
        if name != "spare": out.append((name, low, bits))
    return out

def join(fields, **values):
    """Field values -> one number. Every field needs a value, and spare bits are 0."""
    word = 0
    for name, low, bits in places(fields):
        value = int(values.pop(name))
        if not 0 <= value < 1 << bits: raise ValueError(f"{name} = {value} does not fit in {bits} bits")
        word |= value << low
    if values: raise ValueError(f"no such field: {', '.join(values)}")
    return word

def split(fields, word):
    """One number -> {field: value}."""
    return {name: word >> low & (1 << bits) - 1 for name, low, bits in places(fields)}

def pin_code(pin):
    """"io3" -> 0b11011. None or "none" -> 0, which means not connected."""
    if pin in (None, "none"): return 0
    return join(PIN_CODE, group=PIN_GROUPS[pin[:-1]], number=pin[-1])

def address(engine, what):
    """address(1, "status") -> 153"""
    return ADDR_ENGINES + ADDR_PER_ENGINE * engine + ENGINE_ADDR[what]

def _check():
    def need(ok, message):
        if not ok: raise ValueError(f"chip_defs.py: {message}")
    row = {name: 1 << bits for name, bits in ROW}
    need(row["next_yes"] >= ROWS and row["next_no"] >= ROWS, f"next_yes and next_no are too short for {ROWS} rows")
    need(row["action"] >= ACTION_PATTERNS, f"the action field is too short for {ACTION_PATTERNS} patterns")
    need(row["wait"] >= WAITS, f"the wait field is too short for {WAITS} wait numbers")
    need(row["condition"] > max(CONDITIONS.values()), "the condition field is too short for the highest condition")
    need(len(set(CONDITIONS.values())) == len(CONDITIONS), "two conditions have the same number")
    need(sorted(ACTIONS.values()) == list(range(len(ACTIONS))), "the action bits must be 0, 1, 2 and so on, each used once")
    used = [ADDR_ROWS + k for k in range(ROWS)] + [ADDR_ACTIONS + k for k in range(ACTION_PATTERNS)]
    for e in range(ENGINES):
        used += [address(e, what) + k for what in ENGINE_ADDR for k in range(WAITS if what == "waits" else 1)]
    need(len(set(used)) == len(used), "two things have the same host address")
    need(max(used) < 256, "a host address does not fit in 8 bits")
    need(max(ENGINE_ADDR.values()) < ADDR_PER_ENGINE, "an engine has more addresses than its share")
    for name, fields in dict(ROW=ROW, PIN_MAP=PIN_MAP, SETTINGS=SETTINGS, CONTROL=CONTROL, STATUS=STATUS).items():
        need(width(fields) <= 32, f"{name} has {width(fields)} bits, but one address holds 32")
    settings = {name: 1 << bits for name, bits in SETTINGS}
    need(settings["start_row"] >= ROWS, f"start_row is too short for {ROWS} rows")
    need(settings["bit_target"] == 1 << COUNT_BITS, "bit_target and the bit counter need the same number of bits")
    need(settings["watch_engine"] >= ENGINES, f"watch_engine is too short for {ENGINES} engines")
    need(max(IN_PINS, OUT_PINS, TWO_WAY_PINS) <= 8, "a pin number does not fit in 3 bits")
_check()
