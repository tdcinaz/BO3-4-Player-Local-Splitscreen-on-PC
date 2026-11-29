"""What does a new ezz BOIII version change that touches the mod?  (static, minutes)
    python tools/ezz_update_audit.py <old ezz source> <new ezz source> [--image <dump>]
Get the sources from ezz's GitHub repository (Ezz-lol / boiii-free): a shallow clone of tag
vX.Y.Z for each version (git clone --depth 1 --branch vX.Y.Z <repository>; ezz_src/ holds 3.0.0). Compares the NEW version against the OLD one the mod already works
with, and against every address in component/splitscreen_addresses.hpp. Read-only.

  0  assumptions  supported game exe checksum, the plugin loader, and the SetProcessDPIAware
                  stub the plugin starts from (release/src/ezz_plugin.cpp) - if one of these
                  changed, nothing else below matters yet
  1  code         sites ezz patches (hook::jump/call/nop/set/copy/retn/move, detour.create)
                  that are new; for each, mod sites inside the same function (.pdata extent)
                  or within 0x200 bytes. A JUMP over a function the mod patches inside makes
                  those patches dead code (2026-11-21: CG_GetLocalClientViewParams).
  2  data         ezz symbols newly used in code that lie inside an array the mod moved, or
                  just after a data address the mod uses. ezz's C++ then reads the abandoned
                  original (2026-11-21: s_joinClient -> "Failed to host lobby").
  3  table writes game function tables ezz fills with its own C++ (`sym->Field.function = ...`,
                  `sym->field = ...`): the engine functions behind those entries no longer run,
                  so a mod patch inside them is dead too. Check each new table by hand.
Every hit is a lead, not a verdict: read both sides before changing anything (CLAUDE.md).
Addresses: ezz writes 0x14xxxxxxx (image base 0x140000000), any size; RVAs printed.
"""
import bisect, os, re, struct, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
args = sys.argv[1:]
image = os.path.join(ROOT, "BlackOps3_06531394_UNPACKED.exe")
if "--image" in args:
    i = args.index("--image"); image = args[i + 1]; del args[i:i + 2]
if len(args) != 2:
    sys.exit(__doc__)
OLD, NEW = (os.path.abspath(a) for a in args)
MOD_HDR = os.path.join(ROOT, "component", "splitscreen_addresses.hpp")
if not os.path.exists(MOD_HDR):   # layout of the public repository
    MOD_HDR = os.path.join(ROOT, "src", "component", "splitscreen_addresses.hpp")
BASE = 0x140000000
ADDR = r"0x(1[4-9A-Fa-f][0-9A-Fa-f]{7})"          # 0x140000000 .. 0x1FFFFFFFF


def rva(hexstr):
    return int(hexstr, 16) - BASE


def files(root, sub, exts):
    top = os.path.join(root, "src", "client", sub) if sub else os.path.join(root, "src", "client")
    for dirpath, _, names in os.walk(top):
        if os.sep + "deps" + os.sep in dirpath + os.sep:
            continue
        for n in names:
            if n.endswith(exts):
                yield os.path.join(dirpath, n)


def read(p):
    return open(p, encoding="utf-8", errors="ignore").read()


def strip_comments(t):
    t = re.sub(r"/\*.*?\*/", lambda m: "\n" * m.group(0).count("\n"), t, flags=re.S)
    return re.sub(r"//[^\n]*", "", t)


def symbols(root):
    """name -> rva for every `symbol<...> name{0x14...` / `name{0x14...` declaration."""
    out = {}
    for p in files(root, "", (".hpp", ".h")):
        for m in re.finditer(r"(\w+)\s*\{\s*" + ADDR, read(p)):
            out.setdefault(m.group(1), rva(m.group(2)))
    return out


def data_symbols(root):
    """rva -> (name, type) for symbol<T> declarations (functions and data)."""
    out = {}
    for p in files(root, "", (".hpp", ".h")):
        for m in re.finditer(r"symbol<(.*?)>\s+(\w+)\s*\{\s*" + ADDR, read(p), re.S):
            out.setdefault(rva(m.group(3)), (m.group(2), " ".join(m.group(1).split())[:40]))
    return out


def code_text(root):
    return "\n".join(strip_comments(read(p)) for p in files(root, "", (".cpp",)))


