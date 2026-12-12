"""Build the Windows portable executable from the checkout containing this script."""
import argparse
from pathlib import Path
import subprocess
import sys

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from tokenflow_version import VERSION
from desktop_icon import write_icon


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=root / "dist")
    args = parser.parse_args()
    version = tuple(map(int, VERSION.split("."))) + (0,)
    build = root / "build"
    build.mkdir(exist_ok=True)
    icon = build / "TokenFlow.ico"
    write_icon(icon)
    resource = build / "windows-version.txt"
    resource.write_text(f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={version}, prodvers={version}, mask=63, flags=0,
                    OS=262148, fileType=1, subtype=0, date=(0,0)),
  kids=[StringFileInfo([StringTable('040904B0',[
    StringStruct('FileDescription','TokenFlow'),
    StringStruct('ProductName','TokenFlow'),
    StringStruct('OriginalFilename','TokenFlow.exe'),
    StringStruct('ProductVersion','{VERSION}'),
    StringStruct('FileVersion','{VERSION}')])]),
    VarFileInfo([VarStruct('Translation',[1033,1200])])])""", encoding="utf8")
    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
           "--onefile", "--windowed", "--name", "TokenFlow", "--icon", str(icon), "--version-file", str(resource),
           "--distpath", str(args.output.resolve()), "--collect-all", "rapidocr_onnxruntime",
           "--collect-data", "docx", "--collect-data", "pptx"]
    for package in ("torch", "pandas", "scipy", "pytest", "matplotlib", "tensorflow", "transformers"):
        cmd.extend(["--exclude-module", package])
    subprocess.run([*cmd, "launcher.py"], cwd=root, check=True)


if __name__ == "__main__":
    main()
