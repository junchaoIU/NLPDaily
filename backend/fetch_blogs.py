"""顶尖 AI 公司博客每日扫描：OpenAI / Anthropic / Microsoft Research

数据源（2026-12 服务器实测可达）：
- OpenAI: https://openai.com/news/rss.xml（RSS，含全量历史）
- Anthropic: https://www.anthropic.com/news（HTML 列表，新文章抓详情页补全摘要/日期）
- Microsoft Research: https://www.microsoft.com/en-us/research/feed/（RSS，按 AI 关键词过滤）
- DeepMind / Apple / NVIDIA: 官方 RSS
- 智谱 GLM: https://www.zhipuai.cn/api/articles（Payload CMS API，原生中英双语）
- 腾讯混元: https://api.hunyuan.tencent.com/api/blog/publicList（POST 公开 API）
- Kimi: https://www.kimi.com/en/blog（Next.js RSC 结构化文章对象）
- MiniMax: https://www.minimax.cn/blog（RSC 卡片链接 + 详情页 og/JSON-LD）
注：Qwen 新站 qwen.ai 为 ICE.js 纯客户端渲染，retrieval API 对静态请求恒返回空，
    旧站 qwenlm.github.io 停更于 2025-09，暂只能取历史存档；Meta/Mistral/HuggingFace 网络不可达。

产物：data/blogs/posts-YYYY-MM-DD.json（按发布日）、index.json、seen.json（URL 去重）。
翻译复用 fetch_arxiv.translate_text（GLM，标题+摘要）。
用法：python3 backend/fetch_blogs.py [--days N]   # 默认扫最近 2 天，首次回填用 --days 30
"""
import argparse
import gzip
import io
import json
import os
import random
import re
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html import unescape

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fetch_arxiv import translate_text  # noqa: E402  复用翻译（含节流与 429 退避）

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT_DIR, 'data', 'blogs')

UA = ('Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/126.0 Safari/537.36')

COMPANY_NAMES = {
    'openai': 'OpenAI',
    'anthropic': 'Anthropic',
    'deepmind': 'Google DeepMind',
    'apple': 'Apple',
    'nvidia': 'NVIDIA',
    'msresearch': 'Microsoft Research',
    'zhipu': '智谱 GLM',
    'hunyuan': '腾讯混元',
    'qwen': 'Qwen (阿里)',
    'kimi': 'Kimi (月之暗面)',
    'minimax': 'MiniMax',
    'deepseek': 'DeepSeek (深度求索)',
}

# Anthropic 列表页中的分类链接（非文章）
ANTHROPIC_CATEGORY_SLUGS = {
    'announcements', 'product', 'features', 'partnerships', 'research',
    'events', 'company', 'news', 'policy', 'engineering',
}

# MSR/NVIDIA 博文量大且含非 AI 方向，按宽松关键词过滤
AI_KEYWORDS = re.compile(
    r'\b(ai|llm|llms|language|model|models|learning|agent|agents|neural|nlp|'
    r'speech|vision|multimodal|reasoning|gpt|copilot|transformer|diffusion|'
    r'generative|embedding|reinforcement)\b', re.I)


def http_get(url, max_retries=3):
    """浏览器 UA 的 GET，指数退避重试，返回文本。"""
    last_err = None
    for attempt in range(max_retries):
        try:
            req = urllib.request.Request(url, headers={
                'User-Agent': UA,
                'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
                'Accept-Language': 'en-US,en;q=0.9',
            })
            with urllib.request.urlopen(req, timeout=45) as resp:
                raw = resp.read()
                if raw[:2] == b'\x1f\x8b':  # 部分站点（如 DeepMind）返回 gzip
                    raw = gzip.GzipFile(fileobj=io.BytesIO(raw)).read()
                return raw.decode('utf-8', errors='replace')
        except Exception as e:
            last_err = e
            if attempt < max_retries - 1:
                wait = 10 * (2 ** attempt) + random.uniform(0, 5)
                print(f'  请求失败，{wait:.0f}s 后重试 ({attempt + 1}/{max_retries}): {e}', flush=True)
                time.sleep(wait)
    raise last_err


