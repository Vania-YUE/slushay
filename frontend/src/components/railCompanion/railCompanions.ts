export type RailCompanionId =
  | 'behemoth'
  | 'oblomov'
  | 'akaky'
  | 'tatiana'
  | 'chekhov';

export type RailAmbientKind =
  | 'primus_sparks'
  | 'afternoon_motes'
  | 'petersburg_blizzard'
  | 'winter_candlelight'
  | 'cherry_petals';

export interface CompanionQuote {
  ru: string;
  zh: string;
}

export interface RailCompanionSpec {
  id: RailCompanionId;
  nameZh: string;
  nameRu: string;
  authorZh: string;
  workZh: string;
  actionHintZh: string;
  ambient: RailAmbientKind;
  stageBgDark: string;
  stageBgLight: string;
  floorDark: string;
  floorLight: string;
  accent: string;
  /** Sprite anchor inside the 80x56 logical pixel stage (bottom-aligned to floorY) */
  anchorX: number;
  floorY: number;
  palette: Record<string, string>;
  /** Frame 0: neutral idle */
  frameIdle: readonly string[];
  /** Frame 1: rhythmic idle motion (tail wag / quill scratch / blink / sip) */
  frameAlt: readonly string[];
  /** Frame 2: attentive hover pose (ears perked / looks at reader / glint) */
  frameHover: readonly string[];
  /** Frame 3: active click reaction burst */
  frameReact: readonly string[];
  /** Cadence in ms for switching between idle & alt */
  altCycleMs: number;
  /** True for continuous rhythmic swap; false for brief blink/accent swap */
  continuousAlt: boolean;
  /** Verbatim verified Russian quotes + concise Chinese translations */
  quotes: readonly CompanionQuote[];
}

// ---------------------------------------------------------------------------
// 1. 黑猫河马 (Кот Бегемот) — 布尔加科夫《大师和玛格丽特》
//    22x22: 蓬松黑猫抱黄铜煤油炉 + 长尾甩动 + 点击火苗窜高举爪得意
// ---------------------------------------------------------------------------
const behemothIdle = [
  '......................',
  '....oo........oo......',
  '...oKKo......oKKo.....',
  '...oKpooooooKpKo......',
  '...oKKKKKKKKKKKo......',
  '..oKKKggKKggKKKo......',
  '..oKKKeKKKKKeKKo......',
  '..oKKKKKppKKKKKo......',
  '..wwKKKmmmmKKKww......',
  '...oKKKKKKKKKKo.......',
  '...oKKKbbbbKKKo....o..',
  '..oKKKKbBBbKKKKo...Ko.',
  '..oKKKbbBBbbKKKo..oKo.',
  '..oKKKbBBBBbKKKo..oKo.',
  '..oKKKbbbbbbKKKo..Ko..',
  '...oKKbBBBBbKKo..oKo..',
  '...oKKbbbbbbKKo.oKo...',
  '....oKKKKKKKKKooKo....',
  '....oKKKKKKKKKKKo.....',
  '.....oKKK..oKKKo......',
  '.....oooo..ooooo......',
  '......................',
] as const;

const behemothAlt = [
  '......................',
  '....oo........oo......',
  '...oKKo......oKKo.....',
  '...oKpooooooKpKo......',
  '...oKKKKKKKKKKKo......',
  '..oKKKggKKggKKKo......',
  '..oKKKeKKKKKeKKo......',
  '..oKKKKKppKKKKKo......',
  '..wwKKKmmmmKKKww......',
  '...oKKKKKKKKKKo.......',
  '...oKKKbbbbKKKo.......',
  '..oKKKKbBBbKKKKo..oo..',
  '..oKKKbbBBbbKKKo.oKKo.',
  '..oKKKbBBBBbKKKo..oKo.',
  '..oKKKbbbbbbKKKo..oKo.',
  '...oKKbBBBBbKKo...Ko..',
  '...oKKbbbbbbKKo..oKo..',
  '....oKKKKKKKKKoooKo...',
  '....oKKKKKKKKKKKo.....',
  '.....oKKK..oKKKo......',
  '.....oooo..ooooo......',
  '......................',
] as const;

