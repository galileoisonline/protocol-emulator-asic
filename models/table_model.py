#!/usr/bin/env python3
"""Small reference model of the loadable-state-machine chip.

It assembles the plain-text programs into 25-bit rows, loads them into ONE shared
64-row table and ONE shared 16-entry action table, then runs four engines at the
same time against independent models of the devices on the other end of the wires.

The row layout, the action bits, the condition numbers and the sizes come from chip_defs.py, which must be
in the same folder. A row is stored in the same order as a line of the program text, starting from the top bit.

Each program below starts with its own settings, then its rows:
  pins:   the program's own names for the engine's five pin letters. A, B and C send, D and E listen.
          D is the one that feeds the shift register, so incoming data goes there.
          These are NOT real chip pins. The real pins are chosen when the program is loaded (SETUP).
  listen: names on A, B or C that only listen in this program. The engine never drives them.
  waits:  this engine's wait table. "wait W0" in a row means "wait the number stored in W0".
          The numbers are clock ticks: 60 ticks = 1 microsecond. Anything after # is a note.
  bits:   how many bits make bits_done true
  order:  which end of the byte goes first
  idle:   pin levels before the first row runs (pins not named here start high)
  high:   "let go" means a 1 is sent by letting go of the wire (I2C needs this). Left out = drive it.
"""
import random, re
from functools import lru_cache
import chip_defs as defs
from chip_defs import ACTIONS, CONDITIONS, ENGINES, ROWS, WAITS

CLOCK, MIXES = defs.CLOCK_HZ, defs.ACTION_PATTERNS
CONDITION_NAMES = {number: name for name, number in CONDITIONS.items()}

UART_SEND = """
pins: A=TX
waits: W0=521                    # one bit at 115200 baud
bits: 8
order: lowest bit first
idle: TX high
0: TX high                       | if host_has_byte -> 1 else 0
1: TX low, load, clear, wait W0  | -> 2
2: TX bit, shift, count, wait W0 | if bits_done -> 3 else 2
3: TX high, wait W0              | -> 0
"""
UART_RECV = """
pins: D=RX
waits: W0=521 W1=260             # one bit at 115200 baud, and half a bit
bits: 8
order: lowest bit first
0:                               | if RX_high -> 0 else 1
1: clear, wait W1                | if RX_high -> 0 else 2
2: wait W0                       | -> 3
3: shift, count, wait W0         | if bits_done -> 4 else 3
4:                               | if RX_high -> 5 else 6
5: give                          | -> 0
6: flag                          | if RX_high -> 0 else 6
"""
# Row 0 waits so that SELECT stays high for at least half a clock between bytes. Many devices need that gap.
SPI = """
pins: A=MOSI B=SCLK C=SELECT D=MISO
waits: W0=30                                            # half a clock cycle at 1 MHz
bits: 8
order: highest bit first
idle: MOSI low, SCLK low, SELECT high
0: SCLK low, SELECT high, wait W0                       | if host_has_byte -> 1 else 0
1: SCLK low, SELECT low, load, clear, wait W0           | -> 2
2: MOSI bit, SCLK low, SELECT low, wait W0              | -> 3
3: MOSI keep, SCLK high, SELECT low, shift, count, wait W0 | if bits_done -> 4 else 2
4: SCLK low, SELECT low, give, wait W0                  | -> 0
"""
# host_flag1 = this is a read. host_flag2 = more bytes to come, so when the next
# byte is late the engine waits with the clock held low instead of ending early.
# D=SDA as well as A=SDA: D listens to the same wire that A sends on.
# If the device refuses a byte (or nobody answers the address), rows 22 to 25 raise the flag and throw away the
# rest of this message: every byte the host still gives, until host_flag2 goes down. Then comes a normal stop.
# So for a write the host can just carry on. For a read it must lower host_flag2 when it sees the flag.
# Row 21 tells a refusal from the chip's own "that was the last byte" at the end of a read: only a refusal
# still has the bit count at 8, because row 19 clears it.
I2C = """
pins: A=SDA B=SCL D=SDA
waits: W0=75                                 # half a clock cycle at 400 kHz
bits: 8
order: highest bit first
idle: SDA high, SCL high
high: let go
0: SDA high, SCL high, wait W0               | if host_has_byte -> 1 else 0
1: SDA low, SCL high, wait W0                | -> 2
2: SDA keep, SCL low, load, clear, wait W0   | -> 3
3: SDA bit, SCL low, wait W0                 | -> 4
4: SDA keep, SCL high                        | if SCL_high -> 5 else 4
5: SDA keep, SCL high, shift, count, wait W0 | if bits_done -> 6 else 3
6: SDA high, SCL low, wait W0                | -> 7
7: SDA keep, SCL high                        | if SCL_high -> 8 else 7
8: SDA keep, SCL high, wait W0               | if SDA_high -> 21 else 9
9: SDA high, SCL low, clear, wait W0         | if host_flag1 -> 17 else 10
10: SDA high, SCL low                        | if host_has_byte -> 2 else 11
11: SDA high, SCL low                        | if host_flag2 -> 10 else 12
12: SDA high, SCL low                        | if host_has_byte -> 2 else 13
13: SDA low, SCL low, wait W0                | -> 14
14: SDA low, SCL high                        | if SCL_high -> 15 else 14
15: SDA low, SCL high, wait W0               | -> 0
16: SDA high, SCL low, wait W0               | -> 17
17: SDA high, SCL high                       | if SCL_high -> 18 else 17
18: SDA high, SCL high, shift, count, wait W0| if bits_done -> 19 else 16
19: SDA high, SCL low, give, clear           | if host_flag2 -> 20 else 6
20: SDA low, SCL low, wait W0                | -> 7
21: SDA high, SCL low                        | if bits_done -> 22 else 13
22: SDA high, SCL low, flag                  | if host_has_byte -> 23 else 24
23: SDA high, SCL low, load, clear, wait W0  | -> 22
24: SDA high, SCL low                        | if host_flag2 -> 22 else 25
25: SDA high, SCL low                        | if host_has_byte -> 23 else 13
"""
# The chip as the SPI device that answers. The other side owns the clock and SELECT, so both are inputs.
# The host gives the answer byte first, and the program holds it until SELECT goes low.
# Row 14 raises the flag if a byte was cut short, or if the clock started with no answer ready.
# W0=1 adds no extra time. It is there so that these rows can reuse action patterns SPI and I2C already have.
# MISO is high whenever the chip is not selected. Add "high: let go" to share MISO with other devices.
SPI_LISTEN = """
pins: A=MISO B=SCLK C=SELECT D=MOSI
listen: SCLK, SELECT
waits: W0=1
bits: 8
order: highest bit first
idle: MISO high
0: MISO high                             | if host_has_byte -> 3 else 1
1: MISO high                             | if SELECT_high -> 0 else 2
2: MISO high                             | if SCLK_high -> 14 else 0
3: MISO high, load, clear, wait W0       | -> 4
4: MISO high                             | if SELECT_high -> 4 else 5
5: MISO bit, wait W0                     | if SCLK_high -> 7 else 6
6: MISO bit, wait W0                     | if SELECT_high -> 4 else 5
7: MISO keep, shift, count, wait W0      | -> 8
8: MISO keep                             | if bits_done -> 12 else 9
9: MISO keep                             | if SCLK_high -> 9 else 10
10: MISO bit, wait W0                    | if SCLK_high -> 7 else 11
11: MISO bit, wait W0                    | if SELECT_high -> 14 else 10
12: MISO keep                            | if SCLK_high -> 12 else 13
13: MISO high, give                      | -> 0
14: MISO high, flag                      | if SELECT_high -> 0 else 14
"""
# SPI with a fifth wire: the device raises READY when it can take the next byte. Row 1 waits for it.
SPI_READY = """
pins: A=MOSI B=SCLK C=SELECT D=MISO E=READY
waits: W0=30                                            # half a clock cycle at 1 MHz
bits: 8
order: highest bit first
idle: MOSI low, SCLK low, SELECT high
0: SCLK low, SELECT high, wait W0                       | if host_has_byte -> 1 else 0
1: SCLK low, SELECT high                                | if READY_high -> 2 else 1
2: SCLK low, SELECT low, load, clear, wait W0           | -> 3
3: MOSI bit, SCLK low, SELECT low, wait W0              | -> 4
4: MOSI keep, SCLK high, SELECT low, shift, count, wait W0 | if bits_done -> 5 else 3
5: SCLK low, SELECT low, give, wait W0                  | -> 0
"""

