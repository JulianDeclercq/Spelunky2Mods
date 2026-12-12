"""Hot-swap a vanilla texture in the running game with a PNG on disk (via the Overlunky bridge).

    python dev/hot_texture.py CHAR_IRIS_0 "C:/path/to/char_iris.png"   # swap in / reload after edits
    python dev/hot_texture.py CHAR_IRIS_0 --reset                      # back to the loaded pack/vanilla texture
"""
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

BRIDGE = Path(__file__).with_name("bridge.py")


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    tex, arg = "TEXTURE.DATA_TEXTURES_" + sys.argv[1].upper(), sys.argv[2]
    if arg == "--reset":
        lua = f"reset_texture({tex}); return 'reset'"
    else:
        png = Path(arg).resolve()
        if not png.is_file():
            sys.exit(f"not found: {png}")
        # The game caches textures by path and ignores reloads of a path it has seen,
        # so load every swap from a fresh copy with a unique name.
        tmp = Path(tempfile.gettempdir()) / "spel2_hot_texture"
        tmp.mkdir(exist_ok=True)
        for old in tmp.glob(f"{png.stem}-*.png"):
            old.unlink(missing_ok=True)
        copy = tmp / f"{png.stem}-{time.time_ns()}.png"
        shutil.copyfile(png, copy)
        path = copy.as_posix()
        lua = (
            f"local d=get_texture_definition({tex}); d.texture_path=[[{path}]]; "
            f"local id=define_texture(d); reload_texture(d.texture_path); "
            f"return 'swapped=' .. tostring(replace_texture({tex}, id))"
        )
    subprocess.run([sys.executable, str(BRIDGE), "lua", lua], check=False)


if __name__ == "__main__":
    main()
