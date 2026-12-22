# -*- coding: utf-8 -*-
"""Deterministic release quality gate and forced-UTF-8 clean ZIP packager for PiaoDaiPlugin."""
import argparse
import ast
import builtins
import hashlib
import py_compile
import re
import sys
import tempfile
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent
PLUGIN_DIR = REPO_ROOT / "飘带插件"
PKG_DIR = PLUGIN_DIR / "piaodai_max"

EXCLUDED_DIR_NAMES = {"__pycache__", ".codegraph", ".git", ".vs", ".vscode", ".idea"}
EXCLUDED_EXTS = {".pyc", ".pyo", ".lnk", ".tmp", ".obj", ".exp", ".lib", ".pdb", ".ilk"}
EXCLUDED_FILE_NAMES = {"user_prefs.json", "Thumbs.db", "Desktop.ini"}


class Utf8ZipInfo(zipfile.ZipInfo):
    """ZipInfo subclass that forces UTF-8 filename flag (bit 0x800) on every entry, ASCII or non-ASCII."""

    def _encodeFilenameFlags(self):
        return self.filename.encode("utf-8"), self.flag_bits | 0x800


def _read_version():
    init_py = PKG_DIR / "__init__.py"
    tree = ast.parse(init_py.read_text(encoding="utf-8"), filename=str(init_py))
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for tgt in node.targets:
                if isinstance(tgt, ast.Name) and tgt.id == "__version__":
                    if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                        return node.value.value
    return "0.0.0"


def _collect_py_files():
    return sorted(
        p for p in PLUGIN_DIR.rglob("*.py")
        if not any(part in EXCLUDED_DIR_NAMES for part in p.parts)
    )


def _check_syntax_and_compile(py_files, failures):
    tmp_dir = Path(tempfile.gettempdir())
    for pf in py_files:
        src = pf.read_text(encoding="utf-8")
        try:
            ast.parse(src, filename=str(pf))
        except SyntaxError as exc:
            failures.append(f"AST SyntaxError in {pf.relative_to(REPO_ROOT)}: {exc}")
        try:
            tmp_c = tmp_dir / f"pd_gate_{pf.stem}.pyc"
            py_compile.compile(str(pf), cfile=str(tmp_c), doraise=True)
            try:
                tmp_c.unlink()
            except OSError:
                pass
        except Exception as exc:
            failures.append(f"py_compile failed in {pf.relative_to(REPO_ROOT)}: {exc}")


def _check_duplicate_defs(py_files, failures):
    skip_decos = {"property", "overload", "setter", "deleter"}
    for pf in py_files:
        tree = ast.parse(pf.read_text(encoding="utf-8"), filename=str(pf))
        # Module-level defs
        seen_mod = {}
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                if node.name in seen_mod:
                    failures.append(
                        f"Duplicate top-level def '{node.name}' in {pf.name} (L{seen_mod[node.name]} & L{node.lineno})"
                    )
                else:
                    seen_mod[node.name] = node.lineno
            if isinstance(node, ast.ClassDef):
                seen_cls = {}
                for item in node.body:
                    if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        decos = set()
                        for d in item.decorator_list:
                            if isinstance(d, ast.Name):
                                decos.add(d.id)
                            elif isinstance(d, ast.Attribute):
                                decos.add(d.attr)
                        if decos & skip_decos:
                            continue
                        if item.name in seen_cls:
                            failures.append(
                                f"Duplicate method '{node.name}.{item.name}' in {pf.name} (L{seen_cls[item.name]} & L{item.lineno})"
                            )
                        else:
                            seen_cls[item.name] = item.lineno