# ---- Choose the real pins here, when loading. Nothing above this line knows about real pins. ----
# The numbers are places in each group, not final package pins. The other 3 inputs and 1 output
# are used by the host port, which loads the chip.
INPUTS = [f"in{k}" for k in range(defs.IN_PINS)]         # can only listen
OUTPUTS = [f"out{k}" for k in range(defs.OUT_PINS)]      # can only send
TWO_WAY = [f"io{k}" for k in range(defs.TWO_WAY_PINS)]   # can do both, and can let go of the wire
SETUP = {                                     # label: (engine number, program, real pin for each name)
    "uart_send": (0, UART_SEND, dict(TX="out0")),
    "uart_recv": (1, UART_RECV, dict(RX="in0")),
    "spi":       (2, SPI, dict(MOSI="out1", SCLK="out2", SELECT="out3", MISO="in1")),
    "i2c":       (3, I2C, dict(SDA="io0", SCL="io1")),
}

# Where each field sits inside a row is set by ROW in chip_defs.py and nowhere else.
def pack(pins, action, wait, cond, yes, no):
    return defs.join(defs.ROW, pins=pins, action=action, wait=wait, condition=cond, next_yes=yes, next_no=no)

@lru_cache(maxsize=None)                      # remembers the answer, because the engines ask on every tick
def unpack(row):
    """row -> (pins, action, wait, condition, next-if-yes, next-if-no), in this order for any ROW layout"""
    f = defs.split(defs.ROW, row)
    return f["pins"], f["action"], f["wait"], f["condition"], f["next_yes"], f["next_no"]

def split_program(text):
    """text -> ({"pins": "A=TX", "waits": "W0=521", ...}, [row lines])"""
    head, rows = {}, []
    for line in text.strip().splitlines():
        line = line.split("#")[0].strip()
        if not line: continue
        name, rest = line.split(":", 1)
        if name.isdigit(): rows.append(line); continue
        assert name in ("pins", "listen", "waits", "bits", "order", "idle", "high"), f"unknown setting: {name}"
        assert name not in head and not rows, f"{name}: must appear once, above the rows"
        head[name] = rest.strip()
    return head, rows

def pin_letters(head):
    return dict(p.split("=") for p in head["pins"].split())                    # "A=TX" -> {"A": "TX"}

