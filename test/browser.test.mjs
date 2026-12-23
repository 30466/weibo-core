import test from 'node:test'
import assert from 'node:assert/strict'
import { fetchAllPosts } from '../dist/api/posts.js'

function post(id, uid = 42) {
  return { id, user: { id: uid }, text: '测试', bid: String(id) }
}

test('browser walks both lists sequentially and shares author filtering and union', async () => {
  const calls = []
  const result = await fetchAllPosts('42', {
    browser: true,
    profileFeedDeepThreshold: 1,
    async readPage(source, page) {
      calls.push([source, page])
      if (page > 1) return { list: [] }
      return { list: source === 'profile-search'
        ? [post(1), post(2), post(3, 13)]
        : [post(2), post(4)] }
    },
  }, { get: () => assert.fail('unexpected HTTP listing') })
  assert.equal(result.exhausted, true)
  assert.equal(result.filteredOutCount, 1)
  assert.deepEqual(calls, [
    ['profile-search', 1], ['profile-search', 2],
    ['profile-feed', 1], ['profile-feed', 2],
  ])
  assert.deepEqual(result.posts.map(p => p.id).sort(), ['1', '2', '4'])
  assert.deepEqual(result.posts.find(p => p.id === '2').listingSources, ['profile-search', 'profile-feed'])
})

test('browser failure interrupts the union instead of returning a partial success', async () => {
  await assert.rejects(fetchAllPosts('42', {
    browser: true,
    async readPage(source) {
      if (source === 'profile-feed') throw new Error('HTTP 414')
      return { list: [] }
    },
  }), /HTTP 414/)
})

test('browser limits are applied separately before union and prevent extra scrolling', async () => {
  let reads = 0
  const result = await fetchAllPosts('42', {
    browser: true, maxPages: 1,
    async readPage() { return { list: [post(++reads)] } },
  })
  assert.equal(reads, 2)
  assert.equal(result.stoppedReason, 'max-pages')
  assert.equal(result.exhausted, false)
})

test('dual-source benchmarks skip detail requests after merging', async () => {
  let requests = 0
  await fetchAllPosts('42', {
    enrichDetails: false,
    async readPage() {
      return { since_id: '', list: [{ ...post(1), isLongText: true, textLength: 600 }] }
    },
  }, { async get() { requests++ } })
  assert.equal(requests, 0)
})

test('browser lookup, detail and media use the page transport, including sibling clients', async () => {
  const { WeiboApiClient } = await import('../dist/api/client.js')
  const paths = []
  const browserRequests = {
    async request(cookie, path, params, method = 'GET') {
      assert.equal(cookie, 'fixture')
      paths.push([method, path])
      return { status: 200, data: path.startsWith('https:')
        ? '<html>search</html>'
        : { ok: 1, data: { value: 7 } } }
    },
  }
  const client = new WeiboApiClient({
    browserRequests, delayMs: 0, retries: 1,
    session: { getCookie: async () => 'fixture', source: 'none' },
  })
  assert.deepEqual(await client.get('/ajax/profile/info'), { value: 7 })
  assert.deepEqual(await client.createSibling().get('/ajax/statuses/longtext'), { value: 7 })
  assert.equal((await client.getRaw('/ajax/statuses/show')).ok, 1)
  assert.equal((await client.postRaw('/tv/api/component', 'data={}')).ok, 1)
  assert.equal(await client.getHtml('https://s.weibo.com/user'), '<html>search</html>')
  assert.deepEqual(paths, [
    ['GET', '/ajax/profile/info'], ['GET', '/ajax/statuses/longtext'],
    ['GET', '/ajax/statuses/show'], ['POST', '/tv/api/component'], ['GET', 'https://s.weibo.com/user'],
  ])
})

test('default sync uses two slots and stops new accounts on a listing 414', {
  skip: process.platform === 'win32',
}, async t => {
  const { mkdtemp, rm, writeFile } = await import('node:fs/promises')
  const { tmpdir } = await import('node:os')
  const { join } = await import('node:path')
  const { spawnSync } = await import('node:child_process')
  const root = await mkdtemp(join(tmpdir(), 'weibo-browser-'))
  t.after(() => rm(root, { recursive: true, force: true }))
  const worker = join(root, 'fixture.mjs')
  const input = join(root, 'accounts.txt')
  await writeFile(input, '1234567890\n1234567891\n1234567892\n')
  await writeFile(worker, `#!/usr/bin/env node
import { createInterface } from 'node:readline'
let first = true
for await (const line of createInterface({ input: process.stdin })) {
  if (first) { first = false; continue }
  const request = JSON.parse(line)
  if (Array.isArray(request)) {
    console.log(JSON.stringify({ error: 'HTTP 414' }))
    break
  }
  const user = { id: request.params.uid, screen_name: 'fixture', statuses_count: 3000 }
  console.log(JSON.stringify({ id: request.id, status: 200, body: JSON.stringify({ ok: 1, data: { user } }) }))
}
`, { mode: 0o700 })
  const result = spawnSync(process.execPath, ['bin/weibo.js', 'sync', input, '--output', root], {
    encoding: 'utf8', timeout: 10000,
    env: { ...process.env, WEIBO_PYTHON: worker, WEIBO_COOKIE: 'fixture' },
  })
  assert.equal(result.status, 1)
  assert.match(result.stdout, /全部账号共用 2 个活动槽位/)
  assert.equal(result.stdout.match(/\[\d\/3\] \d+ 开始/g)?.length, 2)
  assert.match(result.stderr, /未启动 1 个账号/)
})

