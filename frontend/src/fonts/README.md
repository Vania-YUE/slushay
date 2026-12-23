# 界面字体

- [Nunito](https://github.com/google/fonts/tree/main/ofl/nunito) 来自 Google Fonts 的 `Nunito[wght].ttf`。保留完整可变字重、拉丁字母、西里尔字母和组合重音，转为 WOFF2。
- [霞鹜 975 圆体简体中文](https://github.com/lxgw/975Yuan/releases/tag/26.07.26) 的 400W 和 700W 仅保留界面用字，子集重命名为 Slushay UI。中文译文使用系统中文字体以保证任意句子内的字形一致。
- [Great Vibes](https://github.com/googlefonts/great-vibes) 仅用于品牌签名。将 Google Fonts 版本的 `GreatVibes-Regular.ttf` 按 `Слушай` 子集化为 `Signature.woff2`，保留西里尔连笔和字距特性。
- [Literata](https://github.com/google/fonts/tree/main/ofl/literata) 可变光学字号衬线体（`400–700`，拆分为 `Literata-Cyrillic.woff2`、`Literata-LatinExt.woff2` 与 `Literata-Latin.woff2`，含西里尔字母、`U+0301` 组合重音与西/英拉丁字符），用于精读外语正文与书房标题（SIL OFL 1.1，授权见 `public/fonts/Literata-OFL.txt`）。
- [Marck Script](https://github.com/google/fonts/tree/main/ofl/marckscript) 用于文学开屏的俄语原文手写体引言，拆分为 `MarckScript-Cyrillic.woff2` 与 `MarckScript-Latin.woff2` 本地随包发布（SIL OFL 1.1，授权见 `public/fonts/MarckScript-OFL.txt`）。
- 以上字体均以 SIL OFL 1.1 分发。授权原文位于 [public/fonts](../../public/fonts)，随构建一同发布。客户端无需访问字体 CDN。

更新中文子集时，从 `src` 下非测试的 TypeScript 和 TSX 文件收集 U+4E00 至 U+9FFF 的字符，使用 fontTools 子集化两个字重，去除 hinting，保留版权信息，更新字体族和 PostScript 名后保存为 WOFF2。添加新字时先确认原字体覆盖，再验证亮暗主题、窄屏换行与离线缓存。
