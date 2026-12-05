#!/usr/bin/env python3
"""Public Binance Spot scanner; paper ledger only, no order endpoints."""
import json, urllib.request, urllib.parse, math, sys
from pathlib import Path
from datetime import datetime, timezone, timedelta

STATE=Path("data/state.json"); REPORT=Path("reports/latest.md")
START=100.0; FEE=.001; RISK=.01; MAX_NOTIONAL=.30; DETAIL=30
BASE="https://api.binance.com"
STABLE={"USDT","USDC","FDUSD","TUSD","BUSD","DAI","USDP","USTC"}
LEV=("UP","DOWN","BULL","BEAR")

def utc(): return datetime.now(timezone.utc)
def stamp(t): return t.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00","Z")
def get(path,params=None):
    url=BASE+path+("?"+urllib.parse.urlencode(params) if params else "")
    req=urllib.request.Request(url,headers={"User-Agent":"spot-paper-monitor/1.0"})
    with urllib.request.urlopen(req,timeout=20) as r: return json.loads(r.read())
def ema(a,n):
    if len(a)<n:return None
    v=sum(a[:n])/n; k=2/(n+1)
    for x in a[n:]:v=x*k+v*(1-k)
    return v
def rsi(a,n=14):
    ds=[a[i]-a[i-1] for i in range(len(a)-n,len(a))]
    g=sum(max(x,0) for x in ds)/n; l=sum(max(-x,0) for x in ds)/n
    return 100 if l==0 else 100-100/(1+g/l)
def calc(ks):
    c=ks[:-1]
    if len(c)<60:return None
    cl=[float(x[4]) for x in c]; hi=[float(x[2]) for x in c]; lo=[float(x[3]) for x in c]; vol=[float(x[5]) for x in c]
    dif=[]
    for i in range(26,len(cl)+1): dif.append(ema(cl[:i],12)-ema(cl[:i],26))
    sig=ema(dif,9)
    tr=[max(hi[i]-lo[i],abs(hi[i]-cl[i-1]),abs(lo[i]-cl[i-1])) for i in range(1,len(cl))]
    av=sum(vol[-21:-1])/20
    return dict(close=cl[-1],ema20=ema(cl,20),ema50=ema(cl,50),rsi=rsi(cl),
      macd=dif[-1]-sig if sig is not None else None,atr=sum(tr[-14:])/14,
      vr=vol[-1]/av if av else 0,candle=int(c[-1][0]),high=hi[-1],low=lo[-1])
def load():
    if STATE.exists():return json.loads(STATE.read_text())
    return dict(status="idle",cash=START,position=None,trades=[],scans=0,last_candles={})
def save(s):
    STATE.parent.mkdir(parents=True,exist_ok=True); STATE.write_text(json.dumps(s,indent=2)+"\n")
