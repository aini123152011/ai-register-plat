"""远端平台对接：CPA、Grok2API 配置、上传、状态同步与导出。"""

from rmf_remote.cpa import normalize_cpa_config, test_cpa, upload_cpa_accounts
from rmf_remote.export_auth import accounts_to_auth_parts, build_auth_json_bytes
from rmf_remote.export_zip import build_export_zip
from rmf_remote.grok2api import (
    normalize_grok2api_config,
    test_grok2api_login,
    upload_grok2api_accounts,
)
from rmf_remote.status_sync import sync_remote_status

__all__ = [
    "accounts_to_auth_parts",
    "build_auth_json_bytes",
    "build_export_zip",
    "normalize_cpa_config",
    "normalize_grok2api_config",
    "sync_remote_status",
    "test_cpa",
    "test_grok2api_login",
    "upload_cpa_accounts",
    "upload_grok2api_accounts",
]