def pin_names(head):
    names = {}
    for letter, name in pin_letters(head).items(): names.setdefault(name, letter)
    return names                                                               # "A=TX" -> {"TX": "A"}

def listen_only(head):
    """The letters among A, B and C that this program only listens on."""
    names, out = pin_names(head), []
    for name in filter(None, (w.strip() for w in head.get("listen", "").split(","))):
        assert name in names, f"listen: names {name}, but the pins: line does not"
        assert names[name] in "ABC", f"{name} is on {names[name]}, which always listens. Take it out of the listen: line"
        out.append(names[name])
    return out

def settings(text):
    """text -> the numbers loaded into one engine: wait table, bit count, bit order, idle pins, listen-only pins."""
    head, rows = split_program(text)
    for name in ("waits", "bits", "order"): assert name in head, f"the program has no {name}: line"
    waits, idle = [0] * WAITS, [1] * 3
    given = dict(w.split("=") for w in head["waits"].split())
    for name, ticks in given.items():
        assert name in [f"W{k}" for k in range(WAITS)] and 0 < int(ticks) < 1 << defs.WAIT_BITS, f"bad wait: {name}={ticks}"
        waits[int(name[1])] = int(ticks)
    for name in re.findall(r"wait (\w+)", "\n".join(rows)):
        assert name in given, f"a row uses {name}, but the waits: line does not set it"
    for word in filter(None, head.get("idle", "").split(",")):
        pin, level = word.split(); letter = pin_names(head)[pin]
        assert letter in "ABC" and letter not in listen_only(head), f"idle: sets {pin}, but {pin} only listens"
        idle["ABC".index(letter)] = {"high": 1, "low": 0}[level]
    most = (1 << defs.COUNT_BITS) - 1
    assert 0 < int(head["bits"]) <= most, f"bits: must be 1 to {most}"
    msb_first = {"highest bit first": True, "lowest bit first": False}[head["order"]]
    let_go = {"let go": True, "drive": False}[head.get("high", "drive")]
    return dict(waits=waits, msb_first=msb_first, target=int(head["bits"]), idle=idle, let_go=let_go,
                listen=listen_only(head))

def assemble(text, base, mixes):
    """text -> list of 25-bit rows; adds any new action mix to the shared list."""
    head, lines = split_program(text)
    alias, out, quiet = pin_names(head), [], listen_only(head) + ["D", "E"]
    for line in lines:
        num, rest = line.split(":", 1)
        left, right = rest.split("|")
        assert int(num) == len(out)
        level, acts, wait = {"A": 0, "B": 0, "C": 0}, set(), 0
        for w in filter(None, (s.strip() for s in left.split(","))):
            parts = w.split()
            if parts[0] in alias:
                p = alias[parts[0]]
                assert p not in quiet, f"row {num} sets {parts[0]}, but {parts[0]} only listens"
                if parts[1] == "bit":    assert p == "A"; acts.add("bit_to_A")
                elif parts[1] == "keep": assert p == "A"; acts.add("keep_A")
                else: level[p] = {"high": 1, "low": 0}[parts[1]]
            elif parts[0] == "wait":
                acts |= {"start_timer", "hold"}; wait = int(parts[1][1])
            else:
                assert parts[0] in ACTIONS, w; acts.add(parts[0])
        m = re.fullmatch(r"\s*(?:if (\w+) )?-> (\d+)(?: else (\d+))?\s*", right)
        c, y, n = m.group(1) or "always", int(m.group(2)), m.group(3)
        n = y if n is None else int(n)
        if c.endswith("_high"): c = alias[c[:-5]] + "_high"
        mask = sum(1 << ACTIONS[a] for a in acts)
        if mask not in mixes: mixes.append(mask)
        assert len(mixes) <= MIXES, "too many action mixes"
        pins = level["A"] << 2 | level["B"] << 1 | level["C"]
        row = pack(pins, mixes.index(mask), wait, CONDITIONS[c], y + base, n + base)
        out.append(row)
    return out

class Engine:
    def __init__(s, chip, start, waits, msb_first, target=8, idle=(1, 1, 1), let_go=False, listen=()):
        s.chip, s.start, s.state, s.waits = chip, start, start, waits
        s.msb, s.target, s.let_go = msb_first, target, let_go
        s.sends = [k for k in "ABC" if k not in listen]   # the letters this engine drives
        s.pin_map = {}                        # pin letter -> real pin, filled in by Chip.load
        s.first, s.timer, s.holding = True, 0, False
        s.sr = s.count = 0
        s.pin = list(idle)                    # A, B, C
        s.sync = [[1] * 5, [1] * 5]           # two flip-flops per input
        s.tx, s.rx, s.flags, s.flag1, s.flag2 = [], [], 0, 0, 0
        s.trace = []
    def step(s, wires):                       # wires = levels of A, B, C, D, E right now
        i = s.sync[1]
        pins, act, wait, cond, yes, no = unpack(s.chip.rows[s.state])
        a = s.chip.mixes[act] if s.first else 0
        on = lambda name: a >> ACTIONS[name] & 1
        cur = s.sr >> 7 & 1 if s.msb else s.sr & 1
        left = s.waits[wait] if on("start_timer") else s.timer
        holding = (on("hold") if s.first else s.holding) and left > 1
        c = {"always": 1, "timer_done": left <= 1, "A_high": i[0], "B_high": i[1], "C_high": i[2], "D_high": i[3],
             "E_high": i[4], "bits_done": s.count == s.target, "bit_is_1": cur, "host_has_byte": bool(s.tx),
             "host_flag1": s.flag1, "host_flag2": s.flag2}.get(CONDITION_NAMES.get(cond), 0)   # the rest: not in the model yet
        nxt = s.state if holding else (yes if c else no)
        if s.first:
            s.trace.append(s.state)
            lv = [pins >> 2 & 1, pins >> 1 & 1, pins & 1]
            if on("bit_to_A"): lv[0] = cur
            elif on("keep_A"): lv[0] = s.pin[0]
            s.pin = lv
        if on("give"): s.rx.append(s.sr)
        if on("flag"): s.flags += 1
        if on("load"): s.sr = s.tx.pop(0)     # load beats shift
        elif on("shift"): s.sr = (s.sr << 1 & 255 | i[3]) if s.msb else (s.sr >> 1 | i[3] << 7)
        if on("clear"): s.count = 0
        elif on("count"): s.count = (s.count + 1) % (1 << defs.COUNT_BITS)
        s.timer = max(left - 1, 0)
        s.first, s.holding, s.state = not holding, holding, nxt
        s.sync = [list(wires), s.sync[0]]

