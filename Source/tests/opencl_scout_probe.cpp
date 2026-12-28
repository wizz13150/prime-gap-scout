#include "../opencl/opencl_cpu_compat.h"

#include <cstdint>
#include <iostream>

namespace {
template <typename Number>
Number readNumber() {
    Number value{};
    for (auto &limb : value.word)
        std::cin >> limb;
    return value;
}

template <typename Number>
void printNumber(Number value) {
    for (const auto limb : value.word)
        std::cout << limb << ' ';
}

template <typename Number>
void arithmetic(Number (*convert)(Number), std::uint32_t (*inverse)(std::uint32_t),
                Number (*rawSquare)(Number, Number, std::uint32_t),
                Number (*square)(Number, Number, std::uint32_t), float (*upper)(Number),
                Number (*shift)(Number, Number, std::uint32_t, float),
                Number (*seed)(Number, Number, Number *, std::uint32_t *), int (*euler)(Number)) {
    const auto raw = readNumber<Number>();
    const auto n = convert(raw);
    const auto a = convert(readNumber<Number>());
    const auto relaxed = convert(readNumber<Number>());
    std::uint32_t exponent;
    std::cin >> exponent;
    const auto inv = inverse(n.word[0]);
    printNumber(rawSquare(relaxed, n, inv));
    printNumber(square(a, n, inv));
    printNumber(shift(a, n, exponent, 1.0f / upper(n)));
    Number one{};
    std::uint32_t next;
    const auto start = seed(raw, n, &one, &next);
    printNumber(one);
    printNumber(start);
    std::cout << next << ' ' << euler(raw) << '\n';
}

template <typename Number>
void roots(std::uint32_t (*root)(Number, std::uint32_t, std::uint32_t),
           std::uint32_t (*seededRoot)(std::uint32_t, std::uint32_t, std::uint32_t, std::uint32_t)) {
    const auto origin = readNumber<Number>();
    std::uint32_t p;
    std::cin >> p;
    const auto reciprocal = std::uint32_t((std::uint64_t(1) << 32) / p);
    const auto radix = std::uint32_t(0) - p * reciprocal;
    auto seed = root(origin, p, reciprocal);
    std::cout << seed;
    const std::uint32_t offsets[] = {0, 420, 573300, UINT32_MAX - 419, UINT32_MAX};
    for (unsigned bank = 0; bank <= 16; ++bank) {
        if (bank == 0 || bank == 1 || bank == 16) {
            for (const auto offset : offsets)
                std::cout << ' ' << seededRoot(seed, offset, p, reciprocal);
        }
        seed += radix;
        if (seed >= p)
            seed -= p;
    }
    std::cout << '\n';
}
} // namespace

#define PGN_ARITHMETIC_PROBE(cpu) \
    arithmetic(cpu::pgn_radix_number, cpu::pgn_inverse, cpu::pgn_square_raw, cpu::pgn_square, \
               cpu::pgn_upper, cpu::pgn_power_shift, cpu::pgn_euler_seed, cpu::pgn_euler)

int main() {
    std::ios::sync_with_stdio(false);
    std::cin.tie(nullptr);
    char kind;
    unsigned mode;
    while (std::cin >> kind >> mode) {
        if (kind == 'm') {
            switch (mode) {
            case 24: PGN_ARITHMETIC_PROBE(pgn_cpu24); break;
            case 71: PGN_ARITHMETIC_PROBE(pgn_cpu); break;
            case 88: PGN_ARITHMETIC_PROBE(pgn_cpu88); break;
            case 95: PGN_ARITHMETIC_PROBE(pgn_cpu95); break;
            default: return 1;
            }
        } else if (kind == 'r') {
            switch (mode) {
            case 24: roots(pgn_cpu24::pgn_root, pgn_cpu24::pgn_seeded_root); break;
            case 71: roots(pgn_cpu::pgn_root, pgn_cpu::pgn_seeded_root); break;
            case 88: roots(pgn_cpu88::pgn_root, pgn_cpu88::pgn_seeded_root); break;
            case 95: roots(pgn_cpu95::pgn_root, pgn_cpu95::pgn_seeded_root); break;
            default: return 1;
            }
        } else {
            return 1;
        }
        if (!std::cin)
            return 1;
    }
    return std::cin.eof() ? 0 : 1;
}
