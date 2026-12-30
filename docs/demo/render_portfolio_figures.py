"""Render original README visuals from deterministic synthetic race data.

Run from the repository root after generating the race trace:
    python docs/demo/render_portfolio_figures.py
"""
from pathlib import Path
import json
import os

from PIL import Image, ImageDraw, ImageFont


ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "images"
TRACE = json.loads((Path(__file__).with_name("race_trace.json")).read_text(encoding="utf-8"))
BG = "#111827"
PANEL = "#1b2639"
PANEL2 = "#223047"
LINE = "#33445c"
TEXT = "#f2f6ff"
SOFT = "#a9bbd3"
MINT = "#64ddc2"
CORAL = "#fb9385"
GOLD = "#f8c872"
BLUE = "#7fc4ff"


def font(size, bold=False):
    windows = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    for path in [windows / ("segoeuib.ttf" if bold else "segoeui.ttf"),
                 Path("/usr/share/fonts/truetype/dejavu") / ("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf")]:
        if path.is_file():
            return ImageFont.truetype(str(path), size)
    return ImageFont.load_default(size=size)


def label(draw, xy, s, size=25, fill=TEXT, bold=False, anchor=None):
    draw.text(xy, s, font=font(size, bold), fill=fill, anchor=anchor)


def round_rect(draw, box, fill=PANEL, radius=22, outline=None, width=1):
    draw.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=width)


def badge(draw, xy, text, color=MINT, bg="#173b3b", size=22):
    x, y = xy
    w = draw.textlength(text, font=font(size, True)) + 32
    round_rect(draw, (x, y, x+w, y+42), bg, 15)
    label(draw, (x+16,y+8), text, size, color, True)
    return w


def overview():
    img = Image.new("RGB", (1600, 850), BG)
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, 1600, 8), fill=MINT)
    badge(d, (58, 42), "UMACLUBBOT  /  PROJECT OVERVIEW")
    label(d, (58, 112), "One club. A whole racing game.", 58, bold=True)
    label(d, (58, 192), "Club administration and strategic racing, inside Discord.", 30, SOFT)
    box_top=272
    round_rect(d,(58,box_top,796,729),PANEL,24)
    round_rect(d,(820,box_top,1542,729),PANEL,24)
    label(d,(90,302),"01   CLUB MANAGEMENT",26,MINT,True)
    label(d,(90,349),"Tools for officers and members",34, TEXT,True)
    features=[("Membership","Approved club / trainer linking"),
              ("Reporting","Weekly and monthly summaries"),
              ("Governance","Quotas, awards and audit records"),
              ("Onboarding","Scoped verification and permissions")]
    y=420
    for main,desc in features:
        d.rounded_rectangle((90,y+5,110,y+25),radius=5,fill=MINT)
        label(d,(130,y-5),main,25,TEXT,True)
        label(d,(130,y+31),desc,22,SOFT)
        y+=75
    label(d,(850,302),"02   GAME SYSTEMS",26,CORAL,True)
    label(d,(850,349),"Persistent progression and races",34,TEXT,True)
    features2=[("Builds","Trainees, support cards and items"),
               ("Strategy","Run / recover / tactical contact"),
               ("PvE","Legends, raids and world bosses"),
               ("Competition","Club leagues and rewards")]
    y=420
    for main,desc in features2:
        d.rounded_rectangle((850,y+5,870,y+25),radius=5,fill=CORAL)
        label(d,(890,y-5),main,25,TEXT,True)
        label(d,(890,y+31),desc,22,SOFT)
        y+=75
    label(d,(58,771),"Python 3.14   /   discord.py   /   SQLite + PostgreSQL",25,SOFT)
    label(d,(1542,771),"Illustrative product diagram",22,SOFT,anchor="ra")
    return img


