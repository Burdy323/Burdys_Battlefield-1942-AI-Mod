"""deepaudit.py - project-wide static checks beyond bf42audit.py (s8t78 audit, USER 2026-11-08 'audit the entire project').
Run from the BF42AI folder: python tools/deepaudit.py
  A1 self.<attr> read in a class but never assigned anywhere in the project (any class / setattr / __dict__ key) and not a method
  A2 <obj>.<name>(...) called where <name> is defined as no function / method / attribute anywhere in the project or the stdlib objects used
  A3 ctx.send('<cmd> ...') commands the DLL source (bf42ai.c) has no startsWith/strcmp handler for
  A4 ctx.on('<prefix>') handlers whose prefix the DLL never prints (pktBegin/puts_ first token)
  A5 calls of module-level functions with a wrong positional argument count
Findings are leads, not proof (dynamic attributes exist): each is checked by hand."""
import ast, glob, os, re, sys, builtins
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILES = [os.path.join(HERE, "bf42brain.py")] + sorted(glob.glob(os.path.join(HERE, "brainlib", "*.py")))
trees = {f: ast.parse(open(f, encoding="utf-8").read(), f) for f in FILES}
assigned, defs, strkeys = set(), set(), set()
for f, t in trees.items():
    for n in ast.walk(t):
        if isinstance(n, ast.Attribute) and isinstance(n.ctx, (ast.Store, ast.Del)): assigned.add(n.attr)
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)): defs.add(n.name)
        elif isinstance(n, ast.Constant) and isinstance(n.value, str) and re.fullmatch(r"[A-Za-z_]\w*", n.value): strkeys.add(n.value)
        elif isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store): assigned.add(n.id)
        elif isinstance(n, ast.arg): assigned.add(n.arg)
known = assigned | defs | strkeys | set(dir(builtins))
for o in ("", [], {}, set(), 1.0, 1, (), b"", __import__("socket").socket, __import__("struct"), __import__("math"), __import__("collections").deque(),
          __import__("random").Random(), __import__("json"), __import__("os"), __import__("os").path, __import__("time"), __import__("threading").Thread,
          __import__("subprocess").Popen, __import__("re").compile("x"), __import__("re").match("x", "x")):
    known |= set(dir(o))
try:
    import numpy; known |= set(dir(numpy)) | set(dir(numpy.zeros(1)))
except ImportError: pass
out = []
mods = set()
for t in trees.values():
    for n in ast.walk(t):
        if isinstance(n, (ast.Import, ast.ImportFrom)):
            for a in n.names: mods.add((a.asname or a.name).split(".")[0])
for f, t in trees.items():
    rel = os.path.relpath(f, HERE)
    for n in ast.walk(t):
        if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id in mods: continue
        if isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Load) and n.attr not in known and not n.attr.startswith("__"):
            base = n.value.id if isinstance(n.value, ast.Name) else type(n.value).__name__
            if base in ("np", "numpy", "scipy", "ctypes", "sys", "_t", "socket"): continue
            out.append(("A1/A2", rel, n.lineno, f"{base}.{n.attr} read but never assigned / defined anywhere"))
# A3 / A4: DLL command and reply prefixes
c = open(os.path.join(HERE, "bf42ai.c"), encoding="latin1").read() if os.path.exists(os.path.join(HERE, "bf42ai.c")) else ""
dll_cmds = set(re.findall(r'startsWith\(c,"([^"]+)"\)', c)) | set(re.findall(r'strcmp\(c,"([^"]+)"\)', c)) | set(re.findall(r'cmdIs\(c,"([^"]+)"\)', c))
dll_out = set(m.split()[0] for m in re.findall(r'puts_\("([a-zA-Z][^"]*)"\)', c) if m.split())
for f, t in trees.items():
    rel = os.path.relpath(f, HERE)
    for n in ast.walk(t):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "send" and n.args:
            a = n.args[0]; s = None
            if isinstance(a, ast.Constant) and isinstance(a.value, str): s = a.value
            elif isinstance(a, ast.JoinedStr) and a.values and isinstance(a.values[0], ast.Constant): s = a.values[0].value
            if not s or not s.strip(): continue
            w = s.split()[0]
            if c and not any(w == d.strip() or (w + " ").startswith(d) or d.startswith(w) for d in dll_cmds):
                out.append(("A3", rel, n.lineno, f"ctx.send('{w} ...') - no DLL handler found"))
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "on" and len(n.args) == 2 and isinstance(n.args[0], ast.Constant):
            p = n.args[0].value.split()[0] if n.args[0].value.split() else ""
            if c and p and not any(o == p or o.startswith(p) for o in dll_out) and ('"' + p) not in c:
                out.append(("A4", rel, n.lineno, f"ctx.on('{n.args[0].value}') - the DLL never prints '{p}' first"))
# A5: module-level function arity (same file)
for f, t in trees.items():
    rel = os.path.relpath(f, HERE); fn = {}
    for n in t.body:
        if isinstance(n, ast.FunctionDef):
            a = n.args; req = len(a.args) - len(a.defaults); mx = None if a.vararg else len(a.args); fn[n.name] = (req, mx)
    for n in ast.walk(t):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in fn and not any(isinstance(x, ast.Starred) for x in n.args) and not n.keywords:
            req, mx = fn[n.func.id]; k = len(n.args)
            if k < req or (mx is not None and k > mx): out.append(("A5", rel, n.lineno, f"{n.func.id}() called with {k} args (wants {req}..{mx})"))
for o in sorted(set(out), key=lambda q: (q[0], q[1], q[2])): print(f"{o[0]:6s} {o[1]}:{o[2]} {o[3]}")
print(f"deepaudit: {len(set(out))} leads")
