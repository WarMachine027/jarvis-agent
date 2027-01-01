"""Herramientas deterministas de cálculo matemático/ingeniería, conversión de unidades y estado Git local.

Inspirado en `tools/calculator.py`, `templates/builtin/unit_convert.toml` y `tools/git_tool.py`
de Stanford OpenJarvis (Apache 2.0), 100% local en Python puro (AST seguro sin eval()).
"""

from __future__ import annotations

import ast
import math
import operator
import subprocess
from pathlib import Path
from typing import Any

from jarvis.core.updater import find_git_executable
from jarvis.core.win_hidden import hidden_subprocess_kwargs
from jarvis.tools.registry import ToolRegistry, ToolResult, ToolSpec

_SAFE_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}

_SAFE_FUNCS: dict[str, Any] = {
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "asin": math.asin,
    "acos": math.acos,
    "atan": math.atan,
    "atan2": math.atan2,
    "sqrt": math.sqrt,
    "cbrt": lambda x: math.copysign(abs(x) ** (1.0 / 3.0), x),
    "log": math.log,
    "log10": math.log10,
    "log2": math.log2,
    "exp": math.exp,
    "abs": abs,
    "round": round,
    "ceil": math.ceil,
    "floor": math.floor,
    "deg": math.degrees,
    "rad": math.radians,
    "sind": lambda d: math.sin(math.radians(d)),
    "cosd": lambda d: math.cos(math.radians(d)),
    "tand": lambda d: math.tan(math.radians(d)),
    "hypot": math.hypot,
}

_SAFE_CONSTS = {
    "pi": math.pi,
    "e": math.e,
    "tau": math.tau,
    "g0": 9.80665,
}


