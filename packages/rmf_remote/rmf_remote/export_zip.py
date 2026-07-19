"""导出账号 ZIP（auth.json 多文件 + sso 列表）。"""

from __future__ import annotations

import io
import json
import zipfile
from typing import Any

from rmf_remote.export_auth import accounts_to_auth_parts


def build_export_zip(
    accounts: list[dict[str, Any]],
    *,
    include_auth: bool = True,
    include_sso: bool = True,
) -> bytes:
    """生成 zip 字节。

    - auth_files/*.json
    - sso_list.txt（email\\tsso 每行）
    - manifest.json
    """
    buf = io.BytesIO()
    parts, skipped = accounts_to_auth_parts(accounts) if include_auth else ([], [])
    sso_lines: list[str] = []
    if include_sso:
        for acc in accounts:
            email = str(acc.get("email") or "").strip().lower()
            secrets = acc.get("secrets") if isinstance(acc.get("secrets"), dict) else {}
            sso = str(secrets.get("sso") or "").strip()
            if email and sso:
                sso_lines.append(f"{email}\t{sso}")

    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        if include_auth:
            for name, data in parts:
                zf.writestr(f"auth_files/{name}", data)
        if include_sso:
            zf.writestr("sso_list.txt", "\n".join(sso_lines) + ("\n" if sso_lines else ""))
        manifest = {
            "accounts": len(accounts),
            "auth_files": len(parts),
            "sso_lines": len(sso_lines),
            "skipped": skipped,
        }
        zf.writestr(
            "manifest.json",
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        )
    return buf.getvalue()
