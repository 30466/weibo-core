// Compare only discovery. Never write account snapshots or raw responses.
import { setTimeout as wait } from 'node:timers/promises'
import { fetchAllPosts, getAccount } from '../dist/api/posts.js'
import { SAFE_ACCOUNT_POST_THRESHOLD, WeiboApiClient } from '../dist/api/client.js'

const [uid, order = 'api', cap = '400'] = process.argv.slice(2)
const maxPages = Number(cap)
if (!/^\d+$/.test(uid ?? '') || !['api', 'browser', 'api-only', 'browser-only'].includes(order) ||
    !Number.isSafeInteger(maxPages) || maxPages < 1) {
  throw new Error('用法: node scripts/compare-profile-browser.mjs <UID> [api|browser|api-only|browser-only] [每路最大页数]')
}

async function run(mode, large) {
  const client = new WeiboApiClient({
    onRetry: ({ status, delayMs, nextAttempt, maxAttempts }) =>
      console.error('API', status, '等待', delayMs / 1000, '秒后重试', nextAttempt, '/', maxAttempts),
  })
  const profileFeedClient = client.createSibling()
  if (large) profileFeedClient.enableSafeMode()
  const start = performance.now()
  const elapsed = () => ((performance.now() - start) / 1000).toFixed(2)
  const result = await fetchAllPosts(uid, {
    browser: mode === 'browser', profileFeedClient, enrichDetails: false, maxPages,
    onPage(page, count, total, source) {
      console.log(mode, source, page, elapsed(), count)
    },
  }, client)
  console.log(mode, result.stoppedReason, elapsed(), '秒', result.posts.length, '条')
  if (result.stoppedReason === 'pagination-stalled') throw new Error('分页停滞')
  return new Set(result.posts.map(post => post.id))
}

try {
  const large = order !== 'browser-only' && (await getAccount(uid, new WeiboApiClient())).statusesCount > SAFE_ACCOUNT_POST_THRESHOLD
  const first = order.split('-')[0]
  const a = await run(first, large)
  if (!order.endsWith('-only')) {
    const second = first === 'api' ? 'browser' : 'api'
    await wait(30_000)
    const b = await run(second, large)
    const common = [...a].filter(id => b.has(id)).length
    console.log('共有', common, first, '独有', a.size - common, second, '独有', b.size - common)
  }
} catch (error) {
  console.error('实验停止', error.message)
  process.exitCode = 1
}
