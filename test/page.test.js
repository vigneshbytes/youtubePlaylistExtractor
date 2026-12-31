// Runs the page in a real browser with YouTube's responses faked, so results do not
// depend on the network. BROWSER picks chromium (default), firefox or webkit.
const { test, before, after } = require('node:test');
const assert = require('node:assert/strict');
const http = require('node:http');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const playwright = require('playwright');

const html = readFileSync(join(__dirname, '..', 'index.html'));
const cors = { 'access-control-allow-origin': '*', 'access-control-allow-headers': '*' };
const id = n => `vid${String(n).padStart(8, '0')}`;
const ids = n => Array.from({ length: n }, (_, i) => id(i + 1));
let browser, server, base;

before(async () => {
  server = http.createServer((req, res) => res.setHeader('content-type', 'text/html').end(html));
  await new Promise(resolve => server.listen(0, resolve));
  base = `http://localhost:${server.address().port}/`;
  browser = await playwright[process.env.BROWSER || 'chromium'].launch();
});
after(async () => {
  await browser.close();
  server.close();
});

// player(listId) returns the messages YouTube's player would send; oembed(videoId, tries) and
// api(pageToken, key) return { status, json }. Returning null leaves the request hanging.
async function open(t, { hash = '', player = () => [{ info: { playlist: ids(3) } }], oembed, api } = {}) {
  const context = await browser.newContext();
  t.after(() => context.close());
  const page = await context.newPage();
  page.setDefaultTimeout(8000);
  page.problems = [];
  page.asked = {};
  page.on('pageerror', error => page.problems.push(error.message));
  await context.addInitScript(() => {
    Object.defineProperty(navigator, 'clipboard', { value: { writeText: async text => { window.copied = text; } } });
  });
  const reply = (route, answer) => answer && route.fulfill({ status: answer.status || 200, headers: cors, json: answer.json || {} });
  await context.route('https://www.youtube.com/embed/**', route => {
    const messages = player(new URL(route.request().url()).searchParams.get('list'));
    return route.fulfill({
      contentType: 'text/html',
      body: `<script>let sent; addEventListener('message', async event => {
        if (sent) return; sent = true;
        for (const { wait = 0, ...message } of ${JSON.stringify(messages)}) {
          await new Promise(resolve => setTimeout(resolve, wait));
          event.source.postMessage(JSON.stringify(message), '*');
        }
      });</script>`,
    });
  });
  await context.route('https://www.youtube.com/oembed**', route => {
    const video = new URL(new URL(route.request().url()).searchParams.get('url')).searchParams.get('v');
    page.asked[video] = (page.asked[video] || 0) + 1;
    return reply(route, oembed ? oembed(video, page.asked[video]) : { json: { title: `Title ${video}` } });
  });
  await context.route('https://youtube.googleapis.com/**', route => {
    if (route.request().method() === 'OPTIONS') return reply(route, {});
    return reply(route, api(new URL(route.request().url()).searchParams.get('pageToken'), route.request().headers()['x-goog-api-key']));
  });
  await page.goto(base + hash);
  return page;
}

async function submit(page, link) {
  await page.fill('#playlist', link);
  await page.press('#playlist', 'Enter');
}
const PL = 'https://www.youtube.com/playlist?list=PLtest0000000';
const rows = page => page.$$eval('#list a', links => links.map(link => link.textContent));
const status = page => page.textContent('#status');
const settled = page => page.waitForFunction(() => document.querySelector('#list a') && !document.querySelector('#list a.pending'));

test('lists videos in order and copies the links', async t => {
  const page = await open(t);
  await submit(page, PL);
  await settled(page);
  assert.deepEqual(await rows(page), ids(3).map(v => `Title ${v}`));
  assert.equal(await page.textContent('#count'), '3 videos');
  await page.click('#copy');
  await page.waitForFunction(() => window.copied);
  assert.equal(await page.evaluate(() => window.copied), ids(3).map(v => `https://www.youtube.com/watch?v=${v}`).join('\n'));
  assert.equal(await page.locator('iframe').count(), 0);
  assert.deepEqual(page.problems, []);
});

