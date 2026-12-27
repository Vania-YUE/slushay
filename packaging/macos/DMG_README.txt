============================================================
  Слушай · Slushay — macOS 安装与首次打开说明 / Quick Start
============================================================

【安装步骤 / Install】
1. 将「Слушай.app」拖入右侧的「Applications（应用程序）」文件夹。
   Drag "Слушай.app" into the "Applications" folder.
2. 在「应用程序」或启动台中打开「Слушай」；启动后会常驻顶部菜单栏，并自动打开浏览器进入工作台。
   Launch "Слушай" from Applications — it appears in the top Menu Bar and opens in your browser.

【首次打开遇到苹果安全提示怎么办？ / First-Launch Gatekeeper Notice】
由于社区免费版本暂未购买苹果企业公证证书，macOS 首次打开可能提示：
「无法验证开发者」或「已损坏，无法打开」（macOS 隔离属性导致）。
Because this community build is ad-hoc signed without paid Apple Notarization,
macOS may warn "cannot verify developer" or "is damaged and can't be opened".

解决方法（任选其一，只需操作一次 / Choose either method once）：

方法 A（最快捷，终端 1 行命令解除隔离 / Method A — 1-line Terminal command）：
  打开「终端 (Terminal)」，粘贴并回车执行：
  xattr -cr /Applications/Слушай.app

方法 B（系统设置图形操作 / Method B — System Settings GUI）：
  1. 先双击一次「Слушай.app」，弹出提示后点「完成 / Done」；
  2. 打开「系统设置 → 隐私与安全性」，拉到最下方找到关于「Слушай」的提示，点击「仍要打开 / Open Anyway」。

【数据保存位置 / User Data Location】
全部课程、生词、笔记与配置保存在：
  ~/Library/Application Support/Slushay/data/slushay.db
覆盖安装新版「Слушай.app」不会丢失任何学习记录！

【许可说明 / License】
个人学习与非商业使用免费（PolyForm Noncommercial 1.0.0），严禁未经书面许可商用。
商业授权联系 / Commercial Licensing: 18311594013@163.com
项目主页 / Repository: https://github.com/Vania-YUE/slushay