def http_post(url, payload, max_retries=3):
    """POST JSON，浏览器 UA，指数退避重试，返回文本（混元公开 API 用）。"""
    last_err = None
    body = json.dumps(payload).encode('utf-8')
    for attempt in range(max_retries):
        try:
            req = urllib.request.Request(url, data=body, method='POST', headers={
                'User-Agent': UA,
                'Content-Type': 'application/json',
                'Accept': 'application/json',
                'Accept-Language': 'en-US,en;q=0.9',
            })
            with urllib.request.urlopen(req, timeout=45) as resp:
                raw = resp.read()
                if raw[:2] == b'\x1f\x8b':
                    raw = gzip.GzipFile(fileobj=io.BytesIO(raw)).read()
                return raw.decode('utf-8', errors='replace')
        except Exception as e:
            last_err = e
            if attempt < max_retries - 1:
                wait = 10 * (2 ** attempt) + random.uniform(0, 5)
                print(f'  请求失败，{wait:.0f}s 后重试 ({attempt + 1}/{max_retries}): {e}', flush=True)
                time.sleep(wait)
    raise last_err


def rsc_concat(html):
    """拼接 Next.js RSC payload（self.__next_f.push 片段），Kimi/MiniMax 用。"""
    chunks = re.findall(r'self\.__next_f\.push\(\[1,"((?:[^"\\]|\\.)*)"\]\)', html)
    out = []
    for c in chunks:
        try:
            out.append(json.loads('"' + c + '"'))
        except Exception:
            pass
    return ''.join(out)


def lexical_text(node):
    """从 Lexical 富文本树（智谱 content_zh/content_en）递归提取纯文本。"""
    parts = []

    def walk(n):
        if isinstance(n, dict):
            if isinstance(n.get('text'), str):
                parts.append(n['text'])
            for v in n.values():
                walk(v)
        elif isinstance(n, list):
            for v in n:
                walk(v)
    walk(node)
    return re.sub(r'\s+', ' ', ' '.join(parts)).strip()


def hunyuan_summary(content, limit=300):
    """混元正文是自定义 markdown（@@@组件块 + :::容器 + TOML 配置 + 表格），
    逐行过滤噪声（无需状态机，避免未闭合块吞掉正文），保留散文段落。"""
    if not content:
        return ''
    prose = []
    for ln in content.split('\n'):
        s = ln.strip()
        if not s:
            continue
        if s.startswith(('@@@', ':::', '[[', '|', '```', '![')):
            continue
        if re.match(r'^\[[a-zA-Z_]+\]$', s):  # [style] 等单括号指令行
            continue
        if re.match(r'^[a-zA-Z_][\w-]*\s*=', s):  # TOML 配置行
            continue
        s = re.sub(r'^\[style\]\s*', '', s)  # 行首 [style] 前缀
        s = re.sub(r'^#{1,6}\s*', '', s)
        s = re.sub(r'!\[[^\]]*\]\([^)]*\)', '', s)
        s = re.sub(r'\[([^\]]*)\]\([^)]*\)', r'\1', s)
        s = re.sub(r'[*`>~]', '', s).strip()
        if s:
            prose.append(s)
    return re.sub(r'\s+', ' ', ' '.join(prose)).strip()[:limit]


def minimax_summary(html, limit=300):
    """MiniMax 详情页无 og:description 时，从 RSC 长文本 children 取正文首段
    （排除标题/导航类文本）。"""
    rsc = rsc_concat(html)
    for t in re.findall(r'"children":"([^"]{60,})"', rsc):
        t = unescape(t.replace('\\n', ' ').replace('\\"', '"'))
        if 'MiniMax Research' in t or '| MiniMax' in t:
            continue
        return t[:limit]
    return ''


