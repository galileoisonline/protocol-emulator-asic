"""Send data through the UART send program in the Python model.

Run it and type your data:      python3 send.py
Or use it from another file:    from send import send_text, send_bits
                                send_text("OK")
                                send_bits("01001111 01001011")
"""
from table_model import Chip, UART_SEND

BIT = 521                                       # ticks per bit at 115200 baud


def send_bytes(data):
    """Send a list of numbers from 0 to 255. Returns the 10 bits seen on TX for each one."""
    data = list(data)
    if not data:
        raise ValueError("There is nothing to send.")
    chip = Chip()
    uart = chip.load(0, UART_SEND, TX="out0")   # put UART send on engine 0
    uart.tx = list(data)                        # the host hands over the bytes

    wire = []
    for tick in range((BIT * 10 + 1) * len(data) + 100):
        chip.step({})                           # one clock tick
        wire.append(chip.level("out0"))         # look at the TX pin

    start = wire.index(0)                       # the first start bit
    frames = []
    for n, byte in enumerate(data):
        first = start + n * (BIT * 10 + 1)      # +1: one tick in row 0 between bytes
        frame = [wire[first + BIT * k + BIT // 2] for k in range(10)]
        frames.append(frame)
        s, d, p = frame[0], " ".join(map(str, frame[1:9])), frame[9]
        print(f"byte {byte:08b} ({byte:3d})   wire: start {s} | data {d} | stop {p}")
    return frames


def send_text(text):
    """Send text in any language."""
    return send_bytes(text.encode("utf-8"))


def send_bits(bits):
    """Send bits written the normal way, highest bit first. Spaces are ignored."""
    bits = "".join(bits.split())
    if set(bits) - {"0", "1"}:
        raise ValueError("Use only 0 and 1.")
    if len(bits) % 8:
        raise ValueError(f"UART sends 8 bits at a time, but you gave {len(bits)}.")
    return send_bytes(int(bits[i:i + 8], 2) for i in range(0, len(bits), 8))


if __name__ == "__main__":
    kind = input("Send text or bits? (t/b): ").strip().lower()
    try:
        if kind.startswith("t"):
            send_text(input("Your text: "))
        elif kind.startswith("b"):
            send_bits(input("Your bits, 8 per byte: "))
        else:
            print("Please type t or b.")
    except ValueError as problem:
        print(problem)
