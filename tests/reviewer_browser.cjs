const {chromium}=require('C:/Users/HananNajjar/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const path=require('path');
const fs=require('fs');
(async()=>{
 const browser=await chromium.launch({executablePath:'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
 const page=await browser.newPage({viewport:{width:1440,height:900}});
 const errors=[];page.on('pageerror',e=>errors.push(e.message));
 const root='http://127.0.0.1:8011';
 await page.goto(root);await page.getByRole('link',{name:'Scenarios',exact:true}).click();
 await page.getByRole('heading',{name:'Irrigation review'}).waitFor();
 const cases=[['scenario_success.json','8 m³ recommended'],['scenario_unavailable.json','Irrigation on hold']];
 for(const order of [cases,[...cases].reverse()]){
  for(const [name,title] of order){
   await page.getByRole('button',{name:'Reset',exact:true}).click();
   await page.getByText('Reviewer baseline restored').waitFor();
   await page.getByRole('button',{name:'Load JSON'}).click();
   await page.locator('#irrigation-file').setInputFiles(path.resolve('scenarios/irrigation',name));
   await page.getByText('JSON validated and loaded').waitFor();
   await page.getByRole('button',{name:'Run irrigation scenario'}).click();
   await page.getByRole('heading',{name:title}).waitFor();
   const view=await page.evaluate(()=>fetch('/api/fields/'+localStorage.getItem('field')).then(r=>r.json()));
   const p=view.run.decision_payload;
   if(name==='scenario_success.json'&&!(p.reason_code==='OK'&&p.recommended_m3===8))throw Error('Success mismatch');
   if(name==='scenario_unavailable.json'&&!(p.reason_code==='STALE_DATA'&&!('recommended_m3' in p)))throw Error('Unavailable mismatch');
   await page.getByRole('link',{name:'Inspect exact agent trace'}).click();
   await page.locator('.steps').waitFor();
   await page.getByRole('link',{name:'Scenarios',exact:true}).click();
  }
 }
 await page.getByRole('button',{name:'Reset',exact:true}).click();
 await page.getByText('Reviewer baseline restored').waitFor();
 await page.locator('[name=water_expiry]').fill('2026-12-05T10:41:00+02:00');
 await page.getByRole('button',{name:'Run irrigation scenario'}).click();
 await page.getByRole('heading',{name:'Irrigation on hold'}).waitFor();
 await page.getByRole('button',{name:'Reset',exact:true}).click();
 await page.getByText('Reviewer baseline restored').waitFor();
 await page.locator('[name=water_expiry]').fill('2026-12-05T11:00:00+02:00');
 await page.getByRole('button',{name:'Run irrigation scenario'}).click();
 await page.getByRole('heading',{name:'8 m³ recommended'}).waitFor();
 await page.getByRole('button',{name:'Load JSON'}).click();
 const invalid=path.resolve('tests/invalid-reviewer.json');fs.writeFileSync(invalid,'{');
 await page.locator('#irrigation-file').setInputFiles(invalid);
 await page.locator('#irrigation-error').getByText(/Unexpected|JSON|position/i).waitFor();
 await page.getByRole('heading',{name:'8 m³ recommended'}).waitFor();
 await page.locator('#irrigation-file').setInputFiles(path.resolve('scenarios/irrigation/scenario_unavailable.json'));
 await page.getByRole('button',{name:'Run irrigation scenario'}).click();
 await page.getByRole('heading',{name:'Irrigation on hold'}).waitFor();
 fs.mkdirSync('docs/screenshots',{recursive:true});
 await page.evaluate(()=>scrollTo(0,0));
 await page.screenshot({path:'docs/screenshots/reviewer-desktop.png',fullPage:true});
 await page.setViewportSize({width:390,height:844});
 if(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth))throw Error('Mobile overflow');
 await page.screenshot({path:'docs/screenshots/reviewer-mobile.png',fullPage:true});
 fs.unlinkSync(invalid);
 if(errors.length)throw Error(errors.join('\n'));
 console.log('File picker both orders, manual both cases, invalid recovery, trace and mobile passed');
 await browser.close();
})().catch(e=>{console.error(e);process.exit(1)});
