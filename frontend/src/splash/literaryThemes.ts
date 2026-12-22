export type LiteraryThemeId =
  | 'dostoevsky'
  | 'pushkin'
  | 'tolstoy'
  | 'bulgakov'
  | 'chekhov'
  | 'sholokhov';

export type AmbientEffectKind =
  | 'kerosene_lamp'
  | 'snowflakes'
  | 'autumn_motes'
  | 'golden_sparks'
  | 'sweat_drop'
  | 'don_river_smoke';

export interface PixelSpriteSpec {
  id: string;
  nameZh: string;
  role: 'author' | 'character';
  /** Anchor offset relative to stage baseline (bottom-aligned) */
  x: number;
  yOffset?: number;
  /** Phase offset in ms so characters do not breathe/blink in lockstep */
  phaseOffsetMs: number;
  /** Palette mapping single-char keys to hex colors ('.' is transparent) */
  palette: Record<string, string>;
  /** Frame 0: eyes open / neutral */
  frameA: readonly string[];
  /** Optional Frame 1: subtle blink or secondary motion (tail wag / arm / eyes closed) */
  frameB?: readonly string[];
  /** Blink interval in ms (0 disables automatic blink frame swap) */
  blinkIntervalMs?: number;
  /** Whether frameB is a continuous rhythmic animation (e.g. tail wag) instead of brief blink */
  continuousAltFrame?: boolean;
}

export interface LiteraryTheme {
  id: LiteraryThemeId;
  authorZh: string;
  workTitleZh: string;
  castZh: string;
  quoteZh: string;
  quoteRu: string;
  effect: AmbientEffectKind;
  accentColor: string;
  groundTint: string;
  sprites: readonly PixelSpriteSpec[];
}

/**
 * Helper to create a blink frame by replacing eye marker characters ('e' -> skin)
 * when a sprite uses standard 'e' for eyes and 's' for skin.
 */
function withClosedEyes(rows: readonly string[], eyeChar = 'e', lidChar = 'k'): string[] {
  return rows.map((row) => row.split(eyeChar).join(lidChar));
}

// ---------------------------------------------------------------------------
// 1. 陀思妥耶夫斯基 + 拉斯科尔尼科夫 & 索尼娅 (煤油灯火苗微动)
// ---------------------------------------------------------------------------
const raskolnikovFrameA = [
  '.....hhhhhh.......',
  '....hhhhhhhh......',
  '....hHHHHHHh......',
  '...hhhhhhhhhh.....',
  '....dddddddd......',
  '....dssssssd......',
  '....dsessesd......',
  '....dssssssd......',
  '.....ssmmss.......',
  '.....wssssw.......',
  '...gggwggwggg.....',
  '..gggggggggggg....',
  '..ggGggggggGgg....',
  '..ggGggggggGgg....',
  '..ggGggggggGgg....',
  '..ggGggggggGgg....',
  '...sggggggggs.....',
  '...sggggggggs.....',
  '....gggggggg......',
  '....ggg..ggg......',
  '....bbb..bbb......',
  '....bbb..bbb......',
  '...bbbb..bbbb.....',
];

const dostoevskyFrameA = [
  '.....ssssss.......',
  '....dssssssd......',
  '...ddssssssdd.....',
  '...ddssssssdd.....',
  '...dseskkseSd.....',
  '...dssssssssd.....',
  '...ddbbssbbdd.....',
  '...ddbbbbbbdd.....',
  '....dbbbbbbd......',
  '.....dbbbbd.......',
  '...ccwbbbbwcc.....',
  '..ccccwbbwcccc....',
  '..ccCccccccCcc....',
  '..ccCccccccCcc....',
  '..ccCccccccCcc....',
  '..ccCccccccCcs....',
  '...sccccccccs.....',
  '...scccccccc......',
  '....cccccccc......',
  '....ccc..ccc......',
  '....ddd..ddd......',
  '....ddd..ddd......',
  '...dddd..dddd.....',
];

