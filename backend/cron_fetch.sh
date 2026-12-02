#!/bin/bash
cd /opt/NLPDaily

# 文件锁：防止定时任务与手动补抓并发运行（两者共用同一把锁）
exec 200>/var/lock/nlpdaily-fetch.lock
flock -n 200 || { echo "$(date): 已有抓取进程在运行，本次跳过" >> /var/log/nlpdaily-fetch.log; exit 0; }

# 加载环境变量（如果存在 .env 文件）
if [ -f backend/.env ]; then
  set -a
  . backend/.env
  set +a
fi

git config user.name "NLPDaily Bot"
git config user.email "nlpdaily-bot@localhost"

echo "===== $(date) =====" | tee /var/log/nlpdaily-fetch.log

# 先同步远端，避免本地落后导致 push 被拒
git pull --rebase origin main 2>&1 | tee -a /var/log/nlpdaily-fetch.log

# 自愈式抓取：补抓过去 14 天中缺失的数据（已有数据自动跳过）。
# 相比只抓"当天"，即使某天失败，后续运行也会自动补上，保证网站持续更新。
python3 -u backend/fetch_arxiv.py --backfill 2>&1 | tee -a /var/log/nlpdaily-fetch.log
EXIT_CODE=$?

# 数据新鲜度自检：latest（最新有文章的日期）距今超过 5 天则打 WARNING 到日志，
# 方便巡检时发现静默断更。阈值 5 而非 3：arxiv 周五晚不公告（周日晚~周四晚
# 20:00 EDT），周五提交的论文最早周二可见，正常周的周日/周一 latest 也会
# 滞后 3~4 天，阈值 3 会每周误报。
# （2026-09 曾因 arxiv 网关拒绝旧查询语法而静默断更一个月，脚本退出码仍为 0）
python3 - <<'EOF' 2>&1 | tee -a /var/log/nlpdaily-fetch.log
import json
from datetime import datetime, timezone
try:
    # index.json 的 latest 是“最新有文章的日期”（纯日期无时区），
    # fromisoformat 解析后是 naive datetime，必须补 UTC 时区才能与 aware 的 now() 相减
    d = json.load(open('data/index.json'))
    latest = d.get('latest', '')
    if latest:
        diff = (datetime.now(timezone.utc) - datetime.fromisoformat(latest).replace(tzinfo=timezone.utc)).days
        if diff >= 5:
            print(f'WARNING: 数据已 {diff} 天未更新 (latest={latest})，抓取链路可能异常，请检查上方日志！')
        else:
            print(f'新鲜度正常: latest={latest} (滞后 {diff} 天)')
    else:
        print('WARNING: index.json 无有效 latest，所有数据文件均为空！')
except Exception as e:
    print(f'WARNING: 数据新鲜度自检失败: {e}')
EOF

# 前沿动态：扫描 OpenAI/Anthropic/Microsoft Research 博客新文章（翻译标题摘要），
# 产物在 data/blogs/。失败不阻塞主抓取链路。
python3 -u backend/fetch_blogs.py 2>&1 | tee -a /var/log/nlpdaily-fetch.log || echo "WARNING: 博客扫描失败" | tee -a /var/log/nlpdaily-fetch.log

# 趋势雷达 + 每周简报：基于全量本地数据重新计算（秒级），产物在 data/analysis/。
# 分析失败不影响主抓取链路，只打 WARNING。
python3 -u analysis/analyze.py --data-dir data --out-dir data/analysis 2>&1 | tee -a /var/log/nlpdaily-fetch.log || echo "WARNING: 趋势/周报分析失败" | tee -a /var/log/nlpdaily-fetch.log

git add data/
git diff --staged --quiet || git commit -m "Update arxiv articles data for $(date +%Y-%m-%d)"
git push origin main 2>&1 | tee -a /var/log/nlpdaily-fetch.log

echo "EXIT_CODE=$EXIT_CODE" | tee -a /var/log/nlpdaily-fetch.log
exit $EXIT_CODE
