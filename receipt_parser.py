"""영수증 글자를 메뉴와 금액으로 바꾸는 부분. 서버에서만 쓴다.

1) receipt_lines(): 글자의 위치를 보고 같은 줄끼리 묶는다. (기울기, 원근, 종이 휘어짐을 편다)
2) parse_receipt(): 줄마다 메뉴 이름, 수량, 금액을 찾고 총액과 맞는지 검산한다.
"""
import itertools
import math
import re
import unicodedata

MAX_PRICE = 1_000_000_000


# ------------------------------------------------------------
# 1. 줄 묶기
# ------------------------------------------------------------
def _center(points):
    return sum(p[0] for p in points) / len(points), sum(p[1] for p in points) / len(points)


def _slope(points):
    dx = (points[1][0] - points[0][0] + points[2][0] - points[3][0]) / 2
    dy = (points[1][1] - points[0][1] + points[2][1] - points[3][1]) / 2
    return dx, dy


def straighten(words):
    """기울거나 옆으로 찍힌 사진을 바로 세운다. words: [(글자, 네 꼭짓점)]"""
    slopes = [_slope(p) for text, p in words if len(text) >= 2 and len(p) == 4]
    slopes = [(math.hypot(*s), *s) for s in slopes if math.hypot(*s) > 0]
    if not slopes:
        return words
    rough = math.atan2(sum(s[2] for s in slopes), sum(s[1] for s in slopes))
    offsets = sorted((math.atan2(dy, dx) - rough + math.pi) % (2 * math.pi) - math.pi for _l, dx, dy in slopes)
    angle = rough + offsets[len(offsets) // 2]
    if abs(angle) < 0.003:
        return words
    cos, sin = math.cos(-angle), math.sin(-angle)
    turned = [(text, [(x * cos - y * sin, x * sin + y * cos) for x, y in points]) for text, points in words]
    left = min(x for _t, points in turned for x, _y in points)
    top = min(y for _t, points in turned for _x, y in points)
    return [(text, [(x - left, y - top) for x, y in points]) for text, points in turned]


def _solve(rows):
    """가중 최소제곱: slope = a + b*x + c*y. rows: [(x, y, slope, weight)]"""
    m = [[0.0] * 4 for _ in range(3)]
    for x, y, s, w in rows:
        v = (1.0, x, y)
        for i in range(3):
            for j in range(3):
                m[i][j] += w * v[i] * v[j]
            m[i][3] += w * v[i] * s
    for i in range(3):
        m[i][i] += 1e-9 + (0.02 * m[0][0] if i else 0)  # 글자가 적을 때 과하게 휘지 않게 한다.
    for i in range(3):
        pivot = max(range(i, 3), key=lambda r: abs(m[r][i]))
        m[i], m[pivot] = m[pivot], m[i]
        if abs(m[i][i]) < 1e-12:
            return 0.0, 0.0, 0.0
        for r in range(3):
            if r != i:
                k = m[r][i] / m[i][i]
                m[r] = [a - k * b for a, b in zip(m[r], m[i])]
    return tuple(m[i][3] / m[i][i] for i in range(3))


def _flatten(words):
    """비스듬히 찍거나 종이가 휘면 위치마다 기울기가 다르다. 그 변화를 구해 줄을 평평하게 편다."""
    samples = []
    if not words:
        return []
    xs = [x for _t, p in words for x, _y in p]
    ys = [y for _t, p in words for _x, y in p]
    x0, y0 = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    size = max(max(xs) - min(xs), 1) / 2
    for text, points in words:
        if len(text) < 2 or len(points) != 4:
            continue
        dx, dy = _slope(points)
        if dx > 0:
            cx, cy = _center(points)
            samples.append(((cx - x0) / size, (cy - y0) / size, dy / dx, dx))
    a = b = c = 0.0
    if len(samples) >= 6:
        a, b, c = _solve(samples)
        errors = sorted(abs(s - a - b * x - c * y) for x, y, s, _w in samples)
        limit = max(0.01, 2.5 * errors[len(errors) // 2])
        good = [r for r in samples if abs(r[2] - a - b * r[0] - c * r[1]) <= limit]
        if len(good) >= 6:
            a, b, c = _solve(good)
    result = []
    for text, points in words:
        cx, cy = _center(points)
        u, v = (cx - x0) / size, (cy - y0) / size
        shift = size * (a * u + b * u * u / 2 + c * u * v)
        slope = a + b * u + c * v
        # 글자 높이는 기울기로 늘어난 만큼을 뺀 실제 높이로 잰다.
        height = (points[2][1] - points[1][1] + points[3][1] - points[0][1]) / 2 if len(points) == 4 else 0
        if height <= 0:
            height = max(p[1] for p in points) - min(p[1] for p in points)
        left, right = min(p[0] for p in points), max(p[0] for p in points)
        result.append((left, right, cy - shift, max(1, height), text, slope))
    return result


AMOUNT_CELL = re.compile(r"[₩￦\\]?-?[0-9][0-9,.]*원?|금액?|액|가격|AMOUNT|PRICE", re.I)


def _page_lines(words):
    cells = _flatten(straighten(words))
    if not cells:
        return []
    width = max(c[1] for c in cells)
    typical = sorted(c[3] for c in cells)[len(cells) // 2]
    rows = []
    # 왼쪽부터 보며 바로 앞 글자와 높이가 가장 가까운 줄에 붙인다.
    for cell in sorted(cells):
        left, _right, y, height, _text, _s = cell
        best = None
        for row in rows:
            near = row[-1]
            gap = abs(near[2] - y)
            size = min(max(near[3], typical * .6), max(height, typical * .6))
            overlap = near[1] - left
            if gap <= size * .5 and overlap < size * .8 and (best is None or gap < best[0]):
                best = (gap, row)
        if best:
            best[1].append(cell)
        else:
            rows.append([cell])
    rows.sort(key=lambda r: sum(c[2] for c in r) / len(r))
    lines = []
    for row in rows:
        row.sort()
        cut = len(row)
        for i in range(1, len(row)):
            gap = row[i][0] - row[i - 1][1]
            # 오른쪽 여백 밖의 다른 글자는 버리되, 금액 칸은 자르지 않는다.
            if row[i][0] > width * .7 and gap > max(25, row[i][3] * 2) and \
                    not any(AMOUNT_CELL.fullmatch(c[4]) for c in row[i:]):
                cut = i
                break
        out = ""
        for i, c in enumerate(row[:cut]):
            if i:
                # Vision은 "1,680"을 "1" "," "680"으로 나누기도 한다. 붙어 있던 것은 다시 붙인다.
                gap = c[0] - row[i - 1][1]
                joined = gap < c[3] * .3 and (c[4][0] in ",.)]" or out[-1] in ",.([-₩" or
                                              (c[4][0].isdigit() and out[-1].isdigit() and gap < c[3] * .1))
                out += "" if joined else " "
            out += c[4]
        lines.append(out)
    return lines


def receipt_lines(annotation):
    lines = []
    for page in annotation.pages:
        words = []
        for block in page.blocks:
            for paragraph in block.paragraphs:
                for word in paragraph.words:
                    text = "".join(symbol.text for symbol in word.symbols)
                    points = [(v.x, v.y) for v in word.bounding_box.vertices]
                    if text and points:
                        words.append((text, points))
        lines += _page_lines(words)
    return "\n".join(lines) or annotation.text or ""


# ------------------------------------------------------------
# 2. 메뉴와 금액 찾기
# ------------------------------------------------------------
SKIP = re.compile(r"사업자|등록번호|승인|카드번호|카드사|전화|(?<![A-Z])TEL(?![A-Z])|주소|거스름|거슬러|받은금액|받은돈|받은현금|부가세|부가가치"
                  r"|과세|면세|공급가|포인트|적립|주문번호|거래번호|가맹점|할부|매입사|카드종류|비밀번호|와이파이|테이블|봉사료|대표자"
                  r"|영수증|(?<![A-Z])(?:POS|VAT|TAX|WIFI|BILL)(?![A-Z])|SUBTOTAL|소계|수량합계|합계수량|품목수|총수량|총품목|구매수량|잔액|회원"
                  r"|^NO[.:]", re.I)
DISCOUNT = re.compile(r"할인|쿠폰|에누리|DISCOUNT", re.I)
TOTAL = re.compile(r"결제대상금액|총합계?|총결제금액|실결제금액|결제금액|결제할금액|받을금액|청구금액|총금액|총액|합계|판매금액|주문금액|(?<![A-Z])TOTAL|AMOUNTDUE", re.I)
WEAK_TOTAL = re.compile(r"^(?:신용카드|카드결제|카드|현금|체크카드|삼성페이|카카오페이|네이버페이|간편결제)")
DATE = re.compile(r"\d{2,4}[-/.]\d{1,2}[-/.]\d{1,2}|\d{4}년|(?<!\d)\d{1,2}:\d{2}(?!\d)|\d{2,4}-\d{3,4}-\d{4}|\d{3}-\d{2}-\d{5}")
NUMBER = re.compile(r"[x×X*@₩￦\\]?(-?)(\d{1,3}(?:,\d{3})+|\d+)(?:원|개|병|잔|인분|EA|ea|명|컵|판|팩)?")
JUNK_END = re.compile(r"(?:\s+(?:[*#※VTFvtf]|과|면|과세|면세|원))+$|(?<=\d)[*#※]+$")
LETTER = re.compile(r"[가-힣A-Za-z]")


def _clean(line):
    line = unicodedata.normalize("NFKC", line).strip()
    line = re.sub(r"[₩￦\\]\s*", "", line)
    # 숫자 칸 안에서 자주 헷갈리는 글자: O→0, l/I→1
    def fix(match):
        word = match.group()
        return word.translate(str.maketrans("OoQlI|", "000111")) if re.search(r"\d", word) and re.search(r"[,.]", word) else word
    line = re.sub(r"(?<!\S)[0-9OoQlI|]{1,3}(?:[,.][0-9OoQlI|]{3})+(?!\S)", fix, line)
    line = re.sub(r"(?<=\d)\s*[,.]\s+(?=\d{3}(?!\d))|(?<=\d)\s+[,.]\s*(?=\d{3}(?!\d))", ",", line)
    # 쉼표를 마침표로 읽은 금액: 4.500 → 4,500 (1.5L 같은 용량은 그대로)
    line = re.sub(r"(?<![\d.,])(\d{1,3})\.(\d{3})(?=\s|원|$)", r"\1,\2", line)
    line = re.sub(r"(?<=\d)\s+(?=(?:원|개|병|잔|인분|EA)(?:\s|$))", "", line)
    return JUNK_END.sub("", line).strip()


def _tail(line):
    """줄 끝에 이어진 숫자 칸들을 떼어 낸다. → (이름, [(값, 원래 글자)])"""
    words = line.split()
    numbers = []
    while words:
        match = NUMBER.fullmatch(words[-1])
        if match:
            numbers.insert(0, (int(match.group(2).replace(",", "")) * (-1 if match.group(1) else 1), words.pop()))
        elif words[-1] in ("x", "X", "×", "*", "@", "=", ":", "-", "|") and numbers:
            words.pop()
        else:
            break
    return " ".join(words), numbers


def _is_barcode(token):
    return token.isdigit() and len(token) >= 7


def _money(token):
    return "," in token or "원" in token or (re.sub(r"\D", "", token)[-1:] == "0" and len(re.sub(r"\D", "", token)) >= 3)


def _choices(numbers, columns):
    """숫자 칸을 (수량, 금액) 후보로 바꾼다. 확실한 것이 맨 앞. 마지막 값은 이름에 돌려줄 숫자 개수."""
    v = [n for n, _t in numbers]
    raw = [t for _n, t in numbers]
    size = len(v)
    if any(n < 0 for n in v):
        return []
    if columns and len(columns) == size:
        cell = dict(zip(columns, v))
        unit, qty, amount = cell.get("unit"), cell.get("qty"), cell.get("amount")
        if qty and unit and amount and unit * qty == amount:
            return [(qty, amount, 0)]
        if size == 2 and qty and 1 <= qty <= 100 and (amount or unit):
            return [(qty, amount or unit * qty, 0)]
    if size >= 3:
        for start in range(size - 2):  # 뒤쪽 세 칸이 '단가 x 수량 = 금액'인지 먼저 본다.
            part = v[start:]
            last = part[-1]
            for i, j in itertools.permutations(range(len(part) - 1), 2):
                if part[i] and 1 <= part[j] <= 999 and part[i] * part[j] == last and part[i] >= part[j]:
                    used = start + min(i, j)
                    return [(part[j], last, used)]
            for i, j in itertools.permutations(range(len(part) - 1), 2):  # 할인 칸이 끼어 있는 경우
                rest = part[i] * part[j] - last
                if 1 <= part[j] <= 99 and part[i] > part[j] and rest > 0 and rest in part[:-1]:
                    return [(part[j], last, start + min(i, j))]
        a, b, c = v[-3:]
        found = []
        if c <= 99 and "," not in raw[-1] and _money(raw[-2]):  # 이름의 숫자, 금액, 수량
            found = [(max(1, c), b, size - 2), (max(1, c), b * c, size - 2)]
        elif b <= 99 and _money(raw[-1]):       # 단가 수량 금액: 한 칸을 잘못 읽었거나, 앞 숫자가 이름의 일부
            found = [(max(1, b), c, size - 2 if not _money(raw[-3]) else size - 3)]
            if _money(raw[-3]) and a * b != c and b:
                found.append((b, a * b, size - 3))
        elif a <= 99 and _money(raw[-1]):     # 수량 단가 금액
            found = [(max(1, a), c, size - 3), (max(1, a), a * b, size - 3)]
        return [f for f in found if f[1] > 0]
    if size == 2:
        a, b = v
        if a == b and _money(raw[1]):
            return [(1, b, 0)]
        if 1 <= a <= 99 and "," not in raw[0] and _money(raw[1]):
            return [(a, b, 0), (a, a * b, 0)]
        if _money(raw[0]) and 1 <= b <= 99 and "," not in raw[1]:
            return [(b, a, 0), (b, a * b, 0)] if b > 1 else [(1, a, 0)]
        if _money(raw[1]) and a and b % a == 0 and b // a <= 99 and _money(raw[0]):
            return [(b // a, b, 0)]
        if _money(raw[1]) and not _money(raw[0]):
            return [(1, b, 1)]               # "참이슬 360 5,000"처럼 앞 숫자는 이름
        if _money(raw[1]) and a > b:
            return [(1, b, 0), (1, a, 0)]     # 할인 전 / 할인 후
        return []
    if size == 1 and _money(raw[0]):
        return [(1, v[0], 0)]
    return []


def _columns(compact):
    names = []
    for word in re.findall(r"단가|수량|금액|가격|QTY|QUANTITY|AMOUNT|PRICE", compact, re.I):
        names.append({"단가": "unit", "가격": "unit", "PRICE": "unit", "수량": "qty", "QTY": "qty",
                      "QUANTITY": "qty", "금액": "amount", "AMOUNT": "amount"}[word.upper()])
    return names if len(set(names)) == len(names) >= 2 and "qty" in names else None


def _name(text, in_items):
    text = re.sub(r"\b\d{8,14}\b", " ", text)
    text = re.sub(r"\s*[\[(]\s*\d{1,3}(?:[,.]\d{3})+\s*[\])]\s*$", "", text)  # 이름 뒤 [정상가]
    text = re.sub(r"^(?:\d{1,3}\s*[*.)#]+\s*|0\d{1,2}\s+)(?=\S*[가-힣A-Za-z(])", "", text.strip())
    text = re.sub(r"^P\s*(?=[가-힣])", "", text)  # 농협 영수증의 포인트 적립 상품 표시
    if in_items:
        text = re.sub(r"^\d{1,3}\s+(?=[가-힣A-Za-z(])", "", text)
    return re.sub(r"\s+", " ", text).strip(" .:-_=*|·+>└ㄴ")


def parse_receipt(text):
    """→ dict(items, total, labelled, verified, discount)"""
    lines = [c for c in (_clean(raw) for raw in text.splitlines()) if c]
    rows, totals, discounts = [], [], []
    columns, in_items, closed, waiting, pending = None, False, False, 0, ""

    for index, line in enumerate(lines):
        compact = re.sub(r"\s+", "", line)
        if re.search(r"승인정보|결제내역|결제정보|하단문구", compact):
            closed, pending = True, ""
            continue
        header = _columns(compact)
        if header or re.search(r"상품명|품목명|상품내역|메뉴명|품명", compact):
            columns, in_items, pending = header or columns, True, ""
            continue
        name, numbers = _tail(line)
        numbers = [n for n in numbers if not _is_barcode(n[1])]
        if len(numbers) >= 3 and re.fullmatch(r"[*#]?\d{5,}", numbers[0][1]) and not LETTER.search(name):
            numbers = numbers[1:]  # 농협처럼 둘째 줄 맨 앞에 오는 짧은 상품 코드
        values = [n for n, _t in numbers]

        if waiting and not LETTER.search(line) and len(values) == 1 and values[0] > 0:
            totals.append((waiting, values[0]))
            waiting = 0
            continue
        waiting = 0
        if DISCOUNT.search(compact) and values and not TOTAL.search(compact):
            discounts.append(abs(values[-1]))
            pending = ""
            continue
        if SKIP.search(compact) or DATE.search(line):
            pending = ""
            continue
        if TOTAL.search(compact) and not re.search(r"세트|메뉴", compact):
            rank = 5 if re.match(r"(?:결제대상금액|총합계?|합계|총결제금액|실결제금액|받을금액|결제금액|총금액|총액)", compact) else 3
            good = [n for n, t in numbers if 0 < n <= MAX_PRICE and (_money(t) or n >= 100)]
            if good:
                totals.append((rank, good[-1]))
            else:
                waiting = rank
            closed, pending = closed or bool(rows), ""
            continue
        if WEAK_TOTAL.search(compact):
            if values and _money(numbers[-1][1]):
                totals.append((1, values[-1]))
            closed, pending = closed or bool(rows), ""
            continue
        if closed:
            continue

        has_name = bool(LETTER.search(name))
        if not numbers:
            if has_name:
                pending = _name(name, in_items)
            continue
        following = _tail(lines[index + 1]) if index + 1 < len(lines) else ("x", [])
        next_is_numbers = not LETTER.search(following[0]) and any(_money(t) and not _is_barcode(t) for _n, t in following[1])
        if has_name and next_is_numbers and len(numbers) == 1 and "," not in numbers[0][1]:
            pending = _name(line, in_items)  # 이름이 숫자로 끝나고 금액은 다음 줄에 있다.
            continue
        if not has_name and not pending:
            continue
        choices = _choices(numbers, columns)
        if not choices:
            if has_name:
                pending = _name(line, in_items)
            continue
        if not in_items and len(numbers) == 1 and "," not in numbers[0][1] and "원" not in numbers[0][1]:
            if values[0] < 500 or values[0] % 50 or not has_name:
                continue  # 주소의 번지수 같은 숫자
        back = " ".join(t for _n, t in numbers[:choices[0][2]])
        label = _name((name + " " + back).strip(), in_items) if has_name else pending
        pending = ""
        choices = [c for c in choices if 1 <= c[0] <= 999 and 0 < c[1] <= MAX_PRICE]
        if LETTER.search(label) and choices:
            rows.append((label, choices))

    discount = sum(discounts)
    picked = [r[1][0] for r in rows]
    known = {t for _r, t in totals}
    known |= {t + discount for t in known} if discount else set()

    def amount(choice):
        return sum(c[1] for c in choice)

    verified = bool(rows) and amount(picked) in known
    if rows and known and not verified:
        # 애매한 줄은 총액과 맞아떨어지는 해석을 고른다. (바꾸는 줄이 적은 쪽 우선, 답이 하나일 때만)
        unsure = [i for i, r in enumerate(rows) if len(r[1]) > 1][:12]
        for count in range(1, len(unsure) + 1):
            hits = []
            for chosen in itertools.combinations(unsure, count):
                trial = list(picked)
                for i in chosen:
                    trial[i] = rows[i][1][1]
                if amount(trial) in known:
                    hits.append(trial)
            if hits:
                if len(hits) == 1 or count == len(unsure):
                    picked, verified = hits[0], True
                break
    items = [{"item": r[0], "qty": c[0], "price": c[1]} for r, c in zip(rows, picked)]
    subtotal = sum(i["price"] for i in items)
    if totals:
        top = max(r for r, _t in totals)
        best = [t for r, t in totals if r == top]
        total = best[-1]
        if verified and total not in (subtotal, subtotal - discount):
            total = next(t for _r, t in reversed(totals) if t in (subtotal, subtotal - discount))
    else:
        total = subtotal
    return {"items": items, "total": total, "labelled": bool(totals), "verified": verified, "discount": discount}


def quality(result):
    """0~1. 메뉴 금액을 모두 더한 값이 영수증 총액과 맞으면 높은 점수를 준다."""
    items, total = result["items"], result["total"]
    if not items:
        return 0.1 if result["labelled"] else 0.0
    if result["verified"]:
        return 0.97
    if not result["labelled"]:
        return min(0.6, 0.4 + len(items) * 0.03)
    subtotal = sum(i["price"] for i in items)
    return round(0.65 * min(subtotal, total) / max(subtotal, total, 1), 2)
