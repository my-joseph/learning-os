"""Check a typed expression's English reading without evaluating either input.

Call check_reading(math_input, english_reading) with two strings. It returns
"match", "mismatch" (two supported but different structures), or "unsupported"
(invalid, outside the grammar, over a limit, or ambiguous). The CLI accepts
one JSON object on stdin with those two keys and returns {"status": ...}.

Supported: decimal notation (including spoken digit-by-digit decimals),
cardinals below a trillion, single letters and pi, signed terms, arithmetic,
powers, explicit grouping, and common fraction names. Operands stay in order.
Grouping that changes how an expression parses and written decimal places are
significant. Calls, units, equations, collections and free-form English are
outside this grammar. No input or canonical reading is logged or persisted.
"""

from __future__ import annotations

import ast
import json
import re
import sys
from typing import Literal

from math_engine._parse import MAX_INPUT_LEN, SafeParseError, SecurityVisitor, _insert_implicit_mul, _normalize

READING_PRACTICE_VERSION = "v1"
ReadingStatus = Literal["match", "mismatch", "unsupported"]
MAX_READING_LEN = 800
MAX_READING_TOKENS = 160
_MAX_REQUEST_BYTES = 8192

_DIGITS = "zero one two three four five six seven eight nine".split()
_SMALL = _DIGITS + "ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
_TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
_POSITIVE_CARDINAL_START = set(_SMALL[1:]) | set(_TENS)
_SCALES = {"billion": 10**9, "million": 10**6, "thousand": 10**3}
_ORDINALS = "first second third fourth fifth sixth seventh eighth ninth tenth".split()
_SINGULAR_FRACTIONS = {word: index for index, word in enumerate(_ORDINALS[2:], 3)}
_SINGULAR_FRACTIONS.update(half=2, quarter=4)
_PLURAL_FRACTIONS = {word + "s": index for word, index in _SINGULAR_FRACTIONS.items() if word != "half"}
_PLURAL_FRACTIONS["halves"] = 2
_LETTERS = {
    "aitch": "h",
    "bee": "b",
    "dee": "d",
    "ex": "x",
    "gee": "g",
    "jay": "j",
    "kay": "k",
    "tee": "t",
    "vee": "v",
    "eye": "i",
    "zed": "z",
    "zee": "z",
}
_NAME = re.compile(r"[a-zA-Z]|pi")
_NUMBER = re.compile(r"[0-9]+(?:\.[0-9]*)?|\.[0-9]+")
_MATH_CHARS = re.compile(r"[a-zA-Z0-9.*/+()\-\s]+")
_MATH_OPS = {ast.Add: "+", ast.Sub: "-", ast.Mult: "*", ast.Div: "/", ast.Pow: "^"}
_SIGNS = {ast.UAdd: "+", ast.USub: "-"}
_PRECEDENCE = {"+": 1, "-": 1, "*": 2, "/": 2, "over": 2, "^": 4}
_SPOKEN_OPS = {"+": "plus", "-": "minus", "*": "times", "/": "divided by", "^": "to the power of"}

# Longest phrases first. Word boundaries prevent changes inside unknown words.
_PHRASES = {
    "opened parentheses": "(",
    "open parentheses": "(",
    "open parenthesis": "(",
    "close parentheses": ")",
    "close parenthesis": ")",
    "closed parentheses": ")",
    "the imaginary unit": "i",
    "imaginary unit": "i",
    "open bracket": "(",
    "close bracket": ")",
    "raised to the power of": "^",
    "to the power of": "^",
    "raised to": "^",
    "multiplied by": "*",
    "divided by": "/",
    "added to": "added_to",
    "subtracted from": "subtracted_from",
    "the sum of": "sum",
    "sum of": "sum",
    "the difference between": "difference",
    "the difference of": "difference",
    "difference between": "difference",
    "difference of": "difference",
    "the product of": "product",
    "product of": "product",
    "the quotient of": "quotient",
    "quotient of": "quotient",
    "plus": "+",
    "minus": "-",
    "times": "*",
    "negative": "negative",
    "positive": "positive",
    "add": "add",
    "subtract": "subtract",
    "multiply": "multiply",
    "divide": "divide",
}
_TOKEN_PATTERN = re.compile(r"[a-z_]+|[0-9]+(?:\.[0-9]+)?|\.[0-9]+|[()+*/^\-]|[^\s]")
_PHRASE_PATTERN = re.compile(r"\b(?:" + "|".join(sorted(_PHRASES, key=len, reverse=True)) + r")\b")
_PREFIX = {
    "sum": ("+", "and"),
    "difference": ("-", "and"),
    "product": ("*", "and"),
    "quotient": ("/", "and"),
    "add": ("+", "and"),
    "subtract": ("-", "from"),
    "multiply": ("*", "by"),
    "divide": ("/", "by"),
}
_GROUPS = {"(": ")", "[": "]", "{": "}"}
_LATEX_TOKEN = re.compile(r"\\[a-zA-Z]+|\\[,;! ]|[{}()[\]]|[^\\{}()[\]]+|\\")
_LATEX_OPS = {r"\times": "*", r"\cdot": "*", r"\div": "/", r"\pi": " pi "}
_LATEX_SPACING = {r"\left", r"\right", r"\,", r"\;", r"\!", r"\ ", r"\quad"}


