"""Named parameters with safe expression evaluation.

Every numeric input on a feature is stored as an *expression string*, not a
float.  That is what makes the model parametric: ``"width / 2 - wall"`` keeps
tracking its inputs after a rebuild.  Expressions are evaluated against the
document's parameter table with a whitelisted AST walker - no ``eval`` of
arbitrary code.
"""

from __future__ import annotations

import ast
import math
import re
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

# --------------------------------------------------------------------------
# functions and constants a user may call from an expression
# --------------------------------------------------------------------------

FUNCTIONS: Dict[str, Callable[..., float]] = {
    "abs": abs,
    "acos": lambda x: math.degrees(math.acos(x)),
    "asin": lambda x: math.degrees(math.asin(x)),
    "atan": lambda x: math.degrees(math.atan(x)),
    "atan2": lambda y, x: math.degrees(math.atan2(y, x)),
    "ceil": math.ceil,
    "cos": lambda x: math.cos(math.radians(x)),
    "exp": math.exp,
    "floor": math.floor,
    "hypot": math.hypot,
    "ln": math.log,
    "log": math.log10,
    "max": max,
    "min": min,
    "pow": pow,
    "round": round,
    "sign": lambda x: (x > 0) - (x < 0),
    "sin": lambda x: math.sin(math.radians(x)),
    "sqrt": math.sqrt,
    "tan": lambda x: math.tan(math.radians(x)),
}

CONSTANTS: Dict[str, float] = {
    "pi": math.pi,
    "e": math.e,
}

# Unit suffixes are accepted and normalised to mm / degrees, which are the
# document's internal units.
LENGTH_UNITS = {
    "mm": 1.0,
    "cm": 10.0,
    "m": 1000.0,
    "in": 25.4,
    "inch": 25.4,
    "ft": 304.8,
    "thou": 0.0254,
    "mil": 0.0254,
}
ANGLE_UNITS = {
    "deg": 1.0,
    "rad": 180.0 / math.pi,
}
ALL_UNITS = {**LENGTH_UNITS, **ANGLE_UNITS}

_UNIT_RE = re.compile(
    r"(?<=[\d\)\s])\s*(" + "|".join(sorted(ALL_UNITS, key=len, reverse=True)) + r")\b"
)

IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z_0-9]*$")


class ExpressionError(ValueError):
    """Raised when an expression cannot be parsed or evaluated."""


# --------------------------------------------------------------------------


_COMMA_NUMBER = re.compile(r"(?<![\w.,])(\d*),(\d+)(?![\d.,])")


# On a machine that writes a point, 1,500 is a thousand and a half to whoever
# types it: refused rather than read as 1.5, a thousand times too small.  The
# window says which machine this is; without one a comma is a decimal mark.
THOUSANDS_COMMA = False


def _pointed(m: "re.Match[str]") -> str:
    whole, part = m.group(1), m.group(2)
    if THOUSANDS_COMMA and len(part) == 3 and whole.strip("0"):
        return m.group(0)
    return "%s.%s" % (whole or "0", part)


def decimal_points(text: str) -> str:
    """The same expression with ``2,5`` written ``2.5``, as half the world
    types it.  Between a function's brackets a comma parts its values, so
    max(2,5) is left as it is.  A power may be written w^2, as in Inventor;
    it is kept as w**2, which every version of a file reads."""
    text = str(text).replace("^", "**")
    if "," not in text:
        return text
    out, held = [], ""
    inside = []                         # for each open bracket, a function's?
    for i, ch in enumerate(text + "\0"):
        if ch not in "()\0":
            held += ch
            continue
        out.append(held if any(inside) else _COMMA_NUMBER.sub(
            _pointed, held))
        if ch == "(":
            before = text[:i].rstrip()[-1:]
            inside.append(before.isalnum() or before == "_")
        elif ch == ")" and inside:
            inside.pop()
        out.append(ch)
        held = ""
    return "".join(out)[:-1]


def _strip_units(text: str) -> str:
    """Rewrite ``12mm`` / ``30 deg`` into plain numbers in document units."""

    def repl(m: "re.Match[str]") -> str:
        return " * %.12g" % ALL_UNITS[m.group(1)]

    return _UNIT_RE.sub(repl, decimal_points(text))


