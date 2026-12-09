"""The four files tools added by the gap fill really run: notebooks, a file diff and charts (svg needs no library)."""
import json

import pytest

from qalam.fileops import Workspace, run_file_tool


@pytest.fixture()
def ws(tmp_path):
    return Workspace(tmp_path / "work")


def test_notebook_read_and_edit(ws):
    nb = {"cells": [{"cell_type": "code", "source": ["print(1)"], "outputs": [{"output_type": "stream", "text": ["1\n"]}], "metadata": {}, "execution_count": 1}], "metadata": {}, "nbformat": 4, "nbformat_minor": 5}
    ws.write_text("a.ipynb", json.dumps(nb))
    assert "print(1)" in run_file_tool(ws, "notebook_read", {"path": "a.ipynb"})[1] and "1" in run_file_tool(ws, "notebook_read", {"path": "a.ipynb", "cells": "0"})[1]
    ok, msg = run_file_tool(ws, "notebook_edit", {"path": "a.ipynb", "ops": [{"op": "insert", "index": 1, "type": "markdown", "source": "# Title"}, {"op": "replace", "index": 0, "source": "print(2)"}]})
    assert ok, msg
    text = run_file_tool(ws, "notebook_read", {"path": "a.ipynb"})[1]
    assert "print(2)" in text and "# Title" in text and "print(1)" not in text
    assert not run_file_tool(ws, "notebook_edit", {"path": "a.ipynb", "ops": [{"op": "run", "index": 0}]})[0]      # running code is computer_run, never here
    assert not run_file_tool(ws, "notebook_edit", {"path": "a.ipynb", "ops": [{"op": "delete", "index": 9}]})[0]
    assert not run_file_tool(ws, "notebook_read", {"path": "a.ipynb", "cells": "5"})[0]


def test_file_diff(ws):
    ws.write_text("x.txt", "a\nb\n")
    ws.write_text("y.txt", "a\nc\n")
    ok, d = run_file_tool(ws, "file_diff", {"path": "x.txt", "other": "y.txt"})
    assert ok and "-b" in d and "+c" in d
    assert run_file_tool(ws, "file_diff", {"path": "x.txt", "other": "x.txt"})[1] == "the files are identical"
    assert not run_file_tool(ws, "file_diff", {"path": "x.txt", "other": "../y"})[0]          # still confined to the workspace


@pytest.mark.parametrize("kind", ["bar", "line", "scatter", "pie", "hist"])
def test_chart_svg_for_every_kind_without_any_library(ws, kind):
    ws.write_text("d.csv", "name,val\na,3\nb,5\nc,2\n")
    ok, msg = run_file_tool(ws, "chart_create", {"path": "d.csv", "kind": kind, "out": f"c_{kind}.svg", "title": "t"})
    assert ok, msg
    svg = ws.path(f"c_{kind}.svg").read_text(encoding="utf-8")
    assert svg.startswith("<svg") and svg.endswith("</svg>")


def test_chart_from_json_and_clear_failures(ws):
    ws.write_text("d.json", json.dumps([{"m": "jan", "v": 4}, {"m": "feb", "v": 9}]))
    assert run_file_tool(ws, "chart_create", {"path": "d.json", "kind": "bar", "out": "c.svg", "x": "m", "y": "v"})[0]
    ws.write_text("t.csv", "a,b\nx,y\n")
    assert not run_file_tool(ws, "chart_create", {"path": "t.csv", "kind": "bar", "out": "c2.svg"})[0]      # no numeric data