def check_pins(text, pins):
    """Stops with a plain message if this program can't work on these real pins."""
    head, rows = split_program(text)
    letters, let_go, quiet = pin_letters(head), settings(text)["let_go"], listen_only(head)
    names, sends_on = list(pin_names(head)), {}
    ins, outs, two = (f"{group[0]} to {group[-1]}" for group in (INPUTS, OUTPUTS, TWO_WAY))
    for name in names:
        if name not in pins: raise ValueError(f"No real pin was chosen for {name}. This program needs: {', '.join(names)}.")
    for name, real in pins.items():
        if name not in names: raise ValueError(f"This program has no pin called {name}. It has: {', '.join(names)}.")
        if real not in INPUTS + OUTPUTS + TWO_WAY:
            raise ValueError(f"There is no pin {real}. The pins are {ins}, {outs} and {two}.")
        sends = any(letters.get(k) == name for k in "ABC" if k not in quiet)
        listens = any(letters.get(k) == name for k in quiet + ["D", "E"]) or any(f"if {name}_high" in r for r in rows)
        if sends and let_go: ok, why = TWO_WAY, f"has to let go of its wire, and only {two} can do that"
        elif sends and listens: ok, why = TWO_WAY, f"sends and listens, and only {two} can do both"
        elif sends: ok, why = OUTPUTS + TWO_WAY, f"sends, so it needs one of {outs} or {two}"
        else: ok, why = INPUTS + TWO_WAY, f"listens, so it needs one of {ins} or {two}"
        if real not in ok: raise ValueError(f"{name} can't use {real}. {name} {why}.")
        if sends and real in sends_on: raise ValueError(f"{sends_on[real]} and {name} can't both send on {real}.")
        if sends: sends_on[real] = name

class Chip:
    """The shared tables, four engines, and the pin maps that join the engines to the real pins."""
    def __init__(s):
        s.rows, s.used, s.mixes, s.programs = [0] * ROWS, 0, [], {}
        s.engines = [None] * ENGINES
        s.senders = {}                                             # real pin -> [(engine, which of A B C)]
    def load(s, number, text, /, **pins):
        """Example: chip.load(0, UART_SEND, TX="out0"). Two engines can load the same program:
        they share its rows, and each engine keeps its own pins and settings."""
        if number not in range(ENGINES): raise ValueError(f"There is no engine {number}. The engines are 0 to {ENGINES - 1}.")
        check_pins(text, pins)
        head, lines = split_program(text)
        new = settings(text)
        others = [e for k, e in enumerate(s.engines) if e and k != number]
        for letter, name in pin_letters(head).items():
            for e in others:
                if letter in "ABC" and letter not in new["listen"] and pins[name] in [e.pin_map.get(k) for k in e.sends] and not (new["let_go"] and e.let_go):
                    raise ValueError(f"{name} can't use {pins[name]}. Engine {s.engines.index(e)} already sends on that pin.")
        key = head["pins"], head.get("listen"), tuple(lines)
        if key not in s.programs:
            mixes = list(s.mixes); rows = assemble(text, s.used, mixes)
            if s.used + len(rows) > ROWS: raise ValueError(f"The table is full: {ROWS} rows.")
            s.rows[s.used:s.used + len(rows)] = rows
            s.programs[key] = s.used; s.used += len(rows); s.mixes = mixes
        engine = s.engines[number] = Engine(s, s.programs[key], **new)
        engine.pin_map = {letter: pins[name] for letter, name in pin_letters(head).items()}
        s.senders = {}
        for e in filter(None, s.engines):
            for k, letter in enumerate("ABC"):
                if letter in e.pin_map and letter in e.sends: s.senders.setdefault(e.pin_map[letter], []).append((e, k))
        return engine
    def level(s, real, outside=1):
        """Level of a real pin. outside = what the device on the wire does (1 also means "nothing")."""
        v = outside
        for e, k in s.senders.get(real, ()):
            assert e.let_go or outside or not e.pin[k], f"short circuit on {real}: chip drives 1, device pulls to 0"
            v &= e.pin[k]
        return v
    def step(s, outside):
        """One clock tick. outside = {real pin: level from the device on it}."""
        engines = [e for e in s.engines if e]
        seen = {p: s.level(p, outside.get(p, 1)) for e in engines for p in e.pin_map.values() if p not in OUTPUTS}
        for e in engines: e.step([seen.get(e.pin_map.get(letter), 1) for letter in "ABCDE"])