_ALLOWED_NODES = (
    ast.Expression,
    ast.BinOp,
    ast.UnaryOp,
    ast.Add,
    ast.Sub,
    ast.Mult,
    ast.Div,
    ast.FloorDiv,
    ast.Mod,
    ast.Pow,
    ast.USub,
    ast.UAdd,
    ast.Constant,
    ast.Name,
    ast.Load,
    ast.Call,
    ast.Compare,
    ast.Lt,
    ast.Gt,
    ast.LtE,
    ast.GtE,
    ast.Eq,
    ast.NotEq,
    ast.IfExp,
    ast.Tuple,
    # and, or, not: conditions such as a feature's suppress_if (FreeCAD
    # #8008, logical operators in expressions)
    ast.BoolOp,
    ast.And,
    ast.Or,
    ast.Not,
)


def _check(node: ast.AST) -> None:
    for child in ast.walk(node):
        if not isinstance(child, _ALLOWED_NODES):
            raise ExpressionError(
                "%s is not allowed in an expression" % type(child).__name__
            )
        if isinstance(child, ast.Call):
            if not isinstance(child.func, ast.Name) or child.func.id not in FUNCTIONS:
                raise ExpressionError("unknown function in expression")


def referenced_names(expression: str) -> List[str]:
    """Parameter names an expression depends on (functions/constants excluded)."""
    return list(_names_in(str(expression)))


