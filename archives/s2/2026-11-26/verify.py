"""Independent S2 B-plan replication from the unadjusted Sina bars and factor file."""
from pathlib import Path
from decimal import Decimal, ROUND_HALF_UP, ROUND_FLOOR
from statistics import median
import json
import math
import pandas as pd
from acquire import ROOT,T,PREV,BEGIN,cached,save,sessions

CODE="600628"
expected=next(row for row in json.loads((ROOT/"screen_core.json").read_text()) if row["code"]==CODE)
raw = next(r for r in (cached("sina_recheck_"+CODE),cached("sina_"+CODE),cached("sina_alt_"+CODE)) if isinstance(r,list) and r)
data = pd.DataFrame(raw)
data = data.loc[data.day.between(BEGIN,T)].copy()
data[["open","close","high","low","volume"]]=data[["open","close","high","low","volume"]].apply(pd.to_numeric)
data=data.loc[data.volume.gt(0)].set_index("day").sort_index()
assert not data.index.duplicated().any()
cal=sessions(BEGIN,T)
assert list(data.index)==cal
# Provider adjustment factor is constant throughout the largest used window.
factor = json.JSONDecoder().raw_decode((ROOT/"raw"/f"factor_{CODE}.txt").read_text().split("=",1)[1].lstrip())[0]["data"]
factor = sorted((z for z in factor if z["d"]<=T), key=lambda x:x["d"])
used_start=data.index[-61]
assert factor[-1]["d"]<used_start
num = data.copy()
num["med20"]=num.volume.shift(1).rolling(20).median()
num["vr"]=num.volume/num.med20
num["h5"]=num.high.shift(1).rolling(5).max()
prior_cent=num.close.shift(1).mul(100).round()
# Integers in cents, half upward, invariant to binary float at .5 cases.
num["upper"]=((prior_cent*11+5)//10)/100
trial=num.iloc[-41:-1]
chosen=trial.loc[trial.close.gt(trial.open)&trial.close.lt(trial.upper)&trial.close.gt(trial.h5)&trial.vr.gt(1)]
assert list(chosen.index)==[d for d,_ in expected["trial_dates_vr"]]
for (day,ratio),(_,bar) in zip(expected["trial_dates_vr"],chosen.iterrows()):
    assert math.isclose(ratio,bar.vr,rel_tol=1e-12)
assert sum(chosen.vr.ge(3))>=1
l20=num.loc[T,"close"]/num.reindex(cal[-20:]).low.min()-1
pre=num.loc[PREV,"close"]/num.reindex(cal[-21:-1]).low.min()-1
ma=num.close.rolling(60).mean().loc[T]
tr=pd.concat([num.high-num.low,(num.high-num.close.shift(1)).abs(),(num.low-num.close.shift(1)).abs()],axis=1).max(axis=1).tail(20)
atr=round(tr.mean(),10)
pmax=(Decimal(str(num.loc[T,"close"]))+Decimal(str(atr))/2).quantize(Decimal(".01"),rounding=ROUND_FLOOR)
for k,value in [("L20",l20),("L20_pre",pre),("MA60",ma),("ATR20_raw",atr),("Pmax",float(pmax))]:
    assert math.isclose(expected[k],value,rel_tol=1e-12), (k,expected[k],value)
quotes=json.loads((ROOT/"quotes.json").read_text())
quote=quotes[CODE]
vol,num_shares=int(num.loc[T,"volume"]),646875384
turnover=100*vol/num_shares
assert abs(expected["turnover_pct"]-turnover)<=100*100/num_shares
assert abs(float(quote["turnover"])-turnover)<.005
assert quote["close"]==quote["upper"]==int(num.loc[T,"close"]*100+0.1)
assert round(num.loc[PREV,"close"],2)==5.80<round(num.loc[PREV,"upper"],2)
assert math.isclose(num.loc[T,"volume"]/num.loc[PREV,"volume"],expected["T_to_prev_volume"],rel_tol=1e-12)
minute=cached("sina_1m_"+CODE)
minute=sorted((a for a in minute if a["day"][:10]==T and int(a["volume"])>0 and "09:31:00"<=a["day"][11:]<="15:00:00"),key=lambda z:z["day"])
assert len(minute)==len({a["day"] for a in minute}) and minute[-1]["day"]==T+" 15:00:00"
seal=next(a for a in minute if Decimal(a["close"])==Decimal("6.38"))
broken=next(a for a in minute if a["day"]>seal["day"] and Decimal(a["low"])<Decimal("6.38"))
resealed=next(a for a in minute if a["day"]>broken["day"] and Decimal(a["close"])==Decimal("6.38"))
raw_tencent=cached("tencent_minute_path_"+CODE)["data"]["sh"+CODE]["data"]
assert raw_tencent["date"].replace("-","")==T.replace("-","")
tx_path={z.split()[0]:Decimal(z.split()[1]) for z in raw_tencent["data"]}
assert tx_path["0932"]==tx_path["0946"]==Decimal("6.38") and tx_path["0944"]<Decimal("6.38")
verify={"code":CODE,"data":"独立新浪未复权日线、Sina复权因子、Pandas向量化、CNINFO股本及独立分时",
        "sample_days":len(data),"max_window_start":used_start,"latest_factor_date":factor[-1]["d"],
        "latest_factor":factor[-1]["f"],"trial_windows":[[d,row.vr,row.med20,row.h5,row.upper] for d,row in chosen.iterrows()],
        "l20":float(l20),"l20_pre":float(pre),"ma60":float(ma),"atr20_raw":atr,"pmax":float(pmax),"volume_ratio":float(num.loc[T,"volume"]/num.loc[PREV,"volume"]),
        "official_total_shares":num_shares,"turnover_reproduced":turnover,"minute_observations":len(minute),
        "sina_reseal_observations":[seal,broken,resealed],"tencent_reseal_times":["09:32","09:44","09:46"],
        "status":"通过"}
save(ROOT/"independent_recheck.json",verify)
print(json.dumps(verify,ensure_ascii=False))