def build(setup=SETUP):
    chip = Chip(); chip.base, chip.labels = {}, {}
    for label, (number, text, pins) in setup.items():
        chip.labels[label] = chip.load(number, text, **pins); chip.base[label] = chip.labels[label].start
    return chip

class I2CTarget:
    """Independent target at address 0x48 that also stretches the clock. refuse = which data byte it refuses (0 = first)."""
    def __init__(s, reply, refuse=None):
        s.sda = s.scl = 1; s.ps = s.pc = 1; s.log = []; s.active = False
        s.reply = list(reply); s.stretch = 0; s.refuse, s.taken = refuse, 0
    def step(s, sda, scl):
        if s.stretch:
            s.stretch -= 1
            if not s.stretch: s.scl = 1
        if s.pc and scl and s.ps and not sda: s.log.append("START"); s.active, s.n, s.b, s.mode, s.sda = True, 0, 0, "addr", 1
        elif s.pc and scl and not s.ps and sda: s.log.append("STOP"); s.active, s.sda = False, 1
        elif s.active and not s.pc and scl:                       # clock rises: read
            if s.n < 8: s.b = s.b << 1 | sda
            elif s.mode == "read": s.acked = not sda; s.log.append("ack" if s.acked else "nack")
            s.n += 1
        elif s.active and s.pc and not scl:                       # clock falls: change data
            s.sda = 1
            if s.n == 8:
                if s.mode == "addr":
                    s.hit = s.b >> 1 == 0x48; s.rd = s.b & 1; s.log.append(("addr", s.b >> 1, s.rd))
                elif s.mode == "write": s.log.append(("wrote", s.b)); s.hit = s.taken != s.refuse; s.taken += 1
                if s.mode != "read" and s.hit: s.sda = 0           # acknowledge
                elif s.mode != "read": s.log.append("refused")
                s.scl, s.stretch = 0, 200                          # hold the clock: "wait"
            elif s.n == 9:
                if s.mode in ("addr", "write"): s.mode = "done" if not s.hit else "read" if s.rd else "write"
                elif s.mode == "read" and not s.acked: s.mode = "done"
                s.n = s.b = 0
                if s.mode == "read": s.out = s.reply.pop(0)
            if s.mode == "read" and s.n < 8: s.sda = s.out >> (7 - s.n) & 1
        s.ps, s.pc = sda, scl

def run(seed=1, nbytes=6, i2c_read=False, setup=SETUP):
    rnd = random.Random(seed); rb = lambda n: [rnd.randrange(256) for _ in range(n)]
    chip = build(setup)
    ut, ur, sp, ic = (chip.labels[k] for k in ("uart_send", "uart_recv", "spi", "i2c"))
    real = {name: p for _, _, pins in setup.values() for name, p in pins.items()}   # "TX" -> "out0"
    TX, RX, MOSI, SCLK, SELECT, MISO, SDA, SCL = (
        real[k] for k in ("TX", "RX", "MOSI", "SCLK", "SELECT", "MISO", "SDA", "SCL"))
    sent = {k: rb(nbytes) for k in ("ut", "ur", "sp", "miso", "ic")}
    ut.tx, sp.tx = list(sent["ut"]), list(sent["sp"])
    ic_queue = [0x48 << 1 | i2c_read] + ([] if i2c_read else list(sent["ic"]))
    ic.flag1 = i2c_read; ic.flag2 = True; ic_next = 0
    target = I2CTarget(sent["ic"])
    # the far-end UART talks at exactly 115200 baud (520.83 ticks a bit)
    frame = [1] * 3 + sum(([0] + [v >> k & 1 for k in range(8)] + [1, 1] for v in sent["ur"]), [])
    tpb = CLOCK / 115200
    tx_wave, slave_in, slave_out = [], [], list(sent["miso"])
    s_bit = s_reg = 0; prev_ck, prev_cs, miso = 0, 1, 0
    high, gap = 0, 1 << 30                                           # shortest time SELECT is high between bytes
    T = int(tpb * (11 * nbytes + 8))
    for t in range(T):
        rx = frame[int(t / tpb)] if t / tpb < len(frame) else 1
        chip.step({RX: rx, MISO: miso, SDA: target.sda, SCL: target.scl})
        if i2c_read and len(ic.rx) >= nbytes - 1: ic.flag2 = 0
        if ic_queue and not ic.tx and t >= ic_next:                # one-byte buffer, and the host is often late
            ic.tx.append(ic_queue.pop(0)); ic_next = t + rnd.randrange(4000)
            if not ic_queue and not i2c_read: ic.flag2 = False
        target.step(chip.level(SDA, target.sda), chip.level(SCL, target.scl))
        mosi, ck, cs = map(chip.level, (MOSI, SCLK, SELECT))       # SPI mode 0 device
        if prev_cs and not cs and slave_in: gap = min(gap, high)
        high = high + 1 if cs else 0
        if prev_cs and not cs: s_reg, s_bit = slave_out.pop(0), 0; miso = s_reg >> 7
        if not cs and ck and not prev_ck: s_in = (s_in << 1 | mosi) & 255 if s_bit else mosi; s_bit += 1
        if not cs and prev_ck and not ck:
            if s_bit == 8: slave_in.append(s_in)
            else: miso = s_reg >> (7 - s_bit) & 1
        prev_ck, prev_cs = ck, cs
        tx_wave.append(chip.level(TX))
    got, t = [], 0                                                 # far-end UART reads our TX wire
    while t < T - 10 * tpb:
        if tx_wave[t]: t += 1; continue
        smp = [tx_wave[int(t + (k + .5) * tpb)] for k in range(10)]
        assert smp[0] == 0 and smp[9] == 1, "framing"
        got.append(sum(v << k for k, v in enumerate(smp[1:9]))); t = int(t + 9.5 * tpb)
    res = {"UART send": got == sent["ut"], "UART receive": ur.rx == sent["ur"] and not ur.flags,
           "SPI out": slave_in == sent["sp"], "SPI in": sp.rx == sent["miso"],
           "SPI SELECT gap": gap >= sp.waits[0]}
    want = ["START", ("addr", 0x48, int(i2c_read))]
    if i2c_read:
        want += ["ack"] * (nbytes - 1) + ["nack", "STOP"]; res["I2C read"] = ic.rx == sent["ic"] and target.log == want
    else:
        want += [("wrote", v) for v in sent["ic"]] + ["STOP"]; res["I2C write"] = target.log == want
    bit = round(tpb)                                               # what one bit should measure: 521 ticks
    edges = [i for i in range(1, T) if tx_wave[i] != tx_wave[i - 1]]
    res["bit edges exact"] = all((e - edges[0]) % bit == 0 for e in edges if e < edges[0] + 10 * bit)
    return chip, res, ut, dict(ic=target.log)

