"""Pure mathematical validators and generators for synthetic Brazilian PII and hard negatives."""

from __future__ import annotations


def _cpf_check_digit(digits: list[int], start_weight: int) -> int:
    total = sum(d * (start_weight - idx) for idx, d in enumerate(digits))
    rem = (total * 10) % 11
    return 0 if rem == 10 else rem


def compute_cpf(base9: tuple[int, ...]) -> str:
    """Generate a mathematically valid 11-digit CPF (avoids all-equal digits)."""
    if len(base9) != 9:
        raise ValueError("base9 must have exactly 9 digits")
    nums = [d % 10 for d in base9]
    if len(set(nums)) == 1:
        nums[-1] = (nums[-1] + 1) % 10
    d1 = _cpf_check_digit(nums, 10)
    d2 = _cpf_check_digit([*nums, d1], 11)
    return "".join(str(x) for x in [*nums, d1, d2])


def is_valid_cpf(raw: str) -> bool:
    """Validate an 11-digit CPF string using modulo-11 check digits."""
    digits = "".join(ch for ch in raw if ch.isdigit())
    if len(digits) != 11 or len(set(digits)) == 1:
        return False
    nums = [int(ch) for ch in digits]
    return (
        _cpf_check_digit(nums[:9], 10) == nums[9]
        and _cpf_check_digit(nums[:10], 11) == nums[10]
    )


def make_non_cpf_order_id(base9: tuple[int, ...]) -> str:
    """Generate an 11-digit order ID guaranteed NOT to be a valid CPF (hard negative)."""
    valid = compute_cpf(base9)
    wrong_last = (int(valid[-1]) + 1) % 10
    return f"{valid[:-1]}{wrong_last}"


def _cnpj_check_digit(digits: list[int], weights: tuple[int, ...]) -> int:
    total = sum(d * w for d, w in zip(digits, weights, strict=True))
    rem = total % 11
    return 0 if rem < 2 else 11 - rem


def compute_cnpj(base12: tuple[int, ...]) -> str:
    """Generate a mathematically valid 14-digit CNPJ."""
    if len(base12) != 12:
        raise ValueError("base12 must have exactly 12 digits")
    nums = [d % 10 for d in base12]
    if len(set(nums)) == 1:
        nums[-1] = (nums[-1] + 1) % 10
    w1 = (5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)
    w2 = (6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)
    d1 = _cnpj_check_digit(nums, w1)
    d2 = _cnpj_check_digit([*nums, d1], w2)
    return "".join(str(x) for x in [*nums, d1, d2])


def is_valid_cnpj(raw: str) -> bool:
    """Validate a 14-digit CNPJ string using modulo-11 check digits."""
    digits = "".join(ch for ch in raw if ch.isdigit())
    if len(digits) != 14 or len(set(digits)) == 1:
        return False
    nums = [int(ch) for ch in digits]
    w1 = (5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)
    w2 = (6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)
    return (
        _cnpj_check_digit(nums[:12], w1) == nums[12]
        and _cnpj_check_digit(nums[:13], w2) == nums[13]
    )


def _luhn_sum(nums: list[int]) -> int:
    total = 0
    for idx, digit in enumerate(reversed(nums)):
        val = digit * 2 if idx % 2 == 1 else digit
        total += val - 9 if val > 9 else val
    return total


def compute_luhn_pan(prefix15: tuple[int, ...]) -> str:
    """Generate a Luhn-valid 16-digit synthetic card PAN."""
    if len(prefix15) != 15:
        raise ValueError("prefix15 must have exactly 15 digits")
    nums = [d % 10 for d in prefix15]
    check_sum = _luhn_sum([*nums, 0])
    check_digit = (10 - (check_sum % 10)) % 10
    return "".join(str(x) for x in [*nums, check_digit])


def is_valid_luhn(raw: str) -> bool:
    """Validate a card PAN using the Luhn checksum."""
    digits = "".join(ch for ch in raw if ch.isdigit())
    if len(digits) < 13 or len(digits) > 19:
        return False
    nums = [int(ch) for ch in digits]
    return _luhn_sum(nums) % 10 == 0