const behemothHover = [
  '....oo........oo......',
  '...oKKo......oKKo.....',
  '...oKpooooooKpKo......',
  '...oKKKKKKKKKKKo......',
  '..oKKKyyKKyyKKKo......',
  '..oKKKyeKKyeKKKo......',
  '..oKKKKKppKKKKKo......',
  '..wwKKKmmmmKKKww......',
  '...oKKKKKKKKKKo....o..',
  '...oKKKbbbbKKKo...oKo.',
  '..oKKKKbBBbKKKKo..oKo.',
  '..oKKKbbBBbbKKKo..oKo.',
  '..oKKKbBBBBbKKKo..Ko..',
  '..oKKKbbbbbbKKKo.oKo..',
  '...oKKbBBBBbKKo..oKo..',
  '...oKKbbbbbbKKo.oKo...',
  '....oKKKKKKKKKooKo....',
  '....oKKKKKKKKKKKo.....',
  '.....oKKK..oKKKo......',
  '.....oooo..ooooo......',
  '......................',
  '......................',
] as const;

const behemothReact = [
  '....oo........oo......',
  '...oKKo......oKKo.....',
  '...oKpooooooKpKo......',
  '...oKKKKKKKKKKKo...o..',
  '..oKKKyyKKyyKKKo..oKo.',
  '..oKKKyeKKyeKKKo..oKo.',
  '..oKKKKKppKKKKKo..Ko..',
  '..wwKKwwwwwwKKww.oKo..',
  '.oKKKKKKKKKKKKKKoKo...',
  'oKKoKKKbbbbKKKoKKo....',
  '.ooKKKKbBBbKKKKoo.....',
  '..oKKKbbBBbbKKKo......',
  '..oKKKbBBBBbKKKo......',
  '..oKKKbbbbbbKKKo......',
  '...oKKbBBBBbKKo.......',
  '...oKKbbbbbbKKo.......',
  '....oKKKKKKKKKo.......',
  '....oKKKo..oKKo.......',
  '....oooo...oooo.......',
  '......................',
  '......................',
  '......................',
] as const;

// ---------------------------------------------------------------------------
// 2. 奥勃洛莫夫 (Илья Обломов) — 冈察洛夫《奥勃洛莫夫》
//    26x22: 裹酒红金边波斯睡袍半卧深绿复古沙发 + 软拖鞋
// ---------------------------------------------------------------------------
const oblomovIdle = [
  '..........................',
  '..........................',
  '..........................',
  '......hhhhh...............',
  '.....hsssssh..............',
  '.....hsksksh..............',
  '.....hsssssh..............',
  '......ssmss...............',
  '..ooooorggroooooooo.......',
  '.oDDDDrrrrrrrrrDDDDoo.....',
  '.oDddrrrrrrrrrGrrddDo.....',
  '.oDddrrrGrrrrrGrrddDo.....',
  '.oDddrrrrGrrrGrrrddDo.....',
  '.oDddrrrrrGGGrrrrddDo.....',
  '.oDDrrrrrrrrrrrrrDDDo.....',
  '.oDDrrrrrrssssrrtDDDo.....',
  '.oDDDDDDDDDDDDDDDDDDo.....',
  '.oDDDDDDDDDDDDDDDDDDo.....',
  '..ooWWooooooooooWWoo......',
  '...oWWo........oWWo.......',
  '..........................',
  '..........................',
] as const;

const oblomovAlt = [
  '..........................',
  '..........................',
  '..........................',
  '..........................',
  '......hhhhh...............',
  '.....hsssssh..............',
  '.....hsksksh..............',
  '.....hsssssh..............',
  '..oooosggmsoooooooo.......',
  '.oDDDDrrrrrrrrrDDDDoo.....',
  '.oDddrrrrrrrrrGrrddDo.....',
  '.oDddrrrGrrrrrGrrddDo.....',
  '.oDddrrrrGrrrGrrrddDo.....',
  '.oDddrrrrrGGGrrrrddDo.....',
  '.oDDrrrrrrrrrrrrrDDDo.....',
  '.oDDrrrrrrssssrrtDDDo.....',
  '.oDDDDDDDDDDDDDDDDDDo.....',
  '.oDDDDDDDDDDDDDDDDDDo.....',
  '..ooWWooooooooooWWoo......',
  '...oWWo........oWWo.......',
  '..........................',
  '..........................',
] as const;

