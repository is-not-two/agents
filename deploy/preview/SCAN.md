# 8771 预览附件扫描

仅用于 shilie_full_20261125 / PostgreSQL 5433；不触碰正式站。应用环境必须使用 COMMUNITY_ATTACHMENT_RELEASE=clean。

1. 安装 clamav-daemon、clamav-freshclam、python3-psycopg2。使用 /run/clamav/clamd.ctl 本地 socket，组 clamav，模式 660。小内存机器设置 MaxThreads 2 和 ConcurrentDatabaseReload false。等待签名库更新成功。
2. 建立系统账号 shilie_scan8771（无登录 shell），由 PostgreSQL peer 认证同名角色。先应用正常社区迁移，再以管理员执行 scan8771.sql。不要复用应用账号。
3. 将 deploy/preview/community_scan_batch.py 与 src/rag_tech_retriever/platform/community_scanner.py 分别安装到 /opt/shilie/scan8771/ 和其 rag_tech_retriever/platform/ 子目录，文件由 root 持有，服务只读。两个 unit 安装到 /etc/systemd/system/ 后 daemon-reload。
4. 启用 clamav-daemon、clamav-freshclam 和 shilie-scan8771.timer。每批至多 10 个，结束 10 秒后再运行。用 journalctl -u shilie-scan8771.service 核对实际结果。临时不可用返回 75，保持隔离并等待下一轮，禁止改为 structural 放行。
5. 验收需检查双方真实交付文件的下载内容一致、扫描前未放行、任务重启后恢复。停止定时器只会停止新扫描，不应更改 clean 策略。