def _check_cross_module_imports_and_cycles(failures):
    pkg_files = {p.stem: p for p in PKG_DIR.glob("*.py")}
    exported = {}
    graph = {}

    def _collect_syms(stmts, syms, deps, is_top=True):
        for node in stmts:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                syms.add(node.name)
            elif isinstance(node, ast.Assign):
                for tgt in node.targets:
                    if isinstance(tgt, ast.Name):
                        syms.add(tgt.id)
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                syms.add(node.target.id)
            elif isinstance(node, ast.ImportFrom):
                if is_top and node.level == 1 and node.module:
                    deps.add(node.module)
                for alias in node.names:
                    if alias.name != "*":
                        syms.add(alias.asname or alias.name)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    syms.add(alias.asname or alias.name.split(".")[0])
            elif isinstance(node, (ast.Try, ast.If)):
                for attr in ("body", "orelse", "finalbody"):
                    sub = getattr(node, attr, None)
                    if isinstance(sub, list):
                        _collect_syms(sub, syms, deps, is_top=is_top)
                for h in getattr(node, "handlers", ()) or ():
                    _collect_syms(h.body, syms, deps, is_top=is_top)

    for mod_name, pf in sorted(pkg_files.items()):
        tree = ast.parse(pf.read_text(encoding="utf-8"), filename=str(pf))
        syms = set()
        deps = set()
        _collect_syms(tree.body, syms, deps, is_top=True)
        exported[mod_name] = syms
        graph[mod_name] = deps

    # Verify all relative imports resolve (both top-level and function-level)
    for mod_name, pf in sorted(pkg_files.items()):
        tree = ast.parse(pf.read_text(encoding="utf-8"), filename=str(pf))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.level == 1:
                if node.module is None:
                    # from . import submod_or_init_sym
                    init_syms = exported.get("__init__", set())
                    for alias in node.names:
                        if alias.name not in pkg_files and alias.name not in init_syms:
                            failures.append(f"Unresolved relative import '.{alias.name}' in {pf.name}:{node.lineno}")
                else:
                    if node.module not in pkg_files:
                        failures.append(f"Unresolved relative module '.{node.module}' in {pf.name}:{node.lineno}")
                    else:
                        target_syms = exported[node.module]
                        for alias in node.names:
                            if alias.name != "*" and alias.name not in target_syms:
                                failures.append(
                                    f"Unresolved symbol '{alias.name}' imported from '.{node.module}' in {pf.name}:{node.lineno}"
                                )

    # Top-level circular import DFS
    state = {}

    def _dfs(u, path):
        state[u] = 1
        for v in sorted(graph.get(u, ())):
            if v not in pkg_files:
                continue
            if state.get(v, 0) == 1:
                cyc = " -> ".join(path[path.index(v):] + [v])
                failures.append(f"Circular top-level import detected: {cyc}")
            elif state.get(v, 0) == 0:
                _dfs(v, path + [v])
        state[u] = 2

    for m in sorted(pkg_files):
        if state.get(m, 0) == 0:
            _dfs(m, [m])

    # Explicit leaf constraint on mw_theme.py, mw_persistence.py, mw_help.py
    forbidden_mods = {"main_window", "anim_library", "layer_queue_dialog"}
    for leaf_name in ("mw_theme.py", "mw_persistence.py", "mw_help.py"):
        leaf_pf = PKG_DIR / leaf_name
        if not leaf_pf.is_file():
            continue
        tree = ast.parse(leaf_pf.read_text(encoding="utf-8"), filename=leaf_name)
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.level == 1:
                if node.module in forbidden_mods:
                    failures.append(f"Leaf violation: {leaf_name} imports '{node.module}' at L{node.lineno}")
                elif node.module is None:
                    for al in node.names:
                        if al.name in forbidden_mods:
                            failures.append(f"Leaf violation: {leaf_name} imports '{al.name}' at L{node.lineno}")
            elif isinstance(node, ast.Import):
                for al in node.names:
                    if any(fm in al.name.split(".") for fm in forbidden_mods):
                        failures.append(f"Leaf violation: {leaf_name} imports '{al.name}' at L{node.lineno}")


_BUILTINS_SET = set(dir(builtins)) | {"__file__", "__name__", "__doc__", "__package__", "__spec__", "__annotations__"}


def _collect_assigned_names(node, out):
    if isinstance(node, ast.Name):
        out.add(node.id)
    elif isinstance(node, (ast.Tuple, ast.List)):
        for e in node.elts:
            _collect_assigned_names(e, out)
    elif isinstance(node, ast.Starred):
        _collect_assigned_names(node.value, out)