const oblomovHover = [
  '..........................',
  '..........................',
  '......hhhhh...............',
  '.....hsssssh..............',
  '.....hsesesh..............',
  '.....hsssssh..............',
  '......ssmss...............',
  '.....rrgggrr..............',
  '..ooorrrrrrrooooooo.......',
  '.oDDDrrrrrrrrrrDDDDoo.....',
  '.oDddrrrGrrrrrGrrddDo.....',
  '.oDddrrrrGrrrGrrrddDo.....',
  '.oDddrrrrrGGGrrrrddDo.....',
  '.oDDrrrrrrrrrrrrrDDDo.....',
  '.oDDrrrrrrrrrrrrtDDDo.....',
  '.oDDDDDDDDDDDDDDDDDDo.....',
  '.oDDDDDDDDDDDDDDDDDDo.....',
  '..ooWWooooooooooWWoo......',
  '...oWWo........oWWo.......',
  '..........................',
  '..........................',
  '..........................',
] as const;

const oblomovReact = [
  '..........................',
  '.......hhhhh..............',
  '......hsssssh.............',
  '......hsesesh.............',
  '......hsssssh.............',
  '.......ssoss..............',
  '.....rrrggrrr.............',
  '....srrrGrrrrs............',
  '..ooorrrGrrrroooooo.......',
  '.oDDDrrrGrrrrrrDDDDoo.....',
  '.oDddrrrrGGrrrrrrddDo.....',
  '.oDddrrrrrrrrrrrrddDo.....',
  '.oDddrrrrrrrrrrrrddDo.....',
  '.oDDrrrrrrrrrrrrrDDDo.....',
  '.oDDrrrrrrrrrrrrtDDDo.....',
  '.oDDDDDDDDDDDDDDDDDDo.....',
  '.oDDDDDDDDDDDDDDDDDDo.....',
  '..ooWWooooooooooWWoo......',
  '...oWWo........oWWo.......',
  '..........................',
  '..........................',
  '..........................',
] as const;

// ---------------------------------------------------------------------------
// 3. 阿卡基·巴什马奇金 (Акакий Башмачкин) — 果戈理《外套》
//    22x22: 微秃顶红鼻尖小职员、新外套毛领 + 鹅毛笔伏案抄写
// ---------------------------------------------------------------------------
const akakyIdle = [
  '......................',
  '......ssssss..........',
  '.....hssssssh.........',
  '.....hsesessh.........',
  '.....hssnnssh....q....',
  '......ssmmss....qq....',
  '....oofffffoo..qq.....',
  '...offFFFFFffoqq......',
  '...occfFFFfccsq.......',
  '..occccfffcccco.......',
  '..occcCcccCccco.......',
  '..occcCcccCccco.ppp...',
  '..occcCcccCcccopppp...',
  '..oWWWWWWWWWWWWWWWWo..',
  '..oWwwWWWWWWWWWWwwWo..',
  '...oWccCccCccCccWo....',
  '...oWcccccccccccWo....',
  '...oW..ccc..ccc.Wo....',
  '...oW..bbb..bbb.Wo....',
  '...oW..bbb..bbb.Wo....',
  '.......bbbb.bbbb......',
  '......................',
] as const;

const akakyAlt = [
  '......................',
  '......ssssss..........',
  '.....hssssssh.........',
  '.....hsesessh.........',
  '.....hssnnssh.....q...',
  '......ssmmss.....qq...',
  '....oofffffoo...qq....',
  '...offFFFFFffo.qq.....',
  '...occfFFFfccsoq......',
  '..occccfffcccco.......',
  '..occcCcccCccco.......',
  '..occcCcccCccco.ppp...',
  '..occcCcccCcccopppp...',
  '..oWWWWWWWWWWWWWWWWo..',
  '..oWwwWWWWWWWWWWwwWo..',
  '...oWccCccCccCccWo....',
  '...oWcccccccccccWo....',
  '...oW..ccc..ccc.Wo....',
  '...oW..bbb..bbb.Wo....',
  '...oW..bbb..bbb.Wo....',
  '.......bbbb.bbbb......',
  '......................',
] as const;

