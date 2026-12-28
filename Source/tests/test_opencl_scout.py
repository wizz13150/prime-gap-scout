"""Check Scout OpenCL arithmetic and complete CPU scans without a GPU."""

import argparse
import ctypes
from dataclasses import dataclass
import json
from pathlib import Path
import random
import runpy
import shutil
import subprocess
import tempfile


# Sorenson and Webster, Theorem 1.1 (https://doi.org/10.1090/mcom/3134).
MR_BOUND = 3_317_044_064_679_887_385_961_981
MR_BASES = (2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37, 41)
SIEVE_LIMIT = 80_000
WORD_MASK = (1 << 32) - 1
SCAN_WIDTHS = (70, 78, 83, 88, 89, 94)
PROOF_GAP = (MR_BOUND + 142, MR_BOUND + 196)
PROOF_SPLIT_LEFT = MR_BOUND - 168
TEST_ROOT = Path(__file__).resolve().parent


def small_primes(limit):
    flags = bytearray(b"\x01") * (limit + 1)
    flags[:2] = b"\x00\x00"
    for candidate in range(2, limit + 1):
        if flags[candidate]:
            yield candidate
            for multiple in range(candidate * candidate, limit + 1, candidate):
                flags[multiple] = 0


SMALL_PRIMES = tuple(small_primes(SIEVE_LIMIT))