# ------------------------------------------------------------------ the mod's addresses
hdr = read(MOD_HDR)
mod_all = sorted({int(m, 16) for m in re.findall(r"\b0x([0-9A-Fa-f]{8})\b", hdr)})
mod_code = [a for a in mod_all if a < 0x03000000]
mod_data = {}
for m in re.finditer(r"(\w+)\s*=\s*0x([0-9A-Fa-f]{8})\b", hdr):
    v = int(m.group(2), 16)
    if 0x03000000 <= v < 0x20000000:
        mod_data.setdefault(v, m.group(1))
for m in re.finditer(r'\{\s*"(\w+)"\s*,\s*0x([0-9A-Fa-f]{8})', hdr):
    v = int(m.group(2), 16)
    if 0x03000000 <= v < 0x20000000:
        mod_data.setdefault(v, "table:" + m.group(1))
for m in re.finditer(r"\{\s*0x[0-9A-Fa-f]{8}\s*,\s*\d+\s*,\s*\d+\s*,\s*0x([0-9A-Fa-f]{8})\s*,\s*(?:true|false)", hdr):
    v = int(m.group(1), 16)
    if 0x03000000 <= v < 0x20000000:
        mod_data.setdefault(v, "ref-target")
mod_data_pts = sorted(mod_data)

# ------------------------------------------------------------------ .pdata of the image
funcs = []
if os.path.exists(image):
    img = open(image, "rb").read()
    pe = struct.unpack_from("<I", img, 0x3C)[0]
    exc_rva, exc_size = struct.unpack_from("<II", img, pe + 24 + 112 + 3 * 8)
    funcs = sorted({struct.unpack_from("<II", img, exc_rva + i)[:2] for i in range(0, exc_size, 12)})
starts = [f[0] for f in funcs]


def extent(a):
    i = bisect.bisect_right(starts, a) - 1
    return funcs[i] if i >= 0 and funcs[i][0] <= a < funcs[i][1] else None


# ------------------------------------------------------------------ 0: assumptions
def section0():
    print("== 0  assumptions")
    for label, root in (("old", OLD), ("new", NEW)):
        main = read(os.path.join(root, "src", "client", "main.cpp"))
        cs = re.search(r"(?i)supported_client_checksum\s*=\s*(0x[0-9A-Fa-f]+)", main)
        stub = re.search(r"set_process_dpi_aware_stub\(\)\s*\{(.*?)\}", main, re.S)
        iat = 'get_iat_entry("user32.dll", "SetProcessDPIAware")' in main
        body = " ".join(stub.group(1).split()) if stub else "MISSING"
        plug = os.path.join(root, "src", "client", "component", "plugins.cpp")
        loader = read(plug) if os.path.exists(plug) else ""
        game_plugins = bool(re.search(r'path\("boiii"\)\s*/\s*"plugins"', loader)) or "boiii/plugins" in loader
        print("  %s: exe checksum %s | DPI stub: %s | game IAT redirected: %s | boiii/plugins loaded: %s, p_name %s"
              % (label, cs.group(1) if cs else "?", body, iat, game_plugins, '"p_name"' in loader))
    print("  the mod needs: checksum 0x6531394, the stub running component_loader::post_unpack()")
    print("  and then SetProcessDPIAware() through boiii.exe's import, plugins from boiii/plugins.")


# ------------------------------------------------------------------ 1: code
PATCH = re.compile(r"(utils::hook::(jump|call|nop|set|copy|retn|move|inject)\b|(\w+)\.create\s*\()(.*?);", re.S)


def patches(root):
    syms = symbols(root)
    out = {}
    for p in files(root, "component", (".cpp",)):
        t = strip_comments(read(p))
        for m in PATCH.finditer(t):
            kind = m.group(2) or "detour"
            body = m.group(4)[:400]
            line = t.count("\n", 0, m.start()) + 1
            a = None
            lit = re.search(ADDR, body)
            if lit:
                a = rva(lit.group(1))
            else:
                u = re.search(r"(\w+)\s*\.\s*(?:get|offset)\s*\(\s*(0x[0-9A-Fa-f]+|\d+)?", body)
                if u and u.group(1) in syms:
                    a = syms[u.group(1)] + (int(u.group(2), 0) if u.group(2) else 0)
                else:
                    n = re.search(r"game::(?:\w+::)*(\w+)", body)
                    if n and n.group(1) in syms:
                        a = syms[n.group(1)]
            if a is not None and 0 <= a < 0x20000000:
                out.setdefault(a, (kind, "%s:%d" % (os.path.relpath(p, root), line)))
    return out