def shuffled(seed):
    """The same four programs on random pins that are allowed."""
    rnd = random.Random(seed); two = rnd.sample(TWO_WAY, 8); real = dict(SDA=two.pop(), SCL=two.pop())
    outs, ins = rnd.sample(OUTPUTS + two[:3], 10), rnd.sample(INPUTS + two[3:], 8)
    for name in ("TX", "MOSI", "SCLK", "SELECT"): real[name] = outs.pop()
    for name in ("RX", "MISO"): real[name] = ins.pop()
    return {label: (k, text, {name: real[name] for name in pins}) for label, (k, text, pins) in SETUP.items()}

def two_uarts():
    """The same two UART programs, each on two engines with different real pins, all running at once."""
    chip = Chip()
    send1, recv1 = chip.load(0, UART_SEND, TX="out0"), chip.load(1, UART_RECV, RX="in3")
    send2, recv2 = chip.load(2, UART_SEND, TX="io5"), chip.load(3, UART_RECV, RX="io2")
    one, two = list(b"first line"), list(b"other line")
    send1.tx, send2.tx = list(one), list(two)
    for _ in range(12 * 10 * 521):                                 # two loose wires: out0 to in3, io5 to io2
        chip.step({"in3": chip.level("out0"), "io2": chip.level("io5")})
    return chip, recv1.rx == one and recv2.rx == two and not recv1.flags + recv2.flags

NO_WIRES = dict(MOSI="io2", SCLK="io3", SELECT="io4", MISO="io5")   # both SPI engines use the same two-way pins

def spi_pair(seed=1, half=30, delay=0, jumpers=False, nbytes=12):
    """SPI on engine 2 talks to SPI_LISTEN on engine 3, while engines 0 and 1 run UART send and receive.
    half = half an SPI clock, in ticks. delay = extra ticks for a level to get from pin to pin.
    The two sides share two-way pins, so no wires are needed. With jumpers, wires join out/io pins to in pins."""
    rnd = random.Random(seed); chip = Chip()
    a = dict(MOSI="out1", SCLK="out2", SELECT="out3", MISO="in1") if jumpers else NO_WIRES
    b = dict(MOSI="in2", SCLK="in3", SELECT="in4", MISO="out4") if jumpers else NO_WIRES
    ut, ur = chip.load(0, UART_SEND, TX="out0"), chip.load(1, UART_RECV, RX="in0")
    lead = chip.load(2, SPI.replace("W0=30", f"W0={half}"), **a)
    answer = chip.load(3, SPI_LISTEN, **b)
    out, back, text = ([rnd.randrange(256) for _ in range(nbytes)] for _ in range(3))
    q_out, q_back, ut.tx = list(out), list(back), list(text)
    late = [{} for _ in range(delay + 1)]                          # levels on their way from pin to pin
    for t in range(12 * nbytes * 521):
        now = {b[n]: chip.level(a[n]) for n in ("MOSI", "SCLK", "SELECT")} | {a["MISO"]: chip.level(b["MISO"])}
        late = [now | {"in0": chip.level("out0")}] + late[:-1]
        if jumpers or not delay: chip.step(late[-1])
        else:                                                      # shared pins: what is read is older than what is sent
            seen = late[-1]
            for e in chip.engines: e.step([seen.get(e.pin_map.get(k), 1) for k in "ABCDE"])
        if q_back and not answer.tx: answer.tx.append(q_back.pop(0))         # one-byte buffers
        if q_out and not lead.tx and t > 100 and rnd.random() < .01: lead.tx.append(q_out.pop(0))
    return chip, answer.rx == out and lead.rx == back and ur.rx == text and not answer.flags + ur.flags