def _collect_scope_defs(stmts):
    defs = set()

    def _walk(nodes):
        for st in nodes:
            if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                defs.add(st.name)
            elif isinstance(st, ast.Assign):
                for t in st.targets:
                    _collect_assigned_names(t, defs)
            elif isinstance(st, (ast.AnnAssign, ast.AugAssign)):
                _collect_assigned_names(st.target, defs)
            elif isinstance(st, ast.Import):
                for al in st.names:
                    defs.add(al.asname or al.name.split(".")[0])
            elif isinstance(st, ast.ImportFrom):
                for al in st.names:
                    if al.name != "*":
                        defs.add(al.asname or al.name)
            elif isinstance(st, (ast.For, ast.AsyncFor)):
                _collect_assigned_names(st.target, defs)
                _walk(st.body)
                _walk(st.orelse)
            elif isinstance(st, (ast.With, ast.AsyncWith)):
                for it in st.items:
                    if it.optional_vars is not None:
                        _collect_assigned_names(it.optional_vars, defs)
                _walk(st.body)
            elif isinstance(st, (ast.If, ast.While)):
                _walk(st.body)
                _walk(st.orelse)
            elif isinstance(st, ast.Try):
                _walk(st.body)
                _walk(st.orelse)
                _walk(st.finalbody)
                for h in st.handlers:
                    if h.name:
                        defs.add(h.name)
                    _walk(h.body)

    _walk(stmts)
    return defs


def _check_undefined_symbols(py_files, failures):
    for pf in py_files:
        tree = ast.parse(pf.read_text(encoding="utf-8"), filename=str(pf))
        mod_defs = _collect_scope_defs(tree.body)

        def _check_expr(node, env):
            if node is None:
                return
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
                if node.id not in env and node.id not in _BUILTINS_SET:
                    failures.append(f"Undefined symbol '{node.id}' in {pf.name}:{node.lineno}")
                return
            if isinstance(node, ast.Lambda):
                l_env = set(env)
                for a in (node.args.posonlyargs + node.args.args + node.args.kwonlyargs):
                    l_env.add(a.arg)
                if node.args.vararg:
                    l_env.add(node.args.vararg.arg)
                if node.args.kwarg:
                    l_env.add(node.args.kwarg.arg)
                for d in node.args.defaults + [x for x in node.args.kw_defaults if x is not None]:
                    _check_expr(d, env)
                _check_expr(node.body, l_env)
                return
            if isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
                c_env = set(env)
                for gen in node.generators:
                    _check_expr(gen.iter, c_env)
                    _collect_assigned_names(gen.target, c_env)
                    for flt in gen.ifs:
                        _check_expr(flt, c_env)
                if isinstance(node, ast.DictComp):
                    _check_expr(node.key, c_env)
                    _check_expr(node.value, c_env)
                else:
                    _check_expr(node.elt, c_env)
                return
            for ch in ast.iter_child_nodes(node):
                _check_expr(ch, env)

        def _check_stmts(stmts, env):
            for st in stmts:
                if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    for d in st.decorator_list:
                        _check_expr(d, env)
                    for d in st.args.defaults + [x for x in st.args.kw_defaults if x is not None]:
                        _check_expr(d, env)
                    f_env = set(env)
                    for a in (st.args.posonlyargs + st.args.args + st.args.kwonlyargs):
                        f_env.add(a.arg)
                    if st.args.vararg:
                        f_env.add(st.args.vararg.arg)
                    if st.args.kwarg:
                        f_env.add(st.args.kwarg.arg)
                    f_env |= _collect_scope_defs(st.body)
                    _check_stmts(st.body, f_env)
                elif isinstance(st, ast.ClassDef):
                    for d in st.decorator_list:
                        _check_expr(d, env)
                    for b in st.bases:
                        _check_expr(b, env)
                    for kw in st.keywords:
                        _check_expr(kw.value, env)
                    c_env = set(env) | _collect_scope_defs(st.body)
                    for item in st.body:
                        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                            _check_stmts([item], env)
                        else:
                            _check_stmts([item], c_env)
                elif isinstance(st, (ast.Import, ast.ImportFrom, ast.Global, ast.Nonlocal, ast.Pass, ast.Break, ast.Continue)):
                    continue
                elif isinstance(st, (ast.For, ast.AsyncFor)):
                    _check_expr(st.iter, env)
                    _check_stmts(st.body, env)
                    _check_stmts(st.orelse, env)
                elif isinstance(st, (ast.With, ast.AsyncWith)):
                    for it in st.items:
                        _check_expr(it.context_expr, env)
                    _check_stmts(st.body, env)
                elif isinstance(st, (ast.If, ast.While)):
                    _check_expr(st.test, env)
                    _check_stmts(st.body, env)
                    _check_stmts(st.orelse, env)
                elif isinstance(st, ast.Try):
                    _check_stmts(st.body, env)
                    _check_stmts(st.orelse, env)
                    _check_stmts(st.finalbody, env)
                    for h in st.handlers:
                        if h.type:
                            _check_expr(h.type, env)
                        _check_stmts(h.body, env)
                else:
                    _check_expr(st, env)

        _check_stmts(tree.body, set(mod_defs))