def euler2(n):
    return pow(2, n // 2, n) == (1 if n % 8 in (1, 7) else n - 1)


def is_prime(n, proof):
    if n < 2 or any(n % p == 0 for p in MR_BASES):
        return n in MR_BASES

    odd_part = n - 1
    shifts = 0
    while odd_part % 2 == 0:
        odd_part //= 2
        shifts += 1
    for base in MR_BASES:
        value = pow(base, odd_part, n)
        if value in (1, n - 1):
            continue
        for _ in range(shifts - 1):
            value = value * value % n
            if value == n - 1:
                break
        else:
            return False
    return n < MR_BOUND or proof.prime(n)


def run(executable, *args, data=None):
    return subprocess.run(
        [str(executable), *map(str, args)], input=data, capture_output=True, text=True,
        timeout=45, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def words(n, radix=32):
    mask = (1 << radix) - 1
    return tuple((n >> (radix * i)) & mask for i in range(3))


def arithmetic_vectors():
    rng = random.Random(53)
    moduli = set()
    for bits in range(67, 96):
        begin = 1 << (bits - 1)
        moduli.update(rng.randrange(begin, 2 * begin) | 1 for _ in range(12))
        moduli.add(next(n for n in range(begin + 1, begin + 4096, 2) if euler2(n)))
    for exponent in (66, 71, 88, 92, 95):
        boundary = 1 << exponent
        for offset in (1, 3, 255, WORD_MASK, (1 << 64) - 1):
            moduli.update((boundary - offset, boundary + offset))
    moduli = sorted(n for n in moduli if 1 << 66 <= n < 1 << 95)
    for n in moduli:
        if n < 1 << 71:
            modes = (24, 71)
        elif n < 1 << 88:
            modes = (88,)
        else:
            modes = (95,)
        operands = (0, 1, n // 2, n - 1, rng.randrange(n), (8191 * n) >> 14)
        next_bit = next(bit for bit in range(n.bit_length()) if n >> (1 + bit) < n.bit_length())
        prefix = n >> (1 + next_bit)
        decision = int(euler2(n))
        for mode in modes:
            radix = 24 if mode == 24 else 32
            r = 1 << (3 * radix)
            r_inverse = pow(r, -1, n)
            cancel = -pow(n, -1, r) % r
            one = r % n
            seed = (one << prefix) % n
            for a in operands:
                relaxed = 16 * n - 1 - a if mode in (71, 88) else a
                quotient_limb = relaxed * relaxed * cancel % r
                raw_square = (relaxed * relaxed + n * quotient_limb) // r
                square = a * a * r_inverse % n
                for shift in (0, 1, 13, 14, 15, 28, 63, 95):
                    shifted = (a << shift) % n
                    query = ("m", mode, *words(n), *words(a), *words(relaxed), shift)
                    want = (*words(raw_square, radix), *words(square, radix), *words(shifted, radix),
                            *words(one, radix), *words(seed, radix), next_bit, decision)
                    yield query, want


def root_vectors():
    pattern_primes = tuple(p for p in SMALL_PRIMES if 11 <= p <= 257)
    periods = (11 * 13 * 17, *(a * b for a, b in zip(pattern_primes[3::2], pattern_primes[4::2])))
    origins = (
        (24, (1 << 71) - 1), (71, 1 << 66), (71, (1 << 71) - 1),
        (88, 1 << 71), (88, (1 << 88) - 1),
        (95, 1 << 88), (95, (1 << 92) - 1), (95, 1 << 92),
        (95, (1 << 95) - 1), (95, ((1 << 31) - 1) << 64 | 0x89ABCDEF_F1023456),
    )
    for mode, n in origins:
        for p in (*SMALL_PRIMES, *periods, 420):
            query = ("r", mode, *words(n), p)
            want = (n % p, *((n + (bank << 32) + offset) % p
                             for bank in (0, 1, 16)
                             for offset in (0, 420, 573300, WORD_MASK - 419, WORD_MASK)))
            yield query, want


def compare_probe(executable, vectors):
    data = "\n".join(" ".join(map(str, query)) for query, _ in vectors) + "\n"
    process = run(executable, data=data)
    if process.returncode:
        raise AssertionError(f"{executable.name} exited {process.returncode}: {process.stderr.strip()}")
    rows = process.stdout.splitlines()
    if len(rows) != len(vectors):
        raise AssertionError(f"Expected {len(vectors)} probe rows, received {len(rows)}")
    for (query, expected), row in zip(vectors, rows):
        actual = tuple(map(int, row.split()))
        if actual != expected:
            raise AssertionError(f"{query} produced {actual}, expected {expected}")
    return len(rows)


@dataclass(frozen=True)
class Fixture:
    name: str
    start: int
    length: int
    minimum: int = 30
    emit: int = 30
    radix: int = 32
    sieve_local: int = SIEVE_LIMIT
    cut: int = 0


def run_fixture(worker, fixture):
    args = ["--self-test", "--range", fixture.start, fixture.length, "--gap-min", fixture.minimum,
            "--emit-min-gap", fixture.emit, "--radix", fixture.radix,
            "--sieve-local-limit", fixture.sieve_local]
    if fixture.cut:
        args.extend(("--fixture-cut", fixture.cut))
    return run(worker, *args)


def reference_scan(fixture, proof):
    start, length = fixture.start, fixture.length
    sieve = [0] * ((length + 31) // 32)
    bitmap = sieve.copy()
    primes = []
    for p in SMALL_PRIMES:
        for position in range((-start) % p, length, p):
            word, bit = divmod(position, 32)
            sieve[word] |= 1 << bit
    for position in range(length):
        word, bit = divmod(position, 32)
        if sieve[word] >> bit & 1:
            continue
        n = start + position
        prime = is_prime(n, proof)
        if prime != euler2(n):
            raise AssertionError(f"{fixture.name} unexpectedly contains a base-2 split at {n}")
        if prime:
            primes.append(n)
            bitmap[word] |= 1 << bit
    gaps = [(a, b) for a, b in zip(primes, primes[1:]) if b - a >= fixture.minimum]
    return {
        "schema": "PGN_OPENCL_V2",
        "start": str(start),
        "length": length,
        "positions": length,
        "threshold": fixture.minimum,
        "emit_threshold": fixture.emit,
        "sieve_limit": SIEVE_LIMIT,
        "sieve_local_limit": fixture.sieve_local,
        "sieve": sieve,
        "bitmap": bitmap,
        "gap_count": len(gaps),
        "gaps": [[str(a), str(b)] for a, b in gaps if b - a >= fixture.emit],
    }


def check_fixture(worker, fixture, proof):
    expected = reference_scan(fixture, proof)
    process = run_fixture(worker, fixture)
    if process.returncode:
        raise AssertionError(f"{fixture.name}: exited {process.returncode}: {process.stderr.strip()}")
    actual = json.loads(process.stdout)
    for field, value in expected.items():
        if actual.get(field) != value:
            raise AssertionError(f"{fixture.name}: {field} differs from the Python oracle")
    return [tuple(map(int, gap)) for gap in actual["gaps"]]


def check_refusal(worker, fixture, diagnostic, status=None):
    process = run_fixture(worker, fixture)
    failed = process.returncode != 0 if status is None else process.returncode == status
    if not failed or process.stdout.strip() or diagnostic not in process.stderr.lower():
        raise AssertionError(f"{fixture.name}: expected refusal ({diagnostic}), received "
                             f"{process.returncode}, {process.stdout!r}, {process.stderr!r}")


def check_worker(worker):
    proof_helper = runpy.run_path(str(TEST_ROOT.parent / "frontend" / "pgn_prime_proof.py"))
    proof = proof_helper["PrimeProof"](worker.parent.parent)
    ordinary = [Fixture(f"{bits} bits", (1 << (bits - 1)) + 12345, 615) for bits in SCAN_WIDTHS]
    # 2^71 - 1 is a base-2 split. The other tails include their last low word.
    boundaries = [Fixture("below 2^71", (1 << 71) - 617, 616)]
    boundaries.extend(Fixture(f"below 2^{exp}", (1 << exp) - 617, 617) for exp in (88, 93, 95))
    boundaries.extend(Fixture(f"above 2^{exp}", (1 << exp) + 30, 617) for exp in (71, 88, 93))
    controls = (
        Fixture("70-bit radix 24 and basic sieve", ordinary[0].start, 615, radix=24, sieve_local=47),
        Fixture("dynamic threshold and separate emission floor", ordinary[-1].start, 615, 40, 50, cut=420),
        Fixture("wide basic sieve", ordinary[-1].start, 615, sieve_local=47),
    )
    for fixture in (*ordinary, *boundaries, *controls):
        if not check_fixture(worker, fixture, proof):
            raise AssertionError(f"{fixture.name} must exercise at least one emitted gap")

    left, right = PROOF_GAP
    gap = right - left
    exact = Fixture("FLINT endpoints", left, gap + 1, gap, gap)
    if check_fixture(worker, exact, proof) != [PROOF_GAP]:
        raise AssertionError("Expected the 54-integer gap above the MR13 bound")
    clipped = Fixture("excluded right endpoint", left, gap, gap, gap)
    if check_fixture(worker, clipped, proof):
        raise AssertionError("Worker emitted a gap outside the half-open interval")

    if not euler2(MR_BOUND) or is_prime(MR_BOUND, proof):
        raise AssertionError("The published MR13 counterexample must pass the screen and fail exact proof")
    split = Fixture("FLINT rejects a screened composite", PROOF_SPLIT_LEFT, 311)
    check_refusal(worker, split, "endpoint")
    check_refusal(worker, Fixture("crosses low word", (1 << 93) - 1, 2), "single_low64_window_required")
    check_refusal(worker, Fixture("floor crosses low word", 1 << 93, 30), "class30_floor_crosses_low64_window")
    check_refusal(worker, Fixture("outside 95-bit domain", 1 << 95, 1), "unsupported_high_word")
    check_refusal(worker, Fixture("rejects wide radix 24", (1 << 71) + 30, 61, radix=24), "radix")
    check_refusal(worker, Fixture("rejects threshold below 30", ordinary[0].start, 615, minimum=29), "threshold")

    with tempfile.TemporaryDirectory(prefix="opencl_without_proof_", dir=TEST_ROOT) as directory:
        isolated = Path(directory) / "bin" / worker.name
        isolated.parent.mkdir()
        shutil.copy2(worker, isolated)
        check_fixture(isolated, ordinary[0], proof)
        check_refusal(isolated, exact, "exact proof runtime", status=8)
    print(f"{len(ordinary) + len(boundaries) + len(controls) + 3} complete CPU scans matched "
          "the Python sieve, prime bitmap and gaps. Seven refusals passed, including missing FLINT.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--arithmetic", type=Path, help="Compiled opencl_scout_probe executable")
    parser.add_argument("--worker", type=Path, help="Built pgn68-worker-opencl-k64 with bundled proof runtime")
    args = parser.parse_args()
    if args.arithmetic is None and args.worker is None:
        parser.error("Set --arithmetic, --worker, or both")
    if hasattr(ctypes, "windll"):
        ctypes.windll.kernel32.SetErrorMode(0x8003)
    if args.arithmetic is not None:
        executable = args.arithmetic.resolve()
        arithmetic = compare_probe(executable, list(arithmetic_vectors()))
        roots = compare_probe(executable, list(root_vectors()))
        print(f"{arithmetic} arithmetic cases and {roots} sieve roots with 15 seeded offsets each passed")
    if args.worker is not None:
        check_worker(args.worker.resolve())


if __name__ == "__main__":
    main()
