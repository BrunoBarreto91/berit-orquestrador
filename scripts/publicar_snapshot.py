#!/usr/bin/env python3
"""Monta snapshot publico limpo a partir da allowlist + scan."""
import pathlib, re, shutil, sys
ALLOW = ["README.md","LICENSE","NOTICE","CHANGELOG.md","workflows",
         "sql","systemd","scripts","tests","docs/CONTRATO-CADENCE.md"]
SECRET = re.compile(r"(ghp_|github_pat_|sk-[A-Za-z0-9]{20,}|"
                    r"AKIA[0-9A-Z]{16}|-----BEGIN .*PRIVATE KEY)")
def main(src, dst):
    src, dst = pathlib.Path(src), pathlib.Path(dst)
    if dst.exists(): shutil.rmtree(dst)
    dst.mkdir(parents=True)
    for rel in ALLOW:
        s = src/rel
        if not s.exists(): continue
        if s.is_dir(): shutil.copytree(s, dst/rel)
        else:
            (dst/rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(s, dst/rel)
    hits = [str(p) for p in dst.rglob("*") if p.is_file()
            and SECRET.search(p.read_text(errors="ignore"))]
    if hits:
        print("SCAN_FALHOU", hits); return 1
    print("SNAPSHOT_OK", dst); return 0
if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1], sys.argv[2]))