def strip_html(text):
    return re.sub(r'\s+', ' ', unescape(re.sub(r'<[^>]+>', ' ', text or ''))).strip()


def parse_rss(xml_text, company, since_date, url_filter=None, keyword_filter=None):
    """解析 RSS item 为文章列表，按发布日期过滤。"""
    posts = []
    root = ET.fromstring(xml_text)
    for it in root.findall('.//item'):
        link = (it.findtext('link') or '').strip()
        title = strip_html(it.findtext('title') or '')
        if not link or not title:
            continue
        if url_filter and not url_filter(link):
            continue
        try:
            pub = parsedate_to_datetime(it.findtext('pubDate') or '').astimezone(timezone.utc).date()
        except Exception:
            continue
        if pub < since_date:
            continue
        summary = strip_html(it.findtext('description') or '')
        if keyword_filter and not keyword_filter.search(title + ' ' + summary):
            continue
        posts.append({
            'company': company, 'url': link, 'title': title,
            'summary': summary[:600], 'date': pub.isoformat(),
        })
    return posts


def fetch_openai(since_date):
    xml_text = http_get('https://openai.com/news/rss.xml')
    return parse_rss(
        xml_text, 'openai', since_date,
        # 客户故事属商业内容，非研究成果
        url_filter=lambda u: '/business/customer-stories/' not in u)


def fetch_msresearch(since_date):
    xml_text = http_get('https://www.microsoft.com/en-us/research/feed/')
    return parse_rss(xml_text, 'msresearch', since_date,
                     keyword_filter=AI_KEYWORDS)


def fetch_deepmind(since_date):
    xml_text = http_get('https://deepmind.google/blog/rss.xml')
    return parse_rss(xml_text, 'deepmind', since_date)


def fetch_apple(since_date):
    xml_text = http_get('https://machinelearning.apple.com/rss.xml')
    return parse_rss(xml_text, 'apple', since_date)


def fetch_nvidia(since_date):
    xml_text = http_get('https://blogs.nvidia.com/feed/')
    return parse_rss(xml_text, 'nvidia', since_date,
                     keyword_filter=AI_KEYWORDS)


def fetch_anthropic(since_date, seen_urls):
    """Anthropic 无 RSS，列表页卡片结构不稳定（部分卡片只有分类链接）。
    改为：提取页面全部 /news/<slug> 文章链接（含绝对 URL），排除分类页，
    对未收录的新 slug 抓详情页，用 og:title/og:description/article:published_time
    获取可靠的标题、摘要与发布日期。"""
    html = http_get('https://www.anthropic.com/news')
    slugs = re.findall(
        r'href="(?:https://www\.anthropic\.com)?/news/([a-z0-9][a-z0-9-]*)"', html)
    uniq = list(dict.fromkeys(s for s in slugs if s not in ANTHROPIC_CATEGORY_SLUGS))
    posts = []
    for slug in uniq:
        url = 'https://www.anthropic.com/news/' + slug
        if url in seen_urls:
            continue
        try:
            detail = http_get(url)
        except Exception as e:
            print(f'  Anthropic 详情页获取失败: {url} {e}', flush=True)
            continue
        og_title = re.search(r'<meta property="og:title" content="([^"]*)"', detail)
        og_desc = re.search(r'<meta property="og:description" content="([^"]*)"', detail)
        pub_m = re.search(r'<meta property="article:published_time" content="([^"]*)"', detail)
        title = unescape(og_title.group(1)) if og_title else ''
        summary = unescape(og_desc.group(1)) if og_desc else ''
        try:
            pub = datetime.fromisoformat(pub_m.group(1).replace('Z', '+00:00')).date() if pub_m else None
        except Exception:
            pub = None
        if not title or not pub or pub < since_date:
            continue
        posts.append({
            'company': 'anthropic', 'url': url, 'title': title,
            'summary': summary[:600], 'date': pub.isoformat(),
        })
    return posts


