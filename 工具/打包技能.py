"""把仓库里的技能打包成 misty-photo.skill。在 PyCharm 里直接运行。"""
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "misty-photo.skill"
PARTS = ["SKILL.md", "THIRD_PARTY_LICENSES.txt", "scripts", "assets", "references"]

files = []
for p in PARTS:
    f = ROOT / p
    files += [f] if f.is_file() else sorted(x for x in f.rglob("*") if x.is_file() and "__pycache__" not in x.parts
                                            and not x.name.startswith(".") and x.suffix != ".pyc")
with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
    for f in files:
        z.write(f, "misty-photo/" + f.relative_to(ROOT).as_posix())
print(f"完成：{OUT}（{OUT.stat().st_size / 1e6:.1f} MB，{len(files)} 个文件）")
