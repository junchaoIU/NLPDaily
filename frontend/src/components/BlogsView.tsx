import { useCallback, useEffect, useState } from 'react'
import type { BlogPost, BlogsMonthData, BlogsMonthIndex } from '../types'

type Language = 'en' | 'cn'

const COMPANY_META: Record<string, { name: string; color: string }> = {
  openai: { name: 'OpenAI', color: '#10a37f' },
  anthropic: { name: 'Anthropic', color: '#d97757' },
  deepmind: { name: 'Google DeepMind', color: '#4285f4' },
  apple: { name: 'Apple', color: '#6e6e73' },
  nvidia: { name: 'NVIDIA', color: '#76b900' },
  msresearch: { name: 'Microsoft Research', color: '#0078d4' },
  zhipu: { name: '智谱 GLM', color: '#3859ff' },
  hunyuan: { name: '腾讯混元', color: '#00a4ff' },
  qwen: { name: 'Qwen (阿里)', color: '#615ced' },
  kimi: { name: 'Kimi (月之暗面)', color: '#0057ff' },
  minimax: { name: 'MiniMax', color: '#ff6a00' },
  deepseek: { name: 'DeepSeek (深度求索)', color: '#4d6bfe' },
}

/** 前沿动态：顶尖 AI 公司博客，按月聚合展示 */
function BlogsView({ language }: { language: Language }) {
  const [months, setMonths] = useState<string[]>([])
  const [selectedMonth, setSelectedMonth] = useState('')
  const [posts, setPosts] = useState<BlogPost[]>([])
  const [company, setCompany] = useState('all')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  const loadMonth = useCallback(async (month: string) => {
    setLoading(true)
    setError('')
    try {
      const res = await fetch(`${import.meta.env.BASE_URL}data/blogs/posts-${month}.json`)
      if (!res.ok) throw new Error(`无法加载 ${month} 的数据`)
      const data: BlogsMonthData = await res.json()
      setPosts(data.posts)
    } catch (e) {
      setError(e instanceof Error ? e.message : '加载失败')
      setPosts([])
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    fetch(`${import.meta.env.BASE_URL}data/blogs/months.json`)
      .then((res) => {
        if (!res.ok) throw new Error('博客数据尚未生成')
        return res.json()
      })
      .then((d: BlogsMonthIndex) => {
        setMonths(d.months)
        if (d.latest) {
          setSelectedMonth(d.latest)
          loadMonth(d.latest)
        } else {
          setError('暂无博客数据')
          setLoading(false)
        }
      })
      .catch((e) => {
        setError(e.message)
        setLoading(false)
      })
  }, [loadMonth])

  const onMonthChange = (month: string) => {
    setSelectedMonth(month)
    loadMonth(month)
  }

  const companies = Array.from(new Set(posts.map((p) => p.company)))
  const filtered = company === 'all' ? posts : posts.filter((p) => p.company === company)

  // 按发布日期分组（posts 已按日期降序）
  const groups: { date: string; items: BlogPost[] }[] = []
  for (const p of filtered) {
    const last = groups[groups.length - 1]
    if (last && last.date === p.date) last.items.push(p)
    else groups.push({ date: p.date, items: [p] })
  }

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-3">
        {months.length > 0 && (
          <div className="flex items-center gap-2">
            <span className="text-xs text-gray-500 dark:text-parchment-muted">月份:</span>
            <select
              value={selectedMonth}
              onChange={(e) => onMonthChange(e.target.value)}
              className="rounded-lg border border-gray-200 bg-white px-3 py-1.5 text-sm text-gray-900 outline-none transition-colors focus:border-amber-gold/50 dark:border-ink-lighter/50 dark:bg-ink-light dark:text-parchment"
            >
              {months.map((m) => (
                <option key={m} value={m}>{m}</option>
              ))}
            </select>
          </div>
        )}
        <div className="flex flex-wrap items-center gap-2">
          <button
            onClick={() => setCompany('all')}
            className={`rounded-full border px-3 py-1 text-xs transition-colors ${
              company === 'all'
                ? 'border-transparent bg-amber-gold text-ink'
                : 'border-gray-200 text-gray-500 hover:text-gray-900 dark:border-ink-lighter/50 dark:text-parchment-muted dark:hover:text-parchment'
            }`}
          >
            全部
          </button>
          {companies.map((c) => {
            const meta = COMPANY_META[c] || { name: c, color: '#888' }
            const active = company === c
            return (
              <button
                key={c}
                onClick={() => setCompany(active ? 'all' : c)}
                className={`rounded-full border px-3 py-1 text-xs transition-colors ${
                  active
                    ? 'border-transparent text-white'
                    : 'border-gray-200 text-gray-500 hover:text-gray-900 dark:border-ink-lighter/50 dark:text-parchment-muted dark:hover:text-parchment'
                }`}
                style={active ? { backgroundColor: meta.color } : undefined}
              >
                {meta.name}
              </button>
            )
          })}
        </div>
        {!loading && !error && (
          <span className="text-sm text-gray-500 dark:text-parchment-muted">
            本月共 <span className="font-semibold text-gray-900 dark:text-parchment">{filtered.length}</span> 篇
          </span>
        )}
      </div>

      {error && (
        <p className="py-20 text-center text-sm text-gray-400 dark:text-parchment-muted">{error}</p>
      )}
      {!error && loading && (
        <p className="py-20 text-center text-sm text-gray-400 dark:text-parchment-muted">加载中…</p>
      )}
      {!error && !loading && filtered.length === 0 && (
        <p className="py-20 text-center text-sm text-gray-400 dark:text-parchment-muted">
          本月暂无文章（可切换其他月份或公司）
        </p>
      )}
      {!error && !loading && groups.map((g) => (
        <section key={g.date}>
          <h2 className="mb-3 flex items-center gap-2 text-sm font-semibold text-gray-700 dark:text-parchment">
            <span className="h-1.5 w-1.5 rounded-full bg-amber-gold" />
            {g.date}
            <span className="text-xs font-normal text-gray-400 dark:text-parchment-muted">{g.items.length} 篇</span>
          </h2>
          <div className="grid gap-4 sm:grid-cols-2">
            {g.items.map((p) => {
              const meta = COMPANY_META[p.company] || { name: p.company, color: '#888' }
              return (
                <a
                  key={p.url}
                  href={p.url}
                  target="_blank"
                  rel="noreferrer"
                  className="group flex flex-col rounded-xl border border-gray-100 bg-white p-4 transition-colors hover:border-amber-gold/40 dark:border-ink-lighter/30 dark:bg-ink-light dark:hover:border-amber-gold/40"
                >
                  <span
                    className="self-start rounded-full px-2.5 py-0.5 text-[11px] font-medium text-white"
                    style={{ backgroundColor: meta.color }}
                  >
                    {meta.name}
                  </span>
                  <h3 className="mt-2.5 text-sm font-semibold leading-snug text-gray-900 transition-colors group-hover:text-amber-gold dark:text-parchment dark:group-hover:text-amber-gold-light">
                    {language === 'cn' ? p.titleCn || p.title : p.title}
                  </h3>
                  <p className="mt-2 line-clamp-4 text-xs leading-relaxed text-gray-500 dark:text-parchment-muted">
                    {language === 'cn' ? p.summaryCn || p.summary : p.summary}
                  </p>
                </a>
              )
            })}
          </div>
        </section>
      ))}
    </div>
  )
}

export default BlogsView
