const {chromium}=require('C:/Users/HananNajjar/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
(async()=>{
 const browser=await chromium.launch({executablePath:'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
 const p=await browser.newPage({viewport:{width:360,height:844}});
 await p.route('**/*',route=>route.request().url().startsWith('http://127.0.0.1:8000')?route.continue():route.abort());
 await p.goto('http://127.0.0.1:8000');await p.locator('.decision').waitFor();
 await p.evaluate(()=>document.fonts.ready);
 if(!await p.evaluate(()=>document.fonts.check('15px Montserrat')))throw Error('Font missing');
 await p.locator('#farm option:checked').evaluate(e=>e.textContent='Halhul extended family agricultural cooperative terraces');
 if(await p.evaluate(()=>document.documentElement.scrollWidth>innerWidth))throw Error('Long name overflow');
 await p.getByRole('link',{name:'Scenarios',exact:true}).click();await p.locator('#scenario').waitFor();
 await p.locator('[name=moisture]').fill('');
 await p.getByRole('button',{name:'Run scenario',exact:true}).click();
 await p.getByRole('heading',{name:'Irrigation on hold'}).waitFor();
 await p.screenshot({path:'docs/screenshots/missing-mobile.png',fullPage:true});
 await p.getByRole('button',{name:'Update readings',exact:true}).click();
 await p.locator('[name=moisture]').fill('26');
 await p.keyboard.press('Escape');
 if(await p.locator('dialog').isVisible())throw Error('Escape failed');
 const colors=[['#0D3B66','#F3B444'],['#ffffff','#0D3B66'],['#105E9E','#ffffff'],['#526777','#F6F8F9'],['#c8d9e6','#0D3B66']];
 function lum(s){const rgb=s.match(/\w\w/g).map(x=>parseInt(x,16)/255).map(v=>v<=.04045?v/12.92:((v+.055)/1.055)**2.4);return .2126*rgb[0]+.7152*rgb[1]+.0722*rgb[2]}
 for(const [a,b] of colors){let x=lum(a.slice(1)),y=lum(b.slice(1));const ratio=(Math.max(x,y)+.05)/(Math.min(x,y)+.05);if(ratio<4.5)throw Error('Contrast '+a+b);console.log(a,b,ratio.toFixed(2))}
 console.log('Offline assets, font, long-name reflow, missing data, Escape and AA color checks passed');
 await browser.close()
})().catch(e=>{console.error(e);process.exit(1)});