const sonyaFrameA = [
  '.....yyyyyy.......',
  '....yyyyyyyy......',
  '...yyhhhhhhyy.....',
  '...yyhsssshyy.....',
  '...yysessesyy.....',
  '...yyssssssyy.....',
  '...yyyssmsyyy.....',
  '...yyyyyyyyyy.....',
  '..yyyyyyyyyyyy....',
  '..yyYyyyyyyYyy....',
  '..yyYyyyyyyYyy....',
  '...yyaaaaaayy.....',
  '...ysaaaaaasy.....',
  '...ssaaaaaass.....',
  '....aaaaaaaa......',
  '....aaAaaAaa......',
  '....aaaaaaaa......',
  '....aaaaaaaa......',
  '...aaaaaaaaaa.....',
  '...aaaaaaaaaa.....',
  '....ddd..ddd......',
  '....ddd..ddd......',
];

// ---------------------------------------------------------------------------
// 2. 普希金 + 奥涅金 & 塔季扬娜 (飘落像素雪花)
// ---------------------------------------------------------------------------
const oneginFrameA = [
  '.....kkkkkk.......',
  '.....kKKKKk.......',
  '.....kkkkkk.......',
  '.....kkkkkk.......',
  '...kkkkkkkkkk.....',
  '....dssssssd......',
  '....dsessesd......',
  '....dssssssd......',
  '.....ssmmss.......',
  '....nwsssswn......',
  '..nnnwwnnwwnnn....',
  '..nnrnnnnnnrnn....',
  '..nnrnnnnnnrnn.t..',
  '..nnrnnnnnnrnn.t..',
  '..nnrnnnnnnrns.t..',
  '...snnnnnnnns..t..',
  '....nnnnnnnn...t..',
  '....nnn..nnn...t..',
  '....nnn..nnn...t..',
  '....kkk..kkk...t..',
  '....kkk..kkk...t..',
  '...kkkk..kkkk..t..',
];

const pushkinFrameA = [
  '...dd.dddd.dd.....',
  '..dddddddddddd....',
  '..dddssssssddd....',
  '..ddssessesddd....',
  '..ddssssssssdd....',
  '..dddssmmssddd....',
  '...dddssssddd.....',
  '....ddwwwwdd......',
  '...ggwwwwwwgg.....',
  '..gggggwwggggg....',
  '..ggGggggggGgg....',
  '..ggGggggggGgg....',
  '..ggGggggggGgg....',
  '..ggGggggggGgs.q..',
  '...sggggggggsq....',
  '...sggggggggs.....',
  '....gggggggg......',
  '....ggg..ggg......',
  '....kkk..kkk......',
  '....kkk..kkk......',
  '...kkkk..kkkk.....',
];

const tatyanaFrameA = [
  '......dddd........',
  '.....dddddd.......',
  '....ddssssdd......',
  '....dssssssd......',
  '....dsessesd......',
  '....dssssssd......',
  '.....ssmmss.......',
  '.....pssssp.......',
  '....pppppppp......',
  '...ppPppppPpp.....',
  '...ppPppppPpp.....',
  '...spppwwppps.....',
  '...spppwwppps.....',
  '....pppppppp......',
  '...pppPppPppp.....',
  '...pppppppppp.....',
  '..pppppppppppp....',
  '..ppPppppppPpp....',
  '..pppppppppppp....',
  '....ppp..ppp......',
  '....ddd..ddd......',
];

// ---------------------------------------------------------------------------
// 3. 列夫·托尔斯泰 + 安娜·卡列尼娜 & 皮埃尔
// ---------------------------------------------------------------------------
const annaFrameA = [
  '......rkkk........',
  '.....kkkkkk.......',
  '....kkkkkkkk......',
  '....dssssssd......',
  '....dsessesd......',
  '....dssssssd......',
  '.....ssmmss.......',
  '.....kwwwwk.......',
  '....kkkkkkkk......',
  '...kkKkkkkKkk.....',
  '...kkKkkkkKkk.....',
  '...skkkkkkkks.....',
  '...skkkkkkkks.....',
  '....kkkkkkkk......',
  '...kkkKkkKkkk.....',
  '...kkkkkkkkkk.....',
  '..kkkkkkkkkkkk....',
  '..kkKkkkkkkKkk....',
  '..kkkkkkkkkkkk....',
  '....kkk..kkk......',
  '....ddd..ddd......',
];

