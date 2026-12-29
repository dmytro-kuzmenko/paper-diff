'use strict';
const $ = id => document.getElementById(id);
const icons = {
  swap:'M3 8h17l-5-5M21 16H4l5 5',
  refresh:'M20 5v6h-6M4 19v-6h6M20 11a8 8 0 0 0-15-4M4 13a8 8 0 0 0 15 4',
  upload:'M12 16V3m-6 6 6-6 6 6M3 15v6h18v-6',
  download:'M12 3v13m-6-6 6 6 6-6M3 16v5h18v-5',
  moon:'M21 14A9 9 0 0 1 10 3a9 9 0 1 0 11 11Z',
  sun:'M17 12a5 5 0 1 1-10 0 5 5 0 0 1 10 0M12 1v2m0 18v2M1 12h2m18 0h2M4 4l2 2m12 12 2 2M4 20l2-2M18 6l2-2',
  pen:'M4 14 16 2l6 6-12 12zM3 21l3-5m5-9 6 6M13 22h9',
  panel:'M2 4h20v16H2zM9 4v16',
  external:'M14 3h7v7M21 3 10 14M10 5H4v15h15v-6'
};
function icon(name){
  return '<svg aria-hidden="true" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="'+icons[name]+'"/></svg>';
}
document.querySelectorAll('[data-icon]').forEach(el=>el.insertAdjacentHTML('afterbegin',icon(el.dataset.icon)));
function el(tag,cls='',text=''){
  const node=document.createElement(tag);
  node.className=cls;
  node.textContent=text;
  return node;
}
function button(label,fn,cls=''){
  const b=el('button',cls,label);
  b.onclick=fn;
  return b;
}
const names={all:'All',added:'Added',modified:'Modified',deleted:'Deleted',figure:'Figures',note:'Highlights'};
const symbols={all:'≡',added:'+',modified:'~',deleted:'−',figure:'F',note:'H'};
const narrow=matchMedia('(max-width:900px)');
let data, uploads, pair, notes=[], filter='all', mode='post', zoom=100, marking=false;
let request=0, pinned=false, timer, selectionParts, drag, active;
const pop=$('popover'), viewer=$('viewer');
const calloutPrefs={single:true,both:false};
const calloutMode=()=>mode==='both'?'both':'single';
const svgNode=name=>document.createElementNS('http://www.w3.org/2000/svg',name);
const pageObserver=new ResizeObserver(layoutRails);
const pct=n=>n*100+'%';
const sides=['pre','post'];
const query=()=>new URLSearchParams({pre:$('pre').value,post:$('post').value});
document.body.classList.add('closed');
const memoryStore=new Map();
const storeGet=k=>{try{return localStorage.getItem(k)}catch{return memoryStore.get(k)??null}};
const storeSet=(k,v)=>{memoryStore.set(k,v);try{localStorage.setItem(k,v)}catch{}};
function theme(dark){
  document.body.classList.toggle('dark',dark);
  $('theme').innerHTML=icon(dark?'sun':'moon');
  $('theme').title='Switch to '+(dark?'Parchment':'Espresso');
  storeSet('paper-theme',dark?'dark':'light');
}
theme(storeGet('paper-theme')==='dark');
$('theme').onclick=()=>theme(!document.body.classList.contains('dark'));
$('collapse').onclick=()=>document.body.classList.toggle('closed');

