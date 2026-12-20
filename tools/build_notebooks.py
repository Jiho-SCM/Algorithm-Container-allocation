"""notebooks_src/*.py(셀 구분: '# %%', 마크다운: '# %% [markdown]')를 실행해
출력(텍스트·표·그래프)이 들어간 notebooks/*.ipynb 를 만든다. Jupyter 없이도 동작한다.

사용: python tools/build_notebooks.py            (전부)
      python tools/build_notebooks.py 04 08      (번호로 골라서)
"""
from __future__ import annotations

import ast
import base64
import contextlib
import io
import json
import os
import sys
import traceback
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "notebooks_src"
OUT = ROOT / "notebooks"


def split_cells(text: str):
    cells, kind, buf = [], None, []
    for line in text.splitlines():
        if line.startswith("# %%"):
            if kind is not None:
                cells.append((kind, buf))
            kind = "markdown" if "[markdown]" in line else "code"
            buf = []
        elif kind is not None:
            buf.append(line)
    if kind is not None:
        cells.append((kind, buf))
    out = []
    for kind, lines in cells:
        while lines and not lines[-1].strip():
            lines.pop()
        while lines and not lines[0].strip():
            lines.pop(0)
        if kind == "markdown":
            lines = [ln[2:] if ln.startswith("# ") else ln.lstrip("#") for ln in lines]
        out.append((kind, "\n".join(lines)))
    return out


def _src(text):
    lines = text.split("\n")
    return [ln + "\n" for ln in lines[:-1]] + [lines[-1]] if lines else []


def rich(obj):
    data = {"text/plain": _src(repr(obj))}
    if hasattr(obj, "_repr_html_"):
        try:
            h = obj._repr_html_()
            if h:
                data["text/html"] = _src(h)
        except Exception:
            pass
    return data


def run_notebook(path: Path):
    ns = {"__name__": "__main__"}
    outputs_holder = []

    def display(*objs):
        for o in objs:
            outputs_holder.append({"output_type": "display_data", "metadata": {}, "data": rich(o)})

    ns["display"] = display
    cells, count = [], 0
    os.chdir(OUT)
    for kind, text in split_cells(path.read_text(encoding="utf-8")):
        if kind == "markdown":
            cells.append({"cell_type": "markdown", "metadata": {}, "source": _src(text)})
            continue
        count += 1
        outputs_holder.clear()
        buf = io.StringIO()
        tree = ast.parse(text)
        last = None
        if tree.body and isinstance(tree.body[-1], ast.Expr):
            last = ast.Expression(tree.body.pop().value)
        try:
            with contextlib.redirect_stdout(buf):
                exec(compile(tree, f"<{path.stem} cell {count}>", "exec"), ns)
                value = eval(compile(last, f"<{path.stem} cell {count}>", "eval"), ns) if last else None
        except Exception:
            print(buf.getvalue())
            traceback.print_exc()
            raise SystemExit(f"[실패] {path.name} 셀 {count}")
        outs = []
        if buf.getvalue():
            outs.append({"output_type": "stream", "name": "stdout", "text": _src(buf.getvalue())})
        outs += [dict(o) for o in outputs_holder]
        for num in plt.get_fignums():
            fig = plt.figure(num)
            b = io.BytesIO()
            fig.savefig(b, format="png", bbox_inches="tight", dpi=90)
            outs.append({"output_type": "display_data", "metadata": {},
                         "data": {"image/png": base64.b64encode(b.getvalue()).decode(), "text/plain": ["<Figure>"]}})
            plt.close(fig)
        if value is not None:
            outs.append({"output_type": "execute_result", "execution_count": count, "metadata": {}, "data": rich(value)})
        cells.append({"cell_type": "code", "execution_count": count, "metadata": {}, "outputs": outs, "source": _src(text)})
    nb = {"cells": cells, "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
                                       "language_info": {"name": "python"}}, "nbformat": 4, "nbformat_minor": 5}
    dst = OUT / (path.stem + ".ipynb")
    dst.write_text(json.dumps(nb, ensure_ascii=False, indent=1), encoding="utf-8")
    return dst, count


def main(argv):
    OUT.mkdir(exist_ok=True)
    files = sorted(SRC.glob("*.py"))
    if argv:
        files = [f for f in files if any(f.name.startswith(a) for a in argv)]
    import importlib.util
    for f in files:
        if "import torch" in f.read_text(encoding="utf-8") and importlib.util.find_spec("torch") is None:
            print(f"[건너뜀] {f.name}: PyTorch가 없습니다. 'pip install torch' 후 다시 실행하세요.")
            continue
        dst, n = run_notebook(f)
        print(f"[완료] {dst.relative_to(ROOT)} (코드 셀 {n}개)")


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    main(sys.argv[1:])