const tolstoyFrameA = [
  '.....wwwwww.......',
  '....wwssssww......',
  '...wwssssssww.....',
  '...wsessessww.....',
  '...wssssssssw.....',
  '...wwwwsswwww.....',
  '...wwwwwwwwww.....',
  '...wWwwwwwwWw.....',
  '....wwwwwwww......',
  '...llwwwwwwll.....',
  '..llllwwwwllll....',
  '..llLllwwllLll....',
  '..llLllllllLll....',
  '..bbbbbbbbbbbb....',
  '..llLllllllLll....',
  '...slllllllls.....',
  '...slllllllls.....',
  '....llllllll......',
  '....lll..lll......',
  '....kkk..kkk......',
  '....kkk..kkk......',
  '...kkkk..kkkk.....',
];

const pierreFrameA = [
  '.....dddddd.......',
  '....dddddddd......',
  '....dssssssd......',
  '....dggegggd......',
  '....dgeggegd......',
  '....dssssssd......',
  '.....ssmmss.......',
  '....bwsssswb......',
  '...bbbwwwwbbb.....',
  '..bbbbvwwvbbbb....',
  '..bbBvvVVvvBbb....',
  '..bbBvvVVvvBbb....',
  '..bbBvvvvvvBbb....',
  '..bbBvvvvvvBbb....',
  '...sbbbbbbbbs.....',
  '...sbbbbbbbbs.....',
  '....bbbbbbbb......',
  '....bbb..bbb......',
  '....ddd..ddd......',
  '....ddd..ddd......',
  '...dddd..dddd.....',
];

// ---------------------------------------------------------------------------
// 4. 布尔加科夫 + 黑猫河马 & 玛格丽特 (金色像素火星飘浮)
// ---------------------------------------------------------------------------
const behemothFrameA = [
  '....kk....kk......',
  '...kkk....kkk.....',
  '...kkkkkkkkkk.....',
  '..kkkkkkkkkkkk....',
  '..kkYYkkkkYYkk....',
  '..kkYekkkkYekk....',
  '..kkkkkkkkkkkk....',
  '...kkkppkkkkk.....',
  '....kkkkkkkk......',
  '...kkrrkrrkkk.....',
  '..kkkkrrrkkkkk....',
  '..kkkkkkkkkkkk....',
  '..kkkkkkkkkkkk..k.',
  '..kkkkkkkkkkkk..k.',
  '..kkkkkkkkkkkk.kk.',
  '...kkkkkkkkkk.kk..',
  '...kkkkkkkkkkkk...',
  '....kkkkkkkkk.....',
  '....kkk..kkk......',
  '...kkkk..kkkk.....',
];

const behemothFrameB = [
  '....kk....kk......',
  '...kkk....kkk.....',
  '...kkkkkkkkkk.....',
  '..kkkkkkkkkkkk....',
  '..kkYYkkkkYYkk....',
  '..kkYekkkkYekk....',
  '..kkkkkkkkkkkk....',
  '...kkkppkkkkk.....',
  '....kkkkkkkk......',
  '...kkrrkrrkkk.....',
  '..kkkkrrrkkkkk....',
  '..kkkkkkkkkkkk.k..',
  '..kkkkkkkkkkkk.k..',
  '..kkkkkkkkkkkkkk..',
  '..kkkkkkkkkkkkk...',
  '...kkkkkkkkkkk....',
  '...kkkkkkkkkk.....',
  '....kkkkkkkk......',
  '....kkk..kkk......',
  '...kkkk..kkkk.....',
];