def parse_detail_meta(html):
    """从详情页提取标题/摘要/发布日期，兼容 og 标签、JSON-LD、<time>、正文日期。"""
    def meta(prop):
        m = re.search(r'<meta (?:property|name)="' + prop + r'" content="([^"]*)"', html)
        return unescape(m.group(1)) if m else ''
    title = meta('og:title')
    if not title:
        m = re.search(r'<title>([^<]*)</title>', html)
        title = unescape(m.group(1)).split('|')[0].split('\\')[0].strip() if m else ''
    summary = meta('og:description') or meta('description')
    pub = None
    for pat in [r'<meta property="article:published_time" content="([^"]*)"',
                r'"datePublished"\s*:\s*"([^"]*)"',
                r'<time[^>]*datetime="([^"]*)"']:
        m = re.search(pat, html)
        if m:
            try:
                pub = datetime.fromisoformat(m.group(1).replace('Z', '+00:00')).date()
                break
            except Exception:
                pass
    if not pub:  # 正文第一个 YYYY-MM-DD 兜底（如 Kimi）
        m = re.search(r'(\d{4}-\d{2}-\d{2})', html)
        if m:
            try:
                pub = datetime.strptime(m.group(1), '%Y-%m-%d').date()
            except Exception:
                pass
    return title, summary, pub


def fetch_qwen(since_date, seen_urls):
    """Qwen 旧站 Hugo sitemap（新站 qwen.ai 纯客户端渲染，静态抓不到实时）。
    用 sitemap lastmod 预过滤日期，避免对过期文章逐个请求详情页。"""
    sm = http_get('https://qwenlm.github.io/en/sitemap.xml')
    posts = []
    for block in re.findall(r'<url>(.*?)</url>', sm, re.S):
        loc = re.search(r'<loc>([^<]+)</loc>', block)
        if not loc or '/blog/' not in loc.group(1):
            continue
        url = loc.group(1).strip()
        if url in seen_urls:
            continue
        lm = re.search(r'<lastmod>([^<]*)</lastmod>', block)
        if lm:
            try:
                if datetime.fromisoformat(lm.group(1).replace('Z', '+00:00')).date() < since_date:
                    continue
            except Exception:
                pass
        try:
            title, summary, pub = parse_detail_meta(http_get(url))
        except Exception as e:
            print(f'  Qwen 详情页失败: {url} {e}', flush=True)
            continue
        if not title or not pub or pub < since_date:
            continue
        posts.append({'company': 'qwen', 'url': url, 'title': title,
                      'summary': summary[:600], 'date': pub.isoformat()})
    return posts


def fetch_zhipu(since_date, seen_urls):
    """智谱 GLM：Payload CMS API /api/articles，原生中英双语标题，
    createAt 为发布日，content_zh/en（Lexical）提取摘要，externalUrl 为文章链接。"""
    data = json.loads(http_get(
        'https://www.zhipuai.cn/api/articles?limit=50&depth=0&sort=-createdAt'))
    posts = []
    for d in data.get('docs', []):
        title_zh = (d.get('title_zh') or '').strip()
        title_en = (d.get('title_en') or '').strip()
        if not title_zh and not title_en:
            continue
        try:
            pub = datetime.fromisoformat(
                (d.get('createAt') or d.get('createdAt') or '').replace('Z', '+00:00')).date()
        except Exception:
            continue
        if pub < since_date:
            continue
        url = d.get('externalUrl_zh') or d.get('externalUrl_en') or 'https://www.zhipuai.cn/news'
        if url in seen_urls:
            continue
        sum_zh = lexical_text(d.get('content_zh'))[:300]
        sum_en = lexical_text(d.get('content_en'))[:300]
        posts.append({
            'company': 'zhipu', 'url': url,
            'title': title_en or title_zh, 'titleCn': title_zh or title_en,
            'summary': sum_en or sum_zh, 'summaryCn': sum_zh or sum_en,
            'date': pub.isoformat(),
        })
    return posts


