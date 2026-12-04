"""Known-future covariates of Timestral against the measured correction, on the replayed holidays (results/note.json).

    PYTHONPATH=. uv run python scripts/compare_covariates.py
"""
import json, numpy as np, pandas as pd
from aot import forecast as F, note as N
from aot.store import Store, regular_series, series_sql
st=Store(); st.load_series("paris_bike_year"); df=st.session.query(series_sql("paris_bike_year"),"DataFrame"); st.close()
y=regular_series(df.t,df.v); local=y.index.tz_convert("Europe/Paris"); v=y.to_numpy(dtype=np.float32)
ev=N.events(); days=set(ev.date); hol=np.isin(np.array(local.date), list(days)).astype(np.float32)
M=F._load_timestral(); old={r["day"]:r for r in json.load(open("results/note.json"))}
rows=[]
for d,r in old.items():
    here=np.array([str(x)==d for x in local.date]); s=int(np.argmax(here)); H=int(here.sum())
    def go(known): 
        fc=M.forecast(v[None,None,:s],prediction_length=H,known_covariates=np.stack(known)[None] if known else None)
        return float(fc.median.reshape(-1).sum())
    e=s+H
    dow=np.array([x.weekday()>4 for x in local[:e]]).astype(np.float32)
    rows.append(dict(jour=d,sans=r["without"],rapport=r["with"],cov=round(go([hol[:e]])),cov_ferie_ou_we=round(go([np.maximum(hol[:e],dow)])),reel=r["counted"]))
t=pd.DataFrame(rows); print(t.to_string(index=False))
for c in ("sans","rapport","cov","cov_ferie_ou_we"): print(c, "erreur moyenne", round((t[c]-t.reel).abs().mean()), "| plus proche que sans:", int(((t[c]-t.reel).abs()<(t.sans-t.reel).abs()).sum()))