const bulgakovFrameA = [
  '.....hhhhhh.......',
  '....hhhHhhhh......',
  '...hhhsssshhh.....',
  '...hhsssssshh.....',
  '...hsessesshh.....',
  '...hsssssssshh....',
  '....sssmmsss......',
  '....bwsssswb......',
  '...bbbwwwwbbb.....',
  '..bbbbwttwbbbb....',
  '..bbBbbttbbBbb....',
  '..bbBbbbbbbBbb....',
  '..bbBbbbbbbBbs....',
  '..bbBbbbbbbBww....',
  '...sbbbbbbbbww....',
  '...sbbbbbbbbw.....',
  '....bbbbbbbb......',
  '....bbb..bbb......',
  '....ddd..ddd......',
  '....ddd..ddd......',
  '...dddd..dddd.....',
];

const margaritaFrameA = [
  '.....rrrrrr.......',
  '....rrrrrrrr......',
  '...rrssssssrr.....',
  '...rrsessessr.....',
  '...rrssssssrr.....',
  '...rrssmmssrr.....',
  '....rrssssrr......',
  '.....vssssv.......',
  '....vvvvvvvv......',
  '...vvVvvvvVvv.....',
  '...vvVvvvvVvy.....',
  '...svvvvvvvyy.....',
  '...svvvvvvyyy.....',
  '....vvvvvvvy......',
  '...vvvVvvVvvv.....',
  '...vvvvvvvvvv.....',
  '..vvvvvvvvvvvv....',
  '..vvVvvvvvvVvv....',
  '..vvvvvvvvvvvv....',
  '....vvv..vvv......',
  '....ddd..ddd......',
];

// ---------------------------------------------------------------------------
// 5. 契诃夫 + 警官奥楚蔑洛夫 & 白色小灵缇 (警官冒像素汗滴)
// ---------------------------------------------------------------------------
const ochumelovFrameA = [
  '....gggggggg......',
  '...gggggggggg.....',
  '...gkkkkkkkkk.....',
  '....dssssssd......',
  '....dsessesd......',
  '....dssssssd......',
  '....dsmmmmsd......',
  '.....ssssss.......',
  '..yyggggggggyy....',
  '..gggggyyggggg....',
  '..ggGggggggGgg....',
  '..ggGggggggGgg....',
  '..ggGggggggGgg....',
  '..ggGggggggGgs....',
  '...sggggggggp.....',
  '...sgggggggppp....',
  '....gggggggppp....',
  '....ggg..ggg......',
  '....kkk..kkk......',
  '....kkk..kkk......',
  '...kkkk..kkkk.....',
];

const chekhovFrameA = [
  '.....dddddd.......',
  '....dddddddd......',
  '...ddssssssdd.....',
  '...dggseggsdd.....',
  '...dgeggegsdd.....',
  '...dssssssddd.....',
  '....dssmmssd......',
  '.....dbbbbd.......',
  '...ccwsssswcc.....',
  '..ccccwwwwcccc....',
  '..ccCccggccCcc....',
  '..ccCccccccCcc....',
  '..ccCccccccCcc....',
  '..ccCccccccCcc....',
  '...sccccccccs.....',
  '...sccccccccs.....',
  '....cccccccc......',
  '....ccc..ccc......',
  '....ddd..ddd......',
  '....ddd..ddd......',
  '...dddd..dddd.....',
];

const greyhoundFrameA = [
  '..................',
  '..................',
  '..................',
  '..................',
  '..................',
  '..................',
  '..................',
  '.....WW...........',
  '....WwwW..........',
  '...kwwwwW.........',
  '....wwewW.........',
  '.....WWWWWWWWW..W.',
  '.....WwwwwwwwwW.W.',
  '.....WwwwwwwwwWW..',
  '.....WWWWWWWWWW...',
  '......wW....wW....',
  '......wW....wW....',
  '......wW....wW....',
  '.....WWW...WWW....',
];

const greyhoundFrameB = [
  '..................',
  '..................',
  '..................',
  '..................',
  '..................',
  '..................',
  '..................',
  '.....WW...........',
  '....WwwW..........',
  '...kwwwwW.........',
  '....wwewW.........',
  '.....WWWWWWWWW.W..',
  '.....WwwwwwwwwWW..',
  '.....WwwwwwwwwW...',
  '.....WWWWWWWWWW...',
  '......wW....wW....',
  '......wW....wW....',
  '......wW....wW....',
  '.....WWW...WWW....',
];

