"""LZO1X decompression, pure Python (retail UT3 packages are LZO-compressed in 128 KiB blocks).

Ported from gmv's codecs/lzo.ts (MIT, Copyright (c) 2026 Alexander Shibisty; see THIRD-PARTY-LICENSES.md).
When the optional `python-lzo` package is installed it is used instead (much faster); both give the same bytes.

    decompress(src, out_size) -> bytes      raises LzoError on a damaged or truncated stream
"""
try:  # optional accelerator
    import lzo as _fast  # type: ignore
except ImportError:  # pragma: no cover - depends on the machine
    _fast = None


class LzoError(ValueError):
    pass


def decompress(src, out_size, use_fast=True):
    if use_fast and _fast is not None:
        return _fast.decompress(bytes(src), False, out_size)
    return _decompress_py(memoryview(bytes(src)), out_size)


def _decompress_py(src, end):
    dst = bytearray(end)
    n_src = len(src)
    ip = op = 0

    def fail(msg):
        raise LzoError(f'LZO: {msg} (input {ip}, output {op}/{end})')

    def long_len(base):
        nonlocal ip
        n = 0
        while src[ip] == 0:
            n += 255
            ip += 1
            if ip >= n_src:
                fail('truncated length')
        n += base + src[ip]
        ip += 1
        return n

    def lit(n):
        nonlocal ip, op
        if op + n > end or ip + n > n_src:
            fail('literal run out of bounds')
        dst[op:op + n] = src[ip:ip + n]
        op += n
        ip += n

    def copy(frm, n):
        nonlocal op
        if frm < 0:
            fail('match before the start')
        if op + n > end:
            fail('output overflow')
        if op - frm >= n:
            dst[op:op + n] = dst[frm:frm + n]
            op += n
        else:  # overlapping: byte by byte (repeats a short pattern)
            for k in range(n):
                dst[op] = dst[frm + k]
                op += 1

    # states: 0 = read an instruction, 1 = after a literal run of 4+, 2 = match (t read), 3 = 1..3 trailing literals
    state = 0
    t = 0
    if n_src and src[0] > 17:
        t = src[0] - 17
        ip = 1
        if t < 4:
            state = 3
        else:
            lit(t)
            state = 1
    while True:
        if ip >= n_src or op > end:
            fail('truncated input')
        if state == 0:
            t = src[ip]
            ip += 1
            if t >= 16:
                state = 2
                continue
            if t == 0:
                t = long_len(15)
            lit(t + 3)
            state = 1
            continue
        if state == 1:
            t = src[ip]
            ip += 1
            if t >= 16:
                state = 2
                continue
            m = op - 0x801 - (t >> 2) - (src[ip] << 2)
            ip += 1
            copy(m, 3)
        elif state == 2:
            if t >= 64:
                m = op - 1 - ((t >> 2) & 7) - (src[ip] << 3)
                ip += 1
                copy(m, (t >> 5) + 1)
            elif t >= 32:
                t &= 31
                if t == 0:
                    t = long_len(31)
                m = op - 1 - ((src[ip] | (src[ip + 1] << 8)) >> 2)
                ip += 2
                copy(m, t + 2)
            elif t >= 16:
                m = op - ((t & 8) << 11)
                t &= 7
                if t == 0:
                    t = long_len(7)
                m -= (src[ip] | (src[ip + 1] << 8)) >> 2
                ip += 2
                if m == op:  # end marker
                    if op != end:
                        fail('stream ended early')
                    return bytes(dst)
                m -= 0x4000
                copy(m, t + 2)
            else:
                m = op - 1 - (t >> 2) - (src[ip] << 2)
                ip += 1
                copy(m, 2)
        else:  # state 3: 1..3 literals, then a match
            lit(t)
            t = src[ip]
            ip += 1
            state = 2
            continue
        # after a match: the low 2 bits of the second-to-last byte read give 0..3 literals
        t = src[ip - 2] & 3
        state = 0 if t == 0 else 3
        if ip >= n_src and op >= end:
            return bytes(dst)