const akakyHover = [
  '......ssssss..........',
  '.....hssssssh.........',
  '.....hsesessh.........',
  '.....hssnnssh...q.....',
  '......ssmmss...qq.....',
  '....oofffffoo..q......',
  '...offFFFFFffos.......',
  '...occfFFFfcco........',
  '..occccfffcccco.......',
  '..occcCcccCccco.......',
  '..occcCcccCccco.......',
  '..occcCcccCccco.ppp...',
  '..occcCcccCcccopppp...',
  '..oWWWWWWWWWWWWWWWWo..',
  '..oWwwWWWWWWWWWWwwWo..',
  '...oWccCccCccCccWo....',
  '...oWcccccccccccWo....',
  '...oW..ccc..ccc.Wo....',
  '...oW..bbb..bbb.Wo....',
  '...oW..bbb..bbb.Wo....',
  '.......bbbb.bbbb......',
  '......................',
] as const;

const akakyReact = [
  '......ssssss..........',
  '.....hssssssh....q....',
  '.....hsesessh...qq....',
  '.....hssnnssh...q.....',
  '......swwwws..........',
  '...ooofffffooo........',
  '..offFFFFFFFffo.......',
  '..osffFFFFFffso.......',
  '..oocccfffcccoo.......',
  '..occcCcccCccco.......',
  '..occcCcccCccco.......',
  '..occcCcccCccco.ppp...',
  '..occcCcccCcccopppp...',
  '..oWWWWWWWWWWWWWWWWo..',
  '..oWwwWWWWWWWWWWwwWo..',
  '...oWccCccCccCccWo....',
  '...oWcccccccccccWo....',
  '...oW..ccc..ccc.Wo....',
  '...oW..bbb..bbb.Wo....',
  '...oW..bbb..bbb.Wo....',
  '.......bbbb.bbbb......',
  '......................',
] as const;

// ---------------------------------------------------------------------------
// 4. 塔季扬娜 (Татьяна Ларина) — 普希金《叶甫盖尼·奥涅金》
//    22x22: 深褐挽发 + 浅玉青长裙(1px深描边防浅底融色) + 执羽写信
// ---------------------------------------------------------------------------
const tatianaIdle = [
  '......................',
  '......hhhhhh..........',
  '.....hhhhhhhh.........',
  '....hhsssssshh........',
  '....hhsesseshh........',
  '....hhsssssshh........',
  '.....hhssmsnh.........',
  '......osssso....q.....',
  '....ooddddddoo.qq.....',
  '...odddDDDDdddoq......',
  '...odddDDDDddds.......',
  '...odddDDDDdddo.ppp...',
  '..oodddDDDDdddooppp...',
  '..oddddDDDDddddo......',
  '..oddddDDDDddddo......',
  '..oddddDDDDddddo......',
  '..oddddDDDDddddo......',
  '..oddddDDDDddddo......',
  '..oddddDDDDddddo......',
  '...oooooooooooo.......',
  '.....bbb..bbb.........',
  '......................',
] as const;

const tatianaAlt = [
  '......................',
  '......hhhhhh..........',
  '.....hhhhhhhh.........',
  '....hhsssssshh........',
  '....hhskssskhh........',
  '....hhsssssshh........',
  '.....hhssmsnh.........',
  '......osssso.....q....',
  '....ooddddddoo..qq....',
  '...odddDDDDdddo.q.....',
  '...odddDDDDddds.......',
  '...odddDDDDdddo.ppp...',
  '..oodddDDDDdddooppp...',
  '..oddddDDDDddddo......',
  '..oddddDDDDddddo......',
  '..oddddDDDDddddo......',
  '..oddddDDDDddddo......',
  '..oddddDDDDddddo......',
  '..oddddDDDDddddo......',
  '...oooooooooooo.......',
  '.....bbb..bbb.........',
  '......................',
] as const;

const tatianaHover = [
  '......hhhhhh..........',
  '.....hhhhhhhh.........',
  '....hhsssssshh........',
  '....hhsesseshh........',
  '....hhsssssshh........',
  '.....hhssmsnh.........',
  '......osssso...q......',
  '....ooddddddooqq......',
  '...odddDDDDddds.......',
  '...odddDDDDdddo.......',
  '...odddDDDDdddo.......',
  '..oodddDDDDdddo.ppp...',
  '..oddddDDDDddddoppp...',
  '..oddddDDDDddddo......',
  '..oddddDDDDddddo......',
  '..oddddDDDDddddo......',
  '..oddddDDDDddddo......',
  '..oddddDDDDddddo......',
  '..oddddDDDDddddo......',
  '...oooooooooooo.......',
  '.....bbb..bbb.........',
  '......................',
] as const;