// ---------------------------------------------------------------------------
// 6. 肖洛霍夫 + 格里高利 & 阿克西妮娅 (顿河像素水波微动、烟斗轻烟)
// ---------------------------------------------------------------------------
const grigoryFrameA = [
  '....kkkkkkkk......',
  '...kkKkkkkKkk.....',
  '...kkkkkkkkkk.....',
  '....ddsssssd......',
  '....dsessesd......',
  '....dssssssd......',
  '....dsmmmmsd......',
  '.....ssssss.......',
  '...ccsssssscc.....',
  '..cccccssccccc....',
  '..ccCccccccCcc....',
  '..ccCccccccCcc....',
  '..bbbbbbbbbbbb....',
  '..ccCccccccCcc....',
  '...sccccccccs.....',
  '...sccccccccs.....',
  '....nrnnnnrn......',
  '....nrn..nrn......',
  '....nrn..nrn......',
  '....kkk..kkk......',
  '...kkkk..kkkk.....',
];

const sholokhovFrameA = [
  '.....hhhhhh.......',
  '....hhhhhhhh......',
  '...hhsssssshh.....',
  '...hsessesshh.....',
  '...hsssssssshh....',
  '....ssmmmmss......',
  '.....ssssssp......',
  '....kssssskpp.....',
  '...kkkkkkkkkk.....',
  '..kkKkkkkkkKkk....',
  '..kkKkkkkkkKkk....',
  '..kkKkkkkkkKkk....',
  '..bbbbbbbbbbbb....',
  '..kkKkkkkkkKkk....',
  '...skkkkkkkks.....',
  '...skkkkkkkks.....',
  '....kkkkkkkk......',
  '....kkk..kkk......',
  '....ddd..ddd......',
  '....ddd..ddd......',
  '...dddd..dddd.....',
];

const aksinyaFrameA = [
  '.....rrrrrr.......',
  '....rrYrrYrr......',
  '...rrssssssrr.....',
  '...rrsessessr.....',
  '...rrssssssrr.....',
  '...rrssmmssrr.....',
  '...rrrssssrrr.....',
  '...rrwwwwwwrr.....',
  '..wwwrwwwwrwww....',
  '..wwWwwwwwwWww....',
  '..wwWwwwwwwWww....',
  '...swwwwwwwws.....',
  '...sbbbbbbbbs.....',
  '....bbbbbbbb......',
  '...bbbBbbBbbb.....',
  '...bbbbbbbbbb.....',
  '..bbbbbbbbbbbb....',
  '..bbBbbbbbbBbb....',
  '..bbbbbbbbbbbb....',
  '....ddd..ddd......',
  '....ddd..ddd......',
];

