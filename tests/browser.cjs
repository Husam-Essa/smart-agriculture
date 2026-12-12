const {chromium}=require('C:/Users/HananNajjar/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const fs=require('fs');
(async()=>{
 const browser=await chromium.launch({executablePath:'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
 const page=await browser.newPage({viewport:{width:1440,height:900}});
 const errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.goto('http://127.0.0.1:8000');await page.getByRole('button',{name:'Update readings'}).waitFor();
 await page.locator('.decision').waitFor();
 fs.mkdirSync('docs/screenshots',{recursive:true});
 await page.screenshot({path:'docs/screenshots/overview-desktop.png',fullPage:true});
 for(const width of [1366,390,360]){
 await page.setViewportSize({width,height:width===1366?768:844});
 await page.screenshot({path:'docs/screenshots/overview-'+width+'.png',fullPage:true});
 if(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth))throw Error('Overflow '+width);
 }
 await page.setViewportSize({width:1440,height:900});
 await page.getByRole('button',{name:'Update readings'}).click();
 await page.locator('[name=moisture]').fill('21');
 await page.getByRole('button',{name:'Save & analyze'}).click();
 await page.locator('dialog').waitFor({state:'hidden'});
 await page.getByRole('button',{name:'Review irrigation'}).click();
 await page.screenshot({path:'docs/screenshots/review.png'});
 await page.getByRole('button',{name:'Approve irrigation'}).click();
 await page.locator('dialog').waitFor({state:'hidden'});
 await page.getByRole('link',{name:'Scenarios',exact:true}).click();
 await page.locator('[name=quality]').selectOption('unsafe');
 await page.getByRole('button',{name:'Apply evidence to current field'}).click();
 await page.getByRole('heading',{name:'Irrigation on hold'}).waitFor();
 await page.evaluate(()=>scrollTo(0,0));await page.screenshot({path:'docs/screenshots/blocked.png'});
 await page.getByRole('button',{name:'Review water data'}).click();
 if(await page.getByRole('button',{name:'Approve irrigation'}).isEnabled())throw Error('Unsafe approval enabled');
 await page.getByRole('button',{name:'Close drawer'}).click();
 await page.getByRole('link',{name:'Scenarios',exact:true}).click();
 await page.locator('[name=quality]').selectOption('safe');
 await page.locator('[name=road]').selectOption('primary');
 await page.getByRole('button',{name:'Apply evidence to current field'}).click();
 await page.locator('.decision').waitFor();
 await page.getByRole('link',{name:'View agent trace'}).click();
 await page.locator('.steps').waitFor();
 await page.locator('.steps summary').first().click();
 await page.screenshot({path:'docs/screenshots/trace.png',fullPage:true});
 await page.reload();await page.locator('.steps').waitFor();
 if(errors.length)throw Error(errors.join('\n'));
 console.log('UI workflow, persistence, four viewports and console checks passed');
 await browser.close();
})().catch(e=>{console.error(e);process.exit(1)});

