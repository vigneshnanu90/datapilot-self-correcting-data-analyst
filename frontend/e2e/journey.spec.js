// Browser journeys on the simulated server: scripted model replies, everything else is real.
import {test,expect} from '@playwright/test'
import {fileURLToPath} from 'node:url'
const csv=fileURLToPath(new URL('../../tests/product/fixtures/sales_example.csv',import.meta.url))
const question='Which category dropped most in September vs August, and which region drove it?'
const shots=process.env.SHOTS
const shot=(page,name)=>shots&&page.screenshot({path:`${shots}/${name}.png`,fullPage:true})
let problems
test.beforeEach(({page})=>{problems=[];page.on('pageerror',e=>problems.push(e.message));page.on('console',m=>{if(m.type()==='error')problems.push(m.text())})})

async function ask(page,text=question,file=csv){
 await page.goto('/')
 await page.getByRole('button',{name:/Open workspace/}).click().catch(()=>{})
 const run=page.getByRole('button',{name:'Run analysis'})
 await expect(run).toBeDisabled()
 await page.getByLabel('Choose CSV').setInputFiles(file)
 await page.getByLabel('Business question').fill(text)
 await expect(run).toBeEnabled()
 return run
}
const fits=page=>page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)

const sizes=[['desktop',1440,900],['tablet',820,1180],['mobile',390,844]]
const answer=page=>page.getByRole('heading',{name:'Electronics fell 32.67%.'})

test('upload, self-correction, report, acceptance and follow-up',async({page})=>{
 await page.emulateMedia({reducedMotion:'reduce'})
 const run=await ask(page)
 await expect(page.locator('.note')).toContainText('stored on the DataPilot server')
 await shot(page,'desktop-workspace')
 await run.click()
 await expect(page.locator('header .file')).toHaveText('sales_example.csv')
 await expect(page.locator('.stats')).toContainText('01 fix',{timeout:90000})
 await shot(page,'desktop-live')
 await expect(answer(page)).toBeVisible({timeout:200000})
 await expect(page.locator('main')).toContainText('91.84%')
 // The stored conversation shows the script error, the rejection and both repairs.
 await expect(page.locator('details p b')).toHaveText(['planner','coder','executor','coder','executor','reviewer','coder','executor','reviewer'])
 for(const [link,file] of [['Download PNG','category_trend.png'],['analysis.py','analysis.py']]){
  const wait=page.waitForEvent('download');await page.getByRole('link',{name:link}).first().click()
  expect((await wait).suggestedFilename()).toBe(file)
 }
 await page.getByRole('button',{name:'Accept answer'}).click()
 await expect(page.getByRole('button',{name:'Accepted'})).toBeVisible()

 // A new page shows the stored run and acceptance at every size. No analysis is started for it.
 let runs=0;page.on('request',r=>{if(r.method()==='POST')runs++})
 for(const [name,width,height] of sizes){
  await page.setViewportSize({width,height});await page.goto('/?live=1')
  await expect(answer(page)).toBeVisible({timeout:40000})
  await expect(page.getByRole('button',{name:'Accepted'})).toBeVisible()
  for(const image of await page.locator('figure img').all())await expect.poll(()=>image.evaluate(i=>i.naturalWidth)).toBeGreaterThan(500)
  expect(await fits(page)).toBe(true)
  await shot(page,name+'-report')
 }
 // The same stored run with full motion.
 await page.setViewportSize({width:1440,height:900});await page.emulateMedia({reducedMotion:'no-preference'});await page.goto('/?live=1')
 await expect(page.getByRole('heading',{name:'Review returned'})).toBeVisible({timeout:90000})
 await shot(page,'desktop-motion')
 await expect(answer(page)).toBeVisible({timeout:90000})
 expect(runs).toBe(0)

 await page.emulateMedia({reducedMotion:'reduce'})
 await page.getByRole('button',{name:'Ask a follow-up'}).click()
 await expect(page.getByLabel('Business question')).toHaveValue(/^Which product in Electronics had the biggest increase in average discount/)
 await expect(page.locator('.dropzone')).toContainText('Already uploaded')
 for(const [name,width,height] of sizes){await page.setViewportSize({width,height});expect(await fits(page)).toBe(true);await shot(page,name+'-follow-up')}
 await page.getByRole('button',{name:'Run analysis'}).click()
 await expect(page.getByRole('heading',{name:'Earbuds X2 rose by 2.50 percentage points.'})).toBeVisible({timeout:200000})
 expect(problems).toEqual([])
})