class _Unsupported(ValueError):
    pass


def _plain_math(raw: str) -> str:
    """Translate only structural LaTeX groups/fractions, without interpreting prose."""
    if raw.startswith("$") and raw.endswith("$"):
        raw = raw[1:-1]
    tokens = (part for part in _LATEX_TOKEN.findall(raw) if part.strip())

    def group(close: str = "") -> str:
        output = []
        for token in tokens:
            if token == close:
                return "".join(output)
            if token in _GROUPS:
                output.append(f"({group(_GROUPS[token])})")
            elif token in (r"\frac", r"\dfrac", r"\tfrac"):
                if next(tokens, None) != "{":
                    raise _Unsupported
                top = group("}")
                if next(tokens, None) != "{":
                    raise _Unsupported
                output.append(f"(({top})/({group('}')}))")
            elif token in _GROUPS.values():
                raise _Unsupported
            elif token in _LATEX_SPACING:
                output.append(" ")
            else:
                output.append(_LATEX_OPS.get(token, token))
        if close:
            raise _Unsupported
        return "".join(output)

    return group()


def _number_token(text: str) -> tuple:
    if len(text) > 100 or not _NUMBER.fullmatch(text):
        raise _Unsupported
    whole, point, decimals = text.partition(".")
    whole = whole.lstrip("0") or "0"
    return ("number", whole + point + decimals) if decimals else ("number", whole)


def _math_tree(raw: str) -> tuple:
    if not raw or len(raw) > MAX_INPUT_LEN:
        raise _Unsupported
    source = _normalize(_plain_math(raw))
    if len(source) > MAX_INPUT_LEN or not _MATH_CHARS.fullmatch(source):
        raise _Unsupported
    source = _insert_implicit_mul(source)
    parsed = ast.parse(source, mode="eval")
    names = {node.id for node in ast.walk(parsed) if isinstance(node, ast.Name)}
    if any(not _NAME.fullmatch(name) for name in names) or len({name.lower() for name in names}) != len(names):
        raise _Unsupported
    SecurityVisitor(names, allowed_funcs=(), variables=names - {"pi", "i", "I"}).visit(parsed)

    def convert(node: ast.expr) -> tuple:
        if isinstance(node, ast.Constant):
            return _number_token(ast.get_source_segment(source, node) or "")
        if isinstance(node, ast.Name):
            return ("name", node.id.lower())
        if isinstance(node, ast.UnaryOp):
            return ("sign", _SIGNS[type(node.op)], convert(node.operand))
        if isinstance(node, ast.BinOp):
            return (_MATH_OPS[type(node.op)], convert(node.left), convert(node.right))
        raise _Unsupported

    return convert(parsed.body)


def _reading_tokens(raw: str) -> list[str]:
    if not raw or len(raw) > MAX_READING_LEN:
        raise _Unsupported
    text = raw.lower().strip().rstrip(" .!?").strip('"“”').rstrip(" .!?")
    if not re.fullmatch(r"[a-z0-9().,;:\s‑-]+", text) or not re.search(r"[a-z]", text):
        raise _Unsupported
    text = re.sub(r"(?<![\w.,])\d{1,3}(?:,\d{3})+(?![\d,])", lambda match: match[0].replace(",", ""), text)
    text = re.sub(r"(?<=[a-z])[-‑](?=[a-z])", " ", text)
    if "-" in text or "‑" in text:
        raise _Unsupported
    text = " ".join(re.sub(r"[,;:]", " ", text).split())
    text = _PHRASE_PATTERN.sub(lambda match: f" {_PHRASES[match[0]]} ", text)
    text = re.sub(
        r"\bto the (" + "|".join(_ORDINALS) + r")(?: power)?\b",
        lambda match: f" ^ ( {_ORDINALS.index(match[1]) + 1} ) ",
        text,
    )
    # Each token must be a word or decimal, or an operator emitted by the phrase grammar.
    tokens = _TOKEN_PATTERN.findall(text)
    if len(tokens) > MAX_READING_TOKENS:
        raise _Unsupported
    # Spoken 'over' has unclear scope alongside another infix operator in the same group.
    stack: list[list[str]] = [[]]
    for token in tokens:
        if token == "(":
            stack.append([])
        elif token == ")":
            if len(stack) == 1:
                raise _Unsupported
            stack.pop()
        elif token in _PRECEDENCE:
            ops = stack[-1]
            if "over" in ops or (token == "over" and ops):
                raise _Unsupported
            ops.append(token)
    if len(stack) != 1:
        raise _Unsupported
    return tokens


