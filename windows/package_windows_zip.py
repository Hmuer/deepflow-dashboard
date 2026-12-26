"""Create the Windows portable zip with stable ordering and timestamps.

用法：python package_windows_zip.py <APP 目录> <输出 zip>
只写普通文件条目；不引入外部依赖，不改动源文件。
"""

import os
import sys
import zipfile


FIXED_TIME = (2026, 1, 1, 0, 0, 0)


def build_zip(src, out):
    src = os.path.abspath(src)
    out = os.path.abspath(out)
    base = os.path.basename(os.path.normpath(src))
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for root, dirs, files in os.walk(src):
            dirs.sort()
            for name in sorted(files):
                path = os.path.join(root, name)
                arcname = os.path.join(base, os.path.relpath(path, src)).replace(os.sep, "/")
                info = zipfile.ZipInfo(arcname, FIXED_TIME)
                info.create_system = 0  # MS-DOS/Windows 兼容，不携带 Unix 权限位
                info.external_attr = 0x20  # FILE_ATTRIBUTE_ARCHIVE
                info.compress_type = zipfile.ZIP_DEFLATED
                with open(path, "rb") as fh:
                    payload = fh.read()
                archive.writestr(info, payload, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    return out


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print("usage: package_windows_zip.py <app-dir> <output.zip>", file=sys.stderr)
        raise SystemExit(2)
    result = build_zip(sys.argv[1], sys.argv[2])
    print(result)