function status(message){
  $('status').hidden=!message;
  $('status').textContent=message;
}
async function api(url,options){
  const res=await fetch(url,options);
  const obj=await res.json();
  if(!res.ok) throw Error(obj.error);
  return obj;
}
async function refresh(){
  const id=++request;
  status('Loading…');
  try{
    const info=await api('/api/versions');
    if(id!==request) return;
    uploads=null;
    $('refresh').hidden=info.mode!=='git';
    $('demo').hidden=!info.demo_available || info.mode==='git';
    if(info.mode==='upload'){
      viewer.append($('files'));
      status('');
      return;
    }
    const prev={pre:$('pre').value,post:$('post').value};
    for(const s of sides){
      const select=$(s);
      select.replaceChildren(...info.versions.map(v=>new Option(
        info.mode==='git'?[v.short_rev,v.date,v.subject,...v.tags].filter(Boolean).join(' · '):v.subject,v.rev)));
      select.disabled=false;
      const keep=info.mode==='git' && info.versions.some(v=>v.rev===prev[s]);
      select.value=keep?prev[s]:info[s];
    }
    $('refresh').title=info.repo+' / '+info.paper_dir;
    compare();
  }catch(e){
    if(id===request){
      document.body.classList.remove('landing');
      status(e.message+'\nYou can still upload two PDFs.');
    }
  }
}
async function compare(){
  const id=++request;
  closePop();
  $('chip').hidden=true;
  document.body.classList.remove('landing');
  $('picker').append($('files'));
  const git=!$('refresh').hidden && !uploads;
  $('redline').hidden=!git;
  $('redline').disabled=sides.some(s=>$(s).value.startsWith('pdf:'));
  for(const s of sides){
    const select=$(s);
    const pill=select.previousElementSibling;
    select.hidden=!git;
    pill.hidden=git;
    pill.textContent=pill.title=uploads?uploads[s].name:select.selectedOptions[0]?.text||'';
  }
  $('export').disabled=true;
  pageObserver.disconnect();
  viewer.replaceChildren();
  $('list').replaceChildren();
  $('filters').replaceChildren();
  data=null;
  status(uploads?'Comparing PDFs…':'Preparing paper versions…');
  try{
    let result;
    if(uploads){
      const body={};
      for(const s of sides){
        body[s+'_name']=uploads[s].name;
        body[s+'_b64']=uploads[s].base64;
        $(s).replaceChildren(new Option(uploads[s].name,s));
        $(s).disabled=true;
      }
      result=await api('/api/diff-upload',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
    }else{
      sides.forEach(s=>$(s).title=$(s).selectedOptions[0]?.text||'');
      result=await api('/api/diff?'+query());
    }
    if(id!==request) return;
    data=result;
    pair='paper-notes:'+data.pre.hash+'..'+data.post.hash;
    notes=JSON.parse(storeGet(pair)||'[]');
    filter='all';
    active=null;
    status('');
    sidebar();
    render();
  }catch(e){if(id===request) status(e.message)}
}
$('swap').onclick=()=>{
  if(uploads) [uploads.pre,uploads.post]=[uploads.post,uploads.pre];
  else [$('pre').value,$('post').value]=[$('post').value,$('pre').value];
  compare();
};
$('pre').onchange=$('post').onchange=compare;
$('refresh').onclick=refresh;
$('upload').onclick=()=>$('picker').showModal();
$('picker').querySelector('.close').onclick=()=>$('picker').close();
$('demo').onclick=()=>{
  $('picker').close();
  uploads=null;
  sides.forEach((s,i)=>$(s).replaceChildren(new Option('sample_v'+(i+1)+'.pdf','demo:v'+(i+1))));
  compare();
};
for(const zone of document.querySelectorAll('.drop')){
  const input=zone.querySelector('input');
  input.onchange=()=>{
    zone.querySelector('span').textContent=input.files[0]?.name||'Choose PDF';
  };
  zone.ondragover=e=>{
    e.preventDefault();
    zone.classList.add('over');
  };
  zone.ondragleave=()=>zone.classList.remove('over');
  zone.ondrop=e=>{
    e.preventDefault();
    zone.classList.remove('over');
    if(e.dataTransfer.files.length!==1) return;
    input.files=e.dataTransfer.files;
    input.onchange();
  };
}
$('files').onsubmit=async e=>{
  e.preventDefault();
  const id=++request;
  const read=file=>new Promise((resolve,reject)=>{
    const reader=new FileReader();
    reader.onload=()=>resolve({name:file.name,base64:reader.result.split(',')[1]});
    reader.onerror=()=>reject(reader.error);
    reader.readAsDataURL(file);
  });
  $('picker').close();
  try{
    const [pre,post]=await Promise.all([read($('first').files[0]),read($('second').files[0])]);
    if(id!==request) return;
    uploads={pre,post};
    compare();
  }catch(e){if(id===request) status(e.message)}
};
$('redline').onclick=()=>window.open('/api/latexdiff?'+query(),'_blank','noopener');
$('export').onclick=()=>{
  const link=el('a');
  link.href=URL.createObjectURL(new Blob([JSON.stringify({pair,notes},null,2)],{type:'application/json'}));
  link.download='paper-notes.json';
  link.click();
  setTimeout(()=>URL.revokeObjectURL(link.href),1000);
};

function locations(c,side){
  if(side==='post' && c.anchor){
    const {page,x,y}=c.anchor;
    return [{page,rects:[[x,y,x,y]]}];
  }
  return c[side];
}
function position(c){
  const p=locations(c,'post')[0]||c.pre[0];
  const r=p.rects[0];
  const col=(r[0]<0.35&&r[2]>0.65)?0:(r[0]<0.48?1:2);
  return p.page*10+col*2+r[1];
}
function sidebar(){
  const all=[...data.changes,...notes];
  $('export').disabled=!notes.length;
  const counts={...data.counts,all:all.length,note:notes.length};
  $('filters').replaceChildren();
  for(const [key,name] of Object.entries(names)){
    const b=button('',()=>{filter=key;sidebar();$('list').scrollTop=0},key+(filter===key?' chosen':''));
    b.append(el('span','symbol',symbols[key]),name,el('b','',counts[key]));
    $('filters').append(b);
  }
  const list=$('list'),frag=document.createDocumentFragment();
  let prev=-1;
  for(const c of all.filter(c=>filter==='all'||filter===c.type).sort((a,b)=>position(a)-position(b))){
    const page=(locations(c,'post')[0]||c.pre[0]).page;
    if(page!==prev){
      frag.append(el('div','pagegroup','Page '+(page+1)));
      prev=page;
    }
    const b=button('',()=>jump(c),'entry '+c.type+(active===c.id?' selected':''));
    b.dataset.id=c.id;
    const label=el('strong');
    label.append(el('span','symbol',symbols[c.type]),title(c));
    const text=el('p');
    if(c.type==='modified') text.append(el('del','',c.pre_text.slice(0,40)),' → ');
    if(c.type==='deleted') text.append(el('del','',c.pre_text));
    else text.append(c.note||c.post_text||c.pre_text||'Area highlight');
    b.append(label,text);
    frag.append(b);
  }
  if(!frag.childNodes.length) frag.append(el('div','empty',filter==='note'?'Select text or turn on Highlight to mark an area.':'No changes here.'));
  list.replaceChildren(frag);
}
function title(c){
  if(c.type==='figure') return 'Figure '+(!c.pre.length?'added':!c.post.length?'deleted':'changed');
  return c.type==='note'?'Highlight':names[c.type];
}
function jump(c){
  if(narrow.matches) document.body.classList.add('closed');
  if(mode!=='both'&&!locations(c,mode).length){
    mode=mode==='pre'?'post':'pre';
    render();
  }
  if(c.type!=='note'){
    $('overlay').checked=true;
    if(+$('opacity').value===0) $('opacity').value=100;
    overlay();
  }
  active=c.id;
  document.querySelectorAll('.entry.selected').forEach(e=>e.classList.remove('selected'));
  document.querySelector('.entry[data-id="'+c.id+'"]')?.classList.add('selected');
  const marks=[...viewer.querySelectorAll('.mark[data-id="'+c.id+'"]')];
  for(const mark of marks){
    mark.classList.remove('pulse');
    void mark.offsetWidth;
    mark.classList.add('pulse');
  }
  const mark=marks.find(m=>m.closest('.pane').id==='pane-post')||marks[0];
  mark.scrollIntoView({behavior:'smooth',block:'center',inline:'center'});
  const rect=viewer.getBoundingClientRect();
  detail(c,rect.left+18,rect.top+55,true);
}

const ctx=document.createElement('canvas').getContext('2d');
ctx.font='100px "Times New Roman"';
const widths=new Map();
function textLayer(words){
  const layer=el('div','layer');
  for(const w of words){
    // Keep words in one inline formatting context for Chrome's phrase search.
    const slot=el('span','slot');
    const span=el('span','word',w.t+' ');
    if(!widths.has(w.t)) widths.set(w.t,ctx.measureText(w.t).width/100);
    const scale=w.w/(w.h*widths.get(w.t));
    span.style.cssText='left:'+w.x*100+'cqw;top:'+w.y*100+'cqh;font-size:'+w.h*100+'cqh;transform:scaleX(var(--ratio)) scaleX('+scale+')';
    slot.append(span);
    layer.append(slot);
  }
  return layer;
}
function render(){
  closePop();
  pageObserver.disconnect();
  $('callouts').checked=calloutPrefs[calloutMode()];
  toggleRails();
  for(const b of $('views').children) b.classList.toggle('chosen',b.dataset.mode===mode);
  if(!data) return;
  viewer.replaceChildren();
  for(const side of mode==='both'?sides:[mode]){
    const pane=el('div','pane');
    pane.id='pane-'+side;
    pane.dataset.side=side;
    const doc=data[side];
    doc.pages.forEach((p,i)=>{
      const sheet=el('div','sheet');
      const head=el('div','pagehead');
      const link=el('a');
      link.href='/api/pdf/'+doc.hash+'.pdf';
      link.target='_blank';
      link.innerHTML=icon('external')+' Open PDF';
      head.append(el('b','label',side),'Page '+(i+1)+' of '+doc.pages.length,link);
      const paper=el('div','paper');
      paper.dataset.page=i;
      paper.style.aspectRatio=p.width+'/'+p.height;
      paper.style.setProperty('--ratio',p.width/p.height);
      const img=el('img');
      img.alt='';
      img.loading=i?'lazy':'eager';
      img.src='/api/page/'+doc.hash+'/'+i+'.png';
      paper.append(img,textLayer(p.words),el('div','marks'));
      const spread=el('div','spread');
      const leaders=svgNode('svg');
      leaders.setAttribute('class','leaders');
      leaders.setAttribute('aria-hidden','true');
      spread.append(el('div','rail left'),paper,el('div','rail right'),leaders);
      sheet.append(head,spread);
      pane.append(sheet);
      pageObserver.observe(paper);
    });
    viewer.append(pane);
  }
  if(mode==='both'){
    let source;
    for(const pane of viewer.children){
      const other=pane===viewer.firstChild?viewer.lastChild:viewer.firstChild;
      pane.onscroll=()=>{
        if(source && source!==pane) return;
        source=pane;
        other.scrollTop=pane.scrollTop/Math.max(1,pane.scrollHeight-pane.clientHeight)*(other.scrollHeight-other.clientHeight);
        other.scrollLeft=pane.scrollLeft;
        requestAnimationFrame(()=>source=null);
      };
    }
  }
  setZoom(zoom);
  paint();
}
function box(node,[x,y,u,v]){
  Object.assign(node.style,{left:pct(x),top:pct(y),width:pct(u-x),height:pct(v-y)});
}
function paint(){
  for(const pane of viewer.children){
    const side=pane.dataset.side;
    const layers=pane.querySelectorAll('.marks');
    layers.forEach(l=>l.replaceChildren());
    pane.querySelectorAll('.rail,.leaders').forEach(l=>l.replaceChildren());
    for(const c of [...data.changes,...notes]){
      for(const loc of locations(c,side)){
        for(const [index,rect] of loc.rects.entries()){
          const badge=c.anchor&&side==='post';
          const mark=badge?el('button','mark badge deleted','−'):el('div','mark '+c.type);
          if(badge){
            mark.style.left=pct(Math.min(.97,rect[0]));
            mark.style.top=pct(rect[1]);
            mark.ariaLabel='Deleted text';
          }else box(mark,rect);
          mark.dataset.id=c.id;
          mark.item=c;
          mark.rect=rect;
          layers[loc.page].append(mark);
          if(index===0 && ['modified','added','deleted'].includes(c.type)) addCallout(mark);
        }
      }
    }
  }
  layoutRails();
}

function addCallout(mark){
  const c=mark.item;
  const spread=mark.closest('.spread');
  const rail=spread.querySelector(mark.rect[0]<.48?'.left':'.right');
  const card=button('',()=>cardDetail(card,true),'callout '+c.type);
  const snippet=el('span');
  if(c.pre_text) snippet.append(el('del','',c.pre_text));
  if(c.post_text) snippet.append((c.pre_text?' → ':'')+c.post_text);
  card.setAttribute('aria-label',title(c)+' · '+snippet.textContent);
  card.append(snippet);
  card.item=c;
  card.anchorMark=mark;
  const path=svgNode('path');
  path.setAttribute('class','leader '+c.type);
  card.dataset.id=path.dataset.id=c.id;
  card.leader=path;
  rail.append(card);
  spread.querySelector('svg').append(path);
}

function cardDetail(card,pin){
  const r=card.getBoundingClientRect();
  const x=card.closest('.left')?r.right+8:r.left-388;
  detail(card.item,x,r.top,pin);
}

// Subtract each card's required offset in a tightly packed rail. The
// remaining free space must be nondecreasing. Pool collisions so a group
// of nearby edits shares the displacement instead of pushing the last
// card far away from its anchor.
function packRail(items,height){
  items.sort((a,b)=>a.y-b.y);
  const groups=[];
  let offset=0;
  for(const item of items){
    item.top=offset;
    let space=item.y-item.h/2-offset;
    let count=1;
    while(groups.length && groups.at(-1).space>space){
      const prev=groups.pop();
      space=(space*count+prev.space*prev.count)/(count+prev.count);
      count+=prev.count;
    }
    groups.push({space,count});
    offset+=item.h+4;
  }
  const extent=Math.max(height,offset-4);
  let index=0;
  for(const {space,count} of groups){
    const shift=Math.max(0,Math.min(space,extent-offset+4));
    for(let i=0;i<count;i++) items[index++].top+=shift;
  }
  return extent;
}

function layoutRails(){
  if(!viewer.classList.contains('withRails')) return;
  const extents=[], layouts=[];
  // Read geometry together, before writing any positions or SVG paths.
  for(const spread of viewer.querySelectorAll('.spread')){
    const paper=spread.querySelector('.paper');
    const page=+paper.dataset.page;
    const bounds=spread.getBoundingClientRect();
    const height=paper.getBoundingClientRect().height;
    const rails=[];
    let extent=height;
    for(const rail of spread.querySelectorAll('.rail')){
      const left=rail.classList.contains('left');
      const edge=rail.getBoundingClientRect();
      const start=(left?edge.right:edge.left)-bounds.left;
      const items=Array.from(rail.children,card=>{
        const mark=card.anchorMark;
        const r=mark.getBoundingClientRect();
        const x=(left?r.left:r.right)-bounds.left;
        return {card,x,y:r.top+r.height/2-bounds.top,h:card.getBoundingClientRect().height};
      });
      extent=Math.max(extent,packRail(items,height));
      rails.push({items,start,left});
    }
    extents[page]=Math.max(extents[page]||0,extent);
    layouts.push({spread,page,rails});
  }
  for(const {spread,page,rails} of layouts){
    // Equal row heights keep the two panes aligned when both show callouts.
    spread.style.setProperty('--extent',extents[page]+'px');
    for(const {items,start,left} of rails){
      for(const {card,x,y,h,top} of items){
        card.style.top=top+'px';
        const mid=top+h/2;
        const bend=start+(left?1:-1)*Math.min(40,Math.abs(x-start)*.65);
        card.leader.setAttribute('d',`M${start} ${mid} C${bend} ${mid} ${bend} ${y} ${x} ${y}`);
      }
    }
  }
}
function toggleRails(){
  const enabled=$('overlay').checked;
  $('callouts').disabled=!enabled;
  viewer.classList.toggle('withRails',enabled&&$('callouts').checked);
}
$('callouts').onchange=()=>{
  calloutPrefs[calloutMode()]=$('callouts').checked;
  closePop();
  const panes=Array.from(viewer.children,p=>[p,p.scrollTop/p.scrollHeight]);
  toggleRails();
  layoutRails();
  for(const [pane,fraction] of panes) pane.scrollTop=pane.scrollHeight*fraction;
};
function setZoom(value){
  const old=zoom;
  zoom=Math.max(50,Math.min(300,value));
  $('scale').textContent=zoom+'%';
  viewer.style.setProperty('--width',zoom+'%');
  viewer.style.setProperty('--max',zoom*9.5+'px');
  for(const pane of viewer.children) pane.scrollTop*=zoom/old;
}
$('minus').onclick=()=>setZoom(zoom-10);
$('plus').onclick=()=>setZoom(zoom+10);
$('scale').onclick=()=>setZoom(100);
$('views').onclick=e=>{
  if(!e.target.dataset.mode) return;
  const pane=viewer.firstChild;
  const fraction=pane?pane.scrollTop/pane.scrollHeight:0;
  mode=e.target.dataset.mode;
  render();
  for(const p of viewer.children) p.scrollTop=p.scrollHeight*fraction;
};
function overlay(){
  viewer.classList.toggle('noDiff',!$('overlay').checked);
  viewer.style.setProperty('--opacity',$('opacity').value/100);
  toggleRails();
}
$('overlay').onchange=$('opacity').oninput=overlay;
$('highlight').onclick=()=>{
  marking=!marking;
  $('highlight').setAttribute('aria-pressed',marking);
  viewer.classList.toggle('marking',marking);
};
let linkedId,pinnedItem;
function linkChange(c){
  if(linkedId===c?.id) return;
  for(const node of viewer.querySelectorAll('.linked')) node.classList.remove('linked');
  linkedId=c?.id;
  if(c){
    for(const node of viewer.querySelectorAll('[data-id="'+CSS.escape(String(c.id))+'"]')){
      node.classList.add('linked');
    }
  }
}
function closePop(){
  clearTimeout(timer);
  linkChange(null);
  pop.hidden=true;
  pinned=false;
  pinnedItem=null;
}
function place(node,x,y){
  node.hidden=false;
  node.style.left=Math.max(6,Math.min(x,innerWidth-node.offsetWidth-12))+'px';
  node.style.top=Math.max(6,Math.min(y,innerHeight-node.offsetHeight-12))+'px';
}
function detail(c,x,y,pin){
  closePop();
  linkChange(c);
  pinned=pin;
  pinnedItem=pin?c:null;
  pop.className=c.type;
  const header=el('div','heading');
  header.append(el('strong',c.type,title(c)),button('×',closePop,'close'));
  pop.replaceChildren(header);
  for(const s of sides){
    if(!c[s+'_text']) continue;
    const text=el('p');
    const old=s==='pre' && (c.type==='deleted'||c.type==='modified');
    text.append(old?el('del','',c.pre_text):c[s+'_text']);
    pop.append(el('div','label',s),text);
  }
  if(c.type==='note'){
    const input=el('textarea');
    input.maxLength=500;
    input.placeholder='Optional note…';
    input.value=c.note;
    pop.append(input,button('Save note',()=>{c.note=input.value.trim();persist();closePop()},'primary'),
      button('Remove',()=>{notes=notes.filter(n=>n.id!==c.id);persist();closePop()}));
  }
  place(pop,x,y);
  pop.scrollTop=0;
}
function persist(){
  storeSet(pair,JSON.stringify(notes));
  paint();
  sidebar();
}
function addNote(parts,x,y){
  const c={type:'note',id:crypto.randomUUID(),pre:[],post:[],pre_text:'',post_text:'',note:''};
  for(const {side,page,rects,text} of parts){
    c[side].push({page,rects});
    c[side+'_text']+=(c[side+'_text']?' ':'')+text;
  }
  notes.push(c);
  persist();
  $('chip').hidden=true;
  getSelection().removeAllRanges();
  detail(c,x+10,y+12,true);
}
function point(paper,e){
  const r=paper.getBoundingClientRect();
  const clamp=v=>Math.max(0,Math.min(1,v));
  return [clamp((e.clientX-r.left)/r.width),clamp((e.clientY-r.top)/r.height)];
}
function hit(e){
  const card=e.target.closest('.callout');
  if(card) return card.item;
  if(e.target.item) return e.target.item;
  const paper=e.target.closest('.paper');
  if(!paper) return;
  const [x,y]=point(paper,e);
  const marks=paper.querySelector('.marks').children;
  for(let i=marks.length-1;i>=0;i--){
    const m=marks[i];
    if(m.item.type!=='note'&&(!$('overlay').checked||!+$('opacity').value)) continue;
    const [a,b,u,v]=m.rect;
    if(a<=x&&x<=u&&b<=y&&y<=v) return m.item;
  }
}
viewer.onmousemove=e=>{
  clearTimeout(timer);
  if(drag||e.buttons||!getSelection().isCollapsed) return;
  const c=hit(e);
  if(pinned){linkChange(c||pinnedItem);return}
  linkChange(c);
  const card=e.target.closest('.callout');
  if(card) timer=setTimeout(()=>cardDetail(card,false),320);
  else if(c) timer=setTimeout(()=>detail(c,e.clientX+12,e.clientY+15,false),320);
  else closePop();
};
viewer.onmouseleave=()=>{
  clearTimeout(timer);
  if(pinned) linkChange(pinnedItem);
  else timer=setTimeout(closePop,240);
};
pop.onmouseenter=()=>clearTimeout(timer);
pop.onmouseleave=()=>{if(!pinned) closePop()};
document.addEventListener('keydown',e=>{
  if($('picker').open) return;
  if(e.key==='Escape'){closePop();$('chip').hidden=true;return}
  if(e.target.matches('input, textarea, select') || e.target.isContentEditable) return;
  if(!data || e.ctrlKey || e.metaKey || e.altKey) return;
  const step={j:1,n:1,k:-1,p:-1}[e.key.toLowerCase()];
  if(!step) return;
  const entries=[...$('list').querySelectorAll('.entry')];
  if(!entries.length) return;
  const current=entries.findIndex(entry=>entry.classList.contains('selected'));
  const next=current<0?(step>0?0:entries.length-1):(current+step+entries.length)%entries.length;
  e.preventDefault();
  entries[next].click();
  entries[next].scrollIntoView({block:'nearest'});
});
function area(e){
  const [x,y]=point(drag.paper,e);
  return [Math.min(x,drag.x),Math.min(y,drag.y),Math.max(x,drag.x),Math.max(y,drag.y)];
}
document.addEventListener('mousedown',e=>{
  if(!pop.contains(e.target)) closePop();
  if(!$('chip').contains(e.target)) $('chip').hidden=true;
  const paper=e.target.closest('.paper');
  if(marking&&paper&&e.button===0&&!e.target.closest('.badge')&&(!e.target.closest('.word')||e.shiftKey)){
    e.preventDefault();
    getSelection().removeAllRanges();
    const [x,y]=point(paper,e);
    drag={paper,x,y,node:el('div','draft')};
    paper.querySelector('.marks').append(drag.node);
  }
});
document.addEventListener('mousemove',e=>{if(drag) box(drag.node,area(e))});
function selection(){
  const sel=getSelection(),parts=[];
  if(!sel.rangeCount||sel.isCollapsed||!viewer.contains(sel.anchorNode)||!viewer.contains(sel.focusNode)) return parts;
  const range=sel.getRangeAt(0);
  for(const paper of viewer.querySelectorAll('.paper')){
    if(!range.intersectsNode(paper)) continue;
    const side=paper.closest('.pane').dataset.side,page=+paper.dataset.page;
    const words=data[side].pages[page].words;
    const rects=[],text=[];
    const bounds=paper.getBoundingClientRect();
    paper.querySelectorAll('.word').forEach((span,i)=>{
      if(!range.intersectsNode(span)) return;
      const w=words[i],node=span.firstChild;
      const start=node===range.startContainer?range.startOffset:0;
      const end=node===range.endContainer?Math.min(w.t.length,range.endOffset):w.t.length;
      if(end<=start) return;
      const r=document.createRange();
      r.setStart(node,start);
      r.setEnd(node,end);
      const b=r.getBoundingClientRect();
      let x=(b.left-bounds.left)/bounds.width,u=(b.right-bounds.left)/bounds.width;
      const prev=rects.at(-1);
      if(prev&&Math.abs(prev[1]-w.y)<w.h*.35&&x>=prev[2]-.002&&x-prev[2]<.02) prev[2]=u;
      else rects.push([x,w.y,u,w.y+w.h]);
      text.push(w.t.slice(start,end));
    });
    if(rects.length) parts.push({side,page,rects,text:text.join(' ')});
  }
  return parts;
}
document.addEventListener('mouseup',e=>{
  if(e.button!==0) return;
  const x=e.clientX,y=e.clientY;
  if(drag){
    const rect=area(e),paper=drag.paper;
    drag.node.remove();
    drag=null;
    if(rect[2]-rect[0]>.004&&rect[3]-rect[1]>.003){
      addNote([{page:+paper.dataset.page,side:paper.closest('.pane').dataset.side,rects:[rect],text:''}],x,y);
      return;
    }
  }
  if(!viewer.contains(e.target)||e.target.closest('.callout')) return;
  selectionParts=selection();
  if(selectionParts.length){
    if(marking) addNote(selectionParts,x,y);
    else place($('chip'),x+5,y+12);
  }else{
    const c=hit(e);
    if(c) detail(c,x+10,y+12,true);
  }
});
$('chip').onmousedown=e=>e.preventDefault();
$('chip').onclick=e=>addNote(selectionParts,e.clientX,e.clientY);
refresh();
