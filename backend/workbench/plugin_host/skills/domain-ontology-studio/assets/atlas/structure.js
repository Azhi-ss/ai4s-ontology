// Structural views reuse the versioned schema; no new ontology assertions are added.
const structural=()=>mode==='tree'||mode==='connections';
let treeRoot=DATA.root,treeScale=.7,treeAll=true,showAttributes=true,inheritAttributes=true;
const collapsed=new Set(),entities=rows.filter(r=>r.kind==='entity');
function ancestors(code){const result=[],seen=new Set();while(code&&!seen.has(code)){seen.add(code);result.push(code);code=byCode.get(code)?.local_parent;}return result;}
function descendants(code){const found=[],visit=c=>{for(const r of entities.filter(x=>x.local_parent===c)){if(!found.includes(r.code)){found.push(r.code);visit(r.code);}}};visit(code);return found;}
function attrs(code){const chain=inheritAttributes?ancestors(code):[code];return rows.filter(r=>r.kind==='attribute'&&(r.owner_classes||[]).some(c=>chain.includes(c)));}
function structChoose(code){selected=code;showDetail(byCode.get(code));catalog(matched());}
function structureUI(){
 const active=structural();$('structure-controls').hidden=!active;$('tree-stage').hidden=mode!=='tree';$('chart').hidden=mode==='tree';$('graph-shell').classList.toggle('structural',active);
 $('focus').hidden=active;for(const id of ['names','motion'])$(id).hidden=mode==='tree';$('motion').setAttribute('aria-pressed',String(motion));$('fit').textContent=mode==='tree'?'默认比例':'适应画布';
 $('relation-filter').hidden=mode!=='connections';$('tree-options').hidden=mode!=='tree';
}
function renderStructure(){
 structureUI();const items=matched();catalog(items);$('no-graph').hidden=true;
 if(mode==='tree')renderTree(items);else renderConnections(items);
}
function renderTree(items){
 $('graph-title').textContent='父类 · 子类 · 后代 · 属性';$('graph-note').textContent='实线箭头为父类 → 子类；属性列在卡片内。可收起后代、查看整棵继承树或全部类型。';
 const stage=$('tree-stage');stage.replaceChildren();const q=$('search').value.trim()||$('module').value;
 let roots,allowed;
 if(q){allowed=new Set(items.flatMap(r=>[...ancestors(r.code),...descendants(r.code)]));roots=entities.filter(r=>allowed.has(r.code)&&!allowed.has(r.local_parent)).map(r=>r.code);}
 else if(treeAll){allowed=null;roots=entities.filter(r=>!r.local_parent).map(r=>r.code);}
 else{allowed=new Set([...ancestors(treeRoot),...descendants(treeRoot)]);roots=[ancestors(treeRoot).at(-1)];}
 const nodes=[],edges=[];let cursor=20;
 function layout(code,depth,trail=new Set()){
  if(trail.has(code))return null;const next=new Set(trail);next.add(code);
  const r=byCode.get(code),a=showAttributes?attrs(code):[],h=78+a.length*27;
  const start=cursor,children=entities.filter(x=>x.local_parent===code&&(!allowed||allowed.has(x.code)));
  const childNodes=[];if(!collapsed.has(code))for(const child of children){const n=layout(child.code,depth+1,next);if(n)childNodes.push(n);}
  const block=Math.max(h, cursor-start-26);const node={code,r,a,h,x:24+depth*286,y:start+(block-h)/2,children:children.length,hidden:collapsed.has(code)};
  nodes.push(node);for(const c of childNodes)edges.push({p:node,c});cursor=start+block+26;return node;
 }
 for(const root of roots)layout(root,0);
 const width=Math.max(600,...nodes.map(n=>n.x+242)),height=Math.max(220,cursor+20);
 const frame=document.createElement('div');frame.className='tree-frame';frame.style.width=width*treeScale+'px';frame.style.height=height*treeScale+'px';
 const surface=document.createElement('div');surface.className='tree-surface';surface.style.width=width+'px';surface.style.height=height+'px';surface.style.transform='scale('+treeScale+')';
 const ns='http://www.w3.org/2000/svg',svg=document.createElementNS(ns,'svg');svg.setAttribute('width',width);svg.setAttribute('height',height);svg.setAttribute('aria-hidden','true');
 svg.innerHTML='<defs><marker id="tree-arrow" markerWidth="6" markerHeight="6" refX="5" refY="3" orient="auto"><path d="M0,0 L6,3 L0,6" fill="#789a8a"/></marker></defs>';
 for(const {p,c} of edges){const path=document.createElementNS(ns,'path'),x=p.x+236,y=p.y+30,tx=c.x,ty=c.y+30;path.setAttribute('d',`M${x} ${y}H${x+24}V${ty}H${tx-7}`);path.setAttribute('stroke','#91aa9c');path.setAttribute('fill','none');path.setAttribute('marker-end','url(#tree-arrow)');svg.append(path);}
 surface.append(svg);
 for(const n of nodes){const card=document.createElement('article');card.className='tree-card'+(n.code===selected?' selected':'');card.style.left=n.x+'px';card.style.top=n.y+'px';card.style.height=n.h+'px';
  const head=text('button',n.r.label,'tree-heading');head.title=n.code;head.onclick=()=>{treeRoot=n.code;structChoose(n.code);renderStructure();};card.append(head);
  const meta=text('div','','tree-meta');meta.append(text('span',n.r.id+' · '+n.a.length+' 项属性'));if(n.children){const toggle=text('button',(n.hidden?'展开':'收起')+' '+descendants(n.code).length+' 个后代');toggle.setAttribute('aria-expanded',String(!n.hidden));toggle.onclick=()=>{if(n.hidden)collapsed.delete(n.code);else collapsed.add(n.code);renderStructure();};meta.append(toggle);}card.append(meta);
  if(showAttributes)for(const a of n.a){const own=a.owner_classes.includes(n.code),b=text('button','','tree-attribute');b.title=a.code+' · '+a.datatype_or_vocabulary;b.append(text('span',a.label),text('small',own?'本类':'继承'));b.onclick=()=>structChoose(a.code);card.append(b);}
  surface.append(card);
 }
 frame.append(surface);stage.append(frame);if(!nodes.length)stage.append(text('p','没有匹配的类型，请调整搜索或模块。','empty'));
 $('status').textContent='树中 '+nodes.length+' 个实体类型 · '+edges.length+' 条继承连接 · 属性'+(showAttributes?(inheritAttributes?'包含继承':'仅本类'):'已隐藏')+'；横向和纵向滚动查看。未声明父类的类型各自成树，不补造父类。';
}
function renderConnections(items){
 $('graph-title').textContent='实体类型之间，直接用关系名称连接';$('graph-note').textContent='箭头为允许起点 → 允许终点，线上标注关系类型；虚线表示通过父类继承适用。属于设计约束，不是已抽取事实。';
 const focus=(byCode.get(selected)?.kind==='entity'?selected:treeRoot),q=$('search').value.trim()||$('module').value;
 const seeds=new Set(q?items.map(r=>r.code):[focus]);
 const chosen=$('relation-filter').value,relations=rows.filter(r=>r.kind==='relation'&&(!chosen||r.code===chosen)),pairs=[];
 for(const r of relations){const sources=[...new Set([...(r.allowed_source_classes||[]),...r.extensions])],targets=r.allowed_target_classes||[];
  if(chosen){for(const source of sources)for(const target of targets)pairs.push({source,target,owner:r.code,role:r.label,inherited:false});}
  else for(const code of seeds){const chain=ancestors(code);if(sources.some(c=>chain.includes(c)))for(const target of targets)pairs.push({source:code,target,owner:r.code,role:r.label,inherited:!sources.includes(code)});
   if(targets.some(c=>chain.includes(c)))for(const source of sources)pairs.push({source,target:code,owner:r.code,role:r.label,inherited:!targets.includes(code)});
  }
 }
 const unique=[...new Map(pairs.map(p=>[[p.source,p.owner,p.target].join('|'),p])).values()];
 const codes=new Set(chosen?[]:seeds);for(const p of unique){codes.add(p.source);codes.add(p.target);}const list=[...codes];
 const nodes=list.map((code,i)=>({id:code,name:label(code),kind:'entity',symbol:'roundRect',symbolSize:[105,38],x:Math.cos(i*2.399)*Math.sqrt(i+1)*85,y:Math.sin(i*2.399)*Math.sqrt(i+1)*85,itemStyle:{color:code===focus?'#296b68':'#e3ede4',borderColor:'#83a69a',borderWidth:1},label:{show:true,position:'inside',fontSize:11,color:code===focus?'#fff':'#294e47',width:96,overflow:'break'}}));
 const groups=new Map();for(const p of unique){const key=[p.source,p.target].sort().join('|');if(!groups.has(key))groups.set(key,[]);groups.get(key).push(p);}
 for(const group of groups.values())group.forEach((p,i)=>p.curve=group.length===1?.05:(i-(group.length-1)/2)*.22);
 chart.setOption({animation:motion,tooltip:{formatter:p=>p.dataType==='edge'?escapeHtml(label(p.data.source)+' → '+p.data.role+' → '+label(p.data.target))+'<br>'+(p.data.inherited?'按父类继承适用':'显式允许端点')+' · 点击查看关系定义':escapeHtml(p.name)+'<br>点击查看类型及其属性'},series:[{type:'graph',zoom:.72,layout:motion?'force':'none',data:nodes,links:unique.map(p=>({...p,lineStyle:{curveness:p.curve,color:p.inherited?'#a8a197':'#a57551',type:p.inherited?'dashed':'solid',opacity:.7,width:1.4}})),roam:true,draggable:true,scaleLimit:{min:.08,max:8},force:{repulsion:800,edgeLength:[180,260],gravity:.04,friction:.65},edgeSymbol:['none','arrow'],edgeSymbolSize:8,edgeLabel:{show:names,fontSize:10,color:'#855c3d',backgroundColor:'#fffcf6',padding:[3,5],borderRadius:4,formatter:p=>p.data.role},emphasis:{focus:'adjacency'}}]},true);
 $('status').textContent='画布 '+codes.size+' 个实体类型 · '+unique.length+' 条允许连接'+(!chosen?'；当前中心：'+label(focus):'；关系：'+label(chosen))+'。关系多时可从上方选择单个关系查看；点击节点看属性，点击连线看定义。';$('no-graph').hidden=codes.size>0;
}
for(const r of rows.filter(r=>r.kind==='relation')){const option=text('option',r.label+' · '+r.code);option.value=r.code;$('relation-filter').append(option);}
$('relation-filter').onchange=()=>{renderStructure();const r=byCode.get($('relation-filter').value);if(r)showDetail(r);};
$('show-attributes').onchange=e=>{showAttributes=e.target.checked;renderStructure();};
$('inherit-attributes').onchange=e=>{inheritAttributes=e.target.checked;renderStructure();};
$('all-trees').onclick=()=>{treeAll=!treeAll;$('all-trees').textContent=treeAll?'查看当前继承树':'查看全部类型';renderStructure();};
$('expand-tree').onclick=()=>{collapsed.clear();renderStructure();};
$('tree-zoom-in').onclick=()=>{treeScale=Math.min(1.8,treeScale+.15);renderStructure();};
$('tree-zoom-out').onclick=()=>{treeScale=Math.max(.4,treeScale-.15);renderStructure();};

