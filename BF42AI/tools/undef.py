import symtable, sys, builtins, ast
for path in sys.argv[1:]:
    src = open(path, encoding="utf-8").read()
    top = symtable.symtable(src, path, "exec")
    defined = set(dir(builtins)) | {"__file__", "__name__"}
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for a in node.names: defined.add((a.asname or a.name).split(".")[0])
        elif isinstance(node, (ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef)) and node in tree.body: defined.add(node.name)
    for sym in top.get_symbols():
        if sym.is_assigned() or sym.is_imported(): defined.add(sym.get_name())
    bad = set()
    def walk(t):
        for s in t.get_symbols():
            if (s.is_global() or (s.is_free() is False and s.is_referenced() and not s.is_local() and not s.is_parameter() and t.get_type() != "module")) \
               and s.is_referenced() and s.get_name() not in defined:
                if not s.is_local() and not s.is_parameter(): bad.add((s.get_name(), t.get_name()))
        for c in t.get_children(): walk(c)
    walk(top)
    real = [b for b in sorted(bad) if b[0] not in defined]
    print(path, "undefined globals:", real[:30])
