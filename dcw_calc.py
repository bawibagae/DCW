"""정산 계산. 화면 코드와 분리해 두어 따로 테스트할 수 있다."""
from fractions import Fraction


def split_evenly_by_weight(amount, weights):
    """amount원을 weights 비율로 나눈다. 1원 단위 나머지는 소수점이 큰 사람부터 준다.

    예) 10,000원을 1:1:1 → 3,334 / 3,333 / 3,333
    """
    total = sum(weights)
    if total <= 0:
        return [0] * len(weights)
    exact = [Fraction(amount * weight, total) for weight in weights]
    result = [int(value) for value in exact]
    order = sorted(range(len(weights)), key=lambda i: exact[i] - result[i], reverse=True)
    for index in order[:amount - sum(result)]:
        result[index] += 1
    return result


def calculate_totals(receipts, members):
    """(사람별 금액, 아직 아무도 고르지 않은 메뉴 목록)을 돌려준다.

    receipt["shares"][메뉴 번호] = {이름: 몫}
    메뉴 금액 × 내 몫 ÷ 전체 몫을 모두 더한 뒤 마지막에 한 번만 반올림한다.
    """
    exact = {name: Fraction(0) for name in members}
    missing, assigned = [], 0
    for r_index, receipt in enumerate(receipts):
        shares = receipt.get("shares") or []
        for i_index, item in enumerate(receipt["items"]):
            chosen = shares[i_index] if i_index < len(shares) else {}
            chosen = {name: n for name, n in chosen.items() if name in exact and n > 0}
            weight = sum(chosen.values())
            if not weight:
                missing.append((r_index, i_index))
                continue
            assigned += int(item["price"])
            for name, count in chosen.items():
                exact[name] += Fraction(int(item["price"]) * count, weight)
    totals = {name: int(value) for name, value in exact.items()}
    order = sorted(members, key=lambda name: exact[name] - totals[name], reverse=True)
    for name in order[:assigned - sum(totals.values())]:
        totals[name] += 1
    return totals, missing


def fit_items_to_total(items, total):
    """할인이나 봉사료처럼 품목 합계와 총액이 다를 때 차액을 품목 금액 비율대로 나눠 맞춘다."""
    prices = [int(item["price"]) for item in items]
    if not items or total <= 0 or sum(prices) <= 0:
        return [dict(item) for item in items]
    return [dict(item, price=price) for item, price in zip(items, split_evenly_by_weight(total, prices))]


def parse_number(text):
    """'12,000원' 같은 입력을 정수로 바꾼다. 숫자가 아니면 None."""
    value = str(text or "").replace(",", "").replace("원", "").strip()
    return int(value) if value.isascii() and value.isdigit() else None