def plot_panel(d, box, case, metric, title, units, max_y, ticks):
    x0,y0,x1,y1=box
    round_rect(d,box,PANEL,20)
    label(d,(x0+24,y0+18),title,30,TEXT,True)
    label(d,(x0+24,y0+58),units,20,SOFT)
    left,top,right,bottom=x0+90,y0+108,x1-35,y1-56
    turns=len(case["frames"])-1
    for tick in ticks:
        y=bottom-(bottom-top)*tick/max_y
        d.line((left,y,right,y),fill=LINE,width=2)
        label(d,(left-15,y),str(tick),17,SOFT,anchor="rm")
    for turn in range(0,turns+1,4):
        x=left+(right-left)*turn/turns
        d.line((x,top,x,bottom),fill=LINE,width=1)
        label(d,(x,bottom+14),str(turn),17,SOFT,anchor="mt")
    colors=[BLUE,"#84a8fa","#9de4ed",CORAL,"#f3be8b","#f7a9d3"]
    for idx,racer in enumerate(case["frames"][0]["racers"]):
        name=racer["name"]
        pts=[]
        for frame in case["frames"]:
            r=next(r for r in frame["racers"] if r["name"]==name)
            value=r[metric] if metric!="stamina" else 100*r["stamina"]/r["maximum"]
            pts.append((left+(right-left)*frame["turn"]/turns,
                        bottom-(bottom-top)*max(0,min(max_y,value))/max_y))
        c=colors[idx]
        d.line(pts,fill=c,width=4 if name==case["winner"] else 3,joint="curve")
        d.ellipse((pts[-1][0]-4,pts[-1][1]-4,pts[-1][0]+4,pts[-1][1]+4),fill=c)
    label(d,(right,bottom+27),"Turn",16,SOFT,anchor="ra")


def race():
    case=TRACE["Tactical contact"]
    img=Image.new("RGB",(1600,1100),BG)
    d=ImageDraw.Draw(img)
    d.rectangle((0,0,1600,8),fill=CORAL)
    badge(d,(56,42),"OFFLINE SYNTHETIC ENGINE RUN",MINT)
    label(d,(56,110),"A tactical race, turn by turn",54,TEXT,True)
    label(d,(56,182),"Six fictional racers / 1,600 m / fixed seed 20261230",27,SOFT)
    badge(d,(56,232),f"WINNER  {case['winner']}",CORAL,"#492e38",23)
    badge(d,(375,232),f"{case['turns']} TURNS",GOLD,"#433629",23)
    plot_panel(d,(56,301,790,775),case,"distance","Distance","Race progress (metres)",1600,[0,400,800,1200,1600])
    plot_panel(d,(810,301,1544,775),case,"stamina","Stamina","Remaining energy (%)",100,[0,25,50,75,100])
    labels=["Azure 1","Azure 2","Azure 3","Coral 1","Coral 2","Coral 3"]
    colors=[BLUE,"#84a8fa","#9de4ed",CORAL,"#f3be8b","#f7a9d3"]
    x=77
    for name,c in zip(labels,colors):
        d.line((x,815,x+36,815),fill=c,width=5)
        label(d,(x+48,815),name,21,SOFT,anchor="lm")
        x+=245
    round_rect(d,(56,861,1544,1014),PANEL2,20)
    label(d,(80,878),"ALTERNATIVE ACTION POLICIES  /  ACTUAL OUTCOMES",23,MINT,True)
    x=80
    for p,details in TRACE.items():
        label(d,(x,927),p,23,TEXT,True)
        label(d,(x,962),f"{details['winner']} won  ·  {details['turns']} turns",21,SOFT)
        x+=489
    label(d,(56,1048),"Actual RaceState trace from Game/race_engine.py. Demonstration, not a balance benchmark.",22,SOFT)
    return img


def markdown_text(text):
    # Strip presentation markup and inline emoji for a font-independent
    # offline reconstruction. These labels originate in the actual embeds.
    return "".join(c for c in text.replace("**","").replace("`","")
                   if ord(c)<0x1f000).strip()