def outside_controller(seed=1, half=30.0, share=False, bursts=25):
    """SPI_LISTEN against an independent SPI controller whose clock is not in step with the chip's.
    Bursts of 1 to 4 bytes, some cut short, some with no answer ready, and (share=True) other traffic in between."""
    rnd = random.Random(seed); chip = Chip()
    pins = dict(MISO="io5", SCLK="in3", SELECT="in4", MOSI="in2")
    text = SPI_LISTEN.replace("idle:", "high: let go\nidle:") if share else SPI_LISTEN
    e = chip.load(3, text, **pins)
    wire = dict(SCLK=0, SELECT=1, MOSI=0, OTHER=1); clock = [0.0, 0]
    good, answers, queue = [], [], []
    def run(ticks):                                                # let that much time pass on the chip
        clock[0] += ticks
        while clock[1] < clock[0]:
            if queue and not e.tx: e.tx.append(queue.pop(0))
            chip.step({pins["SCLK"]: wire["SCLK"], pins["SELECT"]: wire["SELECT"], pins["MOSI"]: wire["MOSI"], "io5": wire["OTHER"]})
            clock[1] += 1
    def bit(v):                                                    # one clock pulse; returns MISO just before it rises
        wire["MOSI"] = v; run(half); m = chip.level("io5", wire["OTHER"]); wire["SCLK"] = 1; run(half); wire["SCLK"] = 0
        return m
    ok = True
    for n in range(bursts):
        kind = rnd.choice(["full"] * 4 + ["cut", "late"]); size = rnd.randint(1, 4)
        data, reply = ([rnd.randrange(256) for _ in range(size)] for _ in range(2))
        if kind != "full": data, reply = data[:1], reply[:1]
        if kind != "late": queue.extend(reply)
        run(rnd.uniform(20, 90)); before, flags = len(e.rx), e.flags
        if share:                                                  # the controller talks to another device
            for _ in range(8):
                wire["OTHER"] = rnd.randrange(2); ok &= bit(rnd.randrange(2)) == wire["OTHER"]
            wire["OTHER"] = 1; run(half)
        wire["SELECT"] = 0; seen = []
        for v in data:
            nbits = rnd.randint(1, 7) if kind == "cut" else 8
            seen.append([bit(v >> (7 - k) & 1) for k in range(nbits)])
        run(half); wire["SELECT"] = 1; run(20)
        want = [[v >> (7 - k) & 1 for k in range(len(b))] for v, b in zip(reply, seen)]
        if kind == "full": ok &= seen == want and e.rx[before:] == data and e.flags == flags
        else: ok &= len(e.rx) == before and e.flags > flags and (kind == "late" or seen == want)
    return ok

def ready_wire(seed=1, nbytes=10):
    """SPI_READY against an independent device that is often busy. No byte may start while it is."""
    rnd = random.Random(seed); chip = Chip()
    e = chip.load(0, SPI_READY, MOSI="out1", SCLK="out2", SELECT="out3", MISO="in1", READY="in2")
    out, back = ([rnd.randrange(256) for _ in range(nbytes)] for _ in range(2))
    got, busy, n, reg, before, ok, waited = [], 500, 0, 0, (0, 1), True, 0
    for t in range(nbytes * 3500):
        if t == 10: e.tx = list(out)                               # by now READY has passed its two flip-flops
        ck, cs = chip.level("out2"), chip.level("out3"); miso = back[len(got)] >> (7 - min(n, 7)) & 1 if len(got) < nbytes else 0
        if before[1] and not cs: ok &= not busy; n = reg = 0
        if not cs and ck and not before[0]: reg = reg << 1 | chip.level("out1")
        if not cs and before[0] and not ck:
            n += 1
            if n == 8: got.append(reg); busy = rnd.randrange(1, 3000)
        elif busy: busy -= 1
        waited += bool(busy and cs and e.tx); before = ck, cs
        chip.step({"in1": miso, "in2": not busy})
    return ok and got == out and e.rx == back and waited > 0

def refused_byte(seed=1):
    """I2C messages one after another, where many are refused while the host's next byte is already waiting.
    A refused message must stop, raise the flag and send nothing more. The next message must still be right."""
    rnd = random.Random(seed); chip = Chip(); target = I2CTarget([])
    e = chip.load(3, I2C, SDA="io0", SCL="io1")
    ok, waiting = True, False
    jobs = [(0, "good"), (0, "address"), (0, "data"), (1, "good"), (1, "address")] * 3; rnd.shuffle(jobs)
    for read, kind in jobs:                                        # read or write, and what the device refuses
        size = rnd.randint(1, 5); data = [rnd.randrange(256) for _ in range(size)]
        addr = 0x23 if kind == "address" else 0x48
        target.reply, target.log, target.taken = list(data), [], 0
        target.refuse = rnd.randrange(size) if kind == "data" else None
        want = ["START", ("addr", addr, read)]
        if kind == "address": want += ["refused"]
        elif read: want += ["ack"] * (size - 1) + ["nack"]
        else:
            want += [("wrote", v) for v in data[:size if kind == "good" else target.refuse + 1]]
            want += ["refused"] * (kind == "data")
        queue, late, flags, got = [addr << 1 | read] + ([] if read else data), rnd.choice([0, 0, 900]), e.flags, len(e.rx)
        e.flag1, e.flag2 = read, int(size > 1 or not read); lower = give = None; t = after = 0
        while after < 400 and t < 60000:                           # keep watching for a while after the stop
            if queue and not e.tx and (give is None or t >= give): # the host never looks at the flag in a write
                e.tx.append(queue.pop(0)); give = t + rnd.randint(0, late)
                if not queue and not read: lower = t + rnd.choice([0, 0, rnd.randrange(60)])   # that was the last byte
            if read and lower is None and (len(e.rx) - got >= size - 1 or e.flags > flags): lower = t + rnd.randrange(60)
            if lower is not None and t >= lower: e.flag2 = 0
            waiting |= target.log[-1:] == ["refused"] and bool(e.tx)     # the case this test is about did happen
            chip.step({"io0": target.sda, "io1": target.scl})
            target.step(chip.level("io0", target.sda), chip.level("io1", target.scl))
            after += "STOP" in target.log; t += 1
        ok &= target.log == want + ["STOP"] and e.rx[got:] == (data if read and kind == "good" else [])
        ok &= (e.flags > flags) == (kind != "good") and not e.tx and not queue
        if not ok: break
    return ok and waiting

