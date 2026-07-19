# 新 Provider 脚手架
1. 复制 providers/_template 为 providers/<id>
2. 修改 id/display_name 与 register() 协议
3. pip install -e providers/<id>
4. 在 rmf_api.app 中 register 或 entry_points 加载
