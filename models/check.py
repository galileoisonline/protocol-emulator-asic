"""Send data from engine 0 to engine 1 over a pretend wire, then check what arrived.

Run it and type your data:      python3 check.py
Or use it from another file:    from check import check_text, check_bits
                                check_text("HELLO")
"""
from table_model import Chip, UART_SEND, UART_RECV

BIT = 521                                        # ticks per bit at 115200 baud


def transfer(data):
    """Send a list of numbers from 0 to 255. Returns the list that the receiver got."""
    chip = Chip()
    sender = chip.load(0, UART_SEND, TX="out0")
    receiver = chip.load(1, UART_RECV, RX="in0")
    sender.tx = list(data)
    for tick in range((BIT * 10 + 1) * len(data) + 1000):
        chip.step({"in0": chip.level("out0")})   # a wire from out0 to in0
    return receiver.rx                           # the bytes that engine 1 received


def check(data):
    """Send the bytes, print sent and received side by side, and return the received bytes."""
    data = list(data)
    if not data:
        raise ValueError("There is nothing to send.")
    got = transfer(data)
    for n, sent in enumerate(data):
        arrived = f"{got[n]:08b} ({got[n]:3d})" if n < len(got) else "nothing"
        same = n < len(got) and got[n] == sent
        print(f"sent {sent:08b} ({sent:3d})   received {arrived}   {'OK' if same else 'WRONG'}")
    print("ALL OK" if got == data else "SOMETHING IS DIFFERENT")
    return got


def check_text(text):
    """Send text in any language, then turn the received bytes back into text."""
    got = check(text.encode("utf-8"))
    print("received text:", bytes(got).decode("utf-8", errors="replace"))
    return got


def check_bits(bits):
    """Send bits written the normal way, highest bit first. Spaces are ignored."""
    bits = "".join(bits.split())
    if set(bits) - {"0", "1"}:
        raise ValueError("Use only 0 and 1.")
    if len(bits) % 8:
        raise ValueError(f"UART sends 8 bits at a time, but you gave {len(bits)}.")
    return check(int(bits[i:i + 8], 2) for i in range(0, len(bits), 8))


if __name__ == "__main__":
    kind = input("Send text or bits? (t/b): ").strip().lower()
    try:
        if kind.startswith("t"):
            check_text(input("Your text: "))
        elif kind.startswith("b"):
            check_bits(input("Your bits, 8 per byte: "))
        else:
            print("Please type t or b.")
    except ValueError as problem:
        print(problem)
