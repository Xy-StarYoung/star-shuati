# -*- coding: utf-8 -*-
"""一键备份 / 恢复（v2.0.4.8）。

备份包就是一个普通 zip：

    manifest.json   格式标记 + 导出时的程序版本、时间、题库数量
    config.json     界面与 AI 配置（默认把 api_key 抹掉，避免备份文件外泄）
    banks/          题库（index.json + 每个题库 json）
    progress/       每个题库的练习进度

导入是**覆盖式**：先校验 manifest，再把现有数据自动打一个
``backups/shufly-backup-before-import-<时间>.zip`` 回滚包，最后解压覆盖。
这样"导错了"还能退回上一份。
"""
from __future__ import annotations

import json
import shutil
import time
import zipfile
from pathlib import Path

BACKUP_FORMAT = "shufly-backup"
BACKUP_VERSION = 1
PREFIX = "shufly-backup"

# 允许写回的文件（白名单，避免恶意 zip 写到目录外）
ALLOW_ROOTS = ("banks/", "progress/")


def _tag() -> str:
    return time.strftime("%Y%m%d_%H%M")


def _safe_rel(name: str) -> bool:
    if name.startswith("/") or ".." in name.replace("\\", "/").split("/"):
        return False
    return name == "config.json" or name.startswith(ALLOW_ROOTS)


def _mask_config(cfg: dict) -> dict:
    """抹掉 AI Key：备份文件可能被复制/上传，不该带密钥。"""
    ai = cfg.get("ai")
    if isinstance(ai, dict) and ai.get("api_key"):
        ai = dict(ai)
        ai["api_key"] = ""
        cfg = dict(cfg)
        cfg["ai"] = ai
    return cfg


def export_backup(root, dest, app_version: str = "", mask_secrets: bool = True) -> Path:
    """把数据目录打成备份包，返回实际写入的路径。"""
    root = Path(root)
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)

    banks_dir = root / "banks"
    bank_files = list(banks_dir.glob("*.json")) if banks_dir.exists() else []

    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as zf:
        cfg_path = root / "config.json"
        if cfg_path.exists():
            try:
                cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
            except Exception:
                cfg = {}
            if mask_secrets:
                cfg = _mask_config(cfg)
            zf.writestr("config.json",
                        json.dumps(cfg, ensure_ascii=False, indent=2))

        for sub in ("banks", "progress"):
            folder = root / sub
            if not folder.exists():
                continue
            for item in sorted(folder.rglob("*")):
                if item.is_file():
                    zf.write(item, f"{sub}/{item.relative_to(folder).as_posix()}")

        manifest = {
            "format": BACKUP_FORMAT,
            "version": BACKUP_VERSION,
            "app_version": str(app_version or ""),
            "exported_at": _tag(),
            "bank_files": len(bank_files),
            "masked_key": bool(mask_secrets),
        }
        zf.writestr("manifest.json",
                    json.dumps(manifest, ensure_ascii=False, indent=2))
    return dest


def read_manifest(zip_path) -> dict:
    """读备份包的 manifest；不是本程序的包就抛 ValueError。"""
    try:
        with zipfile.ZipFile(zip_path) as zf:
            raw = zf.read("manifest.json").decode("utf-8")
    except (KeyError, zipfile.BadZipFile) as exc:
        raise ValueError("这不是本程序的备份包（缺少 manifest.json）") from exc
    info = json.loads(raw)
    if info.get("format") != BACKUP_FORMAT:
        raise ValueError("备份包格式不匹配")
    return info


def import_backup(root, zip_path, backup_dir=None, app_version: str = ""):
    """覆盖式导入；返回 (回滚包路径, manifest)。"""
    root = Path(root)
    zip_path = Path(zip_path)
    info = read_manifest(zip_path)

    rollback = None
    if backup_dir:
        backup_dir = Path(backup_dir)
        backup_dir.mkdir(parents=True, exist_ok=True)
        rollback = backup_dir / f"{PREFIX}-before-import-{_tag()}.zip"
        export_backup(root, rollback, app_version, mask_secrets=False)

    with zipfile.ZipFile(zip_path) as zf:
        for name in zf.namelist():
            if name.endswith("/") or name == "manifest.json":
                continue
            if not _safe_rel(name):
                continue
            target = root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(name) as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst)
    return rollback, info
