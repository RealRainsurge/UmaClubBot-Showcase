"""Generate an offline fishing and randomized-card demonstration.

Python verifies the real game functions on fictional inputs. The resulting
standalone HTML mirrors the pure probability rules in JavaScript, using
boards, weights and stat previews exported from Python. No Discord,
database, account, currency, payment or external network is involved.
"""
import json
import random
import sys
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from Game.game_config import FISHING_RARITY_WEIGHTS
from Game.outing import FISH_DEFINITIONS, _build_fishing_board, _roll_rarity
from Game.stats import calculate_support_effect
from gacha.gacha_engine import (
    calculate_rarity_rates, roll_one_from_prepared_pool, roll_ten_from_prepared_pool,
)

HERE = Path(__file__).resolve().parent
STATS = ("speed", "stamina", "power", "guts", "wit")
NAMES = (
    ("Hill Path", "Morning Jog", "Track Notes", "Start Drill", "Focus Practice"),
    ("Swift Stride", "Endurance Camp", "Power Circuit", "Finish Strong", "Race Study"),
    ("Wind Runner", "Marathon Mentor", "Power Coach", "Iron Resolve", "Tactical Mind"),
)
TRAINEES = (
    ("Ash", "Birch", "Cedar", "Dawn", "Elm"),
    ("Flint", "Grove", "Hazel", "Iris", "Juniper"),
    ("Kestrel", "Lark", "Maple", "Nova", "Orion"),
)


def fictional_banner(kind):
    """Synthetic names and explicit example rates, not the live banner data."""
    rarity_weights = (79, 18, 3)
    labels = ("R", "SR", "SSR") if kind == "support" else ("1 star", "2 stars", "3 stars")
    pool = []
    for i, weight in enumerate(rarity_weights):
        for j, stat in enumerate(STATS):
            card = dict(id=50000+i*100+j, display_name=(NAMES if kind == "support" else TRAINEES)[i][j],
                        rarity=i+1, rarity_name=labels[i], weight=weight, pickup=False)
            if kind == "support":
                card["type"] = stat
                card["bonus"] = {key: round(value, 2) for key, value in calculate_support_effect(
                    {"rarity": i+1, "type": stat}, 0, {},
                    scenario_linked=False,
                ).items() if value}
            pool.append(card)
    return pool


def build_data():
    # Export all possible fishing boards from the original game function.
    boards = {}
    for cost in (1, 2):
        rows = []
        for center in range(15):
            with patch("Game.outing.random.randrange", return_value=center):
                board = _build_fishing_board(cost)
            assert len(board) == 15
            assert board[center] == ("green" if cost == 1 else "blue")
            assert all(color in FISHING_RARITY_WEIGHTS for color in board)
            rows.append(board)
        boards[str(cost)] = rows

    # For each nonzero rarity weight, test the first and last roll that
    # must yield that rarity in the original implementation.
    boundaries = 0
    for color, weights in FISHING_RARITY_WEIGHTS.items():
        cumulative = 0
        for rarity, weight in weights.items():
            if weight:
                for roll in (cumulative+1, cumulative+weight):
                    with patch("Game.outing.random.randint", return_value=roll):
                        assert _roll_rarity(color) == rarity
                    boundaries += 1
            cumulative += weight
        assert cumulative == 100000

    pools = {kind: fictional_banner(kind) for kind in ("trainee", "support")}
    rates = {kind: calculate_rarity_rates(pool) for kind, pool in pools.items()}
    rng_state = random.getstate()
    random.seed(20261230)
    try:
        for kind, pool in pools.items():
            assert rates[kind] == {1: .79, 2: .18, 3: .03}
            for _ in range(100):
                one = roll_one_from_prepared_pool(kind, {"display_number": 1}, pool)["results"]
                ten = roll_ten_from_prepared_pool(kind, {"display_number": 1}, pool)["results"]
                assert len(one) == 1 and len(ten) == 10
                assert ten[-1]["rarity"] >= 2
                assert all(x in pool for x in one+ten)
    finally:
        random.setstate(rng_state)

    fish = [{"name": fish["name"], "rarity": fish["rarity"]} for fish in FISH_DEFINITIONS.values()]
    print(f"Verified 30 real board layouts, {boundaries} rarity boundaries, "
          "200 one-card and 200 ten-card engine draws, and game-derived support stat bonuses.")
    return dict(boards=boards, fish=fish, fishing_weights=FISHING_RARITY_WEIGHTS,
                pools=pools, rates=rates)


TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>UmaClubBot - Offline minigames</title>
<style>
:root {color-scheme:dark; font-family:system-ui,Segoe UI,sans-serif; background:#313338;color:#dbdee1;line-height:1.5}
*{box-sizing:border-box}body{max-width:1060px;margin:auto;padding:24px}
h1{font-size:1.5rem;color:#f2f3f5;margin:0 0 4px}h2{font-size:1.2rem;color:#f2f3f5;margin:10px 0 8px}h3{font-size:1rem;color:#f2f3f5;margin:14px 0 6px}
p{margin:0 0 12px}.small{font-size:.85rem;color:#b5bac1}.notice{background:#2b2d31;border-left:4px solid #57f287;padding:12px 16px;margin:16px 0}
.panels{display:grid;grid-template-columns:1fr 1fr;gap:16px;align-items:start}.panel{background:#2b2d31;border-radius:6px;padding:18px;border-left:4px solid #5865f2;min-width:0}.panel.gacha{border-left-color:#f1c40f}
.toolbar{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:12px 0}
button,select{font:inherit;border:0;border-radius:4px;padding:8px 12px;color:#fff;background:#5865f2;cursor:pointer}
button.secondary,select{background:#42454d}button:disabled{opacity:.5;cursor:default}button:focus-visible,select:focus-visible{outline:2px solid #fff;outline-offset:3px}
.board{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:6px;margin:12px 0}.spot{background:#17191c;border:2px solid #60646c;min-height:48px;padding:5px}
.spot.black{background:#17191c}.spot.red{background:#b23949}.spot.yellow{background:#ad830a}.spot.green{background:#1f774f}.spot.blue{background:#2261ad}.spot.chosen{outline:3px solid white;outline-offset:1px}
.spot:disabled{opacity:1}.boardcaption{font-size:.82rem;color:#b5bac1}.result{min-height:50px;padding:12px;background:#202225;border-radius:4px}
ul{margin:4px 0;padding-left:22px}.table{width:100%;border-collapse:collapse;font-size:.85rem}td,th{padding:7px 4px;text-align:left;border-bottom:1px solid #42454c}
.tag{display:inline-block;padding:2px 6px;border-radius:4px;font-size:.75rem;font-weight:bold;background:#3b4250}.r1{background:#42454d}.r2{background:#315775}.r3{background:#765a21}
#pull-list{display:flex;flex-direction:column;gap:5px}.card{background:#202225;padding:7px 10px;border-radius:4px;display:grid;grid-template-columns:auto 1fr;gap:5px 8px;align-items:center}
.card .bonus{grid-column:2;font-size:.8rem;color:#b5bac1;overflow-wrap:anywhere}.stats{display:grid;grid-template-columns:1fr 1fr;gap:8px;padding:8px 0;border-bottom:1px solid #42454c}.stats strong{display:block;font-size:1.3rem;color:#f2f3f5}
details{margin-top:15px}#odds-table{overflow-x:auto}summary{cursor:pointer}
@media(max-width:820px){body{padding:14px}.panels{grid-template-columns:1fr}}
</style>
</head>
<body>
<h1>UmaClubBot: optional minigames</h1>
<p>Two small activities from the Discord bot, in an offline practice environment.</p>
<p class="notice"><strong>No real money or game currency.</strong> All attempts are free and unlimited. Cards are fictional, no purchases are possible, and none of the results are saved or sent anywhere.</p>
<div class="panels">
<section class="panel">
<h2>Fishing trip</h2>
<p>Choose a trip mode, then cast at one of 15 hidden spots. The board reveals how close you came to the best spot. Your fish is chosen using the game's rarity weights for that color.</p>
<div class="toolbar"><label for="mode">Trip mode:</label><select id="mode"><option value="1">Standard</option><option value="2">Advanced</option></select><button id="new-trip">Start trip</button></div>
<div id="board" class="board" aria-label="Fishing spots"></div>
<p id="board-caption" class="boardcaption">A new hidden board is ready. Choose a number.</p>
<div id="catch" class="result" aria-live="polite">Pick a spot to see your catch.</div>
<h3>Fish-o-pedia</h3>
<div class="stats"><div>Total catches<strong id="catches">0</strong></div><div>Perfect casts<strong id="perfect">0</strong></div></div>
<table class="table"><thead><tr><th>Fish</th><th>Rarity</th><th>Caught</th></tr></thead><tbody id="fish-collection"></tbody></table>
<div class="toolbar"><button id="fish-reset" class="secondary">Reset collection</button></div>
<details><summary>See the actual fishing probabilities</summary><div id="odds-table"></div></details>
<p class="small">The regular trip's best spot is green; the advanced trip's is blue. Both modes are free here.</p>
</section>
<section class="panel gacha">
<h2>Card collection (gacha)</h2>
<p>Draw fictional racers (trainees) or support cards, one at a time or in a set of 10. In the original bot, trainee cards represent racers and support cards affect their racing stats.</p>
<div class="toolbar"><label for="kind">Pool:</label><select id="kind"><option value="trainee">Trainees</option><option value="support" selected>Support cards</option></select><button id="draw-one">Draw 1</button><button id="draw-ten">Draw 10</button></div>
<div class="stats"><div>Cards drawn<strong id="drawn">0</strong></div><div>Top rarity<strong id="top">0</strong></div></div>
<p id="rates" class="small"></p>
<h3>Latest results</h3><div id="pull-list" aria-live="polite">Choose Draw 1 or Draw 10.</div>
<h3>Top-rarity collection</h3><ul id="top-list"><li>None yet.</li></ul>
<div class="toolbar"><button id="gacha-reset" class="secondary">Reset draws</button></div>
<details><summary>How the support bonuses work</summary><p class="small">The displayed bonuses come from the actual Python stat calculation at zero limit breaks, zero trainee growth bonuses and no scenario link. They are illustrative individual-card effects, not a full build. The race demo separately lets you choose stats; this collection does not change it.</p></details>
</section>
</div>
<p class="small" style="margin-top:18px">This browser implementation uses the original Python fishing boards and weights, a fictional card pool with clearly identified example rates, and the same first-nine and guaranteed-tenth weighted draw logic. The stat bonuses are calculated by the actual game code. It is not a live Discord session, and does not reproduce artwork, rewards, ownership or economy systems.</p>
<script id="payload" type="application/json">__DATA__</script>
<script>
"use strict";
const data=JSON.parse(document.getElementById("payload").textContent);
const $=id=>document.getElementById(id);
const cap=s=>s.charAt(0).toUpperCase()+s.slice(1);
const pct=x=>(100*x).toFixed(2).replace(/\.?0+$/,"")+"%";
function element(tag,text,cls){const e=document.createElement(tag);if(text!==undefined)e.textContent=text;if(cls)e.className=cls;return e}
function weighted(items,weight,rng=Math.random){
 const total=items.reduce((sum,item)=>sum+weight(item),0);
 if(!(total>0))throw new Error("Empty weighted selection");
 let value=rng()*total;
 for(const item of items){const w=weight(item);if(w>0&&value<w)return item;value-=w;}
 return items.filter(item=>weight(item)>0).at(-1);
}
function rollCatch(color,rng=Math.random){
 const rarity=weighted(Object.keys(data.fishing_weights[color]),r=>data.fishing_weights[color][r],rng);
 return data.fish.find(f=>f.rarity===rarity);
}
function drawBatch(kind,count,rng=Math.random){
 const pool=data.pools[kind],results=[];
 for(let i=0;i<count;i++){
   if(count===10&&i===9){
     const rarity=rng()<data.rates[kind]["3"]?3:2;
     results.push(weighted(pool.filter(c=>c.rarity===rarity),c=>c.weight,rng));
   }else results.push(weighted(pool,c=>c.weight,rng));
 }
 return results;
}
let mode="1",board=[],chosen=-1,catches=0,perfect=0,fishes={};
function updateFish(){
 $("catches").textContent=catches;$("perfect").textContent=perfect;
 const body=$("fish-collection");body.replaceChildren();
 data.fish.forEach(f=>{const tr=element("tr");[f.name,cap(f.rarity),fishes[f.name]||0].forEach(v=>tr.append(element("td",v)));body.append(tr)});
}
function renderBoard(){
 $("board").replaceChildren();
 board.forEach((color,index)=>{
   const b=element("button",String(index+1),"spot"+(chosen>=0?" "+color:"")+(chosen===index?" chosen":""));
   b.disabled=chosen>=0;b.title=chosen>=0?cap(color):"Hidden spot "+(index+1);
   b.setAttribute("aria-label",chosen>=0?"Spot "+(index+1)+", "+color:"Choose spot "+(index+1));
   b.addEventListener("click",()=>cast(index));$("board").append(b);
 });
}
function newTrip(){
 mode=$("mode").value;
 board=[...data.boards[mode][Math.floor(Math.random()*15)]];
 chosen=-1;renderBoard();
 $("board-caption").textContent="A new hidden board is ready. Choose a number.";
 $("catch").textContent="Pick a spot to see your catch.";
}
function cast(index){
 if(chosen>=0)return;
 chosen=index;const color=board[index],f=rollCatch(color),best=mode==="1"?"green":"blue";
 catches++;fishes[f.name]=(fishes[f.name]||0)+1;const hit=color===best;if(hit)perfect++;
 $("catch").replaceChildren(element("strong",f.name+" ("+cap(f.rarity)+")"),document.createElement("br"),
 document.createTextNode(cap(color)+" spot"+(hit?" - Perfect cast!":"")));
 $("board-caption").textContent="Board revealed. Start another trip to cast again.";
 updateFish();renderBoard();
}
$("new-trip").onclick=newTrip;
$("mode").onchange=newTrip;
$("fish-reset").onclick=()=>{catches=perfect=0;fishes={};updateFish();newTrip()};
const odds=element("table",undefined,"table"),oh=element("thead"),or=element("tr");
["Spot",...data.fish.map(f=>cap(f.rarity))].forEach(x=>or.append(element("th",x)));
oh.append(or);odds.append(oh);
for(const [color,weights] of Object.entries(data.fishing_weights)){
 const tr=element("tr");tr.append(element("td",cap(color)));
 data.fish.forEach(f=>tr.append(element("td",pct(weights[f.rarity]/100000))));odds.append(tr);
}
$("odds-table").append(odds);
let total=0,highCount=0,collected=new Map;
function renderGacha(results=null){
 $("drawn").textContent=total;$("top").textContent=highCount;
 const kind=$("kind").value, labels=kind==="support"?["R","SR","SSR"]:["1 star","2 stars","3 stars"];
 $("rates").textContent="Fictional example pool: "+labels.map((x,i)=>x+" "+pct(data.rates[kind][String(i+1)])).join(" / ")+". The 10th card is "+labels[1]+" or better; the top rate stays the same.";
 if(results!==null){
  $("pull-list").replaceChildren();
  if(!results.length)$("pull-list").textContent="Choose Draw 1 or Draw 10.";
  results.forEach((card,i)=>{
    const row=element("div",undefined,"card");
    row.append(element("span",card.rarity_name,"tag r"+card.rarity),element("strong",(i+1)+". "+card.display_name));
    if(card.bonus)row.append(element("span",Object.entries(card.bonus).map(([k,v])=>cap(k)+" +"+v).join(" / "),"bonus"));
    $("pull-list").append(row);
  });
 }
 const list=$("top-list");list.replaceChildren();
 if(!collected.size)list.append(element("li","None yet."));
 for(const {name,count,label} of collected.values())list.append(element("li",name+" ("+label+") x"+count));
}
function draw(count){
 const kind=$("kind").value,results=drawBatch(kind,count);
 total+=results.length;
 for(const card of results){if(card.rarity===3){highCount++;const key=kind+":"+card.id,old=collected.get(key);collected.set(key,{name:card.display_name,label:card.rarity_name,count:(old?old.count:0)+1})}}
 renderGacha(results);
}
$("draw-one").onclick=()=>draw(1);$("draw-ten").onclick=()=>draw(10);
$("kind").onchange=()=>renderGacha([]);
$("gacha-reset").onclick=()=>{total=highCount=0;collected.clear();renderGacha([])};
newTrip();updateFish();renderGacha([]);
if(new URLSearchParams(location.search).has("selftest")){
 let checks=0;
 function ok(x){if(!x)throw new Error("Self-test failure at "+checks);checks++}
 ok($("board").children.length===15);
 for(const m of ["1","2"]){$("mode").value=m;$("mode").dispatchEvent(new Event("change"));const n=board.indexOf(m==="1"?"green":"blue");$("board").children[n].click();ok(chosen===n);ok(perfect===Number(m));ok([...$("board").children].every(b=>b.disabled));ok($("catch").textContent.includes("Perfect cast"));}
 $("fish-reset").click();ok(catches===0&&perfect===0);
 for(const color of Object.keys(data.fishing_weights)){
  const weights=data.fishing_weights[color];let cumulative=0;
  for(const rarity of Object.keys(weights)){if(weights[rarity]>0)ok(rollCatch(color,()=>(cumulative+.5)/100000).rarity===rarity);cumulative+=weights[rarity]}
 }
 for(const kind of ["trainee","support"]){
  $("kind").value=kind;$("kind").dispatchEvent(new Event("change"));
  $("gacha-reset").click();$("draw-ten").click();ok(total===10&&$("pull-list").children.length===10);
  ok($("pull-list").lastChild.firstChild.textContent!==(kind==="support"?"R":"1 star"));
  $("draw-one").click();ok(total===11&&$("pull-list").children.length===1);
  for(let i=0;i<200;i++)ok(drawBatch(kind,10)[9].rarity>=2);
 }
 $("gacha-reset").click();ok(total===0&&highCount===0&&collected.size===0);
 document.body.dataset.minigameTest="passed-"+checks;
}
</script>
</body></html>
"""


def main():
    data = build_data()
    output = HERE / "minigames-demo.html"
    output.write_text(TEMPLATE.replace("__DATA__", json.dumps(data, ensure_ascii=True).replace("<", "\\u003c")),
                      encoding="utf-8", newline="\n")
    print(f"Wrote {output.name} ({output.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
