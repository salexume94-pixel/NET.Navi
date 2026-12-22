
'use strict';
const {chromium}=require('./browser-tools/node_modules/playwright-core');
const fs=require('node:fs');
const ENDPOINT='https://duckduckgo.com/';
async function parse(page) {
  return page.locator('.result, [data-testid="result"]').evaluateAll(nodes=>nodes.filter(n=>!n.matches('.result--ad')&&!n.querySelector('[class*="badge--ad"]')).slice(0,10).map(n=>{
     const a=n.querySelector('.result__a, a[data-testid="result-title-a"]');
     const snippet=n.querySelector('.result__snippet, [data-result="snippet"], [data-testid="result-snippet"]');
     return a ? {title:a.textContent.trim(), url:a.href, snippet:snippet?.textContent.trim()||''} : null;
  }).filter(Boolean));
}
function printable(rows) {
  const out=[], seen=new Set();
  for (const row of rows) {
    try {
      let u=new URL(row.url);
      if ((u.hostname==='duckduckgo.com'||u.hostname==='html.duckduckgo.com')&&u.pathname==='/l/') {
        if (!u.searchParams.has('uddg')) continue;
        u=new URL(u.searchParams.get('uddg'));
      }
      if (u.protocol!=='https:'||u.username||u.password||seen.has(u.href)) continue;
      seen.add(u.href);
      out.push({title:row.title.slice(0,180),url:u.href,snippet:row.snippet.slice(0,260)});
    } catch {}
    if (out.length===4) break;
  }
  return out;
}
async function main() {
  const fixture=process.argv.includes('--fixture');
  const query=fixture?'':fs.readFileSync(0,'utf8').trim();
  if (!fixture && (!query || query.length>240)) throw new Error('Invalid query');
  const browser=await chromium.launch({channel:'msedge',headless:fixture,timeout:5000});
  try {
    const ctx=await browser.newContext({acceptDownloads:false,serviceWorkers:'block'});
    const page=await ctx.newPage();
    if(fixture){
      await page.setContent('<div class="result result--ad"><a class="result__a" href="https://ads.example.org/">Test ad</a></div><div class="result"><a class="result__a" href="https://duckduckgo.com/l/?uddg=https%3A%2F%2Fwww.nasa.gov%2F">NASA</a><a class="result__snippet">Mission</a></div>');
      const rows=printable(await parse(page));
      if(rows.length!==1||rows[0].url!=='https://www.nasa.gov/') throw new Error('Fixture mismatch');
      return {status:'fixture_ok'};
    }
    const u=new URL(ENDPOINT);
    u.searchParams.set('q',query);
    const response=await page.goto(u.href,{waitUntil:'domcontentloaded',timeout:7000});
    if(!response || !response.ok() || await page.locator('form[action*="anomaly"], .anomaly-modal, input[type="password"]').count()) {
      return {status:'blocked'};
    }
    await page.locator('.result__a, a[data-testid="result-title-a"]').first().waitFor({state:'visible',timeout:5200}).catch(()=>{});
    if(await page.locator('form[action*="anomaly"], .anomaly-modal, input[type="password"]').count()) return {status:'blocked'};
    const rows=printable(await parse(page));
    return {status:rows.length?'ok':'no_results',rows};
  } finally {
    await browser.close();
  }
}
main().then(x=>console.log(JSON.stringify(x)),()=>{console.log(JSON.stringify({status:'unavailable'}));process.exitCode=1;});
