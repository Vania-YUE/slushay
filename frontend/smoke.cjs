// Run against an empty isolated local server. Requires Playwright and Chrome.
const {chromium} = require('playwright');
const assert = require('node:assert/strict');

(async () => {
  const url = process.env.SLUSHAY_TEST_ORIGIN || 'http://127.0.0.1:18768';
  const origin = new URL(url);
  assert(origin.hostname === '127.0.0.1' && origin.port && origin.port !== '8765');
  const browser = await chromium.launch({channel: process.env.BROWSER_CHANNEL || 'chrome'});
  try {
    const p = await browser.newPage({serviceWorkers: 'block', hasTouch: true});
    const errors = [];
    p.on('pageerror', e => errors.push(e.message));
    p.setDefaultTimeout(10000);
    await p.route('https://**/*', r => r.abort());
    assert.deepEqual(await (await p.request.get(url + '/api/videos')).json(), [], 'Use a fresh test DB');
    const button = (name, scope = p) => scope.getByRole('button', {name, exact: true});
    const press = async name => button(name).click();
    const dialog = p.getByRole('dialog');
    const sample = p.getByRole('button', {name: /打开字幕示例/});
    const cues = p.getByRole('group', {name: /^字幕 \d/});
    const word = p.getByRole('region', {name: '词汇解析'});
    const mode = p.getByRole('combobox', {name: '字幕显示模式'});
    const widths = [[1920,1080], [1440,900], [1366,768], [1024,768], [768,1024], [639,672], [390,844]];
    async function audit(stage, controls = []) {
      for (const [width,height] of widths) {
        await p.setViewportSize({width,height});
        await p.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
        await p.evaluate(() => Promise.all(document.getAnimations()
          .filter(a => Number.isFinite(a.effect?.getTiming().iterations)).map(a => a.finished.catch(()=>{}))));
        assert.equal(await p.evaluate(() => document.body.scrollWidth), width, stage);
        for (const target of controls) {
          const rect = await target.boundingBox();
          assert(rect && rect.x >= 0 && rect.x + rect.width <= width + 1 && rect.y >= 0 && rect.y + rect.height <= height + 1,
            stage + ' ' + width + ' ' + target + ' ' + JSON.stringify(rect));
        }
        if (process.env.SLUSHAY_QA_SCREENSHOTS && [390,1024,1440].includes(width)) {
          await p.screenshot({animations:'disabled',path:process.env.SLUSHAY_QA_SCREENSHOTS+'/'+stage+'-'+width+'.png'});
        }
      }
      console.log(stage, 'OK');
    }

    const desktop = await browser.newPage({serviceWorkers:'block', viewport:{width:639,height:672}});
    await desktop.route('https://**/*', r => r.abort());
    await desktop.goto(url);
    const logo = page => page.getByRole('heading', {name:'Слушай', exact:true});
    const moving = el => el.getAnimations({subtree:true}).some(a => a.playState === 'running');
    const brand = logo(desktop);
    await brand.waitFor();
    assert(await desktop.evaluate(async () => {
      const faces = await Promise.all([
        document.fonts.load('400 34px "Slushay Signature"', 'Слушай'),
        document.fonts.load('900 24px Nunito', 'Слу́шай Español'),
        document.fonts.load('400 14px "Slushay UI"', '语言'),
        document.fonts.load('700 16px "Slushay UI"', '视频资料库'),
      ]);
      return faces.every(group => group.length && group.every(f => f.status === 'loaded'));
    }));
    const resting = await brand.boundingBox();
    const importBar = await desktop.getByRole('form', {name:'添加视频'}).boundingBox();
    const wordmark = await brand.locator('svg').boundingBox();
    assert(Math.abs(wordmark.x - importBar.x) < 1, 'Signature should align with the left edge of the import bar');
    assert.equal(await brand.evaluate(moving), false);
    const inkTimeline = el => {
      const animations = el.getAnimations({subtree:true});
      const ink = animations.filter(a => a.animationName === 'write-ink');
      return {
        starts: ink.map(a => a.effect.getTiming().delay),
        ends: ink.map(a => a.effect.getComputedTiming().endTime),
        easing: ink.map(a => a.effect.getKeyframes()[0].easing),
        finish: Math.max(...ink.map(a => a.effect.getComputedTiming().endTime)),
      };
    };
    await brand.hover();
    const signature = await brand.evaluate(inkTimeline);
    assert.equal(signature.starts[0], 0);
    assert(signature.starts.length >= 6 && signature.starts.every((s,i) => !i || s > signature.starts[i-1]));
    assert.equal(signature.finish, 2800);
    assert(new Set(signature.easing).size > 2, 'The strokes should vary in speed');
    assert(signature.starts.filter((t,i) => i && t - signature.ends[i-1] >= 70).length >= 3, 'Pen lifts');
    assert.deepEqual(await brand.boundingBox(), resting);
    // A quick exit and re-entry must keep the original stroke timeline alive.
    const lastStroke = await brand.evaluateHandle(el =>
      el.getAnimations({subtree:true}).filter(a => a.animationName === 'write-ink').at(-1));
    await desktop.getByLabel('搜索视频').hover();
    assert.equal(await lastStroke.evaluate(a => a.playState), 'running');
    await brand.hover();
    await desktop.getByLabel('搜索视频').hover();
    await lastStroke.evaluate(a => a.finished.then(() => true));
    assert.equal(await brand.evaluate(moving), false);
    assert.deepEqual(await brand.boundingBox(), resting);
    // After the final stroke, hovering the word again replays the signature.
    await brand.hover();
    assert.deepEqual(await brand.evaluate(inkTimeline), signature);
    await desktop.getByLabel('搜索视频').hover();
    await brand.evaluate(el => Promise.all(el.getAnimations({subtree:true}).map(a => a.finished)));
    assert.equal(await brand.evaluate(moving), false);
    const libraryTitle = desktop.getByRole('heading', {name:'视频资料库'});
    const titleBox = await libraryTitle.boundingBox();
    assert.equal(await libraryTitle.evaluate(moving), false);
    await libraryTitle.hover();
    const starDelays = await libraryTitle.evaluate(el => el.getAnimations({subtree:true})
      .filter(a => a.animationName === 'twinkle').map(a => a.effect.getTiming().delay));
    assert.equal(new Set(starDelays).size, 3);
    assert.deepEqual(await libraryTitle.boundingBox(), titleBox);
    await desktop.getByLabel('搜索视频').hover();
    await libraryTitle.evaluate(el => Promise.all(el.getAnimations({subtree:true})
      .filter(a => a instanceof CSSTransition).map(a => a.finished)));
    assert.equal(await libraryTitle.evaluate(moving), false);
    await desktop.emulateMedia({reducedMotion:'reduce'});
    await libraryTitle.hover();
    assert.equal(await libraryTitle.evaluate(moving), false);
    await brand.hover();
    assert.equal(await brand.evaluate(moving), false);
    await desktop.close();

    await p.goto(url);
    await sample.waitFor();
    await logo(p).tap();
    assert.deepEqual(await logo(p).evaluate(inkTimeline), signature);
    await logo(p).evaluate(el => Promise.all(el.getAnimations({subtree:true}).map(a => a.finished)));
    assert.equal(await logo(p).evaluate(moving), false);
    console.log('Signature pacing, lifts, exit and replay, stars, brand fonts, hover, tap and reduced motion OK');
    await audit('library', [button('开始精听'), sample]);
    await press('切换深浅色主题');
    await press('标题与语言');
    await audit('light-import',[button('开始精听'),p.getByLabel('自定义标题'),p.getByLabel('视频学习语言')]);
    await press('切换深浅色主题');
    await p.getByLabel('自定义标题').fill('Проверка');
    await p.getByLabel('视频学习语言').selectOption('ru');
    await press('标题与语言');
    await p.getByLabel('YouTube 链接').fill('!');
    await press('开始精听');
    await p.getByRole('alert').waitFor();
    await p.getByLabel('YouTube 链接').clear();
    await press('设置');
    for (const name of ['AI 翻译接口','专业词典配置','字幕代理与逐词','精听与查词偏好']) {
      await press(name);
      await audit(name,[dialog,button('关闭')]);
    }
    await p.keyboard.press('Escape');
    await sample.click();
    await cues.first().waitFor();
    await audit('study', [mode,button('单句循环'),button('字幕提前 0.2 秒'),button('字幕延后 0.2 秒'),button('阅读设置')]);
    await press('单句循环');
    assert.equal(await button('单句循环').getAttribute('aria-pressed'),'true');
    await p.keyboard.press('l');
    assert.equal(await button('单句循环').getAttribute('aria-pressed'),'false');
    await press('盲听');
    assert.equal(await mode.inputValue(),'blind');
    await press('盲听');
    assert.equal(await mode.inputValue(),'all');
    await press('阅读设置');
    await press('中文翻译');
    assert.equal(await mode.inputValue(),'source_en');
    await press('中文翻译');
    await press('导入字幕');
    await p.getByLabel('字幕内容').fill('0:01\nДобрый день!\n0:04\nКак дела?');
    await press('解析预览');
    await dialog.getByText(/原始条目/).waitFor();
    await audit('import',[dialog,button('解析预览')]);
    await press('字幕文件');
    await press('本地转写');
    await button('开始本地转写').waitFor();
    await p.keyboard.press('Escape');
    await press('阅读设置');
    await press('智能断句预览');
    await dialog.getByText('原始字幕',{exact:true}).waitFor();
    await audit('upgrade',[dialog,button('确认升级')]);
    await p.keyboard.press('Escape');
    await press('深度分析');
    await dialog.getByText('预估难度').waitFor();
    await audit('insights',[dialog,button('字幕维护')]);
    await press('字幕维护');
    await button('恢复原始字幕').waitFor();
    await p.keyboard.press('Escape');
    await cues.first().getByRole('button',{name:/^Ну/}).first().click();
    await button('收藏',word).click();
    await button('已收藏',word).waitFor();
    await audit('word', [button('关闭词卡')]);
    await press('关闭词卡');
    await button('句子笔记',cues.first()).click();
    await p.getByRole('textbox',{name:'句子笔记'}).fill('Запись');
    await press('保存笔记');
    await cues.first().getByText('Запись').waitFor();
    const bookmark = button('收藏句子到语料库',cues.first());
    await bookmark.click();
    await cues.first().getByRole('button',{name:'收藏句子到语料库',pressed:true}).waitFor();
    await cues.nth(3).getByRole('button',{name:/从句首播放/}).click();
    const position = p.getByRole('slider',{name:'视频播放进度'});
    const target = await position.inputValue();
    assert(Number(target)>0);
    await press('返回资料库');
    await p.getByRole('article').waitFor();
    assert.equal(await p.getByRole('article').count(),1);
    assert.equal(await sample.count(),0);
    await p.keyboard.press('Control+k');
    assert(await p.getByRole('searchbox',{name:'搜索视频'}).evaluate(el=>el===document.activeElement));
    await p.getByRole('button',{name:/继续学习/}).click();
    await p.reload();
    await cues.first().getByText('Запись').waitFor();
    assert.equal(await bookmark.getAttribute('aria-pressed'),'true');
    assert.equal(await position.inputValue(),target);
    await press('语料库');
    await dialog.getByRole('article').first().waitFor();
    await audit('corpus',[dialog,button('筛选')]);
    await dialog.getByLabel('语料库语种筛选').selectOption('all');
    await button('句子笔记',dialog).click();
    await dialog.getByText('Запись').waitFor();
    await button('复习',dialog).click();
    await press('查看释义');
    await Promise.all([p.waitForResponse(r=>r.request().method()==='POST' && r.url().includes('/api/corpus/review/') && r.ok()),press('记得 · 7 天')]);
    await p.keyboard.press('Escape');
    await p.goto(url);
    await press('Español');
    await sample.click();
    await cues.first().waitFor();
    await p.getByText('explicármelo',{exact:true}).first().click();
    await word.getByText(/原形 explicar/).first().waitFor();
    await press('关闭词卡');
    await press('阅读设置');
    assert.equal(await p.getByLabel('重音显示模式').count(),0);
    await press('返回资料库');
    await press('English');
    await sample.click();
    await cues.first().waitFor();
    assert.equal(await mode.inputValue(),'source_zh');
    const backup = await (await p.request.get(url+'/api/backup/export')).json();
    assert.equal(backup.tables.review_records.length,1);
    assert.deepEqual(errors,[]);
    console.log('Chrome smoke OK');
  } finally {
    await browser.close();
  }
})().catch(e=>{console.error(e);process.exitCode=1});
