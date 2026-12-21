# kutil.py - small helpers shared by the Kestrel DROP tools.
# Runs on MicroPython (Pico W) and on normal Python (PC).

def hexs(b):
    """Bytes -> 'aa bb cc' hex text."""
    if not b:
        return ""
    return " ".join("{:02x}".format(x) for x in b)


def unhex(s):
    """'aa bb cc' or 'aabbcc' -> bytes."""
    s = s.replace(" ", "").strip()
    return bytes(int(s[i:i + 2], 16) for i in range(0, len(s), 2))


def asc(b):
    """Printable ASCII view of bytes, dots for anything else."""
    if not b:
        return ""
    return "".join(chr(x) if 32 <= x < 127 else "." for x in b)


def uuid_str(u):
    """bluetooth.UUID -> '0x2a00' or '6e400001-...' (no UUID(...) wrapper)."""
    s = str(u)
    if s.startswith("UUID("):
        s = s[5:-1]
    return s.strip("'\"")


def uuid_from_str(s):
    """Inverse of uuid_str. Only used on the Pico."""
    import bluetooth
    s = s.strip()
    if s.lower().startswith("0x"):
        return bluetooth.UUID(int(s, 16))
    return bluetooth.UUID(s)
