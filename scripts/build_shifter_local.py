#!/usr/bin/env python3
"""
Compile AstrenShifter Fabric JAR locally against the user's installed
Minecraft 26.4 + Fabric API + bundled AstrenClient Java runtime.

Usage:
    python3 scripts/build_shifter_local.py [--mc-version 26.4] [--instance test-rest]
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path


def find_javac(obs_root: Path) -> str:
    env_javac = shutil.which("javac")
    if env_javac:
        return env_javac
    javac_name = "javac.exe" if sys.platform.startswith("win") else "javac"
    for base in (obs_root, Path("/usr/lib/jvm"), Path("/Library/Java/JavaVirtualMachines")):
        if base.is_dir():
            found = sorted(base.rglob(f"bin/{javac_name}"), reverse=True)
            if found:
                return str(found[0])
    raise SystemExit(
        "No javac found! Make sure you launched Minecraft once through Astren Client "
        "or install a JDK (e.g. sudo dnf install java-21-openjdk-devel)."
    )


def find_fabric_api_jars(obs_root: Path, instance: str | None) -> list[Path]:
    candidates: list[Path] = []
    inst_dir = obs_root / "instances"
    if instance and (inst_dir / instance / "mods").is_dir():
        candidates.extend(sorted((inst_dir / instance / "mods").glob("fabric-api*.jar")))
    if not candidates and inst_dir.is_dir():
        candidates.extend(sorted(inst_dir.glob("*/mods/fabric-api*.jar")))
    return candidates


def main() -> int:
    parser = argparse.ArgumentParser(description="Compile AstrenShifter Fabric JAR locally.")
    parser.add_argument("--mc-version", default="26.4", help="Target Minecraft version (default: 26.4)")
    parser.add_argument("--instance", default=None, help="Optional AstrenClient instance name to scan for fabric-api")
    args = parser.parse_args()

    repo = Path(__file__).resolve().parent.parent
    if sys.platform.startswith("win"):
        obs_root = Path(os.environ.get("APPDATA", str(Path.home() / "AppData/Roaming"))) / "AstrenClient"
    elif sys.platform == "darwin":
        obs_root = Path.home() / "Library/Application Support/AstrenClient"
    else:
        obs_root = Path.home() / ".local/share/AstrenClient"
    mc_root = obs_root / "minecraft"
    vjar = mc_root / "versions" / args.mc_version / f"{args.mc_version}.jar"
    if not vjar.is_file():
        raise SystemExit(f"Minecraft JAR not found: {vjar}")

    javac = find_javac(obs_root)
    fapi_jars = find_fabric_api_jars(obs_root, args.instance)
    if not fapi_jars:
        raise SystemExit(f"No fabric-api*.jar found under {obs_root / 'instances'}")

    out_jar = repo / "launcher/assets/shifter" / f"astren-shifter-1.0.0+{args.mc_version}-fabric.jar"
    out_jar.parent.mkdir(parents=True, exist_ok=True)

    print(f"Using javac : {javac}")
    print(f"Minecraft   : {vjar}")
    print(f"Fabric API  : {fapi_jars[0]}")

    with tempfile.TemporaryDirectory() as tmp:
        tmp_p = Path(tmp)
        cp_dir = tmp_p / "cp"
        cls_dir = tmp_p / "classes"
        cp_dir.mkdir()
        cls_dir.mkdir()

        jars = [str(vjar)]
        jars.extend(str(p) for p in (mc_root / "libraries").rglob("*.jar"))
        for fapi in fapi_jars[:1]:
            jars.append(str(fapi))
            with zipfile.ZipFile(fapi) as zf:
                for name in zf.namelist():
                    if name.startswith("META-INF/jars/") and name.endswith(".jar"):
                        target = cp_dir / Path(name).name
                        target.write_bytes(zf.read(name))
                        jars.append(str(target))

        is_nextgen = args.mc_version.startswith("26.") or (args.mc_version.split(".")[0].isdigit() and int(args.mc_version.split(".")[0]) >= 26)
        adapter_root = repo / ("astren-shifter/src/main/java" if is_nextgen else "astren-shifter/versions/1.20-1.21/src/main/java")
        print(f"Adapter tree: {adapter_root.relative_to(repo)}")
        sources = [str(p) for p in (repo / "astren-shifter/core/src/main/java").rglob("*.java")]
        sources.extend(
            str(p)
            for p in adapter_root.rglob("*.java")
            if p.name not in {"NeoForgeEntrypoint.java", "ForgeEntrypoint.java"}
        )

        release = "17" if args.mc_version.startswith("1.20") else "21"
        cmd = [javac, "--release", release, "-encoding", "UTF-8", "-cp", os.pathsep.join(jars), "-d", str(cls_dir), *sources]
        res = subprocess.run(cmd, text=True)
        if res.returncode != 0:
            return res.returncode

        res_root = repo / "astren-shifter/src/main/resources"
        with zipfile.ZipFile(out_jar, "w", compression=zipfile.ZIP_DEFLATED) as zout:
            for cls in cls_dir.rglob("*.class"):
                zout.write(cls, cls.relative_to(cls_dir).as_posix())
            for rfile in res_root.rglob("*"):
                if not rfile.is_file():
                    continue
                rel = rfile.relative_to(res_root).as_posix()
                if rel in {"fabric.mod.json", "META-INF/mods.toml", "META-INF/neoforge.mods.toml"}:
                    content = rfile.read_text(encoding="utf-8").replace("${version}", "1.0.0")
                    zout.writestr(rel, content)
                else:
                    zout.write(rfile, rel)

    print(f"SUCCESS: Built {out_jar} ({out_jar.stat().st_size:,} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
