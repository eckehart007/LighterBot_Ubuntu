// Run from the repository root: node tests/test_dashboard_v324.js
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
class Node{constructor(tag){this.tag=tag;this.children=[];this.style={};this.textContent='';this.className='';this.attrs={};}append(...v){this.children.push(...v)}replaceChildren(...v){this.children=v}setAttribute(k,v){this.attrs[k]=v}}
const nodes={},document={getElementById:id=>nodes[id]??(nodes[id]=new Node('div')),createElement:t=>new Node(t)};
let source=fs.readFileSync('server/dashboard.html','utf8').split('<script>')[1].split('</script>')[0];source=source.slice(0,source.indexOf("for(let id of ['search'"));
const ctx=vm.createContext({document,console,assert});
vm.runInContext(source+`
status={asof_ms:259200000,hourly_regime:{ready:true,end_ms:259200000,atr14_pct:1.41,chop14:55,er14:.19}};
loadedAt=status.asof_ms;
function testAccount(rank,eq){return {a:{mode:'m'+rank,main_rank:rank,initial_equity:1100,equity:eq,run_started_ms:86400000,trades:2,wins:1,gp:2,gl:1,session_stats:{usa:{pnl:1},outside:{pnl:-1}}},name:'Main '+rank,tf:3,pnl:-999,ret:-999};}
let main=[testAccount(1,1111),testAccount(2,1210),testAccount(3,1090),testAccount(4,1100)];
let r=mainRow(main[1]);assert.equal(r.ret,10);assert.equal(r.daily,5);assert.equal(r.days,2);assert.equal(r.pnl,110);
main[0].a.run_started_ms=status.asof_ms-1000;assert.equal(mainRow(main[0]).daily,null);
mainSort={key:'ret',desc:true};renderMain(main);assert.equal($('mainRows').children[0].children[0].textContent,2);assert.equal($('mainRows').children[0].children[7].className,'up');assert.equal($('mainRows').children[3].children[7].className,'down');assert.equal($('mainRows').children[2].children[7].className,'');
mainSort={key:'ret',desc:false};renderMain(main);assert.equal($('mainRows').children[0].children[0].textContent,3);assert.equal(sort.key,'pnl');assert.equal(sort.desc,true);
renderRegime();assert.equal($('regimeRows').children[0].children[2].className,'up');assert.equal($('regimeRows').children[0].children[3].className,'down');assert.equal($('regimeRows').children[2].children[2].className,'down');assert.equal($('regimeRows').children[2].children[3].className,'up');
status.hourly_regime={ready:true,end_ms:259200000,atr14_pct:.655,chop14:45.37,er14:.235};renderRegime();for(let i=0;i<3;i++)assert.equal($('regimeRows').children[i].children[4].className,'up');
status.hourly_regime={ready:true,atr14_pct:1.75,chop14:55,er14:.25};renderRegime();assert.equal($('regimeRows').children[0].children[5].className,'up');assert.equal($('regimeRows').children[0].children[6].className,'down');assert.equal($('regimeRows').children[0].children[7].className,'up');
status.hourly_regime.atr14_pct=2;renderRegime();assert.equal($('regimeRows').children[0].children[5].className,'down');assert.equal($('regimeRows').children[0].children[7].className,'down');
status.hourly_regime.ready=false;renderRegime();assert.equal($('regimeRows').children[0].children[1].textContent,'—');assert.equal($('regimeRows').children[0].children[2].className,'');
status.accounts=[{mode:'old',main_candidate:true,main_rank:1,trading_costs:{closed_trades:0,untracked_closed_trades:5,net_pnl_usdc:null,funding_pnl_usdc:null}},{mode:'new',main_candidate:true,main_rank:2,trading_costs:{closed_trades:1,untracked_closed_trades:0,net_pnl_usdc:2.5,execution_cost_usdc:.5,funding_pnl_usdc:null}},{mode:'other',trading_costs:{closed_trades:2,net_pnl_usdc:-3}}];
$('costMainOnly').checked=true;renderCosts();assert.equal($('costRows').children.length,2);assert.equal($('costRows').children[0].children[13].textContent,'—');assert.equal($('costRows').children[1].children[13].className,'up');assert.equal($('costRows').children[1].children[12].textContent,'—');
costSort={key:'net_pnl_usdc',desc:true};renderCosts();assert.equal($('costRows').children[0].children[0].textContent,'new');$('costMainOnly').checked=false;renderCosts();assert.equal($('costRows').children.length,3);assert.equal($('costRows').children[1].children[13].className,'down');
console.log('Trading Costs: MAIN filter, numeric sorting, null funding and PnL colors OK.');
console.log('Dashboard v324: numeric sort, independent state, total/daily return, sign colors and stale regime OK.');
`,ctx);