def _check_qpainter_try_finally(pf, tree, failures):
    def _has_end_call(stmts, var_name):
        for st in stmts:
            for nd in ast.walk(st):
                if isinstance(nd, ast.Call) and isinstance(nd.func, ast.Attribute) and nd.func.attr == "end":
                    if isinstance(nd.func.value, ast.Name) and nd.func.value.id == var_name:
                        return True
        return False

    def _scan_block(stmts):
        for idx, stmt in enumerate(stmts):
            if isinstance(stmt, ast.Assign) and isinstance(stmt.value, ast.Call):
                fn = stmt.value.func
                cname = fn.attr if isinstance(fn, ast.Attribute) else (fn.id if isinstance(fn, ast.Name) else "")
                if cname == "QPainter" and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
                    var_name = stmt.targets[0].id
                    ok = False
                    if idx + 1 < len(stmts) and isinstance(stmts[idx + 1], ast.Try):
                        ok = _has_end_call(stmts[idx + 1].finalbody, var_name)
                    if not ok:
                        failures.append(
                            f"QPainter '{var_name}' in {pf.name}:{stmt.lineno} is not immediately guarded by try/finally {var_name}.end()"
                        )
            for child_attr in ("body", "orelse", "finalbody"):
                sub = getattr(stmt, child_attr, None)
                if isinstance(sub, list):
                    _scan_block(sub)
            for h in getattr(stmt, "handlers", ()) or ():
                _scan_block(h.body)

    _scan_block(tree.body)


def _check_redlines(py_files, failures):
    for pf in py_files:
        src = pf.read_text(encoding="utf-8")
        tree = ast.parse(src, filename=str(pf))

        # 1. .style() / .unpolish() / .polish()
        for pat in (r"\.style\s*\(", r"\.unpolish\s*\(", r"\.polish\s*\("):
            for m in re.finditer(pat, src):
                ln = src.count("\n", 0, m.start()) + 1
                failures.append(f"Forbidden Qt style call '{m.group(0)}' in {pf.name}:{ln}")

        # 2. AST redlines (never misfires on MAXScript string literals!)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                if node.func.attr == "exec_" and pf.name != "qt_compat.py":
                    failures.append(f"Bare .exec_() call outside qt_compat.py in {pf.name}:{node.lineno}")
            if isinstance(node, ast.Call):
                fn = node.func
                fname = fn.attr if isinstance(fn, ast.Attribute) else (fn.id if isinstance(fn, ast.Name) else "")
                if fname in ("FreeLibrary", "unload_native_lib"):
                    failures.append(f"Forbidden DLL unload call '{fname}()' in {pf.name}:{node.lineno}")
            if isinstance(node, ast.Attribute) and node.attr == "controller":
                if isinstance(node.value, ast.Attribute) and node.value.attr in ("pos", "position", "rotation", "scale"):
                    failures.append(
                        f"Forbidden Python .{node.value.attr}.controller access in {pf.name}:{node.lineno}"
                    )
            if isinstance(node, ast.Attribute) and node.attr in ("BitArray", "AnimLayerManager"):
                if isinstance(node.value, ast.Name) and node.value.id == "rt":
                    failures.append(f"Forbidden bare rt.{node.attr} access in {pf.name}:{node.lineno}")

        # 3. in coordsys parent (check non-comment lines)
        for ln_no, line in enumerate(src.splitlines(), 1):
            stripped = line.strip()
            if stripped.startswith("#"):
                continue
            if "in coordsys parent" in stripped.lower():
                failures.append(f"Forbidden 'in coordsys parent' in {pf.name}:{ln_no}")

        # 4. QPainter try/finally end()
        _check_qpainter_try_finally(pf, tree, failures)


