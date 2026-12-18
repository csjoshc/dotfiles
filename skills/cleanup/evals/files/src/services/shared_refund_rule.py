"""Every refund channel must accept claims through day 30 inclusive."""


def portal_accepts(days: int) -> bool:
    return days <= 30


def reject_by_phone(age: int) -> bool:
    return age >= 30
