'use strict';
const by=id=>document.getElementById(id);
const rule={base:'现行规则',A:'逐马截停',B:'轮末收拢',swap:'互换专属',fit:'同类替换',fitB:'替换＋收拢',two:'最多弃二',twoB:'弃二＋收拢',common:'仅留固有',commonB:'固有＋收拢'};
Object.assign(rule,{rear:'队尾收拢',fold:'折叠空档',chase:'折叠＋远距借势',home:'终直远距借势'});
Object.assign(rule,{stride:'专属步法',plain:'平步对照',breath:'调息递减'});
Object.assign(rule,{old:'全桌原牌手',solo:'仅 1 号换新',others:'仅 1 号沿用旧版',duel:'全桌战术牌手',
 block:'1 号偏好封堵',sit:'1 号保留跟随',rush:'1 号尽早突围',steady:'修正牌手',
 tow:'可随行',draft:'积极随行',press:'可催策',burn:'积极催策'});
Object.assign(rule,{pause:'1 号弯前存耐',skipTow:'1 号不用随行',skipPress:'1 号不用催策',delay:'催策桌 · 1 号弯前存耐'});
const pacing={normal:'正常跑',rest:'休一轮',wait:'休三轮'};
const tactics={normal:'抢位',bank:'保留',read:'看局面'};
const modesFor=race=>race.tactic?tactics:pacing;
const suffix=/_(rest|wait|bank|read)$/;
const ruleOf=v=>v.replace(suffix,'');
const modeOf=v=>v.match(suffix)?.[1]||'normal';
const variantOf=(k,m)=>k+(m==='normal'?'':'_'+m);
function roleCards(h){
  if(!game.roleStudy||h.pacer)return '';
  const key=game.duel?'breath':ruleOf(game.variant);
  if(key==='base')return ({
    big:'长步速度 7 速 3 骰、稳步速度 5 速 1 骰，各两张。',
    side:'轻巧换线 1 道 0 骰、短步速度 3 速 0 骰，各两张。',
    cool:'长息存耐回 5 耐、厚实耐受提供 4 空位，各两张。存耐每多执行一张牌少回 1 耐。',
    encore:'整息存耐回 4 耐、从容短步 3 速 0 骰，各两张。存耐每多执行一张牌少回 1 耐。'
  })[h.role];
  return ({
    big:'长步速度 7 速 3 骰、稳步速度 5 速 1 骰，各一张。',
    side:key==='plain'?'两张平步，4 速 1 骰，无附带换线。':'两张穿花步，4 速 1 骰。前进前或后可换 1 道，每轮限一次。',
    cool:key==='breath'?'两张调息步，4 速 2 骰。每张回 2 耐，同轮每多执行一张其他普通速度牌少回 1 耐，最低为 0。另一张调息步也算。':'两张调息步，4 速 2 骰。每执行一张，结算惩罚前回 2 点基础耐力。',
    encore:'两张后劲步，4 速 1 骰。本轮若花了根性，每执行一张再加 2 格。'
  })[h.role];
}
const canFold=race=>race.duel||race.tactic||['fold','chase'].includes(ruleOf(race.variant));
const grouped=s=>(s.variants||s.races.map(v=>v.variant)).some(k=>modeOf(k)!=='normal');
const colors=['#cb5128','#3876c4','#8e4cad','#a76b00','#bc3064','#116656'];
const paint=h=>h.pacer?'#607678':colors[(h.number-1)%colors.length];
const styleOf=h=>h.tactic?.split(' · ')[0]||h.style;
const txt=(id,s)=>{by(id).textContent=s};
const option=(key,s)=>new Option(s,key);
const safe=s=>String(s??'').replace(/[&<>"']/g,x=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[x]));
const get=async p=>{const r=await fetch('/api/'+p,{cache:'no-store'});if(!r.ok)throw Error(r.status);return r.json()};
let state=null, latest=null, game=null, step=0, focus='p0', play=true, follow=true,lockedBatch=null,runToken=0, timer, syncing=false;
const pack=by('pack'),grid=by('grid');
let normalRun=null,alternate=null,slow=false;
function showDelta(){
  const probe=game.probe;
  const panel=by('delta');
  panel.hidden=!probe||modeOf(game.variant)==='normal';
  if(panel.hidden)return;
  const modes=modesFor(game);
  if(!normalRun){txt('delta','等待'+modes.normal+'的对照回放。');return}
  if(step<8){txt('delta','第 7 轮结束前两种跑法完全相同。第 8 轮起可对比指定马的名次、差距和资源。');return}
  function values(race){
    const field=race.rounds[step].horses;
    const h=field.find(h=>h.id===probe);
    return [1+field.filter(o=>o.x>h.x).length,Math.max(...field.map(o=>o.x))-h.x,h.stamina+h.tolerance,h.guts];
  }
  const ref=values(normalRun),now=values(game);
  const items=['名次','落后头马格数','余耐含临耐','剩余根性'];
  txt('delta','◆ '+(Number(probe.slice(1))+1)+' 号，'+modes.normal+' → '+modes[modeOf(game.variant)]+'　'+
      items.map((label,i)=>label+' '+ref[i]+' → '+now[i]).join('　'));
}
function chooseHorse(pid){focus=pid;drawRace()}
function changeRound(n){step=Math.max(0,Math.min(18,n));drawRace()}
function pause(){play=false;follow=false;clearTimeout(timer);renderControls()}
function renderControls(){
  txt('play',play?'暂停':step===18?'重播':'播放');
  by('newest').classList.toggle('active',follow);
  by('prev').disabled=!step;by('next').disabled=step===18;
}
function schedule(){
  clearTimeout(timer);if(!play||!game)return;
  timer=setTimeout(()=>{
    if(step<18){changeRound(step+1);schedule();return}
    const last=state.races.at(-1);
    if(follow&&last&&last.id!==game.id){selectRace(last.id,0);return}
    if(follow&&state.phase==='运行中'){schedule();return}
    play=false;renderControls()
  },Number(by('speed').value)*(step===18?1.7:1))
}
function choice(parent,label,variant){
  const row=state.races.find(r=>r.seed===game.seed&&r.variant===variant);
  const b=document.createElement('button');
  b.textContent=label;
  b.disabled=!row;
  b.classList.toggle('active',variant===game.variant);
  b.setAttribute('aria-pressed',String(variant===game.variant));
  if(row)b.onclick=()=>{pause();selectRace(row.id,step)};
  else b.title=game.roleStudy&&ruleOf(variant)==='plain'&&modeOf(variant)!=='normal'
    ?'平步只做抢位对照。请先切换到抢位或选择其他牌组。':'本场对照尚未完成';
  by(parent).appendChild(b)
}
function showStats(){
  const table=state.duelStats?.[game.players];
  by('duelStats').hidden=!table;
  if(table){
    const rows=state.variants.map(v=>{
      const t=table[v];
      const counts=[rule[v]||v,t.场,t.有持续接触场,t.有实借或省耐场,t.持续且有实借或省耐场,t.出弯领先者夺冠场];
      return '<tr'+(v===game.variant?' style="background:#e1f5e8"':'')+'>'+counts.map(x=>'<td>'+safe(x)+'</td>').join('')+'</tr>'
    });
    by('duelStats').innerHTML='<strong>终直对抗 · '+game.players+' 人桌</strong><div class="scroll"><table><thead><tr><th>对照</th><th>场次</th><th>持续接近</th><th>借势或省耐</th><th>同一对兼具两者</th><th>第 14 轮领先者夺冠</th></tr></thead><tbody>'+rows.join('')+'</tbody></table></div><small>按场计。末四轮连续两次轮初，同一对牌手在同道或邻道且马鼻差不超过 6 格，计持续接近。借势或省耐只计完整牌手之间的实际选择。封堵另看逐轮回放。</small>';
  }
  const mode=modeOf(game.variant);
  const compare=grouped(state);
  txt('legend',(compare?modesFor(game)[mode]+' · 按实际马鼻差统计，折叠只影响显示。':'')+'含并列冠军。');
  by('stats').innerHTML=state.summary.filter(row=>modeOf(row.variant)===mode).map(row=>{
    const key=ruleOf(row.variant);
    const capped=['A','B','rear','fitB','twoB','commonB'].includes(key);
    const label=compare?rule[key]||row.name:row.name;
    return '<tr>'+[label,row.n,row.peak,row.span,row.long,capped?row.touched:'—',row.gap,row.tied,row.npc]
      .map(v=>'<td>'+safe(v)+'</td>').join('')+'</tr>';
  }).join('')
}
function controls(){
  if(!game)return;
  by('fixture').value=String(game.seed);
  const key=ruleOf(game.variant),mode=modeOf(game.variant);
  const probe=game.rounds[0].horses.find(h=>h.id===game.probe);
  const variants=state.variants||state.summary.map(r=>r.variant);
  by('protocol').hidden=!probe;
  by('projection').hidden=!canFold(game);
  if(probe){
    txt('probe','◆ '+probe.number+' 号 '+probe.name);
    by('modes').replaceChildren();
    for(const [m,label] of Object.entries(modesFor(game))){
      choice('modes',label,variantOf(key,m))
    }
  }
  txt('explain',game.duel?(game.ruleDescription||'调息递减 · 真实距离。选马查看牌手的本轮判断。'):({
    common:'共用 34 张起始牌，只保留不同的角色固有。育成和选技照常。',
    commonB:'共用 34 张起始牌，各有固有。场地结算后再按最长全道空档收拢。',
    base:game.roleStudy?'30 张公共牌＋4 张专属牌。点马号查看专属牌。':
      game.tactic?'现行规则 · 根性借势全程限 6 格。':'现行规则 · 前进和首尾差均不限距。',
    stride:'30 张公共牌＋换线 1、小幅存耐各一张＋2 张专属速度牌。固有不变。点马号查看步法。',
    breath:'仅气定神闲的调息步随同轮执行的其他普通速度牌递减回复。其余角色沿用专属步法。',
    plain:'仅把穿街过巷的两张穿花步换成平步，其他角色沿用专属步法。仅对比抢位。',
    home:'仅第 15–18 轮，根性借势范围从 6 格扩大到 12 格。技能和省耐条件不变。',
    A:'逐马截停 · 每匹马移动时，至多领先当时的尾马 50 格。',
    B:'轮末收拢 · 场地结算后若首尾差超过 50 格，从最长的全道空档开始收起，维持当轮名次。',
    rear:'队尾收拢 · 场地结算后若首尾差超过 50 格，优先收掉靠近队尾的全道空档。实际距离随之缩短。',
    fold:'折叠空档 · 用标记代替一段空白赛道。移动、判堵、技能、借势和名次均按真实距离结算。',
    chase:'折叠＋远距借势 · 轮初同道或邻道各自最近的前马，距你 7–12 格也能花根性借势。技能和省耐条件不变。',
    swap:'互换专属 · 只有大步扬威与穿街过巷互换四张专属牌，固有不变。',
    fit:'同类替换 · 各角色从相同的 34 张基础牌中，替换四张同用途的牌。',
    fitB:'同类替换四张专属牌，场地结算后再按最长全道空档收拢。',
    two:'最多弃二 · 保留原牌组。每轮最多主动弃两张，盖了没出的牌照常进弃牌堆。',
    twoB:'保留原牌组，最多主动弃两张，场地结算后再按最长全道空档收拢。'
  })[key]);
  by('variants').replaceChildren();
  for(const k of new Set(variants.map(ruleOf))){
    choice('variants',rule[k]||k,variantOf(k,mode))
  }
  showStats();
  renderControls();
}
async function selectRace(id,n=0,selected=null){
  if(!id)return;
  const token=++runToken;
  try{
    const next=await get('race/'+id);
    if(token!==runToken)return;
    normalRun=null;alternate=null;slow=false;
    if(next.id==='hold01_16412_B'){
      alternate=await get('race/rear_example').catch(()=>null);
      if(token!==runToken)return;
    }
    if(next.probe&&modeOf(next.variant)!=='normal'){
      const base=state.races.find(r=>r.seed===next.seed&&r.variant===ruleOf(next.variant));
      if(base){
        const reference=await get('race/'+base.id).catch(()=>null);
        if(token!==runToken)return;
        if(reference?.probe===next.probe)normalRun=reference;
      }
    }
    if(selected)focus=selected;
    else if(!game||next.batch!==game.batch||next.seed!==game.seed)focus=next.probe||focus;
    game=next;
    if(!game.rounds[0].horses.find(h=>h.id===focus))focus='p0';
    controls();changeRound(n);schedule()
  }catch{txt('note','读取回放失败，稍后会自动重试。')}
}
function tableFolds(frame){
  // Minimise the number of table markers. This is a drawing projection, distinct
  // from the recorded rear-first folds and from any rule that changes distance.
  const xs=[...new Set(frame.horses.map(h=>h.x))].sort((a,b)=>a-b);
  let extra=xs.at(-1)-xs[0]-50;
  if(extra<=0)return [];
  const gaps=xs.slice(1).map((front,i)=>({front,back:xs[i],room:front-xs[i]-4}))
    .filter(g=>g.room>0).sort((a,b)=>b.room-a.room||a.back-b.back);
  const markers=[];
  for(const gap of gaps){
    const amount=Math.min(extra,gap.room);
    markers.push({...gap,amount});
    extra-=amount;
    if(!extra)break;
  }
  return markers;
}
function mudLanes(f){
  if(!f.round)return [];
  return game.course?.[f.round-1]?.mud??[...new Set(f.horses.filter(h=>h.mud).map(h=>h.lane))];
}
function board(f,folds){
  const w=Math.max(685,Math.round(grid.clientWidth||860)), H=372, L=37, R=w-22, y=k=>18+27*k;
  const positions=f.horses.flatMap(h=>folds.length?[h.x]:[h.x,h.start_x]);
  const low=Math.min(...positions)-2, high=Math.max(...positions)+2;
  // Project current positions and ruler ticks only. Race records always use the full distance.
  const display=x=>x-folds.reduce((n,g)=>n+(x>=g.front?g.amount:0),0);
  const dx=(R-L)/Math.max(26,display(high)-low);
  const X=x=>R-(display(high)-display(x))*dx;
  const seams=folds.map(g=>({...g,center:(X(g.back)+X(g.front))/2}));
  const wet=mudLanes(f);
  const lines=['<svg role="img" aria-label="马群当前位置，右方领先" viewBox="0 0 '+w+' '+H+'">'];
  for(let k=1;k<=12;k++){
    const fill=wet.includes(k)?'#80653b':k%2?'#245b4c':'#1b5044';
    lines.push('<rect x="25" y="'+(y(k)-13)+'" width="'+(w-26)+'" height="26" fill="'+fill+'"/>',
      '<text x="12" y="'+(y(k)+4)+'" font-size="11" fill="#eaf4ed" text-anchor="middle">'+k+'</text>')
  }
  const start=Math.ceil((display(high)-(R-L)/dx)/5)*5;
  for(let k=start;k<=high;k+=5){
    if(folds.some(g=>k>g.back&&k<g.front))continue;
    const x=X(k);
    if(seams.some(g=>Math.abs(x-g.center)<29))continue;
    lines.push('<path d="M'+x+' 30V356" stroke="#fff" opacity=".17" stroke-dasharray="2 3"/>',
      '<text x="'+x+'" y="19" font-size="11" text-anchor="middle" fill="#e4f1ed">'+k+'</text>')
  }
  lines.push('<path d="M25 30H'+w+'" stroke="#d9b469" stroke-width="2"/>');
  for(const g of seams){
    lines.push('<g transform="translate('+g.center+' 0)"><title>马鼻 '+g.back+' 至 '+g.front+' 格之间省略 '+g.amount+' 格</title>',
      '<rect x="-7" y="31" width="14" height="325" fill="#0a3a35"/>',
      '<path d="M-6 32V356M6 32V356" stroke="#efce83" stroke-dasharray="5 4" opacity=".9"/>',
      '<rect x="-18" y="4" width="36" height="21" rx="5" fill="#ffdf91"/>',
      '<text x="0" y="19" font-size="12" font-weight="bold" text-anchor="middle" fill="#554524">+'+g.amount+'</text>',
      '<path d="M-6 197l7 -12M-1 197l7 -12" stroke="#ffdf91" stroke-width="2.3"/></g>')
  }
  const leader=Math.max(...f.horses.map(h=>h.x));
  lines.push('<path d="M'+X(leader)+' 31V357" stroke="#e1bd76" opacity=".8" stroke-dasharray="5 5"/>');
  if(step&&by('ghost').checked&&!folds.length){
    for(const h of f.horses){
      const x=X(h.start_x),cy=y(h.start_lane);
      lines.push('<circle cx="'+x+'" cy="'+cy+'" r="8" fill="none" stroke="#d1e2da" stroke-dasharray="2 2" opacity=".56"/><text x="'+x+'" y="'+(cy+3)+'" font-size="9" text-anchor="middle" fill="#d1e2da">'+h.number+'</text>')
    }
    const h=f.horses.find(h=>h.id===focus);
    lines.push('<path d="M'+X(h.start_x)+' '+y(h.start_lane)+' L'+X(h.x)+' '+y(h.lane)+'" stroke="#fcd883" stroke-width="2.5" opacity=".85"/>')
  }
  for(const h of f.horses){
    const x=X(h.x),cy=y(h.lane),a=Math.min(12,dx*.94);
    const name=h.number+'号 '+h.name+' · '+styleOf(h)+' · '+h.lane+' 道 '+h.x+' 格';
    lines.push('<g data-pid="'+safe(h.id)+'" transform="translate('+x+' '+cy+')" style="cursor:pointer"><title>'+safe(name)+'</title>',
      '<path d="M-'+a+' -10 H'+(a-4)+' L'+a+' 0 L'+(a-4)+' 10 H-'+a+'Z" fill="'+paint(h)+'" stroke="'+(h.id===focus?'#ffce65':'#f5f3ec')+'" stroke-width="'+(h.id===focus?2.8:1)+'"/>',
      h.id===game.probe?'<path d="M-4 -11L0 -15L4 -11L0 -7Z" stroke="#523e12" fill="#ffdf91"/>':'',
      '<text y="4" x="-1" text-anchor="middle" font-size="'+Math.min(12,a+2)+'" font-weight="bold" fill="white">'+h.number+'</text></g>')
  }
  grid.innerHTML=lines.join('')+'</svg>'
}
const drawRace = ()=>{
 if(!game)return;
 const compare=step===10&&game.id==='hold01_16412_B'&&alternate;
 by('example').hidden=!compare;
 if(!compare)slow=false;
 if(compare){
   txt('compare',slow?'返回实录':'让 10 号少走 1 格');
   txt('outcome',slow?'推演 · 10 号走 6 格，队尾收掉 12 格，与同道 9 号只差 3 格。只改这一轮的配速骰，后续回到实录。':'实录 · 10 号走 7 格，中段收掉 11 格，与同道 9 号差 14 格。');
 }
 const f=slow?alternate:game.rounds[step],ranked=[...f.horses].sort((a,b)=>b.x-a.x||a.number-b.number);
 const branches=state.probes?.[game.id+'_'+step]||[];
 by('branch').hidden=!branches.length;
 txt('branch',branches.map(([a,b,x,d,u,v])=>a+' 号封线后，'+b+' 号掷 '+d+' 骰到 '+x+' 格。只取消该次封线、保留盖牌，让后马重选，'+b+' 号掷 '+v+' 骰到 '+u+' 格。均为场地结算前。').join('　'));
 const bend=game.course?.slice(Math.max(0,step-1)).find(t=>t.curve);
 txt('rail',(bend?(bend.direction==='right'?'12':'1')+' 道靠内　':'')+'向右前进 →');
 const projectable=canFold(game);
 const folded=projectable&&displayFolded;
 const folds=folded?tableFolds(f):[];
 const mode=modeOf(game.variant);
 showDelta();
 if(game.tactic){
   const active=step>=8&&step<=14;
   const intent={normal:'攻先抢位',bank:'后发，根性留到终直',read:'按手牌、余耐和站位选抢位或保留'};
   by('rest').classList.toggle('busy',active);
   txt('rest',active?'1 号本轮 · '+(f.horses.find(h=>h.id===game.probe)?.tactic||intent[mode]):
       step<8?'第 8–14 轮仅 1 号改变打法 · '+intent[mode]:'第 15 轮起，1 号恢复原打法');
 }else{
   const resting=mode==='rest'?step===8:mode==='wait'&&step>=8&&step<=10;
   by('rest').classList.toggle('busy',resting);
   txt('rest',mode==='normal'?'全程按原策略跑':(mode==='rest'?'第 8 轮':'第 8–10 轮')+'主动压速'+(resting?' · 本轮休整':''));
 }
 by('projection').classList.toggle('active',folded);
 by('projection').setAttribute('aria-pressed',String(folded));
 txt('projection',folded?'桌面折叠 · 展开实距':'真实距离 · 切换折叠');
 by('ghost').disabled=folds.length>0;
 txt('marks',folds.length?'// 省略的空档':'◌ 轮初位置');
 by('fold-hint').hidden=!folds.length;
 txt('fold-hint','仅调整摆法，实距不变。用 '+folds.length+' 个金色标记折起 '+folds.reduce((a,g)=>a+g.amount,0)+' 格，每段至少保留 4 格鼻差。切换真实距离可看轮初虚线。');
 txt('stage',(game.layout?game.layout+' · ':'')+(step?'第 '+step+' / 18 轮　'+f.segment:'出闸前 · 赛前准备'));
 const wet=mudLanes(f);
 txt('condition',step===0?'闸位已定':(wet.length?wet.join('、')+' 道湿软':'')+(step===18?'完赛':''));
 const span=projectable?'真实首尾差 '+f.span+' 格　桌面首尾差 '+(f.display_span??f.span)+' 格':'首尾差 '+f.span+' 格';
 txt('distance',span+'　头两匹差 '+(ranked[0].x-ranked[1].x)+' 格'+(f.cut?'　限距 '+f.cut+' 格':''));
 by('time').value=step;
 by('permalink').href='?race='+encodeURIComponent(game.id)+'&round='+step+'&horse='+(Number(focus.slice(1))+1)+(projectable&&!folded?'&view=real':'');
 txt('caption','逐轮回放 · '+game.players+(game.duel?' 名牌手（规划与直觉各半）':game.policy==='casual'?' 名直觉牌手':' 名规划牌手')+' · '+(game.template==='mirror'?'同角色':'混合角色')+' · 种子 '+game.seed);
 board(f,folds);
 pack.innerHTML=ranked.map(h=>'<button class="ranks runner '+(h.pacer?'npc ':'')+(h.id===focus?'hot':'')+'" data-pid="'+h.id+'"><span>'+ (step?ranked.findIndex(o=>o.x===h.x)+1:'—')+'</span><span><i style="background:'+paint(h)+'">'+h.number+'</i>'+safe(h.name)+'</span><span>'+safe(styleOf(h))+'</span><span>'+h.x+'</span><span>'+(h.pacer?'—':h.stamina+' / '+h.guts)+'</span></button>').join('');
 if(game.probe)pack.querySelector('[data-pid="'+game.probe+'"]')?.classList.add('probe');
 const h=f.horses.find(o=>o.id===focus), z=game.training[h.id];
 const bits=[];
 if(h.decision?.reasons?.length)bits.push(h.decision.reasons.join('、')+(h.decision.target?' · 对手 '+(Number(h.decision.target.slice(1))+1)+' 号':''));
 if(h.experiment)bits.push(h.experiment);
 if(h.signature)bits.push(h.signature);
 if(h.save)bits.push('跟跑省耐');
 if(h.root)bits.push((h.root_source?'借 '+(Number(h.root_source.slice(1))+1)+' 号的势':h.far?'远距借势':'冲刺')+'用 '+h.root+' 根性');
 if(h.heal)bits.push('回耐 '+h.heal);
 if(h.overflow)bits.push('溢出 '+h.overflow+' 次');
 if(h.blocked)bits.push('受堵 '+h.blocked+' 格');
 if(h.cut>h.shift)bits.push('截停 '+(h.cut-h.shift)+' 格');
 if(h.shift)bits.push('收拢前 '+(h.x+h.shift)+' → 收拢后 '+h.x+' 格');
 if(h.field_loss)bits.push('弯道失位 '+h.field_loss+' 格');
 if(h.mud&&step<18)bits.push('下轮带泥');
 const title='<i class="bib" style="background:'+paint(h)+'">'+h.number+'</i><b>'+safe(h.name)+' · '+safe(styleOf(h))+'</b>';
 const left=title+'<p>'+h.lane+' 道 · 马鼻 '+h.x+' 格'+(step?' · 本轮净移 '+h.net+' 格':'')+'</p>'+(h.pacer?'通用陪跑马':('基础耐力 '+h.stamina+'/'+h.stamina_max+'　临耐 '+h.tolerance+'　根性 '+h.guts+'/'+h.guts_max));
 const mid=step?'<b>'+(h.pacer?'陪跑行动':'执行 '+h.cards.length+' 张 · '+h.dice+' 颗行动骰')+'</b><p>'+safe(h.pacer?'计划前进 '+h.declared+' 格，实走 '+h.move+' 格':h.cards.join('、')||'未执行牌')+'</p>'+(h.unplayed?.length?'放弃 '+safe(h.unplayed.join('、'))+'　':'')+(h.discards?'主动弃 '+h.discards.length+' 张':''):'<b>赛前选技</b><p>'+safe(z?.skills?.join('、')||'通用陪跑无需育成')+'</p>';
 const right=step?'<b>行动前进 '+h.move+' 格</b><p>'+safe(bits.join(' · ')||'')+'</p>'+safe(h.note):'<b>育成事件</b><p>'+safe(z?.events.map(e=>e.name).join('、')||'按分段配速行动')+'</p>';
 const cards=roleCards(h);
 by('detail').innerHTML='<div>'+left+(cards?'<p class="call">'+safe(cards)+'</p>':'')+'</div><div>'+mid+'</div><div>'+right+'</div>';
 renderControls()
};
let link=new URLSearchParams(location.search);
let displayFolded=link.get('view')!=='real';
function showBatch(s){
  const changed=state?.batch!==s.batch;
  state=s;
  txt('phase',s.phase);
  txt('label',s.title||'自主测试');txt('progress',s.done+' / '+(s.total||'—')+(grouped(s)?' 个回放':' 场'));
  txt('note',s.message+(s.updated?'　·　'+s.updated.slice(0,19).replace('T',' ')+' 更新':''));
  if(s.total){by('meter').max=s.total;by('meter').value=s.done}
  if(!s.races.length){clearTimeout(timer);by('content').hidden=true;return}
  by('content').hidden=false;
  const groups=[...new Map(s.races.map(r=>[r.seed,r])).values()].reverse();
  const fi=by('fixture');
  if(changed||fi.options.length!==groups.length){
    fi.replaceChildren(...groups.map(r=>option(r.seed,r.players+'人 · '+(r.template==='mirror'?'同角':'混合')+' · '+r.seed)))
  }
  txt('takeaway',s.takeaway||(s.variants?.includes('swap')?'互换专属只交换大步扬威和穿街过巷的四张专属牌。同类替换让所有角色从同样的 34 张基础牌中升级四张。固有不变。':'每组沿用同样的闸位和赛前选择。切换规则可对照同一轮。距离以格计，1 马身为 2 格。'));
  const requested=link.get('race');
  if(requested){
    const race=s.races.find(r=>r.id===requested);
    const target=parseInt(link.get('round'),10)||0;
    const selected=link.has('horse')?'p'+((parseInt(link.get('horse'),10)||1)-1):null;
    link.delete('race');
    if(race){pause();selectRace(race.id,Math.max(0,Math.min(18,target)),selected);return}
  }
  if(changed||!game||game.batch!==s.batch||(follow&&!play&&game.id!==s.races.at(-1).id)){
    play=true;selectRace(s.races.at(-1).id,0)
  }else{controls()}
}
async function sync(){
  if(syncing)return;syncing=true;
  try{
    const s=await get('state');
    if(!latest||latest.batch!==s.batch){
      by('batch').replaceChildren(option('',s.title||'当前批次'),...(s.previous||[]).map(b=>option(b.id,b.title+(/^(duel|pack)0/.test(b.id)?' · '+b.id:''))));
      by('batch').value=lockedBatch||'';
    }
    latest=s;
    const list=by('clips');
    list.hidden=!(s.highlights?.length);
    list.style.display=list.hidden?'none':'flex';
    if(!list.hidden){
      list.replaceChildren(...s.highlights.map(({url,title})=>{
        const a=document.createElement('a');a.href=url;a.textContent=title+' ↗';
        a.style.color='#075f50';return a
      }))
    }
    if(link.has('race')){
      const prev=s.previous?.find(b=>link.get('race').startsWith(b.id+'_')&&/^\d+_[a-zA-Z0-9]+(?:_[a-zA-Z]+)?$/.test(link.get('race').slice(b.id.length+1)));
      if(prev){lockedBatch=prev.id;by('batch').value=prev.id;showBatch(await get('race/batch_'+prev.id));return}
    }
    if(!lockedBatch){
      if(!follow&&game&&game.batch!==s.batch){lockedBatch=game.batch;by('batch').value=lockedBatch}
      else if(state?.batch!==s.batch||state?.updated!==s.updated||s.phase==='运行中'||!game||!by('phase').textContent||by('phase').textContent==='正在重连')showBatch(s)
    }
  }catch{txt('phase','正在重连')}
  finally{syncing=false}
}
by('batch').onchange=async e=>{
  pause();lockedBatch=e.target.value||null;
  try{showBatch(lockedBatch?await get('race/batch_'+lockedBatch):latest)}
  catch{txt('note','该批次暂未归档，请选择其他批次。')}
};
by('fixture').onchange=e=>{
  pause();const opts=state.races.filter(r=>r.seed===Number(e.target.value));
  selectRace((opts.find(r=>r.variant===game?.variant)||opts[0]).id,0)
};
by('newest').onclick=()=>{lockedBatch=null;by('batch').value='';follow=true;play=true;state=latest;showBatch(latest);selectRace(latest.races.at(-1).id,0)};
by('prev').onclick=()=>{pause();changeRound(step-1)};
by('next').onclick=()=>{pause();changeRound(step+1)};
by('time').oninput=e=>{pause();changeRound(Number(e.target.value))};
by('speed').onchange=schedule;
by('play').onclick=()=>{if(play){pause();return}if(step===18)changeRound(0);play=true;renderControls();schedule()};
by('ghost').onchange=drawRace;
by('compare').onclick=()=>{pause();slow=!slow;focus='p9';drawRace()};
by('probe').onclick=()=>chooseHorse(game.probe);
by('before').onclick=()=>{pause();focus=game.probe;changeRound(7)};
by('projection').onclick=()=>{displayFolded=!displayFolded;drawRace()};
for(const el of [grid,pack])el.onclick=e=>{const h=e.target.closest('[data-pid]');if(h)chooseHorse(h.dataset.pid)};
window.addEventListener('resize',drawRace);
sync();setInterval(sync,2500);
