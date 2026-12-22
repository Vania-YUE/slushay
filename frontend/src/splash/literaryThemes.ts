export type LiteraryThemeId =
  | 'dostoevsky'
  | 'pushkin'
  | 'tolstoy'
  | 'bulgakov'
  | 'chekhov'
  | 'sholokhov'
  | 'tsvetaeva'
  | 'akhmatova'
  | 'mayakovsky';

export type AmbientEffectKind =
  | 'kerosene_lamp'
  | 'snowflakes'
  | 'autumn_motes'
  | 'golden_sparks'
  | 'sweat_drop'
  | 'don_river_smoke'
  | 'ruby_embers'
  | 'autumn_maple'
  | 'starlight_ignite';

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

export interface LiteraryWorkVariant {
  id: string;
  workTitleZh: string;
  castZh?: string;
  quoteZh: string;
  quoteRu: string;
  effect?: AmbientEffectKind;
}

export interface LiteraryTheme {
  id: LiteraryThemeId;
  authorZh: string;
  workTitleZh: string;
  castZh: string;
  quoteZh: string;
  quoteRu: string;
  /** Every author carries at least 3 verified quotes/works rotated via per-author shuffle-bag */
  works: readonly LiteraryWorkVariant[];
  /** Set on resolved runtime instances to identify the active rotated work/quote */
  activeWorkId?: string;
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

// ---------------------------------------------------------------------------
// 7. 茨维塔耶娃 + 执瓶少年 & 百年读者 (红宝石与琥珀诗火微光)
// ---------------------------------------------------------------------------
const wineYouthFrameA = [
  '.....hhhhhh.......',
  '....hhhhhhhh......',
  '...hhsssssshh.....',
  '...hhsessessh.....',
  '...hhsssssshh.....',
  '....sssmmsss......',
  '....cwsssswc......',
  '...cccwwwwccc.....',
  '..ccccwccwcccc....',
  '..ccCccccccCcc....',
  '..ccCccccccCcc.g..',
  '..ccCccccccCcs.r..',
  '...sccccccccsr.r..',
  '...sccccccccrrr...',
  '....ccccccccrrr...',
  '....ccc..ccc......',
  '....ccc..ccc......',
  '....ddd..ddd......',
  '....ddd..ddd......',
  '...dddd..dddd.....',
];

const tsvetaevaFrameA = [
  '....hhhhhhhh......',
  '...hhhhhhhhhh.....',
  '...hhhsssshhh.....',
  '...hhsessessh.....',
  '...hhsssssshh.....',
  '...hhssmmsshh.....',
  '....hhsssshh......',
  '....rrsggsrr......',
  '...rrrrrrrrrr.....',
  '..rrrRrrrrRrrr....',
  '..rrrRrrrrRrrr.q..',
  '..srrRrrrrRrrq....',
  '...srddddddrs.....',
  '....dddddddd......',
  '...dddDddDddd.....',
  '...dddddddddd.....',
  '..dddddddddddd....',
  '..ddDddddddDdd....',
  '..dddddddddddd....',
  '....kkk..kkk......',
  '....kkk..kkk......',
];

const centuryReaderFrameA = [
  '.....dddddd.......',
  '....dddddddd......',
  '...ddssssssdd.....',
  '...ddsessessd.....',
  '...ddssssssdd.....',
  '....sssmmsss......',
  '....nwsssswn......',
  '...nnnwwwwnnn.....',
  '..nnnnwnnwnnnn....',
  '..nnNnnnnnnNnn....',
  '..nnNnnWWnnNnn....',
  '..nnNnWwwWnNnn....',
  '...snnWwwWnns.....',
  '...snnWWWWnns.....',
  '....nnnnnnnn......',
  '....nnn..nnn......',
  '....nnn..nnn......',
  '....kkk..kkk......',
  '....kkk..kkk......',
  '...kkkk..kkkk.....',
];

// ---------------------------------------------------------------------------
// 8. 阿赫玛托娃 + 白手套女子 & 枫下告别者 (深秋像素枫叶飘落)
// ---------------------------------------------------------------------------
const gloveLadyFrameA = [
  '.....kkkkkk.......',
  '....kkkkkkkk......',
  '...kksssssskk.....',
  '...kksessessk.....',
  '...kksssssskk.....',
  '....sssmmsss......',
  '.....bssssb.......',
  '....bbbbbbbb......',
  '...bbBbbbbBbb.....',
  '...bbBbbbbBbb.....',
  '..WWbbBbbBbbbs....',
  '.WwwWbbbbbbbbs....',
  '..WW.bbbbbbbb.....',
  '....bbbBbbBbbb....',
  '...bbbbbbbbbb.....',
  '..bbbbbbbbbbbb....',
  '..bbBbbbbbbBbb....',
  '..bbbbbbbbbbbb....',
  '....kkk..kkk......',
  '....kkk..kkk......',
];

const akhmatovaFrameA = [
  '.....kkkkkk.......',
  '....kkkkkkkkk.....',
  '...kkkksssskk.....',
  '...kksessessk.....',
  '...kksssssskk.....',
  '....kksmmssk......',
  '.....ssrrss.......',
  '....pprrrrpp......',
  '...pppppppppp.....',
  '..pppPppppPppp....',
  '..pppPppppPppp....',
  '..spppPppPppps....',
  '...spppppppps.....',
  '....dddddddd......',
  '...dddDddDddd.....',
  '...dddddddddd.....',
  '..dddddddddddd....',
  '..ddDddddddDdd....',
  '..dddddddddddd....',
  '....kkk..kkk......',
  '....kkk..kkk......',
];

const maplePartingFrameA = [
  '.....hhhhhh.......',
  '....hhhhhhhh......',
  '...hhsssssshh.....',
  '...hhsessessh.....',
  '...hhsssssshh.....',
  '....sssmmsss......',
  '....rrrrrrcc......',
  '...ccrrrrrrcc.....',
  '..cccccrcccccc....',
  '..ccCccrcccCcc....',
  '..ccCccccccCcc....',
  '..ccCccccccCcc....',
  '...sccccccccs.....',
  '...sccccccccs.....',
  '....cccccccc......',
  '....ccc..ccc......',
  '....ccc..ccc......',
  '....ddd..ddd......',
  '....ddd..ddd......',
  '...dddd..dddd.....',
];

// ---------------------------------------------------------------------------
// 9. 马雅可夫斯基 + 点星人 & 仰望星空的旅人 (金色像素星辰次第点亮)
// ---------------------------------------------------------------------------
const starLighterFrameA = [
  '.....dddddd.......',
  '....dddddddd......',
  '...ddssssssdd.....',
  '...ddsessessd.....',
  '...ddssssssdd.....',
  '....sssmmsss......',
  '....nwsssswn......',
  '...nnnwwwwnnn.....',
  '..nnnnnnnnnnnn.Y..',
  '..nnNnnnnnnNn.YyY.',
  '..nnNnnnnnnNns.Y..',
  '..nnNnnnnnnNns....',
  '...snnnnnnnns.....',
  '....nnnnnnnn......',
  '....nnn..nnn......',
  '....nnn..nnn......',
  '....kkk..kkk......',
  '....kkk..kkk......',
  '...kkkk..kkkk.....',
];

const mayakovskyFrameA = [
  '.....dddddd.......',
  '....dddddddd......',
  '...ddssssssdd.....',
  '...ddsessessd.....',
  '...ddssssssdd.....',
  '....sssmmsss......',
  '...kkwsssswkk.....',
  '..kkkykkykkykk....',
  '..kkkkykkykkkk....',
  '..kkKkykkykKkk....',
  '..kkKkykkykKkk....',
  '..kkKkykkykKkk....',
  '..kkKkykkykKkk....',
  '..kkKkkkkkkKkk....',
  '...skkkkkkkks.....',
  '...skkkkkkkks.....',
  '....kkkkkkkk......',
  '....kkk..kkk......',
  '....kkk..kkk......',
  '....kkk..kkk......',
  '...kkkk..kkkk.....',
];

const stargazerFrameA = [
  '.....hhhhhh.......',
  '....hhhhhhhh......',
  '...hhsssssshh.....',
  '...hhsessessh.....',
  '...hhsssssshh.....',
  '....sssmmsss......',
  '....rrrrrrrr......',
  '...ccrrrrrrcc.....',
  '..ccccrccccccc....',
  '..ccCcrccccCcc....',
  '..ccCccccccCcc....',
  '..ccCccccccCcc....',
  '...sccccccccs.....',
  '...sccccccccs.....',
  '....cccccccc......',
  '....ccc..ccc......',
  '....ccc..ccc......',
  '....ddd..ddd......',
  '....ddd..ddd......',
  '...dddd..dddd.....',
];

export const LITERARY_THEMES: readonly LiteraryTheme[] = [
  {
    id: 'dostoevsky',
    authorZh: '陀思妥耶夫斯基',
    workTitleZh: '《罪与罚》',
    castZh: '拉斯科尔尼科夫 · 索尼娅',
    quoteZh: '我不是向你下跪，我是向全人类的苦难下跪。',
    quoteRu: 'Я не тебе поклонился, я всему страданию человеческому поклонился.',
    works: [
      {
        id: 'dostoevsky-bow',
        workTitleZh: '《罪与罚》',
        quoteZh: '我不是向你下跪，我是向全人类的苦难下跪。',
        quoteRu: 'Я не тебе поклонился, я всему страданию человеческому поклонился.',
      },
      {
        id: 'dostoevsky-right',
        workTitleZh: '《罪与罚》',
        quoteZh: '我究竟是颤抖的蝼蚁，还是有权者……',
        quoteRu: 'Тварь ли я дрожащая или право имею…',
      },
      {
        id: 'dostoevsky-suffering',
        workTitleZh: '《罪与罚》',
        quoteZh: '宽广的意识与深沉的心灵，总是伴随着苦难与痛楚。',
        quoteRu: 'Страдание и боль всегда обязательны для широкого сознания и глубокого сердца.',
      },
    ],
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
    works: [
      {
        id: 'pushkin-letter',
        workTitleZh: '《叶甫盖尼·奥涅金》',
        quoteZh: '我给您写信——夫复何言？我还能再说些什么呢？',
        quoteRu: 'Я к вам пишу — чего же боле? Что я могу ещё сказать?',
      },
      {
        id: 'pushkin-less-love',
        workTitleZh: '《叶甫盖尼·奥涅金》',
        quoteZh: '我们越少爱一个女人，就越容易赢得她的欢心。',
        quoteRu: 'Чем меньше женщину мы любим, тем легче нравимся мы ей.',
      },
      {
        id: 'pushkin-happiness',
        workTitleZh: '《叶甫盖尼·奥涅金》',
        quoteZh: '而幸福曾是那样触手可及，那样近在咫尺！……',
        quoteRu: 'А счастье было так возможно, так близко!..',
      },
    ],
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
    works: [
      {
        id: 'tolstoy-hearts',
        workTitleZh: '《安娜·卡列尼娜》',
        quoteZh: '有多少颗心，就有多少种爱情。',
        quoteRu: 'Сколько сердец, столько родов любви.',
      },
      {
        id: 'tolstoy-families',
        workTitleZh: '《安娜·卡列尼娜》',
        quoteZh: '幸福的家庭都是相似的，不幸的家庭各有各的不幸。',
        quoteRu: 'Все счастливые семьи похожи друг на друга, каждая несчастливая семья несчастлива по-своему.',
      },
      {
        id: 'tolstoy-pierre-life',
        workTitleZh: '《战争与和平》',
        quoteZh: '只要还有生命，就还有幸福。',
        quoteRu: 'Пока есть жизнь, есть и счастье.',
      },
    ],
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
    works: [
      {
        id: 'bulgakov-manuscripts',
        workTitleZh: '《大师和玛格丽特》',
        quoteZh: '手稿是烧不毁的。',
        quoteRu: 'Рукописи не горят.',
      },
      {
        id: 'bulgakov-primus',
        workTitleZh: '《大师和玛格丽特》',
        quoteZh: '我没淘气，谁也没惹，只是在修煤油炉。',
        quoteRu: 'Не шалю, никого не трогаю, починяю примус.',
      },
      {
        id: 'bulgakov-never-ask',
        workTitleZh: '《大师和玛格丽特》',
        quoteZh: '永远不要去求什么！他们会自己端上来，自己全部奉上！',
        quoteRu: 'Никогда и ничего не просите! Сами предложат и сами всё дадут!',
      },
    ],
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
    works: [
      {
        id: 'chekhov-take-off-coat',
        workTitleZh: '《变色龙》',
        quoteZh: '叶尔德林，快帮我把大衣脱了吧……热得要命！',
        quoteRu: 'Сними-ка, Елдырин, с меня пальто… Ужас как жарко!',
      },
      {
        id: 'chekhov-put-on-coat',
        workTitleZh: '《变色龙》',
        quoteZh: '叶尔德林老弟，帮我把大衣穿上吧……起风了……真冷……',
        quoteRu: 'Надень-ка, брат Елдырин, на меня пальто… Что-то ветром подуло… Знобит…',
      },
      {
        id: 'chekhov-delicate-dog',
        workTitleZh: '《变色龙》',
        quoteZh: '狗可是个娇贵的小东西……',
        quoteRu: 'Собака — нежная тварь…',
      },
    ],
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
    works: [
      {
        id: 'sholokhov-heart',
        workTitleZh: '《静静的顿河》',
        quoteZh: '克休莎，我始终没法把你从心头割舍……梦里总见到你，至今仍爱着你。',
        quoteRu: 'А я, Ксюша, всё никак тебя от сердца оторвать не могу… Во сне тебя вижу и люблю доныне.',
      },
      {
        id: 'sholokhov-late-love',
        workTitleZh: '《静静的顿河》',
        quoteZh: '女人迟来的爱情，开的不是蔚蓝鲜红的花，而是路边野生的曼陀罗。',
        quoteRu: 'Не лазоревым алым цветом, а собачьей бесилой, дурнопьяном придорожным цветёт поздняя бабья любовь.',
      },
      {
        id: 'sholokhov-by-the-don',
        workTitleZh: '《静静的顿河》',
        quoteZh: '你好啊，亲爱的阿克西妮娅！——咱俩好久没说说话了。',
        quoteRu: 'Здравствуй, Аксинья дорогая! — Давно мы с тобой не гутарили.',
      },
    ],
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
  {
    id: 'tsvetaeva',
    authorZh: '茨维塔耶娃',
    workTitleZh: '《致我的诗》',
    castZh: '执瓶少年 · 百年读者',
    quoteZh: '我的诗，正如珍藏的美酒，终将迎来自己的时代。',
    quoteRu: 'Моим стихам, как драгоценным винам, настанет свой черёд.',
    works: [
      {
        id: 'tsvetaeva-to-my-poems',
        workTitleZh: '《致我的诗》',
        castZh: '执瓶少年 · 百年读者',
        quoteZh: '我的诗，正如珍藏的美酒，终将迎来自己的时代。',
        quoteRu: 'Моим стихам, как драгоценным винам, настанет свой черёд.',
        effect: 'ruby_embers',
      },
      {
        id: 'tsvetaeva-i-like',
        workTitleZh: '《我喜欢您不是为我而害相思》',
        castZh: '暮色同行者 · 远方倾听者',
        quoteZh: '我喜欢您不是为我而害相思，我也喜欢我不是为您而害相思……',
        quoteRu: 'Мне нравится, что Вы больны не мной, мне нравится, что я больна не Вами…',
        effect: 'autumn_motes',
      },
      {
        id: 'tsvetaeva-to-blok',
        workTitleZh: '《致布洛克》',
        castZh: '掌中飞鸟 · 雪夜读诗人',
        quoteZh: '你的名字——是掌中的飞鸟，你的名字——是舌尖的冰晶。',
        quoteRu: 'Имя твоё — птица в руке, имя твоё — льдинка на языке.',
        effect: 'snowflakes',
      },
      {
        id: 'tsvetaeva-sea-foam',
        workTitleZh: '《有人生自石头》',
        castZh: '海沫少年 · 浪间倾听者',
        quoteZh: '有人生自石头，有人生自黏土——而我闪耀银光，熠熠生辉！',
        quoteRu: 'Кто создан из камня, кто создан из глины, — а я серебрюсь и сверкаю!',
        effect: 'don_river_smoke',
      },
    ],
    effect: 'ruby_embers',
    accentColor: '#a63446',
    groundTint: '#eae3e5',
    sprites: [
      {
        id: 'wine_youth',
        nameZh: '执瓶少年',
        role: 'character',
        x: 24,
        phaseOffsetMs: 150,
        palette: {
          h: '#5d4232', s: '#f3d1b6', e: '#1e2424', m: '#b77b6a',
          w: '#f4f2ea', c: '#4b3b42', C: '#35292e', g: '#d9a441',
          r: '#8f2234', d: '#2a2324',
        },
        frameA: wineYouthFrameA,
        frameB: withClosedEyes(wineYouthFrameA, 'e', 's'),
        blinkIntervalMs: 1700,
      },
      {
        id: 'tsvetaeva',
        nameZh: '茨维塔耶娃',
        role: 'author',
        x: 59,
        phaseOffsetMs: 0,
        palette: {
          h: '#754e35', s: '#f5d5bb', e: '#1f2826', m: '#bd6d6c',
          g: '#cfd6d2', r: '#8d2a3b', R: '#6b1d2b', d: '#362d32',
          D: '#241e22', k: '#252022', q: '#e8eae0',
        },
        frameA: tsvetaevaFrameA,
        frameB: withClosedEyes(tsvetaevaFrameA, 'e', 's'),
        blinkIntervalMs: 1550,
      },
      {
        id: 'century_reader',
        nameZh: '百年读者',
        role: 'character',
        x: 94,
        phaseOffsetMs: 280,
        palette: {
          d: '#362d28', s: '#f2d0b4', e: '#1d2424', m: '#b57b6c',
          w: '#fff9e6', W: '#9aa8a4', n: '#2c4157', N: '#1e2f40',
          k: '#222426',
        },
        frameA: centuryReaderFrameA,
        frameB: withClosedEyes(centuryReaderFrameA, 'e', 's'),
        blinkIntervalMs: 1850,
      },
    ],
  },
  {
    id: 'akhmatova',
    authorZh: '阿赫玛托娃',
    workTitleZh: '《最后一次相会的歌》',
    castZh: '白手套女子 · 枫下告别者',
    quoteZh: '我把左手的白手套，戴到了右手上。',
    quoteRu: 'Я на правую руку надела перчатку с левой руки.',
    works: [
      {
        id: 'akhmatova-last-meeting',
        workTitleZh: '《最后一次相会的歌》',
        castZh: '白手套女子 · 枫下告别者',
        quoteZh: '我把左手的白手套，戴到了右手上。',
        quoteRu: 'Я на правую руку надела перчатку с левой руки.',
        effect: 'autumn_maple',
      },
      {
        id: 'akhmatova-dark-veil',
        workTitleZh: '《在黑色面纱下紧握双手》',
        castZh: '面纱女子 · 门廊回望者',
        quoteZh: '在黑色面纱下紧握双手……“你今天为何如此苍白？”',
        quoteRu: 'Сжала руки под тёмной вуалью… «Отчего ты сегодня бледна?»',
        effect: 'snowflakes',
      },
      {
        id: 'akhmatova-tenderness',
        workTitleZh: '《真正的温柔》',
        castZh: '静默倾听者 · 披裘赠语人',
        quoteZh: '真正的温柔不会与任何事物混淆，它总是静悄悄的。',
        quoteRu: 'Настоящую нежность не спутаешь ни с чем, и она тиха.',
        effect: 'autumn_motes',
      },
      {
        id: 'akhmatova-courage',
        workTitleZh: '《勇气》',
        castZh: '守语者 · 传灯人',
        quoteZh: '我们将守护你，俄罗斯的语言，伟大的俄罗斯词句。',
        quoteRu: 'И мы сохраним тебя, русская речь, великое русское слово.',
        effect: 'starlight_ignite',
      },
    ],
    effect: 'autumn_maple',
    accentColor: '#c95b38',
    groundTint: '#ece5df',
    sprites: [
      {
        id: 'glove_lady',
        nameZh: '白手套女子',
        role: 'character',
        x: 24,
        phaseOffsetMs: 130,
        palette: {
          k: '#262328', s: '#f7d9c2', e: '#1d2424', m: '#bc6f70',
          b: '#2d3f54', B: '#1e2c3d', w: '#ffffff', W: '#8f9fa6',
        },
        frameA: gloveLadyFrameA,
        frameB: withClosedEyes(gloveLadyFrameA, 'e', 's'),
        blinkIntervalMs: 1650,
      },
      {
        id: 'akhmatova',
        nameZh: '阿赫玛托娃',
        role: 'author',
        x: 59,
        phaseOffsetMs: 0,
        palette: {
          k: '#1c1d21', s: '#f6d7be', e: '#1c2324', m: '#b9696b',
          r: '#c23a3e', p: '#3d3647', P: '#2b2533', d: '#25262b',
          D: '#18191d',
        },
        frameA: akhmatovaFrameA,
        frameB: withClosedEyes(akhmatovaFrameA, 'e', 's'),
        blinkIntervalMs: 1600,
      },
      {
        id: 'maple_parting',
        nameZh: '枫下告别者',
        role: 'character',
        x: 94,
        phaseOffsetMs: 260,
        palette: {
          h: '#4c392d', s: '#f1cdb0', e: '#1d2424', m: '#b17665',
          r: '#9e4735', c: '#5a5652', C: '#413e3b', d: '#2c2725',
        },
        frameA: maplePartingFrameA,
        frameB: withClosedEyes(maplePartingFrameA, 'e', 's'),
        blinkIntervalMs: 1750,
      },
    ],
  },
  {
    id: 'mayakovsky',
    authorZh: '马雅可夫斯基',
    workTitleZh: '《听吧！》',
    castZh: '点星人 · 仰望星空的旅人',
    quoteZh: '听吧！既然星星被点亮——那就意味着，这对某个人是需要的吧？',
    quoteRu: 'Послушайте! Ведь, если звёзды зажигают — значит — это кому-нибудь нужно?',
    works: [
      {
        id: 'mayakovsky-listen',
        workTitleZh: '《听吧！》',
        castZh: '点星人 · 仰望星空的旅人',
        quoteZh: '听吧！既然星星被点亮——那就意味着，这对某个人是需要的吧？',
        quoteRu: 'Послушайте! Ведь, если звёзды зажигают — значит — это кому-нибудь нужно?',
        effect: 'starlight_ignite',
      },
      {
        id: 'mayakovsky-cloud',
        workTitleZh: '《穿裤子的云》',
        castZh: '云端来客 · 城市倾听者',
        quoteZh: '若您愿意——我可以温柔得无可挑剔，不是男人，而是一朵穿裤子的云！',
        quoteRu: 'Хотите — буду безукоризненно нежный, не мужчина, а — облако в штанах!',
        effect: 'golden_sparks',
      },
      {
        id: 'mayakovsky-lilichka',
        workTitleZh: '《致莉莉娅！》',
        castZh: '秋叶信使 · 远行之人',
        quoteZh: '至少让我用最后的温柔，铺平你离去的脚步。',
        quoteRu: 'Дай хоть последней нежностью выстелить твой уходящий шаг.',
        effect: 'autumn_maple',
      },
      {
        id: 'mayakovsky-to-yesenin',
        workTitleZh: '《给谢尔盖·叶赛宁》',
        castZh: '星夜诗人 · 未来行者',
        quoteZh: '在这一生中死去并不难，而创造生活要难得多。',
        quoteRu: 'В этой жизни помереть не трудно. Сделать жизнь значительно трудней.',
        effect: 'ruby_embers',
      },
    ],
    effect: 'starlight_ignite',
    accentColor: '#d99e26',
    groundTint: '#e3e7ec',
    sprites: [
      {
        id: 'star_lighter',
        nameZh: '点星人',
        role: 'character',
        x: 24,
        phaseOffsetMs: 110,
        palette: {
          d: '#332d2b', s: '#f1cdb1', e: '#1c2424', m: '#b37868',
          w: '#f4f5f0', n: '#253954', N: '#19283d', k: '#202226',
          Y: '#f2bd33', y: '#fff4b8',
        },
        frameA: starLighterFrameA,
        frameB: withClosedEyes(starLighterFrameA, 'e', 's'),
        blinkIntervalMs: 1600,
      },
      {
        id: 'mayakovsky',
        nameZh: '马雅可夫斯基',
        role: 'author',
        x: 59,
        phaseOffsetMs: 0,
        palette: {
          d: '#2c2826', s: '#efc7a7', e: '#1b2220', m: '#ae7261',
          w: '#f5f4ec', k: '#24292e', K: '#15191c', y: '#e4b22f',
        },
        frameA: mayakovskyFrameA,
        frameB: withClosedEyes(mayakovskyFrameA, 'e', 's'),
        blinkIntervalMs: 1500,
      },
      {
        id: 'stargazer',
        nameZh: '仰望星空的旅人',
        role: 'character',
        x: 94,
        phaseOffsetMs: 240,
        palette: {
          h: '#594435', s: '#f3d2b6', e: '#1d2424', m: '#b57b6a',
          r: '#b83c3c', c: '#4c575c', C: '#374045', d: '#2a2626',
        },
        frameA: stargazerFrameA,
        frameB: withClosedEyes(stargazerFrameA, 'e', 's'),
        blinkIntervalMs: 1750,
      },
    ],
  },
];

export function getLiteraryThemeById(id: LiteraryThemeId): LiteraryTheme {
  return LITERARY_THEMES.find((t) => t.id === id) ?? LITERARY_THEMES[0];
}

export function resolveThemeVariant(
  theme: LiteraryTheme,
  variant: LiteraryWorkVariant,
): LiteraryTheme {
  return {
    ...theme,
    workTitleZh: variant.workTitleZh,
    castZh: variant.castZh ?? theme.castZh,
    quoteZh: variant.quoteZh,
    quoteRu: variant.quoteRu,
    effect: variant.effect ?? theme.effect,
    activeWorkId: variant.id,
  };
}