def fetch_hunyuan(since_date, seen_urls):
    """腾讯混元：api.hunyuan.tencent.com 公开博客 API（POST publicList），
    title/content/displayPublishTime(unix)/customUrl，文章页 /research/<customUrl>。"""
    data = json.loads(http_post(
        'https://api.hunyuan.tencent.com/api/blog/publicList',
        {'page': 1, 'pageSize': 30}))
    posts = []
    for it in data.get('data', {}).get('list', []):
        title = (it.get('title') or '').strip()
        if not title:
            continue
        ts = it.get('displayPublishTime') or it.get('publishedAt') or it.get('publicAt')
        try:
            pub = datetime.fromtimestamp(int(ts), timezone.utc).date()
        except Exception:
            continue
        if pub < since_date:
            continue
        slug = it.get('customUrl') or it.get('id')
        url = f'https://hunyuan.tencent.com/research/{slug}'
        if url in seen_urls:
            continue
        summary = hunyuan_summary(it.get('content') or '')
        posts.append({'company': 'hunyuan', 'url': url, 'title': title,
                      'summary': summary[:600], 'date': pub.isoformat()})
    return posts


def fetch_deepseek(since_date, seen_urls):
    """DeepSeek：官网 sitemap 含新闻 URL + lastmod（发布日），详情页中文
    og:title/og:description/article:published_time 齐全。lastmod 预过滤避免抓过期详情。"""
    sm = http_get('https://www.deepseek.com/sitemap.xml')
    posts = []
    for block in re.findall(r'<url>(.*?)</url>', sm, re.S):
        loc = re.search(r'<loc>([^<]+)</loc>', block)
        if not loc:
            continue
        url = loc.group(1).strip()
        if '/en/' in url:  # 只取中文详情页
            continue
        if not re.search(r'/news/([a-z0-9][a-z0-9-]+)/?$', url):  # 排除索引页
            continue
        if url in seen_urls:
            continue
        lm = re.search(r'<lastmod>([^<]*)</lastmod>', block)
        if lm:
            try:
                if datetime.fromisoformat(lm.group(1).replace('Z', '+00:00')).date() < since_date:
                    continue
            except Exception:
                pass
        try:
            title, summary, pub = parse_detail_meta(http_get(url))
        except Exception as e:
            print(f'  DeepSeek 详情页失败: {url} {e}', flush=True)
            continue
        if not title or not pub or pub < since_date:
            continue
        posts.append({'company': 'deepseek', 'url': url,
                      'title': title, 'titleCn': title,
                      'summary': summary[:600], 'summaryCn': summary[:600],
                      'date': pub.isoformat()})
    return posts


def fetch_kimi(since_date, seen_urls):
    """Kimi：kimi.com/en/blog 的 Next.js RSC 含结构化文章对象
    {id,title,href,date}，直接取标题与日期，详情页补摘要。"""
    rsc = rsc_concat(http_get('https://www.kimi.com/en/blog'))
    objs = re.findall(
        r'\{"id":"[^"]*","title":"([^"]*)"[^{}]*?"href":"(/en/blog/[^"]*)"[^{}]*?"date":"(\d{4}-\d{2}-\d{2})"\}',
        rsc)
    posts = []
    for title, href, date_str in objs:
        url = 'https://www.kimi.com' + href
        if url in seen_urls:
            continue
        try:
            pub = datetime.strptime(date_str, '%Y-%m-%d').date()
        except Exception:
            continue
        if pub < since_date:
            continue
        title = unescape(title)
        summary = ''
        try:
            _, summary, _ = parse_detail_meta(http_get(url))
        except Exception:
            pass
        posts.append({'company': 'kimi', 'url': url, 'title': title,
                      'summary': (summary or '')[:600], 'date': pub.isoformat()})
    return posts