const tatianaReact = [
  '......hhhhhh..........',
  '.....hhhhhhhh.........',
  '....hhsssssshh........',
  '....hhsesseshh........',
  '....hhsssssshh...ppp..',
  '.....hhssmsnh...pPPp..',
  '......osssso....pppp..',
  '....ooddddddoo..s.....',
  '...odddDDDDdddos......',
  '...odddDDDDdddo.......',
  '...odddDDDDdddo.......',
  '..oodddDDDDdddo.......',
  '..oddddDDDDddddo......',
  '..oddddDDDDddddo......',
  '..oddddDDDDddddo......',
  '..oddddDDDDddddo......',
  '..oddddDDDDddddo......',
  '..oddddDDDDddddo......',
  '..oddddDDDDddddo......',
  '...oooooooooooo.......',
  '.....bbb..bbb.........',
  '......................',
] as const;

// ---------------------------------------------------------------------------
// 5. 契诃夫 · 樱桃园茶席 (Антон Чехов · «Вишнёвый сад»)
//    22x22: 夹鼻眼镜 + 山羊胡 + 亚麻夏装黑领结 + 银托玻璃红茶杯
// ---------------------------------------------------------------------------
const chekhovIdle = [
  '......................',
  '......hhhhhh..........',
  '.....hhhhhhhh.........',
  '....hhsssssshh........',
  '....hGseGseGhh........',
  '....hhsssssshh........',
  '.....hhbbbbhh.........',
  '......hbbbbh..........',
  '.....oowkkwoo.........',
  '...oolllwwllloo.......',
  '..olllLLkkLLlllo......',
  '..olllLLllLLlllo..gg..',
  '..olllLLllLLlllo.gTTg.',
  '..osllLLllLLlls..gmmg.',
  '...oolLLllLLloo..mmmm.',
  '....olLLllLLlo........',
  '....ollllllllo........',
  '....olll..lllo........',
  '....oddd..dddo........',
  '....oddd..dddo........',
  '...ooddd..dddoo.......',
  '......................',
] as const;

const chekhovAlt = [
  '......................',
  '......hhhhhh..........',
  '.....hhhhhhhh.........',
  '....hhsssssshh........',
  '....hGskGskGhh........',
  '....hhsssssshh........',
  '.....hhbbbbhh.........',
  '......hbbbbh..........',
  '.....oowkkwoo.........',
  '...oolllwwllloo.......',
  '..olllLLkkLLlllo......',
  '..olllLLllLLlllo..gg..',
  '..olllLLllLLlllo.gTTg.',
  '..osllLLllLLlls..gmmg.',
  '...oolLLllLLloo..mmmm.',
  '....olLLllLLlo........',
  '....ollllllllo........',
  '....olll..lllo........',
  '....oddd..dddo........',
  '....oddd..dddo........',
  '...ooddd..dddoo.......',
  '......................',
] as const;

const chekhovHover = [
  '......hhhhhh..........',
  '.....hhhhhhhh.........',
  '....hhsssssshh........',
  '....hGweGweGhh........',
  '....hhsssssshh........',
  '.....hhbbbbhh.........',
  '......hbbbbh..........',
  '.....oowkkwoo.........',
  '...oolllwwllloo.......',
  '..olllLLkkLLlllo..gg..',
  '..olllLLllLLlllo.gTTg.',
  '..osllLLllLLllls.gmmg.',
  '...oolLLllLLloo..mmmm.',
  '....olLLllLLlo........',
  '....ollllllllo........',
  '....olll..lllo........',
  '....oddd..dddo........',
  '....oddd..dddo........',
  '...ooddd..dddoo.......',
  '......................',
  '......................',
  '......................',
] as const;

const chekhovReact = [
  '......hhhhhh..........',
  '.....hhhhhhhh.........',
  '....hhsssssshh....gg..',
  '....hGweGweGhh...gTTg.',
  '....hhsssssshh...gmmg.',
  '.....hhbbbbhh....mmmm.',
  '......hbbbbh.....s....',
  '.....oowkkwoo...s.....',
  '...oolllwwlllooo......',
  '..olllLLkkLLlllo......',
  '..olllLLllLLlllo......',
  '..osllLLllLLlllo......',
  '...oolLLllLLloo.......',
  '....olLLllLLlo........',
  '....ollllllllo........',
  '....olll..lllo........',
  '....oddd..dddo........',
  '....oddd..dddo........',
  '...ooddd..dddoo.......',
  '......................',
  '......................',
  '......................',
] as const;