def refused():
    """Pin choices that can't work. Each one must be turned down with a clear message."""
    out = []
    for text, pins in ((UART_SEND, dict(TX="in0")), (UART_RECV, dict(RX="out4")), (I2C, dict(SDA="out4", SCL="io1")),
                       (UART_SEND, dict(TX="io1")), (UART_SEND, dict(TX="out9")), (I2C, dict(SDA="io4")),
                       (I2C, dict(SDA="io4", SCL="io4")),
                       (SPI_LISTEN, dict(MISO="out4", SCLK="out5", SELECT="in4", MOSI="in2")),
                       (SPI_READY, dict(MOSI="out4", SCLK="out5", SELECT="out6", MISO="in2", READY="out0"))):
        chip = build({k: SETUP[k] for k in ("spi", "i2c")})        # engines 2 and 3 are already busy
        try: chip.load(0, text, **pins); out.append((pins, None))
        except ValueError as e: out.append((pins, str(e)))
    return out

if __name__ == "__main__":
    chip = build()
    print("rows used", chip.used, "bases", chip.base, "| action mixes used", len(chip.mixes))
    for k, m in enumerate(chip.mixes):
        print(f"  mix {k:2d} {m:010b}", ", ".join(a for a, i in ACTIONS.items() if m >> i & 1) or "nothing")
    print("wait table (clock ticks)  W0    W1    W2    W3   | bits, order, idle ABC")
    for name, e in chip.labels.items():
        print(f"  {name:20s}", " ".join(f"{w or '-':>5}" for w in e.waits), "  |", e.target,
              "highest first" if e.msb else "lowest first", *e.pin)
    print("pin map (real pins)        A     B     C     D     E")
    for name, e in chip.labels.items():
        print(f"  {name:20s}", " ".join(f"{e.pin_map.get(k, '-'):>5}" for k in "ABCDE"))
    titles = [name.replace("next_", "next-if-") for name, _ in defs.ROW]
    print("rows as stored bits     " + "  ".join(titles))
    for name, n in (("uart_send", 4), ("spi", 5)):
        for i in range(n):
            field = defs.split(defs.ROW, chip.rows[chip.base[name] + i])
            shown = "  ".join(f"{field[f]:0{bits}b}".ljust(len(t)) for (f, bits), t in zip(defs.ROW, titles))
            print(f"  {name:10s} row {i}      {shown.rstrip()}")
    allok = True
    for seed in range(1, 7):
        setup = shuffled(seed) if seed > 2 else SETUP              # seeds 3 to 6 also move every program to new pins
        _, res, ut, log = run(seed, i2c_read=bool(seed % 2), setup=setup)
        allok &= all(res.values()); print("seed", seed, res)
        print("       pins:", *(f"{name}={p}" for _, _, pins in setup.values() for name, p in pins.items()))
        if not all(res.values()): print(log)
    pair, ok = two_uarts(); allok &= ok
    print("two UARTs at once, same programs, different pins:", "OK" if ok else "FAILED",
          f"| {pair.used} rows used, because both share the same rows")
    rows, mixes = 0, []
    for text in (UART_SEND, UART_RECV, SPI, I2C, SPI_LISTEN, SPI_READY): rows += len(assemble(text, 0, mixes))
    print(f"all six programs together: {rows} of {ROWS} rows, {len(mixes)} of {MIXES} action patterns")
    for name, works in (("SPI talks to SPI listener inside the chip, no wires, with two UARTs running", lambda k: spi_pair(k)[1]),
                        ("the same through jumper wires", lambda k: spi_pair(k, jumpers=True)[1]),
                        ("the same at 3 MHz, with 1 tick lost between pins", lambda k: spi_pair(k, half=10, delay=1)[1]),
                        ("SPI listener with an outside controller, 1 MHz", lambda k: outside_controller(k, 30.37)),
                        ("the same on a shared MISO wire (letting go)", lambda k: outside_controller(k, 30.37, share=True)),
                        ("SPI with a ready wire on pin E", ready_wire),
                        ("I2C device refuses a byte while the next one is waiting", refused_byte)):
        ok = all(works(k) for k in (1, 2, 3)); allok &= ok; print(f"{name}:", "OK" if ok else "FAILED")
    print("pin choices that are refused:")
    for pins, message in refused():
        allok &= message is not None; print(f"  {pins}: {message or 'NOT REFUSED'}")
    print("rows UART send visits for its first byte:", *ut.trace[:ut.trace.index(3) + 1])
    print("ALL OK" if allok else "FAILED")