def render_embed_preview():
    data=json.loads(Path(__file__).with_name("embed_preview.json").read_text(encoding="utf-8"))
    public=data["public_embed"]
    private=data["private_embed"]
    img=Image.new("RGB",(1600,1130),BG)
    d=ImageDraw.Draw(img)
    d.rectangle((0,0,1600,8),fill=BLUE)
    badge(d,(56,42),"OFFLINE DISCORD UI RECONSTRUCTION",MINT)
    label(d,(56,110),"The race interface in action",54,TEXT,True)
    label(d,(56,182),"Actual generated embed text and action components / synthetic Turn 9",26,SOFT)
    left=(56,253,790,969)
    right=(810,253,1544,969)
    round_rect(d,left,"#242831",20)
    round_rect(d,right,"#242831",20)
    d.rectangle((56,275,63,947),fill=GOLD)
    d.rectangle((810,275,817,947),fill=BLUE)
    label(d,(82,271),"PUBLIC RACE MESSAGE",20,GOLD,True)
    label(d,(82,311),markdown_text(public["title"]),35,TEXT,True)
    y=360
    for line in public["description"].splitlines():
        label(d,(82,y),markdown_text(line),22,SOFT)
        y+=29
    y=532
    for team,field in enumerate(public["fields"],1):
        color=BLUE if team==1 else CORAL
        label(d,(82,y),field["name"],25,color,True)
        y+=40
        for r in (r for r in data["frame"]["racers"] if r["team"]==team):
            label(d,(82,y+2),r["name"],22,TEXT,True)
            bar_left,bar_right=226,570
            round_rect(d,(bar_left,y+6,bar_right,y+23),"#394150",8)
            fill=max(8,(bar_right-bar_left)*r["distance"]/1600)
            round_rect(d,(bar_left,y+6,bar_left+fill,y+23),color,8)
            label(d,(758,y+14),f"{r['distance']:,.1f} m",21,SOFT,anchor="rm")
            y+=41
        y+=5
    d.line((82,889,764,889),fill="#444a58",width=1)
    label(d,(82,907),"Actions submitted: 0/2",20,SOFT)
    label(d,(82,932),"Missing actions lock automatically at the deadline.",16,SOFT)
    label(d,(836,271),"PRIVATE ACTION PANEL",20,BLUE,True)
    label(d,(836,311),markdown_text(private["title"]),34,TEXT,True)
    y=383
    selects=[row["components"][0] for row in data["private_components"] if row["components"][0]["type"]==3]
    racer_rows=[r for r in data["frame"]["racers"] if r["team"]==1]
    for idx,(r,select) in enumerate(zip(racer_rows,selects)):
        label(d,(836,y),r["name"],25,TEXT,True)
        label(d,(1518,y+17),f"Stamina  {r['stamina']:,.1f}/{r['maximum']:,.1f}",21,SOFT,anchor="rm")
        default=next((opt["label"] for opt in select["options"] if opt.get("default")),select["options"][0]["label"])
        round_rect(d,(836,y+38,1518,y+91),"#333946",10,outline="#535a70",width=1)
        label(d,(857,y+55),default,22,TEXT)
        label(d,(1494,y+61),"▼",17,SOFT,anchor="rm")
        label(d,(836,y+101),"Available: " + " / ".join(opt["label"] for opt in select["options"]),20,SOFT)
        if idx==0:
            options=[opt for opt in select["options"] if opt["value"].startswith("push")]
            if options: label(d,(836,y+128),f"{options[0]['label']}: {options[0]['description']}",17,CORAL)
        y+=173
    # Real component labels from the generated Discord views.
    px=56
    for i,button in enumerate(data["public_components"][0]["components"]):
        w=int(d.textlength(button["label"],font=font(23,True)))+42
        round_rect(d,(px,992,px+w,1044),"#5865f2" if i==0 else "#424957",12)
        label(d,(px+w/2,1018),button["label"],23,TEXT,True,anchor="mm")
        px+=w+12
    button=data["private_components"][-1]["components"][0]["label"]
    w=int(d.textlength(button,font=font(23,True)))+46
    round_rect(d,(810,992,810+w,1044),"#248451",12)
    label(d,(810+w/2,1018),button,23,TEXT,True,anchor="mm")
    label(d,(56,1083),"Rendered from actual discord.py payloads; no Discord login, real trainer, or live message used.",22,SOFT)
    return img


if __name__=="__main__":
    OUT.mkdir(parents=True,exist_ok=True)
    overview().save(OUT/"project-overview.png",optimize=True)
    race().save(OUT/"race-engine-trace.png",optimize=True)
    render_embed_preview().save(OUT/"race-interface.png",optimize=True)