const PL87 = { player: () => [{ info: { playlist: ids(87) } }] };
const sets = page => page.$$eval('#sets button', buttons => buttons.map(button => button.innerText.replace(/\s+/g, ' ').trim()));
const setsStatus = page => page.textContent('#sets-status');
const urls = (from, to) => ids(to).slice(from - 1).map(v => `https://www.youtube.com/watch?v=${v}`).join('\n');

test('copies in sets of 20 until none are left', async t => {
  const page = await open(t, PL87);
  await submit(page, PL);
  await settled(page);
  assert.deepEqual(await sets(page), ['1–20 Copy next', '21–40 20 links', '41–60 20 links', '61–80 20 links', '81–87 7 links']);
  const steps = [[1, 20, '1 of 5 copied, 67 links to go'], [21, 40, '2 of 5 copied, 47 links to go'], [41, 60, '3 of 5 copied, 27 links to go'], [61, 80, '4 of 5 copied, 7 links to go'], [81, 87, 'All 87 links copied']];
  for (const [from, to, message] of steps) {
    await page.click('#sets .next');
    await page.waitForFunction(text => document.querySelector('#sets-status').textContent === text, message);
    assert.equal(await page.evaluate(() => window.copied), urls(from, to));
    assert.equal(await page.locator('#list li.copied').count(), to);
  }
  assert.equal(await page.locator('#sets .next').count(), 0);
  await page.click('#restart');
  assert.equal((await sets(page))[0], '1–20 Copy next');
  assert.equal(await page.locator('#list li.copied').count(), 0);
  assert.deepEqual(page.problems, []);
});

test('sets can be copied in any order, and the first one left is next', async t => {
  const page = await open(t, PL87);
  await submit(page, PL);
  await settled(page);
  await page.click('#sets button:nth-child(5)');
  await page.click('#sets button:nth-child(1)');
  await page.waitForFunction(() => document.querySelectorAll('#sets .copied').length === 2);
  assert.deepEqual(await sets(page), ['1–20 Copied', '21–40 Copy next', '41–60 20 links', '61–80 20 links', '81–87 Copied']);
  assert.equal(await setsStatus(page), '2 of 5 copied, 60 links to go');
});

test('remembers copied sets per playlist, and offers a set again once it changes', async t => {
  let size = 87;
  const page = await open(t, { player: list => [{ info: { playlist: list.endsWith('B') ? ids(30) : ids(size) } }] });
  await submit(page, PL);
  await settled(page);
  await page.click('#sets button:nth-child(1)');
  await page.click('#sets button:nth-child(5)');
  await page.waitForFunction(() => document.querySelectorAll('#sets .copied').length === 2);
  size = 90;
  await page.reload();
  await settled(page);
  assert.deepEqual(await sets(page), ['1–20 Copied', '21–40 Copy next', '41–60 20 links', '61–80 20 links', '81–90 10 links']);
  await submit(page, `${PL}B`);
  await page.waitForFunction(() => document.querySelector('#count').textContent === '30 videos');
  assert.deepEqual(await sets(page), ['1–20 Copy next', '21–30 10 links']);
});

test('a blocked copy does not mark the set', async t => {
  const page = await open(t, PL87);
  await submit(page, PL);
  await settled(page);
  await page.evaluate(() => { navigator.clipboard.writeText = async () => { throw new Error('denied'); }; });
  await page.click('#sets .next');
  await page.waitForFunction(() => /blocked/.test(document.querySelector('#sets-status').textContent));
  assert.equal(await page.locator('#sets .copied').count(), 0);
  assert.equal((await sets(page))[0], '1–20 Copy next');
});

test('offers sets only when there is more than one', async t => {
  let size = 20;
  const page = await open(t, { player: () => [{ info: { playlist: ids(size) } }] });
  await submit(page, PL);
  await settled(page);
  assert.equal(await page.isVisible('#by-set'), false);
  assert.equal(await page.isEnabled('#copy'), true);
  size = 21;
  await submit(page, PL);
  await page.waitForFunction(() => document.querySelector('#count').textContent === '21 videos');
  assert.deepEqual(await sets(page), ['1–20 Copy next', '21 1 link']);
});

