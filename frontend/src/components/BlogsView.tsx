import { useCallback, useEffect, useState } from 'react'
import type { BlogPost, BlogsData, BlogsIndex } from '../types'

type Language = 'en' | 'cn'

const COMPANY_META: Record<string, { name: string; color: string }> = {
  openai: { name: 'OpenAI', color: '#10a37f' },
  anthropic: { name: 'Anthropic', color: '#d97757' },
  msresearch: { name: 'Microsoft Research', color: '#0078d4' },
}

/** 前沿动态：顶尖 AI 公司博客每日扫描 */
function BlogsView({ language }: { language: Language }) {
  const [dates, setDates] = useState<string[]>([])
  const [selectedDate, setSelectedDate] = useState('')
  const [posts, setPosts] = useState<BlogPost[]>([])
  const [company, setCompany] = useState('all')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  const loadDate = useCallback(async (date: string) => {
    setLoading(true)
    setError('')
    try {
      const res = await fetch(`${import.meta.env.BASE_URL}data/blogs/posts-${date}.json`)
      if (!res.ok) throw new Error(`无法加载 ${date} 的数据`)
      const data: BlogsData = await res.json()
      setPosts(data.posts)
    } catch (e) {
      setError(e instanceof Error ? e.message : '加载失败')
      setPosts([])
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    fetch(`${import.meta.env.BASE_URL}data/blogs/index.json`)
      .then((res) => {
        if (!res.ok) throw new Error('博客数据尚未生成')
        return res.json()
      })
      .then((d: BlogsIndex) => {
        setDates(d.dates)
        if (d.latest) {
          setSelectedDate(d.latest)
          loadDate(d.latest)
        } else {
          setError('暂无博客数据')
          setLoading(false)
        }
      })
      .catch((e) => {
        setError(e.message)
        setLoading(false)
      })
  }, [loadDate])

  const onDateChange = (date: string) => {
    setSelectedDate(date)
    loadDate(date)
  }

  const companies = Array.from(new Set(posts.map((p) => p.company)))
  const filtered = company === 'all' ? posts : posts.filter((p) => p.company === company)

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-3">
        {dates.length > 0 && (
          <div className="flex items-center gap-2">
            <span className="text-xs text-gray-500 dark:text-parchment-muted">发布日期:</span>
            <select
              value={selectedDate}
              onChange={(e) => onDateChange(e.target.value)}
              className="rounded-lg border border-gray-200 bg-white px-3 py-1.5 text-sm text-gray-900 outline-none transition-colors focus:border-amber-gold/50 dark:border-ink-lighter/50 dark:bg-ink-light dark:text-parchment"
            >
              {dates.map((d) => (
                <option key={d} value={d}>{d}</option>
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
      </div>

      {error && (
        <p className="py-20 text-center text-sm text-gray-400 dark:text-parchment-muted">{error}</p>
      )}
      {!error && loading && (
        <p className="py-20 text-center text-sm text-gray-400 dark:text-parchment-muted">加载中…</p>
      )}
      {!error && !loading && filtered.length === 0 && (
        <p className="py-20 text-center text-sm text-gray-400 dark:text-parchment-muted">
          当天无新文章（公司博客并非每日更新，可切换其他日期）
        </p>
      )}
      {!error && !loading && filtered.length > 0 && (
        <>
          <p className="text-sm text-gray-500 dark:text-parchment-muted">
            共 <span className="font-semibold text-gray-900 dark:text-parchment">{filtered.length}</span> 篇
            <span className="ml-2 text-gray-400 dark:text-parchment-muted/60">· {selectedDate}</span>
          </p>
          <div className="grid gap-4 sm:grid-cols-2">
            {filtered.map((p) => {
              const meta = COMPANY_META[p.company] || { name: p.company, color: '#888' }
              return (
                <a
                  key={p.url}
                  href={p.url}
                  target="_blank"
                  rel="noreferrer"
                  className="group flex flex-col rounded-xl border border-gray-100 bg-white p-4 transition-colors hover:border-amber-gold/40 dark:border-ink-lighter/30 dark:bg-ink-light dark:hover:border-amber-gold/40"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span
                      className="rounded-full px-2.5 py-0.5 text-[11px] font-medium text-white"
                      style={{ backgroundColor: meta.color }}
                    >
                      {meta.name}
                    </span>
                    <span className="text-xs text-gray-400 dark:text-parchment-muted">{p.date}</span>
                  </div>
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
        </>
      )}
    </div>
  )
}

export default BlogsView