def section1():
    old, new = patches(OLD), patches(NEW)
    added = {a: v for a, v in new.items() if a not in old or old[a][0] != v[0]}
    print("\n== 1  code: %d patch sites old, %d new, %d added or changed kind" % (len(old), len(new), len(added)))
    if not funcs:
        print("  (no image dump at %s: function extents unknown, every site checked over 0x200 bytes only)" % image)
    for a, (kind, where) in sorted(added.items()):
        e = extent(a)
        lo, hi = e if e and kind in ("jump", "detour") else (a - 0x10, a + 0x200)
        hits = [r for r in mod_code if lo <= r < hi]
        if hits:
            note = "  <- JUMP: mod patches in this function are dead" if kind == "jump" and e else ""
            print("  %-6s 0x%08X %-46s mod %s%s%s" % (kind.upper() if kind == "jump" else kind, a, where,
                  " ".join("0x%08X" % r for r in hits[:6]), " +%d" % (len(hits) - 6) if len(hits) > 6 else "", note))


# ------------------------------------------------------------------ 2: data
def section2(window=0x400):
    old, new = data_symbols(OLD), data_symbols(NEW)
    oc, nc = code_text(OLD), code_text(NEW)
    print("\n== 2  data: ezz symbols in new code near data the mod moves or uses (window 0x%X)" % window)
    for a, (name, typ) in sorted(new.items()):
        if a < 0x03000000:
            continue
        i = bisect.bisect_right(mod_data_pts, a) - 1
        if i < 0 or a - mod_data_pts[i] >= window:
            continue
        n_new = len(re.findall(r"\b" + re.escape(name) + r"\b", nc))
        n_old = len(re.findall(r"\b" + re.escape(old[a][0]) + r"\b", oc)) if a in old else 0
        if n_new == 0 or n_new <= n_old:
            continue
        base = mod_data_pts[i]
        print("  %s 0x%08X %-32s uses %d -> %d  %-38s mod 0x%08X %s +0x%X"
              % ("NEW" if n_old == 0 else "MORE", a, name, n_old, n_new, typ, base, mod_data[base], a - base))


# ------------------------------------------------------------------ 3: table writes
WRITE = re.compile(r"\b(\w+)\s*->\s*([\w.\[\]]+)\s*=(?!=)\s*([^;]{1,120});")


def table_writes(root):
    syms = symbols(root)
    out = {}
    for p in files(root, "", (".cpp",)):
        t = strip_comments(read(p))
        for m in WRITE.finditer(t):
            if m.group(1) in syms:
                out.setdefault((m.group(1), m.group(2)), (syms[m.group(1)], os.path.relpath(p, root),
                                                          " ".join(m.group(3).split())[:50]))
    return out


def section3():
    old, new = table_writes(OLD), table_writes(NEW)
    added = {k: v for k, v in new.items() if k not in old}
    tables = {}
    for (sym, field), (a, where, value) in added.items():
        tables.setdefault((sym, a, where), []).append((field, value))
    print("\n== 3  table writes: %d new member writes into game symbols, %d symbols" % (len(added), len(tables)))
    for (sym, a, where), fields in sorted(tables.items(), key=lambda x: x[0][1]):
        fn = sum(1 for f, _ in fields if f.endswith(".function") or "&" in _ or "_Impl" in _ or "Handle" in _)
        print("  0x%08X %-34s %-48s %d fields%s" % (a, sym, where, len(fields),
              ", %d look like function pointers" % fn if fn else ""))
        for f, v in sorted(fields)[:4]:
            print("      %s = %s" % (f, v))
        if len(fields) > 4:
            print("      ... %d more" % (len(fields) - 4))
    print("  For a function table: recover each replaced entry's engine function (the image dump's")
    print("  pointers minus the dump base; LOG 2026-11-21 'base 0x7FF694260000') and check whether")
    print("  the mod patches inside it or the ezz replacement reads an array the mod moves.")


section0()
section1()
section2()
section3()