export const RAIL_COMPANIONS: readonly RailCompanionSpec[] = [
  {
    id: 'behemoth',
    nameZh: '黑猫河马',
    nameRu: 'Кот Бегемот',
    authorZh: '布尔加科夫',
    workZh: '《大师和玛格丽特》',
    actionHintZh: '点我修煤油炉',
    ambient: 'primus_sparks',
    stageBgDark: '#111614',
    stageBgLight: '#ece6da',
    floorDark: '#1c2421',
    floorLight: '#ddd5c5',
    accent: '#e8a23e',
    anchorX: 28,
    floorY: 48,
    palette: {
      o: '#56615d',
      K: '#1d2221',
      p: '#c97d82',
      g: '#d7a93c',
      y: '#ffe066',
      e: '#111413',
      m: '#76827d',
      w: '#d6dfd9',
      b: '#9c6c2d',
      B: '#d9a44b',
    },
    frameIdle: behemothIdle,
    frameAlt: behemothAlt,
    frameHover: behemothHover,
    frameReact: behemothReact,
    altCycleMs: 420,
    continuousAlt: true,
    quotes: [
      {
        ru: '«Не шалю, никого не трогаю, починяю примус…»',
        zh: '我不捣乱，不惹任何人，只是在修煤油炉……',
      },
      {
        ru: '«Кот — древнее и неприкосновенное животное.»',
        zh: '猫是古老而神圣不可侵犯的动物。',
      },
      {
        ru: '«Это — чистый спирт!»',
        zh: '这可是纯酒精！',
      },
    ],
  },
  {
    id: 'oblomov',
    nameZh: '奥勃洛莫夫',
    nameRu: 'Илья Обломов',
    authorZh: '冈察洛夫',
    workZh: '《奥勃洛莫夫》',
    actionHintZh: '点我叫醒他',
    ambient: 'afternoon_motes',
    stageBgDark: '#151513',
    stageBgLight: '#efe9dc',
    floorDark: '#23201c',
    floorLight: '#dfd6c5',
    accent: '#c87d4b',
    anchorX: 24,
    floorY: 49,
    palette: {
      o: '#424943',
      h: '#6e4e35',
      s: '#ebd0b8',
      k: '#7c624d',
      e: '#251e18',
      m: '#ba7e6e',
      r: '#8a3539',
      g: '#d9a648',
      G: '#c9933c',
      D: '#254a3f',
      d: '#356657',
      t: '#a97b50',
      W: '#5c4028',
    },
    frameIdle: oblomovIdle,
    frameAlt: oblomovAlt,
    frameHover: oblomovHover,
    frameReact: oblomovReact,
    altCycleMs: 1100,
    continuousAlt: true,
    quotes: [
      {
        ru: '«Да что: жизнь трогает!»',
        zh: '还能怎么着：生活又来打扰我了！',
      },
      {
        ru: '«Халат мягок, гибок; тело не чувствует его на себе.»',
        zh: '睡袍柔软宽舒，穿在身上浑然不觉。',
      },
      {
        ru: '«Трогает, нет покоя!»',
        zh: '老来招惹人，真不得安生！',
      },
    ],
  },
  {
    id: 'akaky',
    nameZh: '阿卡基',
    nameRu: 'Акакий Башмачкин',
    authorZh: '果戈理',
    workZh: '《外套》',
    actionHintZh: '点我一起抄词',
    ambient: 'petersburg_blizzard',
    stageBgDark: '#11161c',
    stageBgLight: '#e6ebf0',
    floorDark: '#1d252e',
    floorLight: '#d3dce4',
    accent: '#7ea8cf',
    anchorX: 29,
    floorY: 49,
    palette: {
      o: '#3c434a',
      h: '#6e645c',
      s: '#ebd1be',
      e: '#1d2228',
      n: '#d67b72',
      m: '#a86b64',
      w: '#f4efe4',
      f: '#8a7662',
      F: '#b9a38c',
      c: '#525b56',
      C: '#3c4540',
      q: '#f3f1ea',
      p: '#f6f0e1',
      W: '#6d4e34',
      b: '#2b2522',
    },
    frameIdle: akakyIdle,
    frameAlt: akakyAlt,
    frameHover: akakyHover,
    frameReact: akakyReact,
    altCycleMs: 360,
    continuousAlt: true,
    quotes: [
      {
        ru: '«Нет, лучше дайте я перепишу что-нибудь.»',
        zh: '不，还是给我点东西抄写吧。',
      },
      {
        ru: '«Оставьте меня, зачем вы меня обижаете?»',
        zh: '别欺负我，你们为什么要这样待我？',
      },
      {
        ru: '«Некоторые буквы у него были фавориты.»',
        zh: '有几个字母是他格外偏爱的宠儿。',
      },
    ],
  },
  {
    id: 'tatiana',
    nameZh: '塔季扬娜',
    nameRu: 'Татьяна Ларина',
    authorZh: '普希金',
    workZh: '《叶甫盖尼·奥涅金》',
    actionHintZh: '点我寄出信笺',
    ambient: 'winter_candlelight',
    stageBgDark: '#12161d',
    stageBgLight: '#e8edf2',
    floorDark: '#1e2530',
    floorLight: '#d7dfe8',
    accent: '#91b8d8',
    anchorX: 28,
    floorY: 49,
    palette: {
      o: '#4f5d66',
      h: '#4a3228',
      s: '#f1d6c1',
      e: '#1e2129',
      k: '#9c7d6b',
      m: '#c97b7b',
      n: '#b76c6c',
      d: '#86a69e',
      D: '#b9d1ca',
      q: '#f7f3e8',
      p: '#f6f0e2',
      P: '#c58f65',
      b: '#392c27',
    },
    frameIdle: tatianaIdle,
    frameAlt: tatianaAlt,
    frameHover: tatianaHover,
    frameReact: tatianaReact,
    altCycleMs: 1800,
    continuousAlt: false,
    quotes: [
      {
        ru: '«Я к вам пишу — чего же боле?»',
        zh: '我给您写信——还能说些什么呢？',
      },
      {
        ru: '«Татьяна любила русскую зиму…»',
        zh: '塔季扬娜热爱俄罗斯的冬天……',
      },
      {
        ru: '«А счастье было так возможно, так близко…»',
        zh: '而幸福曾经那样可能，那样近在咫尺……',
      },
    ],
  },
  {
    id: 'chekhov',
    nameZh: '契诃夫',
    nameRu: 'Антон Чехов',
    authorZh: '契诃夫',
    workZh: '《樱桃园》',
    actionHintZh: '点我共饮红茶',
    ambient: 'cherry_petals',
    stageBgDark: '#151817',
    stageBgLight: '#f1ece4',
    floorDark: '#232825',
    floorLight: '#e1d8cb',
    accent: '#e09ca8',
    anchorX: 28,
    floorY: 49,
    palette: {
      o: '#5c6360',
      h: '#574336',
      s: '#ebd2be',
      e: '#1f2321',
      k: '#2a2e2c',
      G: '#9db8be',
      w: '#ffffff',
      b: '#4c3a2e',
      l: '#a5aba6',
      L: '#d4dad5',
      d: '#3e4442',
      g: '#d7e6ea',
      T: '#b5542c',
      m: '#9da5a8',
    },
    frameIdle: chekhovIdle,
    frameAlt: chekhovAlt,
    frameHover: chekhovHover,
    frameReact: chekhovReact,
    altCycleMs: 1650,
    continuousAlt: false,
    quotes: [
      {
        ru: '«Вся Россия — наш сад.»',
        zh: '整个俄罗斯都是我们的花园。',
      },
      {
        ru: '«О мой милый, мой нежный, прекрасный сад!»',
        zh: '啊，我亲爱的、温柔的、美丽的花园！',
      },
      {
        ru: '«Земля велика и прекрасна…»',
        zh: '大地辽阔而又美好……',
      },
    ],
  },
];

export function getRailCompanion(id: string | null | undefined): RailCompanionSpec {
  return RAIL_COMPANIONS.find((c) => c.id === id) ?? RAIL_COMPANIONS[0];
}
