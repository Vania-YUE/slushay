// Requires an isolated test server and Playwright available to Node. Never target a personal DB.
const {chromium}=require("playwright");
const assert=require("node:assert/strict");
(async()=>{
  const url="http://127.0.0.1:18768";
  const browser=await chromium.launch({channel:process.env.BROWSER_CHANNEL||'chrome'});
  try{
    const p=await browser.newPage({viewport:{width:1440,height:900}});
    const errors=[];
    p.on("pageerror",e=>errors.push(e.message));
    p.setDefaultTimeout(8000);
    await p.route('https://www.youtube.com/**',r=>r.abort());
    await p.goto(url);
    assert.equal((await (await p.request.get(url+'/api/videos')).json()).length,0,"Use a fresh test DB");
    const first=s=>p.locator(s).first();
    const click=s=>first(s).click();
    const text=s=>p.getByText(s,{exact:true}).first().click();
    for(const [width,height] of [[1920,1080],[1440,900],[1366,768],[1024,768],[390,844]]){
      await p.setViewportSize({width,height});
      await first('.record').waitFor();
      assert.equal(await p.evaluate(()=>document.body.scrollWidth),width);
    }
    await click('.record button');
    await first('.study-cue').waitFor();
    await click('.study-copy span');
    await first('.study-gloss').waitFor();
    const box=await first('.study-word').boundingBox();
    assert(box.x>=0 && box.x+box.width<=390 && box.y>=0 && box.y+box.height<=844);
    await text('收藏');
    await p.getByText('已收藏',{exact:true}).first().waitFor();
    await click('[aria-label="关闭词卡"]');
    await click('[title="句子笔记"]');
    await first('textarea[aria-label="句子笔记"]').fill('Запись');
    await text('保存笔记');
    await first('.study-note-text').waitFor();
    await click('[title^="收藏句子"]');
    await first('[title^="收藏句子"][aria-pressed=true]').waitFor();
    await click('.study-cue:nth-child(4) [title^="点击跳转"]');
    await p.waitForTimeout(200);
    await p.reload();
    await first('.study-cue').waitFor();
    assert.equal(await first('.study-note-text').innerText(),'Запись');
    assert.equal(await first('[title^="收藏句子"]').getAttribute('aria-pressed'),'true');
    assert.equal(await first('[aria-label="视频播放进度"]').inputValue(),'14500');
    await click('[aria-label="语料库"]');
    await text('复习');
    await text('查看释义');
    await text('记得 · 7 天');
    await p.waitForTimeout(300);
    await p.keyboard.press('Escape');
    await p.goto(url);
    await text('Español');
    await first('.record').getByText('Madrid',{exact:false}).waitFor();
    await click('.record button');
    await text('explicármelo');
    await first('.study-word').getByText(/原形 explicar/).first().waitFor();
    const backup=await (await p.request.get(url+'/api/backup/export')).json();
    assert.equal(backup.tables.review_records.length,1);
    assert.deepEqual(errors,[]);
    console.log('Chrome smoke OK');
  } finally { await browser.close(); }
})().catch(e=>{console.error(e);process.exitCode=1});