export const LITERARY_THEMES: readonly LiteraryTheme[] = [
  {
    id: 'dostoevsky',
    authorZh: '陀思妥耶夫斯基',
    workTitleZh: '《罪与罚》',
    castZh: '拉斯科尔尼科夫 · 索尼娅',
    quoteZh: '我不是向你下跪，我是向全人类的苦难下跪。',
    quoteRu: 'Я не тебе поклонился, я всему страданию человеческому поклонился.',
    effect: 'kerosene_lamp',
    accentColor: '#d98a2b',
    groundTint: '#e3e8e4',
    sprites: [
      {
        id: 'raskolnikov',
        nameZh: '拉斯科尔尼科夫',
        role: 'character',
        x: 24,
        phaseOffsetMs: 140,
        palette: {
          h: '#2c3330', H: '#444e49', d: '#3b2e26', s: '#f0cdb0',
          e: '#1d2422', k: '#c79c7d', m: '#b57b66', w: '#e7e4d8',
          g: '#2e463a', G: '#21342b', b: '#25211f',
        },
        frameA: raskolnikovFrameA,
        frameB: withClosedEyes(raskolnikovFrameA, 'e', 'k'),
        blinkIntervalMs: 1800,
      },
      {
        id: 'dostoevsky',
        nameZh: '陀思妥耶夫斯基',
        role: 'author',
        x: 59,
        phaseOffsetMs: 0,
        palette: {
          s: '#efc9aa', S: '#d9b08e', d: '#4f3829', e: '#1d2422',
          k: '#c79c7d', b: '#5f4331', w: '#f2f0e6', c: '#2f2926',
          C: '#1f1b19',
        },
        frameA: dostoevskyFrameA,
        frameB: withClosedEyes(dostoevskyFrameA, 'e', 'k'),
        blinkIntervalMs: 1500,
      },
      {
        id: 'sonya',
        nameZh: '索尼娅',
        role: 'character',
        x: 94,
        phaseOffsetMs: 280,
        palette: {
          y: '#d9bc7a', Y: '#b99b5b', h: '#78573a', s: '#f5d7be',
          e: '#1e2826', k: '#d3ad90', m: '#c48175', a: '#687370',
          A: '#505b58', d: '#352e2b',
        },
        frameA: sonyaFrameA,
        frameB: withClosedEyes(sonyaFrameA, 'e', 'k'),
        blinkIntervalMs: 1650,
      },
    ],
  },
  {
    id: 'pushkin',
    authorZh: '普希金',
    workTitleZh: '《叶甫盖尼·奥涅金》',
    castZh: '奥涅金 · 塔季扬娜',
    quoteZh: '我给您写信——夫复何言？我还能再说些什么呢？',
    quoteRu: 'Я к вам пишу — чего же боле? Что я могу ещё сказать?',
    effect: 'snowflakes',
    accentColor: '#6ea2bd',
    groundTint: '#e3ebee',
    sprites: [
      {
        id: 'onegin',
        nameZh: '奥涅金',
        role: 'character',
        x: 24,
        phaseOffsetMs: 120,
        palette: {
          k: '#1c2128', K: '#3b434f', d: '#3c2c22', s: '#f3d2b8',
          e: '#192228', m: '#b57b6c', w: '#f6f7f2', n: '#24354c',
          r: '#8b2f35', t: '#5c4632',
        },
        frameA: oneginFrameA,
        frameB: withClosedEyes(oneginFrameA, 'e', 's'),
        blinkIntervalMs: 1700,
      },
      {
        id: 'pushkin',
        nameZh: '普希金',
        role: 'author',
        x: 59,
        phaseOffsetMs: 0,
        palette: {
          d: '#2c221d', s: '#ecc5a4', e: '#1d2422', k: '#c49877',
          m: '#b37563', w: '#f7f8f4', g: '#14493b', G: '#0c3329',
          q: '#e6e8df',
        },
        frameA: pushkinFrameA,
        frameB: withClosedEyes(pushkinFrameA, 'e', 'k'),
        blinkIntervalMs: 1450,
      },
      {
        id: 'tatyana',
        nameZh: '塔季扬娜',
        role: 'character',
        x: 94,
        phaseOffsetMs: 260,
        palette: {
          d: '#463125', s: '#f7dac2', e: '#1e2826', k: '#d4ae92',
          m: '#c87f7c', p: '#d9b5be', P: '#be93a0', w: '#ffffff',
        },
        frameA: tatyanaFrameA,
        frameB: withClosedEyes(tatyanaFrameA, 'e', 'k'),
        blinkIntervalMs: 1900,
      },
    ],
  },
  {
    id: 'tolstoy',
    authorZh: '列夫·托尔斯泰',
    workTitleZh: '《安娜·卡列尼娜》·《战争与和平》',
    castZh: '安娜·卡列尼娜 · 皮埃尔',
    quoteZh: '有多少颗心，就有多少种爱情。',
    quoteRu: 'Сколько сердец, столько родов любви.',
    effect: 'autumn_motes',
    accentColor: '#b58d3d',
    groundTint: '#e7e8df',
    sprites: [
      {
        id: 'anna',
        nameZh: '安娜·卡列尼娜',
        role: 'character',
        x: 24,
        phaseOffsetMs: 180,
        palette: {
          r: '#a83440', k: '#1e2126', K: '#373d47', d: '#2c2220',
          s: '#f6d8c0', e: '#1b2324', m: '#bc6d6f', w: '#f5f2e8',
        },
        frameA: annaFrameA,
        frameB: withClosedEyes(annaFrameA, 'e', 's'),
        blinkIntervalMs: 1650,
      },
      {
        id: 'tolstoy',
        nameZh: '列夫·托尔斯泰',
        role: 'author',
        x: 59,
        phaseOffsetMs: 0,
        palette: {
          w: '#e8eae5', W: '#cfd5cf', s: '#ecc4a4', e: '#1e2725',
          k: '#c2997b', l: '#d7d1bd', L: '#bfb79f', b: '#4d3726',
        },
        frameA: tolstoyFrameA,
        frameB: withClosedEyes(tolstoyFrameA, 'e', 'k'),
        blinkIntervalMs: 1750,
      },
      {
        id: 'pierre',
        nameZh: '皮埃尔',
        role: 'character',
        x: 94,
        phaseOffsetMs: 310,
        palette: {
          d: '#594231', s: '#f2cfb2', g: '#5a6e75', e: '#1d2729',
          m: '#b77d6a', w: '#f4f4ec', b: '#524034', B: '#3b2d24',
          v: '#b89a67', V: '#9c7e4e',
        },
        frameA: pierreFrameA,
        frameB: withClosedEyes(pierreFrameA, 'e', 's'),
        blinkIntervalMs: 1550,
      },
    ],
  },
  {
    id: 'bulgakov',
    authorZh: '布尔加科夫',
    workTitleZh: '《大师和玛格丽特》',
    castZh: '黑猫河马 · 玛格丽特',
    quoteZh: '手稿是烧不毁的。',
    quoteRu: 'Рукописи не горят.',
    effect: 'golden_sparks',
    accentColor: '#d79e24',
    groundTint: '#e6e8e4',
    sprites: [
      {
        id: 'behemoth',
        nameZh: '黑猫河马',
        role: 'character',
        x: 24,
        yOffset: 2,
        phaseOffsetMs: 90,
        palette: {
          k: '#1c2023', Y: '#f2cb3b', e: '#1b1d1c', p: '#d9848f',
          r: '#b8313a',
        },
        frameA: behemothFrameA,
        frameB: behemothFrameB,
        blinkIntervalMs: 420,
        continuousAltFrame: true,
      },
      {
        id: 'bulgakov',
        nameZh: '布尔加科夫',
        role: 'author',
        x: 59,
        phaseOffsetMs: 0,
        palette: {
          h: '#8b6a45', H: '#a8845a', s: '#f2cfb3', e: '#1d2424',
          k: '#c8a082', m: '#b77a6a', w: '#f7f7f0', b: '#42576b',
          B: '#2f4050', t: '#1f2b36', d: '#282628',
        },
        frameA: bulgakovFrameA,
        frameB: withClosedEyes(bulgakovFrameA, 'e', 'k'),
        blinkIntervalMs: 1600,
      },
      {
        id: 'margarita',
        nameZh: '玛格丽特',
        role: 'character',
        x: 94,
        phaseOffsetMs: 240,
        palette: {
          r: '#7d3428', s: '#f7d8c0', e: '#1d2524', k: '#d1aa8e',
          m: '#be6a6d', v: '#5e2440', V: '#43182d', y: '#f1c93b',
          d: '#281e24',
        },
        frameA: margaritaFrameA,
        frameB: withClosedEyes(margaritaFrameA, 'e', 'k'),
        blinkIntervalMs: 1750,
      },
    ],
  },
  {
    id: 'chekhov',
    authorZh: '契诃夫',
    workTitleZh: '《变色龙》',
    castZh: '警官奥楚蔑洛夫 · 白色小灵缇',
    quoteZh: '叶尔德林，快帮我把大衣脱了吧……热得要命！',
    quoteRu: 'Сними-ка, Елдырин, с меня пальто… Ужас как жарко!',
    effect: 'sweat_drop',
    accentColor: '#4e8ca8',
    groundTint: '#e3eae8',
    sprites: [
      {
        id: 'ochumelov',
        nameZh: '警官奥楚蔑洛夫',
        role: 'character',
        x: 24,
        phaseOffsetMs: 160,
        palette: {
          g: '#425b44', G: '#2e4230', k: '#222625', d: '#4f3a2c',
          s: '#f1cab0', e: '#1d2422', m: '#6e4934', y: '#e0b84c',
          p: '#b48d61',
        },
        frameA: ochumelovFrameA,
        frameB: withClosedEyes(ochumelovFrameA, 'e', 's'),
        blinkIntervalMs: 1400,
      },
      {
        id: 'chekhov',
        nameZh: '契诃夫',
        role: 'author',
        x: 59,
        phaseOffsetMs: 0,
        palette: {
          d: '#463326', s: '#f1cdb1', g: '#7a8f96', e: '#1c2424',
          m: '#b27664', b: '#4a3528', w: '#f5f5ee', c: '#3a4245',
          C: '#282e31',
        },
        frameA: chekhovFrameA,
        frameB: withClosedEyes(chekhovFrameA, 'e', 's'),
        blinkIntervalMs: 1700,
      },
      {
        id: 'greyhound',
        nameZh: '白色小灵缇',
        role: 'character',
        x: 94,
        yOffset: 3,
        phaseOffsetMs: 80,
        palette: {
          w: '#ffffff', W: '#9fb0aa', k: '#2b3230', e: '#1a201f',
        },
        frameA: greyhoundFrameA,
        frameB: greyhoundFrameB,
        blinkIntervalMs: 360,
        continuousAltFrame: true,
      },
    ],
  },
  {
    id: 'sholokhov',
    authorZh: '肖洛霍夫',
    workTitleZh: '《静静的顿河》',
    castZh: '格里高利 · 阿克西妮娅',
    quoteZh: '克休莎，我始终没法把你从心头割舍……梦里总见到你，至今仍爱着你。',
    quoteRu: 'А я, Ксюша, всё никак тебя от сердца оторвать не могу… Во сне тебя вижу и люблю доныне.',
    effect: 'don_river_smoke',
    accentColor: '#2d7b8c',
    groundTint: '#dbe9ec',
    sprites: [
      {
        id: 'grigory',
        nameZh: '格里高利',
        role: 'character',
        x: 24,
        phaseOffsetMs: 130,
        palette: {
          k: '#222426', K: '#3d4145', d: '#251e1a', s: '#ecc29f',
          e: '#1c2220', m: '#362720', c: '#2e3c36', C: '#1f2b26',
          b: '#4c3526', n: '#243a54', r: '#b5383e',
        },
        frameA: grigoryFrameA,
        frameB: withClosedEyes(grigoryFrameA, 'e', 's'),
        blinkIntervalMs: 1650,
      },
      {
        id: 'sholokhov',
        nameZh: '肖洛霍夫',
        role: 'author',
        x: 59,
        phaseOffsetMs: 0,
        palette: {
          h: '#6c563f', s: '#efc6a4', e: '#1c2422', m: '#5d4733',
          p: '#6e4226', k: '#6b6f4e', K: '#52563a', b: '#453122',
          d: '#2b2623',
        },
        frameA: sholokhovFrameA,
        frameB: withClosedEyes(sholokhovFrameA, 'e', 's'),
        blinkIntervalMs: 1550,
      },
      {
        id: 'aksinya',
        nameZh: '阿克西妮娅',
        role: 'character',
        x: 94,
        phaseOffsetMs: 250,
        palette: {
          r: '#b9343b', Y: '#f0c653', s: '#f5d4b9', e: '#1d2524',
          k: '#cfa98c', m: '#bf6c6c', w: '#f6f5ee', W: '#d9d8ce',
          b: '#294468', B: '#1d324f', d: '#352a26',
        },
        frameA: aksinyaFrameA,
        frameB: withClosedEyes(aksinyaFrameA, 'e', 'k'),
        blinkIntervalMs: 1800,
      },
    ],
  },
];

export function getLiteraryThemeById(id: LiteraryThemeId): LiteraryTheme {
  return LITERARY_THEMES.find((t) => t.id === id) ?? LITERARY_THEMES[0];
}