test('a monthly question shows a ranked table and a trend',async({page})=>{
 await page.emulateMedia({reducedMotion:'reduce'})
 await (await ask(page,'Which month in 2026 had the highest revenue? Rank all months and show the monthly trend.')).click()
 await expect(page.getByRole('heading',{name:'August 2026 is highest.'})).toBeVisible({timeout:200000})
 const table=page.getByRole('region',{name:/Revenue by month, 2026, ranked \(all 3\)/})
 await expect(table.getByRole('columnheader')).toHaveText(['Rank','Month','Revenue','Share'])
 await expect(table.locator('tbody tr')).toHaveCount(3)
 await expect(table.locator('tbody tr').first()).toContainText('August 2026')
 await expect(page.locator('main')).toContainText('no usable rows for January 2026')
 await expect(page.locator('figure')).toHaveCount(1)
 for(const [name,width,height] of sizes){
  await page.setViewportSize({width,height})
  await expect.poll(()=>page.locator('figure img').evaluate(i=>i.naturalWidth)).toBeGreaterThan(500)
  expect(await fits(page)).toBe(true);expect(await table.evaluate(e=>e.scrollWidth<=e.clientWidth&&e.scrollHeight<=e.clientHeight)).toBe(true);await shot(page,name+'-months')
 }
 expect(problems).toEqual([])
})

test('tied winners are all named and every row is shown',async({page})=>{
 await page.emulateMedia({reducedMotion:'reduce'})
 const file=fileURLToPath(new URL('../../tests/product/fixtures/returns_example.csv',import.meta.url))
 await (await ask(page,'Which product category had the highest quantity of returned units in 2026? Negative units are returns. Rank all categories.',file)).click()
 await expect(page.getByRole('heading',{name:'Books, Electronics, Fashion, Home and Sports tie for highest.'})).toBeVisible({timeout:120000})
 const table=page.getByRole('region',{name:/ranked \(all 5\)/})
 await expect(table.locator('tbody tr')).toHaveText(['Books','Electronics','Fashion','Home','Sports'].map(c=>`1${c}720.00%`))
 for(const [name,width,height] of sizes){
  await page.setViewportSize({width,height})
  await expect.poll(()=>page.locator('figure img').evaluate(i=>i.naturalWidth)).toBeGreaterThan(500)
  expect(await fits(page)).toBe(true);expect(await table.evaluate(e=>e.scrollWidth<=e.clientWidth&&e.scrollHeight<=e.clientHeight)).toBe(true);await shot(page,name+'-ties')
 }
 // Two rows with the same rank must not share a React key.
 expect(problems).toEqual([])
})

test('failed, refused and missing runs never show a report',async({page})=>{
 await page.emulateMedia({reducedMotion:'reduce'})
 await page.goto('/?live=1')
 await expect(page.locator('.network')).toContainText('No live analysis to show',{timeout:10000})
 await (await ask(page,'Give me a forecast for next year')).click()
 await expect(page.getByRole('heading',{name:'Run stopped'})).toBeVisible({timeout:40000})
 await expect(page.locator('main')).toContainText('Forecasts are not possible')
 await shot(page,'desktop-refused')
 await page.waitForTimeout(3000)
 await expect(page.locator('main.report')).toHaveCount(0)
 await (await ask(page,'Endless errors for each category in September vs August by region')).click()
 await expect(page.getByRole('heading',{name:'Run stopped'})).toBeVisible({timeout:200000})
 await expect(page.locator('main')).toContainText('all 12 messages')
 for(const [name,width,height] of sizes){await page.setViewportSize({width,height});expect(await fits(page)).toBe(true);await shot(page,name+'-failed')}
 await page.setViewportSize({width:1440,height:900})
 await expect(page.locator('main')).not.toContainText('28.8%')
 const run=await ask(page,question,{name:'bad.csv',mimeType:'text/csv',buffer:Buffer.from('a,b\nx,y\n')})
 await run.click()
 await expect(page.getByRole('alert')).toContainText('No usable number column')
 await page.evaluate(()=>window.DataPilot.handleEvent({type:'start',from:'planner',to:'planner'}))
})
