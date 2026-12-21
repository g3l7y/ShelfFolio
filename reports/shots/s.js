const { chromium } = require('playwright');
(async () => {
  const b = await chromium.launch(); const p = await b.newPage({viewport:{width:1280,height:900}});
  await p.goto('http://localhost:8765/shop/?q=cattleya+binder+891');
  await p.waitForSelector('.sf-card');
  await p.locator('.sf-card').first().screenshot({path:'reports/shots/no-price-card.png'});
  await p.goto('http://localhost:8765/product/cattleya-binder-891/');
  await p.waitForTimeout(500);
  await p.screenshot({path:'reports/shots/no-price-page.png'});
  await b.close();
})();