test('browser repeats a stalled search once and preserves both passes', async () => {
  let searches = 0
  const result = await fetchAllPosts('42', {
    browser: true,
    async readPage(source, page) {
      if (source === 'profile-feed') return { list: [post(3)], since_id: '' }
      if (page === 1) searches++
      if (searches === 1) return { list: [post(1)] }
      return { list: [post(2), post(3)], since_id: '' }
    },
  })
  assert.equal(searches, 2)
  assert.equal(result.exhausted, true)
  assert.equal(result.pagesFetched, 4)
  assert.equal(result.sourceStats['profile-search'].returnedCount, 3)
  assert.deepEqual(result.posts.map(p => p.id).sort(), ['1', '2', '3'])
})

test('persistent duplicate pages remain flagged and do not loop', async () => {
  let searches = 0
  const result = await fetchAllPosts('42', {
    browser: true,
    async readPage(source) {
      if (source === 'profile-feed') return { list: [] }
      searches++
      return { list: [post(1)] }
    },
  })
  assert.equal(searches, 4)
  assert.equal(result.stoppedReason, 'pagination-stalled')
  assert.equal(result.exhausted, false)
})

test('a large search-only subset triggers one review even after natural exhaustion', async () => {
  let searches = 0
  const result = await fetchAllPosts('42', {
    browser: true,
    async readPage(source) {
      if (source === 'profile-feed') return { list: [] }
      searches++
      return { list: Array.from({ length: 20 }, (_, i) => post(i + searches)), since_id: '' }
    },
  })
  assert.equal(searches, 2)
  assert.equal(result.posts.length, 21)
})

test('music shares use track names from the page, including reposts, without detail requests', async () => {
  const result = await fetchAllPosts('42', {
    browser: true,
    async readPage(source) {
      if (source === 'profile-feed') return { list: [] }
      return { since_id: '', list: [{
        ...post(1), page_info: { object_type: 'audio', page_title: '歌曲 A' },
        retweeted_status: { ...post(2), page_info: {
          object_type: 'audio', page_title: '账号的微博音频', content1: '歌曲 B',
        } },
      }] }
    },
  }, { getRaw: () => assert.fail('unexpected detail request') })
  assert.equal(result.posts[0].audioTitle, '歌曲 A')
  assert.equal(result.posts[0].retweetedStatus.audioTitle, '歌曲 B')
  assert.equal(result.audioTitleFailures, 0)
})

test('review error preserves the original union and reports the unresolved stall', async () => {
  let searches = 0
  const messages = []
  const result = await fetchAllPosts('42', {
    browser: true,
    onSearchReview: message => messages.push(message),
    async readPage(source, page) {
      if (source === 'profile-feed') return { list: [post(2)], since_id: '' }
      if (page === 1 && ++searches === 2) throw new Error('HTTP 414')
      return { list: [post(1)] }
    },
  })
  assert.match(messages.at(-1), /HTTP 414/)
  assert.equal(result.stoppedReason, 'pagination-stalled')
  assert.deepEqual(result.posts.map(p => p.id).sort(), ['1', '2'])
})

test('untitled audio is not a lookup failure, but invalid and failed details are', async () => {
  const audio = { object_type: 'audio', page_title: '示例的微博音频' }
  for (const [detail, expected] of [
    [{ id: 1, page_info: audio }, 0],
    [{ id: 1 }, 0],
    [{ id: 2, page_info: { ...audio, page_title: '其他歌曲' } }, 1],
    [{}, 1],
    [new Error('request failed'), 1],
  ]) {
    const result = await fetchAllPosts('42', {
      browser: true,
      async readPage(source) {
        if (source === 'profile-feed') return { list: [] }
        return { since_id: '', list: [{ ...post(1), page_info: audio }] }
      },
    }, {
      async getRaw() {
        if (detail instanceof Error) throw detail
        return detail
      },
    })
    assert.equal(result.audioTitleFailures, expected)
    assert.equal(result.posts[0].audioTitle, null)
    assert.equal(result.posts[0].text, '测试')
  }
})
