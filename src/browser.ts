import { spawn } from 'node:child_process'
import { createInterface } from 'node:readline'
import { fileURLToPath } from 'node:url'
import type { FeedData } from './api/posts.js'
import type { ProfileListingEndpoint } from './types.js'

interface Reply {
  cookie?: string
  data?: FeedData
  error?: string
}

function openWindow() {
  const script = fileURLToPath(new URL('../scripts/weibo-browser.py', import.meta.url))
  const child = spawn(process.env.WEIBO_PYTHON || 'python3', [script], {
    stdio: ['pipe', 'pipe', 'inherit'],
  })
  const closed = new Promise<void>(resolve => {
    child.once('error', () => resolve())
    child.once('close', () => resolve())
  })
  child.stdin.on('error', () => child.kill())
  const lines = createInterface({ input: child.stdout, crlfDelay: Infinity })[Symbol.asyncIterator]()
  return {
    send(value: unknown) {
      child.stdin.write(JSON.stringify(value) + '\n')
    },
    async read(): Promise<Reply> {
      const line = await lines.next()
      if (line.done) throw new Error('浏览器进程已退出，请检查 WEIBO_PYTHON、Playwright 和 Chromium')
      let reply: Reply
      try {
        reply = JSON.parse(line.value)
      } catch {
        throw new Error('浏览器数据传输不完整')
      }
      if (reply.error) throw new Error(reply.error)
      return reply
    },
    async close() {
      child.stdin.end()
      await closed
    },
  }
}

export async function browserLogin(seconds: number): Promise<string> {
  const window = openWindow()
  try {
    window.send({ login: seconds })
    const { cookie } = await window.read()
    if (!cookie) throw new Error('浏览器未返回登录凭证')
    return cookie
  } finally {
    await window.close()
  }
}

export function browserTimeline(uid: string, cookie: string, onBlocked?: () => void) {
  const window = openWindow()
  window.send({ uid, cookie })
  return {
    async read(source: ProfileListingEndpoint, page: number): Promise<FeedData> {
      const endpoint = source === 'profile-search' ? 'searchProfile' : 'mymblog'
      window.send([endpoint, page])
      try {
        const { data } = await window.read()
        if (!data) throw new Error('浏览器响应缺少列表')
        return data
      } catch (error) {
        const message = (error as Error).message
        if (/HTTP (403|414|418|429|432)\b/.test(message)) onBlocked?.()
        throw new Error(`${endpoint} 第 ${page} 页：${message}`)
      }
    },
    close: window.close,
  }
}

type PageResponse = { status: number; data: any }
type Pending = { resolve: (value: PageResponse) => void; reject: (reason: Error) => void }

function requestWindow(cookie: string) {
  const script = fileURLToPath(new URL('../scripts/browser-requests.py', import.meta.url))
  const child = spawn(process.env.WEIBO_PYTHON || 'python3', [script], {
    stdio: ['pipe', 'pipe', 'inherit'],
  })
  const pending = new Map<number, Pending>()
  let next = 0
  let stopped = false
  const closed = new Promise<void>(resolve => {
    function stop() {
      stopped = true
      for (const job of pending.values()) job.reject(new Error('浏览器详情窗口已关闭'))
      pending.clear()
      resolve()
    }
    child.once('error', stop)
    child.once('close', stop)
  })
  child.stdin.on('error', () => child.kill())
  child.stdin.write(JSON.stringify(cookie) + '\n')
  createInterface({ input: child.stdout, crlfDelay: Infinity }).on('line', line => {
    let reply
    try { reply = JSON.parse(line) } catch { child.kill(); return }
    const job = pending.get(reply.id)
    pending.delete(reply.id)
    if (!job) return
    if (reply.error) return job.reject(new Error(`浏览器请求失败（${reply.error}）`))
    let data = reply.body
    try { data = JSON.parse(reply.body) } catch { /* HTML response */ }
    job.resolve({ status: reply.status, data })
  })
  return {
    async request(path: string, params: Record<string, string | number>, method = 'GET',
                  data?: string, headers?: Record<string, string>): Promise<PageResponse> {
      if (stopped) throw new Error('浏览器详情窗口已关闭')
      return new Promise((resolve, reject) => {
        const id = ++next
        pending.set(id, { resolve, reject })
        child.stdin.write(JSON.stringify({ id, path, params, method, data, headers }) + '\n')
      })
    },
    async close() {
      child.stdin.end()
      await closed
    },
  }
}

export class BrowserRequests {
  private window?: ReturnType<typeof requestWindow>

  request(cookie: string, ...args: Parameters<ReturnType<typeof requestWindow>['request']>) {
    this.window ??= requestWindow(cookie)
    return this.window.request(...args)
  }

  async close() {
    await this.window?.close()
    this.window = undefined
  }
}