class _ReadingParser:
    def __init__(self, tokens: list[str]):
        self.tokens = tokens
        self.pos = 0

    def peek(self) -> str:
        return self.tokens[self.pos] if self.pos < len(self.tokens) else ""

    def take(self) -> str:
        token = self.peek()
        if token:
            self.pos += 1
        return token

    def require(self, wanted: str) -> None:
        if self.take() != wanted:
            raise _Unsupported

    def small_number(self) -> int:
        token = self.take()
        if token in _SMALL:
            return _SMALL.index(token)
        if token not in _TENS:
            raise _Unsupported
        value = 20 + 10 * _TENS.index(token)
        if self.peek() in _DIGITS[1:]:
            value += _DIGITS.index(self.take())
        return value

    def cardinal_group(self, *, reserve_and: bool) -> int:
        value = self.small_number()
        if self.peek() == "hundred" and 1 <= value <= 9:
            self.take()
            value *= 100
            if self.peek() == "and" and not reserve_and:
                self.take()
                value += self.small_number()
                if value % 100 == 0:
                    raise _Unsupported
            elif self.peek() in _POSITIVE_CARDINAL_START:
                value += self.small_number()
        return value

    def number(self, *, reserve_and: bool) -> tuple:
        token = self.peek()
        if _NUMBER.fullmatch(token):
            number = _number_token(self.take())
        else:
            whole = 0
            ceiling = 10**12
            group = 0 if token == "point" else self.cardinal_group(reserve_and=reserve_and)
            while self.peek() in _SCALES:
                scale = _SCALES[self.take()]
                if not group or scale >= ceiling:
                    raise _Unsupported
                whole += group * scale
                ceiling = scale
                if self.peek() == "and" and not reserve_and:
                    self.take()
                    group = self.cardinal_group(reserve_and=reserve_and)
                    if not group or self.peek() in _SCALES:
                        raise _Unsupported
                else:
                    group = (
                        self.cardinal_group(reserve_and=reserve_and) if self.peek() in _POSITIVE_CARDINAL_START else 0
                    )
            number = ("number", str(whole + group))
        if self.peek() == "point" and "." not in number[1]:
            self.take()
            digits = []
            while self.peek() in _DIGITS:
                digits.append(str(_DIGITS.index(self.take())))
            if not digits:
                raise _Unsupported
            number = _number_token(f"{number[1]}.{''.join(digits)}")
        return number

    def atom(self, *, reserve_and: bool) -> tuple:
        token = self.peek()
        if token == "(":
            self.take()
            result = self.expression()
            self.require(")")
            return result
        if token in _PREFIX:
            op, separator = _PREFIX[self.take()]
            left = self.expression(reserve_and=separator == "and")
            self.require(separator)
            right = self.expression(3, reserve_and=reserve_and)
            if self.peek() in _PRECEDENCE or self.peek() in ("added_to", "subtracted_from"):
                raise _Unsupported
            if token == "subtract":
                left, right = right, left
            return (op, left, right)
        if token in _POSITIVE_CARDINAL_START or token in ("zero", "point") or _NUMBER.fullmatch(token):
            number = self.number(reserve_and=reserve_and)
            fractions = _SINGULAR_FRACTIONS if number[1] == "1" else _PLURAL_FRACTIONS
            if self.peek() in fractions and "." not in number[1]:
                return ("/", number, ("number", str(fractions[self.take()])))
            return number
        if token == "a" and self.pos + 1 < len(self.tokens):
            denominator = _SINGULAR_FRACTIONS.get(self.tokens[self.pos + 1])
            if denominator is not None:
                self.pos += 2
                return ("/", ("number", "1"), ("number", str(denominator)))
        if token == "half":
            self.take()
            return ("/", ("number", "1"), ("number", "2"))
        name = _LETTERS.get(token, token)
        if not _NAME.fullmatch(name):
            raise _Unsupported
        self.take()
        return ("name", name)

    def expression(self, minimum: int = 1, *, reserve_and: bool = False) -> tuple:
        token = self.peek()
        if token in ("-", "+", "negative", "positive"):
            self.take()
            start = self.peek()
            sign = "-" if token in ("-", "negative") else "+"
            term = self.expression(3, reserve_and=reserve_and)
            # A signed fraction name such as "negative one half" reads the
            # signed numerator. "Negative (one half)" explicitly signs the whole fraction.
            if term[0] == "/" and start != "(" and start not in _PREFIX:
                left = ("/", ("sign", sign, term[1]), term[2])
            else:
                left = ("sign", sign, term)
        else:
            left = self.atom(reserve_and=reserve_and)

        if self.peek() in ("squared", "cubed"):
            power = "2" if self.take() == "squared" else "3"
            left = ("^", left, ("number", power))
            if self.peek() in ("squared", "cubed", "^"):
                raise _Unsupported

        while self.peek():
            op = self.peek()
            if minimum == 1 and op in ("added_to", "subtracted_from"):
                self.take()
                right = self.expression(3, reserve_and=reserve_and)
                if self.peek() in _PRECEDENCE or self.peek() in ("added_to", "subtracted_from"):
                    raise _Unsupported
                return ("+" if op == "added_to" else "-", right, left)
            name = _LETTERS.get(op, op)
            implicit = left[0] == "number" and (_NAME.fullmatch(name) or op == "(")
            op = "*" if implicit else op
            priority = _PRECEDENCE.get(op, 0)
            if priority < minimum:
                break
            if not implicit:
                self.take()
            grouped_exponent = self.peek() == "("
            right = self.expression(priority if op == "^" else priority + 1, reserve_and=reserve_and)
            if op == "^" and not grouped_exponent and self.peek() in _PRECEDENCE:
                # A verbal exponent followed by plus/minus can extend past that sign.
                raise _Unsupported
            if op == "over" and (_NAME.fullmatch(self.peek()) or self.peek() == "("):
                raise _Unsupported
            left = ("/" if op == "over" else op, left, right)
        return left