def fetch_minimax(since_date, seen_urls):
    """MiniMax：/blog 页 RSC 含文章卡片链接（/blog/ 与 /news/），
    详情页 og:title（中文）+ JSON-LD datePublished。中文原生，无需翻译。"""
    rsc = rsc_concat(http_get('https://www.minimax.cn/blog'))
    hrefs = sorted(set(re.findall(r'"href":"(/(?:blog|news)/[a-z0-9][a-z0-9-]*)"', rsc)))
    posts = []
    for href in hrefs:
        url = 'https://www.minimax.cn' + href
        if url in seen_urls:
            continue
        try:
            detail = http_get(url)
            title, summary, pub = parse_detail_meta(detail)
        except Exception as e:
            print(f'  MiniMax 详情页失败: {url} {e}', flush=True)
            continue
        if not title or not pub or pub < since_date:
            continue
        if not summary:  # 详情页无 og:description 时从 RSC 正文取首段
            summary = minimax_summary(detail)
        title = re.sub(r'\s*[-|]\s*MiniMax.*$', '', title).strip()
        posts.append({'company': 'minimax', 'url': url,
                      'title': title, 'titleCn': title,
                      'summary': summary[:600], 'summaryCn': summary[:600],
                      'date': pub.isoformat()})
    return posts


def load_seen():
    path = os.path.join(DATA_DIR, 'seen.json')
    if os.path.exists(path):
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    return {}


def save_seen(seen):
    with open(os.path.join(DATA_DIR, 'seen.json'), 'w', encoding='utf-8') as f:
        json.dump(seen, f, ensure_ascii=False, indent=1)


def save_posts(posts):
    """按发布日分组合并写入（同 URL 去重，保留已有翻译）。"""
    by_date = {}
    for p in posts:
        by_date.setdefault(p['date'], []).append(p)
    for date_str, new_posts in sorted(by_date.items()):
        path = os.path.join(DATA_DIR, f'posts-{date_str}.json')
        existing = []
        if os.path.exists(path):
            with open(path, encoding='utf-8') as f:
                existing = json.load(f).get('posts', [])
        merged = {p['url']: p for p in existing}
        for p in new_posts:
            merged[p['url']] = p
        data = {
            'date': date_str,
            'posts': sorted(merged.values(), key=lambda x: x['company']),
            'updatedAt': datetime.now(timezone.utc).isoformat(),
        }
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        print(f'  {date_str}: {len(new_posts)} 篇新文章（当日共 {len(merged)} 篇）', flush=True)


def update_index():
    """latest 取最新有文章的日期（空数据日不占位）。"""
    import glob
    dates = []
    for path in sorted(glob.glob(os.path.join(DATA_DIR, 'posts-2*.json')), reverse=True):
        date_str = os.path.basename(path)[len('posts-'):-len('.json')]
        if len(date_str) != 10:  # 跳过月聚合文件 posts-YYYY-MM.json
            continue
        try:
            with open(path, encoding='utf-8') as f:
                if json.load(f).get('posts'):
                    dates.append(date_str)
        except Exception:
            continue
    index = {
        'dates': dates,
        'latest': dates[0] if dates else '',
        'updatedAt': datetime.now(timezone.utc).isoformat(),
    }
    with open(os.path.join(DATA_DIR, 'index.json'), 'w', encoding='utf-8') as f:
        json.dump(index, f, ensure_ascii=False, indent=2)
    print(f'博客索引已更新，最新有效数据: {index["latest"] or "无"}', flush=True)


