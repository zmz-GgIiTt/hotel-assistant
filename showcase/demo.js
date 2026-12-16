"use strict";
// This page contains no API clients. All state belongs to this tab.
const $ = selector => document.querySelector(selector);
const messages = $("#messages"), panel = $("#panel"), content = $("#content");
const icons = {
  info:'<circle cx="12" cy="12" r="9"/><path d="M12 11v6m0-10v.1"/>',
  key:'<circle cx="8" cy="9" r="5"/><path d="m12 12 8 8m-5-5 2-2m1 5 2-2"/>',
  down:'<path d="m6 9 6 6 6-6"/>',
  pin:'<path d="M20 10c0 5-8 12-8 12S4 15 4 10a8 8 0 1 1 16 0Z"/><circle cx="12" cy="10" r="2.6"/>',
  bell:'<path d="M2 19h20M4 16a8 8 0 1 1 16 0Zm8-8V5m-2 0h4M8 13l1-1"/>',
  list:'<rect x="5" y="4" width="14" height="18" rx="3"/><path d="M9 2h6v4H9zM9 11h6m-6 5h4"/>',
  compass:'<circle cx="12" cy="12" r="10"/><path d="m17 7-3 7-7 3 3-7Z"/>',
  pen:'<path d="M19 14v4a3 3 0 0 1-3 3H6a3 3 0 0 1-3-3V8a3 3 0 0 1 3-3h4m7-2 4 4-10 10-5 1 1-5ZM15 5l4 4"/>',
  shield:'<path d="m12 2 8 3v6q0 6-8 11-8-5-8-11V5Zm-4 9 3 3 5-5"/>',
  refresh:'<path d="M3 5v6h6M4 10a8.5 8.5 0 1 1 1 7"/>',
  wave:'<path d="M2 14q5 3 10 0t10 0M2 19q5 3 10 0t10 0M6 10a6 6 0 0 1 12 0"/>',
  send:'<path d="M3 10 21 3l-7 18-3-8Zm8 3L21 3"/>',
  x:'<path d="m6 6 12 12M18 6 6 18"/>',
  cup:'<path d="M4 9h13v5a5 5 0 0 1-5 5H9a5 5 0 0 1-5-5Zm13 1h2a3 3 0 0 1-2 6M3 22h17M7 3v2m4-3v3m4-2v2"/>',
  book:'<path d="M12 6Q7 3 2 5v14q5-2 10 1 5-3 10-1V5q-5-2-10 1Zm0 0v14"/>',
  spark:'<path d="M10 3q1 8 9 9-8 1-9 9-1-8-8-9 7-1 8-9ZM19 2v6m-3-3h6M20 16v4m-2-2h4"/>',
  check:'<path d="m4 12 5 5L20 6"/>'
};
function node(tag, cls="", text="") {
  const n = document.createElement(tag);
  n.className = cls;
  n.textContent = text;
  return n;
}
function paint(i) {
  i.setAttribute("aria-hidden","true");
  i.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round">'+icons[i.dataset.icon]+'</svg>';
  return i;
}
function icon(name) {
  const i=node("i");
  i.dataset.icon=name;
  return paint(i);
}
document.querySelectorAll("[data-icon]").forEach(paint);
function button(text, fn, cls="btn") {
  const b=node("button",cls,text);
  b.type="button";
  b.addEventListener("click",fn);
  return b;
}
function show(title, ...children) {
  $("#panel-title").textContent=title;
  content.replaceChildren(...children);
  if(!panel.open) panel.showModal();
  panel.scrollTop=0;
}
function closePanel() { if(panel.open) panel.close(); }
function block(title, name, meta="") {
  const box=node("section","result"), heading=node("h3");
  heading.append(icon(name),title,node("span","",meta));
  box.append(heading);
  return box;
}
function line(text, mine=false) {
  const row=node("p",mine?"bubble mine":"bubble",text);
  messages.append(row);
  return row;
}
function reveal(row) {
  requestAnimationFrame(()=>{
    messages.scrollTop = Math.max(0, messages.scrollTop + row.getBoundingClientRect().top - messages.getBoundingClientRect().top - 12);
  });
}
const units={water:"瓶",towels:"条",cleaning:"次",slippers:"双"};
const names={water:"饮用水",towels:"毛巾",cleaning:"客房清洁",slippers:"拖鞋"};
const spots=[
  ["五四广场","滨海广场 · 城市地标","沿海步道",0.6,9,5],
  ["青岛奥帆中心","帆船码头 · 海景","浮山湾滨海步道",1.8,26,11],
  ["八大关","历史街区 · 建筑漫步","太平角公园",4.1,59,18],
  ["栈桥","海岸长廊 · 回澜阁","第一海水浴场",7.4,106,29],
  ["海风小馆","家常海鲜 · 示例餐厅","香港中路",0.8,12,6],
  ["湾畔咖啡","咖啡甜点 · 示例餐厅","燕儿岛路",1.5,22,9],
  ["岛城水饺","本地面食 · 示例餐厅","闽江路",1.1,16,8]
];
let guest=true, orders=[], draft=null, choices=[], mode="walking", missing=null, feedback=[];
function start(asGuest=true) {
  guest=asGuest;
  orders=[]; draft=null; choices=[]; mode="walking"; missing=null; feedback=[];
  closePanel();
  $("#role span").textContent=guest?"305 房":"游客";
  $("#input").value="";
  $("#count").hidden=true;
  $(".place h1").textContent=guest?"欢迎入住海岚":"欢迎来到海岚";
  document.body.classList.remove("started");
  $("#suggestions").replaceChildren();
  const intro=node("div","welcome");
  intro.append(node("h2","","你好，我是小岚"),node("p","",guest?"问酒店、查路线、叫服务，一句话就能安排。":"可以查询公开的酒店资料，切换到 305 房可体验完整服务。"));
  const cards=node("div","starters");
  const prompts=guest?[[0,"spark","试试多任务"],[1,"cup","酒店问答"],[2,"compass","青岛出行"]]:[[1,"cup","酒店问答"],[4,"bell","行李寄存"],[5,"info","退房安排"]];
  for (const [index,name,title] of prompts) {
    const text=sample.examples[index].message;
    const b=button("",()=>ask(text),"starter"), label=node("span");
    label.append(node("b","",title),text);
    b.append(icon(name),label);
    cards.append(b);
  }
  intro.append(cards);
  messages.replaceChildren(intro);
  messages.scrollTop=0;
}
function begin() {
  closePanel();
  if($(".welcome")) messages.replaceChildren();
  document.body.classList.add("started");
}
function suggestions() {
  const root=$("#suggestions");
  root.replaceChildren();
  const texts=guest?[...(draft?["查看待确认清单"]:[]),...(choices.length?["去第二个"]:[]),"早餐在哪里，几点结束？","送两条毛巾和一双拖鞋","推荐附近景点，打车要多久","我想寄存行李"]:["早餐在哪里，几点结束？","退房时间是几点","我想寄存行李"];
  texts.forEach(text=>root.append(button(text,()=>ask(text),"chip")));
}
function denied() {
  show("需要客房身份",node("p","","你正在体验前台游客模式。客房服务、周边路线和反馈需要有效的入住信息。"),
    button("模拟入住 305 房",()=>start(true),"btn primary wide"));
}
function picker(box, items, keys, changed) {
  for(const key of keys) {
    const row=node("div","pair"), qty=node("div","qty"), count=node("span");
    const adjust=step=>{
      items[key]=Math.min(10,Math.max(0,(items[key]||0)+step));
      paintQty(); changed();
    };
    const minus=button("−",()=>adjust(-1),""), plus=button("+",()=>adjust(1),"");
    minus.setAttribute("aria-label","减少"+names[key]);
    plus.setAttribute("aria-label","增加"+names[key]);
    const paintQty=()=>{
      count.textContent=(items[key]||0)+units[key];
      minus.disabled=!items[key];
      plus.disabled=items[key]===10;
    };
    paintQty();
    qty.append(minus,count,plus);
    row.append(node("span","",sample.catalog[key]),qty);
    box.append(row);
  }
}
function selected(items){return Object.fromEntries(Object.entries(items).filter(([,v])=>v>0));}
function summary(items){return Object.entries(selected(items)).map(([k,v])=>names[k]+" × "+v+units[k]).join("、");}
function edit() {
  if(!guest) return denied();
  const items={...draft?.items};
  const box=node("div"), apply=button("生成待确认清单",()=>{
    begin();
    const q=line("客房服务 · "+summary(items),true);
    setDraft(selected(items)); suggestions(); reveal(q);
  },"btn primary wide");
  const changed=()=>{apply.disabled=!Object.keys(selected(items)).length;};
  picker(box,items,Object.keys(sample.catalog),changed);
  changed();
  show("客房服务 · 305 房",node("p","note","选择数量，核对清单后才能提交。每项最多 10 份。"),box,apply);
}
function removeDraft(status) {
  if(!draft) return;
  draft.box.replaceChildren(node("p","muted",status+" · "+(summary(draft.items)||"已清空")));
  draft=null; missing=null;
}
function setDraft(items) {
  removeDraft("清单已更新");
  missing=null;
  if(!Object.keys(items).length) return line("已取消待确认清单。");
  const box=block("核对客房服务","bell","305 房 · 待确认");
  const current={items,box};
  draft=current;
  const submit=button("确认提交",()=>{
    if(!guest||draft!==current) return;
    const order={id:"HL-"+String(orders.length+1).padStart(3,"0"),items:selected(items),stage:0};
    if(!Object.keys(order.items).length) return;
    orders.unshift(order);
    removeDraft("已提交 "+order.id);
    $("#count").textContent=orders.length;
    $("#count").hidden=false;
    const result=progressCard(order);
    messages.append(result); suggestions();reveal(result);
  },"btn primary");
  picker(box,items,Object.keys(items),()=>{submit.disabled=!Object.keys(selected(items)).length;});
  const actions=node("div","actions");
  actions.append(submit,button("增减项目",edit),button("取消",()=>{
    if(draft!==current) return;
    removeDraft("已取消");suggestions();
  }));
  box.append(node("p","note","确认前不会生成工单，也可输入“水改成三瓶”。"),actions);
  messages.append(box);
}
function progressCard(order) {
  const box=block("服务进度","list",order.id);
  box.append(node("p","",summary(order.items)));
  const steps=node("ol","steps");
  sample.stages.forEach((s,i)=>steps.append(node("li",i<=order.stage?"past":"",s)));
  box.append(steps,node("p","note",["等待前台分配给客房部","客房部已接单","客房部正在处理","服务已完成，感谢你的体验。"][order.stage]));
  if(order.stage<3) box.append(button("模拟酒店"+["分配","处理","完成"][order.stage],()=>{
    order.stage++;
    document.querySelectorAll('[data-order="'+order.id+'"]').forEach(old=>old.replaceWith(progressCard(order)));
  },"btn wide"));
  box.dataset.order=order.id;
  return box;
}
function progress() {
  if(!guest) return denied();
  show("我的服务",...(orders.length?orders.map(progressCard):[node("p","",draft?"清单还在等待你确认，暂时没有工单。":"暂无工单，确认客房服务后可在这里查看。")]),
    draft?button("查看待确认清单",()=>{closePanel();reveal(draft.box);},"btn primary wide"):button("申请客房服务",edit,"btn wide"));
}
function route(spot,travelMode) {
  const [name,,via,distance,walk,car]=spot;
  const walking=travelMode==="walking";
  const box=block("前往"+name,"compass","模拟路线"), info=node("div","route");
  info.append(node("strong","",(walking?"步行":"驾车")+"约 "+(walking?walk:car)+" 分钟"),"约 "+distance+" 公里");
  const path=node("div","path");
  ["海岚酒店（演示起点）",walking?via:"市区道路",name].forEach(p=>path.append(node("p","",p)));
  box.append(info,path,node("p","note","演示估算，未连接实时地图，不用于导航。"),
    button(walking?"改为驾车":"改为步行",()=>box.replaceWith(route(spot,walking?"driving":"walking")),"chip"));
  return box;
}
function recommend(hits,travelMode) {
  choices=hits; mode=travelMode;
  const box=block("选择目的地","pin",travelMode==="walking"?"步行":"驾车");
  hits.forEach((spot,index)=>{
    const b=button("",()=>{
      choices=hits;mode=travelMode;
      ask("去第"+(index+1)+"个");
    },"poi"), label=node("span","",spot[0]);
    label.append(node("small","",spot[1]));
    b.append(icon("pin"),label,node("b","","查看路线"));
    box.append(b);
  });
  box.append(node("p","note","模拟地点 · 选一个地点，或回复“去第二个”。"));
  messages.append(box);
}
function stayAnswer(text,sources) {
  const box=block("酒店问答","book"), source=node("p","source");
  source.append(icon("book"),"来源 · "+sources.join("、"));
  box.append(node("p","",text),source);
  messages.append(box);
}
const number=/\d+|[零一两二三四五六七八九十]+/g;
function readNumber(raw){
  if(!raw) return null;
  return /^\d+$/.test(raw)?Number(raw):"零一二三四五六七八九十".indexOf(raw.replace("两","二"));
}
function roomRequest(text) {
  const isFollow=missing && /^(?:要|就|来)?[\d一二两三四五六七八九十]+[条双瓶次份]?吧?$/.test(text);
  if(!isFollow && !/毛巾|浴巾|拖鞋|清洁|保洁|打扫|瓶水|矿泉水|饮用水|送水|水改|水从|水[加减再]|水不要|取消水|拿水/.test(text)) return false;
  if(!guest){line("客房服务需要入住，请先切换到 305 房。");return true;}
  if(/收费|免费|付费|多少钱|价格/.test(text)){line("演示资料暂未覆盖服务费用，请咨询前台。");return true;}
  const items={...draft?.items}, matches=[...text.matchAll(/毛巾|浴巾|拖鞋|清洁|保洁|打扫|矿泉水|饮用水|(?<!海|热|开|冷)水(?!饺|果|族|上乐园)/g)];
  if(!matches.length && !isFollow) return false;
  const keys={"毛巾":"towels","浴巾":"towels","拖鞋":"slippers","清洁":"cleaning","打扫":"cleaning","保洁":"cleaning"};
  let need;
  for(const [idx,m] of (isFollow?[[text]]:matches).entries()) {
    const key=isFollow?missing.key:(keys[m[0]]||"water");
    const segment=isFollow?text:text.slice(idx?matches[idx-1].index+matches[idx-1][0].length:0,m.index+m[0].length);
    const suffix=idx===matches.length-1?text.slice(m.index+m[0].length):"";
    if(/取消|不要|不用|去掉/.test(segment+suffix)){delete items[key];continue;}
    const amount=readNumber((suffix.match(number)||segment.match(number)||[]).at(-1))??(key==="cleaning"?1:null);
    if(amount===null){need=key;continue;}
    const added=/再送|再来|再拿|多送|加/.test(segment+suffix)&&!/改成|改为/.test(segment+suffix);
    const value=amount+(added?(items[key]||0):0);
    if(value<1||value>10){line("每项服务数量为 1 至 10，请重新说明。");return true;}
    items[key]=value;
  }
  if(isFollow) Object.assign(items,missing.rest);
  if(need){
    const rest=Object.fromEntries(Object.entries(items).filter(([k])=>k!==need));
    missing={key:need,rest};
    line("请告诉我需要多少"+units[need]+names[need]+"，例如“两"+units[need]+"”。");
    return true;
  }
  setDraft(items);
  return true;
}
function resolve(text) {
  const q=text.toLowerCase().replace(/\s/g,"");
  if(/反馈|投诉|提建议/.test(q)) {openFeedback();return;}
  if(/进度|催单|催一下|工单|没送来/.test(q)){progress();return;}
  if(/^(?:取消|取消草稿|取消清单|不用了|不要了)$/.test(q)){
    const existed=draft||missing;
    removeDraft("已取消");missing=null;line(existed?"待确认清单已取消。":"当前没有待确认的清单。");return;
  }
  if(/确认|提交|待确认清单/.test(q)){
    if(draft) line("请核对清单后点击“确认提交”。文字不会直接生成工单。");
    else line("当前没有待确认的清单。");
    if(draft)messages.append(draft.box);
    return;
  }
  const example=sample.examples.find(e=>e.message===text);
  if(example) {
    if(example.tasks.length>1) messages.append(node("p","hint","已拆分为 "+example.tasks.length+" 项任务 · "+example.tasks.map(t=>({hotel:"酒店问答",places:"地点推荐",route:"路线规划",room:"客房服务"})[t.kind]).join(" / ")));
    for(const task of example.tasks) {
      if(task.kind==="hotel"){
        if(!guest && task.sources.includes("住客 Wi-Fi")) line("住客网络信息需要先模拟入住才能查询。");
        else stayAnswer(task.text,task.sources);
      }else if(!guest){line("请切换到 305 房体验住客专属功能。");break;}
      else if(task.kind==="places") recommend(task.names.map(name=>spots.find(p=>p[0]===name)),example.tasks.find(t=>t.kind==="route")?.mode||"walking");
      else if(task.kind==="room") setDraft({...draft?.items,...task.items});
    }
    return;
  }
  let handled=false;
  for(const [title,tags,answer,scope] of sample.articles) {
    if(!tags.split(" ").some(t=>q.includes(t))) continue;
    if(guest||scope==="public") stayAnswer(answer,[title]);
    else line("这份资料仅对住客开放。");
    handled=true;
  }
  const choice=q.match(/第([\d一二两三四五六七八九十]+)(?:家|个|处)?/);
  const chosen=spots.find(p=>q.includes(p[0]));
  const food=/小吃|海鲜|美食|餐馆|咖啡|吃饭/.test(q);
  const transport=/步行|走路|走过去/.test(q)?"walking":/开车|驾车|打车/.test(q)?"driving":mode;
  if(choice||chosen||food||/周边|景点|去哪玩|附近|推荐|路线|怎么走/.test(q)){
    if(!guest) line("请先模拟入住，再体验周边路线。");
    else if(choice || chosen) {
      const spot=choice?choices[readNumber(choice[1])-1]:chosen;
      if(spot) messages.append(route(spot,transport));
      else line("请先查询附近景点，再选列表里的地点。");
    }else recommend(food?spots.slice(4):spots.slice(0,3),transport);
    handled=true;
  }
  const service=q.split(/[，,。！；？?]|然后|顺便|另外/).filter(t=>!/早餐|退房|景点|附近|周边/.test(t)||/送|拿|打扫/.test(t)).join("，");
  if(roomRequest(service))handled=true;
  if(!handled) line("演示资料暂未覆盖这个问题。可以问我早餐、退房或寄存，试试“送两瓶水”，也可以点击“住店反馈”模拟转交前台。");
}
function ask(text) {
  text=text.trim();
  if(!text)return;
  begin();
  const question=line(text,true);
  resolve(text);
  suggestions();
  reveal(question);
}
function openFeedback(){
  if(!guest)return denied();
  const field=node("textarea"), submit=button("提交演示反馈",()=>{
    if(!field.value.trim())return;
    feedback.push(field.value.trim());
    begin();reveal(line("反馈 F-"+String(feedback.length).padStart(3,"0")+" 已记录在当前页面，模拟等待前台审核。"));suggestions();
  },"btn primary wide");
  field.rows=4;field.maxLength=200;field.placeholder="例如，建议延长早餐供应时间";field.setAttribute("aria-label","反馈内容");
  submit.disabled=true;
  field.addEventListener("input",()=>{submit.disabled=!field.value.trim();});
  show("住店反馈",node("p","note","模拟转交前台。请勿输入姓名、电话或其他个人信息。"),field,submit);
  feedback.forEach((text,i)=>content.append(node("h3","","反馈 "+(i+1)+" · 待审核"),node("p","",text)));
}
const actions={
  close:closePanel,order:edit,progress,feedback:openFeedback,
  guide:()=>guest?show("周边探索",node("p","note","以下使用青岛示例地点，选择后可切换出行方式。"),
    button("附近景点 · 步行",()=>ask("附近景点步行怎么走"),"btn primary wide"),
    button("附近美食 · 驾车",()=>ask("推荐附近美食，打车过去"),"btn wide")):denied(),
  role:()=>show("切换体验身份",node("p","","前台游客可以查询公开资料。入住 305 房后，还能申请客房服务、查看路线和反馈。"),
    node("p","note","切换身份会清空本次演示记录。"),button(guest?"切换为前台游客":"模拟入住 305 房",()=>start(!guest),"btn primary wide")),
  reset:()=>show("重新体验",node("p","","清空当前对话、反馈和演示工单，回到 305 房的欢迎页。"),button("确认重置",()=>start(true),"btn primary wide")),
  about:()=>show("关于这个演示",node("p","","海岚酒店是一个面向扫码住客的手机端助手。点第一条示例，即可同时查询早餐、选择目的地、查看路线并申请客房用品。"),
    node("h3","","试试改口与确认"),node("p","","输入“水改成三瓶”，核对清单后再点“确认提交”。在进度卡上可以模拟客房部接单与完成。"),
    node("h3","","项目实现"),node("p","","原项目使用 FastAPI、LangGraph 和本地 Qwen2.5 分流任务，结合酒店资料检索、高德旅行工具和 SQLite 工单。任务可并行执行，路线等待地点选择，提交前复核草稿。"),
    node("h3","","公开版范围"),node("p","","首页示例来自原项目在临时数据库中的运行结果，旅行工具使用模拟地点。自由输入由本地规则匹配，出行耗时和服务进度均为演示数据。此页不连接模型、实时地图或酒店系统。"),
    button("体验多任务",()=>guest?ask(sample.examples[0].message):denied(),"btn primary wide"))
};
document.querySelectorAll("[data-go]").forEach(b=>b.addEventListener("click",actions[b.dataset.go]));
$("#talk").addEventListener("submit",e=>{
  e.preventDefault();const value=$("#input").value;$("#input").value="";$("#input").blur();ask(value);
});
start();
