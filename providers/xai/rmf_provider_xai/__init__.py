"""xAI / Grok 注册机 Provider 包。

协议实现依赖上级目录 ``grok-build-auth``（过渡期）；
业务编排通过 RMF JobContext 注入 captcha / mail / proxy。
"""

from rmf_provider_xai.provider import XaiProvider

__all__ = ["XaiProvider"]