def _check_maxscript_blocks(failures):
    mxs_count = 0
    for pf in sorted(PKG_DIR.glob("*.py")):
        tree = ast.parse(pf.read_text(encoding="utf-8"), filename=str(pf))
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                for tgt in node.targets:
                    if isinstance(tgt, ast.Name) and tgt.id.startswith("_MXS_") and tgt.id.endswith("_SCRIPT"):
                        if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                            mxs = node.value.value
                            mxs_count += 1
                            lines = [ln.strip() for ln in mxs.splitlines() if ln.strip() and not ln.strip().startswith("--")]
                            if lines and lines[0].startswith("("):
                                failures.append(f"MXS {tgt.id} in {pf.name} top-level wrapped in ()")
                            bal = 0
                            in_str = False
                            for raw_ln in mxs.splitlines():
                                i = 0
                                while i < len(raw_ln):
                                    ch = raw_ln[i]
                                    if not in_str and ch == "-" and i + 1 < len(raw_ln) and raw_ln[i + 1] == "-":
                                        break
                                    if ch == '"' and (i == 0 or raw_ln[i - 1] != "\\"):
                                        in_str = not in_str
                                    elif not in_str:
                                        if ch == "(":
                                            bal += 1
                                        elif ch == ")":
                                            bal -= 1
                                    i += 1
                            if bal != 0:
                                failures.append(f"MXS {tgt.id} in {pf.name} paren balance == {bal}")
                            bare = re.findall(r"\bcatch\s+(?!\()[^\s\r\n]+", mxs)
                            if bare:
                                failures.append(f"MXS {tgt.id} in {pf.name} has bare catch: {bare}")
    if mxs_count < 5:
        failures.append(f"Expected >= 5 _MXS_*_SCRIPT blocks, found {mxs_count}")
    return mxs_count


def _check_ui_tooltips(failures):
    ui_cls = {
        "QPushButton", "QCheckBox", "QComboBox", "QSpinBox", "QDoubleSpinBox",
        "QSlider", "QListWidget", "QTreeWidget", "QLineEdit", "QRadioButton",
        "QToolButton", "SpinSlider", "ColorSwatchButton",
    }
    results = []
    for ui_name in ("main_window.py", "bk_tools.py", "layer_queue_dialog.py", "anim_library.py", "widgets.py"):
        pf = PKG_DIR / ui_name
        tree = ast.parse(pf.read_text(encoding="utf-8"), filename=ui_name)
        created = set()
        tipped = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
                fn = node.value.func
                cname = fn.attr if isinstance(fn, ast.Attribute) else (fn.id if isinstance(fn, ast.Name) else "")
                if cname in ui_cls:
                    for tgt in node.targets:
                        if isinstance(tgt, ast.Attribute) and isinstance(tgt.value, ast.Name) and tgt.value.id == "self":
                            created.add(tgt.attr)
                            for kw in node.value.keywords:
                                if kw.arg == "tooltip":
                                    tipped.add(tgt.attr)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                attr = node.func.attr
                if attr == "setToolTip":
                    obj = node.func.value
                    if isinstance(obj, ast.Attribute) and isinstance(obj.value, ast.Name) and obj.value.id == "self":
                        tipped.add(obj.attr)
                elif attr == "_style_axis_slider" and node.args:
                    arg0 = node.args[0]
                    if isinstance(arg0, ast.Attribute) and isinstance(arg0.value, ast.Name) and arg0.value.id == "self":
                        tipped.add(arg0.attr)
        # widgets.py: spn_r / spn_g / spn_b are assigned in a tuple loop that calls spn.setToolTip(...)
        if ui_name == "widgets.py":
            src = pf.read_text(encoding="utf-8")
            if 'for ch_lbl, spn in (("R", self.spn_r), ("G", self.spn_g), ("B", self.spn_b)):' in src and "spn.setToolTip(" in src:
                tipped.update({"spn_r", "spn_g", "spn_b"})
        missing = sorted(created - tipped)
        results.append((ui_name, len(created & tipped), len(created), missing))
        if missing:
            failures.append(f"{ui_name} missing ToolTips on {missing}")
    return results