test('accepts every way a playlist gets shared, and rejects the rest', async t => {
  const page = await open(t);
  for (const link of ['PLtest0000000', 'https://youtu.be/abc?list=PLtest0000000', 'https://m.youtube.com/watch?v=abc&list=PLtest0000000&index=4', 'youtube.com/watch?v=abc&amp;list=PLtest0000000', '  look: https://music.youtube.com/playlist?list=PLtest0000000  ']) {
    await submit(page, link);
    await settled(page);
    assert.equal(new URL(page.url()).hash, '#list=PLtest0000000', link);
  }
  for (const link of ['', 'hello', 'https://www.youtube.com/watch?v=abc']) {
    await submit(page, link);
    assert.match(await status(page), /should contain/);
    assert.equal(await page.getAttribute('#playlist', 'aria-invalid'), 'true');
    assert.equal(await page.isDisabled('#copy'), true);
  }
});

test('titles are shown as text, never as markup', async t => {
  const page = await open(t, { oembed: () => ({ json: { title: '<img src=x onerror=alert(1)>' } }) });
  await submit(page, PL);
  await settled(page);
  assert.equal((await rows(page))[0], '<img src=x onerror=alert(1)>');
  assert.equal(await page.locator('#list img').count(), 0);
});

test('opens a playlist from the address and reuses saved titles', async t => {
  const page = await open(t, { hash: '#list=PLtest0000000' });
  await settled(page);
  await page.reload();
  await settled(page);
  assert.deepEqual(Object.values(page.asked), [1, 1, 1]);
});

test('reports a playlist YouTube refuses', async t => {
  const page = await open(t, { player: () => [{ info: {} }, { event: 'onError', info: 150 }] });
  await submit(page, PL);
  await page.waitForSelector('#status.error');
  assert.match(await status(page), /private, deleted or mistyped/);
  assert.equal(await page.isDisabled('#copy'), true);
});

test('keeps a playlist whose first video cannot be embedded', async t => {
  const page = await open(t, { player: () => [{ event: 'onError', info: 150 }, { wait: 200, info: { playlist: ids(3) } }] });
  await submit(page, PL);
  await settled(page);
  assert.equal((await rows(page)).length, 3);
});

test('labels videos without a title and asks once for repeats', async t => {
  const page = await open(t, {
    player: () => [{ info: { playlist: [...ids(6), id(1)] } }],
    oembed: video => video === id(2) ? { status: 401 } : { json: { title: `Title ${video}` } },
  });
  await submit(page, PL);
  await settled(page);
  assert.equal((await rows(page))[1], `Title unavailable (${id(2)})`);
  assert.equal((await rows(page))[6], `Title ${id(1)}`);
  assert.equal(page.asked[id(1)], 1);
  assert.match(await status(page), /^1 title is unavailable/);
});

test('backs off when throttled, then finishes', async t => {
  const page = await open(t, { oembed: (video, tries) => tries === 1 ? { status: 429 } : { json: { title: 'ok' } } });
  await submit(page, PL);
  await settled(page);
  assert.deepEqual(await rows(page), ['ok', 'ok', 'ok']);
  assert.equal(await status(page), '');
});

test('a new playlist replaces one still loading', async t => {
  const page = await open(t, {
    player: list => [{ info: { playlist: list.endsWith('B') ? [id(9)] : ids(3) } }],
    oembed: video => video === id(9) ? { json: { title: 'second' } } : null,
  });
  await submit(page, `${PL}A`);
  await page.waitForSelector('#list a');
  await submit(page, `${PL}B`);
  await settled(page);
  assert.deepEqual(await rows(page), ['second']);
});

test('without a key, explains the 200 limit and offers the key field', async t => {
  const page = await open(t, { player: () => [{ info: { playlist: ids(200) } }] });
  await submit(page, PL);
  await settled(page);
  assert.match(await status(page), /first 200 videos/);
  await page.click('text=Add a key');
  assert.equal(await page.evaluate(() => document.activeElement.id), 'key');
});

