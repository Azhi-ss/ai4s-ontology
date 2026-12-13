'use strict';
(()=>{
const DATA=JSON.parse(document.getElementById('ontology-data').textContent),rows=DATA.rows,byCode=new Map(rows.map(r=>[r.code,r]));
const $=id=>document.getElementById(id),kindNames={entity:'实体类型',relation:'关系类型',attribute:'数据属性',parameter:'指标目录'},colors={entity:'#528e88',relation:'#bc865c',attribute:'#8589a6',parameter:'#8a9264'};
let mode='tree',selected='',focused=false,names=true,motion=!matchMedia('(prefers-reduced-motion: reduce)').matches,visibleCodes=new Set(),resizeFrame=0;
const chart=echarts.init($('chart'),null,{renderer:'canvas'});
function text(tag,value,cls=''){const e=document.createElement(tag);e.textContent=value;if(cls)e.className=cls;return e;}
const label=code=>byCode.get(code)?.label||code;
function modules(r){if(r.kind==='entity'||r.kind==='parameter')return[r.module||'通用对象'];return[...new Set([...(r.allowed_source_classes||[]),...(r.extensions||[]),...(r.owner_classes||[]),...(r.allowed_target_classes||[])].map(c=>byCode.get(c)?.module).filter(Boolean))];}
const links=[];
function edge(source,target,role,owner){if(byCode.has(source)&&byCode.has(target))links.push({source,target,role,owner});}
for(const r of rows){
 if(r.kind==='entity'&&r.local_parent)edge(r.local_parent,r.code,'上位类 → 子类',r.code);
 if(r.kind==='relation'){
  for(const c of new Set([...(r.allowed_source_classes||[]),...r.extensions]))edge(c,r.code,r.extensions.includes(c)&&!(r.allowed_source_classes||[]).includes(c)?'补充允许起点':'允许起点',r.code);
  for(const c of r.allowed_target_classes||[])edge(r.code,c,'允许终点',r.code);
 }
 if(r.kind==='attribute')for(const c of r.owner_classes||[])edge(c,r.code,'可记录属性',r.code);
}
for(const m of [...new Set(rows.filter(r=>r.kind==='entity').flatMap(modules))].sort((a,b)=>a.localeCompare(b,'zh-CN'))){const o=text('option',m);o.value=m;$('module').append(o);}
function matched(){const q=$('search').value.trim().toLocaleLowerCase(),module=$('module').value;return rows.filter(r=>(mode==='all'||r.kind===(structural()?'entity':mode))&&(!module||modules(r).includes(module))&&(!q||[r.id,r.code,r.label,r.project_definition,r.why_needed].join(' ').toLocaleLowerCase().includes(q)));}
function eligibleEdges(){return links.filter(e=>mode==='all'||(mode==='entity'?byCode.get(e.owner)?.kind==='entity':byCode.get(e.owner)?.kind===mode));}
function choose(code){if(structural()){const r=byCode.get(code);if(r.kind==='entity'){treeRoot=code;selected=code;renderStructure();showDetail(r);}else structChoose(code);return;}selected=code;focused=true;const row=byCode.get(code);if(!row)return;if(mode!=='all'&&mode!==row.kind){mode=row.kind;$('search').value='';$('module').value='';updateTabs();}$('focus').disabled=false;$('focus').setAttribute('aria-pressed','true');render();showDetail(row);}
function catalog(items){$('list-count').textContent='显示 '+items.length+' / '+(mode==='all'?rows.length:DATA.counts[structural()?'entity':mode])+' 项';$('type-list').replaceChildren();
 if(!items.length){$('type-list').append(text('p','暂无匹配项。可更换关键词或选择全部模块。','empty'));return;}
 const frag=document.createDocumentFragment();for(const r of items){const b=text('button','', 'type-button');b.type='button';b.dataset.code=r.code;b.setAttribute('aria-pressed',String(r.code===selected));b.append(text('i','','dot '+r.kind));const caption=text('span','');caption.append(text('b',r.label),text('small',r.code));b.append(caption,text('span',r.id,'small-id'));b.onclick=()=>choose(r.code);frag.append(b);}$('type-list').append(frag);
}
function updateTabs(){document.querySelectorAll('[data-mode]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.mode===mode)));}
function render(){
 if(structural()){renderStructure();return;}structureUI();
 const items=matched();catalog(items);const seeds=new Set(items.map(r=>r.code)),edges=eligibleEdges();let codes=new Set(seeds);
 if(focused&&selected){codes=new Set([selected]);for(const e of edges)if(e.source===selected||e.target===selected){codes.add(e.source);codes.add(e.target);}}
 else for(const e of edges)if(seeds.has(e.owner)){codes.add(e.source);codes.add(e.target);}
 if(!items.length&&!(focused&&selected))codes.clear();
 const activeEdges=edges.filter(e=>codes.has(e.source)&&codes.has(e.target)&&(focused?e.source===selected||e.target===selected:seeds.has(e.owner)));
 visibleCodes=codes;const adj=new Set([selected]);if(selected)for(const e of activeEdges)if(e.source===selected||e.target===selected){adj.add(e.source);adj.add(e.target);}
 const nodes=[...codes].map((code,i)=>{const r=byCode.get(code),active=code===selected,dim=selected&&!adj.has(code);return{id:code,name:r.label,kind:r.kind,value:code,symbol:r.kind==='relation'?'diamond':r.kind==='attribute'?'roundRect':'circle',symbolSize:active?39:r.kind==='entity'?23:r.kind==='relation'?19:18,itemStyle:{color:colors[r.kind],borderColor:active?'#bf9d5c':'#fffdf7',borderWidth:active?4:1.8,opacity:dim?.55:1},label:{show:names&&(codes.size<180||active||adj.has(code)),position:'right',fontSize:active?13:10,color:dim?'#7e8b85':'#3c5551',backgroundColor:'rgba(255,253,247,.84)',padding:[2,3],borderRadius:3},x:Math.cos(i*2.399)*Math.sqrt(i+1)*40,y:Math.sin(i*2.399)*Math.sqrt(i+1)*40};});
 chart.setOption({animation:motion,animationDurationUpdate:350,backgroundColor:'transparent',tooltip:{trigger:'item',formatter:p=>p.dataType==='edge'?escapeHtml(p.data.role):escapeHtml(kindNames[p.data.kind]+' · '+p.name)+'<br>'+escapeHtml(p.data.id)},series:[{type:'graph',layout:motion?'force':'none',data:nodes,links:activeEdges.map(e=>({...e,name:e.role,lineStyle:{color:e.role==='上位类 → 子类'?'#8faaa0':'#c0b6a6',opacity:selected&&!(e.source===selected||e.target===selected)?.3:.65,width:1.1,curveness:.08}})),roam:true,draggable:true,scaleLimit:{min:.1,max:6},force:{repulsion:codes.size>180?110:180,edgeLength:codes.size>180?[35,75]:[60,105],gravity:.07,friction:.65,layoutAnimation:motion},edgeSymbol:['none','arrow'],edgeSymbolSize:5,edgeLabel:{show:false,fontSize:10,color:'#8a7968',formatter:p=>p.data.role},emphasis:{focus:'adjacency'},labelLayout:{hideOverlap:true}}]},true);
 const counts={entity:0,relation:0,attribute:0,parameter:0};for(const c of codes)counts[byCode.get(c).kind]++;
 $('status').textContent=(focused&&selected?'聚焦「'+label(selected)+'」 · ':'')+'画布 '+counts.entity+' 个实体类型 / '+counts.relation+' 个关系类型 / '+counts.attribute+' 个属性 / '+counts.parameter+' 个指标目录项 · '+activeEdges.length+' 条设计连接'+(focused?'；左侧仍保留当前筛选目录。':'。');
 $('no-graph').hidden=codes.size>0;
 const titles={parameter:['指标名称与允许单位','这里是指标目录，不是实际测量结果。点击查看操作定义、单位和来源。'],entity:['实体的继承层级','箭头由上位类指向子类。未连线类型表示未声明本地父类。'],relation:['关系可以连接哪些类型','菱形表示关系类型；允许起点 → 关系 → 允许终点。多个允许类型为可选端点，不代表具体事实。'],attribute:['属性可以记录在哪些对象上','实体类型 → 数据属性；详情给出值类型。子类按继承规则适用。'],all:['完整本体设计结构','圆形是实体类型，菱形是关系类型，方形是数据属性。点击左侧条目聚焦，便于查看局部结构。']};
 $('graph-title').textContent=titles[mode][0];$('graph-note').textContent=titles[mode][1];$('motion').setAttribute('aria-pressed',String(motion));
}
function escapeHtml(s){return String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}
function section(parent,title,value){const e=text('section','','detail-section');e.append(text('h3',title));if(value)e.append(text('p',value));parent.append(e);return e;}
function chips(parent,codes){const list=text('div','','chip-list');for(const code of [...new Set(codes)]){const b=text('button',label(code));b.type='button';b.title=code;b.onclick=()=>choose(code);list.append(b);}parent.append(list);if(!codes.length)parent.append(text('p','未单独声明。','detail-note'));}
function showDetail(r){
 const root=$('detail');root.replaceChildren();root.append(text('span',kindNames[r.kind],'kind-badge'),text('h2',r.label),text('p',r.code,'code'));
 const def=r.project_definition||'未单列工作定义。';section(root,'工作定义',def);if(r.why_needed&&r.why_needed!==def)section(root,'为什么这样设计',r.why_needed);
 if(r.kind==='entity'){
  if(r.local_parent)chips(section(root,'上位类型'),[r.local_parent]);
  const children=rows.filter(x=>x.kind==='entity'&&x.local_parent===r.code).map(x=>x.code);if(children.length)chips(section(root,'直接子类'),children);
  const applicable=(owner)=>{let c=r.code,seen=new Set();while(c&&!seen.has(c)){seen.add(c);c=byCode.get(c)?.local_parent;}return(owner||[]).some(x=>seen.has(x));};
  chips(section(root,'可用数据属性 含继承'),rows.filter(x=>x.kind==='attribute'&&applicable(x.owner_classes)).map(x=>x.code));
  const relations=rows.filter(x=>x.kind==='relation'&&(applicable([...(x.allowed_source_classes||[]),...x.extensions])||applicable(x.allowed_target_classes))).map(x=>x.code);chips(section(root,'可参与的关系 含继承'),relations);
 }else if(r.kind==='relation'){
  chips(section(root,'允许的起点类型'),r.allowed_source_classes||[]);if(r.extensions.length)chips(section(root,'补充允许起点'),r.extensions);
  chips(section(root,'允许的终点类型'),r.allowed_target_classes||[]);section(root,'连接规则','允许类型及其子类可作为端点；这里展示设计约束，不表示每一对端点之间已有事实关系。');
 }else if(r.kind==='parameter'){section(root,'允许单位',(r.units||[]).join('、'));section(root,'目录与实例','本项只声明指标含义和单位；具体数值、测量条件及对象属于后续实例记录。');}else{chips(section(root,'可挂载的实体类型'),r.owner_classes||[]);section(root,'值类型与受控取值',r.datatype_or_vocabulary||'未单独声明。');}
 if(r.emmo_refs.length){const part=section(root,'EMMO体系设计参考');for(const code of r.emmo_refs){const p=text('p',code);const iri=DATA.emmo[code]?.iri;if(iri){const a=text('a','查看参考术语 ↗');a.href=iri;a.target='_blank';a.rel='noopener noreferrer';p.append(text('span','　'),a);}part.append(p);}part.append(text('p','作为设计参考，不表示已建立等价映射。','detail-note'));}
 const tech=text('details','');tech.append(text('summary','术语标识与目录版本'),text('p',r.iri),text('p','OWL类型：'+({entity:'Class',relation:'ObjectProperty',attribute:'DatatypeProperty',parameter:'NamedIndividual（指标目录项）'}[r.kind])+'；目录版本 v'+DATA.version));root.append(tech);
 if(r.source_note)section(root,'来源说明',r.source_note);
 if(r.evidence.length){const part=section(root,'材料依据');for(const e of r.evidence){const source=DATA.sources.find(s=>s.id===e.source_id),q=text('blockquote',e.quote);part.append(q,text('small',(source?.name||e.source_id)+' · '+(e.location||'未记录位置')));}part.append(text('p','引文由建模者提供，网页不自动证明原文匹配或语义成立。','detail-note'));}else section(root,'材料依据','未提供直接引文；请对照输入材料补充核查。');
 if(r.upstream_refs.length){const part=section(root,'上游参考声明');for(const ref of r.upstream_refs){const p=text('p',ref);if(/^https?:\/\//i.test(ref)){const a=text('a','打开参考');a.href=ref;a.target='_blank';a.rel='noopener noreferrer';p.append(text('span','　'),a);}part.append(p);}}
 root.append(text('p',r.status+'；网页展示不等于已完成发布或专家审核。','detail-note'));
}
function welcome(){const d=$('detail');d.replaceChildren();d.append(text('span','阅读这份设计','eyebrow'),text('div','∴','welcome-icon'),text('h2','从一个类型开始。'),text('p','点击图中节点或左侧条目，查看定义、设置理由，以及它可以连接的对象。','code'));
 section(d,'三种视图，三种问题','实体类型：设计了哪些对象？关系类型：对象之间怎样连接？数据属性：每类对象记录什么信息？');
 section(d,'这是本体类型图',structural()?'树中展示父类、子类和属性；实体关系图将关系名称标在线上。展示的是设计约束，不是已经抽取的实例事实。':'关系类型和数据属性在此被画成节点，方便查看设计结构。它们不是已经从文献中抽取出的实体实例。');
 section(d,'使用说明','所有 '+rows.length+' 项均内置在此文件。无需联网或数据库；搜索、筛选、拖动与缩放均在本地完成。');
}
/*STRUCTURAL_VIEWS*/
chart.on('click',p=>{if(mode==='connections'){if(p.dataType==='node'){selected=p.data.id;treeRoot=selected;renderStructure();showDetail(byCode.get(selected));}else if(p.dataType==='edge')structChoose(p.data.owner);return;}if(p.dataType==='node')choose(p.data.id);else if(p.dataType==='edge')choose(p.data.owner);});
document.querySelectorAll('[data-mode]').forEach(b=>b.onclick=()=>{mode=b.dataset.mode;selected='';focused=false;$('focus').disabled=true;$('focus').setAttribute('aria-pressed','false');updateTabs();render();welcome();});
let debounce;function filter(){clearTimeout(debounce);debounce=setTimeout(()=>{selected='';focused=false;$('focus').disabled=true;$('focus').setAttribute('aria-pressed','false');render();welcome();},130);}
$('search').oninput=filter;$('module').onchange=filter;
$('reset').onclick=()=>{selected='';focused=false;$('search').value='';$('module').value='';$('focus').disabled=true;$('focus').setAttribute('aria-pressed','false');render();welcome();};
$('fit').onclick=()=>{if(mode==='tree'){treeScale=.7;renderStructure();}else render();};$('focus').onclick=()=>{focused=!focused;$('focus').setAttribute('aria-pressed',String(focused));render();};$('names').onclick=()=>{names=!names;$('names').setAttribute('aria-pressed',String(names));render();};$('motion').onclick=()=>{motion=!motion;render();};
$('fullscreen').onclick=async()=>{try{if(document.fullscreenElement)await document.exitFullscreen();else await $('graph-shell').requestFullscreen();}catch{$('status').textContent='浏览器未允许全屏，可使用滚轮缩放与拖动。';}};
new ResizeObserver(()=>{cancelAnimationFrame(resizeFrame);resizeFrame=requestAnimationFrame(()=>chart.resize());}).observe($('chart'));
window.addEventListener('pagehide',()=>{cancelAnimationFrame(resizeFrame);chart.dispose();},{once:true});
selected=treeRoot;render();showDetail(byCode.get(treeRoot));
})();
