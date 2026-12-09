from pathlib import Path

ROOT = Path(__file__).parent
SKIP_DIRS = {"__pycache__", ".pytest_cache", ".venv", "node_modules", "vendor"}
SKIP_FILES = {"_gen_cuts.py", "_expand_loc.py", "_gen_frontend.py", "_count_loc.py"}
EXTS = {".py", ".html", ".js", ".vue", ".css"}

def count_file(p: Path) -> int:
    try:
        return sum(1 for _ in p.open("r", encoding="utf-8", errors="ignore"))
    except OSError:
        return 0

total = 0
by_ext: dict[str, int] = {}
for p in ROOT.rglob("*"):
    if not p.is_file():
        continue
    if p.name in SKIP_FILES:
        continue
    if p.name in ("Dockerfile",) or p.suffix in {".md", ".yml", ".txt", ".ini", ".bin", ".json"}:
        continue
    if any(part in SKIP_DIRS for part in p.parts):
        continue
    if p.suffix not in EXTS:
        continue
    lines = count_file(p)
    total += lines
    by_ext[p.suffix] = by_ext.get(p.suffix, 0) + lines

print("LOC (excl README/Docker/vendor):", total)
for ext, n in sorted(by_ext.items()):
    print(f"  {ext}: {n}")