test('with a key, lists everything and does not store the key unless asked', async t => {
  const page = await open(t, {
    api: (token, key) => {
      const start = Number(token || 0);
      return { status: key === 'secret' ? 200 : 400, json: { nextPageToken: start < 1000 ? String(start + 50) : undefined, items: ids(50).map((_, i) => ({ snippet: { title: `T${start + i + 1}`, resourceId: { videoId: id(start + i + 1) } } })) } };
    },
  });
  await page.click('summary');
  await page.fill('#key', 'secret');
  await submit(page, PL);
  await settled(page);
  assert.equal(await page.textContent('#count'), '1,050 videos');
  assert.equal((await rows(page))[1049], 'T1050');
  assert.equal(await page.evaluate(() => localStorage.getItem('ytpe.key')), null);
});

test('falls back to the player when the key is rejected', async t => {
  const page = await open(t, { api: () => ({ status: 400, json: { error: { message: 'API key not valid.' } } }) });
  await page.click('summary');
  await page.fill('#key', 'bad');
  await submit(page, PL);
  await settled(page);
  assert.equal((await rows(page)).length, 3);
  assert.match(await status(page), /API key not valid/);
});

test('says so when offline', async t => {
  const page = await open(t);
  await page.context().setOffline(true);
  await submit(page, PL);
  assert.match(await status(page), /offline/);
});

test('survives damaged saved data', async t => {
  const page = await open(t);
  await page.evaluate(() => { localStorage.setItem('ytpe.titles', '{"since":'); localStorage.setItem('ytpe.opened', '\u0000'); localStorage.setItem('ytpe.copied', '[1]'); });
  await page.reload();
  await submit(page, PL);
  await settled(page);
  assert.equal((await rows(page)).length, 3);
  assert.deepEqual(page.problems, []);
});

test('fits a small phone without sideways scrolling', async t => {
  const page = await open(t, PL87);
  await page.setViewportSize({ width: 320, height: 640 });
  await submit(page, PL);
  await settled(page);
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
});

const readme = readFileSync(join(__dirname, '..', 'README.md'), 'utf8');

test('the second tab is about yt2md, and going back keeps the list', async t => {
  const page = await open(t);
  let players = 0;
  page.on('request', request => { players += request.url().includes('/embed/'); });
  assert.ok(await page.isVisible('#playlist') && !await page.isVisible('#yt2md'));
  await submit(page, PL);
  await settled(page);
  await page.click('#to-yt2md');
  assert.ok(await page.isVisible('#yt2md h1') && !await page.isVisible('#playlist'));
  await page.waitForSelector('#to-yt2md[aria-current="page"]'); // the address changes a moment before the page hears of it
  assert.match(await page.title(), /^yt2md/);
  assert.ok(await page.locator('#to-links').evaluate(tab => tab.getBoundingClientRect().top >= 0)); // the tabs stay in sight
  await page.click('#to-links');
  assert.ok(await page.isVisible('#playlist') && !await page.isVisible('#yt2md'));
  assert.equal((await rows(page)).length, 3);
  await page.goBack();
  assert.ok(await page.isVisible('#yt2md h1'));
  await page.goBack();
  await page.waitForSelector('#to-links[aria-current="page"]');
  assert.equal(await page.title(), 'YouTube Playlist Link Extractor');
  await page.waitForTimeout(300);
  assert.equal(players, 1); // the playlist was not asked for again
  assert.deepEqual(page.problems, []);
});

test('the install lines are copied as the manual has them', async t => {
  const page = await open(t, { hash: '#yt2md' });
  const buttons = page.locator('#yt2md [data-copy]');
  assert.equal(await buttons.count(), 3);
  for (let i = 0; i < 3; i++) {
    await buttons.nth(i).click();
    const copied = await page.evaluate(() => window.copied);
    assert.ok(readme.split('\n').includes(copied), copied);
    assert.match(await buttons.nth(i).innerText(), /Copied/);
  }
});

test('both tabs work without JavaScript', async t => {
  const context = await browser.newContext({ javaScriptEnabled: false });
  t.after(() => context.close());
  const page = await context.newPage();
  await page.goto(base);
  assert.ok(await page.isVisible('#playlist') && !await page.isVisible('#yt2md'));
  await page.click('#to-yt2md');
  assert.ok(await page.isVisible('#yt2md h1') && !await page.isVisible('#playlist'));
});

test('the second tab fits a small phone', async t => {
  const page = await open(t, { hash: '#yt2md' });
  await page.setViewportSize({ width: 320, height: 640 });
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 320);
});