def _pack_clean_utf8_zip(out_zip: Path, failures):
    out_zip.parent.mkdir(parents=True, exist_ok=True)
    packed = []
    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for fpath in sorted(PLUGIN_DIR.rglob("*")):
            if not fpath.is_file():
                continue
            if (
                any(part in EXCLUDED_DIR_NAMES for part in fpath.parts)
                or fpath.suffix.lower() in EXCLUDED_EXTS
                or fpath.name in EXCLUDED_FILE_NAMES
            ):
                continue
            arcname = fpath.relative_to(REPO_ROOT).as_posix()
            zi = Utf8ZipInfo(arcname)
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.flag_bits |= 0x800
            zf.writestr(zi, fpath.read_bytes())
            packed.append(arcname)

    dirty = []
    non_utf8 = []
    with zipfile.ZipFile(out_zip, "r") as zf:
        bad = zf.testzip()
        if bad is not None:
            failures.append(f"ZIP integrity testzip() failed at: {bad}")
        for zi in zf.infolist():
            nm = zi.filename
            if any(d in nm.split("/") for d in EXCLUDED_DIR_NAMES) or nm.endswith(tuple(EXCLUDED_EXTS)) or Path(nm).name in EXCLUDED_FILE_NAMES:
                dirty.append(nm)
            if (zi.flag_bits & 0x800) == 0:
                non_utf8.append(nm)

    if dirty:
        failures.append(f"ZIP contains dirty/excluded files: {dirty}")
    if non_utf8:
        failures.append(f"ZIP entries missing UTF-8 flag_bits 0x800: {non_utf8[:5]}")

    sha = hashlib.sha256(out_zip.read_bytes()).hexdigest()[:16]
    return len(packed), out_zip.stat().st_size, sha


def main():
    parser = argparse.ArgumentParser(description="PiaoDaiPlugin deterministic quality gate & UTF-8 release packager.")
    parser.add_argument("--check-only", action="store_true", help="Run all static/redline/ToolTip checks without writing ZIP.")
    parser.add_argument("--out", default="", help="Optional output ZIP path.")
    args = parser.parse_args()

    version = _read_version()
    py_files = _collect_py_files()
    failures = []

    _check_syntax_and_compile(py_files, failures)
    _check_duplicate_defs(py_files, failures)
    _check_undefined_symbols(py_files, failures)
    _check_cross_module_imports_and_cycles(failures)
    _check_redlines(py_files, failures)
    mxs_cnt = _check_maxscript_blocks(failures)
    tooltip_res = _check_ui_tooltips(failures)

    print(f"=== PiaoDaiPlugin v{version} Deterministic Release Gate ===")
    print(f"Python files checked : {len(py_files)}")
    print(f"MAXScript blocks     : {mxs_cnt} (all top-level global, paren balance == 0, zero bare catch)")
    for ui_name, n_tip, n_tot, miss in tooltip_res:
        print(f"ToolTip audit        : {ui_name:22s} {n_tip}/{n_tot} (missing={miss})")

    if failures:
        print(f"\n[FAIL] {len(failures)} gate error(s):")
        for f in failures:
            print("  -", f)
        sys.exit(1)

    if not args.check_only:
        out_zip = Path(args.out) if args.out else (REPO_ROOT / f"PiaoDaiPlugin_v{version}.zip")
        n_files, n_bytes, sha = _pack_clean_utf8_zip(out_zip, failures)
        if failures:
            print(f"\n[FAIL] Packaging error(s):")
            for f in failures:
                print("  -", f)
            sys.exit(1)
        print(f"Clean UTF-8 ZIP      : {out_zip} ({n_files} files, {n_bytes:,} B, sha256={sha}, dirty=0, testzip=OK)")

    print("\nALL_GATES_PASSED (0 failures)")


if __name__ == "__main__":
    main()
