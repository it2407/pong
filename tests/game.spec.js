import { test, expect } from '@playwright/test';

// The client exposes the live game data as window.__role / window.__state
// (see static/index.html) so the tests can assert on real Socket.IO traffic.

test('page loads and canvas is rendered', async ({ page }) => {
  await page.goto('/');
  await expect(page.locator('canvas#game')).toBeVisible();
  await expect(page.locator('#info')).toContainText('W/S');
});

test('two players connect via Socket.IO and receive game state', async ({ browser }) => {
  const ctx1 = await browser.newContext();
  const ctx2 = await browser.newContext();
  const p1 = await ctx1.newPage();
  const p2 = await ctx2.newPage();

  await p1.goto('/');
  await expect.poll(() => p1.evaluate(() => window.__role), { timeout: 15_000 }).toBe(1);

  await p2.goto('/');
  await expect.poll(() => p2.evaluate(() => window.__role), { timeout: 15_000 }).toBe(2);

  // the game loop broadcasts state to all clients
  const s1 = await expect.poll(async () => {
    const s = await p1.evaluate(() => window.__state);
    return s && typeof s.ball?.x === 'number' ? s : undefined;
  }, { timeout: 15_000 });
  await s1.toBeTruthy();

  await ctx1.close();
  await ctx2.close();
});

test('player input moves the paddle', async ({ browser }) => {
  const ctx1 = await browser.newContext();
  const ctx2 = await browser.newContext();
  const p1 = await ctx1.newPage();
  const p2 = await ctx2.newPage();

  await p1.goto('/');
  await expect.poll(() => p1.evaluate(() => window.__role), { timeout: 15_000 }).toBe(1);
  await p2.goto('/');
  await expect.poll(() => p2.evaluate(() => window.__role), { timeout: 15_000 }).toBe(2);

  // hold W -> left paddle goes up
  await p1.keyboard.down('w');
  await expect
    .poll(() => p1.evaluate(() => window.__state?.paddles?.left), { timeout: 10_000 })
    .toBeLessThan(260);
  await p1.keyboard.up('w');

  await ctx1.close();
  await ctx2.close();
});