def check_reading(math_input: str, english_reading: str) -> ReadingStatus:
    """Compare the learner's two inputs. A result contains no input or answer text."""
    if not isinstance(math_input, str) or not isinstance(english_reading, str):
        return "unsupported"
    try:
        expected = _math_tree(math_input.strip()) if len(math_input) <= MAX_INPUT_LEN else None
        if expected is None:
            return "unsupported"
        parser = _ReadingParser(_reading_tokens(english_reading))
        actual = parser.expression()
        if parser.peek():
            return "unsupported"
    except (SafeParseError, _Unsupported, SyntaxError, RecursionError):
        return "unsupported"
    return "match" if actual == expected else "mismatch"


def _cardinal(value: int) -> str:
    if value < 20:
        return _SMALL[value]
    if value < 100:
        tens, rest = divmod(value, 10)
        label = _TENS[tens - 2]
    else:
        scale, name = next((scale, name) for name, scale in (*_SCALES.items(), ("hundred", 100)) if value >= scale)
        count, rest = divmod(value, scale)
        label = f"{_cardinal(count)} {name}"
    return f"{label} {_cardinal(rest)}" if rest else label


def _canonical(node: tuple) -> str:
    kind, value, *rest = node
    if kind == "number":
        whole, _, decimals = value.partition(".")
        if len(whole) > 12:
            raise _Unsupported
        spoken = _cardinal(int(whole))
        if decimals:
            spoken += " point " + " ".join(_DIGITS[int(digit)] for digit in decimals)
        return spoken
    if kind == "name":
        return value
    if kind == "sign":
        return f"({'negative' if value == '-' else 'positive'} {_canonical(rest[0])})"
    return f"({_canonical(value)} {_SPOKEN_OPS[kind]} {_canonical(rest[0])})"


def verify_reading_round_trip(math_input: str) -> ReadingStatus:
    """Generate and verify a temporary canonical reading during authoring."""
    if len(math_input) > MAX_INPUT_LEN:
        return "unsupported"
    try:
        reading = _canonical(_math_tree(math_input.strip()))
    except (SafeParseError, _Unsupported, SyntaxError, RecursionError):
        return "unsupported"
    if len(reading) > MAX_READING_LEN or len(_TOKEN_PATTERN.findall(reading)) > MAX_READING_TOKENS:
        return "unsupported"
    result = check_reading(math_input, reading)
    # The generator and checker must agree for expressions within authoring coverage.
    return "match" if result == "match" else "mismatch"


def main() -> None:
    status: ReadingStatus = "unsupported"
    try:
        raw = sys.stdin.buffer.read(_MAX_REQUEST_BYTES + 1)
        if len(raw) <= _MAX_REQUEST_BYTES:
            request = json.loads(raw)
            if isinstance(request, dict) and request.keys() == {"math_input", "english_reading"}:
                status = check_reading(request["math_input"], request["english_reading"])
    except (ValueError, RecursionError):
        pass
    print(json.dumps({"status": status}))


if __name__ == "__main__":
    main()
