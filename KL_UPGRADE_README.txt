V335 additive paper upgrade: 62 -> 69. Same SQLite DB, no reset.
Start: cd /opt/LighterBot_Ubuntu; git pull --ff-only origin main
Then: bash UPGRADE_KL.sh && bash START_KL.sh
Preflight runs offline tests while old service is running, checks free
space and exact base module hashes. Stops paper service, makes a verified
SQLite backup under /root/paper335-before-kl.*, copies only four server
modules, preserves runner (including local host setting) and data dir.
No old DB/334 deletion. Old run starts/positions/trades/balance retained.
Do not rerun original INSTALL.sh or reset accounts. New 7-account group
starts only new accounts after warmup. Existing enabled flags restore.
If any preflight fails, don't force reset or delete files; send error.
If stopped and backup fails, old service definition is unchanged; inspect.

New fixed candidates: MAIN38I4 (33 patterns, 38I without Bullish Engulfing,
SL1.6/TP.16), J3/J4/J5/J6 (32 patterns, 38J additionally without Bullish
Engulfing; SL/TP 1.6/.16, .8/.16, .3/.16, 1.4/.4).
K/L start from same 34 patterns as I (ATR10, SL1.6/TP.16, 15m 24/7).
K baseline shadow PF gate after 20 samples, PF<1 pause, fresh PF>1.2
reactivate. No-loss positive evidence qualifies, all-zero doesn't.
L same gate plus stored per-pattern SL/TP mapping. 176 paired alternatives,
SL .1..1.6, TP .1..1 step .1 plus .16. Freeze one candidate after >=20
complete training cohorts meeting stricter net/PF/wins/DD/avg loss
requirements, then >=80 subsequent complete paired validation cohorts.
No candidate switch during validation. Apply in PAPER ONLY after independent
validation improves net without worse PF, WR, losses or closed DD, and no
baseline win becomes a loss. Applies only to new signals; pending and open
positions keep frozen choice. Rejected candidate does not auto-retry.
Per-pattern settings and evidence: /study335/adaptive (localhost).
Existing paper engine continues native risk limits. Shadow uses actual
observed quote-triggered exits (native trade-price triggers differ),
common baseline entry sizing, 128 depth levels, measured partial liquidity,
.0032% per-side cost floor, gaps/restarts/48h censored. Not a real-money
execution model. May take much longer than one week to reach 100 paired
samples per pattern. No performance guarantee. CPU/RAM on VPS untested.
