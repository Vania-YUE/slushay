const {chromium}=require('playwright'),assert=require('node:assert/strict');
(async()=>{const b=await chromium.launch({channel:'chrome'});try{
for(const [id,lang] of [['KwDzLaXYBm4','ru'],['Bw-vloARFFk','es']]){
 const p=await b.newPage();p.setDefaultTimeout(90000);
 p.on('pageerror',e=>console.log('err',e.message));
 const base='http://127.0.0.1:18801/';
 await p.goto(base);await p.getByRole('button',{name:'标题与语言'}).click();await p.locator('select[aria-label="视频学习语言"]').selectOption(lang)
 await p.locator('[aria-label="YouTube 链接"]').fill('https://www.youtube.com/watch?v='+id)
 await p.getByRole('button',{name:'开始精听'}).click();
 const status=p.locator('.study-fixture').first();
 await status.waitFor();console.log(id,await status.innerText())
 await p.waitForFunction(()=>document.querySelector('.study-fixture')?.innerText.match(/已就绪|重试/))
 console.log(id,await status.innerText())
 const n=await p.locator('.study-cue').count();assert(n>0,"no captions");
 const btn=p.getByRole('button',{name:/^从句首播放/}).nth(5)
 const ts=await btn.innerText();await btn.click();await p.waitForTimeout(5000)
 const progress=p.locator('[aria-label="视频播放进度"]')
 console.log(id,n,ts,await progress.inputValue());await p.waitForTimeout(1200);console.log('next',await progress.inputValue())
 await p.reload({waitUntil:'domcontentloaded'});await p.locator('.study-cue').first().waitFor()
 console.log('refreshed',await p.locator('.study-cue').count(),await status.innerText())
 assert.equal(await p.locator('.study-cue').count(),n)
 await p.close()
}
}finally{await b.close()}})()