def _eval_ast(node: ast.AST) -> float:
    if isinstance(node, ast.Expression):
        return _eval_ast(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    if isinstance(node, ast.Name) and node.id in _SAFE_CONSTS:
        return float(_SAFE_CONSTS[node.id])
    if isinstance(node, ast.UnaryOp) and type(node.op) in _SAFE_OPS:
        return float(_SAFE_OPS[type(node.op)](_eval_ast(node.operand)))
    if isinstance(node, ast.BinOp) and type(node.op) in _SAFE_OPS:
        left = _eval_ast(node.left)
        right = _eval_ast(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > 1000:
            raise ValueError("Exponente demasiado grande.")
        return float(_SAFE_OPS[type(node.op)](left, right))
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _SAFE_FUNCS:
        args = [_eval_ast(a) for a in node.args]
        return float(_SAFE_FUNCS[node.func.id](*args))
    raise ValueError(f"Expresión no permitida: {ast.dump(node)}")


def calc_math(expression: str) -> ToolResult:
    """Evalúa expresiones matemáticas y de ingeniería de forma exacta y segura (sin alucinaciones aritméticas)."""
    expr = (expression or "").strip().replace("^", "**")
    if not expr:
        return ToolResult(ok=False, output="Expresión vacía.")
    try:
        tree = ast.parse(expr, mode="eval")
        val = _eval_ast(tree)
        if not math.isfinite(val):
            return ToolResult(ok=False, output=f"El resultado de '{expression}' no es un número finito ({val}).")
        formatted = int(val) if val.is_integer() and abs(val) < 1e15 else round(val, 8)
        return ToolResult(ok=True, output={"expression": expression, "result": formatted})
    except Exception as exc:
        return ToolResult(ok=False, output=f"Error evaluando '{expression}': {exc}")


_UNIT_FACTORS: dict[str, tuple[str, float]] = {
    # Longitud (base: m)
    "mm": ("length", 1e-3), "cm": ("length", 1e-2), "m": ("length", 1.0), "km": ("length", 1e3),
    "in": ("length", 0.0254), "ft": ("length", 0.3048), "yd": ("length", 0.9144), "mi": ("length", 1609.344),
    # Masa (base: kg)
    "mg": ("mass", 1e-6), "g": ("mass", 1e-3), "kg": ("mass", 1.0), "ton": ("mass", 1e3),
    "lb": ("mass", 0.45359237), "oz": ("mass", 0.0283495231),
    # Presión / esfuerzo mecánico (base: Pa — ideal para SolidWorks / mecánica)
    "pa": ("pressure", 1.0), "kpa": ("pressure", 1e3), "mpa": ("pressure", 1e6), "gpa": ("pressure", 1e9),
    "bar": ("pressure", 1e5), "atm": ("pressure", 101325.0), "psi": ("pressure", 6894.75729),
    # Fuerza (base: N)
    "n": ("force", 1.0), "kn": ("force", 1e3), "lbf": ("force", 4.4482216), "kgf": ("force", 9.80665),
    # Torque (base: N·m)
    "nm": ("torque", 1.0), "lbft": ("torque", 1.35581795),
    # Potencia (base: W)
    "w": ("power", 1.0), "kw": ("power", 1e3), "mw": ("power", 1e6), "hp": ("power", 745.699872),
    # Ángulo (base: rad)
    "rad": ("angle", 1.0), "deg": ("angle", math.pi / 180.0),
    # Datos (base: B)
    "b": ("data", 1.0), "kb": ("data", 1024.0), "mb": ("data", 1024.0**2), "gb": ("data", 1024.0**3), "tb": ("data", 1024.0**4),
}


def convert_units(value: float, from_unit: str, to_unit: str) -> ToolResult:
    """Convierte unidades físicas y de ingeniería (longitud, masa, presión MPa/psi, fuerza, potencia, temperatura, datos)."""
    u1 = (from_unit or "").strip().lower().replace("°", "")
    u2 = (to_unit or "").strip().lower().replace("°", "")
    v = float(value)

    # Temperatura
    if u1 in ("c", "f", "k") and u2 in ("c", "f", "k"):
        c = v if u1 == "c" else ((v - 32.0) * 5.0 / 9.0 if u1 == "f" else v - 273.15)
        out = c if u2 == "c" else ((c * 9.0 / 5.0 + 32.0) if u2 == "f" else c + 273.15)
        return ToolResult(ok=True, output={"value": v, "from": from_unit, "to": to_unit, "result": round(out, 6)})

    if u1 not in _UNIT_FACTORS or u2 not in _UNIT_FACTORS:
        return ToolResult(ok=False, output=f"Unidad no soportada ('{from_unit}' -> '{to_unit}').")
    cat1, f1 = _UNIT_FACTORS[u1]
    cat2, f2 = _UNIT_FACTORS[u2]
    if cat1 != cat2:
        return ToolResult(ok=False, output=f"Categorías incompatibles: '{from_unit}' ({cat1}) vs '{to_unit}' ({cat2}).")
    res = (v * f1) / f2
    return ToolResult(ok=True, output={"value": v, "from": from_unit, "to": to_unit, "result": round(res, 6)})


def git_repo_status(repo_path: str = "") -> ToolResult:
    """Consulta rama actual, cambios pendientes y últimos 5 commits de un repositorio Git local."""
    git_bin, git_env = find_git_executable()
    if not git_bin:
        return ToolResult(ok=False, output="No se encontró git.exe en este equipo.")

    target = Path(repo_path).expanduser().resolve() if repo_path.strip() else Path.cwd()
    if not target.exists():
        return ToolResult(ok=False, output=f"No existe la carpeta: {target}")

    def _run(args: list[str]) -> tuple[int, str]:
        proc = subprocess.run(
            [str(git_bin), "-C", str(target), *args],
            capture_output=True,
            text=True,
            timeout=8,
            encoding="utf-8",
            errors="replace",
            env=git_env,
            **hidden_subprocess_kwargs(),
        )
        return proc.returncode, (proc.stdout or proc.stderr or "").strip()

    rc, branch = _run(["rev-parse", "--abbrev-ref", "HEAD"])
    if rc != 0:
        return ToolResult(ok=False, output=f"La carpeta '{target}' no es un repositorio Git válido: {branch}")

    _, status = _run(["status", "-s"])
    _, commits = _run(["log", "-5", "--oneline"])
    return ToolResult(
        ok=True,
        output={
            "path": str(target),
            "branch": branch,
            "status": status,
            "recent_commits": commits,
        },
    )


def register_engineering_tools(registry: ToolRegistry) -> None:
    registry.register(
        ToolSpec(
            name="calc_math",
            description="Calculadora científica y de ingeniería exacta (soporta sin, cos, sind, cosd, sqrt, pi, log, exp, potencias). Úsala siempre para cálculos numéricos exactos.",
            parameters={
                "type": "object",
                "properties": {"expression": {"type": "string", "description": "Expresión matemática, ej. '2.5 * sind(30) + sqrt(144)'."}},
                "required": ["expression"],
            },
            handler=calc_math,
        )
    )
    registry.register(
        ToolSpec(
            name="convert_units",
            description="Convierte unidades de ingeniería y uso diario (mm/cm/m/in/ft, kg/lb, MPa/psi/bar, N/lbf, kW/hp, C/F/K, MB/GB).",
            parameters={
                "type": "object",
                "properties": {
                    "value": {"type": "number"},
                    "from_unit": {"type": "string", "description": "Ej. 'psi', 'in', 'C', 'hp'."},
                    "to_unit": {"type": "string", "description": "Ej. 'MPa', 'mm', 'F', 'kW'."},
                },
                "required": ["value", "from_unit", "to_unit"],
            },
            handler=convert_units,
        )
    )
    registry.register(
        ToolSpec(
            name="git_repo_status",
            description="Consulta el estado, rama y últimos commits de un repositorio Git local.",
            parameters={
                "type": "object",
                "properties": {"repo_path": {"type": "string", "description": "Ruta de la carpeta del repositorio."}},
                "required": [],
            },
            handler=git_repo_status,
        )
    )
