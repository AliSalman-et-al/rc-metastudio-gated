"""Apply the downstream PyInstaller entry point to an upstream release tree."""

from pathlib import Path

SPECS = (
    "rc-metastudio.spec",
    "rc-metastudio-macos.spec",
    "rc-metastudio-linux.spec",
)


def apply(root: Path) -> None:
    for name in SPECS:
        path = root / "packaging/pyinstaller" / name
        text = path.read_text(encoding="utf-8")
        entry = '[str(app_source / "__main__.py")],'
        search = "pathex=["
        if text.count(entry) != 1 or text.count(search) != 1:
            raise ValueError(f"Unsupported PyInstaller spec shape in {name}.")
        text = text.replace(entry, '[str(repo_root / "activation" / "entry.py")],')
        text = text.replace(search, "pathex=[str(repo_root), ")
        text = text.replace("pathex=[str(repo_root), \n", "pathex=[\n        str(repo_root),\n")
        path.write_text(text, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    apply(Path.cwd())