def run(start=False):
    s=load()
    if start or s["status"]=="idle":
        t=utc(); s=dict(status="active",cash=START,position=None,trades=[],scans=0,
          started=stamp(t),ends=stamp(t+timedelta(hours=24)),last_candles={})
    if s["status"]!="active":
        print("Session inactive. Run workflow manually with start_session=true."); return
    if utc()>=datetime.fromisoformat(s["ends"].replace("Z","+00:00")):
        s["status"]="completed"; save(s); REPORT.parent.mkdir(parents=True,exist_ok=True)
        REPORT.write_text("# Paper monitor\n\n24-hour session completed.\n"); print("Session completed."); return
    info=get("/api/v3/exchangeInfo")
    eligible={x["symbol"] for x in info["symbols"] if x.get("status")=="TRADING" and x.get("quoteAsset")=="USDT" and x.get("isSpotTradingAllowed",False) and x.get("baseAsset") not in STABLE and not x.get("baseAsset","").endswith(LEV)}
    ticks=[x for x in get("/api/v3/ticker/24hr") if x["symbol"] in eligible]
    ticks.sort(key=lambda x:float(x.get("quoteVolume",0)),reverse=True)
    top=ticks[:DETAIL]; opp=[]; warnings=[]
    for t in top:
        try:
            d=calc(get("/api/v3/klines",{"symbol":t["symbol"],"interval":"1h","limit":100}))
            if not d:continue
            checks=[d["close"]>d["ema20"],d["ema20"]>d["ema50"],50<=d["rsi"]<=68,d["macd"] is not None and d["macd"]>0,d["vr"]>=1.1]
            score=sum(checks)
            if score>=4 and d["atr"]>0:opp.append(dict(symbol=t["symbol"],score=score,price=float(t["lastPrice"]),change=float(t["priceChangePercent"]),qv=float(t["quoteVolume"]),**d))
        except Exception as e:warnings.append(t["symbol"]+": "+str(e))
    opp.sort(key=lambda x:(x["score"],x["qv"]),reverse=True)
    s["scans"]+=1; s["updated"]=stamp(utc())
    p=s.get("position")
    if p:
        tk=next((x for x in ticks if x["symbol"]==p["symbol"]),None)
        if tk:
            p["mark"]=float(tk["lastPrice"])
            k=get("/api/v3/klines",{"symbol":p["symbol"],"interval":"1h","limit":3})
            last=k[-2]; lo=float(last[3]); hi=float(last[2]); exitp=None; reason=None
            if int(last[0])>p.get("entry_candle",0):
                if lo<=p["stop"]:exitp=p["stop"];reason="stop"
                elif hi>=p["target"]:exitp=p["target"];reason="target"
            if exitp is not None:
                proceeds=p["qty"]*exitp*(1-FEE); pnl=proceeds-p["cost"]
                s["cash"]+=proceeds;s["trades"].append(dict(symbol=p["symbol"],entry=p["entry"],exit=exitp,pnl=round(pnl,6),fees=round(p["buy_fee"]+p["qty"]*exitp*FEE,6),reason=reason,closed=stamp(utc())))
                s["position"]=None
            else:p["unrealized"]=p["qty"]*p["mark"]-p["cost"]
    if not s.get("position"):
        for o in opp:
            if s["last_candles"].get(o["symbol"])==o["candle"]:continue
            s["last_candles"][o["symbol"]]=o["candle"]
            entry=o["price"]; stop=entry-1.5*o["atr"]; qty=min((s["cash"]*RISK)/(entry-stop),(s["cash"]*MAX_NOTIONAL)/entry)
            cost=qty*entry*(1+FEE)
            if qty>0 and cost<=s["cash"]:
                s["cash"]-=cost;s["position"]=dict(symbol=o["symbol"],entry=entry,mark=entry,stop=stop,target=entry+2*(entry-stop),qty=qty,cost=cost,buy_fee=qty*entry*FEE,entry_candle=o["candle"],unrealized=-qty*entry*FEE,opened=stamp(utc()));break
    p=s.get("position"); unreal=p["qty"]*p["mark"]-p["cost"] if p else 0
    equity=s["cash"]+(p["qty"]*p["mark"] if p else 0); realized=sum(x["pnl"] for x in s["trades"])
    fees=sum(x.get("fees",0) for x in s["trades"])+(p.get("buy_fee",0) if p else 0)
    s.update(equity=round(equity,6),realized=round(realized,6),unrealized=round(unreal,6),return_pct=round((equity/START-1)*100,3))
    lines=["# Binance Spot USDT — paper monitor",f"- Status: **{s['status']}** | Scan {s['scans']}",f"- Updated: {s['updated']} UTC",f"- Session: {s['started']} → {s['ends']}",f"- Universe screened: {len(ticks)} spot USDT pairs; detailed 1h charts: {len(top)} highest-volume pairs",f"- Cash: **USD {s['cash']:.2f}** | Equity: **USD {equity:.2f}** | Return: **{s['return_pct']:.2f}%**",f"- Realized P&L: USD {realized:.2f} | Unrealized P&L: USD {unreal:.2f} | Estimated fees: USD {fees:.2f}"]
    lines+=["","## Open paper position"]
    lines += [f"- {p['symbol']} entry {p['entry']:.6g}; mark {p['mark']:.6g}; stop {p['stop']:.6g}; target {p['target']:.6g}" if p else "- None; holding USDT."]
    lines+=["","## Qualified opportunities"]
    lines += [f"- **{o['symbol']}** score {o['score']}/5; price {o['price']:.6g}; RSI {o['rsi']:.1f}; 24h {o['change']:+.2f}%; relative volume {o['vr']:.2f}x" for o in opp[:10]] or ["- No setup passed the confirmation rules."]
    lines+=["","## Recent closed paper trades"]+[f"- {x['symbol']} {x['reason']}; P&L USD {x['pnl']:.2f}; {x['closed']}" for x in s["trades"][-10:]]
    if not s["trades"]:lines+=["- No completed trades."]
    lines+=["","> Public market data only. Simulated entries/exits, 0.1% fee per side, no slippage. No API key or real order functionality."]
    if warnings:lines+=["",f"> {len(warnings)} pair candle request(s) failed; see workflow logs."]
    save(s);REPORT.parent.mkdir(parents=True,exist_ok=True);REPORT.write_text("\n".join(lines)+"\n");print("\n".join(lines))
if __name__=="__main__":
    try:run("--start" in sys.argv)
    except Exception as e:print("Scanner failed safely:",e,file=sys.stderr);raise