def aggregate_months():
    """按月聚合文章（公司博客发文稀疏，逐日查看太碎）：
    扫描全部 posts-YYYY-MM-DD.json 合并为 posts-YYYY-MM.json，并生成 months.json 索引。"""
    import glob
    by_month = {}
    for path in glob.glob(os.path.join(DATA_DIR, 'posts-2*.json')):
        base = os.path.basename(path)[len('posts-'):-len('.json')]
        if len(base) != 10:  # 跳过已生成的月文件 posts-YYYY-MM.json
            continue
        try:
            with open(path, encoding='utf-8') as f:
                posts = json.load(f).get('posts', [])
        except Exception:
            continue
        month = base[:7]
        bucket = by_month.setdefault(month, {})
        for p in posts:
            bucket[p['url']] = p
    months = sorted(by_month, reverse=True)
    for month in months:
        posts = sorted(by_month[month].values(),
                       key=lambda x: (x['date'], x['company']), reverse=True)
        data = {'month': month, 'posts': posts,
                'updatedAt': datetime.now(timezone.utc).isoformat()}
        with open(os.path.join(DATA_DIR, f'posts-{month}.json'), 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    index = {'months': months, 'latest': months[0] if months else '',
             'updatedAt': datetime.now(timezone.utc).isoformat()}
    with open(os.path.join(DATA_DIR, 'months.json'), 'w', encoding='utf-8') as f:
        json.dump(index, f, ensure_ascii=False, indent=2)
    print(f'月度聚合已更新：{len(months)} 个月，最新 {index["latest"] or "无"}', flush=True)


def main():
    ap = argparse.ArgumentParser(description='公司博客每日扫描')
    ap.add_argument('--days', type=int, default=2, help='扫描最近 N 天发布的文章（首次回填用 30）')
    args = ap.parse_args()

    os.makedirs(DATA_DIR, exist_ok=True)
    since = (datetime.now(timezone.utc) - timedelta(days=args.days)).date()
    seen = load_seen()
    print(f'扫描 {since} 之后发布的博客文章（已收录 {len(seen)} 篇）', flush=True)

    sources = [
        ('openai', lambda: fetch_openai(since)),
        ('anthropic', lambda: fetch_anthropic(since, seen)),
        ('deepmind', lambda: fetch_deepmind(since)),
        ('apple', lambda: fetch_apple(since)),
        ('nvidia', lambda: fetch_nvidia(since)),
        ('msresearch', lambda: fetch_msresearch(since)),
        ('zhipu', lambda: fetch_zhipu(since, seen)),
        ('hunyuan', lambda: fetch_hunyuan(since, seen)),
        ('kimi', lambda: fetch_kimi(since, seen)),
        ('minimax', lambda: fetch_minimax(since, seen)),
        ('deepseek', lambda: fetch_deepseek(since, seen)),
        ('qwen', lambda: fetch_qwen(since, seen)),
    ]
    new_posts, failures = [], 0
    for name, fetcher in sources:
        try:
            posts = fetcher()
            fresh = [p for p in posts if p['url'] not in seen]
            print(f'{COMPANY_NAMES[name]}: 窗口内 {len(posts)} 篇，新增 {len(fresh)} 篇', flush=True)
            for p in fresh:
                try:
                    # 中文原生源（智谱/MiniMax）已带 titleCn/summaryCn，跳过翻译
                    if not p.get('titleCn'):
                        p['titleCn'] = translate_text(p['title'])
                    if not p.get('summaryCn'):
                        p['summaryCn'] = translate_text(p['summary'])
                except Exception as e:
                    print(f'  翻译失败（保留原文）: {p["title"][:50]} {e}', flush=True)
                seen[p['url']] = p['date']
                new_posts.append(p)
        except Exception as e:
            failures += 1
            print(f'WARNING: {COMPANY_NAMES[name]} 扫描失败: {e}', flush=True)

    if new_posts:
        save_posts(new_posts)
    save_seen(seen)
    update_index()
    aggregate_months()
    print(f'完成：新增 {len(new_posts)} 篇，失败源 {failures}/{len(sources)}', flush=True)
    if failures == len(sources):
        sys.exit(1)


if __name__ == '__main__':
    main()