@lru_cache(maxsize=16384)
def _names_in(text: str) -> Tuple[str, ...]:
    """Asked of every value of every feature on every rebuild, and settled
    by the text alone, so it is worked out once for each text."""
    try:
        tree = ast.parse(_strip_units(text), mode="eval")
    except SyntaxError:
        return ()
    out: List[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            if node.id in FUNCTIONS or node.id in CONSTANTS:
                continue
            if node.id not in out:
                out.append(node.id)
    return tuple(out)


@lru_cache(maxsize=8192)
def _compiled(text: str) -> Tuple[Any, str]:
    """An expression parsed, checked and compiled once, however often used.

    The sketcher works the whole part's parameters out on every mouse move
    of a drag, and parsing is most of what that costs.  The answer depends
    on the text alone, so it is kept: (code, "") or (None, the problem).
    """
    try:
        tree = ast.parse(_strip_units(text), mode="eval")
    except SyntaxError:
        return None, "cannot parse %r" % text
    try:
        _check(tree)
    except ExpressionError as exc:
        return None, str(exc)
    return compile(tree, "<expr>", "eval"), ""


def evaluate(expression: Any, scope: Optional[Dict[str, float]] = None) -> float:
    """Evaluate an expression string to a float in document units."""
    if isinstance(expression, (int, float)):
        return float(expression)

    text = str(expression).strip()
    if not text:
        raise ExpressionError("empty expression")

    code, problem = _compiled(text)
    if code is None:
        raise ExpressionError(problem)

    names: Dict[str, Any] = dict(CONSTANTS)
    if scope:
        names.update(scope)
    names.update(FUNCTIONS)

    try:
        value = eval(  # noqa: S307 - AST is whitelisted above
            code, {"__builtins__": {}}, names
        )
    except NameError as exc:
        raise ExpressionError(str(exc).replace("name", "parameter")) from exc
    except ZeroDivisionError as exc:
        raise ExpressionError("division by zero") from exc
    except Exception as exc:  # kernel-agnostic guard
        raise ExpressionError(str(exc)) from exc

    if isinstance(value, bool):
        return float(value)
    if not isinstance(value, (int, float)):
        raise ExpressionError("expression did not produce a number")
    if value != value or value in (float("inf"), float("-inf")):
        raise ExpressionError("expression produced a non-finite value")
    return float(value)


# --------------------------------------------------------------------------


def _control(data: Any) -> Optional[Dict[str, Any]]:
    """A control from a file: one that makes no sense is left out rather
    than stopping the file from opening."""
    if not data:
        return None
    from .customize import check
    try:
        return check(data)
    except ValueError:
        return None


@dataclass
class Parameter:
    """A single named model parameter."""

    name: str
    expression: str = "0"
    unit: str = "mm"
    comment: str = ""
    value: float = 0.0
    error: str = ""
    # taken from another file's parameter (paramlink.py): the file, what
    # it is called there, and why it could not be read
    link_file: str = ""
    link_name: str = ""
    link_error: str = ""
    # how the Customize panel asks for it (customize.py); None: it does not
    control: Optional[Dict[str, Any]] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            **({"linked": {"file": self.link_file, "name": self.link_name}}
               if self.link_file else {}),
            **({"control": dict(self.control)} if self.control else {}),
            "name": self.name,
            "expression": self.expression,
            "unit": self.unit,
            "comment": self.comment,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Parameter":
        return cls(
            name=data["name"],
            expression=str(data.get("expression", "0")),
            unit=data.get("unit", "mm"),
            comment=data.get("comment", ""),
            control=_control(data.get("control")),
            link_file=str((data.get("linked") or {}).get("file", "")),
            link_name=str((data.get("linked") or {}).get("name", "")),
        )


class ParameterTable:
    """Ordered parameter set with dependency-aware evaluation."""

    def __init__(self) -> None:
        self._params: Dict[str, Parameter] = {}
        # A part works its user parameters out together with its model
        # parameters, since either may be written in terms of the other.
        # It hands its own way of doing that in here; held weakly, so the
        # table does not keep a closed document alive.
        self._resolver: Optional[Callable[[], Any]] = None

    def bind(self, resolver: Callable[[], None]) -> None:
        """Have a document evaluate this table along with its own names."""
        import weakref

        self._resolver = weakref.WeakMethod(resolver)

    # -- container behaviour ------------------------------------------------

    def __contains__(self, name: object) -> bool:
        return name in self._params

    def __iter__(self):
        return iter(self._params.values())

    def __len__(self) -> int:
        return len(self._params)

    def __getitem__(self, name: str) -> Parameter:
        return self._params[name]

    def names(self) -> List[str]:
        return list(self._params)

    def get(self, name: str) -> Optional[Parameter]:
        return self._params.get(name)

    # -- mutation -----------------------------------------------------------

    def add(
        self,
        name: str,
        expression: str = "0",
        unit: str = "mm",
        comment: str = "",
    ) -> Parameter:
        if not IDENT_RE.match(name):
            raise ExpressionError("%r is not a valid parameter name" % name)
        if name in FUNCTIONS or name in CONSTANTS:
            raise ExpressionError("%r is a reserved name" % name)
        if name in self._params:
            raise ExpressionError("parameter %r already exists" % name)
        param = Parameter(name=name, expression=str(expression), unit=unit,
                          comment=comment)
        self._params[name] = param
        self.evaluate_all()
        return param

    def set_expression(self, name: str, expression: str) -> None:
        param = self._params[name]
        if param.link_file and str(expression) != param.expression:
            raise ExpressionError(
                "%s comes from %s: change it there, or unlink it"
                % (name, param.link_file.rsplit("/", 1)[-1]))
        param.expression = str(expression)
        self.evaluate_all()

    def rename(self, old: str, new: str) -> None:
        if old == new:
            return
        if not IDENT_RE.match(new):
            raise ExpressionError("%r is not a valid parameter name" % new)
        if new in self._params:
            raise ExpressionError("parameter %r already exists" % new)
        # preserve insertion order while swapping the key
        items = [(new, p) if k == old else (k, p) for k, p in self._params.items()]
        param = self._params[old]
        param.name = new
        self._params = dict(items)
        pattern = re.compile(r"\b%s\b" % re.escape(old))
        for other in self._params.values():
            if other is not param:
                other.expression = pattern.sub(new, other.expression)
        self.evaluate_all()

    def remove(self, name: str) -> None:
        self._params.pop(name, None)
        self.evaluate_all()

    def dependents(self, name: str) -> List[str]:
        """Parameters whose expressions reference ``name``."""
        return [p.name for p in self._params.values()
                if name in referenced_names(p.expression)]

    # -- evaluation ---------------------------------------------------------

    def evaluate_all(self) -> None:
        """Resolve every parameter, detecting cycles and unknown references."""
        resolver = self._resolver() if self._resolver is not None else None
        if resolver is not None:
            resolver()
            return
        order, cyclic = self._topological_order()
        scope: Dict[str, float] = {}

        for name in order:
            param = self._params[name]
            if name in cyclic:
                param.error = "circular reference"
                param.value = 0.0
                continue
            try:
                param.value = evaluate(param.expression, scope)
                param.error = ""
            except ExpressionError as exc:
                param.error = str(exc)
                param.value = 0.0
            scope[name] = param.value

        for name in cyclic:
            self._params[name].error = "circular reference"

    def _topological_order(self) -> Tuple[List[str], set]:
        visited: Dict[str, int] = {}
        order: List[str] = []
        cyclic: set = set()

        def visit(name: str, stack: Tuple[str, ...]) -> None:
            state = visited.get(name, 0)
            if state == 2:
                return
            if state == 1:
                cyclic.update(stack[stack.index(name):])
                return
            visited[name] = 1
            for dep in referenced_names(self._params[name].expression):
                if dep in self._params:
                    visit(dep, stack + (name,))
            visited[name] = 2
            order.append(name)

        for name in self._params:
            visit(name, ())
        return order, cyclic

    def scope(self) -> Dict[str, float]:
        """Name -> value mapping used to evaluate feature expressions."""
        return {p.name: p.value for p in self._params.values()}

    def eval(self, expression: Any, default: Optional[float] = None) -> float:
        """Evaluate ``expression`` in this table's scope."""
        try:
            return evaluate(expression, self.scope())
        except ExpressionError:
            if default is None:
                raise
            return default

    @property
    def errors(self) -> List[str]:
        return ["%s: %s" % (p.name, p.error) for p in self._params.values() if p.error]

    # -- serialisation ------------------------------------------------------

    def to_list(self) -> List[Dict[str, Any]]:
        return [p.to_dict() for p in self._params.values()]

    def load(self, data: Iterable[Dict[str, Any]]) -> None:
        self._params.clear()
        for entry in data:
            param = Parameter.from_dict(entry)
            self._params[param.name] = param
        self.evaluate_all()


# --------------------------------------------------------------------------
# why an expression fails, in words
# --------------------------------------------------------------------------


def explain(expression: Any, scope: Optional[Dict[str, float]] = None,
            table: Optional["ParameterTable"] = None,
            name: str = "") -> List[str]:
    """What is wrong with an expression and what it reads, line by line:
    where it does not parse, each name it does not know (with the nearest
    ones it does), each name it reads and its value, a division by zero,
    and, with ``table`` and ``name``, the loop a circular one goes round."""
    import difflib

    text = str(expression).strip()
    scope = dict(scope or {})
    out: List[str] = []
    if not text:
        return ["It is empty: write a number or a sum, like 20 or w / 2."]
    try:
        ast.parse(_strip_units(text), mode="eval")
    except SyntaxError as exc:
        where = max(0, (exc.offset or 1) - 1)
        out.append("It does not parse at character %d:" % (where + 1))
        out.append("    " + text)
        out.append("    " + " " * where + "^")
        if text.count("(") != text.count(")"):
            out.append("The brackets do not pair: %d ( and %d )."
                       % (text.count("("), text.count(")")))
        return out
    known = set(scope) | set(CONSTANTS) | set(FUNCTIONS)
    for ref in referenced_names(text):
        if ref in scope:
            out.append("%s = %s" % (ref, _short(scope[ref])))
        elif ref in CONSTANTS:
            out.append("%s = %s (a constant)" % (ref, _short(CONSTANTS[ref])))
        elif ref not in FUNCTIONS:
            near = difflib.get_close_matches(ref, sorted(known), 3, 0.6)
            out.append("%r is not a parameter%s" % (
                ref, ("; did you mean %s?" % " or ".join(near))
                if near else ""))
    if table is not None and name and name in table:
        _order, cyclic = table._topological_order()
        if name in cyclic:
            loop = [name]
            seen = {name}
            here = name
            while True:
                nxt = next((r for r in referenced_names(
                    table[here].expression) if r in cyclic), None)
                if nxt is None:
                    break
                loop.append(nxt)
                if nxt in seen:
                    break
                seen.add(nxt)
                here = nxt
            out.append("It goes round in a circle: %s." % " -> ".join(loop))
            return out
    try:
        value = evaluate(text, scope)
        out.append("It works out to %s." % _short(value))
    except ExpressionError as exc:
        if "division by zero" in str(exc):
            out.append("It divides by zero: something under a / is 0.")
        elif not any("is not a parameter" in line for line in out):
            out.append("It fails: %s." % exc)
    return out


def _short(v: float) -> str:
    return ("%.6g" % v) if isinstance(v, (int, float)) else str(v)


def completions(prefix: str, scope_names: Iterable[str]) -> List[str]:
    """What a name being typed could be: parameters first, then functions
    and constants, each starting with ``prefix`` (case ignored)."""
    p = prefix.lower()
    names = sorted(n for n in set(scope_names) if n.lower().startswith(p))
    rest = sorted(n for n in list(FUNCTIONS) + list(CONSTANTS)
                  if n.lower().startswith(p) and n not in names)
    return names + rest
