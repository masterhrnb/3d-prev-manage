// タグの候補を出す。名前の英単語の訳、見本画像に写っているもの、もう使っているタグ、形の似たモデルのタグから選ぶ。
import { fold } from './query.js';
import { NEAR, similar } from './shape.js';

const WORDS = `椅子 chair,armchair,stool,seat/ソファ sofa,couch/机 table,desk/棚 shelf,bookshelf,rack,cabinet,drawer/ベッド bed/照明 lamp,light,lantern,chandelier,candle/扉 door,gate/窓 window/鏡 mirror/時計 clock,watch/
家具 furniture,chair,armchair,stool,sofa,couch,table,desk,shelf,bookshelf,cabinet,drawer,bed/食器 tableware,utensil,cup,mug,plate,bowl,glassware/台所 kitchen,pan,pot,kettle,cup,mug,plate,bowl,spoon,fork/箱 box,crate,chest,container/樽 barrel/瓶 bottle,jar,vase/花瓶 vase/本 book/
人 human,adult,child,man,woman,person,people,male,female,girl,boy/キャラクター character,hero,avatar,vrm,npc/顔 face,head,portrait,bust/手 hand/ロボット robot,mech,android,droid/怪物 monster,zombie,demon,dragon,creature,alien/骨 skeleton,skull,bone/
動物 animal,dog,cat,horse,cow,bird,fish,lion,tiger,bear,wolf,fox,rabbit,deer,elephant,pig,sheep,frog,snake,turtle,shark,whale,dolphin,monkey/犬 dog,puppy/猫 cat,kitten/鳥 bird,owl,eagle,duck,chicken,parrot/魚 fish,shark/馬 horse/竜 dragon/虫 insect,bug,spider,beetle,butterfly,bee/恐竜 dinosaur,trex,raptor/
木 tree,oak,pine,palm/植物 plant,tree,flower,grass,bush,leaf,cactus,fern/花 flower,rose,tulip/岩 rock,stone,boulder,cliff/地形 terrain,landscape,mountain,island/食べ物 food,fruit,apple,banana,bread,cake,pizza,burger,cheese,meat,vegetable/果物 fruit,apple,banana,orange/
車 car,automobile,sedan,suv,sportscar,vehicle/乗り物 vehicle,car,truck,bus,bike,motorcycle,train,boat,ship,plane,aircraft,helicopter,tank/トラック truck/自転車 bicycle,bike/バイク motorcycle,motorbike/電車 train,locomotive/船 boat,ship,yacht/飛行機 plane,airliner,aircraft,airplane,jet/宇宙 space,spaceship,rocket,satellite,planet/
建物 building,structure,house,castle,tower,church,temple,barn,skyscraper,architecture/家 house,home,cottage,cabin/城 castle/部屋 room,interior/橋 bridge/道 road,street/都市 city,town,urban/
武器 weapon,sword,gun,rifle,pistol,axe,bow,knife,dagger,shield,hammer,spear/剣 sword,katana,blade/銃 gun,rifle,pistol,shotgun/盾 shield/鎧 armor,helmet/道具 tool,hammer,wrench,screwdriver,saw,drill/
機械 machine,engine,gear,motor,mechanical/歯車 gear,cog/部品 part,bracket,holder,mount,screw,bolt,nut,washer,hinge/電子機器 electronics,computer,laptop,phone,camera,monitor,keyboard,speaker,headphone/楽器 guitar,piano,violin,drum,instrument/ギター guitar/
置物 statue,figurine,statuette,sculpture,miniature,bust/おもちゃ toy,puzzle,doll,teddy/アクセサリー ring,necklace,bracelet,earring,jewelry/服 clothes,shirt,jacket,dress,hat,shoe,boot,glove/帽子 hat,cap/靴 shoe,sneaker,boot/
木製 wooden,wood/金属 metal,metallic,steel,iron,copper,gold,silver/ガラス glass/革 leather/ローポリ lowpoly,lowpolygon/写実的 realistic,photogrammetry,scan,pbr/アニメ調 anime,toon,cartoon,stylized/ゲーム game,gameready,unity,unreal/3Dプリント printable,3dprint,print,stl,articulated/
SF scifi,cyberpunk,futuristic/中世 medieval,knight,fantasy/和風 japanese,samurai,ninja,katana,torii,kimono/クリスマス christmas,santa,snowman/ハロウィン halloween,pumpkin,ghost`;

const BOOK = new Map();
for (const line of WORDS.split('/')) {
  const [tag, list] = line.trim().split(' ');
  for (const w of list.split(',')) BOOK.get(w)?.push(tag) ?? BOOK.set(w, [tag]);
}

/** 名前やアドレスを単語に分ける。LowPoly_Tree02 のような書き方も分ける。 */
const split = s => String(s ?? '').normalize('NFKC').replace(/([a-z])([A-Z])/g, '$1 $2').toLowerCase().split(/[^a-z]+/).filter(Boolean);
const stem = w => [w, w.replace(/ies$/, 'y'), w.replace(/s$/, ''), w.replace(/es$/, '')];

/** 名前などの文字だけから分かるタグ。 */
export function fromWords(item) {
  const slug = (item.source_url ?? '').replace(/^https?:\/\/[^/]+/, '');
  const words = [item.name, item.package_title, item.main, slug].flatMap(split), pairs = words.slice(1).map((w, i) => words[i] + w), out = [];
  for (const w of [...words, ...pairs]) for (const s of stem(w)) for (const t of BOOK.get(s) ?? []) if (!out.includes(t)) out.push(t);
  return out;
}

/** 見本画像に写っているもの(このMacの画像認識の答え)から分かるタグ。 */
export const fromSeen = (item, sure = 0.4) => [...new Set((item.stats.seen ?? []).filter(([, n]) => n >= sure).flatMap(([name]) => fromWords({ name })))];

/** 候補を、確かそうな順に最大8つ。 */
export function suggestTags(item, items, all) {
  const score = new Map(), give = (tag, n) => score.set(tag, (score.get(tag) ?? 0) + n), used = new Map(all.map(t => [fold(t), t]));
  const text = fold([item.name, item.package_title, item.main, item.note].join('\n'));
  for (const t of all) if (t.length > 1 && text.includes(fold(t))) give(t, 3);
  for (const t of fromWords(item)) give(used.get(fold(t)) ?? t, 2);
  for (const [name, n] of item.stats.seen ?? []) for (const t of fromWords({ name })) give(used.get(fold(t)) ?? t, 0.6 + n);
  if (item.stats.shape) for (const { item: i, gap } of similar(items, item, NEAR / 2).slice(0, 8)) for (const t of i.tags) give(t, 1.6 * (1 - gap / NEAR));
  if (item.tags.length) {
    // いま付いているタグと、いつも一緒に付いているタグ
    const with_ = items.filter(i => i.id !== item.id && !i.trashed_at && i.tags.some(t => item.tags.includes(t))), n = new Map();
    for (const i of with_) for (const t of i.tags) n.set(t, (n.get(t) ?? 0) + 1);
    for (const [t, c] of n) if (c >= 2 && c / with_.length >= 0.4) give(t, c / with_.length);
  }
  const have = new Set(item.tags.map(fold));
  return [...score].filter(([t, n]) => n >= 0.8 && !have.has(fold(t))).sort((a, b) => b[1] - a[1]).slice(0, 8).map(([t]) => t);
}
