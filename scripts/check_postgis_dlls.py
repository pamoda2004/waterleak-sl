"""Find which DLL is missing when PostgreSQL says:
    could not load library ".../postgis-3.dll": The specified module could not be found.

Windows only.   pip install pefile
                python scripts/check_postgis_dlls.py  [path to PostgreSQL, default C:\\Program Files\\PostgreSQL\\17]

It reads the list of DLLs that postgis-3.dll needs (and what those need, and so on) and prints any
that cannot be found in PostgreSQL's bin/lib folders or in Windows' system folders.
"""
import os
import sys
from pathlib import Path

try:
    import pefile
except ImportError:
    sys.exit("Please run first:  pip install pefile")

PG = Path(sys.argv[1] if len(sys.argv) > 1 else r"C:\Program Files\PostgreSQL\17")
WINDIR = Path(os.environ.get("WINDIR", r"C:\Windows"))
SEARCH = [PG / "bin", PG / "lib", WINDIR / "System32", WINDIR]


def find(name):
    for folder in SEARCH:
        p = folder / name
        if p.exists():
            return p
    return None


def imports_of(path):
    try:
        pe = pefile.PE(str(path), fast_load=True)
        pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"],
                                               pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_DELAY_IMPORT"]])
        names = [e.dll.decode() for e in getattr(pe, "DIRECTORY_ENTRY_IMPORT", [])]
        names += [e.dll.decode() for e in getattr(pe, "DIRECTORY_ENTRY_DELAY_IMPORT", [])]
        return names
    except Exception as e:
        print(f"  (could not read {path.name}: {e})")
        return []


def main():
    start = PG / "lib" / "postgis-3.dll"
    if not start.exists():
        sys.exit(f"Not found: {start}")
    seen, missing, todo = set(), {}, [(start, "postgis-3.dll")]
    while todo:
        path, chain = todo.pop()
        for dll in imports_of(path):
            key = dll.lower()
            if key.startswith(("api-ms-", "ext-ms-")) or key == "postgres.exe":
                continue  # provided by Windows itself / by the PostgreSQL server
            if key in seen:
                continue
            seen.add(key)
            found = find(dll)
            if found is None:
                missing[dll] = f"{chain} -> {dll}"
            elif str(found).lower().startswith(str(PG).lower()):
                todo.append((found, f"{chain} -> {dll}"))
    print(f"Checked {len(seen)} DLLs needed by postgis-3.dll\n")
    if not missing:
        print("All DLLs were found. Restart the computer and try CREATE EXTENSION postgis; again.")
    for dll, chain in missing.items():
        print(f"MISSING: {dll}\n   needed by: {chain}\n")
    if any(d.lower().startswith(("msvcp", "vcruntime", "vcomp")) for d in missing):
        print("-> Install 'Microsoft Visual C++ Redistributable x64' and restart.")


if __name__ == "__main__":
    main()
